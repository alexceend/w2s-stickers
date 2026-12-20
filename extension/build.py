"""Assemble the browser add-on from extension/shared (the code) + extension/<target>/manifest.json.

    python3 extension/build.py firefox <version> <out_dir>
    python3 extension/build.py chrome  <version> <out_dir>      (Chrome, Edge, Brave, Chromium: Manifest V3)

Writes the unpacked add-on to <out_dir> and a <out_dir>.zip next to it. The two browsers share every
line of code; only the manifest differs. Load <out_dir> as a temporary/unpacked add-on while developing.
"""
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHARED = HERE / "shared"
FILES = ["lib.js", "content.js", "background.js"]
TARGETS = ("firefox", "chrome")


def build(target, version, out):
    if target not in TARGETS:
        raise SystemExit(f"target must be one of {TARGETS}")
    if not re.fullmatch(r"\d{1,5}(\.\d{1,5}){0,3}", str(version)):
        raise SystemExit(f"version must be 1-4 dot-separated integers (e.g. 0.1.5), not {version!r}")
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for f in FILES:
        shutil.copy2(SHARED / f, out / f)
    shutil.copytree(SHARED / "icons", out / "icons")
    m = json.loads((HERE / target / "manifest.json").read_text(encoding="utf-8"))
    m["version"] = version
    (out / "manifest.json").write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    zp = out.parent / (out.name + ".zip")
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(out.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(out).as_posix())
    return zp


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    print(build(*sys.argv[1:]))
