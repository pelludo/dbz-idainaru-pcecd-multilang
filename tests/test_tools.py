#!/usr/bin/env python3
"""
Unit tests for DBZ PCE-CD translation toolchain.
Can be run with pytest or python3 -m unittest.
"""

import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))

class TestBaseline(unittest.TestCase):
    def test_imports(self):
        """Verify core modules can be imported without error."""
        import cd_mode1
        import bec_rle
        import font_8x16
        import huc6280
        import png_util
        self.assertTrue(hasattr(cd_mode1, "compute_edc"))
        self.assertTrue(hasattr(bec_rle, "decompress_bat"))
        self.assertTrue(hasattr(font_8x16, "GLYPHS_8X12"))
        self.assertTrue(hasattr(huc6280, "disasm"))
        self.assertTrue(hasattr(png_util, "write_png_indexed"))

class TestScanSceneVram(unittest.TestCase):
    def test_resolve_scene_n_sec_known(self):
        """Task 1.2: Known scenes resolve to their expected sector counts."""
        import scan_scene_vram
        self.assertEqual(scan_scene_vram.resolve_scene_n_sec(19883), 83)
        self.assertEqual(scan_scene_vram.resolve_scene_n_sec(20011), 110)
        self.assertEqual(scan_scene_vram.resolve_scene_n_sec(20139), 91)
        self.assertEqual(scan_scene_vram.resolve_scene_n_sec(4598), 124)

    def test_resolve_scene_n_sec_unknown(self):
        """Task 1.2: Unknown abs_sec raises ValueError instead of silent 80 fallback."""
        import scan_scene_vram
        with self.assertRaises(ValueError):
            scan_scene_vram.resolve_scene_n_sec(999999)

    def test_actor_parsing_truncated_b1(self):
        """Task 1.1: Truncated b1 during actor parsing must not raise UnboundLocalError."""
        import struct
        import tempfile
        import scan_scene_vram

        b0 = bytearray(0x2000)
        b1 = bytearray(0x2000)

        # vs_addr = 0x6049 (1 shot total)
        b0[0x04] = 0x49
        b0[0x08] = 0x60

        # tbl_start = 0x45: shot 0 (sp=0x6060, ip=0x6070)
        struct.pack_into("<HH", b0, 0x45, 0x6060, 0x6070)

        # Timeline table in b0: 0xB9, lo, hi, 0x85, 0x36
        b0[0x10:0x15] = bytes([0xB9, 0x00, 0x80, 0x85, 0x36])
        struct.pack_into("<H", b1, 0, 0x8004)
        b1[4:9] = bytes([0x00, 0x00, 0x3C, 0x00, 0xFF])  # 60 frames = 1.0s

        # Actor script: ip=0x6070 -> actor_off = 0x78
        struct.pack_into("<H", b0, 0x78, 0x6100)
        b0[0x100] = 0x01
        b0[0x101] = 0x00  # b1_val = 0
        b0[0x100 + 9] = 0xFF  # Stop actor loop

        # Pointer near end of b1: ptr=0x9FFE -> off_hdr=0x1FFE (8190).
        # off_hdr + 6 = 8196 > len(b1)=8192, triggering truncated b1 header
        struct.pack_into("<H", b1, 0x0064, 0x9FFE)
        b0[0x60] = 0xFF  # Setup commands: end marker

        data = bytes(b0) + bytes(b1)
        with tempfile.NamedTemporaryFile(delete=False) as tf:
            for i in range(len(data) // 2048):
                sec_payload = data[i * 2048 : (i + 1) * 2048]
                raw_sec = bytearray(2352)
                raw_sec[16:2064] = sec_payload
                tf.write(raw_sec)
            tmp_path = tf.name

        try:
            shots = scan_scene_vram.scan_cutscene_shots(tmp_path, abs_sec=0, n_sec=8)
            self.assertEqual(len(shots), 1)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

class TestSubtitlePayload(unittest.TestCase):
    def test_build_subtitle_payload_empty_line1(self):
        """Task 1.3: Empty line1 must raise AssertionError."""
        import json
        import tempfile
        import subtitle_engine

        data = {
            "scene": "test",
            "cues": [
                {"start_sec": 1.0, "end_sec": 2.0, "line1": "", "line2": ""}
            ]
        }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(data, tf)
            tmp_path = tf.name

        try:
            with self.assertRaises(AssertionError):
                subtitle_engine.build_subtitle_payload(tmp_path)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_build_subtitle_payload_unsorted(self):
        """Task 1.3: Unsorted or overlapping cues must raise AssertionError."""
        import json
        import tempfile
        import subtitle_engine

        # Non-decreasing start violation
        data_unsorted = {
            "scene": "test",
            "cues": [
                {"start_sec": 2.0, "end_sec": 3.0, "line1": "Hello", "line2": ""},
                {"start_sec": 1.0, "end_sec": 1.5, "line1": "World", "line2": ""},
            ]
        }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(data_unsorted, tf)
            tmp_unsorted = tf.name

        # Overlapping cue violation (start < prev end)
        data_overlap = {
            "scene": "test",
            "cues": [
                {"start_sec": 1.0, "end_sec": 3.0, "line1": "Hello", "line2": ""},
                {"start_sec": 2.5, "end_sec": 4.0, "line1": "World", "line2": ""},
            ]
        }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(data_overlap, tf)
            tmp_overlap = tf.name

        try:
            with self.assertRaises(AssertionError):
                subtitle_engine.build_subtitle_payload(tmp_unsorted)
            with self.assertRaises(AssertionError):
                subtitle_engine.build_subtitle_payload(tmp_overlap)
        finally:
            if os.path.exists(tmp_unsorted):
                os.remove(tmp_unsorted)
            if os.path.exists(tmp_overlap):
                os.remove(tmp_overlap)

class TestMoveCardsAndCyanHud(unittest.TestCase):
    def test_catalog_ids(self):
        """Task 1.4: Move cards catalog IDs must be exactly 0..130."""
        import json
        from config import MOVE_CARDS_CATALOG
        with open(MOVE_CARDS_CATALOG, "r", encoding="utf-8") as f:
            catalog = json.load(f)
        self.assertEqual(len(catalog), 131)
        self.assertEqual([e["id"] for e in catalog], list(range(131)))

class TestScanAllTexts(unittest.TestCase):
    def test_synthetic_buffer_and_eof(self):
        """Task 1.6: Known Shift-JIS strings are found, including string at EOF."""
        import scan_all_texts

        # String 1 with null padding, String 2 directly at EOF (no trailing zero)
        s1 = "株式会社ハドソン".encode("shift_jis")
        s2 = "ドラゴンボール".encode("shift_jis")
        buf = s1 + b"\x00\x00\x00" + s2

        res = scan_all_texts.extract_valid_strings(buf, min_chars=3)
        self.assertEqual(len(res), 2)
        self.assertEqual(res[0][2], "株式会社ハドソン")
        self.assertEqual(res[1][2], "ドラゴンボール")

    def test_random_bytes_few_false_positives(self):
        """Task 1.6: Random bytes produce minimal false positives compared to old isalnum filter."""
        import random
        import scan_all_texts

        random.seed(42)
        rand_bytes = bytes(random.randint(0, 255) for _ in range(50000))
        res = scan_all_texts.extract_valid_strings(rand_bytes, min_chars=3)
        # Previous isalnum filter found ~450 false positives in 50k bytes; new filter finds <= 3
        self.assertLessEqual(len(res), 3)

class TestMiniVMLoaders(unittest.TestCase):
    """Task 2.1: MiniVM6280 bounded CD_READ retry and stack balance tests."""

    def _setup_vm_with_loader(self, loader_code, loader_addr):
        import subtitle_engine
        vm = subtitle_engine.MiniVM6280()

        # Load loader code into VM memory
        vm.mem[loader_addr : loader_addr + len(loader_code)] = loader_code

        # Setup dummy SUB_INIT at $356D
        sub_ini = subtitle_engine.CODE_ORIGIN
        vm.mem[sub_ini] = 0xA9        # LDA #$01
        vm.mem[sub_ini + 1] = 0x01
        vm.mem[sub_ini + 2] = 0x8D    # STA SUB_ACTIVE
        vm.mem[sub_ini + 3] = subtitle_engine.SUB_ACTIVE & 0xFF
        vm.mem[sub_ini + 4] = subtitle_engine.SUB_ACTIVE >> 8
        vm.mem[sub_ini + 5] = 0x60    # RTS

        # Setup dummy $4118 resident cutscene loop (RTS to return from vm.call)
        vm.mem[0x4118] = 0x60         # RTS

        # Ensure SUB_ACTIVE is initially 0
        vm.write(subtitle_engine.SUB_ACTIVE, 0)
        return vm

    def test_adpcm_loader_first_try_success(self):
        import patch_opening_subtitles
        import subtitle_engine
        code = patch_opening_subtitles.build_adpcm_scene_loader(44280, 2270)
        addr = 0x7F80
        vm = self._setup_vm_with_loader(code, addr)
        vm.cd_read_fails = 0

        initial_sp = vm.sp
        vm.call(addr)
        self.assertEqual(vm.sp, initial_sp, "Stack must be balanced on first-try success")
        self.assertEqual(vm.read(subtitle_engine.SUB_ACTIVE), 1)
        self.assertTrue(vm.ad_cplay_called)

    def test_adpcm_loader_third_try_success(self):
        import patch_opening_subtitles
        import subtitle_engine
        code = patch_opening_subtitles.build_adpcm_scene_loader(44280, 2270)
        addr = 0x7F80
        vm = self._setup_vm_with_loader(code, addr)
        vm.cd_read_fails = 2  # Fails 2 times, succeeds on 3rd try

        initial_sp = vm.sp
        vm.call(addr)
        self.assertEqual(vm.sp, initial_sp, "Stack must be balanced on 3rd-try success")
        self.assertEqual(vm.read(subtitle_engine.SUB_ACTIVE), 1)
        self.assertTrue(vm.ad_cplay_called)

    def test_adpcm_loader_permanent_failure(self):
        import patch_opening_subtitles
        import subtitle_engine
        code = patch_opening_subtitles.build_adpcm_scene_loader(44280, 2270)
        addr = 0x7F80
        vm = self._setup_vm_with_loader(code, addr)
        vm.cd_read_fails = 10  # Exceeds max 5 retries -> give up

        initial_sp = vm.sp
        vm.call(addr)
        self.assertEqual(vm.sp, initial_sp, "Stack must be balanced on permanent failure give-up")
        self.assertEqual(vm.read(subtitle_engine.SUB_ACTIVE), 0, "SUB_ACTIVE must remain 0 on give-up")
        self.assertTrue(vm.ad_cplay_called, "AD_CPLAY must still be called on give-up")

    def test_cdda_loader_first_try_success(self):
        import patch_opening_subtitles
        import subtitle_engine
        code = patch_opening_subtitles.build_scene_loader(44240, 2781)
        addr = 0x7DD5
        vm = self._setup_vm_with_loader(code, addr)
        vm.cd_read_fails = 0

        initial_sp = vm.sp
        vm.call(addr)
        self.assertEqual(vm.sp, initial_sp, "Stack must be balanced on first-try success")
        self.assertEqual(vm.read(subtitle_engine.SUB_ACTIVE), 1)

    def test_cdda_loader_third_try_success(self):
        import patch_opening_subtitles
        import subtitle_engine
        code = patch_opening_subtitles.build_scene_loader(44240, 2781)
        addr = 0x7DD5
        vm = self._setup_vm_with_loader(code, addr)
        vm.cd_read_fails = 2

        initial_sp = vm.sp
        vm.call(addr)
        self.assertEqual(vm.sp, initial_sp, "Stack must be balanced on 3rd-try success")
        self.assertEqual(vm.read(subtitle_engine.SUB_ACTIVE), 1)

    def test_cdda_loader_permanent_failure(self):
        import patch_opening_subtitles
        import subtitle_engine
        code = patch_opening_subtitles.build_scene_loader(44240, 2781)
        addr = 0x7DD5
        vm = self._setup_vm_with_loader(code, addr)
        vm.cd_read_fails = 10

        initial_sp = vm.sp
        vm.call(addr)
        self.assertEqual(vm.sp, initial_sp, "Stack must be balanced on permanent failure give-up")
        self.assertEqual(vm.read(subtitle_engine.SUB_ACTIVE), 0, "SUB_ACTIVE must remain 0 on give-up")

    def test_overlay_preserve_ram_roundtrip(self):
        import struct
        import patch_opening_subtitles
        import subtitle_engine

        payload, _ = subtitle_engine.build_subtitle_payload(
            "translation/subtitles/en/tien1_ev1.json",
            sync_mode=0,
            track_bcd=0x02,
            overlay_mode=True,
            satb_y=225,
        )
        code = patch_opening_subtitles.build_adpcm_scene_loader(
            44306, len(payload), include_init_calls=True, preserve_ram=True
        )
        addr = 0x7F00
        vm = self._setup_vm_with_loader(code, addr)
        vm.write_zp(0x51, 0x68)
        vm.mpr5_bank = 0x6A
        vm.mem[subtitle_engine.OVERLAY_RESTORE_ADDR : subtitle_engine.OVERLAY_RESTORE_ADDR + len(subtitle_engine.OVERLAY_RESTORE_BYTES)] = subtitle_engine.OVERLAY_RESTORE_BYTES
        struct.pack_into("<H", vm.mem, 0x4458, 0x4A23)
        struct.pack_into("<H", vm.mem, 0x445C, 0x4300)
        struct.pack_into("<H", vm.mem, 0x4462, 0x427F)
        struct.pack_into("<H", vm.mem, 0x4472, 0x472D)

        orig_battle_ram = bytearray(((i * 37 + 0x5A) & 0xFF) or 1 for i in range(0x4000 - subtitle_engine.BASE_ADDR))
        orig_battle_ram[subtitle_engine.SUB_ACTIVE - subtitle_engine.BASE_ADDR] = 0
        vm.mem[subtitle_engine.BASE_ADDR : 0x4000] = orig_battle_ram
        vm.cd_read_payload = payload

        seen_42bb = []
        def _on_42bb(v):
            seen_42bb.append(True)
            self.assertEqual(v.mem[0x3555:0x4000], orig_battle_ram[0x10:], "Battle RAM $3555..$3FFF must be intact during Frame 0 HUD init")
            self.assertEqual(v.read(subtitle_engine.SUB_ACTIVE), 0, "SUB_ACTIVE must be 0 during Frame 0 HUD init")
            v.write_zp(0x57, 0x58)
        vm.on_42bb = _on_42bb

        # Overwrite SUB_INIT stub with real SUB_INIT inside payload after CD_READ!
        initial_sp = vm.sp
        vm.call(addr)
        self.assertTrue(seen_42bb, "on_42bb callback must have executed")
        self.assertEqual(vm.sp, initial_sp, "Stack must be balanced after overlay loader")
        self.assertEqual(vm.read(subtitle_engine.SUB_ACTIVE), 1)
        self.assertEqual(vm.mpr5_bank, 0x6A)
        self.assertNotEqual(vm.mem[0x3555:0x3600], orig_battle_ram[0x10:0xBB])

        # Exit via SUB_EXIT -> must restore $43D5 vectors, MPR5, SUB_ACTIVE=0, and exact battle RAM!
        vm.call(subtitle_engine.CODE_ORIGIN + 15)
        self.assertEqual(vm.sp, initial_sp, "Stack must be balanced after SUB_EXIT")
        self.assertEqual(vm.read(subtitle_engine.SUB_ACTIVE), 0)
        self.assertEqual(vm.mpr5_bank, 0x6A)
        self.assertEqual(struct.unpack_from("<H", vm.mem, 0x4458)[0], 0x4A23)
        self.assertEqual(vm.mem[subtitle_engine.BASE_ADDR : 0x4000], orig_battle_ram)

    def test_overlay_preserve_ram_giveup(self):
        import patch_opening_subtitles
        import subtitle_engine

        payload, _ = subtitle_engine.build_subtitle_payload(
            "translation/subtitles/en/tien1_ev1.json",
            sync_mode=0,
            track_bcd=0x02,
            overlay_mode=True,
            satb_y=225,
        )
        code = patch_opening_subtitles.build_adpcm_scene_loader(
            44306, len(payload), include_init_calls=True, preserve_ram=True
        )
        addr = 0x7F00
        vm = self._setup_vm_with_loader(code, addr)
        vm.write_zp(0x51, 0x68)
        vm.mpr5_bank = 0x6A
        vm.mem[subtitle_engine.OVERLAY_RESTORE_ADDR : subtitle_engine.OVERLAY_RESTORE_ADDR + len(subtitle_engine.OVERLAY_RESTORE_BYTES)] = subtitle_engine.OVERLAY_RESTORE_BYTES
        vm.cd_read_fails = 10
        vm.cd_read_payload = payload

        orig_battle_ram = bytearray(((i * 37 + 0x5A) & 0xFF) or 1 for i in range(0x4000 - subtitle_engine.BASE_ADDR))
        orig_battle_ram[subtitle_engine.SUB_ACTIVE - subtitle_engine.BASE_ADDR] = 0
        vm.mem[subtitle_engine.BASE_ADDR : 0x4000] = orig_battle_ram

        initial_sp = vm.sp
        vm.call(addr)
        self.assertEqual(vm.sp, initial_sp)
        self.assertEqual(vm.read(subtitle_engine.SUB_ACTIVE), 0)
        self.assertEqual(vm.mpr5_bank, 0x6A)
        self.assertTrue(vm.ad_cplay_called)
        self.assertEqual(vm.mem[subtitle_engine.BASE_ADDR : 0x4000], orig_battle_ram)

class TestEncode8x16(unittest.TestCase):
    """Task 2.2: encode_8x16 strict mode and character/overflow validation."""

    def test_strict_mode_invalid_char(self):
        import font_8x16
        with self.assertRaises(ValueError):
            font_8x16.encode_8x16("Hello \u3042 World", strict=True)

    def test_strict_mode_overflow(self):
        import font_8x16
        with self.assertRaises(ValueError):
            font_8x16.encode_8x16("This text is too long", exact_bytes=10, strict=True)

    def test_lenient_mode_fallback(self):
        import font_8x16
        # Lenient mode replaces unknown char with 0x20 and truncates
        out = font_8x16.encode_8x16("Hi\u3042!", exact_bytes=3, strict=False)
        self.assertEqual(out, b"Hi ")

class TestScenesMetadata(unittest.TestCase):
    """Task 3.2: Consolidated cutscene metadata and payload sector safety."""

    def test_load_scenes(self):
        from config import load_scenes, REPO_ROOT
        scenes = load_scenes()
        self.assertGreaterEqual(len(scenes), 4)
        for s in scenes:
            self.assertIn("name", s)
            self.assertIn("abs_sec", s)
            self.assertIn("n_sec", s)
            self.assertIn("json_path", s)
            self.assertIn("payload_sec", s)
            self.assertIn("duration_sec", s)
            self.assertIn("vram_sub_spr", s)
            self.assertIsInstance(s["vram_sub_spr"], int)
            full_json_path = REPO_ROOT / s["json_path"]
            self.assertTrue(full_json_path.exists(), f"JSON file missing: {full_json_path}")

    def test_payload_sectors_valid(self):
        from patch_opening_subtitles import assert_payload_sectors_valid
        # Valid non-overlapping ranges
        ranges = [
            (44240, 44241, "Cha-La"),
            (44280, 44281, "Part 1"),
            (44282, 44283, "Part 2"),
        ]
        assert_payload_sectors_valid(ranges)

    def test_payload_sectors_overlap(self):
        from patch_opening_subtitles import assert_payload_sectors_valid
        ranges = [
            (44240, 44242, "Scene A"),
            (44242, 44243, "Scene B"),  # Overlaps at 44242
        ]
        with self.assertRaises(AssertionError):
            assert_payload_sectors_valid(ranges)

    def test_payload_sectors_out_of_bounds(self):
        from patch_opening_subtitles import assert_payload_sectors_valid
        ranges = [
            (44239, 44240, "Scene Under"),  # 44239 < 44240
        ]
        with self.assertRaises(AssertionError):
            assert_payload_sectors_valid(ranges)
        ranges2 = [
            (44389, 44390, "Scene Over"),  # 44390 > 44389
        ]
        with self.assertRaises(AssertionError):
            assert_payload_sectors_valid(ranges2)

class TestSectorPatcher(unittest.TestCase):
    """Task 3.3: SectorPatcher collision detection, expected byte verification, and Mode 1 flush."""

    def _create_dummy_image(self, num_sectors=2):
        import tempfile
        import cd_mode1
        tf = tempfile.NamedTemporaryFile(delete=False)
        for s in range(num_sectors):
            cd_mode1.write_user_sector(tf, s, bytes([0xAA] * 2048))
        tf.close()
        return tf.name

    def test_sector_patcher_patch_and_flush(self):
        from sector_patcher import SectorPatcher
        import cd_mode1
        path = self._create_dummy_image()
        try:
            with SectorPatcher(path) as patcher:
                # Patch two non-overlapping regions in sector 0
                patcher.patch(0, 0x10, bytes([0xAA, 0xAA]), bytes([0x12, 0x34]), "patch 1")
                patcher.patch(0, 0x12, bytes([0xAA, 0xAA]), bytes([0x56, 0x78]), "patch 2")
                # Patch sector 1
                patcher.patch(1, 0x100, None, bytes([0x99] * 10), "patch sector 1")

            # Verify on disk
            with open(path, "rb") as f:
                sec0 = cd_mode1.read_user_sector(f, 0)
                self.assertEqual(sec0[0x10:0x14], bytes([0x12, 0x34, 0x56, 0x78]))
                self.assertEqual(sec0[0x00:0x10], bytes([0xAA] * 16))
                sec1 = cd_mode1.read_user_sector(f, 1)
                self.assertEqual(sec1[0x100:0x10A], bytes([0x99] * 10))
        finally:
            os.remove(path)

    def test_sector_patcher_collision(self):
        from sector_patcher import SectorPatcher
        path = self._create_dummy_image()
        try:
            with SectorPatcher(path) as patcher:
                patcher.patch(0, 10, None, bytes([0x01] * 10), "range 10..20")
                # Overlapping patch: 15..25 must raise ValueError
                with self.assertRaises(ValueError):
                    patcher.patch(0, 15, None, bytes([0x02] * 10), "range 15..25")
                # Adjacent patch: 20..30 must succeed
                patcher.patch(0, 20, None, bytes([0x03] * 10), "range 20..30")
        finally:
            os.remove(path)

    def test_sector_patcher_expected_mismatch(self):
        from sector_patcher import SectorPatcher
        path = self._create_dummy_image()
        try:
            with SectorPatcher(path) as patcher:
                # Expecting 0xFF but buffer has 0xAA
                with self.assertRaises(AssertionError):
                    patcher.patch(0, 10, bytes([0xFF]), bytes([0x01]), "mismatch")
        finally:
            os.remove(path)

    def test_sector_patcher_out_of_bounds(self):
        from sector_patcher import SectorPatcher
        path = self._create_dummy_image()
        try:
            with SectorPatcher(path) as patcher:
                # Offset 2040 + 10 bytes = 2050 > 2048
                with self.assertRaises(ValueError):
                    patcher.patch(0, 2040, None, bytes([0x01] * 10), "out of bounds")
        finally:
            os.remove(path)


class TestHuC6280Disasm(unittest.TestCase):
    """Task 3.5: HuC6280 disassembler with BIOS symbol annotations."""

    def test_disasm_bios_symbols(self):
        import huc6280
        bytecode = bytes([
            0x20, 0x09, 0xE0,  # JSR $E009 (CD_READ)
            0x20, 0x58, 0x47,  # JSR $4758 (AD_CPLAY)
            0x20, 0x1E, 0xE0,  # JSR $E01E (CD_SUBQ)
            0x20, 0x60, 0xE0,  # JSR $E060 (EX_GETFNT)
        ])
        lines = huc6280.disasm(bytecode, 0x6000)
        self.assertEqual(len(lines), 4)
        self.assertIn("; CD_READ", lines[0])
        self.assertIn("; AD_CPLAY", lines[1])
        self.assertIn("; CD_SUBQ", lines[2])
        self.assertIn("; EX_GETFNT", lines[3])


class TestTraceRamRange(unittest.TestCase):
    """Task 4.1: Static RAM write range tracer."""

    def test_scan_bytecode_writes(self):
        import trace_ram_range
        # Synthetic code:
        # 1. STA $3550 (abs write in range) -> 8D 50 35
        # 2. STA $2000 (abs write out of range) -> 8D 00 20
        # 3. STA $3515,X (abx write overlapping $3520..$3FFF) -> 9D 15 35
        # 4. TII $2000, $3560, $0020 (blk transfer into range) -> 73 00 20 60 35 20 00
        bytecode = bytes([
            0x8D, 0x50, 0x35,
            0x8D, 0x00, 0x20,
            0x9D, 0x15, 0x35,
            0x73, 0x00, 0x20, 0x60, 0x35, 0x20, 0x00,
        ])
        hits = trace_ram_range.scan_bytecode_writes(bytecode, 0x6000, 0x3520, 0x3FFF)
        self.assertEqual(len(hits), 3)
        self.assertEqual(hits[0]["target"], 0x3550)
        self.assertEqual(hits[0]["op"], "STA")
        self.assertEqual(hits[1]["target"], 0x3515)
        self.assertEqual(hits[1]["op"], "STA")
        self.assertEqual(hits[2]["target"], 0x3560)
        self.assertEqual(hits[2]["op"], "TII")


class TestSrtToSubtitles(unittest.TestCase):
    """Test parsing and validation in srt_to_subtitles.py."""

    def test_parse_srt_cues_and_validation(self):
        import srt_to_subtitles
        import tempfile

        srt_content = """1
00:00:01,234 --> 00:00:03,890
Hello world!
Second line.

2
00:00:04,500 --> 00:00:06,100
Great Saiyaman is here!
"""
        with tempfile.NamedTemporaryFile("w+", suffix=".srt", delete=False) as f:
            f.write(srt_content)
            srt_path = f.name

        try:
            cues = srt_to_subtitles.parse_srt_file(srt_path)
            self.assertEqual(len(cues), 2)
            self.assertEqual(cues[0]["start_sec"], 1.2)
            self.assertEqual(cues[0]["end_sec"], 3.9)
            self.assertEqual(cues[0]["line1"], "Hello world!")
            self.assertEqual(cues[0]["line2"], "Second line.")
            self.assertEqual(cues[1]["start_sec"], 4.5)
            self.assertEqual(cues[1]["end_sec"], 6.1)
            # Validation should pass
            srt_to_subtitles.validate_cues(cues)
        finally:
            os.remove(srt_path)


class TestTitleCopyrightAndBatRle(unittest.TestCase):
    """Tests for BEC BAT RLE compression and Title Screen English copyright patch."""

    def test_compress_bat_roundtrip_synthetic(self):
        import bec_rle

        w, h = 32, 28
        bat = [0x0100] * (w * h)
        for row in range(4, 24):
            for col in range(w):
                if (row + col) % 3 == 0:
                    bat[row * w + col] = ((row % 15 + 1) << 12) | (0x0120 + (col & 0x1F))
                elif col % 4 == 0:
                    bat[row * w + col] = 0x1100 + (row & 0x0F)
        recomp = bec_rle.compress_bat(w, h, bat)
        rw, rh, rwords, _ = bec_rle.decompress_bat(recomp, 0)
        self.assertEqual((rw, rh, rwords), (w, h, bat))

    def test_compress_bat_roundtrip(self):
        import glob
        import bec_rle

        matches = glob.glob("extracted/scenes/scene_32_*.bin")
        if not matches:
            self.skipTest("Requires local extracted/scenes/scene_32_*.bin from user's game dump")
        sc32_path = matches[0]
        with open(sc32_path, "rb") as f:
            sc32 = f.read()

        w, h, bat, bat_end = bec_rle.decompress_bat(sc32, 0x0EE40)
        orig_size = bat_end - 0x0EE40
        recomp = bec_rle.compress_bat(w, h, bat)
        self.assertLessEqual(len(recomp), orig_size)
        rw, rh, rwords, _ = bec_rle.decompress_bat(recomp, 0)
        self.assertEqual((rw, rh, rwords), (w, h, bat))

        bat_mod = list(bat)
        bat_mod[26 * w + 4] = (bat_mod[26 * w + 4] & 0xF000) | 0x0260
        recomp_mod = bec_rle.compress_bat(w, h, bat_mod)
        self.assertLessEqual(len(recomp_mod), orig_size)
        rw2, rh2, rwords2, _ = bec_rle.decompress_bat(recomp_mod, 0)
        self.assertEqual((rw2, rh2, rwords2), (w, h, bat_mod))

    def test_build_english_title_copyright(self):
        import glob
        import patch_graphics_en

        matches = glob.glob("extracted/scenes/scene_32_*.bin")
        if not matches:
            self.skipTest("Requires local extracted/scenes/scene_32_*.bin from user's game dump")
        sc32_path = matches[0]
        with open(sc32_path, "rb") as f:
            sc32 = f.read()

        res = patch_graphics_en.build_english_title_copyright(sc32)
        self.assertLessEqual(len(res["bat_rle"]), res["bat_orig_size"])
        self.assertLessEqual(len(res["bg0_rle"]), res["bg0_orig_size"])
        self.assertLessEqual(len(res["bg1_rle"]), res["bg1_orig_size"])
        # Shared sky tile 0x100 (index 0 in bg0_raw) must remain completely blank
        self.assertEqual(res["bg0_raw"][:32], bytes(32))


class TestTheaterModeRamSafety(unittest.TestCase):
    """Ensure Theater Mode Work RAM bytes never collide with Backup RAM saves or subtitle engine."""

    def test_theater_ram_outside_save_struct(self):
        import patch_theater_mode
        import subtitle_engine

        addrs = [
            patch_theater_mode.TH_MODE,
            patch_theater_mode.TH_IDX,
            patch_theater_mode.TH_CHAIN,
            patch_theater_mode.TH_SCROLL,
        ]
        self.assertEqual(len(set(addrs)), 4)
        for a in addrs:
            self.assertGreaterEqual(a, 0x2649)
            self.assertLess(a, subtitle_engine.BASE_ADDR)
            self.assertFalse(0x264D <= a <= 0x2662, f"RAM ${a:04X} collides with Backup RAM save struct!")

    def test_end_credits_theater_run_exit_hook(self):
        """Verify End Credits $7F2E -> $7FE4 hook allows RUN exit in Theater Mode without affecting Story Mode."""
        import cd_mode1
        import config
        import patch_theater_mode as ptm

        ec_blob, _ = ptm.build_credits_exit_hook()
        self.assertEqual(len(ec_blob), 17)
        self.assertLessEqual(ptm.CREDITS_EXIT_HOOK_ADDR + len(ec_blob), 0x8000)

        for th_mode, r33, exp_pc, exp_a in (
            (0, 0, 0x7F58, 0),  # Story Mode: stays unskippable
            (0, 2, 0x7F32, 2),  # Story Mode natural end: preserved
            (1, 0, 0x7F32, 1),  # Theater single: exits via cmd 5 -> $5988
            (2, 0, 0x7F32, 1),  # Theater Play Saga: exits via cmd 5 -> $5988
        ):
            vm = ptm.Mini6280VM()
            vm.mem[ptm.CREDITS_EXIT_HOOK_ADDR : ptm.CREDITS_EXIT_HOOK_ADDR + len(ec_blob)] = ec_blob
            vm.mem[0x7F2E:0x7F32] = bytes([0x4C, ptm.CREDITS_EXIT_HOOK_ADDR & 0xFF, ptm.CREDITS_EXIT_HOOK_ADDR >> 8, 0xEA])
            vm.mem[ptm.TH_MODE] = th_mode
            vm.mem[0x2033] = r33
            pc, _ = vm.run(0x7F2E, {0x7F32, 0x7F58})
            self.assertEqual(pc, exp_pc, f"TH_MODE={th_mode}, $33={r33}: got PC=${pc:04X}")
            self.assertEqual(vm.A, exp_a, f"TH_MODE={th_mode}, $33={r33}: got A={vm.A}")
            self.assertEqual(vm.mem[0x2033], r33, "Hook must not mutate $33 in RAM")

        if os.path.exists(config.ORIG_TRACK2):
            with open(config.ORIG_TRACK2, "rb") as f:
                sec32088 = cd_mode1.read_user_sector(f, ptm.CREDITS_B0_SEC + 3)
            self.assertEqual(sec32088[0x72E:0x732], bytes([0xA5, 0x33, 0xF0, 0x26]))
            self.assertIn(sec32088[0x7E3], (0x00, 0xFF))
            self.assertTrue(all(b in (0x00, 0xFF) for b in sec32088[0x7E4 : 0x7E4 + len(ec_blob)]))


class TestOverlayVramSafety(unittest.TestCase):
    """Ensure every overlay_mode scene cue uses the scene's non-colliding VRAM slot (e.g. 0x7C00, never 0x7A80)."""

    def test_overlay_cues_match_scene_vram(self):
        import json
        from config import REPO_ROOT

        scenes_path = REPO_ROOT / "translation" / "subtitles" / "scenes.json"
        with open(scenes_path, "r", encoding="utf-8") as f:
            scenes = json.load(f)

        overlay_scenes = [s for s in scenes if s.get("overlay_mode")]
        self.assertGreater(len(overlay_scenes), 0)
        for s in overlay_scenes:
            expected_vram = int(s["vram_sub_spr"], 0) if isinstance(s["vram_sub_spr"], str) else s["vram_sub_spr"]
            if not s.get("payload_only"):
                self.assertLess(
                    expected_vram,
                    0x7000,
                    f"{s['json_path']} vram_sub_spr={hex(expected_vram)} >= 0x7000; "
                    "$7000..$7EFF holds Battle HUD BG & Ki bar sprites",
                )
            json_path = REPO_ROOT / s["json_path"]
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data.get("vram_sub_spr"), expected_vram, f"{s['json_path']} root vram_sub_spr mismatch")
            for idx, cue in enumerate(data.get("cues", [])):
                self.assertEqual(
                    cue.get("vram_sub_spr"),
                    expected_vram,
                    f"{s['json_path']} cue {idx} vram_sub_spr={cue.get('vram_sub_spr')} != {hex(expected_vram)}",
                )


