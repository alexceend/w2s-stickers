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
import time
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


def auto_emojis(out, default, log=print, progress=None):
    """Suggest one emoji per sticker with the small local CLIP model; keep emojis that came with the source pack.
    Downloads the model (~155 MB, SHA-256 checked) the first time. Never fails the conversion: on any problem the
    stickers simply keep the default emoji."""
    try:
        import emoji_suggest as es
        mdir = es.default_model_dir()
        if any(not (mdir / f).exists() or es._sha256(mdir / f) != es.SHA256[f] for f in es.FILES):  # missing OR corrupt
            log("Descargando el modelo de emojis (una sola vez, ~155 MB)…" if ES else "Downloading the emoji model (once, ~155 MB)…")
            es.download(mdir, log=lambda m: None, progress=(lambda f, got, tot: progress("model", got, tot)) if progress else None)
        log("Eligiendo un emoji para cada sticker…" if ES else "Picking an emoji for each sticker…")
        if progress:
            progress("emoji", 0, 0)
        res = es.suggest(out, mdir)
        n = es.apply_to_manifest(out, res, only_if=default)
        log(f"{n} emojis" + (" asignados" if ES else " assigned"))
        return res
    except (Exception, SystemExit) as e:  # SystemExit: emoji_suggest.load() reports a bad/missing model that way
        log(("No pude elegir emojis solos (se usa el emoji por defecto): " if ES else "Could not pick emojis automatically (using the default): ") + str(e)[:160])
    return {}


