#!/usr/bin/env python3
"""
patch_battle_taunts.py - Battle Move-Selection Taunt Subtitle Engine & Patcher.

Architecture (Zero collision with Work RAM $3545..$3FFF or Resident Sec 227/230):
  1. Shared Taunt Subtitle Engine (1 sector = 2,048 B @ Track 02 sector 44388):
     - Loaded on demand into Bank 1 ($9800..$9FFF, 4th sector of MPR4 8 KB bank)
       right before AD_PLAY ($4896) executes.
     - Reuses RAW_FONT_5X7 and 12-sprite white + 1px black drop-shadow rasterizer
       from subtitle_engine.py (VRAM $58C0..$5BBF, Sprite Palette 15).
     - Appends 12 subtitle sprites to SATB at ($5E<<8)+$60 after the 5 HUD actors,
       advancing $60 by +$30, with per-pack SATB_Y positioning.
     - Automatically hides when MSM5205 ADPCM status ($180D/$180C) is stopped or cue end_ds is reached.
     - In Battle Taunts Test Mode (TH_MODE == 3): forces TH_TAUNT_BANK/CLIP and
       returns cleanly to the Battle Taunts Menu (sector 44384) on RUN/II or move confirm.
  2. Per-Module Trampoline & Local Cue Table ($9280..$97FF inside each module's Bank 1):
     - Hooks $803A (AD_TRANS), $8045 (AD_PLAY), and $8066 (VSync tail JMP $40F1).
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import cd_mode1
import subtitle_engine
from config import (
    CD_BASE_OFFSET,
    FREE_SECTOR_END,
    FREE_SECTOR_START,
    ORIG_TRACK2,
    REPO_ROOT,
    TARGET_TRACK2,
    get_lang_config,
)
from extract_battle_taunts import parse_module_taunts
from sector_patcher import SectorPatcher

TAUNTS_JSON = str(REPO_ROOT / "translation" / "subtitles" / "battle_taunts.json")

# All 38 move-selection taunt modules on Track 02
ALL_TAUNT_MODULE_SECTORS = [
    3446, 3830, 3958, 4214, 4878, 6334, 6951, 7347, 7627, 7883, 8395, 16555,
    22711, 22718, 22725, 22732, 22746, 22753, 22760, 22774, 23037, 23345,
    23473, 23601, 23729, 23857, 23985, 24113, 24497, 24849, 25181, 25309,
    25752, 31957, 32213, 32341, 32469, 32685,
]

# Chronological battle groups for the Battle Taunts Test Submenu (13 groups, 19 BGs, 118 clips)
BATTLE_GROUPS_SPEC = [
    ("Tao1",     "Goku",  "Tao Pai Pai", [(8, 3830,  "SPLIT       "), (7, 22711, "CLASH       ")]),
    ("22nd",     "Goku",  "Tenshinhan",  [(8, 3958,  "SPLIT       "), (7, 22718, "GOKU DOWN   "), (7, 22725, "FACE-OFF    ")]),
    ("Daimao1",  "Goku",  "Daimao",      [(8, 4214,  "DEFAULT     ")]),
    ("Daimao2",  "Goku",  "Daimao",      [(8, 3446,  "DEFAULT     ")]),
    ("23rd",     "Goku",  "Tenshinhan",  [(8, 6334,  "DEFAULT     ")]),
    ("23rd",     "Goku",  "Piccolo Jr",  [(8, 6951,  "DEFAULT     "), (7, 22746, "SPLIT SKY   "), (7, 22753, "FACE-OFF 2  "), (7, 22760, "PICCOLO ROAR")]),
    ("Vegeta",   "Goku",  "Vegeta",      [(8, 7347,  "DEFAULT     ")]),
    ("Freeza1A", "Goku",  "Freeza",      [(8, 4878,  "DEFAULT     ")]),
    ("Freeza1B", "Goku",  "Freeza",      [(8, 24497, "DEFAULT     ")]),
    ("Freeza1C", "Goku",  "Freeza",      [(7, 23729, "DEFAULT     ")]),
    ("FFreeza",  "Goku",  "Freeza",      [(8, 7627,  "DEFAULT     ")]),
    ("Cell1",    "Goku",  "Cell",        [(8, 7883,  "DEFAULT     ")]),
    ("Cell2",    "Gohan", "Cell",        [(8, 8395,  "DEFAULT     ")]),
]

TAUNT_MENU_ABS_SEC = 44384  # 4 sectors (44384..44387) = Battle Taunts 2nd Theater Menu
TAUNT_MENU_NUM_SECS = 4
TAUNT_ENG_ABS_SEC = 44388   # 1 sector (44388) = Shared Taunt Runtime @ $9800..$9FFF
TAUNT_RAST_ABS_SEC = 44389  # 1 sector (44389) = Toriyama Bubble Rasterizer @ $A000..$A7FF (Bank $51+$1D)

# Work RAM Theater/Test variables (contiguous with TH_MODE..TH_SCROLL @ $2668..$266B)
TH_MODE = 0x2668         # 0=normal game, 1=Theater Single, 2=Theater Saga, 3=Battle Taunts Test
TH_TAUNT_IDX = 0x266C    # Selected taunt index in Battle Taunts Menu
TH_TAUNT_SCROLL = 0x266D
TH_TAUNT_BG = 0x266E     # Selected BG illustration (0..2)
TH_TAUNT_BANK = 0x266F   # Forced ADPCM bank slot (0..7) when TH_MODE == 3
TH_TAUNT_CLIP = 0x2670   # Forced ADPCM clip index (0..1) when TH_MODE == 3

# Shared Engine Memory Map ($9800..$9FFF in Bank 1 RAM, $A000..$A7FF in Bank $51+$1D)
ENG_ORIGIN = 0x9800
ENG_MAX_BYTES = 2048
RAST_ORIGIN = 0xA000
RAST_MAX_BYTES = 2048

# Fixed Shared State Block ($9809..$9820) read/written by both Sector 44388 & Sector 44389
TA_ACTIVE     = 0x9809
TA_VISIBLE    = 0x980A
TA_WARMUP     = 0x980B
TA_SATB_Y     = 0x980C
TA_SATB_X_LO  = 0x980D
TA_SATB_X_HI  = 0x980E
TA_NUM_SPR    = 0x980F
TA_ANCHOR_X   = 0x9810
TA_STYLE      = 0x9811
TA_BW         = 0x9812
TA_HAS_L2     = 0x9813
TA_L1_PTR     = 0x9814
TA_L2_PTR     = 0x9816

# Local Module Map ($9280..$97FF in Bank 1 RAM of each move-selection module)
TRAMP_ORIGIN = 0x9280
LOCAL_DATA_ORIGIN = 0x9320
LOCAL_MAX_END = 0x9800

# Sprite VRAM & Geometry:
#   - Battle Attacks (#66) imports TAUNT_* (16x16 @ $58C0, attr $008F)
#   - Battle Taunts Bubbles use 32x32 CGX=1/CGY=1 @ $5800..$5DFF (256-word aligned, attr $118F)
TAUNT_VRAM_SPR = 0x58C0
TAUNT_NUM_SPR = 12
TAUNT_ROW_BYTES = TAUNT_NUM_SPR * 2  # 24 bytes
TAUNT_PAT0_LO = (TAUNT_VRAM_SPR >> 5) & 0xFF   # $C6 ($02C6)
TAUNT_PAT0_HI = (TAUNT_VRAM_SPR >> 13) & 0xFF  # $02
TAUNT_SATB_OFF = 0xD0    # Fixed top SATB slots sp52..sp63 ($0FD0..$0FFF), disjoint from HUD ($00..$1C)
TAUNT_SATB_X0 = 64       # Default fallback X0
TAUNT_SATB_ATTR = 0x008F # 16x16 (used by Battle Attacks)

BUBBLE_VRAM_SPR = 0x5800
BUBBLE_MAX_SPR = 6       # Max 6 sprites of 32x32 = 192px wide ($5800..$5DFF = 1,536 words)
BUBBLE_PAT0_LO = (BUBBLE_VRAM_SPR >> 5) & 0xFF   # $C0 ($02C0: bit 1=0, bit 2=0!)
BUBBLE_PAT0_HI = (BUBBLE_VRAM_SPR >> 13) & 0xFF  # $02
BUBBLE_SATB_ATTR = 0x118F # CGY=1 (32px tall), CGX=1 (32px wide), Priority=1, Palette 15

# Bubble Tail Directions (encoded in low nibble of style byte; bit 7 = align: 0=left, 1=right)
TAIL_TO_ID = {
    "none": 0,
    "left_down": 1,
    "left_up": 2,
    "right_down": 3,
    "right_up": 4,
    "bottom_left": 5,
    "bottom_right": 6,
    "top_left": 7,
    "top_right": 8,
}

# Private transient Zero Page scratch ($CC..$DF), disjoint from game & BIOS ($E0..$FF)
ZP_PTR0     = 0xCC  # 2 B ($CC..$CD)
ZP_PTR1     = 0xCE  # 2 B ($CE..$CF)
ZP_DY       = 0xD0  # Current raster row 0..total_h-1
ZP_VRAM_OFF = 0xD0  # Alias for Battle Attacks compatibility
ZP_DY_B     = 0xD1  # Body-relative row (or $FF if outside body)
ZP_CUR_X    = 0xD2  # Current glyph X
ZP_ROW_IDX  = 0xD3  # Glyph row 0..6
ZP_BOX_X0   = 0xD4  # 8 if left tail, else 0
ZP_TAIL_ID  = 0xD5  # 0..8
ZP_BH       = 0xD6  # 19 or 25
ZP_HI_BITS  = 0xD7
ZP_LO_BITS  = 0xD8
ZP_STR_IDX  = 0xD9
ZP_G_WIDTH  = 0xDA
ZP_CHAMFER  = 0xDB  # 5 or 6
ZP_TOTAL_H  = 0xDC  # bh or bh+6
ZP_BODY_Y0  = 0xDD  # 6 if top tail, else 0
ZP_V_ANCHOR = 0xDE  # Vertical tail anchor X
ZP_TMP      = 0xDF  # General scratch
VS_TMP0     = 0xDD  # 3 bytes ($DD..$DF) used during VSync SATB emission

# Fixed character order covering EN/FR RAW_FONT_5X7 glyphs (index 0 = space)
FONT_CHARS_ORDER = subtitle_engine.get_font_chars_order("en")
assert FONT_CHARS_ORDER[0] == " "
CHAR_TO_GLYPH = {ch: idx for idx, ch in enumerate(FONT_CHARS_ORDER)}


def get_char_to_glyph(lang: str = "en") -> dict[str, int]:
    """Returns glyph-index map for the target language's 5x7 font table."""
    if lang in ("en", "fr"):
        return CHAR_TO_GLYPH
    order = subtitle_engine.get_font_chars_order(lang)
    assert order[0] == " "
    return {ch: idx for idx, ch in enumerate(order)}


def make_cd_desc_local(n_sec: int, abs_sec: int) -> bytes:
    rel = abs_sec - CD_BASE_OFFSET
    return bytes([
        n_sec & 0xFF,
        0x00, 0x00, 0x00,
        (rel >> 16) & 0xFF,
        (rel >> 8) & 0xFF,
        rel & 0xFF,
        0x06,
    ])


def encode_string(text: str, box_width: int = 192, lang: str = "en") -> bytes:
    """Encodes a single subtitle line as [start_x, glyph_0, ..., 0xFF]."""
    c2g = get_char_to_glyph(lang)
    for ch in text:
        assert ch in c2g, f"Unsupported char {ch!r} in taunt text {text!r} ({lang})"
    px = subtitle_engine.measure_line_px(text)
    assert px <= box_width, f"Taunt line too wide ({px}px > {box_width}px): {text!r}"
    start_x = (box_width - px) // 2 if text else 0
    return bytes([start_x] + [c2g[ch] for ch in text] + [0xFF])


class AsmTaunt(subtitle_engine.Asm6280):
    def and_imm(self, v):
        self.emit(0x29, v & 0xFF)
    def adc_imm(self, v):
        if isinstance(v, (str, tuple)):
            self.emit_imm(0x69, v)
        else:
            self.emit(0x69, v & 0xFF)


