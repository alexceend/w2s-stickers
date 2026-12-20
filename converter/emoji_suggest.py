#!/usr/bin/env python3
"""Suggest one emoji per sticker with a tiny local CLIP model (zero-shot, ONNX, CPU). Nothing leaves your machine
(the only network use is the optional one-off model download).

  python3 emoji_suggest.py OUTDIR emojis.json [--model-dir DIR] [--download] [--top 3] [--apply]

OUTDIR is a converted pack (NNN.png). Writes {"001": "😺", ...} usable with `w2s_convert.py --emoji-map`, and
prints the top candidates with scores so doubtful ones can be corrected by hand. With --apply the suggestions are also
written into OUTDIR/manifest.json (this is what `signal-cli uploadStickerPack` reads, so no emoji is picked by hand). Needs: onnxruntime, tokenizers,
numpy, Pillow (see requirements-emoji.txt). Model: Xenova/clip-vit-base-patch32 (quantized ONNX, ~155 MB)."""
import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from emoji_labels import LABELS

REPO = "Xenova/clip-vit-base-patch32"
FILES = ["onnx/vision_model_quantized.onnx", "onnx/text_model_quantized.onnx", "tokenizer.json"]
# Pinned: the exact commit of the Hugging Face repo (MIT license) and the SHA-256 of each file. onnxruntime runs
# whatever graph it is given, so nothing is loaded unless it matches these hashes.
REVISION = "6b7c523703ae26e39be4b03774966f8571c7f523"
SHA256 = {
    "onnx/vision_model_quantized.onnx": "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299",
    "onnx/text_model_quantized.onnx": "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a",
    "tokenizer.json": "f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd",
}
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)
TEMPLATE = "a sticker of {}"


def default_model_dir():
    return Path(os.environ.get("W2S_CLIP_DIR", Path.home() / ".cache" / "w2s-stickers" / "clip"))


def _sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(model_dir, log=print, progress=None):
    """Fetch the pinned model files (standard library only). Every file is checked against its SHA-256 before use."""
    import shutil
    import urllib.request
    model_dir = Path(model_dir)
    for f in FILES:
        dest = model_dir / f
        if dest.exists() and _sha256(dest) == SHA256[f]:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        log(f"Descargando {f} …")
        req = urllib.request.Request(f"https://huggingface.co/{REPO}/resolve/{REVISION}/{f}", headers={"User-Agent": "w2s-stickers"})
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as fh:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
                got += len(chunk)
                if progress:
                    progress(f, got, total)
        if _sha256(tmp) != SHA256[f]:
            tmp.unlink()
            raise RuntimeError(f"{f}: SHA-256 does not match the pinned value; download discarded")
        tmp.replace(dest)


