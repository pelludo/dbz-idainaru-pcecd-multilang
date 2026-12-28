"""
track16_packer.py - Track 02 Expansion (+4,500 sectors = +01:00:00 exact) with full
Yellow Book Mode 1 Reed-Solomon P/Q ECC + Sorted LBA Dispatch Table + Single Legal BPS1 patch.
100% isolated from tools/ monolingual scripts.
"""

from dataclasses import dataclass
import os
import struct
import sys
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import cd_mode1
from multi6.config_multi6 import (
    CD_BASE_OFFSET,
    M6_BASE_ABS_SEC,
    M6_OPTIONS_NUM_SECS,
    M6_PAYLOADS_START,
    MULTI6_LANGS,
    MULTI6_VERSION,
    RES_FONT_EXT_ADDR,
    RES_FONT_EXT_LEN,
    TRACK01_SECTORS,
    TRACK02_MULTI_SECTORS,
    TRACK02_ORIG_SECTORS,
)

SYNC_PATTERN = cd_mode1.SYNC_PATTERN
SECTOR_SIZE_RAW = 2352
SECTOR_SIZE_USER = 2048

# Shared Yellow Book CD-ROM Mode 1 Reed-Solomon ECC (P-parity 172 B + Q-parity 104 B)
compute_mode1_ecc = cd_mode1.compute_mode1_ecc


def make_mode1_sector_full_ecc(phys_lba: int, user_data: bytes) -> bytes:
    """Encodes a full 2,352-byte Yellow Book Mode 1 sector with exact MSF, 32-bit EDC & P/Q ECC."""
    if len(user_data) != SECTOR_SIZE_USER:
        raise ValueError(f"Expected {SECTOR_SIZE_USER} bytes, got {len(user_data)}")
    m, s, fr = cd_mode1.lba_to_msf(phys_lba)
    header = bytes([m, s, fr, 0x01])
    head_data = SYNC_PATTERN + header + user_data  # 2064 B
    edc = struct.pack("<I", cd_mode1.compute_edc(head_data))
    raw_2076 = head_data + edc + (b"\x00" * 8)
    ecc = compute_mode1_ecc(raw_2076)
    return raw_2076 + ecc


@dataclass
class PatchRun:
    orig_abs_sec: int   # Track 02 absolute sector (225..44389)
    orig_rel_lba: int   # orig_abs_sec - CD_BASE_OFFSET
    count: int          # Number of contiguous sectors (1..255)
    m6_base_idx: int    # Relative sector index from M6_BASE_ABS_SEC for LANG_ID=1


def is_cutscene_loader_only_diff(sector_variants: list[bytes]) -> bool:
    """Returns True if a sector differs across languages ONLY in the 1-2 byte $F8/$F9 loader length."""
    diffs = [i for i in range(SECTOR_SIZE_USER) if len({v[i] for v in sector_variants}) > 1]
    if not diffs or len(diffs) > 2:
        return False
    d0 = diffs[0]
    base = sector_variants[0]
    return d0 + 2 < SECTOR_SIZE_USER and base[d0 + 1 : d0 + 3] in (b"\x85\xf8", b"\x85\xf9")