class TestMultiLangConfig(unittest.TestCase):
    """Tests for unified multi-language build configuration (EN / FR)."""

    def test_en_config_matches_legacy_constants(self):
        import config
        cfg = config.get_lang_config("en")
        self.assertEqual(cfg.target_track2, config.TARGET_TRACK2)
        self.assertEqual(cfg.target_cue, config.TARGET_CUE)
        self.assertEqual(cfg.patch_out, config.PATCH_OUT)
        self.assertEqual(cfg.resolve_scene_json("translation/subtitles/en/prologue.json"), "translation/subtitles/en/prologue.json")
        self.assertEqual(cfg.resolve_preview_png("extracted/gfx/preview/prologue_subs.png"), "extracted/gfx/preview/prologue_subs.png")

    def test_fr_config_isolates_outputs_and_falls_back(self):
        import config
        cfg = config.get_lang_config("fr")
        self.assertIn("(French)", cfg.target_track2)
        self.assertIn("(French)", cfg.target_cue)
        self.assertIn("_French_", cfg.patch_out)
        self.assertNotEqual(cfg.target_track2, config.TARGET_TRACK2)
        self.assertNotEqual(cfg.preview_dir, config.get_lang_config("en").preview_dir)
        self.assertEqual(
            cfg.resolve_preview_png("extracted/gfx/preview/prologue_subs.png"),
            str(cfg.preview_dir / "prologue_subs.png"),
        )
        # Existing FR scene overrides EN, while missing FR file falls back to EN when strict=False
        resolved_fr = cfg.resolve_scene_json("translation/subtitles/en/prologue.json")
        self.assertTrue(resolved_fr.endswith("translation/subtitles/fr/prologue.json"))
        resolved = cfg.resolve_file("/tmp/__nonexistent_fr_test__.json", "translation/subtitles/en/prologue.json")
        self.assertTrue(resolved.endswith("translation/subtitles/en/prologue.json"))
        self.assertEqual(len(cfg.fallback_files), 1)

    def test_fr_strict_raises_on_missing_file(self):
        import config
        cfg = config.get_lang_config("fr", strict=True)
        with self.assertRaises(FileNotFoundError):
            cfg.resolve_scene_json("translation/subtitles/en/__nonexistent_fr_test_scene__.json")

    def test_fr_uses_local_file_when_present(self):
        import config
        import tempfile
        cfg = config.get_lang_config("fr", strict=True)
        with tempfile.NamedTemporaryFile("w", suffix=".json") as tmp:
            tmp.write("{}")
            tmp.flush()
            resolved = cfg.resolve_file(tmp.name, "translation/en/credits.json")
            self.assertEqual(resolved, tmp.name)
            self.assertEqual(len(cfg.translated_files), 1)

    def test_invalid_language_raises(self):
        import config
        with self.assertRaises(ValueError):
            config.get_lang_config("es")

    def test_battle_taunt_manga_bubbles_en_and_fr(self):
        import json
        import patch_battle_taunts as pbt

        eng_blob, _ = pbt.assemble_shared_engine()
        rast_blob, _ = pbt.assemble_bubble_rasterizer()
        self.assertLessEqual(len(eng_blob), pbt.ENG_MAX_BYTES)
        self.assertLessEqual(len(rast_blob), pbt.RAST_MAX_BYTES)

        with open(pbt.TAUNTS_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)

        # Verify all 18 packs build cleanly and pass bounds assertions
        for bkey, bdata in data["battles"].items():
            e_off = 2 if bkey == "daimao2" else 4
            for pack_id in bdata["packs"]:
                blob, info = pbt.build_module_local_blob(bdata, pack_id, enemy_off=e_off, slot_aliases={})
                self.assertLessEqual(info["total_bytes"], pbt.LOCAL_MAX_END - pbt.TRAMP_ORIGIN)
                self.assertEqual(len(blob), info["total_bytes"])

        # Verify string deduplication + FR accented text + dynamic width clamp
        fr_battle = {
            "packs": data["battles"]["cell2"]["packs"],
            "clips": [
                {
                    "id": "g_s0_c0", "bank": 0, "clip": 0,
                    "cues": [
                        {"start_sec": 0.0, "end_sec": 1.0, "line1": "Prêt à perdre ?", "line2": ""},
                        {"start_sec": 1.0, "end_sec": 2.0, "line1": "Prêt à perdre ?", "line2": ""},
                    ],
                },
                {
                    "id": "g_s0_c1", "bank": 0, "clip": 1,
                    "cues": [{"start_sec": 0.0, "end_sec": 1.5, "line1": "Je vais te faire payer", "line2": "toutes tes atrocités !"}],
                },
            ],
        }
        fr_blob, fr_info = pbt.build_module_local_blob(fr_battle, "22347", enemy_off=4, slot_aliases={})
        vm = pbt.make_taunt_vm(fr_blob, eng_blob, rast_blob)
        vm.adpcm_status = 1
        vm.write(pbt.TH_TAUNT_BANK, 0)
        vm.write(pbt.TH_TAUNT_CLIP, 1)
        vm.call(fr_info["hook_ad_trans"])
        vm.call(fr_info["hook_ad_play"])
        vm.call(fr_info["hook_vsync_jmp"])
        self.assertEqual(vm.vram[0x0F00 + pbt.TAUNT_SATB_OFF + 3], pbt.BUBBLE_SATB_ATTR)
        self.assertEqual(vm.vce_pal[0x1F1], 0x000)

        # Verify Taunt #110 (cell1 bank=7, clip=1, duplicate of cell_s5_c1) renders a bubble
        c1_blob, c1_info = pbt.build_module_local_blob(data["battles"]["cell1"], "22315", enemy_off=4, slot_aliases={})
        self.assertLessEqual(c1_info["total_bytes"], pbt.LOCAL_MAX_END - pbt.TRAMP_ORIGIN)
        vm_c1 = pbt.make_taunt_vm(c1_blob, eng_blob, rast_blob)
        vm_c1.adpcm_status = 1
        vm_c1.write(pbt.TH_TAUNT_BANK, 7)
        vm_c1.write(pbt.TH_TAUNT_CLIP, 1)
        vm_c1.call(c1_info["hook_ad_trans"])
        vm_c1.call(c1_info["hook_ad_play"])
        vm_c1.call(c1_info["hook_vsync_jmp"])
        self.assertEqual(vm_c1.vram[0x0F00 + pbt.TAUNT_SATB_OFF + 3], pbt.BUBBLE_SATB_ATTR)
        self.assertEqual(vm.vce_pal[0x1F2], 0x1FF)
        self.assertEqual(vm.vce_pal[0x1F3], 0x000)


