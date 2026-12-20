"""Rounded Tk widgets (tkinter has none): buttons, text fields, panels, scrollbars, progress bars and a themed dialog.

Everything is drawn on Canvas with antialiased corner images (Pillow). Only four small corner images per
(radius, fill, background) are cached, the edges and the middle are plain rectangles, so resizing never allocates
new images. Without Pillow the corners fall back to Tk ovals (jagged but working).
`colors` is always a callable returning the current palette dict (keys: base mantle s0 s1 text sub accent on_accent ok err).
"""
import base64
import io
import tkinter as tk
import tkinter.font as tkfont

_CORNERS = {}


def _corners(master, r, fill):
    """Four antialiased r x r corner images with real transparency (tl, tr, bl, br), or None without Pillow."""
    key = (id(master.winfo_toplevel()), r, fill)
    if key not in _CORNERS:
        if len(_CORNERS) > 200:
            _CORNERS.clear()
        try:
            from PIL import Image, ImageColor, ImageDraw
            k = 6
            mask = Image.new("L", (2 * r * k, 2 * r * k), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, 2 * r * k - 1, 2 * r * k - 1), fill=255)
            mask = mask.resize((2 * r, 2 * r), Image.LANCZOS)
            im = Image.new("RGBA", (2 * r, 2 * r), ImageColor.getrgb(fill) + (255,))
            im.putalpha(mask)
            imgs = []
            for box in ((0, 0, r, r), (r, 0, 2 * r, r), (0, r, r, 2 * r), (r, r, 2 * r, 2 * r)):
                buf = io.BytesIO()
                im.crop(box).save(buf, "PNG")
                imgs.append(tk.PhotoImage(master=master, data=base64.b64encode(buf.getvalue())))
            _CORNERS[key] = tuple(imgs)
        except Exception:
            _CORNERS[key] = None
    return _CORNERS[key]


