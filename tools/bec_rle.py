#!/usr/bin/env python3
"""
bec_rle.py - Exact BEC / Bandai PC Engine CD graphics RLE decompressor and compressor.
Reverse-engineered directly from Dragon Ball Z (PCE-CD) resident engine:
  - $4CF3: BG 8x8 4bpp tile RLE decompressor (plane-separated)
  - $4B8A: Sprite 16x16 4bpp RLE decompressor (plane-separated)
  - $4A50: BAT 16-bit tilemap RLE decompressor
"""

def rle_decompress_bytes(data: bytes, offset: int, out_len: int):
    """
    Decompresses BEC byte RLE stream into exactly out_len bytes.
    Control byte c:
      - bit 7 == 0 (0x01..0x7F): copy c literal bytes
      - bit 7 == 1 (0x81..0xFF): repeat next byte (c & 0x7F) times
    Returns (decompressed_bytes, next_offset).
    """
    out = bytearray()
    pos = offset
    n = len(data)
    while len(out) < out_len and pos < n:
        cmd = data[pos]
        pos += 1
        if cmd & 0x80:
            cnt = cmd & 0x7F
            val = data[pos]
            pos += 1
            out.extend([val] * cnt)
        else:
            cnt = cmd
            out.extend(data[pos : pos + cnt])
            pos += cnt
    return bytes(out[:out_len]), pos

def rle_compress_bytes(raw: bytes) -> bytes:
    """
    Compresses raw bytes into BEC byte RLE stream (guaranteed lossless round-trip).
    """
    out = bytearray()
    n = len(raw)
    i = 0
    while i < n:
        # Check run of identical bytes
        run = 1
        while i + run < n and raw[i + run] == raw[i] and run < 127:
            run += 1
        if run >= 3:
            out.append(0x80 | run)
            out.append(raw[i])
            i += run
        else:
            # Collect literals until a run of >=3 or max 127
            lit_start = i
            while i < n and (i - lit_start) < 127:
                # Look ahead for run of >=3
                if i + 2 < n and raw[i] == raw[i + 1] == raw[i + 2]:
                    break
                i += 1
            lit_len = i - lit_start
            if lit_len > 0:
                out.append(lit_len)
                out.extend(raw[lit_start : lit_start + lit_len])
    return bytes(out)

def decompress_bg_tiles(data: bytes, offset: int, num_tiles: int, num_planes: int = 4):
    """
    Decompresses plane-separated BG 8x8 tiles (matching $4CF3) into standard PCE VRAM tile order
    (32 bytes per 8x8 tile: 8 words of P0/P1 followed by 8 words of P2/P3).
    """
    if num_tiles == 0:
        num_tiles = 256
    plane_size = num_tiles * 8
    planes = []
    pos = offset
    for _ in range(num_planes):
        p_bytes, pos = rle_decompress_bytes(data, pos, plane_size)
        planes.append(p_bytes)
    while len(planes) < 4:
        planes.append(bytes(plane_size))

    # Interleave into standard PCE 32-byte 8x8 tile format
    vram = bytearray(num_tiles * 32)
    for t in range(num_tiles):
        for y in range(8):
            vram[t * 32 + 2 * y]      = planes[0][t * 8 + y]
            vram[t * 32 + 2 * y + 1]  = planes[1][t * 8 + y]
            vram[t * 32 + 16 + 2 * y]     = planes[2][t * 8 + y]
            vram[t * 32 + 16 + 2 * y + 1] = planes[3][t * 8 + y]
    return bytes(vram), pos

def compress_bg_tiles(vram_tiles: bytes, num_planes: int = 4) -> bytes:
    """
    Compresses standard PCE 32-byte 8x8 tiles back into plane-separated BEC RLE format ($4CF3).
    """
    num_tiles = len(vram_tiles) // 32
    planes = [bytearray(num_tiles * 8) for _ in range(4)]
    for t in range(num_tiles):
        for y in range(8):
            planes[0][t * 8 + y] = vram_tiles[t * 32 + 2 * y]
            planes[1][t * 8 + y] = vram_tiles[t * 32 + 2 * y + 1]
            planes[2][t * 8 + y] = vram_tiles[t * 32 + 16 + 2 * y]
            planes[3][t * 8 + y] = vram_tiles[t * 32 + 16 + 2 * y + 1]
    out = bytearray()
    for p in range(num_planes):
        out.extend(rle_compress_bytes(bytes(planes[p])))
    return bytes(out)

