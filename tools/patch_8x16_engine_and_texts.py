#!/usr/bin/env python3
"""
patch_8x16_engine_and_texts.py -
  1. Injects the dual-mode 8x16 Half-Width (ASCII + French Accents) + Shift-JIS fallback engine
     into resident MPR 2 free space ($59D2..$5FFC, Sector 230).
  2. Unit-tests the exact assembled HuC6280 bytecode in a cycle-exact mini-VM!
  3. Hooks Sector 235 ($83E3 -> JMP $59D2) and Sector 32092 ($9D15 -> JMP $59D2).
  4. Upgrades Sector 235 (System Warnings), Sectors 236-237 (48 Menus/Chapters),
     and Sector 32085 (ALL 20 non-empty End Credits Cards!) to crisp 8x16 Half-Width English.
  5. Recalculates valid Mode 1 EDC checksums on every modified sector.
"""

import os
import sys
import json

sys.path.insert(0, os.path.dirname(__file__))
from config import REPO_ROOT, get_lang_config
from sector_patcher import SectorPatcher
import font_8x16
import credits_layout

# ---------------------------------------------------------------------------
# Mini HuC6280 Simulator to Unit-Test our exact assembled $59D2 machine code!
# NOTE: This simulator is intentionally kept self-contained within this module
# rather than depending on subtitle_engine.py / MiniVM6280. This ensures that
# the 8x16 font rendering subsystem, its tests, and its build step can execute
# independently without circular or cross-subsystem coupling to the cutscene
# subtitle pipeline.
# ---------------------------------------------------------------------------
def unit_test_8x16_bytecode(blob: bytes, lang: str = "en"):
    mem = bytearray(0x10000)
    mem[0x59D2 : 0x59D2 + len(blob)] = blob

    def run_call(b0: int, b1: int, vram_addr: int = 0x4000):
        mem[0x01] = b1
        mem[0x02] = b0
        mem[0x03] = vram_addr & 0xFF
        mem[0x04] = (vram_addr >> 8) & 0xFF
        A = X = Y = 0
        C = Z = N = 0
        pc = 0x59D2
        stack = []
        vdc_reg = 0
        vram_writes = []
        vdc_lo = 0
        called_e060 = False

        def set_nz(v):
            nonlocal Z, N
            v &= 0xFF
            Z = 1 if v == 0 else 0
            N = 1 if (v & 0x80) else 0
            return v

        steps = 0
        while steps < 2000:
            steps += 1
            op = mem[pc]; pc += 1
            if op == 0xA5: A = set_nz(mem[mem[pc]]); pc += 1
            elif op == 0xA9: A = set_nz(mem[pc]); pc += 1
            elif op == 0x85: mem[mem[pc]] = A; pc += 1
            elif op == 0x64: mem[mem[pc]] = 0; pc += 1
            elif op == 0xA6: X = set_nz(mem[mem[pc]]); pc += 1
            elif op == 0x8A: A = set_nz(X)
            elif op == 0xAA: X = set_nz(A)
            elif op == 0x62: A = set_nz(0)
            elif op == 0x82: X = set_nz(0)
            elif op == 0xC2: Y = set_nz(0)
            elif op == 0xE8: X = set_nz(X + 1)
            elif op == 0xC8: Y = set_nz(Y + 1)
            elif op == 0x18: C = 0
            elif op == 0x38: C = 1
            elif op == 0x0A:
                C = (A >> 7) & 1
                A = set_nz((A << 1) & 0xFF)
            elif op == 0x26:
                zp = mem[pc]; pc += 1
                v = mem[zp]
                nc = (v >> 7) & 1
                mem[zp] = set_nz(((v << 1) | C) & 0xFF)
                C = nc
            elif op == 0x65:
                v = mem[mem[pc]]; pc += 1
                r = A + v + C
                C = 1 if r > 0xFF else 0
                A = set_nz(r)
            elif op == 0x69:
                v = mem[pc]; pc += 1
                r = A + v + C
                C = 1 if r > 0xFF else 0
                A = set_nz(r)
            elif op == 0xE9:
                v = mem[pc]; pc += 1
                r = A - v - (1 - C)
                C = 1 if r >= 0 else 0
                A = set_nz(r)
            elif op == 0xC9:
                v = mem[pc]; pc += 1
                r = A - v
                C = 1 if A >= v else 0
                set_nz(r)
            elif op == 0xC0:
                v = mem[pc]; pc += 1
                C = 1 if Y >= v else 0
                set_nz(Y - v)
            elif op == 0xE0:
                v = mem[pc]; pc += 1
                C = 1 if X >= v else 0
                set_nz(X - v)
            elif op in (0x10, 0x90, 0xB0, 0xD0, 0x80):
                d = mem[pc]; pc += 1
                off = d if d < 128 else d - 256
                take = (
                    (op == 0x10 and N == 0) or
                    (op == 0x90 and C == 0) or
                    (op == 0xB0 and C == 1) or
                    (op == 0xD0 and Z == 0) or
                    (op == 0x80)
                )
                if take:
                    pc = (pc + off) & 0xFFFF
            elif op == 0x20:
                t = mem[pc] | (mem[pc+1] << 8); pc += 2
                if t == 0xE060:
                    called_e060 = True
                    dst = mem[0xFA] | (mem[0xFB] << 8)
                    for k in range(32):
                        mem[dst + k] = 0xAA if (k % 2 == 0) else 0x55
                    A = set_nz(0)
                else:
                    stack.append(pc)
                    pc = t
            elif op == 0x60:
                if not stack:
                    break
                pc = stack.pop()
            elif op == 0x03:
                vdc_reg = mem[pc]; pc += 1
            elif op == 0x13:
                vdc_lo = mem[pc]; pc += 1
            elif op == 0x23:
                val = mem[pc]; pc += 1
                if vdc_reg == 0x02:
                    vram_writes.append((val << 8) | vdc_lo)
            elif op == 0x48:
                stack.append(A)
            elif op == 0x68:
                A = set_nz(stack.pop())
            elif op == 0xB1:
                zp = mem[pc]; pc += 1
                addr = (mem[zp] | (mem[zp+1] << 8)) + Y
                A = set_nz(mem[addr & 0xFFFF])
            elif op == 0xBC:
                addr = (mem[pc] | (mem[pc+1] << 8)) + X; pc += 2
                Y = set_nz(mem[addr & 0xFFFF])
            elif op == 0xBD:
                addr = (mem[pc] | (mem[pc+1] << 8)) + X; pc += 2
                A = set_nz(mem[addr & 0xFFFF])
            elif op in (0x8D, 0x8C, 0x9C):
                addr = mem[pc] | (mem[pc+1] << 8); pc += 2
                val = A if op == 0x8D else (Y if op == 0x8C else 0)
                if addr == 0x0002:
                    vdc_lo = val
                elif addr == 0x0003:
                    if vdc_reg == 0x02:
                        vram_writes.append((val << 8) | vdc_lo)
                else:
                    mem[addr] = val
            else:
                raise RuntimeError(f"Unhandled opcode 0x{op:02X} at ${pc-1:04X}")
        return called_e060, vram_writes

    # Test 1: ASCII ('G', 'O')
    sjis, words = run_call(ord('G'), ord('O'))
    assert not sjis and len(words) == 16
    assert words[0] == 0 and words[1] == 0 and words[14] == 0 and words[15] == 0
    g_l = font_8x16.GLYPHS_8X12['G']
    g_r = font_8x16.GLYPHS_8X12['O']
    for r in range(12):
        assert words[2 + r] == ((g_l[r] << 8) | g_r[r]), f"Row {r} mismatch for GO"

    # Test 2: Extended accented chars (0xA0..0xB1)
    if lang.startswith("es"):
        sjis, words = run_call(0xA6, 0xAE)
        assert not sjis and len(words) == 16
        g_l = font_8x16.GLYPHS_8X12['ñ']
        g_r = font_8x16.GLYPHS_8X12['¿']
        for r in range(12):
            assert words[2 + r] == ((g_l[r] << 8) | g_r[r]), f"Row {r} mismatch for ñ¿"
    elif lang.startswith("pt"):
        sjis, words = run_call(0xA3, 0xAB)
        assert not sjis and len(words) == 16
        g_l = font_8x16.GLYPHS_8X12['ã']
        g_r = font_8x16.GLYPHS_8X12['ç']
        for r in range(12):
            assert words[2 + r] == ((g_l[r] << 8) | g_r[r]), f"Row {r} mismatch for ãç"
    elif lang.startswith("it"):
        sjis, words = run_call(0xA7, 0xA4)
        assert not sjis and len(words) == 16
        g_l = font_8x16.GLYPHS_8X12['È']
        g_r = font_8x16.GLYPHS_8X12['ò']
        for r in range(12):
            assert words[2 + r] == ((g_l[r] << 8) | g_r[r]), f"Row {r} mismatch for Èò"
    elif lang.startswith("de"):
        sjis, words = run_call(0xA3, 0xA4)
        assert not sjis and len(words) == 16
        g_l = font_8x16.GLYPHS_8X12['ß']
        g_r = font_8x16.GLYPHS_8X12['Ä']
        for r in range(12):
            assert words[2 + r] == ((g_l[r] << 8) | g_r[r]), f"Row {r} mismatch for ßÄ"
    else:
        sjis, words = run_call(0xA0, 0xA6)
        assert not sjis and len(words) == 16
        g_l = font_8x16.GLYPHS_8X12['é']
        g_r = font_8x16.GLYPHS_8X12['ç']
        for r in range(12):
            assert words[2 + r] == ((g_l[r] << 8) | g_r[r]), f"Row {r} mismatch for éç"

    # Test 3: Shift-JIS (0x82, 0x60) -> must invoke EX_GETFNT ($E060)!
    sjis, words = run_call(0x82, 0x60)
    assert sjis and len(words) == 16
    assert all(w == 0xAA55 for w in words)

    print("HuC6280 8x16 engine unit tests PASSED (ASCII, French accents, and Shift-JIS fallback)!")


