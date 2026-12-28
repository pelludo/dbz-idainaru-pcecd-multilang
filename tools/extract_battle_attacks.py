#!/usr/bin/env python3
"""
extract_battle_attacks.py - Extracts the 27 subtitled Battle Attack ADPCM clips (WAV)
from Track 02 and maps each clip to its (bank_abs_sec, clip_idx), battle module,
and $3D55 attack ID / $3D63 side for Theater Mode #66 launch.
"""

import os
import struct
import sys
import wave

sys.path.insert(0, os.path.dirname(__file__))
from config import CD_BASE_OFFSET, ORIG_TRACK2, REPO_ROOT
import cd_mode1
import extract_adpcm

OUT_AUDIO_DIR = REPO_ROOT / "extracted" / "audio" / "battle_attacks"

# All 14 battle attack modules on Track 02: (attack_b1_sec, taunt_b0_sec, battle_key, title)
ATTACK_MODULES_SPEC = [
    (3702,  3830,  "tao1",      "Goku vs Tao Pai Pai"),
    (4086,  3958,  "tien1",     "Goku vs Tenshinhan #1"),
    (4342,  4214,  "daimao1",   "Goku vs Daimao #1"),
    (3574,  3446,  "daimao2",   "Goku vs Daimao #2"),
    (6206,  6334,  "tien2",     "Goku vs Tenshinhan #2"),
    (6823,  6951,  "piccolojr", "Goku vs Piccolo Jr"),
    (7475,  7347,  "vegeta",    "Goku vs Vegeta"),
    (5006,  4878,  "freeza1a",  "Goku vs Freeza #1A"),
    (24369, 24497, "freeza1b",  "Goku vs Freeza #1B"),
    (24721, 23729, "freeza1c",  "Goku vs Freeza #1C"),
    (7755,  7627,  "ffreeza",   "SSJ Goku vs Freeza"),
    (8011,  7883,  "cell1",     "SSJ Goku vs Cell"),
    (8267,  8395,  "cell2a",    "SSJ2 Gohan vs Cell A"),
    (23165, 23345, "cell2b",    "SSJ2 Gohan vs Cell B"),
]

# The 27 subtitled attack clips: (battle, module_sec, taunt_b0_sec, slot, clip, bank_abs_sec, default_3d55, side, speaker)
SUBTITLED_CLIPS_SPEC = [
    ("tao1",      3702, 3830, 1, 13, 25053, 0x52, "enemy",  "Tao"),
    ("tao1",      3702, 3830, 1, 11, 25053, 0x52, "enemy",  "Tao"),
    ("tao1",      3702, 3830, 1, 12, 25053, 0x52, "enemy",  "Tao"),
    ("tao1",      3702, 3830, 2,  7, 25084, 0x25, "player", "Goku"),

    ("tien1",     4086, 3958, 2, 13, 25159, 0x57, "player", "Goku/Tien"),
    ("tien1",     4086, 3958, 0, 14, 25099, 0x00, "player", "Goku"),
    ("tien1",     4086, 3958, 1, 13, 25131, 0x52, "enemy",  "Tien"),

    ("daimao",    4342, 4214, 3,  8, 25533, 0x55, "enemy",  "Daimao"),
    ("daimao",    4342, 4214, 2, 12, 25501, 0x52, "enemy",  "Daimao"),
    ("daimao",    4342, 4214, 1, 17, 25469, 0x50, "enemy",  "Daimao"),
    ("daimao",    4342, 4214, 3,  7, 25533, 0x55, "enemy",  "Daimao"),
    ("daimao",    4342, 4214, 0, 11, 25437, 0x00, "player", "Goku"),
    ("daimao",    4342, 4214, 0, 18, 25437, 0x50, "enemy",  "Daimao"),
    ("daimao",    4342, 4214, 2, 13, 25501, 0x52, "enemy",  "Daimao"),
    ("daimao",    4342, 4214, 0, 17, 25437, 0x50, "enemy",  "Daimao"),

    ("tien2",     6206, 6334, 1, 11, 25597, 0x52, "enemy",  "Tien"),

    ("piccolojr", 6823, 6951, 1, 16, 25657, 0x52, "enemy",  "Piccolo Jr"),

    ("vegeta",    7475, 7347, 1, 12, 25720, 0x52, "enemy",  "Vegeta"),
    ("vegeta",    7475, 7347, 1, 13, 25720, 0x52, "enemy",  "Vegeta"),

    ("freeza1",   5006, 4878, 1, 16, 25791, 0x52, "enemy",  "Freeza"),
    ("freeza1",   5006, 4878, 1, 14, 25791, 0x52, "enemy",  "Freeza"),
    ("freeza1",   5006, 4878, 0, 14, 25759, 0x50, "enemy",  "Freeza"),
    ("freeza1",   5006, 4878, 1, 17, 25791, 0x52, "enemy",  "Freeza"),

    ("cell1",     8011, 7883, 2,  1, 25917, 0x26, "player", "Cell/Goku"),
    ("cell1",     8011, 7883, 3,  1, 25948, 0x1E, "enemy",  "Cell"),
    ("cell1",     8011, 7883, 3,  0, 25948, 0x1E, "player", "Goku"),
    ("cell1",     8011, 7883, 1, 12, 25887, 0x52, "enemy",  "Cell"),
]


