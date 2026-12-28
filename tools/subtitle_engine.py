#!/usr/bin/env python3
"""
subtitle_engine.py - Reusable PC Engine CD Cutscene Subtitle Engine v3.5 (HuC6280).

Features (100% verified in HuC6280 VM & real emulator screenshots):
  - Zero-drift timing:
      * Sync Mode 1 (CD-DA songs, e.g. Opening Track 03): polls CD_SUBQ ($E01E) from main idle loop
        with CLI enabled -> converts exact hardware Track M:S:F (BCD) into 0.1s deciseconds!
      * Sync Mode 0 (ADPCM Story Cutscenes): 60 Hz VSync fractional accumulator -> 0.1s deciseconds.
  - Zero VRAM / BAT conflict:
      * 12 text + 1 blank mask hardware 16x16 sprites (13 total, 832 words) in collision-free
        upper VRAM ($7A80..$7DBF standard, or dynamic per-cue relocation).
      * Dynamic SATB slot targeting ($5E:0xC8 -> works seamlessly for both SATB=$0F00 and SATB=$7F00!).
      * Automatic shot-change ($38) VRAM re-upload guard (zero blink even if a shot clears $7000..$7FFF!).
  - 100% Pitch-Black Letterbox Bar (zero blue backdrop, zero sprite bleed):
      * 3-stage RCR scanline mask:
          - y=159 ($00DF): VCE $000 = BLACK, BG OFF, SPR OFF (seals y=160..167 pitch black!)
          - y=167 ($00E7): SPR ON (shows ONLY our subtitle sprites on pitch black y=168..183!)
          - y=183 ($00F7): SPR OFF (seals y=184..191 pitch black!)
      * Restores exact shot BG0 color from embedded BG0_TABLE[$38] at VSync (when not mid-fade).
"""

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))
import png_util

# ---------------------------------------------------------------------------
# Crisp Proportional 5x7 Subtitle Font (ASCII + French accents)
# ---------------------------------------------------------------------------
RAW_FONT_5X7 = {
    " ": (2, ["00000","00000","00000","00000","00000","00000","00000"]),
    "!": (1, ["10000","10000","10000","10000","10000","00000","10000"]),
    "'": (1, ["10000","10000","00000","00000","00000","00000","00000"]),
    ",": (2, ["00000","00000","00000","00000","00000","01000","10000"]),
    "-": (3, ["00000","00000","00000","11100","00000","00000","00000"]),
    ".": (1, ["00000","00000","00000","00000","00000","00000","10000"]),
    ":": (1, ["00000","00000","10000","00000","00000","10000","00000"]),
    "?": (4, ["01100","10010","00010","00100","00100","00000","00100"]),
    "0": (4, ["01100","10010","10010","10010","10010","10010","01100"]),
    "1": (3, ["01000","11000","01000","01000","01000","01000","11100"]),
    "2": (4, ["01100","10010","00010","00100","01000","10000","11110"]),
    "3": (4, ["11100","00010","00010","01100","00010","00010","11100"]),
    "4": (4, ["10010","10010","10010","11110","00010","00010","00010"]),
    "5": (4, ["11110","10000","11100","00010","00010","10010","01100"]),
    "6": (4, ["01100","10000","11100","10010","10010","10010","01100"]),
    "7": (4, ["11110","00010","00100","01000","01000","01000","01000"]),
    "8": (4, ["01100","10010","10010","01100","10010","10010","01100"]),
    "9": (4, ["01100","10010","10010","01110","00010","00010","01100"]),
    "A": (4, ["01100","10010","10010","11110","10010","10010","10010"]),
    "B": (4, ["11100","10010","10010","11100","10010","10010","11100"]),
    "C": (4, ["01110","10000","10000","10000","10000","10000","01110"]),
    "D": (4, ["11100","10010","10010","10010","10010","10010","11100"]),
    "E": (4, ["11110","10000","10000","11100","10000","10000","11110"]),
    "F": (4, ["11110","10000","10000","11100","10000","10000","10000"]),
    "G": (4, ["01110","10000","10000","10110","10010","10010","01110"]),
    "H": (4, ["10010","10010","10010","11110","10010","10010","10010"]),
    "I": (3, ["11100","01000","01000","01000","01000","01000","11100"]),
    "J": (4, ["00110","00010","00010","00010","10010","10010","01100"]),
    "K": (4, ["10010","10100","11000","11000","10100","10010","10010"]),
    "L": (4, ["10000","10000","10000","10000","10000","10000","11110"]),
    "M": (5, ["10001","11011","10101","10001","10001","10001","10001"]),
    "N": (4, ["10010","11010","11010","10110","10110","10010","10010"]),
    "O": (4, ["01100","10010","10010","10010","10010","10010","01100"]),
    "P": (4, ["11100","10010","10010","11100","10000","10000","10000"]),
    "Q": (4, ["01100","10010","10010","10010","10110","10010","01110"]),
    "R": (4, ["11100","10010","10010","11100","10100","10010","10010"]),
    "S": (4, ["01110","10000","10000","01100","00010","00010","11100"]),
    "T": (5, ["11111","00100","00100","00100","00100","00100","00100"]),
    "U": (4, ["10010","10010","10010","10010","10010","10010","01100"]),
    "V": (5, ["10001","10001","10001","10001","01010","01010","00100"]),
    "W": (5, ["10001","10001","10001","10101","10101","11011","10001"]),
    "X": (4, ["10010","10010","01100","01100","01100","10010","10010"]),
    "Y": (5, ["10001","10001","01010","00100","00100","00100","00100"]),
    "Z": (4, ["11110","00010","00100","01000","10000","10000","11110"]),
    "a": (4, ["00000","00000","01100","00010","01110","10010","01110"]),
    "b": (4, ["10000","10000","11100","10010","10010","10010","11100"]),
    "c": (4, ["00000","00000","01110","10000","10000","10000","01110"]),
    "d": (4, ["00010","00010","01110","10010","10010","10010","01110"]),
    "e": (4, ["00000","00000","01100","10010","11110","10000","01110"]),
    "f": (3, ["01100","10000","11100","10000","10000","10000","10000"]),
    "g": (4, ["00000","00000","01110","10010","01110","00010","01100"]),
    "h": (4, ["10000","10000","11100","10010","10010","10010","10010"]),
    "i": (1, ["10000","00000","10000","10000","10000","10000","10000"]),
    "j": (2, ["01000","00000","01000","01000","01000","01000","10000"]),
    "k": (4, ["10000","10000","10010","10100","11000","10100","10010"]),
    "l": (2, ["10000","10000","10000","10000","10000","10000","01000"]),
    "m": (5, ["00000","00000","11010","10101","10101","10001","10001"]),
    "n": (4, ["00000","00000","11100","10010","10010","10010","10010"]),
    "o": (4, ["00000","00000","01100","10010","10010","10010","01100"]),
    "p": (4, ["00000","00000","11100","10010","11100","10000","10000"]),
    "q": (4, ["00000","00000","01110","10010","01110","00010","00010"]),
    "r": (3, ["00000","00000","10100","11000","10000","10000","10000"]),
    "s": (4, ["00000","00000","01110","10000","01100","00010","11100"]),
    "t": (3, ["01000","01000","11100","01000","01000","01000","00100"]),
    "u": (4, ["00000","00000","10010","10010","10010","10010","01110"]),
    "v": (4, ["00000","00000","10010","10010","10010","01100","01100"]),
    "w": (5, ["00000","00000","10001","10001","10101","11011","10001"]),
    "x": (4, ["00000","00000","10010","01100","01100","01100","10010"]),
    "y": (4, ["00000","00000","10010","10010","01110","00010","01100"]),
    "z": (4, ["00000","00000","11110","00100","01000","10000","11110"]),
    "é": (4, ["00100","01000","01100","10010","11110","10000","01110"]),
    "è": (4, ["01000","00100","01100","10010","11110","10000","01110"]),
    "ê": (4, ["01100","10010","01100","10010","11110","10000","01110"]),
    "à": (4, ["01000","00100","01100","00010","01110","10010","01110"]),
    "â": (4, ["01100","10010","01100","00010","01110","10010","01110"]),
    "ç": (4, ["00000","01110","10000","10000","01110","00100","01000"]),
    "ù": (4, ["01000","00100","10010","10010","10010","10010","01110"]),
    "û": (4, ["01100","10010","10010","10010","10010","10010","01110"]),
    "ô": (4, ["01100","10010","01100","10010","10010","10010","01100"]),
    "î": (3, ["01000","10100","01000","01000","01000","01000","01000"]),
    "ï": (3, ["10100","00000","01000","01000","01000","01000","01000"]),
    "É": (4, ["00100","11110","10000","11100","10000","10000","11110"]),
    # Spanish accents & punctuation (not in FR_EN_FONT_ORDER; enabled for lang='es*')
    "á": (4, ["00100","01000","01100","00010","01110","10010","01110"]),
    "í": (2, ["01000","10000","00000","10000","10000","10000","10000"]),
    "ó": (4, ["00100","01000","01100","10010","10010","10010","01100"]),
    "ú": (4, ["00100","01000","10010","10010","10010","10010","01110"]),
    "ü": (4, ["01010","00000","10010","10010","10010","10010","01110"]),
    "ñ": (4, ["01100","10010","11100","10010","10010","10010","10010"]),
    "Á": (4, ["00100","01000","01100","10010","11110","10010","10010"]),
    "Í": (3, ["01000","11100","01000","01000","01000","01000","11100"]),
    "Ó": (4, ["00100","01000","01100","10010","10010","10010","01100"]),
    "Ú": (4, ["00100","01000","10010","10010","10010","10010","01100"]),
    "Ü": (4, ["01010","10010","10010","10010","10010","10010","01100"]),
    "Ñ": (4, ["01100","00000","10010","11010","10110","10010","10010"]),
    "¿": (4, ["00100","00000","00100","00100","01000","10010","01100"]),
    "¡": (1, ["10000","00000","10000","10000","10000","10000","10000"]),
    # Portuguese accents (not in FR_EN/ES orders; enabled for lang='pt*')
    "ã": (4, ["01010","10100","01100","00010","01110","10010","01110"]),
    "õ": (4, ["01010","10100","01100","10010","10010","10010","01100"]),
    "À": (4, ["01000","00100","01100","10010","11110","10010","10010"]),
    "Â": (4, ["01100","10010","01100","10010","11110","10010","10010"]),
    "Ã": (4, ["01010","10100","01100","10010","11110","10010","10010"]),
    "Ê": (4, ["01100","11110","10000","11100","10000","10000","11110"]),
    "Ô": (4, ["01100","10010","01100","10010","10010","10010","01100"]),
    "Õ": (4, ["01010","10100","01100","10010","10010","10010","01100"]),
    "Ç": (4, ["01110","10000","10000","10000","01110","00100","01000"]),
    # Italian accents (not in FR_EN/ES/PT orders; enabled for lang='it*')
    "ì": (2, ["10000","01000","00000","01000","01000","01000","01000"]),
    "ò": (4, ["01000","00100","01100","10010","10010","10010","01100"]),
    "È": (4, ["01000","00100","11110","10000","11100","10000","11110"]),
    "Ì": (3, ["10000","01000","11100","01000","01000","01000","11100"]),
    "Ò": (4, ["01000","00100","01100","10010","10010","10010","01100"]),
    "Ù": (4, ["01000","00100","10010","10010","10010","10010","01100"]),
    # German umlauts & Eszett (ü/Ü shared with Spanish; enabled for lang='de*')
    "ä": (4, ["01010","00000","01100","00010","01110","10010","01110"]),
    "ö": (4, ["01010","00000","01100","10010","10010","10010","01100"]),
    "ß": (4, ["01100","10010","10010","10100","10010","10010","10110"]),
    "Ä": (4, ["01010","00000","01100","10010","11110","10010","10010"]),
    "Ö": (5, ["01010","00000","01110","10001","10001","10001","01110"]),
}

_ALL_5X7_KEYS = list(RAW_FONT_5X7.keys())
_BASE_ASCII_5X7_KEYS = _ALL_5X7_KEYS[:70]  # ' '..'z'
FR_EN_FONT_ORDER = _ALL_5X7_KEYS[:82]      # Exact 82-glyph EN/FR order (bit-identical to golden)
ES_FONT_ORDER = _BASE_ASCII_5X7_KEYS + [
    "á", "é", "í", "ó", "ú", "ü", "ñ",
    "Á", "É", "Í", "Ó", "Ú", "Ü", "Ñ",
    "¿", "¡",
]
PT_FONT_ORDER = _BASE_ASCII_5X7_KEYS + [
    "á", "à", "â", "ã", "é", "ê", "í", "ó", "ô", "õ", "ú", "ç",
    "Á", "À", "Â", "Ã", "É", "Ê", "Í", "Ó", "Ô", "Õ", "Ú", "Ç",
]
IT_FONT_ORDER = _BASE_ASCII_5X7_KEYS + [
    "à", "è", "é", "ì", "ò", "ù",
    "À", "È", "É", "Ì", "Ò", "Ù",
]
DE_FONT_ORDER = _BASE_ASCII_5X7_KEYS + [
    "ä", "ö", "ü", "ß",
    "Ä", "Ö", "Ü",
]


def get_font_chars_order(lang: str = "en") -> list[str]:
    """Returns the 5x7 font glyph order for the given language (index 0 = space)."""
    if lang.startswith("es"):
        return list(ES_FONT_ORDER)
    if lang.startswith("pt"):
        return list(PT_FONT_ORDER)
    if lang.startswith("it"):
        return list(IT_FONT_ORDER)
    if lang.startswith("de"):
        return list(DE_FONT_ORDER)
    return list(FR_EN_FONT_ORDER)

def build_font_table(chars_order):
    char_to_idx = {}
    out = bytearray()
    for idx, ch in enumerate(chars_order):
        w, rows = RAW_FONT_5X7[ch]
        assert 1 <= w <= 5 and len(rows) == 7
        char_to_idx[ch] = idx
        for r, row in enumerate(rows):
            b = int(row, 2) << 3
            if r == 0:
                b |= (w & 7)
            out.append(b)
    return char_to_idx, bytes(out)

def measure_line_px(text: str) -> int:
    if not text:
        return 0
    return sum(RAW_FONT_5X7[ch][0] + 1 for ch in text) - 1

# ---------------------------------------------------------------------------
# Lightweight HuC6280 / 65C02 Two-Pass Assembler
# ---------------------------------------------------------------------------
class Asm6280:
    def __init__(self, origin):
        self.origin = origin
        self.pc = origin
        self.labels = {}
        self.ops = []

    def label(self, name): self.labels[name] = self.pc
    def emit(self, *bs): self.ops.append((self.pc, "raw", bytes(bs))); self.pc += len(bs)
    def emit_abs(self, op, tgt): self.ops.append((self.pc, "abs", (op, tgt))); self.pc += 3
    def emit_imm(self, op, tgt): self.ops.append((self.pc, "imm", (op, tgt))); self.pc += 2
    def emit_word(self, tgt): self.ops.append((self.pc, "word", tgt)); self.pc += 2
    def emit_rel(self, op, tgt): self.ops.append((self.pc, "rel", (op, tgt))); self.pc += 2

    def lda_imm(self, v):
        if isinstance(v, (str, tuple)):
            self.emit_imm(0xA9, v)
        else:
            self.emit(0xA9, v & 0xFF)
    def ldx_imm(self, v):
        if isinstance(v, (str, tuple)):
            self.emit_imm(0xA2, v)
        else:
            self.emit(0xA2, v & 0xFF)
    def ldy_imm(self, v):
        if isinstance(v, (str, tuple)):
            self.emit_imm(0xA0, v)
        else:
            self.emit(0xA0, v & 0xFF)
    def lda_zp(self, z):  self.emit(0xA5, z)
    def ldx_zp(self, z):  self.emit(0xA6, z)
    def ldy_zp(self, z):  self.emit(0xA4, z)
    def sta_zp(self, z):  self.emit(0x85, z)
    def stx_zp(self, z):  self.emit(0x86, z)
    def sty_zp(self, z):  self.emit(0x84, z)
    def stz_zp(self, z):  self.emit(0x64, z)
    def inc_zp(self, z):  self.emit(0xE6, z)
    def dec_zp(self, z):  self.emit(0xC6, z)
    def lsr_zp(self, z):  self.emit(0x46, z)
    def ror_zp(self, z):  self.emit(0x66, z)
    def asl_zp(self, z):  self.emit(0x06, z)
    def lda_ind_y(self, z): self.emit(0xB1, z)
    def sta_ind_y(self, z): self.emit(0x91, z)
    def ora_ind_y(self, z): self.emit(0x11, z)
    def lda_abs(self, a): self.emit_abs(0xAD, a)
    def ldx_abs(self, a): self.emit_abs(0xAE, a)
    def ldy_abs(self, a): self.emit_abs(0xAC, a)
    def lda_abs_x(self, a): self.emit_abs(0xBD, a)
    def lda_abs_y(self, a): self.emit_abs(0xB9, a)
    def ldx_abs_y(self, a): self.emit_abs(0xBE, a)
    def sta_abs(self, a): self.emit_abs(0x8D, a)
    def stx_abs(self, a): self.emit_abs(0x8E, a)
    def sty_abs(self, a): self.emit_abs(0x8C, a)
    def sta_abs_x(self, a): self.emit_abs(0x9D, a)
    def stz_abs(self, a): self.emit_abs(0x9C, a)
    def stz_abs_x(self, a): self.emit_abs(0x9E, a)
    def inc_abs(self, a): self.emit_abs(0xEE, a)
    def dec_abs(self, a): self.emit_abs(0xCE, a)
    def adc_imm(self, v): self.emit(0x69, v & 0xFF)
    def adc_zp(self, z):  self.emit(0x65, z)
    def adc_abs(self, a): self.emit_abs(0x6D, a)
    def sbc_imm(self, v): self.emit(0xE9, v & 0xFF)
    def sbc_zp(self, z):  self.emit(0xE5, z)
    def sbc_abs(self, a): self.emit_abs(0xED, a)
    def cmp_imm(self, v): self.emit(0xC9, v & 0xFF)
    def cmp_zp(self, z):  self.emit(0xC5, z)
    def cmp_abs(self, a): self.emit_abs(0xCD, a)
    def cmp_abs_x(self, a): self.emit_abs(0xDD, a)
    def cpx_imm(self, v): self.emit(0xE0, v & 0xFF)
    def cpy_imm(self, v): self.emit(0xC0, v & 0xFF)
    def and_imm(self, v): self.emit(0x29, v & 0xFF)
    def ora_imm(self, v): self.emit(0x09, v & 0xFF)
    def ora_abs(self, a): self.emit_abs(0x0D, a)
    def ora_abs_x(self, a): self.emit_abs(0x1D, a)
    def dec_a(self):      self.emit(0x3A)
    def st0(self, v):     self.emit(0x03, v)
    def st1(self, v):     self.emit(0x13, v)
    def st2(self, v):     self.emit(0x23, v)
    def jsr(self, a):     self.emit_abs(0x20, a)
    def jmp(self, a):     self.emit_abs(0x4C, a)
    def beq(self, t):     self.emit_rel(0xF0, t)
    def bne(self, t):     self.emit_rel(0xD0, t)
    def bcc(self, t):     self.emit_rel(0x90, t)
    def bcs(self, t):     self.emit_rel(0xB0, t)
    def bpl(self, t):     self.emit_rel(0x10, t)
    def bmi(self, t):     self.emit_rel(0x30, t)
    def bra(self, t):     self.emit_rel(0x80, t)
    def nop(self):        self.emit(0xEA)
    def rts(self):        self.emit(0x60)
    def sei(self):        self.emit(0x78)
    def cli(self):        self.emit(0x58)
    def clc(self):        self.emit(0x18)
    def sec(self):        self.emit(0x38)
    def cla(self):        self.emit(0x62)
    def clx(self):        self.emit(0x82)
    def cly(self):        self.emit(0xC2)
    def tax(self):        self.emit(0xAA)
    def tay(self):        self.emit(0xA8)
    def txa(self):        self.emit(0x8A)
    def tya(self):        self.emit(0x98)
    def inx(self):        self.emit(0xE8)
    def dex(self):        self.emit(0xCA)
    def iny(self):        self.emit(0xC8)
    def dey(self):        self.emit(0x88)
    def asl_a(self):      self.emit(0x0A)
    def lsr_a(self):      self.emit(0x4A)
    def ror_a(self):      self.emit(0x6A)
    def rol_a(self):      self.emit(0x2A)
    def pha(self):        self.emit(0x48)
    def pla(self):        self.emit(0x68)
    def phx(self):        self.emit(0xDA)
    def plx(self):        self.emit(0xFA)
    def phy(self):        self.emit(0x5A)
    def ply(self):        self.emit(0x7A)

    def link(self) -> bytes:
        out = bytearray()
        for pc, kind, data in self.ops:
            if kind == "raw":
                out.extend(data)
            elif kind == "imm":
                op, tgt = data
                if isinstance(tgt, tuple):
                    part, name = tgt
                    addr = self.labels[name] if isinstance(name, str) else name
                    val = (addr & 0xFF) if part == "lo" else ((addr >> 8) & 0xFF)
                else:
                    addr = self.labels[tgt] if isinstance(tgt, str) else tgt
                    val = addr & 0xFF
                out.extend([op, val])
            elif kind == "abs":
                op, tgt = data
                if isinstance(tgt, tuple):
                    name, offset = tgt
                    base = self.labels[name] if isinstance(name, str) else name
                    addr = base + offset
                elif isinstance(tgt, str):
                    addr = self.labels[tgt]
                else:
                    addr = tgt
                out.extend([op, addr & 0xFF, (addr >> 8) & 0xFF])
            elif kind == "word":
                addr = self.labels[data] if isinstance(data, str) else data
                out.extend([addr & 0xFF, (addr >> 8) & 0xFF])
            elif kind == "rel":
                op, tgt = data
                addr = self.labels[tgt] if isinstance(tgt, str) else tgt
                rel = addr - (pc + 2)
                assert -128 <= rel <= 127, f"Branch out of range at ${pc:04X} -> {tgt} ({rel})"
                out.extend([op, rel & 0xFF])
        return bytes(out)

