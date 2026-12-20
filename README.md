# w2s-stickers

Turn your **WhatsApp Web** stickers (static *and* animated) into a **Signal** sticker pack.

> Unofficial tool. Not affiliated with, endorsed by, or sponsored by WhatsApp/Meta or Signal. It only reads what
> your own logged-in WhatsApp Web tab has already decrypted and rendered; it never touches WhatsApp's protocol or
> servers. Sticker artwork belongs to its creators: only convert stickers you have the right to use, and check
> WhatsApp's and Signal's terms before bulk use. *(Spanish docs: [README.es.md](README.es.md).)*

```
web.whatsapp.com ──► Firefox add-on ──► w2s-stickers.zip ──► converter (Python) ──► PNG/APNG + manifest.json ──► Signal
   (your tab)        capture only        raw .webp + meta.json   fits Signal's limits        (Desktop or signal-cli)
```

## Quick start (no programming needed)

### What you need (3 things)

| What | Used for | Where |
|---|---|---|
| **Signal Desktop** (linked to your phone) | receives the pack | <https://signal.org/download/> |
| **Firefox** (easiest) or **Chrome / Edge / Brave** + the **W2S add-on** | captures the stickers from WhatsApp Web | <https://www.mozilla.org/firefox/new/> · both add-ons are in the download below |
| **The W2S Stickers app** | converts and uploads the pack | [**Releases**](https://github.com/alexceend/w2s-stickers/releases/latest) |

No Python needed. When you open the app, its **Guide** section shows which of these you already have (✓) and which are missing (✗), with a button to download them or install the add-on.

Download `w2s-stickers-vX.Y.Z-windows.zip` (or `-linux.zip`) from the
[**Releases**](https://github.com/alexceend/w2s-stickers/releases/latest) page and unzip it. It contains:

| | |
|---|---|
| `w2s-stickers.xpi` | the Firefox add-on (drag it into Firefox) |
| `chrome-extension/` | the same add-on for Chrome / Edge / Brave (see *Chrome, Edge, Brave* below) |
| `W2S-Stickers/` | the converter app (double-click `w2s-stickers.exe`; no Python needed) |
| `LEEME.txt` | step-by-step instructions (Spanish + English) |

### Step by step

1. **Install the add-on (once).** Firefox: drag `w2s-stickers.xpi` into a Firefox window and click **Add** (or press **Install** in the app's Guide). Chrome / Edge / Brave: see below.
2. **Capture.** Open <https://web.whatsapp.com> and log in. The add-on is **off by default**: click its toolbar icon (in Chrome it may be under the puzzle-piece menu: pin it). The icon shows **ON** and the floating **W2S sticker capture** panel appears (drag its title bar to move it). Click the icon again to turn it off. Tick **Auto-capture**, open the sticker picker (favorites, recents or any pack) or a chat, and **scroll**: thumbnails appear. Enter a pack name and author, then click **Export ZIP** (saved to Downloads as `name-author-w2s-stickers.zip`).
3. **Convert and upload.** Double-click `W2S-Stickers/w2s-stickers` (`.exe` on Windows). In **Convert**, click **Choose ZIP…**, pick the ZIP and click **Convert and upload**. The app converts the stickers, picks an emoji for each one (the first time it downloads a small emoji model, ~155 MB, checksum-verified, runs locally) and shows you the pack to **review**: animated previews, and you can click any emoji to change it.
4. **Upload.** Click **Upload to Signal** and confirm. If Signal Desktop is open the app closes it (finish what you are typing first), opens it in local mode, uploads the pack with the emojis already set, installs it, reopens Signal and shows you the link (also copied to the clipboard). The **History** section remembers what you uploaded and warns you if you try to upload the same stickers again. (Manual alternative: *File → Create/upload sticker pack* in Signal Desktop.)

> How it works: Signal Desktop is started with a debugging port bound to `127.0.0.1` and the pack is handed, encrypted, to the same upload function Signal's own sticker creator uses. It needs Signal Desktop linked to your phone; no password is read or stored. While the app has Signal open in this mode any program on your computer could talk to it, so the app closes that instance as soon as the upload ends.

> Signal packs **cannot be edited or deleted** after upload: try a 2-sticker pack first and check it on your phone.

(Windows SmartScreen may warn because the app is not code-signed: *More info → Run anyway*.)

The sections below are the manual/developer route.

### Chrome, Edge, Brave

The Chrome version is not in the Chrome Web Store, so it is loaded by hand (once):

1. Keep the `chrome-extension` folder from the zip somewhere permanent (Chrome reads it from there every time).
2. Open `chrome://extensions` (`edge://extensions`, `brave://extensions`) and turn on **Developer mode**.
3. Click **Load unpacked** and pick the `chrome-extension` folder. Then use WhatsApp Web exactly as in step 2 (reload the tab with **F5**).

Chrome may show a "disable developer mode extensions" notice at startup: dismiss it.

## 1. Capture (browser add-on, `extension/`)

The code lives once in `extension/shared/`; `extension/firefox/` and `extension/chrome/` only hold each browser's `manifest.json`, and `python3 extension/build.py <firefox|chrome> <version> <out_dir>` assembles them.

1. Firefox: `python3 extension/build.py firefox 0.0.1 dist/firefox`, then `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on** → `dist/firefox/manifest.json`. Chrome: `python3 extension/build.py chrome 0.0.1 dist/chrome`, then `chrome://extensions` → **Load unpacked** → `dist/chrome`.
2. **Reload your WhatsApp Web tab (F5)**: Firefox only injects content scripts into pages loaded after the add-on.
3. A floating, draggable, translucent panel appears (Catppuccin Mocha/Latte, follows WhatsApp's theme). The toolbar
   button shows/hides it.
4. Tick **Auto-capture while I scroll**, open the sticker picker (favorites, recents, each pack) or a chat and scroll;
   stickers are collected as they render. *Scan stickers* grabs whatever is on screen right now.
5. Optionally type an emoji under each thumbnail, set title/author, press **Export ZIP** →
   `<title>-<author>-w2s-stickers.zip` (raw `.webp` bytes + `meta.json`).

## 2. Convert (`converter/`, Python 3.10+, Pillow)

```bash
pip install -r requirements.txt
python3 converter/w2s_convert.py my-w2s-stickers.zip out/ --title "My pack" --author me
python3 converter/validate.py out/
```

* Static → PNG. Animated → **APNG**, looping forever, ≤ 3 s, ≤ 300 KiB (Signal's limits). A lossless 512×512 APNG can
  be several MB, so the converter searches the best combination of canvas size (64–512 px, square), frame rate
  (prefers ≥ 8 fps) and palette (128/64/32 colors) that fits. `out/report.json` shows what was chosen per sticker.
* Untrusted-input hardening: zip path traversal, size/frame/pixel limits, symlinks, corrupt members (one bad sticker
  never aborts the pack). Conversion runs in parallel (`W2S_JOBS`, default 4).
* `validate.py` also applies a port of Signal Desktop 8.36's own sticker-creator APNG checks.

### Emojis (Signal wants exactly one per sticker)

WhatsApp Web does not expose them. Options, in order of precedence: `--emoji-map emojis.json` (keys = output
numbers `001`…, as printed by `label_sheet.py`, or source names) > `meta.json` > WhatsApp's own EXIF `emojis` (rarely
present) > `--default-emoji`.

* **Automatic, local, tiny AI (optional):** `converter/emoji_suggest.py` compares each sticker with ~160 emojis using
  CLIP ViT-B/32 (quantized ONNX, ~155 MB, CPU only, MIT license; model by OpenAI, ONNX export by Xenova on Hugging
  Face). It is downloaded once on `--download`, pinned to a repo commit and SHA-256 verified; nothing is uploaded.
  ```bash
  python3 -m venv .venv && .venv/bin/pip install -r converter/requirements-emoji.txt
  .venv/bin/python converter/emoji_suggest.py out/ emojis.json --download
  python3 converter/w2s_convert.py my-w2s-stickers.zip out/ --emoji-map emojis.json
  ```
  Measured on 19 real stickers: good with animals/objects/scenes, weaker with emotions and memes, so it prints the
  top-3 candidates with percentages for manual correction.
* **Manual:** `python3 converter/label_sheet.py out/ sheet.png` makes a numbered contact sheet to label by eye.

## 3. Upload to Signal

* **Signal Desktop:** *File → Create/Upload Sticker Pack*, drag the files from `out/` in, and pick an emoji for each
  (Desktop's creator cannot import `manifest.json`).
* **signal-cli:** `signal-cli uploadStickerPack out/manifest.json` (uses the emojis in the manifest).

Packs **cannot be edited or deleted after upload**, so try a throwaway pack first (one static + one animated) and
check it on your phone.

## Status / limitations

* Tested: converter (fixtures, adversarial inputs, real WhatsApp Web exports), add-on logic in real Firefox 161
  against a page reproducing WhatsApp Web's DOM, and on the author's own WhatsApp Web session.
* WhatsApp Web's markup changes without notice; the add-on relies on `[data-testid="sticker-container"]` and
  `img[src^="blob:"]`, and shows a clear message when it finds nothing.
* The upload step itself is not automated. Firefox only (Manifest V2 add-on, loaded temporarily).

## Development

```bash
python3 converter/tests/test_converter.py     # converter tests (Pillow only)
node extension/test/test.js                   # add-on library tests (needs `unzip`)
python3 extension/build.py firefox 0.0.0 dist/firefox && npx web-ext lint --source-dir dist/firefox   # add-on lint
```

## Releasing (maintainers)

Pushing a tag `vX.Y.Z` builds the Windows and Linux apps (PyInstaller, smoke-tested *as frozen binaries*), builds and
**signs** the Firefox add-on, and publishes `w2s-stickers-vX.Y.Z-{windows,linux}.zip` + the `.xpi` as a GitHub Release.

One-time setup: create API keys at <https://addons.mozilla.org/developers/addon/api/key/> and add them as repository
secrets `AMO_JWT_ISSUER` and `AMO_JWT_SECRET` (*Settings → Secrets and variables → Actions*). Without them the
release job refuses to publish, because release Firefox cannot install an unsigned add-on. The add-on is signed on
the *unlisted* channel (auto-signed, no store listing), its id `w2s-stickers@alexceend.github.io` is permanent, and
the version is taken from the tag (AMO never signs the same version twice).

```bash
git tag v0.1.0 && git push origin v0.1.0
```

MIT licensed, see [LICENSE](LICENSE).