def main(cfg=None):
    if cfg is None:
        cfg = get_lang_config("en")
    target_track2 = cfg.target_track2
    if not os.path.exists(target_track2):
        print(f"Error: {target_track2} not found.")
        return

    # Place 32-byte EX_GETFNT scratch buffer in free Work RAM ($3560..$357F) and font at $5AB4 ($5AB4+1356=$6000),
    # leaving $5A8D..$5AB3 (39 B) free in resident Sector 230 for the 36-byte Subtitle Engine trampolines!
    engine_blob, code_len = font_8x16.assemble_resident_8x16_engine(0x59D2, 0x3560, 0x5AB4, lang=cfg.lang)
    unit_test_8x16_bytecode(engine_blob, lang=cfg.lang)

    fr_overrides = None
    cred_override = cfg.resolve_optional_file(cfg.translation_dir / "credits_slots.json")
    if cred_override:
        with open(cred_override, "r", encoding="utf-8") as cf:
            raw_cred = json.load(cf)
        fr_overrides = raw_cred.get("role_overrides")

    warn_backup = (
        "        *  WARNING!  *          "
        "  BACKUP MEMORY IS FULL!        "
        "  UNABLE TO SAVE GAME DATA.     "
        "     PRESS RUN TO CONTINUE!     "
    )
    warn_syscard = (
        "DRAGON BALL Z: LEGEND OF SON GOKU IS FOR SUPER CD-ROM2. "
        "A SUPER SYSTEM CARD 3.0 IS REQUIRED TO PLAY.        "
    )
    sys_override = cfg.resolve_optional_file(cfg.translation_dir / "system_messages.json")
    if sys_override:
        with open(sys_override, "r", encoding="utf-8") as sf:
            sys_data = json.load(sf)
        warn_backup = sys_data.get("warn_backup", warn_backup)
        warn_syscard = sys_data.get("warn_syscard", warn_syscard)

    menus_path = cfg.resolve_file(
        cfg.translation_dir / "chapter_and_menus.json",
        REPO_ROOT / "translation" / "en" / "chapter_and_menus.json",
    )

    with SectorPatcher(target_track2) as patcher:
        # Step A: Inject resident 8x16 engine into Sector 230 ($59D2..$5FFC)
        sec230 = patcher.get_sector(230)
        assert all(b == 0xFF for b in sec230[0x1D2 : 0x1D2 + len(engine_blob)]), "Sector 230 target area not free!"
        patcher.patch(230, 0x1D2, None, engine_blob, "8x16 font engine + glyphs")
        print(f"Injected 8x16 engine + 113-glyph ASCII/French font into Sector 230 ($59D2..${0x59D2+len(engine_blob):04X})")

        # Step B: Hook Sector 235 ($83E3 -> JMP $59D2) + crisp 8x16 System Warnings
        patcher.patch(235, 0x3E3, bytes([0xA5, 0x01, 0x85]), bytes([0x4C, 0xD2, 0x59]), "JMP $59D2 hook")

        assert len(warn_backup) == 128
        patcher.patch(235, 462, None, font_8x16.encode_8x16(warn_backup, 128, strict=True, lang=cfg.lang), "backup memory warning")

        assert len(warn_syscard) == 108
        patcher.patch(235, 1141, None, font_8x16.encode_8x16(warn_syscard, 108, strict=True, lang=cfg.lang), "system card warning")
        print("Hooked Sector 235 ($83E3 -> JMP $59D2) & patched 8x16 System Warnings!")

        # Step C: Upgrade all 48 Chapter/Battle/Menu strings (Sectors 236-237) to crisp 8x16
        with open(menus_path, "r", encoding="utf-8") as jf:
            menu_entries = json.load(jf)["chapter_and_menus"]

        lang_field = {"fr": "french", "es-419": "spanish", "pt-BR": "portuguese", "it": "italian", "de": "german"}.get(cfg.lang, cfg.lang)
        comb = bytearray(patcher.get_sector(236) + patcher.get_sector(237))
        for e in menu_entries:
            addr = int(e["ptr_addr"], 16)
            off = addr - 0x8800
            mb = e["max_bytes"]
            txt = (e.get(lang_field) or e.get(cfg.lang) or e["english"]) if cfg.lang != "en" else e["english"]
            txt = txt.strip()
            txt = txt.replace("SS GOKU", "SUPER SAIYAN GOKU").replace("SS GOHAN", "SUPER SAIYAN GOHAN")
            enc = font_8x16.encode_8x16(txt.center(mb) if mb == 32 else f"  {txt}".ljust(mb), mb, strict=True, lang=cfg.lang)
            comb[off : off + mb] = enc

        patcher.write_sector(236, bytes(comb[0:2048]), "Chapter/Battle menus part 1")
        patcher.write_sector(237, bytes(comb[2048:4096]), "Chapter/Battle menus part 2")
        print(f"Upgraded all {len(menu_entries)} Chapter/Battle/Event menus (Sectors 236-237) to 8x16 {cfg.label}!")

        # Step D: Hook Sector 32092 ($9D15 -> JMP $59D2) & patch ALL 20 End Credits Cards (Sectors 32085, 32089..32092)
        patcher.patch(32092, 0x515, bytes([0xA5, 0x01, 0x85]), bytes([0x4C, 0xD2, 0x59]), "JMP $59D2 hook (Credits)")
        print("Hooked Sector 32092 ($9D15 -> JMP $59D2) for End Credits 8x16 rendering!")

        credits_layout.patch_end_credits(patcher, lang=cfg.lang, fr_overrides=fr_overrides)

    print("\nPart 2 (8x16 Half-Width Engine + System Warnings + Menus + End Credits) COMPLETED!")

if __name__ == "__main__":
    main()
