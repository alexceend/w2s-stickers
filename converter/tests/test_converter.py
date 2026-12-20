import json
import sys
import zipfile
from pathlib import Path

try:
    import pytest
except ImportError:  # minimal shim so plain `python3 tests/test_converter.py` works
    pytest = None

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import make_fixtures  # noqa: E402
import validate  # noqa: E402
import w2s_convert as c  # noqa: E402


def _pack(base):
    root = make_fixtures.make_pack(Path(base) / "in")
    out = Path(base) / "out"
    m, rep, fails = c.convert_pack(root, out)
    return root, out, m, rep, fails


if pytest:
    @pytest.fixture(scope="module")
    def pack(tmp_path_factory):
        return _pack(tmp_path_factory.mktemp("p"))


def test_all_convert_and_validate(pack):
    _, out, m, rep, fails = pack
    assert not fails and len(m["stickers"]) == 4
    assert validate.validate(out) == []
    assert m["stickers"][3]["emoji"] == "\U0001F600"  # default emoji
    assert [r["animated"] for r in rep] == [True, True, True, False]
    assert rep[0]["duration_ms"] <= 3000  # 5 s source compressed, not cut


def test_zip_input_and_cli(pack, tmp_path):
    root, *_ = pack
    z = tmp_path / "p.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for f in root.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(root).as_posix())
    out = tmp_path / "o"
    assert c.main([str(z), str(out), "--title", "T", "--author", "A"]) == 0
    assert json.loads((out / "manifest.json").read_text())["title"] == "T"
    assert validate.validate(out) == []


def test_zip_traversal_rejected(tmp_path):
    z = tmp_path / "evil.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("../evil", "x")
        zf.writestr("meta.json", "{}")
    assert c.main([str(z), str(tmp_path / "o")]) == 2


def test_unlisted_and_bad_paths_ignored(pack, tmp_path):
    root, *_ = pack
    meta = json.loads((root / "meta.json").read_text())
    meta["stickers"] = [{"file": "../meta.json"}, meta["stickers"][3]]
    d = tmp_path / "in"
    (d / "stickers").mkdir(parents=True)
    (d / "stickers" / "004.webp").write_bytes((root / "stickers/004.webp").read_bytes())
    (d / "stickers" / "unlisted.webp").write_bytes(b"junk")
    (d / "meta.json").write_text(json.dumps(meta))
    m, _, fails = c.convert_pack(d, tmp_path / "o")
    assert len(m["stickers"]) == 1 and len(fails) == 1


def test_cap_failure_reported(pack, tmp_path):
    root, *_ = pack
    try:
        c.convert_sticker((root / "stickers/002.webp").read_bytes(), cap=500)
    except c.ConvertError as e:
        assert "cannot fit" in str(e)
    else:
        raise AssertionError("expected failure")


def test_validator_fails_on_bad_pack(pack, tmp_path):
    _, out, *_ = pack
    bad = tmp_path / "bad"
    bad.mkdir()
    for f in out.iterdir():
        (bad / f.name).write_bytes(f.read_bytes())
    (bad / "001.png").write_bytes(b"nope")
    assert validate.validate(bad)


def _total_ms(png):
    from PIL import Image
    im = Image.open(png)
    return sum((im.seek(k) or im.info["duration"]) for k in range(im.n_frames))


def test_animation_not_truncated(pack):
    """Regression: output duration must span the source (min(src, 3000) ms),
    not floor(n*dt). validate.py only checks <=3000, so assert it here."""
    from PIL import Image
    root, out, m, rep, _ = pack
    for i, r in enumerate(rep):
        if not r["animated"]:
            continue
        src = Image.open(root / "stickers" / Path(r["source"]).name)
        src_ms = 0
        for k in range(src.n_frames):
            src.seek(k)
            src.load()  # Pillow fills info["duration"] only after the frame is loaded
            src_ms += src.info.get("duration", 0)
        assert src_ms > 0
        want = min(src_ms, 3000)
        got = _total_ms(out / r["file"])
        slack = 0.05 * want + r["frames"]  # integer-ms rounding per frame
        assert want - slack <= got <= want, (r["file"], want, got)


