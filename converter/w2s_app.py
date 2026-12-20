#!/usr/bin/env python3
"""w2s-stickers app: double-click GUI (tkinter) over the converter; same binary also runs headless.

  w2s-stickers                      -> window (pick the ZIP exported by the Firefox add-on)
  w2s-stickers pack.zip             -> window with that ZIP preselected (drag a ZIP onto the exe)
  w2s-stickers --convert IN OUT ... -> no window, same options as w2s_convert.py (used by CI)
  w2s-stickers --suggest OUTDIR emojis.json [--apply] -> suggest emojis (see emoji_suggest.py)
  w2s-stickers --upload OUTDIR      -> no window: upload a converted folder through Signal Desktop (see signal_import.py)
"""
import io
import json
import locale
import multiprocessing
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

ES = (locale.getlocale()[0] or os.environ.get("LANG", "")).lower().startswith("es")

T = {  # (es, en)
    "title": ("W2S Stickers: WhatsApp → Signal", "W2S Stickers: WhatsApp → Signal"),
    "step1": ("1. Elige el ZIP que exportó la extensión de Firefox", "1. Choose the ZIP exported by the Firefox add-on"),
    "pick": ("Elegir ZIP…", "Choose ZIP…"),
    "pack": ("Nombre del pack", "Pack name"),
    "author": ("Autor", "Author"),
    "emoji": ("Emoji por defecto", "Default emoji"),
    "out": ("Carpeta de salida", "Output folder"),
    "go": ("Convertir", "Convert"),
    "busy": ("Convirtiendo… puede tardar un minuto", "Converting… this can take a minute"),
    "nozip": ("Primero elige un ZIP.", "Pick a ZIP first."),
    "done": ("Listo", "Done"),
    "open": ("Abrir carpeta", "Open folder"),
    "filetypes": ("ZIP de stickers", "Sticker ZIP"),
}


def tr(k):
    return T[k][0 if ES else 1]


NEXT_STEPS = {
    True: """PASOS PARA SUBIR EL PACK A SIGNAL
================================
1. Abre Signal Desktop > menú Archivo > "Crear/Subir pack de stickers".
2. Arrastra a la ventana todos los archivos .png de esta carpeta (001.png, 002.png...).
3. Elige un emoji para cada sticker (Signal Desktop lo exige; abajo tienes los sugeridos).
4. Pon título y autor y pulsa Subir.
5. IMPORTANTE: los packs no se pueden editar ni borrar. Prueba primero con un pack
   pequeño (1 sticker estático y 1 animado) y míralo en tu móvil.

Emojis sugeridos:
{table}
""",
    False: """STEPS TO UPLOAD THE PACK TO SIGNAL
==================================
1. Open Signal Desktop > File menu > "Create/Upload Sticker Pack".
2. Drag all the .png files from this folder (001.png, 002.png...) into the window.
3. Pick an emoji for each sticker (Signal Desktop requires it; suggested ones below).
4. Enter a title and author, then press Upload.
5. IMPORTANT: packs cannot be edited or deleted. Try a small pack first (1 static and
   1 animated sticker) and check it on your phone.

Suggested emojis:
{table}
""",
}


def unique_dir(base):
    p = Path(base)
    n = 2
    while p.exists() and any(p.iterdir()):
        p = Path(f"{base}-{n}")
        n += 1
    return p


def auto_emojis(out, default, log=print):
    """Suggest one emoji per sticker with the small local CLIP model; keep emojis that came with the source pack.
    Downloads the model (~155 MB, SHA-256 checked) the first time. Never fails the conversion: on any problem the
    stickers simply keep the default emoji."""
    try:
        import emoji_suggest as es
        mdir = es.default_model_dir()
        if any(not (mdir / f).exists() or es._sha256(mdir / f) != es.SHA256[f] for f in es.FILES):  # missing OR corrupt
            log("Descargando el modelo de emojis (una sola vez, ~155 MB)…" if ES else "Downloading the emoji model (once, ~155 MB)…")
            es.download(mdir, log=lambda m: None)
        log("Eligiendo un emoji para cada sticker…" if ES else "Picking an emoji for each sticker…")
        res = es.suggest(out, mdir)
        n = es.apply_to_manifest(out, res, only_if=default)
        log(f"{n} emojis" + (" asignados" if ES else " assigned"))
    except (Exception, SystemExit) as e:  # SystemExit: emoji_suggest.load() reports a bad/missing model that way
        log(("No pude elegir emojis solos (se usa el emoji por defecto): " if ES else "Could not pick emojis automatically (using the default): ") + str(e)[:160])