class TestTranscribeJP(unittest.TestCase):
    """Tests for tools/transcribe_jp.py helpers and safety guards."""

    def test_resolve_paths(self):
        import transcribe_jp
        jp, wp = transcribe_jp.resolve_cutscene_paths("opening_intro_p1")
        self.assertTrue(str(jp).endswith("translation/subtitles/en/opening_intro_p1.json"))
        self.assertTrue(str(wp).endswith("extracted/audio/opening_intro_p1.wav"))
        with self.assertRaises(ValueError):
            transcribe_jp.resolve_cutscene_paths("opening_chala")
        self.assertTrue(str(transcribe_jp.resolve_taunt_wav("tao1", "goku_s0_c0")).endswith("tao1_goku_s0_c0.wav"))
        self.assertTrue(str(transcribe_jp.resolve_attack_wav("tao1_s1_c13")).endswith("tao1_s1_c13.wav"))

    def test_slice_wav_to_temp(self):
        import tempfile
        import wave
        from pathlib import Path
        import transcribe_jp
        with tempfile.TemporaryDirectory() as d:
            wav_path = Path(d) / "synthetic.wav"
            sr = 16044
            with wave.open(str(wav_path), "wb") as src:
                src.setnchannels(1)
                src.setsampwidth(2)
                src.setframerate(sr)
                src.writeframes(b"\x00\x00" * (sr * 3))
            tmp = transcribe_jp.slice_wav_to_temp(wav_path, 0.5, 2.0, pad=0.1)
            try:
                with wave.open(str(tmp), "rb") as w:
                    self.assertEqual(w.getframerate(), sr)
                    dur = w.getnframes() / w.getframerate()
                    self.assertAlmostEqual(dur, 1.7, delta=0.05)
            finally:
                if tmp.exists():
                    tmp.unlink()

    def test_safe_update_cues_jp_blocks_non_jp_edits(self):
        import copy
        import transcribe_jp
        orig = {"scene": "x", "cues": [{"start_sec": 1.0, "end_sec": 2.0, "line1": "Hi", "line2": ""}]}
        good = copy.deepcopy(orig)
        good["cues"][0]["jp"] = "やあ"
        transcribe_jp.safe_update_cues_jp(orig, good)

        bad_time = copy.deepcopy(good)
        bad_time["cues"][0]["start_sec"] = 1.1
        with self.assertRaises(AssertionError):
            transcribe_jp.safe_update_cues_jp(orig, bad_time)

        bad_en = copy.deepcopy(good)
        bad_en["cues"][0]["line1"] = "Hello"
        with self.assertRaises(AssertionError):
            transcribe_jp.safe_update_cues_jp(orig, bad_en)

    def test_has_repetition_loop(self):
        import transcribe_jp
        self.assertTrue(transcribe_jp.has_repetition_loop("悟空、悟空、悟空、悟空、悟空。"))
        self.assertFalse(transcribe_jp.has_repetition_loop("ここまでよくやったな、悟飯。すごかったぞ。"))
        self.assertFalse(transcribe_jp.has_repetition_loop("孫… [?]"))