def assemble_shared_engine() -> tuple[bytes, dict]:
    """Assembles the 1-sector ($9800..$9FFF, <= 2,048 B) Shared Taunt Runtime."""
    a = AsmTaunt(ENG_ORIGIN)

    a.jmp("taunt_init")   # $9800
    a.jmp("taunt_vsync")  # $9803
    a.jmp("taunt_pre")    # $9806

    # --- Fixed Shared State Block ($9809..$9820, 24 contiguous bytes cleared by ti_clr) ---
    a.label("ta_active");     a.emit(0x00)       # $9809
    a.label("ta_visible");    a.emit(0x00)       # $980A
    a.label("ta_warmup");     a.emit(0x00)       # $980B
    a.label("ta_satb_y");     a.emit(0x00)       # $980C
    a.label("ta_satb_x_lo");  a.emit(0x00)       # $980D
    a.label("ta_satb_x_hi");  a.emit(0x00)       # $980E
    a.label("ta_num_spr");    a.emit(0x00)       # $980F
    a.label("ta_anchor_x");   a.emit(0x00)       # $9810
    a.label("ta_style");      a.emit(0x00)       # $9811
    a.label("ta_bw");         a.emit(0x00)       # $9812
    a.label("ta_has_l2");     a.emit(0x00)       # $9813
    a.label("ta_l1_ptr");     a.emit_word(0x0000)# $9814..$9815
    a.label("ta_l2_ptr");     a.emit_word(0x0000)# $9816..$9817
    a.label("ta_cue_ptr");    a.emit_word(0x0000)# $9818..$9819
    a.label("ta_end_ds");     a.emit(0x00)       # $981A
    a.label("ta_ds");         a.emit(0x00)       # $981B
    a.label("ta_acc_lo");     a.emit(0x00)       # $981C
    a.label("ta_acc_hi");     a.emit(0x00)       # $981D
    a.label("ta_prev_5c");    a.emit(0x00)       # $981E
    a.label("ta_ad_seen");    a.emit(0x00)       # $981F
    a.label("ta_satb_dirty"); a.emit(0x00)       # $9820
    a.label("ta_clip_id");    a.emit(0x00)       # $9821

    assert a.labels["ta_active"] == TA_ACTIVE
    assert a.labels["ta_satb_y"] == TA_SATB_Y
    assert a.labels["ta_satb_x_lo"] == TA_SATB_X_LO
    assert a.labels["ta_num_spr"] == TA_NUM_SPR
    assert a.labels["ta_anchor_x"] == TA_ANCHOR_X
    assert a.labels["ta_style"] == TA_STYLE
    assert a.labels["ta_bw"] == TA_BW
    assert a.labels["ta_has_l2"] == TA_HAS_L2
    assert a.labels["ta_l1_ptr"] == TA_L1_PTR
    assert a.labels["ta_l2_ptr"] == TA_L2_PTR

    a.label("taunt_menu_desc")
    a.emit(*make_cd_desc_local(TAUNT_MENU_NUM_SECS, TAUNT_MENU_ABS_SEC))

    # =======================================================================
    # TAUNT_INIT ($9800): Input A = slot*2 + clip (0..15)
    # =======================================================================
    a.label("taunt_init")
    a.pha()
    a.ldx_imm(24)
    a.label("ti_clr")
    a.stz_abs_x(("ta_active", -1))
    a.dex()
    a.bne("ti_clr")

    a.lda_imm(20)
    a.sta_abs("ta_warmup")

    a.pla()
    a.pha()
    a.and_imm(0x01)
    a.sta_abs("ta_clip_id")
    a.pla()
    a.asl_a()
    a.tax()
    a.lda_abs_x(LOCAL_DATA_ORIGIN + 7)
    a.sta_abs("ta_cue_ptr")
    a.lda_abs_x(LOCAL_DATA_ORIGIN + 8)
    a.sta_abs(("ta_cue_ptr", 1))
    a.ora_abs("ta_cue_ptr")
    a.beq("ti_done")

    a.lda_imm(1)
    a.sta_abs("ta_active")

    # Load Bubble Rasterizer (Sector 44389 -> Bank $51+$1D @ $A000) if not already cached ($A7FE..$A7FF == $DB, $5A)
    a.emit(0x43, 0x20); a.pha()
    a.lda_zp(0x51); a.clc(); a.adc_imm(0x1D); a.emit(0x53, 0x20)
    a.lda_abs(0xA7FE); a.cmp_imm(0xDB); a.bne("ti_load_rast")
    a.lda_abs(0xA7FF); a.cmp_imm(0x5A); a.beq("ti_rast_ok")
    a.label("ti_load_rast")
    rel_rast = TAUNT_RAST_ABS_SEC - CD_BASE_OFFSET
    a.stz_zp(0xF8); a.lda_imm(0x08); a.sta_zp(0xF9)  # 2048 B
    a.stz_zp(0xFA); a.lda_imm(0xA0); a.sta_zp(0xFB)  # $A000
    a.lda_imm((rel_rast >> 16) & 0xFF); a.sta_zp(0xFC)
    a.lda_imm((rel_rast >> 8) & 0xFF);  a.sta_zp(0xFD)
    a.lda_imm(rel_rast & 0xFF);         a.sta_zp(0xFE)
    a.stz_zp(0xFF)
    a.jsr(0xE009)
    a.label("ti_rast_ok")
    a.pla(); a.emit(0x53, 0x20)

    # Pre-render Cue 0 immediately if start_ds == 0
    a.lda_abs("ta_cue_ptr");      a.sta_zp(ZP_PTR0)
    a.lda_abs(("ta_cue_ptr", 1)); a.sta_zp(ZP_PTR0 + 1)
    a.cly()
    a.lda_ind_y(ZP_PTR0)
    a.bne("ti_done")
    a.jsr("activate_and_render_cue")

    a.label("ti_done")
    a.stz_abs(0x2671)  # ATK_SUB_ACTIVE = 0
    a.lda_abs(TH_MODE)
    a.cmp_imm(3)
    a.bne("ti_play_and_ret")
    a.jsr(0x42F4)  # Display ON (BG + SPR) in Battle Taunts Test Mode

    a.label("ti_play_and_ret")
    a.lda_abs("ta_clip_id")
    a.cly()
    a.jsr(0x4896)             # Start AD_PLAY AFTER all CD_READs and Cue 0 pre-render!
    a.lda_zp(0x5C)
    a.sta_abs("ta_prev_5c")   # Anchor subtitle clock to exact AD_PLAY frame
    a.rts()

    # =======================================================================
    # TAUNT_VSYNC ($9803): Replaces JMP $40F1 at $8066 (runs after JSR $81F6)
    # =======================================================================
    a.label("taunt_vsync")
    a.pha(); a.phx(); a.phy()

    a.lda_zp(0x54); a.cmp_imm(0x60); a.bne("tv_exit_chk")
    a.lda_zp(0x53); a.cmp_imm(0x14); a.beq("tv_leaving")

    a.label("tv_exit_chk")
    a.lda_abs(TH_MODE); a.cmp_imm(3); a.bne("tv_check_active")
    a.lda_abs("ta_warmup"); a.beq("tv_chk_btn")
    a.dec_abs("ta_warmup")
    a.bra("tv_check_active")
    a.label("tv_chk_btn")
    a.lda_abs(0x222D); a.and_imm(0x0A)
    a.beq("tv_check_active")

    a.label("tv_leaving")
    a.stz_abs("ta_active")
    a.stz_abs("ta_visible")
    a.lda_abs(TH_MODE); a.cmp_imm(3); a.beq("tv_leave_test")
    a.jmp("tv_done")
    a.label("tv_leave_test")

    a.jsr(0x4884)
    a.jsr(0x4300)
    a.lda_imm(("lo", "taunt_menu_desc")); a.sta_zp(0x7E)
    a.lda_imm(("hi", "taunt_menu_desc")); a.sta_zp(0x7F)
    a.lda_imm(0x01); a.sta_zp(0x80)
    a.lda_imm(0x01); a.sta_abs(0x264B)
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.stz_zp(0x5A);  a.stz_zp(0x57)
    a.jmp("tv_done")

    a.label("tv_check_active")
    a.lda_abs("ta_active")
    a.bne("tv_run")
    a.jmp("tv_emit_chk")

    a.label("tv_run")
    a.lda_abs(0x180D); a.and_imm(0x20); a.bne("tv_ad_playing")
    a.lda_abs(0x180C); a.and_imm(0x08); a.beq("tv_ad_stopped")
    a.label("tv_ad_playing")
    a.lda_imm(1); a.sta_abs("ta_ad_seen")
    a.bra("tv_tick_clk")

    a.label("tv_ad_stopped")
    a.lda_abs("ta_ad_seen"); a.beq("tv_tick_clk")
    a.stz_abs("ta_active")
    a.stz_abs("ta_visible")
    a.jmp("tv_emit_chk")

    a.label("tv_tick_clk")
    a.lda_zp(0x5C); a.sec(); a.sbc_abs("ta_prev_5c"); a.tax()
    a.lda_zp(0x5C); a.sta_abs("ta_prev_5c")
    a.txa(); a.beq("tv_cue_sm")
    a.label("tv_acc_lp")
    a.lda_abs("ta_acc_lo"); a.clc(); a.adc_imm(0xCA); a.sta_abs("ta_acc_lo")
    a.lda_abs("ta_acc_hi"); a.adc_imm(0x2A); a.sta_abs("ta_acc_hi")
    a.bcc("tv_acc_nc")
    a.lda_abs("ta_ds"); a.cmp_imm(250); a.bcs("tv_acc_nc")
    a.inc_abs("ta_ds")
    a.label("tv_acc_nc")
    a.dex(); a.bne("tv_acc_lp")

    a.label("tv_cue_sm")
    a.lda_abs("ta_cue_ptr");      a.sta_zp(ZP_PTR0)
    a.lda_abs(("ta_cue_ptr", 1)); a.sta_zp(ZP_PTR0 + 1)
    a.cly()
    a.lda_ind_y(ZP_PTR0)
    a.cmp_imm(0xFF)
    a.beq("tv_eof")

    a.lda_abs("ta_visible")
    a.bne("tv_chk_hide")

    a.lda_ind_y(ZP_PTR0); a.sta_zp(VS_TMP0)
    a.lda_abs("ta_ds"); a.cmp_zp(VS_TMP0); a.bcc("tv_emit_chk")
    a.jsr("activate_and_render_cue")
    a.bra("tv_emit_chk")

    a.label("tv_chk_hide")
    a.lda_abs("ta_ds"); a.cmp_abs("ta_end_ds"); a.bcc("tv_emit_chk")
    a.stz_abs("ta_visible")
    a.lda_abs("ta_cue_ptr"); a.clc(); a.adc_imm(8); a.sta_abs("ta_cue_ptr")
    a.bcc("tv_cue_sm")
    a.inc_abs(("ta_cue_ptr", 1))
    a.bra("tv_cue_sm")

    a.label("tv_eof")
    a.stz_abs("ta_visible")
    a.stz_abs("ta_active")

    a.label("tv_emit_chk")
    a.lda_abs("ta_visible")
    a.beq("tv_maybe_clr")
    a.jsr("set_pal15")
    a.jsr("emit_satb_taunt")
    a.bra("tv_done")
    a.label("tv_maybe_clr")
    a.lda_abs("ta_satb_dirty")
    a.beq("tv_done")
    a.jsr("clear_satb_taunt")

    a.label("tv_done")
    a.ply(); a.plx(); a.pla()
    a.jmp(0x40F1)

    # =======================================================================
    # TAUNT_PRE ($9806): Runs at $8063 BEFORE $823C/$8244 (prevents 30Hz drop)
    # =======================================================================
    a.label("taunt_pre")
    a.pha(); a.phx(); a.phy()
    a.lda_abs("ta_visible")
    a.beq("tp_done")
    a.jsr("set_pal15")
    a.jsr("emit_satb_taunt")
    a.label("tp_done")
    a.ply(); a.plx(); a.pla()
    a.rts()

    # =======================================================================
    # set_pal15: Sprite Palette 15 ($1F1=$000 Black, $1F2=$1FF White, $1F3=$000 Black)
    # =======================================================================
    a.label("set_pal15")
    a.lda_imm(0xF1); a.sta_abs(0x0402)
    a.lda_imm(0x01); a.sta_abs(0x0403)
    a.stz_abs(0x0404); a.stz_abs(0x0405)  # Color 1 = Black ($000)
    a.lda_imm(0xFF); a.sta_abs(0x0404); a.lda_imm(0x01); a.sta_abs(0x0405)  # Color 2 = White ($1FF)
    a.stz_abs(0x0404); a.stz_abs(0x0405)  # Color 3 = Black ($000)
    a.rts()

    # =======================================================================
    # emit_satb_taunt: Writes ta_num_spr 16x32 sprites @ ($5E<<8)+$D0, zeroes rest
    # =======================================================================
    a.label("emit_satb_taunt")
    a.lda_imm(1); a.sta_abs("ta_satb_dirty")
    a.st0(0x00)
    a.st1(TAUNT_SATB_OFF)
    a.lda_zp(0x5E); a.sta_abs(0x0003)
    a.st0(0x02)

    a.lda_abs("ta_satb_x_lo"); a.sta_zp(VS_TMP0)
    a.lda_abs("ta_satb_x_hi"); a.sta_zp(VS_TMP0 + 1)
    a.lda_imm(BUBBLE_PAT0_LO);  a.sta_zp(VS_TMP0 + 2)
    a.ldx_abs("ta_num_spr")
    a.beq("est_clr_rest")
    a.label("est_loop")
    a.lda_abs("ta_satb_y"); a.sta_abs(0x0002); a.stz_abs(0x0003)
    a.lda_zp(VS_TMP0);      a.sta_abs(0x0002); a.lda_zp(VS_TMP0 + 1); a.sta_abs(0x0003)
    a.lda_zp(VS_TMP0 + 2);  a.sta_abs(0x0002); a.lda_imm(BUBBLE_PAT0_HI); a.sta_abs(0x0003)
    a.st1(BUBBLE_SATB_ATTR & 0xFF); a.st2(BUBBLE_SATB_ATTR >> 8)
    a.lda_zp(VS_TMP0); a.clc(); a.adc_imm(32); a.sta_zp(VS_TMP0)
    a.bcc("est_xnc"); a.inc_zp(VS_TMP0 + 1)
    a.label("est_xnc")
    a.lda_zp(VS_TMP0 + 2); a.clc(); a.adc_imm(8); a.sta_zp(VS_TMP0 + 2)
    a.dex(); a.bne("est_loop")

    a.label("est_clr_rest")
    a.lda_imm(TAUNT_NUM_SPR); a.sec(); a.sbc_abs("ta_num_spr")
    a.beq("est_done")
    a.tax()
    a.label("est_clr_lp")
    a.st1(0x00); a.st2(0x00)
    a.st1(0x00); a.st2(0x00)
    a.st1(0x00); a.st2(0x00)
    a.st1(0x00); a.st2(0x00)
    a.dex(); a.bne("est_clr_lp")

    a.label("est_done")
    a.lda_zp(0xF7); a.sta_abs(0x0000)
    a.rts()

    # =======================================================================
    # clear_satb_taunt: Zeros Y words of the 12 subtitle SATB slots ($D0..$FC)
    # =======================================================================
    a.label("clear_satb_taunt")
    a.stz_abs("ta_satb_dirty")
    a.lda_imm(TAUNT_SATB_OFF); a.sta_zp(VS_TMP0)
    a.ldx_imm(TAUNT_NUM_SPR)
    a.label("cst_loop")
    a.st0(0x00)
    a.lda_zp(VS_TMP0); a.sta_abs(0x0002)
    a.lda_zp(0x5E);    a.sta_abs(0x0003)
    a.st0(0x02)
    a.st1(0x00); a.st2(0x00)
    a.lda_zp(VS_TMP0); a.clc(); a.adc_imm(4); a.sta_zp(VS_TMP0)
    a.dex(); a.bne("cst_loop")
    a.lda_zp(0xF7); a.sta_abs(0x0000)
    a.rts()

    # =======================================================================
    # activate_and_render_cue: ZP_PTR0 -> 8-byte cue record
    #   [start_ds, end_ds, flags, bw, l1_lo, l1_hi, l2_lo, l2_hi]
    # =======================================================================
    a.label("activate_and_render_cue")
    a.ldy_imm(1); a.lda_ind_y(ZP_PTR0); a.sta_abs("ta_end_ds")
    a.iny();      a.lda_ind_y(ZP_PTR0)
    a.pha()
    a.and_imm(0x01); a.sta_abs("ta_has_l2")
    a.pla()
    a.bmi("arc_enemy_pos")
    a.lda_abs(LOCAL_DATA_ORIGIN);     a.sta_abs("ta_satb_y")
    a.lda_abs(LOCAL_DATA_ORIGIN + 1); a.sta_abs("ta_anchor_x")
    a.lda_abs(LOCAL_DATA_ORIGIN + 2); a.sta_abs("ta_style")
    a.bra("arc_pos_ok")
    a.label("arc_enemy_pos")
    a.lda_abs(LOCAL_DATA_ORIGIN + 3); a.sta_abs("ta_satb_y")
    a.lda_abs(LOCAL_DATA_ORIGIN + 4); a.sta_abs("ta_anchor_x")
    a.lda_abs(LOCAL_DATA_ORIGIN + 5); a.sta_abs("ta_style")
    a.label("arc_pos_ok")
    a.iny();      a.lda_ind_y(ZP_PTR0); a.sta_abs("ta_bw")
    a.iny();      a.lda_ind_y(ZP_PTR0); a.sta_abs("ta_l1_ptr")
    a.iny();      a.lda_ind_y(ZP_PTR0); a.sta_abs(("ta_l1_ptr", 1))
    a.iny();      a.lda_ind_y(ZP_PTR0); a.sta_abs("ta_l2_ptr")
    a.iny();      a.lda_ind_y(ZP_PTR0); a.sta_abs(("ta_l2_ptr", 1))

    # Call render_bubble ($A000) in CD RAM Bank $51+$1D
    a.emit(0x43, 0x20); a.pha()
    a.lda_zp(0x51); a.clc(); a.adc_imm(0x1D); a.emit(0x53, 0x20)
    a.jsr(RAST_ORIGIN)
    a.pla(); a.emit(0x53, 0x20)

    a.lda_imm(1); a.sta_abs("ta_visible")
    a.rts()

    blob = a.link()
    assert len(blob) <= ENG_MAX_BYTES, f"Shared taunt runtime too big: {len(blob)} > {ENG_MAX_BYTES}"
    return blob, a.labels


