#!/usr/bin/env python3
"""
patch_theater_mode.py - Injects a complete, self-contained Theater Mode into
Dragon Ball Z: Idainaru Son Gokuu Densetsu (PCE-CD).

Features:
  - Secret Title Screen trigger: press SELECT on the Title Screen -> opens Theater Mode!
  - All 64 chronological animated cutscene sequences (100% of all 101 cutscene modules on Track 02,
    plus the 4 Wrong System Card 3.0 Easter Eggs), including Opening Intro, Cha-La Head-Cha-La
    (with karaoke subtitles!), Prologue, all Story Intros, all Mid-Battle Events (incl. Freeza & Cell),
    all Victory Endings, Final Ending, End Credits, and all 12 Boss Defeat cutscenes.
  - Single-play (I / RUN) and Play-Saga (SELECT) modes; pressing RUN during any cutscene
    cleanly skips back to the Theater Menu (and cancels Play Saga).
  - Seamless multi-part chaining (no extra CD seek between sub-parts) + End Credits self-loop guard.
  - Full Backup RAM save-file protection (resets $2661=$FF and preserves $265E when returning to Title Screen).
  - Zero conflict with 8x16 text engine ($59D2..$5FFF) or Cutscene Subtitle Engine ($3545..$3FFF).

Architecture:
  1. Resident Sector 230 ($58AD..$59D1):
     - Compresses battle HUD RCR handler ($58AD) using HuC6280 ST1/ST2 -> frees 80+ contiguous bytes.
     - Places 49-byte Theater cmd-5 interceptor + 8-byte Theater Menu CD descriptor at $5988..$59C0.
  2. Resident Sector 227 ($414E..$414F):
     - Points cmd-5 jump table entry ($414E, used by 101/101 cutscenes on exit) to $5988.
  3. Title Screen (sec 4726 / 4730):
     - Hooks $8784 -> $6074 (free Bank 0 space) to check SELECT ($222D & $04).
  4. Standalone Theater Mode Scene (free trailing Track 02 sectors 44250..44253, 8 KB):
     - Crisp 32x28 8x8 tilemap UI with drop-shadow font, 5 VCE palettes, selection highlight bar,
       pagination, saga indicator, part counter, Play Saga auto-advance, and clean exit to Title.
"""

import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))
import bec_rle
import cd_mode1
import png_util
from subtitle_engine import (
    Asm6280,
    OVERLAY_RESTORE_ADDR,
    OVERLAY_RESTORE_BYTES,
    SMART_SATB_HOOK_ADDR,
    SMART_SATB_HOOK_BYTES,
    VSYNC_FB_HOOK_ADDR,
    VSYNC_FB_HOOK_BYTES,
)
from patch_battle_taunts import collect_all_battle_taunts
from config import ORIG_TRACK2, CD_BASE_OFFSET, REPO_ROOT, get_lang_config

CATALOG_PATH  = str(REPO_ROOT / "translation" / "theater_catalog.json")

THEATER_ABS_SEC    = 44250                 # Free trailing Track 02 sectors (44250..44253)
THEATER_REL_SEC    = THEATER_ABS_SEC - CD_BASE_OFFSET
THEATER_NUM_SECS   = 4                     # 4 sectors = 8,192 bytes (1 full Super CD RAM bank @ $6000..$7FFF)

EGG_ABS_SEC        = 44260                 # Free trailing Track 02 sectors (44260..44275) for 4 Wrong SysCard Easter Eggs!
EGG_NUM_SECS       = 16                    # 16 sectors = 32 KB (adapted copy of boot sec 231..246)

TAUNT_MENU_ABS_SEC  = 44384                # Free trailing Track 02 sectors (44384..44387) for 2nd Theater Menu (Battle Taunts)
TAUNT_MENU_NUM_SECS = 4                    # 4 sectors = 8,192 bytes

ATK_MENU_ABS_SEC    = 17057                # Free Track 02 sectors (17057..17060) for 3rd Theater Menu (Battle Attacks)
ATK_MENU_NUM_SECS   = 4                    # 4 sectors = 8,192 bytes

ATK_HUD_ABS_SEC     = 44376                # Free trailing Track 02 sectors (44376..44383) for #66 Battle Attack HUD Pack
ATK_HUD_NUM_SECS    = 8                    # 2 shared sectors (BAT + BG7000) + 6 per-battle sectors (9 x 1280 B)

# Maps each battle's taunt_b0_sec -> (Battle Event abs_sec, $43D5 HUD cmd_addr in Bank 0)
ATK_HUD_EVENTS = {
    3446: (9291,  0x63FD),  # daimao2
    3830: (8523,  0x639D),  # tao1
    3958: (8779,  0x63DD),  # tien1
    4214: (9163,  0x637D),  # daimao1
    4878: (10699, 0x63AB),  # freeza1
    6334: (9675,  0x63FD),  # tien2
    6951: (10059, 0x6426),  # piccolojr
    7347: (10443, 0x635D),  # vegeta
    7883: (21035, 0x639D),  # cell1
}

TITLE_ABS_SEC      = 4726
TITLE_REL_SEC      = TITLE_ABS_SEC - CD_BASE_OFFSET
TITLE_NUM_SECS     = 59

# Unused Work RAM bytes (cleared at boot by $4026 TAI; strictly outside $264D..$2662 Backup RAM save struct and $3545..$3FFF subtitle engine)
TH_MODE         = 0x2668  # 0 = normal game, 1 = Theater Single-play, 2 = Theater Play-Saga, 3 = Battle Taunts Test, 4 = Battle Attacks Test
TH_IDX          = 0x2669  # Selected catalog index (0..65)
TH_CHAIN        = 0x266A  # Remaining natural chain links for active cutscene (0..4)
TH_SCROLL       = 0x266B  # Top visible row in menu (0..50)
TH_TAUNT_IDX    = 0x266C  # Selected clip in Battle Taunts Menu (0..117)
TH_TAUNT_SCROLL = 0x266D  # Top visible row in Battle Taunts Menu (0..102)
TH_TAUNT_BG     = 0x266E  # Selected BG illustration index within current battle group (0..3)
TH_TAUNT_BANK   = 0x266F  # Forced ADPCM bank slot (0..7) when TH_MODE == 3
TH_TAUNT_CLIP   = 0x2670  # Forced ADPCM clip index (0..1) when TH_MODE == 3
ATK_SUB_ACTIVE  = 0x2671  # Battle Attack subtitle active flag (0/1)
TH_ATK_IDX      = 0x2672  # Selected clip in Battle Attacks Menu (0..26)
TH_ATK_SCROLL   = 0x2673  # Top visible row in Battle Attacks Menu (0..11)
ATK_WARMUP      = 0x2674  # Warmup frames before RUN/II exit when TH_MODE == 4
ATK_IN_SCENE    = 0x2675  # 1 when inside a full battle attack scene launched from #66

TH_CMD5_ADDR = 0x5988  # Resident Sector 230 address right after compressed $58AD RCR handler
CREDITS_B0_SEC = 32085  # End Credits Bank 0 (sector +3 = 32088, $7800..$7FFF)
CREDITS_EXIT_HOOK_ADDR = 0x7FE4  # Inside 29 B 0xFF free tail ($7FE3..$7FFF), preserving $7FE3 sentinel
VISIBLE_ROWS = 16
SAGA_WIDTH   = 12
TITLE_WIDTH  = 27


# ---------------------------------------------------------------------------
# Extended HuC6280 Two-Pass Assembler
# ---------------------------------------------------------------------------
class Asm6280Ex(Asm6280):
    def bit_imm(self, v):   self.emit(0x89, v & 0xFF)
    def eor_imm(self, v):   self.emit(0x49, v & 0xFF)
    def inc_a(self):        self.emit(0x1A)
    def nop(self):          self.emit(0xEA)
    def rol_zp(self, z):    self.emit(0x26, z)
    def ora_zp(self, z):    self.emit(0x05, z)
    def and_zp(self, z):    self.emit(0x25, z)
    def cmp_zp(self, z):    self.emit(0xC5, z)
    def adc_zp(self, z):    self.emit(0x65, z)
    def ldx_zp(self, z):    self.emit(0xA6, z)
    def lda_abs_y_off(self, a): self.emit_abs(0xB9, a)
    def emit_lo_byte(self, lbl):
        self.ops.append((self.pc, "lo_byte", lbl)); self.pc += 1
    def emit_hi_byte(self, lbl):
        self.ops.append((self.pc, "hi_byte", lbl)); self.pc += 1
    def lda_imm_lo(self, lbl):
        self.ops.append((self.pc, "imm_lo", lbl)); self.pc += 2
    def lda_imm_hi(self, lbl):
        self.ops.append((self.pc, "imm_hi", lbl)); self.pc += 2
    def adc_imm_lo(self, lbl):
        self.ops.append((self.pc, "adc_lo", lbl)); self.pc += 2
    def adc_imm_hi(self, lbl):
        self.ops.append((self.pc, "adc_hi", lbl)); self.pc += 2

    def link(self) -> bytes:
        out = bytearray()
        for pc, kind, data in self.ops:
            if kind == "raw":
                out.extend(data)
            elif kind == "abs":
                op, tgt = data
                addr = self.labels[tgt] if isinstance(tgt, str) else tgt
                out.extend([op, addr & 0xFF, (addr >> 8) & 0xFF])
            elif kind == "word":
                addr = self.labels[data] if isinstance(data, str) else data
                out.extend([addr & 0xFF, (addr >> 8) & 0xFF])
            elif kind == "lo_byte":
                addr = self.labels[data] if isinstance(data, str) else data
                out.append(addr & 0xFF)
            elif kind == "hi_byte":
                addr = self.labels[data] if isinstance(data, str) else data
                out.append((addr >> 8) & 0xFF)
            elif kind == "rel":
                op, tgt = data
                addr = self.labels[tgt] if isinstance(tgt, str) else tgt
                rel = addr - (pc + 2)
                assert -128 <= rel <= 127, f"Branch out of range at ${pc:04X} -> {tgt} ({rel})"
                out.append(op)
                out.append(rel & 0xFF)
            elif kind == "imm_lo":
                addr = self.labels[data] if isinstance(data, str) else data
                out.extend([0xA9, addr & 0xFF])
            elif kind == "imm_hi":
                addr = self.labels[data] if isinstance(data, str) else data
                out.extend([0xA9, (addr >> 8) & 0xFF])
            elif kind == "adc_lo":
                addr = self.labels[data] if isinstance(data, str) else data
                out.extend([0x69, addr & 0xFF])
            elif kind == "adc_hi":
                addr = self.labels[data] if isinstance(data, str) else data
                out.extend([0x69, (addr >> 8) & 0xFF])
            else:
                raise RuntimeError(f"Unknown asm kind: {kind}")
        return bytes(out)


def make_cd_desc(n_sec: int, abs_sec: int) -> bytes:
    rel = abs_sec - CD_BASE_OFFSET
    return bytes([
        n_sec & 0xFF,
        0x00, 0x00, 0x00,
        (rel >> 16) & 0xFF,
        (rel >> 8) & 0xFF,
        rel & 0xFF,
        0x06,
    ])


# ---------------------------------------------------------------------------
# 1. Compressed Battle HUD RCR Handler ($58AD) + Theater Interceptor ($5988)
# ---------------------------------------------------------------------------
def build_resident_rcr_and_theater_hook() -> tuple[bytes, dict]:
    """
    Re-assembles the resident Battle HUD RCR handler at $58AD using HuC6280 ST1/ST2
    (100% functionally identical to original $58AD..$59D1, verified by exhaustive VM diff),
    and places the Theater Mode cmd-5 interceptor + 8-byte CD descriptor at $5988..$59D1.
    """
    a = Asm6280Ex(0x58AD)
    a.label("rcr_entry")
    a.lda_zp(0x43)
    a.cmp_imm(2); a.beq("st2")
    a.cmp_imm(3); a.beq("st3")
    a.cmp_imm(4); a.beq("st4")
    a.cmp_imm(5); a.beq("st5")
    a.cmp_imm(6); a.beq("st6")
    a.jmp(0x410A)

    a.label("st2")
    a.st0(7); a.st1(0x00); a.st2(0x00)
    a.st0(8); a.st1(0xFF); a.st2(0x03)
    a.st0(6); a.st1(0x07); a.st2(0x01)
    a.bra("inc_exit")

    a.label("st3")
    a.st0(8); a.st1(0xFF); a.st2(0x03)
    a.st0(7); a.st1(0x00); a.st2(0x01)
    a.st0(6); a.st1(0x17); a.st2(0x01)
    a.bra("inc_exit")

    a.label("st4")
    a.st0(8); a.st1(0x0F); a.st2(0x00)
    a.st0(7); a.lda_zp(0x44); a.sta_abs(0x0002); a.lda_zp(0x45); a.sta_abs(0x0003)
    a.st0(6); a.st1(0x1F); a.st2(0x01)
    a.label("inc_exit")
    a.inc_zp(0x43)
    a.jmp(0x410A)

    a.label("st5")
    a.st0(8); a.st1(0x17); a.st2(0x00)
    a.st0(7); a.st1(0x00); a.st2(0x00)
    a.st0(6); a.st1(0x27); a.st2(0x01)
    a.bra("inc_exit")

    a.label("st6")
    a.lda_zp(0x52)
    a.bne("st6_cached")
    a.emit(0x73, 0xFB, 0x2E, 0x01, 0x2F, 0x02, 0x00)   # TII $2EFB, $2F01, 2
    a.emit(0x73, 0xFE, 0x2E, 0x03, 0x2F, 0x02, 0x00)   # TII $2EFE, $2F03, 2

    a.label("st6_cached")
    a.st0(7)
    a.lda_abs(0x2F01); a.sta_abs(0x0002)
    a.lda_abs(0x2F02); a.sta_abs(0x0003)
    a.st0(8)
    a.lda_abs(0x2F03); a.sta_abs(0x0002)
    a.lda_abs(0x2F04); a.sta_abs(0x0003)

    a.label("st6_rcr")
    a.st0(6); a.st1(0xF7); a.st2(0x00)
    a.lda_imm(2); a.sta_zp(0x43); a.jmp(0x410A)

    rcr_end = a.pc
    assert rcr_end <= SMART_SATB_HOOK_ADDR, f"Compressed RCR overflows SMART_SATB_HOOK_ADDR: ${rcr_end:04X} > ${SMART_SATB_HOOK_ADDR:04X}"
    if rcr_end < SMART_SATB_HOOK_ADDR:
        a.emit(*([0xFF] * (SMART_SATB_HOOK_ADDR - rcr_end)))
    a.label("smart_satb_hook")
    a.emit(*SMART_SATB_HOOK_BYTES)
    assert a.pc <= VSYNC_FB_HOOK_ADDR, f"Smart SATB hook overflows VSYNC_FB_HOOK_ADDR: ${a.pc:04X} > ${VSYNC_FB_HOOK_ADDR:04X}"
    if a.pc < VSYNC_FB_HOOK_ADDR:
        a.emit(*([0xFF] * (VSYNC_FB_HOOK_ADDR - a.pc)))
    a.label("vsync_fb_hook")
    a.emit(*VSYNC_FB_HOOK_BYTES)
    assert a.pc <= TH_CMD5_ADDR, f"VSync-FB hook overflows TH_CMD5_ADDR: ${a.pc:04X} > ${TH_CMD5_ADDR:04X}"
    if a.pc < TH_CMD5_ADDR:
        a.emit(*([0xFF] * (TH_CMD5_ADDR - a.pc)))

    # --- Theater Mode cmd-5 interceptor at exact $5988 ---
    a.label("th_cmd5")
    a.lda_abs(TH_MODE)
    a.beq("th_normal")        # Normal gameplay -> $4150 untouched
    a.lda_abs(0x222D)         # JOYTRG: did user press RUN ($08) to skip?
    a.bit_imm(0x08)
    a.bne("th_stop_mara")     # Yes -> cancel Marathon & return to Theater Menu!
    a.lda_abs(TH_CHAIN)       # Natural end: any chained sub-parts left?
    a.beq("th_to_menu")       # 0 left -> chain finished -> return to Theater Menu!
    a.dec_abs(TH_CHAIN)       # Still in multi-part chain -> let next sub-part load!
    a.label("th_normal")
    a.jmp(0x4150)

    a.label("th_stop_mara")
    a.lda_imm(0x01)
    a.sta_abs(TH_MODE)        # Downgrade Marathon (2) -> Single (1) so menu stays open
    a.label("th_to_menu")
    a.stz_abs(TH_CHAIN)
    a.lda_imm_lo("th_desc")
    a.sta_zp(0x7E)
    a.lda_imm_hi("th_desc")
    a.sta_zp(0x7F)
    a.lda_imm(0x1F)           # Resident bank $1F ($4000..$5FFF)
    a.sta_zp(0x80)
    a.jmp(0x4150)

    a.label("th_desc")
    a.emit(*make_cd_desc(THEATER_NUM_SECS, THEATER_ABS_SEC))

    assert a.pc <= OVERLAY_RESTORE_ADDR, f"Theater hook overflows OVERLAY_RESTORE_ADDR: ${a.pc:04X} > ${OVERLAY_RESTORE_ADDR:04X}"
    if a.pc < OVERLAY_RESTORE_ADDR:
        a.emit(*([0xFF] * (OVERLAY_RESTORE_ADDR - a.pc)))
    a.label("overlay_ram_restore")
    a.emit(*OVERLAY_RESTORE_BYTES)

    end_addr = a.pc
    assert end_addr <= 0x59D2, f"Theater hook overflows $59D2 (8x16 engine): ${end_addr:04X}"
    if end_addr < 0x59D2:
        a.emit(*([0xFF] * (0x59D2 - end_addr)))

    blob = a.link()
    assert len(blob) == 0x59D2 - 0x58AD
    return blob, {
        "rcr_end": rcr_end,
        "th_cmd5": a.labels["th_cmd5"],
        "th_desc": a.labels["th_desc"],
        "end_addr": end_addr,
        "free_left": 0x59D2 - end_addr,
    }


# ---------------------------------------------------------------------------
# 2. Title Screen Secret Trigger Hook (sec 4726 Bank 0 @ $6074)
# ---------------------------------------------------------------------------
def build_title_hook() -> tuple[bytes, dict]:
    """
    Placed at $6074 in free Bank 0 space of Title Screen (sec 4726).
    Bank 1 $8784 (Title Screen main input check) jumps here:
      - SELECT pressed on Title Screen ($222D & #$04 != 0) -> opens Theater Mode!
      - Otherwise: runs exact original RUN check ($222D & #$08 -> $878E, else $8813).
    """
    a = Asm6280Ex(0x6074)
    a.label("title_hook")
    a.lda_abs(0x222D)         # Pad 1 newly pressed buttons
    a.bit_imm(0x04)           # SELECT ($04) -> open Theater Mode!
    a.bne("enter_theater")
    a.bit_imm(0x08)           # RUN ($08) -> normal Title Screen start!
    a.bne("normal_run")
    a.jmp(0x8813)
    a.label("normal_run")
    a.jmp(0x878E)

    a.label("enter_theater")
    a.lda_imm(0x02)
    a.ldy_imm(0x00)
    a.jsr(0x4896)             # Confirm SFX
    a.jsr(0x4300)             # Display OFF cleanly
    a.jsr(0x4887)             # Stop Title BGM/ADPCM
    a.lda_imm(0x01)
    a.sta_abs(TH_MODE)        # TH_MODE = 1 (Theater Menu active)
    a.stz_abs(TH_IDX)         # Start at index 0
    a.stz_abs(TH_CHAIN)
    a.stz_abs(TH_SCROLL)
    a.lda_imm_lo("th_desc_t")
    a.sta_zp(0x7E)
    a.lda_imm_hi("th_desc_t")
    a.sta_zp(0x7F)
    a.stz_zp(0x80)            # Bank 0 of Title Screen ($6000..$7FFF)
    a.lda_imm(0x01)
    a.sta_abs(0x264B)         # cmd 1 -> $415F -> CD_READ Theater Menu!
    a.lda_imm(0xF1)
    a.sta_zp(0x53)
    a.lda_imm(0x40)
    a.sta_zp(0x54)
    a.stz_zp(0x5A)
    a.stz_zp(0x57)
    a.jmp(0x40F1)

    a.label("th_desc_t")
    a.emit(*make_cd_desc(THEATER_NUM_SECS, THEATER_ABS_SEC))
    blob = a.link()
    return blob, a.labels


def build_credits_exit_hook() -> tuple[bytes, dict]:
    """
    17-byte hook at $7FE4 in End Credits Bank 0 (sec 32088, free tail $7FE3..$7FFF):
    Replaces $7F2E (LDA $33; BEQ $7F58) with JMP $7FE4; NOP.
      - If $33 != 0: normal exit ($7F32 with original A = $33).
      - If $33 == 0 and TH_MODE == 0 (Story Mode): vanilla unskippable ($7F58 RTS).
      - If $33 == 0 and TH_MODE != 0 (Theater Mode): exit with A = 1 -> $7F32 -> cmd 5 -> $5988 -> Theater Menu.
    """
    a = Asm6280Ex(CREDITS_EXIT_HOOK_ADDR)
    a.label("ec_exit_hook")
    a.lda_zp(0x33)
    a.bne("ec_do_exit")
    a.lda_abs(TH_MODE)
    a.beq("ec_skip")
    a.lda_imm(0x01)
    a.label("ec_do_exit")
    a.jmp(0x7F32)
    a.label("ec_skip")
    a.jmp(0x7F58)
    blob = a.link()
    assert CREDITS_EXIT_HOOK_ADDR + len(blob) <= 0x8000
    return blob, a.labels


# ---------------------------------------------------------------------------
# 2b. Wrong System Card 3.0 Easter Egg Module (16 sectors @ sec 44260..44275)
# ---------------------------------------------------------------------------
def build_syscard_easter_egg(orig_boot_16secs: bytes) -> tuple[bytes, dict]:
    """
    Adapts a standalone copy of boot sectors 231..246 (16 sectors = 32 KB) so all 4
    hidden Wrong System Card 3.0 Easter Eggs (sprites + spoken ADPCM voices!) can be
    watched directly from Theater Mode on a Super System Card 3.0 without touching
    Backup RAM or resetting the console:
      - $6000 -> JMP $6380 (cold-boot VDC reset via $4368 + 20-frame input warmup -> $6029)
      - $602F -> NOP x3 (skip $62D1 Backup RAM check so $265E & saves stay 100% intact)
      - $6032 -> LDA TH_IDX ($2669) instead of $2654 (entries 61..64 -> variants 0..3!)
      - $609B, $60D9, $6117, $6173 -> JMP egg_vsync_tail (I/II/RUN exits cleanly via cmd 5!)
    """
    assert len(orig_boot_16secs) == EGG_NUM_SECS * 2048
    buf = bytearray(orig_boot_16secs)

    # Assemble init + exit trampoline at $6380 (free $FF area in sec 231: $6373..$6800!)
    assert all(b == 0xFF for b in buf[0x380:0x500]), "sec 231 $6380..$64FF not free!"
    a = Asm6280Ex(0x6380)
    a.label("egg_entry")
    a.jsr(0x42DB)             # Disable VSync IRQ
    a.jsr(0x4368)             # Full cold-boot VDC/VCE/scroll/SATB reset!
    a.lda_imm(0x80); a.sta_abs(0x2F05)
    a.stz_abs(0x2DC9)
    a.stz_abs(0x2D8F)
    a.stz_abs(0x2D90)
    a.lda_imm(20); a.sta_zp(0x0F)   # 20-frame (~0.33s) input warmup
    a.stz_zp(0x0D)                  # ADPCM voice state: 0=wait start, 1=playing, 2..61=1s grace
    a.lda_imm(0x29); a.sta_zp(0x53)
    a.lda_imm(0x60); a.sta_zp(0x54) # VSync -> $6029 (Wrong SysCard dispatcher!)

    # Load variant-specific subtitle payload ($3545..$3FFF, 2747 B = $0ABB) via bounded 5-retry CD_READ
    a.lda_abs(TH_IDX)
    a.and_imm(0x03)
    a.tax()
    a.lda_imm(0x05); a.sta_zp(0x0E) # retry counter = 5 in $0E
    a.label("egg_cd_retry")
    a.lda_imm(0xBB); a.sta_zp(0xF8) # _al = <2747
    a.lda_imm(0x0A); a.sta_zp(0xF9) # _ah = >2747
    a.lda_imm(0x45); a.sta_zp(0xFA) # _bl = <$3545
    a.lda_imm(0x35); a.sta_zp(0xFB) # _bh = >$3545
    a.lda_abs_x("egg_sec_hi"); a.sta_zp(0xFC)
    a.lda_abs_x("egg_sec_md"); a.sta_zp(0xFD)
    a.lda_abs_x("egg_sec_lo"); a.sta_zp(0xFE)
    a.stz_zp(0xFF)                  # _dh = $00 (byte-count local RAM read)
    a.jsr(0xE009)                   # CD_READ
    a.cmp_imm(0x00)
    a.beq("egg_cd_ok")
    a.dec_zp(0x0E)
    a.bne("egg_cd_retry")
    a.bra("egg_cd_giveup")

    a.label("egg_cd_ok")
    a.jsr(0x355C)                   # SUB_INIT (starts overlay subtitle engine!)
    a.label("egg_cd_giveup")
    a.jsr(0x42BB)
    a.jmp(0x4118)

    a.label("egg_vsync_tail")
    a.lda_zp(0x0F)
    a.beq("egg_chk_btn")
    a.dec_zp(0x0F)
    a.jmp(0x40F1)

    a.label("egg_chk_btn")
    a.lda_abs(0x222D)
    a.bit_imm(0x0B)           # I ($01), II ($02), or RUN ($08) exits back to Theater Menu!
    a.bne("egg_exit")
    # Check hardware ADPCM playback status ($180D & $20 or $180C & $08)
    a.lda_abs(0x180D); a.and_imm(0x20); a.bne("egg_adpcm_on")
    a.lda_abs(0x180C); a.and_imm(0x08); a.bne("egg_adpcm_on")
    a.lda_zp(0x0D); a.beq("egg_stay")
    a.inc_zp(0x0D)
    a.lda_zp(0x0D); a.cmp_imm(62); a.bcc("egg_stay")
    a.bra("egg_exit")

    a.label("egg_adpcm_on")
    a.lda_imm(0x01); a.sta_zp(0x0D)
    a.bra("egg_stay")

    a.label("egg_exit")
    a.jsr(0x4300)             # Display OFF
    a.stz_abs(0x3549)         # SUB_ACTIVE = 0 (clean subtitle deactivation)
    a.lda_imm(0x05)
    a.sta_abs(0x264B)         # cmd 5 -> Resident $5988 -> Theater Menu!
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.stz_zp(0x5A);  a.stz_zp(0x57)
    a.label("egg_stay")
    a.jmp(0x40F1)

    # Variant -> payload relative sector (abs_sec - 225):
    # var 0 (#61, syscard_egg_4) = 16937, var 1 (#62, egg_3) = 16935,
    # var 2 (#63, egg_2) = 16933, var 3 (#64, egg_1) = 16931
    egg_rel_secs = [s - 225 for s in (16937, 16935, 16933, 16931)]
    a.label("egg_sec_hi"); a.emit(*[(s >> 16) & 0xFF for s in egg_rel_secs])
    a.label("egg_sec_md"); a.emit(*[(s >> 8) & 0xFF for s in egg_rel_secs])
    a.label("egg_sec_lo"); a.emit(*[s & 0xFF for s in egg_rel_secs])

    tramp = a.link()
    assert len(tramp) <= 0x180
    buf[0x380 : 0x380 + len(tramp)] = tramp

    # Patch sec 231 entry ($6000) -> JMP $6380
    assert buf[0x000:0x003] == bytes([0x20, 0xDB, 0x42])
    buf[0x000:0x003] = bytes([0x4C, 0x80, 0x63])
    # Skip $602F: JSR $62D1 (Backup RAM check) -> NOP x3
    assert buf[0x02F:0x032] == bytes([0x20, 0xD1, 0x62])
    buf[0x02F:0x032] = bytes([0xEA, 0xEA, 0xEA])
    # Select variant via TH_IDX ($2669) instead of $2654
    assert buf[0x032:0x035] == bytes([0xAD, 0x54, 0x26])
    buf[0x032:0x035] = bytes([0xAD, TH_IDX & 0xFF, TH_IDX >> 8])
    # Hook all 4 variant VSync loops ($609B, $60D9, $6117, $6173) -> JMP egg_vsync_tail
    tail_addr = a.labels["egg_vsync_tail"]
    for jmp_off in (0x09B, 0x0D9, 0x117, 0x173):
        assert buf[jmp_off : jmp_off + 3] == bytes([0x4C, 0xF1, 0x40]), f"Egg JMP mismatch at ${0x6000+jmp_off:04X}"
        buf[jmp_off : jmp_off + 3] = bytes([0x4C, tail_addr & 0xFF, tail_addr >> 8])

    return bytes(buf), a.labels