def verify(model_dir):
    import hashlib
    for f in FILES:
        h = hashlib.sha256()
        with open(model_dir / f, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != SHA256[f]:
            raise SystemExit(f"error: {model_dir / f} does not match the pinned SHA-256; delete it and use --download")


def load(model_dir):
    import onnxruntime as ort
    from tokenizers import Tokenizer
    missing = [f for f in FILES if not (model_dir / f).exists()]
    if missing:
        raise SystemExit(f"error: model files missing in {model_dir}: {missing}\n       run again with --download")
    verify(model_dir)
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    prov = ["CPUExecutionProvider"]
    vis = ort.InferenceSession(str(model_dir / FILES[0]), opts, providers=prov)
    txt = ort.InferenceSession(str(model_dir / FILES[1]), opts, providers=prov)
    tok = Tokenizer.from_file(str(model_dir / FILES[2]))
    return vis, txt, tok


def _norm(x):
    return x / np.linalg.norm(x, axis=-1, keepdims=True)


def text_embeddings(txt, tok, model_dir):
    """Embeddings of the emoji vocabulary, cached next to the model (depends only on LABELS + TEMPLATE)."""
    cache = model_dir / "emoji_text_embeds.npz"
    key = json.dumps([TEMPLATE, sorted(LABELS.items())], ensure_ascii=False)
    if cache.exists():
        z = np.load(cache, allow_pickle=False)
        if str(z["key"]) == key:
            return list(z["emojis"]), z["emb"]
    emojis = list(LABELS)
    ids = []
    for e in emojis:
        enc = tok.encode(TEMPLATE.format(LABELS[e]))
        ids.append(enc.ids[:77])
    width = max(map(len, ids))
    # CLIP pools at the end-of-text token (the highest id); padding with 0 after it is masked by causality.
    arr = np.array([i + [0] * (width - len(i)) for i in ids], np.int64)
    emb = np.concatenate([txt.run(None, {"input_ids": arr[i:i + 32]})[0] for i in range(0, len(arr), 32)])
    emb = _norm(emb.astype(np.float32))
    np.savez(cache, emojis=np.array(emojis), emb=emb, key=np.array(key))
    return emojis, emb


def representative_frame(path):
    im = Image.open(path)
    n = getattr(im, "n_frames", 1)
    im.seek(n // 2)  # middle frame: first frames are often partial/blank
    rgba = im.convert("RGBA")
    bg = Image.new("RGBA", rgba.size, (128, 128, 128, 255))  # neutral gray behind transparency
    return Image.alpha_composite(bg, rgba).convert("RGB")


def preprocess(img):
    w, h = img.size
    r = 224 / min(w, h)
    img = img.resize((max(224, round(w * r)), max(224, round(h * r))), Image.BICUBIC)
    w, h = img.size
    l, t = (w - 224) // 2, (h - 224) // 2
    a = np.asarray(img.crop((l, t, l + 224, t + 224)), np.float32) / 255.0
    return ((a - MEAN) / STD).transpose(2, 0, 1)[None]


def suggest(outdir, model_dir, top=3):
    vis, txt, tok = load(model_dir)
    emojis, temb = text_embeddings(txt, tok, model_dir)
    res = {}
    for f in sorted(Path(outdir).glob("[0-9][0-9][0-9].png")):
        iemb = _norm(vis.run(None, {"pixel_values": preprocess(representative_frame(f))})[0].astype(np.float32))
        logits = 100.0 * iemb @ temb.T
        p = np.exp(logits - logits.max()); p /= p.sum()
        idx = np.argsort(-p[0])[:top]
        res[f.stem] = [(emojis[i], float(p[0][i])) for i in idx]
    return res


def apply_to_manifest(outdir, res, only_if=None):
    """Write suggested emojis into OUTDIR/manifest.json. only_if: replace just the entries whose current emoji equals it
    (so emojis that came from the source pack are kept). Returns how many were written."""
    mp = Path(outdir) / "manifest.json"
    man = json.loads(mp.read_text("utf-8"))
    n = 0
    for st in man["stickers"]:
        key = Path(st.get("file", "")).stem
        if key in res and (only_if is None or st.get("emoji") in (None, "", only_if)):
            st["emoji"] = res[key][0][0]
            n += 1
    mp.write_text(json.dumps(man, ensure_ascii=False, indent=2) + "\n", "utf-8")
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("outdir")
    ap.add_argument("dest")
    ap.add_argument("--model-dir", type=Path, default=default_model_dir())
    ap.add_argument("--download", action="store_true", help="fetch the model (~155 MB) if missing")
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--apply", action="store_true", help="also write the emojis into OUTDIR/manifest.json")
    a = ap.parse_args()
    if a.download:
        try:
            download(a.model_dir)
        except (OSError, RuntimeError) as e:
            raise SystemExit(f"error: could not download the model: {e}")
    res = suggest(a.outdir, a.model_dir, a.top)
    if not res:
        raise SystemExit(f"error: no NNN.png files in {a.outdir}")
    Path(a.dest).write_text(json.dumps({k: v[0][0] for k, v in res.items()}, ensure_ascii=False, indent=1), "utf-8")
    for k, v in res.items():
        print(k, "  ".join(f"{e} {p:.0%}" for e, p in v))
    print(f"{len(res)} stickers -> {a.dest}")
    if a.apply:
        print(f"{apply_to_manifest(a.outdir, res)} emojis written to {Path(a.outdir) / 'manifest.json'}")


if __name__ == "__main__":
    main()
