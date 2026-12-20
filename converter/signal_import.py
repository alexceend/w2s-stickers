#!/usr/bin/env python3
"""Upload a converted pack to Signal by driving the user's own Signal Desktop over its debugging port.

No password, QR or Java: Signal Desktop is started with --remote-debugging-port on 127.0.0.1, and the pack is
encrypted and handed to the function Desktop's own sticker creator uses (`window.Events.uploadStickerPack` in
the already-authenticated main window). Format, verified in Signal Desktop 8.36's sticker-creator bundle:
  key      = 32 random bytes, shown in the install link
  keys     = HKDF-SHA256(key, salt=32 zero bytes, info="Sticker Pack") -> 64 bytes: AES key | HMAC key
  encrypt  = IV(16) || AES-256-CBC(PKCS7) || HMAC-SHA256(IV || ciphertext)
  manifest = protobuf Pack{title=1, author=2, cover=3 Sticker, stickers=4 Sticker}, Sticker{id=1, emoji=2}
The page-side code only encrypts and uploads; it never reads messages or settings.

Library use: upload_pack(out_dir, ...). The GUI (w2s_app.py) wraps this with confirmations.
"""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

LINK = "https://signal.art/addstickers/#pack_id={pack_id}&pack_key={key}"


class SignalError(Exception):
    """A problem the user can act on (message is shown as is)."""


# ---------------------------------------------------------------- page-side code (runs in the main window)
PAGE_JS = r"""
(() => {
  if (window.__w2s) return "ready";
  const enc = new TextEncoder();
  const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  const hex = (u) => Array.from(u, (b) => b.toString(16).padStart(2, "0")).join("");
  const varint = (n) => { const o = []; while (n > 127) { o.push((n & 127) | 128); n >>>= 7; } o.push(n); return o; };
  const str = (tag, s) => { const e = enc.encode(s); return [tag, ...varint(e.length), ...e]; };
  const sticker = (id, emoji) => [0x08, ...varint(id), ...(emoji ? str(0x12, emoji) : [])];
  const sub = (tag, bytes) => [tag, ...varint(bytes.length), ...bytes];
  async function keys(secret) {
    const k = await crypto.subtle.importKey("raw", secret, "HKDF", false, ["deriveBits"]);
    const bits = new Uint8Array(await crypto.subtle.deriveBits(
      { name: "HKDF", hash: "SHA-256", salt: new Uint8Array(32), info: enc.encode("Sticker Pack") }, k, 512));
    return {
      aes: await crypto.subtle.importKey("raw", bits.slice(0, 32), "AES-CBC", false, ["encrypt", "decrypt"]),
      mac: await crypto.subtle.importKey("raw", bits.slice(32), { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]),
    };
  }
  async function seal(data, { aes, mac }) {
    const iv = crypto.getRandomValues(new Uint8Array(16));
    const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-CBC", iv }, aes, data));
    const body = new Uint8Array(iv.length + ct.length); body.set(iv); body.set(ct, iv.length);
    const tag = new Uint8Array(await crypto.subtle.sign("HMAC", mac, body));
    const out = new Uint8Array(body.length + tag.length); out.set(body); out.set(tag, body.length);
    return out;
  }
  const st = { items: [], title: "", author: "", cover: 0 };
  window.__w2s = {
    reset(title, author, cover) { st.items = []; st.title = title; st.author = author; st.cover = cover; return true; },
    add(dataB64, emoji) { st.items.push({ data: b64(dataB64), emoji }); return st.items.length; },
    canUpload() { return !!(window.Events && typeof window.Events.uploadStickerPack === "function"); },
    // Build the encrypted pack without sending it (used by tests and the dry run).
    async build() {
      if (!st.items.length) throw new Error("no stickers");
      const secret = crypto.getRandomValues(new Uint8Array(32));
      const k = await keys(secret);
      const cover = st.items[st.cover];
      const man = [...str(0x0a, st.title), ...str(0x12, st.author), ...sub(0x1a, sticker(st.cover, cover.emoji)),
        ...st.items.flatMap((it, i) => sub(0x22, sticker(i, it.emoji)))];
      return { key: hex(secret), manifest: await seal(new Uint8Array(man), k),
               images: await Promise.all(st.items.map((it) => seal(it.data, k))) };
    },
    async upload() {
      if (!this.canUpload()) throw new Error("Signal is not ready or this account is not linked");
      const p = await this.build();
      const packId = await window.Events.uploadStickerPack(p.manifest, p.images);
      if (typeof packId !== "string" || !packId) throw new Error("upload returned no pack id");
      let installed = false;
      try { if (window.Events.installStickerPack) { await window.Events.installStickerPack(packId, p.key); installed = true; } } catch (e) {}
      return { packId, key: p.key, installed };
    },
  };
  return "ready";
})()
"""


