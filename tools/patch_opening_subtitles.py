#!/usr/bin/env python3
"""
patch_opening_subtitles.py - Injects the reusable Cutscene Subtitle Engine hooks (resident Sec 227/230)
and activates subtitles on:
  - Opening: Intro (Parts 1, 2, 3 @ abs_sec 19883, 20011, 20139 - ADPCM 16 kHz voiceover)
  - Opening Sequence (scene_37 @ abs_sec 4598 / Track 03: Cha-La Head-Cha-La karaoke)
"""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from config import (
    ORIG_TRACK2,
    CD_BASE_OFFSET,
    FREE_SECTOR_RANGES,
    get_lang_config,
    load_scenes,
)
from sector_patcher import SectorPatcher
import cd_mode1
import subtitle_engine

SUB_PAYLOAD_ABS_SEC = 44240            # Free trailing sectors on Track 02: 44240..44241 (Cha-La)
SCENE37_ABS_SEC     = 4598             # Opening Sequence (Cha-La Head-Cha-La)

TRAMP_BASE = 0x5A79  # $5A79..$5AB3 (59 B inside exact 59 B free space $5A79..$5AB3 of Sector 230!)

# Table-driven cutscene subtitles loaded from centralized scenes.json
SCENES = load_scenes()
ADPCM_SUBTITLE_SCENES = [s for s in SCENES if s.get("sync_mode") == "adpcm"]


def assert_payload_sectors_valid(allocated_ranges: list[tuple[int, int, str]]):
    """
    Verifies that all subtitle payload sector ranges:
    1. Stay strictly within one of the allowed free sector ranges (FREE_SECTOR_RANGES).
    2. Do not overlap with any other allocated payload sector range.
    """
    for start_sec, end_sec, name in allocated_ranges:
        assert any(lo <= start_sec <= end_sec <= hi for lo, hi in FREE_SECTOR_RANGES), (
            f"Payload for '{name}' (sectors {start_sec}..{end_sec}) outside "
            f"allowed free ranges {FREE_SECTOR_RANGES}"
        )
    sorted_ranges = sorted(allocated_ranges, key=lambda r: r[0])
    for i in range(len(sorted_ranges) - 1):
        curr_start, curr_end, curr_name = sorted_ranges[i]
        next_start, next_end, next_name = sorted_ranges[i + 1]
        assert curr_end < next_start, (
            f"Sector overlap between '{curr_name}' ({curr_start}..{curr_end}) "
            f"and '{next_name}' ({next_start}..{next_end})!"
        )


def build_resident_trampolines() -> bytes:
    """
    59-byte resident trampoline block placed at $5A79..$5AB3 in Sector 230 (exact 59 B free before $5AB4 font):
      - $5A79 (12 B): hook_vsync    (after $4F8A SATB clear -> calls SUB_VSYNC $3570 if SUB_ACTIVE != 0)
      - $5A85 (11 B): hook_rcr_post (at $410A after scene parallax RCR -> calls SUB_RCR_POST $3579 if SUB_ACTIVE != 0)
      - $5A90 (18 B): hook_rcr      (at $40F9 -> jumps to SUB_RCR $3573 if SUB_ACTIVE != 0, else normal $57 dispatch)
      - $5AA2 ( 6 B): hook_exit     (on scene transition $415F -> calls SUB_EXIT $357C if SUB_ACTIVE != 0)
      - $5AA8 (12 B): hook_idle     (in main idle loop $4118 -> calls SUB_IDLE $3576, then LDA $264B)
    """
    sub_act  = subtitle_engine.SUB_ACTIVE        # $3556
    sub_vs   = subtitle_engine.CODE_ORIGIN + 3   # $3570
    sub_rcr  = subtitle_engine.CODE_ORIGIN + 6   # $3573
    sub_idle = subtitle_engine.CODE_ORIGIN + 9   # $3576
    sub_post = subtitle_engine.CODE_ORIGIN + 12  # $3579
    sub_exit = subtitle_engine.CODE_ORIGIN + 15  # $357C

    t = bytearray()
    # $5A79: hook_vsync (12 bytes)
    h_satb = subtitle_engine.SMART_SATB_HOOK_ADDR        # $595A
    t.extend([0x20, h_satb & 0xFF, h_satb >> 8])         # JSR SMART_SATB_HOOK (fast partial clear when subtitle visible!)
    t.extend([0xAD, sub_act & 0xFF, sub_act >> 8])       # LDA SUB_ACTIVE
    t.extend([0xF0, 0x03])                               # BEQ +3
    t.extend([0x20, sub_vs & 0xFF, sub_vs >> 8])         # JSR SUB_VSYNC
    t.extend([0x60])                                     # RTS
    assert len(t) == 12

    # $5A85: hook_rcr_post (11 bytes, shares .to_exit @ $5A9F!)
    t.extend([0x68, 0x53, 0x08])                         # PLA; TAM #$08 (original $410A..$410C!)
    t.extend([0xAD, sub_act & 0xFF, sub_act >> 8])       # LDA SUB_ACTIVE
    t.extend([0xF0, 0x12])                               # BEQ .to_exit ($5A8D + $12 = $5A9F!)
    t.extend([0x4C, sub_post & 0xFF, sub_post >> 8])     # JMP SUB_RCR_POST (-> $410D)
    assert len(t) == 23

    # $5A90: hook_rcr (18 bytes)
    t.extend([0xAD, sub_act & 0xFF, sub_act >> 8])       # LDA SUB_ACTIVE
    t.extend([0xD0, 0x07])                               # BNE .to_sub ($5A95 + 7 = $5A9C!)
    t.extend([0xA5, 0x57])                               # LDA $57
    t.extend([0xF0, 0x06])                               # BEQ .to_exit ($5A99 + 6 = $5A9F!)
    t.extend([0x4C, 0xFD, 0x40])                         # JMP $40FD (scene's own RCR)
    t.extend([0x4C, sub_rcr & 0xFF, sub_rcr >> 8])       # .to_sub ($5A9C): JMP SUB_RCR
    t.extend([0x4C, 0x0D, 0x41])                         # .to_exit ($5A9F): JMP $410D
    assert len(t) == 41

    # $5AA2: hook_exit (6 bytes: Z already set by LDA SUB_ACTIVE @ $415F; BEQ shares RTS @ $5AB3!)
    t.extend([0xF0, 0x0F])                               # BEQ $5AB3 ($5AA4 + $0F = $5AB3 RTS!)
    t.extend([0x4C, sub_exit & 0xFF, sub_exit >> 8])     # JMP SUB_EXIT (restores $43D5 table & STZ SUB_ACTIVE!)
    t.extend([0xEA])                                     # NOP
    assert len(t) == 47

    # $5AA8: hook_idle (12 bytes)
    t.extend([0xAD, sub_act & 0xFF, sub_act >> 8])       # LDA SUB_ACTIVE
    t.extend([0xF0, 0x03])                               # BEQ +3
    t.extend([0x20, sub_idle & 0xFF, sub_idle >> 8])     # JSR SUB_IDLE
    t.extend([0xAD, 0x4B, 0x26])                         # LDA $264B (sets Z for BEQ $4118!)
    t.extend([0x60])                                     # RTS
    assert len(t) == 59
    return bytes(t)


