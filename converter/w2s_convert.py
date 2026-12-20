#!/usr/bin/env python3
"""Convert a w2s capture (dir or zip with meta.json + stickers/*.webp) into a
Signal-compatible sticker pack (PNG / APNG + manifest.json)."""
import argparse
import os
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
import io
import json
import math
import re
import sys
import zipfile
import zlib
from pathlib import Path

from PIL import Image

SIZE = 512
MAX_BYTES = 300 * 1024
MAX_MS = 3000
MAX_STICKERS = 200
MAX_META_BYTES = 1 << 20
MAX_WEBP_BYTES = 8 << 20
MAX_ZIP_MEMBERS = 1000
MAX_SRC_DIM = 4096
MAX_SRC_FRAMES = 600
MAX_TOTAL_PIXELS = 600 * 1024 * 1024  # decoded pixels per sticker (frames * w * h)
NAME_RE = re.compile(r"^stickers/[A-Za-z0-9._-]{1,100}\.webp$")
FPS_LADDER = [30, 24, 20, 15, 12, 10, 8, 6, 5, 4, 3, 2]
SCALES = [1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.25]
QUANT = [128, 64, 32]

Image.MAX_IMAGE_PIXELS = MAX_SRC_DIM * MAX_SRC_DIM


class ConvertError(Exception):
    pass


# ---------------------------------------------------------------- input
class Source:
    """Untrusted input reader: only exposes meta.json and names listed in it."""

    def __init__(self, path):
        p = Path(path)
        self.zf = None
        if p.is_dir():
            self.root = p.resolve()
        elif p.is_file() and zipfile.is_zipfile(p):
            self.zf = zipfile.ZipFile(p)
            infos = self.zf.infolist()
            if len(infos) > MAX_ZIP_MEMBERS:
                raise ConvertError("zip has too many members")
            self.infos = {}
            for i in infos:
                n = i.filename
                if n.startswith("/") or "\\" in n or ".." in n.split("/") or ":" in n.split("/")[0]:
                    raise ConvertError(f"unsafe path in zip: {n!r}")
                self.infos[n] = i
        else:
            raise ConvertError(f"input is neither a directory nor a zip: {path}")

    def read(self, name, limit):
        if self.zf:
            info = self.infos.get(name)
            if info is None or info.is_dir():
                raise ConvertError(f"missing in zip: {name}")
            if info.file_size > limit:
                raise ConvertError(f"{name} too large ({info.file_size} > {limit})")
            try:
                with self.zf.open(info) as f:
                    data = f.read(limit + 1)  # real size enforced, header can lie
            except (zipfile.BadZipFile, RuntimeError, zlib.error, EOFError, NotImplementedError, OSError) as ex:
                raise ConvertError(f"cannot read {name} from zip: {ex}")
            if len(data) > limit:
                raise ConvertError(f"{name} too large")
            return data
        fp = self.root / name
        if fp.is_symlink() or not fp.is_file():
            raise ConvertError(f"missing or non-regular file: {name}")
        if self.root not in fp.resolve().parents:
            raise ConvertError(f"path escapes input dir: {name}")
        with open(fp, "rb") as f:
            data = f.read(limit + 1)
        if len(data) > limit:
            raise ConvertError(f"{name} too large")
        return data

    def meta(self):
        try:
            m = json.loads(self.read("meta.json", MAX_META_BYTES))
        except ValueError as e:
            raise ConvertError(f"meta.json invalid: {e}")
        if not isinstance(m, dict) or not isinstance(m.get("stickers"), list):
            raise ConvertError("meta.json must be an object with a stickers list")
        return m


# ---------------------------------------------------------------- frames
def load_frames(data):
    """-> (list of full-canvas RGBA frames, list of durations ms)."""
    try:
        im = Image.open(io.BytesIO(data))
        if im.format != "WEBP":
            raise ConvertError("not a WebP file")
        w, h = im.size
        n = getattr(im, "n_frames", 1)
        if w < 1 or h < 1 or w > MAX_SRC_DIM or h > MAX_SRC_DIM:
            raise ConvertError(f"bad dimensions {w}x{h}")
        if n > MAX_SRC_FRAMES or n * w * h > MAX_TOTAL_PIXELS:
            raise ConvertError(f"too many frames/pixels ({n} frames of {w}x{h})")
        frames, durs = [], []
        for i in range(n):
            im.seek(i)
            frames.append(im.convert("RGBA"))
            durs.append(max(int(im.info.get("duration", 0) or 0), 1))
    except ConvertError:
        raise
    except Exception as e:
        raise ConvertError(f"cannot decode WebP: {e}")
    return frames, durs