def assemble_bubble_rasterizer(lang: str = "en") -> tuple[bytes, dict]:
    """Assembles Sector 44389 ($A000..$A7FF, <= 2,048 B): Toriyama 16x32 Bubble Rasterizer + 5x7 Font."""
    a = AsmTaunt(RAST_ORIGIN)

    # Entry point $A000
    a.label("render_bubble")

    # 1. Decode tail_id (0..8) & geometry
    a.lda_abs(TA_STYLE)
    a.and_imm(0x0F)
    a.sta_zp(ZP_TAIL_ID)

    # box_x0 = 8 if tail_id in (1, 2), else 0
    a.stz_zp(ZP_BOX_X0)
    a.cmp_imm(1); a.beq("rb_left_pad")
    a.cmp_imm(2); a.bne("rb_chk_rt")
    a.label("rb_left_pad")
    a.lda_imm(8); a.sta_zp(ZP_BOX_X0)
    a.bra("rb_has_side_w")

    a.label("rb_chk_rt")
    a.cmp_imm(3); a.beq("rb_has_side_w")
    a.cmp_imm(4); a.beq("rb_has_side_w")
    a.lda_imm(0)
    a.bra("rb_got_tw")
    a.label("rb_has_side_w")
    a.lda_imm(8)
    a.label("rb_got_tw")
    a.clc(); a.adc_abs(TA_BW)
    a.sta_zp(ZP_TMP)  # total_w

    # ta_num_spr = (total_w + 31) >> 5  (1..6 sprites of 32x32)
    a.clc(); a.adc_imm(31)
    a.lsr_a(); a.lsr_a(); a.lsr_a(); a.lsr_a(); a.lsr_a()
    a.sta_abs(TA_NUM_SPR)

    # 2. Compute screen_x (clamped safely to [2, 254 - total_w]) -> ta_satb_x = screen_x + 32
    a.lda_abs(TA_STYLE)
    a.bmi("rb_align_r")
    # align == 0 (left): screen_x = anchor_x - box_x0
    a.lda_abs(TA_ANCHOR_X)
    a.sec(); a.sbc_zp(ZP_BOX_X0)
    a.bcs("rb_chk_min_x")
    a.lda_imm(2)
    a.bra("rb_chk_max_x")
    a.label("rb_align_r")
    # align == 1 (right): screen_x = anchor_x + 1 - total_w
    a.lda_abs(TA_ANCHOR_X)
    a.clc(); a.adc_imm(1)
    a.bcs("rb_ar_hi")  # anchor_x == 255 -> 256 - total_w
    a.sec(); a.sbc_zp(ZP_TMP)
    a.bcs("rb_chk_min_x")
    a.lda_imm(2)
    a.bra("rb_chk_max_x")
    a.label("rb_ar_hi")
    a.lda_imm(0); a.sec(); a.sbc_zp(ZP_TMP)

    a.label("rb_chk_min_x")
    a.cmp_imm(2); a.bcs("rb_chk_max_x")
    a.lda_imm(2)
    a.label("rb_chk_max_x")
    a.sta_zp(ZP_CUR_X)  # temp screen_x
    a.lda_imm(254); a.sec(); a.sbc_zp(ZP_TMP)
    a.cmp_zp(ZP_CUR_X)
    a.bcs("rb_x_ok")
    a.sta_zp(ZP_CUR_X)
    a.label("rb_x_ok")
    a.lda_zp(ZP_CUR_X)
    a.clc(); a.adc_imm(32)
    a.sta_abs(TA_SATB_X_LO)
    a.lda_imm(0); a.adc_imm(0)
    a.sta_abs(TA_SATB_X_HI)

    # 3. bh / chamfer / body_y0 / total_h
    a.lda_abs(TA_HAS_L2)
    a.beq("rb_1line")
    a.lda_imm(25); a.sta_zp(ZP_BH)
    a.lda_imm(6);  a.sta_zp(ZP_CHAMFER)
    a.bra("rb_vh")
    a.label("rb_1line")
    a.lda_imm(19); a.sta_zp(ZP_BH)
    a.lda_imm(5);  a.sta_zp(ZP_CHAMFER)

    a.label("rb_vh")
    a.stz_zp(ZP_BODY_Y0)
    a.lda_zp(ZP_BH); a.sta_zp(ZP_TOTAL_H)
    a.lda_zp(ZP_TAIL_ID)
    a.cmp_imm(5); a.bcc("rb_v_done")
    # Vertical tail (5..8): total_h += 6
    a.lda_zp(ZP_TOTAL_H); a.clc(); a.adc_imm(6); a.sta_zp(ZP_TOTAL_H)
    a.lda_zp(ZP_TAIL_ID)
    a.cmp_imm(7); a.bcc("rb_v_anchor")
    # top_left / top_right (7, 8): shift SATB_Y up by 6, body_y0 = 6
    a.lda_imm(6); a.sta_zp(ZP_BODY_Y0)
    a.lda_abs(TA_SATB_Y); a.sec(); a.sbc_imm(6); a.sta_abs(TA_SATB_Y)

    a.label("rb_v_anchor")
    # Compute ZP_V_ANCHOR inside sprite strip:
    # if tail_id in (5, 7) (*_left): anchor = box_x0 + chamfer + 14 (clamped <= box_x0 + bw - 1 - chamfer - 6)
    # if tail_id in (6, 8) (*_right): anchor = box_x0 + bw - 1 - chamfer - 14 (clamped >= box_x0 + chamfer + 2)
    a.lda_zp(ZP_TAIL_ID)
    a.cmp_imm(5); a.beq("rb_va_l")
    a.cmp_imm(7); a.beq("rb_va_l")
    # right-pointing vertical tail
    a.lda_zp(ZP_BOX_X0); a.clc(); a.adc_abs(TA_BW)
    a.sec(); a.sbc_imm(15)
    a.sec(); a.sbc_zp(ZP_CHAMFER)
    a.sta_zp(ZP_V_ANCHOR)
    a.lda_zp(ZP_BOX_X0); a.clc(); a.adc_zp(ZP_CHAMFER); a.clc(); a.adc_imm(2)
    a.cmp_zp(ZP_V_ANCHOR); a.bcc("rb_v_done")
    a.sta_zp(ZP_V_ANCHOR)
    a.bra("rb_v_done")
    a.label("rb_va_l")
    a.lda_zp(ZP_BOX_X0); a.clc(); a.adc_zp(ZP_CHAMFER); a.clc(); a.adc_imm(14)
    a.sta_zp(ZP_V_ANCHOR)
    a.lda_zp(ZP_BOX_X0); a.clc(); a.adc_abs(TA_BW)
    a.sec(); a.sbc_imm(7); a.sec(); a.sbc_zp(ZP_CHAMFER)
    a.cmp_zp(ZP_V_ANCHOR); a.bcs("rb_v_done")
    a.sta_zp(ZP_V_ANCHOR)

    a.label("rb_v_done")

    # 4. Clear ta_num_spr * 256 words (= ta_num_spr * 64 bursts of 4 words) at BUBBLE_VRAM_SPR ($5800)
    a.lda_imm(BUBBLE_VRAM_SPR & 0xFF); a.sta_zp(ZP_PTR1)
    a.lda_imm(BUBBLE_VRAM_SPR >> 8);   a.sta_zp(ZP_PTR1 + 1)
    a.ldx_abs(TA_NUM_SPR)
    a.label("clr_spr_outer")
    a.ldy_imm(64)
    a.label("clr_spr_lp")
    a.jsr("vram_open_ptr1")
    a.st1(0x00); a.st2(0x00)
    a.st1(0x00); a.st2(0x00)
    a.st1(0x00); a.st2(0x00)
    a.st1(0x00); a.st2(0x00)
    a.lda_imm(0x04); a.jsr("vram_close_adv_a")
    a.dey(); a.bne("clr_spr_lp")
    a.dex(); a.bne("clr_spr_outer")

    # 5. Row-by-row raster loop: dy = 0 .. total_h - 1
    a.stz_zp(ZP_DY)
    a.label("rb_row_loop")
    a.ldx_imm(TAUNT_ROW_BYTES)
    a.label("rb_clr_buf")
    a.stz_abs_x("buf_p0_m1")
    a.stz_abs_x("buf_p1_m1")
    a.dex(); a.bne("rb_clr_buf")

    # Check if dy is inside body [body_y0 .. body_y0 + bh - 1]
    a.lda_imm(0xFF); a.sta_zp(ZP_DY_B)
    a.lda_zp(ZP_DY); a.sec(); a.sbc_zp(ZP_BODY_Y0)
    a.bcs("rb_ge_y0")
    a.jmp("rb_after_body")
    a.label("rb_ge_y0")
    a.cmp_zp(ZP_BH)
    a.bcc("rb_in_body")
    a.jmp("rb_after_body")
    a.label("rb_in_body")
    a.sta_zp(ZP_DY_B)

    # inset = max(0, chamfer - dy_b, chamfer - (bh - 1 - dy_b))
    a.stz_zp(ZP_TMP)
    a.lda_zp(ZP_CHAMFER); a.sec(); a.sbc_zp(ZP_DY_B)
    a.bcc("rb_ins_bot")
    a.sta_zp(ZP_TMP)
    a.label("rb_ins_bot")
    a.lda_zp(ZP_BH); a.sec(); a.sbc_imm(1); a.sec(); a.sbc_zp(ZP_DY_B)
    a.sta_abs("tmp_val")
    a.lda_zp(ZP_CHAMFER); a.sec(); a.sbc_abs("tmp_val")
    a.bcc("rb_ins_ok")
    a.cmp_zp(ZP_TMP); a.bcc("rb_ins_ok")
    a.sta_zp(ZP_TMP)
    a.label("rb_ins_ok")

    # x_start = box_x0 + inset, x_end = box_x0 + bw - 1 - inset
    a.lda_zp(ZP_BOX_X0); a.clc(); a.adc_zp(ZP_TMP); a.sta_abs("span_x0")
    a.lda_zp(ZP_BOX_X0); a.clc(); a.adc_abs(TA_BW); a.sec(); a.sbc_imm(1)
    a.sec(); a.sbc_zp(ZP_TMP); a.sta_abs("span_x1")

    # Fast byte-level white interior fill (buf_p1) from span_x0 to span_x1 (b0 < b1 guaranteed since bw >= 31)
    a.lda_abs("span_x0"); a.and_imm(0x07); a.tay()
    a.lda_abs("span_x0"); a.lsr_a(); a.lsr_a(); a.lsr_a(); a.tax()
    a.lda_abs_y("left_fill_tbl"); a.ora_abs_x("buf_p1"); a.sta_abs_x("buf_p1")
    a.stx_abs("tmp_val")  # b0
    a.lda_abs("span_x1"); a.and_imm(0x07); a.tay()
    a.lda_abs("span_x1"); a.lsr_a(); a.lsr_a(); a.lsr_a(); a.tax()
    a.lda_abs_y("right_fill_tbl"); a.ora_abs_x("buf_p1"); a.sta_abs_x("buf_p1")
    a.dex()
    a.label("rb_fill_mid")
    a.txa(); a.cmp_abs("tmp_val"); a.beq("rb_fill_p1_done")
    a.lda_imm(0xFF); a.sta_abs_x("buf_p1")
    a.dex(); a.bra("rb_fill_mid")
    a.label("rb_fill_p1_done")

    # Outline (buf_p0): full span if dy_b == 0 or dy_b == bh - 1, else endpoints only
    a.lda_zp(ZP_DY_B); a.beq("rb_full_p0")
    a.lda_zp(ZP_BH); a.sec(); a.sbc_imm(1); a.cmp_zp(ZP_DY_B); a.beq("rb_full_p0")
    a.lda_abs("span_x0"); a.jsr("set_px_p0")
    a.lda_abs("span_x1"); a.jsr("set_px_p0")
    a.bra("rb_after_body")

    a.label("rb_full_p0")
    a.ldx_abs("span_x0")
    a.label("rb_fp0_lp")
    a.phx(); a.txa(); a.jsr("set_px_p0"); a.plx()
    a.txa(); a.cmp_abs("span_x1")
    a.beq("rb_after_body")
    a.inx(); a.bra("rb_fp0_lp")

    a.label("rb_after_body")

    # 6. Tail overlay
    a.lda_zp(ZP_TAIL_ID)
    a.bne("rb_has_tail")
    a.jmp("rb_text")
    a.label("rb_has_tail")
    a.cmp_imm(5)
    a.bcc("rb_side_tail")
    a.jmp("rb_vert_tail")

    # --- Side tails (1=left_down, 2=left_up, 3=right_down, 4=right_up) ---
    a.label("rb_side_tail")
    a.lda_zp(ZP_DY_B); a.cmp_imm(0xFF); a.bne("rb_st_inbody")
    a.jmp("rb_text")
    a.label("rb_st_inbody")
    # ty = bh - chamfer - 5 if down (1, 3), else chamfer (2, 4)
    a.lda_zp(ZP_TAIL_ID); a.and_imm(0x01); a.beq("rb_st_up")
    a.lda_zp(ZP_BH); a.sec(); a.sbc_zp(ZP_CHAMFER); a.sec(); a.sbc_imm(5)
    a.sta_zp(ZP_TMP)  # ty
    a.lda_zp(ZP_DY_B); a.sec(); a.sbc_zp(ZP_TMP)
    a.bra("rb_st_chk_r")
    a.label("rb_st_up")
    a.lda_zp(ZP_CHAMFER); a.sta_zp(ZP_TMP)
    a.lda_zp(ZP_TMP); a.clc(); a.adc_imm(4); a.sec(); a.sbc_zp(ZP_DY_B)

    a.label("rb_st_chk_r")
    # Check 0 <= r <= 4
    a.bcs("rb_st_r_pos")
    a.jmp("rb_text")
    a.label("rb_st_r_pos")
    a.cmp_imm(5); a.bcc("rb_st_r_ok")
    a.jmp("rb_text")
    a.label("rb_st_r_ok")
    a.tay()  # Y = r (0..4)

    a.lda_zp(ZP_TAIL_ID); a.cmp_imm(3); a.bcs("rb_st_right")
    # Left tail (edge_x = 8): apply side_left_p0/p1 BEFORE clr_px_p0/set_px_p1 (which clobber Y!)
    a.lda_abs_y("side_left_p0"); a.ora_abs("buf_p0"); a.sta_abs("buf_p0")
    a.lda_abs_y("side_left_p1"); a.ora_abs("buf_p1"); a.sta_abs("buf_p1")
    a.cpy_imm(0); a.beq("rb_stl_done")
    a.cpy_imm(4); a.beq("rb_stl_done")
    a.lda_imm(8); a.jsr("clr_px_p0")
    a.lda_imm(8); a.jsr("set_px_p1")
    a.label("rb_stl_done")
    a.jmp("rb_text")

    a.label("rb_st_right")
    # Right tail: edge_x = bw - 1 (since box_x0 = 0), sx = +1
    a.lda_abs(TA_BW); a.sec(); a.sbc_imm(1); a.sta_abs("tmp_base_x")
    a.lda_imm(1); a.sta_abs("tmp_dir")
    a.lda_abs_y("side_p0_bits"); a.sta_abs("tmp_p0m")
    a.lda_abs_y("side_p1_bits"); a.sta_abs("tmp_p1m")
    a.cpy_imm(0); a.beq("rb_str_apply")
    a.cpy_imm(4); a.beq("rb_str_apply")
    a.lda_abs("tmp_base_x"); a.jsr("clr_px_p0")
    a.lda_abs("tmp_base_x"); a.jsr("set_px_p1")
    a.label("rb_str_apply")
    a.jsr("apply_8px_mask")
    a.jmp("rb_text")

    # --- Vertical tails (5=bottom_left, 6=bottom_right, 7=top_left, 8=top_right) ---
    a.label("rb_vert_tail")
    a.lda_zp(ZP_TAIL_ID); a.cmp_imm(7); a.bcs("rb_vt_top")
    # Bottom tail: edge_y = bh - 1, off_y = dy - (bh - 1)
    a.lda_zp(ZP_BH); a.sec(); a.sbc_imm(1); a.sta_zp(ZP_TMP)
    a.lda_zp(ZP_DY); a.sec(); a.sbc_zp(ZP_TMP)
    a.bra("rb_vt_chk")
    a.label("rb_vt_top")
    # Top tail: edge_y = 6, off_y = 6 - dy
    a.lda_imm(6); a.sec(); a.sbc_zp(ZP_DY)

    a.label("rb_vt_chk")
    a.bcs("rb_vt_pos")
    a.jmp("rb_text")
    a.label("rb_vt_pos")
    a.cmp_imm(7); a.bcc("rb_vt_ok")
    a.jmp("rb_text")
    a.label("rb_vt_ok")
    a.tay()  # Y = off_y (0..6)
    a.lda_zp(ZP_V_ANCHOR); a.sta_abs("tmp_base_x")
    # sx = +1 if tail_id in (6, 8) else -1
    a.lda_zp(ZP_TAIL_ID); a.and_imm(0x01); a.bne("rb_vt_left")
    a.lda_imm(1); a.bra("rb_vt_dir_ok")
    a.label("rb_vt_left")
    a.lda_imm(0xFF)
    a.label("rb_vt_dir_ok")
    a.sta_abs("tmp_dir")
    a.cpy_imm(0); a.bne("rb_vt_normal")
    # off_y == 0: open 5px white gap on border (clear p0, set p1 for off_x = 0..4)
    a.ldx_imm(5)
    a.lda_abs("tmp_base_x"); a.sta_zp(ZP_TMP)
    a.label("rb_vt_open_lp")
    a.phx()
    a.lda_zp(ZP_TMP); a.jsr("clr_px_p0")
    a.lda_zp(ZP_TMP); a.jsr("set_px_p1")
    a.plx()
    a.lda_zp(ZP_TMP); a.clc(); a.adc_abs("tmp_dir"); a.sta_zp(ZP_TMP)
    a.dex(); a.bne("rb_vt_open_lp")
    a.bra("rb_text")

    a.label("rb_vt_normal")
    a.lda_abs_y("vert_p0_bits"); a.sta_abs("tmp_p0m")
    a.lda_abs_y("vert_p1_bits"); a.sta_abs("tmp_p1m")
    a.jsr("apply_8px_mask")

    # 7. Text rasterization into buf_p0
    a.label("rb_text")
    a.lda_zp(ZP_DY_B); a.cmp_imm(0xFF); a.beq("rb_upload")
    # l1_dy = 5 if has_l2 else 6
    a.lda_imm(6)
    a.ldx_abs(TA_HAS_L2); a.beq("rb_chk_l1")
    a.lda_imm(5)
    a.label("rb_chk_l1")
    a.sta_zp(ZP_TMP)
    a.lda_zp(ZP_DY_B); a.sec(); a.sbc_zp(ZP_TMP)
    a.bcc("rb_chk_l2")
    a.cmp_imm(7); a.bcs("rb_chk_l2")
    a.sta_zp(ZP_ROW_IDX)
    a.lda_abs(TA_L1_PTR);     a.sta_zp(ZP_PTR0)
    a.lda_abs(TA_L1_PTR + 1); a.sta_zp(ZP_PTR0 + 1)
    a.jsr("raster_text_row")

    a.label("rb_chk_l2")
    a.lda_abs(TA_HAS_L2); a.beq("rb_upload")
    a.lda_zp(ZP_DY_B); a.sec(); a.sbc_imm(13)
    a.bcc("rb_upload")
    a.cmp_imm(7); a.bcs("rb_upload")
    a.sta_zp(ZP_ROW_IDX)
    a.lda_abs(TA_L2_PTR);     a.sta_zp(ZP_PTR0)
    a.lda_abs(TA_L2_PTR + 1); a.sta_zp(ZP_PTR0 + 1)
    a.jsr("raster_text_row")

    # 8. Upload buf_p0 & buf_p1 to VRAM (32x32 CGX=1/CGY=1 layout: dy<16 -> dy, dy>=16 -> (dy-16)+$80,
    #    left 16px at +$00, right 16px at +$40, stride $100 words per 32x32 sprite)
    a.label("rb_upload")
    a.lda_zp(ZP_DY)
    a.cmp_imm(16); a.bcc("rb_up_top")
    a.clc(); a.adc_imm(0x70)  # (dy - 16) + $80 = dy + $70
    a.label("rb_up_top")
    a.sta_zp(ZP_TMP)  # vram_row_off

    # Plane 0
    a.lda_imm(BUBBLE_VRAM_SPR & 0xFF); a.clc(); a.adc_zp(ZP_TMP); a.sta_zp(ZP_PTR1)
    a.lda_imm(BUBBLE_VRAM_SPR >> 8);   a.adc_imm(0x00);            a.sta_zp(ZP_PTR1 + 1)
    a.clx()
    a.ldy_abs(TA_NUM_SPR)
    a.label("rb_up_p0")
    a.jsr("vram_open_ptr1")
    a.lda_abs_x("buf_p0_p1"); a.sta_abs(0x0002)
    a.lda_abs_x("buf_p0");    a.sta_abs(0x0003)
    a.lda_imm(0x40); a.jsr("vram_close_adv_a")
    a.jsr("vram_open_ptr1")
    a.lda_abs_x(("buf_p0_p1", 2)); a.sta_abs(0x0002)
    a.lda_abs_x(("buf_p0", 2));    a.sta_abs(0x0003)
    a.lda_imm(0xC0); a.jsr("vram_close_adv_a")
    a.inx(); a.inx(); a.inx(); a.inx()
    a.dey(); a.bne("rb_up_p0")

    # Plane 1 (+16 words)
    a.lda_imm(BUBBLE_VRAM_SPR & 0xFF); a.clc(); a.adc_zp(ZP_TMP); a.clc(); a.adc_imm(16); a.sta_zp(ZP_PTR1)
    a.lda_imm(BUBBLE_VRAM_SPR >> 8);   a.adc_imm(0x00);            a.sta_zp(ZP_PTR1 + 1)
    a.clx()
    a.ldy_abs(TA_NUM_SPR)
    a.label("rb_up_p1")
    a.jsr("vram_open_ptr1")
    a.lda_abs_x("buf_p1_p1"); a.sta_abs(0x0002)
    a.lda_abs_x("buf_p1");    a.sta_abs(0x0003)
    a.lda_imm(0x40); a.jsr("vram_close_adv_a")
    a.jsr("vram_open_ptr1")
    a.lda_abs_x(("buf_p1_p1", 2)); a.sta_abs(0x0002)
    a.lda_abs_x(("buf_p1", 2));    a.sta_abs(0x0003)
    a.lda_imm(0xC0); a.jsr("vram_close_adv_a")
    a.inx(); a.inx(); a.inx(); a.inx()
    a.dey(); a.bne("rb_up_p1")

    a.inc_zp(ZP_DY)
    a.lda_zp(ZP_DY); a.cmp_zp(ZP_TOTAL_H)
    a.beq("rb_done")
    a.jmp("rb_row_loop")
    a.label("rb_done")
    a.rts()

    # --- Helpers ---
    a.label("vram_open_ptr1")
    a.sei()
    a.st0(0x00)
    a.lda_zp(ZP_PTR1);     a.sta_abs(0x0002)
    a.lda_zp(ZP_PTR1 + 1); a.sta_abs(0x0003)
    a.st0(0x02)
    a.rts()

    a.label("vram_close_adv_a")
    a.clc(); a.adc_zp(ZP_PTR1); a.sta_zp(ZP_PTR1)
    a.bcc("vca_nc"); a.inc_zp(ZP_PTR1 + 1)
    a.label("vca_nc")
    a.lda_zp(0xF7); a.sta_abs(0x0000)
    a.cli()
    a.rts()

    # set_px_p0 / set_px_p1 / clr_px_p0: input A = pixel x (0..191), preserves X/Y? (clobbers A, X, Y)
    a.label("set_px_p0")
    a.pha(); a.and_imm(0x07); a.tay()
    a.pla(); a.lsr_a(); a.lsr_a(); a.lsr_a(); a.tax()
    a.lda_abs_y("bit_mask_tbl"); a.ora_abs_x("buf_p0"); a.sta_abs_x("buf_p0")
    a.rts()

    a.label("set_px_p1")
    a.pha(); a.and_imm(0x07); a.tay()
    a.pla(); a.lsr_a(); a.lsr_a(); a.lsr_a(); a.tax()
    a.lda_abs_y("bit_mask_tbl"); a.ora_abs_x("buf_p1"); a.sta_abs_x("buf_p1")
    a.rts()

    a.label("clr_px_p0")
    a.pha(); a.and_imm(0x07); a.tay()
    a.pla(); a.lsr_a(); a.lsr_a(); a.lsr_a(); a.tax()
    a.lda_abs_y("bit_mask_tbl"); a.sta_abs("tmp_val")
    a.lda_abs_x("buf_p0"); a.ora_abs("tmp_val"); a.sec(); a.sbc_abs("tmp_val"); a.sta_abs_x("buf_p0")
    a.rts()

    # apply_8px_mask: applies bits 0..7 of tmp_p0m / tmp_p1m at tmp_base_x + tmp_dir * (0..7)
    a.label("apply_8px_mask")
    a.lda_abs("tmp_base_x"); a.sta_abs("tmp_cur_x")
    a.lda_imm(8); a.sta_abs("tmp_cnt")
    a.label("a8_lp")
    a.lda_abs("tmp_p0m"); a.lsr_a(); a.sta_abs("tmp_p0m"); a.bcc("a8_chk_p1")
    a.lda_abs("tmp_cur_x"); a.jsr("set_px_p0")
    a.label("a8_chk_p1")
    a.lda_abs("tmp_p1m"); a.lsr_a(); a.sta_abs("tmp_p1m"); a.bcc("a8_next")
    a.lda_abs("tmp_cur_x"); a.jsr("set_px_p1")
    a.label("a8_next")
    a.lda_abs("tmp_cur_x"); a.clc(); a.adc_abs("tmp_dir"); a.sta_abs("tmp_cur_x")
    a.dec_abs("tmp_cnt"); a.bne("a8_lp")
    a.rts()

    # raster_text_row: draws ZP_PTR0 string at row ZP_ROW_IDX into buf_p0 with +ZP_BOX_X0
    a.label("raster_text_row")
    a.cly(); a.lda_ind_y(ZP_PTR0); a.clc(); a.adc_zp(ZP_BOX_X0); a.sta_zp(ZP_CUR_X)
    a.lda_imm(0x01); a.sta_zp(ZP_STR_IDX)
    a.label("draw_char_loop")
    a.ldy_zp(ZP_STR_IDX); a.lda_ind_y(ZP_PTR0); a.cmp_imm(0xFF); a.beq("rtr_done")
    a.jsr("draw_glyph_a")
    a.inc_zp(ZP_STR_IDX); a.bra("draw_char_loop")
    a.label("rtr_done")
    a.rts()

    a.label("draw_glyph_a")
    a.cmp_imm(0x00)
    a.bne("dg_nonspace")
    a.lda_zp(ZP_CUR_X); a.clc(); a.adc_imm(3); a.sta_zp(ZP_CUR_X)
    a.rts()

    a.label("dg_nonspace")
    a.jsr("glyph_ptr_a")
    a.cly(); a.lda_ind_y(ZP_PTR1); a.and_imm(0x07); a.sta_zp(ZP_G_WIDTH)
    a.ldy_zp(ZP_ROW_IDX); a.lda_ind_y(ZP_PTR1); a.and_imm(0xF8); a.beq("dg_adv_x")
    a.sta_zp(ZP_HI_BITS); a.stz_zp(ZP_LO_BITS)
    a.lda_zp(ZP_CUR_X); a.and_imm(0x07); a.tax(); a.beq("no_shift")
    a.label("sh_loop")
    a.lsr_zp(ZP_HI_BITS); a.ror_zp(ZP_LO_BITS); a.dex(); a.bne("sh_loop")
    a.label("no_shift")
    a.lda_zp(ZP_CUR_X); a.lsr_a(); a.lsr_a(); a.lsr_a(); a.tax()
    a.lda_zp(ZP_HI_BITS); a.ora_abs_x("buf_p0"); a.sta_abs_x("buf_p0")
    a.lda_zp(ZP_LO_BITS); a.beq("dg_adv_x")
    a.inx(); a.cpx_imm(TAUNT_ROW_BYTES); a.bcs("dg_adv_x")
    a.ora_abs_x("buf_p0"); a.sta_abs_x("buf_p0")

    a.label("dg_adv_x")
    a.lda_zp(ZP_CUR_X); a.sec(); a.adc_zp(ZP_G_WIDTH); a.sta_zp(ZP_CUR_X)
    a.rts()

    a.label("glyph_ptr_a")
    a.sta_zp(ZP_PTR1); a.sta_zp(ZP_G_WIDTH); a.stz_zp(ZP_PTR1 + 1)
    a.asl_zp(ZP_PTR1); a.emit(0x26, ZP_PTR1 + 1)
    a.asl_zp(ZP_PTR1); a.emit(0x26, ZP_PTR1 + 1)
    a.asl_zp(ZP_PTR1); a.emit(0x26, ZP_PTR1 + 1)
    a.lda_zp(ZP_PTR1); a.sec(); a.sbc_zp(ZP_G_WIDTH); a.sta_zp(ZP_PTR1)
    a.bcs("m7_nc"); a.dec_zp(ZP_PTR1 + 1)
    a.label("m7_nc")
    a.lda_zp(ZP_PTR1); a.clc(); a.adc_imm(("lo", "font_table")); a.sta_zp(ZP_PTR1)
    a.lda_zp(ZP_PTR1 + 1); a.adc_imm(("hi", "font_table")); a.sta_zp(ZP_PTR1 + 1)
    a.rts()

    # --- Tables ---
    a.label("bit_mask_tbl")
    a.emit(0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01)
    a.label("left_fill_tbl")
    a.emit(0xFF, 0x7F, 0x3F, 0x1F, 0x0F, 0x07, 0x03, 0x01)
    a.label("right_fill_tbl")
    a.emit(0x80, 0xC0, 0xE0, 0xF0, 0xF8, 0xFC, 0xFE, 0xFF)

    # Left side tail byte 0 (x=0..7 corresponds to off_x=8..1 -> bit 7..0)
    a.label("side_left_p0")
    a.emit(0x03, 0x0C, 0x30, 0xC0, 0xFF)
    a.label("side_left_p1")
    a.emit(0x00, 0x03, 0x0F, 0x3F, 0x00)

    # Right side tail (bit k = off_x k, starting at off_x = 0..7)
    # Wait: for right tail, off_x=0 is the border (already open in r=1..3, or black in r=0,4).
    # r=0: off_x=1,2 B (0x06); r=1: 1,2 W (0x06), 3,4 B (0x18); r=2: 1..4 W (0x1E), 5,6 B (0x60);
    # r=3: 1..6 W (0x7E), 7,8 B (handled by 0x80 + note off_x=8? Wait: 7..8 -> off_x=7 is bit 7 = 0x80! off_x=8 is 1px beyond 8px, so let's make r=3 1..5 W (0x3E), 6..7 B (0xC0) OR keep 7px sleek beak!)
    # Let's check: off_x=0..7 fits in 8 bits cleanly:
    # r=0: (1,2) B -> 0x06
    # r=1: (1,2) W -> 0x06; (3,4) B -> 0x18
    # r=2: (1..4) W -> 0x1E; (5,6) B -> 0x60
    # r=3: (1..5) W -> 0x3E; (6,7) B -> 0xC0
    # r=4: (0..6) B -> 0x7F
    a.label("side_p0_bits")
    a.emit(0x06, 0x18, 0x60, 0xC0, 0x7F)
    a.label("side_p1_bits")
    a.emit(0x00, 0x06, 0x1E, 0x3E, 0x00)

    # Vertical tail (off_y = 0..6, bit k = off_x k for 0..6)
    a.label("vert_p0_bits")
    a.emit(0x00, 0x21, 0x22, 0x44, 0x48, 0x50, 0x60)
    a.label("vert_p1_bits")
    a.emit(0x1F, 0x1E, 0x1C, 0x38, 0x30, 0x20, 0x00)

    _, font_bytes = subtitle_engine.build_font_table(subtitle_engine.get_font_chars_order(lang))
    a.label("font_table")
    a.emit(*font_bytes)

    # Scratch variables & row buffers placed in Bank $51+$1D @ $A800..$A83A (free gap before $AC00)
    a.labels["span_x0"]    = 0xA800
    a.labels["span_x1"]    = 0xA801
    a.labels["tmp_val"]    = 0xA802
    a.labels["tmp_base_x"] = 0xA803
    a.labels["tmp_cur_x"]  = 0xA804
    a.labels["tmp_dir"]    = 0xA805
    a.labels["tmp_p0m"]    = 0xA806
    a.labels["tmp_p1m"]    = 0xA807
    a.labels["tmp_cnt"]    = 0xA808
    a.labels["buf_p0_m1"]  = 0xA809
    a.labels["buf_p0"]     = 0xA80A
    a.labels["buf_p0_p1"]  = 0xA80B
    a.labels["buf_p1_m1"]  = 0xA80A + TAUNT_ROW_BYTES
    a.labels["buf_p1"]     = 0xA80B + TAUNT_ROW_BYTES
    a.labels["buf_p1_p1"]  = 0xA80C + TAUNT_ROW_BYTES

    blob = a.link()
    assert len(blob) <= RAST_MAX_BYTES - 2, f"Bubble rasterizer too big (needs 2B cache sig): {len(blob)} > {RAST_MAX_BYTES - 2}"
    return blob, a.labels


