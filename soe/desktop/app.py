"""Desktop app: the local server, the main window (Hub) and the in-game overlays.

Run: soe desktop

- starts the web app on 127.0.0.1:8770 in a thread (or uses one that is already running)
- the Hub is the web app in a normal window; closing it quits the toolkit
- overlays are pages of the same app (/overlay/price) in frameless always-on-top windows, hidden until a hotkey
- hotkeys (data/user/desktop.json): price check (default Ctrl+D) copies the item under the cursor in the game with
  Ctrl+Alt+C, reads the clipboard, puts the previous clipboard back and shows the price next to the cursor;
  chat hotkeys (F5 = /hideout) send one chat command each

Within GGG's rules: one key press, one action; no memory reading, nothing injected into the game.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from ctypes import wintypes
from pathlib import Path

from soe.desktop.config import load_settings
from soe.i18n import t

ROOT = Path(__file__).resolve().parents[2]
GAME_TITLES = ("Path of Exile 2", "Path of Exile")
PRICE_W, PRICE_H = 400, 220
REGEX_W, REGEX_H = 380, 420
CAMPAIGN_W, CAMPAIGN_H = 340, 260
NOTES_W, NOTES_H = 560, 620
WHEEL_W, WHEEL_H = 236, 330


# ---- Windows helpers ------------------------------------------------------------------------------------
user32 = ctypes.windll.user32 if os.name == "nt" else None


def foreground_title() -> str:
    if not user32:
        return ""
    hwnd = user32.GetForegroundWindow()
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def game_in_front() -> bool:
    title = foreground_title()
    return any(title == g or title.startswith(g + " ") for g in GAME_TITLES)


def dpi_scale() -> float:
    """Windows display scaling (1.25 at 125%). pywebview makes the process DPI aware, so the cursor and screen
    size come in physical pixels while pywebview's move/resize take logical ones."""
    if not user32:
        return 1.0
    try:
        return max(1.0, user32.GetDpiForSystem() / 96)
    except Exception:
        return 1.0


def cursor_pos() -> tuple[int, int]:
    """Cursor in logical pixels (what pywebview's move expects)."""
    if not user32:
        return 200, 200
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    sc = dpi_scale()
    return int(pt.x / sc), int(pt.y / sc)


def screen_size() -> tuple[int, int]:
    """Primary screen in logical pixels."""
    if not user32:
        return 1920, 1080
    sc = dpi_scale()
    return int(user32.GetSystemMetrics(0) / sc), int(user32.GetSystemMetrics(1) / sc)


def place_near_cursor(w: int, h: int) -> tuple[int, int]:
    x, y = cursor_pos()
    sw, sh = screen_size()
    nx = x + 24 if x + 24 + w < sw else max(0, x - 24 - w)
    ny = min(max(0, y - h // 3), max(0, sh - h - 8))
    return nx, ny


# ---- clipboard ------------------------------------------------------------------------------------------
def copy_item(advanced: bool = True, timeout: float = 0.5) -> str | None:
    """Ask the game to copy the hovered item and return the text; the previous clipboard is put back."""
    import keyboard
    import pyperclip

    try:
        before = pyperclip.paste()
    except Exception:
        before = ""
    marker = f"soe-{time.time_ns()}"
    try:
        pyperclip.copy(marker)
    except Exception:
        pass
    # press only what is missing and release only what we pressed: a stray key-up (e.g. Alt) makes Windows beep
    # and the game see a lone "C" (character panel, which closes the stash)
    held = {k: keyboard.is_pressed(k) for k in ("ctrl", "alt", "shift")}
    if held["shift"]:
        keyboard.release("shift")  # Shift+Ctrl+C is another copy in game
    mods = ["ctrl"] + (["alt"] if advanced else [])
    for k in mods:
        if not held[k]:
            keyboard.press(k)
    time.sleep(0.03)
    keyboard.press_and_release("c")
    time.sleep(0.03)
    for k in reversed(mods):
        if not held[k]:
            keyboard.release(k)
    text = None
    end = time.time() + timeout
    while time.time() < end:
        time.sleep(0.02)
        try:
            cur = pyperclip.paste()
        except Exception:
            continue
        if cur and cur != marker:
            text = cur
            break
    try:
        pyperclip.copy(before or "")
    except Exception:
        pass
    return text


def let_clicks_through(title: str, on: bool) -> bool:
    """Clicks on our window with this title go to the game below it (or not any more). Only ever our own window."""
    if not user32:
        return False
    hwnd = user32.FindWindowW(None, title)
    pid = wintypes.DWORD()
    if not hwnd or not user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) or pid.value != os.getpid():
        return False
    GWL_EXSTYLE, LAYERED, TRANSPARENT = -20, 0x80000, 0x20
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if on:
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | LAYERED | TRANSPARENT)
        user32.SetLayeredWindowAttributes(hwnd, 0, 215, 2)  # a little see-through, so it shows that it is locked
    else:
        user32.SetLayeredWindowAttributes(hwnd, 0, 255, 2)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style & ~(LAYERED | TRANSPARENT))
    return True


