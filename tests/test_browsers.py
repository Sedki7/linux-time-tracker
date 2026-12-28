import io
import json
import struct

from linux_time_tracker import browsers
from linux_time_tracker.browsers import (
    browser_key_for_app,
    browser_key_for_name,
    clean_site,
    handle_message,
    install_native_host,
    read_states,
    remove_native_host,
    run_native_host,
    site_for_app,
    write_state,
)


def frame(message):
    body = json.dumps(message).encode()
    return struct.pack("=I", len(body)) + body


def test_browser_keys_from_app_ids_and_names():
    assert browser_key_for_app("firefox_firefox.desktop") == "firefox"
    assert browser_key_for_app("google-chrome.desktop") == "chrome"
    assert browser_key_for_app("chromium_chromium.desktop") == "chromium"
    assert browser_key_for_app("brave-browser.desktop", "Brave Web Browser") == "brave"
    assert browser_key_for_app("microsoft-edge.desktop") == "edge"
    assert browser_key_for_app("code.desktop", "Visual Studio Code") is None
    assert browser_key_for_name("Google Chrome") == "chrome"
    assert browser_key_for_name("Microsoft Edge") == "edge"
    assert browser_key_for_name("Firefox") == "firefox"
    assert browser_key_for_name("Notepad") is None


def test_clean_site_keeps_only_host_names():
    assert clean_site("www.YouTube.com") == "youtube.com"
    assert clean_site("docs.python.org.") == "docs.python.org"
    assert clean_site("localhost") == "localhost"
    assert clean_site("https://evil.com/path") is None
    assert clean_site("a b.com") is None
    assert clean_site(None) is None
    assert clean_site("x" * 300) is None


def test_native_host_writes_state_and_clears_it_on_exit(tmp_path):
    stdin = io.BytesIO(frame({"browser": "Firefox", "site": "www.github.com", "focused": True})
                       + frame({"browser": "Nonsense", "site": "x.com", "focused": True}))
    stdout = io.BytesIO()

    seen_during = {}

    original = browsers.handle_message

    def spy(message, directory=None):
        key = original(message, directory)
        seen_during.update(read_states(directory=tmp_path))
        return key

    browsers.handle_message = spy
    try:
        assert run_native_host(stdin, stdout, tmp_path) == 0
    finally:
        browsers.handle_message = original
    assert seen_during["firefox"]["site"] == "github.com"
    assert seen_during["firefox"]["focused"] is True
    # Two replies were sent, and the state file is gone once the browser disconnects.
    replies = stdout.getvalue()
    assert replies.count(b'"ok"') == 2
    assert not (tmp_path / "firefox.json").exists()


def test_site_for_app_matches_the_focused_browser(tmp_path):
    write_state("firefox", "github.com", True, now=1000, directory=tmp_path)
    write_state("chrome", "figma.com", False, now=1000, directory=tmp_path)
    assert site_for_app("firefox_firefox.desktop", "Firefox", now=1010, directory=tmp_path) == "github.com"
    assert site_for_app("google-chrome.desktop", "Google Chrome", now=1010, directory=tmp_path) == "figma.com"
    assert site_for_app("code.desktop", "Code", now=1010, directory=tmp_path) is None
    # A browser fork we can't name: use the one browser that says it has focus.
    assert site_for_app("wm:mercury", "Mercury Browser", now=1010, directory=tmp_path) is None
    # Old state is ignored.
    assert site_for_app("firefox_firefox.desktop", "Firefox", now=1000 + 3600, directory=tmp_path) is None


def test_handle_message_rejects_bad_sites(tmp_path):
    assert handle_message({"browser": "Google Chrome", "site": "javascript:alert(1)", "focused": True},
                          tmp_path) == "chrome"
    state = json.loads((tmp_path / "chrome.json").read_text())
    assert state["site"] is None


def test_install_native_host_manifests(tmp_path):
    (tmp_path / ".config/google-chrome").mkdir(parents=True)
    (tmp_path / "snap/firefox/common/.mozilla").mkdir(parents=True)
    written = install_native_host("/opt/ltt/native-host", home=tmp_path)
    assert len(written) == 2
    chrome = json.loads((tmp_path / ".config/google-chrome/NativeMessagingHosts"
                         / f"{browsers.HOST_NAME}.json").read_text())
    assert chrome["allowed_origins"] == [f"chrome-extension://{browsers.CHROME_EXTENSION_ID}/"]
    assert chrome["path"] == "/opt/ltt/native-host"
    firefox = json.loads((tmp_path / "snap/firefox/common/.mozilla/native-messaging-hosts"
                          / f"{browsers.HOST_NAME}.json").read_text())
    assert firefox["allowed_extensions"] == [browsers.FIREFOX_EXTENSION_ID]
    assert len(remove_native_host(home=tmp_path)) == 2


def test_extension_id_matches_manifest_key():
    import base64
    import hashlib
    from pathlib import Path

    manifest = json.loads((Path(__file__).parent.parent / "browser-extension/manifest.json").read_text())
    digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    ext_id = "".join(chr(ord("a") + int(c, 16)) for c in digest)
    assert ext_id == browsers.CHROME_EXTENSION_ID


def test_manifests_fit_each_browser():
    from pathlib import Path

    folder = Path(__file__).parent.parent / "browser-extension"
    chrome = json.loads((folder / "manifest.json").read_text())
    firefox = json.loads((folder / "manifest.firefox.json").read_text())
    # Chrome refuses background.scripts in Manifest V3; Firefox needs it.
    assert chrome["background"] == {"service_worker": "background.js"}
    assert "browser_specific_settings" not in chrome
    assert firefox["background"] == {"scripts": ["background.js"]}
    assert "key" not in firefox
    assert firefox["browser_specific_settings"]["gecko"]["id"] == browsers.FIREFOX_EXTENSION_ID
    assert chrome["version"] == firefox["version"]
    assert chrome["permissions"] == firefox["permissions"]
