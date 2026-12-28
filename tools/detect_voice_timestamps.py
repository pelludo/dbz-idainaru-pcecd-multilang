#!/usr/bin/env python3
"""
detect_voice_timestamps.py - Local Speech Timestamp Detector for DBZ PCE-CD Cutscenes.

Uses stable-ts on raw 16,044 Hz WAV audio (Pipeline A: stable-ts + Silero VAD) to detect
deterministic, word-level speech onset and cessation timestamps.

Features:
  - Loads stable_whisper ('base' by default) with deterministic settings:
    language='ja', temperature=0, condition_on_previous_text=False, vad=True.
  - Aligns speech intervals to target subtitle JSON cues when --json-in is specified.
  - Applies gentle lead-in (-0.2s) to cover consonant attacks and hold (+0.4s),
    strictly bounded against adjacent cues to guarantee zero overlap.
  - Exports standard SubRip (.srt) files via --srt-out.
  - Directly updates subtitle JSON files via --update.
"""

import argparse
import json
import os
import sys


def format_srt_time(sec: float) -> str:
    """Converts float seconds into SRT timestamp string 'HH:MM:SS,mmm'."""
    sec = max(0.0, sec)
    total_ms = int(round(sec * 1000.0))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def transcribe_stable_ts(
    wav_path: str,
    model_name: str = "base",
    language: str = "ja",
    initial_prompt: str | None = None,
) -> list[dict]:
    """
    Transcribes audio using stable-ts with deterministic settings.
    Returns list of dicts: [{'start': float, 'end': float, 'text': str}, ...]
    """
    import stable_whisper

    print(f"Loading stable-ts model '{model_name}'...")
    model = stable_whisper.load_model(model_name)
    print(f"Transcribing '{wav_path}' (language={language}, temp=0, condition_on_prev=False, vad=True)...")
    res = model.transcribe(
        wav_path,
        language=language,
        temperature=0,
        condition_on_previous_text=False,
        vad=True,
        initial_prompt=initial_prompt,
    )

    segments = []
    for s in res:
        txt = s.text.strip()
        if txt:
            segments.append({
                "start": float(s.start),
                "end": float(s.end),
                "text": txt,
            })
    return segments


def align_cues_by_overlap(
    cues: list[dict],
    segments: list[dict],
    lead_in: float = 0.2,
    hold: float = 0.4,
) -> list[dict]:
    """
    Aligns detected speech segments to known JSON subtitle cues based on temporal overlap and proximity.
    Preserves English translation text, per-cue VRAM addresses, and guarantees chronological non-overlap.
    """
    cue_segs = {i: [] for i in range(len(cues))}

    for s in segments:
        best_i = None
        best_ov = 0.0
        for i, c in enumerate(cues):
            ov = max(0.0, min(s["end"], c["end_sec"]) - max(s["start"], c["start_sec"]))
            if ov > best_ov:
                best_ov = ov
                best_i = i
        if best_i is not None and best_ov > 0.1:
            cue_segs[best_i].append(s)
        else:
            s_mid = (s["start"] + s["end"]) / 2.0
            closest_i = min(range(len(cues)), key=lambda i: abs(s_mid - (cues[i]["start_sec"] + cues[i]["end_sec"]) / 2.0))
            dist = abs(s_mid - (cues[closest_i]["start_sec"] + cues[closest_i]["end_sec"]) / 2.0)
            if dist < 2.5:
                cue_segs[closest_i].append(s)

    aligned = []
    for i, c in enumerate(cues):
        segs = cue_segs[i]
        if segs:
            det_s = min(s["start"] for s in segs)
            det_e = max(s["end"] for s in segs)
            ns = max(0.0, det_s - lead_in)
            ne = det_e + hold
        else:
            ns = c["start_sec"]
            ne = c["end_sec"]

        aligned.append({
            "start_sec": round(ns, 1),
            "end_sec": round(ne, 1),
            "line1": c.get("line1", ""),
            "line2": c.get("line2", ""),
            "vram_sub_spr": c.get("vram_sub_spr"),
            "_detected": " ".join(s["text"] for s in segs) if segs else "",
        })

    # Temporal non-overlap pass
    for i in range(len(aligned)):
        if i > 0 and aligned[i]["start_sec"] < aligned[i - 1]["end_sec"]:
            aligned[i]["start_sec"] = aligned[i - 1]["end_sec"]
            if aligned[i]["end_sec"] <= aligned[i]["start_sec"]:
                aligned[i]["end_sec"] = round(aligned[i]["start_sec"] + 0.8, 1)

    return aligned