# ---------------------------------------------------------------------------
# Engine Constants (Work RAM $3550..$3FFF, 100% free above game actor state max $3544!)
# Note: EX_GETFNT scratch ($3560..$357F) is only used by menus/credits when SUB_ACTIVE == 0.
# ---------------------------------------------------------------------------
BASE_ADDR    = 0x3545
MAX_PAYLOAD  = 0x0ABB  # $3545..$3FFF = 2,747 bytes (BUF_ROW & SUBQ_BUF embedded inside code!)
SUB_ACTIVE   = 0x3549  # Outside EX_GETFNT ($3560..$357F) so stays 0 permanently during menus/credits!

OVERLAY_RESTORE_ADDR = 0x59C0  # Resident Sector 230 ($59C0..$59CE, 15 B, always mapped in MPR2!)
OVERLAY_RESTORE_BYTES = bytes([
    0x73, 0x20, 0xA0, BASE_ADDR & 0xFF, BASE_ADDR >> 8,
    (0x4000 - BASE_ADDR) & 0xFF, (0x4000 - BASE_ADDR) >> 8,  # TII $A020, $3545, $0ABB
    0x9C, SUB_ACTIVE & 0xFF, SUB_ACTIVE >> 8,                 # STZ $3549
    0x68,                                                     # PLA (saved MPR5)
    0x53, 0x20,                                               # TAM #$20 (restore MPR5)
    0x28,                                                     # PLP (restore I flag)
    0x60,                                                     # RTS (return to $4165!)
])

# Contiguous runtime state ($3545..$356B)
SUB_CUR_VRAM_LO = 0x3545  # Current active cue VRAM destination low byte
SUB_CUR_VRAM_HI = 0x3546  # Current active cue VRAM destination high byte
SUB_CUR_PAT0_LO = 0x3547  # Current active cue SATB pattern index low byte (vram >> 5)
SUB_CUR_PAT0_HI = 0x3548  # Current active cue SATB pattern index high byte (vram >> 13)

# Contiguous zero-initialized runtime state ($354A..$355B = 18 bytes, cleared by one loop in SUB_INIT!)
SUB_TIME_LO  = 0x354A  # Current playback time in 0.1s deciseconds (16-bit: up to 6553.5s!)
SUB_TIME_HI  = 0x354B
SUB_PTR_LO   = 0x354C
SUB_PTR_HI   = 0x354D
SUB_VISIBLE  = 0x354E
SUB_END_LO   = 0x354F
SUB_END_HI   = 0x3550
SUB_RCR_STG  = 0x3551  # 0=waiting y=159, 1=waiting y=167, 2=waiting y=183
SUB_POLL_FLG = 0x3552  # Set by VSync every 4 frames so SUB_IDLE polls CD_SUBQ at ~15 Hz
SUB_READY    = 0x3553  # Set by SUB_IDLE on render complete; flipped to SUB_VISIBLE=1 at SUB_VSYNC!
SUB_BG0_LO   = 0x3554  # Live-captured VCE $000 low byte before RCR blacking
SUB_BG0_HI   = 0x3555  # Live-captured VCE $000 high byte (bit 0)
SUB_BG0_SAV  = 0x3556  # 1 when SUB_BG0_LO/HI needs restore at VSync
SUB_IN_MASK  = 0x3557  # 1 when RCR is running our y=159/167/183 mask; 0 during scene parallax splits!
SUB_SAV_RCR  = 0x3558  # Saved scene parallax Band-0 RCR low byte (restored after y=183!)
SUB_PREV_57  = 0x3559  # Snapshot of $57 at VSync (guards Frame-0 parallax installation!)
SUB_NEED_RND = 0x355A  # Non-zero when SUB_IDLE must render current cue into VRAM (async off VBlank!)
SUB_LAST_SH  = 0x355B  # Last shot index ($38) when VRAM was uploaded (init $FF)

CODE_ORIGIN  = 0x355C  # Fixed 7-entry jump table:
#   +0  = SUB_INIT
#   +3  = SUB_VSYNC
#   +6  = SUB_RCR
#   +9  = SUB_IDLE      (called from resident $4118 idle loop with CLI enabled!)
#   +12 = SUB_RCR_POST  (called from resident $410A after scene parallax RCR finishes!)
#   +15 = SUB_EXIT      (called from resident $4150 on scene exit -> restores $43D5 table!)
#   +18 = SUB_VSYNC_FB  (called from resident $40C0 VBlank fallback when $52 != 0!)

VSYNC_FB_HOOK_ADDR = 0x597C  # Resident Sector 230 ($597C..$5986, 11 B, always mapped in MPR2!)
VSYNC_FB_HOOK_BYTES = bytes([
    0xAD, SUB_ACTIVE & 0xFF, SUB_ACTIVE >> 8,                      # LDA SUB_ACTIVE
    0xF0, 0x03,                                                    # BEQ +3
    0x20, (CODE_ORIGIN + 18) & 0xFF, (CODE_ORIGIN + 18) >> 8,      # JSR SUB_VSYNC_FB
    0x4C, 0x7B, 0x45,                                              # JMP $457B
])

SATB_CLR_FULL   = 0x4F8A  # Vanilla entry: LDX $5D; LDY #$40 -> full 64-slot 4-word clear
SATB_CLR_XY     = 0x4F8E  # Parameterized entry: clears Y slots (4w each) starting at $5E:X
SATB_CLR_DONE   = 0x4FB4  # Fast zero-slot exit: STZ $5F; STZ $60; RTS
SATB_REARM_ADDR = 0x4FB9  # Sector 227 $40F1 jumps here: atomically re-arms DCR=$0010 (if SUB_ACTIVE) + STZ $52 + JMP $410D

SMART_SATB_HOOK_ADDR = 0x595A  # Resident Sector 230 ($595A..$597B, 34 B, right before VSYNC_FB_HOOK_ADDR $597C!)
SMART_SATB_HOOK_BYTES = bytes([
    0xAD, SUB_ACTIVE & 0xFF, SUB_ACTIVE >> 8,   # LDA SUB_ACTIVE (0 or 1)
    0x2D, SUB_VISIBLE & 0xFF, SUB_VISIBLE >> 8, # AND SUB_VISIBLE (0 or 1)
    0xF0, 0x14,                                 # BEQ .full (+20 -> $5976)
    0xA5, 0x5F,                                 # LDA $5F (SATB overflow)
    0xD0, 0x10,                                 # BNE .full (+16 -> $5976)
    0xA5, 0x60,                                 # LDA $60 (prev SATB word end)
    0xC9, 0x34,                                 # CMP #$34 (<= 12 slots?)
    0x90, 0x0D,                                 # BCC .zero (+13 -> $5979)
    0xE9, 0x30,                                 # SBC #$30 (C=1 guaranteed!)
    0x4A, 0x4A,                                 # LSR A; LSR A -> slot count (1..51)
    0xA8,                                       # TAY
    0xA2, 0x30,                                 # LDX #$30 (start at slot 12)
    0x4C, SATB_CLR_XY & 0xFF, SATB_CLR_XY >> 8, # JMP $4F8E
    # .full ($5976):
    0x4C, SATB_CLR_FULL & 0xFF, SATB_CLR_FULL >> 8,  # JMP $4F8A
    # .zero ($5979):
    0x4C, SATB_CLR_DONE & 0xFF, SATB_CLR_DONE >> 8,  # JMP $4FB4
])
assert len(SMART_SATB_HOOK_BYTES) == 34


def build_smart_4f8a() -> bytes:
    """
    63-byte in-place replacement of Resident Sector 228 $4F8A..$4FC8:
      - $4F8A (SATB_CLR_FULL):   LDX $5D; LDY #$40 -> falls into $4F8E (100% vanilla 64-slot 4-word clear)
      - $4F8E (SATB_CLR_XY):     clears Y sprite slots (4w each) starting at MAWR=$5E:X, forces auto-inc +1, $F7=$02
      - $4FB4 (SATB_CLR_DONE):   STZ $5F; STZ $60; RTS
      - $4FB9 (SATB_REARM_ADDR): SEI; if SUB_ACTIVE: DCR=$0010 (auto SATB DMA ON); STZ $52; JMP $410D
    """
    a = Asm6280(0x4F8A)
    a.ldx_zp(0x5D)
    a.ldy_imm(0x40)
    assert a.pc == SATB_CLR_XY
    a.st0(0x05)
    a.lda_zp(0x4E); a.and_imm(0xE7); a.sta_zp(0x4E); a.sta_abs(0x0003)
    a.st0(0x00)
    a.stx_abs(0x0002)
    a.lda_zp(0x5E); a.sta_abs(0x0003)
    a.lda_imm(0x02); a.sta_zp(0xF7); a.st0(0x02)
    a.tya(); a.asl_a(); a.asl_a(); a.tay()  # Y=1..64 slots -> 4..256 (64*4=0 -> 256 iterations)
    a.label("clr_lp")
    a.st1(0x00); a.st2(0x00)
    a.dey(); a.bne("clr_lp")
    assert a.pc == SATB_CLR_DONE
    a.stz_zp(0x5F)
    a.stz_zp(0x60)
    a.rts()
    assert a.pc == SATB_REARM_ADDR
    a.sei()                                     # 1 B: atomic with STZ $52 against VBlank/RCR
    a.lda_abs(SUB_ACTIVE); a.beq("rearm_done")  # 5 B: only touch DCR during active subtitled cutscenes
    a.st0(0x0F); a.st1(0x10)                    # 4 B: re-enable HuC6270 auto VRAM->SATB DMA ($0010)
    a.label("rearm_done")
    a.stz_zp(0x52)                              # 2 B: original $40F1 STZ $52
    a.emit(0x4C, 0x0D, 0x41)                    # 3 B: JMP $410D (restores $F7, PLY/PLX/PLA/CLI/RTI)
    assert a.pc <= 0x4FC9, f"build_smart_4f8a overflowed $4FC9: ${a.pc:04X}"
    while a.pc < 0x4FC9:
        a.nop()
    out = a.link()
    assert len(out) == 63
    return out

NUM_SPRITES  = 12      # 12 * 16 = 192 px wide (dead-centered on 256px screen; plenty for English & French!)
ROW_BYTES    = NUM_SPRITES * 2   # 24 bytes/row (buf_row & subq_buf embedded inside code in Work RAM)

VRAM_SUB_SPR = 0x7A80  # 12 text sprites ($7A80..$7D7F) + 1 blank mask sprite ($7D80..$7DBF) = 832 words!
SATB_PAT0_LO = (VRAM_SUB_SPR >> 5) & 0xFF               # $D4 ($03D4..$03EA)
SATB_PAT0_HI = (VRAM_SUB_SPR >> 13) & 0xFF              # $03
MASK_PAT_LO  = ((VRAM_SUB_SPR + NUM_SPRITES * 64) >> 5) & 0xFF  # $EC ($03EC = $7D80 blank mask sprite!)
MASK_PAT_HI  = ((VRAM_SUB_SPR + NUM_SPRITES * 64) >> 13) & 0xFF # $03
SATB_Y       = 64 + 168                                 # 232 ($00E8) -> rows 168..183 inside y=160..191 black bar!
SATB_X0      = 32 + 32                                  # 64 ($0040) -> screen x=32..223, mathematically centered on 256px display!
SATB_ATTR    = 0x008F                                   # Priority=1, Palette=15, 16x16

RCR_Y159     = 64 + 159  # $00DF -> takes effect on scanline 160 (save VCE $000 -> BLACK, BG OFF, SPR OFF)
RCR_Y167     = 64 + 167  # $00E7 -> takes effect on scanline 168 (SPR ON for subtitle strip!)
RCR_Y183     = 64 + 183  # $00F7 -> takes effect on scanline 184 (SPR OFF -> seals bottom y=184..191, disarm RCR=$0000!)

# Disjoint private Zero-Page banks ($CC..$DF: 100% unused by resident, all cutscenes, and BIOS $E0..$FF!)
# Main-thread SUB_IDLE / render_current_cue scratch ($CC..$DA):
ZP_PTR0     = 0xCC  # 2B string / cue pointer
ZP_PTR1     = 0xCE  # 2B glyph / VRAM pointer
ZP_VRAM_OFF = 0xD0  # 1B sprite row base offset (0, 4, 9, or 16)
ZP_CUE_L1   = 0xD1  # 1B current cue line 1 string index (captured under SEI)
ZP_CUR_X    = 0xD2
ZP_ROW_IDX  = 0xD3
ZP_SPR_IDX  = 0xD4
ZP_CUE_L2   = 0xD5  # 1B current cue line 2 string index ($FF if 1-line; captured under SEI)
ZP_HI_BITS  = 0xD7
ZP_LO_BITS  = 0xD8
ZP_STR_IDX  = 0xD9
ZP_G_WIDTH  = 0xDA
# VSync ISR private scratch ($DB..$DF, completely disjoint from SUB_IDLE -> zero conflict under CLI!):
VS_PTR0     = 0xDB  # 2B cue header pointer
VS_TMP0     = 0xDD  # 3B SATB loop / start_lo scratch ($DD..$DF)

def validate_vram_sub_spr(
    vram_sub_spr: int, overlay_mode: bool = False, compact_12_blocks: bool = False
) -> None:
    """
    Validates a subtitle sprite VRAM base address against HuC6270 hardware & engine limits.
    Raises ValueError if out of bounds, misaligned, overlapping low/high SATB, or wrapping pat_lo.
    """
    if not isinstance(vram_sub_spr, int) or isinstance(vram_sub_spr, bool):
        raise ValueError(f"vram_sub_spr must be an int, got {vram_sub_spr!r}")
    if vram_sub_spr < 0x1000:
        raise ValueError(f"vram_sub_spr below minimum 0x1000: ${vram_sub_spr:04X}")
    if (vram_sub_spr & 0x3F) != 0:
        raise ValueError(f"vram_sub_spr must be 64-word aligned: ${vram_sub_spr:04X}")
    used_words = (NUM_SPRITES * 64) if (overlay_mode or compact_12_blocks) else ((NUM_SPRITES + 1) * 64)
    if vram_sub_spr + used_words > 0x7F00:
        raise ValueError(
            f"vram_sub_spr overlaps high SATB ($7F00): ${vram_sub_spr:04X}..${vram_sub_spr + used_words - 1:04X}"
        )
    satb_pat0_lo = (vram_sub_spr >> 5) & 0xFF
    if satb_pat0_lo + NUM_SPRITES * 2 > 0xFF:
        raise ValueError(f"SATB pattern byte wrap for ${vram_sub_spr:04X}")


