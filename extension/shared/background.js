"use strict";
// Toolbar button: show/hide the floating panel in the active WhatsApp Web tab.
// Any other tab is left alone (never reload a page that does not host the panel).
// Same file for Firefox (`browser`, browserAction) and Chrome/Edge/Brave (`chrome`, action, MV3 service worker).
const api = typeof browser !== "undefined" ? browser : chrome;
const action = api.action || api.browserAction;
const WA = /^https:\/\/web\.whatsapp\.com\//;
action.onClicked.addListener((tab) => {
  if (!tab || !WA.test(tab.url || "")) return;
  api.tabs.sendMessage(tab.id, { w2s: "toggle" }).catch(() => {
    // Content script not injected yet (tab was open before the add-on was loaded): reload it once.
    api.tabs.reload(tab.id);
  });
});
