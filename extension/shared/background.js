"use strict";
// Toolbar button: turn the capture panel ON/OFF in the active WhatsApp Web tab (it starts OFF on every page load).
// A badge "ON" on the icon shows the state. Any other tab is left alone (never reload a page that does not host the panel).
// Same file for Firefox (`browser`, browserAction) and Chrome/Edge/Brave (`chrome`, action, MV3 service worker).
const api = typeof browser !== "undefined" ? browser : chrome;
const action = api.action || api.browserAction;
const WA = /^https:\/\/web\.whatsapp\.com\//;

function badge(tabId, on) {
  try {
    action.setBadgeText({ tabId, text: on ? "ON" : "" });
    if (on && action.setBadgeBackgroundColor) action.setBadgeBackgroundColor({ tabId, color: "#cba6f7" });
  } catch (e) { /* badge is cosmetic */ }
}

async function toggle(tabId) {
  const r = await api.tabs.sendMessage(tabId, { w2s: "toggle" });
  badge(tabId, !!(r && r.on));
}

action.onClicked.addListener(async (tab) => {
  if (!tab || !WA.test(tab.url || "")) return;
  try {
    await toggle(tab.id);
  } catch (e) {
    // Content script not injected yet (the tab was open before the add-on was installed): reload it once, then turn it ON
    // as soon as the page has loaded (WhatsApp Web takes a while, so retry for ~20 s).
    await api.tabs.reload(tab.id);
    for (let i = 0; i < 14; i++) {
      await new Promise((ok) => setTimeout(ok, 1500));
      try { await toggle(tab.id); return; } catch (e2) { /* not ready yet */ }
    }
  }
});

// A page load starts OFF again: clear the badge.
api.tabs.onUpdated.addListener((tabId, info) => { if (info.status === "loading") badge(tabId, false); });
