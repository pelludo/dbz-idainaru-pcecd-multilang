#!/usr/bin/env python3
"""
extract_battle_taunts.py - Extracts Battle Move-Selection Taunt ADPCM clips (WAV)
and renders PNG previews of the fixed move-selection VRAM packs so subtitle
vertical placement (SATB_Y) can be chosen accurately per illustration.
"""

import os
import struct
import sys
import wave

sys.path.insert(0, os.path.dirname(__file__))
from config import ORIG_TRACK2, REPO_ROOT
import cd_mode1
import extract_adpcm
import png_util

OUT_AUDIO_DIR = REPO_ROOT / "extracted" / "audio" / "battle_taunts"
OUT_GFX_DIR = REPO_ROOT / "extracted" / "gfx" / "battle_taunts"

# Battle 01: Goku vs Tenshinhan #1 (22nd Budokai) — 5 modules, 3 unique VRAM packs, 12 unique clips
TIEN1_MODULES = [3958, 22718, 22725, 22732, 32469]
TIEN1_PACKS = [
    ("4566", 3958, 4566),
    ("22423", 22718, 22423),
    ("22455", 22725, 22455),
]


def read_sectors(f, abs_sec: int, n_sec: int) -> bytes:
    buf = bytearray()
    for s in range(abs_sec, abs_sec + n_sec):
        buf.extend(cd_mode1.read_user_sector(f, s))
    return bytes(buf)


def parse_module_taunts(b1: bytes) -> list[dict]:
    """Parses the ADPCM bank/clip descriptor table from a move-selection module's Bank 1."""
    idx12 = b1.find(b"\x7b\x20\x03\x00")
    assert idx12 != -1 and b1[idx12 - 3] == 0x12, "Missing cmd12 -> $207B ADPCM pointer!"
    src = b1[idx12 - 2] | (b1[idx12 - 1] << 8)
    ptr = b1[src - 0x8000] | (b1[src - 0x8000 + 1] << 8)
    tbl_off = ptr - 0x8000

    idx4758 = b1.find(b"\x20\x58\x47")
    assert idx4758 != -1
    enemy_off = b1[idx4758 - 10]
    mask2 = b1[idx4758 + 9]
    n_clips = mask2 + 1

    entries = []
    for slot in range(enemy_off * 2):
        ep = struct.unpack_from("<H", b1, tbl_off + slot * 2)[0]
        eoff = ep - 0x8000
        s_abs = ((b1[eoff + 1] << 16) | (b1[eoff + 2] << 8) | b1[eoff + 3]) + 225
        n_sec = b1[eoff + 4]
        clips = []
        for c in range(n_clips):
            coff = eoff + 5 + c * 5
            c_addr = b1[coff] | (b1[coff + 1] << 8)
            c_len = b1[coff + 2] | (b1[coff + 3] << 8)
            c_rate = b1[coff + 4]
            hz = int(round(32087.5 / (16 - c_rate)))
            clips.append({
                "clip": c,
                "addr": c_addr,
                "len": c_len,
                "rate": c_rate,
                "hz": hz,
            })
        entries.append({
            "slot": slot,
            "side": "goku" if slot < enemy_off else "tien",
            "abs_sec": s_abs,
            "n_sec": n_sec,
            "clips": clips,
        })
    return entries


