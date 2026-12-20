"use strict";
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { execFileSync } = require("child_process");
const L = require("../shared/lib.js");

function riff(chunks) {
  const body = Buffer.concat([Buffer.from("WEBP"), ...chunks]);
  const h = Buffer.alloc(8);
  h.write("RIFF"); h.writeUInt32LE(body.length, 4);
  return new Uint8Array(Buffer.concat([h, body]));
}
function chunk(id, data) {
  const h = Buffer.alloc(8);
  h.write(id); h.writeUInt32LE(data.length, 4);
  return Buffer.concat([h, data, data.length & 1 ? Buffer.alloc(1) : Buffer.alloc(0)]);
}
const still = riff([chunk("VP8L", Buffer.from([1, 2, 3]))]);
const stillX = riff([chunk("VP8X", Buffer.from([0, 0, 0, 0, 0, 0, 0, 0, 0, 0])), chunk("VP8L", Buffer.from([1]))]);
const anim = riff([chunk("VP8X", Buffer.from([2, 0, 0, 0, 0, 0, 0, 0, 0, 0])), chunk("ANIM", Buffer.alloc(6)), chunk("ANMF", Buffer.alloc(16))]);
assert(L.isWebP(still) && !L.isWebP(new Uint8Array([1, 2, 3])));
assert(!L.isAnimatedWebP(still));
assert(!L.isAnimatedWebP(stillX));
assert(L.isAnimatedWebP(anim));
assert.strictEqual(L.crc32(Buffer.from("123456789")), 0xcbf43926);

const files = L.buildPack("T", "A", [{ data: still, animated: false }, { data: anim, animated: true }]);
const zip = L.makeZip(files);
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "w2s-"));
const zp = path.join(dir, "t.zip");
fs.writeFileSync(zp, zip);
console.log(execFileSync("unzip", ["-t", zp]).toString());
execFileSync("unzip", ["-q", zp, "-d", path.join(dir, "x")]);
const meta = JSON.parse(fs.readFileSync(path.join(dir, "x/meta.json"), "utf8"));
assert.deepStrictEqual(meta, { title: "T", author: "A", stickers: [
  { file: "stickers/001.webp", emoji: null, animated: false },
  { file: "stickers/002.webp", emoji: null, animated: true }] });
assert(Buffer.compare(fs.readFileSync(path.join(dir, "x/stickers/002.webp")), Buffer.from(anim)) === 0);
console.log(execFileSync("python3", ["-m", "zipfile", "-l", zp]).toString());
console.log("OK");

// zipName: "<title>-<author>-w2s-stickers.zip", filesystem-safe
{
  const assert = require("assert");
  assert.strictEqual(L.zipName("My pack", "alex"), "My-pack-alex-w2s-stickers.zip");
  assert.strictEqual(L.zipName("", ""), "pack-anon-w2s-stickers.zip");
  assert.strictEqual(L.zipName("../../etc/passwd", "a\\b:c*?"), "etcpasswd-abc-w2s-stickers.zip");
  assert.strictEqual(L.zipName("  .hidden ", "x\u202ey"), "hidden-xy-w2s-stickers.zip");
  assert.ok(L.zipName("a".repeat(500), "b").length < 120);
  assert.ok(!/[\/\\:*?"<>|\u0000-\u001f]/.test(L.zipName("a/b\0c", "d|e")));
  const emo = L.zipName("a" + "\u{1F600}".repeat(30), "x");
  assert.ok(!/[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/.test(emo), "no lone surrogate");
  assert.ok(Array.from(emo.split("-")[0]).length <= 40);
  assert.strictEqual(L.zipName("x\ud800y", "z"), "xy-z-w2s-stickers.zip");
  console.log("zipName OK");
}

fs.rmSync(dir, { recursive: true, force: true });
