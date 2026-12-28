#!/usr/bin/env python3
"""
huc6280.py - Lightweight HuC6280 disassembler for PC Engine reverse engineering.
"""

OPCODES = {
    0x00: ("BRK", "imp"), 0x01: ("ORA", "izx"), 0x02: ("SXY", "imp"), 0x03: ("ST0", "imm"),
    0x04: ("TSB", "zp"),  0x05: ("ORA", "zp"),  0x06: ("ASL", "zp"),  0x07: ("RMB0", "zp"),
    0x08: ("PHP", "imp"), 0x09: ("ORA", "imm"), 0x0A: ("ASL", "acc"), 0x0C: ("TSB", "abs"),
    0x0D: ("ORA", "abs"), 0x0E: ("ASL", "abs"), 0x0F: ("BBR0", "zpr"),
    0x10: ("BPL", "rel"), 0x11: ("ORA", "izy"), 0x12: ("ORA", "izp"), 0x13: ("ST1", "imm"),
    0x14: ("TRB", "zp"),  0x15: ("ORA", "zpx"), 0x16: ("ASL", "zpx"), 0x17: ("RMB1", "zp"),
    0x18: ("CLC", "imp"), 0x19: ("ORA", "aby"), 0x1A: ("INC", "acc"), 0x1C: ("TRB", "abs"),
    0x1D: ("ORA", "abx"), 0x1E: ("ASL", "abx"), 0x1F: ("BBR1", "zpr"),
    0x20: ("JSR", "abs"), 0x21: ("AND", "izx"), 0x22: ("SAX", "imp"), 0x23: ("ST2", "imm"),
    0x24: ("BIT", "zp"),  0x25: ("AND", "zp"),  0x26: ("ROL", "zp"),  0x27: ("RMB2", "zp"),
    0x28: ("PLP", "imp"), 0x29: ("AND", "imm"), 0x2A: ("ROL", "acc"), 0x2C: ("BIT", "abs"),
    0x2D: ("AND", "abs"), 0x2E: ("ROL", "abs"), 0x2F: ("BBR2", "zpr"),
    0x30: ("BMI", "rel"), 0x31: ("AND", "izy"), 0x32: ("AND", "izp"), 0x34: ("BIT", "zpx"),
    0x35: ("AND", "zpx"), 0x36: ("ROL", "zpx"), 0x37: ("RMB3", "zp"), 0x38: ("SEC", "imp"),
    0x39: ("AND", "aby"), 0x3A: ("DEC", "acc"), 0x3C: ("BIT", "abx"), 0x3D: ("AND", "abx"),
    0x3E: ("ROL", "abx"), 0x3F: ("BBR3", "zpr"),
    0x40: ("RTI", "imp"), 0x41: ("EOR", "izx"), 0x42: ("SAY", "imp"), 0x43: ("TMA", "imm"),
    0x44: ("BSR", "rel"), 0x45: ("EOR", "zp"),  0x46: ("LSR", "zp"),  0x47: ("RMB4", "zp"),
    0x48: ("PHA", "imp"), 0x49: ("EOR", "imm"), 0x4A: ("LSR", "acc"), 0x4C: ("JMP", "abs"),
    0x4D: ("EOR", "abs"), 0x4E: ("LSR", "abs"), 0x4F: ("BBR4", "zpr"),
    0x50: ("BVC", "rel"), 0x51: ("EOR", "izy"), 0x52: ("EOR", "izp"), 0x53: ("TAM", "imm"),
    0x54: ("CSL", "imp"), 0x55: ("EOR", "zpx"), 0x56: ("LSR", "zpx"), 0x57: ("RMB5", "zp"),
    0x58: ("CLI", "imp"), 0x59: ("EOR", "aby"), 0x5A: ("PHY", "imp"), 0x5D: ("EOR", "abx"),
    0x5E: ("LSR", "abx"), 0x5F: ("BBR5", "zpr"),
    0x60: ("RTS", "imp"), 0x61: ("ADC", "izx"), 0x62: ("CLA", "imp"), 0x64: ("STZ", "zp"),
    0x65: ("ADC", "zp"),  0x66: ("ROR", "zp"),  0x67: ("RMB6", "zp"), 0x68: ("PLA", "imp"),
    0x69: ("ADC", "imm"), 0x6A: ("ROR", "acc"), 0x6C: ("JMP", "ind"), 0x6D: ("ADC", "abs"),
    0x6E: ("ROR", "abs"), 0x6F: ("BBR6", "zpr"),
    0x70: ("BVS", "rel"), 0x71: ("ADC", "izy"), 0x72: ("ADC", "izp"), 0x73: ("TII", "blk"),
    0x74: ("STZ", "zpx"), 0x75: ("ADC", "zpx"), 0x76: ("ROR", "zpx"), 0x77: ("RMB7", "zp"),
    0x78: ("SEI", "imp"), 0x79: ("ADC", "aby"), 0x7A: ("PLY", "imp"), 0x7C: ("JMP", "iax"),
    0x7D: ("ADC", "abx"), 0x7E: ("ROR", "abx"), 0x7F: ("BBR7", "zpr"),
    0x80: ("BRA", "rel"), 0x81: ("STA", "izx"), 0x82: ("CLX", "imp"), 0x83: ("TST", "tzp"),
    0x84: ("STY", "zp"),  0x85: ("STA", "zp"),  0x86: ("STX", "zp"),  0x87: ("SMB0", "zp"),
    0x88: ("DEY", "imp"), 0x89: ("BIT", "imm"), 0x8A: ("TXA", "imp"), 0x8C: ("STY", "abs"),
    0x8D: ("STA", "abs"), 0x8E: ("STX", "abs"), 0x8F: ("BBS0", "zpr"),
    0x90: ("BCC", "rel"), 0x91: ("STA", "izy"), 0x92: ("STA", "izp"), 0x93: ("TST", "tab"),
    0x94: ("STY", "zpx"), 0x95: ("STA", "zpx"), 0x96: ("STX", "zpy"), 0x97: ("SMB1", "zp"),
    0x98: ("TYA", "imp"), 0x99: ("STA", "aby"), 0x9A: ("TXS", "imp"), 0x9C: ("STZ", "abs"),
    0x9D: ("STA", "abx"), 0x9E: ("STZ", "abx"), 0x9F: ("BBS1", "zpr"),
    0xA0: ("LDY", "imm"), 0xA1: ("LDA", "izx"), 0xA2: ("LDX", "imm"), 0xA3: ("TST", "tzx"),
    0xA4: ("LDY", "zp"),  0xA5: ("LDA", "zp"),  0xA6: ("LDX", "zp"),  0xA7: ("SMB2", "zp"),
    0xA8: ("TAY", "imp"), 0xA9: ("LDA", "imm"), 0xAA: ("TAX", "imp"), 0xAC: ("LDY", "abs"),
    0xAD: ("LDA", "abs"), 0xAE: ("LDX", "abs"), 0xAF: ("BBS2", "zpr"),
    0xB0: ("BCS", "rel"), 0xB1: ("LDA", "izy"), 0xB2: ("LDA", "izp"), 0xB3: ("TST", "tax"),
    0xB4: ("LDY", "zpx"), 0xB5: ("LDA", "zpx"), 0xB6: ("LDX", "zpy"), 0xB7: ("SMB3", "zp"),
    0xB8: ("CLV", "imp"), 0xB9: ("LDA", "aby"), 0xBA: ("TSX", "imp"), 0xBC: ("LDY", "abx"),
    0xBD: ("LDA", "abx"), 0xBE: ("LDX", "aby"), 0xBF: ("BBS3", "zpr"),
    0xC0: ("CPY", "imm"), 0xC1: ("CMP", "izx"), 0xC2: ("CLY", "imp"), 0xC3: ("TDD", "blk"),
    0xC4: ("CPY", "zp"),  0xC5: ("CMP", "zp"),  0xC6: ("DEC", "zp"),  0xC7: ("SMB4", "zp"),
    0xC8: ("INY", "imp"), 0xC9: ("CMP", "imm"), 0xCA: ("DEX", "imp"), 0xCC: ("CPY", "abs"),
    0xCD: ("CMP", "abs"), 0xCE: ("DEC", "abs"), 0xCF: ("BBS4", "zpr"),
    0xD0: ("BNE", "rel"), 0xD1: ("CMP", "izy"), 0xD2: ("CMP", "izp"), 0xD3: ("TIN", "blk"),
    0xD4: ("CSH", "imp"), 0xD5: ("CMP", "zpx"), 0xD6: ("DEC", "zpx"), 0xD7: ("SMB5", "zp"),
    0xD8: ("CLD", "imp"), 0xD9: ("CMP", "aby"), 0xDA: ("PHX", "imp"), 0xDD: ("CMP", "abx"),
    0xDE: ("DEC", "abx"), 0xDF: ("BBS5", "zpr"),
    0xE0: ("CPX", "imm"), 0xE1: ("SBC", "izx"), 0xE3: ("TIA", "blk"), 0xE4: ("CPX", "zp"),
    0xE5: ("SBC", "zp"),  0xE6: ("INC", "zp"),  0xE7: ("SMB6", "zp"), 0xE8: ("INX", "imp"),
    0xE9: ("SBC", "imm"), 0xEA: ("NOP", "imp"), 0xEC: ("CPX", "abs"), 0xED: ("SBC", "abs"),
    0xEE: ("INC", "abs"), 0xEF: ("BBS6", "zpr"),
    0xF0: ("BEQ", "rel"), 0xF1: ("SBC", "izy"), 0xF2: ("SBC", "izp"), 0xF3: ("TAI", "blk"),
    0xF4: ("SET", "imp"), 0xF5: ("SBC", "zpx"), 0xF6: ("INC", "zpx"), 0xF7: ("SMB7", "zp"),
    0xF8: ("SED", "imp"), 0xF9: ("SBC", "aby"), 0xFA: ("PLX", "imp"), 0xFD: ("SBC", "abx"),
    0xFE: ("INC", "abx"), 0xFF: ("BBS7", "zpr"),
}