def run_conversion(zip_path, out_dir, title, author, emoji, log=print, auto=True):
    """Convert + validate + write the next-steps file. Returns (converted, failed, problems, out_dir)."""
    import validate
    import w2s_convert as c
    out = unique_dir(out_dir)
    manifest, _report, failures = c.convert_pack(zip_path, out, default_emoji=emoji or "\U0001F600",
                                                 title=title or None, author=author or None)
    if auto and manifest["stickers"]:
        auto_emojis(out, emoji or "\U0001F600", log)
        manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    problems = validate.validate(out)
    table = "\n".join(f"  {s['file']}  {s['emoji']}" for s in manifest["stickers"])
    (out / "PASOS-SIGNAL.txt").write_text(NEXT_STEPS[ES].format(table=table), "utf-8")
    log(f"\n{len(manifest['stickers'])} OK, {len(failures)} failed, {len(problems)} validation problem(s)")
    return len(manifest["stickers"]), len(failures), problems, out


def open_folder(path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


class _QueueWriter(io.TextIOBase):
    def __init__(self, q):
        self.q = q

    def write(self, s):
        if s:
            self.q.put(s)
        return len(s)


PALETTES = {  # Catppuccin Mocha (dark) / Latte (light), same colors as the Firefox add-on
    "mocha": dict(base="#1e1e2e", mantle="#181825", crust="#11111b", s0="#313244", s1="#45475a", text="#cdd6f4",
                  sub="#a6adc8", accent="#cba6f7", ok="#a6e3a1", err="#f38ba8", on_accent="#1e1e2e"),
    "latte": dict(base="#eff1f5", mantle="#e6e9ef", crust="#dce0e8", s0="#ccd0da", s1="#bcc0cc", text="#4c4f69",
                  sub="#6c6f85", accent="#8839ef", ok="#40a02b", err="#d20f39", on_accent="#eff1f5"),
}

GUIDE = {
    True: [
        ("Cómo pasar tus stickers de WhatsApp a Signal", "h"),
        ("1  Instala la extensión en Firefox (una sola vez)", "s"),
        ("En Firefox: pulsa «Instalar» arriba (o arrastra w2s-stickers.xpi a una ventana de Firefox) y «Añadir». En Chrome/Edge/Brave: abre chrome://extensions, activa «Modo desarrollador», «Cargar descomprimida» y elige la carpeta chrome-extension.", ""),
        ("2  Captura tus stickers", "s"),
        ("Abre web.whatsapp.com (pulsa F5 si ya estaba abierto). Aparece un panel flotante «W2S sticker capture». "
         "Marca «Auto-capture», abre el selector de stickers (favoritos, recientes o un pack) o un chat y haz scroll: "
         "verás aparecer las miniaturas. Escribe nombre del pack y autor y pulsa «Export ZIP»; se guarda en Descargas.", ""),
        ("3  Conviértelos", "s"),
        ("Ve a «Convertir» (barra lateral), elige ese ZIP y pulsa «Convertir». Al terminar se abre una carpeta con los "
         "PNG listos para Signal.", ""),
        ("4  Súbelos a Signal", "s"),
        ("Pulsa «Subir a Signal» (aparece al terminar la conversión). La app abre Signal en modo local, sube el pack con "
         "los emojis ya puestos y te da el enlace. Si Signal está abierto, la app lo cierra y lo vuelve a abrir sola. Los packs no se pueden editar ni borrar: "
         "prueba antes con 2 stickers.", ""),
    ],
    False: [
        ("How to move your WhatsApp stickers to Signal", "h"),
        ("1  Install the add-on in Firefox (once)", "s"),
        ("Firefox: click “Install” above (or drag w2s-stickers.xpi into a Firefox window) and “Add”. Chrome/Edge/Brave: open chrome://extensions, turn on “Developer mode”, “Load unpacked” and pick the chrome-extension folder.", ""),
        ("2  Capture your stickers", "s"),
        ("Open web.whatsapp.com (press F5 if it was already open). A floating “W2S sticker capture” panel appears. "
         "Tick “Auto-capture”, open the sticker picker (favorites, recents or a pack) or a chat and scroll: "
         "thumbnails appear. Enter a pack name and author, then click “Export ZIP”; it is saved to Downloads.", ""),
        ("3  Convert them", "s"),
        ("Go to “Convert” (left sidebar), pick that ZIP and click “Convert”. A folder with Signal-ready PNGs opens.", ""),
        ("4  Upload to Signal", "s"),
        ("Click “Upload to Signal” (it appears when the conversion ends). The app opens Signal in local mode, uploads the "
         "pack with the emojis already set and gives you the link. If Signal is open, the app quits and reopens it for you. Packs cannot be edited "
         "or deleted: try 2 stickers first.", ""),
    ],
}
T.update({
    "upload": ("Subir a Signal", "Upload to Signal"),
    "up_noexe": ("No encuentro Signal Desktop. Instálalo desde signal.org/download y vincúlalo con tu móvil.",
                 "Signal Desktop was not found. Install it from signal.org/download and link it to your phone."),
    "up_close": ("Signal está abierto. Ciérralo del todo (también el icono de la bandeja del sistema) y pulsa Reintentar.",
                 "Signal is open. Quit it completely (also the system-tray icon) and press Retry."),
    "up_confirm": ("Voy a subir a Signal el pack «{title}» de {author} ({n} stickers) con estos emojis:\n\n{emojis}\n\n"
                   "• Si Signal está abierto lo cerraré yo (cierre inmediato: no pierdes mensajes, pero guarda antes lo que estés escribiendo), lo abriré unos segundos en modo local y lo volveré a abrir.\n"
                   "• Un pack subido NO se puede editar ni borrar.\n\n¿Subirlo ahora?",
                   "I will upload the pack “{title}” by {author} ({n} stickers) to Signal with these emojis:\n\n{emojis}\n\n"
                   "• If Signal is open I will close it myself (an immediate close: no messages are lost, but finish anything you are typing first), open it briefly in local mode, then reopen it.\n"
                   "• An uploaded pack CANNOT be edited or deleted.\n\nUpload it now?"),
    "up_done": ("Pack subido. El enlace está copiado al portapapeles:\n\n{link}\n\n{inst}",
                "Pack uploaded. The link was copied to the clipboard:\n\n{link}\n\n{inst}"),
    "up_inst": ("Ya aparece en Signal (Ajustes → Stickers). Compártelo para que otros lo instalen.",
                "It should now appear in Signal (Settings → Stickers). Share the link so others can install it."),
    "up_invalid": ("La validación encontró problemas en este pack (mira el registro). No lo subo para no publicar un pack roto.",
                   "Validation found problems in this pack (see the log). I will not upload it so a broken pack is not published."),
    "up_wait": ("Se está subiendo el pack. Espera a que termine para cerrar la ventana.",
                "The pack is being uploaded. Wait for it to finish before closing the window."),
    "up_inst_no": ("Ábrelo en Signal para instalarlo.", "Open it in Signal to install it."),
    "req_title": ("Antes de empezar necesitas:", "Before you start you need:"),
    "req_signal": ("Signal Desktop (vinculado a tu móvil)", "Signal Desktop (linked to your phone)"),
    "req_firefox": ("Firefox (o Chrome, Edge, Brave)", "Firefox (or Chrome, Edge, Brave)"),
    "req_chrome_ext": ("Extensión en Chrome/Edge/Brave: carga la carpeta «chrome-extension» (mira LEEME.txt)",
                       "Chrome/Edge/Brave add-on: load the “chrome-extension” folder (see LEEME.txt)"),
    "req_addon": ("Extensión W2S en Firefox", "W2S add-on in Firefox"),
    "req_download": ("Descargar", "Download"),
    "req_install": ("Instalar", "Install"),
    "req_ff_first": ("Instala Firefox primero", "Install Firefox first"),
    "tab_guide": ("Guía", "Guide"),
    "tab_conv": ("Convertir", "Convert"),
    "subtitle": ("De WhatsApp a Signal", "From WhatsApp to Signal"),
    "theme": ("Claro / oscuro", "Light / dark"),
    "to_conv": ("Ir a convertir →", "Go to Convert →"),
})


def _mix(c1, c2, t):
    """Blend two #rrggbb colors (t=0 -> c1, t=1 -> c2)."""
    a, b = [tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (c1, c2)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def make_round_button():
    """Rounded (pill) button: ttk cannot round corners, so it is drawn on a Canvas. Imported lazily with tkinter."""
    import tkinter as tk
    import tkinter.font as tkfont

    class RoundButton(tk.Canvas):
        _cache = {}

        def __init__(self, parent, text, command=None, colors=None, kind="normal", circle=False, font=None, bgkey="base"):
            super().__init__(parent, highlightthickness=0, bd=0, cursor="hand2")
            self._text, self._cmd, self._colors, self.kind = text, command, colors, kind
            self._bgkey, self.selected, self._img = bgkey, False, None
            self._state, self._hover, self._down, self._circle = "normal", False, False, circle
            self._font = tkfont.Font(font=font) if font else tkfont.Font(family="DejaVu Sans", size=10, weight="bold")
            self.bind("<Enter>", lambda e: self._set(hover=True))
            self.bind("<Leave>", lambda e: self._set(hover=False, down=False))
            self.bind("<ButtonPress-1>", lambda e: self._set(down=True))
            self.bind("<ButtonRelease-1>", self._release)
            self.bind("<Configure>", lambda e: self.redraw())
            self._fit()

        def _fit(self):
            h = 40 if self.kind == "nav" else 38
            w = 10 if self.kind == "nav" else (h if self._circle else self._font.measure(self._text) + 44)
            super().configure(width=w, height=h)

        def set_selected(self, value):
            self.selected = value
            self.redraw()

        def _pill(self, w, h, fill, bg):
            """Antialiased pill as an image (Tk's own ovals are jagged on X11); None if Pillow is unavailable."""
            key = (w, h, fill, bg)
            if key not in self._cache:
                try:
                    import base64
                    from PIL import Image, ImageDraw
                    k = 4
                    im = Image.new("RGB", (w * k, h * k), bg)
                    ImageDraw.Draw(im).rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=h * k // 2, fill=fill)
                    im = im.resize((w, h), Image.LANCZOS)
                    buf = io.BytesIO()
                    im.save(buf, "PNG")
                    self._cache[key] = tk.PhotoImage(master=self, data=base64.b64encode(buf.getvalue()))
                except Exception:
                    self._cache[key] = None
            return self._cache[key]

        def _set(self, hover=None, down=None):
            if hover is not None:
                self._hover = hover
            if down is not None:
                self._down = down
            self.redraw()

        def _release(self, e):
            was = self._down
            self._set(down=False)
            if was and self._state == "normal" and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height() and self._cmd:
                self._cmd()

        def configure(self, cnf=None, **kw):
            kw.update(cnf or {})
            if "state" in kw:
                self._state = kw.pop("state")
                super().configure(cursor="hand2" if self._state == "normal" else "arrow")
            if "command" in kw:
                self._cmd = kw.pop("command")
            if "text" in kw:
                self._text = kw.pop("text")
                self._fit()
            if kw:
                super().configure(**kw)
            self.redraw()

        config = configure

        def redraw(self):
            c = self._colors()
            w, h = self.winfo_width(), self.winfo_height()
            if w < 4:
                return
            self.delete("all")
            bg = c[self._bgkey]
            super().configure(bg=bg)
            if self.kind == "nav":
                fill, fg = (c["accent"], c["on_accent"]) if self.selected else (bg, c["text"])
                if self._hover and not self.selected:
                    fill = c["s0"]
            elif self.kind == "accent":
                fill, fg = c["accent"], c["on_accent"]
                if self._hover:
                    fill = _mix(fill, "#ffffff", 0.18)
                if self._down:
                    fill = _mix(c["accent"], "#000000", 0.18)
            else:
                fill, fg = c["s0"], c["text"]
                if self._hover:
                    fill = c["s1"]
                if self._down:
                    fill = _mix(c["s1"], "#000000", 0.15)
            if self._state != "normal":
                fill, fg = c["s1"] if self.kind == "accent" else c["mantle"], c["sub"]
            self._img = self._pill(w, h, fill, bg)
            if self._img is not None:
                self.create_image(0, 0, anchor="nw", image=self._img)
            else:  # true pill: a half-circle at each end plus a rectangle between them
                self.create_oval(0, 0, h - 1, h - 1, fill=fill, outline=fill)
                self.create_oval(w - h, 0, w - 1, h - 1, fill=fill, outline=fill)
                self.create_rectangle(h / 2, 0, w - h / 2, h - 1, fill=fill, outline=fill)
            if self.kind == "nav":
                self.create_text(h * 0.55, h / 2, text=self._text, fill=fg, font=self._font, anchor="w")
            else:
                self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self._font)

    return RoundButton


def gui(preselected=None):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title(tr("title"))
    root.geometry("900x680")
    root.minsize(720, 480)
    st = ttk.Style(root)
    try:
        st.theme_use("clam")  # the only built-in theme that honors custom colors on every OS
    except tk.TclError:
        pass
    FONT = ("Segoe UI" if sys.platform == "win32" else "DejaVu Sans", 10)
    RoundButton = make_round_button()

    def rbtn(parent, text, command=None, kind="normal", circle=False, bgkey="base"):
        b = RoundButton(parent, text, command, colors=lambda: PALETTES[state["theme"]], kind=kind, circle=circle,
                        font=(FONT[0], 11 if kind in ("accent", "nav") else 10, "bold"), bgkey=bgkey)
        plain.append((b, "btn"))
        return b

    state = {"out": None, "theme": "mocha", "problems": None, "converting": False, "uploading": False}
    plain = []  # tk (non-ttk) widgets restyled on theme change

    def paint():
        c = PALETTES[state["theme"]]
        root.configure(bg=c["base"])
        st.configure(".", background=c["base"], foreground=c["text"], fieldbackground=c["s0"], font=FONT,
                     bordercolor=c["s1"], lightcolor=c["base"], darkcolor=c["base"], troughcolor=c["mantle"])
        st.configure("TFrame", background=c["base"])
        st.configure("TLabel", background=c["base"], foreground=c["text"])
        st.configure("Title.TLabel", font=(FONT[0], 18, "bold"), foreground=c["accent"])
        st.configure("Sub.TLabel", foreground=c["sub"])
        st.configure("Ok.TLabel", foreground=c["ok"], font=(FONT[0], 11, "bold"))
        st.configure("Bad.TLabel", foreground=c["err"], font=(FONT[0], 11, "bold"))
        st.configure("TEntry", fieldbackground=c["s0"], foreground=c["text"], insertcolor=c["text"],
                     bordercolor=c["s1"], padding=5)
        st.configure("TButton", background=c["s0"], foreground=c["text"], bordercolor=c["s1"], padding=(12, 6), focuscolor=c["s0"])
        st.map("TButton", background=[("active", c["s1"]), ("disabled", c["mantle"])], foreground=[("disabled", c["sub"])])
        st.configure("Accent.TButton", background=c["accent"], foreground=c["on_accent"], bordercolor=c["accent"],
                     padding=(18, 8), font=(FONT[0], 11, "bold"), focuscolor=c["accent"],
                     lightcolor=c["accent"], darkcolor=c["accent"])
        st.configure("Vertical.TScrollbar", background=c["s1"], troughcolor=c["mantle"], bordercolor=c["mantle"],
                     arrowcolor=c["text"], lightcolor=c["s1"], darkcolor=c["s1"])
        st.map("Accent.TButton", background=[("active", c["accent"]), ("disabled", c["s1"])],
               foreground=[("disabled", c["sub"])])
        st.configure("TNotebook", background=c["base"], bordercolor=c["base"], tabmargins=(0, 4, 0, 0))
        st.configure("TNotebook.Tab", background=c["mantle"], foreground=c["sub"], padding=(16, 7), bordercolor=c["mantle"],
                     focuscolor=c["mantle"], lightcolor=c["mantle"], darkcolor=c["mantle"])
        st.map("TNotebook.Tab", background=[("selected", c["s0"])], foreground=[("selected", c["accent"])])
        for w, kind in plain:
            if kind == "btn":
                w.redraw()
                continue
            if kind == "side":
                w.configure(bg=c["mantle"])
                continue
            if kind in ("stitle", "ssub"):
                w.configure(bg=c["mantle"], fg=c["accent"] if kind == "stitle" else c["sub"])
                continue
            w.configure(bg=c["mantle"], fg=c["text"], insertbackground=c["text"], selectbackground=c["accent"],
                        selectforeground=c["on_accent"], highlightbackground=c["s1"], highlightcolor=c["accent"])
            if kind == "guide":
                w.tag_configure("h", foreground=c["accent"], font=(FONT[0], 14, "bold"), spacing3=8)
                w.tag_configure("s", foreground=c["accent"], font=(FONT[0], 11, "bold"), spacing1=10, spacing3=2)
                w.tag_configure("", foreground=c["text"])
            else:
                w.tag_configure("ok", foreground=c["ok"])
                w.tag_configure("err", foreground=c["err"])

    def text_widget(parent, kind, **kw):
        w = tk.Text(parent, relief="flat", borderwidth=0, highlightthickness=1, wrap="word", font=FONT,
                    padx=12, pady=10, width=10, **kw)  # width=10: the real width comes from the layout (1/6 : 5/6 grid)
        plain.append((w, kind))
        return w

    # left sidebar (1/6, darker) with the two sections, content on the right (5/6)
    root.columnconfigure(0, weight=1, uniform="cols")
    root.columnconfigure(1, weight=5, uniform="cols")
    root.rowconfigure(0, weight=1)
    side = tk.Frame(root, bd=0, highlightthickness=0)
    side.grid(row=0, column=0, sticky="nsew")
    plain.append((side, "side"))
    main = ttk.Frame(root)
    main.grid(row=0, column=1, sticky="nsew", padx=22, pady=18)
    main.rowconfigure(0, weight=1)
    main.columnconfigure(0, weight=1)

    stitle = tk.Label(side, text="W2S\nStickers", font=(FONT[0], 17, "bold"), anchor="w", justify="left")
    stitle.pack(fill="x", padx=18, pady=(22, 2))
    ssub = tk.Label(side, text=tr("subtitle"), font=(FONT[0], 9), anchor="w", justify="left")
    ssub.pack(fill="x", padx=18, pady=(0, 18))
    side.bind("<Configure>", lambda e: ssub.configure(wraplength=max(60, e.width - 36)))
    plain.extend([(stitle, "stitle"), (ssub, "ssub")])

    tabs = {}
    navs = {}
    hooks = {}  # filled later (refresh of the requirements panel)

    def show(name):
        tabs[name].tkraise()
        if name == "guide" and "refresh" in hooks:
            hooks["refresh"]()
        for k, b in navs.items():
            b.set_selected(k == name)

    navs["guide"] = rbtn(side, tr("tab_guide"), lambda: show("guide"), kind="nav", bgkey="mantle")
    navs["conv"] = rbtn(side, tr("tab_conv"), lambda: show("conv"), kind="nav", bgkey="mantle")
    for b in navs.values():
        b.pack(fill="x", padx=12, pady=3)
    rbtn(side, "◐", lambda: (state.update(theme="latte" if state["theme"] == "mocha" else "mocha"), paint()),
         circle=True, bgkey="mantle").pack(side="bottom", pady=16)

    tab_guide, tab_conv = ttk.Frame(main), ttk.Frame(main)
    tabs["guide"], tabs["conv"] = tab_guide, tab_conv
    for f in tabs.values():
        f.grid(row=0, column=0, sticky="nsew")

    # ---- guide tab: what the computer has / still needs, then the steps
    import setup_check as sc
    import webbrowser
    ttk.Label(tab_guide, text=tr("req_title"), style="Sub.TLabel").pack(anchor="w")
    reqs = {}
    for key in ("signal", "firefox", "addon"):
        row_ = ttk.Frame(tab_guide)
        row_.pack(fill="x", pady=2)
        lab = ttk.Label(row_, text="", style="Bad.TLabel")
        lab.pack(side="left")
        b = rbtn(row_, tr("req_download"), None)
        b.pack(side="right")
        reqs[key] = (lab, b)

    def refresh_reqs(_e=None):
        r = sc.check_all()
        names = {"signal": tr("req_signal"), "firefox": tr("req_firefox"), "addon": tr("req_addon")}
        actions = {"signal": (tr("req_download"), lambda: webbrowser.open(sc.URL_SIGNAL)),
                   "firefox": (tr("req_download"), lambda: webbrowser.open(sc.URL_FIREFOX))}
        if r["xpi"] and r["firefox_cmd"]:
            actions["addon"] = (tr("req_install"), lambda: (sc.install_addon(r["xpi"], r["firefox_cmd"]),
                                                            root.after(6000, refresh_reqs)))
        elif r["firefox_cmd"] or r["firefox"]:
            actions["addon"] = (tr("req_download"), lambda: webbrowser.open(sc.URL_RELEASES))
        browser_ok = bool(r["firefox"] or r["chromium"])
        for key, (lab, b) in reqs.items():
            ok = browser_ok if key == "firefox" else bool(r[key])
            if key == "addon" and not r["firefox"] and r["chromium"]:
                # Chrome-family add-ons are loaded by hand (developer mode); nothing to detect or install from here
                lab.configure(text="•  " + tr("req_chrome_ext"), style="Sub.TLabel")
                b.pack_forget()
                continue
            lab.configure(text=("✓  " if ok else "✗  ") + names[key], style="Ok.TLabel" if ok else "Bad.TLabel")
            if ok or key not in actions or (key == "addon" and not r["firefox"]):
                b.pack_forget()
                if key == "addon" and not ok and not r["firefox"]:
                    lab.configure(text="✗  " + names[key] + "  (" + tr("req_ff_first") + ")")
            else:
                text, cmd = actions[key]
                b.configure(text=text, command=cmd)
                if not b.winfo_ismapped():
                    b.pack(side="right")

    hooks["refresh"] = refresh_reqs
    gbox = ttk.Frame(tab_guide)
    gbox.pack(fill="both", expand=True, pady=(10, 8))
    root.bind("<FocusIn>", lambda e: e.widget is root and refresh_reqs())
    gt = text_widget(gbox, "guide")
    gsb = ttk.Scrollbar(gbox, orient="vertical", command=gt.yview)
    gt.configure(yscrollcommand=gsb.set)
    gsb.pack(side="right", fill="y")
    gt.pack(side="left", fill="both", expand=True)
    for line, tag in GUIDE[ES]:
        gt.insert("end", line + "\n", tag)
    gt.configure(state="disabled")
    rbtn(tab_guide, tr("to_conv"), lambda: show("conv"), kind="accent").pack(anchor="e")

    # ---- convert tab
    zip_var, title_var, author_var, emoji_var, out_var = (tk.StringVar() for _ in range(5))
    title_var.set("Mis stickers" if ES else "My stickers")
    author_var.set("yo" if ES else "me")
    emoji_var.set("\U0001F600")
    q = queue.Queue()

    ttk.Label(tab_conv, text=tr("step1")).pack(anchor="w", pady=(12, 4))
    row = ttk.Frame(tab_conv)
    row.pack(fill="x")
    ttk.Entry(row, textvariable=zip_var).pack(side="left", fill="x", expand=True)

    def set_zip(p):
        zip_var.set(p)
        out_var.set(str(Path(p).with_suffix("")) + "-signal")

    def pick():
        p = filedialog.askopenfilename(filetypes=[(tr("filetypes"), "*.zip")])
        if p:
            set_zip(p)

    rbtn(row, tr("pick"), pick).pack(side="left", padx=(8, 0))
    form = ttk.Frame(tab_conv)
    form.pack(fill="x", pady=10)
    for i, (key, var) in enumerate((("pack", title_var), ("author", author_var), ("emoji", emoji_var), ("out", out_var))):
        ttk.Label(form, text=tr(key)).grid(row=i, column=0, sticky="w", pady=3)
        ttk.Entry(form, textvariable=var).grid(row=i, column=1, sticky="ew", padx=(10, 0), pady=3)
    form.columnconfigure(1, weight=1)
    btn = rbtn(tab_conv, tr("go"), kind="accent")
    btn.pack(pady=(2, 10))
    logbox = text_widget(tab_conv, "log", height=6, state="disabled")
    logbox.pack(fill="both", expand=True)

    def append(s):
        tag = "err" if s.lstrip().startswith(("ERROR", "FAIL", "error")) or "✗" in s else ("ok" if s.lstrip().startswith(("ok", "Listo", "Done")) else "")
        logbox.configure(state="normal")
        logbox.insert("end", s, tag)
        logbox.see("end")
        logbox.configure(state="disabled")

    def work(args):
        old = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = _QueueWriter(q)
        try:
            res = run_conversion(*args, log=lambda m: q.put(m + "\n"))
            q.put(("__done__", res))
        except Exception as e:  # shown to the user, never a silent crash
            q.put(("__error__", str(e)))
        finally:
            sys.stdout, sys.stderr = old

    def go():
        if not zip_var.get() or not Path(zip_var.get()).is_file():
            messagebox.showwarning(tr("title"), tr("nozip"))
            return
        state.update(out=None, problems=None, converting=True)  # an old pack must never be uploaded by mistake
        upbtn.pack_forget()
        btn.configure(state="disabled")
        append(tr("busy") + "\n")
        threading.Thread(target=work, daemon=True, args=((zip_var.get(), out_var.get(), title_var.get().strip(),
                                                          author_var.get().strip(), emoji_var.get().strip()),)).start()

    btn.configure(command=go)
    upbtn = rbtn(tab_conv, tr("upload"), kind="accent")

    def do_upload():
        import signal_import as si
        out = state["out"]
        if not out or state.get("converting") or state.get("uploading"):
            return
        if state.get("problems"):
            messagebox.showerror(tr("title"), tr("up_invalid"))
            return
        exe = si.find_signal()
        if not exe:
            messagebox.showerror(tr("title"), tr("up_noexe"))
            return
        try:
            t, a, items = si.load_pack(out)
        except si.SignalError as e:
            messagebox.showerror(tr("title"), str(e))
            return
        if not messagebox.askokcancel(tr("title"), tr("up_confirm").format(title=t, author=a, n=len(items),
                                                                         emojis=" ".join(e for _, e in items))):
            return
        state["uploading"] = True
        upbtn.configure(state="disabled")
        btn.configure(state="disabled")

        def work_up():
            try:
                r = si.upload_pack(out, exe=exe, log=lambda m: q.put(m + "\n"), close_running=True)
                q.put(("__uploaded__", r))
            except si.SignalError as e:
                q.put(("__uperror__", str(e)))
            except Exception as e:  # never a silent crash
                q.put(("__uperror__", f"{type(e).__name__}: {e}"))

        threading.Thread(target=work_up, daemon=True).start()

    upbtn.configure(command=do_upload)

    def pump_all():
        try:
            while True:
                item = q.get_nowait()
                if isinstance(item, tuple) and item[0] == "__done__":
                    ok, bad, problems, out = item[1]
                    state.update(out=out, problems=problems, converting=False)
                    btn.configure(state="normal")
                    append(f"\n{tr('done')}: {out}\n")
                    if problems:
                        append("\n".join(problems) + "\n")
                    open_folder(out)
                    if ok and not problems:
                        upbtn.configure(state="normal")
                        upbtn.pack(pady=(0, 8), before=logbox)
                    messagebox.showinfo(tr("title"), f"{tr('done')}: {ok} OK, {bad} ✗\n{out}\n\nPASOS-SIGNAL.txt")
                elif isinstance(item, tuple) and item[0] == "__uploaded__":
                    r = item[1]
                    state["uploading"] = False
                    btn.configure(state="normal")
                    upbtn.configure(state="normal")
                    root.clipboard_clear()
                    root.clipboard_append(r["link"])
                    append(f"\n{tr('done')}: {r['link']}\n")
                    messagebox.showinfo(tr("title"), tr("up_done").format(
                        link=r["link"], inst=tr("up_inst") if r.get("installed") else tr("up_inst_no")))
                elif isinstance(item, tuple) and item[0] == "__uperror__":
                    state["uploading"] = False
                    btn.configure(state="normal")
                    upbtn.configure(state="normal")
                    append(f"\nERROR: {item[1]}\n")
                    messagebox.showerror(tr("title"), item[1])
                elif isinstance(item, tuple) and item[0] == "__error__":
                    state.update(converting=False, out=None, problems=None)
                    btn.configure(state="normal")
                    upbtn.pack_forget()
                    append(f"\nERROR: {item[1]}\n")
                    messagebox.showerror(tr("title"), item[1])
                else:
                    append(item)
        except queue.Empty:
            pass
        root.after(100, pump_all)

    def on_close():
        if state.get("uploading"):
            messagebox.showwarning(tr("title"), tr("up_wait"))
            return  # closing now would leave Signal open in debugging mode mid-upload
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    show("guide")
    paint()
    pump_all()
    if preselected:
        set_zip(preselected)
        show("conv")
    root.mainloop()


def main(argv=None):
    multiprocessing.freeze_support()  # frozen Windows exe: pool workers re-enter here, never open a window
    argv = sys.argv[1:] if argv is None else argv
    for name in ("stdout", "stderr"):  # --windowed builds have no console: streams are None
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))
    if sys.stdin is None:
        sys.stdin = open(os.devnull)
    if argv and argv[0] == "--convert":
        import w2s_convert
        return w2s_convert.main(argv[1:])
    if argv and argv[0] == "--selftest":  # CI: do the optional libraries load inside the frozen binary?
        import emoji_labels
        import emoji_suggest  # noqa: F401  (imports numpy)
        import onnxruntime
        import tokenizers
        import websocket
        import signal_import  # noqa: F401
        return 0 if emoji_labels.LABELS and onnxruntime.get_available_providers() and tokenizers and websocket else 1
    if argv and argv[0] == "--suggest":  # emoji_suggest.py CLI inside the frozen app (also used to test the model)
        import emoji_suggest
        sys.argv = ["w2s-stickers --suggest"] + argv[1:]
        emoji_suggest.main()
        return 0
    if argv and argv[0] == "--upload":
        import signal_import
        return signal_import.main(argv[1:])
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    gui(argv[0] if argv and Path(argv[0]).is_file() else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
