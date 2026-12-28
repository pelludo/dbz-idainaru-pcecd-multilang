#!/usr/bin/env python3
"""
create_bps_patch.py - Creates a standard BPS (Beat Patch Format) patch.
BPS is the official standard for ROM/CD patches on ROMhacking.net.
Compatible with MultiPatch (macOS), FLIPS (Windows), and online web patchers.
"""

import os
import sys
import zlib
import struct

def encode_vlq(val: int) -> bytes:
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

def create_bps(src_path: str, dst_path: str, patch_path: str, metadata: str = ""):
    print(f"Creating BPS patch from {src_path} to {dst_path}...")
    
    src_size = os.path.getsize(src_path)
    dst_size = os.path.getsize(dst_path)

    # Compute source and target CRCs
    src_crc = 0
    with open(src_path, "rb") as sf:
        while chunk := sf.read(1024 * 1024):
            src_crc = zlib.crc32(chunk, src_crc)

    dst_crc = 0
    with open(dst_path, "rb") as df:
        while chunk := df.read(1024 * 1024):
            dst_crc = zlib.crc32(chunk, dst_crc)

    patch_buf = bytearray(b"BPS1")
    patch_buf.extend(encode_vlq(src_size))
    patch_buf.extend(encode_vlq(dst_size))
    
    meta_bytes = metadata.encode("utf-8")
    patch_buf.extend(encode_vlq(len(meta_bytes)))
    patch_buf.extend(meta_bytes)

    # Fast block-by-block comparison (SourceRead vs TargetRead)
    chunk_size = 65536
    dst_pos = 0

    with open(src_path, "rb") as sf, open(dst_path, "rb") as df:
        same_count = 0
        diff_buf = bytearray()

        while dst_pos < dst_size:
            s_chunk = sf.read(chunk_size)
            d_chunk = df.read(chunk_size)
            if not d_chunk:
                break

            if s_chunk == d_chunk:
                if diff_buf:
                    patch_buf.extend(encode_vlq(((len(diff_buf) - 1) << 2) | 1))
                    patch_buf.extend(diff_buf)
                    diff_buf = bytearray()
                same_count += len(d_chunk)
            else:
                # Compare byte-by-byte within the overlapping portion of this differing chunk
                common_len = min(len(s_chunk), len(d_chunk))
                for i in range(common_len):
                    sb = s_chunk[i]
                    db = d_chunk[i]
                    if sb == db:
                        if diff_buf:
                            patch_buf.extend(encode_vlq(((len(diff_buf) - 1) << 2) | 1))
                            patch_buf.extend(diff_buf)
                            diff_buf = bytearray()
                        same_count += 1
                    else:
                        if same_count > 0:
                            patch_buf.extend(encode_vlq(((same_count - 1) << 2) | 0))
                            same_count = 0
                        diff_buf.append(db)
                if len(d_chunk) > common_len:
                    if same_count > 0:
                        patch_buf.extend(encode_vlq(((same_count - 1) << 2) | 0))
                        same_count = 0
                    diff_buf.extend(d_chunk[common_len:])

            dst_pos += len(d_chunk)

        if diff_buf:
            patch_buf.extend(encode_vlq(((len(diff_buf) - 1) << 2) | 1))
            patch_buf.extend(diff_buf)
        elif same_count > 0:
            patch_buf.extend(encode_vlq(((same_count - 1) << 2) | 0))

    # Add checksums (Source CRC32, Target CRC32, Patch CRC32)
    patch_buf.extend(struct.pack("<II", src_crc & 0xFFFFFFFF, dst_crc & 0xFFFFFFFF))
    final_patch_crc = zlib.crc32(patch_buf) & 0xFFFFFFFF
    patch_buf.extend(struct.pack("<I", final_patch_crc))

    with open(patch_path, "wb") as pf:
        pf.write(patch_buf)

    print(f"BPS patch successfully generated: {patch_path} ({len(patch_buf)} bytes)")


def _decode_vlq(buf: bytes, pos: int) -> tuple[int, int]:
    """Decodes a BPS1 variable-length integer starting at pos."""
    data = 0
    shift = 1
    while True:
        if pos >= len(buf):
            raise ValueError("Unexpected EOF while decoding BPS VLQ")
        x = buf[pos]
        pos += 1
        data += (x & 0x7F) * shift
        if x & 0x80:
            return data, pos
        shift <<= 7
        data += shift


