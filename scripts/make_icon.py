"""Draw the app icon (assets/soe.ico, assets/soe-256.png) from soe/web/static/idol.svg, with no image library.

Knows only what idol.svg uses: polygons and paths (M H V Q L Z, absolute) with flat or top-to-bottom gradient fills
and strokes, one half that is mirrored, and shapes after it. Draws big without smoothing, then averages the pixels.
Writes a multi-size .ico whose images are PNGs (supported since Windows Vista).
"""
from __future__ import annotations

import math
import re
import struct
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SVG = ROOT / "soe" / "web" / "static" / "idol.svg"
OUT = ROOT / "assets" / "soe.ico"
NS = "{http://www.w3.org/2000/svg}"
BOX, LEFT, TOP = 256, -128, -139  # a square around the 256 x 222 drawing


def _png(size: int, rgba: bytes) -> bytes:
    raw = b"".join(b"\x00" + rgba[y * size * 4:(y + 1) * size * 4] for y in range(size))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _rgb(text: str):
    return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))


def _points(el) -> tuple[list[tuple[float, float]], bool]:
    """The outline as points, and whether it is closed."""
    if el.tag == NS + "polygon":
        n = [float(v) for v in re.findall(r"-?[\d.]+", el.get("points"))]
        return list(zip(n[::2], n[1::2])), True
    pts, closed = [], False
    for cmd, args in re.findall(r"([A-Za-z])([^A-Za-z]*)", el.get("d")):
        n = [float(v) for v in re.findall(r"-?[\d.]+", args)]
        if cmd in "ML":
            pts += zip(n[::2], n[1::2])
        elif cmd == "H":
            pts += [(x, pts[-1][1]) for x in n]
        elif cmd == "V":
            pts += [(pts[-1][0], y) for y in n]
        elif cmd == "Q":
            for k in range(0, len(n), 4):
                (x0, y0), (x1, y1, x2, y2) = pts[-1], n[k:k + 4]
                for i in range(1, 17):
                    q = i / 16
                    pts.append(((1 - q) ** 2 * x0 + 2 * q * (1 - q) * x1 + q * q * x2,
                                (1 - q) ** 2 * y0 + 2 * q * (1 - q) * y1 + q * q * y2))
        elif cmd == "Z":
            closed = True
        else:
            raise ValueError(f"idol.svg uses the path command {cmd}, which this script does not draw")
    return pts, closed


def _shapes(el, inherited):
    """(element, its style) for every shape, in drawing order; groups pass their style down."""
    style = {**inherited, **{k: el.get(k) for k in ("fill", "stroke", "stroke-width") if el.get(k)}}
    if el.tag in (NS + "polygon", NS + "path"):
        yield el, style
    for child in el:
        yield from _shapes(child, style)


class Canvas:
    def __init__(self, scale: int, gradients: dict):
        self.k, self.n = scale, BOX * scale
        self.px = [[None] * self.n for _ in range(self.n)]
        self.gradients = gradients

    def _fill(self, pts, paint):
        k, ys = self.k, [p[1] for p in pts]
        low, high = min(ys), max(ys)
        stops = self.gradients.get(paint[5:-1]) if paint.startswith("url(") else [(0.0, _rgb(paint))]
        for row in range(max(0, int((low - TOP) * k)), min(self.n, int((high - TOP) * k) + 1)):
            y = (row + .5) / k + TOP
            q = (y - low) / (high - low)
            col = stops[-1][1]
            for (a, ca), (b, cb) in zip(stops, stops[1:]):
                if q <= b:
                    f = max(0.0, (q - a) / (b - a))
                    col = tuple(round(u + (v - u) * f) for u, v in zip(ca, cb))
                    break
            xs = sorted(x0 + (y - y0) * (x1 - x0) / (y1 - y0)
                        for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]) if (y0 <= y) != (y1 <= y))
            for x0, x1 in zip(xs[::2], xs[1::2]):
                a, b = (max(0, min(self.n, math.ceil((x - LEFT) * k - .5))) for x in (x0, x1))
                self.px[row][a:b] = [col] * (b - a)

    def _stroke(self, pts, closed, col, width):
        k, r = self.k, width / 2
        for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1] if closed else pts[1:]):
            dx, dy = x1 - x0, y1 - y0
            length = dx * dx + dy * dy
            if not length:
                continue
            cols = range(max(0, int((min(x0, x1) - r - LEFT) * k)), min(self.n, int((max(x0, x1) + r - LEFT) * k) + 1))
            for row in range(max(0, int((min(y0, y1) - r - TOP) * k)), min(self.n, int((max(y0, y1) + r - TOP) * k) + 1)):
                y, line = (row + .5) / k + TOP, self.px[row]
                for c in cols:
                    x = (c + .5) / k + LEFT
                    f = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / length))
                    if (x - x0 - f * dx) ** 2 + (y - y0 - f * dy) ** 2 <= r * r:
                        line[c] = col

    def draw(self, el, style):
        pts, closed = _points(el)
        if style.get("fill", "#000000") != "none":
            self._fill(pts, style.get("fill", "#000000"))
        if style.get("stroke", "none") != "none":
            self._stroke(pts, closed, _rgb(style["stroke"]), float(style.get("stroke-width", 1)))

    def mirror(self):
        half = self.n // 2
        for row in self.px:
            row[:half] = row[:half - 1:-1]

    def shrink(self, size: int) -> bytes:
        step, out = self.n // size, bytearray()
        assert step * size == self.n
        for y in range(0, self.n, step):
            for x in range(0, self.n, step):
                hit = [p for row in self.px[y:y + step] for p in row[x:x + step] if p]
                out += bytes(round(sum(p[i] for p in hit) / len(hit)) for i in range(3)) if hit else b"\0\0\0"
                out.append(round(255 * len(hit) / step ** 2))
        return bytes(out)


def render(scale: int) -> Canvas:
    root = ET.parse(SVG).getroot()
    gradients = {g.get("id"): [(float(s.get("offset")), _rgb(s.get("stop-color"))) for s in g]
                 for g in root.iter(NS + "linearGradient")}
    c = Canvas(scale, gradients)
    for el, style in _shapes(next(g for g in root.iter(NS + "g") if g.get("id") == "half"), {}):
        c.draw(el, style)
    c.mirror()
    for top in root:
        if top.tag in (NS + "polygon", NS + "path"):
            for el, style in _shapes(top, {}):
                c.draw(el, style)
    return c


def main():
    big, thirds = render(4), render(3)  # 1024 px, and 768 px for the sizes that do not divide 1024
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = [_png(s, (thirds if s % 3 == 0 else big).shrink(s)) for s in sizes]
    offset = 6 + 16 * len(sizes)
    entries = b""
    for s, img in zip(sizes, images):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(img), offset)
        offset += len(img)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_bytes(struct.pack("<HHH", 0, 1, len(sizes)) + entries + b"".join(images))
    (OUT.parent / "soe-256.png").write_bytes(images[-1])
    print(f"{OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
