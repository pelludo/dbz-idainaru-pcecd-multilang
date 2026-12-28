"""
cd_mode1.py - Utilities for manipulating CD-ROM Mode 1 / 2352 sectors.
Designed for PC Engine Super CD-ROM² translation and romhacking.
"""

import struct

SECTOR_SIZE_RAW = 2352
SECTOR_SIZE_USER = 2048
SYNC_PATTERN = b"\x00\xFF\xFF\xFF\xFF\xFF\xFF\xFF\xFF\xFF\xFF\x00"

def compute_edc(data: bytes) -> int:
    """
    Computes standard CD-ROM EDC (CRC-32) over the given data (Header + User Data, 2064 bytes).
    Polynomial: x^32 + x^31 + x^16 + x^15 + x^4 + x^3 + x + 1 (reflected 0xD8018001).
    """
    edc = 0
    for b in data:
        edc ^= b
        for _ in range(8):
            if edc & 1:
                edc = (edc >> 1) ^ 0xD8018001
            else:
                edc >>= 1
    return edc & 0xFFFFFFFF

def lba_to_msf(lba: int):
    """
    Converts LBA (0-based) to Min, Sec, Frame (BCD).
    CDs have a 2-second pregap offset (150 sectors).
    """
    pos = lba + 150
    m = pos // (60 * 75)
    pos %= (60 * 75)
    s = pos // 75
    f = pos % 75
    
    # BCD encode
    m_bcd = ((m // 10) << 4) | (m % 10)
    s_bcd = ((s // 10) << 4) | (s % 10)
    f_bcd = ((f // 10) << 4) | (f % 10)
    return m_bcd, s_bcd, f_bcd

def read_user_sector(f, sector_idx: int) -> bytes:
    """
    Reads the 2048-byte user data from sector sector_idx of a Mode 1 / 2352 image.
    """
    f.seek(sector_idx * SECTOR_SIZE_RAW + 16)
    return f.read(SECTOR_SIZE_USER)

def read_user_sectors(f, start_sector: int, num_sectors: int) -> bytes:
    """
    Reads num_sectors contiguous user data sectors starting at start_sector.
    """
    buf = bytearray()
    for s in range(start_sector, start_sector + num_sectors):
        buf.extend(read_user_sector(f, s))
    return bytes(buf)

# ---------------------------------------------------------------------------
# Yellow Book CD-ROM Mode 1 Reed-Solomon ECC (P-parity 172 B + Q-parity 104 B)
# Verified bit-for-bit against untouched original FABT Track 02 sectors.
# ---------------------------------------------------------------------------
_ECC_F_LUT = [0] * 256
_ECC_B_LUT = [0] * 256
for _i in range(256):
    _j = (_i << 1) ^ (0x11D if (_i & 0x80) else 0)
    _ECC_F_LUT[_i] = _j & 0xFF
    _ECC_B_LUT[_i ^ _j] = _i


def _ecc_write_pq(src: bytes, major_count: int, minor_count: int, major_mult: int, minor_inc: int) -> bytes:
    size = major_count * minor_count
    out = bytearray(major_count * 2)
    f_lut = _ECC_F_LUT
    b_lut = _ECC_B_LUT
    for major in range(major_count):
        index = (major >> 1) * major_mult + (major & 1)
        ecc_a = 0
        ecc_b = 0
        for _ in range(minor_count):
            temp = src[index]
            index += minor_inc
            if index >= size:
                index -= size
            ecc_a ^= temp
            ecc_b ^= temp
            ecc_a = f_lut[ecc_a]
        ecc_a = b_lut[f_lut[ecc_a] ^ ecc_b]
        out[major] = ecc_a
        out[major + major_count] = ecc_a ^ ecc_b
    return bytes(out)


def compute_mode1_ecc(raw_2076: bytes) -> bytes:
    """Computes full 276-byte Yellow Book Mode 1 ECC (172 B P-parity + 104 B Q-parity)."""
    if len(raw_2076) != 2076:
        raise ValueError(f"Expected 2076 bytes (sync+header+user+edc+reserved), got {len(raw_2076)}")
    data = raw_2076[12:2076]  # 4 B header + 2048 B user + 4 B EDC + 8 B reserved = 2064 B
    p_par = _ecc_write_pq(data, 86, 24, 2, 86)           # 172 B P-parity
    q_par = _ecc_write_pq(data + p_par, 52, 43, 86, 88)  # 104 B Q-parity
    return p_par + q_par


def verify_mode1_sector(raw_sector: bytes) -> None:
    """
    Validates a full 2,352-byte Yellow Book Mode 1 sector:
    length, sync pattern, mode byte (0x01), 8 reserved zero bytes,
    32-bit EDC, and full 276-byte Reed-Solomon P/Q ECC.
    Raises ValueError on any mismatch.
    """
    if len(raw_sector) != SECTOR_SIZE_RAW:
        raise ValueError(f"Expected {SECTOR_SIZE_RAW}-byte sector, got {len(raw_sector)}")
    if raw_sector[:12] != SYNC_PATTERN:
        raise ValueError("Invalid Mode 1 sync pattern")
    if raw_sector[15] != 0x01:
        raise ValueError(f"Invalid Mode 1 mode byte: 0x{raw_sector[15]:02X}")
    if raw_sector[2068:2076] != b"\x00" * 8:
        raise ValueError(f"Non-zero Mode 1 reserved bytes: {raw_sector[2068:2076].hex()}")
    stored_edc = struct.unpack("<I", raw_sector[2064:2068])[0]
    calc_edc = compute_edc(raw_sector[:2064])
    if stored_edc != calc_edc:
        raise ValueError(f"Mode 1 EDC mismatch: stored=0x{stored_edc:08X} calc=0x{calc_edc:08X}")
    stored_ecc = raw_sector[2076:2352]
    calc_ecc = compute_mode1_ecc(raw_sector[:2076])
    if stored_ecc != calc_ecc:
        raise ValueError("Mode 1 Reed-Solomon P/Q ECC mismatch")


def write_user_sector(f, sector_idx: int, user_data: bytes):
    """
    Writes 2048 bytes of user data to sector sector_idx.
    Preserves sync and header (or generates them if new), recomputes EDC and full P/Q ECC.
    """
    if len(user_data) != SECTOR_SIZE_USER:
        raise ValueError(f"user_data must be exactly {SECTOR_SIZE_USER} bytes, got {len(user_data)}")

    # Seek to start of sector to read existing sync and header if present
    f.seek(sector_idx * SECTOR_SIZE_RAW)
    existing = f.read(16)
    if len(existing) == 16 and existing[:12] == SYNC_PATTERN:
        header = existing[12:16]
    else:
        m, s, fr = lba_to_msf(sector_idx)
        header = bytes([m, s, fr, 0x01])

    sector_head_data = SYNC_PATTERN + header + user_data  # 2064 bytes
    edc_val = compute_edc(sector_head_data)
    edc_bytes = struct.pack("<I", edc_val)
    reserved = b"\x00" * 8
    raw_2076 = sector_head_data + edc_bytes + reserved
    parity = compute_mode1_ecc(raw_2076)

    raw_sector = raw_2076 + parity

    f.seek(sector_idx * SECTOR_SIZE_RAW)
    f.write(raw_sector)

def write_user_sectors(f, start_sector: int, user_data_bytes: bytes):
    """
    Writes user data across multiple consecutive sectors.
    """
    num_sectors = len(user_data_bytes) // SECTOR_SIZE_USER
    if len(user_data_bytes) % SECTOR_SIZE_USER != 0:
        raise ValueError("user_data_bytes length must be a multiple of 2048")

    for i in range(num_sectors):
        chunk = user_data_bytes[i * SECTOR_SIZE_USER : (i + 1) * SECTOR_SIZE_USER]
        write_user_sector(f, start_sector + i, chunk)
