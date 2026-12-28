"""
m6_title_hint.py - Renders a crisp, discreet "Select : Options" hint into the bottom-right sky
of the Title Screen (Scene 32, rows 27..28, cols 23..31, y=221..226) aligned with
"© BANDAI 1994" (y=218..227) for Multi-6.
Relocates BG0 (+6 B) and BG1 (-200 B) inside the existing 207-byte free gap between BG0 and BG1
(updating Scene 32's 2 loader pointers at 0x2631 and 0x2639) so both BAT and BG1 fit easily.
100% isolated from tools/patch_graphics_en.py.
"""

import glob
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import bec_rle
import cd_mode1
import patch_graphics_en as pge
import png_util

# Crisp mixed-case 6px bitmap font (fits 100% inside row 28 y=224..231 with 1px black outline,
# featuring a clean 1px-stem 't', 'l', and 'i').
FONT_HINT_MIXED = {
    "S": ["0111", "1000", "0110", "0001", "1001", "0110"],
    "e": ["0000", "0110", "1001", "1111", "1000", "0111"],
    "l": ["10", "10", "10", "10", "10", "01"],
    "c": ["0000", "0111", "1000", "1000", "1000", "0111"],
    "t": ["010", "111", "010", "010", "010", "001"],
    " ": ["0", "0", "0", "0", "0", "0"],
    ":": ["0", "1", "0", "0", "1", "0"],
    "O": ["0110", "1001", "1001", "1001", "1001", "0110"],
    "p": ["0000", "1110", "1001", "1110", "1000", "1000"],
    "i": ["1", "0", "1", "1", "1", "1"],
    "o": ["0000", "0110", "1001", "1001", "1001", "0110"],
    "n": ["0000", "1110", "1001", "1001", "1001", "1001"],
    "s": ["0000", "0111", "1000", "0110", "0001", "1110"],
}


