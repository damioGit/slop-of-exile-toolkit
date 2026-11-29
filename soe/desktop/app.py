"""Desktop app: the local server, the main window (Hub) and the in-game overlays.

Run: soe desktop

- starts the web app on 127.0.0.1:8770 in a thread (or uses one that is already running)
- the Hub is the web app in a normal window; closing it quits the toolkit
- overlays are pages of the same app (/overlay/price) in frameless always-on-top windows, hidden until a hotkey
- hotkeys (data/user/desktop.json): price check (default Ctrl+Shift+D) copies the item under the cursor in the game with
  Ctrl+Alt+C, reads the clipboard, puts the previous clipboard back and shows the price next to the cursor;
  chat hotkeys (F5 = /hideout) send one chat command each

Within GGG's rules: one key press, one action; no memory reading, nothing injected into the game.
"""
from __future__ import annotations

import ctypes
import json
import os
import threading
import time
import urllib.request
import webbrowser
from ctypes import wintypes
from pathlib import Path

from soe.i18n import t

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = Path(os.environ.get("SOE_DESKTOP_SETTINGS") or ROOT / "data" / "user" / "desktop.json")
GAME_TITLES = ("Path of Exile 2", "Path of Exile")
DEFAULTS = {
    "port": 8770,
    "hotkeys": {"price": "ctrl+shift+d"},  # Ctrl+D is taken by Exiled Exchange 2
    "advanced_copy": True,  # Ctrl+Alt+C: mod tiers and roll ranges
    "chat": {"f5": "/hideout"},
    "only_in_game": True,   # hotkeys act only while the game window is in front
}
PRICE_W, PRICE_H = 400, 220


def load_settings() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        user = json.loads(SETTINGS.read_text(encoding="utf-8"))
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    except (OSError, ValueError):
        pass
    return cfg


def save_settings(cfg: dict) -> None:
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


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


def cursor_pos() -> tuple[int, int]:
    if not user32:
        return 200, 200
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def screen_size() -> tuple[int, int]:
    if not user32:
        return 1920, 1080
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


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
    for k in ("shift", "alt"):  # a held modifier from the hotkey would change what the game copies
        keyboard.release(k)
    keyboard.send("ctrl+alt+c" if advanced else "ctrl+c")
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


def send_chat(command: str) -> None:
    """One chat command: Enter, the text, Enter (the game's own chat, like typing it)."""
    import keyboard

    for k in ("ctrl", "shift", "alt"):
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
class Api:
    """Called from the overlay pages (window.pywebview.api)."""

    def __init__(self, desk: "Desktop"):
        self._desk = desk

    def hide(self, name: str):
        w = self._desk.windows.get(name)
        if w:
            w.hide()

    def fit(self, name: str, height: int):
        w = self._desk.windows.get(name)
        if w and height:
            h = max(80, min(int(height), screen_size()[1] - 40))
            self._desk.heights[name] = h
            w.resize(self._desk.widths.get(name, PRICE_W), h)

    def open_hub(self):
        self._desk.show_hub()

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
        self.widths: dict[str, int] = {"price": PRICE_W}
        self.api = Api(self)
        self._busy = threading.Lock()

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
            text = copy_item(self.cfg.get("advanced_copy", True))
            if not text or "Rarity:" not in text:
                return
            w = self.windows["price"]
            x, y = place_near_cursor(PRICE_W, self.heights.get("price", PRICE_H))
            w.move(x, y)
            w.show()
            w.evaluate_js(f"window.check({json.dumps(text)})")
        finally:
            self._busy.release()

    def chat(self, command: str):
        if self.cfg.get("only_in_game") and not game_in_front():
            return
        send_chat(command)

    def bind_hotkeys(self):
        import keyboard

        keyboard.unhook_all_hotkeys()
        hk = self.cfg["hotkeys"]
        if hk.get("price"):
            keyboard.add_hotkey(hk["price"], lambda: threading.Thread(target=self.price_check, daemon=True).start())
        for key, cmd in (self.cfg.get("chat") or {}).items():
            if key and cmd:
                keyboard.add_hotkey(key, lambda c=cmd: threading.Thread(target=self.chat, args=(c,), daemon=True).start())

    def run(self):
        import webview

        self.url = start_server(int(self.cfg.get("port", 8770)))
        self.windows["hub"] = webview.create_window("Slop of Exile Toolkit", self.url, width=1360, height=900,
                                                    min_size=(900, 600), js_api=self.api,
                                                    background_color="#0d0b09")
        self.windows["price"] = webview.create_window(
            t("Price check", "Wycena"), self.url + "/overlay/price", width=PRICE_W, height=PRICE_H, frameless=True,
            on_top=True, hidden=True, easy_drag=False, js_api=self.api, focus=False, background_color="#100c09")
        self.windows["hub"].events.closed += lambda: os._exit(0)

        def after_start():
            try:
                self.bind_hotkeys()
            except Exception as e:  # keyboard hooks need a normal desktop session
                print("hotkeys not available:", e)
        webview.start(after_start, private_mode=False, storage_path=str(ROOT / "data" / "user" / "webview"))


def main():
    Desktop().run()


if __name__ == "__main__":
    main()
