#!/usr/bin/env python3
"""
patch_move_cards_and_cyan_hud.py - Translates and injects ALL uncompressed 4bpp battle UI graphics:
  1. All 131 unique 80x16 Move Name Cards (685 occurrences across all 22 battle packs)
  2. All 22 copies of the dimmed Cyan Battle HUD BG bar ([追 静 間] & [ブロー シュート ガード キープ])
Recalculates valid Mode 1 EDC checksums on every modified sector.
"""

import os
import sys
import json

sys.path.insert(0, os.path.dirname(__file__))
from config import MOVE_CARDS_CATALOG, ORIG_TRACK2, get_lang_config
import cd_mode1
import png_util

# All 22 Cyan HUD BG sector locations (each block spans cyan_sec .. cyan_sec+1)
CYAN_HUD_SECS = [
    4498, 4530, 4594, 6490, 6522,
    22215, 22247, 22279, 22311, 22343, 22375, 22419, 22451,
    22483, 22515, 22547, 22579, 22611, 22643, 22675, 22707, 23341,
]

# Complete English translation map for ALL 131 unique Move Name Cards (verified from page_0..page_3.png!)
MOVE_CARD_EN = {
    0:   "SINGLE MOVE",
    1:   "EVADE MOVE",
    2:   "DOUBLE BLOW",
    3:   "DOUBLE BLOW 2",
    4:   "UP-DOWN BLOW",
    5:   "BURST KICK",
    6:   "RUSH UP",
    7:   "AIR WAVE FIST",
    8:   "RUSH BUTT",
    9:   "HEADBUTT BURST",
    10:  "STOMP BURST",
    11:  "KAMEHAMEHA",
    12:  "BIG KAMEHAMEHA",
    13:  "BARRAGE WAVE",
    14:  "BARRAGE WAVE 2",
    15:  "UP-DOWN SHOOT",
    16:  "RUSH KAMEHAMEHA",
    17:  "AFTERIMAGE",
    18:  "DEMON EYE BEAM",
    19:  "PALM BLAST",
    20:  "PALM BLAST 2",
    21:  "DEMON PALM WAVE",
    22:  "TRIPLE DEMON",
    23:  "COMBO KICK",
    24:  "EXPLOSIVE WAVE",
    25:  "DEMON CANNON",
    26:  "TWIN STRIKE",
    27:  "FULL COURSE",
    28:  "DODONPA",
    29:  "GALE COMBO",
    30:  "HAMMER COMBO",
    31:  "DRAGON BLADE",
    32:  "VOLLEYBALL FIST",
    33:  "AFTERIMAGE",
    34:  "DODONPA",
    35:  "BOUND STRIKE",
    36:  "FANG COMBO",
    37:  "TAIYOKEN",
    38:  "FOUR WITCHES",
    39:  "SINGLE MOVE",
    40:  "DASH BLOW",
    41:  "ELBOW CRUSH",
    42:  "UP-DOWN ELBOW",
    43:  "SUPER COMBO",
    44:  "HIGH RUSH",
    45:  "V-SPIN SHOT",
    46:  "PINPOINT BURST",
    47:  "HIGHLESS BLOW",
    48:  "KIAI CANNON",
    49:  "TRIANGLE BURST",
    50:  "BULLET RUSH",
    51:  "SUPER BARRAGE",
    52:  "KI BARRAGE 1",
    53:  "KI BARRAGE 2",
    54:  "KAMEHAMEHA",
    55:  "SUPER BARRAGE 2",
    56:  "HI-TENSION BLOW",
    57:  "SHADOW BURST",
    58:  "FAKE BLOW",
    59:  "HOMING BULLET",
    60:  "BULLET BLASTER",
    61:  "SUPER BARRAGE 3",
    62:  "SKY ASSAULT",
    63:  "KI PALM BARRAGE",
    64:  "SKY STRIKE",
    65:  "FLASH CYCLONE",
    66:  "SUPER KAMEHAMEHA",
    67:  "WARP KAMEHAMEHA",
    68:  "GENKIDAMA",
    69:  "SPIKE FALL",
    70:  "PRESSURE BLOW 1",
    71:  "RAPID BEAM",
    72:  "TAIL HANGING",
    73:  "PRESSURE BLOW 2",
    74:  "TAIL CRASH 1",
    75:  "EVIL RUSH",
    76:  "PSYCHIC BOMB",
    77:  "TAIL CRASH 2",
    78:  "EVIL SHOOT",
    79:  "COSMO BUSTER",
    80:  "DEATH PK TOUR",
    81:  "HELL DROP",
    82:  "SPIN FANG SLASH",
    83:  "CRANE COUNTER",
    84:  "NEO FANG STRIKE",
    85:  "MULTI-FORM",
    86:  "DEMON BARRAGE",
    87:  "DEMON ELBOW",
    88:  "MYSTIC FIST",
    89:  "SKY DEMON SLASH",
    90:  "DEMON BLAST",
    91:  "SKY DEMON HIT",
    92:  "DEMON FLASH",
    93:  "DEMON BREAKER",
    94:  "PHANTOM STRIKE",
    95:  "DEATH SHOWER",
    96:  "BUSTER FLASH",
    97:  "PRINCE RAVE",
    98:  "VANISH SOBAT",
    99:  "RUSHING SHOOT",
    100: "SLASH SWING",
    101: "CYCLONE PRESS",
    102: "GYARIKKU HO",
    103: "KIENZAN",
    104: "SPIKE ARROW",
    105: "RIDING SHOT",
    106: "DEATH STORM",
    107: "HELL SMASH",
    108: "RISING RUSH",
    109: "DESTROY CHASER",
    110: "MEGA KAMEHAMEHA",
    111: "PERFECT KAMEHA.",
    112: "FIERCE COMBO",
    113: "AIR SLASH WAVE",
    114: "KI COMBO",
    115: "QUAKE FIST",
    116: "CANNOT USE",
    117: "DEMON BULLET",
    118: "DEMON FURY",
    119: "RAGE KIAI BEAM",
    120: "SKY RAGE STRIKE",
    121: "MASENKO BARRAGE",
    122: "RAGE KI BLAST",
    123: "FURY IMPACT",
    124: "KAMEHAMEHA",
    125: "SUPER KAMEHAMEHA",
    126: "SOLID HAMMER",
    127: "FIERCE COMBO",
    128: "AIR SLASH WAVE",
    129: "KI COMBO",
    130: "QUAKE FIST",
}

