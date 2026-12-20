"use strict";
// Toolbar button: turn the capture panel ON/OFF in the active WhatsApp Web tab (it starts OFF on every page load).
// A badge "ON" on the icon shows the state. Any other tab is left alone (never reload a page that does not host the panel).
// Same file for Firefox (`browser`, browserAction) and Chrome/Edge/Brave (`chrome`, action, MV3 service worker).
const api = typeof browser !== "undefined" ? browser : chrome;
const action = api.action || api.browserAction;
const WA = /^https:\/\/web\.whatsapp\.com\//;
const pending = new Set();  // tabs whose content script we are still waiting for: further clicks are ignored

function badge(tabId, on) {
  try {
    action.setBadgeText({ tabId, text: on ? "ON" : "" });
    if (on && action.setBadgeBackgroundColor) action.setBadgeBackgroundColor({ tabId, color: "#cba6f7" });
  } catch (e) { /* badge is cosmetic */ }
}

async function send(tabId, msg) {
  const r = await api.tabs.sendMessage(tabId, msg);
  badge(tabId, !!(r && r.on));
}

const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));

action.onClicked.addListener(async (tab) => {
  if (!tab || !WA.test(tab.url || "") || pending.has(tab.id)) return;
  try {
    await send(tab.id, { w2s: "toggle" });
    return;
  } catch (e) { /* no content script yet */ }
  pending.add(tab.id);
  try {
    // Opened before the add-on was installed: reload once. If the page is simply still loading, just wait for it.
    if (tab.status !== "loading") await api.tabs.reload(tab.id);
    // Ask for an explicit ON (not a toggle) as soon as the page is ready; WhatsApp Web is slow, retry ~25 s.
    for (let i = 0; i < 17; i++) {
      await sleep(1500);
      try { await send(tab.id, { w2s: "set", on: true }); return; } catch (e2) { /* not ready yet */ }
    }
  } catch (e) { /* the tab went away */ } finally { pending.delete(tab.id); }
});

// A fresh page always starts OFF: the content script announces it, so only real loads clear the badge
// (not pushState / hash changes, which keep the panel alive).
api.runtime.onMessage.addListener((msg, sender) => {
  if (msg && msg.w2s === "loaded" && sender && sender.tab) badge(sender.tab.id, false);
});
