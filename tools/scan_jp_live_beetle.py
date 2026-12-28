#!/usr/bin/env python3
"""
scan_jp_live_beetle.py - Live HuC6270 VRAM & Sprite-Limit Scanner for DBZ PCE-CD
using accurate Beetle PCE (mednafen_pce_libretro.so) with SUB_ACTIVE forced to 0.

Forces SUB_ACTIVE ($3549) = 0 and SUB_VISIBLE ($354E) = 0 every frame so the
subtitle engine never writes to VRAM or SATB, reproducing vanilla JP cutscene
VRAM occupancy, MWR/VDR/SATB registers, native >16-sprite/scanline overflows,
and $52 ADPCM refill windows.

Outputs strictly factual technical metadata (zero ROM/graphic/audio/text data)
into extracted/jp_vram_reference_live/ (gitignored).

Usage:
  python3 -B tools/scan_jp_live_beetle.py --seq 10 26 --workers 2
  python3 -B tools/scan_jp_live_beetle.py --all --workers 4
"""

import argparse
import ctypes
import hashlib
import json
import os
import re
import struct
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Sequence

sys.path.insert(0, os.path.dirname(__file__))
from scan_scene_vram import (
    PCE_NTSC_FPS,
    STANDARD_VRAM,
    SUB_WORDS,
    expand_huc6270_sprite_patterns,
    select_best_vram_slot,
    summarize_vram_ranges,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CORE = "/tmp/bpce/mednafen_pce_libretro.so"
DEFAULT_GAME = str(REPO_ROOT / "build" / "Dragon Ball Z (French).chd")
DEFAULT_SYSDIR = str(REPO_ROOT / "mesen")
DEFAULT_OUT = str(REPO_ROOT / "extracted" / "jp_vram_reference_live")
CATALOG_PATH = REPO_ROOT / "translation" / "theater_catalog.json"

# Excluded Theater Mode 1-based IDs: #48 End Credits (music only), #61..#64 custom eggs
EXCLUDED_IDS = {48}
MAX_CUTSCENE_ID = 60

# RAM offsets inside libretro PCE main RAM (8 KB work RAM mapped $2000..$3FFF)
RAM_TH_MODE = 0x0668       # $2668
RAM_TH_IDX = 0x0669        # $2669
RAM_TH_CHAIN = 0x066A      # $266A
RAM_SUB_ACTIVE = 0x1549    # $3549
RAM_SUB_VISIBLE = 0x154E   # $354E
RAM_R52 = 0x0052           # $2052 (resident VSync dispatcher gate)

# Libretro joypad buttons for Beetle PCE
BTN_START = 3   # RUN
BTN_DOWN = 5


def parse_vdc_from_savestate(blob: bytes) -> dict:
    """
    Parses the 'VDC' section of a Mednafen/Beetle PCE savestate blob.
    Returns dict with keys: CR, MWR, VDR, SATB (int), SAT (tuple[256]), VRAM (tuple[32768]).
    """
    if len(blob) < 32 or not blob.startswith(b"MDFNSVST"):
        raise ValueError("Invalid Mednafen savestate header")
    pos = 32
    vdc_start = vdc_end = None
    while pos + 36 <= len(blob):
        sec_name = blob[pos : pos + 32].split(b"\x00", 1)[0].decode("ascii", "replace")
        sec_len = struct.unpack_from("<I", blob, pos + 32)[0]
        data_start = pos + 36
        data_end = data_start + sec_len
        if data_end > len(blob):
            raise ValueError(f"Truncated savestate section '{sec_name}'")
        if sec_name == "VDC":
            vdc_start, vdc_end = data_start, data_end
            break
        pos = data_end
        if not sec_name or sec_len == 0:
            break

    if vdc_start is None:
        raise ValueError("Missing 'VDC' section in savestate")

    wanted = {"CR", "MWR", "VDR", "SATB", "SAT", "VRAM"}
    out: dict = {}
    p = vdc_start
    while p < vdc_end:
        nlen = blob[p]
        p += 1
        if nlen == 0:
            break
        if p + nlen + 4 > vdc_end:
            raise ValueError("Truncated VDC field header")
        fname = blob[p : p + nlen].decode("ascii", "replace")
        p += nlen
        dlen = struct.unpack_from("<I", blob, p)[0]
        p += 4
        if p + dlen > vdc_end:
            raise ValueError(f"Truncated VDC field '{fname}'")
        if fname in wanted:
            if fname in ("CR", "MWR", "VDR", "SATB") and dlen >= 2:
                out[fname] = struct.unpack_from("<H", blob, p)[0]
            elif fname == "SAT" and dlen == 512:
                out["SAT"] = struct.unpack_from("<256H", blob, p)
            elif fname == "VRAM" and dlen == 65536:
                out["VRAM"] = struct.unpack_from("<32768H", blob, p)
        p += dlen

    missing = wanted - set(out.keys())
    if missing:
        raise ValueError(f"Missing VDC fields in savestate: {sorted(missing)}")
    return out


def analyze_sat_scanline_overflow(
    sat_words: Sequence[int], screen_h: int = 240
) -> tuple[int, list[int]]:
    """
    Counts HuC6270 16px-wide sprite cells per visible scanline (0..screen_h-1).
    Returns (max_cells_per_scanline, overflow_scanlines) where overflow > 16 cells.
    """
    counts = [0] * screen_h
    for i in range(64):
        base = i * 4
        y_raw = sat_words[base] & 0x03FF
        x_raw = sat_words[base + 1] & 0x03FF
        attr = sat_words[base + 3]

        # Offscreen horizontally (HuC6270 active display X is 32..287)
        if x_raw == 0 or x_raw >= 32 + 256:
            continue

        y = y_raw - 64
        cg_y = (attr >> 12) & 0x03
        h = 16 if cg_y == 0 else (32 if cg_y == 1 else 64)
        cells = 2 if (attr & 0x0100) else 1
        x_end = x_raw + cells * 16
        if x_end <= 32:
            continue

        y0 = max(0, y)
        y1 = min(screen_h, y + h)
        for sy in range(y0, y1):
            counts[sy] += cells

    max_cells = max(counts) if counts else 0
    overflow = [sy for sy, c in enumerate(counts) if c > 16]
    return max_cells, overflow


def bat_dims_from_mwr(mwr: int) -> tuple[int, int]:
    """Returns (bat_w_tiles, bat_h_tiles) from HuC6270 MWR register."""
    w_bits = (mwr >> 4) & 0x03
    bat_w = 32 if w_bits == 0 else (64 if w_bits == 1 else 128)
    bat_h = 64 if (mwr & 0x40) else 32
    return bat_w, bat_h


def analyze_vdc_vram_occupancy(
    vram: Sequence[int],
    sat: Sequence[int],
    mwr: int,
    cr: int,
    satb: int = 0x7F00,
    screen_h: int = 240,
) -> tuple[list[bool], list[bool], list[bool]]:
    """
    Computes (bg_occ, spr_occ, total_occ) boolean arrays over 32,768 VRAM words.
    Marks BG tiles referenced in the BAT (when BG bit $80 is enabled) and visible
    sprite cells referenced in SAT (when SPR bit $40 is enabled).
    """
    bg_occ = [False] * 32768
    spr_occ = [False] * 32768
    total_occ = [False] * 32768

    # Protect Low SATB/BAT baseline ($0000..$0FFF) and High SATB ($7F00..$7FFF)
    for w in range(0x1000):
        total_occ[w] = True
    for w in range(0x7F00, 0x8000):
        total_occ[w] = True
    if 0 <= satb < 32768:
        for w in range(satb, min(32768, satb + 0x100)):
            total_occ[w] = True

    bat_w, bat_h = bat_dims_from_mwr(mwr)
    bat_words = min(32768, bat_w * bat_h)

    if cr & 0x80:
        for w in range(bat_words):
            bg_occ[w] = True
            total_occ[w] = True
        seen_tiles: set[int] = set()
        for e in vram[:bat_words]:
            t = e & 0x07FF
            if t in seen_tiles:
                continue
            seen_tiles.add(t)
            base = t << 4
            if base >= 32768:
                continue
            # Mark tile only if it contains non-zero pixel data (skip blank fill tile)
            if any(vram[base : min(32768, base + 16)]):
                for w in range(base, min(32768, base + 16)):
                    bg_occ[w] = True
                    total_occ[w] = True

    if cr & 0x40:
        seen_pats: set[int] = set()
        for i in range(64):
            b = i * 4
            y_raw = sat[b] & 0x03FF
            x_raw = sat[b + 1] & 0x03FF
            pat = sat[b + 2]
            attr = sat[b + 3]
            if x_raw == 0 or x_raw >= 32 + 256:
                continue
            y = y_raw - 64
            cg_y = (attr >> 12) & 0x03
            h = 16 if cg_y == 0 else (32 if cg_y == 1 else 64)
            if y + h <= 0 or y >= screen_h:
                continue
            for cell_pat in expand_huc6270_sprite_patterns(pat, attr):
                if cell_pat in seen_pats:
                    continue
                seen_pats.add(cell_pat)
                base = cell_pat << 5
                for w in range(base, min(32768, base + 64)):
                    spr_occ[w] = True
                    total_occ[w] = True

    return bg_occ, spr_occ, total_occ


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


# ---------------------------------------------------------------------------
# Libretro Beetle PCE wrapper (isolated per worker process)
# ---------------------------------------------------------------------------

class BeetleCore:
    def __init__(self, core_path: str, game_path: str, sysdir: str):
        self.lib = ctypes.CDLL(core_path)
        self.pressed: set[int] = set()
        self._keep = []  # prevent GC of ctypes callbacks

        class GameInfo(ctypes.Structure):
            _fields_ = [
                ("path", ctypes.c_char_p),
                ("data", ctypes.c_void_p),
                ("size", ctypes.c_size_t),
                ("meta", ctypes.c_char_p),
            ]

        class RetroVar(ctypes.Structure):
            _fields_ = [("key", ctypes.c_char_p), ("value", ctypes.c_char_p)]

        LOG_CB = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_char_p)

        class LogIf(ctypes.Structure):
            _fields_ = [("log", LOG_CB)]

        @LOG_CB
        def log_fn(level, fmt):
            pass

        sys_dir_b = sysdir.encode()
        save_dir_b = b"/tmp"
        opts = {b"pce_cdbios": b"System Card 3", b"pce_cdspeed": b"1"}

        ENV_CB = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_uint, ctypes.c_void_p)

        @ENV_CB
        def env_cb(cmd, data):
            c = cmd & ~0x10000
            if c == 9:
                ctypes.cast(data, ctypes.POINTER(ctypes.c_char_p))[0] = sys_dir_b
                return True
            if c == 31:
                ctypes.cast(data, ctypes.POINTER(ctypes.c_char_p))[0] = save_dir_b
                return True
            if c == 10:
                return True
            if c == 15:
                rv = ctypes.cast(data, ctypes.POINTER(RetroVar)).contents
                if rv.key in opts:
                    rv.value = opts[rv.key]
                    return True
                return False
            if c == 27:
                ctypes.cast(data, ctypes.POINTER(LogIf)).contents.log = log_fn
                return True
            return False

        VID_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t)
        AS_CB = ctypes.CFUNCTYPE(None, ctypes.c_int16, ctypes.c_int16)
        AB_CB = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.POINTER(ctypes.c_int16), ctypes.c_size_t)
        POLL_CB = ctypes.CFUNCTYPE(None)
        STATE_CB = ctypes.CFUNCTYPE(ctypes.c_int16, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)

        @VID_CB
        def vid_cb(d, w, h, p):
            pass

        @AS_CB
        def as_cb(l, r):
            pass

        @AB_CB
        def ab_cb(d, f):
            return f

        @POLL_CB
        def poll_cb():
            pass

        @STATE_CB
        def state_cb(port, dev, idx, bid):
            return 1 if (port == 0 and dev == 1 and bid in self.pressed) else 0

        self._keep.extend([log_fn, env_cb, vid_cb, as_cb, ab_cb, poll_cb, state_cb, sys_dir_b, save_dir_b, opts])
        self.lib.retro_set_environment(env_cb)
        self.lib.retro_set_video_refresh(vid_cb)
        self.lib.retro_set_audio_sample(as_cb)
        self.lib.retro_set_audio_sample_batch(ab_cb)
        self.lib.retro_set_input_poll(poll_cb)
        self.lib.retro_set_input_state(state_cb)
        self.lib.retro_init()

        gi = GameInfo(game_path.encode(), None, 0, None)
        if not self.lib.retro_load_game(ctypes.byref(gi)):
            raise RuntimeError(f"Failed to load {game_path} in {core_path}")
        self.lib.retro_set_controller_port_device(0, 1)

        self.lib.retro_get_memory_data.restype = ctypes.c_void_p
        self.lib.retro_get_memory_size.restype = ctypes.c_size_t
        self.ram = (ctypes.c_uint8 * self.lib.retro_get_memory_size(2)).from_address(
            self.lib.retro_get_memory_data(2)
        )
        self.lib.retro_serialize_size.restype = ctypes.c_size_t
        self.ser_size = self.lib.retro_serialize_size()
        self.ser_buf = ctypes.create_string_buffer(self.ser_size)

    def step(self, n: int = 1, btn: int | None = None, force_sub_off: bool = False) -> None:
        for _ in range(n):
            self.pressed.clear()
            if btn is not None:
                self.pressed.add(btn)
            if force_sub_off:
                self.ram[RAM_SUB_ACTIVE] = 0
                self.ram[RAM_SUB_VISIBLE] = 0
            self.lib.retro_run()

    def serialize(self) -> bytes:
        ok = self.lib.retro_serialize(self.ser_buf, self.ser_size)
        if not ok:
            raise RuntimeError("retro_serialize failed")
        return self.ser_buf.raw

    def unserialize(self, blob: bytes) -> None:
        buf = ctypes.create_string_buffer(blob, len(blob))
        ok = self.lib.retro_unserialize(buf, len(blob))
        if not ok:
            raise RuntimeError("retro_unserialize failed")

    def close(self) -> None:
        try:
            self.lib.retro_unload_game()
            self.lib.retro_deinit()
        except Exception:
            pass


