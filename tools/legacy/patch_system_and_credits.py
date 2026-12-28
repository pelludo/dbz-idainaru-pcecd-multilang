#!/usr/bin/env python3
"""
patch_system_and_credits.py (legacy) - Injects English translations for system messages and credits
into build/Dragon Ball Z (English) (Track 02).bin with valid Mode 1 EDC checksums.
Deprecated: Superseded by tools/patch_8x16_engine_and_texts.py in v3.0+.
"""

import json
import os
import sys

REPO_ROOT_PATH = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO_ROOT_PATH, "tools"))
from config import TARGET_TRACK2, REPO_ROOT
import cd_mode1

def to_fullwidth_sjis(text: str) -> bytes:
    """
    Converts ASCII text to fullwidth Shift-JIS compatible with PC Engine System Card Kanji ROM.
    """
    res = bytearray()
    for c in text:
        if c == " ":
            res.extend(b"\x81\x40")
        elif "A" <= c <= "Z":
            res.extend(bytes([0x82, 0x60 + (ord(c) - ord("A"))]))
        elif "a" <= c <= "z":
            res.extend(bytes([0x82, 0x81 + (ord(c) - ord("a"))]))
        elif "0" <= c <= "9":
            res.extend(bytes([0x82, 0x4F + (ord(c) - ord("0"))]))
        elif c == "!":
            res.extend(b"\x81\x49")
        elif c == "*":
            res.extend(b"\x81\x96")
        elif c == "-":
            res.extend(b"\x81\x7C")
        elif c == ":":
            res.extend(b"\x81\x46")
        elif c == ",":
            res.extend(b"\x81\x43")
        elif c == ".":
            res.extend(b"\x81\x44")
        elif c == "?":
            res.extend(b"\x81\x48")
        elif c == "/":
            res.extend(b"\x81\x5E")
        elif c == "\"":
            res.extend(b"\x81\x68")
        else:
            res.extend(b"\x81\x40")
    return bytes(res)

def patch_system_messages(f):
    msg_path = os.path.join(REPO_ROOT, "translation", "en", "system_messages.json")
    if not os.path.exists(msg_path):
        print(f"Skipping system messages: {msg_path} not found")
        return

    with open(msg_path, "r", encoding="utf-8") as jf:
        data = json.load(jf)

    for entry in data.get("system_messages", []):
        sec_abs = entry["sector_abs"]
        offset = entry["offset_in_sector"]
        max_bytes = entry["max_bytes"]
        en_text = entry["english"]

        assert max_bytes % 2 == 0, f"max_bytes must be even for 2-byte Shift-JIS: {max_bytes}"
        encoded = to_fullwidth_sjis(en_text)
        even_max = (max_bytes // 2) * 2
        if len(encoded) > even_max:
            encoded = encoded[:even_max]
        elif len(encoded) < max_bytes:
            # Pad with fullwidth spaces
            padding = b"\x81\x40" * ((max_bytes - len(encoded)) // 2)
            encoded += padding

        user_data = bytearray(cd_mode1.read_user_sector(f, sec_abs))
        assert len(user_data) == 2048, f"Sector {sec_abs} must be exactly 2048 bytes"
        user_data[offset : offset + max_bytes] = encoded
        assert len(user_data) == 2048, f"Sector {sec_abs} modified buffer must be exactly 2048 bytes"
        cd_mode1.write_user_sector(f, sec_abs, bytes(user_data))
        print(f"Patched system message '{entry['id']}' in Sector {sec_abs} (offset {offset}, {len(encoded)} bytes)")

def patch_credits(f):
    cred_path = os.path.join(REPO_ROOT, "translation", "en", "credits.json")
    if not os.path.exists(cred_path):
        print(f"Skipping credits: {cred_path} not found")
        return

    with open(cred_path, "r", encoding="utf-8") as jf:
        data = json.load(jf)

    sec_abs = 32085
    offset_in_sec = 0x00B8

    # Format credits string in English
    entries = data.get("credits_entries", [])
    lines = []
    for e in entries:
        lines.append(f"{e['role_en']} : {e['actor_en']}")
    
    full_credits_text = "   ".join(lines)
    encoded = to_fullwidth_sjis(full_credits_text)
    
    max_len = 1350
    assert max_len % 2 == 0, f"max_len must be even: {max_len}"
    if len(encoded) > max_len:
        encoded = encoded[: (max_len // 2) * 2]
    else:
        encoded = encoded.ljust(max_len, b"\x00")

    user_data = bytearray(cd_mode1.read_user_sector(f, sec_abs))
    assert len(user_data) == 2048, f"Sector {sec_abs} must be exactly 2048 bytes"
    user_data[offset_in_sec : offset_in_sec + len(encoded)] = encoded
    assert len(user_data) == 2048, f"Sector {sec_abs} modified buffer must be exactly 2048 bytes"
    cd_mode1.write_user_sector(f, sec_abs, bytes(user_data))
    print(f"Patched end credits in Sector {sec_abs} at offset 0x{offset_in_sec:04X} ({len(encoded)} bytes)")

def main():
    if not os.path.exists(TARGET_TRACK2):
        print(f"Target track not found at {TARGET_TRACK2}. Run tools/build_cd.py first.", file=sys.stderr)
        sys.exit(1)

    print(f"Applying English system message patches to: {TARGET_TRACK2}")
    with open(TARGET_TRACK2, "r+b") as f:
        patch_system_messages(f)
    print("System messages successfully patched with recomputed Mode 1 EDC!")

if __name__ == "__main__":
    main()
