// Runs the browser extension's background script against a fake Chrome API
// and checks what it would send to the tracker. Run with: node tests/extension.test.mjs
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

function event() {
  const listeners = [];
  return { addListener: (f) => listeners.push(f), fire: (...a) => listeners.forEach((f) => f(...a)) };
}

function makeChrome(state) {
  const sent = [];
  const chrome = {
    runtime: {
      connectNative: (name) => {
        assert.equal(name, 'io.github.sedki7.linux_time_tracker');
        return { postMessage: (m) => sent.push(m), onMessage: event(), onDisconnect: event() };
      },
      onStartup: event(),
      onInstalled: event(),
    },
    tabs: {
      onActivated: event(),
      onUpdated: event(),
      query: async () => [state.tab],
    },
    windows: {
      onFocusChanged: event(),
      getLastFocused: async () => state.window,
    },
    alarms: { create: () => {}, onAlarm: event() },
  };
  return { chrome, sent };
}

const code = readFileSync(new URL('../browser-extension/background.js', import.meta.url), 'utf8');
const tick = () => new Promise((r) => setTimeout(r, 20));
const plain = (o) => JSON.parse(JSON.stringify(o)); // objects from the vm context

// Chrome-like browser on a normal page.
{
  const state = { window: { id: 1, focused: true, incognito: false },
                  tab: { url: 'https://www.github.com/Sedki7?tab=repos', incognito: false } };
  const { chrome, sent } = makeChrome(state);
  const navigator = { userAgentData: { brands: [{ brand: 'Not)A;Brand' }, { brand: 'Chromium' }, { brand: 'Google Chrome' }] } };
  vm.runInNewContext(code, { chrome, navigator, URL, console, setTimeout });
  await tick();
  assert.deepEqual(plain(sent.at(-1)), { browser: 'Google Chrome', site: 'www.github.com', focused: true });

  // Switching to a tab in a private window reports no site.
  state.tab = { url: 'https://secret.example/', incognito: true };
  chrome.tabs.onActivated.fire({});
  await tick();
  assert.equal(sent.at(-1).site, null);

  // Browser loses focus.
  state.window = { id: 1, focused: false, incognito: false };
  state.tab = { url: 'https://news.ycombinator.com/', incognito: false };
  chrome.windows.onFocusChanged.fire(-1);
  await tick();
  assert.deepEqual(plain(sent.at(-1)), { browser: 'Google Chrome', site: 'news.ycombinator.com', focused: false });

  // Internal pages are not websites; nothing repeats when nothing changed.
  const count = sent.length;
  chrome.tabs.onActivated.fire({});
  await tick();
  assert.equal(sent.length, count);
  state.tab = { url: 'chrome://settings', incognito: false };
  chrome.tabs.onActivated.fire({});
  await tick();
  assert.equal(sent.at(-1).site, null);
}

// Firefox reports its own name.
{
  const state = { window: { id: 3, focused: true, incognito: false },
                  tab: { url: 'https://docs.python.org/3/', incognito: false } };
  const { chrome, sent } = makeChrome(state);
  chrome.runtime.getBrowserInfo = async () => ({ name: 'Firefox' });
  vm.runInNewContext(code, { browser: chrome, navigator: {}, URL, console, setTimeout });
  await tick();
  assert.deepEqual(plain(sent.at(-1)), { browser: 'Firefox', site: 'docs.python.org', focused: true });
}

console.log('extension tests passed');
