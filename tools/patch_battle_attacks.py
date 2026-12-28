#!/usr/bin/env python3
"""
patch_battle_attacks.py - Battle Attack Voice Subtitle Engine & Patcher.

Architecture (Zero collision with Work RAM $3545..$3FFF or Resident Sec 227..230):
  1. Shared Battle Attack Subtitle Engine + 26-clip (+ 2 alias) cue payload:
     - Stored in Track 02 free sectors 17061..17062 (2 sectors = 4,096 B).
     - Loaded on demand into CD RAM Bank $51 + $01 ($69) @ $AC00..$BBFF
       (completely free once $6014 loads the attack module into Banks 2..29;
       avoids Bank $51 + $1D ($85) which is overwritten by 110-112 sector
       battles, and never touches Bank $51 + $1E ($86) used by the PSG driver).
     - Reuses RAW_FONT_5X7 and 12-sprite white + 1px black drop-shadow rasterizer
       (VRAM $7C00..$7EFF, Sprite Palette 15, SATB s00..s11 @ ($5E<<8)+$00).
       Reads $5E dynamically ($7F during battle attacks, $0F in menus).
  2. Bank 0 Hooks ($7F67..$7FFF, self-contained in all 38 battle modules) +
     Work RAM State ($2671..$2675, $2680..$2687):
     - $6011: JMP $4118        -> JMP b0_atk_entry (TH_MODE == 4 -> $53/$54=$6014)
     - $6051: JMP $40F1        -> JMP b0_atk_load  (loads 17061..17062 -> Bank $51+$01)
     - $60BF: JMP $40F1        -> JMP b0_atk_vsync (MPR5=$51+$01 -> JSR $AC03)
     - ~$69D3: JSR $4813       -> JSR b0_atk_play  (MPR5=$51+$01 -> JSR $AC00)
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import subtitle_engine
from config import (
    CD_BASE_OFFSET,
    REPO_ROOT,
    get_lang_config,
)
from patch_battle_taunts import (
    ALL_TAUNT_MODULE_SECTORS,
    TAUNT_NUM_SPR,
    TAUNT_ROW_BYTES,
    TAUNT_SATB_ATTR,
    TAUNT_SATB_X0,
    VS_TMP0,
    ZP_CUR_X,
    ZP_G_WIDTH,
    ZP_HI_BITS,
    ZP_LO_BITS,
    ZP_PTR0,
    ZP_PTR1,
    ZP_ROW_IDX,
    ZP_STR_IDX,
    ZP_VRAM_OFF,
    encode_string,
    make_cd_desc_local,
)
from sector_patcher import SectorPatcher

ATTACKS_JSON = str(REPO_ROOT / "translation" / "subtitles" / "battle_attacks.json")
ENABLE_ATTACK_SUBTITLES = True  # Re-enabled for FR test build (time-sliced render, guarded $60, retry/sig checks)

ATK_MENU_ABS_SEC = 17057
ATK_MENU_NUM_SECS = 4
ATK_ENG_ABS_SEC = 17061
ATK_ENG_NUM_SECS = 2
ATK_ENG_BANK_OFF = 0x01  # Bank $51 + $01 ($69) - free during battle attacks & #66
ATK_ENG_ORIGIN = 0xAC00
ATK_ENG_MAX_BYTES = ATK_ENG_NUM_SECS * 2048  # 4,096 B

ATK_SATB_OFF = 0x00  # Topmost priority: SATB s00..s11 ($00..$2F), strictly in front of all fighters & shadows!
ATK_SATB_Y = 76  # y=12..27: top of screen (12px overscan margin, 0 fighter/shadow sprites -> 0 shadow flicker)
ATK_MENU_SATB_Y = 231  # y=167..182: bottom of #66 menu during SELECT preview ($5E == $0F) so title bar stays clear
ATK_VRAM_SPR = 0x7C00  # $7C00..$7EFF (768 words = 12 sprites; strictly above Battle HUD $7800..$7BFF & below SATB $7F00..$7FFF)
ATK_PAT0 = ATK_VRAM_SPR >> 5  # 0x03E0
ATK_PAT0_LO = ATK_PAT0 & 0xFF  # 0x60
ATK_PAT0_HI = (ATK_PAT0 >> 8) & 0xFF  # 0x03
TH_MODE = 0x2668  # 4 = Battle Attacks Test

# Work RAM allocations (contiguous after TH_TAUNT_CLIP = $2670, verified unused)
ATK_SUB_ACTIVE = 0x2671
TH_ATK_IDX = 0x2672
TH_ATK_SCROLL = 0x2673
ATK_WARMUP = 0x2674
ATK_IN_SCENE = 0x2675  # 1 when inside a full battle attack scene launched from #66

B0_HOOKS_ORIGIN = 0x7F67  # Verified free across all 38 modules (max used byte is $7F65 + $FF script terminator @ $7F66 in Piccolo Jr mods 6951/22746/22753/22760 -> 153 B free)
B0_HOOKS_MAX_END = 0x8000


def build_bank0_hooks() -> tuple[bytes, dict]:
    """
    Builds the self-contained Bank 0 hooks ($7F67..$7FFF, <= 153 B) injected into
    all 38 battle modules:
      - b0_atk_entry: TH_MODE == 4 -> redirect $53/$54 to $6014 (skip Bank 1 taunts)
      - b0_atk_load:  after $6014 cmd 1B, load 17061..17062 -> Bank $51+$01 @ $AC00 (5 bounded retries)
      - b0_atk_play:  JSR $4813 -> map MPR5=$51+$01 -> verify $BBFE/$BBFF sig -> JSR $AC00 -> restore -> RTS
      - b0_atk_vsync: map MPR5=$51+$01 -> verify $BBFE/$BBFF sig -> JSR $AC03 -> restore -> JMP $40F1
      - b0_atk_pre:   reserve s00..s11 ($60=$30) ONLY when TH_MODE==4 or ATK_SUB_ACTIVE!=0
    """
    a = subtitle_engine.Asm6280(B0_HOOKS_ORIGIN)
    rel_atk = ATK_ENG_ABS_SEC - CD_BASE_OFFSET

    # 1. b0_atk_entry: replaces $6011 JMP $4118
    a.label("b0_atk_entry")
    a.lda_abs(TH_MODE)
    a.cmp_imm(0x04)
    a.bne("bae_go")
    a.lda_imm(0x14); a.sta_zp(0x53)
    a.lda_imm(0x60); a.sta_zp(0x54)
    a.label("bae_go")
    a.jmp(0x4118)

    # 2. b0_atk_load: replaces $6051 JMP $40F1 (TII 8B CD_READ params, 5 bounded retries)
    a.label("b0_atk_load")
    a.emit(0x43, 0x20); a.pha()  # TMA #$20
    a.jsr("b0_map_sig")
    a.beq("bal_ok")
    a.lda_imm(0x05)
    a.label("bal_cd_lp")
    a.pha()
    a.emit(0x73); a.emit_word("bal_tbl"); a.emit_word(0x20F8); a.emit_word(0x0008)
    a.jsr(0xE009); a.tax(); a.pla(); a.cpx_imm(0x00); a.beq("bal_ok")
    a.dec_a(); a.bne("bal_cd_lp")
    a.label("bal_ok")
    a.stz_abs(ATK_SUB_ACTIVE)
    a.pla(); a.emit(0x53, 0x20)
    a.jmp(0x40F1)

    # Shared helper: maps MPR5=$51+$01, returns Z=1 if $BBFE/$BBFF == $A7/$5B
    a.label("b0_map_sig")
    a.lda_zp(0x51); a.emit(0x1A); a.emit(0x53, 0x20)
    a.lda_abs(0xBBFE); a.cmp_imm(0xA7); a.bne("bms_ret")
    a.lda_abs(0xBBFF); a.cmp_imm(0x5B)
    a.label("bms_ret")
    a.rts()

    # Shared guarded dispatch: X = 0 ($AC00) or != 0 ($AC03); preserves A/Y/MPR5
    a.label("b0_call_eng")
    a.pha(); a.phy()
    a.emit(0x43, 0x20); a.pha()
    a.jsr("b0_map_sig"); a.bne("bce_skip")
    a.txa(); a.bne("bce_vs")
    a.jsr(ATK_ENG_ORIGIN); a.bra("bce_skip")
    a.label("bce_vs")
    a.jsr(ATK_ENG_ORIGIN + 3)
    a.label("bce_skip")
    a.pla(); a.emit(0x53, 0x20)
    a.ply(); a.pla(); a.rts()

    # 3. b0_atk_play: replaces ~$69D3 JSR $4813
    a.label("b0_atk_play")
    a.jsr(0x4813)
    a.phx(); a.clx(); a.jsr("b0_call_eng"); a.plx(); a.rts()

    # 4. b0_atk_vsync: replaces $60BF JMP $40F1
    a.label("b0_atk_vsync")
    a.phx(); a.ldx_imm(0x03); a.jsr("b0_call_eng"); a.plx(); a.jmp(0x40F1)

    # 5. b0_atk_pre: replaces $6061 LDA #$0F; STA $F7 -> reserves s00..s11 ONLY if TH_MODE==4 or ATK_SUB_ACTIVE!=0
    a.label("b0_atk_pre")
    a.lda_abs(TH_MODE); a.cmp_imm(0x04); a.beq("bap_res")
    a.lda_abs(ATK_SUB_ACTIVE); a.beq("bap_van")
    a.label("bap_res")
    a.lda_imm(0x30); a.sta_zp(0x60)
    a.label("bap_van")
    a.lda_imm(0x0F); a.sta_zp(0xF7)
    a.jmp(0x6065)

    a.label("bal_tbl")
    a.emit(0x00, 0x10, 0x00, 0xAC, (rel_atk >> 16) & 0xFF, (rel_atk >> 8) & 0xFF, rel_atk & 0xFF, 0x00)

    blob = a.link()
    assert B0_HOOKS_ORIGIN + len(blob) <= B0_HOOKS_MAX_END, (
        f"Bank 0 hooks too big: ${B0_HOOKS_ORIGIN + len(blob):04X} > ${B0_HOOKS_MAX_END:04X}"
    )
    return blob, a.labels


def build_bank0_launcher_only_hooks() -> tuple[bytes, dict]:
    """
    Minimal Bank 0 hooks ($7F70..) when ENABLE_ATTACK_SUBTITLES is False:
      - b0_atk_entry: TH_MODE == 4 -> redirect $53/$54 to $6014 (skips Bank 1 taunts).
      - b0_atk_vsync: TH_MODE == 4 & ATK_IN_SCENE == 1 -> Display ON ($42F4),
                      natural end ($264B != 0) or RUN/II -> Display OFF, Stop ADPCM,
                      return to #66 via b0_menu_desc ($80 = 0x00).
      Story Mode (TH_MODE != 4) passes straight through to $4118 / $40F1 untouched.
    """
    a = subtitle_engine.Asm6280(B0_HOOKS_ORIGIN)

    # 1. b0_atk_entry: replaces $6011 JMP $4118
    a.label("b0_atk_entry")
    a.lda_abs(TH_MODE)
    a.cmp_imm(0x04)
    a.bne("bae_go")
    a.lda_imm(0x14); a.sta_zp(0x53)
    a.lda_imm(0x60); a.sta_zp(0x54)
    a.label("bae_go")
    a.jmp(0x4118)

    # 2. b0_atk_vsync: replaces $60BF JMP $40F1
    a.label("b0_atk_vsync")
    a.lda_abs(TH_MODE)
    a.cmp_imm(0x04)
    a.bne("bav_ret")
    a.lda_abs(ATK_IN_SCENE)
    a.beq("bav_ret")

    a.lda_abs(0x264B)
    a.bne("b0_exit")

    a.lda_zp(0x4D)
    a.emit(0x30, 0x03)  # BMI +3 (skip JSR $42F4 if Display ON)
    a.jsr(0x42F4)

    # Run 60Hz HUD VSync helper (sp45..sp51 + BG7 palette cycler) in Work RAM @ $2680
    a.jsr(0x2680)

    a.lda_abs(ATK_WARMUP)
    a.beq("bav_chk_btn")
    a.dec_abs(ATK_WARMUP)
    a.label("bav_ret")
    a.jmp(0x40F1)

    a.label("bav_chk_btn")
    a.lda_imm(0x01); a.sta_abs(0x2227)
    a.jsr(0x5327)
    a.lda_abs(0x222D)
    a.and_imm(0x0A)  # RUN ($08) or II ($02)
    a.beq("bav_ret")

    a.lda_imm(0x01); a.sta_abs(0x264B)
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.stz_zp(0x5A)

    a.label("b0_exit")
    a.jsr(0x4300)  # Display OFF
    a.jsr(0x4884)  # Stop ADPCM
    a.stz_abs(ATK_IN_SCENE)
    a.emit_imm(0xA9, ("lo", "b0_menu_desc")); a.sta_zp(0x7E)
    a.emit_imm(0xA9, ("hi", "b0_menu_desc")); a.sta_zp(0x7F)
    a.stz_zp(0x80)  # Bank 0 ($51 + $00)
    a.bra("bav_ret")

    a.label("b0_menu_desc")
    a.emit(*make_cd_desc_local(ATK_MENU_NUM_SECS, ATK_MENU_ABS_SEC))

    # 3. b0_atk_pre: replaces $6061 LDA #$0F; STA $F7 -> reserves s00..s11 ONLY in #66 Theater launch (TH_MODE==4)
    a.label("b0_atk_pre")
    a.lda_abs(TH_MODE)
    a.cmp_imm(0x04)
    a.bne("b0_atk_pre_van")
    a.lda_imm(0x30); a.sta_zp(0x60)
    a.label("b0_atk_pre_van")
    a.lda_imm(0x0F); a.sta_zp(0xF7)
    a.jmp(0x6065)

    blob = a.link()
    assert B0_HOOKS_ORIGIN + len(blob) <= B0_HOOKS_MAX_END, (
        f"Bank 0 launcher-only hooks too big: ${B0_HOOKS_ORIGIN + len(blob):04X} > ${B0_HOOKS_MAX_END:04X}"
    )
    return blob, a.labels


def build_attack_engine_and_data(attacks_data: dict, lang: str = "en") -> tuple[bytes, dict]:
    """
    Compiles the Shared Battle Attack Subtitle Engine + 26-clip (+ alias) lookup table
    and cue records at ATK_ENG_ORIGIN ($AC00..$BBFF, <= 4,096 B).
    """
    a = subtitle_engine.Asm6280(ATK_ENG_ORIGIN)

    # Entry vectors at fixed offsets: $AC00 = atk_on_play, $AC03 = atk_vsync
    a.jmp("atk_on_play")
    a.jmp("atk_vsync")

    # State variables inside Bank $69 RAM
    a.label("atk_visible");    a.emit(0x00)
    a.label("atk_rnd_stg");    a.emit(0x00)  # 0=idle, 1=clear VRAM, 2=raster L1, 3=raster L2
    a.label("atk_satb_dirty"); a.emit(0x00)
    a.label("atk_ad_seen");    a.emit(0x00)
    a.label("atk_prev_5c");    a.emit(0x00)
    a.label("atk_acc_lo");     a.emit(0x00)
    a.label("atk_acc_hi");     a.emit(0x00)
    a.label("atk_ds");         a.emit(0x00)
    a.label("atk_end_ds");     a.emit(0x00)
    a.label("atk_has_l2");     a.emit(0x00)
    a.label("atk_cue_ptr");    a.emit(0x00, 0x00)
    a.label("atk_l1_ptr");     a.emit(0x00, 0x00)
    a.label("atk_l2_ptr");     a.emit(0x00, 0x00)
    a.label("atk_rel_mid");    a.emit(0x00)
    a.label("atk_rel_lo");     a.emit(0x00)
    a.label("atk_clip_idx");   a.emit(0x00)

    # =======================================================================
    # atk_on_play ($AC00): Read active ADPCM bank from $3019/$301A/$301B & $3511
    # =======================================================================
    a.label("atk_on_play")
    a.lda_abs(0x3511)
    a.sta_abs("atk_clip_idx")

    # Compute slot_entry = ($3019/$301A) - 5 into ZP_PTR0
    a.lda_abs(0x3019)
    a.sec(); a.sbc_imm(0x05)
    a.sta_zp(ZP_PTR0)
    a.lda_abs(0x301A)
    a.sbc_imm(0x00)
    a.sta_zp(ZP_PTR0 + 1)

    # Temporarily map $301B into MPR6 ($C000..$DFFF) to read rel_hi/mid/lo
    a.emit(0x43, 0x40)        # TMA #$40
    a.pha()
    a.lda_abs(0x301B)
    a.emit(0x53, 0x40)        # TAM #$40

    a.ldy_imm(0x01); a.lda_ind_y(ZP_PTR0)  # rel_hi
    a.bne("aop_unmap_miss")
    a.iny(); a.lda_ind_y(ZP_PTR0); a.sta_abs("atk_rel_mid")
    a.iny(); a.lda_ind_y(ZP_PTR0); a.sta_abs("atk_rel_lo")

    a.pla(); a.emit(0x53, 0x40)  # restore MPR6
    a.bra("aop_lookup")

    a.label("aop_unmap_miss")
    a.pla(); a.emit(0x53, 0x40)  # restore MPR6
    a.rts()

    # Scan atk_lookup_tbl: 5-byte records [rel_mid, rel_lo, clip_idx, ptr_lo, ptr_hi], $FF end
    a.label("aop_lookup")
    a.emit_imm(0xA9, ("lo", "atk_lookup_tbl")); a.sta_zp(ZP_PTR0)
    a.emit_imm(0xA9, ("hi", "atk_lookup_tbl")); a.sta_zp(ZP_PTR0 + 1)
    a.label("aop_lp")
    a.cly()
    a.lda_ind_y(ZP_PTR0)
    a.cmp_imm(0xFF)
    a.beq("aop_not_found")
    a.cmp_abs("atk_rel_mid")
    a.bne("aop_next")
    a.iny(); a.lda_ind_y(ZP_PTR0)
    a.cmp_abs("atk_rel_lo")
    a.bne("aop_next")
    a.iny(); a.lda_ind_y(ZP_PTR0)
    a.cmp_abs("atk_clip_idx")
    a.beq("aop_found")

    a.label("aop_next")
    a.lda_zp(ZP_PTR0); a.clc(); a.adc_imm(5); a.sta_zp(ZP_PTR0)
    a.bcc("aop_lp")
    a.inc_zp(ZP_PTR0 + 1)
    a.bra("aop_lp")

    a.label("aop_not_found")
    a.rts()

    a.label("aop_found")
    a.stz_abs(ATK_SUB_ACTIVE)
    a.iny(); a.lda_ind_y(ZP_PTR0); a.sta_abs("atk_cue_ptr")
    a.iny(); a.lda_ind_y(ZP_PTR0); a.sta_abs(("atk_cue_ptr", 1))

    a.stz_abs("atk_visible")
    a.stz_abs("atk_rnd_stg")
    a.stz_abs("atk_ad_seen")
    a.lda_zp(0x5C); a.sta_abs("atk_prev_5c")
    a.stz_abs("atk_acc_lo")
    a.stz_abs("atk_acc_hi")
    a.stz_abs("atk_ds")

    a.lda_abs("atk_satb_dirty")
    a.beq("aop_chk_c0")
    a.jsr("clear_satb_atk")
    a.label("aop_chk_c0")
    a.lda_abs("atk_cue_ptr");      a.sta_zp(ZP_PTR0)
    a.lda_abs(("atk_cue_ptr", 1)); a.sta_zp(ZP_PTR0 + 1)
    a.cly()
    a.lda_ind_y(ZP_PTR0)
    a.bne("aop_done")
    # Queue time-sliced render for next VSync (avoids Frame-0 HUD overwrite & render stall!)
    a.lda_imm(0x01); a.sta_abs("atk_rnd_stg")
    a.label("aop_done")
    a.lda_imm(0x01); a.sta_abs(ATK_SUB_ACTIVE)
    a.rts()

    # =======================================================================
    # atk_vsync ($AC03): 60 Hz VSync tick, cue state machine & #66 scene exit
    # =======================================================================
    a.label("atk_vsync")
    a.lda_abs(TH_MODE)
    a.cmp_imm(0x04)
    a.bne("av_story_chk")
    a.lda_abs(ATK_IN_SCENE)
    a.beq("av_run_sub")

    # Check natural scene end ($264B != 0)
    a.lda_abs(0x264B)
    a.bne("av_scene_exit")

    # Turn Display ON (BG + SPR) once $6061 is running (after $8000 finishes VRAM/palette load)
    a.lda_zp(0x4D)
    a.and_imm(0xC0)
    a.cmp_imm(0xC0)
    a.beq("av_disp_ok")
    a.jsr(0x42F4)
    a.label("av_disp_ok")

    # Run #66 20Hz HUD VSync helper (s12..s18 WAIT/MELEE + BG7 palette cycler) in Work RAM @ $2680
    a.jsr(0x2680)

    # Warmup before allowing RUN / II early exit
    a.lda_abs(ATK_WARMUP)
    a.beq("av_chk_btn")
    a.dec_abs(ATK_WARMUP)
    a.bra("av_run_sub")

    a.label("av_chk_btn")
    a.lda_imm(0x01); a.sta_abs(0x2227)
    a.jsr(0x5327)
    a.lda_abs(0x222D)
    a.and_imm(0x0A)  # RUN ($08) or II ($02)
    a.beq("av_run_sub")

    # Early exit: set cmd 1 ($264B=1) + $53/$54=$40F1 + $5A=0
    a.lda_imm(0x01); a.sta_abs(0x264B)
    a.lda_imm(0xF1); a.sta_zp(0x53)
    a.lda_imm(0x40); a.sta_zp(0x54)
    a.stz_zp(0x5A)

    a.label("av_scene_exit")
    a.jsr(0x4300)  # Display OFF before returning to #66
    a.jsr(0x4884)  # Stop ADPCM
    a.jsr("clear_satb_atk")
    a.stz_abs(ATK_SUB_ACTIVE)
    a.stz_abs("atk_visible")
    a.stz_abs("atk_rnd_stg")
    a.stz_abs(ATK_IN_SCENE)
    # Point $7E/$7F/$80 directly to atk_menu_desc in Bank $51+$01 ($80 = 0x01)
    a.emit_imm(0xA9, ("lo", "atk_menu_desc")); a.sta_zp(0x7E)
    a.emit_imm(0xA9, ("hi", "atk_menu_desc")); a.sta_zp(0x7F)
    a.lda_imm(ATK_ENG_BANK_OFF); a.sta_zp(0x80)
    a.rts()

    # Story Mode scene-exit cleanup: if $264B != 0, clear active subtitle & SATB immediately
    a.label("av_story_chk")
    a.lda_abs(0x264B)
    a.beq("av_run_sub")
    a.stz_abs(ATK_SUB_ACTIVE)
    a.stz_abs("atk_visible")
    a.stz_abs("atk_rnd_stg")
    a.lda_abs("atk_satb_dirty")
    a.beq("av_story_ret")
    a.jsr("clear_satb_atk")
    a.label("av_story_ret")
    a.rts()

    a.label("av_run_sub")
    a.lda_abs(ATK_SUB_ACTIVE)
    a.bne("av_run")
    a.jmp("av_emit_chk")

    # Hardware MSM5205 ADPCM status ($180D bit 5 / $180C bit 3) -> auto-hide on EOF (after >=1.6s hold!)
    a.label("av_run")
    a.lda_abs(0x180D); a.and_imm(0x20); a.bne("av_ad_playing")
    a.lda_abs(0x180C); a.and_imm(0x08); a.beq("av_ad_stopped")
    a.label("av_ad_playing")
    a.lda_imm(1); a.sta_abs("atk_ad_seen")
    a.bra("av_tick_clk")

    a.label("av_ad_stopped")
    a.lda_abs("atk_ad_seen")
    a.beq("av_tick_clk")
    a.lda_abs("atk_ds")
    a.cmp_imm(16)  # Hold short shouts visible for at least 1.6s (16 ds)
    a.bcc("av_tick_clk")
    a.stz_abs(ATK_SUB_ACTIVE)
    a.stz_abs("atk_visible")
    a.stz_abs("atk_rnd_stg")
    a.jmp("av_emit_chk")

    # Advance 60 Hz fractional decisecond clock ($2ACA)
    a.label("av_tick_clk")
    a.lda_zp(0x5C)
    a.sec(); a.sbc_abs("atk_prev_5c")
    a.tax()
    a.lda_zp(0x5C); a.sta_abs("atk_prev_5c")
    a.txa(); a.beq("av_cue_sm")
    a.label("av_acc_lp")
    a.lda_abs("atk_acc_lo"); a.clc(); a.adc_imm(0xCA); a.sta_abs("atk_acc_lo")
    a.lda_abs("atk_acc_hi"); a.adc_imm(0x2A); a.sta_abs("atk_acc_hi")
    a.bcc("av_acc_nc")
    a.lda_abs("atk_ds"); a.cmp_imm(250); a.bcs("av_acc_nc")
    a.inc_abs("atk_ds")
    a.label("av_acc_nc")
    a.dex(); a.bne("av_acc_lp")

    # Cue State Machine (7-byte records) with 3-stage time-sliced rendering
    a.label("av_cue_sm")
    a.lda_abs("atk_rnd_stg")
    a.beq("av_no_rnd")
    a.jsr("step_render_cue")
    a.bra("av_emit_chk")

    a.label("av_no_rnd")
    a.lda_abs("atk_cue_ptr");      a.sta_zp(ZP_PTR0)
    a.lda_abs(("atk_cue_ptr", 1)); a.sta_zp(ZP_PTR0 + 1)
    a.cly()
    a.lda_ind_y(ZP_PTR0)
    a.cmp_imm(0xFF)
    a.beq("av_eof")

    a.lda_abs("atk_visible")
    a.bne("av_chk_hide")

    a.lda_ind_y(ZP_PTR0)
    a.sta_zp(VS_TMP0)
    a.lda_abs("atk_ds")
    a.cmp_zp(VS_TMP0)
    a.bcc("av_emit_chk")
    a.lda_imm(0x01); a.sta_abs("atk_rnd_stg")
    a.jsr("step_render_cue")
    a.bra("av_emit_chk")

    a.label("av_chk_hide")
    a.lda_abs("atk_ds")
    a.cmp_abs("atk_end_ds")
    a.bcc("av_emit_chk")
    a.stz_abs("atk_visible")
    a.lda_abs("atk_cue_ptr");      a.clc(); a.adc_imm(7); a.sta_abs("atk_cue_ptr")
    a.lda_abs(("atk_cue_ptr", 1)); a.adc_imm(0);           a.sta_abs(("atk_cue_ptr", 1))
    a.bra("av_cue_sm")

    a.label("av_eof")
    a.stz_abs(ATK_SUB_ACTIVE)
    a.stz_abs("atk_visible")
    a.stz_abs("atk_rnd_stg")

    a.label("av_emit_chk")
    a.lda_abs("atk_visible")
    a.beq("av_maybe_clr")
    a.jsr("set_pal15")
    a.jsr("emit_satb_atk")
    a.rts()

    a.label("av_maybe_clr")
    a.lda_abs("atk_satb_dirty")
    a.beq("av_ret")
    a.jsr("clear_satb_atk")
    a.label("av_ret")
    a.rts()

    # =======================================================================
    # set_pal15, emit_satb_atk ($5E dynamic), clear_satb_atk
    # =======================================================================
    a.label("set_pal15")
    a.lda_imm(0xF1); a.sta_abs(0x0402)
    a.lda_imm(0x01); a.sta_abs(0x0403)
    a.lda_imm(0xFF); a.sta_abs(0x0404); a.lda_imm(0x01); a.sta_abs(0x0405)
    a.stz_abs(0x0404); a.stz_abs(0x0405)
    a.lda_imm(0xFF); a.sta_abs(0x0404); a.lda_imm(0x01); a.sta_abs(0x0405)
    a.rts()

    a.label("emit_satb_atk")
    a.lda_imm(1); a.sta_abs("atk_satb_dirty")
    a.lda_zp(0x5E); a.cmp_imm(0x0F); a.beq("esa_y_menu")
    a.lda_imm(ATK_SATB_Y); a.bra("esa_y_set")
    a.label("esa_y_menu")
    a.lda_imm(ATK_MENU_SATB_Y)
    a.label("esa_y_set")
    a.sta_abs("atk_cur_y")

    a.st0(0x00)
    a.st1(ATK_SATB_OFF)
    a.lda_zp(0x5E); a.sta_abs(0x0003)
    a.st0(0x02)

    a.lda_abs("fo_spr_first")
    a.asl_a(); a.asl_a(); a.asl_a(); a.asl_a()
    a.clc(); a.adc_imm(TAUNT_SATB_X0); a.sta_zp(VS_TMP0)
    a.lda_imm(0x00); a.adc_imm(0x00); a.sta_zp(VS_TMP0 + 1)
    a.lda_abs("fo_spr_first"); a.asl_a()
    a.clc(); a.adc_imm(ATK_PAT0_LO); a.sta_zp(VS_TMP0 + 2)
    a.ldx_abs("fo_spr_cnt")
    a.label("esa_loop")
    a.lda_abs("atk_cur_y"); a.sta_abs(0x0002); a.st2(0x00)
    a.lda_zp(VS_TMP0);     a.sta_abs(0x0002); a.lda_zp(VS_TMP0 + 1); a.sta_abs(0x0003)
    a.lda_zp(VS_TMP0 + 2); a.sta_abs(0x0002); a.lda_imm(ATK_PAT0_HI); a.sta_abs(0x0003)
    a.st1(TAUNT_SATB_ATTR & 0xFF); a.st2(TAUNT_SATB_ATTR >> 8)
    a.lda_zp(VS_TMP0); a.clc(); a.adc_imm(16); a.sta_zp(VS_TMP0)
    a.bcc("esa_xnc"); a.inc_zp(VS_TMP0 + 1)
    a.label("esa_xnc")
    a.inc_zp(VS_TMP0 + 2); a.inc_zp(VS_TMP0 + 2)
    a.dex(); a.bne("esa_loop")

    a.lda_imm(TAUNT_NUM_SPR); a.sec(); a.sbc_abs("fo_spr_cnt"); a.beq("esa_done")
    a.tax()
    a.label("esa_clr_rem")
    a.st1(0x00); a.st2(0x00)
    a.st1(0x00); a.st2(0x00)
    a.st1(0x00); a.st2(0x00)
    a.st1(0x00); a.st2(0x00)
    a.dex(); a.bne("esa_clr_rem")

    a.label("esa_done")
    a.lda_zp(0xF7); a.sta_abs(0x0000)
    a.rts()

    a.label("clear_satb_atk")
    a.stz_abs("atk_satb_dirty")
    a.lda_imm(ATK_SATB_OFF); a.sta_zp(VS_TMP0)
    a.ldx_imm(TAUNT_NUM_SPR)
    a.label("csa_loop")
    a.st0(0x00)
    a.lda_zp(VS_TMP0); a.sta_abs(0x0002)
    a.lda_zp(0x5E);    a.sta_abs(0x0003)
    a.st0(0x02)
    a.st1(0x00); a.st2(0x00)
    a.lda_zp(VS_TMP0); a.clc(); a.adc_imm(4); a.sta_zp(VS_TMP0)
    a.dex(); a.bne("csa_loop")
    a.lda_zp(0xF7); a.sta_abs(0x0000)
    a.rts()

    # =======================================================================
    # step_render_cue: 3-stage time-sliced rasterizer (1=clear, 2=L1, 3=L2)
    # =======================================================================
    a.label("step_render_cue")
    a.lda_abs("atk_rnd_stg")
    a.cmp_imm(0x01)
    a.bne("src_not_stg1")

    # Stage 1: Parse cue header & clear 12 sprites ($7C00..$7EFF, 96 x 8-word bursts)
    a.lda_abs("atk_cue_ptr");      a.sta_zp(ZP_PTR0)
    a.lda_abs(("atk_cue_ptr", 1)); a.sta_zp(ZP_PTR0 + 1)
    a.ldy_imm(1); a.lda_ind_y(ZP_PTR0); a.sta_abs("atk_end_ds")
    a.iny();      a.lda_ind_y(ZP_PTR0); a.and_imm(0x01); a.sta_abs("atk_has_l2")
    a.iny();      a.lda_ind_y(ZP_PTR0); a.sta_abs("atk_l1_ptr")
    a.iny();      a.lda_ind_y(ZP_PTR0); a.sta_abs(("atk_l1_ptr", 1))
    a.iny();      a.lda_ind_y(ZP_PTR0); a.sta_abs("atk_l2_ptr")
    a.iny();      a.lda_ind_y(ZP_PTR0); a.sta_abs(("atk_l2_ptr", 1))

    a.lda_imm(ATK_VRAM_SPR & 0xFF); a.sta_zp(ZP_PTR1)
    a.lda_imm(ATK_VRAM_SPR >> 8);   a.sta_zp(ZP_PTR1 + 1)
    a.ldy_imm(96)
    a.label("clr_spr_lp")
    a.jsr("vram_open_ptr1")
    a.ldx_imm(8)
    a.label("clr_spr_w")
    a.st1(0x00); a.st2(0x00); a.dex(); a.bne("clr_spr_w")
    a.lda_imm(0x08); a.jsr("vram_close_adv_a")
    a.dey(); a.bne("clr_spr_lp")

    a.lda_imm(0xFF); a.sta_abs("fo_min_sx")
    a.lda_imm(0x02); a.sta_abs("atk_rnd_stg")
    a.rts()

    a.label("src_not_stg1")
    a.cmp_imm(0x02)
    a.bne("src_stg3")

    # Stage 2: Rasterize line 1
    a.lda_imm(0x01)
    a.ldx_abs("atk_has_l2"); a.bne("l1_2line")
    a.lda_imm(0x04)
    a.label("l1_2line")
    a.sta_zp(ZP_VRAM_OFF)
    a.lda_abs("atk_l1_ptr");      a.sta_zp(ZP_PTR0)
    a.lda_abs(("atk_l1_ptr", 1)); a.sta_zp(ZP_PTR0 + 1)
    a.jsr("raster_line_rows")

    a.lda_abs("atk_has_l2"); a.beq("src_finish")
    a.lda_imm(0x03); a.sta_abs("atk_rnd_stg")
    a.rts()

    # Stage 3: Rasterize line 2
    a.label("src_stg3")
    a.lda_imm(0x08); a.sta_zp(ZP_VRAM_OFF)
    a.lda_abs("atk_l2_ptr");      a.sta_zp(ZP_PTR0)
    a.lda_abs(("atk_l2_ptr", 1)); a.sta_zp(ZP_PTR0 + 1)
    a.jsr("raster_line_rows")

    a.label("src_finish")
    a.lda_abs("fo_min_sx")
    a.beq("fo_first0")
    a.sec(); a.sbc_imm(0x01)
    a.lsr_a(); a.lsr_a(); a.lsr_a(); a.lsr_a()
    a.cmp_imm(6); a.bcc("fo_first_ok")
    a.lda_imm(5)
    a.bra("fo_first_ok")
    a.label("fo_first0")
    a.cla()
    a.label("fo_first_ok")
    a.sta_abs("fo_spr_first")
    a.asl_a(); a.sta_zp(ZP_ROW_IDX)
    a.lda_imm(TAUNT_NUM_SPR); a.sec(); a.sbc_zp(ZP_ROW_IDX)
    a.sta_abs("fo_spr_cnt")
    a.stz_abs("atk_rnd_stg")
    a.lda_imm(1); a.sta_abs("atk_visible")
    a.rts()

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

    a.label("raster_line_rows")
    a.cly(); a.lda_ind_y(ZP_PTR0)
    a.cmp_abs("fo_min_sx"); a.bcs("fo_sx_keep")
    a.sta_abs("fo_min_sx")
    a.label("fo_sx_keep")
    a.ldx_imm(TAUNT_ROW_BYTES - 1)
    a.label("fo_clr_hist")
    a.stz_abs_x("dil_prev")
    a.stz_abs_x("dil_prev2")
    a.dex(); a.bpl("fo_clr_hist")

    a.stz_zp(ZP_ROW_IDX)
    a.label("rlr_row_loop")
    a.ldx_imm(TAUNT_ROW_BYTES)
    a.label("clr_br")
    a.stz_abs_x("buf_row_m1"); a.dex(); a.bne("clr_br")

    a.cly(); a.lda_ind_y(ZP_PTR0); a.sta_zp(ZP_CUR_X)
    a.lda_imm(0x01); a.sta_zp(ZP_STR_IDX)
    a.label("draw_char_loop")
    a.ldy_zp(ZP_STR_IDX); a.lda_ind_y(ZP_PTR0); a.cmp_imm(0xFF); a.beq("rlr_upload_row")
    a.jsr("draw_glyph_a")
    a.inc_zp(ZP_STR_IDX); a.bra("draw_char_loop")

    a.label("rlr_upload_row")
    a.lda_zp(ZP_VRAM_OFF); a.clc(); a.adc_zp(ZP_ROW_IDX)
    a.adc_imm(ATK_VRAM_SPR & 0xFF); a.sta_zp(ZP_PTR1)
    a.lda_imm(ATK_VRAM_SPR >> 8); a.adc_imm(0x00); a.sta_zp(ZP_PTR1 + 1)
    a.clx()
    a.label("ur_spr_loop")
    a.jsr("vram_open_ptr1")
    a.lda_abs_x("buf_row_p1"); a.sta_abs(0x0002)
    a.lda_abs_x("buf_row");    a.sta_abs(0x0003)
    a.lda_imm(0x40); a.jsr("vram_close_adv_a")
    a.inx(); a.inx()
    a.cpx_imm(TAUNT_ROW_BYTES)
    a.bne("ur_spr_loop")

    # 8-direction 1px black outline in Plane 1 (+16..+31):
    # 1) Horizontal 1px dilation of buf_row -> dil_cur (left | center | right)
    a.clx()
    a.ldy_imm(TAUNT_ROW_BYTES)
    a.clc()
    a.label("fo_r_lp")
    a.lda_abs_x("buf_row")
    a.ror_a()
    a.ora_abs_x("buf_row")
    a.sta_abs_x("dil_cur")
    a.inx(); a.dey(); a.bne("fo_r_lp")

    a.ldx_imm(TAUNT_ROW_BYTES - 1)
    a.clc()
    a.label("fo_l_lp")
    a.lda_abs_x("buf_row")
    a.rol_a()
    a.ora_abs_x("dil_cur")
    a.sta_abs_x("dil_cur")
    a.dex(); a.bpl("fo_l_lp")

    # 2) Vertical dilation & Plane 1 upload
    a.lda_zp(ZP_ROW_IDX); a.bne("fo_row_ge1")
    a.ldx_imm(TAUNT_ROW_BYTES - 1)
    a.lda_zp(ZP_VRAM_OFF); a.cmp_imm(8); a.beq("fo_r0_ov")
    a.label("fo_r0_cp")
    a.lda_abs_x("dil_cur")
    a.sta_abs_x("out_row")
    a.dex(); a.bpl("fo_r0_cp")
    a.bra("fo_r0_up")
    a.label("fo_r0_ov")
    a.lda_abs_x("dil_cur")
    a.ora_abs_x("p1_ov0")
    a.sta_abs_x("out_row")
    a.dex(); a.bpl("fo_r0_ov")
    a.label("fo_r0_up")
    a.lda_zp(ZP_VRAM_OFF); a.clc(); a.adc_imm(15)
    a.jsr("upload_out_p1_a")
    a.bra("fo_shift_hist")

    a.label("fo_row_ge1")
    a.ldx_imm(TAUNT_ROW_BYTES - 1)
    a.label("fo_m_lp")
    a.lda_abs_x("dil_prev2")
    a.ora_abs_x("dil_prev")
    a.ora_abs_x("dil_cur")
    a.sta_abs_x("out_row")
    a.dex(); a.bpl("fo_m_lp")
    a.lda_zp(ZP_VRAM_OFF); a.cmp_imm(8); a.bne("fo_ge1_up")
    a.lda_zp(ZP_ROW_IDX); a.cmp_imm(1); a.bne("fo_ge1_up")
    a.ldx_imm(TAUNT_ROW_BYTES - 1)
    a.label("fo_r1_ov")
    a.lda_abs_x("out_row")
    a.ora_abs_x("p1_ov1")
    a.sta_abs_x("out_row")
    a.dex(); a.bpl("fo_r1_ov")
    a.label("fo_ge1_up")
    a.lda_zp(ZP_VRAM_OFF); a.clc(); a.adc_zp(ZP_ROW_IDX); a.adc_imm(15)
    a.jsr("upload_out_p1_a")

    # 3) Shift row history
    a.label("fo_shift_hist")
    a.ldx_imm(TAUNT_ROW_BYTES - 1)
    a.label("fo_sh_lp")
    a.lda_abs_x("dil_prev"); a.sta_abs_x("dil_prev2")
    a.lda_abs_x("dil_cur");  a.sta_abs_x("dil_prev")
    a.dex(); a.bpl("fo_sh_lp")

    a.inc_zp(ZP_ROW_IDX); a.lda_zp(ZP_ROW_IDX); a.cmp_imm(7)
    a.beq("rlr_done"); a.jmp("rlr_row_loop")
    a.label("rlr_done")

    # Flush row +6 (dil_prev2 | dil_prev -> VRAM[ZP_VRAM_OFF + 22]) and row +7 (dil_prev -> VRAM[ZP_VRAM_OFF + 23])
    a.ldx_imm(TAUNT_ROW_BYTES - 1)
    a.label("fo_t6_lp")
    a.lda_abs_x("dil_prev2")
    a.ora_abs_x("dil_prev")
    a.sta_abs_x("out_row")
    a.dex(); a.bpl("fo_t6_lp")
    a.lda_zp(ZP_VRAM_OFF); a.cmp_imm(1); a.bne("fo_t6_up")
    a.ldx_imm(TAUNT_ROW_BYTES - 1)
    a.label("fo_sv0_lp")
    a.lda_abs_x("out_row"); a.sta_abs_x("p1_ov0")
    a.dex(); a.bpl("fo_sv0_lp")
    a.label("fo_t6_up")
    a.lda_zp(ZP_VRAM_OFF); a.clc(); a.adc_imm(22)
    a.jsr("upload_out_p1_a")

    a.ldx_imm(TAUNT_ROW_BYTES - 1)
    a.label("fo_t7_lp")
    a.lda_abs_x("dil_prev")
    a.sta_abs_x("out_row")
    a.dex(); a.bpl("fo_t7_lp")
    a.lda_zp(ZP_VRAM_OFF); a.cmp_imm(1); a.bne("fo_t7_up")
    a.ldx_imm(TAUNT_ROW_BYTES - 1)
    a.label("fo_sv1_lp")
    a.lda_abs_x("out_row"); a.sta_abs_x("p1_ov1")
    a.dex(); a.bpl("fo_sv1_lp")
    a.label("fo_t7_up")
    a.lda_zp(ZP_VRAM_OFF); a.clc(); a.adc_imm(23)
    a.jsr("upload_out_p1_a")
    a.rts()

    a.label("upload_out_p1_a")
    a.clc()
    a.adc_imm(ATK_VRAM_SPR & 0xFF); a.sta_zp(ZP_PTR1)
    a.lda_imm(ATK_VRAM_SPR >> 8); a.adc_imm(0x00); a.sta_zp(ZP_PTR1 + 1)
    a.clx()
    a.label("uop_loop")
    a.jsr("vram_open_ptr1")
    a.lda_abs_x(("out_row", 1)); a.sta_abs(0x0002)
    a.lda_abs_x("out_row");      a.sta_abs(0x0003)
    a.lda_imm(0x40); a.jsr("vram_close_adv_a")
    a.inx(); a.inx()
    a.cpx_imm(TAUNT_NUM_SPR * 2)
    a.bne("uop_loop")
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
    a.lsr_zp(ZP_HI_BITS); a.emit(0x66, ZP_LO_BITS); a.dex(); a.bne("sh_loop")
    a.label("no_shift")
    a.lda_zp(ZP_CUR_X); a.lsr_a(); a.lsr_a(); a.lsr_a(); a.tax()
    a.lda_zp(ZP_HI_BITS); a.ora_abs_x("buf_row"); a.sta_abs_x("buf_row")
    a.lda_zp(ZP_LO_BITS); a.beq("dg_adv_x")
    a.inx(); a.cpx_imm(TAUNT_ROW_BYTES); a.bcs("dg_adv_x")
    a.ora_abs_x("buf_row"); a.sta_abs_x("buf_row")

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
    a.lda_zp(ZP_PTR1); a.clc(); a.emit_imm(0x69, ("lo", "font_table")); a.sta_zp(ZP_PTR1)
    a.lda_zp(ZP_PTR1 + 1); a.emit_imm(0x69, ("hi", "font_table")); a.sta_zp(ZP_PTR1 + 1)
    a.rts()

    _, font_bytes = subtitle_engine.build_font_table(subtitle_engine.get_font_chars_order(lang))
    a.label("font_table")
    a.emit(*font_bytes)

    a.label("buf_row_m1"); a.emit(0x00)
    a.label("buf_row");    a.emit(0x00)
    a.label("buf_row_p1"); a.emit(*([0x00] * (TAUNT_ROW_BYTES - 1)))
    a.label("dil_cur");    a.emit(*([0x00] * TAUNT_ROW_BYTES))
    a.label("dil_prev");   a.emit(*([0x00] * TAUNT_ROW_BYTES))
    a.label("dil_prev2");  a.emit(*([0x00] * TAUNT_ROW_BYTES))
    a.label("out_row");    a.emit(*([0x00] * TAUNT_ROW_BYTES))
    a.label("p1_ov0");     a.emit(*([0x00] * TAUNT_ROW_BYTES))
    a.label("p1_ov1");     a.emit(*([0x00] * TAUNT_ROW_BYTES))
    a.label("fo_min_sx");    a.emit(0xFF)
    a.label("fo_spr_first"); a.emit(0x00)
    a.label("fo_spr_cnt");   a.emit(TAUNT_NUM_SPR)
    a.label("atk_cur_y");    a.emit(ATK_SATB_Y)
    a.label("atk_menu_desc")
    a.emit(*make_cd_desc_local(ATK_MENU_NUM_SECS, ATK_MENU_ABS_SEC))

    # =======================================================================
    # Lookup Table + Cue Records + Encoded Strings
    # =======================================================================
    lookup_entries = []
    for cl in attacks_data["clips"]:
        cue_lbl = f"cue_{cl['id']}"
        keys = [(cl["bank_abs_sec"], cl["clip"])]
        for al in cl.get("aliases", []):
            keys.append((al["bank_abs_sec"], al["clip"]))
        for bank_sec, clip_idx in keys:
            rel = bank_sec - CD_BASE_OFFSET
            assert 0 <= rel <= 0xFFFF, f"rel_sec out of 16-bit range: {rel}"
            lookup_entries.append(((rel >> 8) & 0xFF, rel & 0xFF, clip_idx, cue_lbl))

    a.label("atk_lookup_tbl")
    for rel_mid, rel_lo, clip_idx, cue_lbl in lookup_entries:
        a.emit(rel_mid, rel_lo, clip_idx)
        a.emit_word(cue_lbl)
    a.emit(0xFF)

    str_pool = {}
    def get_str_lbl(text: str) -> str:
        if text not in str_pool:
            lbl = f"str_{len(str_pool)}"
            str_pool[text] = (lbl, encode_string(text, 192, lang=lang))
        return str_pool[text][0]

    for cl in attacks_data["clips"]:
        a.label(f"cue_{cl['id']}")
        single_cue = len(cl["cues"]) == 1
        for q in cl["cues"]:
            sds = max(0, min(250, int(round(q["start_sec"] * 10.0))))
            eds = max(sds + 1, min(254, int(round(q["end_sec"] * 10.0))))
            if single_cue and sds == 0:
                eds = max(eds, 16)
            has_l2 = 1 if q["line2"] else 0
            l1_lbl = get_str_lbl(q["line1"])
            l2_lbl = get_str_lbl(q["line2"]) if has_l2 else l1_lbl
            a.emit(sds, eds, has_l2)
            a.emit_word(l1_lbl)
            a.emit_word(l2_lbl)
        a.emit(0xFF)

    for _txt, (lbl, sbytes) in str_pool.items():
        a.label(lbl)
        a.emit(*sbytes)

    blob = a.link()
    assert len(blob) <= ATK_ENG_MAX_BYTES, (
        f"Attack engine+data too big: {len(blob)} > {ATK_ENG_MAX_BYTES}"
    )
    return blob, a.labels


def main(cfg=None, enable_subtitles: bool | None = None):
    if "--test" in sys.argv:
        run_unit_tests()
        return
    if cfg is None:
        cfg = get_lang_config("en")
    if enable_subtitles is None:
        enable_subtitles = ENABLE_ATTACK_SUBTITLES

    if not enable_subtitles:
        b0_blob, b0_labels = build_bank0_launcher_only_hooks()
        b0_tail_off = B0_HOOKS_ORIGIN - 0x6000
        b0_sec_off = b0_tail_off // 2048
        b0_in_sec = b0_tail_off % 2048
        assert b0_in_sec + len(b0_blob) <= 2048
        jmp_entry = bytes([0x4C, b0_labels["b0_atk_entry"] & 0xFF, b0_labels["b0_atk_entry"] >> 8])
        jmp_vsync = bytes([0x4C, b0_labels["b0_atk_vsync"] & 0xFF, b0_labels["b0_atk_vsync"] >> 8])
        jmp_pre   = bytes([0x4C, b0_labels["b0_atk_pre"] & 0xFF,   b0_labels["b0_atk_pre"] >> 8, 0xEA])

        with SectorPatcher(cfg.target_track2) as patcher:
            for mod_sec in ALL_TAUNT_MODULE_SECTORS:
                sec3 = patcher.get_sector(mod_sec + b0_sec_off)
                assert b0_in_sec > 0 and sec3[b0_in_sec - 1] in (0x00, 0xFF), (
                    f"mod {mod_sec} missing 0x00/0xFF terminator guard before ${B0_HOOKS_ORIGIN:04X}!"
                )
                tail = sec3[b0_in_sec : b0_in_sec + len(b0_blob)]
                assert all(b in (0x00, 0xFF) for b in tail), f"mod {mod_sec} Bank 0 tail not free at ${B0_HOOKS_ORIGIN:04X}!"
                patcher.patch(mod_sec + b0_sec_off, b0_in_sec, None, b0_blob, f"mod {mod_sec} Bank 0 launcher-only hooks")
                patcher.patch(mod_sec, 0x11, bytes([0x4C, 0x18, 0x41]), jmp_entry, f"mod {mod_sec} $6011 attack entry")
                patcher.patch(mod_sec, 0x61, bytes([0xA9, 0x0F, 0x85, 0xF7]), jmp_pre, f"mod {mod_sec} $6061 satb offset")
                patcher.patch(mod_sec, 0xBF, bytes([0x4C, 0xF1, 0x40]), jmp_vsync, f"mod {mod_sec} $60BF attack vsync")

        print(f"Battle Attack Launcher-Only Bank 0 Hooks ({len(b0_blob)} B @ ${B0_HOOKS_ORIGIN:04X}..${B0_HOOKS_ORIGIN+len(b0_blob)-1:04X}) injected across {len(ALL_TAUNT_MODULE_SECTORS)} modules; translated scripts preserved in battle_attacks.json")
        return

    attacks_json = cfg.resolve_file(cfg.subtitles_dir / "battle_attacks.json", ATTACKS_JSON)
    from config import load_battle_attacks
    attacks_data = load_battle_attacks(attacks_json)

    eng_blob, _ = build_attack_engine_and_data(attacks_data, lang=cfg.lang)
    assert len(eng_blob) <= ATK_ENG_MAX_BYTES - 2, f"Attack engine too big for cache sig: {len(eng_blob)}"
    padded_eng = eng_blob + bytes(ATK_ENG_MAX_BYTES - 2 - len(eng_blob)) + bytes([0xA7, 0x5B])

    b0_blob, b0_labels = build_bank0_hooks()
    print(f"Battle Attack Engine + 26-clip data: {len(eng_blob)} / {ATK_ENG_MAX_BYTES} B")
    print(f"Battle Attack Bank 0 Hooks: {len(b0_blob)} B @ ${B0_HOOKS_ORIGIN:04X}..${B0_HOOKS_ORIGIN+len(b0_blob)-1:04X}")

    with SectorPatcher(cfg.target_track2) as patcher:
        # 1. Write Shared Attack Engine + cue table to Track 02 sectors 17061..17062
        for s_off in range(ATK_ENG_NUM_SECS):
            chunk = padded_eng[s_off * 2048 : (s_off + 1) * 2048]
            patcher.patch(ATK_ENG_ABS_SEC + s_off, 0, None, chunk, f"attack engine sec+{s_off}")

        # 2. Patch Bank 0 of all 38 taunt/battle modules:
        #    - $7F80..$7FEB: self-contained Bank 0 hooks
        #    - $6011: JMP $4118        -> JMP b0_atk_entry
        #    - $6051: JMP $40F1        -> JMP b0_atk_load
        #    - $60BF: JMP $40F1        -> JMP b0_atk_vsync
        #    - ~$69D3: JSR $4813       -> JSR b0_atk_play
        jmp_entry = bytes([0x4C, b0_labels["b0_atk_entry"] & 0xFF, b0_labels["b0_atk_entry"] >> 8])
        jmp_load  = bytes([0x4C, b0_labels["b0_atk_load"] & 0xFF,  b0_labels["b0_atk_load"] >> 8])
        jmp_vsync = bytes([0x4C, b0_labels["b0_atk_vsync"] & 0xFF, b0_labels["b0_atk_vsync"] >> 8])
        jmp_pre   = bytes([0x4C, b0_labels["b0_atk_pre"] & 0xFF,   b0_labels["b0_atk_pre"] >> 8, 0xEA])
        jsr_play  = bytes([0x20, b0_labels["b0_atk_play"] & 0xFF,  b0_labels["b0_atk_play"] >> 8])

        b0_tail_off = B0_HOOKS_ORIGIN - 0x6000  # 0x1F80 inside Bank 0 (sector +3 @ 0x780)
        b0_sec_off = b0_tail_off // 2048
        b0_in_sec = b0_tail_off % 2048
        assert b0_in_sec + len(b0_blob) <= 2048

        for mod_sec in ALL_TAUNT_MODULE_SECTORS:
            sec3 = patcher.get_sector(mod_sec + b0_sec_off)
            assert b0_in_sec > 0 and sec3[b0_in_sec - 1] in (0x00, 0xFF), (
                f"mod {mod_sec} missing 0x00/0xFF terminator guard before ${B0_HOOKS_ORIGIN:04X}!"
            )
            tail = sec3[b0_in_sec : b0_in_sec + len(b0_blob)]
            assert all(b in (0x00, 0xFF) for b in tail), f"mod {mod_sec} Bank 0 tail not free at ${B0_HOOKS_ORIGIN:04X}!"
            patcher.patch(mod_sec + b0_sec_off, b0_in_sec, None, b0_blob, f"mod {mod_sec} Bank 0 attack hooks")

            patcher.patch(mod_sec, 0x11, bytes([0x4C, 0x18, 0x41]), jmp_entry, f"mod {mod_sec} $6011 attack entry")
            b0 = bytearray()
            for off in range(4):
                b0.extend(patcher.get_sector(mod_sec + off))
            load_idx = bytes(b0).find(b"\x4C\xF1\x40", 0x40, 0x60)
            assert load_idx != -1, f"Missing $6051 JMP $40F1 in mod {mod_sec}"
            patcher.patch(mod_sec, load_idx, bytes([0x4C, 0xF1, 0x40]), jmp_load, f"mod {mod_sec} $6051 attack load")
            patcher.patch(mod_sec, 0x61, bytes([0xA9, 0x0F, 0x85, 0xF7]), jmp_pre, f"mod {mod_sec} $6061 satb offset")
            patcher.patch(mod_sec, 0xBF, bytes([0x4C, 0xF1, 0x40]), jmp_vsync, f"mod {mod_sec} $60BF attack vsync")
            idx = bytes(b0).find(b"\x8d\x0c\x35\x20\x13\x48", 0x900, 0xB00)
            assert idx != -1, f"Missing 8D 0C 35 20 13 48 in mod {mod_sec}"
            p_off = idx + 3
            patcher.patch(mod_sec + (p_off // 2048), p_off % 2048, bytes([0x20, 0x13, 0x48]), jsr_play, f"mod {mod_sec} script JSR $4813")

    print(f"Patched Track 02 sectors {ATK_ENG_ABS_SEC}..{ATK_ENG_ABS_SEC+ATK_ENG_NUM_SECS-1} and Bank 0 across {len(ALL_TAUNT_MODULE_SECTORS)} modules!")


# ---------------------------------------------------------------------------
# HuC6280 VM Unit Tests (--test)
# ---------------------------------------------------------------------------
def run_unit_tests():
    with open(ATTACKS_JSON, "r", encoding="utf-8") as f:
        attacks_data = json.load(f)

    eng_blob, labels = build_attack_engine_and_data(attacks_data)
    padded_eng = eng_blob + bytes(ATK_ENG_MAX_BYTES - 2 - len(eng_blob)) + bytes([0xA7, 0x5B])
    b0_blob, b0_labels = build_bank0_hooks()

    def make_vm(satb_hi: int = 0x7F):
        vm = subtitle_engine.MiniVM6280()
        vm.banks[0x68 + ATK_ENG_BANK_OFF] = bytearray(0x2000)
        vm.banks[0x68 + ATK_ENG_BANK_OFF][ATK_ENG_ORIGIN - 0xA000 : ATK_ENG_ORIGIN - 0xA000 + len(padded_eng)] = padded_eng
        vm.banks[0x70] = bytearray(0x2000)
        vm.mpr6_bank = 0x6A
        vm.mpr5_bank = 0x6A
        vm.write_zp(0x51, 0x68)
        vm.write_zp(0x5E, satb_hi)
        vm.write_zp(0xF7, 0x05)
        vm.mem[B0_HOOKS_ORIGIN : B0_HOOKS_ORIGIN + len(b0_blob)] = b0_blob
        vm.mem[0x3545:0x4000] = bytearray([0xAA] * (0x4000 - 0x3545))
        vm.mem[0x4813] = 0x60  # RTS stub
        vm.mem[0x40F1] = 0x60  # RTS stub
        vm.mem[0x4118] = 0x60  # RTS stub
        vm.mem[0x4884] = 0x60  # RTS stub
        vm.mem[0x4300] = 0x60  # RTS stub
        vm.mem[0x42F4] = 0x60  # RTS stub
        vm.mem[0x5327] = 0x60  # RTS stub
        vm.mem[0x43D5] = 0x60  # RTS stub
        vm.mem[0x5402] = 0x60  # RTS stub
        vm.mem[0xE009] = 0x60  # CD_READ stub
        vm.mem[0x2680] = 0x60  # #66 HUD VSync helper stub
        return vm

    def setup_ad_trans(vm, bank_abs_sec: int, clip_idx: int):
        rel = bank_abs_sec - CD_BASE_OFFSET
        slot_addr = 0xC100
        vm.banks[0x70][slot_addr - 0xC000 : slot_addr - 0xC000 + 5] = bytes([
            0x00, (rel >> 16) & 0xFF, (rel >> 8) & 0xFF, rel & 0xFF, 32
        ])
        p5 = slot_addr + 5
        vm.mem[0x3019] = p5 & 0xFF
        vm.mem[0x301A] = p5 >> 8
        vm.mem[0x301B] = 0x70
        vm.mem[0x3511] = clip_idx

    # Test 1: Matching spoken attack clip (Cell1 s2 c1 = bank 25917, clip 1, start_ds=55)
    vm = make_vm(satb_hi=0x7F)
    setup_ad_trans(vm, 25917, 1)
    vm.call(b0_labels["b0_atk_play"])
    assert vm.mem[ATK_SUB_ACTIVE] == 1
    assert vm.mpr5_bank == 0x6A and vm.mpr6_bank == 0x6A, "MPR5/6 not restored!"
    assert vm.mem[0x3545:0x4000] == bytearray([0xAA] * (0x4000 - 0x3545)), "Touched $3545..$3FFF!"

    # Test 2: SFX pass-through does NOT cancel active spoken clip
    setup_ad_trans(vm, 25917, 0)  # c0 is not in subtitled table
    vm.call(b0_labels["b0_atk_play"])
    assert vm.mem[ATK_SUB_ACTIVE] == 1

    # Test 3: VSync tick advances to ds=55 -> 3-stage sliced render completes into SATB $7F00..$7F2F (Y=76, trimmed + full 8-dir outline)
    vm.adpcm_status = 1
    peak_steps = 0
    for f in range(345):
        vm.write_zp(0x5C, f & 0xFF)
        st = vm.call(b0_labels["b0_atk_vsync"])
        peak_steps = max(peak_steps, st)
    assert peak_steps < 26000, f"Single-frame b0_atk_vsync too slow: {peak_steps} insns!"
    assert vm.banks[0x68 + ATK_ENG_BANK_OFF][labels["atk_visible"] - 0xA000] == 1
    spr_cnt = vm.banks[0x68 + ATK_ENG_BANK_OFF][labels["fo_spr_cnt"] - 0xA000]
    assert 2 <= spr_cnt <= TAUNT_NUM_SPR and spr_cnt % 2 == 0, f"Unexpected fo_spr_cnt={spr_cnt}"
    assert vm.vram[0x7F00] == ATK_SATB_Y, f"Expected SATB $7F00 Y={ATK_SATB_Y}, got {vm.vram[0x7F00]}"
    for s in range(spr_cnt, TAUNT_NUM_SPR):
        assert vm.vram[0x7F00 + s * 4] == 0, f"Unused slot s{s} not zeroed in SATB!"
    # Top outline row above text (row 16 for 2-line, row 19 for 1-line) & Plane 2 clean
    assert any(vm.vram[ATK_VRAM_SPR + s * 64 + r] != 0 for s in range(TAUNT_NUM_SPR) for r in (16, 19)), "full_outline top row missing in Plane 1!"
    assert all(vm.vram[ATK_VRAM_SPR + s * 64 + r] == 0 for s in range(TAUNT_NUM_SPR) for r in range(32, 48)), "full_outline Plane 2 must remain 0!"

    # Test 4: Hardware EOF (adpcm_status=0) auto-hides & clears SATB (atk_ds >= 16)
    vm.adpcm_status = 0
    vm.write_zp(0x5C, 346 & 0xFF)
    vm.call(b0_labels["b0_atk_vsync"])
    assert vm.mem[ATK_SUB_ACTIVE] == 0
    assert vm.vram[0x7F00] == 0, "SATB $7F00 not cleared on EOF!"

    # Test 5: Direct TH_MODE == 4 invocation with $5E=$0F (SATB $0F00..$0F2F inside #66 menu -> Y=231, 1-line outline rows 3..11)
    # Also verify queued Frame-0 render (no synchronous SATB emit inside atk_on_play) + 1.6s EOF hold!
    vm = make_vm(satb_hi=0x0F)
    vm.mem[TH_MODE] = 4
    vm.mem[ATK_IN_SCENE] = 0
    setup_ad_trans(vm, 25053, 13)  # Tao1 s1 c13 (start_ds=0 -> queued for sliced render)
    vm.call(b0_labels["b0_atk_play"])
    assert vm.mem[ATK_SUB_ACTIVE] == 1
    assert vm.banks[0x68 + ATK_ENG_BANK_OFF][labels["atk_visible"] - 0xA000] == 0
    assert vm.banks[0x68 + ATK_ENG_BANK_OFF][labels["atk_rnd_stg"] - 0xA000] == 1
    vm.adpcm_status = 1
    for f in range(3):
        vm.write_zp(0x5C, f & 0xFF)
        vm.call(b0_labels["b0_atk_vsync"])
    assert vm.banks[0x68 + ATK_ENG_BANK_OFF][labels["atk_visible"] - 0xA000] == 1
    assert vm.vram[0x0F00] == ATK_MENU_SATB_Y, f"Expected SATB $0F00 Y={ATK_MENU_SATB_Y}, got {vm.vram[0x0F00]}"
    assert any(vm.vram[ATK_VRAM_SPR + 4 + (s * 64) + r] != 0 for s in range(TAUNT_NUM_SPR) for r in range(7)), "No plane 0 sprite pixels!"
    assert any(vm.vram[ATK_VRAM_SPR + 19 + (s * 64)] != 0 for s in range(TAUNT_NUM_SPR)), "No top full_outline row 3 in Plane 1!"
    assert any(vm.vram[ATK_VRAM_SPR + 27 + (s * 64)] != 0 for s in range(TAUNT_NUM_SPR)), "No bottom full_outline row 11 in Plane 1!"
    # Short-clip EOF hold: while atk_ds < 16, hardware EOF must NOT hide subtitle yet
    vm.adpcm_status = 0
    vm.write_zp(0x5C, 4)
    vm.call(b0_labels["b0_atk_vsync"])
    assert vm.mem[ATK_SUB_ACTIVE] == 1 and vm.banks[0x68 + ATK_ENG_BANK_OFF][labels["atk_visible"] - 0xA000] == 1
    # Story Mode ($TH_MODE=0) scene exit ($264B != 0) MUST immediately clear ATK_SUB_ACTIVE & SATB
    vm.mem[TH_MODE] = 0
    vm.mem[0x264B] = 1
    vm.call(b0_labels["b0_atk_vsync"])
    assert vm.mem[ATK_SUB_ACTIVE] == 0 and vm.vram[0x0F00] == 0

    # Test 6: Bank 0 entry, load, & conditional b0_atk_pre hooks
    vm = make_vm(satb_hi=0x7F)
    vm.mem[TH_MODE] = 4
    vm.write_zp(0x53, 0x00); vm.write_zp(0x54, 0x80)
    vm.call(b0_labels["b0_atk_entry"])
    assert vm.read_zp(0x53) == 0x14 and vm.read_zp(0x54) == 0x60, "b0_atk_entry did not redirect $53/$54 to $6014!"
    vm.mem[ATK_SUB_ACTIVE] = 1
    vm.call(b0_labels["b0_atk_load"])
    assert vm.mem[ATK_SUB_ACTIVE] == 0 and vm.mpr5_bank == 0x6A
    vm.mem[0x6065] = 0x60  # RTS stub
    # TH_MODE=0, ATK_SUB_ACTIVE=0 -> must leave $60 untouched!
    vm.mem[TH_MODE] = 0; vm.mem[ATK_SUB_ACTIVE] = 0; vm.write_zp(0x60, 0x12)
    vm.call(b0_labels["b0_atk_pre"])
    assert vm.read_zp(0x60) == 0x12 and vm.read_zp(0xF7) == 0x0F
    # TH_MODE=0, ATK_SUB_ACTIVE=1 -> must reserve $60=$30!
    vm.mem[ATK_SUB_ACTIVE] = 1; vm.write_zp(0x60, 0x12)
    vm.call(b0_labels["b0_atk_pre"])
    assert vm.read_zp(0x60) == 0x30 and vm.read_zp(0xF7) == 0x0F
    # TH_MODE=4 -> must reserve $60=$30!
    vm.mem[TH_MODE] = 4; vm.mem[ATK_SUB_ACTIVE] = 0; vm.write_zp(0x60, 0x12)
    vm.call(b0_labels["b0_atk_pre"])
    assert vm.read_zp(0x60) == 0x30 and vm.read_zp(0xF7) == 0x0F

    # Test 7: Natural scene exit ($264B != 0) & RUN/II early exit when TH_MODE == 4 and ATK_IN_SCENE == 1
    vm = make_vm(satb_hi=0x7F)
    vm.mem[TH_MODE] = 4
    vm.mem[ATK_IN_SCENE] = 1
    vm.mem[0x264B] = 1
    vm.call(b0_labels["b0_atk_vsync"])
    assert vm.mem[ATK_IN_SCENE] == 0
    exp_ptr = labels["atk_menu_desc"]
    assert vm.read_zp(0x7E) == (exp_ptr & 0xFF) and vm.read_zp(0x7F) == (exp_ptr >> 8) and vm.read_zp(0x80) == ATK_ENG_BANK_OFF

    vm = make_vm(satb_hi=0x7F)
    vm.mem[TH_MODE] = 4
    vm.mem[ATK_IN_SCENE] = 1
    vm.mem[ATK_WARMUP] = 0
    vm.mem[0x222D] = 0x08  # RUN pressed
    vm.call(b0_labels["b0_atk_vsync"])
    assert vm.mem[ATK_IN_SCENE] == 0 and vm.mem[0x264B] == 1
    assert vm.read_zp(0x53) == 0xF1 and vm.read_zp(0x54) == 0x40 and vm.read_zp(0x5A) == 0

    # Test 8: Launcher-only hooks (ENABLE_ATTACK_SUBTITLES=False): Story Mode passthrough, #66 entry/Display ON, $2680 HUD tick, natural & RUN exit ($80=0)
    lo_blob, lo_labels = build_bank0_launcher_only_hooks()
    vm = make_vm(satb_hi=0x7F)
    vm.mem[B0_HOOKS_ORIGIN : B0_HOOKS_ORIGIN + len(lo_blob)] = lo_blob
    # Story Mode passthrough (TH_MODE=0) -> must NOT call $2680
    vm.mem[TH_MODE] = 0
    vm.write_zp(0x53, 0x00); vm.write_zp(0x54, 0x80)
    vm.call(lo_labels["b0_atk_entry"])
    assert vm.read_zp(0x53) == 0x00 and vm.read_zp(0x54) == 0x80
    # #66 entry redirect ($53/$54 -> $6014)
    vm.mem[TH_MODE] = 4
    vm.call(lo_labels["b0_atk_entry"])
    assert vm.read_zp(0x53) == 0x14 and vm.read_zp(0x54) == 0x60
    # Active #66 frame calls $2680 in Work RAM
    vm.mem[ATK_IN_SCENE] = 1; vm.mem[0x264B] = 0; vm.mem[ATK_WARMUP] = 1
    vm.mem[0x2680] = 0x60  # RTS at $2680
    vm.call(lo_labels["b0_atk_vsync"])
    # Natural exit -> b0_menu_desc with $80 = 0
    vm.mem[ATK_IN_SCENE] = 1; vm.mem[0x264B] = 1
    vm.call(lo_labels["b0_atk_vsync"])
    assert vm.mem[ATK_IN_SCENE] == 0
    assert vm.read_zp(0x7E) == (lo_labels["b0_menu_desc"] & 0xFF)
    assert vm.read_zp(0x7F) == (lo_labels["b0_menu_desc"] >> 8)
    assert vm.read_zp(0x80) == 0x00
    # RUN early exit -> $264B=1, $53/$54=$40F1, $80=0
    vm.mem[ATK_IN_SCENE] = 1; vm.mem[0x264B] = 0; vm.mem[ATK_WARMUP] = 0; vm.mem[0x222D] = 0x08
    vm.call(lo_labels["b0_atk_vsync"])
    assert vm.mem[ATK_IN_SCENE] == 0 and vm.mem[0x264B] == 1
    assert vm.read_zp(0x53) == 0xF1 and vm.read_zp(0x54) == 0x40 and vm.read_zp(0x80) == 0x00

    print("ALL 8 patch_battle_attacks.py VM UNIT TESTS PASSED!")


if __name__ == "__main__":
    if "--test" in sys.argv:
        run_unit_tests()
    else:
        main()