def game_window():
    if not user32:
        return None
    for title in GAME_TITLES:
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            return hwnd
    return None


def focus_game(timeout: float = 0.6) -> bool:
    """Bring the game window to the front (after clicking an overlay). True when the game has the focus."""
    hwnd = game_window()
    if not hwnd:
        return False
    if game_in_front():
        return True
    try:
        # Windows lets a background process take the foreground only with the current foreground thread's input
        fg = user32.GetForegroundWindow()
        me = ctypes.windll.kernel32.GetCurrentThreadId()
        other = user32.GetWindowThreadProcessId(fg, None)
        user32.AttachThreadInput(me, other, True)
        user32.SetForegroundWindow(hwnd)
        user32.AttachThreadInput(me, other, False)
    except Exception:
        user32.SetForegroundWindow(hwnd)
    end = time.time() + timeout
    while time.time() < end:
        if game_in_front():
            time.sleep(0.05)  # let the game take keyboard input
            return True
        time.sleep(0.02)
    return False


def paste_search(text: str) -> None:
    """Put a pattern into the game's search box: Ctrl+F, select all, paste; the clipboard is put back."""
    import keyboard
    import pyperclip

    try:
        before = pyperclip.paste()
    except Exception:
        before = ""
    pyperclip.copy(text)
    for k in ("shift", "alt"):
        if keyboard.is_pressed(k):  # the Shift of Shift+1 would make Ctrl+F something else
            keyboard.release(k)
    keyboard.send("ctrl+f")
    time.sleep(0.05)
    keyboard.send("ctrl+a")
    keyboard.send("ctrl+v")
    time.sleep(0.15)
    try:
        pyperclip.copy(before or "")
    except Exception:
        pass


def send_chat(command: str) -> None:
    """One chat command: Enter, the text, Enter (the game's own chat, like typing it)."""
    import keyboard

    for k in ("ctrl", "shift", "alt"):
        if keyboard.is_pressed(k):
            keyboard.release(k)
    keyboard.send("enter")
    time.sleep(0.03)
    keyboard.write(command, delay=0)
    keyboard.send("enter")