class TestOverlayHudRedrawTrampoline(unittest.TestCase):
    """Tests the $7E80 Work RAM swap trampoline for multi-shot overlay_mode HUD redraws (cellgames_ev2)."""

    def test_hud_redraw_trampoline_both_paths(self):
        import patch_opening_subtitles as pos
        import subtitle_engine as se

        bar_addrs = [0x6727, 0x68D7, 0x67FF, 0x69DD]
        tramp = pos.build_overlay_hud_redraw_trampoline(bar_addrs)
        self.assertLessEqual(len(tramp), 0x80)

        vm = se.MiniVM6280()
        vm.write_zp(0x51, 0x68)
        orig_mpr5 = vm.mpr5_bank
        bak_bank = bytearray(0x2000)
        vm.banks[0x68 + 0x1D] = bak_bank

        base = se.BASE_ADDR
        ram_len = 0x4000 - base
        orig_battle_ram = bytearray(((i * 29 + 0x33) & 0xFF) or 1 for i in range(ram_len))
        orig_battle_ram[0x3555 - base] = 0xAA
        orig_battle_ram[0x35D5 - base] = 0x55
        sub_engine_ram = bytearray(((i * 17 + 0x77) & 0xFF) or 1 for i in range(ram_len))
        sub_engine_ram[se.SUB_ACTIVE - base] = 1

        # Install trampoline at $7E80 and 4 stub bar routines that record observed $3555/$35D5 into $2100+
        vm.mem[0x7E80 : 0x7E80 + len(tramp)] = tramp
        for idx, addr in enumerate(bar_addrs):
            # LDA $3555; STA $2100+idx*2; LDA $35D5; STA $2101+idx*2; RTS
            stub = bytes([
                0xAD, 0x55, 0x35, 0x8D, (idx * 2) & 0xFF, 0x21,
                0xAD, 0xD5, 0x35, 0x8D, (idx * 2 + 1) & 0xFF, 0x21,
                0x60,
            ])
            vm.mem[addr : addr + len(stub)] = stub

        # Path 1: SUB_ACTIVE == 0 (Shot #0) -> direct JSRs without touching $A020/$B000
        vm.mem[base:0x4000] = orig_battle_ram
        vm.write(se.SUB_ACTIVE, 0)
        vm.call(0x7E80)
        for idx in range(len(bar_addrs)):
            self.assertEqual(vm.read(0x2100 + idx * 2), 0xAA)
            self.assertEqual(vm.read(0x2101 + idx * 2), 0x55)

        # Path 2: SUB_ACTIVE != 0 (Shot #3) -> swaps $A020 -> $3545 for all 4 bar routines, then restores $B000 -> $3545
        bak_bank[0x0020 : 0x0020 + ram_len] = orig_battle_ram
        vm.mem[base:0x4000] = sub_engine_ram
        vm.mem[0x2100:0x2108] = b"\x00" * 8
        vm.call(0x7E80)
        for idx in range(len(bar_addrs)):
            self.assertEqual(vm.read(0x2100 + idx * 2), 0xAA)
            self.assertEqual(vm.read(0x2101 + idx * 2), 0x55)
        self.assertEqual(vm.mpr5_bank, orig_mpr5)
        self.assertEqual(vm.mem[base:0x4000], sub_engine_ram)


class TestCreditsLayout(unittest.TestCase):
    """End Credits 8x16 layout, VDC 32x16 alignment, and bug-fix regressions."""

    def test_all_20_cards_en_and_fr_invariants(self):
        import json
        import credits_layout

        fr_path = os.path.join(os.path.dirname(__file__), "..", "translation", "fr", "credits_slots.json")
        with open(fr_path, "r", encoding="utf-8") as f:
            fr_overrides = json.load(f).get("role_overrides", {})

        for lang, overrides in (("en", None), ("fr", fr_overrides)):
            payload = credits_layout.build_credits_payload(lang=lang, fr_overrides=overrides)
            self.assertEqual(len(payload["card_strings"]), 20)
            for card_idx, subs in payload["sublists"].items():
                for sub_idx, entries in subs.items():
                    self.assertLessEqual(len(entries), credits_layout.MAX_SUBLIST_SPRITES)
                    for y, x, pat, attr in entries:
                        if attr & 0x0100:  # 32x16 hardware sprite: cell_idx must be even!
                            self.assertEqual((pat - 0x0200) % 4, 0, f"Card {card_idx} sub{sub_idx} odd 32x16 PAT=0x{pat:04X}")

    def test_no_truncated_names_and_four_bugs_fixed(self):
        import credits_layout

        payload_en = credits_layout.build_credits_payload(lang="en")
        all_en_text = b" ".join(enc for _, enc in payload_en["card_strings"].values())

        # Previously truncated names must appear in full
        for expected in (
            b"Chi-Chi", b"Tenshinhan", b"Kamesennin", b"T. Furukawa",
            b"Y. Minaguchi", b"M. Asanuma", b"R. Horikawa", b"H. Midorikawa",
            b"K. Shimamura", b"K. Torishima", b"T. Takahashi", b"H. Shirakami",
            b"M. Yamashita", b"M. Nishiwaki", b"M. Tachibana", b"H. Hayashi",
            b"K. Morishita", b"Dragon Suzuki",
        ):
            self.assertIn(expected, all_en_text, f"Missing full name: {expected!r}")

        # 4 fixed display bugs
        self.assertIn(b"N. Suzuki", payload_en["card_strings"][7][1])
        self.assertIn(b"K. Sasaki", payload_en["card_strings"][11][1])
        self.assertIn(b"N. Isshiki", payload_en["card_strings"][11][1])
        self.assertIn(b"Audio Director", payload_en["card_strings"][16][1])
        self.assertIn(b'"CHA-LA HEAD-CHA-LA"', payload_en["card_strings"][19][1])
        self.assertIn(b"Z Sound Project", payload_en["card_strings"][19][1])


class TestSpanishLatAmSupport(unittest.TestCase):
    """es-419: multi-lang config, 8x16 Spanish charset, and 5x7 subtitle charset."""

    def test_lang_config_es_419(self):
        from config import get_lang_config
        cfg = get_lang_config("es-419")
        self.assertEqual(cfg.lang, "es-419")
        self.assertEqual(cfg.label, "Spanish_LatAm")
        self.assertTrue(cfg.translation_dir.name == "es-419")
        self.assertTrue(cfg.subtitles_dir.name == "es-419")

    def test_encode_8x16_spanish_and_strict_fr_rejection(self):
        import font_8x16
        es_all = "áéíóúüñÁÉÍÓÚÜÑ¿¡ºª"
        enc = font_8x16.encode_8x16(es_all, strict=True, lang="es-419")
        self.assertEqual(list(enc), list(range(0xA0, 0xB2)))
        tbl = font_8x16.build_font_table_bytes(lang="es-419")
        self.assertEqual(len(tbl), 113 * 12)
        with self.assertRaises(ValueError):
            font_8x16.encode_8x16("Garçon", strict=True, lang="es-419")

    def test_subtitle_5x7_spanish_order(self):
        import subtitle_engine
        en_order = subtitle_engine.get_font_chars_order("en")
        es_order = subtitle_engine.get_font_chars_order("es-419")
        self.assertEqual(len(en_order), 82)
        self.assertEqual(len(es_order), 86)
        self.assertEqual(es_order[0], " ")
        for ch in "áéíóúüñÁÉÍÓÚÜÑ¿¡":
            self.assertIn(ch, es_order)
            self.assertIn(ch, subtitle_engine.RAW_FONT_5X7)