def patch_title_options_hint(track2_path: str | Path, export_preview: bool = True) -> None:
    """
    Patches Scene 32 (abs_sec=4726) in the Multi-6 Track 02 to display a crisp
    'Select : Option' in the bottom-right corner (row 28, cols 24..31, y=224..231).
    Allocates tiles 0x260..0x266 on row 28 cols 25..31 (continuing 0x25C..0x25F in 1 ascending
    RLE run, moving row 26 col 4 from 0x260 to 0x270) so BOTH BAT RLE and BG1 RLE fit easily!
    """
    with open(REPO_ROOT / "extracted" / "scenes_metadata.json", "r", encoding="utf-8") as mf:
        meta = json.load(mf)
    abs_sec_32 = meta[32]["abs_sector"]
    num_secs_32 = meta[32]["num_sectors"]

    with open(track2_path, "r+b") as f:
        sc32 = cd_mode1.read_user_sectors(f, abs_sec_32, num_secs_32)

        w, h, bat, _ = bec_rle.decompress_bat(sc32, 0x0EE40)
        bg0_raw, bg0_end = bec_rle.decompress_bg_tiles(sc32, 0x0EF72, 256, 4)
        bg0_rle = sc32[0x0EF72:bg0_end]
        bg1_raw, _ = bec_rle.decompress_bg_tiles(sc32, 0x1073A, 256, 4)

        sc32_orig_path = glob.glob(str(REPO_ROOT / "extracted" / "scenes" / "scene_32_*.bin"))[0]
        with open(sc32_orig_path, "rb") as fo:
            sc32_orig = fo.read()
        _, orig_bg1_end = bec_rle.decompress_bg_tiles(sc32_orig, 0x1073A, 256, 4)

        # Decode full 256x240 image to preserve exact sky/copyright/boot pixels
        base_img = [[0] * 256 for _ in range(30 * 8)]
        for r in range(30):
            for c in range(32):
                tid = bat[r * w + c] & 0xFFF
                if 0x100 <= tid <= 0x1FF:
                    tile = png_util.decode_bg_tile_8x8(bg0_raw, (tid - 0x100) * 32)
                elif 0x200 <= tid <= 0x2FF:
                    tile = png_util.decode_bg_tile_8x8(bg1_raw, (tid - 0x200) * 32)
                else:
                    tile = [[0] * 8 for _ in range(8)]
                for ty in range(8):
                    for tx in range(8):
                        base_img[r * 8 + ty][c * 8 + tx] = tile[ty][tx]

        img = [row[:] for row in base_img]

        # Render "Select : Options" in white (0xF) + 1px black outline (0xE) at y=221..226
        # (centered vertically with "© BANDAI 1994" at y=218..227, baseline 226..227).
        text = "Select : Options"
        total_w = sum(len(FONT_HINT_MIXED[ch][0]) for ch in text) + (len(text) - 1)
        x0 = 254 - total_w  # Right-aligned at x=254
        y0 = 221            # 6px glyph at y=221..226 + 1px outline at y=220..227
        assert x0 >= 186, f"'Select : Options' starts at x0={x0} < 186"

        mask = [[0] * 256 for _ in range(240)]
        cx = x0
        for ch in text:
            glyph = FONT_HINT_MIXED[ch]
            gw = len(glyph[0])
            gh = len(glyph)
            for gy in range(gh):
                for gx in range(gw):
                    if glyph[gy][gx] == "1":
                        mask[y0 + gy][cx + gx] = 1
            cx += gw + 1

        for y in range(216, 232):
            for x in range(184, 256):
                if mask[y][x]:
                    img[y][x] = 0xF
                else:
                    near = any(
                        mask[y + dy][x + dx]
                        for dy in (-1, 0, 1)
                        for dx in (-1, 0, 1)
                        if 0 <= y + dy < 240 and 0 <= x + dx < 256
                    )
                    if near:
                        img[y][x] = 0xE

        # Allocate free BG1 tiles (0x260..) for any modified cell on rows 27..28, cols 23..31
        bat_mod = list(bat)
        bg1_buf = bytearray(bg1_raw)
        used = {t & 0xFFF for t in bat_mod}
        free_iter = iter(t for t in range(0x260, 0x300) if t not in used)

        touched = []
        for r in (27, 28):
            for c in range(23, 32):
                changed = any(
                    img[r * 8 + ty][c * 8 + tx] != base_img[r * 8 + ty][c * 8 + tx]
                    for ty in range(8)
                    for tx in range(8)
                )
                if not changed:
                    continue
                tid = bat_mod[r * w + c] & 0xFFF
                if tid == 0x100:
                    tid = next(free_iter)
                    bat_mod[r * w + c] = (bat_mod[r * w + c] & 0xF000) | tid
                assert 0x200 <= tid <= 0x2FF, f"Unexpected tile 0x{tid:03X} at ({r},{c})"
                touched.append((r, c, tid))

        for r, c, tid in touched:
            tile_grid = [[img[r * 8 + ty][c * 8 + tx] for tx in range(8)] for ty in range(8)]
            enc = pge.encode_bg_tile_8x8(tile_grid)
            idx = tid - 0x200
            bg1_buf[idx * 32 : (idx + 1) * 32] = enc

        new_bat_rle = bec_rle.compress_bat(w, h, bat_mod)
        new_bg1_rle = bec_rle.compress_bg_tiles(bytes(bg1_buf), 4)

        # Pack BAT (0x0EE40, Bank 7) -> BG0 (Bank 7) -> BG1 (Bank 8) inside 0x0EE40..orig_bg1_end
        new_bat_off = 0x0EE40
        new_bg0_off = new_bat_off + len(new_bat_rle)
        new_bg1_off = max(0x10000, new_bg0_off + len(bg0_rle))
        assert new_bg0_off < 0x10000, f"BG0 crossed Bank 7: 0x{new_bg0_off:05X}"
        assert new_bg1_off + len(new_bg1_rle) <= orig_bg1_end, (
            f"Packed BAT+BG0+BG1 exceeds Scene 32 slot: "
            f"0x{new_bg1_off + len(new_bg1_rle):05X} > 0x{orig_bg1_end:05X}"
        )

        # Verify round-trip decompression
        rw, rh, rwords, _ = bec_rle.decompress_bat(new_bat_rle, 0)
        assert (rw, rh, rwords) == (w, h, bat_mod)
        rbg1, _ = bec_rle.decompress_bg_tiles(new_bg1_rle, 0, 256, 4)
        assert rbg1 == bytes(bg1_buf)

        # Assemble contiguous 0x0EE40..orig_bg1_end block
        total_slot = orig_bg1_end - new_bat_off
        packed = bytearray(total_slot)
        packed[0 : len(new_bat_rle)] = new_bat_rle
        bg0_rel = new_bg0_off - new_bat_off
        packed[bg0_rel : bg0_rel + len(bg0_rle)] = bg0_rle
        bg1_rel = new_bg1_off - new_bat_off
        packed[bg1_rel : bg1_rel + len(new_bg1_rle)] = new_bg1_rle

        # Update Scene 32 loader pointers (0x2631 = BG0 $8xxx Bank 7, 0x2639 = BG1 $Axxx Bank 8)
        assert sc32[0x2631:0x2634] == bytes([0x72, 0x8F, 0x07])
        assert sc32[0x2639:0x263C] == bytes([0x3A, 0xA7, 0x08])
        bg0_ptr = 0x8000 + (new_bg0_off % 0x2000)
        bg1_ptr = 0xA000 + (new_bg1_off % 0x2000)
        pge.patch_bytes_into_track2(f, abs_sec_32, 0x2631, bytes([bg0_ptr & 0xFF, bg0_ptr >> 8]))
        pge.patch_bytes_into_track2(f, abs_sec_32, 0x2639, bytes([bg1_ptr & 0xFF, bg1_ptr >> 8]))
        pge.patch_bytes_into_track2(f, abs_sec_32, new_bat_off, bytes(packed))

        if export_preview:
            pal = png_util.pce_palette_to_rgb(sc32[0x02F6E : 0x02F8E])
            y_s, y_e = 196, 236
            zoom = [bytearray(256 * 3) for _ in range((y_e - y_s) * 3)]
            for yy in range(y_e - y_s):
                row = img[y_s + yy]
                for xx in range(256):
                    v = row[xx]
                    for dy in range(3):
                        for dx in range(3):
                            zoom[yy * 3 + dy][xx * 3 + dx] = v
            prev_dir = REPO_ROOT / "extracted" / "gfx" / "preview"
            os.makedirs(prev_dir, exist_ok=True)
            png_util.write_png_indexed(str(prev_dir / "multi6_title_hint.png"), 256 * 3, (y_e - y_s) * 3, zoom, pal)

        print(
            f"Patched Title Screen 'Select : Options' hint (x={x0}..{cx-1}, y={y0}..{y0+5}) into Scene 32 "
            f"(BAT {len(new_bat_rle)} B, BG0 @ ${bg0_ptr:04X}, BG1 @ ${bg1_ptr:04X} {len(new_bg1_rle)}/{orig_bg1_end - new_bg1_off} B)"
        )
