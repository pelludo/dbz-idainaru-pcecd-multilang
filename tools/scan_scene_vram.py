#!/usr/bin/env python3
"""
scan_scene_vram.py - Automated Per-Shot VRAM & Memory Utilization Scanner for DBZ PCE-CD Cutscenes.

Automates memory and VRAM auditing across all shots/plans of any cutscene sequence,
guaranteeing collision-free subtitle sprite placement against BAT, SATB, BG tiles,
and animated scene sprites without empirical trial-and-error.

Key safeguards in this version:
  1. Full BAT decompression (full w_d * h_d, including 64x64 vertical/diagonal scrolling planes).
  2. Background tile persistence across shots that omit cmd 3 (no false-free BG VRAM).
  3. Configurable temporal safety margin (--margin, default 0.8s) around shot transitions.
  4. Exact HuC6270 hardware sprite stride (+2 horizontal, +4 vertical with CGX alignment masking)
     and table-boundary-aware metasprite frame scanning (no arbitrary 60-frame cap).
  5. Dedicated CD-DA (sync_mode=1) global VRAM intersection vs ADPCM (sync_mode=0) per-cue VRAM.
  6. Strict SATB protection ($0000..$0FFF and $7F00..$7FFF) and upper VRAM preference (>= $5000).

Usage:
  python3 tools/scan_scene_vram.py                              # Audit all known cutscene sequences
  python3 tools/scan_scene_vram.py --check <json_path>          # Check subtitle JSON for collisions
  python3 tools/scan_scene_vram.py --auto-assign <json_path>    # Auto-assign safe VRAM to JSON
  python3 tools/scan_scene_vram.py --auto-assign <json> --margin 1.0 --verbose
"""

import argparse
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))
from config import ORIG_TRACK2, load_scenes
import cd_mode1

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

KNOWN_SCENES = load_scenes()
KNOWN_SCENES_BY_SEC = {s["abs_sec"]: s["n_sec"] for s in KNOWN_SCENES}

# Resident Sector 227 Command Argument Length Table ($448A)
# cmd: total_bytes = 1 (opcode) + CMD_ARG_LENS[cmd]
CMD_ARG_LENS = [
    6, 7, 7, 5, 1, 0, 0, 0, 0, 0, 0, 4, 1, 7, 7, 2, 2, 7, 6, 1, 2, 0, 2, 3, 0, 1, 3, 3
]

# Setup commands suspected or known to perform VRAM/graphics operations outside cmd 3
WATCHED_VRAM_CMDS = {0, 1, 2, 13, 14, 17}

STANDARD_VRAM = 0x7A80
SUB_WORDS = 832  # 12 text sprites + 1 blank mask sprite = 13 * 64 words
UPPER_VRAM_PREF = 0x5000
PCE_NTSC_FPS = 59.826  # PC Engine 263-line NTSC VSync cadence (matches $2ACA fractional clock)


def resolve_scene_n_sec(abs_sec: int) -> int:
    """Systematically resolves the exact sector length of a cutscene module without silent 80-sector fallback."""
    if abs_sec in KNOWN_SCENES_BY_SEC:
        return KNOWN_SCENES_BY_SEC[abs_sec]
    theater_cat_path = os.path.join(os.path.dirname(__file__), "..", "translation", "theater_catalog.json")
    if os.path.exists(theater_cat_path):
        try:
            with open(theater_cat_path, "r", encoding="utf-8") as f:
                tcat = json.load(f)
            for seq in tcat.get("sequences", []):
                if seq.get("abs_sec") == abs_sec:
                    if "n_sec" not in seq or seq["n_sec"] is None:
                        raise ValueError(
                            f"Sequence for sector {abs_sec} found in theater catalog but missing 'n_sec'!"
                        )
                    return seq["n_sec"]
        except (json.JSONDecodeError, OSError, KeyError) as e:
            print(f"Warning: Failed to load theater catalog ({e}), falling back to Sector 237 TOC.", file=sys.stderr)
    try:
        with open(ORIG_TRACK2, "rb") as f:
            sec237 = cd_mode1.read_user_sector(f, 237)
        num_ptrs = (0x5E7 - 0x581) // 2
        for idx in range(num_ptrs):
            pos = 0x581 + idx * 2
            ptr = sec237[pos] | (sec237[pos + 1] << 8)
            offset_in_sec = (ptr - 0x8000) - 0x1000
            if 0 <= offset_in_sec and offset_in_sec + 8 <= len(sec237):
                entry = sec237[offset_in_sec : offset_in_sec + 8]
                rel_sec = (entry[4] << 16) | (entry[5] << 8) | entry[6]
                if 225 + rel_sec == abs_sec:
                    return entry[0]
    except (OSError, IndexError) as e:
        print(f"Warning: Failed to read sector 237 TOC ({e}).", file=sys.stderr)
    raise ValueError(f"Could not resolve sector count (n_sec) for scene at sector {abs_sec}!")