class TestPortugueseBRSupport(unittest.TestCase):
    """pt-BR: multi-lang config, 8x16 Portuguese charset, 5x7 subtitle charset, and bitmap glyphs."""

    def test_lang_config_pt_br(self):
        from config import get_lang_config
        cfg = get_lang_config("pt-BR")
        self.assertEqual(cfg.lang, "pt-BR")
        self.assertEqual(cfg.label, "Portuguese_BR")
        self.assertTrue(cfg.translation_dir.name == "pt-BR")
        self.assertTrue(cfg.subtitles_dir.name == "pt-BR")

    def test_encode_8x16_portuguese_and_strict_es_rejection(self):
        import font_8x16
        pt_all = "áàâãéêíóôõúçÁÃÉÍÓÇ"
        enc = font_8x16.encode_8x16(pt_all, strict=True, lang="pt-BR")
        self.assertEqual(list(enc), list(range(0xA0, 0xB2)))
        tbl = font_8x16.build_font_table_bytes(lang="pt-BR")
        self.assertEqual(len(tbl), 113 * 12)
        with self.assertRaises(ValueError):
            font_8x16.encode_8x16("¿Niño?", strict=True, lang="pt-BR")

    def test_subtitle_5x7_portuguese_order(self):
        import subtitle_engine
        en_order = subtitle_engine.get_font_chars_order("en")
        pt_order = subtitle_engine.get_font_chars_order("pt-BR")
        self.assertEqual(len(en_order), 82)
        self.assertEqual(len(pt_order), 94)
        self.assertEqual(pt_order[0], " ")
        for ch in "áàâãéêíóôõúçÁÀÂÃÉÊÍÓÔÕÚÇ":
            self.assertIn(ch, pt_order)
            self.assertIn(ch, subtitle_engine.RAW_FONT_5X7)

    def test_bitmap_fonts_portuguese_glyphs(self):
        import patch_graphics_en
        import patch_move_cards_and_cyan_hud
        for font_name, font in (
            ("FONT_BOLD_COND", patch_graphics_en.FONT_BOLD_COND),
            ("FONT_BANNER_CLEAN", patch_graphics_en.FONT_BANNER_CLEAN),
            ("FONT_HEADER", patch_graphics_en.FONT_HEADER),
            ("FONT_CARD", patch_move_cards_and_cyan_hud.FONT_CARD),
            ("FONT_3X6", patch_move_cards_and_cyan_hud.FONT_3X6),
        ):
            expected_h = len(font["A"])
            for ch in ("Ç", "Ã", "Õ"):
                self.assertIn(ch, font, f"Missing {ch} in {font_name}")
                self.assertEqual(len(font[ch]), expected_h, f"Height mismatch for {ch} in {font_name}")


class TestItalianSupport(unittest.TestCase):
    """it: multi-lang config, 8x16 Italian charset, 5x7 subtitle charset, and bitmap glyphs."""

    def test_lang_config_it(self):
        from config import get_lang_config
        cfg = get_lang_config("it")
        self.assertEqual(cfg.lang, "it")
        self.assertEqual(cfg.label, "Italian")
        self.assertTrue(cfg.translation_dir.name == "it")
        self.assertTrue(cfg.subtitles_dir.name == "it")

    def test_encode_8x16_italian_and_strict_rejection(self):
        import font_8x16
        it_all = "àèéìòùÀÈÉÌÒÙºªíóúî"
        enc = font_8x16.encode_8x16(it_all, strict=True, lang="it")
        self.assertEqual(list(enc), list(range(0xA0, 0xB2)))
        tbl = font_8x16.build_font_table_bytes(lang="it")
        self.assertEqual(len(tbl), 113 * 12)
        with self.assertRaises(ValueError):
            font_8x16.encode_8x16("¿Niño?", strict=True, lang="it")
        with self.assertRaises(ValueError):
            font_8x16.encode_8x16("Garçon", strict=True, lang="it")

    def test_subtitle_5x7_italian_order(self):
        import subtitle_engine
        en_order = subtitle_engine.get_font_chars_order("en")
        it_order = subtitle_engine.get_font_chars_order("it")
        self.assertEqual(len(en_order), 82)
        self.assertEqual(len(it_order), 82)
        self.assertEqual(it_order[0], " ")
        for ch in "àèéìòùÀÈÉÌÒÙ":
            self.assertIn(ch, it_order)
            self.assertIn(ch, subtitle_engine.RAW_FONT_5X7)

    def test_bitmap_fonts_italian_glyphs(self):
        import patch_graphics_en
        import patch_move_cards_and_cyan_hud
        for font_name, font in (
            ("FONT_BOLD_COND", patch_graphics_en.FONT_BOLD_COND),
            ("FONT_BANNER_CLEAN", patch_graphics_en.FONT_BANNER_CLEAN),
            ("FONT_HEADER", patch_graphics_en.FONT_HEADER),
            ("FONT_CARD", patch_move_cards_and_cyan_hud.FONT_CARD),
            ("FONT_3X6", patch_move_cards_and_cyan_hud.FONT_3X6),
        ):
            expected_h = len(font["A"])
            for ch in ("À", "È", "É", "Ì", "Ò", "Ù", "'"):
                self.assertIn(ch, font, f"Missing {ch} in {font_name}")
                self.assertEqual(len(font[ch]), expected_h, f"Height mismatch for {ch} in {font_name}")


class TestGermanSupport(unittest.TestCase):
    """de: multi-lang config, 8x16 German charset, 5x7 subtitle charset, bitmap glyphs, and max_word_length."""

    def test_lang_config_de(self):
        from config import get_lang_config
        cfg = get_lang_config("de")
        self.assertEqual(cfg.lang, "de")
        self.assertEqual(cfg.label, "German")
        self.assertTrue(cfg.translation_dir.name == "de")
        self.assertTrue(cfg.subtitles_dir.name == "de")

    def test_encode_8x16_german_and_strict_rejection(self):
        import font_8x16
        de_all = "äöüßÄÖÜéèêàâçôÉÀºª"
        enc = font_8x16.encode_8x16(de_all, strict=True, lang="de")
        self.assertEqual(list(enc), list(range(0xA0, 0xB2)))
        tbl = font_8x16.build_font_table_bytes(lang="de")
        self.assertEqual(len(tbl), 113 * 12)
        with self.assertRaises(ValueError):
            font_8x16.encode_8x16("¿Niño?", strict=True, lang="de")
        with self.assertRaises(ValueError):
            font_8x16.encode_8x16("Não!", strict=True, lang="de")

    def test_subtitle_5x7_german_order(self):
        import subtitle_engine
        en_order = subtitle_engine.get_font_chars_order("en")
        de_order = subtitle_engine.get_font_chars_order("de")
        self.assertEqual(len(en_order), 82)
        self.assertEqual(len(de_order), 77)
        self.assertEqual(de_order[0], " ")
        for ch in "äöüßÄÖÜ":
            self.assertIn(ch, de_order)
            self.assertIn(ch, subtitle_engine.RAW_FONT_5X7)

    def test_bitmap_fonts_german_glyphs(self):
        import patch_graphics_en
        import patch_move_cards_and_cyan_hud
        for font_name, font in (
            ("FONT_BOLD_COND", patch_graphics_en.FONT_BOLD_COND),
            ("FONT_BANNER_CLEAN", patch_graphics_en.FONT_BANNER_CLEAN),
            ("FONT_HEADER", patch_graphics_en.FONT_HEADER),
            ("FONT_CARD", patch_move_cards_and_cyan_hud.FONT_CARD),
            ("FONT_3X6", patch_move_cards_and_cyan_hud.FONT_3X6),
        ):
            expected_h = len(font["A"])
            for ch in ("Ä", "Ö", "Ü", "'"):
                self.assertIn(ch, font, f"Missing {ch} in {font_name}")
                self.assertEqual(len(font[ch]), expected_h, f"Height mismatch for {ch} in {font_name}")

    def test_validate_translation_max_word_length(self):
        import validate_translation
        hits = validate_translation.find_long_words(
            "Der Entscheidungskampf beginnt! Vernichtungsschlag!",
            max_word_length=16,
        )
        self.assertEqual(
            hits,
            [("Entscheidungskampf", 18), ("Vernichtungsschlag", 18)],
        )
        self.assertEqual(
            validate_translation.find_long_words("Kampfkraft! Kamehameha!", max_word_length=16),
            [],
        )
        rep = validate_translation.validate_language("de")
        self.assertTrue(rep.ok)


class TestVague1IntegrityAndFailClosed(unittest.TestCase):
    """Regression tests for Mode 1 ECC, SectorPatcher, BPS decoder, VRAM bounds, and fail-closed auditor."""

    def test_cd_mode1_ecc_roundtrip_and_corruption_detection(self):
        import io
        import cd_mode1

        buf = io.BytesIO()
        user = bytes((i * 37 + 11) & 0xFF for i in range(2048))
        cd_mode1.write_user_sector(buf, 0, user)
        raw = buf.getvalue()
        self.assertEqual(len(raw), 2352)
        cd_mode1.verify_mode1_sector(raw)

        # Modify a user byte without recomputing parity -> must fail EDC/ECC
        bad_user = bytearray(raw)
        bad_user[16] ^= 0xFF
        with self.assertRaises(ValueError):
            cd_mode1.verify_mode1_sector(bytes(bad_user))

        # Corrupt a single ECC parity byte -> must fail ECC
        bad_ecc = bytearray(raw)
        bad_ecc[2100] ^= 0x01
        with self.assertRaises(ValueError):
            cd_mode1.verify_mode1_sector(bytes(bad_ecc))

        # Overwrite existing sector with new data -> parity must be recomputed cleanly
        user2 = bytes((255 - i) & 0xFF for i in range(2048))
        cd_mode1.write_user_sector(buf, 0, user2)
        cd_mode1.verify_mode1_sector(buf.getvalue())

    def test_sector_patcher_no_flush_on_exception_and_skips_clean_reads(self):
        import tempfile
        import cd_mode1
        from sector_patcher import SectorPatcher

        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as tf:
            tmp_path = tf.name
        try:
            with open(tmp_path, "w+b") as f:
                cd_mode1.write_user_sector(f, 0, b"\xAA" * 2048)
                cd_mode1.write_user_sector(f, 1, b"\xBB" * 2048)

            # Exception inside context manager must NOT commit partial patch
            with self.assertRaises(RuntimeError):
                with SectorPatcher(tmp_path) as sp:
                    sp.patch(0, 0, b"\xAA\xAA", b"\x11\x22", "should abort")
                    raise RuntimeError("boom")

            with open(tmp_path, "rb") as f:
                self.assertEqual(cd_mode1.read_user_sector(f, 0)[:4], b"\xAA" * 4)

            # Corrupt sector 1's parity on disk, then only read it via get_sector() and exit cleanly
            with open(tmp_path, "r+b") as f:
                f.seek(2352 + 2100)
                f.write(b"\xFF")
            with SectorPatcher(tmp_path) as sp:
                _ = sp.get_sector(1)
            with open(tmp_path, "rb") as f:
                f.seek(2352 + 2100)
                self.assertEqual(f.read(1), b"\xFF")  # untouched clean read must NOT be rewritten
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_bps_roundtrip_equal_grow_shrink(self):
        import tempfile
        import create_bps_patch

        cases = [
            (b"A" * 70000 + b"B" * 1000, b"A" * 70000 + b"C" * 1000),  # equal
            (b"hello world" * 100, b"hello world" * 100 + b"EXTRA_TAIL_DATA" * 10),  # dst > src
            (b"0123456789" * 200, b"0123456789" * 50),  # dst < src
        ]
        for idx, (src, dst) in enumerate(cases):
            with tempfile.TemporaryDirectory() as td:
                sp = os.path.join(td, f"src_{idx}.bin")
                dp = os.path.join(td, f"dst_{idx}.bin")
                pp = os.path.join(td, f"patch_{idx}.bps")
                with open(sp, "wb") as f:
                    f.write(src)
                with open(dp, "wb") as f:
                    f.write(dst)
                create_bps_patch.create_bps(sp, dp, pp, metadata=f"case-{idx}")
                create_bps_patch.verify_bps(sp, dp, pp)

    def test_vram_bounds_and_all_cutscene_jsons_valid(self):
        import glob
        import json
        import subtitle_engine

        # Valid standard slot
        subtitle_engine.validate_vram_sub_spr(0x7A80, overlay_mode=False)
        # Invalid slots
        with self.assertRaises(ValueError):
            subtitle_engine.validate_vram_sub_spr(0x0B00, overlay_mode=False)
        with self.assertRaises(ValueError):
            subtitle_engine.validate_vram_sub_spr(0x1020, overlay_mode=False)  # unaligned
        with self.assertRaises(ValueError):
            subtitle_engine.validate_vram_sub_spr(0x7C00, overlay_mode=False)  # overflows 0x7F00

        sub_root = os.path.join(os.path.dirname(__file__), "..", "translation", "subtitles")
        files = sorted(glob.glob(os.path.join(sub_root, "*", "*.json")))
        self.assertGreater(len(files), 500)
        for path in files:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            overlay = bool(data.get("overlay_mode", False)) or os.path.basename(path).startswith("syscard_egg_")
            if "vram_sub_spr" in data:
                subtitle_engine.validate_vram_sub_spr(data["vram_sub_spr"], overlay_mode=overlay)
            for idx, cue in enumerate(data.get("cues", [])):
                if "vram_sub_spr" in cue:
                    try:
                        subtitle_engine.validate_vram_sub_spr(cue["vram_sub_spr"], overlay_mode=overlay)
                    except ValueError as exc:
                        self.fail(f"{path} cue {idx}: {exc}")

    def test_scan_scene_vram_fail_closed(self):
        import json
        import tempfile
        import scan_scene_vram

        # Invalid BAT pointer / unknown mode / truncated RLE must raise ValueError
        with self.assertRaises(ValueError):
            scan_scene_vram.decompress_bat_tiles(b"\x01", 0)
        with self.assertRaises(ValueError):
            scan_scene_vram.decompress_bat_tiles(b"\x02\x02\xC0\x00\x00", 0)
        with self.assertRaises(ValueError):
            scan_scene_vram.decompress_bat_tiles(b"\x04\x04\x40\x01", 0)

        # Uncovered cue must return [] instead of nearest shot
        shots = [{"shot_idx": 0, "start_sec": 0.0, "end_sec": 5.0, "free_slots": [0x7A80]}]
        self.assertEqual(scan_scene_vram.find_overlapping_shots(shots, 10.0, 12.0, 0.8), [])

        # Mesen profile without last_frame/end_frame must NOT invent +10s tail coverage
        prof = {
            "scene": "test",
            "total_shots": 2,
            "shots": [
                {"shot_idx": 0, "first_frame": 0, "sprite_ranges": [], "bat_ranges": []},
                {"shot_idx": 1, "first_frame": 600, "sprite_ranges": [], "bat_ranges": []},
            ],
        }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(prof, tf)
            tmp_prof = tf.name
        try:
            loaded = scan_scene_vram.load_mesen_profile_shots(tmp_prof)
            self.assertEqual(len(loaded), 2)
            self.assertAlmostEqual(loaded[-1]["end_sec"], loaded[-1]["start_sec"], places=5)
        finally:
            if os.path.exists(tmp_prof):
                os.remove(tmp_prof)