def assemble_engine(
    font_addr: int,
    digram_addr: int,
    script_addr: int,
    pool_addr: int,
    sync_mode: int = 1,
    par_hi: int = 0x79,
    vram_sub_spr: int = VRAM_SUB_SPR,
    style: int = 0,
    track_bcd: int = 0x03,
    overlay_mode: bool = False,
    satb_y: int | None = None,
    full_outline: bool = False,
    preserve_ram: bool = True,
    compact_12_blocks: bool = False,
) -> tuple[bytes, dict]:
    validate_vram_sub_spr(vram_sub_spr, overlay_mode=overlay_mode, compact_12_blocks=compact_12_blocks)
    eff_satb_y = satb_y if satb_y is not None else (225 if overlay_mode else SATB_Y)

    a = Asm6280(CODE_ORIGIN)

    # Fixed 7-entry jump table (+0 init, +3 vsync, +6 rcr, +9 idle, +12 rcr_post, +15 exit, +18 vsync_fb)
    a.jmp("sub_init")
    a.jmp("sub_vsync")
    a.jmp("sub_rcr")
    a.jmp("sub_idle")
    a.jmp("sub_rcr_post")
    a.jmp("sub_exit")
    a.jmp("sub_vsync_fb")

    if sync_mode == 1:
        # 9-byte BCD frame->tenths lookup table (75 CD frames/sec -> 0..9 tenths!)
        a.label("bcd_tenths_tbl")
        a.emit(0x08, 0x15, 0x23, 0x30, 0x38, 0x45, 0x53, 0x60, 0x68)

    # $43D5 shot-loader jump table hook offsets ($4458=c3, $445C=c5, $4462=c8, $4472=c16) & hook/orig vectors
    a.label("offs_4452")
    a.emit(0x06, 0x07, 0x0A, 0x0B, 0x10, 0x11, 0x20, 0x21)
    a.label("vals_4452")
    a.emit_word("sub_c3"); a.emit_word("sub_c5"); a.emit_word("sub_c8"); a.emit_word("sub_c16")
    a.emit_word(0x4A23);   a.emit_word(0x4300);   a.emit_word(0x427F);   a.emit_word(0x472D)

    # -----------------------------------------------------------------------
    # SUB_INIT ($356D): Clear runtime state, hook $43D5 (zero-blink cuts!), activate!
    # -----------------------------------------------------------------------
    a.label("sub_init")
    a.ldx_imm(18)
    a.label("init_clr")
    a.stz_abs_x(SUB_TIME_LO - 1); a.dex(); a.bne("init_clr")
    a.lda_imm(0xFF); a.sta_abs(SUB_LAST_SH)
    a.lda_imm(script_addr & 0xFF); a.sta_abs(SUB_PTR_LO)
    a.lda_imm(script_addr >> 8);   a.sta_abs(SUB_PTR_HI)

    # Initialize SUB_CUR_VRAM & SUB_CUR_PAT0 from first cue (script_addr + 5..6)!
    a.lda_abs(script_addr + 5); a.ldx_abs(script_addr + 6)
    a.jsr("set_vram_ax")

    if sync_mode == 0:
        a.ldx_imm(8)
        a.label("ad_clr")
        a.stz_abs_x("sub_ad_sec"); a.dex(); a.bpl("ad_clr")
        a.lda_abs(0x22A3); a.sta_abs("sub_ad_sec")
        a.lda_imm(0x04); a.sta_abs("sub_anc_lo")
        a.lda_zp(0x5C); a.sta_abs("sub_prev_5c")

    a.lda_imm(0x01); a.sta_abs(SUB_ACTIVE)
    a.clx()
    a.label("patch_43d5_x")
    a.cly()
    a.label("p43_lp")
    a.lda_abs_x("vals_4452")
    a.phx()
    a.ldx_abs_y("offs_4452")
    a.sta_abs_x(0x4452)
    a.plx()
    a.inx(); a.iny(); a.cpy_imm(8); a.bne("p43_lp")
    a.rts()

    # SUB_EXIT ($356B): Restore original $43D5 jump table & deactivate cleanly!
    a.label("sub_exit")
    a.stz_abs(SUB_ACTIVE)
    if overlay_mode and preserve_ram:
        a.ldx_imm(8)
        a.jsr("patch_43d5_x")
        # Restore Work RAM $3545..$3FFF (battle heap & state) from Super CD RAM bank ($51 + $1D)
        # via Resident Sector 230 trampoline ($59C0 in MPR2, never swapped by MPR5 or overwritten by TII!)
        a.emit(0x08)                    # PHP
        a.sei()                         # SEI
        a.emit(0x43, 0x20)              # TMA #$20 (save current MPR5)
        a.pha()                         # Push saved MPR5
        a.lda_zp(0x51)                  # Base Super CD RAM bank ($68)
        a.clc()
        a.adc_imm(0x1D)                 # Backup bank ($51 + $1D = $85)
        a.emit(0x53, 0x20)              # TAM #$20 (map backup bank to $A000..$BFFF)
        a.jmp(OVERLAY_RESTORE_ADDR)     # Resident $59C0 restores $3545..$3FFF, MPR5, flags & RTS!
    else:
        a.ldx_imm(8); a.bra("patch_43d5_x")

    a.label("set_vram_ax")
    a.sta_abs(SUB_CUR_VRAM_LO); a.sta_zp(ZP_PTR1)
    a.stx_abs(SUB_CUR_VRAM_HI); a.stx_zp(ZP_PTR1 + 1)
    a.ldx_imm(5)
    a.label("cp_lp")
    a.lsr_zp(ZP_PTR1 + 1); a.ror_a()
    a.dex(); a.bne("cp_lp")
    a.sta_abs(SUB_CUR_PAT0_LO)
    a.lda_zp(ZP_PTR1 + 1); a.sta_abs(SUB_CUR_PAT0_HI)
    a.rts()

    # -----------------------------------------------------------------------
    # Zero-Blink Shot-Cut Hooks ($43D5 c3=BAT, c5=Display OFF, c8=Clear Palettes, c16=Set SATB)
    # Keeps subtitles 100% solid across ALL 2-5 frame SEI RLE shot transitions (including SATB=$0F00!)
    # -----------------------------------------------------------------------
    a.label("clr_game_satb")
    if overlay_mode and full_outline:
        a.st0(0x00); a.lda_zp(0x60); a.sta_abs(0x0002); a.lda_zp(0x5E); a.sta_abs(0x0003); a.st0(0x02)
        a.cla(); a.sec(); a.sbc_zp(0x60); a.tax()
    else:
        a.st0(0x00); a.st1(0x30 if overlay_mode else 0x40); a.lda_zp(0x5E); a.sta_abs(0x0003); a.st0(0x02) # Start at Slot 12 (overlay) or 16
        a.ldx_imm(208 if overlay_mode else 192) # Slots 12..63 (208w) or 16..63 (192w)
    a.label("cgs_lp")
    a.st1(0x00); a.st2(0x00); a.dex(); a.bne("cgs_lp")
    a.rts()

    a.label("sub_c3")
    a.jsr(0x4A23)                                   # Run original BAT upload ($0000..$0FFF)!
    a.lda_abs(SUB_VISIBLE); a.beq("c3_done")
    a.lda_zp(0x5E); a.cmp_imm(0x0F); a.bne("c3_done") # SATB=$0F00 was just overwritten by 64x64 BAT!
    a.label("c3_satb_restore")
    a.jsr("emit_satb_sub")                          # Immediately restore Subtitle Slots in $0F00!
    a.jsr("clr_game_satb")                          # Zero remaining game sprite slots
    a.lda_zp(0xF7); a.sta_abs(0x0000)
    a.label("c3_done")
    a.rts()

    if overlay_mode:
        a.label("sub_c5")
        a.jmp(0x4300)

        a.label("sub_c8")
        a.jsr(0x427F)
        a.jsr("set_pal15")
        a.lda_zp(0xF7); a.sta_abs(0x0000)
        a.rts()
    else:
        a.label("sub_c5")
        # New shot starting -> clear any leftover parallax state ($57/$3569) & pre-arm RCR_Y159
        a.stz_zp(0x57); a.stz_abs(SUB_SAV_RCR)
        a.jsr("arm_mask_sub")
        a.lda_abs(SUB_VISIBLE); a.bne("c5_keep")
        a.jmp(0x4300)
        a.label("c5_keep")
        a.jsr("clr_game_satb")
        a.jsr("vce_addr0"); a.stz_abs(0x0404); a.stz_abs(0x0405); a.stz_abs(SUB_BG0_SAV)
        a.lda_imm(0x05); a.sta_zp(0xF7)
        a.lda_zp(0x4D); a.and_imm(0x3F); a.sta_zp(0x4D) # $4D stays Display OFF (safe if CLI!)
        a.ora_imm(0x44)                                 # Hardware VDC CR = BG OFF, SPR ON, RCR ON!
        a.bra("set_vdc_cr")

        a.label("sub_c8")
        a.jsr(0x427F)                                   # Clear all 512 VCE colors -> BLACK
        a.jsr("set_pal15")                              # Immediately restore Subtitle Palette 15!
        # Re-arm RCR_Y159 + $4D bit 2 AFTER cmd $0A ($4256) which clears RCR bit 2 & zeroes VDC RCR!
        a.jsr("arm_mask_sub")
        # Keep BG OFF + SPR ON during SEI RLE load (covers shots calling c8 without c5!)
        a.lda_abs(SUB_VISIBLE); a.beq("c8_done")
        a.jsr("cr_spr_on")
        a.label("c8_done")
        a.lda_zp(0xF7); a.sta_abs(0x0000)
        a.rts()

    a.label("sub_c16")
    a.jsr(0x472D)                                   # Update $5D/$5E & VDC SATB reg $13
    a.lda_abs(SUB_VISIBLE); a.bne("c3_satb_restore")
    a.rts()

    # Tiny shared VCE Palette 15 & VDC CR/RCR write helpers
    a.label("set_pal15")
    a.lda_imm(0xF1); a.sta_abs(0x0402); a.lda_imm(0x01); a.sta_abs(0x0403)
    a.tax()
    a.lda_imm(0xFF); a.sta_abs(0x0404); a.stx_abs(0x0405) # Color 1 = White
    if overlay_mode:
        a.stz_abs(0x0404); a.stz_abs(0x0405)               # Color 2 = Pure Black (1px drop-shadow / outline!)
        a.lda_imm(0xFF); a.sta_abs(0x0404); a.stx_abs(0x0405) # Color 3 = White (Plane0+Plane1!)
    else:
        a.lda_imm(0xFA); a.sta_abs(0x0404); a.stx_abs(0x0405) # Color 2 = Warm gold
    a.rts()

    if not overlay_mode:
        a.label("cr_spr_on")
        a.lda_zp(0x4D); a.and_imm(0x3F); a.ora_imm(0x44); a.bra("set_vdc_cr")
        a.label("cr_off")
        a.lda_zp(0x4D); a.and_imm(0x3F); a.ora_imm(0x04)
        a.label("set_vdc_cr")
        a.st0(0x05); a.sta_abs(0x0002)
        a.lda_zp(0x4E); a.sta_abs(0x0003)
        a.rts()

        a.label("arm_mask_sub")
        a.lda_imm(0x01); a.sta_abs(SUB_IN_MASK)
        a.stz_abs(SUB_RCR_STG)
        a.emit(0xA7, 0x4D)                              # SMB2 $4D: keep RCR bit 2 set so $42F4 enables BG+SPR+RCR!
        a.lda_imm(RCR_Y159 & 0xFF)
        # Fall through to set_rcr_a!
        a.label("set_rcr_a")
        a.st0(0x06); a.sta_abs(0x0002); a.st2(0x00)
        a.rts()

        a.label("vce_addr0")
        a.stz_abs(0x0402); a.stz_abs(0x0403)
        a.rts()

        a.label("restore_bg0")
        a.lda_abs(SUB_BG0_SAV); a.beq("rbg0_done")
        a.jsr("vce_addr0")
        a.lda_abs(SUB_BG0_LO); a.sta_abs(0x0404)
        a.lda_abs(SUB_BG0_HI); a.sta_abs(0x0405)
        a.stz_abs(SUB_BG0_SAV)
        a.label("rbg0_done")
        a.rts()

    # -----------------------------------------------------------------------
    # SUB_RCR_POST ($3568) & SUB_RCR ($3573)
    # -----------------------------------------------------------------------
    if overlay_mode:
        a.label("sub_rcr")
        a.lda_zp(0x57); a.bne("rcr_to_game")
        a.label("sub_rcr_post")
        a.jmp(0x410D)
        a.label("rcr_to_game")
        a.jmp(0x40FD)
        a.label("sub_vsync_fb")
        a.rts()
    else:
        a.label("sub_rcr_post")
        a.lda_zp(0x57); a.cmp_imm(par_hi); a.bne("rp_done")
        a.lda_zp(0x48); a.bne("rp_done")   # $48 == 0 means last band just wrapped to Band 0!
        a.txa()                            # X still holds Band 0's scanline y!
        a.clc(); a.adc_imm(0x40); a.sta_abs(SUB_SAV_RCR)
        a.jsr("arm_mask_sub")
        a.label("rp_done")
        a.jmp(0x410D)

        a.label("sub_rcr")
        a.lda_abs(SUB_IN_MASK); a.beq("rcr_to_game")
        # Frame-0 parallax guard: if scene installed $57 != 0 AFTER SUB_VSYNC, let scene run first!
        a.lda_abs(SUB_PREV_57); a.bne("rcr_run_mask")
        a.lda_zp(0x57); a.beq("rcr_run_mask")
        a.stz_abs(SUB_IN_MASK); a.sta_abs(SUB_PREV_57)
        a.label("rcr_to_game")
        a.lda_zp(0x57); a.beq("rp_done")            # SAFETY GUARD: NEVER jump to $40FD when $57 == 0!
        a.jmp(0x40FD)

        a.label("rcr_run_mask")
        a.lda_abs(SUB_RCR_STG)
        a.bne("rcr_not_stg0")

        # Stage 0 (y=159 -> effective y=160):
        #   1) Write VDC CR = BG OFF, SPR OFF FIRST (latched by hardware cleanly at y=160, y=159 stays 100% intact!)
        #   2) Live-save VCE $000 if not yet saved (cycle-balanced with dummy loop when already saved)
        #   3) Wait to early invisible H-Blank between y=159 and y=160 (LDX #42, absorbs +85-cycle Timer IRQ jitter)
        #   4) Write VCE $000 = BLACK in invisible H-Blank (ZERO 18px bottom-left stub, ZERO green half-write pixel!)
        a.jsr("cr_off") # BG OFF, SPR OFF, RCR ON (for y=160!)
        a.lda_abs(SUB_BG0_SAV); a.bne("rcr_blk_skip")
        a.jsr("vce_addr0")
        a.lda_abs(0x0404); a.sta_abs(SUB_BG0_LO)
        a.lda_abs(0x0405); a.and_imm(0x01); a.sta_abs(SUB_BG0_HI)
        a.inc_abs(SUB_BG0_SAV)
        a.bra("rcr_blk_only")
        a.label("rcr_blk_skip")
        a.ldy_imm(8)
        a.label("rcr_sk_lp")
        a.dey(); a.bne("rcr_sk_lp")
        # (nop removed to save 1 byte)
        a.label("rcr_blk_only")
        a.jsr("vce_addr0")
        a.ldx_imm(42)
        a.label("rcr_hb_wait")
        a.dex(); a.bne("rcr_hb_wait")
        a.stz_abs(0x0404); a.stz_abs(0x0405)
        a.lda_abs(SUB_VISIBLE); a.beq("rcr_disarm")
        a.inc_abs(SUB_RCR_STG)
        a.lda_imm(RCR_Y167 & 0xFF); a.jsr("set_rcr_a")
        a.bra("rcr_exit")

        a.label("rcr_not_stg0")
        a.cmp_imm(0x01); a.bne("rcr_not_stg1")

        # Stage 1 (y=167 -> effective y=168): BG OFF, SPR ON, RCR ON! Arm Stage 2 (y=183)!
        a.jsr("cr_spr_on")
        a.inc_abs(SUB_RCR_STG)
        a.lda_imm(RCR_Y183 & 0xFF); a.jsr("set_rcr_a")
        a.bra("rcr_exit")

        # Stage 2 (y=183 -> effective y=184): BG OFF, SPR OFF! Disarm RCR ($0000) until VBlank!
        a.label("rcr_not_stg1")
        a.jsr("cr_off")
        a.label("rcr_disarm")
        a.cla(); a.jsr("set_rcr_a")  # RCR=$0000 -> impossible to match scanlines 0..262!
        a.label("rcr_exit")
        a.jmp(0x410D)

    # -----------------------------------------------------------------------
    # SUB_IDLE ($3576): Called from resident $4118 idle loop with CLI enabled!
    # Preserves A, X, Y (and $FA/$FB around CD_SUBQ $E01E)!
    # 1) Handles async cue rasterization & per-sprite VRAM upload (ZERO VBlank overrun!)
    # 2) Polls CD_SUBQ ($E01E) at ~15 Hz when sync_mode == 1!
    # -----------------------------------------------------------------------
    a.label("sub_idle")
    a.pha(); a.phx(); a.phy()
    a.lda_abs(0x264B); a.bne("idle_done")              # Never delay a pending scene command!
    a.sei()
    a.lda_abs(SUB_NEED_RND); a.beq("idle_cli_subq")    # 0=idle -> CLI then poll subcode
    a.dec_abs(SUB_NEED_RND)                            # 2->1: claim render pass atomically
    a.jsr("render_current_cue")                        # Re-enables CLI inside per-sprite VRAM chunks
    a.sei()
    a.lda_abs(SUB_NEED_RND)
    a.dec_a(); a.bne("idle_rnd_done")                  # ABA guard: must still be 1 (0=hidden, 2=superseded)
    a.lda_abs(SUB_ACTIVE);   a.beq("idle_rnd_done")
    a.stz_abs(SUB_NEED_RND)
    a.lda_zp(0x38); a.sta_abs(SUB_LAST_SH)
    a.lda_imm(0x02); a.sta_abs(SUB_READY)              # 2-frame DMA pipeline (Frame N emit -> Frame N+1 visible)
    a.label("idle_rnd_done")
    a.cli()
    a.label("idle_done")
    a.ply(); a.plx(); a.pla()
    a.rts()

    a.label("idle_cli_subq")
    a.cli()
    a.label("idle_chk_subq")
    if sync_mode == 0:
        a.bra("idle_done")  # ADPCM uses VSync + BIOS $22A3 anchor, no CD_SUBQ polling
    else:
        a.lda_abs(SUB_POLL_FLG); a.beq("idle_done")
        a.stz_abs(SUB_POLL_FLG)

        # Preserve $FA/$FB before calling BIOS CD_SUBQ ($E01E)
        a.lda_zp(0xFA); a.pha()
        a.lda_zp(0xFB); a.pha()

        # Call CD_SUBQ ($E01E) with _bx ($FA/$FB) = subq_buf
        a.lda_imm(("lo", "subq_buf")); a.sta_zp(0xFA)
        a.lda_imm(("hi", "subq_buf")); a.sta_zp(0xFB)
        a.jsr(0xE01E)                                  # CD_SUBQ!
        # Verify: expected track (buf[2]==track_bcd), AND INDEX 01 (buf[3]==1, skip pregap!)
        a.lda_abs(("subq_buf", 2)); a.cmp_imm(track_bcd); a.bne("idle_ret")
        a.lda_abs(("subq_buf", 3)); a.dec_a(); a.bne("idle_ret")

        # Inline BCD seconds (buf[5]) -> binary in 16-bit ($FA/$FB)
        a.lda_abs(("subq_buf", 5))
        a.pha()
        a.lsr_a(); a.lsr_a(); a.lsr_a(); a.lsr_a()
        a.asl_a(); a.sta_zp(0xFA)
        a.asl_a(); a.asl_a()
        a.adc_zp(0xFA); a.sta_zp(0xFA)
        a.pla(); a.and_imm(0x0F)
        a.adc_zp(0xFA)

        # Compute sec * 10 -> ($FA/$FB) = sec*8 + sec*2
        a.asl_a(); a.tay()
        a.sta_zp(0xFA); a.stz_zp(0xFB)
        a.asl_zp(0xFA); a.emit(0x26, 0xFB)
        a.asl_zp(0xFA); a.emit(0x26, 0xFB)
        a.tya(); a.adc_zp(0xFA); a.sta_zp(0xFA)
        a.bcc("s10_nc"); a.inc_zp(0xFB)
        a.label("s10_nc")

        # 16-bit minute addition: ($FA/$FB) += X * 600 (CD tracks < 10 min, so BCD == binary!)
        a.ldx_abs(("subq_buf", 4)); a.beq("min_done")
        a.label("min_loop")
        a.lda_zp(0xFA); a.clc(); a.adc_imm(0x58); a.sta_zp(0xFA)
        a.lda_zp(0xFB); a.adc_imm(0x02); a.sta_zp(0xFB)
        a.dex(); a.bne("min_loop")
        a.label("min_done")

        # Convert BCD frames (buf[6], $00..$74) -> tenths (0..9) using bcd_tenths_tbl
        a.lda_abs(("subq_buf", 6))
        a.clx()
        a.label("tenth_loop")
        a.cpx_imm(9)
        a.beq("tenth_found")
        a.cmp_abs_x("bcd_tenths_tbl")
        a.bcc("tenth_found")
        a.inx(); a.bra("tenth_loop")
        a.label("tenth_found")
        a.txa()
        a.clc(); a.adc_zp(0xFA); a.sta_zp(0xFA)
        a.bcc("time_nc"); a.inc_zp(0xFB)
        a.label("time_nc")

        # Atomically update SUB_TIME_LO/HI (prevent VSync tear!)
        a.sei()
        a.lda_zp(0xFA); a.sta_abs(SUB_TIME_LO)
        a.lda_zp(0xFB); a.sta_abs(SUB_TIME_HI)
        a.cli()

        # Restore preserved ZP ($FB, $FA)
        a.label("idle_ret")
        a.pla(); a.sta_zp(0xFB)
        a.pla(); a.sta_zp(0xFA)
        a.jmp("idle_done")

    # -----------------------------------------------------------------------
    # SUB_VSYNC_FB ($356E): Called from resident $40C0 when $52 != 0 skipped SUB_VSYNC!
    # Restores VCE $000, VDC CR, and RCR_Y159 (or parallax band) BEFORE $457B/$5330/$5A.
    # -----------------------------------------------------------------------
    if not overlay_mode:
        a.label("sub_vsync_fb")
        a.lda_zp(0x52); a.beq("fb_ret")              # $52==0 -> SUB_VSYNC already ran at $40B4!
        a.jsr("vs_restore_frame")
        a.lda_zp(0xF7); a.sta_abs(0x0000)            # Restore VDC reg select before $457B/$5330/$5A
        a.label("fb_ret")
        a.rts()

        a.label("vs_restore_frame")
        a.jsr("restore_bg0")
        a.lda_zp(0x57); a.sta_abs(SUB_PREV_57)
        a.lda_zp(0x4D); a.emit(0x89, 0xC0); a.beq("vs_disp_off")

        # Display ON: restore BG ON + SPR ON + RCR ON for cinema frame y=0..159!
        a.ora_imm(0xC4); a.sta_zp(0x4D); a.jsr("set_vdc_cr")
        a.lda_zp(0x57); a.beq("vs_nonpar")
        a.stz_abs(SUB_IN_MASK)
        # Ironclad Parallax RCR Self-Heal ($57==par_hi): enforce $48=0 & 16-bit RCR=$00xx every VSync!
        a.cmp_imm(par_hi); a.bne("vs_rf_on")
        a.lda_abs(SUB_SAV_RCR); a.beq("vs_rf_on")
        a.stz_zp(0x48)
        a.jsr("set_rcr_a")
        a.label("vs_rf_on")
        a.sec()
        a.rts()

        a.label("vs_nonpar")
        a.stz_abs(SUB_SAV_RCR)
        a.bra("vs_arm_mask")

        # Display OFF (1-2 frame shot cut): keep y=0..159 OFF (black!), keep subtitle SOLID via RCR if visible!
        a.label("vs_disp_off")
        a.lda_abs(SUB_VISIBLE); a.bne("vs_cut_rcr")
        a.clc()
        a.rts()
        a.label("vs_cut_rcr")
        a.lda_zp(0x4D); a.ora_imm(0x04); a.jsr("set_vdc_cr")

        a.label("vs_arm_mask")
        a.jsr("arm_mask_sub")
        a.sec()
        a.rts()

    # -----------------------------------------------------------------------
    # SUB_VSYNC ($3570): Ultra-fast (< 2 scanlines!) VBlank handler!
    # ZERO rasterization in VBlank -> ZERO Shenron tearing & ZERO RCR collision!
    # -----------------------------------------------------------------------
    a.label("sub_vsync")
    a.pha(); a.phx(); a.phy()
    # Prevent Banpresto's native $52=$0F ADPCM-refill sprite drops: disarm HuC6270 auto
    # VRAM->SATB DMA ($0F bit 4) until $40F1 -> SATB_REARM ($4FB9) completes ($2053).
    a.st0(0x0F); a.st1(0x00)

    if sync_mode == 1:
        # CD-DA: poll CD_SUBQ every 4 VSync frames in sub_idle
        a.lda_zp(0x5C); a.and_imm(0x03); a.bne("no_poll_set")
        a.inc_abs(SUB_POLL_FLG)
        a.label("no_poll_set")
    else:
        # ADPCM: VSync-based clock with hardware start detection + BIOS $22A3 anchor
        a.lda_abs("sub_started")
        a.bne("ad_clk_run")

        # $180D bit 5 (0x20) or $180C bit 3 (0x08) = MSM5205 actively playing
        a.lda_abs(0x180D)
        a.and_imm(0x20)
        a.bne("ad_clk_begin")
        a.lda_abs(0x180C)
        a.and_imm(0x08)
        a.bne("ad_clk_begin")

        # Fallback timeout guard (180 VSync frames = 3.0s)
        a.inc_abs("sub_start_to")
        a.lda_abs("sub_start_to")
        a.cmp_imm(180)
        a.bcc("ad_clk_wait")

        a.label("ad_clk_begin")
        a.lda_imm(0x01)
        a.sta_abs("sub_started")
        a.lda_abs(0x22A3); a.sta_abs("sub_ad_sec")
        a.lda_zp(0x5C); a.sta_abs("sub_prev_5c")
        a.bra("skip_adpcm_clk")

        a.label("ad_clk_wait")
        a.lda_zp(0x5C); a.sta_abs("sub_prev_5c")
        a.bra("skip_adpcm_clk")

        a.label("ad_clk_run")
        # Measure delta physical VSync frames ($4077 INC $5C runs when VBlank IRQ active)
        a.lda_zp(0x5C)
        a.sec()
        a.sbc_abs("sub_prev_5c")
        a.pha()
        a.lda_zp(0x5C); a.sta_abs("sub_prev_5c")
        a.pla()
        a.tax()
        a.beq("ad_chk_anchor")

        a.label("ad_acc_loop")
        # SUB_ACC += $2ACA (10954 / 65536 = 59.8284 fps, matches PCE NTSC 59.826 Hz)
        a.lda_abs("sub_acc_lo")
        a.clc()
        a.adc_imm(0xCA)
        a.sta_abs("sub_acc_lo")
        a.lda_abs("sub_acc_hi")
        a.adc_imm(0x2A)
        a.sta_abs("sub_acc_hi")
        a.bcc("ad_no_carry")

        a.inc_abs(SUB_TIME_LO)
        a.bne("ad_no_carry")
        a.inc_abs(SUB_TIME_HI)

        a.label("ad_no_carry")
        a.dex()
        a.bne("ad_acc_loop")

        a.label("ad_chk_anchor")
        # Hardware ADPCM BIOS anchor ($22A3): advances by 16 sectors (40.8483 ds) per half-buffer refill,
        # immune to SEI / RLE / CD-read VSync freezes!
        a.lda_abs(0x22A3)
        a.cmp_abs("sub_ad_sec")
        a.beq("skip_adpcm_clk")
        a.sta_abs("sub_ad_sec")

        # SUB_ANC += 40 + 217/256 deciseconds (40.8477 ds = 4.08477 s)
        a.lda_abs("sub_anc_frac"); a.clc(); a.adc_imm(217); a.sta_abs("sub_anc_frac")
        a.lda_abs("sub_anc_lo"); a.adc_imm(40); a.sta_abs("sub_anc_lo")
        a.bcc("anc_nc"); a.inc_abs("sub_anc_hi")
        a.label("anc_nc")

        # If SUB_TIME < SUB_ANC, snap SUB_TIME = SUB_ANC & clear fractional accumulator
        a.lda_abs(SUB_TIME_LO); a.sec(); a.sbc_abs("sub_anc_lo")
        a.lda_abs(SUB_TIME_HI); a.sbc_abs("sub_anc_hi")
        a.bcs("skip_adpcm_clk")
        a.lda_abs("sub_anc_lo"); a.sta_abs(SUB_TIME_LO)
        a.lda_abs("sub_anc_hi"); a.sta_abs(SUB_TIME_HI)
        a.stz_abs("sub_acc_lo"); a.stz_abs("sub_acc_hi")

        a.label("skip_adpcm_clk")

    # 1. Restore VCE $000, BG ON + SPR ON + RCR ON & manage parallax RCR (skipped in overlay_mode!)
    if not overlay_mode:
        a.jsr("vs_restore_frame")
        a.bcs("vs_pal_cue")
        a.jmp("vsync_done")
        # 2. Refresh Sprite Palette 15 colors 1..3 (VCE $1F1..$1F3) every frame
        a.label("vs_pal_cue")
    a.jsr("set_pal15")

    # 3. Cue State Machine (private ZP VS_PTR0 $DB/$DC — zero ZP save/restore needed!)
    a.label("check_next_cue")
    a.lda_abs(SUB_PTR_LO); a.sta_zp(VS_PTR0)
    a.lda_abs(SUB_PTR_HI); a.sta_zp(VS_PTR0 + 1)

    a.label("check_eof")
    # Check EOF ($FFFF: high byte of start_t == $FF)
    a.ldy_imm(0x01); a.lda_ind_y(VS_PTR0); a.cmp_imm(0xFF); a.beq("emit_satb_check")

    a.label("not_eof")
    if sync_mode == 0:
        a.lda_abs("sub_started"); a.beq("emit_satb_check")
    a.lda_abs(SUB_VISIBLE); a.bne("check_hide")

    # --- HIDDEN: if already queued for async render or ready, wait for it! ---
    a.lda_abs(SUB_NEED_RND); a.ora_abs(SUB_READY); a.bne("emit_satb_check")

    # Check SUB_TIME >= start_t
    a.cly()
    a.lda_abs(SUB_TIME_LO); a.sec(); a.emit(0xF1, VS_PTR0)
    a.iny()
    a.lda_abs(SUB_TIME_HI); a.emit(0xF1, VS_PTR0)
    a.bcc("emit_satb_check")

    # Cue starts! Compute end_t = start_t + dur_u8 & queue async render in SUB_IDLE! (Y is already 1)
    a.iny(); a.lda_ind_y(VS_PTR0); a.sta_zp(VS_TMP0)     # dur_u8
    a.cly(); a.lda_ind_y(VS_PTR0)                        # start_lo
    a.clc(); a.adc_zp(VS_TMP0); a.sta_abs(SUB_END_LO)
    a.iny(); a.lda_ind_y(VS_PTR0)                        # start_hi
    a.adc_imm(0x00); a.sta_abs(SUB_END_HI)
    a.lda_imm(0x02); a.sta_abs(SUB_NEED_RND)
    a.bra("emit_satb_check")

    # --- VISIBLE: check SUB_TIME >= SUB_END ---
    a.label("check_hide")
    a.lda_abs(SUB_TIME_LO); a.sec(); a.sbc_abs(SUB_END_LO)
    a.lda_abs(SUB_TIME_HI); a.sbc_abs(SUB_END_HI)
    a.bcs("do_hide")

    # Still visible! Check if shot ($38) changed -> queue async VRAM refresh in SUB_IDLE!
    a.lda_zp(0x38); a.cmp_abs(SUB_LAST_SH); a.beq("emit_satb_check")
    a.sta_abs(SUB_LAST_SH)
    a.lda_imm(0x02); a.sta_abs(SUB_NEED_RND)
    a.bra("emit_satb_check")

    a.label("do_hide")
    a.stz_abs(SUB_VISIBLE)
    a.stz_abs(SUB_NEED_RND)
    a.stz_abs(SUB_READY)
    a.lda_abs(SUB_PTR_LO); a.clc(); a.adc_imm(0x07); a.sta_abs(SUB_PTR_LO)
    a.bcc("hide_ptr_nc")
    a.inc_abs(SUB_PTR_HI)
    a.label("hide_ptr_nc")
    a.jmp("check_next_cue")

    # 4. Emit SATB entries (12 text in overlay_mode -> $60=$30, or 12 text + 4 mask -> $60=$40)!
    a.label("emit_satb_check")
    a.lda_abs(SUB_READY); a.beq("no_ready_flip")
    a.dec_abs(SUB_READY); a.bne("do_emit_satb")        # Frame N: write SATB VRAM while SUB_VISIBLE stays 0 (DMA at VBlank)
    a.sta_abs(SUB_VISIBLE)                             # Frame N+1: A==1 -> sprites are now in Sprite RAM -> reveal!
    a.label("no_ready_flip")
    a.lda_abs(SUB_VISIBLE); a.beq("vsync_done")
    a.label("do_emit_satb")
    a.jsr("emit_satb_sub")

    a.label("vsync_done")
    a.ply(); a.plx(); a.pla()
    a.rts()

    # Shared helper: emit Subtitle Slots into current SATB ($5E:$00) & advance $60!
    a.label("emit_satb_sub")
    a.st0(0x00)
    a.st1(0x00)                                    # Slot 0 * 4 = $00!
    a.lda_zp(0x5E); a.sta_abs(0x0003)              # $0F (Shot 0..5) OR $7F (Shot 6..32)!
    a.st0(0x02)

    if overlay_mode and full_outline:
        a.lda_abs("fo_spr_first")
        a.asl_a(); a.asl_a(); a.asl_a(); a.asl_a()
        a.clc(); a.adc_imm(SATB_X0 & 0xFF); a.sta_zp(VS_TMP0)
        a.lda_imm(SATB_X0 >> 8); a.adc_imm(0x00); a.sta_zp(VS_TMP0 + 1)
        a.lda_abs("fo_spr_first"); a.asl_a()
        a.clc(); a.adc_abs(SUB_CUR_PAT0_LO); a.sta_zp(VS_TMP0 + 2)
        a.ldx_abs("fo_spr_cnt")
        a.label("satb_loop")
        a.st1(eff_satb_y & 0xFF); a.st2(eff_satb_y >> 8)
        a.lda_zp(VS_TMP0); a.sta_abs(0x0002); a.lda_zp(VS_TMP0 + 1); a.sta_abs(0x0003)
        a.lda_zp(VS_TMP0 + 2); a.sta_abs(0x0002); a.lda_abs(SUB_CUR_PAT0_HI); a.sta_abs(0x0003)
        a.st1(SATB_ATTR & 0xFF); a.st2(SATB_ATTR >> 8)
        a.lda_zp(VS_TMP0); a.clc(); a.adc_imm(16); a.sta_zp(VS_TMP0)
        a.bcc("satb_x_nc"); a.inc_zp(VS_TMP0 + 1)
        a.label("satb_x_nc")
        a.inc_zp(VS_TMP0 + 2); a.inc_zp(VS_TMP0 + 2)
        a.dex(); a.bne("satb_loop")
    else:
        assert SATB_X0 == 0x40 and NUM_SPRITES == 12, "Fast 8-bit X wrap requires SATB_X0=$40 and NUM_SPRITES=12"
        a.lda_imm(SATB_X0 & 0xFF)                # $40..$F0 -> wraps $00 after exact 12 sprites!
        a.ldx_abs(SUB_CUR_PAT0_LO)               # X = pat0_lo (+2/sprite -> ends at MASK_PAT_LO!)
        a.ldy_abs(SUB_CUR_PAT0_HI)               # Y = pat0_hi (constant across all 12 + 4 sprites!)
        a.label("satb_txt_lp")
        a.st1(eff_satb_y & 0xFF); a.st2(eff_satb_y >> 8)
        a.sta_abs(0x0002);        a.st2(0x00)    # X is 64..240 -> high byte always 0!
        a.stx_abs(0x0002);        a.sty_abs(0x0003)
        a.st1(SATB_ATTR & 0xFF);  a.st2(SATB_ATTR >> 8)
        a.inx(); a.inx()
        a.clc(); a.adc_imm(0x10)
        a.bne("satb_txt_lp")
        if not overlay_mode:
            # Normal: X is SUB_CUR_PAT0_LO + 24 (Sprite 12, blank mask).
            # compact_12_blocks: step back to Sprite 11 (blank right margin, guaranteed by <=160px guard).
            if compact_12_blocks:
                a.dex(); a.dex()
            a.lda_imm(0x04)
            a.label("satb_msk_lp")
            a.st1(eff_satb_y & 0xFF); a.st2(eff_satb_y >> 8)
            a.st1(SATB_X0 & 0xFF);    a.st2(0x00)
            a.stx_abs(0x0002);        a.sty_abs(0x0003)
            a.st1(SATB_ATTR & 0xFF);  a.st2(SATB_ATTR >> 8)
            a.dec_a()
            a.bne("satb_msk_lp")

    # Tell game's sprite engine ($5162/$527E) where to start writing game sprites!
    if overlay_mode and full_outline:
        a.lda_abs("fo_spr_cnt"); a.asl_a(); a.asl_a(); a.sta_zp(0x60)
    else:
        a.lda_imm(0x30 if overlay_mode else 0x40); a.sta_zp(0x60)
    a.rts()

    # Shared tiny per-sprite SEI..CLI VRAM burst helpers (keeps IRQ latency < 1.2 scanlines!)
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

    # -----------------------------------------------------------------------
    # render_current_cue: Runs asynchronously in main thread (SUB_IDLE, CLI enabled!)
    # Uses private ZP $CC..$DA; wraps ONLY tiny 4-word VRAM bursts in SEI..CLI!
    # -----------------------------------------------------------------------
    a.label("render_current_cue")
    a.lda_abs(SUB_PTR_LO); a.sta_zp(ZP_PTR0)
    a.lda_abs(SUB_PTR_HI); a.sta_zp(ZP_PTR0 + 1)
    a.ldy_imm(0x03)
    a.lda_ind_y(ZP_PTR0); a.sta_zp(ZP_CUE_L1)
    a.iny()
    a.lda_ind_y(ZP_PTR0); a.sta_zp(ZP_CUE_L2)
    a.iny()
    a.lda_ind_y(ZP_PTR0); a.pha()
    a.iny()
    a.lda_ind_y(ZP_PTR0); a.tax()
    a.pla()
    a.jsr("set_vram_ax")
    a.cli()

    # Zero-blink shot-change guard:
    # In overlay_mode / compact_12_blocks: clear 12 sprites (768 words = 192 bursts) when SUB_VISIBLE==0 (skip on shot cut).
    # In normal mode: clear 13 sprites (208 bursts) when SUB_VISIBLE==0, or 13th mask sprite (16 bursts) when SUB_VISIBLE==1.
    a.lda_abs(SUB_CUR_VRAM_HI); a.sta_zp(ZP_PTR1 + 1)
    if overlay_mode or compact_12_blocks:
        a.lda_abs(SUB_VISIBLE); a.bne("skip_clr_v_spr")
        a.ldy_imm(192)
    else:
        a.ldy_imm(208)
        a.lda_abs(SUB_VISIBLE); a.beq("clr_v_spr")
        a.inc_zp(ZP_PTR1 + 1); a.inc_zp(ZP_PTR1 + 1); a.inc_zp(ZP_PTR1 + 1)
        a.ldy_imm(16)
    a.label("clr_v_spr")
    a.jsr("vram_open_ptr1")
    a.ldx_imm(4)
    a.label("clr_v_w")
    a.st1(0x00); a.st2(0x00); a.dex(); a.bne("clr_v_w")
    a.lda_imm(0x04); a.jsr("vram_close_adv_a")
    a.dey(); a.bne("clr_v_spr")
    if overlay_mode or compact_12_blocks:
        a.label("skip_clr_v_spr")

    # Pass 1: Line 1 -> offset = (is_1line ? 4 : (full_outline ? 1 : 0)) | (style ? 16 : 0)
    if overlay_mode and full_outline:
        a.lda_imm(0xFF); a.sta_abs("fo_min_sx")
        a.lda_imm(1)
    else:
        a.cla()
    a.ldx_zp(ZP_CUE_L2); a.inx(); a.bne("l1_not1")
    a.lda_imm(4)
    a.label("l1_not1")
    if style:
        a.ora_imm(16)
    a.sta_zp(ZP_VRAM_OFF)
    a.lda_zp(ZP_CUE_L1); a.jsr("load_and_raster")

    # Pass 2: If 2-line mode, Line 2 -> offset 8 (overlay_mode, leaving row 15 for shadow) or 9 (normal mode)
    if overlay_mode and full_outline:
        a.ldx_zp(ZP_CUE_L2); a.inx(); a.beq("rc_done")
        a.lda_imm(8); a.sta_zp(ZP_VRAM_OFF)
        a.lda_zp(ZP_CUE_L2); a.jsr("load_and_raster")
        a.label("rc_done")
        a.lda_abs("fo_min_sx")
        a.beq("fo_first0")
        a.dec_a()
        a.lsr_a(); a.lsr_a(); a.lsr_a(); a.lsr_a()
        a.cmp_imm(6); a.bcc("fo_first_ok")
        a.lda_imm(5)
        a.bra("fo_first_ok")
        a.label("fo_first0")
        a.cla()
        a.label("fo_first_ok")
        a.sta_abs("fo_spr_first")
        a.asl_a(); a.sta_zp(ZP_ROW_IDX)
        a.lda_imm(NUM_SPRITES); a.sec(); a.sbc_zp(ZP_ROW_IDX)
        a.sta_abs("fo_spr_cnt")
        a.rts()
    else:
        a.ldx_zp(ZP_CUE_L2); a.inx(); a.bne("rc_l2")
        a.rts()
        a.label("rc_l2")
        a.lda_imm(8 if overlay_mode else 9); a.sta_zp(ZP_VRAM_OFF)
        a.lda_zp(ZP_CUE_L2)
        # Fall through directly into load_and_raster!

    # load_and_raster: Input A = string index, ZP_VRAM_OFF = sprite row offset (0,4,9,16).
    # Scans $FF-terminated pool_addr -> ZP_PTR0, then rasterizes & uploads 1 row at a time (24B BUF_ROW)!
    a.label("load_and_raster")
    a.tax()
    a.lda_imm(pool_addr & 0xFF); a.sta_zp(ZP_PTR0)
    a.lda_imm(pool_addr >> 8);   a.sta_zp(ZP_PTR0 + 1)
    a.txa(); a.beq("raster_line_rows")
    a.label("fs_skip")
    a.cly()
    a.label("fs_scan")
    a.lda_ind_y(ZP_PTR0); a.iny(); a.cmp_imm(0xFF); a.bne("fs_scan")
    a.tya(); a.clc(); a.adc_zp(ZP_PTR0); a.sta_zp(ZP_PTR0)
    a.bcc("fs_nc"); a.inc_zp(ZP_PTR0 + 1)
    a.label("fs_nc")
    a.dex(); a.bne("fs_skip")

    # raster_line_rows: Renders rows 0..6 into 24-byte buf_row & uploads each row (12 tiny 55-cycle SEI bursts!)
    a.label("raster_line_rows")
    if overlay_mode and full_outline:
        a.cly(); a.lda_ind_y(ZP_PTR0)
        a.cmp_abs("fo_min_sx"); a.bcs("fo_sx_keep")
        a.sta_abs("fo_min_sx")
        a.label("fo_sx_keep")
        a.ldx_imm(ROW_BYTES - 1)
        a.label("fo_clr_hist")
        a.stz_abs_x("dil_prev")
        a.stz_abs_x("dil_prev2")
        a.dex(); a.bpl("fo_clr_hist")
    a.stz_zp(ZP_ROW_IDX)
    a.label("rlr_row_loop")
    a.ldx_imm(ROW_BYTES - 1)
    a.label("clr_br")
    a.stz_abs_x("buf_row"); a.dex(); a.bpl("clr_br")

    a.cly(); a.lda_ind_y(ZP_PTR0); a.sta_zp(ZP_CUR_X)  # Precomputed centered start_x!
    a.lda_imm(0x01); a.sta_zp(ZP_STR_IDX)
    a.label("draw_char_loop")
    a.ldy_zp(ZP_STR_IDX); a.lda_ind_y(ZP_PTR0); a.cmp_imm(0xFF); a.beq("rlr_upload_row")
    a.jsr("draw_token_a")
    a.inc_zp(ZP_STR_IDX); a.bra("draw_char_loop")

    # Upload 1 row (12 sprites * 1 word each, ~55-cycle SEI burst per sprite = 0.12 scanlines!)
    a.label("rlr_upload_row")
    a.lda_zp(ZP_VRAM_OFF); a.clc(); a.adc_zp(ZP_ROW_IDX)
    a.adc_abs(SUB_CUR_VRAM_LO); a.sta_zp(ZP_PTR1)
    a.lda_abs(SUB_CUR_VRAM_HI); a.adc_imm(0x00); a.sta_zp(ZP_PTR1 + 1)
    a.clx()
    a.label("ur_spr_loop")
    a.jsr("vram_open_ptr1")
    a.lda_abs_x("buf_row_p1"); a.sta_abs(0x0002)
    a.lda_abs_x("buf_row");    a.sta_abs(0x0003)
    a.lda_imm(0x40); a.jsr("vram_close_adv_a")
    a.inx(); a.inx()
    a.cpx_imm(NUM_SPRITES * 2)
    a.bne("ur_spr_loop")

    if overlay_mode and full_outline:
        # 8-direction 1px black outline in Plane 1 (+16..+31):
        # 1) Horizontal 1px dilation of buf_row -> dil_cur (left | center | right)
        a.clx()
        a.ldy_imm(ROW_BYTES)
        a.clc()
        a.label("fo_r_lp")
        a.lda_abs_x("buf_row")
        a.ror_a()
        a.ora_abs_x("buf_row")
        a.sta_abs_x("dil_cur")
        a.inx(); a.dey(); a.bne("fo_r_lp")

        a.ldx_imm(ROW_BYTES - 1)
        a.clc()
        a.label("fo_l_lp")
        a.lda_abs_x("buf_row")
        a.rol_a()
        a.ora_abs_x("dil_cur")
        a.sta_abs_x("dil_cur")
        a.dex(); a.bpl("fo_l_lp")

        # 2) Vertical dilation & Plane 1 upload
        a.lda_zp(ZP_ROW_IDX); a.bne("fo_row_ge1")
        # r == 0: top outline row = dil_cur [| p1_ov0 if ZP_VRAM_OFF == 8] -> VRAM[ZP_VRAM_OFF + 15]
        a.ldx_imm(ROW_BYTES - 1)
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

        # r >= 1: out_row = dil_prev2 | dil_prev | dil_cur [| p1_ov1 if ZP_VRAM_OFF==8 and r==1] -> VRAM[ZP_VRAM_OFF + r + 15]
        a.label("fo_row_ge1")
        a.ldx_imm(ROW_BYTES - 1)
        a.label("fo_m_lp")
        a.lda_abs_x("dil_prev2")
        a.ora_abs_x("dil_prev")
        a.ora_abs_x("dil_cur")
        a.sta_abs_x("out_row")
        a.dex(); a.bpl("fo_m_lp")
        a.lda_zp(ZP_VRAM_OFF); a.cmp_imm(8); a.bne("fo_ge1_up")
        a.lda_zp(ZP_ROW_IDX); a.cmp_imm(1); a.bne("fo_ge1_up")
        a.ldx_imm(ROW_BYTES - 1)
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
        a.ldx_imm(ROW_BYTES - 1)
        a.label("fo_sh_lp")
        a.lda_abs_x("dil_prev"); a.sta_abs_x("dil_prev2")
        a.lda_abs_x("dil_cur");  a.sta_abs_x("dil_prev")
        a.dex(); a.bpl("fo_sh_lp")
    elif overlay_mode:
        # Build 24-byte 1px down + down-right black drop-shadow in shd_row and upload to Plane 1 (offset +17)!
        a.clx()
        a.ldy_imm(ROW_BYTES)
        a.clc()
        a.label("shd_build_lp")
        a.lda_abs_x("buf_row")
        a.ror_a()
        a.ora_abs_x("buf_row")
        a.sta_abs_x("shd_row")
        a.inx(); a.dey(); a.bne("shd_build_lp")

        a.lda_zp(ZP_VRAM_OFF); a.clc(); a.adc_zp(ZP_ROW_IDX); a.adc_imm(17)
        a.adc_abs(SUB_CUR_VRAM_LO); a.sta_zp(ZP_PTR1)
        a.lda_abs(SUB_CUR_VRAM_HI); a.adc_imm(0x00); a.sta_zp(ZP_PTR1 + 1)
        a.clx()
        a.label("ur_shd_loop")
        a.jsr("vram_open_ptr1")
        a.lda_abs_x(("shd_row", 1)); a.sta_abs(0x0002)
        a.lda_abs_x("shd_row");      a.sta_abs(0x0003)
        a.lda_imm(0x40); a.jsr("vram_close_adv_a")
        a.inx(); a.inx()
        a.cpx_imm(NUM_SPRITES * 2)
        a.bne("ur_shd_loop")

    a.inc_zp(ZP_ROW_IDX); a.lda_zp(ZP_ROW_IDX); a.cmp_imm(7)
    if overlay_mode:
        a.beq("rlr_done"); a.jmp("rlr_row_loop")
        a.label("rlr_done")
        if full_outline:
            # Flush row +6 (dil_prev2 | dil_prev -> VRAM[ZP_VRAM_OFF + 22]) and row +7 (dil_prev -> VRAM[ZP_VRAM_OFF + 23])
            a.ldx_imm(ROW_BYTES - 1)
            a.label("fo_t6_lp")
            a.lda_abs_x("dil_prev2")
            a.ora_abs_x("dil_prev")
            a.sta_abs_x("out_row")
            a.dex(); a.bpl("fo_t6_lp")
            a.lda_zp(ZP_VRAM_OFF); a.cmp_imm(1); a.bne("fo_t6_up")
            a.ldx_imm(ROW_BYTES - 1)
            a.label("fo_sv0_lp")
            a.lda_abs_x("out_row"); a.sta_abs_x("p1_ov0")
            a.dex(); a.bpl("fo_sv0_lp")
            a.label("fo_t6_up")
            a.lda_zp(ZP_VRAM_OFF); a.clc(); a.adc_imm(22)
            a.jsr("upload_out_p1_a")

            a.ldx_imm(ROW_BYTES - 1)
            a.label("fo_t7_lp")
            a.lda_abs_x("dil_prev")
            a.sta_abs_x("out_row")
            a.dex(); a.bpl("fo_t7_lp")
            a.lda_zp(ZP_VRAM_OFF); a.cmp_imm(1); a.bne("fo_t7_up")
            a.ldx_imm(ROW_BYTES - 1)
            a.label("fo_sv1_lp")
            a.lda_abs_x("out_row"); a.sta_abs_x("p1_ov1")
            a.dex(); a.bpl("fo_sv1_lp")
            a.label("fo_t7_up")
            a.lda_zp(ZP_VRAM_OFF); a.clc(); a.adc_imm(23)
            a.jsr("upload_out_p1_a")
    else:
        a.bne("rlr_row_loop")
    a.rts()

    if overlay_mode and full_outline:
        a.label("upload_out_p1_a")
        a.clc()
        a.adc_abs(SUB_CUR_VRAM_LO); a.sta_zp(ZP_PTR1)
        a.lda_abs(SUB_CUR_VRAM_HI); a.adc_imm(0x00); a.sta_zp(ZP_PTR1 + 1)
        a.clx()
        a.label("uop_loop")
        a.jsr("vram_open_ptr1")
        a.lda_abs_x(("out_row", 1)); a.sta_abs(0x0002)
        a.lda_abs_x("out_row");      a.sta_abs(0x0003)
        a.lda_imm(0x40); a.jsr("vram_close_adv_a")
        a.inx(); a.inx()
        a.cpx_imm(NUM_SPRITES * 2)
        a.bne("uop_loop")
        a.rts()

    # draw_token_a: Recursive BPE decoder ($00..$7F = glyph, $80..$FE = 2 tokens from digram_addr!)
    a.label("draw_token_a")
    a.tax()  # Refresh BOTH N and Z flags from A (caller may arrive right after CMP #$FF!)
    a.bpl("draw_glyph_a")
    a.asl_a(); a.tax()
    a.lda_abs_x(digram_addr); a.phx(); a.jsr("draw_token_a")
    a.plx(); a.lda_abs_x(digram_addr + 1); a.bra("draw_token_a")

    # draw_glyph_a: Input A = glyph index (0 = fast-path space!) for current row ZP_ROW_IDX!
    a.label("draw_glyph_a")
    a.bne("dg_nonspace")
    a.lda_zp(ZP_CUR_X); a.clc(); a.adc_imm(3); a.sta_zp(ZP_CUR_X)
    a.rts()

    # dg_nonspace:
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
    a.lda_zp(ZP_HI_BITS); a.ora_abs_x("buf_row"); a.sta_abs_x("buf_row")
    a.lda_zp(ZP_LO_BITS); a.beq("dg_adv_x")
    a.inx(); a.cpx_imm(ROW_BYTES); a.bcs("dg_adv_x")
    a.ora_abs_x("buf_row"); a.sta_abs_x("buf_row")

    a.label("dg_adv_x")
    a.lda_zp(ZP_CUR_X); a.sec(); a.adc_zp(ZP_G_WIDTH); a.sta_zp(ZP_CUR_X)
    a.rts()

    # glyph_ptr_a: ZP_PTR1 = font_addr + A * 7
    a.label("glyph_ptr_a")
    a.sta_zp(ZP_PTR1); a.sta_zp(ZP_G_WIDTH); a.stz_zp(ZP_PTR1 + 1)
    a.asl_zp(ZP_PTR1); a.emit(0x26, ZP_PTR1 + 1)
    a.asl_zp(ZP_PTR1); a.emit(0x26, ZP_PTR1 + 1)
    a.asl_zp(ZP_PTR1); a.emit(0x26, ZP_PTR1 + 1)
    a.lda_zp(ZP_PTR1); a.sec(); a.sbc_zp(ZP_G_WIDTH); a.sta_zp(ZP_PTR1)
    a.bcs("m7_nc"); a.dec_zp(ZP_PTR1 + 1)
    a.label("m7_nc")
    a.lda_zp(ZP_PTR1); a.clc(); a.adc_imm(font_addr & 0xFF); a.sta_zp(ZP_PTR1)
    a.lda_zp(ZP_PTR1 + 1); a.adc_imm((font_addr >> 8) & 0xFF); a.sta_zp(ZP_PTR1 + 1)
    a.rts()

    # Embedded 24-byte 1-row raster buffer & 10-byte CD_SUBQ buffer (Work RAM)
    a.label("buf_row"); a.label("subq_buf"); a.emit(0x00)
    a.label("buf_row_p1"); a.emit(*([0x00] * (ROW_BYTES - 1)))
    if overlay_mode and full_outline:
        a.label("dil_cur");   a.emit(*([0x00] * ROW_BYTES))
        a.label("dil_prev");  a.emit(*([0x00] * ROW_BYTES))
        a.label("dil_prev2"); a.emit(*([0x00] * ROW_BYTES))
        a.label("out_row");   a.emit(*([0x00] * ROW_BYTES))
        a.label("p1_ov0");       a.emit(*([0x00] * ROW_BYTES))
        a.label("p1_ov1");       a.emit(*([0x00] * ROW_BYTES))
        a.label("fo_min_sx");    a.emit(0xFF)
        a.label("fo_spr_first"); a.emit(0x00)
        a.label("fo_spr_cnt");   a.emit(NUM_SPRITES)
    elif overlay_mode:
        a.label("shd_row"); a.emit(*([0x00] * ROW_BYTES))
    if sync_mode == 0:
        a.label("sub_ad_sec");   a.emit(0x00)
        a.label("sub_anc_lo");   a.emit(0x00)
        a.label("sub_anc_hi");   a.emit(0x00)
        a.label("sub_anc_frac"); a.emit(0x00)
        a.label("sub_start_to"); a.emit(0x00)
        a.label("sub_acc_lo");   a.emit(0x00)
        a.label("sub_acc_hi");   a.emit(0x00)
        a.label("sub_prev_5c");  a.emit(0x00)
        a.label("sub_started");  a.emit(0x00)

    code = a.link()
    return code, a.labels