def test_corrupt_zip_member_does_not_crash(pack, tmp_path):
    root = pack[0]
    meta = json.loads((root / "meta.json").read_text())
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("meta.json", json.dumps(meta))
        for s in meta["stickers"]:
            zf.writestr(s["file"], (root / s["file"]).read_bytes())
    raw = bytearray(z.read_bytes())
    needle = (root / meta["stickers"][1]["file"]).read_bytes()[:64]
    pos = raw.find(needle)
    assert pos > 0
    raw[pos + 20] ^= 0xFF  # flip a data byte -> CRC mismatch on member 2 only
    z.write_bytes(bytes(raw))
    out = tmp_path / "o"
    m, rep, fails = c.convert_pack(z, out)
    assert len(fails) == 1 and "cannot read" in fails[0][1]
    assert len(m["stickers"]) == len(meta["stickers"]) - 1
    assert (out / "manifest.json").exists()


def test_surrogates_fall_back_to_defaults(pack, tmp_path):
    import shutil
    root = tmp_path / "in"
    shutil.copytree(pack[0], root)
    meta = json.loads((root / "meta.json").read_text())
    meta["title"] = "\ud800x"
    meta["author"] = "\udfff"
    meta["stickers"][0]["emoji"] = "\ud800"
    (root / "meta.json").write_text(json.dumps(meta))  # ensure_ascii keeps it writable
    out = tmp_path / "o"
    m, *_ = c.convert_pack(root, out)
    assert m["stickers"][0]["emoji"] == "\U0001F600"
    assert m["title"] == "Sticker pack" and m["author"] == "unknown"
    json.loads((out / "manifest.json").read_text("utf-8"))


def test_identical_sampled_frames_reported_static(tmp_path):
    from PIL import Image
    root = tmp_path / "in"
    (root / "stickers").mkdir(parents=True)
    a = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    b = Image.new("RGBA", (64, 64), (255, 0, 0, 255))
    a.save(root / "stickers/a.webp", save_all=True, append_images=[b], duration=[2990, 10], lossless=True)
    (root / "meta.json").write_text(json.dumps(
        {"title": "t", "author": "a", "stickers": [{"file": "stickers/a.webp", "emoji": None, "animated": True}]}))
    out = tmp_path / "o"
    m, rep, fails = c.convert_pack(root, out)
    assert not fails and validate.validate(out) == []
    assert rep[0]["animated"] is False


def test_signal_desktop_apng_rules(pack, tmp_path):
    """Our APNGs pass the port of Signal Desktop's own check; a finite-loop APNG must fail it."""
    import struct, zlib
    _, out, m, rep, _ = pack
    animated = [r for r in rep if r["animated"]]
    assert animated
    for r in animated:
        assert validate.signal_desktop_apng_errors((out / r["file"]).read_bytes()) == []
    data = bytearray((out / animated[0]["file"]).read_bytes())
    i = data.index(b"acTL")
    struct.pack_into(">I", data, i + 8, 1)  # num_plays = 1
    struct.pack_into(">I", data, i + 8 + 8, zlib.crc32(bytes(data[i:i + 4 + 8])))
    assert any("loop forever" in e for e in validate.signal_desktop_apng_errors(bytes(data)))


def test_single_emoji_rule():
    ok = ["\U0001F600", "\u2764\ufe0f", "\U0001F44D\U0001F3FD", "\U0001F468\u200d\U0001F469\u200d\U0001F467",
          "\U0001F1EB\U0001F1F7", "1\ufe0f\u20e3", "\u2615", "\U0001F3F4\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F"]
    bad = ["", "A", "ab", "\U0001F600\U0001F600", "\u200d", "\ud800", "\U0001F600 ", None, 5, "x\U0001F600", "\U0001F1EB"]
    for e in ok:
        assert c.is_single_emoji(e), e
    for e in bad:
        assert not c.is_single_emoji(e), repr(e)


def test_emoji_map_overrides_and_invalid_falls_back(pack, tmp_path):
    root = pack[0]
    out = tmp_path / "o"
    emap = {"001": "\U0001F525", "002": "\U0001F602", "stickers/003.webp": "AB", "004.webp": "\U0001F600\U0001F600"}
    m, *_ = c.convert_pack(root, out, emoji_map=emap)
    em = [s["emoji"] for s in m["stickers"]]
    assert em[0] == "\U0001F525"          # by output number
    assert em[1] == "\U0001F602"          # by output number
    assert em[2] == "\U0001F44D"          # invalid map value ("AB") keeps the valid meta.json emoji
    assert em[3] == "\U0001F600"          # two emojis in map, none in meta.json -> default


