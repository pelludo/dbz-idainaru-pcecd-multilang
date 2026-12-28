#!/usr/bin/env python3
"""
extract_scenes.py - Extracts all 51 game scenes and key data blocks from Track 02.
Generates structured metadata and translation templates in translation/en/.
"""

import os
import sys
import json
import re

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
import cd_mode1

TRACK2_PATH = "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT)/Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT) (Track 02).bin"
OUTPUT_DIR = "extracted"
SCENES_DIR = os.path.join(OUTPUT_DIR, "scenes")
TRANSLATION_DIR = os.path.join("translation", "en")

os.makedirs(SCENES_DIR, exist_ok=True)
os.makedirs(TRANSLATION_DIR, exist_ok=True)

def sanitize_filename(name: str) -> str:
    # replace non-alphanumeric with underscore
    clean = re.sub(r"[^\w\-_]", "_", name)
    clean = re.sub(r"_+", "_", clean).strip("_")
    return clean[:40]

def parse_strings_table(sec236_user: bytes, sec237_user: bytes):
    """
    Parses the null-terminated Shift-JIS strings describing each scene
    stored across sectors 236 and 237.
    """
    combined = sec236_user + sec237_user
    # Strings in sector 236 start around 0x0479 (offset 1145)
    # and end in sector 237 before pointer table at 0x581 (offset 2048 + 1409 = 3457)
    strings = []
    curr = bytearray()
    
    # We scan from 0x400 in sec236 to 0x581 in sec237
    start_offset = 0x400
    end_offset = 2048 + 0x581
    
    for i in range(start_offset, end_offset):
        b = combined[i]
        if b == 0:
            if curr:
                try:
                    s = curr.decode("shift_jis").strip()
                    # Filter for real titles
                    if any("\u3040" <= c <= "\u30ff" or "\u4e00" <= c <= "\u9fff" for c in s):
                        strings.append(s)
                except UnicodeDecodeError:
                    pass
                curr = bytearray()
        else:
            curr.append(b)
    return strings

def extract():
    print(f"Opening Track 02 from: {TRACK2_PATH}")
    with open(TRACK2_PATH, "rb") as f:
        # Extract boot sectors 225-246
        boot_data = cd_mode1.read_user_sectors(f, 225, 22)
        boot_path = os.path.join(OUTPUT_DIR, "boot_code_sec225_246.bin")
        with open(boot_path, "wb") as bf:
            bf.write(boot_data)
        print(f"Extracted boot code ({len(boot_data)} bytes) to {boot_path}")

        # Extract Credits block (sectors 32080 to 32095)
        credits_data = cd_mode1.read_user_sectors(f, 32080, 16)
        credits_path = os.path.join(OUTPUT_DIR, "credits_sec32080_32095.bin")
        with open(credits_path, "wb") as cf:
            cf.write(credits_data)
        print(f"Extracted credits block ({len(credits_data)} bytes) to {credits_path}")

        # Parse Sector 236 & 237
        sec236 = cd_mode1.read_user_sector(f, 236)
        sec237 = cd_mode1.read_user_sector(f, 237)
        titles = parse_strings_table(sec236, sec237)
        print(f"Identified {len(titles)} scene titles in boot tables")

        # Parse the 51 pointers in sector 237 starting at 0x581
        num_ptrs = (0x5E7 - 0x581) // 2
        print(f"Parsing {num_ptrs} scene pointers from Sector 237 TOC...")

        scenes_meta = []

        for idx in range(num_ptrs):
            pos = 0x581 + idx * 2
            low = sec237[pos]
            high = sec237[pos+1]
            ptr = low | (high << 8)
            offset_in_sec = (ptr - 0x8000) - 0x1000
            entry = sec237[offset_in_sec:offset_in_sec+8]

            num_sectors = entry[0]
            mpr_bank = entry[1]
            dest_low = entry[2]
            dest_high = entry[3]
            sec_high = entry[4]
            sec_mid = entry[5]
            sec_low = entry[6]
            dest_type = entry[7]

            rel_sector = (sec_high << 16) | (sec_mid << 8) | sec_low
            abs_sector = 225 + rel_sector
            size_bytes = num_sectors * cd_mode1.SECTOR_SIZE_USER

            # Extract scene data
            scene_data = cd_mode1.read_user_sectors(f, abs_sector, num_sectors)
            
            # Map title
            title_jp = titles[idx] if idx < len(titles) else f"scene_{idx:02d}"
            clean_name = sanitize_filename(title_jp)
            filename = f"scene_{idx:02d}_{clean_name}.bin"
            filepath = os.path.join(SCENES_DIR, filename)

            with open(filepath, "wb") as sf:
                sf.write(scene_data)

            meta = {
                "index": idx,
                "title_jp": title_jp,
                "clean_name": clean_name,
                "filename": filename,
                "rel_sector": rel_sector,
                "abs_sector": abs_sector,
                "num_sectors": num_sectors,
                "size_bytes": size_bytes,
                "dest_bank": mpr_bank,
                "dest_addr": f"0x{(dest_high << 8) | dest_low:04X}",
                "dest_type": f"0x{dest_type:02X}"
            }
            scenes_meta.append(meta)

        # Save metadata JSON
        meta_path = os.path.join(OUTPUT_DIR, "scenes_metadata.json")
        with open(meta_path, "w", encoding="utf-8") as jf:
            json.dump(scenes_meta, jf, indent=2, ensure_ascii=False)
        print(f"Extracted all {len(scenes_meta)} scenes to {SCENES_DIR}/")
        print(f"Saved metadata to {meta_path}")

if __name__ == "__main__":
    extract()
