"""
verify_multi6.py - Automated post-build verification suite for Expanded Track 02 Multi-6 ISOs.
Verifies:
  1. Exact Track 02 size (48,890 secs = 44,390 + 4,500 = +01:00:00) & standard 15-track Redump CUE
  2. Mode 1 EDC on ALL modified original Track 02 sectors + FULL EDC/MSF/Reed-Solomon P/Q ECC
     (276/276 B) on ALL 4,500 appended sectors
  3. Dispatch Table invariants (sorted, disjoint, expansion bounds, "M6" signature)
  4. Byte-exact payload verification for every language across all 588 x 5 sectors
"""

import os
import struct
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import cd_mode1
from multi6.config_multi6 import (
    DISPATCH_ADDR,
    DISPATCH_SIG_ADDR,
    DISPATCH_SIG_BYTES,
    M6_BASE_ABS_SEC,
    M6_DISPATCHER_SEC,
    M6_GLYPHS_SEC,
    M6_OPTIONS_NUM_SECS,
    M6_OPTIONS_SEC,
    M6_PAYLOADS_START,
    ORIG_TRACK2,
    TRACK01_SECTORS,
    TRACK02_EXPAND_SECTORS,
    TRACK02_MULTI_SECTORS,
    TRACK02_ORIG_SECTORS,
)
from multi6.track16_packer import PatchRun, compute_mode1_ecc

SECTOR_SIZE_RAW = 2352
SECTOR_SIZE_USER = 2048


def verify_track02_and_cue(cue_path: Path, track02_path: Path) -> None:
    """Confirms exact +4,500-sector (+01:00:00) Track 02 size and standard 15-track Redump CUE."""
    expected_sz = TRACK02_MULTI_SECTORS * SECTOR_SIZE_RAW
    actual_sz = os.path.getsize(track02_path)
    assert actual_sz == expected_sz, f"Track 02 size {actual_sz} != {expected_sz} ({TRACK02_MULTI_SECTORS} secs)"

    cue_text = cue_path.read_text(encoding="utf-8")
    assert "TRACK 16" not in cue_text, "Unexpected TRACK 16 in 15-track Redump CUE!"
    for t in range(1, 16):
        assert f"TRACK {t:02d} " in cue_text, f"Missing TRACK {t:02d} in CUE!"
    assert "INDEX 01 00:03:00" in cue_text and "INDEX 01 00:02:00" in cue_text
    print(
        f"  [PASS] Disc layout: Track 02 = {TRACK02_MULTI_SECTORS} sectors "
        f"(+{TRACK02_EXPAND_SECTORS} = +01:00:00 exact), standard 15-track Redump CUE"
    )


def verify_mode1_edc_and_ecc(track02_path: Path) -> None:
    """
    Validates Mode 1 EDC on all modified original sectors (0..44,389) AND
    validates Sync + MSF + 32-bit EDC + FULL 276-byte Reed-Solomon P/Q ECC on ALL 4,500 appended sectors!
    """
    mod_orig = 0
    with open(ORIG_TRACK2, "rb") as f1, open(track02_path, "rb") as f2:
        for sec in range(TRACK02_ORIG_SECTORS):
            b1 = f1.read(SECTOR_SIZE_RAW)
            b2 = f2.read(SECTOR_SIZE_RAW)
            if b1 != b2:
                cd_mode1.verify_mode1_sector(b2)
                mod_orig += 1

        # Verify ALL 4,500 appended sectors: Sync, MSF, EDC, and FULL P/Q ECC!
        for sec in range(TRACK02_ORIG_SECTORS, TRACK02_MULTI_SECTORS):
            raw = f2.read(SECTOR_SIZE_RAW)
            assert len(raw) == SECTOR_SIZE_RAW
            assert raw[:12] == cd_mode1.SYNC_PATTERN, f"Bad sync on appended sector {sec}"
            m, s, fr = cd_mode1.lba_to_msf(TRACK01_SECTORS + sec)
            assert raw[12:16] == bytes([m, s, fr, 0x01]), f"Bad MSF header on appended sector {sec}"
            stored_edc = struct.unpack("<I", raw[2064:2068])[0]
            calc_edc = cd_mode1.compute_edc(raw[:2064])
            assert stored_edc == calc_edc, f"EDC mismatch on appended sector {sec}!"
            calc_ecc = compute_mode1_ecc(raw[:2076])
            assert raw[2076:2352] == calc_ecc, f"Reed-Solomon P/Q ECC mismatch on appended sector {sec}!"

    print(
        f"  [PASS] Mode 1 EDC/ECC/MSF: {mod_orig} modified orig sectors (EDC + full 276B P/Q ECC) + "
        f"ALL {TRACK02_EXPAND_SECTORS} appended sectors (MSF + EDC + full 276B P/Q ECC) 100% valid"
    )


