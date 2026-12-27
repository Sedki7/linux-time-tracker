// Linux Time Tracker browser extension.
//
// Reports the site of the active tab (host name only, never the full address
// or page title) and whether this browser window has focus, to the Linux Time
// Tracker app through native messaging. Nothing leaves this computer.
// Private/incognito windows are never reported.

const api = globalThis.browser ?? globalThis.chrome;
const HOST = 'io.github.sedki7.linux_time_tracker';

let port = null;
let browserName = null;
let lastSent = '';

async function getBrowserName() {
  if (browserName) return browserName;
  try {
    if (api.runtime.getBrowserInfo) {
      const info = await api.runtime.getBrowserInfo(); // Firefox
      browserName = info.name;
      return browserName;
    }
  } catch (e) { /* not Firefox */ }
  const brands = (navigator.userAgentData && navigator.userAgentData.brands) || [];
  const real = brands
    .map((b) => b.brand)
    .filter((b) => !/not.?a.?brand/i.test(b) && b !== 'Chromium');
  browserName = real[0] || (brands.some((b) => b.brand === 'Chromium') ? 'Chromium' : 'Google Chrome');
  if (navigator.brave) browserName = 'Brave';
  return browserName;
}

function connect() {
  if (port) return port;
  try {
    port = api.runtime.connectNative(HOST);
    port.onMessage.addListener(() => {});
    port.onDisconnect.addListener(() => {
      port = null;
      lastSent = '';
    });
  } catch (e) {
    port = null;
  }
  return port;
}

function siteOf(url) {
  try {
    const u = new URL(url);
    if (u.protocol === 'http:' || u.protocol === 'https:') return u.hostname;
  } catch (e) { /* not a URL */ }
  return null;
}

async function report(force = false) {
  let site = null;
  let focused = false;
  try {
    const win = await api.windows.getLastFocused();
    focused = Boolean(win && win.focused);
    if (win && !win.incognito) {
      const [tab] = await api.tabs.query({ active: true, windowId: win.id });
      if (tab && !tab.incognito && tab.url) site = siteOf(tab.url);
    }
  } catch (e) {
    focused = false;
  }
  const message = { browser: await getBrowserName(), site, focused };
  const text = JSON.stringify(message);
  if (!force && text === lastSent) return;
  const p = connect();
  if (!p) return;
  try {
    p.postMessage(message);
    lastSent = text;
  } catch (e) {
    port = null;
  }
}

api.tabs.onActivated.addListener(() => report());
api.tabs.onUpdated.addListener((_id, change, tab) => {
  if (tab.active && (change.url || change.status === 'complete')) report();
});
api.windows.onFocusChanged.addListener(() => report());
api.runtime.onStartup.addListener(() => report(true));
api.runtime.onInstalled.addListener(() => report(true));

// A heartbeat keeps the app's view fresh even if an event was missed.
api.alarms.create('heartbeat', { periodInMinutes: 0.5 });
api.alarms.onAlarm.addListener(() => report(true));

report(true);