def decompress_sprites(data: bytes, offset: int, num_sprites: int, num_planes: int = 4):
    """
    Decompresses plane-separated 16x16 sprites (matching $4B8A) into standard PCE VRAM sprite order
    (128 bytes per 16x16 sprite: 4 planes of 16 words each).
    """
    if num_sprites == 0:
        num_sprites = 256
    plane_size = num_sprites * 32
    planes = []
    pos = offset
    for _ in range(num_planes):
        p_bytes, pos = rle_decompress_bytes(data, pos, plane_size)
        planes.append(p_bytes)
    while len(planes) < 4:
        planes.append(bytes(plane_size))

    vram = bytearray(num_sprites * 128)
    for s in range(num_sprites):
        for p in range(4):
            vram[s * 128 + p * 32 : s * 128 + (p + 1) * 32] = planes[p][s * 32 : (s + 1) * 32]
    return bytes(vram), pos

def compress_sprites(vram_sprites: bytes, num_planes: int = 4) -> bytes:
    """
    Compresses standard PCE 128-byte 16x16 sprites back into plane-separated BEC RLE format ($4B8A).
    """
    num_sprites = len(vram_sprites) // 128
    out = bytearray()
    for p in range(num_planes):
        plane_data = bytearray(num_sprites * 32)
        for s in range(num_sprites):
            plane_data[s * 32 : (s + 1) * 32] = vram_sprites[s * 128 + p * 32 : s * 128 + (p + 1) * 32]
        out.extend(rle_compress_bytes(bytes(plane_data)))
    return bytes(out)

def decompress_bat(data: bytes, offset: int, base_word: int = 0):
    """
    Decompresses BEC BAT tilemap RLE (matching $4A50).
    Returns (width, height, words_list, next_offset).
    """
    width = data[offset]
    height = data[offset + 1]
    pos = offset + 2
    words = []
    while pos < len(data):
        cmd = data[pos]
        pos += 1
        if cmd == 0xFF:
            break
        mode = cmd & 0xC0
        cnt = cmd & 0x3F
        if mode == 0x00:
            for _ in range(cnt):
                w = (data[pos] | (data[pos + 1] << 8)) + base_word
                pos += 2
                words.append(w & 0xFFFF)
        elif mode == 0x40:
            w = (data[pos] | (data[pos + 1] << 8)) + base_word
            pos += 2
            for _ in range(cnt):
                words.append(w & 0xFFFF)
        elif mode == 0x80:
            w = data[pos] | (data[pos + 1] << 8)
            pos += 2
            for k in range(cnt):
                words.append((w + k + base_word) & 0xFFFF)
    return width, height, words, pos

def compress_bat(width: int, height: int, words: list, base_word: int = 0) -> bytes:
    """
    Compresses a 16-bit BAT tilemap back into BEC BAT RLE format (matching $4A50).
    Guaranteed lossless round-trip with decompress_bat().
    """
    out = bytearray([width & 0xFF, height & 0xFF])
    raw_words = [(w - base_word) & 0xFFFF for w in words]
    n = len(raw_words)
    i = 0
    while i < n:
        crun = 1
        while i + crun < n and raw_words[i + crun] == raw_words[i] and crun < 63:
            crun += 1
        irun = 1
        while i + irun < n and raw_words[i + irun] == ((raw_words[i] + irun) & 0xFFFF) and irun < 63:
            irun += 1
        if crun >= 2 and crun >= irun:
            out.append(0x40 | crun)
            out.append(raw_words[i] & 0xFF)
            out.append((raw_words[i] >> 8) & 0xFF)
            i += crun
        elif irun >= 2:
            out.append(0x80 | irun)
            out.append(raw_words[i] & 0xFF)
            out.append((raw_words[i] >> 8) & 0xFF)
            i += irun
        else:
            lit_start = i
            while i < n and (i - lit_start) < 63:
                if i + 1 < n and (
                    raw_words[i] == raw_words[i + 1]
                    or raw_words[i + 1] == ((raw_words[i] + 1) & 0xFFFF)
                ):
                    break
                i += 1
            lit_len = i - lit_start
            out.append(lit_len)
            for k in range(lit_start, i):
                out.append(raw_words[k] & 0xFF)
                out.append((raw_words[k] >> 8) & 0xFF)
    out.append(0xFF)
    return bytes(out)
