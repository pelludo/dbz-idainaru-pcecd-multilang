#!/usr/bin/env python3
"""
patch_chapters_and_menus.py - Injects all 48 chapter, battle, and menu entries in English
into Sector 236 and Sector 237 of build/Dragon Ball Z (English) (Track 02).bin.
Recalculates Mode 1 EDC checksums.
"""

import os
import sys
import json

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
import cd_mode1

TARGET_TRACK2 = "build/Dragon Ball Z (English) (Track 02).bin"
JSON_PATH = "translation/en/chapter_and_menus.json"

def to_fullwidth_sjis(text: str) -> bytes:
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
        elif c == "<":
            res.extend(b"\x81\x83")
        elif c == ">":
            res.extend(b"\x81\x84")
        elif c == "#":
            res.extend(b"\x81\x94")
        elif c == "(":
            res.extend(b"\x81\x69")
        elif c == ")":
            res.extend(b"\x81\x6A")
        elif c == "-":
            res.extend(b"\x81\x7C")
        elif c == ":":
            res.extend(b"\x81\x46")
        elif c == "!":
            res.extend(b"\x81\x49")
        elif c == ".":
            res.extend(b"\x81\x44")
        elif c == ",":
            res.extend(b"\x81\x43")
        elif c == "/":
            res.extend(b"\x81\x5E")
        else:
            res.extend(b"\x81\x40")
    return bytes(res)

def patch():
    if not os.path.exists(TARGET_TRACK2):
        print(f"Target track not found at {TARGET_TRACK2}. Run tools/build_cd.py first.")
        return

    with open(JSON_PATH, "r", encoding="utf-8") as jf:
        data = json.load(jf)

    entries = data.get("chapter_and_menus", [])
    print(f"Applying {len(entries)} chapter/menu translations...")

    with open(TARGET_TRACK2, "r+b") as f:
        # Read sectors 236 and 237 as a continuous 4096-byte memory buffer ($8800-$97FF)
        sec236_user = cd_mode1.read_user_sector(f, 236)
        sec237_user = cd_mode1.read_user_sector(f, 237)
        combined = bytearray(sec236_user + sec237_user)

        for e in entries:
            addr = int(e["ptr_addr"], 16)
            buf_offset = addr - 0x8800
            max_bytes = e["max_bytes"]
            en_text = e["english"]

            encoded = to_fullwidth_sjis(en_text)
            if len(encoded) > max_bytes:
                encoded = encoded[:max_bytes]
            elif len(encoded) < max_bytes:
                encoded = encoded + (b"\x81\x40" * ((max_bytes - len(encoded)) // 2))

            combined[buf_offset : buf_offset + max_bytes] = encoded
            print(f"  [Addr 0x{addr:04X} | Sec {236 if addr < 0x9000 else 237}] {e['index']:02d}: {en_text.strip()}")

        # Write patched sectors back with recalculated EDC
        cd_mode1.write_user_sector(f, 236, bytes(combined[0:2048]))
        print("Sector 236 written and EDC recalculated.")
        cd_mode1.write_user_sector(f, 237, bytes(combined[2048:4096]))
        print("Sector 237 written and EDC recalculated.")

    print("\nAll 48 chapters and menus successfully patched into build CD image!")

if __name__ == "__main__":
    patch()