def resolve_pack_coords(pack_info: dict, side: str) -> tuple[int, int, int, int]:
    """
    Returns (satb_y, anchor_x, style_byte, max_bw) for 'player' or 'enemy'.
    Supports both the bubble schema (anchor_x, satb_y, align, tail) and legacy satb_x.
    """
    sub = pack_info.get(side, {})
    sy = int(sub["satb_y"] if "satb_y" in sub else pack_info["satb_y"])
    if "anchor_x" in sub:
        anchor_x = int(sub["anchor_x"])
    elif "anchor_x" in pack_info:
        anchor_x = int(pack_info["anchor_x"])
    else:
        sx = int(sub.get("satb_x", pack_info.get("satb_x", TAUNT_SATB_X0)))
        anchor_x = max(0, min(255, sx - 32))
    align = sub.get("align", pack_info.get("align", "left"))
    assert align in ("left", "right"), f"Invalid {side} align={align!r}"
    tail = sub.get("tail", pack_info.get("tail", "none"))
    assert tail in TAIL_TO_ID, f"Invalid {side} tail={tail!r}"
    style = (0x80 if align == "right" else 0x00) | TAIL_TO_ID[tail]
    max_bw = int(sub.get("max_bw", pack_info.get("max_bw", 184)))
    assert 64 <= sy <= 235, f"Invalid {side} satb_y={sy}"
    assert 0 <= anchor_x <= 255, f"Invalid {side} anchor_x={anchor_x}"
    assert 40 <= max_bw <= 184, f"Invalid {side} max_bw={max_bw}"
    return sy, anchor_x, style, max_bw


