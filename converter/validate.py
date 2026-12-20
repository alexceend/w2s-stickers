#!/usr/bin/env python3
"""Validate a converted pack: python3 validate.py OUTDIR (nonzero exit on failure)."""
import json
import struct
import sys
from pathlib import Path

SIG = b"\x89PNG\r\n\x1a\n"
MAX_BYTES, MAX_MS, MAX_STICKERS = 300 * 1024, 3000, 200


def chunks(data):
    pos = 8
    while pos + 8 <= len(data):
        ln, typ = struct.unpack(">I4s", data[pos:pos + 8])
        yield typ, data[pos + 8:pos + 8 + ln]
        pos += 12 + ln


def signal_desktop_apng_errors(data):
    """Port of Signal Desktop 8.36 sticker-creator's APNG check (bundle index-*.js, fn fE/yE).
    It scans chunks (first 1 MiB only) for acTL *before* the first IDAT; an APNG must then be
    square, 10..512 px, <= 307200 bytes and loop forever (num_plays == 0)."""
    errs, pos, plays = [], 8, None
    while pos + 8 <= len(data) and pos <= 1048576:
        ln, typ = struct.unpack(">I4s", data[pos:pos + 8])
        if typ == b"acTL":
            plays = struct.unpack(">I", data[pos + 12:pos + 16])[0]  # frames at +8, plays at +12
            break
        if typ == b"IDAT":
            return []  # not seen as animated by Signal -> treated as static
        pos += 12 + ln
    if plays is None:
        return []
    w, h = struct.unpack(">II", data[16:24])
    if w != h: errs.append("signal: animated PNG must be square")
    if len(data) > 307200: errs.append("signal: file too large")
    if w < 10: errs.append("signal: dimensions too small")
    if w > 512: errs.append("signal: dimensions too large")
    if plays != 0: errs.append("signal: animated images must loop forever")
    return errs


def check_png(path, expect_animated=None):
    try:
        return _check_png(path, expect_animated)
    except (struct.error, IndexError, ValueError) as ex:
        return [f"malformed PNG chunks: {ex}"], None


def _check_png(path, expect_animated=None):
    errs = []
    data = path.read_bytes()
    if not data.startswith(SIG):
        return ["bad PNG signature"], None
    if len(data) > MAX_BYTES:
        errs.append(f"{len(data)} bytes > {MAX_BYTES}")
    ihdr, actl, total, nfc = None, None, 0.0, 0
    for typ, body in chunks(data):
        if typ == b"IHDR":
            ihdr = struct.unpack(">II", body[:8])
        elif typ == b"acTL":
            actl = struct.unpack(">II", body[:8])
        elif typ == b"fcTL":
            num, den = struct.unpack(">HH", body[20:24])
            total += num * 1000 / (den or 100)
            nfc += 1
    errs += signal_desktop_apng_errors(data)
    if ihdr is None or ihdr[0] != ihdr[1] or not (64 <= ihdr[0] <= 512):
        errs.append(f"size {ihdr} must be square, 64..512 px")
    animated = actl is not None
    if expect_animated and not animated:
        errs.append("expected animated but no acTL chunk")
    if animated:
        if actl[0] < 2:
            errs.append("acTL frame count < 2")
        if nfc != actl[0]:
            errs.append(f"fcTL count {nfc} != acTL frames {actl[0]}")
        if total > MAX_MS + 1e-6:
            errs.append(f"duration {total:.0f} ms > {MAX_MS}")
    return errs, animated


def validate(outdir):
    out = Path(outdir)
    errs = []
    try:
        m = json.loads((out / "manifest.json").read_text("utf-8"))
    except Exception as e:
        return [f"manifest.json: {e}"]
    if not m.get("title") or not m.get("author"):
        errs.append("manifest: title/author missing")
    st = m.get("stickers")
    if not isinstance(st, list) or not st:
        return errs + ["manifest: no stickers"]
    if len(st) > MAX_STICKERS:
        errs.append(f"{len(st)} stickers > {MAX_STICKERS}")
    expect = {}
    rp = out / "report.json"
    if rp.exists():
        try:
            expect = {r["file"]: r.get("animated") for r in json.loads(rp.read_text())}
        except Exception as e:
            errs.append(f"report.json unreadable: {e}")
    for s in st:
        if not isinstance(s, dict):
            errs.append(f"manifest: bad sticker entry {s!r}")
            continue
        f = s.get("file", "")
        if not isinstance(f, str) or "/" in f or "\\" in f or not (out / f).is_file():
            errs.append(f"{f!r}: missing or bad path")
            continue
        if not s.get("emoji"):
            errs.append(f"{f}: emoji missing")
        if s.get("contentType") != "image/png":
            errs.append(f"{f}: contentType != image/png")
        e, _ = check_png(out / f, expect.get(f))
        errs += [f"{f}: {x}" for x in e]
    return errs


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: validate.py OUTDIR")
    errs = validate(sys.argv[1])
    for e in errs:
        print("FAIL", e)
    print("OK" if not errs else f"{len(errs)} problem(s)")
    sys.exit(1 if errs else 0)