def build_scene_loader(abs_sector: int, payload_len: int) -> bytes:
    """
    57-byte bounded-retry CD-DA cutscene loader placed in free trailing space ($7DD5) of scene_37 bank 0:
      - Calls original JSR $427F (clear VCE palettes)
      - Attempts bounded CD_READ ($E009, _dh=$00 byte-count mode) with stack counter (up to 5 retries)
      - On success: pops counter & jumps to SUB_INIT ($356D), which activates subtitles & returns to $6019
      - On give-up: pops counter, leaves SUB_ACTIVE=0, and RTS returns to $6019 with balanced stack
    """
    rel_sec = abs_sector - CD_BASE_OFFSET
    base    = subtitle_engine.BASE_ADDR
    sub_ini = subtitle_engine.CODE_ORIGIN

    c = bytearray()
    c.extend([0x20, 0x7F, 0x42])                         # JSR $427F (original)
    c.extend([0xA9, 0x05, 0x48])                         # LDA #5; PHA
    retry_off = len(c)
    c.extend([0xA9, payload_len & 0xFF, 0x85, 0xF8])     # LDA #<len; STA $F8 (_al)
    c.extend([0xA9, payload_len >> 8,   0x85, 0xF9])     # LDA #>len; STA $F9 (_ah)
    c.extend([0xA9, base & 0xFF,        0x85, 0xFA])     # LDA #<base; STA $FA (_bl)
    c.extend([0xA9, base >> 8,          0x85, 0xFB])     # LDA #>base; STA $FB (_bh)
    c.extend([0xA9, (rel_sec >> 16) & 0xFF, 0x85, 0xFC]) # LDA #sec_hi; STA $FC (_cl)
    c.extend([0xA9, (rel_sec >> 8)  & 0xFF, 0x85, 0xFD]) # LDA #sec_mid; STA $FD (_ch)
    c.extend([0xA9, rel_sec & 0xFF,         0x85, 0xFE]) # LDA #sec_lo; STA $FE (_dl)
    c.extend([0x64, 0xFF])                               # STZ $FF (_dh=$00 -> local RAM exact byte count!)
    c.extend([0x20, 0x09, 0xE0])                         # JSR $E009 (CD_READ)
    c.extend([0xC9, 0x00])                               # CMP #$00

    c.extend([0xF0, 0x00])                               # placeholder for BEQ cd_ok
    beq_cd_ok_idx = len(c) - 1

    c.extend([0x68])                                     # PLA
    c.extend([0x38])                                     # SEC
    c.extend([0xE9, 0x01])                               # SBC #$01
    c.extend([0xF0, 0x00])                               # placeholder for BEQ giveup
    beq_giveup_idx = len(c) - 1
    c.extend([0x48])                                     # PHA

    rel_retry = retry_off - (len(c) + 2)
    assert -128 <= rel_retry <= 127, f"rel_retry out of range: {rel_retry}"
    c.extend([0x80, rel_retry & 0xFF])                   # BRA retry

    # cd_ok:
    cd_ok_off = len(c)
    rel_cd_ok = cd_ok_off - (beq_cd_ok_idx + 1)
    assert -128 <= rel_cd_ok <= 127, f"rel_cd_ok out of range: {rel_cd_ok}"
    c[beq_cd_ok_idx] = rel_cd_ok & 0xFF
    c.extend([0x68])                                     # PLA
    c.extend([0x4C, sub_ini & 0xFF, sub_ini >> 8])       # JMP SUB_INIT (-> RTS to $6019)

    # giveup:
    giveup_off = len(c)
    rel_giveup = giveup_off - (beq_giveup_idx + 1)
    assert -128 <= rel_giveup <= 127, f"rel_giveup out of range: {rel_giveup}"
    c[beq_giveup_idx] = rel_giveup & 0xFF
    c.extend([0x60])                                     # RTS
    return bytes(c)


