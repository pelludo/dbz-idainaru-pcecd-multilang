#!/usr/bin/env python3
"""
build.py - Unified reproducible end-to-end builder for Dragon Ball Z (PCE-CD).
Supports multiple languages (--lang en|fr, default: en) from the same shared
HuC6280 engines, VRAM allocations, and CD sector patchers.
"""

import argparse
import os
import shutil
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(__file__))
from config import ORIG_TRACK2, REPO_ROOT, SUPPORTED_LANGS, LangConfig, get_lang_config
import build_cd
import cd_mode1
import create_bps_patch
import patch_8x16_engine_and_texts
import patch_battle_attacks
import patch_battle_taunts
import patch_graphics_en
import patch_move_cards_and_cyan_hud
import patch_opening_subtitles
import patch_theater_mode

EN_BPS_METADATA = (
    "Dragon Ball Z: Idainaru Son Goku Densetsu (PCE-CD) English Translation v1.0 "
    "(ADPCM Hardware $180C Sync + Unfrozen Fractional VSync Clock + 16044 Hz Re-extraction + "
    "Hardened VRAM Scanner + CD-DA Pregap Fix + Cha-La Karaoke + Theater Mode)"
)


def build(lang: str = "en", strict: bool = False) -> LangConfig:
    cfg = get_lang_config(lang, strict=strict)

    print(f"=== Step 1 [{cfg.label}]: Initialize clean working copy & CUE sheet ===")
    os.makedirs(os.path.join(REPO_ROOT, "build"), exist_ok=True)
    os.makedirs(os.path.join(REPO_ROOT, "patches"), exist_ok=True)
    shutil.copyfile(ORIG_TRACK2, cfg.target_track2)
    build_cd.prepare_build(cfg)
    build_cd.generate_cue(cfg)

    print("\n=== Step 2: Inject 8x16 Half-Width Engine + System Warnings + 48 Menus + 20 End Credits ===")
    patch_8x16_engine_and_texts.main(cfg)

    print("\n=== Step 3: Inject Active Battle HUD (36 copies) + Unified Story Banners + Title Subtitle ===")
    patch_graphics_en.main(cfg)

    print("\n=== Step 4: Inject 131 Move Name Cards (685 occurrences) + Dimmed Cyan Battle HUD (22 copies) ===")
    patch_move_cards_and_cyan_hud.main(cfg)

    print("\n=== Step 5: Inject Reusable Cutscene Subtitle Engine + Opening Intro & Cha-La Subtitles ===")
    patch_opening_subtitles.main(cfg)

    print("\n=== Step 6: Inject Secret Theater Mode (Title Screen SELECT -> All 64 Sequences + Submenus) ===")
    patch_theater_mode.main(cfg)

    print("\n=== Step 6b: Inject Battle Move-Selection Taunt Subtitles (38/38 Modules) ===")
    patch_battle_taunts.main(cfg)

    if patch_battle_attacks.ENABLE_ATTACK_SUBTITLES:
        print("\n=== Step 6c: Inject Battle Attack Voice Subtitles (26 Spoken Clips) ===")
    else:
        print("\n=== Step 6c: Inject Battle Attack #66 Scene Launcher (Subtitles DISABLED) ===")
    patch_battle_attacks.main(cfg)

    print("\n=== Step 7: Full 44,390-sector Mode 1 EDC + ECC Integrity Verification ===")
    src_size = os.path.getsize(ORIG_TRACK2)
    dst_size = os.path.getsize(cfg.target_track2)
    if src_size != dst_size:
        raise ValueError(f"Track 02 size mismatch: src={src_size} dst={dst_size}")
    diff_secs = []
    with open(ORIG_TRACK2, "rb") as f1, open(cfg.target_track2, "rb") as f2:
        sec = 0
        while True:
            b1 = f1.read(2352)
            b2 = f2.read(2352)
            if not b1 and not b2:
                break
            if len(b1) != len(b2):
                raise ValueError(f"Truncated read at sector {sec}: src={len(b1)} dst={len(b2)}")
            if b1 != b2:
                cd_mode1.verify_mode1_sector(b2)
                diff_secs.append(sec)
            sec += 1
    print(f"Verified ALL {len(diff_secs)} modified sectors: 100% valid Mode 1 EDC & P/Q ECC checksums!")

    print(f"\n=== Step 8: Generate Standard BPS Patch ({cfg.label} {cfg.version}) ===")
    metadata = (
        EN_BPS_METADATA
        if cfg.lang == "en"
        else f"Dragon Ball Z: Idainaru Son Goku Densetsu (PCE-CD) {cfg.label} Translation {cfg.version}"
    )
    create_bps_patch.create_bps(ORIG_TRACK2, cfg.target_track2, cfg.patch_out, metadata=metadata)
    create_bps_patch.verify_bps(ORIG_TRACK2, cfg.target_track2, cfg.patch_out)

    with open(cfg.patch_out, "rb") as f:
        bps = f.read()
    s_crc, d_crc, p_crc = struct.unpack("<III", bps[-12:])
    assert p_crc == (zlib.crc32(bps[:-4]) & 0xFFFFFFFF)
    print(f"BPS Patch Verified (independent decode): {cfg.patch_out} ({len(bps)} bytes) | SRC=0x{s_crc:08X} DST=0x{d_crc:08X}")
    if cfg.lang != "en":
        print(cfg.summary())
    print(f"\nBUILD {cfg.label.upper()} {cfg.version} COMPLETE! Ready to play {cfg.target_cue}")
    return cfg


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build Dragon Ball Z (PCE-CD) translated Track 02 + CUE + BPS.")
    parser.add_argument("--lang", choices=SUPPORTED_LANGS, default="en", help="Target language (default: en)")
    parser.add_argument("--strict", action="store_true", help="Fail if any target-language file is missing (disables EN fallback)")
    args = parser.parse_args(argv)
    build(lang=args.lang, strict=args.strict)


if __name__ == "__main__":
    main()
