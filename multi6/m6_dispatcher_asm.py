"""
m6_dispatcher_asm.py - HuC6280 assembly for the Multi-6 runtime (Expanded Track 02, +4,500 secs):
  1. Combined Resident Trampoline (@ $4000..$4066 in Bank $87, <= 103 B):
       - m6_cd_play_hook: BCD +01:00:00 minute shift on MSF CD_PLAY ($423A -> $E012)
       - m6_cd_read_hook: 124-sector-safe CD_READ hook ($4203 + 98 cutscene loaders + Sec 44388)
  2. Cached Dispatcher + Sorted LBA Patch Table (@ $D800..$DFFF in Bank $86, M6_BASE + 0)
  3. Boot Hook (@ $6380 in Sector 231: installs trampoline, reads BRAM, syncs font & Sec 235..237)
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

from patch_theater_mode import Asm6280Ex
from multi6.config_multi6 import (
    BOOT_HOOK_ADDR,
    BRAM_FILENAME,
    DISPATCH_ADDR,
    DISPATCH_BANK,
    DISPATCH_SIG_ADDR,
    DISPATCH_SIG_BYTES,
    M6_BASE_REL_HI,
    M6_BASE_REL_LBA,
    M6_GLYPHS_SEC,
    RAM_BRAM_TMP0,
    RAM_BRAM_TMP1,
    RAM_LANG_ID,
    RAM_LOADED_FONT_LANG,
    RAM_NUM_LANGS,
    RAM_OPTIONS_DIRTY,
    RAM_SAVED_F8,
    RAM_SUB_DISABLE,
    RES_FONT_EXT_ADDR,
    RES_FONT_EXT_LEN,
    RES_TRAMPOLINE_ADDR,
)


class AsmM6(Asm6280Ex):
    """Minimal HuC6280 opcode additions for Multi-6 runtime (isolated in multi6/)."""
    def lda_zp_x(self, z):  self.emit(0xB5, z & 0xFF)
    def sta_zp_x(self, z):  self.emit(0x95, z & 0xFF)
    def sta_abs_y(self, a): self.emit_abs(0x99, a)
    def sed(self):          self.emit(0xF8)
    def cld(self):          self.emit(0xD8)


# Scratchpad variables at the end of Bank $86 ($DFD0..$DFEB, right before "M6" at $DFFE)
VAR_ORIG_F8   = 0xDFD0  # 8 bytes: saved caller $F8..$FF
VAR_ORIG_F9   = 0xDFD1
VAR_ORIG_FA   = 0xDFD2
VAR_ORIG_FB   = 0xDFD3
VAR_ORIG_FC   = 0xDFD4
VAR_ORIG_FD   = 0xDFD5
VAR_ORIG_FE   = 0xDFD6
VAR_ORIG_FF   = 0xDFD7
VAR_REQ_END_L = 0xDFD8  # 2 bytes: req_start + req_cnt
VAR_REQ_END_H = 0xDFD9
VAR_RUN_LBA_L = 0xDFDA  # 2 bytes: current table run_lba
VAR_RUN_LBA_H = 0xDFDB
VAR_RUN_CNT   = 0xDFDC  # 1 byte:  current table run_cnt
VAR_M6_BASE_L = 0xDFDD  # 2 bytes: current table m6_base_idx
VAR_M6_BASE_H = 0xDFDE
VAR_RUN_END_L = 0xDFDF  # 2 bytes: run_lba + run_cnt
VAR_RUN_END_H = 0xDFE0
VAR_OV_START_L = 0xDFE1 # 2 bytes: max(req_start, run_lba)
VAR_OV_START_H = 0xDFE2
VAR_OV_CNT    = 0xDFE3  # 1 byte:  overlap sector count
VAR_IN_REQ    = 0xDFE4  # 1 byte:  ov_start - req_start
VAR_IN_RUN    = 0xDFE5  # 1 byte:  ov_start - run_lba
VAR_M6_LBA_L  = 0xDFE6  # 2 bytes: 16-bit expanded Track 02 logical LBA ($AD00..$BE18)
VAR_M6_LBA_H  = 0xDFE7
VAR_CUR_K     = 0xDFE9  # 1 byte:  loop index 0..ov_cnt-1
VAR_SAVED_ZP0 = 0xDFEA  # 2 bytes: saved $DC/$DD
VAR_SAVED_ZP1 = 0xDFEB

ZP_TBL_PTR    = 0xDC    # Transient 2-byte ZP pointer (saved/restored around dispatch)


def _emit_load_m6_sec(a: AsmM6, rel_sec_in_m6: int, dst_addr: int):
    """Emits CD_READ (_dh=$01, 1 sector) from M6_BASE_REL_LBA + rel_sec_in_m6 -> dst_addr."""
    lba = M6_BASE_REL_LBA + rel_sec_in_m6
    assert lba <= 0xFFFF
    a.lda_imm(0x01); a.sta_zp(0xF8)
    a.stz_zp(0xF9)
    a.lda_imm(dst_addr & 0xFF); a.sta_zp(0xFA)
    a.lda_imm((dst_addr >> 8) & 0xFF); a.sta_zp(0xFB)
    a.stz_zp(0xFC)
    a.lda_imm((lba >> 8) & 0xFF); a.sta_zp(0xFD)
    a.lda_imm(lba & 0xFF);        a.sta_zp(0xFE)
    a.lda_imm(0x01); a.sta_zp(0xFF)
    a.jsr(0xE009)


# ---------------------------------------------------------------------------
# 1. Combined Resident Trampoline (@ $4000..$4066 in Bank $87, <= 103 bytes)
# ---------------------------------------------------------------------------
def build_resident_trampoline() -> tuple[bytes, int, int]:
    """
    Installed into dead one-time boot code ($4000..$4066) by Sector 231 at boot.
    Returns (blob, cd_read_addr, cd_play_addr):
      - m6_cd_play_hook: compensates +4,500-sector (+01:00:00) Track 02 expansion
        on all MSF CD_PLAY ($E012) calls via BCD +1 minute on Start ($F8) & End ($FC).
      - m6_cd_read_hook: 124-sector-safe CD_READ hook ($4203, 98 cutscene loaders, Sec 44388).
    """
    a = AsmM6(RES_TRAMPOLINE_ADDR)

    # --- Entry 1: m6_cd_play_hook (replaces JSR $E012 at $423A) ---
    a.label("m6_cd_play_hook")
    # HuC6280 BBR6 $FB, do_cd_play: bit 6 ($40) is set ONLY in MSF mode (0 for LBA $00 / Track# $80)!
    a.emit(0x6F, 0xFB, 15)  # BBR6 $FB, +15 -> skips exact 15-byte BCD block to do_cd_play
    a.sed()                 # Hardware BCD mode (1 B)
    a.clc()                 # (1 B)
    a.lda_zp(0xF8)          # Start minutes BCD (2 B)
    a.adc_imm(0x01)         # +01:00:00 (2 B; carry stays 0 for <99 min)
    a.sta_zp(0xF8)          # (2 B)
    a.lda_zp(0xFC)          # End minutes BCD (2 B)
    a.adc_imm(0x01)         # +01:00:00 (2 B)
    a.sta_zp(0xFC)          # (2 B) -> wait: 1+1+2+2+2+2+2+2+1 = 15 B!
    a.cld()                 # (1 B)
    a.label("do_cd_play")
    a.jmp(0xE012)           # BIOS CD_PLAY

    # --- Entry 2: m6_cd_read_hook (replaces JSR $E009 at $4203, cutscene loaders, Sec 44388) ---
    a.label("m6_cd_read_hook")
    # Fast path: LANG_ID==0 AND SUB_DISABLE==0, or read targets Multi-6 expansion ($FD >= $AD)
    a.lda_abs(RAM_LANG_ID)
    a.ora_abs(RAM_SUB_DISABLE)
    a.beq("orig_read")
    a.lda_zp(0xFD)
    a.cmp_imm(M6_BASE_REL_HI)
    a.bcs("orig_read")

    # Save caller's intact $F8..$FF BEFORE base CD_READ or evicted reload can mutate them!
    a.emit(0x73, 0xF8, 0x20, RAM_SAVED_F8 & 0xFF, (RAM_SAVED_F8 >> 8) & 0xFF, 0x08, 0x00)

    # Case B (_dh != $00): execute base Track 02 CD_READ FIRST in safe Bank $87!
    a.lda_zp(0xFF)
    a.beq("enter_m6")
    a.jsr(0xE009)           # syscard3 CD_READ returns A=0 (Z=1) on success, A!=0 (Z=0) on error
    a.bne("ret_a")

    a.label("enter_m6")
    # Map Bank $86 into MPR6 ($C000..$DFFF), preserving caller's MPR6
    a.emit(0x43, 0x40); a.pha()
    a.lda_imm(DISPATCH_BANK); a.emit(0x53, 0x40)

    # Verify "M6" cache signature at $DFFE..$DFFF; reload M6_BASE+0 -> $D800 if evicted
    a.lda_abs(DISPATCH_SIG_ADDR)
    a.cmp_imm(DISPATCH_SIG_BYTES[0])
    a.bne("evicted")
    a.lda_abs(DISPATCH_SIG_ADDR + 1)
    a.cmp_imm(DISPATCH_SIG_BYTES[1])
    a.beq("call_disp")

    a.label("evicted")
    a.emit(0x73)  # TII m6_s0_zp, $20F8, $0008
    a.emit_lo_byte("m6_s0_zp"); a.emit_hi_byte("m6_s0_zp")
    a.emit(0xF8, 0x20, 0x08, 0x00)
    a.jsr(0xE009)

    a.label("call_disp")
    # Returns C=0 (Case B done / SUB_DISABLE skipped -> return A=0!) or C=1 (Case A -> JMP $E009!)
    a.jsr(DISPATCH_ADDR)
    a.pla(); a.emit(0x53, 0x40)  # restore caller's MPR6 (preserves Carry!)
    a.bcs("orig_read")
    a.cla()                      # Return A=0 (CD_READ success!)
    a.label("ret_a")
    a.rts()

    a.label("orig_read")
    a.jmp(0xE009)

    a.label("m6_s0_zp")
    a.emit(
        0x01, 0x00,
        DISPATCH_ADDR & 0xFF, (DISPATCH_ADDR >> 8) & 0xFF,
        0x00, (M6_BASE_REL_LBA >> 8) & 0xFF, M6_BASE_REL_LBA & 0xFF,
        0x01,
    )

    blob = a.link()
    assert len(blob) <= 103, f"Combined resident trampoline too large: {len(blob)} > 103 B"
    return blob, a.labels["m6_cd_read_hook"], a.labels["m6_cd_play_hook"]


# ---------------------------------------------------------------------------
# 2. Cached Dispatcher Sector (M6_BASE + 0 -> Bank $86 @ $D800..$DFFF)
# ---------------------------------------------------------------------------
def build_dispatcher_sector(patch_table_bytes: bytes) -> bytes:
    """
    Assembles M6_BASE + 0 (exact 2048 B):
      $D800: JMP m6_dispatch      (restores $F8..$FF from $2678..$267F)
      $D803: JMP m6_sync_font
      $D806: JMP m6_bram_save
      $D809: JMP m6_bram_load
      $D80C: JMP m6_dispatch_raw  (uses caller's intact $F8..$FF directly, e.g. boot Sec 235..237)
    """
    a = AsmM6(DISPATCH_ADDR)

    a.jmp("m6_dispatch")      # $D800
    a.jmp("m6_sync_font")     # $D803
    a.jmp("m6_bram_save")     # $D806
    a.jmp("m6_bram_load")     # $D809
    a.jmp("m6_dispatch_raw")  # $D80C

    # -----------------------------------------------------------------------
    # m6_dispatch: Restores caller's intact $F8..$FF from $2678..$267F
    # -----------------------------------------------------------------------
    a.label("m6_dispatch")
    a.ldx_imm(0x07)
    a.label("load_sv_lp")
    a.lda_abs_x(RAM_SAVED_F8)
    a.sta_zp_x(0xF8)
    a.dex()
    a.bpl("load_sv_lp")

    a.label("m6_dispatch_raw")
    # 1. Cutscene SUB_DISABLE check: _dh==$00 && _bl==$45 && _bh==$35 && SUB_DISABLE!=0
    a.lda_zp(0xFF)
    a.bne("not_sub_dis")
    a.lda_zp(0xFA)
    a.cmp_imm(0x45)
    a.bne("not_sub_dis")
    a.lda_zp(0xFB)
    a.cmp_imm(0x35)
    a.bne("not_sub_dis")
    a.lda_abs(RAM_SUB_DISABLE)
    a.beq("not_sub_dis")
    # Write "STZ $3549; RTS" ($9C $49 $35 $60) at $355C and return A=0 (skip CD_READ!)
    a.lda_imm(0x9C); a.sta_abs(0x355C)
    a.lda_imm(0x49); a.sta_abs(0x355D)
    a.lda_imm(0x35); a.sta_abs(0x355E)
    a.lda_imm(0x60); a.sta_abs(0x355F)
    a.stz_abs(0x3549)
    a.clc()
    a.cla()
    a.rts()

    a.label("not_sub_dis")
    # If LANG_ID == 0 (only SUB_DISABLE was set): Case A returns C=1 (do CD_READ), Case B returns C=0, A=0
    a.lda_abs(RAM_LANG_ID)
    a.bne("lang_active")
    a.lda_zp(0xFF)
    a.beq("ret_do_case_a")
    a.clc()
    a.cla()
    a.rts()
    a.label("ret_do_case_a")
    a.sec()
    a.rts()

    a.label("lang_active")
    # Save caller's intact $F8..$FF into VAR_ORIG_F8..VAR_ORIG_FF
    a.ldx_imm(0x07)
    a.label("sv_orig_lp")
    a.lda_zp_x(0xF8)
    a.sta_abs_x(VAR_ORIG_F8)
    a.dex()
    a.bpl("sv_orig_lp")

    # Save transient ZP pointer $DC/$DD
    a.lda_zp(ZP_TBL_PTR);     a.sta_abs(VAR_SAVED_ZP0)
    a.lda_zp(ZP_TBL_PTR + 1); a.sta_abs(VAR_SAVED_ZP1)

    # Check mode _dh ($FF):
    #   _dh == $00 -> Case A: byte-mode local RAM (resolve LBA into $FD/$FE, return A=1 -> trampoline JMP $E009)
    #   _dh == $01..$06 -> Case B: sector-mode post-read overlay from M6_BASE, return A=0
    a.lda_abs(VAR_ORIG_FF)
    a.bne("case_b_check")

    # --- Case A: 1-shot LBA redirect for _dh == $00 ---
    a.lda_imm_lo("patch_table"); a.sta_zp(ZP_TBL_PTR)
    a.lda_imm_hi("patch_table"); a.sta_zp(ZP_TBL_PTR + 1)

    a.label("ca_loop")
    a.cly()
    a.lda_ind_y(ZP_TBL_PTR); a.sta_abs(VAR_RUN_LBA_L)
    a.iny()
    a.lda_ind_y(ZP_TBL_PTR); a.sta_abs(VAR_RUN_LBA_H)
    a.cmp_imm(0xFF)
    a.bne("ca_not_end")
    a.lda_abs(VAR_RUN_LBA_L)
    a.cmp_imm(0xFF)
    a.beq("ca_not_found")

    a.label("ca_not_end")
    a.lda_abs(VAR_ORIG_FE)
    a.sec()
    a.sbc_abs(VAR_RUN_LBA_L)
    a.sta_abs(VAR_IN_RUN)
    a.lda_abs(VAR_ORIG_FD)
    a.sbc_abs(VAR_RUN_LBA_H)
    a.bcc("ca_not_found")
    a.bne("ca_next")

    a.iny()  # Y=2
    a.lda_ind_y(ZP_TBL_PTR)
    a.sta_abs(VAR_RUN_CNT)
    a.lda_abs(VAR_IN_RUN)
    a.cmp_abs(VAR_RUN_CNT)
    a.bcs("ca_next")

    # FOUND! Read m6_base (Y=3,4) and compute 16-bit expanded Track 02 LBA
    a.iny()  # Y=3
    a.lda_ind_y(ZP_TBL_PTR); a.sta_abs(VAR_M6_BASE_L)
    a.iny()  # Y=4
    a.lda_ind_y(ZP_TBL_PTR); a.sta_abs(VAR_M6_BASE_H)
    a.jsr("calc_m6_lba")
    a.stz_abs(VAR_ORIG_FC)
    a.lda_abs(VAR_M6_LBA_H); a.sta_abs(VAR_ORIG_FD)
    a.lda_abs(VAR_M6_LBA_L); a.sta_abs(VAR_ORIG_FE)
    a.lda_imm(0x01)  # Signal trampoline: execute JMP $E009 with updated $FD/$FE!
    a.jmp("disp_exit_keep_a")

    a.label("ca_next")
    a.jsr("adv_tbl_ptr")
    a.bra("ca_loop")

    a.label("ca_not_found")
    a.lda_imm(0x01)  # Not localized -> trampoline executes JMP $E009 with original $FD/$FE
    a.jmp("disp_exit_keep_a")

    # --- Case B: Post-read overlay (_dh == $01..$06; base Track 02 CD_READ already ran in Bank $87!) ---
    a.label("case_b_check")
    a.cmp_imm(0x07)
    a.bcc("cb_read_ok")
    a.cla()
    a.jmp("disp_exit_keep_a")

    a.label("cb_read_ok")
    # Compute req_end = req_start + req_cnt (16-bit)
    a.lda_abs(VAR_ORIG_FE)
    a.clc()
    a.adc_abs(VAR_ORIG_F8)
    a.sta_abs(VAR_REQ_END_L)
    a.lda_abs(VAR_ORIG_FD)
    a.adc_imm(0x00)
    a.sta_abs(VAR_REQ_END_H)

    a.lda_imm_lo("patch_table"); a.sta_zp(ZP_TBL_PTR)
    a.lda_imm_hi("patch_table"); a.sta_zp(ZP_TBL_PTR + 1)

    a.label("cb_loop")
    a.cly()
    a.lda_ind_y(ZP_TBL_PTR); a.sta_abs(VAR_RUN_LBA_L)
    a.iny()
    a.lda_ind_y(ZP_TBL_PTR); a.sta_abs(VAR_RUN_LBA_H)
    a.cmp_imm(0xFF)
    a.bne("cb_not_end")
    a.lda_abs(VAR_RUN_LBA_L)
    a.cmp_imm(0xFF)
    a.bne("cb_not_end")
    a.jmp("cb_done")

    a.label("cb_not_end")
    # If run_lba >= req_end -> stop (sorted table)
    a.lda_abs(VAR_RUN_LBA_L)
    a.sec()
    a.sbc_abs(VAR_REQ_END_L)
    a.lda_abs(VAR_RUN_LBA_H)
    a.sbc_abs(VAR_REQ_END_H)
    a.bcc("cb_chk_run_end")
    a.jmp("cb_done")

    a.label("cb_chk_run_end")
    a.iny()  # Y=2
    a.lda_ind_y(ZP_TBL_PTR); a.sta_abs(VAR_RUN_CNT)
    a.clc()
    a.adc_abs(VAR_RUN_LBA_L)
    a.sta_abs(VAR_RUN_END_L)
    a.lda_abs(VAR_RUN_LBA_H)
    a.adc_imm(0x00)
    a.sta_abs(VAR_RUN_END_H)

    # If run_end <= req_start -> skip
    a.lda_abs(VAR_ORIG_FE)
    a.sec()
    a.sbc_abs(VAR_RUN_END_L)
    a.lda_abs(VAR_ORIG_FD)
    a.sbc_abs(VAR_RUN_END_H)
    a.bcc("cb_has_overlap")
    a.jmp("cb_next")
    a.label("cb_has_overlap")

    # OVERLAP FOUND! Read m6_base (Y=3,4)
    a.iny()  # Y=3
    a.lda_ind_y(ZP_TBL_PTR); a.sta_abs(VAR_M6_BASE_L)
    a.iny()  # Y=4
    a.lda_ind_y(ZP_TBL_PTR); a.sta_abs(VAR_M6_BASE_H)

    # ov_start = max(req_start, run_lba)
    a.lda_abs(VAR_RUN_LBA_L)
    a.sec()
    a.sbc_abs(VAR_ORIG_FE)
    a.lda_abs(VAR_RUN_LBA_H)
    a.sbc_abs(VAR_ORIG_FD)
    a.bcc("ov_use_req")
    a.lda_abs(VAR_RUN_LBA_L); a.sta_abs(VAR_OV_START_L)
    a.lda_abs(VAR_RUN_LBA_H); a.sta_abs(VAR_OV_START_H)
    a.bra("ov_got_start")
    a.label("ov_use_req")
    a.lda_abs(VAR_ORIG_FE); a.sta_abs(VAR_OV_START_L)
    a.lda_abs(VAR_ORIG_FD); a.sta_abs(VAR_OV_START_H)

    a.label("ov_got_start")
    # ov_cnt = min(req_end, run_end) - ov_start
    a.lda_abs(VAR_RUN_END_L)
    a.sec()
    a.sbc_abs(VAR_REQ_END_L)
    a.lda_abs(VAR_RUN_END_H)
    a.sbc_abs(VAR_REQ_END_H)
    a.bcc("ov_use_run_end")
    a.lda_abs(VAR_REQ_END_L)
    a.sec()
    a.sbc_abs(VAR_OV_START_L)
    a.sta_abs(VAR_OV_CNT)
    a.bra("ov_got_cnt")
    a.label("ov_use_run_end")
    a.lda_abs(VAR_RUN_END_L)
    a.sec()
    a.sbc_abs(VAR_OV_START_L)
    a.sta_abs(VAR_OV_CNT)

    a.label("ov_got_cnt")
    a.lda_abs(VAR_OV_START_L)
    a.sec()
    a.sbc_abs(VAR_ORIG_FE)
    a.sta_abs(VAR_IN_REQ)
    a.lda_abs(VAR_OV_START_L)
    a.sec()
    a.sbc_abs(VAR_RUN_LBA_L)
    a.sta_abs(VAR_IN_RUN)

    a.jsr("calc_m6_lba")

    a.stz_abs(VAR_CUR_K)
    a.label("ov_sec_loop")
    a.lda_abs(VAR_ORIG_FF)
    a.cmp_imm(0x01)
    a.bne("ov_mpr_bank")

    # _dh == $01 (local RAM sectors)
    a.lda_abs(VAR_IN_REQ)
    a.clc()
    a.adc_abs(VAR_CUR_K)
    a.asl_a(); a.asl_a(); a.asl_a()
    a.clc()
    a.adc_abs(VAR_ORIG_FB)
    a.sta_zp(0xFB)
    a.lda_abs(VAR_ORIG_FA)
    a.sta_zp(0xFA)
    a.jsr("read_one_m6_sec")
    a.bra("ov_sec_next")

    # _dh == $02..$06 (MPR bank sectors): map dst_bank in MPR5 ($A000..$BFFF)
    a.label("ov_mpr_bank")
    a.emit(0x43, 0x20); a.pha()  # save MPR5
    a.lda_abs(VAR_IN_REQ)
    a.clc()
    a.adc_abs(VAR_CUR_K)
    a.pha()
    a.lsr_a(); a.lsr_a()
    a.clc()
    a.adc_abs(VAR_ORIG_FA)
    a.emit(0x53, 0x20)           # map dst_bank in MPR5
    a.pla()
    a.and_imm(0x03)
    a.asl_a(); a.asl_a(); a.asl_a()
    a.clc()
    a.adc_imm(0xA0)
    a.sta_zp(0xFB)
    a.stz_zp(0xFA)
    a.jsr("read_one_m6_sec")
    a.pla(); a.emit(0x53, 0x20)  # restore MPR5

    a.label("ov_sec_next")
    a.inc_abs(VAR_M6_LBA_L)
    a.bne("m6_inc_done")
    a.inc_abs(VAR_M6_LBA_H)
    a.label("m6_inc_done")
    a.inc_abs(VAR_CUR_K)
    a.lda_abs(VAR_CUR_K)
    a.cmp_abs(VAR_OV_CNT)
    a.bne("ov_sec_loop")

    a.label("cb_next")
    a.jsr("adv_tbl_ptr")
    a.jmp("cb_loop")

    a.label("cb_done")
    a.cla()

    a.label("disp_exit_keep_a")
    # Input: A = 0 -> return C=0, A=0; A != 0 -> return C=1 (trampoline executes JMP $E009)
    a.pha()
    a.lda_abs(VAR_SAVED_ZP0); a.sta_zp(ZP_TBL_PTR)
    a.lda_abs(VAR_SAVED_ZP1); a.sta_zp(ZP_TBL_PTR + 1)
    a.ldx_imm(0x07)
    a.label("rs_orig_lp")
    a.lda_abs_x(VAR_ORIG_F8)
    a.sta_zp_x(0xF8)
    a.dex()
    a.bpl("rs_orig_lp")
    a.pla()
    a.cmp_imm(0x01)  # C=1 if A>=1 (Case A), C=0 if A==0 (Case B done)
    a.cla()
    a.rts()

    # -----------------------------------------------------------------------
    # Helper: read_one_m6_sec (reads 1 sector at 16-bit VAR_M6_LBA -> ($FA,$FB), up to 5 retries)
    # -----------------------------------------------------------------------
    a.label("read_one_m6_sec")
    a.lda_imm(0x05)
    a.pha()
    a.label("r1_retry")
    a.lda_imm(0x01); a.sta_zp(0xF8)
    a.stz_zp(0xF9)
    a.stz_zp(0xFC)
    a.lda_abs(VAR_M6_LBA_H); a.sta_zp(0xFD)
    a.lda_abs(VAR_M6_LBA_L); a.sta_zp(0xFE)
    a.lda_imm(0x01); a.sta_zp(0xFF)
    a.jsr(0xE009)
    a.cmp_imm(0x00)
    a.beq("r1_ok")
    a.pla()
    a.dec_a()
    a.beq("r1_fail")
    a.pha()
    a.bra("r1_retry")
    a.label("r1_ok")
    a.pla()
    a.label("r1_fail")
    a.rts()

    # Helper: adv_tbl_ptr (ZP_TBL_PTR += 5)
    a.label("adv_tbl_ptr")
    a.lda_zp(ZP_TBL_PTR)
    a.clc()
    a.adc_imm(0x05)
    a.sta_zp(ZP_TBL_PTR)
    a.bcc("adv_done")
    a.inc_zp(ZP_TBL_PTR + 1)
    a.label("adv_done")
    a.rts()

    # Helper: calc_m6_lba (16-bit: M6_BASE_REL_LBA + VAR_M6_BASE + (LANG_ID-1)*VAR_RUN_CNT + VAR_IN_RUN)
    a.label("calc_m6_lba")
    a.lda_imm(M6_BASE_REL_LBA & 0xFF)
    a.clc()
    a.adc_abs(VAR_M6_BASE_L)
    a.sta_abs(VAR_M6_LBA_L)
    a.lda_imm((M6_BASE_REL_LBA >> 8) & 0xFF)
    a.adc_abs(VAR_M6_BASE_H)
    a.sta_abs(VAR_M6_LBA_H)

    a.lda_abs(VAR_M6_LBA_L)
    a.clc()
    a.adc_abs(VAR_IN_RUN)
    a.sta_abs(VAR_M6_LBA_L)
    a.bcc("c16_mul")
    a.inc_abs(VAR_M6_LBA_H)

    a.label("c16_mul")
    a.ldx_abs(RAM_LANG_ID)
    a.dex()
    a.beq("c16_done")
    a.label("c16_mul_lp")
    a.lda_abs(VAR_M6_LBA_L)
    a.clc()
    a.adc_abs(VAR_RUN_CNT)
    a.sta_abs(VAR_M6_LBA_L)
    a.bcc("c16_mul_nc")
    a.inc_abs(VAR_M6_LBA_H)
    a.label("c16_mul_nc")
    a.dex()
    a.bne("c16_mul_lp")
    a.label("c16_done")
    a.rts()

    # -----------------------------------------------------------------------
    # m6_sync_font ($D803): Syncs 18 extended glyphs ($5F28..$5FFF) from M6_BASE + 1
    # -----------------------------------------------------------------------
    a.label("m6_sync_font")
    a.lda_abs(RAM_LANG_ID)
    a.cmp_abs(RAM_LOADED_FONT_LANG)
    a.beq("sf_done")
    _emit_load_m6_sec(a, M6_GLYPHS_SEC, 0x3500)
    a.cmp_imm(0x00)
    a.bne("sf_done")
    a.lda_zp(ZP_TBL_PTR);     a.pha()
    a.lda_zp(ZP_TBL_PTR + 1); a.pha()
    a.stz_zp(ZP_TBL_PTR)
    a.lda_imm(0x35); a.sta_zp(ZP_TBL_PTR + 1)
    a.ldx_abs(RAM_LANG_ID)
    a.beq("sf_copy")
    a.label("sf_add_lp")
    a.lda_zp(ZP_TBL_PTR)
    a.clc()
    a.adc_imm(RES_FONT_EXT_LEN)
    a.sta_zp(ZP_TBL_PTR)
    a.bcc("sf_add_nc")
    a.inc_zp(ZP_TBL_PTR + 1)
    a.label("sf_add_nc")
    a.dex()
    a.bne("sf_add_lp")

    a.label("sf_copy")
    a.cly()
    a.label("sf_cp_lp")
    a.lda_ind_y(ZP_TBL_PTR)
    a.sta_abs_y(RES_FONT_EXT_ADDR)
    a.iny()
    a.cpy_imm(RES_FONT_EXT_LEN)
    a.bne("sf_cp_lp")
    a.pla(); a.sta_zp(ZP_TBL_PTR + 1)
    a.pla(); a.sta_zp(ZP_TBL_PTR)
    a.lda_abs(RAM_LANG_ID)
    a.sta_abs(RAM_LOADED_FONT_LANG)

    # Invalidate Battle Taunt Rasterizer cache ($A7FE in Bank $51+$1D)
    a.emit(0x43, 0x20); a.pha()
    a.lda_zp(0x51); a.clc(); a.adc_imm(0x1D); a.emit(0x53, 0x20)
    a.stz_abs(0xA7FE)
    a.pla(); a.emit(0x53, 0x20)

    a.label("sf_done")
    a.rts()

    # -----------------------------------------------------------------------
    # m6_bram_save ($D806) & m6_bram_load ($D809): Dedicated BRAM "01DBZ_M6CFG "
    # -----------------------------------------------------------------------
    a.label("m6_bram_save")
    a.lda_abs(RAM_LANG_ID);     a.sta_abs(RAM_BRAM_TMP0)
    a.lda_abs(RAM_SUB_DISABLE); a.sta_abs(RAM_BRAM_TMP1)
    a.jsr("setup_bram_params")
    a.jsr(0xE051)  # BM_WRITE
    a.rts()

    a.label("m6_bram_load")
    a.stz_abs(RAM_LANG_ID)
    a.stz_abs(RAM_SUB_DISABLE)
    a.jsr("setup_bram_params")
    a.jsr(0xE04E)  # BM_READ
    a.cmp_imm(0x00)
    a.bne("bl_fallback")
    a.lda_abs(RAM_BRAM_TMP0)
    a.cmp_abs(RAM_NUM_LANGS)
    a.bcs("bl_fallback")
    a.sta_abs(RAM_LANG_ID)
    a.lda_abs(RAM_BRAM_TMP1)
    a.and_imm(0x01)
    a.sta_abs(RAM_SUB_DISABLE)
    a.label("bl_fallback")
    a.rts()

    a.label("setup_bram_params")
    a.lda_imm_lo("bram_fname"); a.sta_zp(0xF8)
    a.lda_imm_hi("bram_fname"); a.sta_zp(0xF9)
    a.lda_imm(RAM_BRAM_TMP0 & 0xFF);        a.sta_zp(0xFA)
    a.lda_imm((RAM_BRAM_TMP0 >> 8) & 0xFF); a.sta_zp(0xFB)
    a.lda_imm(0x02); a.sta_zp(0xFC)  # _cx = length (2 bytes)
    a.stz_zp(0xFD)
    a.stz_zp(0xFE); a.stz_zp(0xFF)   # _dx = offset (0)
    a.rts()

    a.label("bram_fname")
    a.emit(*BRAM_FILENAME)

    a.label("patch_table")
    a.emit(*patch_table_bytes)

    code = a.link()
    max_code = VAR_ORIG_F8 - DISPATCH_ADDR
    assert len(code) <= max_code, f"Dispatcher + patch_table exceeds 2000 B budget: {len(code)} > {max_code}"
    sector = bytearray(2048)
    sector[: len(code)] = code
    sector[DISPATCH_SIG_ADDR - DISPATCH_ADDR] = DISPATCH_SIG_BYTES[0]
    sector[DISPATCH_SIG_ADDR - DISPATCH_ADDR + 1] = DISPATCH_SIG_BYTES[1]
    return bytes(sector)


# ---------------------------------------------------------------------------
# 3. Boot Hook (@ $6380 in Sector 231, free tail $6380..$67FF = 1152 B)
# ---------------------------------------------------------------------------
def build_boot_hook(trampoline_bytes: bytes, num_langs: int) -> bytes:
    """
    Replaces `JSR $42DB` at $6000 in Sector 231 with `JSR $6380`.
    Installs combined trampoline ($4000), loads M6_BASE+0 into Bank $86, reads BRAM,
    and if LANG_ID != 0 syncs font glyphs ($5F28..$5FFF) & overlays Sec 235..237 in Bank $81.
    """
    a = AsmM6(BOOT_HOOK_ADDR)

    a.jsr(0x42DB)

    # Copy combined Resident Trampoline into $4000..$4000+len-1
    a.ldx_imm(0x00)
    a.label("cp_tramp")
    a.lda_abs_x("tramp_data")
    a.sta_abs_x(RES_TRAMPOLINE_ADDR)
    a.inx()
    a.cpx_imm(len(trampoline_bytes))
    a.bne("cp_tramp")

    a.lda_imm(num_langs); a.sta_abs(RAM_NUM_LANGS)
    a.stz_abs(RAM_LOADED_FONT_LANG)
    a.stz_abs(RAM_OPTIONS_DIRTY)

    # Map Bank $86 into MPR6 and load M6_BASE+0 -> $D800
    a.emit(0x43, 0x40); a.pha()
    a.lda_imm(DISPATCH_BANK); a.emit(0x53, 0x40)
    _emit_load_m6_sec(a, 0, DISPATCH_ADDR)

    # Read BRAM config ("01DBZ_M6CFG ")
    a.jsr(DISPATCH_ADDR + 9)  # m6_bram_load

    a.lda_abs(RAM_LANG_ID)
    a.beq("boot_done")
    a.jsr(DISPATCH_ADDR + 3)  # m6_sync_font

    # Overlay Sec 235..237 (rel_lba = 10, n_sec = 3) into Bank $81
    a.lda_imm(0x03); a.sta_zp(0xF8)
    a.stz_zp(0xF9)
    a.lda_imm(0x81); a.sta_zp(0xFA)
    a.stz_zp(0xFB)
    a.stz_zp(0xFC); a.stz_zp(0xFD)
    a.lda_imm(10);   a.sta_zp(0xFE)
    a.lda_imm(0x06); a.sta_zp(0xFF)
    a.jsr(DISPATCH_ADDR + 12)  # m6_dispatch_raw

    a.label("boot_done")
    a.pla(); a.emit(0x53, 0x40)
    a.rts()

    a.label("tramp_data")
    a.emit(*trampoline_bytes)

    blob = a.link()
    assert len(blob) <= (0x6800 - BOOT_HOOK_ADDR), f"Boot hook too large: {len(blob)} B"
    return blob