# ---------------------------------------------------------------- finding / starting Signal
def find_signal():
    """Path of the Signal Desktop executable, or None. Flatpak/Snap installs are not supported (sandboxed)."""
    cands = []
    if sys.platform == "win32":
        for env in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(env)
            if base:
                cands += [Path(base) / "Programs" / "signal-desktop" / "Signal.exe", Path(base) / "Signal" / "Signal.exe"]
    else:
        cands += [Path("/usr/bin/signal-desktop"), Path("/opt/Signal/signal-desktop"), Path("/usr/local/bin/signal-desktop")]
        w = shutil.which("signal-desktop")
        if w:
            cands.insert(0, Path(w))
    for c in cands:
        if c.is_file():
            return str(c)
    return None


def signal_running():
    """True if a Signal Desktop process is alive (any user-data-dir is treated as 'running': be conservative)."""
    try:
        if sys.platform == "win32":
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Signal.exe", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, timeout=15,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            return "signal.exe" in out.lower()
        for p in Path("/proc").iterdir():
            if not p.name.isdigit():
                continue
            try:
                exe = os.readlink(p / "exe")
                args = (p / "cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            if os.path.basename(exe) in ("signal-desktop", "Signal") and not any(a.startswith(b"--type=") for a in args):
                return True
    except Exception:
        return False
    return False


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def launch_signal(exe, port, user_data_dir=None):
    """Start Signal Desktop with the debugging port bound to localhost. Returns the Popen."""
    args = [exe, f"--remote-debugging-port={port}", "--remote-debugging-address=127.0.0.1"]
    if user_data_dir:
        args.append(f"--user-data-dir={user_data_dir}")
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(args, **kw)


def reopen_signal(exe):
    """Start Signal normally (no debugging port), detached from this app."""
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen([exe], **kw)


# ---------------------------------------------------------------- minimal Chrome DevTools Protocol client
def _http_json(port, path, timeout=3):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_for_main_page(port, proc=None, timeout=120):
    """WebSocket URL of Signal's main window (background.html), waiting for the app to start."""
    end = time.time() + timeout
    while time.time() < end:
        if proc is not None and proc.poll() is not None:
            raise SignalError("Signal se cerró nada más abrirse. ¿Sigue abierto otro Signal? Ciérralo del todo (también en la bandeja) y reintenta.")
        try:
            for t in _http_json(port, "/json"):
                if t.get("type") == "page" and t.get("url", "").split("?")[0].endswith("background.html"):
                    return t["webSocketDebuggerUrl"]
        except Exception:
            pass
        time.sleep(0.5)
    raise SignalError("Signal no terminó de arrancar a tiempo.")


class Cdp:
    def __init__(self, ws_url):
        import websocket  # websocket-client; imported lazily so the converter needs no extra package
        # suppress_origin: Chromium rejects DevTools sockets that carry an Origin header it was not told to allow.
        self.ws = websocket.create_connection(ws_url, suppress_origin=True, timeout=60)
        self.n = 0
        self.contexts = []  # Runtime.executionContextCreated payloads
        self.ctx = None  # id of Signal's app context

    def call(self, method, params=None):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("method") == "Runtime.executionContextCreated":
                self.contexts.append(msg["params"]["context"])
            if msg.get("id") == mid:
                if "error" in msg:
                    raise SignalError(f"{method}: {msg['error'].get('message')}")
                return msg.get("result", {})

    def use_app_context(self):
        """Signal's own code (window.Events, ...) lives in Electron's isolated preload world, not in the page's main
        world, so evaluate there. Returns True if that context exists."""
        self.contexts.clear()
        self.call("Runtime.enable")  # replays every existing context as events before it answers
        for c in self.contexts:
            if c.get("name") == "Electron Isolated Context" and (c.get("auxData") or {}).get("isDefault") is False:
                self.ctx = c["id"]
                return True
        return False

    def eval(self, expr, await_promise=True):
        params = {"expression": expr, "awaitPromise": await_promise, "returnByValue": True, "timeout": 600000}
        if self.ctx is not None:
            params["contextId"] = self.ctx
        r = self.call("Runtime.evaluate", params)
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            text = (d.get("exception") or {}).get("description") or d.get("text") or "error"
            raise SignalError(text.splitlines()[0])
        return r.get("result", {}).get("value")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


# ---------------------------------------------------------------- the upload
def load_pack(out_dir):
    """(title, author, [(png_bytes, emoji)]) from a folder produced by w2s_convert.py."""
    out = Path(out_dir)
    try:
        man = json.loads((out / "manifest.json").read_text("utf-8"))
        items = []
        for s in man["stickers"]:
            items.append(((out / s["file"]).read_bytes(), s.get("emoji") or "\U0001F600"))
        title, author = str(man.get("title") or ""), str(man.get("author") or "")
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise SignalError(f"No puedo leer el pack de {out}: {e}")
    if not items:
        raise SignalError("El pack no tiene stickers.")
    if len(items) > 200:
        raise SignalError("Signal admite como máximo 200 stickers por pack.")
    return title, author, items


def push_pack(cdp, title, author, items, cover=0, log=print):
    for _ in range(120):  # the isolated world appears once the window has loaded
        if cdp.use_app_context():
            break
        time.sleep(0.5)
    else:
        raise SignalError("No encuentro el contexto de la aplicación de Signal (¿versión nueva de Signal?).")
    if cdp.eval(PAGE_JS, await_promise=False) != "ready":
        raise SignalError("No pude preparar la ventana de Signal.")
    for _ in range(120):  # Signal needs a few seconds after the window appears to finish loading
        if cdp.eval("window.__w2s.canUpload()", await_promise=False):
            break
        time.sleep(0.5)
    else:
        raise SignalError("Signal aún no está listo o tu cuenta no está vinculada. Abre Signal normalmente, comprueba que ves tus chats y reintenta.")
    cdp.eval(f"window.__w2s.reset({json.dumps(title)}, {json.dumps(author)}, {int(cover)})", await_promise=False)
    for i, (data, emoji) in enumerate(items, 1):
        cdp.eval(f"window.__w2s.add({json.dumps(base64.b64encode(data).decode())}, {json.dumps(emoji)})", await_promise=False)
        log(f"  {i}/{len(items)} preparado")


def upload_pack(out_dir, exe=None, title=None, author=None, confirm=None, log=print, user_data_dir=None,
                reopen=True, dry_run=False):
    """Start Signal in debug mode, upload the pack, close the debug instance and (optionally) reopen Signal.

    confirm(title, author, items) -> bool is called right before the irreversible upload.
    Returns {'link', 'pack_id', 'key', 'installed'} (dry_run: {'dry_run': True, 'stickers': n} after building).
    """
    t0, a0, items = load_pack(out_dir)
    title, author = title or t0, author or a0
    exe = exe or find_signal()
    if not exe:
        raise SignalError("No encuentro Signal Desktop. Instálalo (signal.org/download) y vincúlalo con tu móvil.")
    if user_data_dir is None and signal_running():
        raise SignalError("Signal está abierto. Ciérralo del todo (también el icono de la bandeja) y reintenta.")
    port = free_port()
    log("Abriendo Signal en modo depuración (solo local)…")
    proc = launch_signal(exe, port, user_data_dir)
    cdp = None
    try:
        cdp = Cdp(wait_for_main_page(port, proc))
        push_pack(cdp, title, author, items, log=log)
        if dry_run:
            built = cdp.eval("window.__w2s.build().then(p=>({n:p.images.length,k:p.key.length}))")
            return {"dry_run": True, "stickers": built["n"], "keylen": built["k"]}
        if confirm and not confirm(title, author, items):
            raise SignalError("Subida cancelada.")
        log("Subiendo a Signal…")
        res = cdp.eval("window.__w2s.upload()")
        link = LINK.format(pack_id=res["packId"], key=res["key"])
        log("Subido: " + link)
        return {"link": link, "pack_id": res["packId"], "key": res["key"], "installed": res["installed"]}
    finally:
        if cdp:
            try:
                cdp.call("Browser.close")  # graceful quit: lets Signal flush its database
            except Exception:
                pass
            cdp.close()
        try:
            proc.wait(timeout=20)
        except Exception:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()
        if reopen and user_data_dir is None:
            try:
                reopen_signal(exe)
            except OSError:
                pass


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Upload a converted pack by driving Signal Desktop (close Signal first).")
    ap.add_argument("outdir", help="folder made by w2s_convert.py (manifest.json + NNN.png)")
    ap.add_argument("--dry-run", action="store_true", help="fill and encrypt everything but do not upload")
    ap.add_argument("--yes", action="store_true", help="skip the confirmation question")
    ap.add_argument("--signal", help="path to the Signal executable")
    ap.add_argument("--user-data-dir", help="use a separate Signal profile (testing)")
    a = ap.parse_args(argv)

    def confirm(title, author, items):
        print(f"\nPack «{title}» de {author}: {len(items)} stickers")
        print(" ".join(e for _, e in items))
        print("Un pack subido NO se puede editar ni borrar.")
        return a.yes or input("¿Subir ahora? [s/N] ").strip().lower() in ("s", "si", "sí", "y", "yes")

    try:
        r = upload_pack(a.outdir, exe=a.signal, confirm=confirm, user_data_dir=a.user_data_dir, dry_run=a.dry_run)
    except SignalError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
