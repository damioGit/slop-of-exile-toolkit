"""One log watcher and one campaign tracker per app, started on first use."""
from __future__ import annotations

import os
import threading
import time

from soe.game import campaign, logwatch

_lock = threading.Lock()
_watcher: logwatch.LogWatcher | None = None
_tracker: campaign.Tracker | None = None


def tracker() -> campaign.Tracker:
    global _tracker
    with _lock:
        if _tracker is None:
            _tracker = campaign.Tracker()
        return _tracker


def watcher() -> logwatch.LogWatcher | None:
    """Starts watching Client.txt (once). None when no PoE2 log is found or SOE_LOGWATCH=0."""
    global _watcher
    tr = tracker()
    with _lock:
        if _watcher is None and os.environ.get("SOE_LOGWATCH") != "0":
            path = logwatch.find_log(tr.saved.get("client_log"))
            if path:
                _watcher = logwatch.LogWatcher(path)
                _watcher.subscribe(tr.on_event)
                _watcher.start()
        return _watcher


def set_log(path: str | None) -> None:
    """Use another Client.txt (or find it again when None)."""
    global _watcher
    tr = tracker()
    with _lock:
        tr.saved["client_log"] = path or None
        tr._write()
        if _watcher:
            _watcher.stop()
        _watcher = None
    watcher()


def state(ahead: int = 6) -> dict:
    w = watcher()
    v = tracker().view(time.time(), ahead)
    v["log"] = {"path": str(w.path) if w else None, "found": bool(w),
                "last_event": w.last_event_at if w else None,
                "candidates": [str(p) for p in logwatch.candidates()] if not w else []}
    return v
