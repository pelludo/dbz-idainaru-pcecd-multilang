#!/usr/bin/env python3
"""
transcribe_jp.py - Dedicated Japanese-only Whisper transcription tool for DBZ PCE-CD.

Safely transcribes original 16,044 Hz Japanese ADPCM WAV files into the "jp" field
of existing subtitle JSONs (cutscenes, battle taunts, battle attacks) without ever
modifying timings, VRAM addresses, English text, or any other JSON key.
"""

import argparse
import copy
import json
import os
import re
import sys
import tempfile
import wave
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
from config import REPO_ROOT

DBZ_JP_INITIAL_PROMPT = (
    "ドラゴンボールZ。孫悟空、孫悟飯、孫悟天、ピッコロ大魔王、ピッコロ、ベジータ、"
    "フリーザ、セル、天津飯、桃白白、クリリン、亀仙人、鶴仙人、ブルマ、カリン様、ヤムチャ。"
    "かめはめ波、どどん波、元気玉、太陽拳、気円斬、ギャリック砲、魔閃光、気功砲、"
    "魔貫光殺砲、界王拳、瞬間移動、超サイヤ人、天下一武道会、レッドリボン軍、ナメック星、セルゲーム。"
)

CUTSCENES_EN_DIR = REPO_ROOT / "translation" / "subtitles" / "en"
AUDIO_DIR = REPO_ROOT / "extracted" / "audio"
TAUNTS_JSON = REPO_ROOT / "translation" / "subtitles" / "battle_taunts.json"
TAUNTS_AUDIO_DIR = AUDIO_DIR / "battle_taunts"
ATTACKS_JSON = REPO_ROOT / "translation" / "subtitles" / "battle_attacks.json"
ATTACKS_AUDIO_DIR = AUDIO_DIR / "battle_attacks"


def resolve_cutscene_paths(name_or_path: str) -> tuple[Path, Path]:
    """Resolves a cutscene name or path to (json_path, wav_path)."""
    p = Path(name_or_path)
    if p.suffix == ".json":
        json_path = p if p.is_absolute() else (REPO_ROOT / p)
        stem = json_path.stem
    else:
        stem = p.stem
        json_path = CUTSCENES_EN_DIR / f"{stem}.json"

    if stem == "opening_chala":
        raise ValueError("opening_chala.json is a CD-DA song already in romaji and must not be transcribed.")
    wav_path = AUDIO_DIR / f"{stem}.wav"
    return json_path, wav_path


def resolve_taunt_wav(battle_key: str, clip_id: str) -> Path:
    """Resolves the WAV path for a battle taunt clip."""
    return TAUNTS_AUDIO_DIR / f"{battle_key}_{clip_id}.wav"


def resolve_attack_wav(clip_id: str) -> Path:
    """Resolves the WAV path for a battle attack clip."""
    return ATTACKS_AUDIO_DIR / f"{clip_id}.wav"


def slice_wav_to_temp(wav_path: Path, start_sec: float, end_sec: float, pad: float = 0.15) -> Path:
    """Extracts [start_sec - pad, end_sec + pad] from a PCM WAV into a temporary WAV file."""
    with wave.open(str(wav_path), "rb") as src:
        params = src.getparams()
        rate = params.framerate
        n_frames = params.nframes
        s_frame = max(0, int(round((start_sec - pad) * rate)))
        e_frame = min(n_frames, int(round((end_sec + pad) * rate)))
        if e_frame <= s_frame:
            e_frame = min(n_frames, s_frame + max(1, int(0.1 * rate)))
        src.setpos(s_frame)
        frames = src.readframes(e_frame - s_frame)

    fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="dbz_jp_slice_")
    os.close(fd)
    with wave.open(tmp_name, "wb") as dst:
        dst.setparams(params)
        dst.writeframes(frames)
    return Path(tmp_name)


def _strip_jp(obj):
    """Returns a deep copy of obj with any 'jp' key removed from dicts."""
    if isinstance(obj, dict):
        return {k: _strip_jp(v) for k, v in obj.items() if k != "jp"}
    if isinstance(obj, list):
        return [_strip_jp(v) for v in obj]
    return obj