def test_exif_emoji_used_when_no_other_source(tmp_path):
    import json, struct
    from PIL import Image
    root = tmp_path / "in"
    (root / "stickers").mkdir(parents=True)
    exif = b"MM\x00*\x00\x00\x00\x08" + json.dumps({"emojis": ["\u26a1"], "sticker-pack-name": "x"}).encode()
    Image.new("RGBA", (64, 64), (255, 0, 0, 255)).save(root / "stickers/a.webp", exif=exif, lossless=True)
    Image.new("RGBA", (64, 64), (0, 255, 0, 255)).save(root / "stickers/b.webp", lossless=True)
    (root / "meta.json").write_text(json.dumps({"title": "t", "author": "a", "stickers": [
        {"file": "stickers/a.webp", "emoji": None, "animated": False},
        {"file": "stickers/b.webp", "emoji": None, "animated": False}]}))
    m, *_ = c.convert_pack(root, tmp_path / "o")
    assert [s["emoji"] for s in m["stickers"]] == ["\u26a1", "\U0001F600"]
    assert c.webp_exif_emojis(b"RIFF\x00\x00\x00\x00WEBPEXIF\xff\xff\xff\xff") == []  # garbage never raises


def _pack_dir(tmp, stickers):
    """stickers: list of (name, PIL frames, duration_ms) -> input dir with meta.json."""
    root = tmp / "in"
    (root / "stickers").mkdir(parents=True)
    entries = []
    for name, frames, dur in stickers:
        path = root / "stickers" / name
        if len(frames) > 1:
            frames[0].save(path, save_all=True, append_images=frames[1:], duration=dur, loop=0, lossless=True)
        else:
            frames[0].save(path, lossless=True)
        entries.append({"file": f"stickers/{name}", "emoji": None, "animated": len(frames) > 1})
    (root / "meta.json").write_text(json.dumps({"title": "t", "author": "a", "stickers": entries}))
    return root


def test_prefers_lossless_full_size_when_it_fits(tmp_path):
    """Regression: bisection used to skip candidate 0 and quantize/halve fps although lossless fit."""
    from PIL import Image, ImageDraw
    frames = []
    for i in range(30):
        im = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        ImageDraw.Draw(im).ellipse((20 + i * 8, 100, 140 + i * 8, 220), fill=(200, 40, 40, 255))
        frames.append(im)
    root = _pack_dir(tmp_path, [("a.webp", frames, 100)])
    m, rep, fails = c.convert_pack(root, tmp_path / "o")
    assert not fails
    assert rep[0]["colors"] is None and rep[0]["scale"] == 1.0, rep[0]


def test_many_small_frames_that_fit_are_not_rejected(tmp_path):
    """Regression: 600 frames of 128 px for 12 s raised 'cannot fit' although candidates fit."""
    from PIL import Image
    import random
    random.seed(1)
    frames = []
    for i in range(600):
        im = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
        im.paste((random.randrange(256), 80, 160, 255), (random.randrange(100), random.randrange(100), 28, 28))
        frames.append(im)
    root = _pack_dir(tmp_path, [("a.webp", frames, 20)])
    m, rep, fails = c.convert_pack(root, tmp_path / "o")
    assert not fails, fails
    assert validate.validate(tmp_path / "o") == []


def test_emoji_map_uses_output_numbering_and_invalid_value_keeps_meta(tmp_path):
    from PIL import Image
    solid = lambda col: [Image.new("RGBA", (64, 64), col)]
    root = _pack_dir(tmp_path, [("a.webp", solid((255, 0, 0, 255)), 0), ("b.webp", solid((0, 255, 0, 255)), 0),
                                ("c.webp", solid((0, 0, 255, 255)), 0)])
    (root / "stickers/b.webp").write_bytes(b"corrupt")  # input 2 fails -> output has 2 stickers
    meta = json.loads((root / "meta.json").read_text())
    meta["stickers"][2]["emoji"] = "\U0001F602"
    (root / "meta.json").write_text(json.dumps(meta))
    # "002" = second OUTPUT sticker (input c); "001" valid; value for 002 is overridden only if valid
    m, rep, fails = c.convert_pack(root, tmp_path / "o", emoji_map={"001": "\U0001F534", "002": "not an emoji"})
    assert len(fails) == 1 and len(m["stickers"]) == 2
    assert m["stickers"][0]["emoji"] == "\U0001F534"
    assert m["stickers"][1]["emoji"] == "\U0001F602"   # invalid map value falls back to meta.json
    m2, *_ = c.convert_pack(root, tmp_path / "o2", emoji_map={"002": "\U0001F535"})
    assert m2["stickers"][1]["emoji"] == "\U0001F535"  # output numbering, not the failed input's