def build_adpcm_scene_loader(
    abs_sector: int,
    payload_len: int,
    include_init_calls: bool = True,
    preserve_ram: bool = False,
    call_adpcm: bool = True,
    sub_labels: dict | None = None,
    adpcm_phase_delay: int = 0,
) -> bytes:
    """
    Bounded-retry ADPCM cutscene loader placed in free trailing space ($7F00/$7F80) of Bank 0:
      - If preserve_ram=True (for mid-battle overlay events), backs up Work RAM $3545..$3FFF (2,747 B)
        to unused Super CD RAM bank ($51 + $1D) at $A020 before CD_READ overwrites $3545.
      - Attempts bounded CD_READ ($E009, _dh=$00 byte-count mode) with stack counter (up to 5 retries).
      - On cd_ok, if preserve_ram=True: stashes pre-loaded engine ($3545 -> $B000), restores original
        battle Work RAM ($A020 -> $3545) with SUB_ACTIVE=0, runs $4758/$427F/$42BB, waits for Frame 0
        HUD init ($6301) to set $57 != 0, then swaps the engine back ($B000 -> $3545) and calls SUB_INIT.
      - If preserve_ram=True and sub_labels is supplied, saves $5C and $22A3 immediately before
        JSR $42BB and restores sub_ad_sec / sub_prev_5c / sub_started after JSR SUB_INIT so frames
        spent waiting for $57 != 0 are caught up instead of causing startup subtitle lag.
      - include_init_calls=True, call_adpcm=True (patA: 81 B): calls JSR $4758 -> JSR $427F -> JSR $42BB -> JSR SUB_INIT -> JMP $4118
      - include_init_calls=False (patB: 77 B, for modules where $427F/$42BB already ran before audio setup):
        pauses $52=2 during CD_READ, calls JSR SUB_INIT -> STZ $52 -> JSR $4758 -> JMP $4118 so Shot #0
        never launches unmasked before SUB_INIT hooks $43D5 / arm_mask_sub!
      - include_init_calls=True, call_adpcm=False (patC: 76 B, for modules that defer JSR $4758 into VSync Shot #0):
        calls JSR $427F -> JSR SUB_INIT -> JSR $42BB -> JMP $4118 so SUB_INIT hooks $43D5 before IRQs unmask.
    """
    rel_sec = abs_sector - CD_BASE_OFFSET
    base    = subtitle_engine.BASE_ADDR
    sub_ini = subtitle_engine.CODE_ORIGIN
    ram_len = 0x4000 - base

    c = bytearray()
    if preserve_ram:
        c.extend([0x08, 0x78])                           # PHP; SEI
        c.extend([0x43, 0x20, 0x48])                     # TMA #$20; PHA
        c.extend([0xA5, 0x51, 0x18, 0x69, 0x1D])         # LDA $51; CLC; ADC #$1D
        c.extend([0x53, 0x20])                           # TAM #$20
        c.extend([0x73, base & 0xFF, base >> 8, 0x20, 0xA0, ram_len & 0xFF, ram_len >> 8])  # TII $3545, $A020, $0ABB
        c.extend([0x68, 0x53, 0x20, 0x28])               # PLA; TAM #$20; PLP
    if not include_init_calls:
        c.extend([0xA9, 0x02, 0x85, 0x52])               # LDA #$02; STA $52 (pause $4079 dispatcher during CD_READ)
    c.extend([0xA9, 0x05, 0x48])                         # LDA #5; PHA
    retry_off = len(c)
    c.extend([0xA9, payload_len & 0xFF, 0x85, 0xF8])     # LDA #<len; STA $F8 (_al)
    c.extend([0xA9, payload_len >> 8,   0x85, 0xF9])     # LDA #>len; STA $F9 (_ah)
    c.extend([0xA9, base & 0xFF,        0x85, 0xFA])     # LDA #<base; STA $FA (_bl)
    c.extend([0xA9, base >> 8,          0x85, 0xFB])     # LDA #>base; STA $FB (_bh)
    c.extend([0xA9, (rel_sec >> 16) & 0xFF, 0x85, 0xFC]) # LDA #sec_hi; STA $FC (_cl)
    c.extend([0xA9, (rel_sec >> 8)  & 0xFF, 0x85, 0xFD]) # LDA #sec_mid; STA $FD (_ch)
    c.extend([0xA9, rel_sec & 0xFF,         0x85, 0xFE]) # LDA #sec_lo; STA $FE (_dl)
    c.extend([0x64, 0xFF])                               # STZ $FF (_dh=$00 -> local RAM exact byte count!)
    c.extend([0x20, 0x09, 0xE0])                         # JSR $E009 (CD_READ)
    c.extend([0xC9, 0x00])                               # CMP #$00

    c.extend([0xF0, 0x00])                               # placeholder for BEQ cd_ok
    beq_cd_ok_idx = len(c) - 1

    c.extend([0x68])                                     # PLA
    c.extend([0x38])                                     # SEC
    c.extend([0xE9, 0x01])                               # SBC #$01
    c.extend([0xF0, 0x00])                               # placeholder for BEQ giveup
    beq_giveup_idx = len(c) - 1
    c.extend([0x48])                                     # PHA

    rel_retry = retry_off - (len(c) + 2)
    assert -128 <= rel_retry <= 127, f"rel_retry out of range: {rel_retry}"
    c.extend([0x80, rel_retry & 0xFF])                   # BRA retry

    # cd_ok:
    cd_ok_off = len(c)
    rel_cd_ok = cd_ok_off - (beq_cd_ok_idx + 1)
    assert -128 <= rel_cd_ok <= 127, f"rel_cd_ok out of range: {rel_cd_ok}"
    c[beq_cd_ok_idx] = rel_cd_ok & 0xFF
    c.extend([0x68])                                     # PLA
    if preserve_ram:
        use_anchor = bool(
            sub_labels
            and all(k in sub_labels for k in ("sub_ad_sec", "sub_prev_5c", "sub_started"))
        )
        c.extend([0x08, 0x78])                           # PHP; SEI
        c.extend([0x43, 0x20, 0x48])                     # TMA #$20; PHA
        c.extend([0xA5, 0x51, 0x18, 0x69, 0x1D])         # LDA $51; CLC; ADC #$1D
        c.extend([0x53, 0x20])                           # TAM #$20
        c.extend([0x73, base & 0xFF, base >> 8, 0x00, 0xB0, ram_len & 0xFF, ram_len >> 8])  # TII $3545, $B000, $0ABB
        c.extend([0x73, 0x20, 0xA0, base & 0xFF, base >> 8, ram_len & 0xFF, ram_len >> 8])  # TII $A020, $3545, $0ABB
        c.extend([0x9C, subtitle_engine.SUB_ACTIVE & 0xFF, subtitle_engine.SUB_ACTIVE >> 8]) # STZ SUB_ACTIVE
        c.extend([0x68, 0x53, 0x20, 0x28])               # PLA; TAM #$20; PLP
        c.extend([0xA9, 0x00])                           # LDA #$00
        c.extend([0x20, 0x58, 0x47])                     # JSR $4758 (setup ADPCM stream)
        c.extend([0x20, 0x7F, 0x42])                     # JSR $427F (clear VRAM/VCE)
        if use_anchor:
            c.extend([0xA5, 0x5C, 0x48])                 # LDA $5C; PHA (anchor VSync frame before $42BB)
            c.extend([0xAD, 0xA3, 0x22, 0x48])           # LDA $22A3; PHA (anchor BIOS ADPCM sector before $42BB)
        c.extend([0x20, 0xBB, 0x42])                     # JSR $42BB (starts ADPCM audio, sets $F5|=2, CLI!)
        c.extend([0xA5, 0x57, 0xF0, 0xFC])               # .wait_hud: LDA $57; BEQ .wait_hud (wait for Frame 0 $6301)
        c.extend([0x08, 0x78])                           # PHP; SEI
        c.extend([0x43, 0x20, 0x48])                     # TMA #$20; PHA
        c.extend([0xA5, 0x51, 0x18, 0x69, 0x1D])         # LDA $51; CLC; ADC #$1D
        c.extend([0x53, 0x20])                           # TAM #$20
        c.extend([0x73, 0x00, 0xB0, base & 0xFF, base >> 8, ram_len & 0xFF, ram_len >> 8])  # TII $B000, $3545, $0ABB
        c.extend([0x68, 0x53, 0x20, 0x28])               # PLA; TAM #$20; PLP
        if use_anchor:
            c.append(0x78)                                           # SEI (atomic SUB_INIT + anchor restore)
        c.extend([0x20, sub_ini & 0xFF, sub_ini >> 8])   # JSR SUB_INIT
        if use_anchor:
            ad_sec = sub_labels["sub_ad_sec"]
            prev_5c = sub_labels["sub_prev_5c"]
            started = sub_labels["sub_started"]
            c.extend([0x68, 0x8D, ad_sec & 0xFF, ad_sec >> 8])       # PLA; STA sub_ad_sec
            c.extend([0x68, 0xC5, 0x5C, 0xF0, 0x08])                 # PLA; CMP $5C; BEQ +8 (lands on CLI)
            c.extend([0x8D, prev_5c & 0xFF, prev_5c >> 8])           # STA sub_prev_5c (catch up exact wait_hud delta!)
            c.extend([0xA9, 0x01, 0x8D, started & 0xFF, started >> 8])  # LDA #$01; STA sub_started
            c.append(0x58)                                           # CLI
    elif include_init_calls:
        if call_adpcm:
            if adpcm_phase_delay > 0:
                # 10-byte ~3.4 scanlines/unit phase alignment before JSR $4758 (AD_PLAY) so ADPCM
                # half-buffer refill lands in the $52==$00 idle window (avoids 1-2 frame partial-SATB flicker).
                c.extend([
                    0xA0, adpcm_phase_delay & 0xFF,      # LDY #delay
                    0xA2, 0x00,                          # LDX #$00
                    0xCA,                                # .lp: DEX
                    0xD0, 0xFD,                          # BNE .lp (-3)
                    0x88,                                # DEY
                    0xD0, 0xFA,                          # BNE .lp (-6)
                ])
            c.extend([0xA9, 0x00])                       # LDA #$00
            c.extend([0x20, 0x58, 0x47])                 # JSR $4758 (setup ADPCM stream)
            c.extend([0x20, 0x7F, 0x42])                 # JSR $427F (clear VRAM/VCE)
            c.extend([0x20, 0xBB, 0x42])                 # JSR $42BB (starts ADPCM audio, sets $F5|=2, CLI!)
            c.extend([0x20, sub_ini & 0xFF, sub_ini >> 8]) # JSR SUB_INIT (starts subtitles with CLI!)
        else:
            c.extend([0x20, 0x7F, 0x42])                 # JSR $427F (clear VRAM/VCE)
            c.extend([0x20, sub_ini & 0xFF, sub_ini >> 8]) # JSR SUB_INIT (hooks $43D5 before IRQs unmask!)
            c.extend([0x20, 0xBB, 0x42])                 # JSR $42BB (sets $F5|=2, CLI!)
    else:
        c.extend([0x20, sub_ini & 0xFF, sub_ini >> 8])   # JSR SUB_INIT (hooks $43D5 / arms bottom mask BEFORE Shot #0!)
        c.extend([0x64, 0x52])                           # STZ $52 (resume $4079 dispatcher with SUB_ACTIVE==1!)
        c.extend([0xA9, 0x00])                           # LDA #$00
        c.extend([0x20, 0x58, 0x47])                     # JSR $4758 (setup ADPCM stream)
    c.extend([0x4C, 0x18, 0x41])                         # JMP $4118 (jump to cutscene resident loop)

    # giveup:
    giveup_off = len(c)
    rel_giveup = giveup_off - (beq_giveup_idx + 1)
    assert -128 <= rel_giveup <= 127, f"rel_giveup out of range: {rel_giveup}"
    c[beq_giveup_idx] = rel_giveup & 0xFF
    if preserve_ram:
        c.extend([0x08, 0x78])                           # PHP; SEI
        c.extend([0x43, 0x20, 0x48])                     # TMA #$20; PHA
        c.extend([0xA5, 0x51, 0x18, 0x69, 0x1D])         # LDA $51; CLC; ADC #$1D
        c.extend([0x53, 0x20])                           # TAM #$20
        c.extend([0x73, 0x20, 0xA0, base & 0xFF, base >> 8, ram_len & 0xFF, ram_len >> 8])  # TII $A020, $3545, $0ABB
        c.extend([0x9C, subtitle_engine.SUB_ACTIVE & 0xFF, subtitle_engine.SUB_ACTIVE >> 8]) # STZ SUB_ACTIVE
        c.extend([0x68, 0x53, 0x20, 0x28])               # PLA; TAM #$20; PLP
    if not include_init_calls:
        c.extend([0x64, 0x52])                           # STZ $52
    if call_adpcm:
        c.extend([0xA9, 0x00])                           # LDA #$00
        c.extend([0x20, 0x58, 0x47])                     # JSR $4758
    if include_init_calls:
        c.extend([0x20, 0x7F, 0x42])                     # JSR $427F
        c.extend([0x20, 0xBB, 0x42])                     # JSR $42BB
    c.extend([0x4C, 0x18, 0x41])                         # JMP $4118
    return bytes(c)


