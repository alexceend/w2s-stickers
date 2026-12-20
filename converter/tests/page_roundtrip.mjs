import fs from "fs"; import crypto from "crypto";
globalThis.window = globalThis; globalThis.btoa ??= (x) => Buffer.from(x, 'latin1').toString('base64'); globalThis.crypto ??= crypto.webcrypto;
const sent = {}; window.Events = { uploadStickerPack: async (m, imgs) => { sent.m = m; sent.imgs = imgs; return "abc123packid"; }, installStickerPack: async (id, k) => { sent.inst = [id, k]; } };
const r = eval(fs.readFileSync(process.argv[2], "utf8")); console.log("load:", r);
const png = (n) => Buffer.from(crypto.randomBytes(1000 + n)).toString("base64");
const imgs = [png(1), png(2), png(3)], emojis = ["🐈", "😀", "👨‍👩‍👧"];
window.__w2s.reset("Mi pack ñ", "Álex", 1);
imgs.forEach((d, i) => window.__w2s.add(d, emojis[i]));
const res = await window.__w2s.upload(); console.log("upload ->", res.packId, res.key.length, "installed:", res.installed);
// independent decrypt (node crypto, not the page code)
const key = Buffer.from(res.key, "hex");
const km = Buffer.from(crypto.hkdfSync("sha256", key, Buffer.alloc(32), "Sticker Pack", 64));
const unseal = (u8) => { const b = Buffer.from(u8); const mac = b.subarray(b.length - 32), body = b.subarray(0, b.length - 32);
  const want = crypto.createHmac("sha256", km.subarray(32)).update(body).digest(); if (!crypto.timingSafeEqual(mac, want)) throw new Error("bad MAC");
  const d = crypto.createDecipheriv("aes-256-cbc", km.subarray(0, 32), body.subarray(0, 16)); return Buffer.concat([d.update(body.subarray(16)), d.final()]); };
sent.imgs.forEach((e, i) => { if (!unseal(e).equals(Buffer.from(imgs[i], "base64"))) throw new Error("image " + i + " differs"); });
// protobuf decode by hand
const m = unseal(sent.m); let i = 0; const vi = () => { let r = 0, s = 0, b; do { b = m[i++]; r |= (b & 127) << s; s += 7; } while (b & 128); return r; };
const out = { stickers: [] }; const sticker = (buf) => { let j = 0, o = {}; while (j < buf.length) { const t = buf[j++]; if (t === 0x08) { let r = 0, s = 0, b; do { b = buf[j++]; r |= (b & 127) << s; s += 7; } while (b & 128); o.id = r; } else if (t === 0x12) { const l = buf[j++]; o.emoji = buf.subarray(j, j + l).toString(); j += l; } } return o; };
while (i < m.length) { const t = m[i++], l = vi(), body = m.subarray(i, i + l); i += l; if (t === 0x0a) out.title = body.toString(); else if (t === 0x12) out.author = body.toString(); else if (t === 0x1a) out.cover = sticker(body); else if (t === 0x22) out.stickers.push(sticker(body)); }
console.log(JSON.stringify(out));
const ok = out.title === "Mi pack ñ" && out.author === "Álex" && out.cover.id === 1 && out.cover.emoji === "😀" && out.stickers.length === 3 && out.stickers[2].emoji === emojis[2] && out.stickers[2].id === 2;
console.log(ok && sent.inst[0] === "abc123packid" && sent.inst[1] === Buffer.from(res.key, 'hex').toString('base64') ? "ROUNDTRIP OK" : "ROUNDTRIP FAIL"); process.exit(ok ? 0 : 1);
