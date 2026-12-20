#!/usr/bin/env python3
"""w2s-stickers app: double-click GUI (tkinter) over the converter; same binary also runs headless.

  w2s-stickers                      -> window (pick the ZIP exported by the Firefox add-on)
  w2s-stickers pack.zip             -> window with that ZIP preselected (drag a ZIP onto the exe)
  w2s-stickers --convert IN OUT ... -> no window, same options as w2s_convert.py (used by CI)
"""
import io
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


def run_conversion(zip_path, out_dir, title, author, emoji, log=print):
    """Convert + validate + write the next-steps file. Returns (converted, failed, problems, out_dir)."""
    import validate
    import w2s_convert as c
    out = unique_dir(out_dir)
    manifest, _report, failures = c.convert_pack(zip_path, out, default_emoji=emoji or "\U0001F600",
                                                 title=title or None, author=author or None)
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
        ("Arrastra el archivo w2s-stickers.xpi (está junto a esta aplicación) a una ventana de Firefox y pulsa «Añadir».", ""),
        ("2  Captura tus stickers", "s"),
        ("Abre web.whatsapp.com (pulsa F5 si ya estaba abierto). Aparece un panel flotante «W2S sticker capture». "
         "Marca «Auto-capture», abre el selector de stickers (favoritos, recientes o un pack) o un chat y haz scroll: "
         "verás aparecer las miniaturas. Escribe nombre del pack y autor y pulsa «Export ZIP»; se guarda en Descargas.", ""),
        ("3  Conviértelos", "s"),
        ("Ve a la pestaña «Convertir», elige ese ZIP y pulsa «Convertir». Al terminar se abre una carpeta con los "
         "PNG listos para Signal.", ""),
        ("4  Súbelos a Signal", "s"),
        ("En Signal Desktop: Archivo → «Crear/Subir pack de stickers». Arrastra los PNG, elige un emoji para cada uno, "
         "pon título y autor. Los packs no se pueden editar ni borrar: prueba antes con 2 stickers.", ""),
    ],
    False: [
        ("How to move your WhatsApp stickers to Signal", "h"),
        ("1  Install the add-on in Firefox (once)", "s"),
        ("Drag the file w2s-stickers.xpi (next to this app) into a Firefox window and click “Add”.", ""),
        ("2  Capture your stickers", "s"),
        ("Open web.whatsapp.com (press F5 if it was already open). A floating “W2S sticker capture” panel appears. "
         "Tick “Auto-capture”, open the sticker picker (favorites, recents or a pack) or a chat and scroll: "
         "thumbnails appear. Enter a pack name and author, then click “Export ZIP”; it is saved to Downloads.", ""),
        ("3  Convert them", "s"),
        ("Go to the “Convert” tab, pick that ZIP and click “Convert”. A folder with Signal-ready PNGs opens.", ""),
        ("4  Upload to Signal", "s"),
        ("In Signal Desktop: File → “Create/Upload Sticker Pack”. Drag the PNGs in, pick an emoji for each, set a title "
         "and author. Packs cannot be edited or deleted: try 2 stickers first.", ""),
    ],
}
T.update({
    "tab_guide": ("Guía", "Guide"),
    "tab_conv": ("Convertir", "Convert"),
    "subtitle": ("De WhatsApp a Signal", "From WhatsApp to Signal"),
    "theme": ("Claro / oscuro", "Light / dark"),
    "to_conv": ("Ir a convertir →", "Go to Convert →"),
})


