"""Remember the packs this app uploaded, so the same stickers are not uploaded twice (a Signal pack can never be deleted).

The file holds install links (secrets for anyone who has them): it lives in the user's config folder, never in an
output folder. Duplicates are detected by the SHA-256 of every *source* sticker (the WebP bytes from the ZIP),
which survives re-exports and re-conversions with other settings.
"""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path


def config_dir():
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "w2s-stickers"


def _file(path=None):
    return Path(path) if path else config_dir() / "history.json"


def load(path=None):
    try:
        d = json.loads(_file(path).read_text("utf-8"))
        if isinstance(d, dict) and isinstance(d.get("packs"), list):
            # tolerate a hand-edited or damaged file: only dict entries, and the flag always present
            return {"first_run_done": bool(d.get("first_run_done")), "packs": [p for p in d["packs"] if isinstance(p, dict)]}
    except (OSError, ValueError):
        pass
    return {"first_run_done": False, "packs": []}


def save(data, path=None):
    f = _file(path)
    f.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix=".history-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, f)


def source_hashes(zip_path):
    """SHA-256 of every sticker listed in the ZIP's meta.json (sorted list). Raises on an unreadable ZIP."""
    import w2s_convert as c
    src = c.Source(zip_path)
    out = []
    for e in src.meta()["stickers"]:
        name = e.get("file") if isinstance(e, dict) else None
        if isinstance(name, str) and c.NAME_RE.match(name):
            try:
                out.append(hashlib.sha256(src.read(name, c.MAX_WEBP_BYTES)).hexdigest())
            except c.ConvertError:
                pass
    return sorted(set(out))


def overlaps(hashes, path=None):
    """[(entry, how_many_of_these_stickers_it_already_has)], best match first."""
    mine = set(hashes)
    res = []
    for p in load(path)["packs"]:
        n = len(mine & set(p.get("hashes", [])))
        if n:
            res.append((p, n))
    return sorted(res, key=lambda t: -t[1])


def add(entry, path=None):
    data = load(path)
    entry = dict(entry)
    entry.setdefault("date", time.strftime("%Y-%m-%d %H:%M"))
    data["packs"].insert(0, entry)
    save(data, path)


def update(pack_id, path=None, **fields):
    data = load(path)
    for p in data["packs"]:
        if p.get("pack_id") == pack_id:
            p.update(fields)
    save(data, path)


def mark_first_run_done(path=None):
    data = load(path)
    data["first_run_done"] = True
    save(data, path)