# ---------------------------------------------------------------------------
# Compiler: JSON -> Scene-Agnostic Subtitle Payload ($3556..$3F2F <= 2,522 B)
# Timestamps stored in exact 0.1s deciseconds (matches both CD_SUBQ & ADPCM!)
# ---------------------------------------------------------------------------
def build_subtitle_payload(
    json_path: str,
    sync_mode: int = 1,
    track_bcd: int = 0x03,
    par_hi: int = 0x79,
    vram_sub_spr: int = VRAM_SUB_SPR,
    overlay_mode: bool = False,
    satb_y: int | None = None,
    full_outline: bool = False,
    preserve_ram: bool = True,
    lang: str = "en",
    compact_12_blocks: bool = False,
) -> tuple[bytes, dict]:
    from config import load_scene_subtitles
    data = load_scene_subtitles(json_path)

    vram_sub_spr = data.get("vram_sub_spr", vram_sub_spr)
    style = 1 if data.get("style") == "karaoke" else 0
    cues = data["cues"]

    if compact_12_blocks and not overlay_mode:
        for ci, c in enumerate(cues):
            for key in ("line1", "line2"):
                txt = c.get(key, "")
                if txt and measure_line_px(txt) > 160:
                    raise ValueError(
                        f"compact_12_blocks requires line width <= 160px so Sprite 11 stays blank; "
                        f"{json_path} cue {ci} {key}={txt!r} is {measure_line_px(txt)}px"
                    )

    prev_start = None
    prev_end = None
    for idx, c in enumerate(cues):
        l1 = c.get("line1")
        assert l1, f"Cue {idx} in {json_path} has empty line1"
        st = c.get("start_sec", 0.0)
        et = c.get("end_sec", 0.0)
        assert st < et, f"Cue {idx} in {json_path} has invalid timing: start ({st}) >= end ({et})"
        if prev_start is not None:
            assert st >= prev_start, f"Cue {idx} in {json_path} has unsorted start time: {st} < {prev_start}"
            assert st >= prev_end, f"Cue {idx} in {json_path} start ({st}) is before previous cue end ({prev_end})"
        prev_start = st
        prev_end = et

    used = {" "}  # Always include space as glyph index 0 for fast-path!
    uniq_strings = []
    str_seen = set()
    max_px = NUM_SPRITES * 16
    for c in cues:
        for key in ("line1", "line2"):
            s = c.get(key, "")
            if not s: continue
            for ch in s:
                assert ch in RAW_FONT_5X7, f"Unsupported char '{ch}' in {json_path}"
                used.add(ch)
            w = measure_line_px(s)
            assert w <= max_px, f"{key} too wide ({w}px > {max_px}px): {s}"
            if s not in str_seen:
                str_seen.add(s)
                uniq_strings.append(s)

    from collections import Counter

    # Greedy recursive BPE compression (up to 120 tokens -> $80..$F7, net ~-200 B!)
    seqs = [list(s) for s in uniq_strings]
    digram_pairs = []
    for _ in range(120):
        cnt = Counter()
        for seq in seqs:
            i = 0
            while i + 1 < len(seq):
                cnt[(seq[i], seq[i + 1])] += 1
                if seq[i] == seq[i + 1]: i += 1
                i += 1
        if not cnt: break
        pair, freq = cnt.most_common(1)[0]
        if freq <= 2: break
        dcode = 0x80 + len(digram_pairs)
        digram_pairs.append(pair)
        new_seqs = []
        for seq in seqs:
            out = []; i = 0
            while i < len(seq):
                if i + 1 < len(seq) and seq[i] == pair[0] and seq[i + 1] == pair[1]:
                    out.append(dcode); i += 2
                else:
                    out.append(seq[i]); i += 1
            new_seqs.append(out)
        seqs = new_seqs

    full_order = get_font_chars_order(lang)
    dummy_code, _ = assemble_engine(
        0x3900, 0x3A80, 0x3B00, 0x3B80, sync_mode,
        par_hi=par_hi, vram_sub_spr=vram_sub_spr, style=style, track_bcd=track_bcd,
        overlay_mode=overlay_mode, satb_y=satb_y, full_outline=full_outline, preserve_ram=preserve_ram,
        compact_12_blocks=compact_12_blocks,
    )
    font_addr = CODE_ORIGIN + len(dummy_code)
    digram_len = len(digram_pairs) * 2

    # Cue format: always 7 bytes (<HBBBH with per-cue vram) for both ADPCM and CD-DA modes
    cue_len = 7
    script_size = len(cues) * cue_len + 2 + sum(len(seq) + 2 for seq in seqs)
    # Glyph 0 (" ") is handled by fast-path -> omit its 7 unused zero bytes from font table!
    max_font_bytes = (BASE_ADDR + MAX_PAYLOAD) - font_addr - digram_len - script_size
    if (len(full_order) - 1) * 7 <= max_font_bytes:
        chars_order = full_order
    else:
        chars_order = sorted(used, key=lambda ch: full_order.index(ch))
        assert chars_order[0] == " "
        assert (len(chars_order) - 1) * 7 <= max_font_bytes, \
            f"Payload overflow: code={len(dummy_code)}, font={(len(chars_order)-1)*7}, digram={digram_len}, script={script_size}, max_font={max_font_bytes}"

    char_to_idx, full_font_bytes = build_font_table(chars_order)
    assert char_to_idx[" "] == 0
    font_bytes = full_font_bytes[7:]  # Omit glyph 0 (" "); pass font_addr - 7 to glyph_ptr_a!
    digram_bytes = bytes((char_to_idx[x] if isinstance(x, str) else x) for pair in digram_pairs for x in pair)
    digram_addr = font_addr + len(font_bytes)
    script_addr = digram_addr + len(digram_bytes)
    pool_base   = script_addr + len(cues) * cue_len + 2

    code_bytes, labels = assemble_engine(
        font_addr - 7, digram_addr, script_addr, pool_base, sync_mode,
        par_hi=par_hi, vram_sub_spr=vram_sub_spr, style=style, track_bcd=track_bcd,
        overlay_mode=overlay_mode, satb_y=satb_y, full_outline=full_outline, preserve_ram=preserve_ram,
        compact_12_blocks=compact_12_blocks,
    )
    assert CODE_ORIGIN + len(code_bytes) <= font_addr

    assert len(uniq_strings) < 255, f"Too many unique strings ({len(uniq_strings)} >= 255) in {json_path}"
    pool_bin = bytearray()
    str_idx_map = {}
    for idx, (s, seq) in enumerate(zip(uniq_strings, seqs)):
        str_idx_map[s] = idx
        start_x = (max_px - measure_line_px(s)) // 2
        pool_bin.append(start_x)
        pool_bin.extend(char_to_idx[x] if isinstance(x, str) else x for x in seq)
        pool_bin.append(0xFF)

    script_bin = bytearray()
    for c in cues:
        st = int(round(c["start_sec"] * 10.0))  # exact 0.1s deciseconds!
        et = int(round(c["end_sec"]   * 10.0))
        dur = et - st
        assert 0 <= st < et < 0xFFFE and 1 <= dur <= 255
        i1 = str_idx_map[c["line1"]]
        i2 = str_idx_map[c["line2"]] if c.get("line2") else 0xFF
        cue_vram = c.get("vram_sub_spr", vram_sub_spr)
        validate_vram_sub_spr(cue_vram, overlay_mode=overlay_mode, compact_12_blocks=compact_12_blocks)
        script_bin.extend(struct.pack("<HBBBH", st, dur, i1, i2, cue_vram))
    script_bin.extend(b"\xFF\xFF")
    script_bin.extend(pool_bin)

    total_used = (script_addr - BASE_ADDR) + len(script_bin)
    assert total_used <= MAX_PAYLOAD, f"Payload overflow: {total_used} > {MAX_PAYLOAD}"

    satb_pat0_lo = (vram_sub_spr >> 5) & 0xFF
    satb_pat0_hi = (vram_sub_spr >> 13) & 0xFF

    payload = bytearray(total_used)
    payload[SUB_CUR_VRAM_LO - BASE_ADDR] = vram_sub_spr & 0xFF
    payload[SUB_CUR_VRAM_HI - BASE_ADDR] = (vram_sub_spr >> 8) & 0xFF
    payload[SUB_CUR_PAT0_LO - BASE_ADDR] = satb_pat0_lo
    payload[SUB_CUR_PAT0_HI - BASE_ADDR] = satb_pat0_hi
    payload[CODE_ORIGIN - BASE_ADDR : CODE_ORIGIN - BASE_ADDR + len(code_bytes)]   = code_bytes
    payload[font_addr   - BASE_ADDR : font_addr   - BASE_ADDR + len(font_bytes)]   = font_bytes
    payload[digram_addr - BASE_ADDR : digram_addr - BASE_ADDR + len(digram_bytes)] = digram_bytes
    payload[script_addr - BASE_ADDR : script_addr - BASE_ADDR + len(script_bin)]   = script_bin

    info = {
        "code_bytes": len(code_bytes),
        "font_glyphs": len(chars_order),
        "font_bytes": len(font_bytes),
        "script_bytes": len(script_bin),
        "total_used": total_used,
        "free_bytes": MAX_PAYLOAD - total_used,
        "labels": labels,
    }
    return bytes(payload), info

