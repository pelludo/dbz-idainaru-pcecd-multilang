"""
sector_patcher.py - Safe Sector Patcher for PC Engine Super CD-ROM² Mode 1 images.
Tracks touched sectors, verifies patch sites, prevents byte-range collisions,
and performs batch Mode 1 EDC/ECC recalculation upon flush.
"""

from typing import Optional
import cd_mode1
from config import SECTOR_SIZE_USER


class SectorPatcher:
    """
    Manages sector reads and patches for Track 02 with collision detection and deferred flush.
    Ensures that multiple independent subsystems can safely patch different ranges
    of shared sectors (such as Sector 230 and Sector 227) without collisions.
    """

    def __init__(self, target_path: str):
        self.target_path = target_path
        self.touched_sectors: dict[int, bytearray] = {}
        self.patch_log: dict[int, list[tuple[int, int, str]]] = {}
        self._file = None

    def open(self):
        if self._file is None:
            self._file = open(self.target_path, "r+b")
        return self

    def close(self):
        if self._file is not None:
            self.flush()
            self._file.close()
            self._file = None

    def __enter__(self):
        return self.open()

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is not None:
            if self._file is not None:
                self._file.close()
                self._file = None
            self.touched_sectors.clear()
            self.patch_log.clear()
            if hasattr(self, "_orig_sectors"):
                self._orig_sectors.clear()
            return False
        self.close()
        return False

    def get_sector(self, sector_idx: int) -> bytearray:
        """
        Returns the mutable 2048-byte user data for sector_idx.
        If already cached in touched_sectors, returns the cached bytearray.
        Otherwise reads from target disc image and caches it.
        """
        if not hasattr(self, "_orig_sectors"):
            self._orig_sectors = {}
        if sector_idx not in self.touched_sectors:
            if self._file is None:
                raise RuntimeError("SectorPatcher is not open.")
            data = cd_mode1.read_user_sector(self._file, sector_idx)
            self._orig_sectors[sector_idx] = bytes(data)
            self.touched_sectors[sector_idx] = bytearray(data)
            if sector_idx not in self.patch_log:
                self.patch_log[sector_idx] = []
        return self.touched_sectors[sector_idx]

    def patch(
        self,
        sector_idx: int,
        offset: int,
        expected: Optional[bytes],
        new_bytes: bytes,
        desc: str = "",
    ):
        """
        Patches a byte slice inside a sector.
        Verifies:
        1. 0 <= offset and offset + len(new_bytes) <= 2048.
        2. No overlap with previously patched ranges in the same sector.
        3. If expected is provided, matches existing bytes before overwrite.
        """
        new_len = len(new_bytes)
        new_start = offset
        new_end = offset + new_len

        if new_start < 0 or new_end > SECTOR_SIZE_USER:
            raise ValueError(
                f"Patch range [{new_start}:{new_end}] out of sector bounds (0..{SECTOR_SIZE_USER}) "
                f"in sector {sector_idx} ({desc})"
            )

        # Check collision with previous patches in this sector
        for start, end, prev_desc in self.patch_log.get(sector_idx, []):
            if not (new_end <= start or new_start >= end):
                raise ValueError(
                    f"Patch collision in sector {sector_idx}: '{desc}' [{new_start}:{new_end}] "
                    f"overlaps with '{prev_desc}' [{start}:{end}]"
                )

        sec_data = self.get_sector(sector_idx)

        if expected is not None:
            actual = bytes(sec_data[new_start : new_start + len(expected)])
            if actual != expected:
                raise AssertionError(
                    f"Patch verification failed at sector {sector_idx} +0x{offset:04X}: "
                    f"expected {expected.hex()}, got {actual.hex()} ({desc})"
                )

        sec_data[new_start:new_end] = new_bytes
        self.patch_log[sector_idx].append((new_start, new_end, desc))

    def write_sector(self, sector_idx: int, user_data: bytes | bytearray, desc: str = ""):
        """
        Overwrites an entire 2048-byte sector.
        Verifies that the sector does not already contain sub-sector patches.
        """
        if len(user_data) != SECTOR_SIZE_USER:
            raise ValueError(
                f"user_data must be exactly {SECTOR_SIZE_USER} bytes, got {len(user_data)}"
            )
        if sector_idx in self.patch_log and self.patch_log[sector_idx]:
            raise ValueError(
                f"Cannot overwrite entire sector {sector_idx}: it already has sub-sector patches "
                f"({self.patch_log[sector_idx]})"
            )
        self.touched_sectors[sector_idx] = bytearray(user_data)
        self.patch_log[sector_idx] = [(0, SECTOR_SIZE_USER, desc or "full_sector")]

    def write_sectors(self, start_sec: int, data: bytes | bytearray, desc: str = ""):
        """
        Writes multi-sector payload data starting at start_sec.
        Pads trailing sector with 0x00 if data is not a multiple of 2048 bytes.
        """
        n_secs = (len(data) + SECTOR_SIZE_USER - 1) // SECTOR_SIZE_USER
        padded = data + b"\x00" * (n_secs * SECTOR_SIZE_USER - len(data))
        for i in range(n_secs):
            chunk = padded[i * SECTOR_SIZE_USER : (i + 1) * SECTOR_SIZE_USER]
            self.write_sector(start_sec + i, chunk, f"{desc} [chunk {i}/{n_secs}]")

    def flush(self):
        """
        Writes all modified sectors back to the disc image with valid Mode 1 EDC/ECC.
        """
        if not self.touched_sectors or self._file is None:
            return
        orig_map = getattr(self, "_orig_sectors", {})
        for sec_idx in sorted(self.touched_sectors.keys()):
            sec_data = bytes(self.touched_sectors[sec_idx])
            if sec_idx in orig_map and sec_data == orig_map[sec_idx]:
                continue
            cd_mode1.write_user_sector(self._file, sec_idx, sec_data)
        self.touched_sectors.clear()
        self.patch_log.clear()
        orig_map.clear()