# Crisp 4x7 proportional pixel font for 80x16 Move Name Cards (fits up to 16 chars in 74px!)
FONT_CARD = {
    "A": ["0110","1001","1001","1111","1001","1001","1001"],
    "B": ["1110","1001","1001","1110","1001","1001","1110"],
    "C": ["0111","1000","1000","1000","1000","1000","0111"],
    "D": ["1110","1001","1001","1001","1001","1001","1110"],
    "E": ["1111","1000","1000","1110","1000","1000","1111"],
    "F": ["1111","1000","1000","1110","1000","1000","1000"],
    "G": ["0111","1000","1000","1011","1001","1001","0110"],
    "H": ["1001","1001","1001","1111","1001","1001","1001"],
    "I": ["111","010","010","010","010","010","111"],
    "J": ["0011","0001","0001","0001","1001","1001","0110"],
    "K": ["1001","1010","1100","1100","1010","1001","1001"],
    "L": ["1000","1000","1000","1000","1000","1000","1111"],
    "M": ["10001","11011","10101","10001","10001","10001","10001"],
    "N": ["1001","1101","1101","1011","1011","1001","1001"],
    "O": ["0110","1001","1001","1001","1001","1001","0110"],
    "P": ["1110","1001","1001","1110","1000","1000","1000"],
    "Q": ["0110","1001","1001","1001","1011","1001","0111"],
    "R": ["1110","1001","1001","1110","1010","1001","1001"],
    "S": ["0111","1000","1000","0110","0001","0001","1110"],
    "T": ["111","010","010","010","010","010","010"],
    "U": ["1001","1001","1001","1001","1001","1001","0110"],
    "V": ["1001","1001","1001","1001","1001","0110","0110"],
    "W": ["10001","10001","10001","10101","10101","11011","10001"],
    "X": ["1001","1001","0110","0110","0110","1001","1001"],
    "Y": ["1001","1001","1001","0110","0110","0110","0110"],
    "Z": ["1111","0001","0010","0100","1000","1000","1111"],
    "1": ["010","110","010","010","010","010","111"],
    "2": ["0110","1001","0001","0010","0100","1000","1111"],
    "3": ["1110","0001","0001","0110","0001","0001","1110"],
    "-": ["000","000","000","111","000","000","000"],
    ".": ["00","00","00","00","00","11","11"],
    "Ñ": ["0110","1001","0000","1001","1101","1011","1001"],
    "¿": ["0100","0000","0100","1000","1000","1001","0110"],
    "¡": ["1","0","1","1","1","1","1"],
    "Ç": ["0111","1000","1000","1000","0111","0010","0100"],
    "Ã": ["0101","1010","0110","1001","1111","1001","1001"],
    "Õ": ["0101","1010","0110","1001","1001","1001","0110"],
    "À": ["0100","0010","0110","1001","1111","1001","1001"],
    "È": ["0100","0010","1111","1000","1110","1000","1111"],
    "É": ["0010","0100","1111","1000","1110","1000","1111"],
    "Ì": ["100","010","111","010","010","010","111"],
    "Ò": ["0100","0010","0110","1001","1001","1001","0110"],
    "Ù": ["0100","0010","1001","1001","1001","1001","0110"],
    "Ä": ["1001","0000","0110","1001","1111","1001","1001"],
    "Ö": ["1001","0000","0110","1001","1001","1001","0110"],
    "Ü": ["1001","0000","1001","1001","1001","1001","0110"],
    "'": ["1","1","0","0","0","0","0"],
    " ": ["00","00","00","00","00","00","00"],
}

