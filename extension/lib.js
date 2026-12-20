"use strict";
// Pure helpers (no DOM): WebP detection, CRC32, store-only ZIP writer.
// Works as a content script (global W2S) and in node (module.exports).
(function (root) {
  function ascii(b, off, len) {
    let s = "";
    for (let i = 0; i < len; i++) s += String.fromCharCode(b[off + i]);
    return s;
  }

  function isWebP(b) {
    return b.length >= 12 && ascii(b, 0, 4) === "RIFF" && ascii(b, 8, 4) === "WEBP";
  }

  // Walks RIFF chunks: animated if VP8X animation flag (0x02) set, or ANIM/ANMF chunk present.
  function isAnimatedWebP(b) {
    if (!isWebP(b)) return false;
    let off = 12;
    while (off + 8 <= b.length) {
      const id = ascii(b, off, 4);
      const size = (b[off + 4] | (b[off + 5] << 8) | (b[off + 6] << 16) | (b[off + 7] << 24)) >>> 0;
      if (id === "VP8X" && off + 8 < b.length && (b[off + 8] & 0x02)) return true;
      if (id === "ANIM" || id === "ANMF") return true;
      off += 8 + size + (size & 1);
    }
    return false;
  }

  let table = null;
  function crc32(b) {
    if (!table) {
      table = new Uint32Array(256);
      for (let n = 0; n < 256; n++) {
        let c = n;
        for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
        table[n] = c >>> 0;
      }
    }
    let c = 0xffffffff;
    for (let i = 0; i < b.length; i++) c = table[(c ^ b[i]) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  }

  // files: [{name: string, data: Uint8Array}] -> Uint8Array (store-only zip)
  function makeZip(files) {
    const enc = new TextEncoder();
    const DOS_TIME = 0, DOS_DATE = (46 << 9) | (1 << 5) | 1; // 2026-01-01
    const parts = [];
    const central = [];
    let offset = 0;
    for (const f of files) {
      const name = enc.encode(f.name);
      const crc = crc32(f.data);
      const lh = new DataView(new ArrayBuffer(30));
      lh.setUint32(0, 0x04034b50, true);
      lh.setUint16(4, 20, true);
      lh.setUint16(6, 0x0800, true); // UTF-8 names
      lh.setUint16(8, 0, true); // store
      lh.setUint16(10, DOS_TIME, true);
      lh.setUint16(12, DOS_DATE, true);
      lh.setUint32(14, crc, true);
      lh.setUint32(18, f.data.length, true);
      lh.setUint32(22, f.data.length, true);
      lh.setUint16(26, name.length, true);
      lh.setUint16(28, 0, true);
      parts.push(new Uint8Array(lh.buffer), name, f.data);

      const ch = new DataView(new ArrayBuffer(46));
      ch.setUint32(0, 0x02014b50, true);
      ch.setUint16(4, 20, true);
      ch.setUint16(6, 20, true);
      ch.setUint16(8, 0x0800, true);
      ch.setUint16(10, 0, true);
      ch.setUint16(12, DOS_TIME, true);
      ch.setUint16(14, DOS_DATE, true);
      ch.setUint32(16, crc, true);
      ch.setUint32(20, f.data.length, true);
      ch.setUint32(24, f.data.length, true);
      ch.setUint16(28, name.length, true);
      ch.setUint32(42, offset, true);
      central.push(new Uint8Array(ch.buffer), name);
      offset += 30 + name.length + f.data.length;
    }
    let csize = 0;
    for (const c of central) csize += c.length;
    const end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true);
    end.setUint16(8, files.length, true);
    end.setUint16(10, files.length, true);
    end.setUint32(12, csize, true);
    end.setUint32(16, offset, true);
    const all = parts.concat(central, [new Uint8Array(end.buffer)]);
    let total = 0;
    for (const p of all) total += p.length;
    const out = new Uint8Array(total);
    let o = 0;
    for (const p of all) { out.set(p, o); o += p.length; }
    return out;
  }

  // sel: [{data: Uint8Array, animated: bool}] -> files for makeZip, per PLAN.md contract
  function buildPack(title, author, sel) {
    const files = [];
    const stickers = [];
    sel.forEach((s, i) => {
      const file = "stickers/" + String(i + 1).padStart(3, "0") + ".webp";
      files.push({ name: file, data: s.data });
      stickers.push({ file, emoji: (typeof s.emoji === "string" && s.emoji.trim()) ? s.emoji.trim() : null, animated: !!s.animated });
    });
    const meta = JSON.stringify({ title, author, stickers }, null, 2);
    files.push({ name: "meta.json", data: new TextEncoder().encode(meta) });
    return files;
  }

  // "<title>-<author>-w2s-stickers.zip", filesystem-safe (no separators/control chars, bounded length).
  function zipName(title, author) {
    // cut by code points (never inside a surrogate pair); lone surrogates are dropped first
    const clean = (v) =>
      Array.from(
        String(v == null ? "" : v)
          .normalize("NFKC")
          .replace(/[\u0000-\u001f\u007f\\/:*?"<>|\u202a-\u202e\u2066-\u2069]/g, "")
          .replace(/[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g, "")
          .trim().replace(/\s+/g, "-")
      ).slice(0, 40).join("").replace(/^[.-]+|[.-]+$/g, "");
    return [clean(title) || "pack", clean(author) || "anon", "w2s-stickers"].join("-") + ".zip";
  }

  const api = { isWebP, isAnimatedWebP, crc32, makeZip, buildPack, zipName };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.W2S = api;
})(typeof self !== "undefined" ? self : this);
