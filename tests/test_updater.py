import subprocess

from linux_time_tracker import updater


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
                        "HOME": str(cwd), "PATH": "/usr/bin:/bin"})


def make_repos(tmp_path):
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    git(tmp_path, "clone", "-q", str(remote), str(work))
    (work / "install.sh").write_text('#!/bin/sh\necho "installed $1" > installed.txt\n')
    git(work, "add", "install.sh")
    git(work, "commit", "-q", "-m", "first")
    git(work, "push", "-q", "origin", "HEAD:main")
    git(work, "branch", "-q", "--set-upstream-to=origin/main")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(remote), str(clone))
    return work, clone


def test_check_and_apply_update(tmp_path, monkeypatch):
    work, clone = make_repos(tmp_path)
    monkeypatch.setenv("LINUX_TIME_TRACKER_SOURCE", str(clone))
    assert updater.source_dir() == clone
    info = updater.check()
    assert info.error is None and not info.available

    (work / "README.md").write_text("new\n")
    git(work, "add", "README.md")
    git(work, "commit", "-q", "-m", "Add website tracking")
    git(work, "push", "-q", "origin", "HEAD:main")

    info = updater.check()
    assert info.available and info.behind == 1
    assert info.changes == ["Add website tracking"]

    ok, message = updater.apply()
    assert ok, message
    assert (clone / "README.md").read_text() == "new\n"
    assert (clone / "installed.txt").read_text().strip() == "installed --update"
    assert not updater.check().available


def test_apply_refuses_local_changes(tmp_path, monkeypatch):
    work, clone = make_repos(tmp_path)
    monkeypatch.setenv("LINUX_TIME_TRACKER_SOURCE", str(clone))
    (clone / "install.sh").write_text("# my edit\n")
    ok, message = updater.apply()
    assert not ok and "changes of your own" in message


def test_no_source(tmp_path, monkeypatch):
    monkeypatch.setenv("LINUX_TIME_TRACKER_SOURCE", str(tmp_path / "missing"))
    assert updater.source_dir() is None
    assert updater.check().error