def collect_diff_runs(
    langs: list[str],
    track2_paths: dict[str, str],
) -> tuple[list[PatchRun], dict[int, list[bytes]], bytes]:
    """
    Scans all 44,390 original Track 02 sectors across the requested languages (langs[0] == 'en').
    Returns (runs, sec_payloads, glyphs_sector).
    """
    assert langs[0] == "en", "Base language (LANG_ID=0) must be 'en'"
    files = {l: open(track2_paths[l], "rb") for l in langs}
    try:
        ext_off = RES_FONT_EXT_ADDR - 0x5800  # 0x728
        glyphs_buf = bytearray(SECTOR_SIZE_USER)
        for slot_idx, lang in enumerate(MULTI6_LANGS):
            src_lang = lang if lang in files else "en"
            files[src_lang].seek(230 * SECTOR_SIZE_RAW + 16 + ext_off)
            g = files[src_lang].read(RES_FONT_EXT_LEN)
            assert len(g) == RES_FONT_EXT_LEN
            pos = slot_idx * RES_FONT_EXT_LEN
            glyphs_buf[pos : pos + RES_FONT_EXT_LEN] = g
        meta_str = f"DBZM6{MULTI6_VERSION}".encode("ascii")
        glyphs_buf[0x600 : 0x600 + len(meta_str)] = meta_str
        glyphs_buf[0x610] = len(langs)

        diff_secs: list[int] = []
        sec_payloads: dict[int, list[bytes]] = {}
        for sec in range(CD_BASE_OFFSET, TRACK02_ORIG_SECTORS):
            variants = []
            for l in langs:
                files[l].seek(sec * SECTOR_SIZE_RAW + 16)
                variants.append(files[l].read(SECTOR_SIZE_USER))
            if len(set(variants)) <= 1:
                continue
            if sec == 230:
                continue
            if is_cutscene_loader_only_diff(variants):
                continue
            diff_secs.append(sec)
            sec_payloads[sec] = variants[1:]

        runs: list[PatchRun] = []
        m6_cursor = M6_PAYLOADS_START
        num_extra = len(langs) - 1
        i = 0
        while i < len(diff_secs):
            start_s = diff_secs[i]
            j = i + 1
            while j < len(diff_secs) and diff_secs[j] == diff_secs[j - 1] + 1 and (j - i) < 255:
                j += 1
            cnt = j - i
            runs.append(
                PatchRun(
                    orig_abs_sec=start_s,
                    orig_rel_lba=start_s - CD_BASE_OFFSET,
                    count=cnt,
                    m6_base_idx=m6_cursor,
                )
            )
            m6_cursor += cnt * num_extra
            i = j

        return runs, sec_payloads, bytes(glyphs_buf)
    finally:
        for f in files.values():
            f.close()


def serialize_patch_table(runs: list[PatchRun]) -> bytes:
    """Serializes sorted LBA Patch Table (5 B/entry + $FFFF sentinel)."""
    out = bytearray()
    for r in runs:
        assert 0 <= r.orig_rel_lba <= 0xFFFF
        assert 1 <= r.count <= 0xFF
        assert 0 <= r.m6_base_idx <= 0xFFFF
        out.extend(struct.pack("<HBH", r.orig_rel_lba, r.count, r.m6_base_idx))
    out.extend(b"\xFF\xFF")
    return bytes(out)


def append_expansion_to_track02(
    track02_path: str | Path,
    dispatcher_sector: bytes,
    glyphs_sector: bytes,
    options_menu_blob: bytes,
    runs: list[PatchRun],
    sec_payloads: dict[int, list[bytes]],
    num_langs: int,
) -> tuple[int, dict[int, int]]:
    """
    Appends exactly TRACK02_EXPAND_SECTORS (4,500 = +01:00:00) full-ECC Mode 1 sectors
    onto track02_path (growing it from 44,390 to 48,890 sectors).
    Returns (used_data_sectors, origin_map) where origin_map maps appended Track 02
    abs_sec -> originating Track 02 abs_sec (for legal BPS1 SourceCopy).
    """
    assert os.path.getsize(track02_path) == TRACK02_ORIG_SECTORS * SECTOR_SIZE_RAW
    assert len(dispatcher_sector) == SECTOR_SIZE_USER
    assert len(glyphs_sector) == SECTOR_SIZE_USER
    assert len(options_menu_blob) == M6_OPTIONS_NUM_SECS * SECTOR_SIZE_USER

    num_extra = num_langs - 1
    data_sectors: list[bytes] = []
    origin_map: dict[int, int] = {}

    data_sectors.append(dispatcher_sector)  # M6_BASE + 0
    data_sectors.append(glyphs_sector)      # M6_BASE + 1
    for k in range(M6_OPTIONS_NUM_SECS):    # M6_BASE + 2..5
        data_sectors.append(options_menu_blob[k * SECTOR_SIZE_USER : (k + 1) * SECTOR_SIZE_USER])

    for r in runs:
        assert len(data_sectors) == r.m6_base_idx
        for lang_off in range(num_extra):
            for k in range(r.count):
                abs_s = r.orig_abs_sec + k
                dst_abs_sec = M6_BASE_ABS_SEC + len(data_sectors)
                origin_map[dst_abs_sec] = abs_s
                data_sectors.append(sec_payloads[abs_s][lang_off])

    pre_pad_count = M6_BASE_ABS_SEC - TRACK02_ORIG_SECTORS  # 44513 - 44390 = 123
    post_pad_count = TRACK02_MULTI_SECTORS - (M6_BASE_ABS_SEC + len(data_sectors))
    assert post_pad_count >= 0, (
        f"Multi-6 payload exceeds 4,500-sector expansion budget by {-post_pad_count} sectors!"
    )

    zero_user = b"\x00" * SECTOR_SIZE_USER
    with open(track02_path, "r+b") as f:
        f.seek(TRACK02_ORIG_SECTORS * SECTOR_SIZE_RAW)
        cur_sec = TRACK02_ORIG_SECTORS
        # 1. Alignment pre-padding (44,390..44,512)
        for _ in range(pre_pad_count):
            f.write(make_mode1_sector_full_ecc(TRACK01_SECTORS + cur_sec, zero_user))
            cur_sec += 1
        # 2. Multi-6 data sectors (44,513..44,513+N-1)
        for user in data_sectors:
            f.write(make_mode1_sector_full_ecc(TRACK01_SECTORS + cur_sec, user))
            cur_sec += 1
        # 3. Trailing zero-padding up to exact 48,890 sectors (+4,500 = +01:00:00)
        for _ in range(post_pad_count):
            f.write(make_mode1_sector_full_ecc(TRACK01_SECTORS + cur_sec, zero_user))
            cur_sec += 1

    assert cur_sec == TRACK02_MULTI_SECTORS
    assert os.path.getsize(track02_path) == TRACK02_MULTI_SECTORS * SECTOR_SIZE_RAW
    return len(data_sectors), origin_map


