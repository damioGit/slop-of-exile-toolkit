"""Reads the game's log (`logs/Client.txt`) as it grows and turns lines into events.

The game writes, among others:

    2026/11/29 00:52:43 3167781 2caa22f9 [DEBUG Client 22180] Generating level 80 area "MapSunTemple" with seed 2137844419
    2026/11/29 00:52:43 3168250 7fbd1225 [INFO Client 22180] [SCENE] Set Source [Sun Temple]
    2025/12/12 20:19:38 5245812 3ef232c2 [INFO Client 13100] : Eiswolfe (Huntress) is now level 2
    2025/12/13 14:36:06 25428734 3ef232c2 [INFO Client 7608] @From Someone: Hi, I would like to buy ...
    2026/11/29 01:01:43 3708343 3ef23348 [INFO Client 22180] : Ivesa has been slain.

Reading the log is what GGG allows tools to do; nothing is sent to the game.
"""
from __future__ import annotations

import os
import re
import threading
from datetime import datetime
from pathlib import Path

GAME_DIR = "Path of Exile 2"
_TS = re.compile(r"^(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) (?:(\d+) )?")  # the date, then milliseconds since Windows started
PATTERNS = [
    ("area", re.compile(r'Generating level (\d+) area "([^"]+)"')),
    ("scene", re.compile(r"\[SCENE\] Set Source \[(.+)\]$")),
    ("level", re.compile(r"\] : (.+?) \((\w+)\) is now level (\d+)")),
    ("whisper", re.compile(r"\] @(From|To) ([^:]+): (.*)$")),
    ("slain", re.compile(r"\] : (.+?) has been slain\.")),
    ("joined", re.compile(r"\] : (.+?) has (joined|left) the area\.")),
]


def parse_line(line: str) -> dict | None:
    line = line.rstrip("\r\n")
    m = _TS.match(line)
    if not m:
        return None
    try:
        ts = datetime.strptime(m.group(1), "%Y/%m/%d %H:%M:%S").timestamp()
    except ValueError:
        return None
    for kind, rx in PATTERNS:
        g = rx.search(line)
        if not g:
            continue
        ev: dict = {"kind": kind, "ts": ts, "tick": int(m.group(2)) if m.group(2) else None}
        if kind == "area":
            ev.update(level=int(g.group(1)), id=g.group(2))
        elif kind == "scene":
            if g.group(1) == "(null)":
                return None
            ev["name"] = g.group(1)
        elif kind == "level":
            ev.update(name=g.group(1), cls=g.group(2), level=int(g.group(3)))
        elif kind == "whisper":
            ev.update(direction=g.group(1).lower(), who=g.group(2).strip(), text=g.group(3))
        elif kind == "slain":
            ev["name"] = g.group(1)
        elif kind == "joined":
            ev.update(name=g.group(1), joined=g.group(2) == "joined")
        return ev
    return None


# ---- finding the log -------------------------------------------------------------------------------------
def _steam_libraries() -> list[Path]:
    roots: list[Path] = []
    if os.name == "nt":
        try:
            import winreg

            for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        for name in ("SteamPath", "InstallPath"):
                            try:
                                roots.append(Path(winreg.QueryValueEx(k, name)[0]))
                            except OSError:
                                pass
                except OSError:
                    pass
        except ImportError:
            pass
    libs = []
    for r in roots:
        vdf = r / "steamapps" / "libraryfolders.vdf"
        libs.append(r)
        try:
            for p in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="replace")):
                libs.append(Path(p.replace("\\\\", "\\")))
        except OSError:
            pass
    return list(dict.fromkeys(libs))


def candidates() -> list[Path]:
    out = [lib / "steamapps" / "common" / GAME_DIR / "logs" / "Client.txt" for lib in _steam_libraries()]
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            out.append(Path(base) / "Grinding Gear Games" / GAME_DIR / "logs" / "Client.txt")
    return list(dict.fromkeys(out))


def find_log(configured: str | None = None) -> Path | None:
    """The configured log, else the most recently written Client.txt of a PoE2 install."""
    if configured and Path(configured).is_file():
        return Path(configured)
    found = [p for p in candidates() if p.is_file()]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


# ---- watching ---------------------------------------------------------------------------------------------
class LogWatcher:
    """Tails the log in a thread and calls every listener with each event. On start it reads the last part of
    the log (`backlog` bytes) so the current zone and level are known straight away."""

    def __init__(self, path: Path, backlog: int = 400_000, interval: float = 0.3):
        self.path = Path(path)
        self.backlog = backlog
        self.interval = interval
        self.listeners: list = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_event_at: float | None = None

    def subscribe(self, fn) -> None:
        self.listeners.append(fn)

    def _emit(self, ev: dict, replay: bool) -> None:
        ev["replay"] = replay
        self.last_event_at = ev["ts"]
        for fn in self.listeners:
            try:
                fn(ev)
            except Exception:  # a broken listener must not stop the watcher
                pass

    def feed(self, text: str, replay: bool = False) -> None:
        for line in text.splitlines():
            ev = parse_line(line)
            if ev:
                self._emit(ev, replay)

    def _run(self) -> None:
        pos = 0
        try:
            size = self.path.stat().st_size
            start = max(0, size - self.backlog)
            with open(self.path, "rb") as f:
                f.seek(start)
                chunk = f.read()
            text = chunk.decode("utf-8", "replace")
            if start:
                text = text.split("\n", 1)[-1]  # drop the cut first line
            self.feed(text, replay=True)
            pos = size
        except OSError:
            pass
        buf = b""
        while not self._stop.is_set():
            try:
                size = self.path.stat().st_size
                if size < pos:  # the log was cleared or replaced
                    pos, buf = 0, b""
                if size > pos:
                    with open(self.path, "rb") as f:
                        f.seek(pos)
                        data = f.read(size - pos)
                    pos = size
                    buf += data
                    if b"\n" in buf:
                        done, buf = buf.rsplit(b"\n", 1)
                        self.feed(done.decode("utf-8", "replace"))
            except OSError:
                pass
            self._stop.wait(self.interval)

    def start(self) -> "LogWatcher":
        if not self._thread:
            self._thread = threading.Thread(target=self._run, daemon=True, name="soe-logwatch")
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