def build_overlay_hud_redraw_trampoline(bar_calls: list[int]) -> bytes:
    """Builds a Bank 0 trampoline ($7E80) that temporarily swaps battle Work RAM back during mid-cutscene HUD redraws."""
    base = subtitle_engine.BASE_ADDR
    sub_act = subtitle_engine.SUB_ACTIVE
    ram_len = 0x4000 - base
    c = bytearray()
    c.extend([0xAD, sub_act & 0xFF, sub_act >> 8])          # LDA SUB_ACTIVE ($3549)
    c.extend([0xD0, 0x00])                                  # BNE swap_draw
    bne_idx = len(c) - 1
    for addr in bar_calls:
        c.extend([0x20, addr & 0xFF, addr >> 8])            # JSR bar_routine
    c.append(0x60)                                          # RTS

    swap_off = len(c)
    c[bne_idx] = (swap_off - (bne_idx + 1)) & 0xFF
    c.extend([0x08, 0x78])                                  # PHP; SEI
    c.extend([0x43, 0x20, 0x48])                            # TMA #$20; PHA
    c.extend([0xA5, 0x51, 0x18, 0x69, 0x1D, 0x53, 0x20])    # LDA $51; CLC; ADC #$1D; TAM #$20
    c.extend([0x73, base & 0xFF, base >> 8, 0x00, 0xB0, ram_len & 0xFF, ram_len >> 8])  # TII $3545, $B000, $0ABB
    c.extend([0x73, 0x20, 0xA0, base & 0xFF, base >> 8, ram_len & 0xFF, ram_len >> 8])  # TII $A020, $3545, $0ABB
    for addr in bar_calls:
        c.extend([0x20, addr & 0xFF, addr >> 8])            # JSR bar_routine
    c.extend([0xA5, 0x51, 0x18, 0x69, 0x1D, 0x53, 0x20])    # LDA $51; CLC; ADC #$1D; TAM #$20
    c.extend([0x73, 0x00, 0xB0, base & 0xFF, base >> 8, ram_len & 0xFF, ram_len >> 8])  # TII $B000, $3545, $0ABB
    c.extend([0x68, 0x53, 0x20, 0x28, 0x60])                # PLA; TAM #$20; PLP; RTS
    return bytes(c)


