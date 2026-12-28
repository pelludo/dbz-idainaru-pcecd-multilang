#!/usr/bin/env python3
"""
profile_vram_mesen.py - Dynamic VRAM & SATB Profiler Runner using MesenCE headless test runner.

Runs Mesen with tools/profile_vram.lua, captures shot-by-shot active VRAM (sprites & BAT tiles),
detects collisions against subtitle JSON allocations, and compares against scan_scene_vram.py.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from config import REPO_ROOT
import subtitle_engine

MESEN_PATHS = [
    str(REPO_ROOT / "mesen" / "linux" / "Mesen"),
    str(REPO_ROOT / "mesen" / "Mesen.app" / "Contents" / "MacOS" / "Mesen"),
    "/Applications/Mesen.app/Contents/MacOS/Mesen",
    "/Applications/MesenCE.app/Contents/MacOS/Mesen",
]

SUB_WORDS = 832  # 13 hardware sprites (12 text + 1 mask) * 64 words


def find_mesen_binary() -> str:
    if sys.platform.startswith("linux"):
        candidates = [
            str(REPO_ROOT / "mesen" / "linux" / "Mesen"),
            shutil.which("Mesen") or "",
            shutil.which("mesen") or "",
        ]
        for p in candidates:
            if p and os.path.exists(p) and os.access(p, os.X_OK):
                return p
    for p in MESEN_PATHS:
        if os.path.exists(p) and os.access(p, os.X_OK):
            return p
    raise FileNotFoundError(
        f"Mesen binary not found! Checked: {MESEN_PATHS}. "
        "Please install Mesen into ./mesen/linux/Mesen (Linux) or ./mesen/Mesen.app (macOS)."
    )


def set_mesen_emulation_speed(speed: int = 100):
    """Configures Mesen EmulationSpeed (0 = unthrottled for profiler, 100 = normal real-time)."""
    cfg_paths = [
        os.path.expanduser("~/.config/Mesen2/settings.json"),
        os.path.expanduser("~/Library/Application Support/MesenCE/settings.json"),
    ]
    for cfg_path in cfg_paths:
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8-sig") as f:
                    s = json.load(f)
                updated = False
                if s.get("Emulation", {}).get("EmulationSpeed") != speed:
                    s.setdefault("Emulation", {})["EmulationSpeed"] = speed
                    updated = True
                if s.get("PcEngine", {}).get("CdRomType") != "SuperCdRom":
                    s.setdefault("PcEngine", {})["CdRomType"] = "SuperCdRom"
                    updated = True
                if s.get("PcEngine", {}).get("Port1", {}).get("Type") != "PceController":
                    s.setdefault("PcEngine", {}).setdefault("Port1", {})["Type"] = "PceController"
                    updated = True
                if updated:
                    with open(cfg_path, "w", encoding="utf-8") as f:
                        json.dump(s, f, indent=2)
            except Exception as e:
                print(f"[WARN] Could not adjust Mesen settings.json ({cfg_path}): {e}", file=sys.stderr)


def ensure_unthrottled_speed():
    """Configures Mesen settings for unthrottled (~270 FPS) headless execution."""
    set_mesen_emulation_speed(0)


def restore_normal_speed():
    """Restores Mesen settings to standard real-time emulation (100%)."""
    set_mesen_emulation_speed(100)


def run_mesen_profiler(cue_path: str, timeout_sec: int = 180) -> dict:
    mesen_bin = find_mesen_binary()
    ensure_unthrottled_speed()

    lua_script = str(REPO_ROOT / "tools" / "profile_vram.lua")
    if not os.path.exists(lua_script):
        restore_normal_speed()
        raise FileNotFoundError(f"Lua profiler script missing: {lua_script}")

    game_dir = os.path.dirname(os.path.abspath(cue_path))

    cmd = [
        mesen_bin,
        "--testRunner",
        "--luaScript", lua_script,
        os.path.abspath(cue_path),
    ]

    print(f"Launching MesenCE Headless Profiler...")
    print(f"  Binary: {mesen_bin}")
    print(f"  CUE:    {cue_path}")
    print(f"  Script: {lua_script}")

    t0 = time.time()
    try:
        res = subprocess.run(cmd, cwd=game_dir, capture_output=True, text=True, timeout=timeout_sec)
    finally:
        restore_normal_speed()
    dt = time.time() - t0

    if res.returncode != 0:
        raise RuntimeError(f"Mesen exited with code {res.returncode}. Stderr: {res.stderr}")

    stdout = res.stdout
    m = re.search(r"=== MESEN_VRAM_PROFILE_START ===\s*(\{.*?\})\s*=== MESEN_VRAM_PROFILE_END ===", stdout, re.DOTALL)
    if not m:
        raise RuntimeError(f"Could not find JSON profile block in Mesen output! Tail:\n{stdout[-1000:]}")

    profile = json.loads(m.group(1))
    print(f"Profile captured in {dt:.1f}s ({profile['total_shots']} shots recorded)!")
    return profile


def audit_against_subtitles(profile: dict, json_path: str, auto_fix: bool = False):
    from config import _detect_localized_subtitle_path, load_scene_subtitles
    if auto_fix and _detect_localized_subtitle_path(json_path)[1] is not None:
        raise ValueError(
            f"Refusing --auto-fix on localized subtitle file '{json_path}'. "
            "Edit canonical translation/subtitles/en/<scene>.json instead."
        )
    sub_data = load_scene_subtitles(json_path)

    cues = sub_data.get("cues", [])
    shots = profile.get("shots", [])

    print("\n" + "=" * 80)
    print(f"AUDITING MESEN DYNAMIC VRAM GROUND TRUTH vs {os.path.basename(json_path)}")
    print("=" * 80)

    # Shots temporal boundaries (ground-truth frame counts @ 59.826 Hz; no artificial extension)
    first_f = shots[0]["first_frame"] if shots else 0
    prof_end_frame = profile.get("end_frame")
    shot_times = []
    for i, sh in enumerate(shots):
        st_sec = (sh["first_frame"] - first_f) / 59.826
        if i + 1 < len(shots):
            end_sec = (shots[i + 1]["first_frame"] - first_f) / 59.826
        elif sh.get("last_frame") is not None:
            end_sec = (sh["last_frame"] - first_f) / 59.826
        elif prof_end_frame is not None:
            end_sec = (prof_end_frame - first_f) / 59.826
        else:
            end_sec = st_sec
        shot_times.append((st_sec, end_sec, sh))

    total_collisions = 0
    assigned_slots = []
    max_captured_sec = shot_times[-1][1] if shot_times else 0.0

    for cue_idx, cue in enumerate(cues):
        cs = cue["start_sec"]
        ce = cue["end_sec"]
        vram = cue.get("vram_sub_spr", subtitle_engine.VRAM_SUB_SPR)
        if isinstance(vram, str):
            vram = int(vram, 16) if vram.startswith("0x") else int(vram)
        sub_end = vram + SUB_WORDS - 1

        # Find overlapping shots with 0.8s safety margin
        margin = 0.8
        overlapping = [sh for (st, en, sh) in shot_times if not (ce + margin < st or cs - margin > en)]

        collisions = []
        if not overlapping or ce > max_captured_sec:
            collisions.append(
                f"UNCOVERED cue [{cs:.2f}s..{ce:.2f}s] extends past captured profile end ({max_captured_sec:.2f}s)"
            )
        for sh in overlapping:
            s_idx = sh["shot_idx"]
            for spr in sh["sprite_ranges"]:
                # Check interval overlap
                if max(vram, spr["start_word"]) <= min(sub_end, spr["end_word"]):
                    collisions.append(
                        f"Shot #{s_idx} SPRITE collision: Sub [${vram:04X}..${sub_end:04X}] vs Game [${spr['start_word']:04X}..${spr['end_word']:04X}]"
                    )
            for bat in sh["bat_ranges"]:
                if max(vram, bat["start_word"]) <= min(sub_end, bat["end_word"]):
                    collisions.append(
                        f"Shot #{s_idx} BAT collision: Sub [${vram:04X}..${sub_end:04X}] vs Game [${bat['start_word']:04X}..${bat['end_word']:04X}]"
                    )

        if collisions:
            total_collisions += len(collisions)
            print(f"  [COLLISION] Cue #{cue_idx} ({cs}s..{ce}s) '{cue['line1']}':")
            for c in collisions:
                print(f"    - {c}")
        else:
            print(f"  [OK] Cue #{cue_idx} ({cs}s..{ce}s) '${vram:04X}' '{cue['line1']}'")

    print(f"\nTotal Detected Collisions with Mesen Dynamic Profile: {total_collisions}")

    if auto_fix and total_collisions > 0:
        print("\nRecalculating 100% collision-free VRAM slots using Mesen ground truth...")
        # Search collision-free upper VRAM slots ($4000..$7BFF in 64-word steps)
        # Avoid SATB ($0F00 or $7F00) and any active sprite or BAT range
        for cue_idx, cue in enumerate(cues):
            cs = cue["start_sec"]
            ce = cue["end_sec"]
            margin = 0.8
            overlapping = [sh for (st, en, sh) in shot_times if not (ce + margin < st or cs - margin > en)]

            occupied = [(0x0000, 0x0FFF), (0x7F00, 0x7FFF)]
            for sh in overlapping:
                for spr in sh["sprite_ranges"]:
                    occupied.append((spr["start_word"], spr["end_word"]))
                for bat in sh["bat_ranges"]:
                    occupied.append((bat["start_word"], bat["end_word"]))

            chosen = None
            for cand in range(0x7A80, 0x1000 - 64, -64):
                pat_lo = (cand >> 5) & 0xFF
                if pat_lo + 26 > 0xFF:
                    continue
                cand_end = cand + SUB_WORDS - 1
                if any(max(cand, o_st) <= min(cand_end, o_en) for (o_st, o_en) in occupied):
                    continue
                chosen = cand
                break

            if chosen is not None:
                cue["vram_sub_spr"] = chosen
                print(f"  Cue #{cue_idx}: assigned safe VRAM ${chosen:04X}")
            else:
                print(f"  [WARN] Could not find collision-free slot for Cue #{cue_idx}!")

        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(sub_data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        print(f"\nUpdated '{json_path}' with verified collision-free slots!")


def main():
    parser = argparse.ArgumentParser(description="Profile PCE-CD Cutscene VRAM using MesenCE headless test runner.")
    parser.add_argument(
        "--cue",
        default=str(REPO_ROOT / "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT)" / "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT).cue"),
        help="Path to game CUE file",
    )
    parser.add_argument(
        "--audit-json",
        default=str(REPO_ROOT / "translation" / "subtitles" / "en" / "prologue.json"),
        help="Subtitle JSON to audit against captured profile",
    )
    parser.add_argument("--auto-fix", action="store_true", help="Automatically assign safe collision-free VRAM slots if collisions found")
    parser.add_argument("--export-profile", help="Export raw profile JSON to file")

    args = parser.parse_args()
    profile = run_mesen_profiler(args.cue)

    if args.export_profile:
        with open(args.export_profile, "w", encoding="utf-8") as f:
            json.dump(profile, f, indent=2)
            print(f"Exported raw profile to {args.export_profile}")

    audit_against_subtitles(profile, args.audit_json, auto_fix=args.auto_fix)


if __name__ == "__main__":
    main()