# Ultra-compact 3x6 font for 16-char names ("SUPER KAMEHAMEHA", "WARP KAMEHAMEHA") and 16x16 Cyan HUD buttons!
FONT_3X6 = {
    "A": ["010","101","111","101","101","101"],
    "B": ["110","101","110","101","101","110"],
    "C": ["011","100","100","100","100","011"],
    "D": ["110","101","101","101","101","110"],
    "E": ["111","100","110","100","100","111"],
    "F": ["111","100","110","100","100","100"],
    "G": ["011","100","100","101","101","011"],
    "H": ["101","101","111","101","101","101"],
    "I": ["1","1","1","1","1","1"],
    "J": ["001","001","001","001","101","010"],
    "K": ["101","101","110","101","101","101"],
    "L": ["100","100","100","100","100","111"],
    "M": ["10001","11011","10101","10001","10001","10001"],
    "N": ["101","111","111","111","101","101"],
    "Ñ": ["110","000","101","111","101","101"],
    "O": ["010","101","101","101","101","010"],
    "P": ["110","101","101","110","100","100"],
    "Q": ["010","101","101","101","011","001"],
    "R": ["110","101","110","101","101","101"],
    "S": ["011","100","010","001","001","110"],
    "T": ["111","010","010","010","010","010"],
    "U": ["101","101","101","101","101","111"],
    "V": ["101","101","101","101","010","010"],
    "W": ["1001","1001","1001","1111","1111","1001"],
    "X": ["101","101","010","010","101","101"],
    "Y": ["101","101","010","010","010","010"],
    "Z": ["111","001","010","100","100","111"],
    "1": ["1","1","1","1","1","1"],
    "2": ["110","001","010","100","100","111"],
    "3": ["110","001","010","001","001","110"],
    "-": ["00","00","11","00","00","00"],
    ".": ["0","0","0","0","0","1"],
    "¿": ["010","000","010","100","101","010"],
    "¡": ["1","0","1","1","1","1"],
    "Ç": ["011","100","100","011","010","100"],
    "Ã": ["101","010","010","111","101","101"],
    "Õ": ["101","010","010","101","101","010"],
    "À": ["100","010","010","111","101","101"],
    "È": ["100","111","100","110","100","111"],
    "É": ["001","111","100","110","100","111"],
    "Ì": ["100","010","010","010","010","010"],
    "Ò": ["100","010","101","101","101","010"],
    "Ù": ["100","010","101","101","101","111"],
    "Ä": ["101","000","010","111","101","101"],
    "Ö": ["101","000","010","101","101","010"],
    "Ü": ["101","000","101","101","101","111"],
    "'": ["1","1","0","0","0","0"],
    " ": ["00","00","00","00","00","00"],
}