# ---------------------------------------------------------------------------
# Single Legal BPS1 Encoder (SourceRead + SourceCopy + TargetRead) for Expanded Track 02
# ---------------------------------------------------------------------------
def _encode_vlq(val: int) -> bytes:
    res = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val == 0:
            res.append(0x80 | b)
            break
        res.append(b)
        val -= 1
    return bytes(res)


def _encode_signed_delta(delta: int) -> bytes:
    if delta < 0:
        return _encode_vlq(((-delta) << 1) | 1)
    return _encode_vlq(delta << 1)


def create_bps_expanded_track02(
    src_path: str | Path,
    dst_path: str | Path,
    patch_path: str | Path,
    origin_map: dict[int, int],
    metadata: str = "",
) -> int:
    """
    Creates ONE single 100% legal BPS1 patch from original Track 02 (44,390 secs)
    -> expanded Multi-6 Track 02 (48,890 secs).
    Uses SourceRead (0) on unchanged Track 02 regions, SourceCopy (2) on all original
    bytes inside appended localized sectors, and TargetRead (1) ONLY for translated/new bytes.
    """
    with open(src_path, "rb") as sf:
        src_data = sf.read()
    with open(dst_path, "rb") as df:
        dst_data = df.read()

    src_size = len(src_data)
    dst_size = len(dst_data)
    src_crc = zlib.crc32(src_data) & 0xFFFFFFFF
    dst_crc = zlib.crc32(dst_data) & 0xFFFFFFFF

    patch = bytearray(b"BPS1")
    patch.extend(_encode_vlq(src_size))
    patch.extend(_encode_vlq(dst_size))
    meta_b = metadata.encode("utf-8")
    patch.extend(_encode_vlq(len(meta_b)))
    patch.extend(meta_b)

    src_rel_off = 0
    same_count = 0
    pending_tr = bytearray()

    def flush_same():
        nonlocal same_count
        if same_count > 0:
            patch.extend(_encode_vlq(((same_count - 1) << 2) | 0))  # SourceRead
            same_count = 0

    def flush_tr():
        nonlocal pending_tr
        if pending_tr:
            patch.extend(_encode_vlq(((len(pending_tr) - 1) << 2) | 1))  # TargetRead
            patch.extend(pending_tr)
            pending_tr = bytearray()

    # Part 1: Sectors 0 .. 44,389 (compare directly against src_data via SourceRead / TargetRead)
    for sec in range(TRACK02_ORIG_SECTORS):
        off = sec * SECTOR_SIZE_RAW
        s_raw = src_data[off : off + SECTOR_SIZE_RAW]
        d_raw = dst_data[off : off + SECTOR_SIZE_RAW]
        if s_raw == d_raw:
            flush_tr()
            same_count += SECTOR_SIZE_RAW
        else:
            for sb, db in zip(s_raw, d_raw):
                if sb == db:
                    flush_tr()
                    same_count += 1
                else:
                    flush_same()
                    pending_tr.append(db)

    flush_same()
    flush_tr()

    # Part 2: Appended sectors 44,390 .. 48,889 (SourceCopy against originating Track 02 sector!)
    for sec in range(TRACK02_ORIG_SECTORS, TRACK02_MULTI_SECTORS):
        d_start = sec * SECTOR_SIZE_RAW
        d_raw = dst_data[d_start : d_start + SECTOR_SIZE_RAW]
        orig_sec = origin_map.get(sec)
        if orig_sec is None:
            pending_tr.extend(d_raw)
            continue

        # 16 B sync+header -> TargetRead
        pending_tr.extend(d_raw[:16])

        # 2048 B user payload -> SourceCopy for matching runs >= 8 B
        s_user_base = orig_sec * SECTOR_SIZE_RAW + 16
        s_user = src_data[s_user_base : s_user_base + SECTOR_SIZE_USER]
        d_user = d_raw[16 : 16 + SECTOR_SIZE_USER]
        i = 0
        while i < SECTOR_SIZE_USER:
            if s_user[i] == d_user[i]:
                j = i + 1
                while j < SECTOR_SIZE_USER and s_user[j] == d_user[j]:
                    j += 1
                run_len = j - i
                if run_len >= 8:
                    flush_tr()
                    target_src_off = s_user_base + i
                    delta = target_src_off - src_rel_off
                    patch.extend(_encode_vlq(((run_len - 1) << 2) | 2))  # SourceCopy
                    patch.extend(_encode_signed_delta(delta))
                    src_rel_off = target_src_off + run_len
                    i = j
                    continue
            pending_tr.append(d_user[i])
            i += 1

        # 288 B EDC + reserved + ECC -> TargetRead
        pending_tr.extend(d_raw[16 + SECTOR_SIZE_USER :])

    flush_tr()

    patch.extend(struct.pack("<II", src_crc, dst_crc))
    patch_crc = zlib.crc32(patch) & 0xFFFFFFFF
    patch.extend(struct.pack("<I", patch_crc))

    os.makedirs(os.path.dirname(str(patch_path)), exist_ok=True)
    with open(patch_path, "wb") as pf:
        pf.write(patch)

    verify_bps_patch(src_data, bytes(patch), dst_data)
    return len(patch)