class TestVague2PrologueAndReconciliation(unittest.TestCase):
    """Regression tests for scenes.json parity and srt_to_subtitles metadata preservation."""

    def test_scenes_json_vram_matches_en_jsons(self):
        import json
        root = os.path.join(os.path.dirname(__file__), "..")
        with open(os.path.join(root, "translation", "subtitles", "scenes.json"), encoding="utf-8") as f:
            scenes = json.load(f)
        checked = 0
        for sc in scenes:
            jp = sc.get("json_path")
            if not jp or "vram_sub_spr" not in sc:
                continue
            full_jp = os.path.join(root, jp)
            if not os.path.exists(full_jp):
                continue
            with open(full_jp, encoding="utf-8") as f:
                data = json.load(f)
            if "vram_sub_spr" not in data:
                continue
            sv = int(sc["vram_sub_spr"], 16) if isinstance(sc["vram_sub_spr"], str) else sc["vram_sub_spr"]
            jv = data["vram_sub_spr"]
            self.assertEqual(sv, jv, f"{sc['name']}: scenes.json=0x{sv:04X} != {jp}=0x{jv:04X}")
            checked += 1
        self.assertGreater(checked, 0)

    def test_srt_to_subtitles_preserves_metadata_only_when_count_matches(self):
        import json
        import tempfile
        import srt_to_subtitles

        with tempfile.TemporaryDirectory() as td:
            jp = os.path.join(td, "scene.json")
            srt_same = os.path.join(td, "same.srt")
            srt_diff = os.path.join(td, "diff.srt")

            base = {
                "scene": "test",
                "vram_sub_spr": 0x7A80,
                "cues": [
                    {"start_sec": 1.0, "end_sec": 2.0, "line1": "Old 1", "line2": "", "vram_sub_spr": 0x5B80, "jp": "一", "speaker": "player"},
                    {"start_sec": 3.0, "end_sec": 4.0, "line1": "Old 2", "line2": "", "vram_sub_spr": 0x6CC0, "jp": "二", "speaker": "enemy"},
                ],
            }
            with open(jp, "w", encoding="utf-8") as f:
                json.dump(base, f)

            # Same cue count -> preserve vram_sub_spr, jp, speaker
            with open(srt_same, "w", encoding="utf-8") as f:
                f.write("1\n00:00:01,000 --> 00:00:02,500\nNew 1\n\n2\n00:00:03,000 --> 00:00:04,500\nNew 2\n")
            srt_to_subtitles.sync_srt_to_json(srt_same, jp)
            with open(jp, encoding="utf-8") as f:
                out_same = json.load(f)
            self.assertEqual(out_same["cues"][0]["vram_sub_spr"], 0x5B80)
            self.assertEqual(out_same["cues"][0]["jp"], "一")
            self.assertEqual(out_same["cues"][0]["speaker"], "player")
            self.assertEqual(out_same["cues"][1]["vram_sub_spr"], 0x6CC0)

            # Different cue count -> do NOT shift per-cue vram_sub_spr by index
            with open(srt_diff, "w", encoding="utf-8") as f:
                f.write("1\n00:00:01,000 --> 00:00:02,000\nOnly One\n")
            srt_to_subtitles.sync_srt_to_json(srt_diff, jp)
            with open(jp, encoding="utf-8") as f:
                out_diff = json.load(f)
            self.assertEqual(len(out_diff["cues"]), 1)
            self.assertEqual(out_diff["cues"][0]["vram_sub_spr"], 0x7A80)
            self.assertNotIn("jp", out_diff["cues"][0])


class TestVague3GameplayAndSyncFixes(unittest.TestCase):
    """Regression tests for Story Mode $60 guard, #66 HUD language source, and overlay wait_hud sync."""

    def test_b0_atk_pre_preserves_zp60_in_story_mode(self):
        import patch_battle_attacks as pba
        import subtitle_engine as se

        blob, labels = pba.build_bank0_launcher_only_hooks()
        b0_pre = labels["b0_atk_pre"]

        # Story Mode (TH_MODE = 0): sentinel $60 must stay untouched
        vm = se.MiniVM6280()
        vm.mem[pba.B0_HOOKS_ORIGIN : pba.B0_HOOKS_ORIGIN + len(blob)] = blob
        vm.mem[pba.TH_MODE] = 0x00
        vm.mem[0x2060] = 0x12
        vm.mem[0x20F7] = 0x00
        vm.mem[0x6065] = 0x60  # RTS stop marker
        vm.call(b0_pre)
        self.assertEqual(vm.mem[0x2060], 0x12)
        self.assertEqual(vm.mem[0x20F7], 0x0F)

        # Theater #66 Mode (TH_MODE = 4): $60 must be set to $30
        vm2 = se.MiniVM6280()
        vm2.mem[pba.B0_HOOKS_ORIGIN : pba.B0_HOOKS_ORIGIN + len(blob)] = blob
        vm2.mem[pba.TH_MODE] = 0x04
        vm2.mem[0x2060] = 0x12
        vm2.mem[0x20F7] = 0x00
        vm2.mem[0x6065] = 0x60  # RTS stop marker
        vm2.call(b0_pre)
        self.assertEqual(vm2.mem[0x2060], 0x30)
        self.assertEqual(vm2.mem[0x20F7], 0x0F)

        # Full subtitle hooks: TH_MODE=0, ATK_SUB_ACTIVE=0 preserves $60; active or TH_MODE=4 reserves $30
        fblob, flabels = pba.build_bank0_hooks()
        fb0_pre = flabels["b0_atk_pre"]
        for th_mode, atk_act, exp_60 in ((0, 0, 0x12), (0, 1, 0x30), (4, 0, 0x30)):
            vm3 = se.MiniVM6280()
            vm3.mem[pba.B0_HOOKS_ORIGIN : pba.B0_HOOKS_ORIGIN + len(fblob)] = fblob
            vm3.mem[pba.TH_MODE] = th_mode
            vm3.mem[pba.ATK_SUB_ACTIVE] = atk_act
            vm3.mem[0x2060] = 0x12
            vm3.mem[0x20F7] = 0x00
            vm3.mem[0x6065] = 0x60
            vm3.call(fb0_pre)
            self.assertEqual(vm3.mem[0x2060], exp_60)
            self.assertEqual(vm3.mem[0x20F7], 0x0F)

    def test_hud_pack_requires_target_track2(self):
        import patch_theater_mode as ptm
        from config import ORIG_TRACK2

        with self.assertRaises(FileNotFoundError):
            ptm.build_battle_attack_hud_pack(ORIG_TRACK2, "/nonexistent/missing_track2.bin", [])

    def test_preserve_ram_loader_compensates_wait_hud_drift(self):
        import json
        import tempfile
        import patch_opening_subtitles as pos
        import subtitle_engine as se

        spec = {
            "scene": "overlay_test",
            "title": "Overlay Test",
            "overlay_mode": True,
            "vram_sub_spr": 0x5C00,
            "cues": [
                {"start_sec": 0.2, "end_sec": 2.0, "line1": "Hello!", "line2": "", "vram_sub_spr": 0x5C00}
            ],
        }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(spec, tf)
            spec_path = tf.name
        try:
            payload, info = se.build_subtitle_payload(
                spec_path,
                sync_mode=0,
                overlay_mode=True,
                preserve_ram=True,
                vram_sub_spr=0x5C00,
            )
            labels = info["labels"]
            loader = pos.build_adpcm_scene_loader(
                44292,
                len(payload),
                include_init_calls=True,
                preserve_ram=True,
                call_adpcm=True,
                sub_labels=labels,
            )
            self.assertLessEqual(len(loader), 256)

            # Simulate 18 VSync frames spent waiting for $57 != 0 after $42BB starts ADPCM
            vm = se.MiniVM6280()
            vm.mem[se.BASE_ADDR : se.BASE_ADDR + len(payload)] = payload
            vm.mem[0x2051] = 0x68
            vm.mem[0x205C] = 0x10
            vm.mem[0x22A3] = 0x42
            vm.mem[0x2057] = 0x00
            vm.mem[0x7F00 : 0x7F00 + len(loader)] = loader
            # Stub BIOS/game calls: $E009 returns A=0, $4758/$427F RTS, $42BB advances $5C by 18 and sets $57=1, $4118 RTS
            vm.mem[0xE009 : 0xE00C] = bytes([0xA9, 0x00, 0x60])
            vm.mem[0x4758] = 0x60
            vm.mem[0x427F] = 0x60
            vm.mem[0x42BB : 0x42BB + 11] = bytes([
                0xA5, 0x5C, 0x18, 0x69, 18, 0x85, 0x5C,  # LDA $5C; CLC; ADC #18; STA $5C
                0xA9, 0x01, 0x85, 0x57,                   # LDA #1; STA $57
            ])
            vm.mem[0x42BB + 11] = 0x60
            vm.mem[0x4118] = 0x60
            # Stub $43D5 / $40F1 hooks called safely
            vm.mem[0x40F1] = 0x60
            vm.mem[0x410D] = 0x60

            # Stop right after built-in $42BB intercept at .wait_hud ($7F7C)
            vm.call(0x7F00, stop_at=0x7F7C, push_ret=True)
            # Simulate 18 VSync frames elapsed while waiting for Frame 0 $6301 to set $57 != 0
            vm.mem[0x205C] = (vm.mem[0x205C] + 18) & 0xFF
            vm.mem[0x2057] = 0x01
            vm.call(0x7F7C, push_ret=False)
            self.assertEqual(vm.mem[labels["sub_started"]], 1)
            self.assertEqual(vm.mem[labels["sub_prev_5c"]], 0x10)
            self.assertEqual(vm.mem[labels["sub_ad_sec"]], 0x42)

            # One SUB_VSYNC tick should catch up the 18 elapsed frames (~3.0 deciseconds)
            vm.call(se.CODE_ORIGIN + 3)
            sub_time = vm.mem[se.SUB_TIME_LO] | (vm.mem[se.SUB_TIME_HI] << 8)
            self.assertGreaterEqual(sub_time, 3, f"Expected SUB_TIME >= 3 ds after 18-frame wait_hud, got {sub_time}")
        finally:
            if os.path.exists(spec_path):
                os.remove(spec_path)

    def test_preserve_ram_loader_uses_sei_cli_around_sub_init_and_anchor(self):
        import json
        import tempfile
        import patch_opening_subtitles as pos
        import subtitle_engine as se

        spec = {
            "scene": "overlay_irq_test",
            "title": "Overlay IRQ Test",
            "overlay_mode": True,
            "vram_sub_spr": 0x5C00,
            "cues": [
                {"start_sec": 0.2, "end_sec": 2.0, "line1": "Hello!", "line2": "", "vram_sub_spr": 0x5C00}
            ],
        }
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(spec, tf)
            spec_path = tf.name
        try:
            payload, info = se.build_subtitle_payload(
                spec_path,
                sync_mode=0,
                overlay_mode=True,
                preserve_ram=True,
                vram_sub_spr=0x5C00,
            )
            labels = info["labels"]
            loader = pos.build_adpcm_scene_loader(
                44292,
                len(payload),
                include_init_calls=True,
                preserve_ram=True,
                call_adpcm=True,
                sub_labels=labels,
            )
            self.assertEqual(len(loader), 216)
            jsr_sub_init = bytes([0x20, se.CODE_ORIGIN & 0xFF, se.CODE_ORIGIN >> 8])
            idx = loader.find(jsr_sub_init)
            self.assertGreater(idx, 0)
            self.assertEqual(loader[idx - 1], 0x78, "Expected SEI (0x78) immediately before JSR SUB_INIT")
            jmp_idle = bytes([0x4C, 0x18, 0x41])
            jmp_idx = loader.find(jmp_idle, idx)
            self.assertGreater(jmp_idx, idx)
            self.assertEqual(loader[jmp_idx - 1], 0x58, "Expected CLI (0x58) immediately before JMP $4118")

            # Verify I flag is cleared (0) on exit for both $5C unchanged and $5C advanced
            for delta in (0, 10):
                vm = se.MiniVM6280()
                vm.mem[se.BASE_ADDR : se.BASE_ADDR + len(payload)] = payload
                vm.mem[0x2051] = 0x68
                vm.mem[0x205C] = 0x10
                vm.mem[0x22A3] = 0x42
                vm.mem[0x2057] = 0x00
                vm.mem[0x7F00 : 0x7F00 + len(loader)] = loader
                vm.mem[0xE009 : 0xE00C] = bytes([0xA9, 0x00, 0x60])
                vm.mem[0x4758] = 0x60
                vm.mem[0x427F] = 0x60
                vm.mem[0x42BB : 0x42BB + 5] = bytes([0xA9, 0x01, 0x85, 0x57, 0x60])
                vm.mem[0x4118] = 0x60
                vm.mem[0x40F1] = 0x60
                vm.mem[0x410D] = 0x60
                vm.call(0x7F00, stop_at=0x7F7C, push_ret=True)
                vm.mem[0x205C] = (vm.mem[0x205C] + delta) & 0xFF
                vm.mem[0x2057] = 0x01
                vm.call(0x7F7C, push_ret=False)
                self.assertEqual(vm.mem[labels["sub_started"]], 1 if delta else 0)
        finally:
            if os.path.exists(spec_path):
                os.remove(spec_path)


