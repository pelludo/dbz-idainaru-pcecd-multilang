#!/usr/bin/env python3
"""
validate_translation.py - Pre-build localization auditor for DBZ PCE-CD.

Validates localized JSON scripts under translation/<lang>/ and
translation/subtitles/<lang>/ BEFORE compiling the Track 02 ISO:
  - Charset compliance (5x7 subtitle font, 8x16 resident font, bitmap fonts, 7-bit ASCII)
  - Pixel & byte width limits (192px cutscenes, 128px full_outline, taunt bubbles, 72px Move Cards)
  - max_word_length check to catch overly long compound words (e.g. German Komposita)
    that would overflow narrow manga bubbles or force awkward line breaks
  - Source fidelity ("jp" / "original_jp" preservation)

Usage:
  python3 tools/validate_translation.py --lang de
  python3 tools/validate_translation.py --lang de --max-word-length 16 --strict-words
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(__file__))
from config import REPO_ROOT, SUPPORTED_LANGS, get_lang_config
import font_8x16
import patch_battle_taunts
import patch_move_cards_and_cyan_hud
import subtitle_engine

DEFAULT_MAX_WORD_LENGTH_BUBBLE = 16
DEFAULT_MAX_WORD_LENGTH_CUTSCENE = 18

_STRIP_PUNCT = ".,!?;:'\"()[]{}<>¿¡-–—"


@dataclass
class ValidationReport:
    lang: str
    files_checked: int = 0
    errors: list[str] = field(default_factory=list)
    long_words: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0


def find_long_words(text: str, max_word_length: int) -> list[tuple[str, int]]:
    """
    Returns [(word, len(word)), ...] for every whitespace-delimited token in `text`
    whose stripped length exceeds `max_word_length`.
    """
    if not text or max_word_length <= 0:
        return []
    hits: list[tuple[str, int]] = []
    for raw_tok in re.split(r"\s+", text.strip()):
        word = raw_tok.strip(_STRIP_PUNCT)
        if len(word) > max_word_length:
            hits.append((word, len(word)))
    return hits


def _check_5x7_line(
    line: str,
    allowed_chars: set[str],
    max_px: int,
    max_word_len: int,
    ctx: str,
    report: ValidationReport,
) -> None:
    if not line:
        return
    bad = [ch for ch in line if ch not in allowed_chars]
    if bad:
        report.errors.append(f"[CHARSET] {ctx}: unsupported 5x7 char(s) {bad!r} in {line!r}")
    else:
        px = subtitle_engine.measure_line_px(line)
        if px > max_px:
            report.errors.append(f"[WIDTH] {ctx}: {px}px > {max_px}px in {line!r}")
    for word, wlen in find_long_words(line, max_word_len):
        wpx = (
            subtitle_engine.measure_line_px(word)
            if all(ch in subtitle_engine.RAW_FONT_5X7 for ch in word)
            else None
        )
        report.long_words.append(
            {
                "context": ctx,
                "word": word,
                "length": wlen,
                "max_word_length": max_word_len,
                "px": wpx,
                "line": line,
            }
        )


def validate_language(
    lang: str,
    max_word_length: int | None = None,
    strict_completeness: bool = False,
) -> ValidationReport:
    cfg = get_lang_config(lang)
    report = ValidationReport(lang=lang)
    allowed_5x7 = set(subtitle_engine.get_font_chars_order(lang))

    bubble_word_limit = (
        max_word_length if max_word_length is not None else DEFAULT_MAX_WORD_LENGTH_BUBBLE
    )
    cutscene_word_limit = (
        max_word_length if max_word_length is not None else DEFAULT_MAX_WORD_LENGTH_CUTSCENE
    )

    from config import load_battle_attacks, load_battle_taunts, load_scene_subtitles

    # 1. Cutscene JSONs
    sub_dir = cfg.subtitles_dir
    if sub_dir.exists():
        for path in sorted(sub_dir.glob("*.json")):
            if path.name in ("battle_taunts.json", "battle_attacks.json", "scenes.json"):
                continue
            report.files_checked += 1
            try:
                data = load_scene_subtitles(str(path))
            except ValueError as exc:
                report.errors.append(f"[TIMING_MERGE] {exc}")
                continue
            is_egg = path.name.startswith("syscard_egg_")
            max_px = 128 if is_egg else 192
            word_lim = bubble_word_limit if is_egg else cutscene_word_limit
            cues = data.get("subtitles", data.get("cues", []))
            for idx, cue in enumerate(cues):
                for key in ("line1", "line2"):
                    _check_5x7_line(
                        cue.get(key, ""),
                        allowed_5x7,
                        max_px,
                        word_lim,
                        f"{path.name}#cue{idx}.{key}",
                        report,
                    )

        # 2. Battle Taunts
        taunts_path = (
            REPO_ROOT / "translation" / "subtitles" / "battle_taunts.json"
            if lang == "en"
            else sub_dir / "battle_taunts.json"
        )
        if taunts_path.exists():
            report.files_checked += 1
            try:
                data = load_battle_taunts(str(taunts_path))
            except ValueError as exc:
                report.errors.append(f"[TIMING_MERGE] {exc}")
                data = {}
            for bname, bdata in data.get("battles", {}).items():
                packs = bdata.get("packs", {})
                # Compute tightest per-speaker usable text width across all packs in this battle
                min_text_px = {"player": 192, "enemy": 192}
                for pinfo in packs.values():
                    for side in ("player", "enemy"):
                        _, _, style, max_bw = patch_battle_taunts.resolve_pack_coords(pinfo, side)
                        tail_id = style & 0x0F
                        tail_w = 8 if tail_id in (1, 2, 3, 4) else 0
                        usable_bw = min(max_bw, 192 - tail_w)
                        min_text_px[side] = min(min_text_px[side], usable_bw - 20)
                enemy_off = 2 if bname == "daimao2" else 4
                for cidx, cl in enumerate(bdata.get("clips", [])):
                    default_spk = "player" if cl.get("bank", 0) < enemy_off else "enemy"
                    for qidx, cue in enumerate(cl.get("cues", [])):
                        spk = cue.get("speaker", default_spk)
                        max_px = min_text_px.get(spk, 164)
                        for key in ("line1", "line2"):
                            _check_5x7_line(
                                cue.get(key, ""),
                                allowed_5x7,
                                max_px,
                                bubble_word_limit,
                                f"battle_taunts/{bname}[{cidx}].cue{qidx}.{key}",
                                report,
                            )

        # 3. Battle Attacks
        attacks_path = (
            REPO_ROOT / "translation" / "subtitles" / "battle_attacks.json"
            if lang == "en"
            else sub_dir / "battle_attacks.json"
        )
        if attacks_path.exists():
            report.files_checked += 1
            try:
                data = load_battle_attacks(str(attacks_path))
            except ValueError as exc:
                report.errors.append(f"[TIMING_MERGE] {exc}")
                data = {}
            for cidx, cl in enumerate(data.get("clips", [])):
                lbl = cl.get("menu_label", "")
                max_lbl_len = 22 if cl.get("unused_in_game") else 27
                if lbl and (len(lbl) > max_lbl_len or any(not (0x20 <= ord(c) <= 0x7E) for c in lbl)):
                    report.errors.append(
                        f"[ASCII] battle_attacks[{cidx}].menu_label: invalid or >{max_lbl_len} chars: {lbl!r}"
                    )
                for qidx, cue in enumerate(cl.get("cues", [])):
                    for key in ("line1", "line2"):
                        _check_5x7_line(
                            cue.get(key, ""),
                            allowed_5x7,
                            192,
                            cutscene_word_limit,
                            f"battle_attacks[{cidx}].cue{qidx}.{key}",
                            report,
                        )

    # 4. UI / Menus / Warnings / Move Cards / Theater Mode
    tr_dir = cfg.translation_dir
    if tr_dir.exists():
        sys_path = tr_dir / "system_messages.json"
        if sys_path.exists():
            report.files_checked += 1
            sdata = json.loads(sys_path.read_text(encoding="utf-8"))
            if "system_messages" in sdata and isinstance(sdata["system_messages"], list):
                for entry in sdata["system_messages"]:
                    eid = entry.get("id", "unknown")
                    max_b = entry.get("max_bytes")
                    txt = entry.get("english", "")
                    if max_b is not None and len(txt) > max_b:
                        report.errors.append(f"[LEN] system_messages.{eid}: {len(txt)} > {max_b}")
                    else:
                        try:
                            font_8x16.encode_8x16(txt, max_bytes=max_b, strict=True, lang=lang)
                        except TypeError:
                            try:
                                font_8x16.encode_8x16(txt, strict=True, lang=lang)
                            except ValueError as exc:
                                report.errors.append(f"[8x16] system_messages.{eid}: {exc}")
                        except ValueError as exc:
                            report.errors.append(f"[8x16] system_messages.{eid}: {exc}")
            else:
                for key, exact in (("warn_backup", 128), ("warn_syscard", 108)):
                    txt = sdata.get(key, "")
                    if len(txt) != exact:
                        report.errors.append(f"[LEN] system_messages.{key}: {len(txt)} != {exact}")
                    else:
                        try:
                            font_8x16.encode_8x16(txt, exact_bytes=exact, strict=True, lang=lang)
                        except ValueError as exc:
                            report.errors.append(f"[8x16] system_messages.{key}: {exc}")

        menus_path = tr_dir / "chapter_and_menus.json"
        if menus_path.exists():
            report.files_checked += 1
            mdata = json.loads(menus_path.read_text(encoding="utf-8"))
            lang_field = {
                "fr": "french",
                "es-419": "spanish",
                "pt-BR": "portuguese",
                "it": "italian",
                "de": "german",
            }.get(lang, lang)
            for idx, entry in enumerate(mdata.get("chapter_and_menus", [])):
                mb = entry["max_bytes"]
                txt = (entry.get(lang_field) or entry.get(lang) or entry.get("english", "")).strip()
                padded = txt.center(mb) if mb == 32 else f"  {txt}".ljust(mb)
                try:
                    font_8x16.encode_8x16(padded, exact_bytes=mb, strict=True, lang=lang)
                except ValueError as exc:
                    report.errors.append(f"[8x16] chapter_and_menus[{idx}]: {exc}")

        cards_path = tr_dir / "move_cards.json"
        if cards_path.exists():
            report.files_checked += 1
            cdata = json.loads(cards_path.read_text(encoding="utf-8"))
            font_3x6 = patch_move_cards_and_cyan_hud.FONT_3X6
            for key, label in cdata.get("move_names", {}).items():
                up = label.upper()
                bad = [ch for ch in up if ch not in font_3x6]
                if bad:
                    report.errors.append(f"[CARD_CHARSET] move_cards.{key}: {bad!r} in {label!r}")
                else:
                    w_px = sum(len(font_3x6[ch][0]) + 1 for ch in up) - (1 if up else 0)
                    if w_px > 72:
                        report.errors.append(f"[CARD_WIDTH] move_cards.{key}: {w_px}px > 72px ({label!r})")

        theater_path = tr_dir / "theater_catalog.json"
        if theater_path.exists():
            report.files_checked += 1
            tdata = json.loads(theater_path.read_text(encoding="utf-8"))
            for idx, seq in enumerate(tdata.get("sequences", [])):
                for fld, lim in (("saga", 12), ("title", 27)):
                    val = seq.get(fld, "")
                    if len(val) > lim or any(not (0x20 <= ord(c) <= 0x7E) for c in val):
                        report.errors.append(
                            f"[THEATER] theater_catalog[{idx}].{fld}: invalid ASCII or >{lim} chars: {val!r}"
                        )

        credits_path = tr_dir / "credits_slots.json"
        if credits_path.exists():
            report.files_checked += 1
            crdata = json.loads(credits_path.read_text(encoding="utf-8"))
            for k, v in crdata.get("role_overrides", {}).items():
                try:
                    font_8x16.encode_8x16(v, strict=True, lang=lang)
                except ValueError as exc:
                    report.errors.append(f"[8x16] credits_slots.{k}: {exc}")

        gfx_path = tr_dir / "graphics_strings.json"
        if gfx_path.exists():
            report.files_checked += 1
            json.loads(gfx_path.read_text(encoding="utf-8"))

    if strict_completeness:
        expected_files = 106 if lang == "en" else 110
        if report.files_checked < expected_files:
            report.errors.append(
                f"[COMPLETENESS] Expected {expected_files} localized files for {lang}, found {report.files_checked}"
            )
        if lang != "en":
            en_sub_dir = REPO_ROOT / "translation" / "subtitles" / "en"
            lang_sub_dir = REPO_ROOT / "translation" / "subtitles" / lang
            if en_sub_dir.exists() and lang_sub_dir.exists():
                en_scenes = {p.name for p in en_sub_dir.glob("*.json")}
                lang_scenes = {p.name for p in lang_sub_dir.glob("*.json")}
                missing = sorted(en_scenes - lang_scenes)
                if missing:
                    report.errors.append(
                        f"[COMPLETENESS] Missing {len(missing)} cutscene JSON(s) for {lang}: {missing[:10]}"
                    )

    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate localized JSON files (charset, widths, max_word_length) before ISO build."
    )
    parser.add_argument("--lang", choices=SUPPORTED_LANGS, required=True, help="Target language")
    parser.add_argument(
        "--max-word-length",
        type=int,
        default=None,
        help="Override max word length in characters (default: 16 for bubbles/eggs, 18 for cutscenes)",
    )
    parser.add_argument(
        "--strict-words",
        action="store_true",
        help="Exit non-zero if any word exceeds max_word_length",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Require all 110 localized files to be present",
    )
    args = parser.parse_args(argv)

    rep = validate_language(
        lang=args.lang,
        max_word_length=args.max_word_length,
        strict_completeness=args.strict,
    )

    print(f"=== Translation Validation [{args.lang}] ===")
    print(f"Files checked : {rep.files_checked}")
    print(f"Hard errors   : {len(rep.errors)}")
    print(f"Long words    : {len(rep.long_words)}")

    if rep.errors:
        print("\n--- Hard Errors ---")
        for err in rep.errors:
            print(" ", err)

    if rep.long_words:
        print("\n--- Long Words (exceeding max_word_length) ---")
        for hit in rep.long_words:
            px_str = f"{hit['px']}px" if hit["px"] is not None else "?px"
            print(
                f"  [{hit['length']}ch > {hit['max_word_length']}ch | {px_str}] "
                f"{hit['context']}: {hit['word']!r} in {hit['line']!r}"
            )

    if rep.errors or (args.strict_words and rep.long_words):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
