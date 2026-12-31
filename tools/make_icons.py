#!/usr/bin/env python3
"""
Generate the extension icons (pure stdlib, no Pillow).

    python3 tools/make_icons.py
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "extension" / "icons"

BG_TOP = (99, 102, 241)     # indigo-500
BG_BOTTOM = (67, 56, 202)   # indigo-700
SHIELD = (255, 255, 255)
CHECK = (67, 56, 202)

CORNER_R = 0.18
SHIELD_TOP = 0.20
SHIELD_BOTTOM = 0.80
SHIELD_HALF = 0.30


def inside_bg(u, v):
    """Rounded square 0..1 with corner radius CORNER_R."""
    if not (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0):
        return False
    r = CORNER_R
    dx = max(r - u, u - (1 - r), 0)
    dy = max(r - v, v - (1 - r), 0)
    return dx * dx + dy * dy <= r * r


def inside_shield(u, v):
    if v < SHIELD_TOP or v > SHIELD_BOTTOM:
        return False
    t = (v - SHIELD_TOP) / (SHIELD_BOTTOM - SHIELD_TOP)
    half = SHIELD_HALF * (1 - t ** 1.7)
    return abs(u - 0.5) <= half


def seg_dist(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / (vx * vx + vy * vy + 1e-9)))
    dx, dy = px - (ax + t * vx), py - (ay + t * vy)
    return (dx * dx + dy * dy) ** 0.5


def inside_check(u, v):
    pts = [(0.385, 0.50), (0.465, 0.585), (0.615, 0.40)]
    for i in range(len(pts) - 1):
        if seg_dist(u, v, *pts[i], *pts[i + 1]) < 0.045:
            return True
    return False


def pixel_at(u, v):
    if not inside_bg(u, v):
        return (0, 0, 0, 0)
    if inside_shield(u, v):
        if inside_check(u, v):
            return (*CHECK, 255)
        return (*SHIELD, 255)
    t = v
    rgb = tuple(round(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3))
    return (*rgb, 255)


def render(size: int):
    ss = 4  # 4x supersampling
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            r = g = b = a = 0
            for sy in range(ss):
                for sx in range(ss):
                    u = (x + (sx + 0.5) / ss) / size
                    v = (y + (sy + 0.5) / ss) / size
                    pr, pg, pb, pa = pixel_at(u, v)
                    r += pr
                    g += pg
                    b += pb
                    a += pa
            n = ss * ss
            row += bytes((r // n, g // n, b // n, a // n))
        rows.append(bytes(row))
    return rows


def write_png(path: Path, size: int, rows):
    def chunk(tag: bytes, data: bytes) -> bytes:
        raw = tag + data
        return struct.pack(">I", len(data)) + raw + struct.pack(">I", zlib.crc32(raw))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    idat = zlib.compress(b"".join(b"\x00" + r for r in rows), 9)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b""))
    path.write_bytes(png)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 48, 128):
        rows = render(size)
        write_png(OUT / f"icon{size}.png", size, rows)
        print(f"wrote {OUT / f'icon{size}.png'}")


if __name__ == "__main__":
    main()