def decompress_bat_tiles(bk_data: bytes, ptr: int) -> tuple[int, int, set[int]]:
    """
    Decompresses the FULL RLE BAT (w_d * h_d, including 64x64 scrolling maps)
    using BEC $4A50 2-bit RLE format and returns (w_d, h_d, set_of_tile_indices).
    Raises ValueError on invalid pointer, truncated stream, or unknown RLE mode.
    """
    if ptr < 0 or ptr + 2 > len(bk_data):
        raise ValueError(f"Invalid BAT pointer 0x{ptr:04X} (bank len={len(bk_data)})")
    w_d, h_d = bk_data[ptr], bk_data[ptr + 1]
    if w_d == 0 or h_d == 0:
        raise ValueError(f"Invalid BAT dimensions {w_d}x{h_d} at 0x{ptr:04X}")
    p_i = ptr + 2
    target_len = w_d * h_d
    decomp = []
    while len(decomp) < target_len:
        if p_i >= len(bk_data):
            raise ValueError(f"Truncated BAT RLE at 0x{ptr:04X}: got {len(decomp)}/{target_len} words")
        b = bk_data[p_i]
        p_i += 1
        if b == 0xFF:
            break
        mode = b & 0xC0
        cnt = b & 0x3F
        if mode == 0x00:
            for _ in range(cnt):
                if p_i + 2 > len(bk_data):
                    raise ValueError(f"Truncated BAT literal run at 0x{ptr:04X} (offset 0x{p_i:04X})")
                val = bk_data[p_i] | (bk_data[p_i + 1] << 8)
                p_i += 2
                decomp.append(val)
        elif mode == 0x40:
            if p_i + 2 > len(bk_data):
                raise ValueError(f"Truncated BAT repeat run at 0x{ptr:04X} (offset 0x{p_i:04X})")
            val = bk_data[p_i] | (bk_data[p_i + 1] << 8)
            p_i += 2
            decomp.extend([val] * cnt)
        elif mode == 0x80:
            if p_i + 2 > len(bk_data):
                raise ValueError(f"Truncated BAT increment run at 0x{ptr:04X} (offset 0x{p_i:04X})")
            val = bk_data[p_i] | (bk_data[p_i + 1] << 8)
            p_i += 2
            for k in range(cnt):
                decomp.append((val + k) & 0xFFFF)
        else:
            raise ValueError(f"Unknown BAT RLE control byte 0x{b:02X} at 0x{ptr:04X} (offset 0x{p_i - 1:04X})")
    decomp = decomp[:target_len]
    tiles = {val & 0x07FF for val in decomp}
    return w_d, h_d, tiles


def expand_huc6270_sprite_patterns(pat: int, attr: int) -> list[int]:
    """
    Computes all 16x16 VRAM cell pattern indices used by a HuC6270 sprite,
    applying hardware CGX alignment masking (+2 horizontal, +4 vertical).
    """
    cw = 2 if (attr & 0x0100) else 1
    ch = {0: 1, 1: 2, 2: 4, 3: 4}[(attr >> 12) & 3]
    pat_base = pat & ~1
    if cw == 2:
        pat_base &= ~2
    if ch == 2:
        pat_base &= ~4
    elif ch == 4:
        pat_base &= ~12
    cells = []
    for yc in range(ch):
        for xc in range(cw):
            cells.append(pat_base + xc * 2 + yc * 4)
    return cells


def collect_bank1_table_boundaries(b1: bytes) -> set[int]:
    """
    Collects Bank 1 ($8000..$9FFF) pointer targets from actor headers ($8064..)
    so metasprite frame-table scans stop cleanly if adjacent tables lack a 0x0000 terminator.
    """
    boundaries = set()
    if len(b1) < 0x0066:
        return boundaries
    for idx in range(128):
        pos = 0x0064 + idx * 2
        if pos + 2 > len(b1):
            break
        ptr = struct.unpack_from("<H", b1, pos)[0]
        if 0x8000 <= ptr < 0xA000:
            boundaries.add(ptr)
            off_hdr = ptr - 0x8000
            if off_hdr + 6 <= len(b1):
                _cnt_loop, t_ptr, f_ptr = struct.unpack_from("<HHH", b1, off_hdr)
                if 0x8000 <= t_ptr < 0xA000:
                    boundaries.add(t_ptr)
                if 0x8000 <= f_ptr < 0xA000:
                    boundaries.add(f_ptr)
    return boundaries


def extract_shot_duration(b0: bytes, b1: bytes, ip: int, tbl_addr: int | None, s_i: int) -> tuple[float, str]:
    """
    Extracts exact shot duration from Bank 1 timeline script without silent 3.0s fallback.
    Returns (duration_sec, source_tier_label).
    """
    if not tbl_addr or len(b1) < 0x2000:
        return 0.0, "none"
    off_tbl = tbl_addr - 0x8000
    if off_tbl < 0 or off_tbl + s_i * 2 + 2 > len(b1):
        return 0.0, "none"

    p_sc = b1[off_tbl + s_i * 2] | (b1[off_tbl + s_i * 2 + 1] << 8)
    if not (0x8000 <= p_sc < 0xA000):
        return 0.0, "none"

    sc_bytes = b1[p_sc - 0x8000 :]

    # Tier 1: jump_bytes (tgt + 6)
    if 0x6000 <= ip < 0x8000:
        off_tail = ip - 0x6000 + 6
        if off_tail + 2 <= len(b0):
            tgt = b0[off_tail] | (b0[off_tail + 1] << 8)
            if 0x6000 <= tgt < 0x8000:
                jump_bytes = bytes([(tgt + 6) & 0xFF, (tgt + 6) >> 8])
                pos = sc_bytes[:0x400].find(jump_bytes)
                if pos != -1 and pos >= 4:
                    st = struct.unpack_from("<H", sc_bytes, pos - 4)[0]
                    if st > 0:
                        return st / PCE_NTSC_FPS, "tier1_jump"

    # Tier 2: Cha-La special jump handler $7339
    pos_cl = sc_bytes[:0x400].rfind(b"\x39\x73")
    if pos_cl != -1 and pos_cl >= 2:
        st = struct.unpack_from("<H", sc_bytes, pos_cl - 2)[0]
        if st > 0:
            return st / PCE_NTSC_FPS, "tier2_chala"

    # Tier 3: sequential delay phases 00 00 <d1> ... 00 00 00 00 <d2>
    end_ff = sc_bytes.find(b"\xff")
    chunk = sc_bytes[:end_ff] if end_ff != -1 else sc_bytes[:0x80]
    if chunk.startswith(b"\x00\x00") and b"\x00\x00\x00\x00" in chunk:
        p2 = chunk.find(b"\x00\x00\x00\x00")
        if p2 >= 4 and p2 + 6 <= len(chunk):
            d1 = struct.unpack_from("<H", chunk, 2)[0]
            d2 = struct.unpack_from("<H", chunk, p2 + 4)[0]
            if d1 > 0 and d2 > 0:
                return (d1 + d2) / PCE_NTSC_FPS, "tier3_multi_delay"

    # Tier 4: final packet ending in 00 00 <st> <handler> <arg...> FF
    p0 = chunk.rfind(b"\x00\x00")
    if p0 != -1 and p0 + 4 <= len(chunk):
        st = struct.unpack_from("<H", chunk, p0 + 2)[0]
        if 0 < st < 36000:
            return st / PCE_NTSC_FPS, "tier4_final_pkt"

    return 0.0, "none"