# ---- server ---------------------------------------------------------------------------------------------
def server_alive(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "/api/status", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def start_server(port: int) -> str:
    url = f"http://127.0.0.1:{port}"
    if server_alive(url):
        return url
    import uvicorn

    from soe.web.app import app

    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    srv = uvicorn.Server(cfg)
    threading.Thread(target=srv.run, daemon=True, name="soe-server").start()
    for _ in range(300):
        if server_alive(url):
            return url
        time.sleep(0.1)
    raise RuntimeError(f"the local server did not start on {url}")


# ---- app ------------------------------------------------------------------------------------------------
# overlays shown and hidden by a key of their own: name -> (title, width, height, does it take the keyboard, for
# pages with a search field). Their windows are made when they
# are first opened, so the ones nobody uses cost nothing. The page is /overlay/<name>?float=1 (static/float.js).
PANELS = {
    "stash": (("Stash value", "Wartość skrytki"), 430, 620, False),
    "economy": (("Economy", "Ekonomia"), 620, 640, True),
    "sheets": (("Cheat sheets", "Ściągi"), 520, 680, True),
    "scan": (("Prices on screen", "Ceny z ekranu"), 430, 520, False),
    "classes": (("Classes", "Klasy"), 520, 760, False),
    "keys": (("Keyboard", "Klawiatura"), 860, 620, True),
}


class Api:
    """Called from the overlay pages (window.pywebview.api)."""

    def __init__(self, desk: "Desktop"):
        self._desk = desk

    def hide(self, name: str):
        w = self._desk.windows.get(name)
        if w:
            w.hide()
        self._desk.visible.discard(name)
        if name == "campaign":
            self._desk.campaign_shown = False
        if name == "notes":
            self._desk.notes_shown = False
        self._desk.panels_shown.discard(name)

    def fit(self, name: str, height: int):
        """The page's height changed. pywebview's resize also shows the window (SWP_SHOWWINDOW), so a hidden
        overlay only remembers the height and gets it when it is shown."""
        w = self._desk.windows.get(name)
        if w and height:
            h = max(80, min(int(height), screen_size()[1] - 40))
            self._desk.heights[name] = h
            if self._desk.is_shown(name):
                w.resize(self._desk.widths.get(name, PRICE_W), h)
                if name == "price":  # an opened filter panel must not run off the bottom of the screen
                    bottom = screen_size()[1] - 8
                    if w.y + h > bottom:
                        w.move(w.x, max(0, bottom - h))

    def pin(self, on: bool):
        """A pinned price overlay stays where it is until it is closed or unpinned."""
        self._desk.price_pinned = bool(on)
        return self._desk.price_pinned

    def open_hub(self):
        self._desk.show_hub()

    def apply_regex(self, slot: int):
        """From the pattern overlay: back to the game, then the pattern into its search box."""
        self.hide("regex")
        self._desk.regex(int(slot), force=True)

    def reload_settings(self):
        """After the settings page saved desktop.json: bind the new hotkeys."""
        self._desk.cfg = load_settings()
        try:
            self._desk.bind_hotkeys()
        except Exception as e:
            return str(e)
        return "ok"

    def wheel(self, i: int):
        """A wheel action: back to the game, then one action."""
        self.hide("wheel")
        items = self._desk.cfg.get("wheel") or []
        if not 0 <= int(i) < len(items):
            return
        it = items[int(i)]
        act, arg = it.get("action"), it.get("arg")
        if act == "overlay":
            self._desk.show_overlay(str(arg))
            return
        if not focus_game():
            return  # never type into another window
        if act == "chat" and arg:
            send_chat(str(arg))
        elif act == "regex":
            self._desk.regex(int(arg), force=True)

    def open_url(self, url: str):
        if url.startswith("https://"):
            webbrowser.open(url)

    def settings(self):
        return self._desk.cfg


class Desktop:
    def __init__(self):
        self.cfg = load_settings()
        self.url = ""
        self.windows: dict = {}
        self.heights: dict[str, int] = {}
        self.widths: dict[str, int] = {"price": PRICE_W, "regex": REGEX_W, "campaign": CAMPAIGN_W, "wheel": WHEEL_W}
        self.campaign_shown = False
        self.price_pinned = False
        self._price_check_no = 0  # only the latest check may hide the price overlay
        self.visible: set[str] = set()  # transient overlays on screen (price, patterns, wheel)
        self.panels_shown: set[str] = set()
        self.notes_locked = False  # clicks go through the notes to the game
        self.api = Api(self)
        self._busy = threading.Lock()
        self._own_copy = 0.0  # when the price check last pressed Ctrl+C itself
        self._panel_lock = threading.Lock()
        self._scanning = threading.Lock()  # one picture at a time
        self._draw: subprocess.Popen | None = None

    def show_hub(self):
        hub = self.windows.get("hub")
        if hub:
            hub.show()
            hub.restore()

    def price_check(self):
        if self.cfg.get("only_in_game") and not game_in_front():
            return
        if not self._busy.acquire(blocking=False):
            return
        try:
            try:
                text = copy_item(self.cfg.get("advanced_copy", False))
            finally:
                self._own_copy = time.time()
            if not text or "Rarity:" not in text:
                return
            self._show_price(f"window.check({json.dumps(text)})")
        finally:
            self._busy.release()

    def _show_price(self, js: str):
        w = self.windows["price"]
        if not (self.price_pinned and "price" in self.visible):
            x, y = place_near_cursor(PRICE_W, self.heights.get("price", PRICE_H))
            w.move(x, y)
        w.evaluate_js(js)
        self.show_transient("price")
        self._price_check_no += 1
        threading.Thread(target=self._hide_when_away, args=(cursor_pos(), self._price_check_no), daemon=True).start()

    def chat(self, command: str):
        if self.cfg.get("only_in_game") and not game_in_front():
            return
        send_chat(command)

    def regex(self, slot: int, force: bool = False):
        if not force and self.cfg.get("only_in_game") and not game_in_front():
            return
        from soe.regex.slots import regex_for

        text = regex_for(slot)
        if not text:
            return
        if force and not focus_game():
            return  # from an overlay click: only when the game really has the focus again
        paste_search(text)

    def is_shown(self, name: str) -> bool:
        return name in self.visible or (name == "campaign" and self.campaign_shown) or \
            (name == "notes" and getattr(self, "notes_shown", False)) or name == "hub"

    def _show(self, name: str):
        """Show a window with the height its page asked for while it was hidden."""
        w = self.windows[name]
        if name in self.heights:
            w.resize(self.widths.get(name, PRICE_W), self.heights[name])
        w.show()

    def show_transient(self, name: str):
        """Show an overlay over the game and hand the focus straight back, so the game keeps every key."""
        in_game = game_in_front()
        self.visible.add(name)
        self._show(name)
        if in_game:
            focus_game()

    def hide_transient(self):
        for name in list(self.visible):
            if name in ("price", "regex", "wheel") and not (name == "price" and self.price_pinned):
                self.windows[name].hide()
                self.visible.discard(name)

    def _over_price(self, x: int, y: int, margin: int = 60) -> bool:
        w = self.windows["price"]
        try:
            wx, wy = w.x, w.y
        except Exception:
            return False
        return (wx - margin <= x <= wx + PRICE_W + margin and
                wy - margin <= y <= wy + self.heights.get("price", PRICE_H) + margin)

    def _hide_when_away(self, origin: tuple[int, int], check_no: int, radius: int = 320, seconds: float = 30):
        """The price overlay goes away when the cursor is far from both the item and the overlay (or after a while
        without the cursor on it). A pinned overlay, or one showing a newer check, is left alone."""
        end = time.time() + seconds
        while "price" in self.visible and check_no == self._price_check_no:
            x, y = cursor_pos()
            if self.price_pinned or self._over_price(x, y):
                end = time.time() + seconds
            elif abs(x - origin[0]) + abs(y - origin[1]) > radius or time.time() > end:
                self.windows["price"].hide()
                self.visible.discard("price")
                return
            time.sleep(0.12)

    def toggle_regex_overlay(self):
        if self.cfg.get("only_in_game") and not game_in_front():
            return
        w = self.windows["regex"]
        x, y = place_near_cursor(REGEX_W, self.heights.get("regex", REGEX_H))
        w.move(x, y)
        w.evaluate_js("window.reloadSlots && window.reloadSlots()")
        self.show_transient("regex")

    def show_overlay(self, name: str):
        if name == "campaign":
            if not self.campaign_shown:
                self.toggle_campaign()
            return
        if name == "regex":
            self.toggle_regex_overlay()
            return
        if name == "notes":
            if not getattr(self, "notes_shown", False):
                self.toggle_notes()
            return
        if name == "draw":
            self.toggle_draw(force=True)
            return
        if name in PANELS:
            if name not in self.panels_shown:
                self.toggle_panel(name, force=True)
            return
        if name in self.windows:
            self._show(name)

    def toggle_panel(self, name: str, force: bool = False):
        """force: picked in the wheel, which is in front of the game at that moment."""
        import webview

        with self._panel_lock:  # a second key press must not make a second window
            if name in self.panels_shown:
                self.panels_shown.discard(name)
                self.windows[name].hide()
                return
            in_game = game_in_front()
            if self.cfg.get("only_in_game") and not (in_game or force):
                return
            if name in self.windows:
                self.windows[name].show()
                if name == "stash":  # prices or the league may have changed since
                    self.windows[name].evaluate_js("window.stashShow && window.stashShow()")
            else:
                title, w, h, typing = PANELS[name]
                sw, sh = screen_size()
                self.windows[name] = webview.create_window(
                    t(*title), f"{self.url}/overlay/{name}?float=1", width=w, height=min(h, sh - 80),
                    x=max(0, sw - w - 24), y=60, frameless=True, on_top=True, easy_drag=False, js_api=self.api,
                    focus=typing, background_color="#111716")
            self.panels_shown.add(name)
        if in_game:
            focus_game()

    def scan(self):
        """One key press: one picture of the game's window, its text read by Windows, the prices of the item names
        in it. Nothing is clicked, and nothing is read without the key."""
        if not game_in_front() or not self._scanning.acquire(blocking=False):
            return
        try:
            from soe.desktop import ocr

            try:
                image = ocr.picture(game_window())  # before our own window covers the names
            except ocr.OcrError as e:
                image, error = None, e.kind
            if "scan" not in self.panels_shown:
                self.toggle_panel("scan")
            w = self.windows.get("scan")
            if w is None or not w.events.loaded.wait(10):
                return
            if image is None:
                w.evaluate_js(f"window.scanError({json.dumps(error)})")
                return
            w.evaluate_js("window.scanWait()")
            try:
                w.evaluate_js(f"window.scanLines({json.dumps(ocr.read(image))})")
            except ocr.OcrError as e:
                w.evaluate_js(f"window.scanError({json.dumps(e.kind)})")
        finally:
            self._scanning.release()

    def toggle_draw(self, force: bool = False):
        """Drawing over the game is a program of its own (soe/desktop/draw.py); the key starts and ends it."""
        with self._panel_lock:
            p = self._draw
            if p and p.poll() is None:
                p.terminate()
                return
            in_game = game_in_front()
            if self.cfg.get("only_in_game") and not (in_game or force):
                return
            from soe.pipeline.autoupdate import settings

            self._draw = p = subprocess.Popen([sys.executable, "-m", "soe.desktop.draw", settings().get("lang") or "en"],
                                              cwd=str(ROOT), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        def back():
            p.wait()
            if in_game or force:
                focus_game()

        threading.Thread(target=back, daemon=True).start()

    def player_copied(self):
        """The player pressed Ctrl+C: with the stash list open over the game, read the clipboard once and add the
        item; with the quick price switched on, show its price. Otherwise nothing is read, and the price check's own
        Ctrl+C does not count."""
        to_stash, preview = "stash" in self.panels_shown, bool(self.cfg.get("copy_preview"))
        if not (to_stash or preview) or self._busy.locked() or time.time() - self._own_copy < 0.5 or \
                not game_in_front():
            return

        def read():
            import pyperclip

            time.sleep(0.15)  # the game needs a moment to fill the clipboard
            try:
                text = pyperclip.paste()
            except Exception:
                return
            if not text or "Rarity:" not in text:
                return
            if to_stash:
                self.windows["stash"].evaluate_js(f"window.stashAdd && window.stashAdd({json.dumps(text)})")
            elif not (self.price_pinned and "price" in self.visible):  # a pinned item stays on screen
                self._show_price(f"window.preview({json.dumps(text)})")

        threading.Thread(target=read, daemon=True).start()

    def toggle_notes_lock(self):
        """Clicks on the notes reach the game, until the same key again (the notes cannot be clicked meanwhile)."""
        if not getattr(self, "notes_shown", False) or (self.cfg.get("only_in_game") and not game_in_front()
                                                       and not self.notes_locked):
            return
        want = not self.notes_locked
        if let_clicks_through(t("Notes", "Notatki"), want):
            self.notes_locked = want

    def toggle_notes(self):
        if self.notes_locked:  # never bring back notes that cannot be clicked
            let_clicks_through(t("Notes", "Notatki"), False)
            self.notes_locked = False
        self.notes_shown = not getattr(self, "notes_shown", False)
        self._show("notes") if self.notes_shown else self.windows["notes"].hide()

    def open_wheel(self):
        if self.cfg.get("only_in_game") and not game_in_front():
            return
        w = self.windows["wheel"]
        x, y = cursor_pos()
        w.move(max(0, x - WHEEL_W // 2), max(0, y - 24))
        w.evaluate_js("window.reloadWheel && window.reloadWheel()")
        self.show_transient("wheel")

    def toggle_campaign(self):
        if self.campaign_shown:
            self.windows["campaign"].hide()
            self.campaign_shown = False
        else:
            self.campaign_shown = True
            self._show("campaign")

    def refresh_filter(self):
        """Every hour: new poe.ninja prices into the price tiers of the toolkit's filter copy."""
        from soe.lootfilter import service as F
        from soe.prices import default_prices

        while True:
            try:
                F.refresh(default_prices())
            except Exception as e:
                print("filter refresh failed:", e)
            time.sleep(3600)

    def bind_hotkeys(self):
        import keyboard

        try:
            keyboard.unhook_all_hotkeys()
        except AttributeError:
            pass  # keyboard 0.13: fails when no hotkey was added yet (nothing to remove)
        # Esc also closes the toolkit's small overlays (the game gets the Esc too, as always)
        keyboard.add_hotkey("esc", self.hide_transient, suppress=False)
        hk = self.cfg["hotkeys"]
        if hk.get("price"):
            keyboard.add_hotkey(hk["price"], lambda: threading.Thread(target=self.price_check, daemon=True).start())
        for key, slot in (self.cfg.get("regex") or {}).items():
            if key and slot:
                keyboard.add_hotkey(key, lambda n=slot: threading.Thread(target=self.regex, args=(int(n),), daemon=True).start())
        if self.cfg.get("regex_overlay"):
            keyboard.add_hotkey(self.cfg["regex_overlay"], lambda: threading.Thread(target=self.toggle_regex_overlay, daemon=True).start())
        if self.cfg.get("notes_lock"):
            keyboard.add_hotkey(self.cfg["notes_lock"], lambda: threading.Thread(target=self.toggle_notes_lock, daemon=True).start())
        if self.cfg.get("notes_overlay"):
            keyboard.add_hotkey(self.cfg["notes_overlay"], lambda: threading.Thread(target=self.toggle_notes, daemon=True).start())
        for name, key in (self.cfg.get("panels") or {}).items():
            if key and name == "scan":  # its key scans; the window has its own close button
                keyboard.add_hotkey(key, lambda: threading.Thread(target=self.scan, daemon=True).start())
                continue
            if key and name == "draw":
                keyboard.add_hotkey(key, lambda: threading.Thread(target=self.toggle_draw, daemon=True).start())
            if key and name in PANELS:
                keyboard.add_hotkey(key, lambda n=name: threading.Thread(target=self.toggle_panel, args=(n,), daemon=True).start())
        keyboard.add_hotkey("ctrl+c", self.player_copied)
        if self.cfg.get("wheel_key"):
            keyboard.add_hotkey(self.cfg["wheel_key"], lambda: threading.Thread(target=self.open_wheel, daemon=True).start())
        if self.cfg.get("campaign_overlay"):
            keyboard.add_hotkey(self.cfg["campaign_overlay"], lambda: threading.Thread(target=self.toggle_campaign, daemon=True).start())
        for key, cmd in (self.cfg.get("chat") or {}).items():
            if key and cmd:
                keyboard.add_hotkey(key, lambda c=cmd: threading.Thread(target=self.chat, args=(c,), daemon=True).start())

    def run(self):
        import webview

        webview.settings["ALLOW_DOWNLOADS"] = True  # the settings backup (asks where to save)
        self.url = start_server(int(self.cfg.get("port", 8770)))
        self.windows["hub"] = webview.create_window("Slop of Exile Toolkit", self.url, width=1360, height=900,
                                                    min_size=(900, 600), js_api=self.api,
                                                    background_color="#111716")
        self.windows["price"] = webview.create_window(
            t("Price check", "Wycena"), self.url + "/overlay/price", width=PRICE_W, height=PRICE_H, frameless=True,
            on_top=True, hidden=True, easy_drag=False, js_api=self.api, focus=False, background_color="#111716")
        self.windows["regex"] = webview.create_window(
            t("Search patterns", "Wzorce wyszukiwania"), self.url + "/overlay/regex", width=REGEX_W, height=REGEX_H,
            frameless=True, on_top=True, hidden=True, easy_drag=False, js_api=self.api, focus=False,
            background_color="#111716")
        sw, _ = screen_size()
        self.windows["campaign"] = webview.create_window(
            t("Campaign", "Kampania"), self.url + "/overlay/campaign", width=CAMPAIGN_W, height=CAMPAIGN_H,
            x=max(0, sw - CAMPAIGN_W - 24), y=90, frameless=True, on_top=True, hidden=True, easy_drag=False,
            js_api=self.api, focus=False, background_color="#111716")
        self.windows["notes"] = webview.create_window(
            t("Notes", "Notatki"), self.url + "/overlay/notes?float=1", width=NOTES_W, height=NOTES_H,
            x=max(0, sw - NOTES_W - 24), y=120, frameless=True, on_top=True, hidden=True, easy_drag=False,
            js_api=self.api, background_color="#111716")
        self.windows["wheel"] = webview.create_window(
            t("Actions", "Akcje"), self.url + "/overlay/wheel", width=WHEEL_W, height=WHEEL_H, frameless=True,
            on_top=True, hidden=True, easy_drag=False, js_api=self.api, focus=False, background_color="#111716")

        def closed():
            if self._draw and self._draw.poll() is None:
                self._draw.terminate()  # never leave the drawing over the screen
            os._exit(0)
        self.windows["hub"].events.closed += closed

        def after_start():
            try:
                self.bind_hotkeys()
            except Exception as e:  # keyboard hooks need a normal desktop session
                print("hotkeys not available:", e)
            threading.Thread(target=self.refresh_filter, daemon=True, name="soe-filter").start()
        try:  # its own taskbar button with the app's icon, not grouped under Python's
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SlopOfExile.Toolkit")
        except (AttributeError, OSError):
            pass
        webview.start(after_start, private_mode=False, storage_path=str(ROOT / "data" / "user" / "webview"),
                      icon=str(ROOT / "assets" / "soe.ico"))


def main():
    Desktop().run()


if __name__ == "__main__":
    main()