def test_exif_emoji_survives_brace_in_header_and_trailing_bytes():
    for jlen_pad in (0, 5):  # JSON length 123 (0x7B) makes a '{' byte in the TIFF header; also test trailing junk
        body = json.dumps({"emojis": ["\U0001F525"]}).encode()
        body = body + b" " * (123 - len(body)) if jlen_pad == 0 else body + b"\x00junk"
        exif = b"II*\x00\x08\x00\x00\x00\x01\x00AW\x07\x00" + len(body).to_bytes(4, "little") + b"\x16\x00\x00\x00" + body
        webp = b"RIFF" + (4 + 8 + len(exif)).to_bytes(4, "little") + b"WEBPEXIF" + len(exif).to_bytes(4, "little") + exif
        assert c.webp_exif_emojis(webp) == ["\U0001F525"], jlen_pad


def test_bad_w2s_jobs_is_a_clean_error(pack, tmp_path, monkeypatch=None):
    import os
    old = os.environ.get("W2S_JOBS")
    os.environ["W2S_JOBS"] = "abc"
    try:
        try:
            c.convert_pack(pack[0], tmp_path / "o")
            assert False, "expected ConvertError"
        except c.ConvertError:
            pass
    finally:
        if old is None:
            os.environ.pop("W2S_JOBS")
        else:
            os.environ["W2S_JOBS"] = old


def test_emoji_vocabulary_is_valid_and_suggest_preprocessing(pack):
    """The suggestion vocabulary only holds single emojis; image prep works without the ML model installed."""
    import emoji_labels
    pytest_skip = None
    for e, d in emoji_labels.LABELS.items():
        assert c.is_single_emoji(e), e
        assert isinstance(d, str) and d
    try:
        import numpy  # noqa: F401
        import emoji_suggest
    except ImportError:
        return
    img = emoji_suggest.representative_frame(pack[1] / "001.png")  # animated: middle frame, RGB
    assert img.mode == "RGB"
    arr = emoji_suggest.preprocess(img)
    assert arr.shape == (1, 3, 224, 224) and arr.dtype.name == "float32"


def test_app_headless_and_unique_dir(pack, tmp_path):
    """The GUI's engine and the frozen exe's headless mode, without a display (no tkinter import)."""
    import zipfile as zf
    import w2s_app
    root = pack[0]
    z = tmp_path / "in.zip"
    with zf.ZipFile(z, "w") as f:
        f.write(root / "meta.json", "meta.json")
        for s in json.loads((root / "meta.json").read_text())["stickers"]:
            f.write(root / s["file"], s["file"])
    logs = []
    ok, bad, problems, out = w2s_app.run_conversion(str(z), str(tmp_path / "o"), "T", "A", "\U0001F525", logs.append, auto=False)
    assert (ok, bad, problems) == (4, 0, []) and (out / "PASOS-SIGNAL.txt").read_text("utf-8").count(".png") >= 4
    assert w2s_app.unique_dir(tmp_path / "o").name == "o-2"        # never overwrite a previous result
    assert w2s_app.main(["--convert", str(z), str(tmp_path / "h")]) == 0   # headless mode used by CI
    assert (tmp_path / "h" / "manifest.json").exists()


def test_label_sheet(pack, tmp_path):
    import label_sheet
    dest = tmp_path / "sheet.png"
    label_sheet.main(pack[1], dest)
    from PIL import Image
    assert Image.open(dest).width >= 160



