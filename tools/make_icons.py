#!/usr/bin/env python3
"""Generate the extension icons (pure stdlib PNG writer, 4x supersampling)."""
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "extension" / "icons"
BG = (23, 26, 33)
RED = (227, 10, 23)
WHITE = (240, 242, 247)
YELLOW = (255, 228, 92)


def inside_round_rect(x, y, x0, y0, x1, y1, r):
    if x < x0 or x > x1 or y < y0 or y > y1:
        return False
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def shade(u, v):
    """Colour of the icon at normalised coords (0..1). None = transparent."""
    if not inside_round_rect(u, v, 0.02, 0.02, 0.98, 0.98, 0.2):
        return None
    if inside_round_rect(u, v, 0.02, 0.02, 0.98, 0.98, 0.2) and v < 0.16:
        return RED
    # two subtitle bars
    if inside_round_rect(u, v, 0.16, 0.50, 0.84, 0.62, 0.06):
        return WHITE
    if inside_round_rect(u, v, 0.24, 0.70, 0.76, 0.82, 0.06):
        return YELLOW
    # play triangle
    if 0.40 <= u <= 0.62 and abs(v - 0.33) <= (0.62 - u) * 0.62 and v > 0.2:
        return WHITE
    return BG


def render(size, ss=4):
    rows = []
    n = size * ss
    for py in range(size):
        row = bytearray([0])
        for px in range(size):
            acc = [0, 0, 0, 0]
            for sy in range(ss):
                for sx in range(ss):
                    c = shade((px * ss + sx + 0.5) / n, (py * ss + sy + 0.5) / n)
                    if c:
                        acc[0] += c[0]; acc[1] += c[1]; acc[2] += c[2]; acc[3] += 255
            k = ss * ss
            a = acc[3] // k
            if a:
                cov = acc[3] / 255
                row += bytes([int(acc[0] / cov), int(acc[1] / cov), int(acc[2] / cov), a])
            else:
                row += b"\0\0\0\0"
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for s in (16, 32, 48, 128):
        (OUT / f"icon{s}.png").write_bytes(render(s))
        print("wrote", OUT / f"icon{s}.png")
