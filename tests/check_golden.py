#!/usr/bin/env python3
"""
check_golden.py - Rebuilds English v1.0 and verifies SHA-256 & CRC32 against tests/golden.json.
Must be run after every task to ensure bit-identical reproduction.
"""

import argparse
import hashlib
import json
import os
import sys
import zlib

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLDEN_PATH = os.path.join(REPO_ROOT, "tests", "golden.json")

def hash_file(path):
    h = hashlib.sha256()
    crc = 0
    size = 0
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
            crc = zlib.crc32(chunk, crc)
            size += len(chunk)
    return {
        "size": size,
        "sha256": h.hexdigest(),
        "crc32": f"0x{crc & 0xFFFFFFFF:08X}"
    }

def main():
    parser = argparse.ArgumentParser(description="Check build against golden hashes")
    parser.add_argument("--no-rebuild", action="store_true", help="Skip rebuilding before checking hashes")
    args = parser.parse_args()

    if not os.path.exists(GOLDEN_PATH):
        print(f"ERROR: Golden reference file not found at {GOLDEN_PATH}", file=sys.stderr)
        sys.exit(1)

    with open(GOLDEN_PATH, "r", encoding="utf-8") as f:
        golden = json.load(f)

    if not args.no_rebuild:
        print("Rebuilding English v1.0...")
        sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))
        import build_english_v3
        build_english_v3.main()

    mismatches = []
    for key, spec in golden.items():
        rel_path = spec["path"]
        abs_path = os.path.join(REPO_ROOT, rel_path)
        if not os.path.exists(abs_path):
            mismatches.append(f"Missing file: {rel_path}")
            continue

        actual = hash_file(abs_path)
        print(f"\nChecking {key} ({rel_path}):")
        print(f"  Expected: SHA256={spec['sha256']} CRC32={spec['crc32']} Size={spec['size']}")
        print(f"  Actual:   SHA256={actual['sha256']} CRC32={actual['crc32']} Size={actual['size']}")

        if actual["sha256"] != spec["sha256"] or actual["crc32"] != spec["crc32"] or actual["size"] != spec["size"]:
            mismatches.append(f"Mismatch in {key} ({rel_path})")
        else:
            print("  -> MATCH!")

    if mismatches:
        print("\nFAILED: Golden check detected deviations:", file=sys.stderr)
        for m in mismatches:
            print(f"  - {m}", file=sys.stderr)
        sys.exit(1)

    print("\nSUCCESS: All files match golden reference!")

if __name__ == "__main__":
    main()
