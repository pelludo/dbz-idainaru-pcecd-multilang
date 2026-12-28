#!/usr/bin/env python3
"""
trace_ram_range.py - Static analyzer and emulator trace guide for PC Engine RAM writes.
Scans cutscene modules and resident sectors on Track 02 for any HuC6280 instructions
writing to the specified memory range (default: $3550..$3FFF).

Also provides reference debugger commands for live emulator write-break tracing (Mednafen / Ares).
"""

import os
import sys
import argparse

sys.path.insert(0, os.path.dirname(__file__))
from config import TARGET_TRACK2, load_scenes
import cd_mode1

WRITE_OPCODES_ABS = {
    0x8D: "STA", 0x8E: "STX", 0x8C: "STY", 0x9C: "STZ",
    0x0E: "ASL", 0x4E: "LSR", 0x2E: "ROL", 0x6E: "ROR",
    0xEE: "INC", 0xCE: "DEC", 0x1C: "TRB", 0x0C: "TSB",
}

WRITE_OPCODES_ABX = {
    0x9D: "STA", 0x9E: "STZ",
    0x1E: "ASL", 0x5E: "LSR", 0x3E: "ROL", 0x7E: "ROR",
    0xFE: "INC", 0xDE: "DEC",
}

WRITE_OPCODES_ABY = {
    0x99: "STA",
}

BLOCK_TRANSFER_OPS = {
    0x73: "TII", 0xC3: "TDD", 0xD3: "TIN", 0xE3: "TIA", 0xF3: "TAI",
}


def scan_bytecode_writes(data: bytes, base_addr: int, start_range: int = 0x3550, end_range: int = 0x3FFF) -> list[dict]:
    """
    Scans a memory buffer for HuC6280 write instructions targeting [start_range, end_range].
    """
    results = []
    n = len(data)
    pc = 0

    while pc < n - 2:
        op = data[pc]

        if op in WRITE_OPCODES_ABS:
            target = data[pc + 1] | (data[pc + 2] << 8)
            if start_range <= target <= end_range:
                results.append({
                    "pc": base_addr + pc,
                    "op": WRITE_OPCODES_ABS[op],
                    "mode": "abs",
                    "target": target,
                    "target_end": target,
                })
            pc += 3
            continue

        if op in WRITE_OPCODES_ABX:
            target = data[pc + 1] | (data[pc + 2] << 8)
            # Indexed writes can touch [target, target + 255]
            if not (target + 255 < start_range or target > end_range):
                results.append({
                    "pc": base_addr + pc,
                    "op": WRITE_OPCODES_ABX[op],
                    "mode": "abx",
                    "target": target,
                    "target_end": min(end_range, target + 255),
                })
            pc += 3
            continue

        if op in WRITE_OPCODES_ABY:
            target = data[pc + 1] | (data[pc + 2] << 8)
            if not (target + 255 < start_range or target > end_range):
                results.append({
                    "pc": base_addr + pc,
                    "op": WRITE_OPCODES_ABY[op],
                    "mode": "aby",
                    "target": target,
                    "target_end": min(end_range, target + 255),
                })
            pc += 3
            continue

        if op in BLOCK_TRANSFER_OPS and pc + 6 < n:
            dst = data[pc + 3] | (data[pc + 4] << 8)
            cnt = data[pc + 5] | (data[pc + 6] << 8)
            dst_end = dst + cnt - 1
            if not (dst_end < start_range or dst > end_range):
                results.append({
                    "pc": base_addr + pc,
                    "op": BLOCK_TRANSFER_OPS[op],
                    "mode": "blk",
                    "target": dst,
                    "target_end": dst_end,
                })
            pc += 7
            continue

        pc += 1

    return results


def audit_disc_image(image_path: str, start_range: int = 0x3550, end_range: int = 0x3FFF):
    """
    Audits resident code sectors and known cutscene modules on the given disc image.
    """
    print(f"Scanning {image_path} for RAM writes to ${start_range:04X}..${end_range:04X}...")
    scenes = load_scenes()

    with open(image_path, "rb") as f:
        # 1. Audit Resident Sectors 227 ($4000..$47FF) & 230 ($5800..$5FFF)
        for sec, base in [(227, 0x4000), (230, 0x5800)]:
            data = cd_mode1.read_user_sector(f, sec)
            hits = scan_bytecode_writes(data, base, start_range, end_range)
            print(f"\n[Resident Sector {sec} (${base:04X}..${base+0x7FF:04X})]: {len(hits)} writes found")
            for h in hits:
                print(f"  ${h['pc']:04X}: {h['op']:<4s} target=${h['target']:04X} (mode: {h['mode']})")

        # 2. Audit Subtitled Cutscene Modules (Bank 0)
        for sc in scenes:
            sec = sc["abs_sec"]
            b0 = bytearray()
            for i in range(4):
                b0.extend(cd_mode1.read_user_sector(f, sec + i))
            hits = scan_bytecode_writes(bytes(b0), 0x6000, start_range, end_range)
            print(f"\n[Cutscene '{sc['name']}' (Sector {sec}, $6000..$7FFF)]: {len(hits)} writes found")
            for h in hits:
                print(f"  ${h['pc']:04X}: {h['op']:<4s} target=${h['target']:04X} (mode: {h['mode']})")

    print("\n" + "=" * 80)
    print("LIVE EMULATOR TRACE INSTRUCTIONS:")
    print("  Mednafen debugger:  wbreak 0x3550 0x3FFF w")
    print("  Ares debugger:      Set Memory Breakpoint on Range $3550..$3FFF (Type: Write)")
    print("=" * 80)


def main():
    parser = argparse.ArgumentParser(description="Scan Track 02 for RAM writes in given range")
    parser.add_argument("--image", default=TARGET_TRACK2, help="Path to Track 02 bin")
    parser.add_argument("--start", type=lambda x: int(x, 0), default=0x3545, help="Start address (default: 0x3545)")
    parser.add_argument("--end", type=lambda x: int(x, 0), default=0x3FFF, help="End address (default: 0x3FFF)")
    args = parser.parse_args()

    audit_disc_image(args.image, args.start, args.end)


if __name__ == "__main__":
    main()