def compute_expected_satb_xy(
    satb_y: int, anchor_x: int, style: int, bw: int
) -> tuple[int, int, int]:
    """Mirrors render_bubble's exact X/Y/num_spr computation for VM verification."""
    tail_id = style & 0x0F
    align_r = bool(style & 0x80)
    box_x0 = 8 if tail_id in (1, 2) else 0
    tail_w = 8 if tail_id in (1, 2, 3, 4) else 0
    total_w = bw + tail_w
    num_spr = (total_w + 31) >> 5
    if align_r:
        sx = anchor_x + 1 - total_w
    else:
        sx = anchor_x - box_x0
    sx = max(2, min(sx, 254 - total_w))
    sy = (satb_y - 6) if tail_id in (7, 8) else satb_y
    return sx + 32, sy, num_spr


def build_module_local_blob(
    battle_data: dict | None,
    pack_id: str | None,
    orig_main_addr: int = 0x823C,
    enemy_off: int = 4,
    slot_aliases: dict[int, int] | None = None,
    lang: str = "en",
) -> tuple[bytes, dict]:
    """
    Builds the per-module trampoline ($9280..$931F) + local cue data ($9320..$97FF).
    When battle_data is None, builds a lightweight passthrough table (16 zero pointers)
    so unsubtitled modules work cleanly inside the Battle Taunts Test Menu.
    Passes A = (cur_bank << 1) | cur_clip into ENG_ORIGIN ($9800) upon CD_READ success.
    """
    if battle_data is not None:
        assert pack_id is not None
        pack_info = battle_data["packs"][pack_id]
        p_satb_y, p_anchor_x, p_style, p_max_bw = resolve_pack_coords(pack_info, "player")
        e_satb_y, e_anchor_x, e_style, e_max_bw = resolve_pack_coords(pack_info, "enemy")
    else:
        p_satb_y = e_satb_y = 224
        p_anchor_x = e_anchor_x = 32
        p_style = e_style = 0
        p_max_bw = e_max_bw = 184

    a = subtitle_engine.Asm6280(TRAMP_ORIGIN)

    # --- $9280: hook_ad_trans (A = RNG bank 0..7) ---
    a.label("hook_ad_trans")
    a.ldx_abs(TH_MODE)
    a.cpx_imm(3)
    a.bne("hat_keep")
    a.lda_abs(TH_TAUNT_BANK)
    a.label("hat_keep")
    a.sta_abs("cur_bank")
    a.jmp(0x4758)

    # --- hook_ad_play (A = RNG clip 0..1, Y = 0) ---
    a.label("hook_ad_play")
    a.phy()
    a.ldx_abs(TH_MODE)
    a.cpx_imm(3)
    a.bne("hap_keep")
    a.lda_abs(TH_TAUNT_CLIP)
    a.label("hap_keep")
    a.sta_abs("cur_clip")
    a.pha()

    rel_eng = TAUNT_ENG_ABS_SEC - CD_BASE_OFFSET
    a.lda_imm(5); a.pha()
    a.label("cd_retry")
    a.lda_imm(ENG_MAX_BYTES & 0xFF); a.sta_zp(0xF8)
    a.lda_imm(ENG_MAX_BYTES >> 8);   a.sta_zp(0xF9)
    a.lda_imm(ENG_ORIGIN & 0xFF);    a.sta_zp(0xFA)
    a.lda_imm(ENG_ORIGIN >> 8);      a.sta_zp(0xFB)
    a.lda_imm((rel_eng >> 16) & 0xFF); a.sta_zp(0xFC)
    a.lda_imm((rel_eng >> 8) & 0xFF);  a.sta_zp(0xFD)
    a.lda_imm(rel_eng & 0xFF);         a.sta_zp(0xFE)
    a.stz_zp(0xFF)
    a.jsr(0xE009)  # CD_READ
    a.cmp_imm(0x00)
    a.beq("cd_ok")
    a.pla()
    a.sec(); a.sbc_imm(0x01)
    a.beq("cd_fail")
    a.pha()
    a.bra("cd_retry")

    a.label("cd_fail")
    a.lda_imm(0xFF)
    a.sta_abs("cur_bank")
    a.pla()
    a.ply()
    a.jmp(0x4896)

    a.label("cd_ok")
    a.pla()  # retry counter
    a.pla()  # clip_idx
    a.ply()
    a.lda_abs("cur_bank")
    a.asl_a()
    a.ora_abs("cur_clip")
    a.jmp(ENG_ORIGIN)      # taunt_init(A = cur_bank*2 + cur_clip) -> calls AD_PLAY after CD_READs, RTS to $8048!

    # --- hook_vsync_pre (replaces JSR $823C / $8244 at $8063) ---
    a.label("hook_vsync_pre")
    a.lda_abs("cur_bank")
    a.bmi("hvp_orig")
    a.jsr(ENG_ORIGIN + 6)  # taunt_pre
    a.label("hvp_orig")
    a.jmp(orig_main_addr)

    # --- hook_vsync_jmp (replaces JMP $40F1 at $8066) ---
    a.label("hook_vsync_jmp")
    a.lda_abs("cur_bank")
    a.bmi("hv_orig")
    a.jmp(ENG_ORIGIN + 3)  # taunt_vsync
    a.label("hv_orig")
    a.jmp(0x40F1)

    a.label("cur_bank"); a.emit(0xFF)
    a.label("cur_clip"); a.emit(0x00)

    tramp_end = a.pc
    assert tramp_end <= LOCAL_DATA_ORIGIN, f"Trampoline overflow: ${tramp_end:04X} > ${LOCAL_DATA_ORIGIN:04X}"
    if tramp_end < LOCAL_DATA_ORIGIN:
        a.emit(*([0x00] * (LOCAL_DATA_ORIGIN - tramp_end)))

    assert a.pc == LOCAL_DATA_ORIGIN
    a.label("local_data")
    a.emit(p_satb_y, p_anchor_x, p_style, e_satb_y, e_anchor_x, e_style, enemy_off * 2)

    if battle_data is None:
        for _ in range(16):
            a.emit_word(0x0000)
    else:
        clip_map = {(cl["bank"], cl["clip"]): cl for cl in battle_data["clips"]}
        aliases = slot_aliases if slot_aliases is not None else {2: 1, 6: 5}
        num_slots = enemy_off * 2

        for slot in range(8):
            if slot < num_slots:
                eff_slot = aliases.get(slot, slot)
                for c in range(2):
                    if (eff_slot, c) in clip_map:
                        a.emit_word(f"clip_{eff_slot}_{c}")
                    else:
                        a.emit_word(0x0000)
            else:
                a.emit_word(0x0000)
                a.emit_word(0x0000)

        # Deduplicate identical encoded strings across all cues in this module
        str_pool: dict[bytes, str] = {}
        unique_strings: list[tuple[str, bytes]] = []

        def intern_string(text: str, bw: int) -> str:
            enc = encode_string(text, bw, lang=lang)
            if enc not in str_pool:
                lbl_s = f"str_{len(unique_strings)}"
                str_pool[enc] = lbl_s
                unique_strings.append((lbl_s, enc))
            return str_pool[enc]

        for cl in battle_data["clips"]:
            lbl = f"clip_{cl['bank']}_{cl['clip']}"
            a.label(lbl)
            cues = cl["cues"]
            default_speaker = "player" if cl["bank"] < enemy_off else "enemy"
            for cue in cues:
                start_ds = int(round(cue["start_sec"] * 10))
                end_ds = int(round(cue["end_sec"] * 10))
                assert 0 <= start_ds < end_ds <= 254
                cue_speaker = cue.get("speaker", default_speaker)
                assert cue_speaker in ("player", "enemy"), f"Invalid speaker {cue_speaker!r}"
                l1 = cue["line1"]
                l2 = cue.get("line2", "")
                has_l2 = 1 if l2 else 0
                w1 = subtitle_engine.measure_line_px(l1)
                w2 = subtitle_engine.measure_line_px(l2)
                bw = max(w1, w2) + (20 if has_l2 else 18)

                style = p_style if cue_speaker == "player" else e_style
                max_bw = p_max_bw if cue_speaker == "player" else e_max_bw
                tail_id = style & 0x0F
                tail_w = 8 if tail_id in (1, 2, 3, 4) else 0
                bh = 25 if has_l2 else 19
                tail_h = 6 if tail_id in (5, 6, 7, 8) else 0
                assert bw <= max_bw and bw + tail_w <= 192, (
                    f"Bubble too wide ({bw}+{tail_w}px > {min(max_bw, 192)}px): {l1!r} / {l2!r}"
                )
                assert bh + tail_h <= 32, f"Bubble too tall ({bh}+{tail_h}px > 32px)"

                flags = has_l2 | (0x80 if cue_speaker == "enemy" else 0x00)
                l1_lbl = intern_string(l1, bw)
                a.emit(start_ds, end_ds, flags, bw)
                a.emit_word(l1_lbl)
                if has_l2:
                    l2_lbl = intern_string(l2, bw)
                    a.emit_word(l2_lbl)
                else:
                    a.emit_word(0x0000)
            a.emit(0xFF)

        for lbl_s, enc in unique_strings:
            a.label(lbl_s)
            a.emit(*enc)

    blob = a.link()
    assert TRAMP_ORIGIN + len(blob) <= LOCAL_MAX_END, (
        f"Module local blob overflows $9800: ${TRAMP_ORIGIN + len(blob):04X}"
    )
    return blob, {
        "hook_ad_trans": a.labels["hook_ad_trans"],
        "hook_ad_play": a.labels["hook_ad_play"],
        "hook_vsync_pre": a.labels["hook_vsync_pre"],
        "hook_vsync_jmp": a.labels["hook_vsync_jmp"],
        "cur_bank": a.labels["cur_bank"],
        "cur_clip": a.labels["cur_clip"],
        "total_bytes": len(blob),
    }