def verify_dispatch_table_and_payloads(
    track02_path: Path,
    runs: list[PatchRun],
    langs: list[str],
    mono_track2_paths: dict[str, str],
) -> None:
    """Verifies dispatch table sorting, non-overlap, bounds, 'M6' sig, and exact payload bytes."""
    max_m6_idx = TRACK02_MULTI_SECTORS - M6_BASE_ABS_SEC

    with open(track02_path, "rb") as f2:
        sec0 = cd_mode1.read_user_sector(f2, M6_BASE_ABS_SEC + M6_DISPATCHER_SEC)
        sig_off = DISPATCH_SIG_ADDR - DISPATCH_ADDR
        assert (sec0[sig_off], sec0[sig_off + 1]) == DISPATCH_SIG_BYTES, "Missing 'M6' signature in M6_BASE+0!"

        prev_end = -1
        used_idx: set[int] = {M6_DISPATCHER_SEC, M6_GLYPHS_SEC}
        for k in range(M6_OPTIONS_NUM_SECS):
            used_idx.add(M6_OPTIONS_SEC + k)

        mono_files = {l: open(mono_track2_paths[l], "rb") for l in langs[1:]}
        try:
            checked = 0
            for r in runs:
                assert r.orig_rel_lba >= prev_end, f"Unsorted/overlapping run at rel_lba={r.orig_rel_lba}"
                prev_end = r.orig_rel_lba + r.count
                for l_idx, lang in enumerate(langs[1:]):
                    for k in range(r.count):
                        m6_idx = r.m6_base_idx + l_idx * r.count + k
                        assert M6_PAYLOADS_START <= m6_idx < max_m6_idx, (
                            f"Expansion index out of bounds: {m6_idx} >= {max_m6_idx}"
                        )
                        assert m6_idx not in used_idx, f"Expansion sector collision at {m6_idx}!"
                        used_idx.add(m6_idx)

                        got = cd_mode1.read_user_sector(f2, M6_BASE_ABS_SEC + m6_idx)
                        mono_files[lang].seek((r.orig_abs_sec + k) * SECTOR_SIZE_RAW + 16)
                        exp = mono_files[lang].read(SECTOR_SIZE_USER)
                        assert got == exp, (
                            f"Payload mismatch: lang={lang} orig_sec={r.orig_abs_sec+k} dst_sec={M6_BASE_ABS_SEC+m6_idx}"
                        )
                        checked += 1
        finally:
            for mf in mono_files.values():
                mf.close()

    print(
        f"  [PASS] Dispatch Table & Payloads: {len(runs)} sorted non-overlapping runs, "
        f"{checked} localized sectors verified byte-for-byte across {langs}"
    )


def run_all_checks(
    cue_path: Path,
    track02_path: Path,
    runs: list[PatchRun],
    langs: list[str],
    mono_track2_paths: dict[str, str],
) -> None:
    print("\n=== Multi-6 Automated Verification Suite (Expanded Track 02) ===")
    verify_track02_and_cue(cue_path, track02_path)
    verify_mode1_edc_and_ecc(track02_path)
    verify_dispatch_table_and_payloads(track02_path, runs, langs, mono_track2_paths)
    print("ALL MULTI-6 AUTOMATED CHECKS PASSED!")
