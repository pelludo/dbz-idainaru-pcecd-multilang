#!/usr/bin/env python3
"""
build_english_v2.py - Reproducible end-to-end builder for Dragon Ball Z (PCE-CD) English v2.0.
Builds cleanly from the untouched original CD image into build/ and patches/.

Includes:
  - Resident 8x16 dual-mode HuC6280 font engine (ASCII + French accents + SJIS fallback)
  - System warnings (Backup RAM, Super System Card 3.0)
  - All 48 Chapter/Battle/Event menus
  - All 20 End Credits cards
  - Active Battle HUD sprites (ALL 36 copies across Track 02)
  - Bold Black Story Chapter Select Banners + tightened "NOW, WHICH STORY?" prompt
  - Title Screen Subtitle: "THE LEGEND OF SON GOKU" (normal + squash frames)
  - All 131 unique Special Move / Attack Name Cards (685 occurrences across all 22 battle packs)
  - All 22 copies of the dimmed Cyan Battle HUD BG bar (RSH/WAIT/DIST + BLW/SHT/GRD/KEP)
"""

import os
import sys
import shutil
import struct
import zlib

sys.path.insert(0, os.path.dirname(__file__))
import cd_mode1
import build_cd
import patch_8x16_engine_and_texts
import patch_graphics_en
import patch_move_cards_and_cyan_hud
import create_bps_patch

ORIG_TRACK2 = "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT)/Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT) (Track 02).bin"
TARGET_TRACK2 = "build/Dragon Ball Z (English) (Track 02).bin"
PATCH_OUT = "patches/Dragon_Ball_Z_English_v2.1.bps"

def main():
    print("=== Step 1: Initialize clean working copy & CUE sheet ===")
    os.makedirs("build", exist_ok=True)
    os.makedirs("patches", exist_ok=True)
    shutil.copyfile(ORIG_TRACK2, TARGET_TRACK2)
    build_cd.prepare_build()

    print("\n=== Step 2: Inject 8x16 Half-Width Engine + System Warnings + 48 Menus + 20 End Credits ===")
    patch_8x16_engine_and_texts.main()

    print("\n=== Step 3: Inject Active Battle HUD (36 copies) + Bold Story Banners + Title Subtitle ===")
    patch_graphics_en.main()

    print("\n=== Step 4: Inject 131 Move Name Cards (685 occurrences) + Dimmed Cyan Battle HUD (22 copies) ===")
    patch_move_cards_and_cyan_hud.main()

    print("\n=== Step 5: Full 44,390-sector Mode 1 EDC Integrity Verification ===")
    diff_secs = []
    with open(ORIG_TRACK2, "rb") as f1, open(TARGET_TRACK2, "rb") as f2:
        sec = 0
        while True:
            b1 = f1.read(2352)
            b2 = f2.read(2352)
            if not b1:
                break
            if b1 != b2:
                stored_edc = struct.unpack("<I", b2[2064:2068])[0]
                calc_edc = cd_mode1.compute_edc(b2[0:2064])
                assert stored_edc == calc_edc, f"EDC mismatch on sector {sec}!"
                diff_secs.append(sec)
            sec += 1
    print(f"Verified ALL {len(diff_secs)} modified sectors: 100% valid Mode 1 EDC checksums!")

    print("\n=== Step 6: Generate Standard BPS Patch v2.1 ===")
    create_bps_patch.create_bps(
        ORIG_TRACK2, TARGET_TRACK2, PATCH_OUT,
        metadata="Dragon Ball Z: Idainaru Son Goku Densetsu (PCE-CD) English Translation v2.1"
    )

    # Final CRC verification
    with open(ORIG_TRACK2, "rb") as f: src_crc = zlib.crc32(f.read()) & 0xFFFFFFFF
    with open(TARGET_TRACK2, "rb") as f: dst_crc = zlib.crc32(f.read()) & 0xFFFFFFFF
    with open(PATCH_OUT, "rb") as f: bps = f.read()
    s_crc, d_crc, p_crc = struct.unpack("<III", bps[-12:])
    assert s_crc == src_crc and d_crc == dst_crc and p_crc == (zlib.crc32(bps[:-4]) & 0xFFFFFFFF)
    print(f"BPS Patch Verified: {PATCH_OUT} ({len(bps)} bytes) | SRC=0x{s_crc:08X} DST=0x{d_crc:08X}")
    print("\nBUILD v2.1 COMPLETE! Ready to play build/Dragon Ball Z (English).cue")

if __name__ == "__main__":
    main()
