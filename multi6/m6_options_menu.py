"""
m6_options_menu.py - Standalone 4-sector (8 KB @ $6000..$7FFF) OPTIONS Menu scene for Multi-6.
Stored at Expanded Track 02 Sectors M6_BASE + 2..5 (M6_OPTIONS_SEC) and triggered by SELECT
on the Title Screen.

Menu items (6 rows):
  0. LANGUAGE   : < ENGLISH / FRANCAIS / ESPANOL / PORTUGUES / ITALIANO / DEUTSCH >
  1. SUBTITLES  : < ON / OFF >
  2. SOUND TEST : < 01 CHA-LA .. 13 DEFEAT >  (I/RUN: Play via $4000, II: Stop -> Exit)
  3. THEATER MODE  (launches localized Theater Mode #01..#66 at 44250..44253)
  4. RESET SAVE    (safe CONFIRM? < NO / YES > -> BM_DELETE $E054 on game save only)
  5. EXIT TO TITLE (reloads Scene 32 from CD so Title Screen reflects LANG_ID & save state)
"""

import struct
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import patch_theater_mode as ptm
from multi6.config_multi6 import (
    CD_BASE_OFFSET,
    DISPATCH_ADDR,
    DISPATCH_SIG_ADDR,
    DISPATCH_SIG_BYTES,
    MULTI6_DISPLAY_NAMES,
    MULTI6_LANGS,
    MULTI6_VERSION,
    M6_OPTIONS_NUM_SECS,
    RAM_LANG_ID,
    RAM_NUM_LANGS,
    RAM_OPTIONS_DIRTY,
    RAM_SUB_DISABLE,
    RES_TRAMPOLINE_ADDR,
)
from multi6.m6_dispatcher_asm import AsmM6, _emit_load_m6_sec

# Original FABT game save filename in Backup RAM (12 bytes, verified in Scene 32 sec 4730 @ $81A8).
# Completely independent from Multi-6 config file "01DBZ_M6CFG ".
GAME_SAVE_BRAM_FILENAME = b"01\xd4\xcf\xc4!!!!!!!"
assert len(GAME_SAVE_BRAM_FILENAME) == 12

# 13 CD-DA audio tracks (Tracks 03..15) with original BCD MSF start/end descriptors.
# Played via m6_cd_play_hook ($4000), which automatically applies the +01:00:00 BCD shift.
# Mode $41 = MSF end + loop; Mode $43 = MSF end + play once (for short victory fanfares).
SOUND_TEST_TRACKS = [
    ("01 CHA-LA  ", (0x10, 0x40, 0x55, 0x40, 0x12, 0x28, 0x71, 0x41)),  # Track 03 (1:48)
    ("02 TITLE   ", (0x12, 0x28, 0x71, 0x40, 0x13, 0x16, 0x73, 0x41)),  # Track 04 (0:48)
    ("03 BATTLE 1", (0x13, 0x16, 0x73, 0x40, 0x15, 0x27, 0x01, 0x41)),  # Track 05 (2:10)
    ("04 BATTLE 2", (0x15, 0x27, 0x01, 0x40, 0x17, 0x24, 0x45, 0x41)),  # Track 06 (1:57)
    ("05 BATTLE 3", (0x17, 0x24, 0x45, 0x40, 0x19, 0x24, 0x46, 0x41)),  # Track 07 (2:00)
    ("06 BATTLE 4", (0x19, 0x24, 0x46, 0x40, 0x21, 0x37, 0x40, 0x41)),  # Track 08 (2:12)
    ("07 BATTLE 5", (0x21, 0x37, 0x40, 0x40, 0x23, 0x06, 0x53, 0x41)),  # Track 09 (1:29)
    ("08 BATTLE 6", (0x23, 0x06, 0x53, 0x40, 0x25, 0x20, 0x28, 0x41)),  # Track 10 (2:13)
    ("09 BATTLE 7", (0x25, 0x20, 0x28, 0x40, 0x27, 0x29, 0x36, 0x41)),  # Track 11 (2:09)
    ("10 ENDING  ", (0x27, 0x29, 0x36, 0x40, 0x29, 0x54, 0x70, 0x41)),  # Track 12 (2:25)
    ("11 ATTACK 1", (0x29, 0x54, 0x70, 0x40, 0x30, 0x10, 0x55, 0x43)),  # Track 13 (0:15, Kid Goku attack)
    ("12 ATTACK 2", (0x30, 0x10, 0x55, 0x40, 0x30, 0x26, 0x33, 0x43)),  # Track 14 (0:15, Adult Goku/Gohan attack)
    ("13 BOSS ATK", (0x30, 0x26, 0x33, 0x40, 0x32, 0x43, 0x54, 0x41)),  # Track 15 (2:17, Boss/Enemy attack)
]
NUM_SND_TRACKS = len(SOUND_TEST_TRACKS)
assert NUM_SND_TRACKS == 13
for _lbl, _msf in SOUND_TEST_TRACKS:
    assert len(_lbl) == 11 and len(_msf) == 8


