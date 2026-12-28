#!/usr/bin/env python3
"""
build_cd.py - Rebuilds a translated Track 02 image and generates a playable CUE sheet.
Recalculates EDC (CRC-32) for all modified Mode 1 / 2352 sectors.
Does NOT modify original game files.
"""

import os
import sys
import shutil

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
from config import ORIG_TRACK2, TARGET_TRACK2, TARGET_CUE, REPO_ROOT, get_lang_config
import cd_mode1

ORIG_DIR = str(REPO_ROOT / "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT)")
ORIG_CUE = os.path.join(ORIG_DIR, "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT).cue")

BUILD_DIR = str(REPO_ROOT / "build")
OUT_TRACK2 = TARGET_TRACK2
OUT_CUE = TARGET_CUE

def prepare_build(cfg=None):
    if cfg is None:
        cfg = get_lang_config("en")
    os.makedirs(BUILD_DIR, exist_ok=True)
    if not os.path.exists(cfg.target_track2):
        print(f"Creating working copy of Track 02 into {cfg.target_track2}...")
        shutil.copyfile(ORIG_TRACK2, cfg.target_track2)
        print("Working copy created.")
    else:
        print(f"Using existing working copy: {cfg.target_track2}")

def generate_cue(cfg=None):
    """
    Generates a new CUE sheet that references the newly built Track 02
    and symlinks all audio tracks into build/ so the game is directly playable.
    """
    if cfg is None:
        cfg = get_lang_config("en")
    # Symlink all audio tracks
    for t in range(1, 16):
        if t == 2:
            continue
        audio_name = f"Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT) (Track {t:02d}).bin"
        src = os.path.abspath(os.path.join(ORIG_DIR, audio_name))
        dst = os.path.join(BUILD_DIR, audio_name)
        if not os.path.exists(dst):
            os.symlink(src, dst)
            print(f"Symlinked Track {t:02d} to build directory.")

    with open(ORIG_CUE, "r", encoding="latin1") as f:
        cue_content = f.read()

    # Replace Track 02 line with our translated Track 02 file
    orig_t2_filename = "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT) (Track 02).bin"
    new_t2_filename = os.path.basename(cfg.target_track2)

    new_cue = cue_content.replace(f'FILE "{orig_t2_filename}" BINARY', f'FILE "{new_t2_filename}" BINARY')
    
    with open(cfg.target_cue, "w", encoding="latin1") as f:
        f.write(new_cue)
    print(f"Generated CUE sheet at: {cfg.target_cue}")

def apply_patch_to_sector(track2_f, abs_sector: int, offset_in_sector: int, new_data: bytes):
    """
    Reads user data of a sector, patches bytes at offset_in_sector, and writes back with new EDC.
    """
    user = bytearray(cd_mode1.read_user_sector(track2_f, abs_sector))
    end_off = offset_in_sector + len(new_data)
    if end_off > cd_mode1.SECTOR_SIZE_USER:
        raise ValueError(f"Patch data exceeds sector boundary (offset {offset_in_sector} + len {len(new_data)} > 2048)")
    
    user[offset_in_sector:end_off] = new_data
    cd_mode1.write_user_sector(track2_f, abs_sector, bytes(user))

if __name__ == "__main__":
    prepare_build()
    generate_cue()
    print("Build environment initialized.")
