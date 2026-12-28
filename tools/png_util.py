#!/usr/bin/env python3
"""
png_util.py - Pure-Python PNG writer & PC Engine VDC 4bpp tile/sprite renderer.
Zero external dependencies (uses only zlib & struct).
"""

import struct
import zlib

def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

def write_png_indexed(path: str, width: int, height: int, pixels: list, palette_rgb: list):
    """
    Writes an 8-bit indexed PNG.
    pixels: list of rows, each row is a list/bytes of palette indices (0..255) of length width.
    palette_rgb: list of (R, G, B) tuples (up to 256).
    """
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    plte = bytearray()
    for r, g, b in palette_rgb:
        plte.extend((r & 0xFF, g & 0xFF, b & 0xFF))
    raw = bytearray()
    for row in pixels:
        raw.append(0) # filter type 0
        raw.extend(row)
    idat = zlib.compress(bytes(raw), 9)
    with open(path, "wb") as f:
        f.write(sig)
        f.write(_png_chunk(b"IHDR", ihdr))
        f.write(_png_chunk(b"PLTE", bytes(plte)))
        f.write(_png_chunk(b"IDAT", idat))
        f.write(_png_chunk(b"IEND", b""))

def pce_palette_to_rgb(pal_bytes: bytes) -> list:
    """
    Converts PC Engine VCE 9-bit GRB palette words (16 colors = 32 bytes) to RGB tuples.
    Format: 0000 000G GGRR RBBB (little-endian 16-bit word).
    """
    colors = []
    for i in range(0, len(pal_bytes), 2):
        w = pal_bytes[i] | (pal_bytes[i+1] << 8)
        b = (w & 7) * 36
        r = ((w >> 3) & 7) * 36
        g = ((w >> 6) & 7) * 36
        colors.append((r, g, b))
    return colors

DEFAULT_PALETTE_16 = [
    (0, 0, 0),       (255, 255, 255), (220, 40, 40),   (40, 220, 40),
    (40, 100, 240),  (240, 220, 40),  (240, 120, 40),  (200, 40, 200),
    (40, 220, 220),  (160, 160, 160), (96, 96, 96),    (255, 180, 140),
    (160, 80, 40),   (80, 160, 80),   (80, 80, 180),   (255, 220, 180),
]

def decode_bg_tile_8x8(data: bytes, offset: int = 0) -> list:
    """Decodes one PCE 8x8 4bpp background tile (32 bytes) -> 8x8 color indices."""
    rows = []
    for y in range(8):
        p0 = data[offset + 2*y]
        p1 = data[offset + 2*y + 1]
        p2 = data[offset + 16 + 2*y]
        p3 = data[offset + 16 + 2*y + 1]
        row = []
        for x in range(8):
            bit = 7 - x
            c = ((p0 >> bit) & 1) | (((p1 >> bit) & 1) << 1) | (((p2 >> bit) & 1) << 2) | (((p3 >> bit) & 1) << 3)
            row.append(c)
        rows.append(row)
    return rows

def decode_spr_16x16(data: bytes, offset: int = 0) -> list:
    """Decodes one PCE 16x16 4bpp sprite (128 bytes: 4 planes of 16 words) -> 16x16 color indices."""
    rows = []
    for y in range(16):
        # Each plane is 16 words (32 bytes), little-endian 16-bit word, MSB = leftmost pixel
        w0 = data[offset + 0*32 + 2*y] | (data[offset + 0*32 + 2*y + 1] << 8)
        w1 = data[offset + 1*32 + 2*y] | (data[offset + 1*32 + 2*y + 1] << 8)
        w2 = data[offset + 2*32 + 2*y] | (data[offset + 2*32 + 2*y + 1] << 8)
        w3 = data[offset + 3*32 + 2*y] | (data[offset + 3*32 + 2*y + 1] << 8)
        row = []
        for x in range(16):
            bit = 15 - x
            c = ((w0 >> bit) & 1) | (((w1 >> bit) & 1) << 1) | (((w2 >> bit) & 1) << 2) | (((w3 >> bit) & 1) << 3)
            row.append(c)
        rows.append(row)
    return rows

def render_bg_sheet(data: bytes, out_png: str, cols: int = 16, palette=None):
    """Renders raw PCE 8x8 BG tiles into a PNG sheet."""
    num_tiles = len(data) // 32
    if num_tiles == 0:
        return
    rows_cnt = (num_tiles + cols - 1) // cols
    w = cols * 8
    h = rows_cnt * 8
    img = [bytearray(w) for _ in range(h)]
    for t in range(num_tiles):
        tile = decode_bg_tile_8x8(data, t * 32)
        tx = (t % cols) * 8
        ty = (t // cols) * 8
        for y in range(8):
            for x in range(8):
                img[ty + y][tx + x] = tile[y][x]
    write_png_indexed(out_png, w, h, img, palette or DEFAULT_PALETTE_16)

def render_spr_sheet(data: bytes, out_png: str, cols: int = 16, palette=None):
    """Renders raw PCE 16x16 sprites into a PNG sheet."""
    num_spr = len(data) // 128
    if num_spr == 0:
        return
    rows_cnt = (num_spr + cols - 1) // cols
    w = cols * 16
    h = rows_cnt * 16
    img = [bytearray(w) for _ in range(h)]
    for s in range(num_spr):
        spr = decode_spr_16x16(data, s * 128)
        sx = (s % cols) * 16
        sy = (s // cols) * 16
        for y in range(16):
            for x in range(16):
                img[sy + y][sx + x] = spr[y][x]
    write_png_indexed(out_png, w, h, img, palette or DEFAULT_PALETTE_16)