def _make_cd_desc_abs(n_sec: int, abs_sec: int) -> bytes:
    rel = abs_sec - CD_BASE_OFFSET
    return bytes([
        n_sec & 0xFF, 0x00, 0x00, 0x00,
        (rel >> 16) & 0xFF, (rel >> 8) & 0xFF, rel & 0xFF,
        0x06,
    ])


def _build_palettes_bytes() -> bytes:
    """5 crisp 16-color VCE BG palettes (matching Theater Mode visual aesthetic)."""
    def rgb333(r, g, b):
        return ((g & 7) << 6) | ((r & 7) << 3) | (b & 7)

    pals = [
        # Pal 0: Deep DBZ blue background, crisp white text, dark shadow
        [rgb333(0, 0, 2), rgb333(0, 0, 0), rgb333(7, 7, 7), rgb333(5, 6, 7)] + [0] * 12,
        # Pal 1: Selected item highlight (warm navy bar + bright gold text)
        [rgb333(1, 2, 5), rgb333(0, 0, 1), rgb333(7, 6, 1), rgb333(7, 7, 4)] + [0] * 12,
        # Pal 2: Header / Title gold on deep blue
        [rgb333(0, 1, 3), rgb333(0, 0, 0), rgb333(7, 5, 0), rgb333(7, 7, 2)] + [0] * 12,
        # Pal 3: Active status cyan/sky on deep blue
        [rgb333(0, 0, 2), rgb333(0, 0, 0), rgb333(3, 7, 7), rgb333(5, 7, 7)] + [0] * 12,
        # Pal 4: Footer / signature subtle silver
        [rgb333(0, 0, 2), rgb333(0, 0, 0), rgb333(4, 5, 6), rgb333(6, 6, 7)] + [0] * 12,
    ]
    out = bytearray()
    for p in pals:
        for c in p:
            out.extend(struct.pack("<H", c))
    return bytes(out)


def _build_font_tiles_8x8() -> bytes:
    """Generates 96 8x8 drop-shadow tiles (ASCII 0x20..0x7F, 16 bytes each = 1536 B)."""
    if hasattr(ptm, "build_font_8x8_tiles"):
        return ptm.build_font_8x8_tiles()
    if hasattr(ptm, "FONT_8X8"):
        font_map = ptm.FONT_8X8
    else:
        import font_8x16
        font_map = {ch: rows[2:10] for ch, rows in font_8x16.GLYPHS_8X12.items() if 0x20 <= ord(ch) <= 0x7F}

    out = bytearray()
    for code in range(0x20, 0x80):
        ch = chr(code)
        rows = font_map.get(ch, [0] * 8)
        if len(rows) > 8:
            rows = rows[2:10]
        for y in range(8):
            fg = rows[y] & 0xFF
            sh = (rows[y - 1] >> 1) & 0xFF if y > 0 else 0
            p0 = sh & (~fg & 0xFF)
            p1 = fg
            out.append(p0)
            out.append(p1)
    assert len(out) == 96 * 16
    return bytes(out)