def verify_bps_patch(src_data: bytes, patch_data: bytes, expected_dst: bytes) -> None:
    """Standard BPS1 decoder verifying exact byte-for-byte reconstruction and all 3 CRC-32s."""
    assert patch_data[:4] == b"BPS1", "Invalid BPS1 magic"
    s_crc, d_crc, p_crc = struct.unpack("<III", patch_data[-12:])
    assert p_crc == (zlib.crc32(patch_data[:-4]) & 0xFFFFFFFF), "BPS patch CRC mismatch"
    assert s_crc == (zlib.crc32(src_data) & 0xFFFFFFFF), "BPS source CRC mismatch"

    pos = 4

    def read_vlq() -> int:
        nonlocal pos
        data = 0
        shift = 1
        while True:
            x = patch_data[pos]
            pos += 1
            data += (x & 0x7F) * shift
            if x & 0x80:
                return data
            shift <<= 7
            data += shift

    src_size = read_vlq()
    dst_size = read_vlq()
    meta_len = read_vlq()
    pos += meta_len
    assert src_size == len(src_data)
    assert dst_size == len(expected_dst)

    out = bytearray()
    src_rel = 0
    dst_rel = 0
    end_pos = len(patch_data) - 12

    while pos < end_pos:
        cmd = read_vlq()
        action = cmd & 3
        length = (cmd >> 2) + 1
        if action == 0:
            out.extend(src_data[len(out) : len(out) + length])
        elif action == 1:
            out.extend(patch_data[pos : pos + length])
            pos += length
        elif action == 2:
            d = read_vlq()
            src_rel += -(d >> 1) if (d & 1) else (d >> 1)
            out.extend(src_data[src_rel : src_rel + length])
            src_rel += length
        elif action == 3:
            d = read_vlq()
            dst_rel += -(d >> 1) if (d & 1) else (d >> 1)
            for _ in range(length):
                out.append(out[dst_rel])
                dst_rel += 1

    assert len(out) == dst_size, f"Decoded size {len(out)} != {dst_size}"
    assert bytes(out) == expected_dst, "BPS decoded output mismatch!"
    assert d_crc == (zlib.crc32(out) & 0xFFFFFFFF), "BPS target CRC mismatch"