def apply_bps_bytes(src: bytes, patch: bytes) -> bytes:
    """
    Independent BPS1 patch decoder (header, metadata, all 4 actions, footer CRCs).
    Raises ValueError on any format error or checksum mismatch.
    """
    if len(patch) < 16 or patch[:4] != b"BPS1":
        raise ValueError("Invalid BPS1 header")
    src_crc, dst_crc, patch_crc = struct.unpack("<III", patch[-12:])
    actual_patch_crc = zlib.crc32(patch[:-4]) & 0xFFFFFFFF
    if actual_patch_crc != patch_crc:
        raise ValueError(f"BPS patch CRC mismatch: expected 0x{patch_crc:08X}, got 0x{actual_patch_crc:08X}")
    actual_src_crc = zlib.crc32(src) & 0xFFFFFFFF
    if actual_src_crc != src_crc:
        raise ValueError(f"BPS source CRC mismatch: expected 0x{src_crc:08X}, got 0x{actual_src_crc:08X}")

    end_pos = len(patch) - 12
    pos = 4
    src_size, pos = _decode_vlq(patch, pos)
    dst_size, pos = _decode_vlq(patch, pos)
    meta_size, pos = _decode_vlq(patch, pos)
    if src_size != len(src):
        raise ValueError(f"BPS source size mismatch: expected {src_size}, got {len(src)}")
    pos += meta_size
    if pos > end_pos:
        raise ValueError("BPS metadata extends past patch body")

    out = bytearray(dst_size)
    out_off = 0
    src_rel = 0
    dst_rel = 0

    while pos < end_pos:
        data, pos = _decode_vlq(patch, pos)
        cmd = data & 3
        length = (data >> 2) + 1
        if out_off + length > dst_size:
            raise ValueError(f"BPS action overflows target buffer at offset {out_off} (len={length}, dst={dst_size})")
        if cmd == 0:  # SourceRead
            if out_off + length > src_size:
                raise ValueError(f"BPS SourceRead out of bounds at {out_off} (len={length}, src={src_size})")
            out[out_off : out_off + length] = src[out_off : out_off + length]
            out_off += length
        elif cmd == 1:  # TargetRead
            if pos + length > end_pos:
                raise ValueError("BPS TargetRead extends past patch body")
            out[out_off : out_off + length] = patch[pos : pos + length]
            pos += length
            out_off += length
        elif cmd == 2:  # SourceCopy
            delta, pos = _decode_vlq(patch, pos)
            src_rel += -(delta >> 1) if (delta & 1) else (delta >> 1)
            if src_rel < 0 or src_rel + length > src_size:
                raise ValueError(f"BPS SourceCopy out of bounds at {src_rel} (len={length}, src={src_size})")
            out[out_off : out_off + length] = src[src_rel : src_rel + length]
            src_rel += length
            out_off += length
        else:  # TargetCopy
            delta, pos = _decode_vlq(patch, pos)
            dst_rel += -(delta >> 1) if (delta & 1) else (delta >> 1)
            if dst_rel < 0 or dst_rel >= out_off:
                raise ValueError(f"BPS TargetCopy invalid offset {dst_rel} (out_off={out_off})")
            for _ in range(length):
                out[out_off] = out[dst_rel]
                out_off += 1
                dst_rel += 1

    if out_off != dst_size:
        raise ValueError(f"BPS decoded length mismatch: expected {dst_size}, got {out_off}")
    actual_dst_crc = zlib.crc32(out) & 0xFFFFFFFF
    if actual_dst_crc != dst_crc:
        raise ValueError(f"BPS target CRC mismatch: expected 0x{dst_crc:08X}, got 0x{actual_dst_crc:08X}")
    return bytes(out)


def verify_bps(src_path: str, dst_path: str, patch_path: str) -> None:
    """Applies patch_path to src_path with the independent BPS1 decoder and asserts exact match with dst_path."""
    with open(src_path, "rb") as f:
        src = f.read()
    with open(dst_path, "rb") as f:
        dst = f.read()
    with open(patch_path, "rb") as f:
        patch = f.read()
    decoded = apply_bps_bytes(src, patch)
    if decoded != dst:
        raise ValueError(f"Decoded BPS output does not match target file {dst_path}")

if __name__ == "__main__":
    src = "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT)/Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT) (Track 02).bin"
    dst = "build/Dragon Ball Z (English) (Track 02).bin"
    patch_out = sys.argv[1] if len(sys.argv) > 1 else "patches/Dragon_Ball_Z_English_v1.0.bps"
    meta = sys.argv[2] if len(sys.argv) > 2 else "Dragon Ball Z PCE-CD English Translation v1.0"
    create_bps(src, dst, patch_out, metadata=meta)