def make_taunt_vm(loc_blob: bytes, eng_blob: bytes, rast_blob: bytes) -> subtitle_engine.MiniVM6280:
    vm = subtitle_engine.MiniVM6280()
    vm.mem[TRAMP_ORIGIN : TRAMP_ORIGIN + len(loc_blob)] = loc_blob
    vm.cd_read_by_sec[TAUNT_ENG_ABS_SEC - CD_BASE_OFFSET] = eng_blob
    vm.cd_read_by_sec[TAUNT_RAST_ABS_SEC - CD_BASE_OFFSET] = rast_blob
    vm.cd_read_by_sec[17061 - CD_BASE_OFFSET] = bytes(4094) + bytes([0xA7, 0x5B])
    vm.mem[0x4758] = 0x60
    vm.mem[0x4896] = 0x60
    vm.mem[0x42F4] = 0x60
    vm.mem[0x40F1] = 0x60
    vm.mem[0x823C] = 0x60
    vm.mem[0x4884] = 0x60
    vm.write(TH_MODE, 3)
    vm.write_zp(0x5E, 0x0F)
    vm.write_zp(0xF7, 0x02)
    vm.write_zp(0x53, 0x63)
    vm.write_zp(0x54, 0x80)
    return vm


def read_vram_pixel(vram: list[int], x_px: int, y_px: int) -> int:
    """Reads 2-bit color index (0..3) at (x_px, y_px) inside 32x32 CGX=1/CGY=1 sprites at BUBBLE_VRAM_SPR."""
    spr32 = x_px >> 5
    sub_x = (x_px >> 4) & 1
    sub_y = y_px >> 4
    base = BUBBLE_VRAM_SPR + spr32 * 0x100 + sub_y * 0x80 + sub_x * 0x40 + (y_px & 15)
    bit = 15 - (x_px & 15)
    p0 = (vram[base] >> bit) & 1
    p1 = (vram[base + 16] >> bit) & 1
    return p0 | (p1 << 1)