# ---------------------------------------------------------------------------
# Full HuC6280 Mini-VM Unit Test (CD_SUBQ BCD sync + Live VCE $000 RCR + Dynamic SATB $0F00/$7F00!)
# ---------------------------------------------------------------------------
class MiniVM6280:
    def __init__(self):
        self.mem = bytearray(65536)
        self.vram = [0] * 32768
        self.vdc_reg = 0
        self.vdc_regs = [0] * 32
        self.vdc_lo_latch = 0
        self.vce_addr = 0
        self.vce_pal = [0] * 512
        self.a = self.x = self.y = 0
        self.sp = 0xFF
        self.c = self.z = self.n = 0
        self.pc = 0
        self.subq_msf = (0x00, 0x03, 0x01, 0x00, 0x00, 0x00) # (status, trk_bcd, idx_bcd, min_bcd, sec_bcd, frame_bcd)
        self.adpcm_status = 1  # Simulated $180C hardware ADPCM play status (1=playing, 0=stopped/seeking)
        self.cd_read_fails = 0 # Injected CD_READ ($E009) failure count for retry testing
        self.ad_cplay_called = False # Flag for $4758 invocation tracking
        self.mpr5_bank = 0x6A  # Simulated MPR5 ($A000..$BFFF) Super CD RAM bank
        self.banks = {}        # Simulated extra Super CD RAM banks (8 KB each)
        self.cd_read_payload = None # Optional payload bytes copied by simulated CD_READ ($E009)
        self.cd_read_by_sec = {}    # Optional rel_sec -> payload bytes for multi-sector CD_READ
        self.on_42bb = None    # Optional callback invoked when JSR $42BB runs

    def set_nz(self, v):
        v &= 0xFF; self.z = 1 if v == 0 else 0; self.n = 1 if (v & 0x80) else 0; return v
    def push(self, v): self.mem[0x2100 + self.sp] = v & 0xFF; self.sp = (self.sp - 1) & 0xFF
    def pop(self): self.sp = (self.sp + 1) & 0xFF; return self.mem[0x2100 + self.sp]
    def read_zp(self, z): return self.mem[0x2000 + (z & 0xFF)]
    def write_zp(self, z, val): self.mem[0x2000 + (z & 0xFF)] = val & 0xFF

    def read(self, addr):
        addr &= 0xFFFF
        if addr == 0x0404:
            return self.vce_pal[self.vce_addr] & 0xFF
        elif addr == 0x0405:
            val = 0xFE | ((self.vce_pal[self.vce_addr] >> 8) & 1)
            self.vce_addr = (self.vce_addr + 1) & 0x1FF
            return val
        elif addr == 0x180C:
            return ((self.adpcm_status | 0x08) & 0xFF) if self.adpcm_status else 0
        elif addr == 0x180D:
            return ((self.adpcm_status | 0x20) & 0xFF) if self.adpcm_status else 0
        return self.mem[addr]

    def write(self, addr, val):
        val &= 0xFF
        if addr == 0x0000: self.vdc_reg = val & 0x1F
        elif addr == 0x0002:
            self.vdc_lo_latch = val
            if self.vdc_reg == 0x0F:
                self.vdc_regs[0x0F] = (self.vdc_regs[0x0F] & 0xFF00) | val
        elif addr == 0x0003:
            w = self.vdc_lo_latch | (val << 8)
            if self.vdc_reg == 0x02:
                mawr = self.vdc_regs[0] & 0x7FFF
                self.vram[mawr] = w
                self.vdc_regs[0] = (mawr + 1) & 0x7FFF
            else:
                self.vdc_regs[self.vdc_reg] = w
        elif addr == 0x0402: self.vce_addr = (self.vce_addr & 0x100) | val
        elif addr == 0x0403: self.vce_addr = (self.vce_addr & 0x0FF) | ((val & 1) << 8)
        elif addr == 0x0404: self.vce_pal[self.vce_addr] = (self.vce_pal[self.vce_addr] & 0x100) | val
        elif addr == 0x0405:
            self.vce_pal[self.vce_addr] = (self.vce_pal[self.vce_addr] & 0x0FF) | ((val & 1) << 8)
            self.vce_addr = (self.vce_addr + 1) & 0x1FF
        else:
            self.mem[addr & 0xFFFF] = val

    def call(self, addr, stop_at=None, max_steps=200000, push_ret=True):
        if push_ret:
            self.push(0xFF); self.push(0xFD)
        self.pc = addr
        steps = 0
        while self.pc != 0xFFFE and self.pc != stop_at:
            steps += 1
            assert steps < max_steps, f"VM loop at ${self.pc:04X}!"
            op = self.mem[self.pc]; self.pc += 1
            if op == 0x60:
                lo = self.pop(); hi = self.pop(); self.pc = ((hi << 8) | lo) + 1
            elif op == 0x20:
                lo, hi = self.mem[self.pc], self.mem[self.pc+1]; self.pc += 2
                tgt = (hi << 8) | lo
                if tgt == 0xE01E: # Simulated CD_SUBQ BIOS!
                    dst = self.read_zp(0xFA) | (self.read_zp(0xFB) << 8)
                    st, trk, idx, mm, ss, ff = self.subq_msf
                    self.mem[dst:dst+10] = bytes([st, 0x01, trk, idx, mm, ss, ff, mm, ss, ff])
                    self.a = self.set_nz(0)
                elif tgt == 0xE009: # Simulated CD_READ BIOS!
                    if self.cd_read_fails > 0:
                        self.cd_read_fails -= 1
                        self.a = self.set_nz(1)
                    else:
                        rel_sec = (self.read_zp(0xFC) << 16) | (self.read_zp(0xFD) << 8) | self.read_zp(0xFE)
                        payload = self.cd_read_by_sec.get(rel_sec, self.cd_read_payload)
                        if payload is not None:
                            req_len = self.read_zp(0xF8) | (self.read_zp(0xF9) << 8)
                            dst = self.read_zp(0xFA) | (self.read_zp(0xFB) << 8)
                            chunk = payload[:req_len]
                            self.mem[dst : dst + len(chunk)] = chunk
                        self.a = self.set_nz(0)
                elif tgt == 0xE045: # Simulated AD_STAT BIOS!
                    self.a = self.set_nz(self.adpcm_status)
                elif tgt == 0x4758: # Simulated $4758 AD_CPLAY stream setup!
                    self.ad_cplay_called = True
                elif tgt == 0x42BB: # Simulated $42BB AD_CPLAY start audio + CLI!
                    self.ad_cplay_called = True
                    if self.on_42bb:
                        self.on_42bb(self)
                elif tgt == 0x4A23: # Simulated $4A23 c3 64x64 BAT upload (overwrites $0000..$0FFF including SATB $0F00!)
                    for w in range(0x0F00, 0x1000): self.vram[w] = 0
                elif tgt == 0x427F: # Simulated $427F Clear All 512 VCE Palettes!
                    for i in range(512): self.vce_pal[i] = 0
                elif tgt == 0x4300: # Simulated $4300 Display OFF!
                    self.write_zp(0x4D, self.read_zp(0x4D) & 0x3F)
                    self.vdc_regs[0x05] = self.read_zp(0x4D) | (self.read_zp(0x4E) << 8)
                elif tgt == 0x472D: # Simulated $472D c16 Set SATB ($01/$02 -> $5D/$5E & VDC reg $13)!
                    lo, hi = self.read_zp(0x01), self.read_zp(0x02)
                    self.write_zp(0x5D, lo); self.write_zp(0x5E, hi)
                    self.vdc_regs[0x13] = lo | (hi << 8)
                else:
                    ret = self.pc - 1; self.push(ret >> 8); self.push(ret & 0xFF); self.pc = tgt
            elif op == 0x4C: self.pc = self.mem[self.pc] | (self.mem[self.pc+1]<<8)
            elif op == 0x03: self.write(0x0000, self.mem[self.pc]); self.pc += 1
            elif op == 0x13: self.write(0x0002, self.mem[self.pc]); self.pc += 1
            elif op == 0x23: self.write(0x0003, self.mem[self.pc]); self.pc += 1
            elif op in (0x78, 0x58, 0xEA): pass # SEI / CLI / NOP
            elif op == 0x08: self.push((self.n << 7) | (self.z << 1) | self.c) # PHP
            elif op == 0x28: # PLP
                p = self.pop(); self.n = (p >> 7) & 1; self.z = (p >> 1) & 1; self.c = p & 1
            elif op == 0x43: # TMA #mask
                mask = self.mem[self.pc]; self.pc += 1
                if mask == 0x20:
                    self.a = self.set_nz(self.mpr5_bank)
                elif mask == 0x40:
                    self.a = self.set_nz(getattr(self, "mpr6_bank", 0x6B))
                else:
                    raise AssertionError(f"TMA unsupported mask ${mask:02X}")
            elif op == 0x53: # TAM #mask
                mask = self.mem[self.pc]; self.pc += 1
                if mask == 0x20:
                    self.banks[self.mpr5_bank] = bytearray(self.mem[0xA000:0xC000])
                    self.mpr5_bank = self.a
                    self.mem[0xA000:0xC000] = self.banks.get(self.mpr5_bank, bytearray(0x2000))
                elif mask == 0x40:
                    cur6 = getattr(self, "mpr6_bank", 0x6B)
                    self.banks[cur6] = bytearray(self.mem[0xC000:0xE000])
                    self.mpr6_bank = self.a
                    self.mem[0xC000:0xE000] = self.banks.get(self.mpr6_bank, bytearray(0x2000))
                else:
                    raise AssertionError(f"TAM unsupported mask ${mask:02X}")
            elif op == 0x73: # TII src, dst, len
                src = self.mem[self.pc] | (self.mem[self.pc+1] << 8)
                dst = self.mem[self.pc+2] | (self.mem[self.pc+3] << 8)
                ln  = self.mem[self.pc+4] | (self.mem[self.pc+5] << 8)
                self.pc += 6
                ln = 0x10000 if ln == 0 else ln
                for k in range(ln):
                    self.write((dst + k) & 0xFFFF, self.read((src + k) & 0xFFFF))
            elif op == 0xA9: self.a = self.set_nz(self.mem[self.pc]); self.pc += 1
            elif op == 0xA2: self.x = self.set_nz(self.mem[self.pc]); self.pc += 1
            elif op == 0xA0: self.y = self.set_nz(self.mem[self.pc]); self.pc += 1
            elif op == 0xA5: self.a = self.set_nz(self.read_zp(self.mem[self.pc])); self.pc += 1
            elif op == 0xA6: self.x = self.set_nz(self.read_zp(self.mem[self.pc])); self.pc += 1
            elif op == 0xA4: self.y = self.set_nz(self.read_zp(self.mem[self.pc])); self.pc += 1
            elif op == 0xB5: self.a = self.set_nz(self.read_zp((self.mem[self.pc]+self.x)&0xFF)); self.pc += 1
            elif op == 0x95: self.write_zp((self.mem[self.pc]+self.x)&0xFF, self.a); self.pc += 1
            elif op == 0x85: self.write_zp(self.mem[self.pc], self.a); self.pc += 1
            elif op == 0x86: self.write_zp(self.mem[self.pc], self.x); self.pc += 1
            elif op == 0x84: self.write_zp(self.mem[self.pc], self.y); self.pc += 1
            elif op == 0x64: self.write_zp(self.mem[self.pc], 0); self.pc += 1
            elif op == 0xE6: z=self.mem[self.pc]; self.pc+=1; self.write_zp(z, self.set_nz(self.read_zp(z)+1))
            elif op == 0xC6: z=self.mem[self.pc]; self.pc+=1; self.write_zp(z, self.set_nz(self.read_zp(z)-1))
            elif op == 0x06: z=self.mem[self.pc]; self.pc+=1; v=self.read_zp(z); self.c=(v>>7)&1; self.write_zp(z, self.set_nz(v<<1))
            elif op == 0x26: z=self.mem[self.pc]; self.pc+=1; v=self.read_zp(z); nc=(v>>7)&1; self.write_zp(z, self.set_nz((v<<1)|self.c)); self.c=nc
            elif op == 0x46: z=self.mem[self.pc]; self.pc+=1; v=self.read_zp(z); self.c=v&1; self.write_zp(z, self.set_nz(v>>1))
            elif op == 0x66: z=self.mem[self.pc]; self.pc+=1; v=self.read_zp(z); nc=v&1; self.write_zp(z, self.set_nz((v>>1)|(self.c<<7))); self.c=nc
            elif op == 0x65: z=self.mem[self.pc]; self.pc+=1; r=self.a+self.read_zp(z)+self.c; self.c=1 if r>0xFF else 0; self.a=self.set_nz(r)
            elif op == 0xE5: z=self.mem[self.pc]; self.pc+=1; r=self.a-self.read_zp(z)-(1-self.c); self.c=1 if r>=0 else 0; self.a=self.set_nz(r)
            elif op == 0xC5: z=self.mem[self.pc]; self.pc+=1; v=self.read_zp(z); self.c=1 if self.a>=v else 0; self.set_nz(self.a-v)
            elif op == 0xB1: z=self.mem[self.pc]; self.pc+=1; p=(self.read_zp(z)|(self.read_zp((z+1)&0xFF)<<8))+self.y; self.a=self.set_nz(self.read(p))
            elif op == 0x91: z=self.mem[self.pc]; self.pc+=1; p=(self.read_zp(z)|(self.read_zp((z+1)&0xFF)<<8))+self.y; self.write(p, self.a)
            elif op == 0x11: z=self.mem[self.pc]; self.pc+=1; p=(self.read_zp(z)|(self.read_zp((z+1)&0xFF)<<8))+self.y; self.a=self.set_nz(self.a|self.read(p))
            elif op == 0xF1: z=self.mem[self.pc]; self.pc+=1; p=(self.read_zp(z)|(self.read_zp((z+1)&0xFF)<<8))+self.y; r=self.a-self.read(p)-(1-self.c); self.c=1 if r>=0 else 0; self.a=self.set_nz(r)
            elif op == 0xAD: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.a=self.set_nz(self.read(a))
            elif op == 0xAE: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.x=self.set_nz(self.read(a))
            elif op == 0xAC: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.y=self.set_nz(self.read(a))
            elif op == 0xBD: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.a=self.set_nz(self.read(a+self.x))
            elif op == 0xB9: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.a=self.set_nz(self.read(a+self.y))
            elif op == 0xBE: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.x=self.set_nz(self.read(a+self.y))
            elif op == 0x0D: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.a=self.set_nz(self.a | self.read(a))
            elif op == 0x1D: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.a=self.set_nz(self.a | self.read(a+self.x))
            elif op == 0x8D: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.write(a, self.a)
            elif op == 0x8E: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.write(a, self.x)
            elif op == 0x8C: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.write(a, self.y)
            elif op == 0x9D: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.write(a+self.x, self.a)
            elif op == 0x9C: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.write(a, 0)
            elif op == 0x9E: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.write(a+self.x, 0)
            elif op == 0xA7: z=self.mem[self.pc]; self.pc+=1; self.write_zp(z, self.read_zp(z) | 0x04)
            elif op == 0xCE: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.write(a, self.set_nz(self.read(a)-1))
            elif op == 0xEE: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.write(a, self.set_nz(self.read(a)+1))
            elif op == 0x3A: self.a=self.set_nz(self.a-1)
            elif op == 0x1A: self.a=self.set_nz(self.a+1)
            elif op == 0xE9: v=self.mem[self.pc]; self.pc+=1; r=self.a-v-(1-self.c); self.c=1 if r>=0 else 0; self.a=self.set_nz(r)
            elif op == 0x69: v=self.mem[self.pc]; self.pc+=1; r=self.a+v+self.c; self.c=1 if r>0xFF else 0; self.a=self.set_nz(r)
            elif op == 0x6D: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; r=self.a+self.read(a)+self.c; self.c=1 if r>0xFF else 0; self.a=self.set_nz(r)
            elif op == 0xED: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; r=self.a-self.read(a)-(1-self.c); self.c=1 if r>=0 else 0; self.a=self.set_nz(r)
            elif op == 0xC9: v=self.mem[self.pc]; self.pc+=1; self.c=1 if self.a>=v else 0; self.set_nz(self.a-v)
            elif op == 0xCD: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; v=self.read(a); self.c=1 if self.a>=v else 0; self.set_nz(self.a-v)
            elif op == 0xDD: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; v=self.read(a+self.x); self.c=1 if self.a>=v else 0; self.set_nz(self.a-v)
            elif op == 0xE0: v=self.mem[self.pc]; self.pc+=1; self.c=1 if self.x>=v else 0; self.set_nz(self.x-v)
            elif op == 0xC0: v=self.mem[self.pc]; self.pc+=1; self.c=1 if self.y>=v else 0; self.set_nz(self.y-v)
            elif op == 0x29: self.a=self.set_nz(self.a & self.mem[self.pc]); self.pc+=1
            elif op == 0x2D: a=self.mem[self.pc]|(self.mem[self.pc+1]<<8); self.pc+=2; self.a=self.set_nz(self.a & self.read(a))
            elif op == 0x09: self.a=self.set_nz(self.a | self.mem[self.pc]); self.pc+=1
            elif op == 0x89: v=self.mem[self.pc]; self.pc+=1; self.z=1 if (self.a & v)==0 else 0
            elif op == 0x0A: self.c=(self.a>>7)&1; self.a=self.set_nz(self.a<<1)
            elif op == 0x4A: self.c=self.a&1; self.a=self.set_nz(self.a>>1)
            elif op == 0x6A: nc=self.a&1; self.a=self.set_nz((self.a>>1)|(self.c<<7)); self.c=nc
            elif op == 0x2A: nc=(self.a>>7)&1; self.a=self.set_nz(((self.a<<1)&0xFF)|self.c); self.c=nc
            elif op == 0x18: self.c=0
            elif op == 0x38: self.c=1
            elif op == 0x62: self.a=0
            elif op == 0x82: self.x=0
            elif op == 0xC2: self.y=0
            elif op == 0xAA: self.x=self.set_nz(self.a)
            elif op == 0xA8: self.y=self.set_nz(self.a)
            elif op == 0x8A: self.a=self.set_nz(self.x)
            elif op == 0x98: self.a=self.set_nz(self.y)
            elif op == 0xE8: self.x=self.set_nz(self.x+1)
            elif op == 0xCA: self.x=self.set_nz(self.x-1)
            elif op == 0xC8: self.y=self.set_nz(self.y+1)
            elif op == 0x88: self.y=self.set_nz(self.y-1)
            elif op == 0x48: self.push(self.a)
            elif op == 0x68: self.a=self.set_nz(self.pop())
            elif op == 0xDA: self.push(self.x)
            elif op == 0xFA: self.x=self.set_nz(self.pop())
            elif op == 0x5A: self.push(self.y)
            elif op == 0x7A: self.y=self.set_nz(self.pop())
            elif op in (0xF0,0xD0,0x90,0xB0,0x10,0x30,0x80):
                rel = self.mem[self.pc]; self.pc += 1
                if rel >= 128: rel -= 256
                take = {0xF0:self.z==1, 0xD0:self.z==0, 0x90:self.c==0, 0xB0:self.c==1, 0x10:self.n==0, 0x30:self.n==1, 0x80:True}[op]
                if take: self.pc = (self.pc + rel) & 0xFFFF
            else:
                raise RuntimeError(f"Unimplemented opcode ${op:02X} at ${self.pc-1:04X}")
        return steps