def boot_to_theater_state(core_path: str, game_path: str, sysdir: str) -> bytes:
    core = BeetleCore(core_path, game_path, sysdir)
    try:
        entered = False
        for f in range(5000):
            core.pressed.clear()
            tm = core.ram[RAM_TH_MODE]
            if any(t <= f < t + 10 for t in (120, 300, 600, 900)):
                core.pressed.add(BTN_START)
            elif f > 1200 and tm == 0 and (f % 60 < 5):
                core.pressed.add(2)  # SELECT
            core.lib.retro_run()
            if core.ram[RAM_TH_MODE] == 1:
                entered = True
                break
        if not entered:
            raise RuntimeError("Failed to enter Theater Mode during boot")
        core.step(30)
        return core.serialize()
    finally:
        core.close()


def _finalize_shot(shot: dict, end_frame: int) -> dict:
    bg_occ = shot.pop("_bg_occ")
    spr_occ = shot.pop("_spr_occ")
    tot_occ = shot.pop("_tot_occ")
    overflow_lines = shot.pop("_overflow_lines")

    free_slots = []
    for cand in range(0x1000, 0x7F00 - SUB_WORDS + 1, 64):
        pat_lo = (cand >> 5) & 0xFF
        if pat_lo + 26 > 0xFF:
            continue
        if not any(tot_occ[cand : cand + SUB_WORDS]):
            free_slots.append(cand)
    rec = select_best_vram_slot(free_slots)
    bg_r, _ = summarize_vram_ranges(bg_occ)
    spr_r, _ = summarize_vram_ranges(spr_occ)
    _, free_r = summarize_vram_ranges(tot_occ)

    shot["end_sec"] = round(end_frame / PCE_NTSC_FPS, 2)
    shot["dur_sec"] = round(max(0.0, shot["end_sec"] - shot["start_sec"]), 2)
    shot["bg_ranges_hex"] = bg_r
    shot["spr_ranges_hex"] = spr_r
    shot["free_ranges_hex"] = free_r
    shot["free_slots_count"] = len(free_slots)
    shot["std_7a80_free"] = STANDARD_VRAM in free_slots
    shot["recommended"] = f"${rec:04X}" if rec is not None else "NONE"
    shot["overflow_scanline_count"] = len(overflow_lines)
    shot["overflow_scanlines_sample"] = sorted(overflow_lines)[:12]
    return shot


