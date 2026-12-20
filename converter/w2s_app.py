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


def gui(preselected=None):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title(tr("title"))
    root.geometry("640x520")
    pad = {"padx": 10, "pady": 4}
    zip_var, title_var, author_var, emoji_var, out_var = (tk.StringVar() for _ in range(5))
    title_var.set("Mis stickers" if ES else "My stickers")
    author_var.set("yo" if ES else "me")
    emoji_var.set("\U0001F600")
    q = queue.Queue()

    ttk.Label(root, text=tr("step1"), font=("", 11, "bold")).pack(anchor="w", **pad)
    row = ttk.Frame(root)
    row.pack(fill="x", **pad)
    ttk.Entry(row, textvariable=zip_var).pack(side="left", fill="x", expand=True)

    def set_zip(p):
        zip_var.set(p)
        out_var.set(str(Path(p).with_suffix("")) + "-signal")

    def pick():
        p = filedialog.askopenfilename(filetypes=[(tr("filetypes"), "*.zip")])
        if p:
            set_zip(p)

    ttk.Button(row, text=tr("pick"), command=pick).pack(side="left", padx=(6, 0))
    form = ttk.Frame(root)
    form.pack(fill="x", **pad)
    for i, (key, var) in enumerate((("pack", title_var), ("author", author_var), ("emoji", emoji_var), ("out", out_var))):
        ttk.Label(form, text=tr(key)).grid(row=i, column=0, sticky="w", pady=2)
        ttk.Entry(form, textvariable=var).grid(row=i, column=1, sticky="ew", padx=(8, 0), pady=2)
    form.columnconfigure(1, weight=1)
    btn = ttk.Button(root, text=tr("go"))
    btn.pack(**pad)
    logbox = tk.Text(root, height=14, wrap="word", state="disabled")
    logbox.pack(fill="both", expand=True, **pad)
    state = {"out": None}

    def append(s):
        logbox.configure(state="normal")
        logbox.insert("end", s)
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

    pump_all()
    if preselected:
        set_zip(preselected)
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