# ---------------------------------------------------------------------------
# 3. Crisp 8x8 Drop-Shadow Font Data (96 chars: 0x20..0x7F, precomputed p0/p1)
# ---------------------------------------------------------------------------
# Crisp 6x7 Arcade Font (7 rows per glyph: rows 0..6; row 7 ALWAYS blank for clean 1-2px line spacing!)
ARCADE_FONT_6X7 = {
    " ": [0x00,0x00,0x00,0x00,0x00,0x00,0x00],
    "!": [0x18,0x18,0x18,0x18,0x00,0x18,0x00],
    '"': [0x66,0x66,0x24,0x00,0x00,0x00,0x00],
    "#": [0x24,0x7E,0x24,0x24,0x7E,0x24,0x00],
    "$": [0x18,0x3E,0x60,0x3C,0x06,0x7C,0x18],
    "%": [0x62,0x64,0x08,0x10,0x26,0x46,0x00],
    "&": [0x38,0x64,0x38,0x6C,0x64,0x3A,0x00],
    "'": [0x18,0x18,0x30,0x00,0x00,0x00,0x00],
    "(": [0x0C,0x18,0x30,0x30,0x18,0x0C,0x00],
    ")": [0x30,0x18,0x0C,0x0C,0x18,0x30,0x00],
    "*": [0x00,0x54,0x38,0x7C,0x38,0x54,0x00],
    "+": [0x00,0x18,0x18,0x7E,0x18,0x18,0x00],
    ",": [0x00,0x00,0x00,0x00,0x18,0x18,0x30],
    "-": [0x00,0x00,0x00,0x7C,0x00,0x00,0x00],
    ".": [0x00,0x00,0x00,0x00,0x18,0x18,0x00],
    "/": [0x04,0x08,0x10,0x20,0x40,0x00,0x00],
    "0": [0x3C,0x66,0x6E,0x76,0x66,0x3C,0x00],
    "1": [0x18,0x38,0x18,0x18,0x18,0x7E,0x00],
    "2": [0x3C,0x66,0x0C,0x18,0x30,0x7E,0x00],
    "3": [0x3C,0x66,0x1C,0x06,0x66,0x3C,0x00],
    "4": [0x0C,0x1C,0x3C,0x6C,0x7E,0x0C,0x00],
    "5": [0x7E,0x60,0x7C,0x06,0x66,0x3C,0x00],
    "6": [0x3C,0x60,0x7C,0x66,0x66,0x3C,0x00],
    "7": [0x7E,0x06,0x0C,0x18,0x18,0x18,0x00],
    "8": [0x3C,0x66,0x3C,0x66,0x66,0x3C,0x00],
    "9": [0x3C,0x66,0x3E,0x06,0x0C,0x38,0x00],
    ":": [0x00,0x18,0x18,0x00,0x18,0x18,0x00],
    ";": [0x00,0x18,0x18,0x00,0x18,0x18,0x30],
    "<": [0x0C,0x18,0x30,0x18,0x0C,0x00,0x00],
    ">": [0x30,0x18,0x0C,0x18,0x30,0x00,0x00],
    "?": [0x3C,0x66,0x0C,0x18,0x00,0x18,0x00],
    "@": [0x3C,0x66,0x6E,0x6A,0x60,0x3C,0x00],
    "A": [0x18,0x3C,0x66,0x7E,0x66,0x66,0x00],
    "B": [0x7C,0x66,0x7C,0x66,0x66,0x7C,0x00],
    "C": [0x3C,0x66,0x60,0x60,0x66,0x3C,0x00],
    "D": [0x78,0x6C,0x66,0x66,0x6C,0x78,0x00],
    "E": [0x7E,0x60,0x7C,0x60,0x60,0x7E,0x00],
    "F": [0x7E,0x60,0x7C,0x60,0x60,0x60,0x00],
    "G": [0x3C,0x60,0x6E,0x66,0x66,0x3E,0x00],
    "H": [0x66,0x66,0x7E,0x66,0x66,0x66,0x00],
    "I": [0x3C,0x18,0x18,0x18,0x18,0x3C,0x00],
    "J": [0x1E,0x0C,0x0C,0x6C,0x6C,0x38,0x00],
    "K": [0x66,0x6C,0x78,0x6C,0x66,0x66,0x00],
    "L": [0x60,0x60,0x60,0x60,0x60,0x7E,0x00],
    "M": [0x63,0x77,0x7F,0x6B,0x63,0x63,0x00],
    "N": [0x66,0x76,0x7E,0x6E,0x66,0x66,0x00],
    "O": [0x3C,0x66,0x66,0x66,0x66,0x3C,0x00],
    "P": [0x7C,0x66,0x66,0x7C,0x60,0x60,0x00],
    "Q": [0x3C,0x66,0x66,0x6E,0x3C,0x0E,0x00],
    "R": [0x7C,0x66,0x66,0x7C,0x6C,0x66,0x00],
    "S": [0x3C,0x60,0x3C,0x06,0x66,0x3C,0x00],
    "T": [0x7E,0x18,0x18,0x18,0x18,0x18,0x00],
    "U": [0x66,0x66,0x66,0x66,0x66,0x3C,0x00],
    "V": [0x66,0x66,0x66,0x66,0x3C,0x18,0x00],
    "W": [0x63,0x63,0x6B,0x7F,0x77,0x63,0x00],
    "X": [0x66,0x3C,0x18,0x3C,0x66,0x66,0x00],
    "Y": [0x66,0x66,0x3C,0x18,0x18,0x18,0x00],
    "Z": [0x7E,0x0C,0x18,0x30,0x60,0x7E,0x00],
    "[": [0x3C,0x30,0x30,0x30,0x30,0x3C,0x00],
    "\\": [0x40,0x20,0x10,0x08,0x04,0x00,0x00],
    "]": [0x3C,0x0C,0x0C,0x0C,0x0C,0x3C,0x00],
    "^": [0x18,0x3C,0x66,0x00,0x00,0x00,0x00],
    "`": [0x30,0x18,0x00,0x00,0x00,0x00,0x00],
    "a": [0x00,0x3C,0x06,0x3E,0x66,0x3E,0x00],
    "b": [0x60,0x60,0x7C,0x66,0x66,0x7C,0x00],
    "c": [0x00,0x3C,0x60,0x60,0x66,0x3C,0x00],
    "d": [0x06,0x06,0x3E,0x66,0x66,0x3E,0x00],
    "e": [0x00,0x3C,0x66,0x7E,0x60,0x3C,0x00],
    "f": [0x1C,0x30,0x7C,0x30,0x30,0x30,0x00],
    "g": [0x00,0x3E,0x66,0x3E,0x06,0x3C,0x00],
    "h": [0x60,0x60,0x7C,0x66,0x66,0x66,0x00],
    "i": [0x18,0x00,0x38,0x18,0x18,0x3C,0x00],
    "j": [0x0C,0x00,0x1C,0x0C,0x6C,0x38,0x00],
    "k": [0x60,0x66,0x6C,0x78,0x6C,0x66,0x00],
    "l": [0x38,0x18,0x18,0x18,0x18,0x3C,0x00],
    "m": [0x00,0x76,0x7F,0x6B,0x63,0x63,0x00],
    "n": [0x00,0x7C,0x66,0x66,0x66,0x66,0x00],
    "o": [0x00,0x3C,0x66,0x66,0x66,0x3C,0x00],
    "p": [0x00,0x7C,0x66,0x7C,0x60,0x60,0x00],
    "q": [0x00,0x3E,0x66,0x3E,0x06,0x06,0x00],
    "r": [0x00,0x6E,0x76,0x60,0x60,0x60,0x00],
    "s": [0x00,0x3E,0x60,0x3C,0x06,0x7C,0x00],
    "t": [0x30,0x7C,0x30,0x30,0x36,0x1C,0x00],
    "u": [0x00,0x66,0x66,0x66,0x66,0x3E,0x00],
    "v": [0x00,0x66,0x66,0x66,0x3C,0x18,0x00],
    "w": [0x00,0x63,0x6B,0x7F,0x77,0x63,0x00],
    "x": [0x00,0x66,0x3C,0x18,0x3C,0x66,0x00],
    "y": [0x00,0x66,0x66,0x3E,0x06,0x3C,0x00],
    "z": [0x00,0x7E,0x0C,0x18,0x30,0x7E,0x00],
    "{": [0x0E,0x18,0x30,0x18,0x18,0x0E,0x00],
    "|": [0x18,0x18,0x18,0x18,0x18,0x18,0x00],
    "}": [0x70,0x18,0x0C,0x18,0x18,0x70,0x00],
    "~": [0x00,0x32,0x4C,0x00,0x00,0x00,0x00],
}


def build_8x8_font_p0p1() -> bytes:
    """
    Converts ASCII 0x20..0x7F into 96 tiles of 16 bytes each (8 rows of (p0, p1) pairs).
    Uses crisp 6px-tall glyph body on rows 1..6 (row 0 = blank, row 7 = subtle drop shadow / air)
    so consecutive lines ALWAYS have 2px vertical breathing room with zero touching!
    VRAM pixel values:
      1 (p0=1, p1=0): crisp glyph foreground
      2 (p0=0, p1=1): 1px down-right drop shadow
      3 (p0=1, p1=1): per-palette background fill (enables full-width highlight bar!)
    """
    out = bytearray()
    for code in range(0x20, 0x80):
        ch = chr(code)
        if code == ord("="):
            rows = [0x00, 0xFF, 0x00, 0x00, 0xFF, 0x00, 0x00, 0x00]
        elif code == ord("_"):
            rows = [0x00, 0x00, 0x00, 0xFF, 0x00, 0x00, 0x00, 0x00]
        elif code == 0x7F:
            rows = [0x00, 0x60, 0x70, 0x7C, 0x70, 0x60, 0x00, 0x00]
        elif ch in ARCADE_FONT_6X7:
            rows = [0x00] + ARCADE_FONT_6X7[ch]  # row 0 = 0x00, rows 1..6 = crisp 6px glyph, row 7 = 0x00!
        else:
            rows = [0] * 8

        prev = 0
        for r in range(8):
            fg = rows[r] & 0xFF
            sh = (prev >> 1) & (~fg & 0xFF)
            bg = (~(fg | sh)) & 0xFF
            p0 = fg | bg
            p1 = sh | bg
            out.append(p0)
            out.append(p1)
            prev = fg
    assert len(out) == 96 * 16
    return bytes(out)


def rgb9(r: int, g: int, b: int) -> int:
    """PC Engine VCE 9-bit GRB color word (each channel 0..7)."""
    return ((g & 7) << 6) | ((r & 7) << 3) | (b & 7)


