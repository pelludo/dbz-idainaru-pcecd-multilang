#!/usr/bin/env python3
"""
srt_to_subtitles.py - Synchronizes Subtitle JSON files from Aegisub .srt exports.

Features:
  - Parses standard SubRip (.srt) files and extracts start_sec, end_sec, line1, line2.
  - Rounds timestamps cleanly to 0.1s (deciseconds) to match HuC6280 Subtitle Engine hardware clock.
  - Preserves all root metadata of existing JSON (scene, abs_sec, n_sec, adpcm_sec, title, style, etc.).
  - Validates line width using subtitle_engine.measure_line_px (<= 192 px, 12 hardware sprites).
  - Validates all characters against subtitle_engine.RAW_FONT_5X7 character set.
  - Validates chronological order and ensures zero overlap between cues.
  - Optional --auto-assign flag to immediately run scan_scene_vram.py --auto-assign on the result.
"""

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
import subtitle_engine


def parse_srt_time(ts_str: str) -> float:
    """Converts 'HH:MM:SS,mmm' or 'HH:MM:SS.mmm' into float seconds."""
    ts_str = ts_str.strip().replace(",", ".")
    parts = ts_str.split(":")
    if len(parts) == 3:
        h = float(parts[0])
        m = float(parts[1])
        s = float(parts[2])
        return h * 3600.0 + m * 60.0 + s
    raise ValueError(f"Invalid SRT timestamp format: '{ts_str}'")


def parse_srt_file(srt_path: str) -> list[dict]:
    """Parses a .srt file into a list of raw cues."""
    with open(srt_path, "r", encoding="utf-8-sig") as f:
        content = f.read()

    # Normalize newlines and split into blocks by blank lines
    blocks = re.split(r"\n\s*\n", content.strip())
    raw_cues = []

    for block in blocks:
        lines = [ln.strip() for ln in block.strip().splitlines() if ln.strip()]
        if not lines:
            continue
        # Skip optional numeric index if present at line 0
        idx = 0
        if lines[0].isdigit():
            idx = 1
        if idx >= len(lines):
            continue

        time_line = lines[idx]
        m = re.match(r"(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3})", time_line)
        if not m:
            continue

        start_sec = parse_srt_time(m.group(1))
        end_sec = parse_srt_time(m.group(2))

        # Text lines
        text_lines = lines[idx + 1 :]
        l1 = text_lines[0] if len(text_lines) >= 1 else ""
        l2 = text_lines[1] if len(text_lines) >= 2 else ""

        # Remove any basic SRT formatting tags like <i>, </i>, <b>, </b>
        l1 = re.sub(r"<[^>]+>", "", l1).strip()
        l2 = re.sub(r"<[^>]+>", "", l2).strip()

        raw_cues.append({
            "start_sec": round(start_sec, 1),
            "end_sec": round(end_sec, 1),
            "line1": l1,
            "line2": l2,
        })

    return raw_cues


def validate_cues(cues: list[dict]):
    """Validates pixel width, character support, and temporal non-overlap."""
    supported_chars = set(subtitle_engine.RAW_FONT_5X7.keys())

    for idx, cue in enumerate(cues):
        s = cue["start_sec"]
        e = cue["end_sec"]
        l1 = cue["line1"]
        l2 = cue["line2"]

        if e <= s:
            raise ValueError(f"Cue #{idx} ('{l1}'): end_sec ({e}s) must be strictly greater than start_sec ({s}s)!")

        if idx > 0:
            prev = cues[idx - 1]
            if s < prev["end_sec"]:
                raise ValueError(
                    f"Temporal overlap detected between Cue #{idx-1} ({prev['start_sec']}..{prev['end_sec']}s) "
                    f"and Cue #{idx} ({s}..{e}s)!"
                )

        for line_num, text in ((1, l1), (2, l2)):
            if not text:
                continue
            # Character support check
            unsupported = [c for c in text if c not in supported_chars]
            if unsupported:
                raise ValueError(
                    f"Cue #{idx} Line {line_num} ('{text}') contains unsupported characters: {set(unsupported)}"
                )

            # Width check (12 sprites = 192 px max)
            px_w = subtitle_engine.measure_line_px(text)
            if px_w > 192:
                raise ValueError(
                    f"Cue #{idx} Line {line_num} ('{text}') width ({px_w} px) exceeds 192 px max safe boundary!"
                )


def sync_srt_to_json(srt_path: str, json_path: str, auto_assign: bool = False):
    """Updates target JSON with SRT cues while preserving root metadata."""
    from config import _detect_localized_subtitle_path
    if _detect_localized_subtitle_path(json_path)[1] is not None:
        raise ValueError(
            f"Refusing to write SRT timings into localized subtitle file '{json_path}'. "
            "Edit canonical translation/subtitles/en/<scene>.json instead."
        )
    if not os.path.exists(srt_path):
        raise FileNotFoundError(f"SRT file not found: {srt_path}")
    if not os.path.exists(json_path):
        raise FileNotFoundError(f"Target JSON file not found: {json_path}")

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    srt_cues = parse_srt_file(srt_path)
    if not srt_cues:
        raise ValueError(f"No valid subtitle cues found in {srt_path}")

    # Validate timing, font characters, and 192 px width
    validate_cues(srt_cues)

    # Preserve per-cue metadata ONLY when cue count matches exactly; otherwise inherit root vram_sub_spr
    orig_cues = data.get("cues", [])
    default_vram = data.get("vram_sub_spr", subtitle_engine.VRAM_SUB_SPR)
    if len(srt_cues) == len(orig_cues):
        for idx, cue in enumerate(srt_cues):
            orig = orig_cues[idx]
            for fld in ("id", "vram_sub_spr", "jp", "speaker"):
                if fld in orig and fld not in cue:
                    cue[fld] = orig[fld]
            if "vram_sub_spr" not in cue:
                cue["vram_sub_spr"] = default_vram
    else:
        print(
            f"[WARN] Cue count changed ({len(orig_cues)} -> {len(srt_cues)}) in '{json_path}'. "
            f"Resetting per-cue vram_sub_spr to default 0x{default_vram:04X}; please re-verify 'jp', 'speaker', and VRAM."
        )
        for cue in srt_cues:
            if "vram_sub_spr" not in cue:
                cue["vram_sub_spr"] = default_vram

    data["cues"] = srt_cues

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")

    print(f"Successfully synchronized {len(srt_cues)} cues from '{srt_path}' into '{json_path}'.")

    if auto_assign:
        print("\nRunning automated collision-free VRAM scanner (--auto-assign)...")
        import scan_scene_vram
        scan_scene_vram.auto_audit_and_assign(json_path, auto_fix=True)


def main():
    parser = argparse.ArgumentParser(description="Synchronize Aegisub .srt into DBZ PCE-CD subtitle JSON.")
    parser.add_argument("srt_pos", nargs="?", default=None, help="Path to input .srt file")
    parser.add_argument("json_pos", nargs="?", default=None, help="Path to target subtitle JSON file")
    parser.add_argument("--srt", type=str, default=None, help="Path to input .srt file")
    parser.add_argument("--target", "--json", dest="target", type=str, default=None, help="Path to target subtitle JSON file")
    parser.add_argument("--auto-assign", action="store_true", help="Automatically assign collision-free VRAM after import")

    args = parser.parse_args()
    srt_file = args.srt or args.srt_pos
    json_file = args.target or args.json_pos

    if not srt_file or not json_file:
        parser.error("Both input SRT file and target JSON file must be specified.")

    sync_srt_to_json(srt_file, json_file, auto_assign=args.auto_assign)


if __name__ == "__main__":
    main()