def parse_attack_module_banks(b1: bytes) -> list[dict]:
    """Parses the ADPCM bank/clip descriptor table from an attack module's Bank 1."""
    idx12 = b1.find(b"\x7b\x20\x03\x00")
    assert idx12 != -1 and b1[idx12 - 3] == 0x12, "Missing cmd12 -> $207B ADPCM pointer!"
    src = b1[idx12 - 2] | (b1[idx12 - 1] << 8)
    ptr = b1[src - 0x8000] | (b1[src - 0x8000 + 1] << 8)
    tbl_off = ptr - 0x8000
    first_ep = struct.unpack_from("<H", b1, tbl_off)[0]
    n_slots = (first_ep - ptr) // 2
    eps = [struct.unpack_from("<H", b1, tbl_off + slot * 2)[0] for slot in range(n_slots)]

    slots = []
    for slot in range(n_slots):
        eoff = eps[slot] - 0x8000
        s_abs = ((b1[eoff + 1] << 16) | (b1[eoff + 2] << 8) | b1[eoff + 3]) + CD_BASE_OFFSET
        n_sec = b1[eoff + 4]
        bank_bytes = n_sec * 2048
        next_eoff = (eps[slot + 1] - 0x8000) if slot + 1 < n_slots else eoff + 200
        clips = []
        c = 0
        while True:
            coff = eoff + 5 + c * 5
            if coff + 5 > next_eoff:
                break
            c_addr = b1[coff] | (b1[coff + 1] << 8)
            c_len = b1[coff + 2] | (b1[coff + 3] << 8)
            c_rate = b1[coff + 4]
            if c_len == 0 or c_rate > 15 or c_rate < 8 or c_addr + c_len > bank_bytes + 2048:
                break
            hz = int(round(32087.5 / (16 - c_rate)))
            clips.append({"clip": c, "addr": c_addr, "len": c_len, "rate": c_rate, "hz": hz})
            c += 1
        slots.append({"slot": slot, "abs_sec": s_abs, "n_sec": n_sec, "clips": clips})
    return slots


def extract_all():
    OUT_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    bank_cache = {}
    mod_cache = {}
    with open(ORIG_TRACK2, "rb") as f:
        for battle, mod_sec, _tb0, slot, clip_idx, exp_bank, _atk_id, _side, speaker in SUBTITLED_CLIPS_SPEC:
            if mod_sec not in mod_cache:
                b1 = cd_mode1.read_user_sectors(f, mod_sec + 0, 3)
                mod_cache[mod_sec] = parse_attack_module_banks(b1)
            slots = mod_cache[mod_sec]
            ent = slots[slot]
            assert ent["abs_sec"] == exp_bank, f"{battle} s{slot}: {ent['abs_sec']} != {exp_bank}"
            cl = ent["clips"][clip_idx]
            key = (ent["abs_sec"], ent["n_sec"])
            if key not in bank_cache:
                bank_cache[key] = cd_mode1.read_user_sectors(f, ent["abs_sec"], ent["n_sec"])
            raw = bank_cache[key][cl["addr"] : cl["addr"] + cl["len"]]
            pcm = extract_adpcm.decode_msm5205(raw)
            hz = cl["hz"]
            dur = (len(pcm) // 2) / float(hz)
            wav_name = f"{battle}_s{slot}_c{clip_idx}.wav"
            wav_path = OUT_AUDIO_DIR / wav_name
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(hz)
                wf.writeframes(pcm)
            print(f"Extracted {wav_name:22s} bank={exp_bank} {hz}Hz dur={dur:.2f}s ({speaker})")


if __name__ == "__main__":
    extract_all()