def export_srt(cues: list[dict], srt_path: str):
    """Exports cues to a standard .srt file."""
    with open(srt_path, "w", encoding="utf-8") as f:
        for idx, cue in enumerate(cues, start=1):
            s_ts = format_srt_time(cue["start_sec"])
            e_ts = format_srt_time(cue["end_sec"])
            f.write(f"{idx}\n")
            f.write(f"{s_ts} --> {e_ts}\n")
            l1 = cue.get("line1", "")
            l2 = cue.get("line2", "")
            if l1:
                f.write(f"{l1}\n")
            if l2:
                f.write(f"{l2}\n")
            if not l1 and not l2:
                f.write(f"{cue.get('text', '')}\n")
            f.write("\n")
    print(f"Exported {len(cues)} cues to SRT: '{srt_path}'")


def main():
    parser = argparse.ArgumentParser(description="Detect voice timestamps using stable-ts (Pipeline A).")
    parser.add_argument("wav_path", help="Path to input 16044 Hz PCM WAV audio file")
    parser.add_argument("--json-in", help="Optional path to existing subtitle JSON to align against")
    parser.add_argument("--srt-out", help="Optional path to export aligned SRT file")
    parser.add_argument("--update", action="store_true", help="Update the JSON file in-place with calibrated timestamps")
    parser.add_argument("--model", default="base", help="Whisper model size (default: 'base')")
    parser.add_argument("--lead-in", type=float, default=0.2, help="Lead-in anticipation in seconds (default: 0.2)")
    parser.add_argument("--hold", type=float, default=0.4, help="Hold duration after speech cessation in seconds (default: 0.4)")
    parser.add_argument("--prompt", help="Optional initial prompt to assist Whisper on unusual Japanese vocabulary")

    args = parser.parse_args()

    if not os.path.exists(args.wav_path):
        print(f"Error: WAV file not found: {args.wav_path}", file=sys.stderr)
        sys.exit(1)

    segments = transcribe_stable_ts(args.wav_path, model_name=args.model, initial_prompt=args.prompt)

    print("\n" + "=" * 80)
    print(f"DETECTED RAW SPEECH SEGMENTS ({len(segments)} segments)")
    print("=" * 80)
    for i, s in enumerate(segments, 1):
        print(f"  #{i:02d} [{s['start']:6.2f}s -> {s['end']:6.2f}s]: {s['text']}")

    if args.json_in:
        if not os.path.exists(args.json_in):
            print(f"Error: JSON file not found: {args.json_in}", file=sys.stderr)
            sys.exit(1)

        with open(args.json_in, "r", encoding="utf-8") as f:
            data = json.load(f)

        orig_cues = data.get("cues", [])
        aligned_cues = align_cues_by_overlap(
            orig_cues,
            segments,
            lead_in=args.lead_in,
            hold=args.hold,
        )

        print("\n" + "=" * 80)
        print(f"ALIGNED CUES vs {os.path.basename(args.json_in)} ({len(aligned_cues)} cues)")
        print("=" * 80)
        print(f"{'Idx':<4} {'Old Window':<16} {'New Window':<16} {'Delta Start':<12} {'Line 1':<30}")
        print("-" * 80)
        for i, (orig, new) in enumerate(zip(orig_cues, aligned_cues)):
            d_start = new["start_sec"] - orig["start_sec"]
            old_win = f"{orig['start_sec']:.1f}s..{orig['end_sec']:.1f}s"
            new_win = f"{new['start_sec']:.1f}s..{new['end_sec']:.1f}s"
            sign = "+" if d_start >= 0 else ""
            print(f"#{i:02d}  {old_win:<16} {new_win:<16} {sign}{d_start:5.2f}s      {new.get('line1', '')[:30]}")

        for c in aligned_cues:
            c.pop("_detected", None)

        if args.srt_out:
            export_srt(aligned_cues, args.srt_out)

        if args.update:
            data["cues"] = aligned_cues
            with open(args.json_in, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.write("\n")
            print(f"\nUpdated '{args.json_in}' with calibrated timestamps!")

    elif args.srt_out:
        raw_cues = []
        for s in segments:
            raw_cues.append({
                "start_sec": max(0.0, round(s["start"] - args.lead_in, 1)),
                "end_sec": round(s["end"] + args.hold, 1),
                "text": s["text"],
            })
        export_srt(raw_cues, args.srt_out)


if __name__ == "__main__":
    main()