# ---------------------------------------------------------------------------
# 4. Standalone Theater Mode Scene ($6000..$7FFF, 4 sectors = 8,192 bytes)
# ---------------------------------------------------------------------------
def build_theater_scene(catalog: list[dict]) -> tuple[bytes, dict]:
    taunts_entry_idx = len(catalog)
    eff_catalog = list(catalog) + [
        {
            "id": taunts_entry_idx + 1,
            "saga": "TEST MENU",
            "title": "BATTLE TAUNTS (TEST MENU)",
            "abs_sec": TAUNT_MENU_ABS_SEC,
            "n_sec": TAUNT_MENU_NUM_SECS,
            "parts": [TAUNT_MENU_ABS_SEC],
        },
        {
            "id": taunts_entry_idx + 2,
            "saga": "TEST MENU",
            "title": "BATTLE ATTACKS (TEST MENU)",
            "abs_sec": ATK_MENU_ABS_SEC,
            "n_sec": ATK_MENU_NUM_SECS,
            "parts": [ATK_MENU_ABS_SEC],
        },
    ]
    num_seqs = len(eff_catalog)
    assert 1 <= num_seqs <= 99, f"Expected 1..99 catalog entries, got {num_seqs}"

    # Build contiguous unique saga table (each entry SAGA_WIDTH ASCII chars) + start index per saga
    saga_list = []
    saga_to_id = {}
    saga_starts = []
    for i, seq in enumerate(eff_catalog):
        sg = seq["saga"]
        assert len(sg) <= SAGA_WIDTH, f"Saga '{sg}' exceeds {SAGA_WIDTH} chars"
        assert len(seq["title"]) <= TITLE_WIDTH, f"Title '{seq['title']}' exceeds {TITLE_WIDTH} chars"
        sg_pad = sg.ljust(SAGA_WIDTH)
        if sg_pad not in saga_to_id:
            saga_to_id[sg_pad] = len(saga_list)
            saga_list.append(sg_pad)
            saga_starts.append(i)
        else:
            assert saga_to_id[sg_pad] == len(saga_list) - 1, f"Non-contiguous saga '{sg}' at index {i}"
    assert len(saga_list) * SAGA_WIDTH <= 255, "saga_names table offset exceeds 8-bit range"

    # Zero-page scratch slots (100% safe inside Theater Scene)
    ZP_PTR_LO = 0x01
    ZP_PTR_HI = 0x02
    ZP_TMP    = 0x03
    ZP_PAL    = 0x04  # Palette high byte for BAT writes: (pal << 4) | 0x02 (tile base $0200)
    ZP_ROW    = 0x05
    ZP_CNT    = 0x06
    ZP_SEQ    = 0x07
    ZP_TEN    = 0x08
    ZP_ONE    = 0x09
    ZP_VLO    = 0x0A
    ZP_VHI    = 0x0B

    a = Asm6280Ex(0x6000)

    # =======================================================================
    # Entry point $6000 (called in main context by resident $41A2: JMP $6000)
    # =======================================================================
    a.label("entry")
    # 1. Check Play Saga auto-advance (TH_MODE == 2 -> launch next sequence if still in same saga!)
    a.lda_abs(TH_MODE)
    a.cmp_imm(0x02)
    a.bne("init_menu")
    a.lda_abs(TH_IDX)
    a.asl_a()
    a.inc_a()
    a.tax()
    a.lda_abs_x("meta_table")
    a.sta_zp(ZP_TMP)          # Save current saga_id
    a.inc_abs(TH_IDX)
    a.lda_abs(TH_IDX)
    a.cmp_imm(num_seqs)
    a.bcs("saga_done")        # End of catalog -> saga finished
    a.asl_a()
    a.inc_a()
    a.tax()
    a.lda_abs_x("meta_table")
    a.cmp_zp(ZP_TMP)
    a.beq("marathon_next")    # Next sequence belongs to the same saga -> play it!

    a.label("saga_done")
    # Reached end of selected saga -> restore cursor to first sequence of saga & return to menu
    a.ldx_zp(ZP_TMP)
    a.lda_abs_x("saga_starts")
    a.sta_abs(TH_IDX)
    a.lda_imm(0x01)
    a.sta_abs(TH_MODE)
    a.bra("init_menu")

    a.label("marathon_next")
    a.jsr("prep_launch_idx")
    a.lda_imm(0x01)
    a.sta_abs(0x264B)         # cmd 1 -> $415F -> CD_READ next cutscene!
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.stz_zp(0x5A);  a.stz_zp(0x57)
    a.jmp(0x4118)             # Immediately dispatch cmd 1 without showing menu!

    # =======================================================================
    # Initialize Theater Menu Screen (VDC / VCE / Font / BAT / Initial Draw)
    # =======================================================================
    a.label("init_menu")
    a.jsr(0x42DB)             # Disable VSync IRQ during VRAM/VCE setup
    a.jsr(0x4368)             # Standard VDC/VCE/scroll/SATB reset
    a.stz_abs(0x264B)
    a.stz_abs(0x264C)
    # Silence any stale VSync palette fader ($457B) or deferred VRAM/VCE queues ($5402/$55EF) left over from a RUN-skipped cutscene!
    a.lda_imm(0x80); a.sta_abs(0x2F05)
    a.stz_abs(0x2DC9)
    a.stz_abs(0x2D8F)
    a.stz_abs(0x2D90)
    # Ensure TH_MODE == 1
    a.lda_imm(0x01)
    a.sta_abs(TH_MODE)
    # Clamp TH_IDX < 60
    a.lda_abs(TH_IDX)
    a.cmp_imm(num_seqs)
    a.bcc("idx_ok")
    a.stz_abs(TH_IDX)
    a.stz_abs(TH_SCROLL)
    a.label("idx_ok")

    # Configure VDC: MWR = $0000 (32x32 BAT), VDW = $00DF (224 scanlines = 28 rows), RCR = 0
    a.st0(0x09); a.st1(0x00); a.st2(0x00)
    a.st0(0x0D); a.st1(0xDF); a.st2(0x00)
    a.st0(0x06); a.st1(0x00); a.st2(0x00)

    # Clear BAT VRAM $0000..$03FF (1024 words) with space tile $0220 (Palette 0)
    a.st0(0x00); a.st1(0x00); a.st2(0x00)
    a.st0(0x02)
    a.ldx_imm(0x04)           # 4 * 256 = 1024 words
    a.cly()
    a.label("clr_bat")
    a.st1(0x20); a.st2(0x02)
    a.dey()
    a.bne("clr_bat")
    a.dex()
    a.bne("clr_bat")

    # Upload 96 8x8 font tiles ($0220..$027F) to VRAM $2200..$27FF (16 words per tile)
    a.st0(0x00); a.st1(0x00); a.st2(0x22)
    a.st0(0x02)
    a.lda_imm_lo("font_data"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("font_data"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(96)             # 96 tiles
    a.label("tile_loop")
    a.cly()
    a.label("p01_loop")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002) # p0
    a.iny()
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0003) # p1
    a.iny()
    a.cpy_imm(16)
    a.bne("p01_loop")
    # Planes 2 & 3 = 0 (8 zero words)
    a.ldy_imm(8)
    a.label("p23_loop")
    a.st1(0x00); a.st2(0x00)
    a.dey()
    a.bne("p23_loop")
    # Advance ZP_PTR by 16
    a.clc()
    a.lda_zp(ZP_PTR_LO); a.adc_imm(16); a.sta_zp(ZP_PTR_LO)
    a.lda_zp(ZP_PTR_HI); a.adc_imm(0);  a.sta_zp(ZP_PTR_HI)
    a.dex()
    a.bne("tile_loop")

    # Upload 5 BG palettes (5 * 16 = 80 colors = 160 bytes) to VCE $000..$04F
    a.stz_abs(0x0402)
    a.stz_abs(0x0403)
    a.lda_imm_lo("pal_data"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("pal_data"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(5)              # 5 palettes * 32 bytes
    a.label("pal_blk")
    a.cly()
    a.label("pal_w")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0404)
    a.iny()
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0405)
    a.iny()
    a.cpy_imm(32)
    a.bne("pal_w")
    a.clc()
    a.lda_zp(ZP_PTR_LO); a.adc_imm(32); a.sta_zp(ZP_PTR_LO)
    a.lda_zp(ZP_PTR_HI); a.adc_imm(0);  a.sta_zp(ZP_PTR_HI)
    a.dex()
    a.bne("pal_blk")

    # Ensure scroll keeps TH_IDX visible, then draw static + dynamic UI
    a.jsr("sync_scroll")
    a.jsr("draw_static_ui")
    a.jsr("draw_dynamic_ui")

    # Warm up joypad once so held buttons from Title/RUN skip do not false-trigger
    a.lda_imm(0x01); a.sta_abs(0x2227)
    a.jsr(0x5327)
    a.stz_abs(0x222D)

    # Install VSync callback & turn BG display ON (BG ON + VSync IRQ ON = $88)
    a.lda_imm_lo("th_vsync"); a.sta_zp(0x53)
    a.lda_imm_hi("th_vsync"); a.sta_zp(0x54)
    a.lda_imm(0x88); a.sta_zp(0x4D)
    a.stz_zp(0x4E)
    a.st0(0x05); a.st1(0x88); a.st2(0x00)
    a.lda_imm(0x05); a.sta_zp(0xF7)
    a.jsr(0x42BB)
    a.jmp(0x4118)

    # =======================================================================
    # VSync Handler (60 Hz input + VBlank BAT redraw)
    # =======================================================================
    a.label("th_vsync")
    a.lda_imm(0x01); a.sta_abs(0x2227)
    a.jsr(0x5327)             # EX_JOYSNS -> $222D = newly pressed buttons
    a.lda_abs(0x222D)
    a.bne("have_input")
    a.jmp(0x40F1)

    a.label("have_input")
    a.sta_zp(ZP_TMP)

    # --- Button II ($02): Exit cleanly to Title Screen (with full save preservation!) ---
    # Note: NEVER clear $265E! $265E=1 is what tells Title Screen ($865F) a Backup RAM save exists (START/CONTINUE).
    a.bit_imm(0x02)
    a.beq("chk_play")
    a.jsr(0x4300)             # Display OFF
    a.stz_abs(TH_MODE)        # Theater Mode OFF
    a.stz_abs(TH_CHAIN)
    a.lda_imm(0xFF)
    a.sta_abs(0x2661)         # Prevent Backup RAM chapter-clear overwrite from victory cutscenes!
    a.lda_imm_lo("title_desc"); a.sta_zp(0x7E)
    a.lda_imm_hi("title_desc"); a.sta_zp(0x7F)
    a.stz_zp(0x80)
    a.bra("commit_scene_load")

    # --- Button I ($01) or RUN ($08): Play selected sequence (Single-play) or open Test Submenus ---
    a.label("chk_play")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x09)
    a.beq("chk_marathon")
    a.lda_abs(TH_IDX)
    a.cmp_imm(taunts_entry_idx)
    a.beq("open_taunts_menu")
    a.cmp_imm(taunts_entry_idx + 1)
    a.beq("open_attacks_menu")
    a.lda_imm(0x01)
    a.sta_abs(TH_MODE)
    a.bra("do_launch")

    # --- Button SELECT ($04): Play all sequences of the selected saga (or open Test Submenus on #65/#66) ---
    a.label("chk_marathon")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x04)
    a.beq("chk_up")
    a.lda_abs(TH_IDX)
    a.cmp_imm(taunts_entry_idx)
    a.beq("open_taunts_menu")
    a.cmp_imm(taunts_entry_idx + 1)
    a.beq("open_attacks_menu")
    a.lda_imm(0x02)
    a.sta_abs(TH_MODE)
    a.lda_abs(TH_IDX)
    a.asl_a()
    a.inc_a()
    a.tax()
    a.lda_abs_x("meta_table")
    a.tax()
    a.lda_abs_x("saga_starts")
    a.sta_abs(TH_IDX)
    a.bra("do_launch")

    a.label("open_taunts_menu")
    a.lda_imm(0x03)
    a.sta_abs(TH_MODE)
    a.bra("do_launch")

    a.label("open_attacks_menu")
    a.lda_imm(0x04)
    a.sta_abs(TH_MODE)

    a.label("do_launch")
    a.jsr(0x4300)             # Display OFF
    a.jsr("prep_launch_idx")

    a.label("commit_scene_load")
    a.lda_imm(0x01)
    a.sta_abs(0x264B)         # cmd 1 -> $415F -> CD_READ!
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.stz_zp(0x5A);  a.stz_zp(0x57)
    a.jmp(0x40F1)

    # --- UP ($10): previous sequence (wraps 0 -> 59) ---
    a.label("chk_up")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x10)
    a.beq("chk_down")
    a.lda_abs(TH_IDX)
    a.bne("up_dec")
    a.lda_imm(num_seqs - 1)
    a.bra("set_idx_redraw")
    a.label("up_dec")
    a.dec_a()
    a.bra("set_idx_redraw")

    # --- DOWN ($40): next sequence (wraps 59 -> 0) ---
    a.label("chk_down")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x40)
    a.beq("chk_left")
    a.lda_abs(TH_IDX)
    a.inc_a()
    a.cmp_imm(num_seqs)
    a.bcc("set_idx_redraw")
    a.cla()
    a.bra("set_idx_redraw")

    # --- LEFT ($80): page up (-16, clamp 0) ---
    a.label("chk_left")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x80)
    a.beq("chk_right")
    a.lda_abs(TH_IDX)
    a.sec(); a.sbc_imm(VISIBLE_ROWS)
    a.bcs("set_idx_redraw")
    a.cla()
    a.bra("set_idx_redraw")

    # --- RIGHT ($20): page down (+16, clamp 59) ---
    a.label("chk_right")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x20)
    a.beq("vsync_done")
    a.lda_abs(TH_IDX)
    a.clc(); a.adc_imm(VISIBLE_ROWS)
    a.cmp_imm(num_seqs)
    a.bcc("set_idx_redraw")
    a.lda_imm(num_seqs - 1)

    a.label("set_idx_redraw")
    a.sta_abs(TH_IDX)
    a.jsr("sync_scroll")
    a.jsr("draw_dynamic_ui")
    a.label("vsync_done")
    a.jmp(0x40F1)

    # =======================================================================
    # Helper: prep_launch_idx -> sets $7E/$7F/$80 & TH_CHAIN for TH_IDX
    # =======================================================================
    a.label("prep_launch_idx")
    # TH_CHAIN = META_TABLE[TH_IDX * 2]
    a.lda_abs(TH_IDX)
    a.asl_a()
    a.tax()
    a.lda_abs_x("meta_table")
    a.sta_abs(TH_CHAIN)
    # $7E/$7F = desc_table + TH_IDX * 8
    a.lda_abs(TH_IDX)
    a.sta_zp(ZP_PTR_LO)
    a.stz_zp(ZP_PTR_HI)
    a.asl_zp(ZP_PTR_LO); a.rol_zp(ZP_PTR_HI)
    a.asl_zp(ZP_PTR_LO); a.rol_zp(ZP_PTR_HI)
    a.asl_zp(ZP_PTR_LO); a.rol_zp(ZP_PTR_HI)
    a.clc()
    a.lda_zp(ZP_PTR_LO); a.adc_imm_lo("desc_table"); a.sta_zp(0x7E)
    a.lda_zp(ZP_PTR_HI); a.adc_imm_hi("desc_table"); a.sta_zp(0x7F)
    a.stz_zp(0x80)            # Bank 0 of Theater Scene ($6000..$7FFF)
    # Clean default Battle Fighter struct ($33E0 -> $3555/$35D5 -> $3600) for battle events launched from Theater Mode
    a.stz_abs(0x33E0)
    a.stz_abs(0x3555)
    a.lda_imm(0x36); a.sta_abs(0x35D5)
    a.lda_imm(0x10); a.sta_abs(0x3607); a.sta_abs(0x360E)  # Left & Right Ki = Level 1 (clean full blue bar)
    a.lda_imm(0x40); a.sta_abs(0x3609); a.sta_abs(0x3610)  # Left & Right HP = 64 (clean full cyan bar)
    a.rts()

    # =======================================================================
    # Helper: sync_scroll -> keeps TH_SCROLL <= TH_IDX < TH_SCROLL + 16
    # =======================================================================
    a.label("sync_scroll")
    a.lda_abs(TH_IDX)
    a.cmp_abs(TH_SCROLL)
    a.bcs("chk_scroll_bot")
    a.sta_abs(TH_SCROLL)
    a.rts()
    a.label("chk_scroll_bot")
    a.lda_abs(TH_SCROLL)
    a.clc(); a.adc_imm(VISIBLE_ROWS)
    a.cmp_abs(TH_IDX)
    a.beq("scroll_down")
    a.bcs("scroll_clamp")
    a.label("scroll_down")
    a.lda_abs(TH_IDX)
    a.sec(); a.sbc_imm(VISIBLE_ROWS - 1)
    a.sta_abs(TH_SCROLL)
    a.label("scroll_clamp")
    a.lda_abs(TH_SCROLL)
    a.cmp_imm(num_seqs - VISIBLE_ROWS + 1)
    a.bcc("scroll_ok")
    a.lda_imm(num_seqs - VISIBLE_ROWS)
    a.sta_abs(TH_SCROLL)
    a.label("scroll_ok")
    a.rts()

    # =======================================================================
    # Helper: set_bat_row (A = row 0..27 -> VDC MAWR = row * 32, selects VWR)
    # =======================================================================
    a.label("set_bat_row")
    a.sta_zp(ZP_VLO)
    a.stz_zp(ZP_VHI)
    for _ in range(5):
        a.asl_zp(ZP_VLO); a.rol_zp(ZP_VHI)
    a.st0(0x00)
    a.lda_zp(ZP_VLO); a.sta_abs(0x0002)
    a.lda_zp(ZP_VHI); a.sta_abs(0x0003)
    a.lda_imm(0x02); a.sta_zp(0xF7)
    a.st0(0x02)
    a.rts()

    # =======================================================================
    # Helper: write_str32 (ZP_PTR = 32-char ASCII string, ZP_PAL = hi byte)
    # =======================================================================
    a.label("write_str32")
    a.cly()
    a.label("ws32_loop")
    a.lda_ind_y(ZP_PTR_LO)
    a.sta_abs(0x0002)
    a.lda_zp(ZP_PAL)
    a.sta_abs(0x0003)
    a.iny()
    a.cpy_imm(32)
    a.bne("ws32_loop")
    a.rts()

    # =======================================================================
    # Helper: to_dec2 (A = 1..60 -> ZP_TEN = ASCII tens, ZP_ONE = ASCII ones)
    # =======================================================================
    a.label("to_dec2")
    a.ldx_imm(ord("0"))
    a.label("dec2_loop")
    a.cmp_imm(10)
    a.bcc("dec2_done")
    a.sec(); a.sbc_imm(10)
    a.inx()
    a.bra("dec2_loop")
    a.label("dec2_done")
    a.stx_zp(ZP_TEN)
    a.clc(); a.adc_imm(ord("0"))
    a.sta_zp(ZP_ONE)
    a.rts()

    # =======================================================================
    # draw_static_ui: header (rows 1-2), divider (row 22), footer (rows 23-24)
    # =======================================================================
    a.label("draw_static_ui")
    # Row 1: Title (Palette 1 = Gold)
    a.lda_imm(1); a.jsr("set_bat_row")
    a.lda_imm(0x12); a.sta_zp(ZP_PAL)         # pal 1 | tile bank $0200
    a.lda_imm_lo("str_title"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_title"); a.sta_zp(ZP_PTR_HI)
    a.jsr("write_str32")

    # Row 2: Double gold rule (Palette 1)
    a.lda_imm(2); a.jsr("set_bat_row")
    a.lda_imm_lo("str_rule_eq"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_rule_eq"); a.sta_zp(ZP_PTR_HI)
    a.jsr("write_str32")

    # Row 22: Thin cyan rule (Palette 3)
    a.lda_imm(22); a.jsr("set_bat_row")
    a.lda_imm(0x32); a.sta_zp(ZP_PAL)         # pal 3 | tile bank $0200
    a.lda_imm_lo("str_rule_mn"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_rule_mn"); a.sta_zp(ZP_PTR_HI)
    a.jsr("write_str32")

    # Row 23: Controls line 1 (Palette 4 = Dark bar + Silver)
    a.lda_imm(23); a.jsr("set_bat_row")
    a.lda_imm(0x42); a.sta_zp(ZP_PAL)         # pal 4 | tile bank $0200
    a.lda_imm_lo("str_help1"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_help1"); a.sta_zp(ZP_PTR_HI)
    a.jsr("write_str32")

    # Row 24: Controls line 2 (Palette 4)
    a.lda_imm(24); a.jsr("set_bat_row")
    a.lda_imm_lo("str_help2"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_help2"); a.sta_zp(ZP_PTR_HI)
    a.jsr("write_str32")
    a.rts()

    # =======================================================================
    # draw_dynamic_ui: status bar (row 3) + 16 paginated sequence rows (5..20)
    # =======================================================================
    a.label("draw_dynamic_ui")
    # --- Row 3: " SEQ XX/64    SAGA: SSSSSSSSSSSS" (32 chars, Palette 3 Cyan) ---
    a.lda_imm(3); a.jsr("set_bat_row")
    a.lda_imm(0x32); a.sta_zp(ZP_PAL)

    # Emit " SEQ " (5 chars)
    a.lda_imm_lo("str_seq_pfx"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_seq_pfx"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(5); a.jsr("write_n")

    # Emit 2-digit index (TH_IDX + 1)
    a.lda_abs(TH_IDX); a.inc_a(); a.jsr("to_dec2")
    a.lda_zp(ZP_TEN); a.jsr("put_ch")
    a.lda_zp(ZP_ONE); a.jsr("put_ch")

    # Emit "/64    SAGA: " (13 chars -> 5 + 2 + 13 + 12 = 32!)
    a.lda_imm_lo("str_seq_mid"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_seq_mid"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(13); a.jsr("write_n")

    # Emit 12-char saga name: saga_id = meta_table[TH_IDX*2 + 1], offset = saga_id * 12
    a.lda_abs(TH_IDX); a.asl_a(); a.inc_a(); a.tax()
    a.lda_abs_x("meta_table")
    a.asl_a()                 # *2
    a.asl_a()                 # *4
    a.sta_zp(ZP_TMP)          # *4
    a.asl_a()                 # *8
    a.clc(); a.adc_zp(ZP_TMP) # *12 (fits in 8 bits!)
    a.clc(); a.adc_imm_lo("saga_names"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm(0); a.adc_imm_hi("saga_names"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(SAGA_WIDTH); a.jsr("write_n")

    # --- Rows 5..20: 16 visible sequence rows ---
    a.lda_imm(5); a.sta_zp(ZP_ROW)
    a.lda_abs(TH_SCROLL); a.sta_zp(ZP_SEQ)
    a.lda_imm(VISIBLE_ROWS); a.sta_zp(ZP_CNT)

    a.label("list_row_loop")
    a.lda_zp(ZP_ROW); a.jsr("set_bat_row")
    # Choose palette: Palette 2 ($22 = highlight bar!) if ZP_SEQ == TH_IDX, else Palette 0 ($02)
    a.lda_zp(ZP_SEQ)
    a.cmp_abs(TH_IDX)
    a.beq("row_sel")
    a.lda_imm(0x02); a.sta_zp(ZP_PAL)
    a.lda_imm(ord(" ")); a.jsr("put_ch")
    a.bra("row_num")
    a.label("row_sel")
    a.lda_imm(0x22); a.sta_zp(ZP_PAL)
    a.lda_imm(0x7F); a.jsr("put_ch")          # Solid arrow cursor!

    a.label("row_num")
    # Emit 2-digit index (ZP_SEQ + 1) + space (3 chars -> cols 1..3)
    a.lda_zp(ZP_SEQ); a.inc_a(); a.jsr("to_dec2")
    a.lda_zp(ZP_TEN); a.jsr("put_ch")
    a.lda_zp(ZP_ONE); a.jsr("put_ch")
    a.lda_imm(ord(" ")); a.jsr("put_ch")

    # Look up 27-char title pointer via title_ptrs_lo/hi[ZP_SEQ]
    a.ldx_zp(ZP_SEQ)
    a.lda_abs_x("title_ptrs_lo"); a.sta_zp(ZP_PTR_LO)
    a.lda_abs_x("title_ptrs_hi"); a.sta_zp(ZP_PTR_HI)
    # Emit 27 title chars (cols 4..30) + 1 trailing space (col 31 -> total = 32!)
    a.ldx_imm(TITLE_WIDTH); a.jsr("write_n")
    a.lda_imm(ord(" ")); a.jsr("put_ch")

    a.inc_zp(ZP_ROW)
    a.inc_zp(ZP_SEQ)
    a.dec_zp(ZP_CNT)
    a.beq("list_row_done")
    a.jmp("list_row_loop")
    a.label("list_row_done")
    a.rts()

    # =======================================================================
    # Tiny Output Helpers: put_ch (A = ASCII) & write_n (X = len, ZP_PTR)
    # =======================================================================
    a.label("put_ch")
    a.sta_abs(0x0002)
    a.lda_zp(ZP_PAL)
    a.sta_abs(0x0003)
    a.rts()

    a.label("write_n")
    a.cly()
    a.label("wn_loop")
    a.lda_ind_y(ZP_PTR_LO)
    a.sta_abs(0x0002)
    a.lda_zp(ZP_PAL)
    a.sta_abs(0x0003)
    a.iny()
    a.dex()
    a.bne("wn_loop")
    a.rts()

    # =======================================================================
    # Static Data: Descriptors, Strings, Palettes, Font, 60-Entry Catalog
    # =======================================================================
    a.label("title_desc")
    a.emit(*make_cd_desc(TITLE_NUM_SECS, TITLE_ABS_SEC))

    def emit_str(lbl: str, text: str, exact_len: int):
        assert len(text) == exact_len, f"String {lbl}: len {len(text)} != {exact_len}"
        a.label(lbl)
        a.emit(*text.encode("ascii"))

    emit_str("str_title",   "  DRAGON BALL Z: THEATER MODE   ", 32)
    emit_str("str_rule_eq", "=" * 32, 32)
    emit_str("str_rule_mn", "_" * 32, 32)
    emit_str("str_help1",   " I/RUN:Play    SELECT:Play Saga ", 32)
    emit_str("str_help2",   " U/D:Move  L/R:Page    II:Title ", 32)
    emit_str("str_seq_pfx", " SEQ ", 5)
    emit_str("str_seq_mid", f"/{num_seqs:02d}    SAGA: ", 13)

    # 5 BG Palettes (each 16 colors = 32 bytes; Color 0=navy backdrop, Color 1=fg, Color 2=shadow, Color 3=bg fill)
    NAVY   = rgb9(0, 1, 2)
    WHITE  = rgb9(7, 7, 7)
    BLACK  = rgb9(0, 0, 0)
    GOLD   = rgb9(7, 6, 1)
    ORANGE = rgb9(4, 1, 0)
    HILITE = rgb9(1, 2, 5)
    YELLOW = rgb9(7, 7, 2)
    CYAN   = rgb9(2, 7, 7)
    DARK   = rgb9(0, 0, 1)
    SILVER = rgb9(5, 6, 6)

    palettes = [
        [NAVY, WHITE,  BLACK,  NAVY]   + [BLACK] * 12,  # Pal 0: Normal item
        [NAVY, GOLD,   ORANGE, NAVY]   + [BLACK] * 12,  # Pal 1: Gold header & double rule
        [NAVY, YELLOW, BLACK,  HILITE] + [BLACK] * 12,  # Pal 2: Selected row highlight bar!
        [NAVY, CYAN,   BLACK,  NAVY]   + [BLACK] * 12,  # Pal 3: Cyan status bar & rule
        [NAVY, SILVER, BLACK,  DARK]   + [BLACK] * 12,  # Pal 4: Footer legend bar
    ]
    a.label("pal_data")
    for pal in palettes:
        for col in pal:
            a.emit(col & 0xFF, (col >> 8) & 0xFF)

    # 96-tile 8x8 drop-shadow font (1,536 bytes)
    a.label("font_data")
    a.emit(*build_8x8_font_p0p1())

    # Saga names table (len(saga_list) * SAGA_WIDTH bytes) + start index per saga
    a.label("saga_names")
    for sg in saga_list:
        a.emit(*sg.encode("ascii"))

    a.label("saga_starts")
    for st in saga_starts:
        a.emit(st)

    # 65-entry Catalog Parallel Tables
    a.label("desc_table")
    for seq in eff_catalog:
        a.emit(*make_cd_desc(seq["n_sec"], seq["abs_sec"]))

    a.label("meta_table")
    for seq in eff_catalog:
        chain_links = len(seq["parts"]) - 1
        sg_id = saga_to_id[seq["saga"].ljust(SAGA_WIDTH)]
        a.emit(chain_links, sg_id)

    a.label("title_ptrs_lo")
    for i in range(num_seqs):
        a.emit_lo_byte(f"title_{i}")

    a.label("title_ptrs_hi")
    for i in range(num_seqs):
        a.emit_hi_byte(f"title_{i}")

    a.label("title_table")
    for i, seq in enumerate(eff_catalog):
        a.label(f"title_{i}")
        t27 = seq["title"].ljust(TITLE_WIDTH)[:TITLE_WIDTH]
        a.emit(*t27.encode("ascii"))

    blob = a.link()
    max_size = THEATER_NUM_SECS * 2048
    assert len(blob) <= max_size, f"Theater Scene too big: {len(blob)} > {max_size}"
    padded = blob + b"\x00" * (max_size - len(blob))
    return padded, {
        "used_bytes": len(blob),
        "max_bytes": max_size,
        "labels": a.labels,
        "palettes": palettes,
        "num_entries": num_seqs,
    }


def build_taunts_menu_scene(taunts_catalog: dict) -> tuple[bytes, dict]:
    """
    Standalone 2nd Theater Menu Scene (sectors 44384..44387 = 8 KB @ $6000..$7FFF):
      - Lists ALL unique battle move-selection voice clips across all 13 battles (118 clips).
      - Paginates 16 visible rows with 3-digit clip indices (UP/DOWN wrap, LEFT/RIGHT +-16 page).
      - Cycles per-battle background illustrations via SELECT (19 unique illustrations).
      - Pre-initializes battle VDC/RCR/RAM cleanly before cmd 1 launches the module,
        forcing TH_MODE=3, TH_TAUNT_BANK, TH_TAUNT_CLIP, and $3D63 side!
    """
    clips = taunts_catalog["clips"]
    bgs = taunts_catalog["bgs"]
    groups = taunts_catalog["groups"]
    num_clips = len(clips)
    num_bgs = len(bgs)
    num_groups = len(groups)
    assert VISIBLE_ROWS <= num_clips <= 255
    assert 1 <= num_bgs <= 31  # bg_idx * 8 <= 248 (fits 8-bit indexing)
    assert 1 <= num_groups <= 32

    ZP_PTR_LO = 0x01
    ZP_PTR_HI = 0x02
    ZP_TMP    = 0x03
    ZP_PAL    = 0x04
    ZP_ROW    = 0x05
    ZP_CNT    = 0x06
    ZP_SEQ    = 0x07
    ZP_TEN    = 0x08
    ZP_ONE    = 0x09
    ZP_VLO    = 0x0A
    ZP_VHI    = 0x0B
    ZP_HUN    = 0x0C
    ZP_GRP    = 0x0D

    a = Asm6280Ex(0x6000)

    a.label("tm_entry")
    a.jsr(0x42DB)
    a.jsr(0x4368)
    a.jsr(0x4256)
    a.stz_zp(0x56); a.stz_zp(0x57)
    a.stz_zp(0x58); a.stz_zp(0x43); a.stz_zp(0x79)
    a.stz_abs(0x264B)
    a.stz_abs(0x264C)
    a.lda_imm(0x80); a.sta_abs(0x2F05)
    a.stz_abs(0x2DC9)
    a.stz_abs(0x2D8F)
    a.stz_abs(0x2D90)

    a.lda_imm(0x03)
    a.sta_abs(TH_MODE)
    a.lda_abs(TH_TAUNT_IDX)
    a.cmp_imm(num_clips)
    a.bcc("tm_idx_ok")
    a.stz_abs(TH_TAUNT_IDX)
    a.stz_abs(TH_TAUNT_SCROLL)
    a.stz_abs(TH_TAUNT_BG)
    a.label("tm_idx_ok")

    a.ldx_abs(TH_TAUNT_IDX)
    a.lda_abs_x("tm_clip_groups")
    a.tax()
    a.lda_abs_x("tm_grp_bg_count")
    a.sta_zp(ZP_TMP)
    a.lda_abs(TH_TAUNT_BG)
    a.cmp_zp(ZP_TMP)
    a.bcc("tm_bg_ok")
    a.stz_abs(TH_TAUNT_BG)
    a.label("tm_bg_ok")
    a.jsr("tm_sync_scroll")

    # Configure VDC: 32x28 BG
    a.st0(0x09); a.st1(0x00); a.st2(0x00)
    a.st0(0x0D); a.st1(0xDF); a.st2(0x00)
    a.st0(0x06); a.st1(0x00); a.st2(0x00)

    # Clear BAT $0000..$03FF
    a.st0(0x00); a.st1(0x00); a.st2(0x00)
    a.st0(0x02)
    a.ldx_imm(0x04)
    a.cly()
    a.label("tm_clr_bat")
    a.st1(0x20); a.st2(0x02)
    a.dey()
    a.bne("tm_clr_bat")
    a.dex()
    a.bne("tm_clr_bat")

    # Upload 96 8x8 font tiles ($0220..$027F) to VRAM $2200
    a.st0(0x00); a.st1(0x00); a.st2(0x22)
    a.st0(0x02)
    a.lda_imm_lo("tm_font"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("tm_font"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(96)
    a.label("tm_tile_lp")
    a.cly()
    a.label("tm_p01")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.iny()
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0003)
    a.iny()
    a.cpy_imm(16)
    a.bne("tm_p01")
    a.ldy_imm(8)
    a.label("tm_p23")
    a.st1(0x00); a.st2(0x00)
    a.dey()
    a.bne("tm_p23")
    a.clc()
    a.lda_zp(ZP_PTR_LO); a.adc_imm(16); a.sta_zp(ZP_PTR_LO)
    a.lda_zp(ZP_PTR_HI); a.adc_imm(0);  a.sta_zp(ZP_PTR_HI)
    a.dex()
    a.bne("tm_tile_lp")

    # Upload 5 BG palettes
    a.stz_abs(0x0402); a.stz_abs(0x0403)
    a.lda_imm_lo("tm_pal"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("tm_pal"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(5)
    a.label("tm_pal_blk")
    a.cly()
    a.label("tm_pal_w")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0404)
    a.iny()
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0405)
    a.iny()
    a.cpy_imm(32)
    a.bne("tm_pal_w")
    a.clc()
    a.lda_zp(ZP_PTR_LO); a.adc_imm(32); a.sta_zp(ZP_PTR_LO)
    a.lda_zp(ZP_PTR_HI); a.adc_imm(0);  a.sta_zp(ZP_PTR_HI)
    a.dex()
    a.bne("tm_pal_blk")

    a.jsr("tm_draw_static")
    a.jsr("tm_draw_dynamic")

    a.lda_imm(0x01); a.sta_abs(0x2227)
    a.jsr(0x5327)
    a.stz_abs(0x222D)

    a.lda_imm_lo("tm_vsync"); a.sta_zp(0x53)
    a.lda_imm_hi("tm_vsync"); a.sta_zp(0x54)
    a.lda_imm(0x88); a.sta_zp(0x4D)
    a.stz_zp(0x4E)
    a.st0(0x05); a.st1(0x88); a.st2(0x00)
    a.lda_imm(0x05); a.sta_zp(0xF7)
    a.jsr(0x42BB)
    a.jmp(0x4118)

    # =======================================================================
    # VSync Handler
    # =======================================================================
    a.label("tm_vsync")
    a.lda_imm(0x01); a.sta_abs(0x2227)
    a.jsr(0x5327)
    a.lda_abs(0x222D)
    a.bne("tm_have_in")
    a.jmp(0x40F1)

    a.label("tm_have_in")
    a.sta_zp(ZP_TMP)

    # II ($02): Return to main Theater Mode menu (TH_MODE = 1)
    a.bit_imm(0x02)
    a.beq("tm_chk_play")
    a.jsr(0x4300)
    a.lda_imm(0x01)
    a.sta_abs(TH_MODE)
    a.lda_imm_lo("tm_theater_desc"); a.sta_zp(0x7E)
    a.lda_imm_hi("tm_theater_desc"); a.sta_zp(0x7F)
    a.stz_zp(0x80)
    a.lda_imm(0x01); a.sta_abs(0x264B)
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.stz_zp(0x5A);  a.stz_zp(0x57)
    a.jmp(0x40F1)

    # I ($01) or RUN ($08): Pre-init Battle VDC/RCR/RAM and launch selected module!
    a.label("tm_chk_play")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x09)
    a.beq("tm_chk_up")
    a.jmp("tm_do_play")

    # UP ($10): previous clip (wrap 0 -> num_clips - 1)
    a.label("tm_chk_up")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x10)
    a.beq("tm_chk_down")
    a.lda_abs(TH_TAUNT_IDX)
    a.bne("tm_up_dec")
    a.lda_imm(num_clips - 1)
    a.jmp("tm_set_idx")
    a.label("tm_up_dec")
    a.dec_a()
    a.jmp("tm_set_idx")

    # DOWN ($40): next clip (wrap num_clips - 1 -> 0)
    a.label("tm_chk_down")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x40)
    a.beq("tm_chk_left")
    a.lda_abs(TH_TAUNT_IDX)
    a.inc_a()
    a.cmp_imm(num_clips)
    a.bcc("tm_down_ok")
    a.cla()
    a.label("tm_down_ok")
    a.jmp("tm_set_idx")

    # LEFT ($80): page up (-16, clamp to 0)
    a.label("tm_chk_left")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x80)
    a.beq("tm_chk_right")
    a.lda_abs(TH_TAUNT_IDX)
    a.cmp_imm(VISIBLE_ROWS)
    a.bcs("tm_left_sub")
    a.cla()
    a.bra("tm_set_idx")
    a.label("tm_left_sub")
    a.sec(); a.sbc_imm(VISIBLE_ROWS)
    a.bra("tm_set_idx")

    # RIGHT ($20): page down (+16, clamp to num_clips - 1)
    a.label("tm_chk_right")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x20)
    a.beq("tm_chk_sel")
    a.lda_abs(TH_TAUNT_IDX)
    a.clc(); a.adc_imm(VISIBLE_ROWS)
    a.cmp_imm(num_clips)
    a.bcc("tm_set_idx")
    a.lda_imm(num_clips - 1)

    # Update TH_TAUNT_IDX (resetting TH_TAUNT_BG if group changed) and sync scroll
    a.label("tm_set_idx")
    a.ldx_abs(TH_TAUNT_IDX)
    a.sta_abs(TH_TAUNT_IDX)
    a.lda_abs_x("tm_clip_groups")
    a.sta_zp(ZP_GRP)
    a.ldx_abs(TH_TAUNT_IDX)
    a.lda_abs_x("tm_clip_groups")
    a.cmp_zp(ZP_GRP)
    a.beq("tm_same_grp")
    a.stz_abs(TH_TAUNT_BG)
    a.label("tm_same_grp")
    a.jsr("tm_sync_scroll")
    a.bra("tm_redraw")

    # SELECT ($04): cycle BG within current battle group
    a.label("tm_chk_sel")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x04)
    a.beq("tm_vsync_done")
    a.ldx_abs(TH_TAUNT_IDX)
    a.lda_abs_x("tm_clip_groups")
    a.tax()
    a.lda_abs_x("tm_grp_bg_count")
    a.sta_zp(ZP_TMP)
    a.lda_abs(TH_TAUNT_BG)
    a.inc_a()
    a.cmp_zp(ZP_TMP)
    a.bcc("tm_set_bg")
    a.cla()
    a.label("tm_set_bg")
    a.sta_abs(TH_TAUNT_BG)

    a.label("tm_redraw")
    a.jsr("tm_draw_dynamic")
    a.label("tm_vsync_done")
    a.jmp(0x40F1)

    a.label("tm_do_play")
    a.jsr(0x4300)             # Display OFF
    a.lda_imm(0x03)
    a.sta_abs(TH_MODE)

    a.ldx_abs(TH_TAUNT_IDX)
    a.lda_abs_x("tm_clip_banks"); a.sta_abs(TH_TAUNT_BANK)
    a.lda_abs_x("tm_clip_ids");   a.sta_abs(TH_TAUNT_CLIP)
    a.lda_abs_x("tm_clip_sides"); a.sta_abs(0x3D63)  # $00=Player, $FF=Enemy

    a.stz_abs(0x3D64)
    a.lda_imm(0x04); a.sta_abs(0x3D65); a.sta_abs(0x3D68)
    a.lda_imm(0x20); a.sta_abs(0x3D66); a.sta_abs(0x3D67)

    # Clear actor slots $274F..$276F
    a.ldx_imm(33)
    a.label("tm_clr_act")
    a.stz_abs_x(0x274E)
    a.dex()
    a.bne("tm_clr_act")

    # Pre-init battle VDC/RCR state (cmd 1 @ $415F preserves $56/$57 & VDC regs!)
    a.jsr(0x4324)             # MWR=$0050, SATB=$0F00, DCR=$0010
    a.st0(0x0D); a.st1(0xE7); a.st2(0x00)  # VDW = $00E7
    a.jsr(0x4256)             # Clean RCR disable
    a.stz_zp(0x58)
    a.lda_imm(0x06); a.sta_zp(0x43)
    a.lda_imm(0x07); a.sta_zp(0x79)
    a.lda_imm(0xAD); a.sta_zp(0x56)
    a.lda_imm(0x58); a.sta_zp(0x57)        # Resident Battle HUD RCR ($58AD)!
    a.st0(0x06); a.st1(0x27); a.st2(0x01)  # RCR = $0127
    a.lda_imm(0x0F); a.sta_zp(0x5E)
    a.lda_imm(0x0C); a.sta_zp(0x4D)        # RCR + VSync IRQs ON (BG/SPR off until $80FC)
    a.stz_zp(0x4E)
    a.st0(0x05); a.st1(0x0C); a.st2(0x00)

    # global_bg_idx = tm_grp_bg_start[group] + TH_TAUNT_BG; point $7E/$7F/$80 to bg_descs[idx * 8]
    a.ldx_abs(TH_TAUNT_IDX)
    a.lda_abs_x("tm_clip_groups")
    a.tax()
    a.lda_abs_x("tm_grp_bg_start")
    a.sta_zp(ZP_TMP)
    a.lda_abs(TH_TAUNT_BG)
    a.clc(); a.adc_zp(ZP_TMP)
    a.asl_a(); a.asl_a(); a.asl_a()
    a.clc(); a.adc_imm_lo("tm_bg_descs"); a.sta_zp(0x7E)
    a.lda_imm(0x00); a.adc_imm_hi("tm_bg_descs"); a.sta_zp(0x7F)
    a.stz_zp(0x80)
    a.lda_imm(0x01); a.sta_abs(0x264B)     # cmd 1 -> $415F -> CD_READ module!
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.stz_zp(0x5A)
    a.jmp(0x40F1)

    # =======================================================================
    # Helper: tm_sync_scroll -> keeps TH_TAUNT_SCROLL <= TH_TAUNT_IDX < TH_TAUNT_SCROLL + 16
    # =======================================================================
    a.label("tm_sync_scroll")
    a.lda_abs(TH_TAUNT_IDX)
    a.cmp_abs(TH_TAUNT_SCROLL)
    a.bcs("tm_chk_scroll_bot")
    a.sta_abs(TH_TAUNT_SCROLL)
    a.rts()
    a.label("tm_chk_scroll_bot")
    a.lda_abs(TH_TAUNT_SCROLL)
    a.clc(); a.adc_imm(VISIBLE_ROWS)
    a.cmp_abs(TH_TAUNT_IDX)
    a.beq("tm_scroll_down")
    a.bcs("tm_scroll_clamp")
    a.label("tm_scroll_down")
    a.lda_abs(TH_TAUNT_IDX)
    a.sec(); a.sbc_imm(VISIBLE_ROWS - 1)
    a.sta_abs(TH_TAUNT_SCROLL)
    a.label("tm_scroll_clamp")
    a.lda_abs(TH_TAUNT_SCROLL)
    a.cmp_imm(num_clips - VISIBLE_ROWS + 1)
    a.bcc("tm_scroll_ok")
    a.lda_imm(num_clips - VISIBLE_ROWS)
    a.sta_abs(TH_TAUNT_SCROLL)
    a.label("tm_scroll_ok")
    a.rts()

    # =======================================================================
    # Drawing Helpers
    # =======================================================================
    a.label("tm_set_bat_row")
    a.sta_zp(ZP_VLO); a.stz_zp(ZP_VHI)
    for _ in range(5):
        a.asl_zp(ZP_VLO); a.rol_zp(ZP_VHI)
    a.st0(0x00)
    a.lda_zp(ZP_VLO); a.sta_abs(0x0002)
    a.lda_zp(ZP_VHI); a.sta_abs(0x0003)
    a.lda_imm(0x02); a.sta_zp(0xF7)
    a.st0(0x02)
    a.rts()

    a.label("tm_write_str32")
    a.cly()
    a.label("tm_ws32")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.lda_zp(ZP_PAL); a.sta_abs(0x0003)
    a.iny(); a.cpy_imm(32); a.bne("tm_ws32")
    a.rts()

    a.label("tm_to_dec3")
    a.ldx_imm(ord("0"))
    a.label("tm_d3h")
    a.cmp_imm(100); a.bcc("tm_d3t_init")
    a.sec(); a.sbc_imm(100); a.inx(); a.bra("tm_d3h")
    a.label("tm_d3t_init")
    a.stx_zp(ZP_HUN)
    a.ldx_imm(ord("0"))
    a.label("tm_d3t")
    a.cmp_imm(10); a.bcc("tm_d3dn")
    a.sec(); a.sbc_imm(10); a.inx(); a.bra("tm_d3t")
    a.label("tm_d3dn")
    a.stx_zp(ZP_TEN); a.clc(); a.adc_imm(ord("0")); a.sta_zp(ZP_ONE)
    a.rts()

    a.label("tm_put_ch")
    a.sta_abs(0x0002); a.lda_zp(ZP_PAL); a.sta_abs(0x0003); a.rts()

    a.label("tm_write_n")
    a.cly()
    a.label("tm_wnlp")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.lda_zp(ZP_PAL); a.sta_abs(0x0003)
    a.iny(); a.dex(); a.bne("tm_wnlp")
    a.rts()

    a.label("tm_draw_static")
    a.lda_imm(1); a.jsr("tm_set_bat_row")
    a.lda_imm(0x12); a.sta_zp(ZP_PAL)
    a.lda_imm_lo("tm_str_title"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("tm_str_title"); a.sta_zp(ZP_PTR_HI)
    a.jsr("tm_write_str32")

    a.lda_imm(2); a.jsr("tm_set_bat_row")
    a.lda_imm_lo("tm_str_eq"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("tm_str_eq"); a.sta_zp(ZP_PTR_HI)
    a.jsr("tm_write_str32")

    a.lda_imm(22); a.jsr("tm_set_bat_row")
    a.lda_imm(0x32); a.sta_zp(ZP_PAL)
    a.lda_imm_lo("tm_str_mn"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("tm_str_mn"); a.sta_zp(ZP_PTR_HI)
    a.jsr("tm_write_str32")

    a.lda_imm(23); a.jsr("tm_set_bat_row")
    a.lda_imm(0x42); a.sta_zp(ZP_PAL)
    a.lda_imm_lo("tm_str_h1"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("tm_str_h1"); a.sta_zp(ZP_PTR_HI)
    a.jsr("tm_write_str32")

    a.lda_imm(24); a.jsr("tm_set_bat_row")
    a.lda_imm_lo("tm_str_h2"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("tm_str_h2"); a.sta_zp(ZP_PTR_HI)
    a.jsr("tm_write_str32")
    a.rts()

    a.label("tm_draw_dynamic")
    # Row 3: "CLIP XXX/118 BG B/T <12-char BG>" (5+3+8+1+1+1+1+12 = 32 chars!)
    a.ldx_abs(TH_TAUNT_IDX)
    a.lda_abs_x("tm_clip_groups")
    a.tax()
    a.lda_abs_x("tm_grp_bg_count")
    a.sta_zp(ZP_GRP)
    a.lda_abs_x("tm_grp_bg_start")
    a.sta_zp(ZP_TMP)
    a.lda_abs(TH_TAUNT_BG)
    a.clc(); a.adc_zp(ZP_TMP)
    a.sta_zp(ZP_TMP)             # global bg_idx (0..18)

    a.lda_imm(3); a.jsr("tm_set_bat_row")
    a.lda_imm(0x32); a.sta_zp(ZP_PAL)
    a.lda_imm_lo("tm_str_pfx"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("tm_str_pfx"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(5); a.jsr("tm_write_n")

    a.lda_abs(TH_TAUNT_IDX); a.inc_a(); a.jsr("tm_to_dec3")
    a.lda_zp(ZP_HUN); a.jsr("tm_put_ch")
    a.lda_zp(ZP_TEN); a.jsr("tm_put_ch")
    a.lda_zp(ZP_ONE); a.jsr("tm_put_ch")

    a.lda_imm_lo("tm_str_mid"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("tm_str_mid"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(8); a.jsr("tm_write_n")

    a.lda_abs(TH_TAUNT_BG)
    a.clc(); a.adc_imm(ord("1")); a.jsr("tm_put_ch")
    a.lda_imm(ord("/")); a.jsr("tm_put_ch")
    a.lda_zp(ZP_GRP)
    a.clc(); a.adc_imm(ord("0")); a.jsr("tm_put_ch")
    a.lda_imm(ord(" ")); a.jsr("tm_put_ch")

    a.ldx_zp(ZP_TMP)
    a.lda_abs_x("tm_bg_ptrs_lo"); a.sta_zp(ZP_PTR_LO)
    a.lda_abs_x("tm_bg_ptrs_hi"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(12); a.jsr("tm_write_n")

    # Rows 5..20: 16 visible clips (1 cursor + 3 digits + 1 space + 27 label = 32 chars)
    a.lda_imm(5); a.sta_zp(ZP_ROW)
    a.lda_abs(TH_TAUNT_SCROLL); a.sta_zp(ZP_SEQ)
    a.lda_imm(VISIBLE_ROWS); a.sta_zp(ZP_CNT)

    a.label("tm_row_lp")
    a.lda_zp(ZP_ROW); a.jsr("tm_set_bat_row")
    a.lda_zp(ZP_SEQ)
    a.cmp_abs(TH_TAUNT_IDX)
    a.beq("tm_row_sel")
    a.lda_imm(0x02); a.sta_zp(ZP_PAL)
    a.lda_imm(ord(" ")); a.jsr("tm_put_ch")
    a.bra("tm_row_num")
    a.label("tm_row_sel")
    a.lda_imm(0x22); a.sta_zp(ZP_PAL)
    a.lda_imm(0x7F); a.jsr("tm_put_ch")

    a.label("tm_row_num")
    a.lda_zp(ZP_SEQ); a.inc_a(); a.jsr("tm_to_dec3")
    a.lda_zp(ZP_HUN); a.jsr("tm_put_ch")
    a.lda_zp(ZP_TEN); a.jsr("tm_put_ch")
    a.lda_zp(ZP_ONE); a.jsr("tm_put_ch")
    a.lda_imm(ord(" ")); a.jsr("tm_put_ch")

    a.ldx_zp(ZP_SEQ)
    a.lda_abs_x("tm_lbl_ptrs_lo"); a.sta_zp(ZP_PTR_LO)
    a.lda_abs_x("tm_lbl_ptrs_hi"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(TITLE_WIDTH); a.jsr("tm_write_n")

    a.inc_zp(ZP_ROW)
    a.inc_zp(ZP_SEQ)
    a.dec_zp(ZP_CNT)
    a.bne("tm_row_lp")
    a.rts()

    # =======================================================================
    # Static Data
    # =======================================================================
    a.label("tm_theater_desc")
    a.emit(*make_cd_desc(THEATER_NUM_SECS, THEATER_ABS_SEC))

    a.label("tm_bg_descs")
    for bg in bgs:
        a.emit(*make_cd_desc(bg["n_sec"], bg["abs_sec"]))

    def emit_s(lbl: str, text: str, exact_len: int):
        assert len(text) == exact_len, f"{lbl}: {len(text)} != {exact_len}"
        a.label(lbl); a.emit(*text.encode("ascii"))

    emit_s("tm_str_title", "   BATTLE TAUNTS: ALL CLIPS     ", 32)
    emit_s("tm_str_eq",    "=" * 32, 32)
    emit_s("tm_str_mn",    "_" * 32, 32)
    emit_s("tm_str_h1",    " I/RUN:Play  SEL:BG  L/R:Page   ", 32)
    emit_s("tm_str_h2",    " U/D:Select     II:Theater Menu ", 32)
    emit_s("tm_str_pfx",   "CLIP ", 5)
    emit_s("tm_str_mid",   f"/{num_clips:03d} BG ", 8)

    NAVY   = rgb9(0, 1, 2)
    WHITE  = rgb9(7, 7, 7)
    BLACK  = rgb9(0, 0, 0)
    GOLD   = rgb9(7, 6, 1)
    ORANGE = rgb9(4, 1, 0)
    HILITE = rgb9(1, 2, 5)
    YELLOW = rgb9(7, 7, 2)
    CYAN   = rgb9(2, 7, 7)
    DARK   = rgb9(0, 0, 1)
    SILVER = rgb9(5, 6, 6)
    palettes = [
        [NAVY, WHITE,  BLACK,  NAVY]   + [BLACK] * 12,
        [NAVY, GOLD,   ORANGE, NAVY]   + [BLACK] * 12,
        [NAVY, YELLOW, BLACK,  HILITE] + [BLACK] * 12,
        [NAVY, CYAN,   BLACK,  NAVY]   + [BLACK] * 12,
        [NAVY, SILVER, BLACK,  DARK]   + [BLACK] * 12,
    ]
    a.label("tm_pal")
    for pal in palettes:
        for col in pal:
            a.emit(col & 0xFF, (col >> 8) & 0xFF)

    a.label("tm_font")
    a.emit(*build_8x8_font_p0p1())

    a.label("tm_bg_ptrs_lo")
    for i in range(num_bgs): a.emit_lo_byte(f"tm_bg_{i}")
    a.label("tm_bg_ptrs_hi")
    for i in range(num_bgs): a.emit_hi_byte(f"tm_bg_{i}")
    for i, bg in enumerate(bgs):
        emit_s(f"tm_bg_{i}", bg["label"], 12)

    a.label("tm_grp_bg_start")
    for grp in groups: a.emit(grp["bg_start"])
    a.label("tm_grp_bg_count")
    for grp in groups: a.emit(grp["bg_count"])

    a.label("tm_clip_banks")
    for cl in clips: a.emit(cl["bank"])
    a.label("tm_clip_ids")
    for cl in clips: a.emit(cl["clip"])
    a.label("tm_clip_sides")
    for cl in clips: a.emit(0x00 if cl["side"] == "player" else 0xFF)
    a.label("tm_clip_groups")
    for cl in clips: a.emit(cl["group_idx"])

    a.label("tm_lbl_ptrs_lo")
    for i in range(num_clips): a.emit_lo_byte(f"tm_lbl_{i}")
    a.label("tm_lbl_ptrs_hi")
    for i in range(num_clips): a.emit_hi_byte(f"tm_lbl_{i}")
    for i, cl in enumerate(clips):
        lbl_str = cl["label"].ljust(TITLE_WIDTH)[:TITLE_WIDTH]
        emit_s(f"tm_lbl_{i}", lbl_str, TITLE_WIDTH)

    blob = a.link()
    max_size = TAUNT_MENU_NUM_SECS * 2048
    assert len(blob) <= max_size, f"Taunts Menu Scene too big: {len(blob)} > {max_size}"
    padded = blob + b"\x00" * (max_size - len(blob))
    return padded, {
        "used_bytes": len(blob),
        "max_bytes": max_size,
        "labels": a.labels,
        "num_clips": num_clips,
        "num_bgs": num_bgs,
        "num_groups": num_groups,
    }


def make_cd_desc_addr0002(n_sec: int, abs_sec: int) -> bytes:
    """8-byte CD descriptor targeting Bank 1+ ($8000+, bank=0, addr=$0002, type=0x06)."""
    rel = abs_sec - CD_BASE_OFFSET
    return bytes([
        n_sec & 0xFF,
        0x00, 0x02, 0x00,
        (rel >> 16) & 0xFF,
        (rel >> 8) & 0xFF,
        rel & 0xFF,
        0x06,
    ])


def build_attacks_menu_scene(attacks_data: dict, track2_path: str, enable_subtitles: bool | None = None) -> tuple[bytes, dict]:
    """
    Standalone 3rd Theater Menu Scene (sectors 17057..17060 = 8 KB @ $6000..$7FFF):
      - Lists all 26 subtitled Battle Attack voice clips.
      - Paginates 16 visible rows (UP/DOWN wrap, LEFT/RIGHT +-16 page).
      - On I/RUN: launches the full battle attack scene (pre-init $3D55/$3D63/$3D64,
        VDC/RCR/Fighter RAM, cmd 1 -> taunt_b0_sec -> $6014).
      - On SELECT: plays the selected clip directly inside #66 via BIOS AD_TRANS ($E033)
        + AD_PLAY ($E03C) (and triggers $AC00/$AC03 only when enable_subtitles=True).
    """
    import extract_battle_attacks
    import patch_battle_attacks
    if enable_subtitles is None:
        enable_subtitles = patch_battle_attacks.ENABLE_ATTACK_SUBTITLES
    clips = attacks_data["clips"]
    num_clips = len(clips)
    assert VISIBLE_ROWS <= num_clips <= 255

    # Extract exact ADPCM metadata (rel_sec, n_sec, addr, len, rate, clip_idx) from ORIG_TRACK2
    mod_cache = {}
    clip_meta = []
    with open(track2_path, "rb") as f:
        for cl in clips:
            msec = cl["module_sec"]
            if msec not in mod_cache:
                b1 = cd_mode1.read_user_sectors(f, msec, 3)
                mod_cache[msec] = extract_battle_attacks.parse_attack_module_banks(b1)
            ent = mod_cache[msec][cl["slot"]]
            assert ent["abs_sec"] == cl["bank_abs_sec"]
            cinfo = ent["clips"][cl["clip"]]
            rel = ent["abs_sec"] - CD_BASE_OFFSET
            clip_meta.append((
                (rel >> 16) & 0xFF, (rel >> 8) & 0xFF, rel & 0xFF,
                ent["n_sec"],
                cinfo["addr"] & 0xFF, cinfo["addr"] >> 8,
                cinfo["len"] & 0xFF, cinfo["len"] >> 8,
                cinfo["rate"], cl["clip"],
            ))

    ZP_PTR_LO = 0x01
    ZP_PTR_HI = 0x02
    ZP_TMP    = 0x03
    ZP_PAL    = 0x04
    ZP_ROW    = 0x05
    ZP_CNT    = 0x06
    ZP_SEQ    = 0x07
    ZP_TEN    = 0x08
    ZP_ONE    = 0x09
    ZP_VLO    = 0x0A
    ZP_VHI    = 0x0B

    a = Asm6280Ex(0x6000)

    a.label("am_entry")
    a.jsr(0x42DB)
    a.jsr(0x4368)
    a.jsr(0x4256)
    a.jsr(0x4324)  # MWR=$0050, SATB=$0F00, DCR=$0010
    a.lda_imm(0x0F); a.sta_zp(0x5E)
    a.stz_zp(0x56); a.stz_zp(0x57)
    a.stz_zp(0x58); a.stz_zp(0x43); a.stz_zp(0x79)
    a.stz_abs(0x264B)
    a.stz_abs(0x264C)
    a.lda_imm(0x80); a.sta_abs(0x2F05)
    a.stz_abs(0x2DC9)
    a.stz_abs(0x2D8F)
    a.stz_abs(0x2D90)

    a.lda_imm(0x04)
    a.sta_abs(TH_MODE)
    a.stz_abs(ATK_SUB_ACTIVE)
    a.stz_abs(ATK_IN_SCENE)
    a.lda_abs(TH_ATK_IDX)
    a.cmp_imm(num_clips)
    a.bcc("am_idx_ok")
    a.stz_abs(TH_ATK_IDX)
    a.stz_abs(TH_ATK_SCROLL)
    a.label("am_idx_ok")
    a.jsr("am_sync_scroll")

    a.st0(0x09); a.st1(0x00); a.st2(0x00)
    a.st0(0x0D); a.st1(0xDF); a.st2(0x00)
    a.st0(0x06); a.st1(0x00); a.st2(0x00)

    # Clear BAT $0000..$03FF
    a.st0(0x00); a.st1(0x00); a.st2(0x00)
    a.st0(0x02)
    a.ldx_imm(0x04)
    a.cly()
    a.label("am_clr_bat")
    a.st1(0x20); a.st2(0x02)
    a.dey()
    a.bne("am_clr_bat")
    a.dex()
    a.bne("am_clr_bat")

    # Clear SATB $0F00..$0FFF (256 words)
    a.st0(0x00); a.st1(0x00); a.st2(0x0F)
    a.st0(0x02)
    a.cly()
    a.label("am_clr_satb")
    a.st1(0x00); a.st2(0x00)
    a.dey()
    a.bne("am_clr_satb")

    if enable_subtitles:
        # Load Shared Battle Attack Engine (17061..17062 -> Bank $51+$01 @ $AC00)
        a.emit(0x43, 0x20); a.pha()
        a.lda_zp(0x51); a.clc(); a.adc_imm(0x01); a.emit(0x53, 0x20)
        rel_atk = 17061 - CD_BASE_OFFSET
        a.stz_zp(0xF8); a.lda_imm(0x10); a.sta_zp(0xF9)
        a.stz_zp(0xFA); a.lda_imm(0xAC); a.sta_zp(0xFB)
        a.lda_imm((rel_atk >> 16) & 0xFF); a.sta_zp(0xFC)
        a.lda_imm((rel_atk >> 8) & 0xFF);  a.sta_zp(0xFD)
        a.lda_imm(rel_atk & 0xFF);         a.sta_zp(0xFE)
        a.stz_zp(0xFF)
        a.jsr(0xE009)
        a.pla(); a.emit(0x53, 0x20)

    a.st0(0x00); a.st1(0x00); a.st2(0x22)
    a.st0(0x02)
    a.lda_imm_lo("am_font"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("am_font"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(96)
    a.label("am_fnt_tile")
    a.cly()
    a.label("am_fnt_p01")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.iny()
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0003)
    a.iny()
    a.cpy_imm(16)
    a.bne("am_fnt_p01")
    a.ldy_imm(8)
    a.label("am_fnt_p23")
    a.st1(0x00); a.st2(0x00)
    a.dey()
    a.bne("am_fnt_p23")
    a.clc()
    a.lda_zp(ZP_PTR_LO); a.adc_imm(16); a.sta_zp(ZP_PTR_LO)
    a.lda_zp(ZP_PTR_HI); a.adc_imm(0);  a.sta_zp(ZP_PTR_HI)
    a.dex()
    a.bne("am_fnt_tile")

    a.stz_abs(0x0402); a.stz_abs(0x0403)
    a.lda_imm_lo("am_pal"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("am_pal"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(5)
    a.label("am_pal_blk")
    a.cly()
    a.label("am_pal_w")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0404); a.iny()
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0405); a.iny()
    a.cpy_imm(32)
    a.bne("am_pal_w")
    a.clc()
    a.lda_zp(ZP_PTR_LO); a.adc_imm(32); a.sta_zp(ZP_PTR_LO)
    a.lda_zp(ZP_PTR_HI); a.adc_imm(0);  a.sta_zp(ZP_PTR_HI)
    a.dex()
    a.bne("am_pal_blk")

    a.jsr("am_draw_static")
    a.jsr("am_draw_dynamic")

    a.lda_imm(0x01); a.sta_abs(0x2227)
    a.jsr(0x5327)
    a.stz_abs(0x222D)

    a.stz_abs("am_req_play")
    a.lda_imm_lo("am_vsync"); a.sta_zp(0x53)
    a.lda_imm_hi("am_vsync"); a.sta_zp(0x54)
    a.lda_imm(0xCC); a.sta_zp(0x4D)  # BG + SPR + VSync IRQ ON ($CC)
    a.stz_zp(0x4E)
    a.st0(0x05); a.st1(0xCC); a.st2(0x00)
    a.lda_imm(0x05); a.sta_zp(0xF7)
    a.jsr(0x42BB)
    a.label("am_idle")
    a.lda_abs("am_req_play")
    a.beq("am_idle_chk_exit")
    a.jsr("am_do_play")
    a.stz_abs("am_req_play")
    a.label("am_idle_chk_exit")
    a.lda_abs(0x264B)
    a.beq("am_idle")
    a.jmp(0x4118)

    # =======================================================================
    # VSync Handler
    # =======================================================================
    a.label("am_vsync")
    a.lda_abs("am_req_play")
    a.beq("am_vs_poll")
    a.jmp("am_tick_sub")
    a.label("am_vs_poll")
    a.lda_imm(0x01); a.sta_abs(0x2227)
    a.jsr(0x5327)
    a.lda_abs(0x222D)
    a.bne("am_have_in")
    a.jmp("am_tick_sub")
    a.label("am_have_in")
    a.sta_zp(ZP_TMP)

    # II ($02): Stop ADPCM & return to main Theater Mode menu (TH_MODE = 1)
    a.bit_imm(0x02)
    a.beq("am_chk_launch")
    a.stz_abs(ATK_SUB_ACTIVE)
    a.stz_abs(ATK_IN_SCENE)
    a.jsr(0x4884)
    a.jsr(0x4300)
    a.lda_imm(0x01)
    a.sta_abs(TH_MODE)
    a.lda_imm_lo("am_theater_desc"); a.sta_zp(0x7E)
    a.lda_imm_hi("am_theater_desc"); a.sta_zp(0x7F)
    a.stz_zp(0x80)
    a.lda_imm(0x01); a.sta_abs(0x264B)
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.stz_zp(0x5A);  a.stz_zp(0x57)
    a.jmp(0x40F1)

    # I ($01) or RUN ($08): Launch full battle attack scene (or exact voice+sub preview for unused_in_game clips)
    a.label("am_chk_launch")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x09)
    a.beq("am_chk_voice")
    a.ldx_abs(TH_ATK_IDX)
    a.lda_abs_x("am_clip_unused")
    a.bne("am_do_voice")
    a.jmp("am_launch_scene")

    # SELECT ($04): Quick voice + subtitle preview inside #66
    a.label("am_chk_voice")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x04)
    a.beq("am_chk_up")
    a.label("am_do_voice")
    a.lda_imm(0x01); a.sta_abs("am_req_play")
    a.jmp("am_tick_sub")

    # UP ($10)
    a.label("am_chk_up")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x10)
    a.beq("am_chk_down")
    a.lda_abs(TH_ATK_IDX)
    a.bne("am_up_dec")
    a.lda_imm(num_clips - 1)
    a.bra("am_set_idx")
    a.label("am_up_dec")
    a.dec_a()
    a.bra("am_set_idx")

    # DOWN ($40)
    a.label("am_chk_down")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x40)
    a.beq("am_chk_left")
    a.lda_abs(TH_ATK_IDX)
    a.inc_a()
    a.cmp_imm(num_clips)
    a.bcc("am_set_idx")
    a.cla()
    a.bra("am_set_idx")

    # LEFT ($80): -16 clamp 0
    a.label("am_chk_left")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x80)
    a.beq("am_chk_right")
    a.lda_abs(TH_ATK_IDX)
    a.cmp_imm(VISIBLE_ROWS)
    a.bcs("am_left_sub")
    a.cla()
    a.bra("am_set_idx")
    a.label("am_left_sub")
    a.sec(); a.sbc_imm(VISIBLE_ROWS)
    a.bra("am_set_idx")

    # RIGHT ($20): +16 clamp num_clips - 1
    a.label("am_chk_right")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x20)
    a.beq("am_tick_sub")
    a.lda_abs(TH_ATK_IDX)
    a.clc(); a.adc_imm(VISIBLE_ROWS)
    a.cmp_imm(num_clips)
    a.bcc("am_set_idx")
    a.lda_imm(num_clips - 1)

    a.label("am_set_idx")
    a.sta_abs(TH_ATK_IDX)
    a.jsr("am_sync_scroll")
    a.jsr("am_draw_dynamic")

    # Tick Shared Battle Attack Subtitle Engine ($AC03) in Bank $51+$01 if enabled
    a.label("am_tick_sub")
    if enable_subtitles:
        a.emit(0x43, 0x20); a.pha()
        a.lda_zp(0x51); a.clc(); a.adc_imm(0x01); a.emit(0x53, 0x20)
        a.jsr(0xAC03)
        a.pla(); a.emit(0x53, 0x20)
    a.jmp(0x40F1)

    # =======================================================================
    # am_launch_scene: Pre-init Battle RAM/VDC/RCR & launch taunt_b0_sec -> $6014
    # =======================================================================
    a.label("am_launch_scene")
    a.jsr(0x4884)             # Stop any preview ADPCM
    a.jsr(0x4300)             # Display OFF
    # Neutralize #66 VSync handler BEFORE any CD_READ so VSync cannot fire mid-load
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.lda_imm(0x04); a.sta_abs(TH_MODE)
    a.stz_abs(ATK_SUB_ACTIVE)
    a.lda_imm(0x01); a.sta_abs(ATK_IN_SCENE)
    a.lda_imm(20);   a.sta_abs(ATK_WARMUP)

    a.ldx_abs(TH_ATK_IDX)
    a.lda_abs_x("am_clip_3d55");  a.sta_abs(0x3D55)
    a.lda_abs_x("am_clip_sides"); a.sta_abs(0x3D63)
    a.lda_abs_x("am_clip_3d64");  a.sta_abs(0x3D64)
    a.lda_imm(0x04); a.sta_abs(0x3D65); a.sta_abs(0x3D68)
    a.lda_imm(0x20); a.sta_abs(0x3D66); a.sta_abs(0x3D67)
    a.stz_abs(0x3D69)

    # Clear actor slots $274F..$276F
    a.ldx_imm(33)
    a.label("am_clr_act")
    a.stz_abs_x(0x274E)
    a.dex()
    a.bne("am_clr_act")

    # Battle Actor Heap Init (matches Bank 0 $610B..$6126) & Scroll/HUD init ($8000..$801F)
    a.ldx_imm(0x80)
    a.label("am_init_heap")
    a.stz_abs_x(0x3554)
    a.stz_abs_x(0x35D4)
    a.stz_abs_x(0x3654)
    a.stz_abs_x(0x36D4)
    a.dex()
    a.bne("am_init_heap")
    a.lda_imm(0x55); a.sta_abs(0x301C)
    a.lda_imm(0x37); a.sta_abs(0x301D)
    a.lda_imm(0x80); a.sta_zp(0x44)        # Center yellow/blue HUD balance meter ($58AD st4)
    a.stz_zp(0x45)
    a.stz_abs(0x2EFB); a.stz_abs(0x2EFC)
    a.lda_imm(0x28); a.sta_abs(0x2EFE)
    a.stz_abs(0x2EFF)

    # Reset 64 actor slots ($32E0/$33E0 = $FF free, sprite state tables = 0, matching Bank 0 $62AF)
    a.ldx_imm(64)
    a.lda_imm(0xFF)
    a.label("am_init_slots")
    a.emit(0x9D, 0xDF, 0x32)  # STA $32DF,X ($32E0..$331F = $FF)
    a.emit(0x9D, 0xDF, 0x33)  # STA $33DF,X ($33E0..$341F = $FF)
    a.stz_abs_x(0x2C8E)
    a.stz_abs_x(0x2CCE)
    a.stz_abs_x(0x2A0E)
    a.stz_abs_x(0x2B0E)
    a.stz_abs_x(0x2ACE)
    a.stz_abs_x(0x29CE)
    a.dex()
    a.bne("am_init_slots")

    # Clear VCE palettes $000..$1FF + all VRAM $0000..$7FFF under SEI so VSync cannot clobber MAWR
    a.emit(0x78)              # SEI
    a.stz_abs(0x0402)
    a.stz_abs(0x0403)
    a.ldx_imm(0x02)           # 2 * 256 = 512 colors
    a.cly()
    a.label("am_clr_vce")
    a.stz_abs(0x0404)
    a.stz_abs(0x0405)
    a.dey()
    a.bne("am_clr_vce")
    a.dex()
    a.bne("am_clr_vce")

    # Ensure VDC CR auto-increment = +1 before clearing/blitting VRAM
    a.st0(0x05); a.st1(0x00); a.st2(0x00)
    a.st0(0x00); a.st1(0x00); a.st2(0x00)
    a.st0(0x02)
    a.ldx_imm(0x80)           # 128 * 256 = 32,768 words
    a.cly()
    a.label("am_clr_vram")
    a.st1(0x00); a.st2(0x00)
    a.dey()
    a.bne("am_clr_vram")
    a.dex()
    a.bne("am_clr_vram")
    a.emit(0x58)              # CLI

    # Silence any stale palette fader / deferred VRAM queues & ensure live camera ($52 = 0)
    a.lda_imm(0x80); a.sta_abs(0x2F05)
    a.stz_abs(0x2DC9)
    a.stz_abs(0x2D8F)
    a.stz_abs(0x2D90)
    a.stz_zp(0x52)
    a.stz_abs(0x2F01); a.stz_abs(0x2F02)
    a.stz_abs(0x2F03); a.stz_abs(0x2F04)

    # Pre-init battle VDC/SATB/RCR state (cmd 1 @ $415F preserves $56/$57 & VDC regs!)
    a.jsr(0x4324)             # MWR=$0050 (64x64 BAT) + standard VDC timing
    a.jsr(0x4721)             # SATB=$7F00, $5D=$00, $5E=$7F, DCR=$0010 (auto SATB DMA)
    a.st0(0x0D); a.st1(0xE7); a.st2(0x00)  # VDW = $00E7
    a.jsr(0x4256)             # Clean RCR disable
    a.stz_zp(0x58)
    a.lda_imm(0x06); a.sta_zp(0x43)
    a.lda_imm(0x07); a.sta_zp(0x79)
    a.lda_imm(0xAD); a.sta_zp(0x56)
    a.lda_imm(0x58); a.sta_zp(0x57)        # Resident Battle HUD RCR ($58AD)
    a.st0(0x06); a.st1(0x27); a.st2(0x01)  # RCR = $0127
    a.lda_imm(0x0C); a.sta_zp(0x4D)        # RCR + VSync IRQs ON (Display OFF until $6061!)
    a.stz_zp(0x4E)
    a.st0(0x05); a.st1(0x0C); a.st2(0x00)

    # Load authentic per-battle HUD (44376..44383) into VRAM $0000/$7000/$7600/$7700 & VCE $060..$0AF
    a.emit(0x43, 0x20); a.pha()            # Save MPR5 ($A000..$BFFF)
    a.lda_zp(0x51); a.clc(); a.adc_imm(0x02); a.emit(0x53, 0x20)  # Map Bank $51+$02 @ $A000

    # Pass 1: Shared HUD BAT (512 B) + BG7000 (2560 B) from ATK_HUD_ABS_SEC (2 sectors -> $A000)
    rel_hud_shared = ATK_HUD_ABS_SEC - CD_BASE_OFFSET
    a.stz_zp(0xF8); a.lda_imm(0x10); a.sta_zp(0xF9)
    a.stz_zp(0xFA); a.lda_imm(0xA0); a.sta_zp(0xFB)
    a.lda_imm((rel_hud_shared >> 16) & 0xFF); a.sta_zp(0xFC)
    a.lda_imm((rel_hud_shared >> 8) & 0xFF);  a.sta_zp(0xFD)
    a.lda_imm(rel_hud_shared & 0xFF);         a.sta_zp(0xFE)
    a.stz_zp(0xFF)
    a.jsr(0xE009)

    a.emit(0x78)              # SEI
    a.st0(0x05); a.st1(0x00); a.st2(0x00)  # Auto-inc +1
    a.stz_zp(ZP_PTR_LO)
    a.lda_imm(0xA0); a.sta_zp(ZP_PTR_HI)
    a.st0(0x00); a.st1(0x00); a.st2(0x00)  # MAWR = $0000 (HUD BAT)
    a.st0(0x02)
    a.ldx_imm(2)              # 2 pages = 512 B
    a.jsr("am_copy_vram_pages")
    a.st0(0x00); a.st1(0x00); a.st2(0x70)  # MAWR = $7000 (HUD BG tiles)
    a.st0(0x02)
    a.ldx_imm(10)             # 10 pages = 2560 B
    a.jsr("am_copy_vram_pages")

    # Blit HUD Sprites ($7800 WAIT, $7980 MELEE, $7B80 edge masks) & VCE SPR 8..9 ($180..$19F)
    a.st0(0x00); a.st1(0x00); a.st2(0x78)  # MAWR = $7800 (128 B = 64 words)
    a.st0(0x02)
    a.cly()
    a.label("am_spr0_lp")
    a.lda_abs_y(0xAC00); a.sta_abs(0x0002); a.iny()
    a.lda_abs_y(0xAC00); a.sta_abs(0x0003); a.iny()
    a.cpy_imm(128)
    a.bne("am_spr0_lp")

    a.st0(0x00); a.st1(0x80); a.st2(0x79)  # MAWR = $7980 (256 B = 128 words)
    a.st0(0x02)
    a.cly()
    a.label("am_spr6_lp")
    a.lda_abs_y(0xAC80); a.sta_abs(0x0002); a.iny()
    a.lda_abs_y(0xAC80); a.sta_abs(0x0003); a.iny()
    a.bne("am_spr6_lp")

    a.st0(0x00); a.st1(0x80); a.st2(0x7B)  # MAWR = $7B80 (256 B = 128 words)
    a.st0(0x02)
    a.cly()
    a.label("am_spr14_lp")
    a.lda_abs_y(0xAD80); a.sta_abs(0x0002); a.iny()
    a.lda_abs_y(0xAD80); a.sta_abs(0x0003); a.iny()
    a.bne("am_spr14_lp")

    a.lda_imm(0xD0); a.sta_abs(0x0402)     # VCE SPR Palette 13..14 ($1D0..$1EF, 64 B)
    a.lda_imm(0x01); a.sta_abs(0x0403)
    a.cly()
    a.label("am_spal_lp")
    a.lda_abs_y(0xAE80); a.sta_abs(0x0404); a.iny()
    a.lda_abs_y(0xAE80); a.sta_abs(0x0405); a.iny()
    a.cpy_imm(64)
    a.bne("am_spal_lp")
    a.emit(0x58)              # CLI

    # Pass 2: Per-battle Left/Right Portraits ($7600/$7700) + BG Palettes 6..10 ($060..$0AF)
    a.ldx_abs(TH_ATK_IDX)
    a.lda_abs_x("am_clip_b0_idx")
    a.tax()
    rel_hud_bat = (ATK_HUD_ABS_SEC + 2) - CD_BASE_OFFSET
    a.stz_zp(0xF8); a.lda_imm(0x10); a.sta_zp(0xF9)
    a.stz_zp(0xFA); a.lda_imm(0xA0); a.sta_zp(0xFB)
    a.clc()
    a.lda_abs_x("am_hud_sec_off"); a.adc_imm(rel_hud_bat & 0xFF); a.sta_zp(0xFE)
    a.lda_imm((rel_hud_bat >> 8) & 0xFF); a.adc_imm(0x00); a.sta_zp(0xFD)
    a.lda_imm((rel_hud_bat >> 16) & 0xFF); a.adc_imm(0x00); a.sta_zp(0xFC)
    a.stz_zp(0xFF)
    a.jsr(0xE009)

    a.ldx_abs(TH_ATK_IDX)
    a.lda_abs_x("am_clip_b0_idx")
    a.tax()
    a.lda_abs_x("am_hud_ptr_hi")
    a.emit(0x78)              # SEI
    a.sta_zp(ZP_PTR_HI)
    a.stz_zp(ZP_PTR_LO)
    a.st0(0x00); a.st1(0x00); a.st2(0x76)  # MAWR = $7600 (Left Portrait)
    a.st0(0x02)
    a.ldx_imm(2)              # 2 pages = 512 B
    a.jsr("am_copy_vram_pages")
    a.st0(0x00); a.st1(0x00); a.st2(0x77)  # MAWR = $7700 (Right Portrait)
    a.st0(0x02)
    a.ldx_imm(2)              # 2 pages = 512 B
    a.jsr("am_copy_vram_pages")

    # Copy 160 B (80 colors) into VCE BG palettes 6..10 ($060..$0AF)
    a.lda_imm(0x60); a.sta_abs(0x0402)
    a.stz_abs(0x0403)
    a.cly()
    a.label("am_hud_pal_loop")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0404)
    a.iny()
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0405)
    a.iny()
    a.cpy_imm(160)
    a.bne("am_hud_pal_loop")
    a.st0(0x05); a.st1(0x0C); a.st2(0x00)  # Restore VDC CR RCR+VSync auto-inc +1
    a.emit(0x58)              # CLI

    # Copy 60Hz HUD VSync helper (sp45..sp51 + BG7 palette cycler) to Work RAM $2680..$274E
    hud_vsync_blob = build_hud_vsync_tick_blob()
    assert len(hud_vsync_blob) <= 0x274E - 0x2680, f"hud_vsync_blob too large: {len(hud_vsync_blob)}"
    a.cly()
    a.label("am_copy_hvt")
    a.lda_abs_y("am_hud_vsync_src")
    a.emit_abs(0x99, 0x2680)
    a.iny()
    a.cpy_imm(len(hud_vsync_blob))
    a.bne("am_copy_hvt")

    # Pre-emit HUD sprites (s12..s18 WAIT/MELEE/edge masks) into SATB $7F30..$7F4B before cmd 1!
    a.emit(0x78)
    a.jsr(0x2680)
    a.emit(0x58)

    a.pla(); a.emit(0x53, 0x20)            # Restore MPR5

    # Point $7E/$7F/$80 to taunt_b0_sec CD descriptor (n_sec=4) and trigger cmd 1
    a.ldx_abs(TH_ATK_IDX)
    a.lda_abs_x("am_clip_b0_idx")
    a.tax()
    a.lda_abs_x("am_b0_ptrs_lo"); a.sta_zp(0x7E)
    a.lda_abs_x("am_b0_ptrs_hi"); a.sta_zp(0x7F)
    a.stz_zp(0x80)
    a.lda_imm(0x01); a.sta_abs(0x264B)
    a.stz_zp(0x5A)
    a.jmp(0x40F1)

    # Helper: Copy X * 256 bytes (X * 128 words) from (ZP_PTR_LO) to VDC VWR ($0002/$0003)
    a.label("am_copy_vram_pages")
    a.cly()
    a.label("am_cvp_loop")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.iny()
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0003)
    a.iny()
    a.bne("am_cvp_loop")
    a.inc_zp(ZP_PTR_HI)
    a.dex()
    a.bne("am_cvp_loop")
    a.rts()

    # =======================================================================
    # am_do_play: Play selected clip via AD_TRANS ($E033) + AD_PLAY ($E03C) + $AC00
    # =======================================================================
    a.label("am_do_play")
    a.jsr(0x4884)  # Stop any previous ADPCM
    a.jsr("am_load_meta_ptr")

    # 1. AD_TRANS ($E033): $FC/$FD/$FE = rel_sec, $F8 = n_sec, $FA=$FB=$FF=0
    a.cly();    a.lda_ind_y(ZP_PTR_LO); a.sta_zp(0xFC)
    a.iny();    a.lda_ind_y(ZP_PTR_LO); a.sta_zp(0xFD)
    a.iny();    a.lda_ind_y(ZP_PTR_LO); a.sta_zp(0xFE)
    a.iny();    a.lda_ind_y(ZP_PTR_LO); a.sta_zp(0xF8)
    a.stz_zp(0xFA); a.stz_zp(0xFB); a.stz_zp(0xFF)
    a.jsr(0xE033)

    # 2. AD_PLAY ($E03C): $FA/$FB = addr, $F8/$F9 = len, $FF = rate, $FE = 0
    a.jsr("am_load_meta_ptr")
    a.ldy_imm(4); a.lda_ind_y(ZP_PTR_LO); a.sta_zp(0xFA)
    a.iny();      a.lda_ind_y(ZP_PTR_LO); a.sta_zp(0xFB)
    a.iny();      a.lda_ind_y(ZP_PTR_LO); a.sta_zp(0xF8)
    a.iny();      a.lda_ind_y(ZP_PTR_LO); a.sta_zp(0xF9)
    a.iny();      a.lda_ind_y(ZP_PTR_LO); a.sta_zp(0xFF)
    a.stz_zp(0xFE)
    a.jsr(0xE03C)

    if enable_subtitles:
        # 3. Trigger Shared Battle Attack Subtitle Engine ($AC00) via $BC00 header in Bank $51+$01
        a.jsr("am_load_meta_ptr")
        a.emit(0x43, 0x20); a.pha()
        a.lda_zp(0x51); a.clc(); a.adc_imm(0x01); a.emit(0x53, 0x20)
        a.sta_abs(0x301B)
        a.stz_abs(0xBC00)
        a.cly(); a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0xBC01)
        a.iny(); a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0xBC02)
        a.iny(); a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0xBC03)
        a.iny(); a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0xBC04)
        a.ldy_imm(9); a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x3511)
        a.lda_imm(0x05); a.sta_abs(0x3019)
        a.lda_imm(0xDC); a.sta_abs(0x301A)
        a.jsr(0xAC00)
        a.pla(); a.emit(0x53, 0x20)
    a.rts()

    a.label("am_load_meta_ptr")
    a.ldx_abs(TH_ATK_IDX)
    a.lda_abs_x("am_meta_ptrs_lo"); a.sta_zp(ZP_PTR_LO)
    a.lda_abs_x("am_meta_ptrs_hi"); a.sta_zp(ZP_PTR_HI)
    a.rts()

    # =======================================================================
    # Helpers: sync_scroll, draw_static, draw_dynamic
    # =======================================================================
    a.label("am_sync_scroll")
    a.lda_abs(TH_ATK_IDX)
    a.cmp_abs(TH_ATK_SCROLL)
    a.bcs("am_chk_bot")
    a.sta_abs(TH_ATK_SCROLL)
    a.rts()
    a.label("am_chk_bot")
    a.sec(); a.sbc_abs(TH_ATK_SCROLL)
    a.cmp_imm(VISIBLE_ROWS)
    a.bcc("am_sc_ok")
    a.lda_abs(TH_ATK_IDX)
    a.sec(); a.sbc_imm(VISIBLE_ROWS - 1)
    a.sta_abs(TH_ATK_SCROLL)
    a.label("am_sc_ok")
    a.rts()

    a.label("am_draw_static")
    a.st0(0x00); a.st1(0x20); a.st2(0x00)
    a.st0(0x02)
    a.lda_imm_lo("am_str_title"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("am_str_title"); a.sta_zp(ZP_PTR_HI)
    a.lda_imm(0x12); a.jsr("am_wr32")

    a.st0(0x00); a.st1(0x40); a.st2(0x00)
    a.st0(0x02)
    a.lda_imm_lo("am_str_eq"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("am_str_eq"); a.sta_zp(ZP_PTR_HI)
    a.lda_imm(0x32); a.jsr("am_wr32")

    a.st0(0x00); a.st1(0xC0); a.st2(0x02)
    a.st0(0x02)
    a.lda_imm_lo("am_str_mn"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("am_str_mn"); a.sta_zp(ZP_PTR_HI)
    a.lda_imm(0x32); a.jsr("am_wr32")

    a.st0(0x00); a.st1(0xE0); a.st2(0x02)
    a.st0(0x02)
    a.lda_imm_lo("am_str_h1"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("am_str_h1"); a.sta_zp(ZP_PTR_HI)
    a.lda_imm(0x42); a.jsr("am_wr32")

    a.st0(0x00); a.st1(0x00); a.st2(0x03)
    a.st0(0x02)
    a.lda_imm_lo("am_str_h2"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("am_str_h2"); a.sta_zp(ZP_PTR_HI)
    a.lda_imm(0x42); a.jsr("am_wr32")
    a.lda_zp(0xF7); a.sta_abs(0x0000)
    a.rts()

    a.label("am_wr32")
    a.sta_zp(ZP_PAL)
    a.cly()
    a.label("am_w32_lp")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.lda_zp(ZP_PAL);       a.sta_abs(0x0003)
    a.iny()
    a.cpy_imm(32)
    a.bne("am_w32_lp")
    a.rts()

    a.label("am_draw_dynamic")
    a.st0(0x00); a.st1(0x61); a.st2(0x00)
    a.st0(0x02)
    a.lda_imm_lo("am_str_pfx"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("am_str_pfx"); a.sta_zp(ZP_PTR_HI)
    a.cly()
    a.label("am_pfx_lp")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.lda_imm(0x32); a.sta_abs(0x0003)
    a.iny(); a.cpy_imm(5); a.bne("am_pfx_lp")

    a.lda_abs(TH_ATK_IDX)
    a.inc_a()
    a.jsr("am_u8_to_2dec")
    a.lda_zp(ZP_TEN); a.clc(); a.adc_imm(0x30); a.sta_abs(0x0002); a.lda_imm(0x32); a.sta_abs(0x0003)
    a.lda_zp(ZP_ONE); a.clc(); a.adc_imm(0x30); a.sta_abs(0x0002); a.lda_imm(0x32); a.sta_abs(0x0003)

    a.lda_imm_lo("am_str_mid"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("am_str_mid"); a.sta_zp(ZP_PTR_HI)
    a.cly()
    a.label("am_mid_lp")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.lda_imm(0x32); a.sta_abs(0x0003)
    a.iny(); a.cpy_imm(23); a.bne("am_mid_lp")

    a.stz_zp(ZP_ROW)
    a.label("am_row_lp")
    a.lda_zp(ZP_ROW); a.clc(); a.adc_imm(4)
    a.stz_zp(ZP_VHI)
    a.asl_a(); a.rol_zp(ZP_VHI)
    a.asl_a(); a.rol_zp(ZP_VHI)
    a.asl_a(); a.rol_zp(ZP_VHI)
    a.asl_a(); a.rol_zp(ZP_VHI)
    a.asl_a(); a.rol_zp(ZP_VHI)
    a.sta_zp(ZP_VLO)
    a.st0(0x00); a.lda_zp(ZP_VLO); a.sta_abs(0x0002); a.lda_zp(ZP_VHI); a.sta_abs(0x0003)
    a.st0(0x02)

    a.lda_abs(TH_ATK_SCROLL); a.clc(); a.adc_zp(ZP_ROW); a.sta_zp(ZP_SEQ)
    a.lda_zp(ZP_SEQ); a.cmp_abs(TH_ATK_IDX)
    a.beq("am_row_sel")
    a.lda_imm(0x02); a.sta_zp(ZP_PAL)
    a.lda_imm(0x20); a.sta_abs(0x0002); a.lda_zp(ZP_PAL); a.sta_abs(0x0003)
    a.bra("am_row_num")
    a.label("am_row_sel")
    a.lda_imm(0x22); a.sta_zp(ZP_PAL)
    a.lda_imm(0x7F); a.sta_abs(0x0002); a.lda_zp(ZP_PAL); a.sta_abs(0x0003)

    a.label("am_row_num")
    a.lda_zp(ZP_SEQ); a.inc_a()
    a.jsr("am_u8_to_2dec")
    a.lda_zp(ZP_TEN); a.clc(); a.adc_imm(0x30); a.sta_abs(0x0002); a.lda_zp(ZP_PAL); a.sta_abs(0x0003)
    a.lda_zp(ZP_ONE); a.clc(); a.adc_imm(0x30); a.sta_abs(0x0002); a.lda_zp(ZP_PAL); a.sta_abs(0x0003)
    a.lda_imm(0x20); a.sta_abs(0x0002); a.lda_zp(ZP_PAL); a.sta_abs(0x0003)

    a.ldx_zp(ZP_SEQ)
    a.lda_abs_x("am_lbl_ptrs_lo"); a.sta_zp(ZP_PTR_LO)
    a.lda_abs_x("am_lbl_ptrs_hi"); a.sta_zp(ZP_PTR_HI)
    a.cly()
    a.label("am_ttl_lp")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.lda_zp(ZP_PAL);       a.sta_abs(0x0003)
    a.iny(); a.cpy_imm(TITLE_WIDTH)
    a.bne("am_ttl_lp")

    a.lda_imm(0x20); a.sta_abs(0x0002); a.lda_zp(ZP_PAL); a.sta_abs(0x0003)
    a.inc_zp(ZP_ROW)
    a.lda_zp(ZP_ROW); a.cmp_imm(VISIBLE_ROWS)
    a.beq("am_rows_done")
    a.jmp("am_row_lp")
    a.label("am_rows_done")
    a.lda_zp(0xF7); a.sta_abs(0x0000)
    a.rts()

    a.label("am_u8_to_2dec")
    a.stz_zp(ZP_TEN)
    a.label("am_u8_lp")
    a.cmp_imm(10)
    a.bcc("am_u8_done")
    a.sec(); a.sbc_imm(10)
    a.inc_zp(ZP_TEN)
    a.bra("am_u8_lp")
    a.label("am_u8_done")
    a.sta_zp(ZP_ONE)
    a.rts()

    # =======================================================================
    # Data Tables
    # =======================================================================
    a.label("am_theater_desc")
    a.emit(*make_cd_desc(THEATER_NUM_SECS, THEATER_ABS_SEC))
    a.label("am_req_play")
    a.emit(0x00)

    a.label("am_hud_vsync_src")
    a.emit(*hud_vsync_blob)

    def emit_s(lbl: str, text: str, exact_len: int):
        assert len(text) == exact_len, f"{lbl}: {len(text)} != {exact_len}"
        a.label(lbl); a.emit(*text.encode("ascii"))

    if enable_subtitles:
        emit_s("am_str_title", "  BATTLE ATTACKS: SUBTITLED     ", 32)
        emit_s("am_str_mid",   f"/{num_clips:02d}  SPOKEN DIALOGUE   ", 23)
    else:
        emit_s("am_str_title", "  BATTLE ATTACKS: SCENE TEST    ", 32)
        emit_s("am_str_mid",   f"/{num_clips:02d}  SCENE LAUNCH TEST ", 23)
    emit_s("am_str_eq",    "=" * 32, 32)
    emit_s("am_str_mn",    "_" * 32, 32)
    emit_s("am_str_h1",    " I/RUN:Scene    SEL:Voice       ", 32)
    emit_s("am_str_h2",    " U/D:Select     II:Theater Menu ", 32)
    emit_s("am_str_pfx",   "CLIP ", 5)

    NAVY   = rgb9(0, 1, 2)
    WHITE  = rgb9(7, 7, 7)
    BLACK  = rgb9(0, 0, 0)
    GOLD   = rgb9(7, 6, 1)
    ORANGE = rgb9(4, 1, 0)
    HILITE = rgb9(1, 2, 5)
    YELLOW = rgb9(7, 7, 2)
    CYAN   = rgb9(2, 7, 7)
    DARK   = rgb9(0, 0, 1)
    SILVER = rgb9(5, 6, 6)
    palettes = [
        [NAVY, WHITE,  BLACK,  NAVY]   + [BLACK] * 12,
        [NAVY, GOLD,   ORANGE, NAVY]   + [BLACK] * 12,
        [NAVY, YELLOW, BLACK,  HILITE] + [BLACK] * 12,
        [NAVY, CYAN,   BLACK,  NAVY]   + [BLACK] * 12,
        [NAVY, SILVER, BLACK,  DARK]   + [BLACK] * 12,
    ]
    a.label("am_pal")
    for pal in palettes:
        for col in pal:
            a.emit(col & 0xFF, (col >> 8) & 0xFF)

    a.label("am_font")
    a.emit(*build_8x8_font_p0p1())

    a.label("am_meta_ptrs_lo")
    for i in range(num_clips): a.emit_lo_byte(f"am_meta_{i}")
    a.label("am_meta_ptrs_hi")
    for i in range(num_clips): a.emit_hi_byte(f"am_meta_{i}")
    for i, meta in enumerate(clip_meta):
        a.label(f"am_meta_{i}")
        a.emit(*meta)

    b0_secs = sorted({cl["taunt_b0_sec"] for cl in clips})
    b0_sec_to_idx = {sec: idx for idx, sec in enumerate(b0_secs)}
    a.label("am_b0_ptrs_lo")
    for i in range(len(b0_secs)): a.emit_lo_byte(f"am_b0_desc_{i}")
    a.label("am_b0_ptrs_hi")
    for i in range(len(b0_secs)): a.emit_hi_byte(f"am_b0_desc_{i}")
    for i, sec in enumerate(b0_secs):
        a.label(f"am_b0_desc_{i}")
        a.emit(*make_cd_desc(4, sec))  # Bank 0 ($6000) only

    # Per-battle HUD pack offsets inside ATK_HUD_ABS_SEC+2 (stride 1280 B = $0500)
    a.label("am_hud_sec_off")
    for i in range(len(b0_secs)):
        sec_off = 4 if i == 8 else (i * 1280) // 2048
        a.emit(sec_off)
    a.label("am_hud_ptr_hi")
    for i in range(len(b0_secs)):
        byte_off = 0x0800 if i == 8 else (i * 1280) % 2048
        a.emit(0xA0 + (byte_off >> 8))

    a.label("am_clip_b0_idx")
    for cl in clips: a.emit(b0_sec_to_idx[cl["taunt_b0_sec"]])
    a.label("am_clip_3d55")
    for cl in clips: a.emit(cl["attack_id_3d55"] & 0xFF)
    a.label("am_clip_sides")
    for cl in clips: a.emit(0x00 if cl["side"] == "player" else 0xFF)
    a.label("am_clip_3d64")
    for cl in clips: a.emit(0x10 if cl["attack_id_3d55"] >= 0x30 else 0x00)
    a.label("am_clip_unused")
    for cl in clips: a.emit(0x01 if cl.get("unused_in_game") else 0x00)

    a.label("am_lbl_ptrs_lo")
    for i in range(num_clips): a.emit_lo_byte(f"am_lbl_{i}")
    a.label("am_lbl_ptrs_hi")
    for i in range(num_clips): a.emit_hi_byte(f"am_lbl_{i}")
    for i, cl in enumerate(clips):
        raw_lbl = cl["menu_label"]
        if cl.get("unused_in_game"):
            raw_lbl = f"{raw_lbl[:TITLE_WIDTH - 6].rstrip()} [CUT]"
        lbl_str = raw_lbl.ljust(TITLE_WIDTH)[:TITLE_WIDTH]
        emit_s(f"am_lbl_{i}", lbl_str, TITLE_WIDTH)

    blob = a.link()
    max_size = ATK_MENU_NUM_SECS * 2048
    assert len(blob) <= max_size, f"Attacks Menu Scene too big: {len(blob)} > {max_size}"
    padded = blob + b"\x00" * (max_size - len(blob))
    return padded, {
        "used_bytes": len(blob),
        "max_bytes": max_size,
        "labels": a.labels,
        "num_clips": num_clips,
        "b0_secs": b0_secs,
    }


def build_hud_vsync_tick_blob() -> bytes:
    """
    Standalone 20Hz HUD VSync helper assembled at Work RAM $2680 (copied by am_launch_scene):
      1. Emits 7 HUD sprites (WAIT, MELEE L/R, 4 edge/border masks) into SATB s00..s06
         at (($5E << 8) + $00), replacing the 7 invisible blocker slots.
      2. Rotates BG Palette 7 (VCE $071..$07E) on every $6061 tick (every 3 frames = 20 Hz).
    """
    a = Asm6280Ex(0x2680)
    # 1. Emit 7 HUD sprites to SATB s12..s18 ($30..$4B, after subtitle s00..s11)
    a.st0(0x00)
    a.st1(0x30)
    a.lda_zp(0x5E); a.sta_abs(0x0003)
    a.st0(0x02)
    a.cly()
    a.label("hvt_spr_lp")
    a.lda_abs_y("hvt_satb_tbl"); a.sta_abs(0x0002); a.iny()
    a.lda_abs_y("hvt_satb_tbl"); a.sta_abs(0x0003); a.iny()
    a.cpy_imm(56)
    a.bne("hvt_spr_lp")
    a.lda_zp(0xF7); a.sta_abs(0x0000)

    # 2. Rotate BG Palette 7 (VCE $071..$07E) every $6061 tick (20 Hz = every 3 frames)
    a.lda_abs("hvt_cyc_idx")
    a.clc(); a.adc_imm(2)
    a.cmp_imm(14)
    a.bcc("hvt_idx_ok")
    a.cla()
    a.label("hvt_idx_ok")
    a.sta_abs("hvt_cyc_idx")
    a.tax()

    a.lda_imm(0x71); a.sta_abs(0x0402)
    a.stz_abs(0x0403)
    a.ldy_imm(7)
    a.label("hvt_org_lp")
    a.lda_abs_x("hvt_ring_org"); a.sta_abs(0x0404); a.inx()
    a.lda_abs_x("hvt_ring_org"); a.sta_abs(0x0405); a.inx()
    a.cpx_imm(14); a.bcc("hvt_org_nw"); a.ldx_imm(0)
    a.label("hvt_org_nw")
    a.dey(); a.bne("hvt_org_lp")

    # X wrapped modulo 14 after 7*2=14 steps, so X == hvt_cyc_idx already
    a.ldy_imm(7)
    a.label("hvt_blu_lp")
    a.lda_abs_x("hvt_ring_blu"); a.sta_abs(0x0404); a.inx()
    a.lda_abs_x("hvt_ring_blu"); a.sta_abs(0x0405); a.inx()
    a.cpx_imm(14); a.bcc("hvt_blu_nw"); a.ldx_imm(0)
    a.label("hvt_blu_nw")
    a.dey(); a.bne("hvt_blu_lp")

    a.label("hvt_done")
    a.rts()

    a.label("hvt_satb_tbl")
    satb_entries = [
        (0x00FE, 0x0098, 0x03C0, 0x008E),  # sp0: WAIT (y=190, x=120, $7800, pal=14)
        (0x0118, 0x002A, 0x03CC, 0x018D),  # sp1: MELEE left (y=216, x=10, $7980, 32x16, pal=13)
        (0x0118, 0x0040, 0x03DE, 0x008D),  # sp2: left border mask (y=216, x=32, $7BC0, pal=13)
        (0x0118, 0x0020, 0x03DC, 0x008D),  # sp3: left edge mask (y=216, x=0, $7B80, pal=13)
        (0x0118, 0x00F6, 0x03CC, 0x018D),  # sp4: MELEE right (y=216, x=214, $7980, 32x16, pal=13)
        (0x0118, 0x00F0, 0x03DE, 0x088D),  # sp5: right border mask (y=216, x=208, $7BC0, H-flip, pal=13)
        (0x0118, 0x0110, 0x03DC, 0x088D),  # sp6: right edge mask (y=216, x=240, $7B80, H-flip, pal=13)
    ]
    for w0, w1, w2, w3 in satb_entries:
        a.emit(*struct.pack("<4H", w0, w1, w2, w3))

    ring_org = [0x038, 0x0B8, 0x138, 0x1B8, 0x1FA, 0x1FD, 0x1FF]
    ring_blu = [0x087, 0x0C7, 0x10F, 0x157, 0x19F, 0x1EF, 0x1FF]
    a.label("hvt_ring_org")
    for c in ring_org: a.emit(c & 0xFF, c >> 8)
    a.label("hvt_ring_blu")
    for c in ring_blu: a.emit(c & 0xFF, c >> 8)

    a.label("hvt_cyc_idx")
    a.emit(0x00)
    return a.link()


def build_battle_attack_hud_pack(orig_track2_path: str, target_track2_path: str, b0_secs: list[int]) -> bytes:
    """
    Builds the 8-sector (16,384 B) authentic Battle Attack HUD Pack for #66:
      - Sectors 0..1 (4,096 B): Shared HUD BAT (512 B @ +$0000, stamped with full cyan HP
        & full red/double Ki), shared HUD BG tiles $7000..$74FF (2,560 B @ +$0200),
        translated EN/FR HUD sprites ($7800/$7980/$7B80, 640 B @ +$0C00..+$0E7F),
        and SPR Palettes 8..9 (64 B @ +$0E80..+$0EBF).
      - Sectors 2..7 (12,288 B): 9 per-battle packs (each 1,280 B = $0500 stride):
        +$000..+$1FF (512 B): Left Fighter Portrait ($7600..$76FF)
        +$200..+$3FF (512 B): Right Fighter Portrait ($7700..$77FF)
        +$400..+$49F (160 B): BG Palettes 6..10 (VCE $060..$0AF)
    """
    with open(orig_track2_path, "rb") as f:
        # Shared 64x4 HUD BAT from tien2 Battle Event (sec 9675 + 8 @ $A000)
        tien2_b2 = cd_mode1.read_user_sectors(f, 9675 + 8, 4)
        w, h, bat, _ = bec_rle.decompress_bat(tien2_b2, 0)
        assert w == 64 and h == 4 and len(bat) == 256, f"Unexpected HUD BAT {w}x{h}"
        bat = list(bat)
        for col in range(6, 14):
            bat[32 + col] = 0xA732  # Left Ki: full double red
            bat[64 + col] = 0xA72B  # Left HP: full cyan
        for col in range(18, 26):
            bat[32 + col] = 0xA736  # Right Ki: full double red
            bat[64 + col] = 0xA72B  # Right HP: full cyan
        shared_bat = struct.pack("<256H", *bat)

        shared_bg7000 = None
        per_battle = bytearray()
        for b0_sec in b0_secs:
            ev_sec, cmd_addr = ATK_HUD_EVENTS[b0_sec]
            ev_b0 = cd_mode1.read_user_sectors(f, ev_sec, 4)
            ev_b2 = cd_mode1.read_user_sectors(f, ev_sec + 8, 4)
            off = cmd_addr - 0x6000

            pal_addr = ev_b0[off + 3] | (ev_b0[off + 4] << 8)
            pal_bg = ev_b0[pal_addr - 0x6000 : pal_addr - 0x6000 + 160]
            assert len(pal_bg) == 160

            p = off + 20  # skip cmd00(7B) + cmd00(7B) + cmd03(6B)
            assert ev_b0[p] == 0x01 and ev_b0[p + 2] == 0x70
            bg_addr = ev_b0[p + 3] | (ev_b0[p + 4] << 8)
            bg_cnt = ev_b0[p + 6]
            p += 16  # skip BG7000(8B) + BG7800(8B)
            assert ev_b0[p] == 0x01 and ev_b0[p + 2] == 0x76
            p1_addr = ev_b0[p + 3] | (ev_b0[p + 4] << 8)
            p += 8
            assert ev_b0[p] == 0x01 and ev_b0[p + 2] == 0x77
            p2_addr = ev_b0[p + 3] | (ev_b0[p + 4] << 8)

            bg7000, _ = bec_rle.decompress_bg_tiles(ev_b2, bg_addr - 0xA000, bg_cnt, 4)
            assert len(bg7000) == 2560
            if shared_bg7000 is None:
                shared_bg7000 = bg7000
            else:
                assert bg7000 == shared_bg7000, f"BG7000 mismatch in event {ev_sec}"

            p1, _ = bec_rle.decompress_bg_tiles(ev_b2, p1_addr - 0xA000, 16, 4)
            p2, _ = bec_rle.decompress_bg_tiles(ev_b2, p2_addr - 0xA000, 16, 4)
            assert len(p1) == 512 and len(p2) == 512

            entry = p1 + p2 + pal_bg + b"\x00" * 96
            assert len(entry) == 1280
            per_battle.extend(entry)

    # Read translated Active Battle HUD sprites ($7800..$7BFF) from the target language Track 02
    if not os.path.exists(target_track2_path):
        raise FileNotFoundError(
            f"Translated target Track 02 missing for #66 HUD pack: {target_track2_path}"
        )
    with open(target_track2_path, "rb") as ft:
        tien2_t_b2 = cd_mode1.read_user_sectors(ft, 9675 + 8, 4)
        hud_spr, _ = bec_rle.decompress_sprites(tien2_t_b2, 0x0626, 16, 4)
        assert len(hud_spr) == 2048

    vce_sp8 = [0x000, 0x000, 0x106, 0x083, 0x078, 0x187, 0x101, 0x092, 0x010, 0x038, 0x081, 0x020, 0x049, 0x0C5, 0x1C2, 0x1FF]
    vce_sp5 = [0x000, 0x000, 0x106, 0x043, 0x078, 0x1C3, 0x1DF, 0x018, 0x038, 0x041, 0x0C3, 0x0C7, 0x1C7, 0x042, 0x0C5, 0x07F]

    shared_buf = bytearray(2 * 2048)
    shared_buf[0x0000:0x0200] = shared_bat
    shared_buf[0x0200:0x0C00] = shared_bg7000
    shared_buf[0x0C00:0x0C80] = hud_spr[0x000:0x080]   # Sprite 0: WAIT ($7800)
    shared_buf[0x0C80:0x0D80] = hud_spr[0x300:0x400]   # Sprites 6..7: MELEE ($7980)
    shared_buf[0x0D80:0x0E80] = hud_spr[0x700:0x800]   # Sprites 14..15: edge masks ($7B80)
    shared_buf[0x0E80:0x0EA0] = struct.pack("<16H", *vce_sp8)
    shared_buf[0x0EA0:0x0EC0] = struct.pack("<16H", *vce_sp5)

    per_buf = bytearray(6 * 2048)
    per_buf[: len(per_battle)] = per_battle

    pack = bytes(shared_buf + per_buf)
    assert len(pack) == ATK_HUD_NUM_SECS * 2048
    return pack


# ---------------------------------------------------------------------------
# 5. Cycle-Accurate HuC6280 VM Unit Tests + Emulated Screenshot Renderer
# ---------------------------------------------------------------------------
class Mini6280VM:
    def __init__(self):
        self.mem = bytearray(0x10000)
        self.vram = [0] * 0x8000
        self.vce = [0] * 0x200
        self.vce_idx = 0
        self.vdc_reg = 0
        self.vdc_mawr = 0
        self.vdc_lo = 0
        self.vdc_writes = []  # (reg, word)
        self.A = self.X = self.Y = 0
        self.C = self.Z = self.N = 0
        self.stub_calls = []

    def set_nz(self, v):
        v &= 0xFF
        self.Z = 1 if v == 0 else 0
        self.N = 1 if (v & 0x80) else 0
        return v

    def vdc_write_hi(self, hi):
        word = (hi << 8) | self.vdc_lo
        self.vdc_writes.append((self.vdc_reg, word))
        if self.vdc_reg == 0x00:
            self.vdc_mawr = word & 0x7FFF
        elif self.vdc_reg == 0x02:
            self.vram[self.vdc_mawr] = word
            self.vdc_mawr = (self.vdc_mawr + 1) & 0x7FFF

    def run(self, start_pc: int, stop_addrs: set[int], stubs: dict = None, max_steps: int = 200000):
        stubs = stubs or {}
        pc = start_pc
        stack = []
        steps = 0
        while steps < max_steps:
            if pc in stop_addrs:
                return pc, steps
            steps += 1
            op = self.mem[pc]; pc += 1

            if op == 0xA9: self.A = self.set_nz(self.mem[pc]); pc += 1
            elif op == 0xA2: self.X = self.set_nz(self.mem[pc]); pc += 1
            elif op == 0xA0: self.Y = self.set_nz(self.mem[pc]); pc += 1
            elif op == 0xA5: self.A = self.set_nz(self.mem[0x2000 + self.mem[pc]]); pc += 1
            elif op == 0xA6: self.X = self.set_nz(self.mem[0x2000 + self.mem[pc]]); pc += 1
            elif op == 0xA4: self.Y = self.set_nz(self.mem[0x2000 + self.mem[pc]]); pc += 1
            elif op == 0x85: self.mem[0x2000 + self.mem[pc]] = self.A; pc += 1
            elif op == 0x86: self.mem[0x2000 + self.mem[pc]] = self.X; pc += 1
            elif op == 0x84: self.mem[0x2000 + self.mem[pc]] = self.Y; pc += 1
            elif op == 0x64: self.mem[0x2000 + self.mem[pc]] = 0; pc += 1
            elif op == 0xE6:
                zp = 0x2000 + self.mem[pc]; pc += 1
                self.mem[zp] = self.set_nz(self.mem[zp] + 1)
            elif op == 0xC6:
                zp = 0x2000 + self.mem[pc]; pc += 1
                self.mem[zp] = self.set_nz(self.mem[zp] - 1)
            elif op == 0x06:
                zp = 0x2000 + self.mem[pc]; pc += 1
                v = self.mem[zp]; self.C = (v >> 7) & 1
                self.mem[zp] = self.set_nz(v << 1)
            elif op == 0x26:
                zp = 0x2000 + self.mem[pc]; pc += 1
                v = self.mem[zp]; nc = (v >> 7) & 1
                self.mem[zp] = self.set_nz((v << 1) | self.C); self.C = nc
            elif op == 0xB1:
                zp = 0x2000 + self.mem[pc]; pc += 1
                addr = (self.mem[zp] | (self.mem[zp + 1] << 8)) + self.Y
                self.A = self.set_nz(self.mem[addr & 0xFFFF])
            elif op == 0xAD:
                addr = self.mem[pc] | (self.mem[pc + 1] << 8); pc += 2
                self.A = self.set_nz(self.mem[addr])
            elif op == 0xAE:
                addr = self.mem[pc] | (self.mem[pc + 1] << 8); pc += 2
                self.X = self.set_nz(self.mem[addr])
            elif op == 0xBD:
                addr = (self.mem[pc] | (self.mem[pc + 1] << 8)) + self.X; pc += 2
                self.A = self.set_nz(self.mem[addr & 0xFFFF])
            elif op == 0xB9:
                addr = (self.mem[pc] | (self.mem[pc + 1] << 8)) + self.Y; pc += 2
                self.A = self.set_nz(self.mem[addr & 0xFFFF])
            elif op == 0x8D:
                addr = self.mem[pc] | (self.mem[pc + 1] << 8); pc += 2
                if addr == 0x0002: self.vdc_lo = self.A
                elif addr == 0x0003: self.vdc_write_hi(self.A)
                elif addr == 0x0402: self.vce_idx = (self.vce_idx & 0x100) | self.A
                elif addr == 0x0403: self.vce_idx = (self.vce_idx & 0x0FF) | ((self.A & 1) << 8)
                elif addr == 0x0404: self.vce[self.vce_idx] = (self.vce[self.vce_idx] & 0x100) | self.A
                elif addr == 0x0405:
                    self.vce[self.vce_idx] = (self.vce[self.vce_idx] & 0x0FF) | ((self.A & 1) << 8)
                    self.vce_idx = (self.vce_idx + 1) & 0x1FF
                else:
                    self.mem[addr] = self.A
            elif op == 0x9C:
                addr = self.mem[pc] | (self.mem[pc + 1] << 8); pc += 2
                if addr == 0x0002: self.vdc_lo = 0
                elif addr == 0x0003: self.vdc_write_hi(0)
                elif addr == 0x0402: self.vce_idx = (self.vce_idx & 0x100)
                elif addr == 0x0403: self.vce_idx = (self.vce_idx & 0x0FF)
                else: self.mem[addr] = 0
            elif op == 0x9D:
                addr = (self.mem[pc] | (self.mem[pc + 1] << 8)) + self.X; pc += 2
                self.mem[addr & 0xFFFF] = self.A
            elif op == 0x9E:
                addr = (self.mem[pc] | (self.mem[pc + 1] << 8)) + self.X; pc += 2
                self.mem[addr & 0xFFFF] = 0
            elif op == 0xEE:
                addr = self.mem[pc] | (self.mem[pc + 1] << 8); pc += 2
                self.mem[addr] = self.set_nz(self.mem[addr] + 1)
            elif op == 0xCE:
                addr = self.mem[pc] | (self.mem[pc + 1] << 8); pc += 2
                self.mem[addr] = self.set_nz(self.mem[addr] - 1)
            elif op == 0x03: self.vdc_reg = self.mem[pc]; pc += 1
            elif op == 0x13: self.vdc_lo = self.mem[pc]; pc += 1
            elif op == 0x23: self.vdc_write_hi(self.mem[pc]); pc += 1
            elif op == 0xC9:
                v = self.mem[pc]; pc += 1
                self.C = 1 if self.A >= v else 0; self.set_nz(self.A - v)
            elif op == 0xC5:
                v = self.mem[0x2000 + self.mem[pc]]; pc += 1
                self.C = 1 if self.A >= v else 0; self.set_nz(self.A - v)
            elif op == 0xCD:
                addr = self.mem[pc] | (self.mem[pc + 1] << 8); pc += 2
                v = self.mem[addr]
                self.C = 1 if self.A >= v else 0; self.set_nz(self.A - v)
            elif op == 0xC0:
                v = self.mem[pc]; pc += 1
                self.C = 1 if self.Y >= v else 0; self.set_nz(self.Y - v)
            elif op == 0x29: self.A = self.set_nz(self.A & self.mem[pc]); pc += 1
            elif op == 0x89:
                v = self.mem[pc]; pc += 1
                self.Z = 1 if (self.A & v) == 0 else 0
            elif op == 0x69:
                v = self.mem[pc]; pc += 1
                r = self.A + v + self.C; self.C = 1 if r > 0xFF else 0; self.A = self.set_nz(r)
            elif op == 0x65:
                v = self.mem[0x2000 + self.mem[pc]]; pc += 1
                r = self.A + v + self.C; self.C = 1 if r > 0xFF else 0; self.A = self.set_nz(r)
            elif op == 0xE9:
                v = self.mem[pc]; pc += 1
                r = self.A - v - (1 - self.C); self.C = 1 if r >= 0 else 0; self.A = self.set_nz(r)
            elif op == 0xED:
                addr = self.mem[pc] | (self.mem[pc + 1] << 8); pc += 2
                v = self.mem[addr]
                r = self.A - v - (1 - self.C); self.C = 1 if r >= 0 else 0; self.A = self.set_nz(r)
            elif op == 0x99:
                addr = self.mem[pc] | (self.mem[pc + 1] << 8); pc += 2
                self.mem[(addr + self.Y) & 0xFFFF] = self.A
            elif op == 0x48:
                stack.append(self.A)
            elif op == 0x68:
                self.A = self.set_nz(stack.pop())
            elif op == 0x43:
                pc += 1  # TMA #mask (no-op in flat VM)
            elif op == 0x53:
                pc += 1  # TAM #mask (no-op in flat VM)
            elif op == 0x73:
                src = self.mem[pc] | (self.mem[pc + 1] << 8)
                dst = self.mem[pc + 2] | (self.mem[pc + 3] << 8)
                ln  = self.mem[pc + 4] | (self.mem[pc + 5] << 8); pc += 6
                for k in range(ln):
                    self.mem[(dst + k) & 0xFFFF] = self.mem[(src + k) & 0xFFFF]
            elif op in (0x78, 0x58): pass  # SEI / CLI
            elif op == 0x18: self.C = 0
            elif op == 0x38: self.C = 1
            elif op == 0x62: self.A = self.set_nz(0)
            elif op == 0x82: self.X = self.set_nz(0)
            elif op == 0xC2: self.Y = self.set_nz(0)
            elif op == 0xAA: self.X = self.set_nz(self.A)
            elif op == 0xA8: self.Y = self.set_nz(self.A)
            elif op == 0x8A: self.A = self.set_nz(self.X)
            elif op == 0x98: self.A = self.set_nz(self.Y)
            elif op == 0x1A: self.A = self.set_nz(self.A + 1)
            elif op == 0x3A: self.A = self.set_nz(self.A - 1)
            elif op == 0xE8: self.X = self.set_nz(self.X + 1)
            elif op == 0xCA: self.X = self.set_nz(self.X - 1)
            elif op == 0xC8: self.Y = self.set_nz(self.Y + 1)
            elif op == 0x88: self.Y = self.set_nz(self.Y - 1)
            elif op == 0x0A: self.C = (self.A >> 7) & 1; self.A = self.set_nz(self.A << 1)
            elif op == 0xEA: pass
            elif op == 0xE0:
                v = self.mem[pc]; pc += 1
                self.C = 1 if self.X >= v else 0; self.set_nz(self.X - v)
            elif op in (0xF0, 0xD0, 0x90, 0xB0, 0x80):
                d = self.mem[pc]; pc += 1
                off = d if d < 128 else d - 256
                take = (
                    (op == 0xF0 and self.Z == 1) or
                    (op == 0xD0 and self.Z == 0) or
                    (op == 0x90 and self.C == 0) or
                    (op == 0xB0 and self.C == 1) or
                    (op == 0x80)
                )
                if take: pc = (pc + off) & 0xFFFF
            elif op == 0x20:
                tgt = self.mem[pc] | (self.mem[pc + 1] << 8); pc += 2
                if tgt in stubs:
                    self.stub_calls.append(tgt)
                    stubs[tgt](self)
                else:
                    stack.append(pc); pc = tgt
            elif op == 0x4C:
                pc = self.mem[pc] | (self.mem[pc + 1] << 8)
            elif op == 0x60:
                if not stack:
                    return pc, steps
                pc = stack.pop()
            else:
                raise RuntimeError(f"Unhandled opcode ${op:02X} at ${pc-1:04X}")
        raise RuntimeError(f"VM exceeded {max_steps} steps at ${pc:04X}")


def render_bat_preview_png(vm: Mini6280VM, out_path: str):
    """Renders emulated 256x224 (32x28 tiles) VDC BAT + VCE palette to PNG for visual QA."""
    w, h = 256, 224
    pal_rgb = []
    for i in range(256):
        vce_col = vm.vce[i]
        g = ((vce_col >> 6) & 7) * 36
        r = ((vce_col >> 3) & 7) * 36
        b = (vce_col & 7) * 36
        pal_rgb.append((r, g, b))
    rows = [bytearray(w) for _ in range(h)]
    for row in range(28):
        for col in range(32):
            bat = vm.vram[row * 32 + col]
            pal_idx = (bat >> 12) & 0x0F
            tile_id = bat & 0x0FFF
            tile_base = tile_id * 16
            for ty in range(8):
                w01 = vm.vram[tile_base + ty]
                w23 = vm.vram[tile_base + 8 + ty]
                p0 = w01 & 0xFF
                p1 = (w01 >> 8) & 0xFF
                p2 = w23 & 0xFF
                p3 = (w23 >> 8) & 0xFF
                py = row * 8 + ty
                for tx in range(8):
                    bit = 7 - tx
                    cidx = (((p0 >> bit) & 1) |
                            (((p1 >> bit) & 1) << 1) |
                            (((p2 >> bit) & 1) << 2) |
                            (((p3 >> bit) & 1) << 3))
                    rows[py][col * 8 + tx] = 0 if cidx == 0 else (pal_idx * 16 + cidx)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    png_util.write_png_indexed(out_path, w, h, rows, pal_rgb)


def run_all_unit_tests(orig_sec230: bytes, res_blob: bytes, res_info: dict, title_blob: bytes, th_scene: bytes, th_info: dict, tm_scene: bytes, tm_info: dict, am_scene: bytes, am_info: dict, egg_blob: bytes, egg_labels: dict, catalog: list[dict], preview_dir: str = "extracted/gfx/preview"):
    num_seqs = len(catalog)
    total_rows = th_info["num_entries"]
    # --- Test 1: Exhaustive equivalence of compressed $58AD Battle HUD RCR vs original $58AD ---
    for st43 in range(8):
        for st52 in (0, 1):
            vm_orig = Mini6280VM()
            vm_new  = Mini6280VM()
            vm_orig.mem[0x58AD:0x59D2] = orig_sec230[0x0AD:0x1D2]
            vm_new.mem[0x58AD:0x59D2]  = res_blob
            for vm in (vm_orig, vm_new):
                vm.mem[0x2043] = st43
                vm.mem[0x2044] = 0x34; vm.mem[0x2045] = 0x12
                vm.mem[0x2052] = st52
                vm.mem[0x2EFB] = 0x11; vm.mem[0x2EFC] = 0x01
                vm.mem[0x2EFE] = 0x22; vm.mem[0x2EFF] = 0x02
                vm.mem[0x2F01] = 0x33; vm.mem[0x2F02] = 0x03
                vm.mem[0x2F03] = 0x44; vm.mem[0x2F04] = 0x00
            pc1, _ = vm_orig.run(0x58AD, {0x410A})
            pc2, _ = vm_new.run(0x58AD, {0x410A})
            assert pc1 == pc2 == 0x410A
            assert vm_orig.vdc_writes == vm_new.vdc_writes, f"RCR mismatch for $43={st43}, $52={st52}"
            assert vm_orig.mem[0x2043] == vm_new.mem[0x2043]
            assert vm_orig.mem[0x2F01:0x2F05] == vm_new.mem[0x2F01:0x2F05]
    assert res_blob[
        SMART_SATB_HOOK_ADDR - 0x58AD : SMART_SATB_HOOK_ADDR - 0x58AD + len(SMART_SATB_HOOK_BYTES)
    ] == SMART_SATB_HOOK_BYTES, "SMART_SATB_HOOK_BYTES mismatch in Sector 230!"
    assert res_blob[
        VSYNC_FB_HOOK_ADDR - 0x58AD : VSYNC_FB_HOOK_ADDR - 0x58AD + len(VSYNC_FB_HOOK_BYTES)
    ] == VSYNC_FB_HOOK_BYTES, "VSYNC_FB_HOOK_BYTES mismatch in Sector 230!"
    print("  [PASS] Test 1: Compressed Battle HUD RCR ($58AD) 100% identical to original across all 16 states!")

    # --- Test 2: Resident Theater cmd-5 interceptor ($5988) ---
    def test_cmd5(mode, chain, joytrg):
        vm = Mini6280VM()
        vm.mem[0x58AD:0x59D2] = res_blob
        vm.mem[TH_MODE]  = mode
        vm.mem[TH_CHAIN] = chain
        vm.mem[0x222D]   = joytrg
        vm.mem[0x207E]   = 0xAA; vm.mem[0x207F] = 0x60; vm.mem[0x2080] = 0x00
        pc, _ = vm.run(TH_CMD5_ADDR, {0x4150})
        assert pc == 0x4150
        return vm.mem[TH_MODE], vm.mem[TH_CHAIN], vm.mem[0x207E] | (vm.mem[0x207F] << 8), vm.mem[0x2080]

    # 2a. Normal game -> completely untouched
    assert test_cmd5(0, 0, 0x08) == (0, 0, 0x60AA, 0x00)
    # 2b. Single-play natural end (chain 0) -> redirects to Theater Menu descriptor in bank $1F
    assert test_cmd5(1, 0, 0x00) == (1, 0, res_info["th_desc"], 0x1F)
    # 2c. Multi-part natural end (chain 2) -> decrements to 1, lets next sub-part load untouched!
    assert test_cmd5(1, 2, 0x00) == (1, 1, 0x60AA, 0x00)
    # 2d. Marathon natural end (chain 0) -> keeps mode 2, redirects to Theater Menu!
    assert test_cmd5(2, 0, 0x00) == (2, 0, res_info["th_desc"], 0x1F)
    # 2e. RUN skip mid-chain during Marathon -> downgrades mode 2->1, clears chain, redirects to Theater Menu!
    assert test_cmd5(2, 3, 0x08) == (1, 0, res_info["th_desc"], 0x1F)
    print("  [PASS] Test 2: Resident Theater cmd-5 interceptor ($5988) passed all 5 scenarios!")

    # --- Test 3: Title Screen SELECT-only trigger ($6074) ---
    for held, trg, expect_pc, expect_mode in [
        (0x00, 0x00, 0x8813, 0),  # Idle -> stays on Title Screen
        (0x08, 0x08, 0x878E, 0),  # RUN alone -> normal game start
        (0x0B, 0x08, 0x878E, 0),  # I+II+RUN -> normal game start (removed per user request!)
        (0x04, 0x04, 0x40F1, 1),  # SELECT alone -> Theater Mode!
    ]:
        vm = Mini6280VM()
        vm.mem[0x6074:0x6074 + len(title_blob)] = title_blob
        vm.mem[0x2228] = held
        vm.mem[0x222D] = trg
        pc, _ = vm.run(0x6074, {0x8813, 0x878E, 0x40F1}, stubs={0x4896: lambda m: None, 0x4300: lambda m: None, 0x4887: lambda m: None})
        assert pc == expect_pc and vm.mem[TH_MODE] == expect_mode, f"Title hook failed for held={held:02X} trg={trg:02X}: pc=${pc:04X}"
        if expect_mode == 1:
            assert vm.mem[0x264B] == 1
            desc_ptr = vm.mem[0x207E] | (vm.mem[0x207F] << 8)
            assert vm.mem[desc_ptr:desc_ptr + 8] == make_cd_desc(THEATER_NUM_SECS, THEATER_ABS_SEC)
    print("  [PASS] Test 3: Title Screen SELECT-only hook ($6074) passed all 4 scenarios!")

    # --- Test 4: Full Theater Mode Scene execution (UI, Navigation, Single, Play Saga, Exit + Save Preservation) ---
    vm = Mini6280VM()
    vm.mem[0x6000:0x8000] = th_scene
    vm.mem[TH_MODE] = 1
    vm.mem[TH_IDX]  = 0
    vm.mem[TH_SCROLL] = 0
    stubs = {
        0x42DB: lambda m: None,
        0x4368: lambda m: None,
        0x42BB: lambda m: None,
        0x4300: lambda m: None,
        0x5327: lambda m: None,
    }
    pc, _ = vm.run(0x6000, {0x4118}, stubs=stubs)
    assert pc == 0x4118
    vsync_addr = vm.mem[0x2053] | (vm.mem[0x2054] << 8)
    assert vsync_addr == th_info["labels"]["th_vsync"]

    # Press DOWN once -> moves cursor to index 1 (Cha-La Head-Cha-La!) and render preview PNG!
    vm.mem[0x222D] = 0x40
    pc, _ = vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert pc == 0x40F1 and vm.mem[TH_IDX] == 1
    preview_png = os.path.join(preview_dir, "theater_mode_preview.png")
    render_bat_preview_png(vm, preview_png)

    # Press UP twice -> index 0 -> wraps to total_rows-1 (64: BATTLE TAUNTS) & scrolls to 49!
    for _ in range(2):
        vm.mem[0x222D] = 0x10
        vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert vm.mem[TH_IDX] == total_rows - 1 and vm.mem[TH_SCROLL] == total_rows - VISIBLE_ROWS

    # Press LEFT -> jumps back 16
    vm.mem[0x222D] = 0x80
    vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert vm.mem[TH_IDX] == total_rows - 1 - VISIBLE_ROWS

    # Press RIGHT -> jumps forward 16 back to last entry (64: BATTLE TAUNTS)
    vm.mem[0x222D] = 0x20
    vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert vm.mem[TH_IDX] == total_rows - 1

    # Press I ($01) on #66 (idx 65) -> opens Battle Attacks Menu (17057) with TH_MODE=4!
    vm.mem[0x222D] = 0x01
    vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert vm.mem[TH_MODE] == 4 and vm.mem[0x264B] == 1
    dp = vm.mem[0x207E] | (vm.mem[0x207F] << 8)
    assert vm.mem[dp:dp + 8] == make_cd_desc(ATK_MENU_NUM_SECS, ATK_MENU_ABS_SEC)
    vm.mem[0x264B] = 0
    vm.mem[TH_MODE] = 1

    # Press UP -> idx 64 (#65 BATTLE TAUNTS) -> Press I ($01) -> opens Battle Taunts Menu (44384) with TH_MODE=3!
    vm.mem[0x222D] = 0x10
    vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    vm.mem[0x222D] = 0x01
    vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert vm.mem[TH_MODE] == 3 and vm.mem[0x264B] == 1
    dp = vm.mem[0x207E] | (vm.mem[0x207F] << 8)
    assert vm.mem[dp:dp + 8] == make_cd_desc(TAUNT_MENU_NUM_SECS, TAUNT_MENU_ABS_SEC)
    vm.mem[0x264B] = 0
    vm.mem[TH_MODE] = 1

    # Press DOWN twice -> wraps from 64 -> 65 -> 0 (Opening: Intro, 3 parts -> TH_CHAIN=2!)
    for _ in range(2):
        vm.mem[0x222D] = 0x40
        vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert vm.mem[TH_IDX] == 0 and vm.mem[TH_SCROLL] == 0

    # Press I ($01) -> Single-play launch of Opening: Intro (sec 19883, n=83, chain=2)
    vm.mem[0x222D] = 0x01
    vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert vm.mem[TH_MODE] == 1 and vm.mem[TH_CHAIN] == 2 and vm.mem[0x264B] == 1
    dp = vm.mem[0x207E] | (vm.mem[0x207F] << 8)
    assert vm.mem[dp:dp + 8] == make_cd_desc(83, 19883)

    # Press SELECT ($04) on index 4 (middle of RED RIBBON saga, indices 3..6) -> Play Saga starts at index 3!
    vm.mem[TH_IDX] = 4
    vm.mem[TH_MODE] = 1
    vm.mem[0x264B] = 0
    vm.mem[0x222D] = 0x04
    vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert vm.mem[TH_MODE] == 2 and vm.mem[TH_IDX] == 3 and vm.mem[TH_CHAIN] == 1 and vm.mem[0x264B] == 1
    dp = vm.mem[0x207E] | (vm.mem[0x207F] << 8)
    assert vm.mem[dp:dp + 8] == make_cd_desc(72, 12811)

    # Simulate finishing each RED RIBBON sequence (3 -> 4 -> 5 -> 6) -> stays in Play Saga (TH_MODE=2)!
    for exp_idx, (exp_n, exp_sec, exp_chain) in [
        (4, (24, 8523, 0)),
        (5, (24, 8651, 0)),
        (6, (99, 13067, 2)),
    ]:
        vm.mem[0x264B] = 0
        pc, _ = vm.run(0x6000, {0x4118}, stubs=stubs)
        assert pc == 0x4118 and vm.mem[TH_MODE] == 2 and vm.mem[TH_IDX] == exp_idx
        assert vm.mem[TH_CHAIN] == exp_chain and vm.mem[0x264B] == 1
        dp = vm.mem[0x207E] | (vm.mem[0x207F] << 8)
        assert vm.mem[dp:dp + 8] == make_cd_desc(exp_n, exp_sec)

    # Simulate finishing last sequence of RED RIBBON (index 6) -> stops at saga boundary, restores TH_IDX=3 & menu (TH_MODE=1)!
    vm.mem[0x264B] = 0
    pc, _ = vm.run(0x6000, {0x4118}, stubs=stubs)
    assert pc == 0x4118 and vm.mem[TH_MODE] == 1 and vm.mem[TH_IDX] == 3 and vm.mem[0x264B] == 0

    # Test single-entry saga (index 2: PROLOGUE) -> SELECT plays index 2, then returns to menu at index 2!
    vm.mem[TH_IDX] = 2
    vm.mem[TH_MODE] = 1
    vm.mem[0x264B] = 0
    vm.mem[0x222D] = 0x04
    vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert vm.mem[TH_MODE] == 2 and vm.mem[TH_IDX] == 2 and vm.mem[0x264B] == 1
    dp = vm.mem[0x207E] | (vm.mem[0x207F] << 8)
    assert vm.mem[dp:dp + 8] == make_cd_desc(124, 12683)
    vm.mem[0x264B] = 0
    pc, _ = vm.run(0x6000, {0x4118}, stubs=stubs)
    assert pc == 0x4118 and vm.mem[TH_MODE] == 1 and vm.mem[TH_IDX] == 2 and vm.mem[0x264B] == 0

    # Test last saga (BONUS, indices 60..63): SELECT on index 63 starts at index 60, and finishing index 63 restores TH_IDX=60!
    vm.mem[TH_IDX] = num_seqs - 1
    vm.mem[TH_MODE] = 1
    vm.mem[0x264B] = 0
    vm.mem[0x222D] = 0x04
    vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert vm.mem[TH_MODE] == 2 and vm.mem[TH_IDX] == 60 and vm.mem[0x264B] == 1
    vm.mem[TH_IDX] = num_seqs - 1
    vm.mem[TH_MODE] = 2
    vm.mem[0x264B] = 0
    pc, _ = vm.run(0x6000, {0x4118}, stubs=stubs)
    assert pc == 0x4118 and vm.mem[TH_MODE] == 1 and vm.mem[TH_IDX] == 60 and vm.mem[0x264B] == 0

    # Press II ($02) with existing save ($265E=1) after a victory cutscene wrote $2661=3:
    # MUST preserve $265E=1 (so Title Screen keeps START/CONTINUE!) and reset $2661=$FF!
    vm.mem[0x2661] = 0x03
    vm.mem[0x265E] = 0x01
    vm.mem[0x222D] = 0x02
    pc, _ = vm.run(vsync_addr, {0x40F1}, stubs=stubs)
    assert pc == 0x40F1 and vm.mem[TH_MODE] == 0 and vm.mem[0x2661] == 0xFF and vm.mem[0x265E] == 0x01 and vm.mem[0x264B] == 1
    dp = vm.mem[0x207E] | (vm.mem[0x207F] << 8)
    assert vm.mem[dp:dp + 8] == make_cd_desc(TITLE_NUM_SECS, TITLE_ABS_SEC)
    print(f"  [PASS] Test 4: Standalone Theater Mode Scene ({num_seqs} entries) passed ALL UI, Nav, Play Saga & Save-Preservation tests!")
    print(f"         Rendered emulated 256x224 preview -> {preview_png}")

    # --- Test 5: Wrong System Card 3.0 Easter Egg (all 4 variants + 20-frame warmup + exit) ---
    expected_variants = {60: 0x611A, 61: 0x60DC, 62: 0x609E, 63: 0x6060}
    for idx_val, exp_vsync in expected_variants.items():
        vm_e = Mini6280VM()
        vm_e.mem[0x6000:0x8000] = egg_blob[:0x2000]
        vm_e.mem[TH_IDX] = idx_val
        vm_e.mem[0x265E] = 0x01
        egg_stubs = {
            0x42DB: lambda m: None, 0x4368: lambda m: None, 0x42BB: lambda m: None,
            0x4300: lambda m: None, 0x4F8A: lambda m: None, 0x4721: lambda m: None, 0x42F4: lambda m: None,
            0xE009: lambda m: setattr(m, "A", 0), 0x355C: lambda m: None,
        }
        # Boot $6000 -> calls $4368, sets $0F=20, $53/$54=$6029, loads variant subtitle payload & calls SUB_INIT
        pc, _ = vm_e.run(0x6000, {0x4118}, stubs=egg_stubs)
        assert pc == 0x4118 and 0x4368 in vm_e.stub_calls and vm_e.mem[0x200F] == 20
        assert 0xE009 in vm_e.stub_calls and 0x355C in vm_e.stub_calls
        assert (vm_e.mem[0x2053] | (vm_e.mem[0x2054] << 8)) == 0x6029
        # Run $6029 dispatcher -> selects exact variant without calling $62D1 (Backup RAM)
        pc, _ = vm_e.run(0x6029, {0x40F1}, stubs=egg_stubs)
        assert pc == 0x40F1 and (vm_e.mem[0x2053] | (vm_e.mem[0x2054] << 8)) == exp_vsync
        assert vm_e.mem[0x265E] == 0x01  # Save flag completely untouched!
        # Test warmup: RUN pressed during warmup does NOT exit; after 20 frames RUN exits with $264B=5!
        tail = egg_labels["egg_vsync_tail"]
        vm_e.mem[0x222D] = 0x08
        for _ in range(20):
            pc, _ = vm_e.run(tail, {0x40F1}, stubs=egg_stubs)
            assert pc == 0x40F1 and vm_e.mem[0x264B] == 0
        pc, _ = vm_e.run(tail, {0x40F1}, stubs=egg_stubs)
        assert pc == 0x40F1 and vm_e.mem[0x264B] == 5

        # Test auto-return after ADPCM voice ends (60-frame post-voice grace)
        vm_e.mem[0x264B] = 0
        vm_e.mem[0x200D] = 0
        vm_e.mem[0x2053] = 0x29; vm_e.mem[0x2054] = 0x60
        vm_e.mem[0x3549] = 1
        vm_e.mem[0x222D] = 0x00
        vm_e.mem[0x180D] = 0x20  # ADPCM playing
        for _ in range(3):
            pc, _ = vm_e.run(tail, {0x40F1}, stubs=egg_stubs)
            assert pc == 0x40F1 and vm_e.mem[0x200D] == 1 and vm_e.mem[0x264B] == 0
        vm_e.mem[0x180D] = 0x00  # ADPCM stopped -> 60-frame grace before cmd 5 exit
        for _ in range(60):
            pc, _ = vm_e.run(tail, {0x40F1}, stubs=egg_stubs)
            assert pc == 0x40F1 and vm_e.mem[0x264B] == 0
        pc, _ = vm_e.run(tail, {0x40F1}, stubs=egg_stubs)
        assert pc == 0x40F1 and vm_e.mem[0x264B] == 5 and vm_e.mem[0x3549] == 0
    print("  [PASS] Test 5: Wrong System Card Easter Egg passed ALL 4 variants, warmup, manual skip & ADPCM auto-exit tests!")

    # --- Test 6: Battle Taunts Submenu Scene (44384..44387) ---
    vm_t = Mini6280VM()
    vm_t.mem[0x6000:0x8000] = tm_scene
    vm_t.mem[TH_TAUNT_IDX] = 0
    vm_t.mem[TH_TAUNT_SCROLL] = 0
    vm_t.mem[TH_TAUNT_BG] = 0
    tm_stubs = {
        0x42DB: lambda m: None,
        0x4368: lambda m: None,
        0x42BB: lambda m: None,
        0x4300: lambda m: None,
        0x4324: lambda m: None,
        0x4256: lambda m: None,
        0x5327: lambda m: None,
    }
    pc, _ = vm_t.run(0x6000, {0x4118}, stubs=tm_stubs)
    assert pc == 0x4118 and vm_t.mem[TH_MODE] == 3
    tm_vsync = vm_t.mem[0x2053] | (vm_t.mem[0x2054] << 8)

    # Initial row 3: "CLIP 001/118 BG 1/2 SPLIT       "
    row3 = "".join(chr(vm_t.vram[3 * 32 + c] & 0xFF) for c in range(32))
    assert row3.startswith(f"CLIP 001/{tm_info['num_clips']:03d} BG 1/2 "), f"Bad row3: {row3!r}"

    # Press SELECT ($04) -> cycles BG within Group 0 (Tao1: 2 BGs) -> 1 -> wraps to 0
    vm_t.mem[0x222D] = 0x04
    vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    assert vm_t.mem[TH_TAUNT_BG] == 1
    vm_t.mem[0x222D] = 0x04
    vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    assert vm_t.mem[TH_TAUNT_BG] == 0

    # Press SELECT to BG=1, then advance 12 clips via DOWN to cross into Group 1 (22nd Tenshinhan #1)
    # Crossing groups MUST reset TH_TAUNT_BG to 0!
    vm_t.mem[0x222D] = 0x04
    vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    assert vm_t.mem[TH_TAUNT_BG] == 1
    for _ in range(12):
        vm_t.mem[0x222D] = 0x40  # DOWN
        vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    assert vm_t.mem[TH_TAUNT_IDX] == 12 and vm_t.mem[TH_TAUNT_BG] == 0

    # Test RIGHT ($20) page jump (+16 -> idx 28) & LEFT ($80) page back (-16 -> idx 12)
    vm_t.mem[0x222D] = 0x20
    vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    assert vm_t.mem[TH_TAUNT_IDX] == 28 and vm_t.mem[TH_TAUNT_SCROLL] == 13
    vm_t.mem[0x222D] = 0x80
    vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    assert vm_t.mem[TH_TAUNT_IDX] == 12 and vm_t.mem[TH_TAUNT_SCROLL] == 12

    # Move DOWN 6 to clip 18 (22nd: Tenshinhan #1, bank=4, clip=0, side=$FF), switch BG to 1 (EV1 22718)
    for _ in range(6):
        vm_t.mem[0x222D] = 0x40
        vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    vm_t.mem[0x222D] = 0x04      # SELECT -> BG 1 (22718)
    vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    assert vm_t.mem[TH_TAUNT_IDX] == 18 and vm_t.mem[TH_TAUNT_BG] == 1
    render_bat_preview_png(vm_t, os.path.join(preview_dir, "taunts_menu_preview.png"))

    # Press I ($01) -> pre-init battle VDC/RCR & launch mod 22718 (7 secs)
    vm_t.mem[0x222D] = 0x01
    vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    assert vm_t.mem[TH_MODE] == 3 and vm_t.mem[TH_TAUNT_BANK] == 4 and vm_t.mem[TH_TAUNT_CLIP] == 0
    assert vm_t.mem[0x3D63] == 0xFF and vm_t.mem[0x2056] == 0xAD and vm_t.mem[0x2057] == 0x58
    assert vm_t.mem[0x204D] == 0x0C and vm_t.mem[0x264B] == 1
    dp = vm_t.mem[0x207E] | (vm_t.mem[0x207F] << 8)
    assert vm_t.mem[dp:dp + 8] == make_cd_desc(7, 22718)

    # Also test UP wrap (0 -> 117 -> last group Cell2) & launching last clip (mod 8395)
    vm_t.mem[0x264B] = 0
    vm_t.mem[TH_TAUNT_IDX] = 0; vm_t.mem[TH_TAUNT_SCROLL] = 0; vm_t.mem[TH_TAUNT_BG] = 0
    vm_t.mem[0x222D] = 0x10      # UP wrap -> clip 117
    vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    assert vm_t.mem[TH_TAUNT_IDX] == tm_info["num_clips"] - 1
    assert vm_t.mem[TH_TAUNT_SCROLL] == tm_info["num_clips"] - VISIBLE_ROWS
    vm_t.mem[0x222D] = 0x01
    vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    dp = vm_t.mem[0x207E] | (vm_t.mem[0x207F] << 8)
    assert vm_t.mem[dp:dp + 8] == make_cd_desc(8, 8395)

    # Press II ($02) -> returns to main Theater Menu (44250) with TH_MODE=1
    vm_t.mem[0x264B] = 0
    vm_t.mem[0x222D] = 0x02
    vm_t.run(tm_vsync, {0x40F1}, stubs=tm_stubs)
    assert vm_t.mem[TH_MODE] == 1 and vm_t.mem[0x264B] == 1
    dp = vm_t.mem[0x207E] | (vm_t.mem[0x207F] << 8)
    assert vm_t.mem[dp:dp + 8] == make_cd_desc(THEATER_NUM_SECS, THEATER_ABS_SEC)
    print(f"  [PASS] Test 6: Battle Taunts Submenu Scene ({tm_info['num_clips']} clips, {tm_info['num_bgs']} BGs, {tm_info['num_groups']} groups) passed ALL tests!")

    # --- Test 7: Battle Attacks Submenu Scene (17057..17060) ---
    vm_a = Mini6280VM()
    vm_a.mem[0x6000:0x8000] = am_scene
    vm_a.mem[TH_ATK_IDX] = 0
    vm_a.mem[TH_ATK_SCROLL] = 0
    am_stubs = {
        0x42DB: lambda m: None, 0x4368: lambda m: None, 0x42BB: lambda m: None,
        0x4300: lambda m: None, 0x4256: lambda m: None, 0x4324: lambda m: None,
        0x4721: lambda m: (m.mem.__setitem__(0x205D, 0x00), m.mem.__setitem__(0x205E, 0x7F)),
        0x5327: lambda m: None, 0x4884: lambda m: None,
        0xE009: lambda m: setattr(m, "A", 0),
        0xE033: lambda m: setattr(m, "A", 0),
        0xE03C: lambda m: setattr(m, "A", 0),
        0xAC00: lambda m: None, 0xAC03: lambda m: None,
    }
    pc, _ = vm_a.run(0x6000, {am_info["labels"]["am_idle"]}, stubs=am_stubs)
    assert pc == am_info["labels"]["am_idle"] and vm_a.mem[TH_MODE] == 4
    am_vsync = vm_a.mem[0x2053] | (vm_a.mem[0x2054] << 8)
    assert am_vsync == am_info["labels"]["am_vsync"]
    assert (vm_a.vram[0x0022] >> 8) == 0x12
    assert vm_a.vram[0x0080] == ((0x22 << 8) | 0x7F)
    render_bat_preview_png(vm_a, os.path.join(preview_dir, "attacks_menu_preview.png"))

    # UP wraps 0 -> 26
    vm_a.mem[0x222D] = 0x10
    vm_a.run(am_vsync, {0x40F1}, stubs=am_stubs)
    assert vm_a.mem[TH_ATK_IDX] == am_info["num_clips"] - 1

    # Press SELECT ($04) on clip 0 -> sets am_req_play=1 in VSync, then am_idle runs am_do_play (AD_TRANS + AD_PLAY + $AC00)
    vm_a.mem[TH_ATK_IDX] = 0; vm_a.mem[TH_ATK_SCROLL] = 0
    vm_a.mem[0x222D] = 0x04
    vm_a.stub_calls.clear()
    vm_a.run(am_vsync, {0x40F1}, stubs=am_stubs)
    assert vm_a.mem[am_info["labels"]["am_req_play"]] == 1
    vm_a.mem[0x264B] = 1  # exit am_idle after handling am_req_play
    pc, _ = vm_a.run(am_info["labels"]["am_idle"], {0x4118}, stubs=am_stubs)
    assert pc == 0x4118 and vm_a.mem[am_info["labels"]["am_req_play"]] == 0
    vm_a.mem[0x264B] = 0
    assert vm_a.mem[TH_MODE] == 4
    import patch_battle_attacks
    if patch_battle_attacks.ENABLE_ATTACK_SUBTITLES:
        assert 0xE033 in vm_a.stub_calls and 0xE03C in vm_a.stub_calls and 0xAC00 in vm_a.stub_calls
        assert vm_a.mem[0x3511] == 13  # Tao1 s1 c13
        assert vm_a.mem[0x3019] == 0x05 and vm_a.mem[0x301A] == 0xDC
    else:
        assert 0xE033 in vm_a.stub_calls and 0xE03C in vm_a.stub_calls and 0xAC00 not in vm_a.stub_calls

    # Press I ($01) on clip 0 -> launches full battle attack scene (pre-inits $3D55, $3D63, $3D64, ATK_IN_SCENE=1, cmd 1)
    vm_a.mem[TH_ATK_IDX] = 0; vm_a.mem[TH_ATK_SCROLL] = 0
    vm_a.mem[0x222D] = 0x01
    vm_a.stub_calls.clear()
    vm_a.run(am_vsync, {0x40F1}, stubs=am_stubs)
    assert vm_a.mem[TH_MODE] == 4 and vm_a.mem[ATK_IN_SCENE] == 1 and vm_a.mem[0x264B] == 1
    assert vm_a.mem[0x3D55] == 82 and vm_a.mem[0x3D63] == 0xFF and vm_a.mem[0x3D64] == 0x10
    assert vm_a.mem[0x2044] == 0x80 and vm_a.mem[0x2045] == 0x00
    assert vm_a.stub_calls.count(0xE009) == 2
    assert vm_a.mem[0x205E] == 0x7F and vm_a.mem[0x2052] == 0
    dp = vm_a.mem[0x207E] | (vm_a.mem[0x207F] << 8)
    assert vm_a.mem[dp:dp + 8] == make_cd_desc(4, 3830)

    # Press I ($01) on unused_in_game clip 8 (daimao_s2_c12) -> stays in #66 and triggers in-menu voice+sub preview!
    vm_a.mem[ATK_IN_SCENE] = 0
    vm_a.mem[0x264B] = 0
    vm_a.mem[am_info["labels"]["am_req_play"]] = 0
    vm_a.mem[TH_ATK_IDX] = 8
    vm_a.mem[0x222D] = 0x01
    vm_a.stub_calls.clear()
    vm_a.run(am_vsync, {0x40F1}, stubs=am_stubs)
    assert vm_a.mem[TH_MODE] == 4 and vm_a.mem[ATK_IN_SCENE] == 0
    assert vm_a.mem[am_info["labels"]["am_req_play"]] == 1
    vm_a.mem[am_info["labels"]["am_req_play"]] = 0

    # Press II ($02) -> stops ADPCM & returns to main Theater Menu (44250) with TH_MODE=1
    vm_a.mem[0x264B] = 0
    vm_a.mem[0x222D] = 0x02
    vm_a.run(am_vsync, {0x40F1}, stubs=am_stubs)
    assert vm_a.mem[TH_MODE] == 1 and vm_a.mem[0x264B] == 1
    dp = vm_a.mem[0x207E] | (vm_a.mem[0x207F] << 8)
    assert dp == am_info["labels"]["am_theater_desc"]
    print(f"  [PASS] Test 7: Battle Attacks Submenu Scene ({am_info['num_clips']} clips) passed ALL tests!")


# ---------------------------------------------------------------------------
# Main Patcher Entrypoint
# ---------------------------------------------------------------------------
def main(cfg=None):
    if cfg is None:
        cfg = get_lang_config("en")
    target_track2 = cfg.target_track2
    if not os.path.exists(target_track2):
        raise FileNotFoundError(f"{target_track2} not found.")

    catalog_path = cfg.resolve_file(cfg.translation_dir / "theater_catalog.json", CATALOG_PATH)
    with open(catalog_path, "r", encoding="utf-8") as cf:
        catalog = json.load(cf)["sequences"]
    taunts_catalog = collect_all_battle_taunts(str(ORIG_TRACK2))
    attacks_path = cfg.resolve_file(
        cfg.subtitles_dir / "battle_attacks.json",
        REPO_ROOT / "translation" / "subtitles" / "battle_attacks.json",
    )
    from config import load_battle_attacks
    attacks_data = load_battle_attacks(attacks_path)

    with open(ORIG_TRACK2, "rb") as fo:
        orig_sec230 = cd_mode1.read_user_sector(fo, 230)
        orig_boot_16 = cd_mode1.read_user_sectors(fo, 231, EGG_NUM_SECS)

    res_blob, res_info   = build_resident_rcr_and_theater_hook()
    title_blob, _        = build_title_hook()
    th_scene, th_info    = build_theater_scene(catalog)
    tm_scene, tm_info    = build_taunts_menu_scene(taunts_catalog)
    am_scene, am_info    = build_attacks_menu_scene(attacks_data, str(ORIG_TRACK2))
    egg_blob, egg_labels = build_syscard_easter_egg(orig_boot_16)

    print("Running HuC6280 VM unit tests for Theater Mode...")
    run_all_unit_tests(
        orig_sec230, res_blob, res_info, title_blob, th_scene, th_info,
        tm_scene, tm_info, am_scene, am_info, egg_blob, egg_labels, catalog,
        preview_dir=str(cfg.preview_dir),
    )

    with open(ORIG_TRACK2, "rb") as fo, open(target_track2, "r+b") as f:
        # 1. Write Standalone Theater Mode Scene to free trailing sectors 44250..44253
        for i in range(THEATER_NUM_SECS):
            sec = THEATER_ABS_SEC + i
            orig_u = cd_mode1.read_user_sector(fo, sec)
            assert all(b == 0 for b in orig_u), f"Sector {sec} is NOT free zero-padded!"
            cd_mode1.write_user_sector(f, sec, th_scene[i * 2048 : (i + 1) * 2048])
        print(f"Wrote Theater Mode Scene ({th_info['used_bytes']} B / {th_info['max_bytes']} B) into free sectors {THEATER_ABS_SEC}..{THEATER_ABS_SEC + THEATER_NUM_SECS - 1}!")

        # 1a. Write Battle Taunts Submenu Scene to free trailing sectors 44384..44387
        for i in range(TAUNT_MENU_NUM_SECS):
            sec = TAUNT_MENU_ABS_SEC + i
            orig_u = cd_mode1.read_user_sector(fo, sec)
            assert all(b == 0 for b in orig_u), f"Sector {sec} is NOT free zero-padded!"
            cd_mode1.write_user_sector(f, sec, tm_scene[i * 2048 : (i + 1) * 2048])
        print(f"Wrote Battle Taunts Submenu ({tm_info['used_bytes']} B / {tm_info['max_bytes']} B) into free sectors {TAUNT_MENU_ABS_SEC}..{TAUNT_MENU_ABS_SEC + TAUNT_MENU_NUM_SECS - 1}!")

        # 1a2. Write Battle Attacks Submenu Scene to free Track 02 sectors 17057..17060
        for i in range(ATK_MENU_NUM_SECS):
            sec = ATK_MENU_ABS_SEC + i
            orig_u = cd_mode1.read_user_sector(fo, sec)
            assert all(b == 0 for b in orig_u), f"Sector {sec} is NOT free zero-padded!"
            cd_mode1.write_user_sector(f, sec, am_scene[i * 2048 : (i + 1) * 2048])
        print(f"Wrote Battle Attacks Submenu ({am_info['used_bytes']} B / {am_info['max_bytes']} B) into free sectors {ATK_MENU_ABS_SEC}..{ATK_MENU_ABS_SEC + ATK_MENU_NUM_SECS - 1}!")

        # 1a3. Write #66 Battle Attack HUD Pack (shared BAT+BG7000+HUD sprites + 9 per-battle portraits/palettes) to 44376..44383
        hud_pack = build_battle_attack_hud_pack(ORIG_TRACK2, target_track2, am_info["b0_secs"])
        for i in range(ATK_HUD_NUM_SECS):
            sec = ATK_HUD_ABS_SEC + i
            orig_u = cd_mode1.read_user_sector(fo, sec)
            assert all(b == 0 for b in orig_u), f"Sector {sec} is NOT free zero-padded!"
            cd_mode1.write_user_sector(f, sec, hud_pack[i * 2048 : (i + 1) * 2048])
        print(f"Wrote Battle Attack HUD Pack ({len(hud_pack)} B) into free sectors {ATK_HUD_ABS_SEC}..{ATK_HUD_ABS_SEC + ATK_HUD_NUM_SECS - 1}!")

        # 1b. Write Wrong System Card 3.0 Easter Egg (4 variants) to free trailing sectors 44260..44275
        for i in range(EGG_NUM_SECS):
            sec = EGG_ABS_SEC + i
            orig_u = cd_mode1.read_user_sector(fo, sec)
            assert all(b == 0 for b in orig_u), f"Sector {sec} is NOT free zero-padded!"
            cd_mode1.write_user_sector(f, sec, egg_blob[i * 2048 : (i + 1) * 2048])
        print(f"Wrote Wrong System Card Easter Egg (4 variants, 32 KB) into free sectors {EGG_ABS_SEC}..{EGG_ABS_SEC + EGG_NUM_SECS - 1}!")

        # 2. Patch Resident Sector 230 ($58AD..$59D1): compressed RCR + Theater cmd-5 interceptor
        #    Read ALREADY-patched Sector 230 from TARGET_TRACK2 so 8x16 engine ($59D2..$5FFF) & subtitle trampolines stay 100% intact!
        sec230 = bytearray(cd_mode1.read_user_sector(f, 230))
        assert sec230[0x0AD:0x0B2] == bytes([0xA5, 0x43, 0xC9, 0x02, 0xD0]), "Sec 230 $58AD signature mismatch!"
        sec230[0x0AD:0x1D2] = res_blob
        cd_mode1.write_user_sector(f, 230, bytes(sec230))
        print(f"Patched Resident Sector 230: compressed RCR ($58AD..${res_info['rcr_end']:04X}) + Theater hook ($5988..${res_info['end_addr']:04X}, {res_info['free_left']} B free)!")

        # 3. Patch Resident Sector 227 ($414E..$414F): cmd-5 vector $4150 -> $5988
        #    Read ALREADY-patched Sector 227 from TARGET_TRACK2 so subtitle hooks stay 100% intact!
        sec227 = bytearray(cd_mode1.read_user_sector(f, 227))
        assert sec227[0x14E:0x150] == bytes([0x50, 0x41]), "Sec 227 $414E cmd-5 vector mismatch!"
        sec227[0x14E:0x150] = bytes([TH_CMD5_ADDR & 0xFF, TH_CMD5_ADDR >> 8])
        cd_mode1.write_user_sector(f, 227, bytes(sec227))
        print(f"Hooked Resident Sector 227 ($414E cmd-5 vector -> ${TH_CMD5_ADDR:04X})!")

        # 4. Patch Title Screen (sec 4726 Bank 0 @ $6074 + sec 4730 Bank 1 @ $8784)
        t_sec0 = bytearray(cd_mode1.read_user_sector(f, TITLE_ABS_SEC))
        assert all(b == 0xFF for b in t_sec0[0x074 : 0x074 + len(title_blob)]), "Title sec 4726 $6074 not free!"
        t_sec0[0x074 : 0x074 + len(title_blob)] = title_blob
        cd_mode1.write_user_sector(f, TITLE_ABS_SEC, bytes(t_sec0))

        t_sec4 = bytearray(cd_mode1.read_user_sector(f, TITLE_ABS_SEC + 4))
        assert t_sec4[0x784:0x78E] == bytes([0xAD, 0x2D, 0x22, 0x89, 0x08, 0xD0, 0x03, 0x4C, 0x13, 0x88]), "Title sec 4730 $8784 signature mismatch!"
        t_sec4[0x784:0x78E] = bytes([0x4C, 0x74, 0x60]) + bytes([0xEA] * 7)  # JMP $6074; NOP x7
        cd_mode1.write_user_sector(f, TITLE_ABS_SEC + 4, bytes(t_sec4))
        print(f"Hooked Title Screen (sec {TITLE_ABS_SEC} $6074 + sec {TITLE_ABS_SEC+4} $8784): SELECT -> Theater Mode!")

        # 5. Patch End Credits (sec 32088 Bank 0 @ $7F2E -> $7FE4): allow RUN exit in Theater Mode
        ec_blob, _ = build_credits_exit_hook()
        sec32088 = bytearray(cd_mode1.read_user_sector(f, CREDITS_B0_SEC + 3))
        assert sec32088[0x7E3] in (0x00, 0xFF), "End Credits sec 32088 $7FE3 sentinel missing!"
        assert all(b in (0x00, 0xFF) for b in sec32088[0x7E4 : 0x7E4 + len(ec_blob)]), "End Credits sec 32088 $7FE4 tail not free!"
        assert sec32088[0x72E:0x732] == bytes([0xA5, 0x33, 0xF0, 0x26]), "End Credits sec 32088 $7F2E signature mismatch!"
        sec32088[0x7E4 : 0x7E4 + len(ec_blob)] = ec_blob
        sec32088[0x72E:0x732] = bytes([0x4C, CREDITS_EXIT_HOOK_ADDR & 0xFF, CREDITS_EXIT_HOOK_ADDR >> 8, 0xEA])
        cd_mode1.write_user_sector(f, CREDITS_B0_SEC + 3, bytes(sec32088))
        print(f"Hooked End Credits (sec {CREDITS_B0_SEC + 3} $7F2E -> ${CREDITS_EXIT_HOOK_ADDR:04X}, {len(ec_blob)} B): RUN exits to Theater Mode!")


if __name__ == "__main__":
    main()