def safe_update_cues_jp(orig_data: dict, updated_data: dict):
    """Asserts that ONLY 'jp' fields inside dicts were added/modified."""
    assert _strip_jp(orig_data) == _strip_jp(updated_data), (
        "Safety violation: keys other than 'jp' were modified!"
    )


def has_repetition_loop(text: str) -> bool:
    """Detects Whisper hallucination loops (short token repeated 4+ times consecutively)."""
    cleaned = re.sub(r"[\s、。・,!！?？…]+", "", text)
    if len(cleaned) < 4:
        return False
    return bool(re.search(r"(.{1,10}?)\1{3,}", cleaned))


def load_wav_float32(wav_path: Path, target_sr: int = 16000):
    """Loads a PCM WAV into a mono float32 numpy array resampled to 16 kHz (bypasses PyAV)."""
    import numpy as np

    with wave.open(str(wav_path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        raw = w.readframes(w.getnframes())

    if sw == 2:
        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sw == 1:
        audio = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"Unsupported sample width: {sw}")

    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1)

    if sr != target_sr and len(audio) > 0:
        n_out = max(1, int(round(len(audio) * target_sr / sr)))
        x_old = np.linspace(0.0, 1.0, len(audio), endpoint=False)
        x_new = np.linspace(0.0, 1.0, n_out, endpoint=False)
        audio = np.interp(x_new, x_old, audio).astype(np.float32)

    return audio


class WhisperTranscriber:
    """Wrapper around faster-whisper / openai-whisper with optimal DBZ JP settings."""

    def __init__(
        self,
        backend: str = "faster-whisper",
        model_name: str = "large-v3-turbo",
        compute_type: str = "int8",
    ):
        self.backend = backend
        self.model_name = model_name
        self.compute_type = compute_type
        self._model = None

    def _load(self):
        if self._model is not None:
            return
        if self.backend == "faster-whisper":
            from faster_whisper import WhisperModel

            print(f"Loading faster-whisper '{self.model_name}' (cpu, {self.compute_type})...")
            self._model = WhisperModel(self.model_name, device="cpu", compute_type=self.compute_type)
        elif self.backend == "whisper":
            import whisper

            print(f"Loading openai-whisper '{self.model_name}'...")
            self._model = whisper.load_model(self.model_name)
        else:
            raise ValueError(f"Unsupported backend: {self.backend}")

    def transcribe_full(self, wav_path: Path) -> list[dict]:
        self._load()
        if self.backend == "faster-whisper":
            audio = load_wav_float32(wav_path, target_sr=16000)
            segs, _ = self._model.transcribe(
                audio,
                language="ja",
                task="transcribe",
                beam_size=5,
                best_of=5,
                temperature=0.0,
                condition_on_previous_text=False,
                vad_filter=False,
                no_speech_threshold=0.8,
                compression_ratio_threshold=2.4,
                repetition_penalty=1.1,
                initial_prompt=DBZ_JP_INITIAL_PROMPT,
            )
            return [
                {"start": float(s.start), "end": float(s.end), "text": s.text.strip()}
                for s in segs
                if s.text.strip()
            ]

        res = self._model.transcribe(
            str(wav_path),
            language="ja",
            task="transcribe",
            beam_size=5,
            best_of=5,
            temperature=0.0,
            condition_on_previous_text=False,
            no_speech_threshold=0.8,
            compression_ratio_threshold=2.4,
            initial_prompt=DBZ_JP_INITIAL_PROMPT,
            fp16=False,
        )
        return [
            {"start": float(s["start"]), "end": float(s["end"]), "text": s["text"].strip()}
            for s in res.get("segments", [])
            if s.get("text", "").strip()
        ]

    def transcribe_slice(self, wav_path: Path, start_sec: float, end_sec: float, pad: float = 0.15) -> str:
        tmp = slice_wav_to_temp(wav_path, start_sec, end_sec, pad=pad)
        try:
            segs = self.transcribe_full(tmp)
            return "".join(s["text"] for s in segs).strip()
        finally:
            if tmp.exists():
                tmp.unlink()