def scan_sequence(
    core: BeetleCore,
    th_state: bytes,
    seq: dict,
    th_idx: int,
    sample_every: int = 12,
    max_frames: int = 18000,
) -> dict:
    t0 = time.monotonic()
    core.unserialize(th_state)
    core.step(2)

    # Navigate directly to th_idx
    for _ in range(70):
        if core.ram[RAM_TH_IDX] == th_idx:
            break
        core.step(2, BTN_DOWN)
        core.step(4)
    if core.ram[RAM_TH_IDX] != th_idx:
        raise RuntimeError(f"Seq #{seq['id']}: could not select TH_IDX={th_idx} (got {core.ram[RAM_TH_IDX]})")

    # Launch with RUN (button 3)
    core.step(4, BTN_START, force_sub_off=True)
    core.pressed.clear()

    shots: list[dict] = []
    cur_shot: dict | None = None
    cur_sig = None
    seen_nonzero_mwr = False
    bad_52_total = 0
    end_reason = "max_frames"
    last_frame = 0
    menu_stable = 0

    for f in range(max_frames):
        core.ram[RAM_SUB_ACTIVE] = 0
        core.ram[RAM_SUB_VISIBLE] = 0
        core.lib.retro_run()
        last_frame = f

        r52 = core.ram[RAM_R52]
        if r52 != 0:
            bad_52_total += 1
            if cur_shot is not None:
                cur_shot["bad_52_frames"] += 1

        if f % sample_every != 0:
            continue

        raw = core.serialize()
        vdc = parse_vdc_from_savestate(raw)
        cr = vdc["CR"]
        if (cr & 0xC0) == 0:
            # Display OFF transition (fade / CD load)
            continue

        mwr = vdc["MWR"]
        if mwr != 0:
            seen_nonzero_mwr = True
            menu_stable = 0
        elif seen_nonzero_mwr and core.ram[RAM_TH_CHAIN] == 0 and core.ram[RAM_TH_MODE] == 1:
            menu_stable += 1
            if menu_stable >= 2:
                end_reason = "returned_to_theater"
                break
            continue
        vdr = vdc["VDR"]
        satb = vdc["SATB"]
        vram = vdc["VRAM"]
        sat = vdc["SAT"]
        bat_w, bat_h = bat_dims_from_mwr(mwr)
        bat_words = min(2048, bat_w * bat_h)
        bat_digest = hashlib.blake2b(
            struct.pack(f"<{bat_words}H", *vram[:bat_words]), digest_size=6
        ).hexdigest()
        sig = (mwr, vdr, satb, bat_digest)

        bg_occ, spr_occ, tot_occ = analyze_vdc_vram_occupancy(vram, sat, mwr, cr, satb=satb)
        max_cells, ovf_lines = analyze_sat_scanline_overflow(sat)

        if cur_shot is None or sig != cur_sig:
            if cur_shot is not None:
                shots.append(_finalize_shot(cur_shot, f))
            cur_sig = sig
            cur_shot = {
                "shot_idx": len(shots),
                "start_sec": round(f / PCE_NTSC_FPS, 2),
                "end_sec": 0.0,
                "dur_sec": 0.0,
                "mwr": f"${mwr:04X}",
                "vdr": f"${vdr:04X}",
                "satb": f"${satb:04X}",
                "bat_dims": f"{bat_w}x{bat_h}",
                "max_cells_per_scanline": max_cells,
                "bad_52_frames": 0,
                "samples": 1,
                "_bg_occ": bg_occ,
                "_spr_occ": spr_occ,
                "_tot_occ": tot_occ,
                "_overflow_lines": set(ovf_lines),
            }
        else:
            cur_shot["samples"] += 1
            if max_cells > cur_shot["max_cells_per_scanline"]:
                cur_shot["max_cells_per_scanline"] = max_cells
            cur_shot["_overflow_lines"].update(ovf_lines)
            bo, so, to = cur_shot["_bg_occ"], cur_shot["_spr_occ"], cur_shot["_tot_occ"]
            for w in range(0x1000, 0x7F00):
                if bg_occ[w]:
                    bo[w] = True
                if spr_occ[w]:
                    so[w] = True
                if tot_occ[w]:
                    to[w] = True

    if cur_shot is not None:
        shots.append(_finalize_shot(cur_shot, last_frame))

    elapsed = round(time.monotonic() - t0, 2)
    return {
        "seq_id": seq["id"],
        "saga": seq["saga"],
        "title": seq["title"],
        "abs_sec": seq["abs_sec"],
        "parts": seq.get("parts", [seq["abs_sec"]]),
        "frames_run": last_frame,
        "duration_sec": round(last_frame / PCE_NTSC_FPS, 2),
        "end_reason": end_reason,
        "elapsed_wall_sec": elapsed,
        "bad_52_frames_total": bad_52_total,
        "shot_count": len(shots),
        "shots_7a80_blocked": [s["shot_idx"] for s in shots if not s["std_7a80_free"]],
        "shots_rec_none": [s["shot_idx"] for s in shots if s["recommended"] == "NONE"],
        "max_cells_per_scanline": max((s["max_cells_per_scanline"] for s in shots), default=0),
        "shots_with_sprite_overflow": [
            s["shot_idx"] for s in shots if s["max_cells_per_scanline"] > 16
        ],
        "shots": shots,
    }


