"""Draw over the game: `python -m soe.desktop.draw` (started and stopped by the desktop app).

pywebview's transparent windows do not work reliably, so this is a small program of its own with three plain Windows
windows on the main screen: one nearly invisible that takes the mouse, one where only the lines are visible, and the
toolbar. It reads nothing from the screen and sends nothing to the game; Esc or the hotkey ends it and the drawing.
"""
from __future__ import annotations

import ctypes
import sys

KEY = "#010203"  # the colour Windows shows as see-through
COLORS = ["#ff4d5e", "#f0d898", "#5be0a0", "#6fb3ff", "#ffffff"]


class History:
    """What was drawn, as steps that can be taken back: ("add", line) or ("erase", line)."""

    def __init__(self, show):
        self.show = show  # show(line, visible)
        self.done: list[tuple] = []
        self.undone: list[tuple] = []
        self.visible: set = set()

    def _set(self, line, on: bool) -> None:
        (self.visible.add if on else self.visible.discard)(line)
        self.show(line, on)

    def add(self, line) -> None:
        self.visible.add(line)
        self._record([("add", line)])

    def erase(self, lines) -> None:
        lines = [x for x in lines if x in self.visible]
        for x in lines:
            self._set(x, False)
        if lines:
            self._record([("erase", x) for x in lines])

    def _record(self, step: list) -> None:
        self.done.append(tuple(step))
        self.undone.clear()

    def undo(self) -> None:
        if self.done:
            step = self.done.pop()
            for kind, x in step:
                self._set(x, kind == "erase")
            self.undone.append(step)

    def redo(self) -> None:
        if self.undone:
            step = self.undone.pop()
            for kind, x in step:
                self._set(x, kind == "add")
            self.done.append(step)

    def clear(self) -> None:
        self.erase(sorted(self.visible))


class Board:
    def __init__(self, lang: str = "en"):
        import tkinter as tk

        self.pl = lang == "pl"
        self.color, self.size, self.erasing = COLORS[0], 5, False
        self.n, self.now = 0, None  # the line being drawn: (its tag, the last point)
        self.root = tk.Tk()
        self.root.title("SoE draw")
        w, h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.catch = self._window(self.root, f"{w}x{h}+0+0", "black")
        self.catch.attributes("-alpha", 0.01)  # 0 would let the clicks through to the game
        self.ink = self._window(tk.Toplevel(self.root), f"{w}x{h}+0+0", KEY)
        self.ink.attributes("-transparentcolor", KEY)
        self.canvas = tk.Canvas(self.ink, bg=KEY, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.history = History(lambda tag, on: self.canvas.itemconfigure(tag, state="normal" if on else "hidden"))
        for win in (self.catch, self.canvas):  # a click on a line lands on the canvas, anywhere else on the catcher
            win.configure(cursor="pencil")
            win.bind("<ButtonPress-1>", self._press)
            win.bind("<B1-Motion>", self._move)
            win.bind("<ButtonRelease-1>", self._release)
        self._toolbar(tk, w)
        self.root.bind_all("<Escape>", lambda e: self.root.destroy())
        self.root.bind_all("<Control-z>", lambda e: self._do(self.history.undo))
        self.root.bind_all("<Control-y>", lambda e: self._do(self.history.redo))
        self.catch.focus_force()

    @staticmethod
    def _window(win, geometry: str, bg: str):
        win.overrideredirect(True)
        win.geometry(geometry)
        win.configure(bg=bg)
        win.attributes("-topmost", True)
        return win

    def _toolbar(self, tk, width: int) -> None:
        self.bar = self._window(tk.Toplevel(self.root), "+0+0", "#48564f")
        box = tk.Frame(self.bar, bg="#141c1a", padx=8, pady=6)
        box.pack(padx=1, pady=1)
        self.swatches = {}
        for c in COLORS:
            b = tk.Button(box, bg=c, activebackground=c, width=2, relief="flat", bd=2, takefocus=False,
                          command=lambda c=c: self._pick(c))
            b.pack(side="left", padx=2)
            self.swatches[c] = b

        def button(en, pl, command):
            b = tk.Button(box, text=pl if self.pl else en, command=command, bg="#2d3935", fg="#e9e4d6", relief="flat",
                          activebackground="#48564f", activeforeground="#f0d898", disabledforeground="#6d7a72",
                          padx=8, takefocus=False, font=("Segoe UI", 10))
            b.pack(side="left", padx=2)
            return b

        scale = tk.Scale(box, from_=2, to=24, orient="horizontal", showvalue=False, length=110, bg="#141c1a",
                         troughcolor="#2d3935", highlightthickness=0, bd=0, takefocus=False,
                         command=lambda v: setattr(self, "size", int(float(v))))
        scale.set(self.size)
        scale.pack(side="left", padx=6)
        self.b_erase = button("Erase a line", "Usuń kreskę", self._toggle_erase)
        self.b_undo = button("Undo", "Cofnij", lambda: self._do(self.history.undo))
        self.b_redo = button("Redo", "Ponów", lambda: self._do(self.history.redo))
        self.b_clear = button("Clear", "Wyczyść", lambda: self._do(self.history.clear))
        button("Back to the game (Esc)", "Wróć do gry (Esc)", self.root.destroy)
        self.bar.update_idletasks()
        self.bar.geometry(f"+{max(0, (width - self.bar.winfo_reqwidth()) // 2)}+10")
        self._refresh()

    def _refresh(self) -> None:
        for c, b in self.swatches.items():
            b.configure(relief="solid" if c == self.color and not self.erasing else "flat")
        self.b_erase.configure(fg="#f0d898" if self.erasing else "#e9e4d6")
        self.b_undo.configure(state="normal" if self.history.done else "disabled")
        self.b_redo.configure(state="normal" if self.history.undone else "disabled")
        self.b_clear.configure(state="normal" if self.history.visible else "disabled")

    def _do(self, fn) -> None:
        if self.now is None:
            fn()
            self._refresh()

    def _pick(self, color: str) -> None:
        self.color, self.erasing = color, False
        self._refresh()

    def _toggle_erase(self) -> None:
        self.erasing = not self.erasing
        self._refresh()

    # ---- mouse (screen positions: the events come from two windows)
    def _press(self, e) -> None:
        if self.erasing:
            self._erase_at(e.x_root, e.y_root)
            return
        self.n += 1
        self.now = (f"line{self.n}", (e.x_root, e.y_root))
        r = self.size / 2
        self.canvas.create_oval(e.x_root - r, e.y_root - r, e.x_root + r, e.y_root + r, fill=self.color, width=0, tags=self.now[0])

    def _move(self, e) -> None:
        if self.erasing:
            self._erase_at(e.x_root, e.y_root)
        elif self.now:
            tag, last = self.now
            at = (e.x_root, e.y_root)
            self.canvas.create_line(*last, *at, fill=self.color, width=self.size, capstyle="round", tags=tag)
            self.now = (tag, at)

    def _release(self, e) -> None:
        if self.now:
            self.history.add(self.now[0])
            self.now = None
        self._refresh()

    def _erase_at(self, x: int, y: int) -> None:
        hit = {tag for i in self.canvas.find_overlapping(x - 8, y - 8, x + 8, y + 8)
               for tag in self.canvas.gettags(i) if tag.startswith("line")}
        self.history.erase(sorted(hit))


def main(argv=None) -> None:
    args = sys.argv[1:] if argv is None else argv
    try:  # real pixels, so lines appear under the cursor on a scaled screen
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass
    Board("pl" if "pl" in args else "en").root.mainloop()


if __name__ == "__main__":
    main()
