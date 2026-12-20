"use strict";
// Floating panel on web.whatsapp.com. Capture-only: scans blob: images, exports ZIP.
(function () {
  if (window.__w2sInstalled) return;
  window.__w2sInstalled = true;

  const MIN = 24, MAX = 300;
  const found = []; // {hash, bytes, animated, url, checked, size}

  const host = document.createElement("div");
  host.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:2147483647;";
  host.style.display = "none";  // OFF by default: the toolbar button turns it on
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `
    <style>
      :host{all:initial}
      .p{--base:30,30,46;--mantle:24,24,37;--s0:#313244;--s1:#45475a;--text:#cdd6f4;--sub:#a6adc8;--mauve:#cba6f7;--red:#f38ba8;--green:#a6e3a1;
         font:12px system-ui,sans-serif;background:rgba(var(--base),.82);color:var(--text);
         border:1px solid rgba(180,190,254,.35);border-radius:10px;width:300px;box-shadow:0 6px 22px rgba(0,0,0,.45);contain:layout paint}
      .p.light{--base:239,241,245;--mantle:230,233,239;--s0:#ccd0da;--s1:#bcc0cc;--text:#4c4f69;--sub:#6c6f85;--mauve:#8839ef;--red:#d20f39;--green:#40a02b;
         border-color:rgba(114,135,253,.5)}
      .h{background:rgba(var(--mantle),.9);color:var(--text);padding:6px 8px;cursor:move;user-select:none;border-radius:9px 9px 0 0;display:flex;justify-content:space-between;border-bottom:1px solid var(--s0)}
      .h b{color:var(--mauve)}
      #tg{cursor:pointer;padding:0 6px;color:var(--sub)}
      .b{padding:8px;display:block}.b.hid{display:none}
      button{margin:2px 2px 2px 0;background:var(--s0);color:var(--text);border:1px solid var(--s1);border-radius:5px;padding:3px 8px;cursor:pointer;font:inherit}
      button:hover{background:var(--s1)}
      #exp,#scan{background:var(--mauve);color:rgb(var(--base));border-color:var(--mauve);font-weight:600}
      input[type=text]{width:100%;box-sizing:border-box;margin:2px 0;background:rgba(var(--mantle),.7);color:var(--text);border:1px solid var(--s1);border-radius:5px;padding:3px 6px;font:inherit}
      input[type=checkbox]{accent-color:var(--mauve)}
      .l{max-height:220px;overflow:auto;display:flex;flex-wrap:wrap;gap:4px;margin:6px 0;contain:content}
      .it{width:64px;text-align:center;font-size:10px;color:var(--sub)}
      .it img,.it canvas{width:64px;height:64px;object-fit:contain;background:rgba(127,132,156,.18);border-radius:6px;display:block}
      .it .em{width:56px;margin:2px 0 0;text-align:center;padding:1px 2px}
      .st{white-space:pre-wrap;font-size:11px;color:var(--sub)}
      .err{color:var(--red)}
    </style>
    <div class="p">
      <div class="h" id="hd"><b>W2S sticker capture</b><span id="tg">-</span></div>
      <div class="b" id="bd">
        <button id="scan">Scan stickers</button>
        <button id="all">Select all</button><button id="none">None</button>
        <label style="display:block;margin:4px 0"><input type="checkbox" id="auto"> Auto-capture while I scroll lists/chats</label>
        <div class="st" id="status">Press Scan with a chat that shows stickers open.</div>
        <div class="st err" id="errs"></div>
        <div class="l" id="list"></div>
        <input type="text" id="title" placeholder="Pack title" value="My pack">
        <input type="text" id="author" placeholder="Author" value="me">
        <button id="exp">Export ZIP</button>
      </div>
    </div>`;
  document.documentElement.appendChild(host);
  // Theme follows WhatsApp Web (body.dark), falling back to the OS preference: Catppuccin Mocha (dark) / Latte (light).
  const applyTheme = () => {
    const cl = document.body.classList;
    const dark = cl.contains("dark") || (!cl.contains("light") && matchMedia("(prefers-color-scheme: dark)").matches);
    root.querySelector(".p").classList.toggle("light", !dark);
  };
  const themeObs = new MutationObserver(applyTheme);  // only observed while the panel is ON
  const $ = (id) => root.getElementById(id);

  $("tg").onclick = () => {
    $("bd").classList.toggle("hid");
    $("tg").textContent = $("bd").classList.contains("hid") ? "+" : "-";
  };

  // Drag the panel by its header (position switches from right/bottom to left/top on first move).
  $("hd").addEventListener("mousedown", (ev) => {
    if (ev.target === $("tg") || ev.button !== 0) return;
    const r = host.getBoundingClientRect();
    const dx = ev.clientX - r.left, dy = ev.clientY - r.top;
    host.style.right = "auto"; host.style.bottom = "auto";
    const move = (e) => {
      const x = Math.min(Math.max(0, e.clientX - dx), window.innerWidth - 60);
      const y = Math.min(Math.max(0, e.clientY - dy), window.innerHeight - 30);
      host.style.left = x + "px"; host.style.top = y + "px";
    };
    const up = () => { removeEventListener("mousemove", move, true); removeEventListener("mouseup", up, true); };
    addEventListener("mousemove", move, true); addEventListener("mouseup", up, true);
    ev.preventDefault();
  });

  // Toolbar button (background.js): ON shows the panel and starts watching; OFF hides it and stops everything.
  function setEnabled(on) {
    if (on) {
      host.style.display = "block";
      applyTheme();
      themeObs.observe(document.body, { attributes: true, attributeFilter: ["class"] });
    } else {
      host.style.display = "none";
      themeObs.disconnect();
      if ($("auto").checked) { $("auto").checked = false; $("auto").onchange(); }  // stop auto-capture
    }
    return on;
  }
  try {
    (typeof browser !== "undefined" ? browser : chrome).runtime.onMessage.addListener((msg, _sender, reply) => {
      if (msg && (msg.w2s === "toggle" || msg.w2s === "set")) {
        const want = msg.w2s === "set" ? !!msg.on : host.style.display === "none";
        reply({ on: setEnabled(want) });
        return true;  // the reply is sent synchronously, `true` keeps Chrome's channel open as well
      }
    });
    // Tell the toolbar button this page starts OFF (clears a stale "ON" badge after a real page load).
    (typeof browser !== "undefined" ? browser : chrome).runtime.sendMessage({ w2s: "loaded" }).catch(() => {});
  } catch (e) { /* not in extension context */ }

  function stickerLike(el) {
    const r = el.getBoundingClientRect();
    if (r.width < MIN || r.height < MIN || r.width > MAX || r.height > MAX) return false;
    const ar = r.width / r.height;
    return ar > 0.6 && ar < 1.67;
  }

  async function fetchBytes(url, errs) {
    try {
      const r = await fetch(url);
      return new Uint8Array(await r.arrayBuffer());
    } catch (e1) {
      errs.push("fetch failed for " + url.slice(0, 40) + ": " + e1);
      try {
        if (typeof content === "undefined" || !content.fetch) throw new Error("content.fetch unavailable");
        const r = await content.fetch(url);
        return new Uint8Array(await r.arrayBuffer());
      } catch (e2) {
        errs.push("content.fetch failed for " + url.slice(0, 40) + ": " + e2);
        return null;
      }
    }
  }

  async function sha256(b) {
    const d = new Uint8Array(await crypto.subtle.digest("SHA-256", b));
    return Array.from(d, (x) => x.toString(16).padStart(2, "0")).join("");
  }

  // Incremental UI: append only new items; thumbnails are drawn once to a canvas so
  // dozens of animated WebPs do not keep animating (and burning CPU) at the same time.
  function addItem(st) {
    const d = document.createElement("label");
    d.className = "it";
    const im = new Image();
    im.decoding = "async";
    im.onload = () => {
      const c = document.createElement("canvas");
      c.width = c.height = 64;
      const r = Math.min(64 / im.naturalWidth, 64 / im.naturalHeight);
      const w = im.naturalWidth * r, h = im.naturalHeight * r;
      c.getContext("2d").drawImage(im, (64 - w) / 2, (64 - h) / 2, w, h);
      im.replaceWith(c);
    };
    im.src = st.url;
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = st.checked;
    cb.onchange = () => { st.checked = cb.checked; };
    st.cb = cb;
    const em = document.createElement("input");
    em.type = "text"; em.placeholder = "emoji"; em.className = "em";
    em.oninput = () => {
      // one emoji = one grapheme cluster (ZWJ sequences, skin tones and flags span many UTF-16 units)
      let v = em.value.trim();
      if (typeof Intl !== "undefined" && Intl.Segmenter && v) {
        const first = new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(v)[Symbol.iterator]().next();
        if (!first.done) v = first.value.segment;
      }
      if (v !== em.value) em.value = v;
      st.emoji = v;
    };
    d.append(im, cb, document.createTextNode(st.animated ? " anim" : " static"), em);
    $("list").appendChild(d);
  }
  function setAll(v) { found.forEach((f) => { f.checked = v; if (f.cb) f.cb.checked = v; }); }

  // Collect sticker blobs currently in the DOM. Each blob: URL is fetched/hashed ONCE (blob URLs are
  // immutable), so repeated runs while scrolling cost a querySelectorAll plus a Map lookup per image.
  const seenUrls = new Map(); // src -> "ok" | "dup" | "nonwebp" | "err"
  const hashes = new Set();
  async function collect(errs, withCounts) {
    const imgs = Array.from(document.querySelectorAll('img[src^="blob:"]'));
    // Real DOM (verified): chat animated stickers = hidden <img style="display:none" src="blob:...">
    // next to a visible <canvas>; picker/list stickers = plain <img> inside
    // [data-testid="sticker-item"] > [data-testid="sticker-container"]. A hidden img has a 0x0 box,
    // so size filters must not apply inside sticker-container; the WebP byte check is the real filter.
    let added = 0, notWebp = 0, cand = 0;
    for (const img of imgs) {
      const src = img.src;
      if (seenUrls.has(src)) { cand++; if (seenUrls.get(src) === "nonwebp") notWebp++; continue; }
      if (!(img.closest('[data-testid="sticker-container"]') || stickerLike(img))) continue; // layout read only for unseen imgs
      cand++;
      const bytes = await fetchBytes(src, errs);
      if (!bytes) { seenUrls.set(src, "err"); continue; }
      if (!W2S.isWebP(bytes)) { notWebp++; seenUrls.set(src, "nonwebp"); continue; }
      const hash = await sha256(bytes);
      if (hashes.has(hash)) { seenUrls.set(src, "dup"); continue; }
      hashes.add(hash);
      const st = {
        hash, bytes, checked: true,
        animated: W2S.isAnimatedWebP(bytes),
        url: URL.createObjectURL(new Blob([bytes], { type: "image/webp" })),
      };
      found.push(st);
      addItem(st);
      seenUrls.set(src, "ok");
      added++;
    }
    const vids = withCounts ? Array.from(document.querySelectorAll("video")).filter(stickerLike).length : 0;
    const cans = withCounts ? Array.from(document.querySelectorAll("canvas")).filter(stickerLike).length : 0;
    return { imgs: imgs.length, cand, vids, cans, added, notWebp };
  }

  function describe(r) {
    let msg = `blob img: ${r.imgs} total, ${r.cand} sticker candidates, ${r.notWebp} not WebP.\n` +
      `New unique stickers: ${r.added}. Total collected: ${found.length}.\n` +
      `<video>: ${r.vids}, <canvas>: ${r.cans}. Lists/chats only render what is on screen: scroll them (or enable auto-capture).`;
    if (r.imgs === 0) msg = "no blob img found. " + msg;
    else if (found.length === 0) msg = "no sticker found among blob imgs. " + msg;
    return msg;
  }

  async function scan() {
    const errs = [];
    $("errs").textContent = "";
    $("status").textContent = "Scanning...";
    const r = await collect(errs, true);
    const msg = describe(r);
    $("status").textContent = msg;
    $("errs").textContent = errs.join("\n");
    console.log("[w2s]", msg, errs);
  }

  // Auto-capture: watch for new/changed blob <img> while the user scrolls the sticker lists or chats.
  let busy = false, again = false, timer = null, autoErrs = [];
  async function autoRun() {
    if (busy) { again = true; return; }
    busy = true;
    try {
      const r = await collect(autoErrs);
      if (r.added) { $("status").textContent = `Auto-capture: +${r.added}, total ${found.length}.`; }
      $("errs").textContent = autoErrs.slice(-5).join("\n");
    } catch (e) { $("errs").textContent = "Auto-capture error: " + e; }
    busy = false;
    if (again) { again = false; schedule(); }
  }
  function schedule() { clearTimeout(timer); timer = setTimeout(autoRun, 700); }
  const isBlobImg = (n) => n.nodeType === 1 && ((n.tagName === "IMG" && n.src.startsWith("blob:")) || (n.firstElementChild && n.querySelector('img[src^="blob:"]')));
  const obs = new MutationObserver((muts) => {
    for (const m of muts) {
      if (m.type === "attributes") { if (isBlobImg(m.target)) return schedule(); continue; }
      for (const n of m.addedNodes) if (isBlobImg(n)) return schedule();
    }
  });
  $("auto").onchange = () => {
    if ($("auto").checked) {
      obs.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["src"] });
      $("status").textContent = "Auto-capture ON: open the sticker lists and scroll through them.";
      schedule();
    } else { obs.disconnect(); clearTimeout(timer); $("status").textContent = "Auto-capture OFF."; }
  };

  function exportZip() {
    const sel = found.filter((f) => f.checked).map((f) => ({ data: f.bytes, animated: f.animated, emoji: f.emoji }));
    if (!sel.length) { $("errs").textContent = "Nothing selected."; return; }
    try {
      const files = W2S.buildPack($("title").value, $("author").value, sel);
      const zip = W2S.makeZip(files);
      const url = URL.createObjectURL(new Blob([zip], { type: "application/zip" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = W2S.zipName($("title").value, $("author").value);
      root.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      $("status").textContent = `Exported ${sel.length} stickers (${zip.length} bytes) as ${a.download}.`;
    } catch (e) {
      $("errs").textContent = "Export failed: " + e;
    }
  }

  $("scan").onclick = () => scan().catch((e) => { $("errs").textContent = "Scan error: " + e; });
  $("all").onclick = () => setAll(true);
  $("none").onclick = () => setAll(false);
  $("exp").onclick = exportZip;
})();