class TestCanonicalTimingsMigration(unittest.TestCase):
    """Regression tests for Option 1 canonical timing merge by stable cue ID."""

    def test_cutscene_merge_and_ending_p4_aligned_7_3(self):
        from config import SUPPORTED_LANGS, load_scene_subtitles

        for lang in SUPPORTED_LANGS:
            merged = load_scene_subtitles(f"translation/subtitles/{lang}/ending_p4.json")
            self.assertEqual(len(merged["cues"]), 2)
            self.assertEqual(merged["cues"][1]["id"], "c01")
            self.assertEqual(merged["cues"][1]["start_sec"], 5.8)
            self.assertEqual(merged["cues"][1]["end_sec"], 7.3, f"{lang}/ending_p4.json cue 1 end_sec mismatch")

        fr_pro = load_scene_subtitles("translation/subtitles/fr/prologue.json")
        self.assertEqual(fr_pro["vram_sub_spr"], 0x7A80)
        self.assertEqual(fr_pro["cues"][18]["id"], "c18")
        self.assertEqual(fr_pro["cues"][18]["start_sec"], 74.1)
        self.assertEqual(fr_pro["cues"][18]["end_sec"], 75.1)

    def test_merge_cues_by_id_fail_closed(self):
        from config import _merge_cues_by_id

        canon = [
            {"id": "c00", "start_sec": 1.0, "end_sec": 2.0, "vram_sub_spr": 0x7A80},
            {"id": "c01", "start_sec": 3.0, "end_sec": 4.0, "vram_sub_spr": 0x7A80},
        ]
        # Missing id
        with self.assertRaises(ValueError):
            _merge_cues_by_id(canon, [{"line1": "a"}, {"id": "c01", "line1": "b"}], "test")
        # Unknown id
        with self.assertRaises(ValueError):
            _merge_cues_by_id(canon, [{"id": "c00", "line1": "a"}, {"id": "c99", "line1": "b"}], "test")
        # Duplicate id
        with self.assertRaises(ValueError):
            _merge_cues_by_id(canon, [{"id": "c00", "line1": "a"}, {"id": "c00", "line1": "b"}], "test")
        # Count mismatch
        with self.assertRaises(ValueError):
            _merge_cues_by_id(canon, [{"id": "c00", "line1": "a"}], "test")
        # Order mismatch
        with self.assertRaises(ValueError):
            _merge_cues_by_id(canon, [{"id": "c01", "line1": "b"}, {"id": "c00", "line1": "a"}], "test")

    def test_battle_taunts_and_attacks_merge_for_fr(self):
        from config import load_battle_attacks, load_battle_taunts

        taunts = load_battle_taunts("translation/subtitles/fr/battle_taunts.json")
        first_battle = next(iter(taunts["battles"].values()))
        first_cue = next(c for cl in first_battle["clips"] for c in cl.get("cues", []))
        self.assertIn("id", first_cue)
        self.assertIn("start_sec", first_cue)
        self.assertIn("end_sec", first_cue)

        attacks = load_battle_attacks("translation/subtitles/fr/battle_attacks.json")
        atk_cue = next(c for cl in attacks["clips"] for c in cl.get("cues", []))
        self.assertIn("id", atk_cue)
        self.assertIn("start_sec", atk_cue)
        self.assertIn("end_sec", atk_cue)

    def test_write_guards_refuse_localized_subtitle_files(self):
        import profile_vram_mesen
        import scan_scene_vram
        import srt_to_subtitles

        fr_scene = "translation/subtitles/fr/prologue.json"
        with self.assertRaises(ValueError):
            scan_scene_vram.auto_audit_and_assign(fr_scene, auto_fix=True)
        with self.assertRaises(ValueError):
            profile_vram_mesen.audit_against_subtitles({"shots": []}, fr_scene, auto_fix=True)
        with self.assertRaises(ValueError):
            srt_to_subtitles.sync_srt_to_json("translation/subtitles/srt/prologue.srt", fr_scene)

    def test_cdda_audit_returns_false_on_collision(self):
        import json
        import tempfile
        from unittest import mock
        import scan_scene_vram

        spec = {
            "scene": "opening_chala",
            "abs_sec": 4598,
            "n_sec": 124,
            "sync_mode": 1,
            "style": "karaoke",
            "vram_sub_spr": 0x7A80,
            "cues": [
                {"id": "c00", "start_sec": 1.0, "end_sec": 2.0, "line1": "Test", "line2": "", "vram_sub_spr": 0x0B00}
            ],
        }
        fake_shots = [{
            "shot_idx": 0,
            "start_sec": 0.0,
            "end_sec": 10.0,
            "inherited_bg": False,
            "free_slots": [0x7A80],
            "cmd12_ranges": [],
            "unhandled_vram_cmds": [],
            "parse_errors": [],
        }]
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(spec, tf)
            tmp_json = tf.name
        try:
            with mock.patch.object(scan_scene_vram, "scan_cutscene_shots", return_value=fake_shots):
                ok = scan_scene_vram.auto_audit_and_assign(tmp_json, auto_fix=False)
            self.assertFalse(ok)
        finally:
            if os.path.exists(tmp_json):
                os.remove(tmp_json)

    def test_validate_translation_en_strict_includes_battle_files(self):
        import validate_translation

        rep = validate_translation.validate_language("en", strict_completeness=True)
        self.assertTrue(rep.ok, f"EN validation failed: {rep.errors}")
        self.assertEqual(rep.files_checked, 106)

    def test_smart_satb_clear_all_paths(self):
        import subtitle_engine as se

        smart_4f8a = se.build_smart_4f8a()
        self.assertEqual(len(smart_4f8a), 63)
        self.assertEqual(len(se.SMART_SATB_HOOK_BYTES), 34)

        def run_case(sub_active, sub_visible, zp5f, zp60):
            vm = se.MiniVM6280()
            vm.mem[0x4F8A : 0x4F8A + len(smart_4f8a)] = smart_4f8a
            vm.mem[se.SMART_SATB_HOOK_ADDR : se.SMART_SATB_HOOK_ADDR + len(se.SMART_SATB_HOOK_BYTES)] = se.SMART_SATB_HOOK_BYTES
            vm.write(se.SUB_ACTIVE, sub_active)
            vm.write(se.SUB_VISIBLE, sub_visible)
            vm.write_zp(0x5D, 0x00)
            vm.write_zp(0x5E, 0x0F)
            vm.write_zp(0x4E, 0x18)
            vm.write_zp(0x5F, zp5f)
            vm.write_zp(0x60, zp60)
            for w in range(0x0F00, 0x1000):
                vm.vram[w] = 0x1000 + (w & 0xFF)
            vm.call(se.SMART_SATB_HOOK_ADDR)
            self.assertEqual(vm.read_zp(0x5F), 0)
            self.assertEqual(vm.read_zp(0x60), 0)
            return vm

        # 1. SUB_ACTIVE=0 -> full 64-slot clear
        vm = run_case(0, 1, 0, 0x80)
        self.assertTrue(all(vm.vram[w] == 0 for w in range(0x0F00, 0x1000)))
        self.assertEqual(vm.read_zp(0x4E), 0x00)
        self.assertEqual(vm.read_zp(0xF7), 0x02)

        # 2. SUB_ACTIVE=1, SUB_VISIBLE=0 -> full 64-slot clear
        vm = run_case(1, 0, 0, 0x80)
        self.assertTrue(all(vm.vram[w] == 0 for w in range(0x0F00, 0x1000)))

        # 3. SUB_ACTIVE=1, SUB_VISIBLE=1, $5F=1 (overflow) -> full 64-slot clear
        vm = run_case(1, 1, 1, 0x80)
        self.assertTrue(all(vm.vram[w] == 0 for w in range(0x0F00, 0x1000)))

        # 4. SUB_ACTIVE=1, SUB_VISIBLE=1, $5F=0, $60=$30 (<= 12 slots) -> fast zero exit
        vm = run_case(1, 1, 0, 0x30)
        self.assertTrue(all(vm.vram[w] == 0x1000 + (w & 0xFF) for w in range(0x0F00, 0x1000)))

        # 5. SUB_ACTIVE=1, SUB_VISIBLE=1, $5F=0, $60=$80 -> keep 0..11, clear 12..31, leave 32..63 untouched
        vm = run_case(1, 1, 0, 0x80)
        self.assertTrue(all(vm.vram[w] == 0x1000 + (w & 0xFF) for w in range(0x0F00, 0x0F30)))
        self.assertTrue(all(vm.vram[w] == 0 for w in range(0x0F30, 0x0F80)))
        self.assertTrue(all(vm.vram[w] == 0x1000 + (w & 0xFF) for w in range(0x0F80, 0x1000)))
        self.assertEqual(vm.read_zp(0x4E), 0x00)
        self.assertEqual(vm.read_zp(0xF7), 0x02)

    def test_satb_rearm_and_sub_vsync_dcr_guard(self):
        import json
        import tempfile
        import subtitle_engine as se

        smart_4f8a = se.build_smart_4f8a()
        self.assertEqual(len(smart_4f8a), 63)
        self.assertEqual(se.SATB_CLR_DONE, 0x4FB4)
        self.assertEqual(se.SATB_REARM_ADDR, 0x4FB9)

        # 1. SATB_REARM with SUB_ACTIVE=1: sets DCR=$0010, clears $52, jumps to $410D
        vm = se.MiniVM6280()
        vm.mem[0x4F8A : 0x4F8A + len(smart_4f8a)] = smart_4f8a
        vm.mem[0x410D] = 0x60  # RTS stub for $410D epilogue
        vm.vdc_regs[0x0F] = 0x0000
        vm.write(se.SUB_ACTIVE, 1)
        vm.write_zp(0x52, 0x0F)
        vm.call(se.SATB_REARM_ADDR)
        self.assertEqual(vm.vdc_regs[0x0F], 0x0010)
        self.assertEqual(vm.read_zp(0x52), 0x00)

        # 2. SATB_REARM with SUB_ACTIVE=0: leaves DCR untouched ($0000), clears $52, jumps to $410D
        vm = se.MiniVM6280()
        vm.mem[0x4F8A : 0x4F8A + len(smart_4f8a)] = smart_4f8a
        vm.mem[0x410D] = 0x60
        vm.vdc_regs[0x0F] = 0x0000
        vm.write(se.SUB_ACTIVE, 0)
        vm.write_zp(0x52, 0x0F)
        vm.call(se.SATB_REARM_ADDR)
        self.assertEqual(vm.vdc_regs[0x0F], 0x0000)
        self.assertEqual(vm.read_zp(0x52), 0x00)

        # 3. SUB_VSYNC clears DCR ($0F) to $0000 in both cinema and overlay modes
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump({"cues": [{"start_sec": 1.0, "end_sec": 3.0, "line1": "TEST", "line2": ""}]}, tf)
            tmp_json = tf.name
        try:
            for overlay_mode in (False, True):
                payload, _ = se.build_subtitle_payload(tmp_json, sync_mode=0, overlay_mode=overlay_mode)
                vm = se.MiniVM6280()
                vm.mem[se.BASE_ADDR : se.BASE_ADDR + len(payload)] = payload
                vm.write(se.SUB_ACTIVE, 1)
                vm.vdc_regs[0x0F] = 0x0010
                vm.call(se.CODE_ORIGIN + 3)  # SUB_VSYNC
                self.assertEqual(
                    vm.vdc_regs[0x0F],
                    0x0000,
                    f"SUB_VSYNC did not clear DCR in overlay_mode={overlay_mode}",
                )
        finally:
            os.remove(tmp_json)