def _write_json_safe(path: Path, orig_data: dict, updated_data: dict):
    safe_update_cues_jp(orig_data, updated_data)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(updated_data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def _process_cues(
    cues: list[dict],
    wav_path: Path,
    transcriber: WhisperTranscriber,
    pad: float,
    overwrite: bool,
    full_pass: bool,
    label: str,
) -> tuple[int, list[str]]:
    if not wav_path.exists():
        raise FileNotFoundError(f"WAV not found: {wav_path}")

    print(f"\n=== {label} | {wav_path.name} ({len(cues)} cues) ===")
    if full_pass:
        full_segs = transcriber.transcribe_full(wav_path)
        print("  [Full WAV context]")
        if not full_segs:
            print("    (no segments detected)")
        for i, s in enumerate(full_segs, 1):
            print(f"    #{i:02d} [{s['start']:5.2f}s -> {s['end']:5.2f}s] {s['text']}")

    updated = 0
    uncertain = []
    for idx, cue in enumerate(cues):
        existing = cue.get("jp", "").strip()
        if existing and not overwrite:
            print(f"  Cue #{idx:02d} [{cue['start_sec']:.1f}s..{cue['end_sec']:.1f}s] (skip, existing jp): {existing}")
            continue

        jp_text = transcriber.transcribe_slice(wav_path, cue["start_sec"], cue["end_sec"], pad=pad)
        if not jp_text:
            jp_text = "[inaudible]"
            uncertain.append(f"{label}#{idx:02d}")
        elif has_repetition_loop(jp_text):
            print(f"  WARNING: Whisper repetition loop detected on {label}#{idx:02d}!")
            jp_text = f"{jp_text[:40]}... [? REPETITION]"
            uncertain.append(f"{label}#{idx:02d}")
        cue["jp"] = jp_text
        updated += 1
        en_hint = " / ".join(x for x in (cue.get("line1", ""), cue.get("line2", "")) if x)
        print(f"  Cue #{idx:02d} [{cue['start_sec']:.1f}s..{cue['end_sec']:.1f}s]")
        print(f"    JP: {jp_text}")
        print(f"    EN: {en_hint}")

    return updated, uncertain


def print_status():
    cs_files = sorted(p for p in CUTSCENES_EN_DIR.glob("*.json") if p.stem != "opening_chala")
    cs_cues = cs_jp = cs_q = cs_done_files = 0
    for p in cs_files:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        cues = d.get("cues", [])
        cs_cues += len(cues)
        has_all = bool(cues)
        for c in cues:
            jp = c.get("jp", "").strip()
            if jp:
                cs_jp += 1
                if "[?]" in jp or "[inaudible]" in jp:
                    cs_q += 1
            else:
                has_all = False
        if has_all:
            cs_done_files += 1

    with open(TAUNTS_JSON, "r", encoding="utf-8") as f:
        bt = json.load(f)
    bt_clips = [c for b in bt["battles"].values() for c in b["clips"]]
    bt_cues = bt_jp = bt_q = 0
    for c in bt_clips:
        for q in c.get("cues", []):
            bt_cues += 1
            jp = q.get("jp", "").strip()
            if jp:
                bt_jp += 1
                if "[?]" in jp or "[inaudible]" in jp:
                    bt_q += 1

    with open(ATTACKS_JSON, "r", encoding="utf-8") as f:
        ba = json.load(f)
    ba_clips = ba.get("clips", [])
    ba_cues = ba_jp = ba_q = 0
    for c in ba_clips:
        for q in c.get("cues", []):
            ba_cues += 1
            jp = q.get("jp", "").strip()
            if jp:
                ba_jp += 1
                if "[?]" in jp or "[inaudible]" in jp:
                    ba_q += 1

    print("=== Japanese Script ('jp') Coverage ===")
    print(f"  Cutscenes (ADPCM) : {cs_jp}/{cs_cues} cues ({cs_done_files}/{len(cs_files)} files complete) | uncertain={cs_q}")
    print(f"  Battle Taunts     : {bt_jp}/{bt_cues} cues ({len(bt_clips)} clips) | uncertain={bt_q}")
    print(f"  Battle Attacks    : {ba_jp}/{ba_cues} cues ({len(ba_clips)} clips) | uncertain={ba_q}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Transcribe Japanese audio into 'jp' cue fields.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--status", action="store_true", help="Show JP transcription coverage across all files")
    mode.add_argument("--cutscene", nargs="+", metavar="SCENE", help="Cutscene name(s) or JSON path(s)")
    mode.add_argument("--taunts", metavar="BATTLE_OR_ALL", help="Battle key in battle_taunts.json (e.g. tao1) or 'all'")
    mode.add_argument("--attacks", metavar="CLIP_OR_ALL", help="Clip ID in battle_attacks.json or 'all'")

    parser.add_argument("--backend", choices=("faster-whisper", "whisper"), default="faster-whisper")
    parser.add_argument("--model", default="large-v3-turbo", help="Whisper model (default: large-v3-turbo)")
    parser.add_argument("--compute-type", default="int8", help="faster-whisper compute type (default: int8)")
    parser.add_argument("--pad", type=float, default=0.15, help="Slice padding in seconds (default: 0.15)")
    parser.add_argument("--write", action="store_true", help="Write 'jp' fields to JSON (default: dry-run)")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing 'jp' fields when --write is set")
    parser.add_argument("--no-full-pass", action="store_true", help="Skip full-WAV context pass")
    args = parser.parse_args(argv)

    if args.status:
        print_status()
        return

    transcriber = WhisperTranscriber(
        backend=args.backend,
        model_name=args.model,
        compute_type=args.compute_type,
    )
    full_pass = not args.no_full_pass
    total_updated = 0
    all_uncertain: list[str] = []

    if args.cutscene:
        for item in args.cutscene:
            json_path, wav_path = resolve_cutscene_paths(item)
            with open(json_path, "r", encoding="utf-8") as f:
                orig_data = json.load(f)
            data = copy.deepcopy(orig_data)
            cnt, unc = _process_cues(
                data.get("cues", []), wav_path, transcriber, args.pad,
                args.overwrite, full_pass, json_path.stem,
            )
            total_updated += cnt
            all_uncertain.extend(unc)
            if args.write and cnt > 0:
                _write_json_safe(json_path, orig_data, data)
                print(f"  -> Wrote {cnt} 'jp' field(s) to {json_path}")

    elif args.taunts:
        with open(TAUNTS_JSON, "r", encoding="utf-8") as f:
            orig_data = json.load(f)
        data = copy.deepcopy(orig_data)
        battles = data["battles"]
        keys = list(battles.keys()) if args.taunts == "all" else [args.taunts]
        for bkey in keys:
            if bkey not in battles:
                raise KeyError(f"Unknown battle key '{bkey}'. Valid: {list(battles.keys())}")
            for clip in battles[bkey]["clips"]:
                wav_path = resolve_taunt_wav(bkey, clip["id"])
                cnt, unc = _process_cues(
                    clip.get("cues", []), wav_path, transcriber, args.pad,
                    args.overwrite, full_pass, f"{bkey}/{clip['id']}",
                )
                total_updated += cnt
                all_uncertain.extend(unc)
        if args.write and total_updated > 0:
            _write_json_safe(TAUNTS_JSON, orig_data, data)
            print(f"\n-> Wrote {total_updated} 'jp' field(s) to {TAUNTS_JSON}")

    elif args.attacks:
        with open(ATTACKS_JSON, "r", encoding="utf-8") as f:
            orig_data = json.load(f)
        data = copy.deepcopy(orig_data)
        clips = data.get("clips", [])
        selected = clips if args.attacks == "all" else [c for c in clips if c["id"] == args.attacks]
        if not selected:
            raise KeyError(f"Unknown attack clip id '{args.attacks}'.")
        for clip in selected:
            wav_path = resolve_attack_wav(clip["id"])
            cnt, unc = _process_cues(
                clip.get("cues", []), wav_path, transcriber, args.pad,
                args.overwrite, full_pass, clip["id"],
            )
            total_updated += cnt
            all_uncertain.extend(unc)
        if args.write and total_updated > 0:
            _write_json_safe(ATTACKS_JSON, orig_data, data)
            print(f"\n-> Wrote {total_updated} 'jp' field(s) to {ATTACKS_JSON}")

    mode_str = "WRITTEN" if args.write else "DRY-RUN (use --write to save)"
    print(f"\nSummary [{mode_str}]: {total_updated} cue(s) processed, {len(all_uncertain)} uncertain: {all_uncertain}")


if __name__ == "__main__":
    main()