def run_vm_tests():
    """Verifies 2-sector 16x32 Toriyama bubble engine + local module blobs in MiniVM6280."""
    with open(TAUNTS_JSON, "r", encoding="utf-8") as f:
        taunts_data = json.load(f)
    tien1 = taunts_data["battles"]["tien1"]

    eng_blob, eng_lbls = assemble_shared_engine()
    rast_blob_raw, _ = assemble_bubble_rasterizer()
    rast_blob = rast_blob_raw + b"\x00" * (RAST_MAX_BYTES - 2 - len(rast_blob_raw)) + b"\xDB\x5A"
    print(f"Shared Taunt Runtime (sec {TAUNT_ENG_ABS_SEC}): {len(eng_blob)} / {ENG_MAX_BYTES} B ({ENG_MAX_BYTES - len(eng_blob)} B free)")
    print(f"Bubble Rasterizer   (sec {TAUNT_RAST_ABS_SEC}): {len(rast_blob)} / {RAST_MAX_BYTES} B ({RAST_MAX_BYTES - len(rast_blob)} B free)")

    max_loc = 0
    max_loc_tag = ""
    for bkey, bdata in taunts_data["battles"].items():
        e_off = 2 if bkey == "daimao2" else 4
        for pack_id in bdata["packs"]:
            loc_blob, loc_info = build_module_local_blob(bdata, pack_id, enemy_off=e_off, slot_aliases={})
            assert loc_info["total_bytes"] <= LOCAL_MAX_END - TRAMP_ORIGIN
            if loc_info["total_bytes"] > max_loc:
                max_loc = loc_info["total_bytes"]
                max_loc_tag = f"{bkey}/{pack_id}"
            if bkey == "tien1" and pack_id != "22487":
                print(
                    f"  Local blob {bkey} pack {pack_id}: "
                    f"{loc_info['total_bytes']} / {LOCAL_MAX_END - TRAMP_ORIGIN} B"
                )
    print(f"Max local blob across all 18 packs: {max_loc} / {LOCAL_MAX_END - TRAMP_ORIGIN} B ({max_loc_tag})")

    # 1. Full VM run on pack 22423, TH_MODE=3, slot 4 clip 0 (enemy, 2 cues)
    e_sy, e_ax, e_st, _ = resolve_pack_coords(tien1["packs"]["22423"], "enemy")
    s4_c0_cues = [cl for cl in tien1["clips"] if cl["bank"] == 4 and cl["clip"] == 0][0]["cues"]
    loc_blob, loc_info = build_module_local_blob(tien1, "22423")
    vm = make_taunt_vm(loc_blob, eng_blob, rast_blob)
    vm.write(TH_TAUNT_BANK, 4)
    vm.write(TH_TAUNT_CLIP, 0)

    vm.a = 1
    vm.call(loc_info["hook_ad_trans"])
    assert vm.read(loc_info["cur_bank"]) == 4

    vm.a = 1; vm.y = 0
    vm.call(loc_info["hook_ad_play"])
    assert vm.read(loc_info["cur_clip"]) == 0
    assert vm.read(eng_lbls["ta_active"]) == 1
    assert vm.read(eng_lbls["ta_visible"]) == 0  # Cue 0 starts at 0.8s!

    vm.adpcm_status = 1
    seen_vis = 0
    prev_vis = 0
    for _ in range(300):
        vm.write_zp(0x5C, (vm.read_zp(0x5C) + 1) & 0xFF)
        vm.write_zp(0x60, 0x14)
        vm.call(loc_info["hook_vsync_pre"])
        if vm.read(eng_lbls["ta_visible"]) == 1:
            cue_cur = s4_c0_cues[seen_vis - 1]
            c_bw = max(subtitle_engine.measure_line_px(cue_cur["line1"]), subtitle_engine.measure_line_px(cue_cur.get("line2", ""))) + (20 if cue_cur.get("line2") else 18)
            exp_x, exp_y, exp_n = compute_expected_satb_xy(e_sy, e_ax, e_st, c_bw)
            assert vm.vram[0x0F00 + TAUNT_SATB_OFF] == exp_y
        vm.call(loc_info["hook_vsync_jmp"])
        vis = vm.read(eng_lbls["ta_visible"])
        if vis == 1 and prev_vis == 0:
            seen_vis += 1
        if vis == 1:
            cue_cur = s4_c0_cues[seen_vis - 1]
            c_bw = max(subtitle_engine.measure_line_px(cue_cur["line1"]), subtitle_engine.measure_line_px(cue_cur.get("line2", ""))) + (20 if cue_cur.get("line2") else 18)
            exp_x, exp_y, exp_n = compute_expected_satb_xy(e_sy, e_ax, e_st, c_bw)
            assert vm.read_zp(0x60) == 0x14  # Never touches $60!
            assert vm.vram[0x0F00 + TAUNT_SATB_OFF] == exp_y
            assert vm.vram[0x0F00 + TAUNT_SATB_OFF + 1] == exp_x
            assert vm.vram[0x0F00 + TAUNT_SATB_OFF + 2] == 0x02C0
            assert vm.vram[0x0F00 + TAUNT_SATB_OFF + 3] == BUBBLE_SATB_ATTR
            if exp_n >= 2:
                assert vm.vram[0x0F00 + TAUNT_SATB_OFF + 6] == 0x02C8
                assert vm.vram[0x0F00 + TAUNT_SATB_OFF + 5] == exp_x + 32
            for k in range(exp_n, TAUNT_NUM_SPR):
                assert vm.vram[0x0F00 + TAUNT_SATB_OFF + k * 4] == 0
            assert vm.vce_pal[0x1F1] == 0x000 and vm.vce_pal[0x1F2] == 0x1FF and vm.vce_pal[0x1F3] == 0x000
        prev_vis = vis

    assert seen_vis == 2, f"Expected 2 cues shown for bank 4 clip 0, got {seen_vis}"
    assert vm.read(eng_lbls["ta_visible"]) == 0
    assert vm.read(eng_lbls["ta_active"]) == 0

    # 2. Verify AD_STAT == 0 auto-hide mid-cue (bank 0 clip 0, Cue 0 starts at 0.0s!)
    vm.write(TH_TAUNT_BANK, 0); vm.write(TH_TAUNT_CLIP, 0)
    vm.call(loc_info["hook_ad_trans"])
    vm.call(loc_info["hook_ad_play"])
    assert vm.read(eng_lbls["ta_visible"]) == 1
    vm.adpcm_status = 1
    vm.write_zp(0x5C, (vm.read_zp(0x5C) + 1) & 0xFF)
    vm.call(loc_info["hook_vsync_jmp"])
    assert vm.read(eng_lbls["ta_visible"]) == 1
    vm.adpcm_status = 0
    vm.write_zp(0x5C, (vm.read_zp(0x5C) + 1) & 0xFF)
    vm.call(loc_info["hook_vsync_jmp"])
    assert vm.read(eng_lbls["ta_visible"]) == 0 and vm.read(eng_lbls["ta_active"]) == 0
    for k in range(TAUNT_NUM_SPR):
        assert vm.vram[0x0F00 + TAUNT_SATB_OFF + k * 4] == 0, f"SATB slot {k} Y was not cleared on hide!"

    # 3. Verify RUN exit in TH_MODE == 3 sets cmd 1 -> Battle Taunts Menu (44384)!
    vm.adpcm_status = 1
    vm.call(loc_info["hook_ad_trans"])
    vm.call(loc_info["hook_ad_play"])
    for _ in range(21):
        vm.write_zp(0x5C, (vm.read_zp(0x5C) + 1) & 0xFF)
        vm.call(loc_info["hook_vsync_jmp"])
    vm.write(0x222D, 0x08)
    vm.call(loc_info["hook_vsync_jmp"])
    assert vm.read(0x264B) == 1, "RUN exit must trigger cmd 1!"
    desc_addr = vm.read_zp(0x7E) | (vm.read_zp(0x7F) << 8)
    assert vm.mem[desc_addr : desc_addr + 8] == make_cd_desc_local(TAUNT_MENU_NUM_SECS, TAUNT_MENU_ABS_SEC)

    # 4. Verify passthrough local blob (unsubtitled battle) enables warmup + Display ON + RUN exit
    pt_blob, pt_info = build_module_local_blob(None, None)
    vm_pt = make_taunt_vm(pt_blob, eng_blob, rast_blob)
    vm_pt.write(TH_TAUNT_BANK, 0); vm_pt.write(TH_TAUNT_CLIP, 0)
    vm_pt.call(pt_info["hook_ad_trans"]); vm_pt.call(pt_info["hook_ad_play"])
    assert vm_pt.read(eng_lbls["ta_active"]) == 0 and vm_pt.read(eng_lbls["ta_warmup"]) == 20
    for _ in range(21):
        vm_pt.call(pt_info["hook_vsync_jmp"])
    vm_pt.write(0x222D, 0x08)
    vm_pt.call(pt_info["hook_vsync_jmp"])
    assert vm_pt.read(0x264B) == 1, "Passthrough RUN exit must trigger cmd 1!"

    # 5. Verify 4-slot Daimao2-style module + pixel-level Toriyama bubble checks (1-line, 2-line, vertical tail, FR accents)
    d2_data = {
        "packs": {
            "4470": {
                "player": {"anchor_x": 250, "satb_y": 172, "align": "right", "tail": "bottom_left"},
                "enemy":  {"anchor_x": 6,   "satb_y": 74,  "align": "left",  "tail": "right_down"},
            }
        },
        "clips": [
            {"id": "g_s0_c0", "bank": 0, "clip": 0, "cues": [{"start_sec": 0.0, "end_sec": 1.0, "line1": "Écoute ! Tu vas voir", "line2": "ma vraie puissance !"}]},
            {"id": "d_s2_c0", "bank": 2, "clip": 0, "cues": [{"start_sec": 0.0, "end_sec": 1.0, "line1": "Meurs !", "line2": ""}]},
        ],
    }
    d2_blob, d2_info = build_module_local_blob(d2_data, "4470", enemy_off=2, slot_aliases={})
    vm_d2 = make_taunt_vm(d2_blob, eng_blob, rast_blob)
    vm_d2.adpcm_status = 1
    # Player (FR 2-line + bottom_left tail)
    vm_d2.write(TH_TAUNT_BANK, 0); vm_d2.write(TH_TAUNT_CLIP, 0)
    vm_d2.call(d2_info["hook_ad_trans"]); vm_d2.call(d2_info["hook_ad_play"]); vm_d2.call(d2_info["hook_vsync_jmp"])
    p_bw = max(subtitle_engine.measure_line_px("Écoute ! Tu vas voir"), subtitle_engine.measure_line_px("ma vraie puissance !")) + 20
    exp_px, exp_py, _ = compute_expected_satb_xy(172, 250, 0x80 | TAIL_TO_ID["bottom_left"], p_bw)
    assert vm_d2.vram[0x0F00 + TAUNT_SATB_OFF] == exp_py and vm_d2.vram[0x0F00 + TAUNT_SATB_OFF + 1] == exp_px
    # Corner (0,0) must be transparent (0), top chamfer (6,0) must be black (1 or 3), interior (10,2) must be white (2),
    # second 16px half (20,2) must also be white (2), vertical tail tip at y=30 must be black (1 or 3), and cached sig $DB/$5A must be in Bank $51+$1D
    assert read_vram_pixel(vm_d2.vram, 0, 0) == 0
    assert read_vram_pixel(vm_d2.vram, 6, 0) in (1, 3)
    assert read_vram_pixel(vm_d2.vram, 10, 2) == 2
    assert read_vram_pixel(vm_d2.vram, 20, 2) == 2
    assert read_vram_pixel(vm_d2.vram, 20, 0) in (1, 3)
    assert any(read_vram_pixel(vm_d2.vram, x, 30) in (1, 3) for x in range(48))
    # Regression test (vertical-tail white-streak bug): for bottom_left (2-line), chamfer=6 -> v_anch=20,
    # so on dy = bh - 1 (24), only the 5px opening [16..20] is white (2); rest of bottom border is black (1/3)
    # and x >= p_bw is transparent (0).
    v_anch = 6 + 14
    for x in range(v_anch - 4, v_anch + 1):
        assert read_vram_pixel(vm_d2.vram, x, 24) == 2, f"expected white opening at x={x}"
    assert read_vram_pixel(vm_d2.vram, 10, 24) in (1, 3)
    assert read_vram_pixel(vm_d2.vram, v_anch + 2, 24) in (1, 3)
    for x in range(p_bw, p_bw + 16):
        assert read_vram_pixel(vm_d2.vram, x, 24) == 0, f"stray pixel past bw at x={x}"

    # Enemy (1-line + right_down tail)
    vm_d2.write(TH_TAUNT_BANK, 2); vm_d2.write(TH_TAUNT_CLIP, 0)
    vm_d2.call(d2_info["hook_ad_trans"]); vm_d2.call(d2_info["hook_ad_play"]); vm_d2.call(d2_info["hook_vsync_jmp"])
    e_bw = subtitle_engine.measure_line_px("Meurs !") + 18
    exp_ex, exp_ey, _ = compute_expected_satb_xy(74, 6, TAIL_TO_ID["right_down"], e_bw)
    assert vm_d2.vram[0x0F00 + TAUNT_SATB_OFF] == exp_ey and vm_d2.vram[0x0F00 + TAUNT_SATB_OFF + 1] == exp_ex
    assert read_vram_pixel(vm_d2.vram, 0, 0) == 0
    assert read_vram_pixel(vm_d2.vram, 5, 0) in (1, 3)
    assert read_vram_pixel(vm_d2.vram, 8, 2) == 2
    assert read_vram_pixel(vm_d2.vram, 20, 2) == 2

    # Verify left_down tail white interior & black outline on tien1 pack 4566 (enemy, 2-line -> ty = 25 - 6 - 5 = 14)
    p4566_blob, p4566_info = build_module_local_blob(tien1, "4566")
    vm_4566 = make_taunt_vm(p4566_blob, eng_blob, rast_blob)
    vm_4566.adpcm_status = 1
    vm_4566.write(TH_TAUNT_BANK, 4); vm_4566.write(TH_TAUNT_CLIP, 0)
    vm_4566.call(p4566_info["hook_ad_trans"]); vm_4566.call(p4566_info["hook_ad_play"])
    for _ in range(60):
        vm_4566.write_zp(0x5C, (vm_4566.read_zp(0x5C) + 1) & 0xFF)
        vm_4566.call(p4566_info["hook_vsync_jmp"])
    assert read_vram_pixel(vm_4566.vram, 5, 16) == 2 and read_vram_pixel(vm_4566.vram, 7, 16) == 2
    assert read_vram_pixel(vm_4566.vram, 3, 17) == 2 and read_vram_pixel(vm_4566.vram, 8, 17) == 2
    assert read_vram_pixel(vm_4566.vram, 0, 17) == 1 and read_vram_pixel(vm_4566.vram, 1, 17) == 1

    # 6. Verify per-speaker coordinate switch on vegeta_s7_c1 (bank=7, clip=1, pack 22251)
    veg = taunts_data["battles"]["vegeta"]
    vg_psy, vg_pax, vg_pst, _ = resolve_pack_coords(veg["packs"]["22251"], "player")
    vg_esy, vg_eax, vg_est, _ = resolve_pack_coords(veg["packs"]["22251"], "enemy")
    s7_c1_cues = [cl for cl in veg["clips"] if cl["bank"] == 7 and cl["clip"] == 1][0]["cues"]
    veg_blob, veg_info = build_module_local_blob(veg, "22251")
    vm_vg = make_taunt_vm(veg_blob, eng_blob, rast_blob)
    vm_vg.adpcm_status = 1
    vm_vg.write(TH_TAUNT_BANK, 7); vm_vg.write(TH_TAUNT_CLIP, 1)
    vm_vg.call(veg_info["hook_ad_trans"]); vm_vg.call(veg_info["hook_ad_play"]); vm_vg.call(veg_info["hook_vsync_jmp"])
    c0_bw = max(subtitle_engine.measure_line_px(s7_c1_cues[0]["line1"]), subtitle_engine.measure_line_px(s7_c1_cues[0].get("line2", ""))) + (20 if s7_c1_cues[0].get("line2") else 18)
    exp_vex, exp_vey, _ = compute_expected_satb_xy(vg_esy, vg_eax, vg_est, c0_bw)
    assert vm_vg.vram[0x0F00 + TAUNT_SATB_OFF] == exp_vey and vm_vg.vram[0x0F00 + TAUNT_SATB_OFF + 1] == exp_vex
    for _ in range(410):  # ~6.8s -> cue 2 ("Bring it on!")
        vm_vg.write_zp(0x5C, (vm_vg.read_zp(0x5C) + 1) & 0xFF)
        vm_vg.call(veg_info["hook_vsync_jmp"])
    c2_bw = max(subtitle_engine.measure_line_px(s7_c1_cues[2]["line1"]), subtitle_engine.measure_line_px(s7_c1_cues[2].get("line2", ""))) + (20 if s7_c1_cues[2].get("line2") else 18)
    exp_vpx, exp_vpy, _ = compute_expected_satb_xy(vg_psy, vg_pax, vg_pst, c2_bw)
    assert vm_vg.vram[0x0F00 + TAUNT_SATB_OFF] == exp_vpy and vm_vg.vram[0x0F00 + TAUNT_SATB_OFF + 1] == exp_vpx

    # 7. Verify Bubble Rasterizer ($DB/$5A) caching in Story Mode (TH_MODE = 0)
    vm_cache = make_taunt_vm(veg_blob, eng_blob, rast_blob)
    vm_cache.write_zp(0x51, 0x68)
    vm_cache.write(TH_MODE, 0)
    vm_cache.adpcm_status = 1
    vm_cache.a = 7
    vm_cache.call(veg_info["hook_ad_trans"])
    vm_cache.a = 1; vm_cache.y = 0
    vm_cache.call(veg_info["hook_ad_play"])
    bank_1d = vm_cache.banks[0x68 + 0x1D]
    assert bank_1d[0xA7FE - 0xA000] == 0xDB and bank_1d[0xA7FF - 0xA000] == 0x5A
    # Remove 44389 from CD_READ map; Turn 2 must succeed purely from Bank $51+$1D cache!
    del vm_cache.cd_read_by_sec[TAUNT_RAST_ABS_SEC - CD_BASE_OFFSET]
    vm_cache.a = 0
    vm_cache.call(veg_info["hook_ad_trans"])
    vm_cache.a = 0; vm_cache.y = 0
    vm_cache.call(veg_info["hook_ad_play"])
    assert vm_cache.read(veg_info["cur_bank"]) == 0
    rast_es_raw, _ = assemble_bubble_rasterizer(lang="es-419")
    assert len(rast_es_raw) <= RAST_MAX_BYTES - 2
    enc_es = encode_string("¿Qué pasa, niño? ¡Kamehameha!", lang="es-419")
    assert len(enc_es) > 2
    print(f"Bubble Rasterizer es-419: {len(rast_es_raw)} / {RAST_MAX_BYTES} B ({RAST_MAX_BYTES - len(rast_es_raw)} B free)")
    rast_pt_raw, _ = assemble_bubble_rasterizer(lang="pt-BR")
    assert len(rast_pt_raw) <= RAST_MAX_BYTES - 2
    enc_pt = encode_string("Não! Você vai pagar, atenção!", lang="pt-BR")
    assert len(enc_pt) > 2
    print(f"Bubble Rasterizer pt-BR: {len(rast_pt_raw)} / {RAST_MAX_BYTES} B ({RAST_MAX_BYTES - len(rast_pt_raw)} B free)")
    rast_it_raw, _ = assemble_bubble_rasterizer(lang="it")
    assert len(rast_it_raw) <= RAST_MAX_BYTES - 2
    enc_it = encode_string("È incredibile! Perché non va' via?", lang="it")
    assert len(enc_it) > 2
    print(f"Bubble Rasterizer it: {len(rast_it_raw)} / {RAST_MAX_BYTES} B ({RAST_MAX_BYTES - len(rast_it_raw)} B free)")
    rast_de_raw, _ = assemble_bubble_rasterizer(lang="de")
    assert len(rast_de_raw) <= RAST_MAX_BYTES - 2
    enc_de = encode_string("Dafür wirst du büßen! Großartig!", lang="de")
    assert len(enc_de) > 2
    print(f"Bubble Rasterizer de: {len(rast_de_raw)} / {RAST_MAX_BYTES} B ({RAST_MAX_BYTES - len(rast_de_raw)} B free)")
    print("Battle Taunts Bubble VM Test PASSED (16x32 Toriyama bubbles, FR/ES/PT/IT/DE accents, side/vertical tails, per-cue speaker switch, enemy_off=2, passthrough, 60Hz pre-emit, AD_STAT auto-hide, RUN exit)!")