MODE_LEN = {
    "imp": 1, "acc": 1,
    "imm": 2, "zp": 2, "zpx": 2, "zpy": 2, "izx": 2, "izy": 2, "izp": 2, "rel": 2,
    "abs": 3, "abx": 3, "aby": 3, "ind": 3, "iax": 3, "zpr": 3, "tzp": 3, "tzx": 3,
    "tab": 4, "tax": 4,
    "blk": 7,
}

# Standard PC Engine Super System Card BIOS and DBZ Resident vectors
BIOS_SYMBOLS = {
    0x4758: "AD_CPLAY",      # Resident cutscene ADPCM play entry vector
    0xE000: "CD_RESET",      # System Card CD-ROM hardware reset
    0xE009: "CD_READ",       # System Card CD-ROM sector read
    0xE00C: "CD_SEEK",       # System Card CD-ROM seek to LBA/MSF
    0xE012: "CD_EXEC",       # System Card CD-ROM execute
    0xE015: "CD_PLAY",       # System Card CD-DA audio play
    0xE018: "CD_PAUSE",      # System Card CD-DA audio pause
    0xE01E: "CD_SUBQ",       # System Card CD-ROM read Subchannel Q
    0xE021: "CD_STATUS",     # System Card CD-ROM drive status check
    0xE060: "EX_GETFNT",     # System Card Font BIOS (12x12 / 16x16 Kanji ROM)
}