def select_best_vram_slot(free_slots: set[int] | list[int]) -> int | None:
    """Prefers STANDARD_VRAM ($7A80), then highest free slot >= $5000, else highest free slot."""
    if not free_slots:
        return None
    if STANDARD_VRAM in free_slots:
        return STANDARD_VRAM
    high_slots = [s for s in free_slots if s >= UPPER_VRAM_PREF]
    if high_slots:
        return max(high_slots)
    return max(free_slots)


def scan_cutscene_shots(
    track2_path: str,
    abs_sec: int,
    n_sec: int | None = None,
    cmd17_unit_words: int = 1,
) -> list[dict]:
    """
    Performs per-shot VRAM allocation analysis of a cutscene module:
      1. Reserves BAT/Low SATB ($0000..$0FFF) + High SATB ($7F00..$7FFF).
      2. Decompresses full BAT tiles (w_d * h_d) across all cmd 3, persisting previous
         shot's BG tiles if a shot does not reload a BAT.
      3. Decodes actor bytecode and metasprite frame tables from Bank 1 with real HuC6270 stride.
      4. Detects all contiguous 64-word aligned free blocks of >= 832 words (13 sprites).
    """
    if n_sec is None:
        n_sec = resolve_scene_n_sec(abs_sec)

    with open(track2_path, "rb") as f:
        data = b"".join(cd_mode1.read_user_sector(f, abs_sec + i) for i in range(n_sec))

    if len(data) < 0x2000:
        raise ValueError(f"Sector {abs_sec}: insufficient data ({len(data)} B)")

    b0 = data[:0x2000]
    b1 = data[0x2000:0x4000] if len(data) >= 0x4000 else b""
    vs_addr = b0[0x04] | (b0[0x08] << 8)

    tbl_start = None
    for cand in (0x45, 0x48, 0x4B, 0x4D, 0x50, 0x53, 0x55):
        if cand + 4 <= len(b0):
            p0 = struct.unpack_from("<H", b0, cand)[0]
            p1 = struct.unpack_from("<H", b0, cand + 2)[0]
            if 0x6000 <= p0 < 0x7E00 and 0x6000 <= p1 < 0x7E00 and (vs_addr - 0x6000 - cand) % 4 == 0:
                tbl_start = cand
                break

    if tbl_start is None:
        raise ValueError(f"Sector {abs_sec}: could not find shot pointer table!")

    n_shots = (vs_addr - 0x6000 - tbl_start) // 4
    first_shot = 0
    vs_off = vs_addr - 0x6000
    if vs_off + 5 < len(b0) and b0[vs_off + 4] == 0xA9:
        first_shot = b0[vs_off + 5]

    # Find timeline script table in b0
    tbl_addr = None
    for i in range(len(b0) - 5):
        if b0[i] == 0xB9 and b0[i + 3] == 0x85 and b0[i + 4] == 0x36:
            tbl_addr = b0[i + 1] | (b0[i + 2] << 8)
            break

    b1_boundaries = collect_bank1_table_boundaries(b1)

    shots = []
    cur_time = 0.0
    prev_vis_tiles: set[int] = set()

    for s_i in range(first_shot, n_shots):
        sp, ip = struct.unpack_from("<HH", b0, tbl_start + s_i * 4)
        vram_occ = [False] * 32768

        # 1. BAT & Low SATB ($0000..$0FFF) + High SATB ($7F00..$7FFF)
        for w in range(0x1000):
            vram_occ[w] = True
        for w in range(0x7F00, 0x8000):
            vram_occ[w] = True

        # Shot duration extraction from Bank 1 timeline (no silent 3.0s fallback)
        dur, dur_tier = extract_shot_duration(b0, b1, ip, tbl_addr, s_i)
        if dur <= 0.0:
            raise ValueError(
                f"Sector {abs_sec}: Unparsed timeline duration for shot {s_i} (sp=${sp:04X}, ip=${ip:04X})!"
            )

        start_sec = cur_time
        end_sec = cur_time + dur
        cur_time += dur

        # 2. Parse setup commands: accumulate all cmd 3, handle cmd 17, track watched VRAM cmds
        off = sp - 0x6000
        bat_args = []
        setup_cmds = []
        unhandled_vram_cmds = []
        cmd12_ranges = []
        limit_off = min(len(b0), ip - 0x6000)

        while 0 <= off < limit_off:
            cmd = b0[off]
            if cmd == 0xFF:
                break
            alen = CMD_ARG_LENS[cmd] if cmd < len(CMD_ARG_LENS) else 0
            if off + 1 + alen > len(b0):
                break
            setup_cmds.append(cmd)
            if cmd == 3 and alen >= 5:  # BAT upload
                b_ptr = b0[off + 3] | (b0[off + 4] << 8)
                b_bk = b0[off + 5]
                bat_args.append((b_ptr, b_bk))
            elif cmd == 17 and alen >= 4:  # Direct VRAM write
                vdest = b0[off + 1] | (b0[off + 2] << 8)
                w_t = b0[off + 3]
                h_t = b0[off + 4]
                n_words = max(64, w_t * max(1, h_t) * cmd17_unit_words)
                for wi in range(vdest, min(32768, vdest + n_words)):
                    vram_occ[wi] = True
            elif cmd in WATCHED_VRAM_CMDS:
                unhandled_vram_cmds.append(cmd)
                if cmd in (1, 2) and alen == 7:
                    vdest = b0[off + 1] | (b0[off + 2] << 8)
                    b5 = b0[off + 6]
                    cnt = b5 if b5 != 0 else (256 if cmd == 1 else 64)
                    words = cnt * (16 if cmd == 1 else 64)
                    r_end = min(32767, vdest + words - 1)
                    cmd12_ranges.append((cmd, vdest, r_end))
                    for wi in range(vdest, r_end + 1):
                        vram_occ[wi] = True
            off += 1 + alen

        # Decompress FULL BAT (w_d * h_d) across ALL cmd 3 present in shot.
        # If shot does not issue any cmd 3, inherit previous shot's active BG tiles!
        vis_tiles: set[int] = set()
        inherited_bg = False
        bat_dims = []
        parse_errors: list[str] = []

        if bat_args:
            for b_ptr, b_bk in bat_args:
                if b_bk * 0x2000 >= len(data):
                    raise RuntimeError(
                        f"Sector {abs_sec}: Cutscene data truncated! Bank {b_bk} requires at least "
                        f"{(b_bk + 1) * 0x2000} bytes ({(b_bk + 1) * 4} sectors), but only {len(data)} "
                        f"bytes ({len(data) // 2048} sectors) loaded!"
                    )
                bk_data = data[b_bk * 0x2000 :]
                ptr = b_ptr & 0x1FFF
                try:
                    w_d, h_d, tiles = decompress_bat_tiles(bk_data, ptr)
                    bat_dims.append(f"{w_d}x{h_d}")
                    vis_tiles.update(tiles)
                except ValueError as exc:
                    parse_errors.append(f"Shot #{s_i} BAT (bank={b_bk}, ptr=0x{ptr:04X}): {exc}")
            prev_vis_tiles = set(vis_tiles)
        elif prev_vis_tiles:
            vis_tiles = set(prev_vis_tiles)
            inherited_bg = True

        for t in vis_tiles:
            base = t * 16
            for w_i in range(base, min(32768, base + 16)):
                vram_occ[w_i] = True

        # 3. Actor metasprites with exact HuC6270 hardware stride & table-boundary stop
        actor_off = ip - 0x6000 + 8
        pats: set[int] = set()
        if 0 <= actor_off and actor_off + 2 <= len(b0):
            act_script_addr = b0[actor_off] | (b0[actor_off + 1] << 8)
            a_off = act_script_addr - 0x6000
            if len(b1) >= 0x2000 and 0 <= a_off < len(b0):
                while a_off + 9 <= len(b0) and b0[a_off] != 0xFF:
                    b1_val = b0[a_off + 1]
                    if 0x0064 + b1_val * 2 + 2 <= len(b1):
                        ptr = struct.unpack_from("<H", b1, 0x0064 + b1_val * 2)[0]
                        if 0x8000 <= ptr < 0xA000:
                            off_hdr = ptr - 0x8000
                            if off_hdr + 6 <= len(b1):
                                f_ptr = struct.unpack_from("<H", b1, off_hdr + 4)[0]
                                if 0x8000 <= f_ptr < 0xA000:
                                    f_off = f_ptr - 0x8000
                                    max_frames = min(256, (len(b1) - f_off) // 2)
                                    for f_idx in range(max_frames):
                                        cur_addr = 0x8000 + f_off + f_idx * 2
                                        if f_idx > 0 and cur_addr in b1_boundaries:
                                            break
                                        frm_ptr = struct.unpack_from("<H", b1, f_off + f_idx * 2)[0]
                                        if frm_ptr == 0 or not (0x8000 <= frm_ptr < 0xA000):
                                            break
                                        frm_off = frm_ptr - 0x8000
                                        if frm_off >= len(b1):
                                            break
                                        b_hdr = b1[frm_off]
                                        cnt = b_hdr & 0x1F
                                        hdr_sz = 3 if (b_hdr & 0x80) else 1
                                        for s in range(cnt):
                                            entry_off = frm_off + hdr_sz + s * 8
                                            if entry_off + 8 > len(b1):
                                                break
                                            _y, _x, pat, attr = struct.unpack_from("<hhHH", b1, entry_off)
                                            for cell_pat in expand_huc6270_sprite_patterns(pat, attr):
                                                pats.add(cell_pat)
                    a_off += 9

        for p in pats:
            base = p << 5
            for w in range(base, min(32768, base + 64)):
                vram_occ[w] = True

        # 4. Scan for free contiguous 832-word slots (64-word aligned)
        # Bounded to 0x7F00 - SUB_WORDS + 1 to strictly protect High SATB ($7F00..$7FFF)
        free_slots = []
        for cand in range(0x1000, 0x7F00 - SUB_WORDS + 1, 64):
            pat_lo = (cand >> 5) & 0xFF
            if pat_lo + 26 > 0xFF:
                continue
            if not any(vram_occ[cand : cand + SUB_WORDS]):
                free_slots.append(cand)

        is_std_free = STANDARD_VRAM in free_slots
        rec = select_best_vram_slot(free_slots)

        occ_ranges_hex, free_ranges_hex = summarize_vram_ranges(vram_occ)

        shots.append({
            "shot_idx": s_i,
            "shot_num": s_i,
            "sp": f"${sp:04X}",
            "ip": f"${ip:04X}",
            "start_sec": start_sec,
            "end_sec": end_sec,
            "dur_sec": dur,
            "dur_tier": dur_tier,
            "bat_dims": bat_dims,
            "inherited_bg": inherited_bg,
            "visible_bg_tiles": len(vis_tiles),
            "sprite_patterns": len(pats),
            "setup_cmds": setup_cmds,
            "unhandled_vram_cmds": sorted(set(unhandled_vram_cmds)),
            "cmd12_ranges": cmd12_ranges,
            "parse_errors": parse_errors,
            "free_slots_count": len(free_slots),
            "std_7a80_free": is_std_free,
            "recommended": f"${rec:04X}" if rec is not None else "NONE",
            "recommended_int": rec,
            "free_slots": free_slots,
            "free_slots_hex": [f"${s:04X}" for s in free_slots[:6]],
            "occupied_ranges_hex": occ_ranges_hex,
            "free_ranges_hex": free_ranges_hex,
        })

    return shots


def summarize_vram_ranges(
    vram_occ: list[bool], start: int = 0x1000, end: int = 0x7F00
) -> tuple[list[str], list[str]]:
    """Returns (occupied_ranges_hex, free_ranges_hex) as contiguous inclusive '$XXXX..$YYYY' strings."""
    occ_ranges: list[str] = []
    free_ranges: list[str] = []
    if start >= end:
        return occ_ranges, free_ranges
    run_state = bool(vram_occ[start])
    run_start = start
    for w in range(start + 1, end):
        cur = bool(vram_occ[w])
        if cur != run_state:
            rng = f"${run_start:04X}..${w - 1:04X}"
            (occ_ranges if run_state else free_ranges).append(rng)
            run_state = cur
            run_start = w
    rng = f"${run_start:04X}..${end - 1:04X}"
    (occ_ranges if run_state else free_ranges).append(rng)
    return occ_ranges, free_ranges


def is_cdda_spec(data: dict) -> bool:
    """Returns True if the subtitle JSON targets CD-DA sync_mode=1 (single global VRAM address)."""
    if "sync_mode" in data:
        return int(data["sync_mode"]) == 1
    return ("track" in data) and ("adpcm_sec" not in data)


def find_overlapping_shots(shots: list[dict], st: float, et: float, margin: float) -> list[dict]:
    """Finds all shots overlapping [st - margin, et + margin]. Returns [] if none cover the cue."""
    st_m = max(0.0, st - margin)
    et_m = et + margin
    return [sh for sh in shots if not (sh["end_sec"] <= st_m or sh["start_sec"] >= et_m)]


def load_mesen_profile_shots(profile_path: str) -> list[dict]:
    """Loads runtime ground-truth shot boundaries and VRAM occupancy from a Mesen dynamic profile."""
    with open(profile_path, "r", encoding="utf-8") as f:
        prof = json.load(f)
    fps = PCE_NTSC_FPS
    raw_shots = sorted(prof.get("shots", []), key=lambda s: s["first_frame"])
    if not raw_shots:
        return []
    base_frame = raw_shots[0]["first_frame"]
    prof_end_frame = prof.get("end_frame")
    shots = []
    for s in raw_shots:
        f0 = s["first_frame"] - base_frame
        st = f0 / fps
        occ = [False] * 32768
        for w in range(0x1000):
            occ[w] = True
        for w in range(0x7F00, 0x8000):
            occ[w] = True
        for r in s.get("sprite_ranges", []):
            for w in range(r["start_word"], min(32768, r["end_word"] + 1)):
                occ[w] = True
        for r in s.get("bat_ranges", []):
            for w in range(r["start_word"], min(32768, r["end_word"] + 1)):
                occ[w] = True

        free_slots = []
        for cand in range(0x1000, 0x7F00 - SUB_WORDS + 1, 64):
            pat_lo = (cand >> 5) & 0xFF
            if pat_lo + 26 > 0xFF:
                continue
            if not any(occ[cand : cand + SUB_WORDS]):
                free_slots.append(cand)

        rec = select_best_vram_slot(free_slots)
        occ_ranges_hex, free_ranges_hex = summarize_vram_ranges(occ)
        shots.append({
            "shot_idx": s["shot_idx"],
            "shot_num": s["shot_idx"],
            "start_sec": st,
            "end_sec": 0.0,
            "dur_sec": 0.0,
            "dur_tier": "mesen_profile",
            "bat_dims": ["mesen_dynamic"],
            "inherited_bg": False,
            "visible_bg_tiles": len(s.get("bat_ranges", [])),
            "sprite_patterns": len(s.get("sprite_ranges", [])),
            "setup_cmds": [],
            "unhandled_vram_cmds": [],
            "parse_errors": [],
            "free_slots_count": len(free_slots),
            "std_7a80_free": STANDARD_VRAM in free_slots,
            "recommended": f"${rec:04X}" if rec is not None else "NONE",
            "recommended_int": rec,
            "free_slots": free_slots,
            "free_slots_hex": [f"${w:04X}" for w in free_slots[:6]],
            "occupied_ranges_hex": occ_ranges_hex,
            "free_ranges_hex": free_ranges_hex,
            "_last_frame": s.get("last_frame"),
        })

    for i in range(len(shots) - 1):
        shots[i]["end_sec"] = shots[i + 1]["start_sec"]
        shots[i]["dur_sec"] = shots[i]["end_sec"] - shots[i]["start_sec"]
    if shots:
        last_f = shots[-1].pop("_last_frame", None)
        if last_f is not None:
            end_sec = (last_f - base_frame) / fps
        elif prof_end_frame is not None:
            end_sec = (prof_end_frame - base_frame) / fps
        else:
            end_sec = shots[-1]["start_sec"]
        shots[-1]["end_sec"] = max(shots[-1]["start_sec"], end_sec)
        shots[-1]["dur_sec"] = shots[-1]["end_sec"] - shots[-1]["start_sec"]
        for sh in shots[:-1]:
            sh.pop("_last_frame", None)

    return shots


def auto_audit_and_assign(
    json_path: str,
    auto_fix: bool = False,
    margin: float = 0.8,
    cmd17_unit_words: int = 1,
    verbose: bool = False,
    mesen_profile: str | None = None,
):
    """Audits a subtitle JSON file against shot memory and optionally auto-assigns collision-free VRAM."""
    from config import _detect_localized_subtitle_path, load_scene_subtitles
    if auto_fix and _detect_localized_subtitle_path(json_path)[1] is not None:
        raise ValueError(
            f"Refusing --auto-assign on localized subtitle file '{json_path}'. "
            "Edit canonical translation/subtitles/en/<scene>.json instead."
        )
    data = load_scene_subtitles(json_path)

    abs_sec = data.get("abs_sec")
    if not abs_sec:
        for sc in KNOWN_SCENES:
            if sc["json_path"] == json_path or os.path.basename(sc["json_path"]) == os.path.basename(json_path):
                abs_sec = sc["abs_sec"]
                break
    assert abs_sec, f"Missing abs_sec in {json_path}"
    n_sec = data.get("n_sec") or resolve_scene_n_sec(abs_sec)

    scene_name = data.get("scene", "")
    profile_to_use = mesen_profile
    if not profile_to_use and scene_name:
        candidate_prof = os.path.join(PROJECT_ROOT, "extracted", f"vram_profile_{scene_name}.json")
        if os.path.exists(candidate_prof):
            profile_to_use = candidate_prof

    if profile_to_use and os.path.exists(profile_to_use):
        shots = load_mesen_profile_shots(profile_to_use)
        prof_info = f" [using dynamic Mesen profile: {os.path.basename(profile_to_use)}]"
    else:
        shots = scan_cutscene_shots(ORIG_TRACK2, abs_sec, n_sec=n_sec, cmd17_unit_words=cmd17_unit_words)
        prof_info = ""

    cdda_mode = is_cdda_spec(data)
    mode_lbl = "CD-DA (per-cue VRAM)" if cdda_mode else "ADPCM (per-cue VRAM)"

    print("\n" + "=" * 80)
    print(f"AUDITING: {data.get('title', json_path)} (abs_sec={abs_sec}, {len(shots)} shots, {mode_lbl}, margin=+/-{margin:.2f}s){prof_info}")
    print("=" * 80)

    cues = data["cues"]
    modified = False
    has_errors = False
    parse_errors_all = [err for sh in shots for err in sh.get("parse_errors", [])]
    scene_default = data.get("vram_sub_spr", STANDARD_VRAM)
    max_end = shots[-1]["end_sec"] if shots else 0.0

    if cdda_mode:
        # CD-DA now uses per-cue VRAM (7-byte cues like ADPCM) — no single global slot required!
        print("  CD-DA per-cue VRAM mode (7-byte cues, same as ADPCM)")

    for idx, c in enumerate(cues):
        st = c["start_sec"]
        et = c["end_sec"]
        text = c["line1"]
        assigned = c.get("vram_sub_spr", scene_default)

        used_margin = margin
        overlapping = find_overlapping_shots(shots, st, et, margin)
        if not overlapping or et > max_end:
            print(f"  Cue {idx} [{st:4.1f}s..{et:4.1f}s] (margin=+/-{used_margin:.1f}s) \"{text}\":")
            print(f"    Assigned VRAM: ${assigned:04X} -> UNCOVERED! (timeline ends at {max_end:.2f}s)")
            has_errors = True
            continue
        common_free = set(overlapping[0]["free_slots"])
        for sh in overlapping[1:]:
            common_free &= set(sh["free_slots"])

        # If safety margin causes an empty intersection, warn and retry with exact bounds
        if not common_free and margin > 0.0:
            exact_ov = find_overlapping_shots(shots, st, et, 0.0)
            if exact_ov:
                exact_free = set(exact_ov[0]["free_slots"])
                for sh in exact_ov[1:]:
                    exact_free &= set(sh["free_slots"])
                if exact_free:
                    print(f"  [WARN] Cue {idx}: no slot with margin=+/-{margin:.2f}s; falling back to exact timeline bounds.")
                    overlapping = exact_ov
                    common_free = exact_free
                    used_margin = 0.0

        has_high_slots = any(s >= UPPER_VRAM_PREF for s in common_free)
        is_safe = (assigned in common_free) and (not has_high_slots or assigned >= UPPER_VRAM_PREF)
        status = "OK" if is_safe else "COLLISION!"
        if not is_safe:
            has_errors = True
        shot_desc = ", ".join(
            f"#{sh['shot_idx']} [{sh['start_sec']:4.1f}s..{sh['end_sec']:4.1f}s]"
            + ("(BG-inh)" if sh["inherited_bg"] else "")
            for sh in overlapping
        )
        print(f"  Cue {idx} [{st:4.1f}s..{et:4.1f}s] (margin=+/-{used_margin:.1f}s) \"{text}\":")
        print(f"    Active Shots: {shot_desc}")
        print(f"    Assigned VRAM: ${assigned:04X} -> {status}")

        assigned_end = assigned + SUB_WORDS - 1
        for sh in overlapping:
            for cmd_id, r0, r1 in sh.get("cmd12_ranges", []):
                if not (assigned_end < r0 or assigned > r1):
                    print(
                        f"    [WARN] Cue {idx}: Assigned VRAM ${assigned:04X} overlaps "
                        f"cmd{cmd_id}(${r0:04X}..${r1:04X}) on Shot #{sh['shot_idx']}!"
                    )

        if verbose:
            for sh in overlapping:
                if sh["unhandled_vram_cmds"]:
                    print(
                        f"    [INFO] Shot #{sh['shot_idx']} has watched/unparsed setup cmds: "
                        f"{sh['unhandled_vram_cmds']} (verify against $43D5 table if glitches persist)"
                    )

        if not is_safe:
            best = select_best_vram_slot(common_free)
            if best is not None:
                print(f"    -> Auto-recommending collision-free VRAM: ${best:04X} (pat=${best>>5:04X})")
                if auto_fix and not parse_errors_all:
                    c["vram_sub_spr"] = best
                    modified = True
            else:
                print("    -> WARNING: No collision-free slot available across overlapping shots!")

    # Keep root vram_sub_spr aligned with first cue when auto-fixing
    if auto_fix and not parse_errors_all and cues and "vram_sub_spr" in cues[0] and data.get("vram_sub_spr") != cues[0]["vram_sub_spr"]:
        data["vram_sub_spr"] = cues[0]["vram_sub_spr"]
        modified = True

    if parse_errors_all:
        print("\n[FAIL-CLOSED] Parse errors detected; audit failed and auto-assign blocked:")
        for pe in parse_errors_all:
            print(f"  - {pe}")
        has_errors = True

    if auto_fix and modified and not parse_errors_all:
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        print(f"\n[AUTO-FIX] Saved collision-free VRAM allocations to {json_path}!")

    return not has_errors


# Backward compatibility alias
auto_assign_subtitles_vram = auto_audit_and_assign


def filter_jp_scenes(scenes: list[dict]) -> list[dict]:
    """Returns only original Japanese cutscene entries (excludes custom payload_only injected scenes)."""
    return [sc for sc in scenes if not sc.get("payload_only")]


def main():
    parser = argparse.ArgumentParser(description="DBZ PCE-CD Automated Cutscene VRAM Scanner")
    parser.add_argument("--check", type=str, help="Audit a subtitle JSON file against cutscene VRAM")
    parser.add_argument("--auto-assign", type=str, help="Auto-assign collision-free VRAM to subtitle JSON")
    parser.add_argument(
        "--margin",
        type=float,
        default=0.8,
        help="Temporal safety margin in seconds around each cue when matching overlapping shots (default: 0.8)",
    )
    parser.add_argument(
        "--cmd17-unit-words",
        type=int,
        default=1,
        help="Word multiplier for cmd 17 w_t*h_t sizing (use 16 if $43D5 disassembly confirms tile units; default: 1)",
    )
    parser.add_argument("--verbose", action="store_true", help="Print detailed BAT dims, duration tiers, and setup cmds")
    parser.add_argument("--export-json", type=str, help="Export full per-shot audit summary to a JSON file")
    parser.add_argument(
        "--export-dir",
        type=str,
        help="Export per-scene JP VRAM JSONs, index.json, and jp_vram_scan.log to a directory",
    )
    parser.add_argument("--mesen-profile", type=str, help="Path to dynamic Mesen VRAM profile JSON")
    args = parser.parse_args()

    if args.check:
        ok = auto_audit_and_assign(
            args.check,
            auto_fix=False,
            margin=args.margin,
            cmd17_unit_words=args.cmd17_unit_words,
            verbose=args.verbose,
            mesen_profile=args.mesen_profile,
        )
        sys.exit(0 if ok else 1)
    if args.auto_assign:
        ok = auto_audit_and_assign(
            args.auto_assign,
            auto_fix=True,
            margin=args.margin,
            cmd17_unit_words=args.cmd17_unit_words,
            verbose=args.verbose,
            mesen_profile=args.mesen_profile,
        )
        sys.exit(0 if ok else 1)

    log_lines: list[str] = []

    def emit(line: str = "") -> None:
        print(line)
        if args.export_dir:
            log_lines.append(line)

    emit("=" * 80)
    emit("DBZ PCE-CD CUTSCENE MEMORY & VRAM UTILIZATION AUDIT (PER-SHOT)")
    emit("=" * 80)

    jp_scenes = filter_jp_scenes(KNOWN_SCENES)
    export_data = {}
    index_entries = []
    scenes_with_7a80_blocked = []
    scenes_with_rec_none = []
    standard_count = 0
    overlay_count = 0
    total_duration_sec = 0.0

    if args.export_dir:
        os.makedirs(args.export_dir, exist_ok=True)

    for sc in jp_scenes:
        name = sc["name"]
        sec = sc["abs_sec"]
        n_sec = sc["n_sec"]
        overlay_mode = bool(sc.get("overlay_mode", False))
        sync_mode = sc.get("sync_mode", 0)
        dur_sec = float(sc.get("duration_sec", 0.0))
        scene_id = os.path.splitext(os.path.basename(sc.get("json_path", f"sec_{sec}.json")))[0]

        if overlay_mode:
            overlay_count += 1
        else:
            standard_count += 1
        total_duration_sec += dur_sec

        shots = scan_cutscene_shots(ORIG_TRACK2, sec, n_sec, cmd17_unit_words=args.cmd17_unit_words)
        emit(f"\n[{name}] (id={scene_id}, abs_sec={sec}, {len(shots)} shots):")
        clean_shots = []
        blocked_7a80_shots = []
        rec_none_shots = []
        unhandled_cmds_all = set()

        for s in shots:
            idx = s["shot_idx"]
            num = s["shot_num"]
            pats = s["sprite_patterns"]
            bg_t = s["visible_bg_tiles"]
            n_free = s["free_slots_count"]
            std = "YES" if s["std_7a80_free"] else "NO"
            rec = s["recommended"]
            sample = s["free_slots_hex"]
            if not s["std_7a80_free"]:
                blocked_7a80_shots.append(idx)
            if rec == "NONE":
                rec_none_shots.append(idx)
            unhandled_cmds_all.update(s.get("unhandled_vram_cmds", []))

            extra = ""
            if args.verbose:
                bg_tag = "BG-inherited" if s["inherited_bg"] else f"BAT={','.join(s['bat_dims']) or 'none'}"
                extra = (
                    f" | {s['start_sec']:4.1f}..{s['end_sec']:4.1f}s ({s['dur_tier']}) | "
                    f"{bg_tag} | watch_cmds={s['unhandled_vram_cmds']}"
                )
            emit(
                f"  Shot {idx:2d} (#{num:2d}): BG tiles={bg_t:3d}, Sprites={pats:3d} | "
                f"$7A80 Free={std:3s} | Free slots={n_free:3d} -> Rec={rec} {sample}{extra}"
            )
            clean_shots.append({k: v for k, v in s.items() if k != "free_slots"})

        if blocked_7a80_shots:
            scenes_with_7a80_blocked.append(scene_id)
        if rec_none_shots:
            scenes_with_rec_none.append(scene_id)

        if args.export_json:
            export_data[name] = clean_shots

        if args.export_dir:
            scene_payload = {
                "scene_id": scene_id,
                "name": name,
                "abs_sec": sec,
                "n_sec": n_sec,
                "overlay_mode": overlay_mode,
                "sync_mode": sync_mode,
                "duration_sec": dur_sec,
                "shot_count": len(clean_shots),
                "shots": clean_shots,
            }
            scene_out = os.path.join(args.export_dir, f"{scene_id}.json")
            with open(scene_out, "w", encoding="utf-8") as f:
                json.dump(scene_payload, f, indent=2, ensure_ascii=False)
                f.write("\n")
            index_entries.append({
                "scene_id": scene_id,
                "name": name,
                "abs_sec": sec,
                "n_sec": n_sec,
                "overlay_mode": overlay_mode,
                "sync_mode": sync_mode,
                "duration_sec": dur_sec,
                "shot_count": len(clean_shots),
                "shots_7a80_blocked": blocked_7a80_shots,
                "shots_rec_none": rec_none_shots,
                "unhandled_vram_cmds": sorted(unhandled_cmds_all),
            })

    if args.export_json:
        with open(args.export_json, "w", encoding="utf-8") as f:
            json.dump(export_data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        emit(f"\nExported shot audit summary to {args.export_json}")

    if args.export_dir:
        index_payload = {
            "source": "orig_jp_track02_static_scan",
            "total_jp_scenes": len(jp_scenes),
            "standard_scenes": standard_count,
            "overlay_scenes": overlay_count,
            "total_duration_sec": round(total_duration_sec, 1),
            "scenes_with_7a80_blocked": scenes_with_7a80_blocked,
            "scenes_with_rec_none": scenes_with_rec_none,
            "scenes": index_entries,
        }
        index_out = os.path.join(args.export_dir, "index.json")
        with open(index_out, "w", encoding="utf-8") as f:
            json.dump(index_payload, f, indent=2, ensure_ascii=False)
            f.write("\n")
        log_out = os.path.join(args.export_dir, "jp_vram_scan.log")
        with open(log_out, "w", encoding="utf-8") as f:
            f.write("\n".join(log_lines) + "\n")
        print(
            f"\nExported JP VRAM reference ({len(jp_scenes)} scenes: "
            f"{standard_count} standard, {overlay_count} overlay) to {args.export_dir}/"
        )


if __name__ == "__main__":
    main()
