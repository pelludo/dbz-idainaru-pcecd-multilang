#!/usr/bin/env python3
"""
scan_all_texts.py - Scans all extracted scenes and boot code for valid Shift-JIS strings.
Filters out binary noise and outputs a consolidated catalog of in-game text.
"""

import glob
import json
import os

def check_lead_byte_alignment(b: bytes) -> bool:
    """Checks that multi-byte Shift-JIS lead bytes are properly paired with valid trail bytes."""
    idx = 0
    n = len(b)
    while idx < n:
        byte = b[idx]
        if (0x81 <= byte <= 0x9F) or (0xE0 <= byte <= 0xFC):
            if idx + 1 >= n:
                return False
            trail = b[idx + 1]
            if not ((0x40 <= trail <= 0x7E) or (0x80 <= trail <= 0xFC)):
                return False
            idx += 2
        elif (0x20 <= byte <= 0x7E) or (0xA1 <= byte <= 0xDF):
            idx += 1
        else:
            return False
    return True

def is_hiragana(c: str) -> bool:
    return "\u3040" <= c <= "\u309F"

def is_katakana(c: str) -> bool:
    return "\u30A0" <= c <= "\u30FF"

def is_jis_level1_kanji(c: str) -> bool:
    """Checks if character is in JIS X 0208 Level 1 kanji ($889F..$9872)."""
    if "\u4e00" <= c <= "\u9fff":
        try:
            b = c.encode("shift_jis")
            if len(b) == 2:
                val = (b[0] << 8) | b[1]
                return 0x889F <= val <= 0x9872
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return False

COMMON_PUNCT = set("・ー〜「」（）！？：、。 　!?():-.,/\"")

def _try_decode_candidate(curr_bytes: bytes, curr_start: int, min_chars: int = 3, ratio: float = 0.5):
    """
    Attempts to decode a candidate byte buffer as a valid Shift-JIS string with
    proper lead-byte alignment and sufficient kana/kanji density.
    """
    if len(curr_bytes) < min_chars * 2:
        return None
    if not check_lead_byte_alignment(curr_bytes):
        return None
    try:
        s = curr_bytes.decode("shift_jis")
    except UnicodeDecodeError:
        return None

    stripped = s.strip()
    if len(stripped) < min_chars:
        return None

    kana_kanji = sum(1 for c in stripped if is_hiragana(c) or is_katakana(c) or is_jis_level1_kanji(c))
    allowed = sum(1 for c in stripped if is_hiragana(c) or is_katakana(c) or is_jis_level1_kanji(c) or c in COMMON_PUNCT)
    if kana_kanji >= 2 and (kana_kanji / len(stripped)) >= ratio and (allowed / len(stripped)) >= 0.7:
        return (curr_start, len(curr_bytes), stripped)
    return None

def extract_valid_strings(data: bytes, min_chars: int = 3, ratio: float = 0.5) -> list[tuple[int, int, str]]:
    """
    Scans a binary buffer and extracts valid Shift-JIS strings, flushing remaining bytes at EOF.
    """
    res = []
    i = 0
    curr_bytes = bytearray()
    curr_start = 0

    while i < len(data):
        b = data[i]
        if b == 0 or not (b >= 0x20 and b != 0x7F and b != 0xFF):
            if curr_bytes:
                item = _try_decode_candidate(bytes(curr_bytes), curr_start, min_chars, ratio)
                if item:
                    res.append(item)
            curr_bytes = bytearray()
            curr_start = i + 1
        else:
            curr_bytes.append(b)
        i += 1

    # Flush any pending candidate string at EOF
    if curr_bytes:
        item = _try_decode_candidate(bytes(curr_bytes), curr_start, min_chars, ratio)
        if item:
            res.append(item)

    return res

def main():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    scenes = sorted(glob.glob(os.path.join(repo_root, "extracted", "scenes", "*.bin")))
    all_scenes_texts = {}
    total_strings = 0

    # Scan boot code
    boot_file = os.path.join(repo_root, "extracted", "boot_code_sec225_246.bin")
    if os.path.exists(boot_file):
        with open(boot_file, "rb") as bf:
            b_data = bf.read()
        b_strings = extract_valid_strings(b_data, min_chars=3)
        all_scenes_texts["boot_code"] = [
            {"offset": f"0x{off:04X}", "length": length, "original_jp": text}
            for off, length, text in b_strings
        ]
        total_strings += len(b_strings)
        print(f"Boot code: {len(b_strings)} strings found")

    # Scan scenes
    for sc in scenes:
        base = os.path.basename(sc)
        with open(sc, "rb") as sf:
            s_data = sf.read()
        s_strings = extract_valid_strings(s_data, min_chars=3)
        if s_strings:
            all_scenes_texts[base] = [
                {"offset": f"0x{off:04X}", "length": length, "original_jp": text}
                for off, length, text in s_strings
            ]
            total_strings += len(s_strings)
            print(f"{base}: {len(s_strings)} strings found")

    out_path = os.path.join(repo_root, "translation", "en", "extracted_strings_catalog.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as out_f:
        json.dump(all_scenes_texts, out_f, indent=2, ensure_ascii=False)

    print(f"\nTotal valid Japanese strings cataloged: {total_strings}")
    print(f"Catalog saved to {out_path}")

if __name__ == "__main__":
    main()