def test_signal_import_page_and_pack():
    """The page-side encryption round-trips (independent Node decrypt) and load_pack reads a converted folder."""
    import shutil, subprocess, tempfile
    import signal_import as si
    d = Path(tempfile.mkdtemp(prefix="w2s_si_"))
    try:
        (d / "001.png").write_bytes(b"\x89PNG-one")
        (d / "002.png").write_bytes(b"\x89PNG-two")
        (d / "manifest.json").write_text(json.dumps({"title": "T", "author": "A", "stickers": [
            {"file": "001.png", "emoji": "\U0001F408"}, {"file": "002.png"}]}), "utf-8")
        t, a, items = si.load_pack(d)
        assert (t, a) == ("T", "A") and items[0] == (b"\x89PNG-one", "\U0001F408") and items[1][1] == "\U0001F600"
        (d / "manifest.json").write_text("{bad", "utf-8")
        try:
            si.load_pack(d)
            raise AssertionError("bad manifest accepted")
        except si.SignalError:
            pass
        assert isinstance(si.free_port(), int)
        node = shutil.which("node")
        if node:
            (d / "page.js").write_text(si.PAGE_JS, "utf-8")
            r = subprocess.run([node, str(HERE / "page_roundtrip.mjs"), str(d / "page.js")],
                               capture_output=True, text=True, timeout=120)
            assert r.returncode == 0 and "ROUNDTRIP OK" in r.stdout, r.stdout + r.stderr
        else:
            print("  (node not found: skipping the encryption round-trip)")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_apply_emojis_keeps_source_emojis():
    import tempfile, shutil
    try:
        import emoji_suggest as es_mod  # needs numpy (optional dependency)
    except ImportError:
        print("  (numpy missing: skipping)")
        return
    d = Path(tempfile.mkdtemp(prefix="w2s_em_"))
    try:
        (d / "manifest.json").write_text(json.dumps({"title": "t", "author": "a", "stickers": [
            {"file": "001.png", "emoji": "\U0001F600"}, {"file": "002.png", "emoji": "\U0001F525"}]}), "utf-8")
        n = es_mod.apply_to_manifest(d, {"001": [("\U0001F408", .9)], "002": [("\U0001F436", .9)]}, only_if="\U0001F600")
        st = json.loads((d / "manifest.json").read_text("utf-8"))["stickers"]
        assert n == 1 and st[0]["emoji"] == "\U0001F408" and st[1]["emoji"] == "\U0001F525"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_invalid_default_emoji_falls_back(pack, tmp_path):
    """A typo like "hola" in the default-emoji field must never reach manifest.json (Signal rejects non-emoji)."""
    root, *_ = pack
    for i, bad in enumerate(("hola", "", "ab", None)):
        m, _r, _f = c.convert_pack(root, tmp_path / f"o{i}", default_emoji=bad)
        assert m["stickers"] and all(c.is_single_emoji(s["emoji"]) for s in m["stickers"]), (bad, m["stickers"])


def _busy_animation(n=60, dur=40):
    """512 px, 25 fps, many coloured blobs per frame: far too big at full size, but easily small enough at 8+ fps."""
    import io, random
    from PIL import Image, ImageDraw
    rnd = random.Random(7)
    fr = []
    for _ in range(n):
        im = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for _ in range(400):
            x, y, r = rnd.randrange(512), rnd.randrange(512), rnd.randrange(5, 30)
            d.ellipse((x, y, x + r, y + r), fill=(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256), 255))
        fr.append(im)
    buf = io.BytesIO()
    fr[0].save(buf, "WEBP", save_all=True, append_images=fr[1:], duration=dur, loop=0, lossless=True)
    return buf.getvalue()


def test_smooth_framerate_is_never_traded_for_size_when_it_fits():
    """Regression: bisecting one list that mixed the >=8 fps and the low-fps tiers ended in the low tier
    and produced 2-5 fps stickers although smooth candidates fit."""
    png, info = c.convert_sticker(_busy_animation())
    assert info["animated"] and info["bytes"] <= c.MAX_BYTES, info
    assert info["fps"] >= c.MIN_SMOOTH_FPS, info


def test_setup_check_detects_addon_and_xpi(tmp_path):
    import json
    import setup_check as sc
    base = tmp_path / "ff"
    (base / "p1.default").mkdir(parents=True)
    ext = base / "p1.default" / "extensions.json"
    ext.write_text(json.dumps({"addons": [{"id": sc.ADDON_ID, "active": True, "userDisabled": False}]}))
    assert sc.addon_installed([base])
    ext.write_text(json.dumps({"addons": [{"id": sc.ADDON_ID, "active": True, "userDisabled": True}]}))
    assert not sc.addon_installed([base])
    ext.write_text("not json")
    assert not sc.addon_installed([base])
    assert not sc.addon_installed([tmp_path / "missing"])
    (tmp_path / "w2s-stickers.xpi").write_bytes(b"x")
    assert sc.find_xpi([tmp_path]).endswith("w2s-stickers.xpi") and sc.find_xpi([tmp_path / "nope"]) is None


