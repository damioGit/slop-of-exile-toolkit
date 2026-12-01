"""One picture of the game's window, read by the text recognition built into Windows.

Only ever called for one key press of the player, with the game in front (GGG: the screen may be read once per
manual key press, and never as a trigger). Everything stays on this computer, and the picture is deleted at once.
Windows' recogniser is reached through Windows PowerShell, so nothing has to be installed. The script comes as a
command and the paths as environment variables: no execution policy is changed and nothing is put together from text.
"""
from __future__ import annotations

import ctypes
import json
import os
import struct
import subprocess
import tempfile
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TIMEOUT = 20

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-For($op, [type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  [void]$task.Wait(15000)
  $task.Result
}
$lang = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages |
  Where-Object { $_.LanguageTag -like 'en*' } | Select-Object -First 1
if (-not $lang) { '{"error":"no_english"}'; exit }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
$file = Wait-For ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:SOE_OCR_FILE)) ([Windows.Storage.StorageFile])
$stream = Wait-For ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
try {
  $decoder = Wait-For ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  # small game text reads better enlarged
  $max = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension
  $scale = [Math]::Min(2.0, $max / [Math]::Max($decoder.PixelWidth, $decoder.PixelHeight))
  $change = New-Object Windows.Graphics.Imaging.BitmapTransform
  $change.ScaledWidth = [uint32]($decoder.PixelWidth * $scale)
  $change.ScaledHeight = [uint32]($decoder.PixelHeight * $scale)
  $change.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Cubic
  $bitmap = Wait-For ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
    [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied, $change,
    [Windows.Graphics.Imaging.ExifOrientationMode]::IgnoreExifOrientation,
    [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $result = Wait-For ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  ConvertTo-Json -Compress @{ lines = @($result.Lines | ForEach-Object { [string]$_.Text }) }
} finally { $stream.Dispose() }
"""


class OcrError(RuntimeError):
    """kind: "no_english" (Windows has no English recognition), "no_picture" or "failed"."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


class _Header(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG), ("planes", wintypes.WORD),
                ("bits", wintypes.WORD), ("compression", wintypes.DWORD), ("image", wintypes.DWORD),
                ("xppm", wintypes.LONG), ("yppm", wintypes.LONG), ("used", wintypes.DWORD), ("important", wintypes.DWORD)]


def picture(hwnd: int) -> bytes:
    """The inside of a window as it is on the screen now, as a BMP file."""
    user, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")  # our own copies: types set here stay here
    H = ctypes.c_void_p
    for fn, res, args in (
            (user.GetDC, H, [H]), (user.ReleaseDC, ctypes.c_int, [H, H]),
            (user.GetClientRect, wintypes.BOOL, [H, ctypes.POINTER(wintypes.RECT)]),
            (user.ClientToScreen, wintypes.BOOL, [H, ctypes.POINTER(wintypes.POINT)]),
            (gdi.CreateCompatibleDC, H, [H]), (gdi.CreateCompatibleBitmap, H, [H, ctypes.c_int, ctypes.c_int]),
            (gdi.SelectObject, H, [H, H]), (gdi.DeleteObject, wintypes.BOOL, [H]), (gdi.DeleteDC, wintypes.BOOL, [H]),
            (gdi.BitBlt, wintypes.BOOL, [H] + [ctypes.c_int] * 4 + [H] + [ctypes.c_int] * 2 + [wintypes.DWORD]),
            (gdi.GetDIBits, ctypes.c_int, [H, H, wintypes.UINT, wintypes.UINT, H, H, wintypes.UINT])):
        fn.restype, fn.argtypes = res, args
    rect, at = wintypes.RECT(), wintypes.POINT(0, 0)
    if not user.GetClientRect(hwnd, ctypes.byref(rect)) or not user.ClientToScreen(hwnd, ctypes.byref(at)):
        raise OcrError("no_picture")
    w, h = rect.right, rect.bottom
    if w < 50 or h < 50 or w * h > 60_000_000:
        raise OcrError("no_picture")
    screen = user.GetDC(None)
    mem = gdi.CreateCompatibleDC(screen)
    bmp = gdi.CreateCompatibleBitmap(screen, w, h)
    old = gdi.SelectObject(mem, bmp)
    try:
        head = _Header(ctypes.sizeof(_Header), w, h, 1, 32, 0, w * h * 4)
        data = ctypes.create_string_buffer(w * h * 4)
        copied = gdi.BitBlt(mem, 0, 0, w, h, screen, at.x, at.y, 0x00CC0020)
        gdi.SelectObject(mem, old)  # GetDIBits needs the bitmap out of the DC
        if not copied or gdi.GetDIBits(mem, bmp, 0, h, data, ctypes.byref(head), 0) != h:
            raise OcrError("no_picture")
    finally:
        gdi.SelectObject(mem, old)
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(mem)
        user.ReleaseDC(None, screen)
    offset = 14 + ctypes.sizeof(_Header)
    return struct.pack("<2sIHHI", b"BM", offset + len(data), 0, 0, offset) + bytes(head) + data.raw


def read(image: bytes) -> list[str]:
    """The lines of text in a BMP."""
    folder = ROOT / "data" / "scan"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("shot-*.bmp"):  # left behind if the app was closed in the middle of a scan
        old.unlink(missing_ok=True)
    fd, name = tempfile.mkstemp(prefix="shot-", suffix=".bmp", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(image)
        exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        r = subprocess.run([str(exe), "-NoProfile", "-NonInteractive", "-Command", SCRIPT], capture_output=True,
                           timeout=TIMEOUT, env={**os.environ, "SOE_OCR_FILE": name}, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = json.loads(r.stdout.decode("utf-8", "replace").strip().lstrip("\ufeff").splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as e:
        raise OcrError("failed") from e
    finally:
        Path(name).unlink(missing_ok=True)
    if out.get("error"):
        raise OcrError(out["error"])
    lines = out.get("lines")
    return [x for x in ([lines] if isinstance(lines, str) else lines or []) if isinstance(x, str)]