def run_conversion(zip_path, out_dir, title, author, emoji, log=print, auto=True, progress=None, hooks=None):
    """Convert + validate + write the next-steps file. Returns (converted, failed, problems, out_dir).
    progress(stage, done, total) reports "convert" / "model" / "emoji" / "validate"; hooks (a dict) receives
    "suggest": {sticker stem: [(emoji, probability) x3]} for the review screen."""
    import validate
    import w2s_convert as c
    out = unique_dir(out_dir)
    manifest, _report, failures = c.convert_pack(zip_path, out, default_emoji=emoji or "\U0001F600",
                                                 title=title or None, author=author or None,
                                                 progress=(lambda d, t: progress("convert", d, t)) if progress else None)
    if auto and manifest["stickers"]:
        res = auto_emojis(out, emoji or "\U0001F600", log, progress)
        if hooks is not None:
            hooks["suggest"] = res
        manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    if progress:
        progress("validate", 0, 0)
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
        ("Abre web.whatsapp.com (pulsa F5 si ya estaba abierto). Pulsa el icono de la extensión en la barra (muestra ON) y aparece el panel «W2S sticker capture». "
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
        ("Open web.whatsapp.com (press F5 if it was already open). Click the add-on icon in the toolbar (it shows ON) and the “W2S sticker capture” panel appears. "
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


T.update({
    "slogan": ("Pasa tus stickers de WhatsApp a Signal", "Move your WhatsApp stickers to Signal"),
    "g_title": ("Cómo funciona", "How it works"),
    "g1": ("Instala lo necesario", "Install what you need"),
    "g2": ("Captura tus stickers", "Capture your stickers"),
    "g3": ("Convierte", "Convert"),
    "g4": ("Sube a Signal", "Upload to Signal"),
    "g2_txt": ("Abre WhatsApp Web, pulsa el icono de la extensión (ON), marca «Auto-capture», abre el selector de stickers, haz scroll y pulsa «Export ZIP».",
               "Open WhatsApp Web, click the add-on icon (ON), tick “Auto-capture”, open the sticker picker, scroll and press “Export ZIP”."),
    "g2_btn": ("Abrir WhatsApp Web", "Open WhatsApp Web"),
    "g3_txt": ("Elige el ZIP que exportó la extensión y pulsa «Convertir y subir». La app ajusta los stickers a lo que admite Signal y elige un emoji para cada uno.",
               "Pick the ZIP the add-on exported and press “Convert and upload”. The app fits the stickers to Signal's limits and picks an emoji for each."),
    "g3_btn": ("Ir a Convertir", "Go to Convert"),
    "g4_txt": ("Revisas el pack, pulsas «Subir a Signal» y la app lo sube e instala sola (cierra y reabre Signal). Los packs no se pueden editar ni borrar.",
               "You review the pack, press “Upload to Signal” and the app uploads and installs it (it closes and reopens Signal). Packs cannot be edited or deleted."),
    "f_title": ("Convertir y subir", "Convert and upload"),
    "f_zip": ("ZIP exportado por la extensión", "ZIP exported by the add-on"),
    "f_adv": ("Opciones avanzadas", "Advanced options"),
    "f_go": ("Convertir y subir", "Convert and upload"),
    "f_nozip": ("Primero elige el ZIP que exportó la extensión.", "Pick the ZIP the add-on exported first."),
    "p_convert": ("Convirtiendo los stickers…", "Converting the stickers…"),
    "p_model": ("Descargando el modelo de emojis (una sola vez)…", "Downloading the emoji model (once)…"),
    "p_emoji": ("Eligiendo un emoji para cada sticker…", "Picking an emoji for each sticker…"),
    "p_validate": ("Comprobando el pack…", "Checking the pack…"),
    "p_closing": ("Cerrando Signal…", "Closing Signal…"),
    "p_launching": ("Abriendo Signal en modo local…", "Opening Signal in local mode…"),
    "p_uploading": ("Subiendo e instalando el pack…", "Uploading and installing the pack…"),
    "p_reopening": ("Volviendo a abrir Signal…", "Reopening Signal…"),
    "p_details": ("Ver detalles", "Show details"),
    "p_hide": ("Ocultar detalles", "Hide details"),
    "r_title": ("Revisa tu pack", "Review your pack"),
    "r_hint": ("Pulsa el emoji de un sticker para cambiarlo.", "Click a sticker's emoji to change it."),
    "r_upload": ("Subir a Signal", "Upload to Signal"),
    "r_again": ("Subir igualmente", "Upload anyway"),
    "r_cancel": ("Cancelar", "Cancel"),
    "r_folder": ("Abrir carpeta", "Open folder"),
    "r_warn": ("Un pack subido no se puede editar ni borrar. Si Signal está abierto lo cierro yo y lo vuelvo a abrir: guarda antes lo que estés escribiendo.",
               "An uploaded pack cannot be edited or deleted. If Signal is open I will close it and reopen it: finish anything you are typing first."),
    "r_nosignal": ("No encuentro Signal Desktop, así que no puedo subirlo. Instálalo y vincúlalo con tu móvil; el pack convertido está en la carpeta.",
                   "I cannot find Signal Desktop, so I cannot upload. Install it and link it to your phone; the converted pack is in the folder."),
    "r_problems": ("La validación encontró problemas, no se puede subir:", "Validation found problems, it cannot be uploaded:"),
    "r_failed": ("{n} sticker(es) no se pudieron convertir.", "{n} sticker(s) could not be converted."),
    "r_dup": ("Ya subiste {n} de estos {m} stickers en «{title}» el {date}. Subirlos otra vez crea un pack nuevo y no se puede borrar.",
              "You already uploaded {n} of these {m} stickers in “{title}” on {date}. Uploading again creates a new pack that cannot be deleted."),
    "r_dup_link": ("Copiar enlace existente", "Copy existing link"),
    "r_confirm": ("¿Subir «{title}» de {author} ({n} stickers) a Signal?\n\nNo se podrá editar ni borrar. Si Signal está abierto lo cerraré y lo abriré de nuevo.",
                  "Upload “{title}” by {author} ({n} stickers) to Signal?\n\nIt cannot be edited or deleted. If Signal is open I will close it and open it again."),
    "f_allfail": ("Comprueba que el ZIP sea el que exportó la extensión.", "Check that the ZIP is the one the add-on exported."),
    "e_title": ("Emoji del sticker {n}", "Emoji for sticker {n}"),
    "e_suggest": ("Sugerencias:", "Suggestions:"),
    "e_custom": ("O escribe uno:", "Or type one:"),
    "e_ok": ("Aceptar", "OK"),
    "e_bad": ("Escribe un solo emoji.", "Type a single emoji."),
    "d_title": ("¡Pack subido!", "Pack uploaded!"),
    "d_installed": ("Ya está instalado en tu Signal (Ajustes → Stickers).", "It is installed in your Signal (Settings → Stickers)."),
    "d_notinst": ("Ábrelo en Signal para instalarlo.", "Open it in Signal to install it."),
    "d_link": ("Enlace para compartirlo", "Link to share it"),
    "d_copy": ("Copiar enlace", "Copy link"),
    "d_copied": ("Copiado", "Copied"),
    "d_open": ("Abrir en Signal", "Open in Signal"),
    "d_another": ("Hacer otro pack", "Make another pack"),
    "h_title": ("Packs que has subido", "Packs you uploaded"),
    "h_empty": ("Todavía no has subido ningún pack desde esta app.", "You have not uploaded any pack from this app yet."),
    "tab_hist": ("Historial", "History"),
    "busy_close": ("Espera a que termine antes de cerrar la ventana.", "Wait for it to finish before closing the window."),
    "ok_btn": ("Entendido", "Got it"),
    "err_title": ("Algo ha fallado", "Something went wrong"),
})


def gui(preselected=None, smoke=False):
    import tkinter as tk
    from tkinter import filedialog

    import history
    import setup_check as sc
    import ui_widgets as U
    import webbrowser

    root = tk.Tk()
    root.title(tr("title"))
    root.geometry("900x680")
    root.minsize(720, 480)
    FONT = ("Segoe UI" if sys.platform == "win32" else "DejaVu Sans", 10)
    state = {"out": None, "theme": "mocha", "problems": None, "converting": False, "uploading": False,
             "hashes": [], "suggest": {}, "title": "", "author": "", "link": None, "zip": None}
    col = lambda: PALETTES[state["theme"]]  # noqa: E731
    reg = []  # (widget, kind): everything that must be repainted when the theme changes
    q = queue.Queue()

    # ---------------------------------------------------------------- tiny widget factories (all registered for theming)
    def frm(parent, bg="base"):
        w = tk.Frame(parent, bd=0, highlightthickness=0)
        reg.append((w, ("frm", bg)))
        return w

    def lab(parent, text, fg="text", bg="base", size=10, bold=False, wrap=0):
        w = tk.Label(parent, text=text, font=(FONT[0], size, "bold" if bold else "normal"), anchor="w", justify="left",
                     bd=0, highlightthickness=0, wraplength=wrap)
        reg.append((w, ("lbl", fg, bg)))
        return w

    def autowrap(label, container, margin=0):
        container.bind("<Configure>", lambda e: label.configure(wraplength=max(140, e.width - margin)), add="+")

    def rbtn(parent, text, command=None, kind="normal", circle=False, bg="base"):
        w = U.RoundButton(parent, text, command, colors=col, kind=kind, circle=circle, bgkey=bg,
                          font=(FONT[0], 11 if kind in ("accent", "nav") else 10, "bold"))
        reg.append((w, "redraw"))
        return w

    def field(parent, var, bg="base"):
        w = U.RoundEntry(parent, var, col, bgkey=bg, font=FONT)
        reg.append((w, "redraw"))
        return w

    def panel(parent, fill="mantle", bg="base", radius=16, pad=14, padx=None):
        w = U.RoundPanel(parent, col, fill=fill, bgkey=bg, radius=radius, pad=pad, padx=padx)
        reg.append((w, "redraw"))
        return w

    def scroll(parent, bg="base"):
        w = U.ScrollArea(parent, col, bgkey=bg)
        reg.append((w, "redraw"))
        return w

    def badge(parent, bg="mantle"):
        w = U.Badge(parent, col, bgkey=bg)
        reg.append((w, "redraw"))
        return w

    def paint():
        c = col()
        root.configure(bg=c["base"])
        for w, kind in reg:
            if kind == "redraw":
                w.redraw()
            elif kind[0] == "frm":
                w.configure(bg=c[kind[1]])
            elif kind[0] == "lbl":
                w.configure(bg=c[kind[2]], fg=c[kind[1]])
            elif kind[0] == "log":
                w.configure(bg=c[kind[1]], fg=c["text"], insertbackground=c["text"], selectbackground=c["accent"])
                w.tag_configure("ok", foreground=c["ok"])
                w.tag_configure("err", foreground=c["err"])

    # ---------------------------------------------------------------- layout: sidebar (1/6) + content (5/6)
    root.columnconfigure(0, weight=1, uniform="cols")
    root.columnconfigure(1, weight=5, uniform="cols")
    root.rowconfigure(0, weight=1)
    side = frm(root, "mantle")
    side.grid(row=0, column=0, sticky="nsew")
    main = frm(root, "base")
    main.grid(row=0, column=1, sticky="nsew", padx=22, pady=18)
    main.rowconfigure(0, weight=1)
    main.columnconfigure(0, weight=1)

    lab(side, "W2S\nStickers", "accent", "mantle", 17, True).pack(fill="x", padx=18, pady=(22, 2))
    ssub = lab(side, tr("subtitle"), "sub", "mantle", 9)
    ssub.pack(fill="x", padx=18, pady=(0, 18))
    side.bind("<Configure>", lambda e: ssub.configure(wraplength=max(60, e.width - 36)))

    tabs, navs, hooks = {}, {}, {}

    def show(name):
        tabs[name].tkraise()
        for k, b in navs.items():
            b.set_selected(k == name)
        if name in hooks:
            hooks[name]()

    for key, label in (("guide", "tab_guide"), ("conv", "tab_conv"), ("hist", "tab_hist")):
        navs[key] = rbtn(side, tr(label), (lambda k=key: show(k)), kind="nav", bg="mantle")
        navs[key].pack(fill="x", padx=12, pady=3)
    rbtn(side, "◐", lambda: (state.update(theme="latte" if state["theme"] == "mocha" else "mocha"), paint()),
         circle=True, bg="mantle").pack(side="bottom", pady=16)
    for key in ("guide", "conv", "hist"):
        tabs[key] = frm(main)
        tabs[key].grid(row=0, column=0, sticky="nsew")

    # ---------------------------------------------------------------- GUIDE: a stepper of cards
    gscroll = scroll(tabs["guide"])
    gscroll.pack(fill="both", expand=True)
    gi = gscroll.inner
    lab(gi, tr("g_title"), "accent", "base", 16, True).pack(fill="x", pady=(0, 6))
    cards = {}

    def card(num, title_key):
        p = panel(gi)
        p.pack(fill="x", pady=6, padx=(0, 10))
        head = frm(p.inner, "mantle")
        head.pack(fill="x")
        b = badge(head)
        b.set(str(num))
        b.pack(side="left")
        lab(head, tr(title_key), "text", "mantle", 12, True).pack(side="left", padx=12)
        body = frm(p.inner, "mantle")
        body.pack(fill="x", pady=(10, 0), padx=(44, 0))
        cards[num] = b
        return body

    body1 = card(1, "g1")
    reqs = {}
    for key in ("signal", "firefox", "addon"):
        r = frm(body1, "mantle")
        r.pack(fill="x", pady=3)
        status = lab(r, "", "err", "mantle", 11, True)
        status.pack(side="left")
        b = rbtn(r, tr("req_download"), None, bg="mantle")
        reqs[key] = (status, b)
    body2 = card(2, "g2")
    t2 = lab(body2, tr("g2_txt"), "text", "mantle")
    t2.pack(fill="x")
    autowrap(t2, body2, 10)
    rbtn(body2, tr("g2_btn"), lambda: webbrowser.open("https://web.whatsapp.com"), bg="mantle").pack(anchor="w", pady=(8, 0))
    body3 = card(3, "g3")
    t3 = lab(body3, tr("g3_txt"), "text", "mantle")
    t3.pack(fill="x")
    autowrap(t3, body3, 10)
    rbtn(body3, tr("g3_btn"), lambda: show("conv"), kind="accent", bg="mantle").pack(anchor="w", pady=(8, 0))
    body4 = card(4, "g4")
    t4 = lab(body4, tr("g4_txt"), "text", "mantle")
    t4.pack(fill="x")
    autowrap(t4, body4, 10)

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
        browser_ok = bool(r["firefox"] or r.get("chromium"))
        all_ok = True
        for key, (status, b) in reqs.items():
            ok = browser_ok if key == "firefox" else bool(r[key])
            if key == "addon" and not r["firefox"] and r.get("chromium"):
                status.configure(text="•  " + tr("req_chrome_ext"), fg=col()["sub"])
                reg[:] = [(w, k) for w, k in reg if w is not status] + [(status, ("lbl", "sub", "mantle"))]
                b.pack_forget()
                continue
            fgk = "ok" if ok else "err"
            reg[:] = [(w, k) for w, k in reg if w is not status] + [(status, ("lbl", fgk, "mantle"))]
            status.configure(text=("✓  " if ok else "✗  ") + names[key], fg=col()[fgk])
            all_ok = all_ok and ok
            if ok or key not in actions or (key == "addon" and not r["firefox"]):
                b.pack_forget()
                if key == "addon" and not ok and not r["firefox"]:
                    status.configure(text="✗  " + names[key] + "  (" + tr("req_ff_first") + ")")
            else:
                text, cmd = actions[key]
                b.configure(text=text, command=cmd)
                if not b.winfo_ismapped():
                    b.pack(side="right")
        cards[1].set("1", ok=all_ok)
        cards[3].set("3", ok=bool(state["out"]))
        cards[4].set("4", ok=bool(state["link"]))

    hooks["guide"] = refresh_reqs
    root.bind("<FocusIn>", lambda e: e.widget is root and refresh_reqs())

    # ---------------------------------------------------------------- CONVERT: form / progress / review / done in one cell
    convbox = tabs["conv"]
    convbox.rowconfigure(0, weight=1)
    convbox.columnconfigure(0, weight=1)
    views = {}
    for key in ("form", "progress", "review", "done"):
        views[key] = frm(convbox)
        views[key].grid(row=0, column=0, sticky="nsew")

    cur = {"flow": "form"}

    def flow(name):
        cur["flow"] = name
        views[name].tkraise()

    # ---- form
    zip_var, title_var, author_var, emoji_var, out_var = (tk.StringVar() for _ in range(5))
    title_var.set("Mis stickers" if ES else "My stickers")
    author_var.set("yo" if ES else "me")
    emoji_var.set("\U0001F600")
    vf = views["form"]
    lab(vf, tr("f_title"), "accent", "base", 16, True).pack(fill="x", pady=(0, 10))
    lab(vf, tr("f_zip")).pack(fill="x", pady=(0, 4))
    zrow = frm(vf)
    zrow.pack(fill="x")
    field(zrow, zip_var).pack(side="left", fill="x", expand=True)

    def set_zip(p):
        zip_var.set(p)
        out_var.set(str(Path(p).with_suffix("")) + "-signal")

    def pick():
        p = filedialog.askopenfilename(filetypes=[(tr("filetypes"), "*.zip")])
        if p:
            set_zip(p)

    rbtn(zrow, tr("pick"), pick).pack(side="left", padx=(8, 0))
    lab(vf, tr("pack")).pack(fill="x", pady=(12, 4))
    field(vf, title_var).pack(fill="x")
    lab(vf, tr("author")).pack(fill="x", pady=(12, 4))
    field(vf, author_var).pack(fill="x")
    adv = frm(vf)
    adv_open = {"v": False}
    adv_btn = rbtn(vf, tr("f_adv") + "  ▾", None)
    adv_btn.pack(anchor="w", pady=(14, 0))

    def toggle_adv():
        adv_open["v"] = not adv_open["v"]
        adv_btn.configure(text=tr("f_adv") + ("  ▴" if adv_open["v"] else "  ▾"))
        if adv_open["v"]:
            adv.pack(fill="x", after=adv_btn, pady=(8, 0))
        else:
            adv.pack_forget()

    adv_btn.configure(command=toggle_adv)
    lab(adv, tr("emoji")).pack(fill="x", pady=(0, 4))
    field(adv, emoji_var).pack(fill="x")
    lab(adv, tr("out")).pack(fill="x", pady=(10, 4))
    field(adv, out_var).pack(fill="x")
    msg = lab(vf, "", "err", "base", 10, True, wrap=600)
    msg.pack(fill="x", pady=(12, 0))
    go_btn = rbtn(vf, tr("f_go"), None, kind="accent")
    go_btn.pack(pady=(16, 0))

    def set_msg(text, kind="err"):
        msg.configure(text=text, fg=col()["err" if kind == "err" else "ok"])
        reg[:] = [(w, k) for w, k in reg if w is not msg] + [(msg, ("lbl", "err" if kind == "err" else "ok", "base"))]

    # ---- progress
    vp = views["progress"]
    vp.rowconfigure(2, weight=1)
    vp.columnconfigure(0, weight=1)
    p_title = lab(vp, "", "accent", "base", 16, True)
    p_title.grid(row=0, column=0, sticky="ew", pady=(40, 14))
    pbar = U.RoundProgress(vp, col, bgkey="base")
    reg.append((pbar, "redraw"))
    pbar.grid(row=1, column=0, sticky="ew")
    p_detail = lab(vp, "", "sub")
    p_detail.grid(row=2, column=0, sticky="nw", pady=(8, 0))
    log_open = {"v": False}
    log_btn = rbtn(vp, tr("p_details"), None)
    log_btn.grid(row=3, column=0, sticky="w", pady=(12, 8))
    log_panel = panel(vp, fill="mantle", bg="base", radius=14, pad=10)
    logbox = tk.Text(log_panel.inner, relief="flat", bd=0, highlightthickness=0, wrap="word", font=FONT, width=10, height=8,
                     state="disabled")
    reg.append((logbox, ("log", "mantle")))
    lsb = U.RoundScrollbar(log_panel.inner, logbox.yview, col, bgkey="mantle")
    reg.append((lsb, "redraw"))
    logbox.configure(yscrollcommand=lsb.set)
    lsb.pack(side="right", fill="y")
    logbox.pack(side="left", fill="both", expand=True)

    def toggle_log():
        log_open["v"] = not log_open["v"]
        log_btn.configure(text=tr("p_hide") if log_open["v"] else tr("p_details"))
        if log_open["v"]:
            log_panel.grid(row=4, column=0, sticky="nsew")
            vp.rowconfigure(2, weight=0)
            vp.rowconfigure(4, weight=1)
        else:
            log_panel.grid_forget()
            vp.rowconfigure(4, weight=0)
            vp.rowconfigure(2, weight=1)

    log_btn.configure(command=toggle_log)

    def append(s):
        tag = "err" if s.lstrip().startswith(("ERROR", "FAIL", "error")) or "✗" in s else \
            ("ok" if s.lstrip().startswith(("ok", "Listo", "Done")) else "")
        logbox.configure(state="normal")
        logbox.insert("end", s, tag)
        logbox.see("end")
        logbox.configure(state="disabled")

    dots = {"base": "", "n": 1}

    def tick_dots():
        """Animated ellipsis on the progress title: ".", "..", "...", "", "." ..."""
        if cur["flow"] == "progress":
            p_title.configure(text=dots["base"] + "." * dots["n"])
            dots["n"] = (dots["n"] + 1) % 4
        root.after(400, tick_dots)

    def show_progress(title, frac=None, detail=""):
        dots["base"] = title.rstrip("….")  # the dots come from tick_dots
        p_title.configure(text=dots["base"] + "." * dots["n"])
        p_detail.configure(text=detail)
        if frac is None:
            pbar.start()
        else:
            pbar.set(frac)
        flow("progress")

    # ---- review (preview + emoji editing + upload)
    vr = views["review"]
    vr.rowconfigure(3, weight=1)
    vr.columnconfigure(0, weight=1)
    r_title = lab(vr, "", "accent", "base", 16, True)
    r_title.grid(row=0, column=0, sticky="ew")
    r_hint = lab(vr, tr("r_hint"), "sub")
    r_hint.grid(row=1, column=0, sticky="ew", pady=(2, 8))
    r_banner = frm(vr)
    r_banner.grid(row=2, column=0, sticky="ew")
    rscroll = scroll(vr)
    rscroll.grid(row=3, column=0, sticky="nsew")
    r_bottom = frm(vr)
    r_bottom.grid(row=4, column=0, sticky="ew", pady=(10, 0))
    thumbs = {}     # stem -> {"cv", "frames", "durs", "total", "shown", "pill"}
    anim = {"on": False}

    def clear_review():
        for w in rscroll.inner.winfo_children():
            w.destroy()
        for w in r_banner.winfo_children():
            w.destroy()
        for w in r_bottom.winfo_children():
            w.destroy()
        thumbs.clear()
        reg[:] = [(w, k) for w, k in reg if _alive(w)]

    def _alive(w):
        try:
            return bool(w.winfo_exists())
        except tk.TclError:
            return False

    def edit_emoji(stem):
        import w2s_convert as c
        man = json.loads((Path(state["out"]) / "manifest.json").read_text("utf-8"))
        cur = next((s["emoji"] for s in man["stickers"] if Path(s["file"]).stem == stem), "")
        top = tk.Toplevel(root)
        top.title(tr("e_title").format(n=stem))
        top.transient(root)
        top.resizable(False, False)
        top.configure(bg=col()["base"])
        box = tk.Frame(top, bg=col()["base"], padx=24, pady=20)
        box.pack()
        c0 = col()

        def L(text, fg="text", size=10, bold=False):
            return tk.Label(box, text=text, bg=c0["base"], fg=c0[fg], font=(FONT[0], size, "bold" if bold else "normal"), anchor="w")

        L(tr("e_title").format(n=stem), "accent", 13, True).pack(fill="x")
        var = tk.StringVar(value=cur)
        err = L("", "err")

        def apply(value):
            value = (value or "").strip()
            if not (c.is_single_emoji(value) and c.utf8_ok(value)):
                err.configure(text=tr("e_bad"))
                return
            mp = Path(state["out"]) / "manifest.json"
            try:
                data = json.loads(mp.read_text("utf-8"))
                for s in data["stickers"]:
                    if Path(s["file"]).stem == stem:
                        s["emoji"] = value
                tmp = mp.with_name("manifest.json.tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
                tmp.replace(mp)
            except OSError as ex:
                err.configure(text=str(ex)[:120])
                return
            if stem in thumbs:
                thumbs[stem]["pill"].configure(text=value)
            top.destroy()

        alts = [e for e, _p in state["suggest"].get(stem, [])]
        if alts:
            L(tr("e_suggest"), "sub").pack(fill="x", pady=(12, 4))
            chips = tk.Frame(box, bg=c0["base"])
            chips.pack(fill="x")
            for e in alts:
                U.RoundButton(chips, e, (lambda v=e: apply(v)), colors=col, font=(FONT[0], 14, "bold")).pack(side="left", padx=(0, 8))
        L(tr("e_custom"), "sub").pack(fill="x", pady=(14, 4))
        ent = U.RoundEntry(box, var, col, font=(FONT[0], 12))
        ent.pack(fill="x")
        ent.redraw()
        err.pack(fill="x", pady=(6, 0))
        U.RoundButton(box, tr("e_ok"), lambda: apply(var.get()), colors=col, kind="accent").pack(anchor="e", pady=(10, 0))
        top.update_idletasks()
        top.geometry(f"+{root.winfo_rootx() + 120}+{root.winfo_rooty() + 120}")
        top.grab_set()
        ent.entry.focus_set()

    def load_thumbs(out, stems):
        """Worker: decode each sticker (APNG) into small frames; the main thread makes the PhotoImages."""
        import base64
        from PIL import Image, ImageSequence
        for stem in stems:
            try:
                im = Image.open(Path(out) / f"{stem}.png")
                frames, durs = [], []
                for fr in ImageSequence.Iterator(im):
                    f = fr.convert("RGBA")
                    f.thumbnail((96, 96), Image.LANCZOS)
                    buf = io.BytesIO()
                    f.save(buf, "PNG")
                    frames.append(base64.b64encode(buf.getvalue()))
                    durs.append(max(int(fr.info.get("duration", 100) or 100), 20))
                    if len(frames) >= 60:
                        break
                q.put(("thumb", str(out), stem, frames, durs))
            except Exception:
                q.put(("thumb", str(out), stem, [], []))

    def tick():
        if not anim["on"]:
            return
        now = int(time.time() * 1000)
        for t in thumbs.values():
            if len(t["frames"]) > 1 and t["total"]:
                ph = now % t["total"]
                acc = 0
                for i, d in enumerate(t["durs"]):
                    acc += d
                    if ph < acc:
                        break
                if i != t["shown"]:
                    t["cv"].itemconfigure(t["img"], image=t["frames"][i])
                    t["shown"] = i
        root.after(40, tick)

    def build_review(result, overlaps):
        ok, bad, problems, out = result
        clear_review()
        man = json.loads((Path(out) / "manifest.json").read_text("utf-8"))
        r_title.configure(text=f"{tr('r_title')}: «{man['title']}» · {len(man['stickers'])} stickers")
        # notices
        def notice(text, kind="err", extra=None):
            p = panel(r_banner, fill="mantle", bg="base", radius=14, pad=10)
            p.pack(fill="x", pady=(0, 8))
            l = lab(p.inner, text, "err" if kind == "err" else "text", "mantle", 10, False)
            l.pack(side="left", fill="x", expand=True)
            autowrap(l, p, 190 if extra else 40)
            if extra:
                rbtn(p.inner, extra[0], extra[1], bg="mantle").pack(side="right", padx=(8, 0))
        if bad:
            notice(tr("r_failed").format(n=bad))
        if problems:
            notice(tr("r_problems") + " " + "; ".join(problems[:3]))
        if overlaps:
            pk, n = overlaps[0]
            notice(tr("r_dup").format(n=n, m=len(man["stickers"]), title=pk.get("title", "?"), date=pk.get("date", "?")),
                   extra=(tr("r_dup_link"), lambda: (root.clipboard_clear(), root.clipboard_append(pk.get("link", "")))))
        # grid of stickers
        grid = rscroll.inner
        cols = 5
        for ci in range(cols):
            grid.columnconfigure(ci, weight=1, uniform="thumbs")
        for i, s in enumerate(man["stickers"]):
            stem = Path(s["file"]).stem
            cell = panel(grid, fill="mantle", bg="base", radius=14, pad=8)
            cell.grid(row=i // cols, column=i % cols, padx=5, pady=5, sticky="n")
            cv = tk.Canvas(cell.inner, width=96, height=96, highlightthickness=0, bd=0)
            reg.append((cv, ("frm", "mantle")))
            cv.pack()
            img = cv.create_image(48, 48)
            pill = rbtn(cell.inner, s["emoji"], (lambda st=stem: edit_emoji(st)), bg="mantle")
            pill.pack(pady=(6, 0))
            thumbs[stem] = {"cv": cv, "img": img, "frames": [], "durs": [], "total": 0, "shown": -1, "pill": pill}
        paint()
        threading.Thread(target=load_thumbs, args=(out, list(thumbs)), daemon=True).start()
        # bottom bar
        import signal_import as si
        bottom = frm(r_bottom)
        bottom.pack(fill="x")
        warn = lab(bottom, tr("r_warn"), "sub", "base", 9)
        warn.pack(fill="x")
        autowrap(warn, bottom, 0)
        bar = frm(bottom)
        bar.pack(fill="x", pady=(8, 0))
        can_upload = bool(si.find_signal()) and not problems and ok
        if not si.find_signal():
            lab(bar, tr("r_nosignal"), "err", "base", 10, False, wrap=520).pack(side="left", fill="x", expand=True)
        if can_upload:
            rbtn(bar, tr("r_again") if overlaps else tr("r_upload"), start_upload, kind="accent").pack(side="right")
        rbtn(bar, tr("r_cancel"), lambda: (end_anim(), flow("form")), ).pack(side="right", padx=8)
        rbtn(bar, tr("r_folder"), lambda: open_folder(out)).pack(side="right")
        paint()
        flow("review")
        anim["on"] = True
        tick()

    def end_anim():
        anim["on"] = False

    # ---- done
    vd = views["done"]
    d_title = lab(vd, tr("d_title"), "accent", "base", 20, True)
    d_title.pack(fill="x", pady=(40, 6))
    d_sub = lab(vd, "", "ok", "base", 11, True)
    d_sub.pack(fill="x", pady=(0, 18))
    lab(vd, tr("d_link")).pack(fill="x", pady=(0, 4))
    link_var = tk.StringVar()
    field(vd, link_var).pack(fill="x")
    drow = frm(vd)
    drow.pack(fill="x", pady=(14, 0))
    copy_btn = rbtn(drow, tr("d_copy"), None, kind="accent")
    copy_btn.pack(side="left")
    rbtn(drow, tr("d_open"), lambda: webbrowser.open(link_var.get())).pack(side="left", padx=8)
    rbtn(drow, tr("r_folder"), lambda: open_folder(state["out"]) if state["out"] else None).pack(side="left")

    def do_copy():
        root.clipboard_clear()
        root.clipboard_append(link_var.get())
        copy_btn.configure(text=tr("d_copied"))
        root.after(1800, lambda: copy_btn.configure(text=tr("d_copy")))

    copy_btn.configure(command=do_copy)

    def another():
        state.update(out=None, link=None, problems=None)
        zip_var.set("")
        flow("form")

    rbtn(vd, tr("d_another"), another).pack(anchor="w", pady=(24, 0))

    def show_done(link, installed):
        link_var.set(link)
        d_sub.configure(text=tr("d_installed") if installed else tr("d_notinst"))
        reg[:] = [(w, k) for w, k in reg if w is not d_sub] + [(d_sub, ("lbl", "ok" if installed else "text", "base"))]
        paint()
        flow("done")

    # ---------------------------------------------------------------- history
    hscroll = scroll(tabs["hist"])
    hscroll.pack(fill="both", expand=True)

    def refresh_history():
        for w in hscroll.inner.winfo_children():
            w.destroy()
        reg[:] = [(w, k) for w, k in reg if _alive(w)]
        lab(hscroll.inner, tr("h_title"), "accent", "base", 16, True).pack(fill="x", pady=(0, 8))
        packs = history.load()["packs"]
        if not packs:
            lab(hscroll.inner, tr("h_empty"), "sub").pack(fill="x")
        for p in packs:
            card_ = panel(hscroll.inner)
            card_.pack(fill="x", pady=5, padx=(0, 10))
            top = frm(card_.inner, "mantle")
            top.pack(fill="x")
            lab(top, f"{p.get('title', '?')}", "text", "mantle", 12, True).pack(side="left")
            lab(top, f"   {p.get('n', '?')} stickers · {p.get('date', '')}", "sub", "mantle").pack(side="left")
            row = frm(card_.inner, "mantle")
            row.pack(fill="x", pady=(8, 0))
            link = p.get("link", "")
            rbtn(row, tr("d_copy"), (lambda lk=link: (root.clipboard_clear(), root.clipboard_append(lk))), bg="mantle").pack(side="left")
            rbtn(row, tr("d_open"), (lambda lk=link: webbrowser.open(lk)), bg="mantle").pack(side="left", padx=8)
        paint()

    hooks["hist"] = refresh_history

    # ---------------------------------------------------------------- flows
    def go():
        zp = zip_var.get().strip()
        if not zp or not Path(zp).is_file():
            set_msg(tr("f_nozip"))
            return
        set_msg("")
        state.update(out=None, problems=None, converting=True, suggest={}, hashes=[], link=None, zip=zp)
        logbox.configure(state="normal")
        logbox.delete("1.0", "end")
        logbox.configure(state="disabled")
        show_progress(tr("p_convert"), 0.0, "")
        form = (out_var.get().strip() or str(Path(zp).with_suffix("")) + "-signal", title_var.get().strip(),
                author_var.get().strip(), emoji_var.get().strip())

        def work():
            old = sys.stdout, sys.stderr
            sys.stdout = sys.stderr = _QueueWriter(q)
            try:
                try:
                    hs = history.source_hashes(zp)
                except Exception:
                    hs = []
                hk = {}
                res = run_conversion(zp, form[0], form[1], form[2], form[3],
                                     log=lambda m: q.put(m + "\n"), progress=lambda s, d, t: q.put(("prog", s, d, t)), hooks=hk)
                q.put(("converted", res, hk.get("suggest", {}), hs))
            except Exception as e:  # shown to the user, never a silent crash
                q.put(("error", "convert", str(e)))
            finally:
                sys.stdout, sys.stderr = old

        threading.Thread(target=work, daemon=True).start()

    go_btn.configure(command=go)

    def start_upload():
        import signal_import as si
        import validate
        out = state["out"]
        if not out or state["converting"] or state["uploading"]:
            return
        exe = si.find_signal()
        if not exe:
            U.themed_dialog(root, col, tr("err_title"), tr("up_noexe"), [(tr("ok_btn"), "ok", "accent")], FONT)
            return
        problems = validate.validate(out)  # emojis may have been edited: check once more
        if problems:
            U.themed_dialog(root, col, tr("err_title"), tr("r_problems") + "\n" + "\n".join(problems[:5]),
                            [(tr("ok_btn"), "ok", "accent")], FONT)
            return
        try:
            t, a, items = si.load_pack(out)
        except si.SignalError as e:
            U.themed_dialog(root, col, tr("err_title"), str(e), [(tr("ok_btn"), "ok", "accent")], FONT)
            return
        if U.themed_dialog(root, col, tr("title"), tr("r_confirm").format(title=t, author=a, n=len(items)),
                           [(tr("r_cancel"), "no", "normal"), (tr("r_upload"), "yes", "accent")], FONT) != "yes":
            return
        end_anim()
        state["uploading"] = True
        state.update(title=t, author=a)
        show_progress(tr("p_closing") if si.signal_running() else tr("p_launching"), None, "")

        def work_up():
            try:
                r = si.upload_pack(out, exe=exe, log=lambda m: q.put(m + "\n"), close_running=True,
                                   stage=lambda s: q.put(("stage", s)))
                q.put(("uploaded", r, len(items)))
            except si.SignalError as e:
                q.put(("error", "upload", str(e)))
            except Exception as e:  # never a silent crash
                q.put(("error", "upload", f"{type(e).__name__}: {e}"))

        threading.Thread(target=work_up, daemon=True).start()

    STAGE_TXT = {"convert": "p_convert", "model": "p_model", "emoji": "p_emoji", "validate": "p_validate"}

    def handle(item):
        kind = item[0]
        if kind == "prog":
            _, stage, done, total = item
            frac = None
            detail = ""
            if stage == "convert" and total:
                frac, detail = done / total * 0.6, f"{done}/{total}"
            elif stage == "model":
                frac = 0.6 + (done / total * 0.3 if total else 0)
                detail = f"{done // (1 << 20)} / {max(total // (1 << 20), 1)} MB" if total else ""
            elif stage == "emoji":
                frac = None
            elif stage == "validate":
                frac = 0.98
            show_progress(tr(STAGE_TXT[stage]), frac, detail)
        elif kind == "stage":
            show_progress(tr("p_" + item[1]), None, "")
        elif kind == "converted":
            _, res, suggest, hs = item
            ok, bad, problems, out = res
            state.update(converting=False, out=out, problems=problems, suggest=suggest, hashes=hs)
            pbar.stop()
            if not ok:
                import shutil
                shutil.rmtree(out, ignore_errors=True)  # an empty result folder we just created
                state["out"] = None
                set_msg(tr("r_failed").format(n=bad) + " " + tr("f_allfail"))
                flow("form")
                return
            build_review(res, history.overlaps(hs))
            cards[3].set("3", ok=True)
        elif kind == "uploaded":
            _, r, n = item
            pbar.stop()
            state.update(uploading=False, link=r["link"])
            try:
                history.add({"title": state["title"], "author": state["author"], "n": n, "link": r["link"],
                             "pack_id": r["pack_id"], "installed": bool(r.get("installed")), "hashes": state["hashes"]})
                history.mark_first_run_done()
            except OSError:
                pass
            root.clipboard_clear()
            root.clipboard_append(r["link"])
            show_done(r["link"], bool(r.get("installed")))
        elif kind == "error":
            _, where, text = item
            pbar.stop()
            state.update(converting=False, uploading=False)
            if where == "convert":
                set_msg(text)
                flow("form")
            else:
                flow("review")
                anim["on"] = True
                tick()
            append(f"\nERROR: {text}\n")
            U.themed_dialog(root, col, tr("err_title"), text, [(tr("ok_btn"), "ok", "accent")], FONT)
        elif kind == "thumb":
            _, out, stem, frames, durs = item
            t = thumbs.get(stem)
            if t is None or str(state["out"]) != out or not frames:
                return
            t["frames"] = [tk.PhotoImage(master=root, data=f) for f in frames]
            t["durs"], t["total"] = durs, sum(durs)
            t["cv"].itemconfigure(t["img"], image=t["frames"][0])
            t["shown"] = 0
        else:
            append(item)

    def pump():
        try:
            while True:
                item = q.get_nowait()
                try:
                    if isinstance(item, tuple):
                        handle(item)
                    else:
                        append(item)
                except Exception as e:  # a bug in one message must not freeze the whole window
                    append(f"\nERROR: {type(e).__name__}: {e}\n")
                    state.update(converting=False, uploading=False)
                    pbar.stop()
                    flow("form")
                    set_msg(f"{type(e).__name__}: {e}")
        except queue.Empty:
            pass
        root.after(100, pump)

    def on_close():
        if state["uploading"] or state["converting"]:
            U.themed_dialog(root, col, tr("title"), tr("busy_close"), [(tr("ok_btn"), "ok", "accent")], FONT)
            return  # closing now would leave Signal open in debugging mode mid-upload
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)

    # test hooks (screenshots, --gui-smoke) and first-run behaviour
    root.w2s = {"show": show, "flow": flow, "build_review": build_review, "show_done": show_done, "show_progress": show_progress,
                "state": state, "paint": paint, "q": q, "set_zip": set_zip, "toggle_log": toggle_log, "toggle_adv": toggle_adv,
                "refresh_history": refresh_history, "handle": handle}
    first_done = history.load()["first_run_done"]
    show("conv" if first_done else "guide")
    flow("form")
    paint()
    pump()
    tick_dots()
    if preselected:
        set_zip(preselected)
        show("conv")
    if smoke:
        root.after(1500, root.destroy)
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
        import history  # noqa: F401
        import setup_check  # noqa: F401
        import ui_widgets  # noqa: F401
        return 0 if emoji_labels.LABELS and onnxruntime.get_available_providers() and tokenizers and websocket else 1
    if argv and argv[0] == "--suggest":  # emoji_suggest.py CLI inside the frozen app (also used to test the model)
        import emoji_suggest
        sys.argv = ["w2s-stickers --suggest"] + argv[1:]
        emoji_suggest.main()
        return 0
    if argv and argv[0] == "--gui-smoke":  # CI: build the window, let it run a moment, close it (exit code 0 = it opens)
        gui(smoke=True)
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
