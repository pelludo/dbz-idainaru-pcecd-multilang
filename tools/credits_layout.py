#!/usr/bin/env python3
"""
credits_layout.py - Declarative End Credits (Sector 32085 & 32089..32092) layout engine.

Replaces the cramped 1:1 kanji-slot mapping with:
  - Full Option A (Initial. Surname) romaji names & full role titles (zero truncations)
  - In-place 16x16 -> 32x16 sprite expansion (ATTR $0080 -> $0180, even VRAM cell enforced)
  - Contiguous X coordinates (closing all mid-word kanji spacing gaps)
  - Fixes for the 4 original display bugs ($6205/$6224, $6287, $6334, $64B5)
  - Overflow string/sub-list packing into Sector 32092 free space ($9D75..$9FFF)
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import font_8x16

# ---------------------------------------------------------------------------
# Hardware & Module Constants (End Credits: Sectors 32085..32092)
# ---------------------------------------------------------------------------
SEC_STRINGS = 32085          # $6000..$67FF
STR_PTR_TABLE_ADDR = 0x608C  # 23 x 16-bit string pointers
STR_POOL_START = 0x60BA      # Start of string pool in Sector 32085
STR_POOL_END = 0x6639        # Code starts at $6639 (1407 B pool: $60BA..$6638)

SEC_META_START = 32089       # $8000..$97FF (Sectors 32089..32091)
META_PTR_TABLE_ADDR = 0x806D # 27 x 16-bit metasprite pointers

SEC_CODE_OVERFLOW = 32092    # $9800..$9FFF
OVERFLOW_START = 0x9D75      # 651 free 0xFF bytes ($9D75..$9FFF)
OVERFLOW_END = 0xA000

MAX_VRAM_CELLS = 128         # $608B = 0x80 cells ($4000..$5FFF)
MAX_SUBLIST_SPRITES = 31     # $51BA: AND #$1F
SCREEN_X_MIN = -96
SCREEN_X_MAX = 160
MAX_SCANLINE_PX = 256


@dataclass(frozen=True)
class CreditItem:
    """One logical text run (role label or person name) on a credit card."""
    sub: int          # Sub-list index within the metasprite object
    y: int            # Y coordinate
    x: int            # Starting X coordinate
    en: str           # English text (and shared romaji names)
    fr: Optional[str] = None  # French override (defaults to en)
    max_px: Optional[int] = None  # Optional explicit right-edge/width cap


@dataclass(frozen=True)
class CardSpec:
    """Declarative specification for one non-empty End Credits card."""
    card_idx: int     # Index in $608C pointer table (and $806D metasprite table)
    str_addr: int     # Original string address in Sector 32085
    items: Tuple[CreditItem, ...]
    # Optional shared items: list of (sub, y, x, source_item_index)
    shared_refs: Tuple[Tuple[int, int, int, int], ...] = ()


# ---------------------------------------------------------------------------
# All 20 Non-Empty End Credits Cards (Option A: Initial. Surname)
# ---------------------------------------------------------------------------
CARD_SPECS: Tuple[CardSpec, ...] = (
    # Card 0..2 -> Obj 1 ($60BA): Goku, Gohan, Goten / M. Nozawa
    CardSpec(1, 0x60BA, (
        CreditItem(0, 16, -24, "Goku"),
        CreditItem(0, 48, -24, "Gohan"),
        CreditItem(0, 48,  48, "M. Nozawa"),
        CreditItem(0, 80, -24, "Goten"),
    )),

    # Card 3 -> Obj 2 ($60D5): Voice Cast Part 1
    CardSpec(3, 0x60D5, (
        CreditItem(0, -16, -80, "Piccolo"),
        CreditItem(0, -16,  48, "T. Furukawa"),
        CreditItem(0,   0, -80, "Piccolo Daimao"),
        CreditItem(0,   0,  48, "T. Aono"),
        CreditItem(0,  16, -80, "Kuririn"),
        CreditItem(0,  16,  48, "M. Tanaka"),
        CreditItem(1,  32, -80, "Bulma"),
        CreditItem(1,  32,  48, "H. Tsuru"),
        CreditItem(1,  48, -80, "Yamcha"),
        CreditItem(1,  48,  48, "T. Furuya"),
        CreditItem(1,  64, -80, "Tenshinhan"),
        CreditItem(1,  64,  48, "H. Suzuoki"),
        CreditItem(2,  80, -80, "Chi-Chi"),
        CreditItem(2,  80,  48, "N. Watanabe"),
        CreditItem(2,  96, -80, "Mr. Satan"),
        CreditItem(2,  96,  48, "D. Gori"),
    )),

    # Card 4 -> Obj 3 ($6152): Voice Cast Part 2
    CardSpec(4, 0x6152, (
        CreditItem(0, -32, -64, "Kamesennin"),
        CreditItem(0, -32,  40, "K. Miyauchi"),
        CreditItem(0, -16, -64, "Trunks"),
        CreditItem(0, -16,  40, "T. Kusao"),
        CreditItem(0,   0, -64, "Vegeta"),
        CreditItem(0,   0,  40, "R. Horikawa"),
        CreditItem(1,  16, -64, "Videl"),
        CreditItem(1,  16,  40, "Y. Minaguchi"),
        CreditItem(1,  32, -64, "Cell"),
        CreditItem(1,  32,  40, "N. Wakamoto"),
        CreditItem(1,  48, -64, "Freeza"),
        CreditItem(1,  48,  40, "R. Nakao"),
        CreditItem(2,  64, -64, "Tao Pai Pai"),
        CreditItem(2,  64,  40, "Y. Kishino"),
        CreditItem(2,  80, -64, "Android 16", fr="C-16"),
        CreditItem(2,  80,  40, "H. Midorikawa"),
        CreditItem(2,  96, -64, "Narrator", fr="Narrateur"),
        CreditItem(2,  96,  40, "J. Yanami"),
    )),

    # Card 5 -> Obj 4 ($61DB): Producer
    CardSpec(5, 0x61DB, (
        CreditItem(0, 16, -56, "Producer", fr="Producteur"),
        CreditItem(0, 64, -64, "M. Asanuma"),
    )),

    # Card 6 -> Obj 5 ($61F0): Director
    CardSpec(6, 0x61F0, (
        CreditItem(0, 16, 60, "Director", fr="Réalisateur"),
        CreditItem(0, 64, 56, "T. Komine"),
    )),

    # Card 7 -> Obj 6 ($6205): Game System Design
    CardSpec(7, 0x6205, (
        CreditItem(0, 16, -64, "Game System Design", fr="Système de Jeu"),
        CreditItem(0, 64, -28, "N. Suzuki"),
    )),

    # Card 8 -> Obj 7 ($6224): Program
    CardSpec(8, 0x6224, (
        CreditItem(0, -16, -4, "Program", fr="Programme"),
        CreditItem(0,  32, -80, "K. Shimizu"),
        CreditItem(0,  64,  56, "J. Kawai"),
        CreditItem(0,  96, -80, "N. Suzuki"),
    )),

    # Card 9 -> Obj 8 ($6247): Chief Graphic
    CardSpec(9, 0x6247, (
        CreditItem(0, 16, -20, "Chief Graphic", fr="Chef Graphismes"),
        CreditItem(0, 64, -12, "M. Ikeshita"),
    )),

    # Card 10 -> Obj 9 ($6262): Game Graphic
    CardSpec(10, 0x6262, (
        CreditItem(0, 16, -16, "Game Graphic", fr="Graphismes Jeu"),
        CreditItem(0, 48, -28, "Y. Nakakawauchi"),
        CreditItem(0, 96,  -4, "T. Uchibori"),
    )),

    # Card 11 -> Obj 10 ($6287): Visual Graphic 1 (fixes K. Sasaki & N. Isshiki)
    CardSpec(11, 0x6287, (
        CreditItem(0, -32, -24, "Visual Graphic", fr="Graphismes Visuels"),
        CreditItem(0,  16, -40, "T. Araki"),
        CreditItem(0,  48,  32, "K. Sasaki"),
        CreditItem(0,  80, -56, "M. Sahara"),
        CreditItem(0, 112,  32, "N. Isshiki"),
    )),

    # Card 12 -> Obj 11 ($62C2): Visual Graphic 2 (fixes M. Ezaki)
    CardSpec(12, 0x62C2, (
        CreditItem(0, -40, -52, "Visual Graphic", fr="Graphismes Visuels"),
        CreditItem(0,  76, -60, "T. Aihara"),
        CreditItem(0,  96, -60, "M. Uno"),
        CreditItem(0, 116, -60, "Y. Tamane"),
        CreditItem(0, 136, -60, "K. Funazaki"),
        CreditItem(0,  76,  44, "T. Serizawa"),
        CreditItem(0,  96,  44, "M. Ezaki"),
    )),

    # Card 13 -> Obj 12 ($6307): PSG Sound
    CardSpec(13, 0x6307, (
        CreditItem(0, 40, -56, "PSG Sound", fr="Son PSG"),
        CreditItem(0, 40,  40, "K. Shimamura"),
    )),

    # Card 15 -> Obj 14 ($631B): Script / Dir.
    CardSpec(15, 0x631B, (
        CreditItem(0,  0, -52, "Script", fr="Scénario"),
        CreditItem(0,  0,  44, "T. Koyama"),
        CreditItem(0, 64, -52, "Dir.", fr="Réa."),
        CreditItem(0, 64,  44, "Y. Ueda"),
    )),

    # Card 16 -> Obj 15 ($6334): Audio Director / Anim Dir / Art Dir (fixes Audio Di bug)
    CardSpec(16, 0x6334, (
        CreditItem(0, -16, -80, "Audio Director", fr="Dir. Audio"),
        CreditItem(0, -16,  40, "D. Nishio"),
        CreditItem(0,  16, -80, "Anim. Dir.", fr="Dir. Anim."),
        CreditItem(0,  16,  40, "N. Shida"),
        CreditItem(1,  48, -80, "Art Dir.", fr="Dir. Art."),
        CreditItem(1,  48,  40, "T. Yoshida"),
        CreditItem(1,  80, -80, "Key Anim.", fr="Anim. Clé"),
        CreditItem(1,  80,  40, "N. Shida"),
        CreditItem(2,  96,  40, "T. Ide"),
        CreditItem(2, 112,  40, "H. Inaba"),
    )),

    # Card 17 -> Obj 16 ($6389): Sound / Production Staff
    CardSpec(17, 0x6389, (
        CreditItem(0, -16, -52, "Rec.", fr="Enr."),
        CreditItem(0, -16,  44, "K. Ninomiya"),
        CreditItem(0,   0, -52, "Rec. Asst.", fr="Asst. Enr."),
        CreditItem(0,   0,  44, "T. Kato"),
        CreditItem(0,  16, -52, "Sound FX", fr="Effets"),
        CreditItem(0,  16,  44, "H. Arai"),
        CreditItem(1,  32, -52, "Music Sel.", fr="Musique"),
        CreditItem(1,  32,  44, "H. Shibue"),
        CreditItem(1,  48, -52, "Log", fr="Script"),
        CreditItem(1,  48,  44, "M. Ogawa"),
        CreditItem(1,  64, -52, "Asst. Dir.", fr="Asst. Réa."),
        CreditItem(1,  64,  44, "E. Kadota"),
        CreditItem(2,  80, -52, "Prod. Mgr.", fr="Dir. Prod."),
        CreditItem(2,  80,  44, "K. Fujioka"),
        CreditItem(2,  96, -52, "Producer", fr="Producteur"),
        CreditItem(2,  96,  44, "Y. Suenaga"),
    )),

    # Card 18 -> Obj 17 ($63FE): Animators (2 columns)
    CardSpec(18, 0x63FE, (
        CreditItem(0, -48, -96, "Anim."),
        CreditItem(0, -48, -48, "T. Tanifuji"),
        CreditItem(0, -32, -48, "H. Shirakami"),
        CreditItem(0, -16, -48, "K. Ishiwata"),
        CreditItem(0,   0, -48, "Y. Enatsu"),
        CreditItem(1,  16, -48, "A. Kurata"),
        CreditItem(1,  32, -48, "H. Ojima"),
        CreditItem(1,  48, -48, "H. Kokubo"),
        CreditItem(1,  64, -48, "K. Inoue"),
        CreditItem(1,  80, -48, "M. Yamashita"),
        CreditItem(1,  96, -48, "S. Furukawa"),
        CreditItem(1, 112, -48, "R. Omiya"),
        CreditItem(1, 128, -48, "M. Nishiwaki"),
        CreditItem(2, -48,  56, "H. Kataoka"),
        CreditItem(2, -32,  56, "M. Tachibana"),
        CreditItem(2, -16,  56, "M. Chiba"),
        CreditItem(2,   0,  56, "C. Matsuda"),
        CreditItem(2,  16,  56, "C. Kusunoki"),
        CreditItem(3,  32,  56, "C. Uesugi"),
        CreditItem(3,  48,  56, "T. Akama"),
        CreditItem(3,  64,  56, "S. Adachi"),
        CreditItem(3,  80,  56, "M. Nagano"),
        CreditItem(3,  96,  56, "K. Ogimori"),
    )),

    # Card 19 -> Obj 18 ($64B5): Theme Song & Music (fixes Music bug + line breaks)
    CardSpec(19, 0x64B5, (
        CreditItem(0, -44, -64, "Theme", fr="Thème"),
        CreditItem(0, -16, -52, '"CHA-LA HEAD-CHA-LA"'),
        CreditItem(0,  12, -64, "Lyrics", fr="Paroles"),
        CreditItem(0,  12,   4, "Y. Mori"),
        CreditItem(1,  28, -64, "Music", fr="Musique"),
        CreditItem(1,  28,   4, "C. Kiyooka"),
        CreditItem(1,  44, -64, "Arr."),
        CreditItem(1,  44,   4, "K. Yamamoto"),
        CreditItem(1,  60, -64, "Vocals", fr="Chant"),
        CreditItem(1,  60,   4, "H. Kageyama"),
        CreditItem(2,  80, -40, "(Nippon Columbia)"),
        CreditItem(2, 116, -64, "Music", fr="Musique"),
        CreditItem(2, 116,   4, "Z Sound Project"),
    )),

    # Card 20 -> Obj 19 ($6548): Publicity Design
    CardSpec(20, 0x6548, (
        CreditItem(0, 32, -32, "Publicity Design", fr="Design Publicité"),
        CreditItem(0, 52, -20, "Creative NOAH"),
    )),

    # Card 21 -> Obj 20 ($6577): Shonen Jump & Monthly V-Jump (3 columns)
    CardSpec(21, 0x6577, (
        CreditItem(0, -48, -96, "Shonen Jump"),
        CreditItem(0, -28, -96, "N. Horie"),
        CreditItem(0, -12, -96, "F. Takeda"),
        CreditItem(0,   4, -96, "M. Machida"),
        CreditItem(0,   0,   0, "Monthly V-Jump"),
        CreditItem(1,  20,   0, "K. Torishima"),
        CreditItem(1,  36,   0, "T. Takahashi"),
        CreditItem(1,  52,   0, "K. Okamoto"),
        CreditItem(2,  80, -24, "T. Matsumoto"),
        CreditItem(2,  96, -32, "N. Akamatsu"),
        CreditItem(3, 112, -16, "Y. Seino"),
        CreditItem(3,  96,  64, "Y. Miyakawa"),
        CreditItem(3, 112,  64, "H. Watanabe"),
        CreditItem(4,  76,  72, "H. Hayashi"),
        CreditItem(4, 128,  64, "Y. Tanaka"),
        CreditItem(4, 144,  48, "Dragon Suzuki"),
        CreditItem(5,  64, -96, "K. Morishita"),
        CreditItem(5, 128, -96, "H. Takeda"),
        CreditItem(5, 144, -96, "S. Hiruta"),
        # Shared "Edit." / "Réd." item (index 19)
        CreditItem(1, -48,  12, "Edit.", fr="Réd."),
    ), shared_refs=(
        (1, 0, 112, 19),
    )),

    # Card 22 -> Obj 21 ($6624): By BANDAI CO., LTD.
    CardSpec(22, 0x6624, (
        CreditItem(0, 16, -16, "By", fr="Par"),
        CreditItem(0, 48, -64, "BANDAI CO., LTD."),
    )),
)


def _split_item_into_sprites(text: str, start_cell: int) -> Tuple[str, List[Tuple[int, int, int]]]:
    """
    Allocate VRAM cells for `text`, returning (padded_str, [(offset_px, cell_idx, width_px), ...]).
    Uses 32x16 sprites (4 chars, 32px) with even cell_idx enforced, plus trailing 16x16 (2 chars) if needed.
    """
    # Pad text to even length
    s = text if len(text) % 2 == 0 else text + " "
    cell = start_cell
    out_chars = []
    sprites: List[Tuple[int, int, int]] = []
    pos = 0
    offset_px = 0

    while pos < len(s):
        rem = len(s) - pos
        if rem >= 4:
            if cell % 2 != 0:
                out_chars.append("  ")
                cell += 1
            chunk = s[pos : pos + 4]
            out_chars.append(chunk)
            sprites.append((offset_px, cell, 32))
            cell += 2
            pos += 4
            offset_px += 32
        else:
            chunk = s[pos : pos + 2]
            out_chars.append(chunk)
            sprites.append((offset_px, cell, 16))
            cell += 1
            pos += 2
            offset_px += 16

    return "".join(out_chars), sprites


def build_credits_payload(lang: str = "en", fr_overrides: Optional[Dict[str, str]] = None) -> dict:
    """
    Build all 20 End Credits card strings and metasprite sub-list entries for `lang`.
    Validates every hardware/layout invariant and returns a dict with:
      - card_strings: {card_idx: (orig_str_addr, encoded_bytes)}
      - sublists: {card_idx: {sub_idx: [(y, x, pat, attr), ...]}}
    """
    card_strings: Dict[int, Tuple[int, bytes]] = {}
    sublists: Dict[int, Dict[int, List[Tuple[int, int, int, int]]]] = {}

    for spec in CARD_SPECS:
        cell = 0
        str_parts: List[str] = []
        item_sprites: List[List[Tuple[int, int, int, int]]] = []  # per item: (y, x, cell, w)
        subs: Dict[int, List[Tuple[int, int, int, int]]] = {}

        for item in spec.items:
            raw_txt = (item.fr or item.en) if lang == "fr" else item.en
            if fr_overrides and lang != "en" and item.en in fr_overrides:
                raw_txt = fr_overrides[item.en]

            chunk_str, spr_list = _split_item_into_sprites(raw_txt, cell)
            str_parts.append(chunk_str)
            cell += len(chunk_str) // 2

            entries = []
            for off_px, c_idx, w in spr_list:
                x = item.x + off_px
                pat = 0x0200 + 2 * c_idx
                attr = 0x0180 if w == 32 else 0x0080
                if w == 32:
                    assert c_idx % 2 == 0, f"Card {spec.card_idx}: 32x16 sprite at odd cell {c_idx}"
                assert SCREEN_X_MIN <= x and (x + w) <= SCREEN_X_MAX, (
                    f"Card {spec.card_idx} '{raw_txt}': X=[{x}..{x+w}] out of [{SCREEN_X_MIN}..{SCREEN_X_MAX}]"
                )
                entries.append((item.y, x, pat, attr))
            item_sprites.append(entries)
            subs.setdefault(item.sub, []).extend(entries)

        for sub_idx, y, x_base, src_idx in spec.shared_refs:
            src_entries = item_sprites[src_idx]
            x0 = src_entries[0][1]
            for _, sx, pat, attr in src_entries:
                w = 32 if (attr & 0x0100) else 16
                nx = x_base + (sx - x0)
                assert SCREEN_X_MIN <= nx and (nx + w) <= SCREEN_X_MAX, (
                    f"Card {spec.card_idx} shared ref: X=[{nx}..{nx+w}] out of bounds"
                )
                subs.setdefault(sub_idx, []).append((y, nx, pat, attr))

        full_str = "".join(str_parts)
        assert cell <= MAX_VRAM_CELLS, f"Card {spec.card_idx} uses {cell} > {MAX_VRAM_CELLS} VRAM cells"
        assert len(full_str) <= 256, f"Card {spec.card_idx} string length {len(full_str)} > 256"

        # Validate no X-overlap and <= 256 px on every active scanline [y, y+16)
        all_spr = [s for lst in subs.values() for s in lst]
        all_ys = sorted({y for y, _, _, _ in all_spr})
        for scan_y in all_ys:
            active = []
            for y, x, pat, attr in all_spr:
                if y <= scan_y < y + 16:
                    w = 32 if (attr & 0x0100) else 16
                    active.append((x, x + w, y))
            active.sort()
            total_px = sum(x1 - x0 for x0, x1, _ in active)
            assert total_px <= MAX_SCANLINE_PX, (
                f"Card {spec.card_idx} Y={scan_y}: {total_px}px > {MAX_SCANLINE_PX}px"
            )
            for i in range(len(active) - 1):
                ax0, ax1, ay = active[i]
                bx0, bx1, by = active[i + 1]
                assert ax1 <= bx0, (
                    f"Card {spec.card_idx} overlap near Y={scan_y}: [{ax0}..{ax1}] (Y={ay}) vs [{bx0}..{bx1}] (Y={by})"
                )

        enc = font_8x16.encode_8x16(full_str, len(full_str), strict=True, lang=lang)
        card_strings[spec.card_idx] = (spec.str_addr, enc)
        sublists[spec.card_idx] = subs

    return {"card_strings": card_strings, "sublists": sublists}


def patch_end_credits(patcher, lang: str = "en", fr_overrides: Optional[Dict[str, str]] = None) -> None:
    """
    Patch Sector 32085 (strings & $608C pointer table), Sectors 32089..32091 (metasprite
    entries), and Sector 32092 ($9D75..$9FFF overflow) in `patcher`.
    """
    payload = build_credits_payload(lang=lang, fr_overrides=fr_overrides)

    # Read original Sectors 32085 ($6000..$67FF) and 32089..32091 ($8000..$97FF)
    sec_str = bytearray(patcher.get_sector(SEC_STRINGS))
    meta_buf = bytearray()
    for s in range(SEC_META_START, SEC_META_START + 3):
        meta_buf.extend(patcher.get_sector(s))
    sec_ovf = bytearray(patcher.get_sector(SEC_CODE_OVERFLOW))

    # 1. Pack strings into $60BA..$6638 (1407 B), overflowing into $9D75..$9FFF (651 B)
    pool_cursor = STR_POOL_START
    ovf_cursor = OVERFLOW_START
    # Clear old string pool with 0x00
    for a in range(STR_POOL_START, STR_POOL_END):
        sec_str[a - 0x6000] = 0x00

    # Card 0, 1, 2 share Card 1's string ($60BA)
    str_addr_by_card: Dict[int, int] = {}
    for card_idx, (_, enc) in payload["card_strings"].items():
        need = len(enc) + 1  # null-terminated
        if pool_cursor + need <= STR_POOL_END:
            addr = pool_cursor
            off = addr - 0x6000
            sec_str[off : off + len(enc)] = enc
            sec_str[off + len(enc)] = 0x00
            pool_cursor += need
        else:
            assert ovf_cursor + need <= OVERFLOW_END, (
                f"End Credits string overflow exceeded $9FFF (need {need} B at ${ovf_cursor:04X})"
            )
            addr = ovf_cursor
            off = addr - 0x9800
            sec_ovf[off : off + len(enc)] = enc
            sec_ovf[off + len(enc)] = 0x00
            ovf_cursor += need
        str_addr_by_card[card_idx] = addr

    # Update $608C..$60B9 pointer table (cards 0,1,2 -> card 1's addr)
    for c_idx in range(23):
        target_idx = 1 if c_idx in (0, 1, 2) else c_idx
        if target_idx in str_addr_by_card:
            addr = str_addr_by_card[target_idx]
            p_off = (STR_PTR_TABLE_ADDR - 0x6000) + c_idx * 2
            struct.pack_into("<H", sec_str, p_off, addr)

    # 2. Patch metasprite sub-lists in $8000..$97FF (repack within Obj if sum<=orig, else relocate enlarged sub to $9D75+)
    relocated_count = 0
    for card_idx, subs in payload["sublists"].items():
        obj_idx = 1 if card_idx == 1 else card_idx - 1
        obj_addr = struct.unpack_from("<H", meta_buf, (META_PTR_TABLE_ADDR - 0x8000) + obj_idx * 2)[0]
        p0 = struct.unpack_from("<H", meta_buf, obj_addr - 0x8000 + 4)[0]
        m = (p0 - (obj_addr + 4)) // 2

        sub_meta = []
        for sub_idx in range(m):
            pj = struct.unpack_from("<H", meta_buf, obj_addr - 0x8000 + 4 + sub_idx * 2)[0]
            sj = struct.unpack_from("<H", meta_buf, pj - 0x8000)[0]
            orig_cb = meta_buf[sj - 0x8000]
            sub_meta.append((pj, sj, orig_cb & 0x1F, orig_cb & 0xE0))

        total_orig = sum(c for _, _, c, _ in sub_meta)
        total_new = sum(len(subs.get(j, [])) for j in range(m))

        if total_new <= total_orig and all(len(subs.get(j, [])) <= MAX_SUBLIST_SPRITES for j in range(m)):
            # Repack all m sub-lists contiguously starting at sub_meta[0]'s address!
            cursor = sub_meta[0][1]
            for sub_idx, (pj, _, _, flags) in enumerate(sub_meta):
                new_entries = subs.get(sub_idx, [])
                new_cnt = len(new_entries)
                struct.pack_into("<H", meta_buf, pj - 0x8000, cursor)
                meta_buf[cursor - 0x8000] = flags | new_cnt
                for k, (y, x, pat, attr) in enumerate(new_entries):
                    struct.pack_into("<hhHH", meta_buf, cursor - 0x8000 + 1 + k * 8, y, x, pat, attr)
                cursor += 1 + new_cnt * 8
        else:
            for sub_idx, (pj, sj, orig_cnt, flags) in enumerate(sub_meta):
                new_entries = subs.get(sub_idx, [])
                new_cnt = len(new_entries)
                assert new_cnt <= MAX_SUBLIST_SPRITES, (
                    f"Card {card_idx} sub{sub_idx}: {new_cnt} sprites > {MAX_SUBLIST_SPRITES}"
                )
                if new_cnt <= orig_cnt:
                    meta_buf[sj - 0x8000] = flags | new_cnt
                    for k, (y, x, pat, attr) in enumerate(new_entries):
                        struct.pack_into("<hhHH", meta_buf, sj - 0x8000 + 1 + k * 8, y, x, pat, attr)
                else:
                    need = 1 + new_cnt * 8
                    assert ovf_cursor + need <= OVERFLOW_END, (
                        f"End Credits sprite overflow exceeded $9FFF (need {need} B at ${ovf_cursor:04X})"
                    )
                    new_sj = ovf_cursor
                    ovf_off = new_sj - 0x9800
                    sec_ovf[ovf_off] = flags | new_cnt
                    for k, (y, x, pat, attr) in enumerate(new_entries):
                        struct.pack_into("<hhHH", sec_ovf, ovf_off + 1 + k * 8, y, x, pat, attr)
                    ovf_cursor += need
                    struct.pack_into("<H", meta_buf, pj - 0x8000, new_sj)
                    relocated_count += 1

    # Write modified sectors back through SectorPatcher
    patcher.write_sector(SEC_STRINGS, bytes(sec_str), "End Credits 8x16 strings & pointers")
    for idx, s in enumerate(range(SEC_META_START, SEC_META_START + 3)):
        patcher.write_sector(s, bytes(meta_buf[idx * 2048 : (idx + 1) * 2048]), f"End Credits sprites part {idx+1}")
    if ovf_cursor > OVERFLOW_START:
        ovf_len = ovf_cursor - OVERFLOW_START
        patcher.patch(
            SEC_CODE_OVERFLOW,
            OVERFLOW_START - 0x9800,
            bytes([0xFF] * ovf_len),
            bytes(sec_ovf[OVERFLOW_START - 0x9800 : ovf_cursor - 0x9800]),
            "End Credits overflow ($9D75..$9FFF)",
        )

    used_ovf = ovf_cursor - OVERFLOW_START
    print(
        f"Patched all 20 End Credits cards ({lang.upper()}): "
        f"pool={pool_cursor - STR_POOL_START}/1407 B, "
        f"overflow={used_ovf}/651 B, relocated_subs={relocated_count}."
    )