def extract_tien1_wavs():
    OUT_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    with open(ORIG_TRACK2, "rb") as f:
        b1 = read_sectors(f, 3958 + 4, 3)
        slots = parse_module_taunts(b1)

        seen_banks = {}
        extracted = []
        for ent in slots:
            key = (ent["abs_sec"], ent["n_sec"])
            if key not in seen_banks:
                seen_banks[key] = read_sectors(f, ent["abs_sec"], ent["n_sec"])
            else:
                continue  # skip duplicate slot pointers (2==1, 6==5)
            bank_raw = seen_banks[key]
            for cl in ent["clips"]:
                c_raw = bank_raw[cl["addr"] : cl["addr"] + cl["len"]]
                pcm = extract_adpcm.decode_msm5205(c_raw)
                hz = cl["hz"]
                dur = (len(pcm) // 2) / float(hz)
                wav_name = f"tien1_{ent['side']}_s{ent['slot']}_c{cl['clip']}.wav"
                wav_path = OUT_AUDIO_DIR / wav_name
                with wave.open(str(wav_path), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(hz)
                    wf.writeframes(pcm)
                extracted.append((wav_name, ent["slot"], cl["clip"], hz, dur))
                print(f"Extracted {wav_name}: slot={ent['slot']} clip={cl['clip']} {hz}Hz dur={dur:.2f}s")
    return extracted


def render_pack_previews():
    OUT_GFX_DIR.mkdir(parents=True, exist_ok=True)
    with open(ORIG_TRACK2, "rb") as f:
        for pack_name, mod_sec, pack_sec in TIEN1_PACKS:
            b1 = read_sectors(f, mod_sec + 4, 3)
            vram = read_sectors(f, pack_sec, 32)

            # Parse palettes from $8069 (VCE $0000, $20 colors) and $80FC Player script (VCE $0060, $70 colors)
            # In $8069: 1B 75 80 01  00 00 00 <lo> <hi> 01 <cnt>
            pal_vce = [(0, 0, 0)] * 256
            p0_src = b1[0x70] | (b1[0x71] << 8)
            p0_cnt = b1[0x73]
            pal_vce[0:p0_cnt] = png_util.pce_palette_to_rgb(
                b1[p0_src - 0x8000 : p0_src - 0x8000 + p0_cnt * 2]
            )

            # Player advantage palette script at $80FC
            idx_80fc = b1.find(b"\xad\x63\x3d\xd0\x0d")
            p_scr = b1[idx_80fc + 6] | (b1[idx_80fc + 10] << 8)
            off = p_scr - 0x8000
            # First cmd 00 in P script: 00 <vce_lo> <vce_hi> <src_lo> <src_hi> <bank> <cnt>
            assert b1[off] == 0x00
            vce_addr = b1[off + 1] | (b1[off + 2] << 8)
            src_addr = b1[off + 3] | (b1[off + 4] << 8)
            cnt = b1[off + 6]
            pal_vce[vce_addr : vce_addr + cnt] = png_util.pce_palette_to_rgb(
                b1[src_addr - 0x8000 : src_addr - 0x8000 + cnt * 2]
            )

            # Guide colors at palette indices 250, 251, 252
            pal_vce[250] = (255, 64, 64)    # Red: top band y=8..24 (SATB_Y=72)
            pal_vce[251] = (64, 255, 64)    # Green: bottom band y=152..168 (SATB_Y=216)
            pal_vce[252] = (255, 255, 255)  # White: mid-bottom y=144..160 (SATB_Y=208)

            # Decode 64x32 BAT ($0000..$0FFF), BYR = 40 ($2EFE=$28) for top 172 scanlines
            # Note: screen 256x172 (32x22 tiles scrolled by +40px = row 5..26.5)
            byr = 40
            w, h = 256, 176
            tile_cache = {}
            img = [bytearray(w) for _ in range(h)]
            for sy in range(h):
                vy = (sy + byr) & 0xFF
                ty = vy >> 3
                py = vy & 7
                for tx in range(32):
                    bat_word = struct.unpack_from("<H", vram, (ty * 64 + tx) * 2)[0]
                    pal_idx = (bat_word >> 12) & 0x0F
                    tile_idx = bat_word & 0x07FF
                    if tile_idx not in tile_cache:
                        tile_cache[tile_idx] = png_util.decode_bg_tile_8x8(vram, tile_idx * 32)
                    trows = tile_cache[tile_idx][py]
                    base_c = pal_idx * 16
                    for px in range(8):
                        c = trows[px]
                        img[sy][tx * 8 + px] = (base_c + c) if c != 0 else 0

            clean_path = OUT_GFX_DIR / f"pack_{pack_name}.png"
            png_util.write_png_indexed(str(clean_path), w, h, img, pal_vce)

            # Also render guided preview with candidate subtitle bands:
            # Red box: y=8..24 (SATB_Y=72), Green box: y=150..166 (SATB_Y=214)
            guided = [bytearray(row) for row in img]
            for y0, y1, col in [(8, 24, 250), (150, 166, 251)]:
                for x in range(32, 224):
                    guided[y0][x] = col
                    guided[y1][x] = col
                for y in range(y0, y1 + 1):
                    guided[y][32] = col
                    guided[y][223] = col
            guide_path = OUT_GFX_DIR / f"pack_{pack_name}_guides.png"
            png_util.write_png_indexed(str(guide_path), w, h, guided, pal_vce)
            print(f"Rendered {clean_path.name} and {guide_path.name} (mod {mod_sec}, pack {pack_sec})")


if __name__ == "__main__":
    extract_tien1_wavs()
    render_pack_previews()