def _worker_run(args: tuple) -> list[dict]:
    core_path, game_path, sysdir, state_path, tasks, sample_every, max_frames, out_dir = args
    th_state = Path(state_path).read_bytes()
    core = BeetleCore(core_path, game_path, sysdir)
    results = []
    try:
        for seq, th_idx in tasks:
            res = scan_sequence(core, th_state, seq, th_idx, sample_every=sample_every, max_frames=max_frames)
            out_file = Path(out_dir) / f"{seq['id']:02d}_{slugify(seq['title'])}.json"
            out_file.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            results.append(res)
    finally:
        core.close()
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Live Beetle PCE JP VRAM & Sprite-Limit Scanner")
    parser.add_argument("--seq", type=int, nargs="*", help="1-based Theater Mode sequence IDs to scan")
    parser.add_argument("--all", action="store_true", help="Scan all 59 JP cutscene sequences (1..60 excl. #48)")
    parser.add_argument("--workers", type=int, default=4, help="Parallel worker processes (default: 4)")
    parser.add_argument("--sample-every", type=int, default=12, help="VDC sample interval in frames (default: 12 = 5 Hz)")
    parser.add_argument("--max-frames", type=int, default=18000, help="Safety frame cap per sequence (default: 18000)")
    parser.add_argument("--core", default=DEFAULT_CORE)
    parser.add_argument("--game", default=DEFAULT_GAME)
    parser.add_argument("--sysdir", default=DEFAULT_SYSDIR)
    parser.add_argument("--output-dir", default=DEFAULT_OUT)
    args = parser.parse_args()

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))["sequences"]
    eligible = [
        (seq, idx)
        for idx, seq in enumerate(catalog)
        if seq["id"] <= MAX_CUTSCENE_ID and seq["id"] not in EXCLUDED_IDS
    ]
    if args.seq:
        wanted = set(args.seq)
        tasks = [(seq, idx) for seq, idx in eligible if seq["id"] in wanted]
    elif args.all:
        tasks = eligible
    else:
        parser.error("Specify --seq <ids...> or --all")

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    t_start = time.monotonic()
    print(f"Booting once to Theater Mode ({len(tasks)} sequences, {args.workers} workers, sample every {args.sample_every}f)...")
    th_state = boot_to_theater_state(args.core, args.game, args.sysdir)
    with tempfile.NamedTemporaryFile(delete=False, suffix=".state") as tf:
        tf.write(th_state)
        state_path = tf.name

    all_results: list[dict] = []
    try:
        n_workers = max(1, min(args.workers, len(tasks)))
        buckets: list[list[tuple[dict, int]]] = [[] for _ in range(n_workers)]
        for i, t in enumerate(tasks):
            buckets[i % n_workers].append(t)

        worker_args = [
            (args.core, args.game, args.sysdir, state_path, b, args.sample_every, args.max_frames, str(out_dir))
            for b in buckets
            if b
        ]
        if n_workers == 1:
            all_results.extend(_worker_run(worker_args[0]))
        else:
            with ProcessPoolExecutor(max_workers=n_workers) as pool:
                futs = [pool.submit(_worker_run, wa) for wa in worker_args]
                for fut in as_completed(futs):
                    all_results.extend(fut.result())
    finally:
        if os.path.exists(state_path):
            os.unlink(state_path)

    all_results.sort(key=lambda r: r["seq_id"])
    wall_total = round(time.monotonic() - t_start, 2)

    log_lines = [
        "=" * 80,
        f"DBZ PCE-CD LIVE BEETLE PCE JP REFERENCE SCAN (SUB_ACTIVE=0)",
        f"Sequences: {len(all_results)} | Workers: {args.workers} | Sample: every {args.sample_every}f | Wall: {wall_total}s",
        "=" * 80,
    ]
    seqs_7a80_blocked = []
    seqs_rec_none = []
    seqs_spr_ovf = []
    total_shots = 0

    for r in all_results:
        total_shots += r["shot_count"]
        if r["shots_7a80_blocked"]:
            seqs_7a80_blocked.append(r["seq_id"])
        if r["shots_rec_none"]:
            seqs_rec_none.append(r["seq_id"])
        if r["shots_with_sprite_overflow"]:
            seqs_spr_ovf.append({"seq_id": r["seq_id"], "title": r["title"], "max_cells": r["max_cells_per_scanline"], "shots": r["shots_with_sprite_overflow"]})
        log_lines.append(
            f"[#{r['seq_id']:02d}] {r['title']} ({r['duration_sec']:.1f}s, {r['shot_count']} shots, "
            f"max_cells={r['max_cells_per_scanline']}, $7A80_blk={r['shots_7a80_blocked']}, "
            f"rec_none={r['shots_rec_none']}, bad52={r['bad_52_frames_total']}, end={r['end_reason']})"
        )

    index = {
        "source": "beetle_pce_accurate_live_sub_active_0",
        "sample_every_frames": args.sample_every,
        "workers": args.workers,
        "wall_time_sec": wall_total,
        "total_sequences": len(all_results),
        "total_shots": total_shots,
        "sequences_with_7a80_blocked": seqs_7a80_blocked,
        "sequences_with_rec_none": seqs_rec_none,
        "sequences_with_sprite_overflow": seqs_spr_ovf,
        "sequences": [
            {
                "seq_id": r["seq_id"],
                "title": r["title"],
                "saga": r["saga"],
                "abs_sec": r["abs_sec"],
                "parts": r["parts"],
                "duration_sec": r["duration_sec"],
                "shot_count": r["shot_count"],
                "shots_7a80_blocked": r["shots_7a80_blocked"],
                "shots_rec_none": r["shots_rec_none"],
                "max_cells_per_scanline": r["max_cells_per_scanline"],
                "shots_with_sprite_overflow": r["shots_with_sprite_overflow"],
                "bad_52_frames_total": r["bad_52_frames_total"],
                "end_reason": r["end_reason"],
            }
            for r in all_results
        ],
    }

    (out_dir / "index_live.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "jp_vram_live_scan.log").write_text(
        "\n".join(log_lines) + "\n", encoding="utf-8"
    )
    print(
        f"DONE: {len(all_results)} sequences, {total_shots} shots in {wall_total}s | "
        f"$7A80 blocked: {len(seqs_7a80_blocked)} | Rec=NONE: {len(seqs_rec_none)} | "
        f"Sprite>16/line: {len(seqs_spr_ovf)} -> {out_dir}/"
    )


if __name__ == "__main__":
    main()
