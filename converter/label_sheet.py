#!/usr/bin/env python3
"""Make a numbered contact sheet of a converted pack so each sticker can be given an emoji:
   python3 label_sheet.py OUTDIR sheet.png   (then write emojis.json {"001":"😀",...}
   and run w2s_convert.py ... --emoji-map emojis.json)."""
import sys
from pathlib import Path
from PIL import Image, ImageDraw

def main(outdir, dest, cell=160, cols=6):
    files = sorted(Path(outdir).glob("[0-9][0-9][0-9].png"))
    if not files:
        raise SystemExit(f"error: no NNN.png files in {outdir}")
    rows = max(1, -(-len(files) // cols))
    sheet = Image.new("RGBA", (cols * cell, rows * (cell + 18)), (60, 60, 70, 255))
    d = ImageDraw.Draw(sheet)
    for i, f in enumerate(files):
        im = Image.open(f).convert("RGBA")  # first frame for APNG
        im.thumbnail((cell - 8, cell - 8))
        x, y = (i % cols) * cell, (i // cols) * (cell + 18)
        sheet.alpha_composite(im, (x + (cell - im.width) // 2, y + 18 + (cell - im.height) // 2))
        d.text((x + 6, y + 3), f.stem, fill=(255, 255, 255, 255))
    sheet.convert("RGB").save(dest)
    print(f"{len(files)} stickers -> {dest}")

if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