class TestScanSceneVramHelpers(unittest.TestCase):
    """ROM-free tests for scan_scene_vram range summarization and payload_only filtering."""

    def test_summarize_vram_ranges(self):
        import scan_scene_vram as sv

        # All free
        occ = [False] * 0x8000
        self.assertEqual(sv.summarize_vram_ranges(occ), ([], ["$1000..$7EFF"]))

        # All occupied
        occ_full = [True] * 0x8000
        self.assertEqual(sv.summarize_vram_ranges(occ_full), (["$1000..$7EFF"], []))

        # Split ranges: BG $1000..$2D7F occupied, $2D80..$2FFF free, SPR $3000..$7EFF occupied
        occ_split = [False] * 0x8000
        for w in range(0x1000, 0x2D80):
            occ_split[w] = True
        for w in range(0x3000, 0x7F00):
            occ_split[w] = True
        occ_r, free_r = sv.summarize_vram_ranges(occ_split)
        self.assertEqual(occ_r, ["$1000..$2D7F", "$3000..$7EFF"])
        self.assertEqual(free_r, ["$2D80..$2FFF"])

        # Empty slice guard
        self.assertEqual(sv.summarize_vram_ranges(occ, start=0x2000, end=0x2000), ([], []))

    def test_filter_jp_scenes_skips_payload_only(self):
        import scan_scene_vram as sv

        sample = [
            {"name": "Prologue", "abs_sec": 12683},
            {"name": "Overlay", "abs_sec": 8523, "overlay_mode": True},
            {"name": "Custom Egg", "abs_sec": 44260, "payload_only": True},
        ]
        jp = sv.filter_jp_scenes(sample)
        self.assertEqual([s["name"] for s in jp], ["Prologue", "Overlay"])

        # Also verify against loaded scenes.json catalog (ROM-free)
        real_jp = sv.filter_jp_scenes(sv.KNOWN_SCENES)
        self.assertEqual(len(real_jp), 98)
        self.assertFalse(any(s.get("payload_only") for s in real_jp))


class TestScanJpLiveBeetle(unittest.TestCase):
    """ROM-free tests for tools/scan_jp_live_beetle.py pure helpers."""

    def test_parse_vdc_from_savestate(self):
        import struct
        import scan_jp_live_beetle as sjl

        def field(name: str, payload: bytes) -> bytes:
            nb = name.encode("ascii")
            return bytes([len(nb)]) + nb + struct.pack("<I", len(payload)) + payload

        sat = [0] * 256
        sat[0] = 0x0080
        vram = [0] * 32768
        vram[0x1000] = 0x1234
        vdc_body = (
            field("CR", struct.pack("<H", 0x00C0))
            + field("MWR", struct.pack("<H", 0x0050))
            + field("VDR", struct.pack("<H", 0x00BF))
            + field("SATB", struct.pack("<H", 0x7F00))
            + field("SAT", struct.pack("<256H", *sat))
            + field("VRAM", struct.pack("<32768H", *vram))
            + b"\x00"
        )
        sec_hdr = b"VDC".ljust(32, b"\x00") + struct.pack("<I", len(vdc_body))
        blob = b"MDFNSVST" + b"\x00" * 24 + sec_hdr + vdc_body

        parsed = sjl.parse_vdc_from_savestate(blob)
        self.assertEqual(parsed["CR"], 0x00C0)
        self.assertEqual(parsed["MWR"], 0x0050)
        self.assertEqual(parsed["VDR"], 0x00BF)
        self.assertEqual(parsed["SATB"], 0x7F00)
        self.assertEqual(parsed["SAT"][0], 0x0080)
        self.assertEqual(parsed["VRAM"][0x1000], 0x1234)

    def test_analyze_sat_scanline_overflow(self):
        import scan_jp_live_beetle as sjl

        # 8 sprites of 32x16 (cg_x=2) on y=128..143 -> 16 cells (no overflow)
        sat_ok = [0] * 256
        for i in range(8):
            sat_ok[i * 4 + 0] = 128 + 64
            sat_ok[i * 4 + 1] = 32 + i * 16
            sat_ok[i * 4 + 3] = 0x0100  # 32px wide (2 cells)
        mc, ovf = sjl.analyze_sat_scanline_overflow(sat_ok)
        self.assertEqual(mc, 16)
        self.assertEqual(ovf, [])

        # 10 sprites of 32x16 on y=128..143 -> 20 cells (overflow on 16 lines)
        sat_ovf = list(sat_ok)
        for i in range(8, 10):
            sat_ovf[i * 4 + 0] = 128 + 64
            sat_ovf[i * 4 + 1] = 224
            sat_ovf[i * 4 + 3] = 0x0100
        mc2, ovf2 = sjl.analyze_sat_scanline_overflow(sat_ovf)
        self.assertEqual(mc2, 20)
        self.assertEqual(len(ovf2), 16)
        self.assertEqual(ovf2[0], 128)


class TestCompact12Blocks(unittest.TestCase):
    """ROM-free tests for compact_12_blocks=True (defeat_daimao2 Shot #2 arm fix)."""

    def test_compact_12_blocks_protects_block_13_and_reuses_sprite_11(self):
        import json, tempfile
        from pathlib import Path
        import subtitle_engine as se

        vram_base = 0x6500
        pat0 = vram_base >> 5
        with tempfile.TemporaryDirectory() as d:
            jp = Path(d) / "scene.json"
            jp.write_text(json.dumps({
                "scene": "test_compact",
                "vram_sub_spr": vram_base,
                "cues": [{"id": "c00", "start_sec": 0.5, "end_sec": 2.0, "line1": "Die!!", "line2": ""}],
            }), encoding="utf-8")

            # Use run_adpcm_scene_vm_test via a synthetic check on build_subtitle_payload + MiniVM6280
            payload, info = se.build_subtitle_payload(
                str(jp), sync_mode=0, track_bcd=0x02, par_hi=0x6B,
                vram_sub_spr=vram_base, compact_12_blocks=True,
            )
            vm = se.MiniVM6280()
            vm.mem[se.BASE_ADDR : se.BASE_ADDR + len(payload)] = payload
            # Sentinel at block 13 ($6800..$683F) simulating Piccolo Daimao's arm tile!
            for w in range(vram_base + 0x300, vram_base + 0x340):
                vm.vram[w] = 0xBEEF
            vm.write_zp(0x4D, 0xC0)
            vm.write_zp(0x5E, 0x0F)
            script_addr = se.BASE_ADDR + info["total_used"] - info["script_bytes"]
            vm.call(se.CODE_ORIGIN + 0)  # sub_init
            vm.write(se.SUB_ACTIVE, 1)
            vm.write(se.SUB_PTR_LO, script_addr & 0xFF)
            vm.write(se.SUB_PTR_HI, script_addr >> 8)
            vm.write(se.SUB_NEED_RND, 1)
            vm.call(se.CODE_ORIGIN + 9)  # sub_idle -> render_current_cue
            vm.write(se.SUB_READY, 2)
            vm.call(se.CODE_ORIGIN + 3)  # sub_vsync -> emit_satb_sub (2->1)
            vm.call(se.CODE_ORIGIN + 3)  # sub_vsync -> reveal (1->0)

            # Block 13 ($6800..$683F) must be 100% untouched!
            self.assertTrue(all(vm.vram[w] == 0xBEEF for w in range(vram_base + 0x300, vram_base + 0x340)))
            # Mask sprites (SATB entries 12..15 at $0F30..$0F3F) must point to Sprite 11 (pat0 + 22)
            for s in range(12, 16):
                self.assertEqual(vm.vram[0x0F00 + s * 4 + 2], pat0 + 22)

    def test_compact_12_blocks_rejects_long_line(self):
        import json, tempfile
        from pathlib import Path
        import subtitle_engine as se

        with tempfile.TemporaryDirectory() as d:
            jp = Path(d) / "too_wide.json"
            jp.write_text(json.dumps({
                "scene": "test_wide",
                "vram_sub_spr": 0x6500,
                "cues": [{
                    "id": "c00", "start_sec": 0.5, "end_sec": 2.0,
                    "line1": "This line is deliberately way too wide for compact mode", "line2": "",
                }],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                se.build_subtitle_payload(
                    str(jp), sync_mode=0, track_bcd=0x02, par_hi=0x6B,
                    vram_sub_spr=0x6500, compact_12_blocks=True,
                )


class TestBattleAttacksMapping(unittest.TestCase):
    def test_battle_attacks_playable_slots_match_rom(self):
        """Ensure all non-[CUT] battle attacks map to an ADPCM bank matching the JP $4758 slot table."""
        import json
        import cd_mode1
        import config

        ba_path = os.path.join(REPO_ROOT, "translation", "subtitles", "battle_attacks.json")
        with open(ba_path, "r", encoding="utf-8") as f:
            clips = json.load(f)["clips"]

        self.assertEqual(len(clips), 26)
        expected_unused = {
            "daimao_s2_c12",
            "daimao_s0_c11",
            "daimao_s2_c13",
            "tien2_s1_c11",
            "cell1_s2_c1",
        }
        actual_unused = {cl["id"] for cl in clips if cl.get("unused_in_game")}
        self.assertEqual(actual_unused, expected_unused)

        if not os.path.exists(config.ORIG_TRACK2):
            return

        playable = [cl for cl in clips if not cl.get("unused_in_game")]
        mod_slot_banks = {}
        with open(config.ORIG_TRACK2, "rb") as f:
            for mod_sec in sorted({cl["module_sec"] for cl in playable}):
                d = bytes(cd_mode1.read_user_sector(f, mod_sec))
                jsr_pos = d.find(b"\x20\x58\x47")
                self.assertGreaterEqual(jsr_pos, 3, f"Missing JSR $4758 in module {mod_sec}")
                self.assertEqual(d[jsr_pos - 3], 0xB9, f"Expected LDA abs,Y before JSR $4758 in module {mod_sec}")
                tbl_addr = d[jsr_pos - 2] | (d[jsr_pos - 1] << 8)
                tbl_off = tbl_addr - 0x8000
                tbl = list(d[tbl_off : tbl_off + 96])
                ptr_off = tbl_off + 96
                ptrs = []
                for si in range(8):
                    pa = d[ptr_off + si * 2] | (d[ptr_off + si * 2 + 1] << 8)
                    if 0x8000 <= pa < 0x8800 and (not ptrs or pa > ptrs[-1]):
                        ptrs.append(pa)
                    else:
                        break
                banks = []
                for pa in ptrs:
                    po = pa - 0x8000
                    rel = (d[po + 2] << 8) | d[po + 3]
                    banks.append(rel + config.CD_BASE_OFFSET)
                mod_slot_banks[mod_sec] = (tbl, banks)

        for cl in playable:
            tbl, banks = mod_slot_banks[cl["module_sec"]]
            aid = cl["attack_id_3d55"]
            loaded_slot = tbl[aid]
            self.assertLess(loaded_slot, len(banks), f"{cl['id']}: slot {loaded_slot} out of range")
            loaded_bank = banks[loaded_slot]
            allowed = {cl["bank_abs_sec"]} | {al["bank_abs_sec"] for al in cl.get("aliases", [])}
            self.assertIn(
                loaded_bank,
                allowed,
                f"{cl['id']} (mod {cl['module_sec']}, 3d55={aid}): "
                f"ROM loads slot {loaded_slot} (bank {loaded_bank}), expected one of {sorted(allowed)}",
            )

    def test_bank0_hooks_preserve_terminator_and_cut_labels_fit(self):
        """Verify B0_HOOKS_ORIGIN leaves a 0x00/0xFF terminator byte free on all 38 modules and [CUT] labels fit."""
        import cd_mode1
        import config
        import patch_battle_attacks as pba
        import patch_battle_taunts as pbt

        b0_blob, _ = pba.build_bank0_hooks()
        self.assertGreaterEqual(pba.B0_HOOKS_ORIGIN, 0x7F67)
        self.assertLessEqual(pba.B0_HOOKS_ORIGIN + len(b0_blob), pba.B0_HOOKS_MAX_END)

        if os.path.exists(config.ORIG_TRACK2):
            b0_tail_off = pba.B0_HOOKS_ORIGIN - 0x6000
            b0_sec_off = b0_tail_off // 2048
            b0_in_sec = b0_tail_off % 2048
            with open(config.ORIG_TRACK2, "rb") as f:
                for mod_sec in pbt.ALL_TAUNT_MODULE_SECTORS:
                    sec3 = cd_mode1.read_user_sector(f, mod_sec + b0_sec_off)
                    self.assertIn(
                        sec3[b0_in_sec - 1],
                        (0x00, 0xFF),
                        f"mod {mod_sec} missing 0x00/0xFF terminator before ${pba.B0_HOOKS_ORIGIN:04X}",
                    )
                    tail = sec3[b0_in_sec : b0_in_sec + len(b0_blob)]
                    self.assertTrue(
                        all(b in (0x00, 0xFF) for b in tail),
                        f"mod {mod_sec} Bank 0 tail not free at ${pba.B0_HOOKS_ORIGIN:04X}",
                    )

        for lang in ("en", "fr", "es-419", "pt-BR", "it", "de"):
            path = (
                os.path.join(REPO_ROOT, "translation", "subtitles", "battle_attacks.json")
                if lang == "en"
                else os.path.join(REPO_ROOT, "translation", "subtitles", lang, "battle_attacks.json")
            )
            clips = config.load_battle_attacks(path)["clips"]
            for cl in clips:
                lbl = cl["menu_label"]
                max_len = 22 if cl.get("unused_in_game") else 27
                self.assertLessEqual(len(lbl), max_len, f"[{lang}] {cl['id']} label too long: {lbl!r}")
                self.assertTrue(all(0x20 <= ord(c) <= 0x7E for c in lbl), f"[{lang}] {cl['id']} non-ASCII: {lbl!r}")


if __name__ == "__main__":
    unittest.main()