MIN_SIZE = 64  # smallest canvas (px); sticker-convert uses 64..512 for Signal, Desktop's check allows 10..512


def fit_canvas(frame, scale):
    """Square canvas of round(512*scale) px (>= MIN_SIZE) holding the frame, aspect kept.
    Shrinking the canvas (not the content inside a 512 frame) keeps stickers filling their box."""
    w, h = frame.size
    side = max(MIN_SIZE, min(SIZE, round(SIZE * scale)))
    r = min(side / w, side / h)
    nw, nh = max(1, round(w * r)), max(1, round(h * r))
    small = frame if (nw, nh) == (w, h) else frame.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(small, ((side - nw) // 2, (side - nh) // 2))
    return canvas


def resample(frames, durs, fps):
    """Pick frames on a uniform grid. If the source is longer than MAX_MS the
    whole animation is time-compressed into MAX_MS (nothing is cut off)."""
    total = sum(durs)
    out_total = min(total, MAX_MS)
    factor = total / out_total
    dt0 = max(1, int(1000 / fps))
    n = max(2, round(out_total / dt0))
    dt = max(1, out_total // n)  # n*dt <= out_total <= MAX_MS and spans the whole source
    ends, acc = [], 0
    for d in durs:
        acc += d
        ends.append(acc)
    idx, j = [], 0
    for k in range(n):
        t = k * dt * factor
        while j < len(ends) - 1 and ends[j] <= t:
            j += 1
        idx.append(j)
    return [frames[i] for i in idx], [dt] * n


def quantize(im, colors):
    # Quantize but keep truecolor RGBA storage (palette APNG is flaky on iOS).
    q = im.quantize(colors=colors, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    return q.convert("RGBA")


def encode(canvases, durs, level=9):
    buf = io.BytesIO()
    if durs is None:
        canvases[0].save(buf, "PNG", optimize=True)
    else:
        canvases[0].save(buf, "PNG", save_all=True, append_images=canvases[1:],
                         duration=durs, loop=0, disposal=1, blend=0, compress_level=level)
    return buf.getvalue()


MIN_SMOOTH_FPS = 8
CFAC = {None: 1.0, 128: 0.65, 64: 0.5, 32: 0.4}  # rough relative size of a palette-reduced frame


def attempt_tiers(animated, eff_fps):
    """(scale, fps, colors) candidates ordered by estimated size, largest (= best quality) first, so the
    first one that fits uses the byte budget best. Tier 1 keeps motion smooth (>= MIN_SMOOTH_FPS);
    lower frame rates are a last resort (tier 2)."""
    cost = lambda t: t[0] ** 2 * max(t[1], 1) * CFAC[t[2]]
    if not animated:
        c = [(sc, 0, co) for sc in SCALES for co in (None, *QUANT)]
        return [sorted(c, key=cost, reverse=True)]
    fps_list = [f for f in FPS_LADDER if f <= eff_fps + 0.5] or [FPS_LADDER[-1]]
    floor = min(MIN_SMOOTH_FPS, fps_list[0])
    smooth = [f for f in fps_list if f >= floor]
    low = [f for f in fps_list if f < floor]
    t1 = sorted(((sc, f, co) for sc in SCALES for f in smooth for co in (None, *QUANT)), key=cost, reverse=True)
    t2 = sorted(((sc, f, co) for sc in SCALES for f in low for co in (None, *QUANT)), key=cost, reverse=True)
    return [t for t in (t1, t2) if t]  # searched separately: size is only monotone WITHIN a tier


def convert_sticker(data, cap=MAX_BYTES):
    """-> (png_bytes, info dict). Raises ConvertError if it cannot fit.

    Smooth candidates (>= MIN_SMOOTH_FPS) are searched first and on their own; low frame rates are only
    tried when no smooth candidate fits (bisecting one list that mixed both tiers landed in the low tier
    and skipped smooth candidates that fit, giving 2-5 fps stickers)."""
    frames, durs = load_frames(data)
    animated = len(frames) > 1
    total = sum(durs)
    eff_fps = len(frames) / (min(total, MAX_MS) / 1000)
    err = None
    for cands in attempt_tiers(animated, eff_fps):
        try:
            return _search(frames, durs, animated, total, cands, cap)
        except ConvertError as e:
            err = e
    raise err


def _search(frames, durs, animated, total, cands, cap):
    """Best candidate of one tier.

    Candidates (scale, fps, colors) are ordered best quality first and file size is (nearly)
    monotone along that order, so the first one that fits is found by bisection with a fast
    zlib level, then refined with level 9 on its neighbours. Lossless 512x512 APNGs can be
    10 MB, so a linear scan (one slow encode per candidate) took minutes per sticker."""
    probe = {}  # (scale, colors) -> size of first frame alone (lower bound)
    memo = {}   # (index, level) -> (png|None, cv, dd)

    def ensure_probe(i):
        scale, _, colors = cands[i]
        pk = (scale, colors)
        if pk not in probe:
            c0 = fit_canvas(frames[0], scale)
            if colors:
                c0 = quantize(c0, colors)
            buf = io.BytesIO()
            c0.save(buf, "PNG", compress_level=6)
            probe[pk] = buf.tell()
        return probe[pk]

    def build(i, level):
        if (i, level) in memo:
            return memo[(i, level)]
        scale, fps, colors = cands[i]
        if ensure_probe(i) > cap * 1.15:  # a single frame already exceeds the cap
            memo[(i, level)] = (None, None, None)
            return memo[(i, level)]
        if animated:
            fr, dd = resample(frames, durs, fps)
        else:
            fr, dd = frames[:1], None
        cv = [fit_canvas(f, scale) for f in fr]
        if colors:
            cv = [quantize(c, colors) for c in cv]
        memo[(i, level)] = (encode(cv, dd, level), cv, dd)
        return memo[(i, level)]

    SLACK = 1.15  # level-4 sizes can exceed level-9 ones by this much; verify the real fit at level 9

    def fits(i, level=4):
        png = build(i, level)[0]
        return png is not None and len(png) <= (cap * SLACK if level == 4 else cap)

    def hopeless(i):
        """Cheap, optimistic lower bound (first-frame size x frames x 0.12): True = surely too big."""
        _, fps, _ = cands[i]
        nfr = max(2, round(min(total, MAX_MS) / 1000 * fps)) if animated else 1
        return ensure_probe(i) * nfr * 0.12 > cap * SLACK

    n = len(cands)
    if not fits(n - 1):
        smallest = build(n - 1, 4)[0]
        detail = f"smallest attempt {len(smallest)} bytes" if smallest else \
            f"even one frame at the smallest scale/palette is ~{min(probe.values())} bytes"
        raise ConvertError(f"cannot fit in {cap} bytes ({detail})")
    best = 0 if (not hopeless(0) and fits(0, 9)) else None  # common case: lossless full size already fits
    lo, hi = 0, n - 1
    while best is None and lo < hi:
        mid = (lo + hi) // 2
        if fits(mid):
            hi = mid
        else:
            lo = mid + 1
    # File size is only roughly monotone along the ladder (LANCZOS downscaling can even grow a file),
    # so scan from the best candidate: skip surely-too-big ones cheaply, verify the rest, keep the first that
    # fits at level 9. The scan runs to the end of the ladder, so a sticker that fits is never rejected.
    evals = 0
    for j in (range(n) if best is None else ()):
        if hopeless(j):
            continue
        if j < lo - 3:
            if evals >= 25:      # bound the work spent before the bisection point
                continue
            evals += 1
        if fits(j) and fits(j, 9):
            best = j
            break
    if best is None:
        smallest = build(n - 1, 9)[0] or build(n - 1, 4)[0]
        raise ConvertError(f"cannot fit in {cap} bytes (smallest attempt {len(smallest)} bytes)")
    png, cv, dd = build(best, 9)
    scale, fps, colors = cands[best]
    if animated and b"acTL" not in png[:200]:
        # Pillow merged identical sampled frames into one: it really is static.
        print("warn: sampled frames identical, written as static PNG", file=sys.stderr)
        animated, cv, dd = False, cv[:1], None
    return png, {"animated": animated, "frames": len(cv), "fps": fps or None,
                 "scale": scale, "colors": colors, "bytes": len(png),
                 "duration_ms": sum(dd) if dd else 0}


def _job(args):
    """Process-pool worker: never raises across the process boundary."""
    raw, cap = args
    try:
        return ("ok",) + convert_sticker(raw, cap)
    except ConvertError as ex:
        return ("err", str(ex))
    except Exception as ex:  # defensive: a single bad sticker must not abort the pack
        return ("err", f"unexpected {type(ex).__name__}: {ex}")


# ---------------------------------------------------------------- main
def is_single_emoji(v):
    """True if v is exactly one emoji: base + modifiers (VS16, skin tone, keycap, ZWJ sequences,
    tag sequences, flags). Approximation of one grapheme cluster, no external deps."""
    if not isinstance(v, str) or not v or len(v) > 32:
        return False
    cps = [ord(c) for c in v]
    def pictographic(c):
        return (0x1F300 <= c <= 0x1FAFF or 0x2600 <= c <= 0x27BF or 0x2B00 <= c <= 0x2BFF
                or 0x2190 <= c <= 0x21FF or 0x2300 <= c <= 0x23FF or c in (0x00A9, 0x00AE, 0x203C, 0x2049,
                0x2122, 0x2139, 0x24C2, 0x25AA, 0x25AB, 0x25B6, 0x25C0, 0x3030, 0x303D, 0x3297, 0x3299)
                or 0x25FB <= c <= 0x25FE or 0x1F000 <= c <= 0x1F2FF)
    ri = lambda c: 0x1F1E6 <= c <= 0x1F1FF
    mod = lambda c: c == 0xFE0F or 0x1F3FB <= c <= 0x1F3FF or 0xE0020 <= c <= 0xE007F or c == 0x20E3
    i = 0
    n = len(cps)
    if ri(cps[0]):                       # flag = two regional indicators
        return n == 2 and ri(cps[1])
    if cps[0] in range(0x30, 0x3A) or cps[0] in (0x23, 0x2A):  # keycap: [0-9#*] FE0F? 20E3
        return cps[1:] in ([0x20E3], [0xFE0F, 0x20E3])
    if not pictographic(cps[0]):
        return False
    i = 1
    while i < n:
        if mod(cps[i]):
            i += 1
        elif cps[i] == 0x200D and i + 1 < n and pictographic(cps[i + 1]):  # ZWJ joiner
            i += 2
        else:
            return False
    return True


def webp_exif_emojis(data):
    """Emojis from WhatsApp's EXIF JSON ({"emojis": [...]}) inside a WebP, if any. Untrusted input:
    bounded scan, never raises."""
    try:
        pos = 12
        while pos + 8 <= min(len(data), 4_000_000):
            typ, ln = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "little")
            if typ == b"EXIF" and ln <= 65536:
                text = data[pos + 8:pos + 8 + ln].decode("utf-8", "replace")
                dec, k = json.JSONDecoder(), text.find("{")
                for _ in range(32):  # a '{' byte can also appear inside the TIFF header; try each
                    if k < 0:
                        break
                    try:
                        j, _end = dec.raw_decode(text[k:])
                    except ValueError:
                        k = text.find("{", k + 1)
                        continue
                    if isinstance(j, dict):
                        em = j.get("emojis")
                        return [e for e in em if isinstance(e, str)] if isinstance(em, list) else []
                    k = text.find("{", k + 1)
                return []
            pos += 8 + ln + (ln & 1)
    except Exception:
        pass
    return []


def utf8_ok(v):
    try:
        v.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def clean_text(v, default, limit=128):
    return v.strip()[:limit] if isinstance(v, str) and v.strip() and utf8_ok(v) else default


def convert_pack(input_path, outdir, default_emoji="\U0001F600", title=None, author=None,
                 cap=MAX_BYTES, emoji_map=None, progress=None):
    """progress(done, total): called after each sticker is converted (for a progress bar)."""
    if not (isinstance(default_emoji, str) and is_single_emoji(default_emoji) and utf8_ok(default_emoji)):
        default_emoji = "\U0001F600"  # a typo like "hola" must never reach the manifest
    src = Source(input_path)
    meta = src.meta()
    entries = meta["stickers"]
    if not entries:
        raise ConvertError("meta.json lists no stickers")
    if len(entries) > MAX_STICKERS:
        raise ConvertError(f"{len(entries)} stickers listed; Signal allows {MAX_STICKERS}")
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    manifest_st, report, failures = [], [], []
    # Phase 1: validate + read every listed sticker (cheap, sequential, untrusted input).
    jobs = []  # (pos, entry, name, raw | None, error | None)
    for pos, e in enumerate(entries, 1):
        name = e.get("file") if isinstance(e, dict) else None
        try:
            if not isinstance(name, str) or not NAME_RE.match(name):
                raise ConvertError(f"invalid sticker path {name!r}")
            jobs.append((pos, e, name, src.read(name, MAX_WEBP_BYTES), None))
        except ConvertError as ex:
            jobs.append((pos, e, name, None, str(ex)))
    # Phase 2: the slow part (APNG fitting), one process per sticker.
    todo = [(raw, cap) for (_, _, _, raw, err) in jobs if err is None]
    try:
        workers = max(1, min(int(os.environ.get("W2S_JOBS", "4")), len(todo)))
    except ValueError:
        raise ConvertError("W2S_JOBS must be an integer")
    if workers > 1 and len(todo) >= 3:
        results = []
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_job, t) for t in todo]
            for t, f in zip(todo, futs):
                try:
                    results.append(f.result())
                except BrokenProcessPool:
                    results.append(None)  # a worker died (e.g. OOM): the whole pool broke, retry below
                if progress:
                    progress(len(results), len(todo))
        for i, r in enumerate(results):
            if r is None:  # isolated retry: only a sticker that kills its own worker is lost
                try:
                    with ProcessPoolExecutor(max_workers=1) as solo:
                        results[i] = solo.submit(_job, todo[i]).result()
                except BrokenProcessPool:
                    results[i] = ("err", "worker process died (out of memory?)")
        results = iter(results)
    else:
        done = []
        for t in todo:
            done.append(_job(t))
            if progress:
                progress(len(done), len(todo))
        results = iter(done)
    for pos, e, name, raw, err in jobs:
        if err is None:
            res = next(results)
            if res[0] == "err":
                err = res[1]
            else:
                png, info = res[1], res[2]
        if err is not None:
            failures.append((name, err))
            print(f"FAIL {name}: {err}", file=sys.stderr)
            continue
        fname = f"{len(manifest_st) + 1:03d}.png"
        emoji = e.get("emoji")
        if emoji_map:
            # keys: output number as printed by label_sheet.py ("003"), or the source name/basename
            for key in (Path(fname).stem, name, Path(name).name):
                mv = emoji_map.get(key)
                if isinstance(mv, str) and is_single_emoji(mv.strip()):
                    emoji = mv.strip()
                    break
        emoji = emoji.strip() if isinstance(emoji, str) else emoji
        if not is_single_emoji(emoji):  # no usable emoji from map/meta.json -> WhatsApp's own EXIF, if present
            emoji = next((x for x in webp_exif_emojis(raw) if is_single_emoji(x)), emoji)
        emoji = emoji if is_single_emoji(emoji) and utf8_ok(emoji) else default_emoji
        (out / fname).write_bytes(png)
        manifest_st.append({"file": fname, "emoji": emoji, "contentType": "image/png"})
        report.append({"file": fname, "source": name, **info})
        print(f"ok   {name} -> {fname} {info}")
    manifest = {"title": clean_text(title, None) or clean_text(meta.get("title"), "Sticker pack"),
                "author": clean_text(author, None) or clean_text(meta.get("author"), "unknown"),
                "stickers": manifest_st}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
    (out / "report.json").write_text(json.dumps(report, indent=2), "utf-8")
    return manifest, report, failures


def _load_emoji_map(path):
    if not path:
        return None
    try:
        m = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError) as ex:
        print(f"error: cannot read --emoji-map: {ex}", file=sys.stderr)
        raise SystemExit(2)
    if not isinstance(m, dict):
        print("error: --emoji-map must be a JSON object", file=sys.stderr)
        raise SystemExit(2)
    return {str(k): v for k, v in m.items() if isinstance(v, str)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input")
    ap.add_argument("outdir")
    ap.add_argument("--default-emoji", default="\U0001F600")
    ap.add_argument("--title")
    ap.add_argument("--author")
    ap.add_argument("--emoji-map", help="JSON {\"001\": \"😀\", ...} keyed by OUTPUT number (as printed by label_sheet.py) or source file name; overrides meta.json")
    a = ap.parse_args(argv)
    od = Path(a.outdir)
    if od.exists() and (not od.is_dir() or any(od.glob("*.png"))):
        print(f"error: output '{od}' is a file or already holds PNGs; pick an empty/new folder", file=sys.stderr)
        return 2
    try:
        m, _, fails = convert_pack(a.input, a.outdir, a.default_emoji, a.title, a.author, emoji_map=_load_emoji_map(a.emoji_map))
    except (ConvertError, OSError) as ex:
        print(f"error: {ex}", file=sys.stderr)
        return 2
    print(f"{len(m['stickers'])} converted, {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