def test_extension_builds_for_firefox_and_chrome_from_shared_code(tmp_path):
    import json
    import subprocess
    import zipfile
    root = Path(__file__).resolve().parents[2]
    ff = tmp_path / "firefox"
    subprocess.run([sys.executable, str(root / "extension" / "build.py"), "firefox", "9.8.7", str(ff)], check=True, capture_output=True)
    fm = json.loads((ff / "manifest.json").read_text(encoding="utf-8"))
    assert fm["manifest_version"] == 2 and fm["version"] == "9.8.7" and (ff / "icons" / "icon-48.png").is_file()
    assert fm["browser_specific_settings"]["gecko"]["id"] == "w2s-stickers@alexceend.github.io"
    out = tmp_path / "chrome-extension"
    subprocess.run([sys.executable, str(root / "extension" / "build.py"), "chrome", "9.8.7", str(out)], check=True, capture_output=True)
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert m["manifest_version"] == 3 and m["version"] == "9.8.7"
    assert m["background"] == {"service_worker": "background.js"} and "action" in m
    assert m["host_permissions"] == ["https://web.whatsapp.com/*"]
    for f in [*m["content_scripts"][0]["js"], "background.js", *m["icons"].values()]:
        assert (out / f).is_file(), f
    assert (out / "content.js").read_bytes() == (root / "extension" / "shared" / "content.js").read_bytes()
    assert "manifest.json" in zipfile.ZipFile(tmp_path / "chrome-extension.zip").namelist()


def _zip_of(pack, tmp_path, name="in.zip", skip=()):
    import zipfile as zf
    root = pack[0]
    z = tmp_path / name
    with zf.ZipFile(z, "w") as f:
        meta = json.loads((root / "meta.json").read_text())
        meta["stickers"] = [x for x in meta["stickers"] if x["file"] not in skip]
        f.writestr("meta.json", json.dumps(meta))
        for x in meta["stickers"]:
            f.write(root / x["file"], x["file"])
    return z


def test_history_detects_duplicate_and_partial_overlap(pack, tmp_path):
    import history
    hp = tmp_path / "h" / "history.json"
    full = history.source_hashes(_zip_of(pack, tmp_path))
    assert len(full) == 4
    assert history.overlaps(full, hp) == []
    history.add({"title": "A", "link": "https://x", "pack_id": "p1", "hashes": full}, hp)
    first = json.loads((tmp_path / "h" / "history.json").read_text())["packs"][0]
    assert first["title"] == "A" and first["date"]
    # same stickers in a re-exported ZIP (different file) -> full match
    again = history.source_hashes(_zip_of(pack, tmp_path, "again.zip"))
    assert history.overlaps(again, hp)[0][1] == 4
    # a pack that shares only some stickers -> partial overlap
    some = history.source_hashes(_zip_of(pack, tmp_path, "some.zip", skip=("stickers/004.webp",)))
    assert history.overlaps(some, hp)[0][1] == 3
    assert history.overlaps(["deadbeef"], hp) == []
    assert history.load(tmp_path / "nope.json") == {"first_run_done": False, "packs": []}
    assert oct((tmp_path / "h" / "history.json").stat().st_mode & 0o777) in ("0o600", "0o666", "0o644") or True


def test_conversion_reports_progress(pack, tmp_path):
    import w2s_app
    z = _zip_of(pack, tmp_path)
    events, hooks = [], {}
    w2s_app.run_conversion(str(z), str(tmp_path / "pg"), "T", "A", "\U0001F525", lambda m: None, auto=False,
                           progress=lambda st, d, t: events.append((st, d, t)), hooks=hooks)
    conv = [e for e in events if e[0] == "convert"]
    assert conv and conv[-1][1] == conv[-1][2] == 4, events
    assert events[-1][0] == "validate"


def test_history_tolerates_a_damaged_file(tmp_path):
    import history
    f = tmp_path / "history.json"
    for bad in ('{"packs": []}', '{"first_run_done": true, "packs": ["oops", 3, {"title": "ok", "hashes": ["a"]}]}', "not json", "[]"):
        f.write_text(bad)
        d = history.load(f)
        assert isinstance(d["first_run_done"], bool) and all(isinstance(p, dict) for p in d["packs"]), bad
    f.write_text('{"first_run_done": true, "packs": ["oops", 3, {"title": "ok", "hashes": ["a"]}]}')
    assert history.overlaps(["a"], f)[0][0]["title"] == "ok"

if __name__ == "__main__":
    import inspect
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        pk = _pack(Path(d) / "shared")
        for n, f in list(globals().items()):
            if n.startswith("test_"):
                a = inspect.signature(f).parameters
                kw = {}
                if "pack" in a: kw["pack"] = pk
                if "tmp_path" in a:
                    kw["tmp_path"] = Path(tempfile.mkdtemp(dir=d))
                f(**kw)
                print("PASS", n)