def detect_par_hi(bank0: bytes) -> int:
    """Auto-detects the cutscene Bank 0 multi-band parallax RCR handler high byte ($57 != $4E)."""
    found = []
    for i in range(len(bank0) - 6):
        if bank0[i : i + 3] == b"\x85\x56\xA9" and bank0[i + 4 : i + 6] == b"\x85\x57":
            hi = bank0[i + 3]
            if hi != 0x4E:
                found.append(hi)
    assert len(found) == 1 and 0x60 <= found[0] <= 0x7F, f"Unexpected parallax RCR hi bytes: {found}"
    return found[0]


def patch_adpcm_cutscene(patcher: SectorPatcher, fo, cfg: dict, lang_cfg=None):
    """Compiles, VM-tests, writes payload, and patches Bank 0 of an ADPCM cutscene module."""
    abs_sec      = cfg["abs_sec"]
    payload_sec  = cfg["payload_sec"]
    vram_spr     = cfg["vram_sub_spr"]
    overlay_mode = bool(cfg.get("overlay_mode", False))
    satb_y       = cfg.get("satb_y")
    full_outline      = bool(cfg.get("full_outline", False))
    preserve_ram      = bool(cfg.get("preserve_ram", overlay_mode))
    compact_12_blocks = bool(cfg.get("compact_12_blocks", False))

    # Read original Bank 0 (4 sectors = $6000..$7FFF)
    b0 = bytearray()
    for i in range(4):
        b0.extend(cd_mode1.read_user_sector(fo, abs_sec + i))

    par_hi = 0 if overlay_mode else detect_par_hi(bytes(b0))

    json_path = lang_cfg.resolve_scene_json(cfg["json_path"]) if lang_cfg else cfg["json_path"]
    preview_png = lang_cfg.resolve_preview_png(cfg["preview_png"]) if lang_cfg else cfg["preview_png"]

    # 1. Compile & run full HuC6280 VM verification!
    payload, info = subtitle_engine.run_adpcm_scene_vm_test(
        json_path,
        par_hi=par_hi,
        vram_sub_spr=vram_spr,
        duration_sec=cfg["duration_sec"],
        preview_png=preview_png,
        overlay_mode=overlay_mode,
        satb_y=satb_y,
        full_outline=full_outline,
        preserve_ram=preserve_ram,
        lang=lang_cfg.lang if lang_cfg else "en",
        compact_12_blocks=compact_12_blocks,
    )

    # 2. Write payload into free trailing Track 02 sectors (assert originally 100% zero!)
    n_secs = (len(payload) + 2047) // 2048
    assert n_secs <= 2, f"Payload exceeds 2 sectors ({len(payload)} B) for {cfg['name']}"
    padded = payload + b"\x00" * (n_secs * 2048 - len(payload))
    for i in range(n_secs):
        s = payload_sec + i
        orig_u = cd_mode1.read_user_sector(fo, s)
        assert all(b == 0 for b in orig_u), f"Sector {s} is NOT free zero-padded!"
        patcher.write_sector(s, padded[i * 2048 : (i + 1) * 2048], f"{cfg['name']} payload sector {i}")

    if cfg.get("payload_only"):
        print(
            f"Payload-only {cfg['name']} (overlay_mode={overlay_mode}, satb_y={satb_y or 221}, VRAM=${vram_spr:04X}): "
            f"-> sec {payload_sec}..{payload_sec+n_secs-1} ({len(payload)} B)!"
        )
        return

    # 3. Patch Bank 0:
    #    - Auto-detect JSR $4758 entry pattern (patA includes $427F/$42BB; patB already ran them before $4758;
    #      patC defers JSR $4758 into VSync Shot #0 and runs JSR $427F -> JSR $42BB -> JMP $4118 at $6016)
    pat_a = bytes([0x20, 0x58, 0x47, 0x20, 0x7F, 0x42, 0x20, 0xBB, 0x42, 0x4C, 0x18, 0x41])
    pat_b = bytes([0x20, 0x58, 0x47, 0x4C, 0x18, 0x41])
    pat_c = bytes([0x20, 0x7F, 0x42, 0x20, 0xBB, 0x42, 0x4C, 0x18, 0x41])
    hook_off_a = b0.find(pat_a, 0x18, 0x40)
    hook_off_b = b0.find(pat_b, 0x18, 0x40)
    hook_off_c = b0.find(pat_c, 0x10, 0x40)
    if hook_off_a != -1:
        hook_off = hook_off_a
        include_init_calls = True
        call_adpcm = True
    elif hook_off_b != -1:
        hook_off = hook_off_b
        include_init_calls = False
        call_adpcm = True
    elif hook_off_c != -1:
        hook_off = hook_off_c
        include_init_calls = True
        call_adpcm = False
    else:
        raise AssertionError(f"{cfg['name']} JSR $4758 entry pattern not found in $6018..$6040!")
    preserve_ram = overlay_mode
    if preserve_ram:
        assert cfg["n_sec"] <= 116, f"{cfg['name']} uses {cfg['n_sec']} sectors (>29 banks); backup bank $51+$1D unavailable!"
    loader_addr = 0x7F00 if preserve_ram else 0x7F80
    loader_off  = loader_addr - 0x6000
    loader_code = build_adpcm_scene_loader(
        payload_sec,
        len(payload),
        include_init_calls=include_init_calls,
        preserve_ram=preserve_ram,
        call_adpcm=call_adpcm,
        sub_labels=info.get("labels"),
        adpcm_phase_delay=38 if abs_sec == 13707 else 0,
    )
    assert all(b in (0x00, 0xFF) for b in b0[loader_off : loader_off + len(loader_code)]), \
        f"{cfg['name']} ${loader_addr:04X} not free!"
    b0[hook_off : hook_off + 3] = bytes([0x4C, loader_addr & 0xFF, loader_addr >> 8])
    b0[loader_off : loader_off + len(loader_code)] = loader_code

    if overlay_mode:
        if abs_sec == 21163:
            # cellgames_ev2 is a multi-shot overlay event: Shot #3 ($6323 -> JSR $6526) redraws the Battle HUD
            # after SUB_INIT has overwritten $3545..$3FFF, so wrap the 4 bar JSRs in a $7E80 Work RAM swapper.
            expected_bars = bytes([0x20, 0x27, 0x67, 0x20, 0xD7, 0x68, 0x20, 0xFF, 0x67, 0x20, 0xDD, 0x69, 0x60])
            assert b0[0x5B5 : 0x5C2] == expected_bars, f"{cfg['name']} $65B5 bar-call block mismatch!"
            tramp_addr = 0x7E80
            tramp_off = tramp_addr - 0x6000
            tramp_code = build_overlay_hud_redraw_trampoline([0x6727, 0x68D7, 0x67FF, 0x69DD])
            assert tramp_addr + len(tramp_code) <= loader_addr, f"Trampoline overlaps loader ({len(tramp_code)} B)!"
            assert all(b in (0x00, 0xFF) for b in b0[tramp_off : tramp_off + len(tramp_code)]), \
                f"{cfg['name']} ${tramp_addr:04X} not free!"
            b0[tramp_off : tramp_off + len(tramp_code)] = tramp_code
            b0[0x5B5 : 0x5B8] = bytes([0x4C, tramp_addr & 0xFF, tramp_addr >> 8])  # JMP $7E80

        # Battle Event / Overlay scenes keep full 224px viewport (VDW=$00DF) and their HUD RCR ($58AD) intact.
        for i in range(4):
            orig_sec = cd_mode1.read_user_sector(fo, abs_sec + i)
            new_sec  = bytes(b0[i * 2048 : (i + 1) * 2048])
            if new_sec != orig_sec:
                patcher.write_sector(abs_sec + i, new_sec, f"{cfg['name']} bank 0 sector {i}")

        print(
            f"Patched {cfg['name']} (abs_sec {abs_sec}, overlay_mode=True, satb_y={satb_y or 221}, VRAM=${vram_spr:04X}): "
            f"{len(loader_code)}B loader @ ${loader_addr:04X} -> sec {payload_sec}..{payload_sec+n_secs-1} ({len(payload)} B)!"
        )
        return

    #    - rcr_off ($4D &= $FB -> $4D |= $04) so subtitle RCR mask stays enabled!
    rcr_off = b0.find(bytes([0xA5, 0x4D, 0x29, 0xFB, 0x85, 0x4D]))
    assert rcr_off != -1, f"{cfg['name']} rcr_off pattern not found!"
    b0[rcr_off + 2 : rcr_off + 4] = bytes([0x09, 0x04])  # ORA #$04

    #    - VDW ($009F -> $00BF: 192 scanlines, +32px bottom black letterbox bar!)
    vdw_off = b0.find(bytes([0x03, 0x0D, 0xA9, 0x9F]))
    assert vdw_off != -1, f"{cfg['name']} VDW=$009F pattern not found!"
    b0[vdw_off + 3] = 0xBF

    # Write modified Bank 0 sectors cleanly
    for i in range(4):
        orig_sec = cd_mode1.read_user_sector(fo, abs_sec + i)
        new_sec  = bytes(b0[i * 2048 : (i + 1) * 2048])
        if new_sec != orig_sec:
            patcher.write_sector(abs_sec + i, new_sec, f"{cfg['name']} bank 0 sector {i}")

    print(
        f"Patched {cfg['name']} (abs_sec {abs_sec}, par_hi=${par_hi:02X}, VRAM=${vram_spr:04X}): "
        f"VDW=$00BF @ ${0x6000+vdw_off:04X}, rcr_off @ ${0x6000+rcr_off:04X}, "
        f"{len(loader_code)}B loader @ ${loader_addr:04X} -> sec {payload_sec}..{payload_sec+n_secs-1} ({len(payload)} B)!"
    )