def draw_round(cv, x0, y0, x1, y1, r, fill, bg):
    """Rounded rectangle on canvas `cv`; returns the corner images (the caller must keep a reference)."""
    r = max(1, min(int(r), (x1 - x0) // 2, (y1 - y0) // 2))
    imgs = _corners(cv, r, fill)
    if imgs is None:
        cv.create_oval(x0, y0, x0 + 2 * r, y0 + 2 * r, fill=fill, outline=fill)
        cv.create_oval(x1 - 2 * r, y0, x1, y0 + 2 * r, fill=fill, outline=fill)
        cv.create_oval(x0, y1 - 2 * r, x0 + 2 * r, y1, fill=fill, outline=fill)
        cv.create_oval(x1 - 2 * r, y1 - 2 * r, x1, y1, fill=fill, outline=fill)
    else:
        cv.create_image(x0, y0, anchor="nw", image=imgs[0])
        cv.create_image(x1 - r, y0, anchor="nw", image=imgs[1])
        cv.create_image(x0, y1 - r, anchor="nw", image=imgs[2])
        cv.create_image(x1 - r, y1 - r, anchor="nw", image=imgs[3])
    cv.create_rectangle(x0 + r, y0, x1 - r, y1, fill=fill, outline=fill)
    if y1 - r > y0 + r:  # a zero-height rectangle would still be drawn as a 1 px line
        cv.create_rectangle(x0, y0 + r, x0 + r, y1 - r, fill=fill, outline=fill)
        cv.create_rectangle(x1 - r, y0 + r, x1, y1 - r, fill=fill, outline=fill)
    return imgs


def mix(c1, c2, t):
    a, b = [tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (c1, c2)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


class RoundButton(tk.Canvas):
    """Pill button. kinds: normal | accent | nav (sidebar item with .set_selected). circle=True for icon buttons."""

    def __init__(self, parent, text, command=None, colors=None, kind="normal", circle=False, font=None, bgkey="base"):
        super().__init__(parent, highlightthickness=0, bd=0, cursor="hand2")
        self._text, self._cmd, self._colors, self.kind = text, command, colors, kind
        self._bgkey, self.selected, self._imgs = bgkey, False, None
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
                fill = mix(fill, "#ffffff", 0.18)
            if self._down:
                fill = mix(c["accent"], "#000000", 0.18)
        else:
            fill, fg = c["s0"], c["text"]
            if self._hover:
                fill = c["s1"]
            if self._down:
                fill = mix(c["s1"], "#000000", 0.15)
        if self._state != "normal":
            fill, fg = c["s1"] if self.kind == "accent" else c["mantle"], c["sub"]
        self._imgs = draw_round(self, 0, 0, w, h, h // 2, fill, bg)
        if self.kind == "nav":
            self.create_text(h * 0.55, h / 2, text=self._text, fill=fg, font=self._font, anchor="w")
        else:
            self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self._font)


class RoundPanel(tk.Frame):
    """A rounded box. Put children in `.inner`. fill: palette key of the box, bgkey: what is behind it."""

    def __init__(self, parent, colors, fill="s0", bgkey="base", radius=14, pad=10, outline=None, padx=None):
        super().__init__(parent, bd=0, highlightthickness=0)
        padx = pad if padx is None else padx  # horizontal inset: must clear the rounded corners
        self._colors, self._fill, self._bgkey, self._r, self._pad, self._outline = colors, fill, bgkey, radius, pad, outline
        self._cv = tk.Canvas(self, highlightthickness=0, bd=0)
        self._cv.place(x=0, y=0, relwidth=1, relheight=1)
        self.inner = tk.Frame(self, bd=0, highlightthickness=0)
        self.inner.pack(fill="both", expand=True, padx=padx, pady=pad)  # the panel grows with its content
        self._imgs = None
        self._cv.bind("<Configure>", lambda e: self.redraw())

    def redraw(self):
        c = self._colors()
        w, h = self._cv.winfo_width(), self._cv.winfo_height()
        if w < 4:
            return
        self._cv.delete("all")
        bg = c[self._bgkey]
        self._cv.configure(bg=bg)
        self.configure(bg=bg)
        if self._outline:
            ocol = c[self._outline] if self._outline in c else self._outline
            self._imgs = [draw_round(self._cv, 0, 0, w, h, self._r, ocol, bg),
                          draw_round(self._cv, 1, 1, w - 1, h - 1, max(1, self._r - 1), c[self._fill], ocol)]
        else:
            self._imgs = draw_round(self._cv, 0, 0, w, h, self._r, c[self._fill], bg)
        self.inner.configure(bg=c[self._fill])


class RoundEntry(RoundPanel):
    """Single-line text field in a rounded box with an accent ring while focused. `.entry` is the tk.Entry."""

    def __init__(self, parent, textvariable, colors, bgkey="base", font=None, show=None):
        super().__init__(parent, colors, fill="s0", bgkey=bgkey, radius=19, pad=3, padx=16)
        self.entry = tk.Entry(self.inner, textvariable=textvariable, relief="flat", bd=0, highlightthickness=0,
                              font=font, show=show or "")
        self.entry.pack(fill="both", expand=True, ipady=6)
        self._focus = False
        self.entry.bind("<FocusIn>", lambda e: self._ring(True))
        self.entry.bind("<FocusOut>", lambda e: self._ring(False))
        self._outline = "s1"

    def _ring(self, on):
        self._outline = "accent" if on else "s1"
        self.redraw()

    def redraw(self):
        super().redraw()
        c = self._colors()
        self.entry.configure(bg=c["s0"], fg=c["text"], insertbackground=c["text"], selectbackground=c["accent"],
                             selectforeground=c["on_accent"], disabledbackground=c["s0"], disabledforeground=c["sub"])


class RoundScrollbar(tk.Canvas):
    """Slim rounded scrollbar; connect with text.configure(yscrollcommand=sb.set) and command=text.yview."""

    def __init__(self, parent, command, colors, bgkey="s0"):
        super().__init__(parent, width=12, highlightthickness=0, bd=0)
        self._cmd, self._colors, self._bgkey = command, colors, bgkey
        self._lo, self._hi, self._drag, self._imgs = 0.0, 1.0, None, None
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._move)

    def set(self, lo, hi):
        self._lo, self._hi = float(lo), float(hi)
        self.redraw()

    def _thumb(self):
        h = max(self.winfo_height(), 1)
        t0 = int(self._lo * h)
        t1 = max(int(self._hi * h), t0 + 24)
        return t0, min(t1, h)

    def redraw(self):
        c = self._colors()
        w, h = self.winfo_width(), self.winfo_height()
        if w < 3 or h < 3:
            return
        self.delete("all")
        bg = c[self._bgkey]
        self.configure(bg=bg)
        if self._hi - self._lo >= 0.999:
            return
        t0, t1 = self._thumb()
        self._imgs = draw_round(self, 2, t0, w - 2, t1, (w - 4) // 2, c["s1"], bg)

    def _press(self, e):
        t0, t1 = self._thumb()
        h = max(self.winfo_height(), 1)
        if t0 <= e.y <= t1:
            self._drag = e.y - t0
        else:
            self._drag = (t1 - t0) / 2
            self._move(e)

    def _move(self, e):
        h = max(self.winfo_height(), 1)
        self._cmd("moveto", max(0.0, min(1.0, (e.y - (self._drag or 0)) / h)))


class RoundProgress(tk.Canvas):
    """Pill progress bar: set(fraction) or start()/stop() for the animated indeterminate mode."""

    def __init__(self, parent, colors, bgkey="base"):
        super().__init__(parent, height=14, highlightthickness=0, bd=0)
        self._colors, self._bgkey, self._frac, self._ind, self._phase, self._imgs = colors, bgkey, 0.0, False, 0.0, None
        self._job = None
        self.bind("<Configure>", lambda e: self.redraw())

    def _cancel(self):
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None

    def set(self, frac):
        self._ind = False
        self._cancel()
        self._frac = max(0.0, min(1.0, frac))
        self.redraw()

    def start(self):
        if not self._ind:
            self._ind = True
            self._cancel()
            self._tick()

    def stop(self):
        self._ind = False
        self._cancel()

    def _tick(self):
        self._job = None
        if not self._ind:
            self.redraw()
            return
        self._phase = (self._phase + 0.02) % 1.0
        self.redraw()
        self._job = self.after(33, self._tick)

    def redraw(self):
        c = self._colors()
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4:
            return
        self.delete("all")
        bg = c[self._bgkey]
        self.configure(bg=bg)
        keep = [draw_round(self, 0, 0, w, h, h // 2, c["s0"], bg)]
        if self._ind:
            seg = w * 0.3
            x0 = -seg + (w + seg) * self._phase
            a, b = max(0, int(x0)), min(w, int(x0 + seg))
            if b - a > 4:
                keep.append(draw_round(self, a, 0, b, h, h // 2, c["accent"], c["s0"]))
        elif self._frac > 0:
            b = max(h, int(w * self._frac))
            keep.append(draw_round(self, 0, 0, b, h, h // 2, c["accent"], c["s0"]))
        self._imgs = keep


def themed_dialog(root, colors, title, message, buttons, font=("DejaVu Sans", 10)):
    """Modal, in the app's style. buttons: [(text, value, kind)]; returns the clicked value (None if closed)."""
    top = tk.Toplevel(root)
    top.title(title)
    top.transient(root)
    top.resizable(False, False)
    c = colors()
    top.configure(bg=c["base"])
    result = {"v": None}
    box = tk.Frame(top, bg=c["base"], padx=26, pady=22)
    box.pack()
    tk.Label(box, text=title, bg=c["base"], fg=c["accent"], font=(font[0], 14, "bold"), anchor="w").pack(fill="x")
    tk.Label(box, text=message, bg=c["base"], fg=c["text"], font=font, justify="left", anchor="w",
             wraplength=440).pack(fill="x", pady=(10, 18))
    row = tk.Frame(box, bg=c["base"])
    row.pack(anchor="e")
    for text, value, kind in buttons:
        def pick(v=value):
            result["v"] = v
            top.destroy()
        RoundButton(row, text, pick, colors=colors, kind=kind, font=(font[0], 10, "bold")).pack(side="left", padx=(8, 0))
    top.protocol("WM_DELETE_WINDOW", top.destroy)
    top.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - top.winfo_reqwidth()) // 2
    y = root.winfo_rooty() + (root.winfo_height() - top.winfo_reqheight()) // 3
    top.geometry(f"+{max(x, 0)}+{max(y, 0)}")
    top.grab_set()
    root.wait_window(top)
    return result["v"]


class ScrollArea(tk.Frame):
    """Vertical scrolling container with a rounded scrollbar. Put children in `.inner`."""

    def __init__(self, parent, colors, bgkey="base"):
        super().__init__(parent, bd=0, highlightthickness=0)
        self._colors, self._bgkey = colors, bgkey
        self.cv = tk.Canvas(self, highlightthickness=0, bd=0)
        self.sb = RoundScrollbar(self, self.cv.yview, colors, bgkey=bgkey)
        self.cv.configure(yscrollcommand=self.sb.set)
        self.sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.cv, bd=0, highlightthickness=0)
        self._win = self.cv.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self._win, width=e.width - 4))
        for w in (self.cv, self.inner):
            w.bind("<Enter>", lambda e: self._wheel(True))
            w.bind("<Leave>", lambda e: self._wheel(False))

    def _wheel(self, on):
        if on:
            self.bind_all("<MouseWheel>", lambda e: self.cv.yview_scroll(-1 if e.delta > 0 else 1, "units"))
            self.bind_all("<Button-4>", lambda e: self.cv.yview_scroll(-1, "units"))
            self.bind_all("<Button-5>", lambda e: self.cv.yview_scroll(1, "units"))
        else:
            for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.unbind_all(ev)

    def redraw(self):
        bg = self._colors()[self._bgkey]
        self.configure(bg=bg)
        self.cv.configure(bg=bg)
        self.inner.configure(bg=bg)
        self.sb.redraw()


class Badge(tk.Canvas):
    """Round numbered badge for the step cards; set(text, ok) switches it to a green check mark."""

    def __init__(self, parent, colors, bgkey="mantle", size=32):
        super().__init__(parent, width=size, height=size, highlightthickness=0, bd=0)
        self._colors, self._bgkey, self._size, self._text, self._ok, self._imgs = colors, bgkey, size, "", False, None

    def set(self, text, ok=False):
        self._text, self._ok = text, ok
        self.redraw()

    def redraw(self):
        c = self._colors()
        s = self._size
        self.delete("all")
        self.configure(bg=c[self._bgkey])
        fill = c["ok"] if self._ok else c["accent"]
        self._imgs = draw_round(self, 0, 0, s, s, s // 2, fill, c[self._bgkey])
        self.create_text(s / 2, s / 2, text="✓" if self._ok else self._text, fill=c["on_accent"],
                         font=("DejaVu Sans", 11, "bold"))