def collect_all_battle_taunts(track2_path: str = str(ORIG_TRACK2)) -> dict:
    """
    Parses ORIG_TRACK2 for all 13 battle taunt groups (118 unique voice clips, 19 BGs)
    in chronological Story Mode order with authentic Romaji character names.
    """
    clips = []
    bgs = []
    groups = []
    seen_global = set()

    with open(track2_path, "rb") as f:
        for g_idx, (pfx, p_name, e_name, bg_specs) in enumerate(BATTLE_GROUPS_SPEC):
            bg_start = len(bgs)
            for n_sec, mod_sec, bg_lbl in bg_specs:
                bgs.append({"n_sec": n_sec, "abs_sec": mod_sec, "label": bg_lbl})

            rep_mod = bg_specs[0][1]
            b1 = b"".join(cd_mode1.read_user_sector(f, rep_mod + 4 + i) for i in range(3))
            slots = parse_module_taunts(b1)

            seen_mod_banks = set()
            p_num = 0
            e_num = 0
            for ent in slots:
                if ent["abs_sec"] in seen_mod_banks:
                    continue
                seen_mod_banks.add(ent["abs_sec"])
                is_player = (ent["side"] == "goku")
                for cl in ent["clips"]:
                    key = (ent["abs_sec"], cl["clip"])
                    if key in seen_global:
                        continue
                    seen_global.add(key)
                    if is_player:
                        p_num += 1
                        speaker = p_name
                        num = p_num
                    else:
                        e_num += 1
                        speaker = e_name
                        num = e_num
                    dur_sec = (cl["len"] * 2) / float(cl["hz"])
                    lbl = f"{pfx}: {speaker} #{num} ({dur_sec:.1f}s)"
                    assert len(lbl) <= 27, f"Label too long ({len(lbl)} > 27): {lbl!r}"
                    clips.append({
                        "group_idx": g_idx,
                        "bank": ent["slot"],
                        "clip": cl["clip"],
                        "side": "player" if is_player else "enemy",
                        "label": lbl,
                    })

            groups.append({
                "prefix": pfx,
                "bg_start": bg_start,
                "bg_count": len(bg_specs),
            })

    return {"clips": clips, "bgs": bgs, "groups": groups}


def patch_battle_taunts(target_path: str = TARGET_TRACK2, taunts_json: str = TAUNTS_JSON, lang: str = "en"):
    assert FREE_SECTOR_START <= TAUNT_MENU_ABS_SEC < TAUNT_ENG_ABS_SEC < TAUNT_RAST_ABS_SEC <= FREE_SECTOR_END

    from config import load_battle_taunts
    taunts_data = load_battle_taunts(taunts_json)

    eng_blob, _ = assemble_shared_engine()
    eng_padded = eng_blob + b"\x00" * (2048 - len(eng_blob))
    rast_blob_raw, _ = assemble_bubble_rasterizer(lang=lang)
    rast_padded = rast_blob_raw + b"\x00" * (RAST_MAX_BYTES - 2 - len(rast_blob_raw)) + b"\xDB\x5A"

    translated_mods = {}
    for bkey, bdata in taunts_data["battles"].items():
        for mod in bdata["modules"]:
            translated_mods[mod["abs_sec"]] = (bkey, bdata, mod["pack"])

    with SectorPatcher(target_path) as sp:
        sp.write_sector(TAUNT_ENG_ABS_SEC, eng_padded, "Battle Taunts Shared Runtime ($9800)")
        sp.write_sector(TAUNT_RAST_ABS_SEC, rast_padded, "Battle Taunts Bubble Rasterizer ($A000)")

        patched_mods = 0
        for m_sec in ALL_TAUNT_MODULE_SECTORS:
            b1_sec0 = m_sec + 4
            b1_sec2 = m_sec + 6

            sec0_bytes = sp.get_sector(b1_sec0)
            assert sec0_bytes[0x063] == 0x20, f"Module {m_sec} $8063 is not JSR ({sec0_bytes[0x063]:02X})"
            orig_main_addr = sec0_bytes[0x064] | (sec0_bytes[0x065] << 8)

            b1 = b"".join(sp.get_sector(b1_sec0 + i) for i in range(3))
            slots = parse_module_taunts(b1)
            enemy_off = len(slots) // 2
            first_seen = {}
            slot_aliases = {}
            for s in slots:
                if s["abs_sec"] in first_seen:
                    slot_aliases[s["slot"]] = first_seen[s["abs_sec"]]
                else:
                    first_seen[s["abs_sec"]] = s["slot"]

            if m_sec in translated_mods:
                bkey, bdata, pack_id = translated_mods[m_sec]
                loc_blob, loc_info = build_module_local_blob(
                    bdata, pack_id, orig_main_addr=orig_main_addr,
                    enemy_off=enemy_off, slot_aliases=slot_aliases, lang=lang,
                )
                tag = bkey
            else:
                loc_blob, loc_info = build_module_local_blob(
                    None, None, orig_main_addr=orig_main_addr,
                    enemy_off=enemy_off, slot_aliases=slot_aliases,
                )
                tag = "passthrough"

            sec2_bytes = sp.get_sector(b1_sec2)
            free_slice = bytes(sec2_bytes[0x280:0x800])
            assert all(b == 0 for b in free_slice), (
                f"Module {m_sec} sec {b1_sec2} $9280..$97FF is not all zero!"
            )

            sp.patch(
                b1_sec0, 0x03A,
                bytes([0x20, 0x58, 0x47]),
                bytes([0x20, loc_info["hook_ad_trans"] & 0xFF, loc_info["hook_ad_trans"] >> 8]),
                f"{tag} mod {m_sec} hook $803A AD_TRANS",
            )
            sp.patch(
                b1_sec0, 0x045,
                bytes([0x20, 0x96, 0x48]),
                bytes([0x20, loc_info["hook_ad_play"] & 0xFF, loc_info["hook_ad_play"] >> 8]),
                f"{tag} mod {m_sec} hook $8045 AD_PLAY",
            )
            sp.patch(
                b1_sec0, 0x063,
                bytes([0x20, orig_main_addr & 0xFF, orig_main_addr >> 8]),
                bytes([0x20, loc_info["hook_vsync_pre"] & 0xFF, loc_info["hook_vsync_pre"] >> 8]),
                f"{tag} mod {m_sec} hook $8063 pre-main SATB",
            )
            sp.patch(
                b1_sec0, 0x066,
                bytes([0x4C, 0xF1, 0x40]),
                bytes([0x4C, loc_info["hook_vsync_jmp"] & 0xFF, loc_info["hook_vsync_jmp"] >> 8]),
                f"{tag} mod {m_sec} hook $8066 VSync tail",
            )
            sp.patch(
                b1_sec2, 0x280,
                b"\x00" * len(loc_blob),
                loc_blob,
                f"{tag} mod {m_sec} local taunt data ($9280)",
            )
            patched_mods += 1

    print(
        f"Patched {patched_mods} Battle Taunt modules ({len(translated_mods)} subtitled + "
        f"{patched_mods - len(translated_mods)} passthrough) + Shared Engine sec {TAUNT_ENG_ABS_SEC} "
        f"({len(eng_blob)}/{ENG_MAX_BYTES} B) with valid Mode 1 EDC!"
    )


def main(cfg=None):
    if "--test" in sys.argv:
        run_vm_tests()
        return
    if cfg is None:
        cfg = get_lang_config("en")
    taunts_json = cfg.resolve_file(cfg.subtitles_dir / "battle_taunts.json", TAUNTS_JSON)
    run_vm_tests()
    patch_battle_taunts(cfg.target_track2, taunts_json=taunts_json, lang=cfg.lang)


if __name__ == "__main__":
    main()