def encode_bg_tile_8x8(grid) -> bytes:
    out = bytearray(32)
    for y in range(8):
        p = [0, 0, 0, 0]
        for x in range(8):
            c = grid[y][x]
            bit = 7 - x
            for pl in range(4):
                if (c >> pl) & 1:
                    p[pl] |= (1 << bit)
        out[2 * y]          = p[0]
        out[2 * y + 1]      = p[1]
        out[16 + 2 * y]     = p[2]
        out[16 + 2 * y + 1] = p[3]
    return bytes(out)

def measure(text: str, font: dict, sp: int = 1) -> int:
    return sum(len(font[ch][0]) for ch in text) + sp * max(0, len(text) - 1)

def draw_on(grid, text: str, font: dict, x0: int, y0: int, fg: int, sp: int = 1):
    h, w = len(grid), len(grid[0])
    cx = x0
    for ch in text:
        gl = font[ch]
        for gy, row in enumerate(gl):
            for gx, bit in enumerate(row):
                if bit == "1" and 0 <= y0 + gy < h and 0 <= cx + gx < w:
                    grid[y0 + gy][cx + gx] = fg
        cx += len(gl[0]) + sp

def build_english_move_card(orig_card_640: bytes, en_text: str) -> bytes:
    """
    Replaces Japanese move name inside an 80x16 (10x2 BG tiles = 640 B) Move Name Card
    while preserving 100% of original chamfered black border (1) and gray bevel (E)!
    """
    # Decode original 10x2 tiles into 80x16 grid
    grid = [[0] * 80 for _ in range(16)]
    for t in range(20):
        tile = png_util.decode_bg_tile_8x8(orig_card_640, t * 32)
        tx = (t % 10) * 8
        ty = (t // 10) * 8
        for y in range(8):
            for x in range(8):
                c = tile[y][x]
                gx, gy = tx + x, ty + y
                # Preserve 100% of original chamfered border (1) & bevel (E); wipe entire interior to pure white (0xF)!
                if (4 <= gy <= 12 and 2 <= gx <= 78) or (gy in (2, 3, 13, 14) and 3 <= gx <= 77):
                    c = 0xF
                grid[gy][gx] = c

    # Pick FONT_CARD (4x7) if it fits inside 72px, else crisp FONT_3X6 (3x6)!
    font = FONT_CARD
    tw = measure(en_text, font, 1)
    y0 = 4
    if tw > 72:
        font = FONT_3X6
        tw = measure(en_text, font, 1)
        y0 = 5
    x0 = (80 - tw) // 2
    draw_on(grid, en_text, font, x0, y0, fg=1, sp=1)

    # Re-encode back to 640 bytes (20 BG tiles)
    out = bytearray()
    for t in range(20):
        tx = (t % 10) * 8
        ty = (t // 10) * 8
        sub = [[grid[ty + y][tx + x] for x in range(8)] for y in range(8)]
        out.extend(encode_bg_tile_8x8(sub))
    assert len(out) == 640
    return bytes(out)

def build_english_cyan_hud_bg(orig_4096: bytes, cyan_labels: dict | None = None) -> bytes:
    """
    Translates the dimmed Cyan Battle HUD BG block (Sec 22707..22708, 4096 bytes = 128 BG tiles):
      - Top 3 stance icons (16x16): 追 -> RSH, 静 -> WAIT, 間 -> DIST
      - Bottom 4 action buttons (16x16): ブロー -> MEL, シュート -> SHT, ガード -> GRD, キープ -> KEP
    Preserves exact original button borders, colors, and power meter!
    """
    tiles = [png_util.decode_bg_tile_8x8(orig_4096, t * 32) for t in range(128)]

    btn_font = dict(FONT_3X6)
    btn_font["W"] = ["101","101","101","111","111","101"] # crisp 3px W
    btn_font["I"] = ["1","1","1","1","1","1"]             # crisp 1px I

    def redraw_16x16_box(tl, tr, bl, br, label, fill_c, fg_c, is_btn=False, inner_w=13):
        # Assemble 16x16 from 4 tiles
        g = [list(tiles[tl][y]) + list(tiles[tr][y]) for y in range(8)] + \
            [list(tiles[bl][y]) + list(tiles[br][y]) for y in range(8)]
        # Exact interior wipe preserving 100% of original border & corner bevel pixels:
        #   Stance boxes: y=2,14 -> x=2..inner_w-1; y=3..13 -> x=1..inner_w
        #   Action btns:  y=3,12 -> x=2..inner_w-1; y=4..11 -> x=1..inner_w
        if is_btn:
            for y in range(3, 13):
                x0_w, x1_w = (2, inner_w - 1) if y in (3, 12) else (1, inner_w)
                for x in range(x0_w, x1_w + 1):
                    g[y][x] = fill_c
        else:
            for y in range(2, 15):
                x0_w, x1_w = (2, inner_w - 1) if y in (2, 14) else (1, inner_w)
                for x in range(x0_w, x1_w + 1):
                    g[y][x] = fill_c

        # Draw crisp label centered inside interior (x=1..inner_w)!
        tw = measure(label, btn_font, sp=1)
        x0 = 1 + (inner_w - tw) // 2
        y0 = 5
        draw_on(g, label, btn_font, x0, y0, fg=fg_c, sp=1)

        tiles[tl] = [g[y][:8] for y in range(8)]
        tiles[tr] = [g[y][8:] for y in range(8)]
        tiles[bl] = [g[8 + y][:8] for y in range(8)]
        tiles[br] = [g[8 + y][8:] for y in range(8)]

    # Top 3 Stance icons:
    #   追 (tiles 2,3 / 12,13): fill=2, text=4, inner_w=13 -> RSH
    #   静 (tiles 4,5 / 14,15): fill=9, text=6, inner_w=13 -> WAIT
    #   間 (tiles 6,7 / 16,17): fill=D, text=A, inner_w=14 (box spans x=0..15!) -> DIST
    c_ovr = cyan_labels or {}
    redraw_16x16_box(2,  3,  12, 13, c_ovr.get("rsh", "RSH"),   fill_c=0x2, fg_c=0x4, is_btn=False, inner_w=13)
    redraw_16x16_box(4,  5,  14, 15, c_ovr.get("wait", "WAIT"), fill_c=0x9, fg_c=0x6, is_btn=False, inner_w=13)
    redraw_16x16_box(6,  7,  16, 17, c_ovr.get("dist", "DIST"), fill_c=0xD, fg_c=0xA, is_btn=False, inner_w=14)

    # Bottom 4 Action buttons (13px interior x=1..13):
    #   ブロー   (tiles 19,20 / 33,34): fill=2, text=4 -> MEL
    #   シュート (tiles 21,22 / 35,36): fill=5, text=7 -> SHT
    #   ガード   (tiles 23,24 / 37,38): fill=8, text=A -> GRD
    #   キープ   (tiles 25,26 / 39,40): fill=B, text=D -> KEP
    redraw_16x16_box(19, 20, 33, 34, c_ovr.get("mel", "MEL"), fill_c=0x2, fg_c=0x4, is_btn=True)
    redraw_16x16_box(21, 22, 35, 36, c_ovr.get("sht", "SHT"), fill_c=0x5, fg_c=0x7, is_btn=True)
    redraw_16x16_box(23, 24, 37, 38, c_ovr.get("grd", "GRD"), fill_c=0x8, fg_c=0xA, is_btn=True)
    redraw_16x16_box(25, 26, 39, 40, c_ovr.get("kep", "RST"), fill_c=0xB, fg_c=0xD, is_btn=True)

    out = bytearray()
    for t in tiles:
        out.extend(encode_bg_tile_8x8(t))
    assert len(out) == 4096
    return bytes(out)

def main(cfg=None):
    if cfg is None:
        cfg = get_lang_config("en")
    preview_only = "--preview" in sys.argv
    preview_dir = str(cfg.preview_dir)
    os.makedirs(preview_dir, exist_ok=True)

    move_map = dict(MOVE_CARD_EN)
    cyan_labels = None
    mc_override = cfg.resolve_optional_file(cfg.translation_dir / "move_cards.json")
    if mc_override:
        with open(mc_override, "r", encoding="utf-8") as mf:
            mc_data = json.load(mf)
        for k, v in mc_data.get("cards", {}).items():
            move_map[int(k)] = v
        cyan_labels = mc_data.get("cyan_hud")

    with open(MOVE_CARDS_CATALOG, "r", encoding="utf-8") as jf:
        catalog = json.load(jf)
    assert len(catalog) == len(MOVE_CARD_EN) == 131
    assert [entry["id"] for entry in catalog] == list(range(131)), "Catalog IDs must be exactly 0..130"

    with open(ORIG_TRACK2, "rb") as fo:
        orig_raw = fo.read()

    # 1. Build all 131 Move Name Cards
    en_cards = {}
    orig_cards = {}
    for entry in catalog:
        cid = entry["id"]
        abs_s, in_s = entry["occurrences"][0]
        buf = orig_raw[abs_s*2352 + 16 : abs_s*2352 + 2064] + orig_raw[(abs_s+1)*2352 + 16 : (abs_s+1)*2352 + 2064]
        orig_card = buf[in_s : in_s + 640]
        orig_cards[cid] = orig_card
        en_cards[cid] = build_english_move_card(orig_card, move_map[cid])

    # Export preview of first 36 English Move Name Cards + last 24!
    gray_pal = [
        (0,0,0), (0,0,0), (32,32,32), (48,48,48), (64,64,64), (80,80,80), (96,96,96), (112,112,112),
        (128,128,128), (144,144,144), (160,160,160), (176,176,176), (192,192,192), (208,208,208), (200,200,200), (255,255,255)
    ]
    sample_ids = list(range(20)) + [37, 66, 67, 68, 102, 103, 110, 111, 116, 121]
    cols = 2
    rows = (len(sample_ids) + 1) // 2
    img = [bytearray(cols * 84) for _ in range(rows * 20)]
    for i, cid in enumerate(sample_ids):
        bx = (i % cols) * 84 + 2
        by = (i // cols) * 20 + 2
        card = en_cards[cid]
        for t in range(20):
            tile = png_util.decode_bg_tile_8x8(card, t * 32)
            for y in range(8):
                for x in range(8):
                    img[by + (t // 10) * 8 + y][bx + (t % 10) * 8 + x] = tile[y][x]
    png_util.write_png_indexed(os.path.join(preview_dir, "move_cards_en_sample.png"), cols * 84, rows * 20, img, gray_pal)

    # 2. Build Cyan Battle HUD BG block (4096 bytes)
    orig_cyan = orig_raw[22707*2352 + 16 : 22707*2352 + 2064] + orig_raw[22708*2352 + 16 : 22708*2352 + 2064]
    en_cyan = build_english_cyan_hud_bg(orig_cyan, cyan_labels=cyan_labels)
    # Render preview of Cyan HUD BG bar assembled!
    cyan_pal = [
        (0,0,0), (0,0,36), (0,36,72), (0,109,182), (36,160,180),
        (0,36,72), (0,109,182), (36,160,180), (0,36,72), (0,109,182),
        (36,160,180), (0,36,72), (0,109,182), (36,160,180), (145,0,0), (255,255,255)
    ]
    png_util.render_bg_sheet(en_cyan[:48*32], os.path.join(preview_dir, "cyan_hud_en.png"), cols=16, palette=cyan_pal)
    print("Generated move_cards_en_sample.png and cyan_hud_en.png previews!")

    if preview_only:
        return

    # Patch ALL 685 Move Name Card occurrences AND ALL 22 Cyan HUD BG blocks into target_track2!
    # Collect all sector modifications in a dict[sec_idx] -> bytearray(2048) to write each sector ONCE with valid EDC!
    touched_sectors = {}
    with open(cfg.target_track2, "r+b") as f:
        def get_sec(s_idx):
            if s_idx not in touched_sectors:
                touched_sectors[s_idx] = bytearray(cd_mode1.read_user_sector(f, s_idx))
            return touched_sectors[s_idx]

        def read_span(abs_s, in_s, length):
            pos = 0
            chunks = []
            while pos < length:
                s = abs_s + (in_s + pos) // 2048
                o = (in_s + pos) % 2048
                take = min(2048 - o, length - pos)
                buf = get_sec(s)
                chunks.append(buf[o : o + take])
                pos += take
            return bytes().join(chunks)

        def write_span(abs_s, in_s, payload):
            pos = 0
            while pos < len(payload):
                s = abs_s + (in_s + pos) // 2048
                o = (in_s + pos) % 2048
                take = min(2048 - o, len(payload) - pos)
                buf = get_sec(s)
                buf[o : o + take] = payload[pos : pos + take]
                pos += take

        # Patch all 685 Move Name Cards!
        total_cards = 0
        for entry in catalog:
            cid = entry["id"]
            card_bytes = en_cards[cid]
            orig_card = orig_cards[cid]
            for abs_s, in_s in entry["occurrences"]:
                cur_bytes = read_span(abs_s, in_s, 640)
                if cur_bytes != orig_card:
                    print(f"ERROR: Sector {abs_s} offset {in_s}: existing bytes do not match original move card {cid}!", file=sys.stderr)
                    raise AssertionError(f"Sector {abs_s} offset {in_s}: existing bytes do not match original move card {cid}!")
                write_span(abs_s, in_s, card_bytes)
                total_cards += 1

        # Patch all 22 Cyan HUD BG blocks!
        for c_sec in CYAN_HUD_SECS:
            cur_cyan = read_span(c_sec, 0, 4096)
            if cur_cyan != orig_cyan:
                print(f"ERROR: Sector {c_sec} does not match original Cyan HUD block 22707!", file=sys.stderr)
                raise AssertionError(f"Sector {c_sec} does not match original Cyan HUD block 22707!")
            write_span(c_sec, 0, en_cyan)

        # Write back all touched sectors with recalculated Mode 1 EDC!
        for s_idx in sorted(touched_sectors.keys()):
            cd_mode1.write_user_sector(f, s_idx, bytes(touched_sectors[s_idx]))

    print(f"Patched ALL {total_cards} Move Name Card occurrences (131 unique moves) + {len(CYAN_HUD_SECS)} Cyan HUD BG blocks across {len(touched_sectors)} sectors with valid Mode 1 EDC!")

if __name__ == "__main__":
    main()