def gui(preselected=None):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title(tr("title"))
    root.geometry("720x680")
    root.minsize(460, 480)
    st = ttk.Style(root)
    try:
        st.theme_use("clam")  # the only built-in theme that honors custom colors on every OS
    except tk.TclError:
        pass
    FONT = ("Segoe UI" if sys.platform == "win32" else "DejaVu Sans", 10)
    state = {"out": None, "theme": "mocha"}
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
                    padx=12, pady=10, **kw)
        plain.append((w, kind))
        return w

    head = ttk.Frame(root)
    head.pack(fill="x", padx=16, pady=(14, 0))
    ttk.Label(head, text="W2S Stickers", style="Title.TLabel").pack(side="left")
    ttk.Label(head, text="  " + tr("subtitle"), style="Sub.TLabel").pack(side="left", pady=(8, 0))
    ttk.Button(head, text="◐", width=3, command=lambda: (state.update(theme="latte" if state["theme"] == "mocha" else "mocha"), paint())
               ).pack(side="right")

    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=16, pady=12)
    tab_guide, tab_conv = ttk.Frame(nb), ttk.Frame(nb)
    nb.add(tab_guide, text=tr("tab_guide"))
    nb.add(tab_conv, text=tr("tab_conv"))

    # ---- guide tab
    gbox = ttk.Frame(tab_guide)
    gbox.pack(fill="both", expand=True, pady=(10, 8))
    gt = text_widget(gbox, "guide")
    gsb = ttk.Scrollbar(gbox, orient="vertical", command=gt.yview)
    gt.configure(yscrollcommand=gsb.set)
    gsb.pack(side="right", fill="y")
    gt.pack(side="left", fill="both", expand=True)
    for line, tag in GUIDE[ES]:
        gt.insert("end", line + "\n", tag)
    gt.configure(state="disabled")
    ttk.Button(tab_guide, text=tr("to_conv"), style="Accent.TButton", command=lambda: nb.select(tab_conv)).pack(anchor="e")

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

    ttk.Button(row, text=tr("pick"), command=pick).pack(side="left", padx=(8, 0))
    form = ttk.Frame(tab_conv)
    form.pack(fill="x", pady=10)
    for i, (key, var) in enumerate((("pack", title_var), ("author", author_var), ("emoji", emoji_var), ("out", out_var))):
        ttk.Label(form, text=tr(key)).grid(row=i, column=0, sticky="w", pady=3)
        ttk.Entry(form, textvariable=var).grid(row=i, column=1, sticky="ew", padx=(10, 0), pady=3)
    form.columnconfigure(1, weight=1)
    btn = ttk.Button(tab_conv, text=tr("go"), style="Accent.TButton")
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
        btn.configure(state="disabled")
        append(tr("busy") + "\n")
        threading.Thread(target=work, daemon=True, args=((zip_var.get(), out_var.get(), title_var.get().strip(),
                                                          author_var.get().strip(), emoji_var.get().strip()),)).start()

    btn.configure(command=go)

    def pump_all():
        try:
            while True:
                item = q.get_nowait()
                if isinstance(item, tuple) and item[0] == "__done__":
                    ok, bad, problems, out = item[1]
                    state["out"] = out
                    btn.configure(state="normal")
                    append(f"\n{tr('done')}: {out}\n")
                    if problems:
                        append("\n".join(problems) + "\n")
                    open_folder(out)
                    messagebox.showinfo(tr("title"), f"{tr('done')}: {ok} OK, {bad} ✗\n{out}\n\nPASOS-SIGNAL.txt")
                elif isinstance(item, tuple) and item[0] == "__error__":
                    btn.configure(state="normal")
                    append(f"\nERROR: {item[1]}\n")
                    messagebox.showerror(tr("title"), item[1])
                else:
                    append(item)
        except queue.Empty:
            pass
        root.after(100, pump_all)

    paint()
    pump_all()
    if preselected:
        set_zip(preselected)
        nb.select(tab_conv)
    root.mainloop()


def main(argv=None):
    multiprocessing.freeze_support()  # frozen Windows exe: pool workers re-enter here, never open a window
    argv = sys.argv[1:] if argv is None else argv
    for name in ("stdout", "stderr"):  # --windowed builds have no console: streams are None
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w"))
    if argv and argv[0] == "--convert":
        import w2s_convert
        return w2s_convert.main(argv[1:])
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    gui(argv[0] if argv and Path(argv[0]).is_file() else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
