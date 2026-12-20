"""Generate WebP fixtures with Pillow and write a w2s capture dir."""
import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw


def _save(frames, path, dur, **kw):
    if len(frames) == 1:
        frames[0].save(path, "WEBP", lossless=True)
    else:
        frames[0].save(path, "WEBP", save_all=True, append_images=frames[1:],
                       duration=dur, loop=0, **kw)


def animated_5s(path):
    fr = []
    for i in range(50):
        im = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        x = 40 + i * 8
        d.ellipse((x, 200, x + 100, 300), fill=(255, 80 + i * 3, 50, 255))
        fr.append(im)
    _save(fr, path, 100, lossless=True)


def noisy(path):
    rnd = random.Random(1)
    fr = []
    for _ in range(24):
        data = bytes(rnd.randrange(256) for _ in range(256 * 256 * 4))
        fr.append(Image.frombytes("RGBA", (256, 256), data))
    _save(fr, path, 80, quality=90)


def non_square(path):
    fr = []
    for i in range(10):
        im = Image.new("RGBA", (400, 200), (0, 0, 0, 0))
        ImageDraw.Draw(im).rectangle((i * 30, 20, i * 30 + 60, 180), fill=(20, 200, 90, 255))
        fr.append(im)
    _save(fr, path, 120, lossless=True)


def static(path):
    im = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    ImageDraw.Draw(im).ellipse((50, 50, 460, 460), fill=(30, 60, 220, 255))
    _save([im], path, 0)


FIXTURES = {"001": animated_5s, "002": noisy, "003": non_square, "004": static}


def make_pack(root):
    root = Path(root)
    (root / "stickers").mkdir(parents=True, exist_ok=True)
    stickers = []
    for k, fn in FIXTURES.items():
        fn(root / "stickers" / f"{k}.webp")
        stickers.append({"file": f"stickers/{k}.webp", "emoji": None if k == "004" else "\U0001F44D",
                         "animated": k != "004"})
    (root / "meta.json").write_text(json.dumps({"title": "Test", "author": "me", "stickers": stickers}))
    return root


if __name__ == "__main__":
    make_pack(sys.argv[1])
