"use strict";
// Toolbar button: show/hide the floating panel in the active WhatsApp Web tab.
// Any other tab is left alone (never reload a page that does not host the panel).
const WA = /^https:\/\/web\.whatsapp\.com\//;
browser.browserAction.onClicked.addListener((tab) => {
  if (!tab || !WA.test(tab.url || "")) return;
  browser.tabs.sendMessage(tab.id, { w2s: "toggle" }).catch(() => {
    // Content script not injected yet (tab was open before the add-on was loaded): reload it once.
    browser.tabs.reload(tab.id);
  });
});