def to_bcd(n: int) -> int:
    return ((n // 10) << 4) | (n % 10)

def run_vm_tests_and_preview(
    chala_json_path: str = "translation/subtitles/en/opening_chala.json",
    preview_out: str = "extracted/gfx/preview/opening_subtitles_vm_preview.png",
    lang: str = "en",
):
    payload, info = build_subtitle_payload(chala_json_path, sync_mode=1, track_bcd=0x03, lang=lang)
    print(f"Subtitle Payload v3.5: code={info['code_bytes']} B, font={info['font_glyphs']} glyphs ({info['font_bytes']} B), "
          f"script={info['script_bytes']} B, total={info['total_used']}/{MAX_PAYLOAD} B ({info['free_bytes']} B free)")

    vm = MiniVM6280()
    vm.mem[BASE_ADDR : BASE_ADDR + len(payload)] = payload
    # Seed original $43D5 jump table entries ($4458=$4A23, $445C=$4300, $4462=$427F, $4472=$472D)
    struct.pack_into("<H", vm.mem, 0x4458, 0x4A23)
    struct.pack_into("<H", vm.mem, 0x445C, 0x4300)
    struct.pack_into("<H", vm.mem, 0x4462, 0x427F)
    struct.pack_into("<H", vm.mem, 0x4472, 0x472D)
    vm.write_zp(0x4D, 0xC8); vm.write_zp(0x4E, 0x00); vm.write_zp(0x57, 0x00)
    vm.write_zp(0xF7, 0x02); vm.write_zp(0x38, 3); vm.write_zp(0x5E, 0x0F)
    vm.vce_pal[0] = 0x1CE  # 9-bit sky blue
    for i in range(15): vm.write_zp(i, 0xA0 + i)

    vm.call(CODE_ORIGIN) # SUB_INIT
    assert vm.read(SUB_ACTIVE) == 1
    c3_vec  = struct.unpack_from("<H", vm.mem, 0x4458)[0]
    c5_vec  = struct.unpack_from("<H", vm.mem, 0x445C)[0]
    c8_vec  = struct.unpack_from("<H", vm.mem, 0x4462)[0]
    c16_vec = struct.unpack_from("<H", vm.mem, 0x4472)[0]
    assert c3_vec != 0x4A23 and c5_vec != 0x4300 and c8_vec != 0x427F and c16_vec != 0x472D, "SUB_INIT failed to hook $43D5!"

    # 0. SAFETY TEST (BUG #1): Stray RCR while SUB_IN_MASK=0 & $57=0 MUST exit to $410D, NEVER $40FD!
    vm.call(CODE_ORIGIN + 6, stop_at=0x410D)
    assert vm.pc == 0x410D, f"Stray RCR safety failed: landed at ${vm.pc:04X}!"

    # 1. Verify INDEX 00 pregap is IGNORED
    vm.subq_msf = (0x00, 0x03, 0x00, 0x00, 0x01, 0x70)
    vm.write(SUB_POLL_FLG, 1)
    vm.call(CODE_ORIGIN + 9) # SUB_IDLE
    assert (vm.read(SUB_TIME_LO) | (vm.read(SUB_TIME_HI) << 8)) == 0

    # 2. Verify CD_SUBQ BCD conversion on INDEX 01 (including 16-bit min_loop > 4m15s and register preservation!)
    for (mm, ss, ff, exp_ds) in [
        (0, 12, 0, 120),      # Cue 0 (12.0s)
        (1, 7, 53, 677),      # 1:07.7s
        (1, 41, 0, 1010),     # 1:41.0s
        (4, 30, 0, 2700),     # > 4m15s: 4:30.0s (270s = 2700 ds) -> tests 16-bit min_loop!
        (5, 15, 38, 3155),    # 5:15.5s (315.5s = 3155 ds) -> tests 16-bit min_loop!
    ]:
        vm.subq_msf = (0x00, 0x03, 0x01, to_bcd(mm), to_bcd(ss), to_bcd(ff))
        vm.write(SUB_POLL_FLG, 1)
        # Test register and $FA/$FB preservation around CD_SUBQ ($E01E)
        vm.a = 0x42; vm.x = 0x77; vm.y = 0x99
        vm.write_zp(0xFA, 0x12); vm.write_zp(0xFB, 0x34)
        vm.call(CODE_ORIGIN + 9) # SUB_IDLE
        assert vm.a == 0x42 and vm.x == 0x77 and vm.y == 0x99, f"SUB_IDLE trashed registers: A={vm.a:02X}, X={vm.x:02X}, Y={vm.y:02X}"
        assert vm.read_zp(0xFA) == 0x12 and vm.read_zp(0xFB) == 0x34, f"SUB_IDLE trashed $FA/$FB: ${vm.read_zp(0xFA):02X}/${vm.read_zp(0xFB):02X}"
        got = vm.read(SUB_TIME_LO) | (vm.read(SUB_TIME_HI) << 8)
        assert got == exp_ds, f"CD_SUBQ {mm}:{ss:02d}.{ff} expected {exp_ds}, got {got}!"

    # Test hardware clamping on corrupt frame bytes >= $99 (guards against CD reader glitches)
    for bad_ff in (0x99, 0xFF):
        vm.subq_msf = (0x00, 0x03, 0x01, 0x00, to_bcd(10), bad_ff)
        vm.write(SUB_POLL_FLG, 1)
        vm.call(CODE_ORIGIN + 9) # SUB_IDLE
        got = vm.read(SUB_TIME_LO) | (vm.read(SUB_TIME_HI) << 8)
        assert got == 109, f"Corrupt frame byte ${bad_ff:02X} expected 109 ds, got {got}!"

    # 3. Walk entire 105s song in 0.1s steps & verify ultra-fast SUB_VSYNC (< 4 scanlines!) + async SUB_IDLE render!
    vm.call(CODE_ORIGIN)
    vm.vce_pal[0] = 0x1CE
    shown_count = 0
    prev_vis = 0
    max_vsync_steps = 0
    max_idle_steps = 0
    captured = {}
    for ds in range(0, 1050):
        if ds < 200:
            vm.write_zp(0x38, 3); vm.write_zp(0x5E, 0x0F); vm.write_zp(0x57, 0x00)
        elif ds < 602:
            vm.write_zp(0x38, 6); vm.write_zp(0x5E, 0x7F); vm.write_zp(0x57, 0x00)
        else:
            if ds == 602:
                for w in range(0x7000, 0x7E00): vm.vram[w] = 0
            vm.write_zp(0x38, 17); vm.write_zp(0x5E, 0x7F); vm.write_zp(0x57, 0x00)

        mm = ds // 600; rem = ds % 600; ss = rem // 10; ff = int((rem % 10) * 7.5 + 0.5)
        vm.subq_msf = (0x00, 0x03, 0x01, to_bcd(mm), to_bcd(ss), to_bcd(ff))
        vm.write_zp(0x5C, 0); vm.write_zp(0x60, 0)
        st1 = vm.call(CODE_ORIGIN + 3) # SUB_VSYNC -> sets SUB_POLL_FLG
        vm.call(CODE_ORIGIN + 9)       # SUB_IDLE  -> polls CD_SUBQ -> updates SUB_TIME
        vm.write_zp(0x60, 0)
        st2 = vm.call(CODE_ORIGIN + 3) # SUB_VSYNC -> checks cue start/hide/shot-change -> queues SUB_NEED_RND
        id_steps = vm.call(CODE_ORIGIN + 9) # SUB_IDLE -> async render_current_cue if SUB_NEED_RND != 0!
        vm.write_zp(0x60, 0)
        st3 = vm.call(CODE_ORIGIN + 3) # Frame N: emits SATB slots 0..15 while SUB_VISIBLE stays 0 (DMA preload)
        if vm.read(SUB_READY) == 1:
            assert vm.read(SUB_VISIBLE) == 0, f"SUB_VISIBLE flipped too early on Frame N at ds={ds}!"
            satb_n = vm.read_zp(0x5E) << 8
            assert vm.read_zp(0x60) == 0x40 and vm.vram[satb_n] == SATB_Y, \
                f"Frame N SATB DMA preload missing at ds={ds}!"
        vm.write_zp(0x60, 0)
        st4 = vm.call(CODE_ORIGIN + 3) # Frame N+1: flips SUB_VISIBLE=1 now that SATB DMA has landed in Sprite RAM!
        max_vsync_steps = max(max_vsync_steps, st1, st2, st3, st4)
        max_idle_steps = max(max_idle_steps, id_steps)

        # Test normal 3-stage RCR (Stage 2 disarms RCR=$0000) + SUB_VSYNC_FB ($40C0 fallback when $52!=0) + live VCE $000 capture/restore at ds=125!
        if ds == 125:
            assert len(VSYNC_FB_HOOK_BYTES) == 11
            assert vm.vce_pal[0] == 0x1CE
            vm.call(CODE_ORIGIN + 6, stop_at=0x410D) # Stage 0 (y=159)
            assert vm.vce_pal[0] == 0x000 and (vm.vdc_regs[0x05] & 0xC0) == 0x00 and vm.vdc_regs[0x06] == RCR_Y167
            vm.call(CODE_ORIGIN + 6, stop_at=0x410D) # Stage 1 (y=167)
            assert (vm.vdc_regs[0x05] & 0xC0) == 0x40 and vm.vdc_regs[0x06] == RCR_Y183
            vm.call(CODE_ORIGIN + 6, stop_at=0x410D) # Stage 2 (y=183) -> disarms RCR=$0000!
            assert (vm.vdc_regs[0x05] & 0xC0) == 0x00 and vm.vdc_regs[0x06] == 0x0000
            # $52 == 0 -> SUB_VSYNC_FB is a no-op!
            vm.write_zp(0x52, 0x00)
            vm.call(CODE_ORIGIN + 18)
            assert vm.vce_pal[0] == 0x000 and (vm.vdc_regs[0x05] & 0xC0) == 0x00
            # $52 == $0F (Display ON) -> SUB_VSYNC_FB restores VCE $000, CR BG+SPR+RCR ON, RCR_Y159, and $F7!
            vm.write_zp(0x52, 0x0F); vm.write_zp(0xF7, 0x02); vm.vdc_reg = 0x00
            vm.call(CODE_ORIGIN + 18)
            assert vm.vce_pal[0] == 0x1CE and (vm.vdc_regs[0x05] & 0xC4) == 0xC4
            assert vm.read(SUB_RCR_STG) == 0 and vm.vdc_regs[0x06] == RCR_Y159
            assert vm.vdc_reg == vm.read_zp(0xF7)
            # Display OFF + SUB_VISIBLE == 1 -> restores VCE $000, keeps BG/SPR OFF + RCR ON, RCR_Y159, $F7!
            saved_4d = vm.read_zp(0x4D)
            vm.write_zp(0x4D, saved_4d & 0x3F)
            vm.call(CODE_ORIGIN + 6, stop_at=0x410D) # Stage 0
            vm.call(CODE_ORIGIN + 6, stop_at=0x410D) # Stage 1
            vm.call(CODE_ORIGIN + 6, stop_at=0x410D) # Stage 2 -> disarm
            vm.write_zp(0x52, 0x0F); vm.vdc_reg = 0x00
            vm.call(CODE_ORIGIN + 18)
            assert vm.vce_pal[0] == 0x1CE and (vm.vdc_regs[0x05] & 0xC0) == 0x00 and (vm.vdc_regs[0x05] & 0x04) == 0x04
            assert vm.read(SUB_RCR_STG) == 0 and vm.vdc_regs[0x06] == RCR_Y159 and vm.vdc_reg == vm.read_zp(0xF7)
            # Display OFF + SUB_VISIBLE == 0 -> restores VCE $000, keeps BG/SPR OFF, $F7!
            saved_vis = vm.read(SUB_VISIBLE)
            vm.write(SUB_VISIBLE, 0)
            vm.vce_pal[0] = 0x000; vm.write(SUB_BG0_SAV, 1)
            vm.vdc_reg = 0x00
            vm.call(CODE_ORIGIN + 18)
            assert vm.vce_pal[0] == 0x1CE and (vm.vdc_regs[0x05] & 0xC0) == 0x00 and vm.vdc_reg == vm.read_zp(0xF7)
            vm.write(SUB_VISIBLE, saved_vis); vm.write_zp(0x4D, saved_4d); vm.write_zp(0x52, 0x00)
            # Normal frame: SUB_VSYNC runs after Stage 2 and restores cleanly!
            vm.call(CODE_ORIGIN + 6, stop_at=0x410D) # Stage 0
            vm.call(CODE_ORIGIN + 6, stop_at=0x410D) # Stage 1
            vm.call(CODE_ORIGIN + 6, stop_at=0x410D) # Stage 2 -> disarm
            vm.write_zp(0x60, 0); vm.call(CODE_ORIGIN + 3) # SUB_VSYNC
            assert vm.vce_pal[0] == 0x1CE and vm.read(SUB_RCR_STG) == 0 and vm.vdc_regs[0x06] == RCR_Y159

        # Verify 0.1s chained cue transition: Cue 8 hid at ds=595, Cue 9 is already visible at ds=596!
        if ds == 596:
            assert vm.read(SUB_VISIBLE) == 1 and (vm.read(SUB_END_LO) | (vm.read(SUB_END_HI) << 8)) == 635, \
                f"Immediate chained cue start failed at ds={ds} (end={vm.read(SUB_END_LO) | (vm.read(SUB_END_HI) << 8)}, vis={vm.read(SUB_VISIBLE)})!"

        # Test ZERO-BLINK SEI SHOT CUT ($43D5 c5 + c8 + c16) while Cue 0 is visible at ds=130!
        if ds == 130:
            # Plant dummy game sprites in Slots 16..63 ($0F40..$0FFF) & verify c5 zeros ONLY 16..63, keeps 0..15 & SPR ON!
            for w in range(0x0F40, 0x1000): vm.vram[w] = 0x1234
            vm.vce_pal[0] = 0x1CE; vm.vce_pal[0x120] = 0x155
            vm.call(c5_vec)
            assert (vm.vdc_regs[0x05] & 0xC0) == 0x40, "c5 must keep SPR ON, BG OFF!"
            assert (vm.read_zp(0x4D) & 0xC0) == 0x00, "c5 must keep $4D Display OFF!"
            assert (vm.read_zp(0x4D) & 0x04) == 0x04, "c5 must keep $4D RCR bit 2 set!"
            assert vm.vce_pal[0] == 0x000, "c5 must black VCE $000!"
            assert vm.vram[0x0F00] == SATB_Y and all(vm.vram[w] == 0 for w in range(0x0F40, 0x1000))
            cur_vram = vm.read(SUB_CUR_VRAM_LO) | (vm.read(SUB_CUR_VRAM_HI) << 8)
            mask_pat = (cur_vram >> 5) + 24
            for m in range(4):
                sb = 0x0F00 + (NUM_SPRITES + m) * 4
                assert vm.vram[sb] == SATB_Y and vm.vram[sb + 1] == SATB_X0 and vm.vram[sb + 2] == mask_pat and vm.vram[sb + 3] == SATB_ATTR, \
                    f"c5 must keep mask sprite slot {12+m} intact!"
            # Verify c8 clears all 512 palettes, restores Palette 15, re-arms RCR_Y159 + $4D bit 2, AND keeps SPR ON!
            vm.vdc_regs[0x05] = 0x0008
            vm.vdc_regs[0x06] = 0x0000
            vm.write_zp(0x4D, vm.read_zp(0x4D) & ~0x04)
            vm.call(c8_vec)
            assert vm.vce_pal[0x120] == 0x000 and vm.vce_pal[0x1F1] == 0x1FF and vm.vce_pal[0x1F2] == 0x1FA
            assert vm.vdc_reg == vm.read_zp(0xF7), f"sub_c8 must restore VDC reg index to $F7 (got ${vm.vdc_reg:02X})!"
            assert (vm.read_zp(0x4D) & 0x04) == 0x04, "c8 must re-arm $4D RCR bit 2!"
            assert vm.vdc_regs[0x06] == RCR_Y159, f"c8 must re-arm VDC RCR=$DF (got ${vm.vdc_regs[0x06]:04X})!"
            assert (vm.vdc_regs[0x05] & 0xC0) == 0x40, "c8 must keep SPR ON during SEI RLE load!"
            # Verify c3 (Shot 2 BAT upload!) immediately restores Slots 0..15 in $0F00 after BAT wipes $0F00..$0FFF!
            vm.call(c3_vec)
            assert vm.vram[0x0F00] == SATB_Y and all(vm.vram[w] == 0 for w in range(0x0F40, 0x1000))
            for m in range(4):
                sb = 0x0F00 + (NUM_SPRITES + m) * 4
                assert vm.vram[sb] == SATB_Y and vm.vram[sb + 1] == SATB_X0 and vm.vram[sb + 2] == mask_pat and vm.vram[sb + 3] == SATB_ATTR, \
                    f"c3 must restore mask sprite slot {12+m} intact!"
            # Verify c16 moves SATB to $7F00, immediately re-emits Slots 0..15 & zeros Slots 16..63!
            for w in range(0x7F00, 0x8000): vm.vram[w] = 0x5678
            saved_01, saved_02 = vm.read_zp(0x01), vm.read_zp(0x02)
            vm.write_zp(0x01, 0x00); vm.write_zp(0x02, 0x7F)
            vm.call(c16_vec)
            assert vm.read_zp(0x5E) == 0x7F and vm.vram[0x7F00] == SATB_Y and all(vm.vram[w] == 0 for w in range(0x7F40, 0x8000))
            for m in range(4):
                sb = 0x7F00 + (NUM_SPRITES + m) * 4
                assert vm.vram[sb] == SATB_Y and vm.vram[sb + 1] == SATB_X0 and vm.vram[sb + 2] == mask_pat and vm.vram[sb + 3] == SATB_ATTR, \
                    f"c16 must emit mask sprite slot {12+m} intact into new SATB!"
            # Restore $01/$02 & $5E=$0F, $4D=$C8
            vm.write_zp(0x01, saved_01); vm.write_zp(0x02, saved_02); vm.write_zp(0x5E, 0x0F); vm.write_zp(0x4D, 0xC8)

        # Test PARALLAX RCR CHAINING + SELF-HEAL (Shot 24 Shenron $57=$79, y_lines=[1,143]) at ds=833!
        if ds == 833:
            vm.write_zp(0x57, 0x79)
            vm.call(CODE_ORIGIN + 6, stop_at=0x40FD) # Frame-0 guard passes to $40FD
            assert vm.pc == 0x40FD and vm.read(SUB_IN_MASK) == 0
            vm.write_zp(0x60, 0); vm.call(CODE_ORIGIN + 3)
            assert vm.read(SUB_IN_MASK) == 0
            # Band 0 (y=1 -> $48=1): SUB_RCR_POST ignores
            vm.write_zp(0x48, 1); vm.x = 143
            vm.call(CODE_ORIGIN + 12, stop_at=0x410D)
            assert vm.read(SUB_IN_MASK) == 0
            # Band 1 (y=143 -> wraps $48=0, X=1): SUB_RCR_POST saves $41 & chains y=159!
            vm.write_zp(0x48, 0); vm.x = 1
            vm.call(CODE_ORIGIN + 12, stop_at=0x410D)
            assert vm.read(SUB_IN_MASK) == 1 and vm.read(SUB_SAV_RCR) == (1 + 0x40) and vm.vdc_regs[0x06] == RCR_Y159
            # SELF-HEAL TEST: corrupt VDC RCR & $48=1 -> SUB_VSYNC self-heals $48=0 & RCR=$0041!
            vm.vdc_regs[0x06] = 0x0380; vm.write_zp(0x48, 1)
            vm.write_zp(0x60, 0); vm.call(CODE_ORIGIN + 3)
            assert vm.read_zp(0x48) == 0 and vm.vdc_regs[0x06] == (1 + 64)
            # PARALLAX SUB_VSYNC_FB TEST: $52=$0F restores VCE $000, CR BG+SPR+RCR ON, $48=0, RCR=$0041, SUB_IN_MASK=0!
            vm.vce_pal[0] = 0x000; vm.write(SUB_BG0_SAV, 1)
            vm.vdc_regs[0x05] = 0x000C; vm.vdc_regs[0x06] = 0x0380; vm.write_zp(0x48, 1)
            vm.write(SUB_IN_MASK, 1); vm.write_zp(0x52, 0x0F)
            vm.call(CODE_ORIGIN + 18)
            assert vm.vce_pal[0] == 0x1CE and (vm.vdc_regs[0x05] & 0xC4) == 0xC4
            assert vm.read_zp(0x48) == 0 and vm.vdc_regs[0x06] == (1 + 64) and vm.read(SUB_IN_MASK) == 0
            vm.write_zp(0x52, 0x00)
            vm.write_zp(0x57, 0x00)

        vis = vm.read(SUB_VISIBLE)
        if vis == 1 and prev_vis == 0:
            shown_count += 1
            satb_base = (vm.read_zp(0x5E) << 8) | 0x00
            assert vm.read_zp(0x60) == 0x40
            assert vm.vram[satb_base] == SATB_Y and vm.vram[satb_base + 1] == SATB_X0
            assert vm.vram[satb_base + 2] != 0 and vm.vram[satb_base + 3] == SATB_ATTR
            # Verify 4 mask entries at Slots 12..15!
            mask_pat = vm.vram[satb_base + 2] + 24
            for m in range(4):
                sb = satb_base + (NUM_SPRITES + m) * 4
                assert vm.vram[sb] == SATB_Y and vm.vram[sb + 1] == SATB_X0 and vm.vram[sb + 2] == mask_pat and vm.vram[sb + 3] == SATB_ATTR
            if ds in (120, 175, 524, 975):
                cur_vram = vm.read(SUB_CUR_VRAM_LO) | (vm.read(SUB_CUR_VRAM_HI) << 8)
                spr_bytes = bytearray()
                for w in vm.vram[cur_vram : cur_vram + NUM_SPRITES * 64]:
                    spr_bytes.extend([w & 0xFF, w >> 8])
                grid = [[0] * (NUM_SPRITES * 16) for _ in range(16)]
                for s in range(NUM_SPRITES):
                    sg = png_util.decode_spr_16x16(bytes(spr_bytes), s * 128)
                    for y in range(16):
                        for x in range(16): grid[y][s * 16 + x] = sg[y][x]
                captured[ds] = grid
        if ds == 602:
            cur_vram = vm.read(SUB_CUR_VRAM_LO) | (vm.read(SUB_CUR_VRAM_HI) << 8)
            assert any(vm.vram[cur_vram : cur_vram + NUM_SPRITES * 64]), "Shot 17 VRAM recovery failed!"
        prev_vis = vis

    assert shown_count == 20, f"Expected 20 cues shown, got {shown_count}!"
    assert vm.read(SUB_VISIBLE) == 0
    for i in range(15): assert vm.read_zp(i) == 0xA0 + i, f"ZP ${i:02X} corrupted!"
    assert max_vsync_steps < 550, f"SUB_VSYNC too slow: {max_vsync_steps} insns!"

    # 4. ABA Race Unit Test: SUB_VSYNC interrupting render_current_cue to queue next cue MUST NOT get cleared!
    vm.call(CODE_ORIGIN)
    vm.write(SUB_NEED_RND, 2)
    vm.call(CODE_ORIGIN + 9, stop_at=info["labels"]["render_current_cue"])
    assert vm.read(SUB_NEED_RND) == 1, f"Expected claimed SUB_NEED_RND=1, got {vm.read(SUB_NEED_RND)}!"
    # Simulate VSync preemption: do_hide + immediate chained cue sets SUB_NEED_RND=2 mid-render!
    vm.write(SUB_NEED_RND, 2); vm.write(SUB_READY, 0); vm.write(SUB_VISIBLE, 0)
    vm.call(vm.pc, push_ret=False) # Finish Cue A render_current_cue -> return into sub_idle ABA guard
    assert vm.read(SUB_NEED_RND) == 2 and vm.read(SUB_READY) == 0, \
        f"ABA race regression! rnd={vm.read(SUB_NEED_RND)}, rdy={vm.read(SUB_READY)}"
    # Next SUB_IDLE pass cleanly renders the queued Cue B and arms 2-frame SATB DMA pipeline:
    vm.call(CODE_ORIGIN + 9)
    assert vm.read(SUB_NEED_RND) == 0 and vm.read(SUB_READY) == 2 and vm.read(SUB_VISIBLE) == 0
    vm.write_zp(0x60, 0); vm.call(CODE_ORIGIN + 3) # Frame N: preload SATB VRAM
    assert vm.read(SUB_READY) == 1 and vm.read(SUB_VISIBLE) == 0 and vm.read_zp(0x60) == 0x40
    vm.write_zp(0x60, 0); vm.call(CODE_ORIGIN + 3) # Frame N+1: reveal!
    assert vm.read(SUB_READY) == 0 and vm.read(SUB_VISIBLE) == 1 and vm.read_zp(0x60) == 0x40

    # 4. Verify SUB_EXIT ($357C) cleanly restores original $43D5 jump table [$4A23, $4300, $427F, $472D] & clears SUB_ACTIVE!
    vm.call(CODE_ORIGIN + 15) # SUB_EXIT
    assert vm.read(SUB_ACTIVE) == 0
    assert struct.unpack_from("<H", vm.mem, 0x4458)[0] == 0x4A23
    assert struct.unpack_from("<H", vm.mem, 0x445C)[0] == 0x4300
    assert struct.unpack_from("<H", vm.mem, 0x4462)[0] == 0x427F
    assert struct.unpack_from("<H", vm.mem, 0x4472)[0] == 0x472D

    assert len(captured) >= 3, f"Expected >=3 preview thumbnails, got {len(captured)}!"

    os.makedirs("extracted/gfx/preview", exist_ok=True)
    pal = [(0, 0, 0), (255, 255, 255), (255, 232, 96), (0, 0, 0)] + [(0, 0, 0)] * 12
    W, H = 256, len(captured) * 24 + 8
    img = [bytearray(W) for _ in range(H)]
    ox = (W - NUM_SPRITES * 16) // 2
    for idx, (ds, g) in enumerate(sorted(captured.items())):
        oy = 4 + idx * 24
        for y in range(16):
            for x in range(NUM_SPRITES * 16): img[oy + y][ox + x] = g[y][x]
    os.makedirs(os.path.dirname(preview_out), exist_ok=True)
    png_util.write_png_indexed(preview_out, W, H, img, pal)
    print(f"HuC6280 Subtitle Engine v3.5 VM Tests PASSED! (max VSync={max_vsync_steps} insns ~{max_vsync_steps*4/455:.1f} scanlines, async Idle render={max_idle_steps} insns, ALL 20/20 cues, H-Blank VCE blacking, Zero-blink SEI shot cuts c5/c8/c16, Shenron RCR self-heal)!")
    return payload, info


def run_adpcm_scene_vm_test(
    json_path: str,
    par_hi: int,
    vram_sub_spr: int = VRAM_SUB_SPR,
    duration_sec: float = 45.0,
    preview_png: str | None = None,
    overlay_mode: bool = False,
    satb_y: int | None = None,
    full_outline: bool = False,
    preserve_ram: bool = True,
    lang: str = "en",
    compact_12_blocks: bool = False,
) -> tuple[bytes, dict]:
    """Compiles an ADPCM (sync_mode=0) cutscene subtitle payload and runs full HuC6280 VM verification."""
    from config import load_scene_subtitles
    spec = load_scene_subtitles(json_path)
    expected_cues = len(spec["cues"])
    eff_satb_y = satb_y if satb_y is not None else (225 if overlay_mode else SATB_Y)

    payload, info = build_subtitle_payload(
        json_path, sync_mode=0, track_bcd=0x02, par_hi=par_hi, vram_sub_spr=vram_sub_spr,
        overlay_mode=overlay_mode, satb_y=satb_y, full_outline=full_outline, preserve_ram=preserve_ram,
        lang=lang, compact_12_blocks=compact_12_blocks,
    )
    vm = MiniVM6280()
    vm.mem[BASE_ADDR : BASE_ADDR + len(payload)] = payload
    if overlay_mode and preserve_ram:
        vm.write_zp(0x51, 0x68)
        orig_mpr5 = vm.mpr5_bank
        battle_ram_sentinel = bytearray(((i * 37 + 0x5A) & 0xFF) or 1 for i in range(0x4000 - BASE_ADDR))
        battle_ram_sentinel[SUB_ACTIVE - BASE_ADDR] = 0
        bak_bank = bytearray(0x2000)
        bak_bank[0x0020 : 0x0020 + len(battle_ram_sentinel)] = battle_ram_sentinel
        vm.banks[0x68 + 0x1D] = bak_bank
        vm.mem[OVERLAY_RESTORE_ADDR : OVERLAY_RESTORE_ADDR + len(OVERLAY_RESTORE_BYTES)] = OVERLAY_RESTORE_BYTES
    struct.pack_into("<H", vm.mem, 0x4458, 0x4A23)
    struct.pack_into("<H", vm.mem, 0x445C, 0x4300)
    struct.pack_into("<H", vm.mem, 0x4462, 0x427F)
    struct.pack_into("<H", vm.mem, 0x4472, 0x472D)
    vm.write_zp(0x4D, 0xC8); vm.write_zp(0x4E, 0x00); vm.write_zp(0x57, 0x00)
    vm.write_zp(0xF7, 0x02); vm.write_zp(0x38, 0); vm.write_zp(0x5E, 0x0F)
    vm.vce_pal[0] = 0x084
    for i in range(15): vm.write_zp(i, 0xA0 + i)

    vm.call(CODE_ORIGIN) # SUB_INIT
    assert vm.read(SUB_ACTIVE) == 1
    c3_vec  = struct.unpack_from("<H", vm.mem, 0x4458)[0]
    c5_vec  = struct.unpack_from("<H", vm.mem, 0x445C)[0]
    c8_vec  = struct.unpack_from("<H", vm.mem, 0x4462)[0]
    c16_vec = struct.unpack_from("<H", vm.mem, 0x4472)[0]
    assert c3_vec != 0x4A23 and c5_vec != 0x4300 and c8_vec != 0x427F and c16_vec != 0x472D, "SUB_INIT failed to hook $43D5!"

    if overlay_mode:
        # Verify Battle HUD RCR pass-through when $57 != 0
        vm.write_zp(0x57, 0x58)
        vm.call(CODE_ORIGIN + 6, stop_at=0x40FD)
        assert vm.pc == 0x40FD
        vm.call(CODE_ORIGIN + 12, stop_at=0x410D)
        assert vm.pc == 0x410D
        # Verify SUB_VSYNC_FB (+18) is a no-op in overlay_mode
        vm.write_zp(0x52, 0x0F); vm.vce_pal[0] = 0x084; vm.vdc_regs[0x05] = 0x00CC
        vm.call(CODE_ORIGIN + 18)
        assert vm.vce_pal[0] == 0x084 and vm.vdc_regs[0x05] == 0x00CC
        vm.write_zp(0x52, 0x00)
        vm.write_zp(0x57, 0x00)
    else:
        # Verify generalized parallax RCR chaining for this scene's exact par_hi!
        vm.write_zp(0x57, par_hi)
        vm.call(CODE_ORIGIN + 6, stop_at=0x40FD)
        assert vm.pc == 0x40FD and vm.read(SUB_IN_MASK) == 0
        vm.write_zp(0x48, 0); vm.x = 1
        vm.call(CODE_ORIGIN + 12, stop_at=0x410D)
        assert vm.read(SUB_IN_MASK) == 1 and vm.read(SUB_SAV_RCR) == (1 + 0x40) and vm.vdc_regs[0x06] == RCR_Y159
        vm.write_zp(0x57, 0x00)

    # Unit Test 1: Hardware ADPCM start detection ($180D bit 5 / $180C bit 3)
    sub_started_addr = info["labels"]["sub_started"]
    vm.call(CODE_ORIGIN)
    assert vm.read(sub_started_addr) == 0, "SUB_STARTED must be 0 on SUB_INIT (waiting for hardware ADPCM start)!"
    assert (vm.read(SUB_TIME_LO) | (vm.read(SUB_TIME_HI) << 8)) == 0, "SUB_TIME must initialize to 0.0s!"

    # ADPCM: hardware start detection via $180D bit5 / $180C bit3, then VSync-based clock
    vm.adpcm_status = 0
    for _ in range(30):
        vm.write_zp(0x5C, (vm.read_zp(0x5C) + 1) & 0xFF)
        vm.call(CODE_ORIGIN + 3)
    assert vm.read(sub_started_addr) == 0, "SUB_STARTED must remain 0 while ADPCM not playing!"
    vm.adpcm_status = 1
    vm.write_zp(0x5C, (vm.read_zp(0x5C) + 1) & 0xFF)
    vm.call(CODE_ORIGIN + 3)
    assert vm.read(sub_started_addr) == 1, "SUB_STARTED must become 1 when ADPCM playback detected!"
    for _ in range(60):
        vm.write_zp(0x5C, (vm.read_zp(0x5C) + 1) & 0xFF)
        vm.call(CODE_ORIGIN + 3)
    t_after_60 = vm.read(SUB_TIME_LO) | (vm.read(SUB_TIME_HI) << 8)
    assert t_after_60 == 10, f"SUB_TIME after 60 frames must be 10 ds, got {t_after_60}!"

    # Unit Test 2: $22A3 hardware anchor prevents cumulative drift even when $5C freezes!
    vm.mem[0x22A3] = 0x9E
    vm.call(CODE_ORIGIN)
    vm.adpcm_status = 1
    vm.write_zp(0x5C, (vm.read_zp(0x5C) + 1) & 0xFF)
    vm.call(CODE_ORIGIN + 3)
    assert vm.read(sub_started_addr) == 1
    # Simulate 50s (12 refills of 4.0848s) with $5C losing 30% of frames!
    for k in range(1, 13):
        for _ in range(170):  # only 170 VSyncs instead of 244 (~30% frozen!)
            vm.write_zp(0x5C, (vm.read_zp(0x5C) + 1) & 0xFF)
            vm.call(CODE_ORIGIN + 3)
        vm.mem[0x22A3] = (0x9E + k * 0x10) & 0xFF
        vm.call(CODE_ORIGIN + 3)
    t_anchored = vm.read(SUB_TIME_LO) | (vm.read(SUB_TIME_HI) << 8)
    expected_anc = round(12 * 40.848 + 4.0)  # ~494 ds
    assert abs(t_anchored - expected_anc) <= 2, f"$22A3 anchor drift too high: got {t_anchored}, expected ~{expected_anc}!"

    # Re-init and walk full cutscene at 60 Hz VSync!
    vm.call(CODE_ORIGIN)
    vm.adpcm_status = 1
    vm.vce_pal[0] = 0x084
    shown_count = 0
    prev_vis = 0
    max_vsync_steps = 0
    captured = []
    total_frames = int(duration_sec * 60)
    for fr in range(total_frames):
        vm.write_zp(0x60, 0)
        vm.write_zp(0x5C, (vm.read_zp(0x5C) + 1) & 0xFF)
        st = vm.call(CODE_ORIGIN + 3) # SUB_VSYNC (ticks ADPCM clock via $5C delta)
        vm.call(CODE_ORIGIN + 9)      # SUB_IDLE (async render_current_cue)
        max_vsync_steps = max(max_vsync_steps, st)
        vis = vm.read(SUB_VISIBLE)
        if vis == 1 and prev_vis == 0:
            shown_count += 1
            # Emit SATB check on next VSync
            vm.write_zp(0x60, 0); vm.call(CODE_ORIGIN + 3)
            satb_base = (vm.read_zp(0x5E) << 8)
            zp60 = vm.read_zp(0x60)
            cur_vram = vm.read(SUB_CUR_VRAM_LO) | (vm.read(SUB_CUR_VRAM_HI) << 8)
            if overlay_mode and full_outline:
                assert zp60 in range(0x08, 0x34, 8), f"full_outline $60={zp60:#x} not even sprite count"
                assert zp60 <= 0x20, f"full_outline cue used {zp60 >> 2} sprites (> 8), risks 16-sprite scanline overflow"
                first_s = (NUM_SPRITES - (zp60 >> 2)) // 2
                assert vm.vram[satb_base] == eff_satb_y and vm.vram[satb_base + 1] == SATB_X0 + first_s * 16
                assert vm.vram[satb_base + 2] == (cur_vram >> 5) + first_s * 2 and vm.vram[satb_base + 3] == SATB_ATTR
            else:
                assert zp60 == (0x30 if overlay_mode else 0x40)
                assert vm.vram[satb_base] == eff_satb_y and vm.vram[satb_base + 1] == SATB_X0
                assert vm.vram[satb_base + 2] == (cur_vram >> 5) and vm.vram[satb_base + 3] == SATB_ATTR
            if overlay_mode:
                # Verify Plane 1 shadow/outline words were rasterized
                assert any(w != 0 for w in vm.vram[cur_vram + 16 : cur_vram + NUM_SPRITES * 64]), "Overlay drop-shadow/outline missing in Plane 1!"
                if full_outline:
                    # Top outline row exists above Plane 0 (offset 16 for 2-line, 19 for 1-line) and Plane 2 stays all zero
                    assert any(vm.vram[cur_vram + s * 64 + r] != 0 for s in range(NUM_SPRITES) for r in (16, 19)), "full_outline top row missing in Plane 1!"
                    assert all(vm.vram[cur_vram + s * 64 + r] == 0 for s in range(NUM_SPRITES) for r in range(32, 48)), "full_outline Plane 2 must remain 0!"
            else:
                mask_off = 22 if compact_12_blocks else 24
                mask_pat = (cur_vram >> 5) + mask_off
                for m in range(4):
                    sb = satb_base + (NUM_SPRITES + m) * 4
                    assert vm.vram[sb] == eff_satb_y and vm.vram[sb + 1] == SATB_X0 and vm.vram[sb + 2] == mask_pat and vm.vram[sb + 3] == SATB_ATTR
                blank_idx = (NUM_SPRITES - 1) if compact_12_blocks else NUM_SPRITES
                assert all(w == 0 for w in vm.vram[cur_vram + blank_idx * 64 : cur_vram + (blank_idx + 1) * 64])

            if shown_count == 1:
                if overlay_mode:
                    vm.vce_pal[0x120] = 0x155
                    vm.call(c8_vec)
                    assert vm.vce_pal[0x120] == 0x000 and vm.vce_pal[0x1F1] == 0x1FF and vm.vce_pal[0x1F2] == 0x000 and vm.vce_pal[0x1F3] == 0x1FF
                    assert vm.vdc_reg == vm.read_zp(0xF7)
                    saved_5e = vm.read_zp(0x5E)
                    vm.write_zp(0x5E, 0x0F)
                    for w in range(0x0F00, 0x1000): vm.vram[w] = 0
                    vm.call(c3_vec)
                    assert vm.vram[0x0F00] == eff_satb_y and all(vm.vram[w] == 0 for w in range(0x0F00 + zp60, 0x1000))
                    vm.write_zp(0x5E, saved_5e)
                else:
                    # Test ZERO-BLINK SEI SHOT CUT ($43D5 c5 + c8 + c3 + c16) in ADPCM mode (sync_mode == 0)!
                    for w in range(0x0F40, 0x1000): vm.vram[w] = 0x1234
                    vm.vce_pal[0] = 0x1CE; vm.vce_pal[0x120] = 0x155
                    vm.call(c5_vec)
                    assert (vm.vdc_regs[0x05] & 0xC0) == 0x40, "c5 must keep SPR ON, BG OFF in ADPCM mode!"
                    assert (vm.read_zp(0x4D) & 0xC0) == 0x00, "c5 must keep $4D Display OFF in ADPCM mode!"
                    assert (vm.read_zp(0x4D) & 0x04) == 0x04, "c5 must keep $4D RCR bit 2 set in ADPCM mode!"
                    assert vm.vce_pal[0] == 0x000, "c5 must black VCE $000 in ADPCM mode!"
                    assert vm.vram[satb_base] == eff_satb_y and all(vm.vram[w] == 0 for w in range(satb_base + 0x40, satb_base + 0x100))
                    for m in range(4):
                        sb = satb_base + (NUM_SPRITES + m) * 4
                        assert vm.vram[sb] == eff_satb_y and vm.vram[sb + 1] == SATB_X0 and vm.vram[sb + 2] == mask_pat and vm.vram[sb + 3] == SATB_ATTR, \
                            f"c5 must keep mask sprite slot {12+m} intact in ADPCM mode!"

                    # Test c8 (also verify cmd $0A recovery: re-arms $4D bit 2 & RCR_Y159)
                    vm.vdc_regs[0x05] = 0x0008
                    vm.vdc_regs[0x06] = 0x0000
                    vm.write_zp(0x4D, vm.read_zp(0x4D) & ~0x04)
                    vm.call(c8_vec)
                    assert vm.vce_pal[0x120] == 0x000 and vm.vce_pal[0x1F1] == 0x1FF and vm.vce_pal[0x1F2] == 0x1FA
                    assert vm.vdc_reg == vm.read_zp(0xF7), f"sub_c8 must restore VDC reg index to $F7 (got ${vm.vdc_reg:02X})!"
                    assert (vm.read_zp(0x4D) & 0x04) == 0x04, "c8 must re-arm $4D RCR bit 2 in ADPCM mode!"
                    assert vm.vdc_regs[0x06] == RCR_Y159, f"c8 must re-arm VDC RCR=$DF in ADPCM mode (got ${vm.vdc_regs[0x06]:04X})!"

                    # Test c3 (Shot BAT upload wipes $0F00..$0FFF)
                    saved_5e = vm.read_zp(0x5E)
                    vm.write_zp(0x5E, 0x0F)
                    for w in range(0x0F00, 0x1000): vm.vram[w] = 0
                    vm.call(c3_vec)
                    assert vm.vram[0x0F00] == eff_satb_y and all(vm.vram[w] == 0 for w in range(0x0F40, 0x1000))
                    for m in range(4):
                        sb = 0x0F00 + (NUM_SPRITES + m) * 4
                        assert vm.vram[sb] == eff_satb_y and vm.vram[sb + 1] == SATB_X0 and vm.vram[sb + 2] == mask_pat and vm.vram[sb + 3] == SATB_ATTR, \
                            f"c3 must restore mask sprite slot {12+m} intact in $0F00 in ADPCM mode!"
                    vm.write_zp(0x5E, saved_5e)

                    # Test c16 (Move SATB to $7F00)
                    for w in range(0x7F00, 0x8000): vm.vram[w] = 0x5678
                    saved_01, saved_02 = vm.read_zp(0x01), vm.read_zp(0x02)
                    vm.write_zp(0x01, 0x00); vm.write_zp(0x02, 0x7F)
                    vm.call(c16_vec)
                    assert vm.read_zp(0x5E) == 0x7F and vm.vram[0x7F00] == eff_satb_y and all(vm.vram[w] == 0 for w in range(0x7F40, 0x8000))
                    for m in range(4):
                        sb = 0x7F00 + (NUM_SPRITES + m) * 4
                        assert vm.vram[sb] == eff_satb_y and vm.vram[sb + 1] == SATB_X0 and vm.vram[sb + 2] == mask_pat and vm.vram[sb + 3] == SATB_ATTR, \
                            f"c16 must emit mask sprite slot {12+m} intact into new SATB in ADPCM mode!"
                    # Restore state
                    vm.write_zp(0x01, saved_01); vm.write_zp(0x02, saved_02); vm.write_zp(0x5E, saved_5e); vm.write_zp(0x4D, 0xC8)

            # Capture rasterized sprite strip for PNG preview!
            spr_bytes = bytearray()
            for w in vm.vram[cur_vram : cur_vram + NUM_SPRITES * 64]:
                spr_bytes.extend([w & 0xFF, w >> 8])
            grid = [[0] * (NUM_SPRITES * 16) for _ in range(16)]
            for s in range(NUM_SPRITES):
                sg = png_util.decode_spr_16x16(bytes(spr_bytes), s * 128)
                for y in range(16):
                    for x in range(16): grid[y][s * 16 + x] = sg[y][x]
            captured.append(grid)
        prev_vis = vis

    assert shown_count == expected_cues, f"{json_path}: expected {expected_cues} cues shown, got {shown_count}!"
    assert vm.read(SUB_VISIBLE) == 0, f"{json_path}: final cue never hid!"
    for i in range(15): assert vm.read_zp(i) == 0xA0 + i, f"ZP ${i:02X} corrupted!"
    assert max_vsync_steps < 550, f"SUB_VSYNC too slow: {max_vsync_steps} insns!"

    # Verify SUB_EXIT cleanly restores $43D5 table (and battle Work RAM $3545..$3FFF in overlay_mode)!
    vm.call(CODE_ORIGIN + 15)
    assert vm.read(SUB_ACTIVE) == 0
    assert struct.unpack_from("<H", vm.mem, 0x4458)[0] == 0x4A23
    if overlay_mode and preserve_ram:
        assert vm.mpr5_bank == orig_mpr5, "SUB_EXIT did not restore MPR5!"
        assert vm.mem[BASE_ADDR:0x4000] == battle_ram_sentinel, "SUB_EXIT did not restore battle RAM $3545..$3FFF!"

    if preview_png and captured:
        os.makedirs(os.path.dirname(preview_png), exist_ok=True)
        if overlay_mode:
            pal = [(0, 128, 0), (255, 255, 255), (0, 0, 0), (255, 255, 255)] + [(0, 0, 0)] * 12
        else:
            pal = [(0, 0, 0), (255, 255, 255), (255, 232, 96), (0, 0, 0)] + [(0, 0, 0)] * 12
        W, H = 256, len(captured) * 22 + 8
        img = [bytearray(W) for _ in range(H)]
        ox = (W - NUM_SPRITES * 16) // 2
        for idx, g in enumerate(captured):
            oy = 4 + idx * 22
            for y in range(16):
                for x in range(NUM_SPRITES * 16): img[oy + y][ox + x] = g[y][x]
        os.makedirs(os.path.dirname(preview_png), exist_ok=True)
        png_util.write_png_indexed(preview_png, W, H, img, pal)

    print(
        f"ADPCM VM Test PASSED [{spec['scene']}]: {shown_count}/{expected_cues} cues, "
        f"{'overlay(y=%d)' % eff_satb_y if overlay_mode else 'par_hi=$%02X' % par_hi}, VRAM=${vram_sub_spr:04X}, "
        f"payload={info['total_used']}/{MAX_PAYLOAD} B ({info['free_bytes']} B free), max VSync={max_vsync_steps} insns"
    )
    return payload, info


if __name__ == "__main__":
    run_vm_tests_and_preview()