def disasm(data: bytes, base_addr: int, max_instr: int = 200, symbols: dict[int, str] | None = None):
    if symbols is None:
        symbols = BIOS_SYMBOLS
    pc = 0
    lines = []
    n = len(data)
    while pc < n and len(lines) < max_instr:
        op = data[pc]
        addr = base_addr + pc
        if op not in OPCODES:
            lines.append(f"${addr:04X}: {op:02X}                   .db ${op:02X}")
            pc += 1
            continue
        mnem, mode = OPCODES[op]
        length = MODE_LEN[mode]
        if pc + length > n:
            break
        raw = data[pc:pc+length]
        hex_str = " ".join(f"{b:02X}" for b in raw)
        target_addr = None
        if mode == "imp":
            oper = ""
        elif mode == "acc":
            oper = "A"
        elif mode == "imm":
            oper = f"#${raw[1]:02X}"
        elif mode == "zp":
            oper = f"${raw[1]:02X}"
        elif mode == "zpx":
            oper = f"${raw[1]:02X},X"
        elif mode == "zpy":
            oper = f"${raw[1]:02X},Y"
        elif mode == "izx":
            oper = f"(${raw[1]:02X},X)"
        elif mode == "izy":
            oper = f"(${raw[1]:02X}),Y"
        elif mode == "izp":
            oper = f"(${raw[1]:02X})"
        elif mode == "rel":
            off = raw[1] if raw[1] < 128 else raw[1] - 256
            target_addr = (addr + 2 + off) & 0xFFFF
            oper = f"${target_addr:04X}"
        elif mode == "abs":
            target_addr = raw[1] | (raw[2] << 8)
            oper = f"${target_addr:04X}"
        elif mode == "abx":
            target_addr = raw[1] | (raw[2] << 8)
            oper = f"${target_addr:04X},X"
        elif mode == "aby":
            target_addr = raw[1] | (raw[2] << 8)
            oper = f"${target_addr:04X},Y"
        elif mode == "ind":
            target_addr = raw[1] | (raw[2] << 8)
            oper = f"(${target_addr:04X})"
        elif mode == "iax":
            target_addr = raw[1] | (raw[2] << 8)
            oper = f"(${target_addr:04X},X)"
        elif mode == "zpr":
            off = raw[2] if raw[2] < 128 else raw[2] - 256
            oper = f"${raw[1]:02X}, ${(addr + 3 + off) & 0xFFFF:04X}"
        elif mode == "tzp":
            oper = f"#${raw[1]:02X}, ${raw[2]:02X}"
        elif mode == "tzx":
            oper = f"#${raw[1]:02X}, ${raw[2]:02X},X"
        elif mode == "tab":
            oper = f"#${raw[1]:02X}, ${raw[2] | (raw[3] << 8):04X}"
        elif mode == "tax":
            oper = f"#${raw[1]:02X}, ${raw[2] | (raw[3] << 8):04X},X"
        elif mode == "blk":
            src = raw[1] | (raw[2] << 8)
            dst = raw[3] | (raw[4] << 8)
            cnt = raw[5] | (raw[6] << 8)
            oper = f"${src:04X}, ${dst:04X}, ${cnt:04X}"

        annot = ""
        if target_addr is not None and symbols and target_addr in symbols:
            annot = f" ; {symbols[target_addr]}"
        lines.append(f"${addr:04X}: {hex_str:<20s} {mnem:<5s} {oper}{annot}")
        pc += length
    return lines