def main(cfg=None):
    if cfg is None:
        cfg = get_lang_config("en")

    # 1. Run full HuC6280 VM unit tests & compile Opening Song Payload (Cha-La Head-Cha-La)!
    chala_json = cfg.resolve_scene_json("translation/subtitles/en/opening_chala.json")
    chala_preview = cfg.resolve_preview_png("extracted/gfx/preview/opening_subtitles_vm_preview.png")
    payload, info = subtitle_engine.run_vm_tests_and_preview(
        chala_json_path=chala_json,
        preview_out=chala_preview,
        lang=cfg.lang,
    )

    trampolines = build_resident_trampolines()
    loader_code = build_scene_loader(SUB_PAYLOAD_ABS_SEC, len(payload))

    # Validate that all payload sector ranges (Cha-La + ADPCM scenes) are valid and non-overlapping
    allocated_ranges = []
    n_chala_secs = (len(payload) + 2047) // 2048
    allocated_ranges.append(
        (SUB_PAYLOAD_ABS_SEC, SUB_PAYLOAD_ABS_SEC + n_chala_secs - 1, "Opening Song (Cha-La)")
    )
    for sc_cfg in ADPCM_SUBTITLE_SCENES:
        sc_json = cfg.resolve_scene_json(sc_cfg["json_path"])
        ov_mode = bool(sc_cfg.get("overlay_mode", False))
        adpcm_payload, _ = subtitle_engine.build_subtitle_payload(
            sc_json,
            sync_mode=0,
            track_bcd=0x02,
            overlay_mode=ov_mode,
            satb_y=sc_cfg.get("satb_y"),
            full_outline=bool(sc_cfg.get("full_outline", False)),
            preserve_ram=bool(sc_cfg.get("preserve_ram", ov_mode)),
            lang=cfg.lang,
        )
        n_adpcm_secs = (len(adpcm_payload) + 2047) // 2048
        allocated_ranges.append(
            (sc_cfg["payload_sec"], sc_cfg["payload_sec"] + n_adpcm_secs - 1, sc_cfg["name"])
        )
    assert_payload_sectors_valid(allocated_ranges)

    with open(ORIG_TRACK2, "rb") as fo, SectorPatcher(cfg.target_track2) as patcher:
        # 2. Write Cha-La payload into free trailing sectors 44240..44241 (assert originally 100% zero!)
        n_secs = (len(payload) + 2047) // 2048
        padded = payload + b"\x00" * (n_secs * 2048 - len(payload))
        for i in range(n_secs):
            s = SUB_PAYLOAD_ABS_SEC + i
            orig_u = cd_mode1.read_user_sector(fo, s)
            assert all(b == 0 for b in orig_u), f"Sector {s} is NOT free zero-padded!"
            patcher.write_sector(s, padded[i * 2048 : (i + 1) * 2048], f"Cha-La payload sector {i}")
        print(f"Wrote Opening Song Payload ({len(payload)} B) into free Track 02 sectors {SUB_PAYLOAD_ABS_SEC}..{SUB_PAYLOAD_ABS_SEC+n_secs-1}!")

        # 3. Inject 59-byte resident trampolines into Sector 230 ($5A79..$5AB3)
        tramp_off = TRAMP_BASE - 0x5800
        sec230 = patcher.get_sector(230)  # read ALREADY-patched Sector 230 (has 8x16 engine!)
        assert all(b == 0 for b in sec230[tramp_off : tramp_off + len(trampolines)]) or sec230[tramp_off : tramp_off + len(trampolines)] == trampolines, "Sector 230 $5A79..$5AB3 not free!"
        patcher.patch(230, tramp_off, None, trampolines, "resident subtitle trampolines")
        print("Injected 59-byte resident subtitle trampolines into Sector 230 ($5A79..$5AB3)!")

        # 4. Patch 6 resident hook sites in Sector 227 ($40B4 VSync, $40C0 VSync-FB, $40F9 RCR, $410A RCR Post, $4118 Idle, $415F..$416E Exit)
        h_vs    = TRAMP_BASE          # $5A79
        h_post  = TRAMP_BASE + 12     # $5A85
        h_rcr   = TRAMP_BASE + 23     # $5A90
        h_exit  = TRAMP_BASE + 41     # $5AA2
        h_idle  = TRAMP_BASE + 47     # $5AA8
        h_vs_fb = subtitle_engine.VSYNC_FB_HOOK_ADDR  # $597C (emitted in Sector 230 by patch_theater_mode.py)
        sub_act = subtitle_engine.SUB_ACTIVE

        h_rearm = subtitle_engine.SATB_REARM_ADDR  # $4FB9
        patcher.patch(227, 0x0B4, bytes([0x20, 0x8A, 0x4F]), bytes([0x20, h_vs & 0xFF, h_vs >> 8]), "hook_vsync")
        patcher.patch(227, 0x0C0, bytes([0x20, 0x7B, 0x45]), bytes([0x20, h_vs_fb & 0xFF, h_vs_fb >> 8]), "hook_vsync_fb")
        patcher.patch(227, 0x0F1, bytes([0x64, 0x52, 0x80, 0x18]), bytes([0x4C, h_rearm & 0xFF, h_rearm >> 8, 0xEA]), "hook_satb_rearm")
        patcher.patch(227, 0x0F9, bytes([0xA5, 0x57, 0xF0, 0x10]), bytes([0x4C, h_rcr & 0xFF, h_rcr >> 8, 0xEA]), "hook_rcr")
        patcher.patch(227, 0x10A, bytes([0x68, 0x53, 0x08]), bytes([0x4C, h_post & 0xFF, h_post >> 8]), "hook_rcr_post")
        patcher.patch(227, 0x118, bytes([0xAD, 0x4B, 0x26, 0xF0, 0xFB]), bytes([0x20, h_idle & 0xFF, h_idle >> 8, 0xF0, 0xFB]), "hook_idle")
        orig_exit_blk = bytes([
            0xA9, 0x0F, 0x85, 0xF7, 0x03, 0x0F,
            0xA9, 0x00, 0x8D, 0x02, 0x00, 0xA9, 0x00, 0x8D, 0x03, 0x00,
        ])
        exit_patch = bytes([
            0xAD, sub_act & 0xFF, sub_act >> 8,      # $415F: LDA SUB_ACTIVE (sets Z! cmd 1 entry stays at exact $415F!)
            0x20, h_exit & 0xFF, h_exit >> 8,        # $4162: JSR hook_exit (calls SUB_EXIT if active!)
            0xA9, 0x0F, 0x85, 0xF7,                  # $4165: LDA #$0F; STA $F7
            0x03, 0x0F, 0x13, 0x00, 0x23, 0x00,      # $4169: ST0 #$0F; ST1 #$00; ST2 #$00 (exact end $416F!)
        ])
        patcher.patch(227, 0x15F, orig_exit_blk, exit_patch, "hook_exit")
        sec228 = patcher.get_sector(228)
        assert sec228[0x78A:0x790] == bytes([0xA9, 0x05, 0x85, 0xF7, 0x03, 0x05]), "Sec 228 $4F8A signature mismatch!"
        assert sec228[0x7C6:0x7C9] == bytes([0x64, 0x60, 0x60]), "Sec 228 $4FC6 signature mismatch!"
        smart_4f8a = subtitle_engine.build_smart_4f8a()
        patcher.patch(228, 0x78A, None, smart_4f8a, "smart SATB clear $4F8A")
        print("Hooked resident Sector 227 ($40B4 VSync, $40C0 VSync-FB, $40F1 SATB re-arm, $40F9 RCR, $410A RCR Post, $4118 Idle, $415F Scene Exit) + Sector 228 ($4F8A smart SATB clear + $4FB9 SATB re-arm)!")

        # 5. Patch scene_37 (Opening Song @ abs_sec 4598..4601):
        patcher.patch(SCENE37_ABS_SEC, 0x016, bytes([0x20, 0x7F, 0x42]), bytes([0x20, 0xD5, 0x7D]), "scene_37 $6016 JSR $7DD5")

        s37_3 = patcher.get_sector(SCENE37_ABS_SEC + 3)
        assert s37_3[0x28A : 0x290] == bytes([0xA5, 0x4D, 0x29, 0xFB, 0x85, 0x4D]), "scene_37 $7A8A rcr_off mismatch!"
        patcher.patch(SCENE37_ABS_SEC + 3, 0x28C, bytes([0x29, 0xFB]), bytes([0x09, 0x04]), "rcr_off ORA #$04")
        assert s37_3[0x46A : 0x46E] == bytes([0x03, 0x0D, 0xA9, 0x9F]), "scene_37 $7C6C VDW mismatch!"
        patcher.patch(SCENE37_ABS_SEC + 3, 0x46D, bytes([0x9F]), bytes([0xBF]), "VDW $00BF")
        assert all(b == 0xFF or b == 0x00 for b in s37_3[0x5D5 : 0x5D5 + len(loader_code)]), "scene_37 $7DD5 not free!"
        patcher.patch(SCENE37_ABS_SEC + 3, 0x5D5, None, loader_code, "scene_37 loader @ $7DD5")
        print(f"Patched scene_37 Opening Song (abs_sec {SCENE37_ABS_SEC} & {SCENE37_ABS_SEC+3}): VDW=$00BF + rcr_off guard + {len(loader_code)}-byte loader @ $7DD5!")

        # 6. Patch ADPCM Story Cutscenes (Opening: Intro Parts 1, 2, 3)!
        for sc_cfg in ADPCM_SUBTITLE_SCENES:
            patch_adpcm_cutscene(patcher, fo, sc_cfg, lang_cfg=cfg)


if __name__ == "__main__":
    main()