def build_options_menu_scene(num_langs: int = 6) -> bytes:
    """
    Assembles the standalone 8,192-byte OPTIONS Menu scene (@ $6000..$7FFF).
    """
    ZP_PTR_LO   = 0x00
    ZP_PTR_HI   = 0x01
    ZP_TMP      = 0x03
    ZP_PAL      = 0x04
    ZP_CUR      = 0x05  # Selected menu row (0..5)
    ZP_SND_IDX  = 0x06  # Selected Sound Test track (0..12)
    ZP_SND_PLAY = 0x07  # 1 if a Sound Test track is currently playing
    ZP_CONF_MOD = 0x08  # 1 if RESET SAVE confirmation prompt is active
    ZP_CONF_YES = 0x09  # 0 = NO (default), 1 = YES
    ZP_VLO      = 0x0A
    ZP_VHI      = 0x0B
    ZP_STATUS   = 0x0C  # 0 = blank, 1 = SAVE CLEARED, 2 = NO SAVE FOUND

    NUM_ROWS = 6
    ROW_YS = (5, 7, 9, 11, 13, 15)

    a = AsmM6(0x6000)

    # =======================================================================
    # Entry point $6000
    # =======================================================================
    a.label("entry")
    a.jsr(0x42DB)             # Disable VSync IRQ during VRAM/VCE setup
    a.jsr(0x4368)             # Standard VDC/VCE/scroll/SATB reset
    a.stz_abs(0x264B)
    a.stz_abs(0x264C)
    # Clear stale fader/queues
    a.lda_imm(0x80); a.sta_abs(0x2F05)
    a.stz_abs(0x2DC9)
    a.stz_abs(0x2D8F)
    a.stz_abs(0x2D90)
    # Initialize OPTIONS menu state
    a.stz_zp(ZP_CUR)          # Cursor on row 0 (LANGUAGE)
    a.stz_zp(ZP_SND_IDX)      # Track 01 CHA-LA
    a.stz_zp(ZP_SND_PLAY)     # Not playing
    a.stz_zp(ZP_CONF_MOD)     # Normal menu mode
    a.stz_zp(ZP_CONF_YES)     # Default confirm = NO
    a.stz_zp(ZP_STATUS)       # Blank status line

    # VDC: MWR=$0000 (32x32), VDW=$00DF (224 scanlines), RCR=0
    a.st0(0x09); a.st1(0x00); a.st2(0x00)
    a.st0(0x0D); a.st1(0xDF); a.st2(0x00)
    a.st0(0x06); a.st1(0x00); a.st2(0x00)

    # Clear BAT $0000..$03FF with space tile $0220 (pal 0)
    a.st0(0x00); a.st1(0x00); a.st2(0x00)
    a.st0(0x02)
    a.ldx_imm(0x04)
    a.cly()
    a.label("clr_bat")
    a.st1(0x20); a.st2(0x02)
    a.dey()
    a.bne("clr_bat")
    a.dex()
    a.bne("clr_bat")

    # Upload 96 8x8 font tiles ($0220..$027F) to VRAM $2200..$27FF
    a.st0(0x00); a.st1(0x00); a.st2(0x22)
    a.st0(0x02)
    a.lda_imm_lo("font_data"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("font_data"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(96)
    a.label("tile_lp")
    a.cly()
    a.label("p01_lp")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.iny()
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0003)
    a.iny()
    a.cpy_imm(16)
    a.bne("p01_lp")
    a.ldy_imm(8)
    a.label("p23_lp")
    a.st1(0x00); a.st2(0x00)
    a.dey()
    a.bne("p23_lp")
    a.clc()
    a.lda_zp(ZP_PTR_LO); a.adc_imm(16); a.sta_zp(ZP_PTR_LO)
    a.lda_zp(ZP_PTR_HI); a.adc_imm(0);  a.sta_zp(ZP_PTR_HI)
    a.dex()
    a.bne("tile_lp")

    # Upload 5 BG palettes to VCE $000..$04F
    a.stz_abs(0x0402)
    a.stz_abs(0x0403)
    a.lda_imm_lo("pal_data"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("pal_data"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(5)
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

    # Draw static header/footer/signature and dynamic rows
    a.jsr("draw_static")
    a.jsr("draw_dynamic")

    # Warm up joypad once so held SELECT from Title does not false-trigger
    a.lda_imm(0x01); a.sta_abs(0x2227)
    a.jsr(0x5327)
    a.stz_abs(0x222D)

    # Install 60 Hz VSync callback ($53/$54) & turn BG display ON (exact Theater Mode pattern)
    a.lda_imm_lo("opt_vsync"); a.sta_zp(0x53)
    a.lda_imm_hi("opt_vsync"); a.sta_zp(0x54)
    a.lda_imm(0x88); a.sta_zp(0x4D)
    a.stz_zp(0x4E)
    a.st0(0x05); a.st1(0x88); a.st2(0x00)
    a.lda_imm(0x05); a.sta_zp(0xF7)
    a.jsr(0x42BB)
    a.jmp(0x4118)

    # =======================================================================
    # 60 Hz VSync Input Handler (returns via JMP $40F1)
    # =======================================================================
    a.label("opt_vsync")
    a.lda_imm(0x01); a.sta_abs(0x2227)
    a.jsr(0x5327)             # EX_JOYSNS -> $222D = newly pressed buttons
    a.lda_abs(0x222D)
    a.bne("have_input")
    a.jmp(0x40F1)

    a.label("have_input")
    a.sta_zp(ZP_TMP)

    # --- Modal guard: RESET SAVE confirmation active? ---
    a.lda_zp(ZP_CONF_MOD)
    a.beq("normal_input")

    # In confirm mode: II ($02) cancels immediately
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x02)
    a.bne("conf_cancel")
    # LEFT ($80) or RIGHT ($20) toggles NO <-> YES
    a.bit_imm(0xA0)
    a.beq("conf_chk_ok")
    a.lda_zp(ZP_CONF_YES)
    a.eor_imm(0x01)
    a.sta_zp(ZP_CONF_YES)
    a.jsr("draw_dynamic")
    a.jmp(0x40F1)

    a.label("conf_chk_ok")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x09)           # I ($01) or RUN ($08)
    a.bne("conf_act")
    a.jmp(0x40F1)
    a.label("conf_act")
    a.lda_zp(ZP_CONF_YES)
    a.beq("conf_cancel")
    a.jmp("do_reset_save")

    a.label("conf_cancel")
    a.stz_zp(ZP_CONF_MOD)
    a.stz_zp(ZP_CONF_YES)
    a.jsr("draw_dynamic")
    a.jmp(0x40F1)

    # --- Normal menu mode ---
    a.label("normal_input")
    a.lda_zp(ZP_TMP)

    # Button II ($02): if Sound Test is playing, stop audio first; otherwise Exit to Title
    a.bit_imm(0x02)
    a.beq("chk_up")
    a.lda_zp(ZP_SND_PLAY)
    a.beq("ii_exit")
    a.jsr("snd_stop")
    a.jmp(0x40F1)
    a.label("ii_exit")
    a.jmp("do_exit_title")

    # UP ($10)
    a.label("chk_up")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x10)
    a.beq("chk_down")
    a.stz_zp(ZP_STATUS)
    a.lda_zp(ZP_CUR)
    a.bne("up_dec")
    a.lda_imm(NUM_ROWS - 1)
    a.bra("up_set")
    a.label("up_dec")
    a.dec_a()
    a.label("up_set")
    a.sta_zp(ZP_CUR)
    a.jsr("draw_dynamic")
    a.jmp(0x40F1)

    # DOWN ($40)
    a.label("chk_down")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x40)
    a.beq("chk_left")
    a.stz_zp(ZP_STATUS)
    a.lda_zp(ZP_CUR)
    a.inc_a()
    a.cmp_imm(NUM_ROWS)
    a.bcc("dn_set")
    a.cla()
    a.label("dn_set")
    a.sta_zp(ZP_CUR)
    a.jsr("draw_dynamic")
    a.jmp(0x40F1)

    # LEFT ($80)
    a.label("chk_left")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x80)
    a.beq("chk_right")
    a.stz_zp(ZP_STATUS)
    a.lda_zp(ZP_CUR)
    a.bne("l_chk1")
    a.jmp("lang_prev")
    a.label("l_chk1")
    a.cmp_imm(0x01)
    a.bne("l_chk2")
    a.jmp("sub_toggle")
    a.label("l_chk2")
    a.cmp_imm(0x02)
    a.bne("l_ign")
    a.jmp("snd_prev")
    a.label("l_ign")
    a.jmp(0x40F1)

    # RIGHT ($20)
    a.label("chk_right")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x20)
    a.beq("chk_action")
    a.stz_zp(ZP_STATUS)
    a.lda_zp(ZP_CUR)
    a.bne("r_chk1")
    a.jmp("lang_next")
    a.label("r_chk1")
    a.cmp_imm(0x01)
    a.bne("r_chk2")
    a.jmp("sub_toggle")
    a.label("r_chk2")
    a.cmp_imm(0x02)
    a.bne("r_ign")
    a.jmp("snd_next")
    a.label("r_ign")
    a.jmp(0x40F1)

    # I ($01) or RUN ($08): acts on Row 2 (SOUND TEST play), Row 3 (THEATER), Row 4 (RESET SAVE), Row 5 (EXIT)
    # Row 0 (LANGUAGE) and Row 1 (SUBTITLES) are controlled strictly by LEFT/RIGHT.
    a.label("chk_action")
    a.lda_zp(ZP_TMP)
    a.bit_imm(0x09)
    a.bne("act_go")
    a.jmp(0x40F1)
    a.label("act_go")
    a.lda_zp(ZP_CUR)
    a.cmp_imm(0x02)
    a.bne("act_chk3")
    a.jmp("snd_play")
    a.label("act_chk3")
    a.cmp_imm(0x03)
    a.bne("act_chk4")
    a.jmp("do_theater")
    a.label("act_chk4")
    a.cmp_imm(0x04)
    a.bne("act_chk5")
    # Enter safe confirmation prompt (default = NO)
    a.lda_imm(0x01); a.sta_zp(ZP_CONF_MOD)
    a.stz_zp(ZP_CONF_YES)
    a.stz_zp(ZP_STATUS)
    a.jsr("draw_dynamic")
    a.jmp(0x40F1)
    a.label("act_chk5")
    a.cmp_imm(0x05)
    a.bne("act_ignore")
    a.jmp("do_exit_title")
    a.label("act_ignore")
    a.jmp(0x40F1)

    # --- LANGUAGE previous ---
    a.label("lang_prev")
    a.lda_abs(RAM_LANG_ID)
    a.bne("lp_dec")
    a.lda_abs(RAM_NUM_LANGS)
    a.label("lp_dec")
    a.dec_a()
    a.sta_abs(RAM_LANG_ID)
    a.jsr("apply_lang_change")
    a.jmp(0x40F1)

    # --- LANGUAGE next ---
    a.label("lang_next")
    a.lda_abs(RAM_LANG_ID)
    a.inc_a()
    a.cmp_abs(RAM_NUM_LANGS)
    a.bcc("ln_ok")
    a.cla()
    a.label("ln_ok")
    a.sta_abs(RAM_LANG_ID)
    a.jsr("apply_lang_change")
    a.jmp(0x40F1)

    # --- SUBTITLES toggle ---
    a.label("sub_toggle")
    a.lda_abs(RAM_SUB_DISABLE)
    a.eor_imm(0x01)
    a.sta_abs(RAM_SUB_DISABLE)
    a.jsr("call_bram_save")
    a.jsr("draw_dynamic")
    a.jmp(0x40F1)

    # --- SOUND TEST previous / next ---
    a.label("snd_prev")
    a.lda_zp(ZP_SND_IDX)
    a.bne("sp_dec")
    a.lda_imm(NUM_SND_TRACKS)
    a.label("sp_dec")
    a.dec_a()
    a.sta_zp(ZP_SND_IDX)
    a.jsr("draw_dynamic")
    a.jmp(0x40F1)

    a.label("snd_next")
    a.lda_zp(ZP_SND_IDX)
    a.inc_a()
    a.cmp_imm(NUM_SND_TRACKS)
    a.bcc("sn_ok")
    a.cla()
    a.label("sn_ok")
    a.sta_zp(ZP_SND_IDX)
    a.jsr("draw_dynamic")
    a.jmp(0x40F1)

    # --- SOUND TEST play selected track via m6_cd_play_hook ($4000) ---
    a.label("snd_play")
    a.jsr(0x42DB)             # Pause VSync IRQ around CD BIOS calls
    a.jsr(0xE018)             # CD_PAUSE (cleanly stop any prior track)
    a.lda_zp(ZP_SND_IDX)
    a.asl_a(); a.asl_a(); a.asl_a()  # * 8 (0..96)
    a.tay()
    a.clx()
    a.label("snd_cp_lp")
    a.lda_abs_y("snd_msf_tbl")
    a.sta_zp_x(0xF8)          # $F8..$FF = _al.._dh
    a.iny()
    a.inx()
    a.cpx_imm(0x08)
    a.bne("snd_cp_lp")
    a.jsr(RES_TRAMPOLINE_ADDR)  # m6_cd_play_hook ($4000) -> BCD +01:00:00 -> CD_PLAY ($E012)
    a.lda_imm(0x01); a.sta_zp(ZP_SND_PLAY)
    a.jsr(0x42BB)             # Resume VSync IRQ
    a.jmp(0x40F1)

    # --- SOUND TEST stop helper (safe no-op if not playing) ---
    a.label("snd_stop")
    a.lda_zp(ZP_SND_PLAY)
    a.beq("snd_stop_ret")
    a.jsr(0x42DB)
    a.jsr(0xE018)             # BIOS CD_PAUSE
    a.stz_zp(ZP_SND_PLAY)
    a.jsr(0x42BB)
    a.label("snd_stop_ret")
    a.rts()

    # --- RESET SAVE confirmed (YES) ---
    # Deletes ONLY the game's progression save file ("01\xD4\xCF\xC4!!!!!!!") via BM_DELETE ($E054)
    # and clears Work RAM $264D..$2662 ($265E=0 so Title Screen hides CONTINUE).
    # Multi-6 config file ("01DBZ_M6CFG ") and RAM_LANG_ID/RAM_SUB_DISABLE are untouched.
    a.label("do_reset_save")
    a.stz_zp(ZP_CONF_MOD)
    a.stz_zp(ZP_CONF_YES)
    a.jsr(0x42DB)             # Pause VSync IRQ around BRAM BIOS call
    a.lda_imm_lo("game_save_fname"); a.sta_zp(0xF8)
    a.lda_imm_hi("game_save_fname"); a.sta_zp(0xF9)
    a.jsr(0xE054)             # BIOS BM_DELETE: A=0 if deleted, non-zero if absent/unformatted
    a.sta_zp(ZP_TMP)
    # Clear Work RAM save struct $264D..$2662 (22 bytes, including $265E save-exists flag)
    a.clx()
    a.label("clr_save_ram")
    a.stz_abs_x(0x264D)
    a.inx()
    a.cpx_imm(22)
    a.bne("clr_save_ram")
    # Set visual feedback status: 1 = SAVE CLEARED, 2 = NO SAVE FOUND
    a.lda_zp(ZP_TMP)
    a.bne("rs_not_found")
    a.lda_imm(0x01)
    a.bra("rs_set_st")
    a.label("rs_not_found")
    a.lda_imm(0x02)
    a.label("rs_set_st")
    a.sta_zp(ZP_STATUS)
    a.jsr("draw_dynamic")
    a.jsr(0x42BB)             # Resume VSync IRQ
    a.jmp(0x40F1)

    # --- Launch Theater Mode (44250..44253, auto-localized by $4203 dispatcher!) ---
    a.label("do_theater")
    a.jsr("snd_stop")         # Cleanly stop Sound Test audio if playing
    a.jsr(0x4300)             # Display OFF
    a.lda_imm(0x01); a.sta_abs(ptm.TH_MODE)
    a.stz_abs(ptm.TH_IDX)
    a.stz_abs(ptm.TH_CHAIN)
    a.stz_abs(ptm.TH_SCROLL)
    a.lda_imm_lo("theater_desc"); a.sta_zp(0x7E)
    a.lda_imm_hi("theater_desc"); a.sta_zp(0x7F)
    a.stz_zp(0x80)
    a.bra("commit_load")

    # --- Exit to Title Screen (reloads Scene 32 -> localized Title Subtitle & save state!) ---
    a.label("do_exit_title")
    a.jsr("snd_stop")         # Cleanly stop Sound Test audio if playing
    a.jsr(0x4300)             # Display OFF
    a.stz_abs(ptm.TH_MODE)
    a.stz_abs(ptm.TH_CHAIN)
    a.stz_abs(RAM_OPTIONS_DIRTY)
    a.lda_imm(0xFF); a.sta_abs(0x2661)  # Protect BRAM save struct ($265E is 0 if Reset Save ran)
    a.lda_imm_lo("title_desc"); a.sta_zp(0x7E)
    a.lda_imm_hi("title_desc"); a.sta_zp(0x7F)
    a.stz_zp(0x80)

    a.label("commit_load")
    a.lda_imm(0x01); a.sta_abs(0x264B)  # cmd 1 -> $415F -> CD_READ!
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.stz_zp(0x5A);  a.stz_zp(0x57)
    a.jmp(0x40F1)

    # =======================================================================
    # Helpers: apply_lang_change, call_bram_save, map/unmap Bank $86
    # =======================================================================
    a.label("apply_lang_change")
    a.jsr(0x42DB)             # Disable VSync IRQ before CD_READ / BM_WRITE
    a.lda_imm(0x01); a.sta_abs(RAM_OPTIONS_DIRTY)
    a.jsr("map_disp_bank")
    a.jsr(DISPATCH_ADDR + 3)  # m6_sync_font ($5F28..$5FFF + taunt cache invalidation)
    a.jsr(DISPATCH_ADDR + 6)  # m6_bram_save
    a.jsr("unmap_disp_bank")
    a.jsr("draw_dynamic")
    a.jsr(0x42BB)             # Re-enable VSync IRQ
    a.rts()

    a.label("call_bram_save")
    a.jsr(0x42DB)
    a.jsr("map_disp_bank")
    a.jsr(DISPATCH_ADDR + 6)  # m6_bram_save
    a.jsr("unmap_disp_bank")
    a.jsr(0x42BB)
    a.rts()

    a.label("map_disp_bank")
    a.emit(0x43, 0x40)        # TMA #$40
    a.sta_abs("saved_mpr6")
    a.lda_zp(0x51); a.clc(); a.adc_imm(0x1E)
    a.emit(0x53, 0x40)        # TAM #$40 -> Bank $86
    a.lda_abs(DISPATCH_SIG_ADDR)
    a.cmp_imm(DISPATCH_SIG_BYTES[0]); a.bne("mdb_reload")
    a.lda_abs(DISPATCH_SIG_ADDR + 1)
    a.cmp_imm(DISPATCH_SIG_BYTES[1]); a.beq("mdb_ok")
    a.label("mdb_reload")
    _emit_load_m6_sec(a, 0, DISPATCH_ADDR)
    a.label("mdb_ok")
    a.rts()

    a.label("unmap_disp_bank")
    a.lda_abs("saved_mpr6")
    a.emit(0x53, 0x40)
    a.rts()

    # =======================================================================
    # Drawing Routines (32x28 BAT)
    # =======================================================================
    a.label("set_bat_rc")
    # Input: X = row (0..27), Y = col (0..31) -> sets VDC MAWR = row*32 + col
    a.txa()
    a.asl_a(); a.asl_a(); a.asl_a(); a.asl_a(); a.asl_a()
    a.sty_zp(ZP_VLO)
    a.ora_zp(ZP_VLO)
    a.sta_zp(ZP_VLO)
    a.txa()
    a.lsr_a(); a.lsr_a(); a.lsr_a()
    a.sta_zp(ZP_VHI)
    a.st0(0x00)
    a.lda_zp(ZP_VLO); a.sta_abs(0x0002)
    a.lda_zp(ZP_VHI); a.sta_abs(0x0003)
    a.st0(0x02)
    a.rts()

    a.label("write_n")
    # Input: ZP_PTR = string, X = length, ZP_PAL = high BAT byte
    a.cly()
    a.label("wn_lp")
    a.lda_ind_y(ZP_PTR_LO); a.sta_abs(0x0002)
    a.lda_zp(ZP_PAL);       a.sta_abs(0x0003)
    a.iny()
    a.dex()
    a.bne("wn_lp")
    a.rts()

    def emit_draw_str(row: int, col: int, lbl: str, length: int, pal: int):
        a.ldx_imm(row); a.ldy_imm(col); a.jsr("set_bat_rc")
        a.lda_imm((pal << 4) | 0x02); a.sta_zp(ZP_PAL)
        a.lda_imm_lo(lbl); a.sta_zp(ZP_PTR_LO)
        a.lda_imm_hi(lbl); a.sta_zp(ZP_PTR_HI)
        a.ldx_imm(length); a.jsr("write_n")

    a.label("draw_static")
    emit_draw_str(2,  0, "str_hdr",   32, 2)
    emit_draw_str(3,  0, "str_div",   32, 4)
    emit_draw_str(19, 0, "str_div",   32, 4)
    emit_draw_str(20, 0, "str_ctrl",  32, 4)
    emit_draw_str(22, 0, "str_sig1",  32, 4)
    emit_draw_str(24, 0, "str_sig2",  32, 4)
    a.rts()

    a.label("draw_dynamic")
    # Row 0 (y=5):  LANGUAGE   : < XXXXXXXXXX  >
    a.lda_imm(0x02)
    a.ldx_zp(ZP_CUR); a.bne("r0_pal_ok")
    a.lda_imm(0x12)
    a.label("r0_pal_ok")
    a.sta_zp(ZP_PAL)
    a.ldx_imm(5); a.ldy_imm(2); a.jsr("set_bat_rc")
    a.lda_imm_lo("str_opt_lang"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_opt_lang"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(15); a.jsr("write_n")
    # Write 10-char language name from lang_names[LANG_ID * 10]
    a.lda_abs(RAM_LANG_ID)
    a.asl_a()  # *2
    a.sta_zp(ZP_TMP)
    a.asl_a(); a.asl_a()  # *8
    a.clc(); a.adc_zp(ZP_TMP)  # *10
    a.clc(); a.adc_imm_lo("lang_names"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("lang_names"); a.adc_imm(0x00); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(10); a.jsr("write_n")
    a.lda_imm_lo("str_close3"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_close3"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(3); a.jsr("write_n")

    # Row 1 (y=7):  SUBTITLES  : < ON / OFF    >
    a.lda_imm(0x02)
    a.ldx_zp(ZP_CUR); a.cpx_imm(0x01); a.bne("r1_pal_ok")
    a.lda_imm(0x12)
    a.label("r1_pal_ok")
    a.sta_zp(ZP_PAL)
    a.ldx_imm(7); a.ldy_imm(2); a.jsr("set_bat_rc")
    a.lda_imm_lo("str_opt_sub"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_opt_sub"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(15); a.jsr("write_n")
    a.lda_abs(RAM_SUB_DISABLE)
    a.bne("r1_off")
    a.lda_imm_lo("str_on"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_on"); a.sta_zp(ZP_PTR_HI)
    a.bra("r1_wr")
    a.label("r1_off")
    a.lda_imm_lo("str_off"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_off"); a.sta_zp(ZP_PTR_HI)
    a.label("r1_wr")
    a.ldx_imm(13); a.jsr("write_n")

    # Row 2 (y=9):  SOUND TEST : < 01 CHA-LA   >
    a.lda_imm(0x02)
    a.ldx_zp(ZP_CUR); a.cpx_imm(0x02); a.bne("r2_pal_ok")
    a.lda_imm(0x12)
    a.label("r2_pal_ok")
    a.sta_zp(ZP_PAL)
    a.ldx_imm(9); a.ldy_imm(2); a.jsr("set_bat_rc")
    a.lda_imm_lo("str_opt_snd"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_opt_snd"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(15); a.jsr("write_n")
    # Compute ZP_SND_IDX * 11 (8n + 3n, max 132)
    a.lda_zp(ZP_SND_IDX)
    a.sta_zp(ZP_TMP)
    a.asl_a()
    a.clc(); a.adc_zp(ZP_TMP)  # 3n
    a.sta_zp(ZP_TMP)
    a.lda_zp(ZP_SND_IDX)
    a.asl_a(); a.asl_a(); a.asl_a()  # 8n
    a.clc(); a.adc_zp(ZP_TMP)  # 11n
    a.clc(); a.adc_imm_lo("snd_names"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("snd_names"); a.adc_imm(0x00); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(11); a.jsr("write_n")
    a.lda_imm_lo("str_close2"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_close2"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(2); a.jsr("write_n")

    # Row 3 (y=11): THEATER MODE
    a.lda_imm(0x02)
    a.ldx_zp(ZP_CUR); a.cpx_imm(0x03); a.bne("r3_pal_ok")
    a.lda_imm(0x12)
    a.label("r3_pal_ok")
    a.sta_zp(ZP_PAL)
    a.ldx_imm(11); a.ldy_imm(2); a.jsr("set_bat_rc")
    a.lda_imm_lo("str_opt_th"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_opt_th"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(28); a.jsr("write_n")

    # Row 4 (y=13): RESET SAVE
    a.lda_imm(0x02)
    a.ldx_zp(ZP_CUR); a.cpx_imm(0x04); a.bne("r4_pal_ok")
    a.lda_imm(0x12)
    a.label("r4_pal_ok")
    a.sta_zp(ZP_PAL)
    a.ldx_imm(13); a.ldy_imm(2); a.jsr("set_bat_rc")
    a.lda_imm_lo("str_opt_rst"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_opt_rst"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(28); a.jsr("write_n")

    # Row 5 (y=15): EXIT TO TITLE
    a.lda_imm(0x02)
    a.ldx_zp(ZP_CUR); a.cpx_imm(0x05); a.bne("r5_pal_ok")
    a.lda_imm(0x12)
    a.label("r5_pal_ok")
    a.sta_zp(ZP_PAL)
    a.ldx_imm(15); a.ldy_imm(2); a.jsr("set_bat_rc")
    a.lda_imm_lo("str_opt_exit"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_opt_exit"); a.sta_zp(ZP_PTR_HI)
    a.ldx_imm(28); a.jsr("write_n")

    # Row 17: Status / RESET SAVE Confirmation line (32 cols)
    a.ldx_imm(17); a.ldy_imm(0); a.jsr("set_bat_rc")
    a.lda_zp(ZP_CONF_MOD)
    a.beq("st_not_conf")
    a.lda_imm(0x12); a.sta_zp(ZP_PAL)  # pal 1 gold highlight
    a.lda_zp(ZP_CONF_YES)
    a.bne("st_conf_yes")
    a.lda_imm_lo("str_conf_no");  a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_conf_no");  a.sta_zp(ZP_PTR_HI)
    a.bra("st_write")
    a.label("st_conf_yes")
    a.lda_imm_lo("str_conf_yes"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_conf_yes"); a.sta_zp(ZP_PTR_HI)
    a.bra("st_write")

    a.label("st_not_conf")
    a.lda_zp(ZP_STATUS)
    a.beq("st_blank")
    a.lda_imm(0x32); a.sta_zp(ZP_PAL)  # pal 3 cyan status
    a.lda_zp(ZP_STATUS)
    a.cmp_imm(0x01)
    a.bne("st_no_save")
    a.lda_imm_lo("str_cleared"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_cleared"); a.sta_zp(ZP_PTR_HI)
    a.bra("st_write")
    a.label("st_no_save")
    a.lda_imm_lo("str_nosave");  a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_nosave");  a.sta_zp(ZP_PTR_HI)
    a.bra("st_write")

    a.label("st_blank")
    a.lda_imm(0x02); a.sta_zp(ZP_PAL)
    a.lda_imm_lo("str_blank"); a.sta_zp(ZP_PTR_LO)
    a.lda_imm_hi("str_blank"); a.sta_zp(ZP_PTR_HI)

    a.label("st_write")
    a.ldx_imm(32); a.jsr("write_n")

    # Cursor '>' at col 1 on active row (and spaces on the other 5 rows)
    for idx, row_y in enumerate(ROW_YS):
        a.ldx_imm(row_y); a.ldy_imm(1); a.jsr("set_bat_rc")
        a.lda_zp(ZP_CUR); a.cmp_imm(idx); a.bne(f"c_sp_{idx}")
        a.lda_imm(ord(">")); a.sta_abs(0x0002)
        a.lda_imm(0x12);     a.sta_abs(0x0003)
        a.bra(f"c_dn_{idx}")
        a.label(f"c_sp_{idx}")
        a.lda_imm(ord(" ")); a.sta_abs(0x0002)
        a.lda_imm(0x02);     a.sta_abs(0x0003)
        a.label(f"c_dn_{idx}")
    a.rts()

    # =======================================================================
    # Data & Strings
    # =======================================================================
    a.label("saved_mpr6")
    a.emit(0x00)

    a.label("theater_desc")
    a.emit(*_make_cd_desc_abs(ptm.THEATER_NUM_SECS, ptm.THEATER_ABS_SEC))

    a.label("title_desc")
    a.emit(*_make_cd_desc_abs(ptm.TITLE_NUM_SECS, ptm.TITLE_ABS_SEC))

    a.label("game_save_fname")
    a.emit(*GAME_SAVE_BRAM_FILENAME)

    a.label("snd_msf_tbl")
    for _lbl, msf in SOUND_TEST_TRACKS:
        a.emit(*msf)

    def emit_s(lbl: str, text: str, width: int):
        a.label(lbl)
        a.emit(*text.ljust(width)[:width].encode("ascii"))

    sig1 = f"MULTI-{num_langs} {MULTI6_VERSION} - PELLUDO".center(32)
    sig2 = "FREE FAN PATCH - NOT FOR SALE".center(32)

    emit_s("str_hdr",      "   DRAGON BALL Z  -  OPTIONS    ", 32)
    emit_s("str_div",      "--------------------------------", 32)
    emit_s("str_ctrl",     " L/R:Set I/RUN:OK II:Stop/Back  ", 32)
    emit_s("str_sig1",     sig1, 32)
    emit_s("str_sig2",     sig2, 32)
    emit_s("str_blank",    " " * 32, 32)
    emit_s("str_conf_no",  "CONFIRM? < NO  >".center(32), 32)
    emit_s("str_conf_yes", "CONFIRM? < YES >".center(32), 32)
    emit_s("str_cleared",  "SAVE CLEARED".center(32), 32)
    emit_s("str_nosave",   "NO SAVE FOUND".center(32), 32)

    emit_s("str_opt_lang", " LANGUAGE   : <", 15)
    emit_s("str_close3",   " > ", 3)
    emit_s("str_opt_sub",  " SUBTITLES  : <", 15)
    emit_s("str_on",       "ON         > ", 13)
    emit_s("str_off",      "OFF        > ", 13)
    emit_s("str_opt_snd",  " SOUND TEST : <", 15)
    emit_s("str_close2",   "> ", 2)
    emit_s("str_opt_th",   " THEATER MODE               ", 28)
    emit_s("str_opt_rst",  " RESET SAVE                 ", 28)
    emit_s("str_opt_exit", " EXIT TO TITLE              ", 28)

    a.label("lang_names")
    for l in MULTI6_LANGS:
        name = MULTI6_DISPLAY_NAMES[l]
        assert len(name) == 10
        a.emit(*name.encode("ascii"))

    a.label("snd_names")
    for lbl, _msf in SOUND_TEST_TRACKS:
        assert len(lbl) == 11
        a.emit(*lbl.encode("ascii"))

    a.label("pal_data")
    a.emit(*_build_palettes_bytes())

    a.label("font_data")
    a.emit(*_build_font_tiles_8x8())

    blob = a.link()
    max_sz = M6_OPTIONS_NUM_SECS * 2048
    assert len(blob) <= max_sz, f"OPTIONS menu exceeds 8 KB: {len(blob)} > {max_sz}"
    return blob + bytes(max_sz - len(blob))
