# Japanese Transcription Guide (`"jp"`) — ADPCM Voices

Procedure dedicated **solely** to transcribing the original Japanese voices (`.wav` 16,044 Hz) into the `"jp"` field of existing JSON files, in accordance with [TRANSLATION_STYLE.md § 5](TRANSLATION_STYLE.md#5-preserving-japanese-source-scripts).

> [!CAUTION]
> **Absolute rule**: this workflow translates **nothing** (neither to English nor to any other language) and **never** modifies timings (`start_sec`, `end_sec`), subtitle text (`line1`, `line2`), VRAM addresses (`vram_sub_spr`), speakers (`speaker`), or [scenes.json](../translation/subtitles/scenes.json).

---

## 1. Scope & Audio ↔ JSON Mapping

| Category | Volume | Audio files (`.wav`) | Target JSON file(s) | Exact `"jp"` field path |
| :--- | :---: | :--- | :--- | :--- |
| **ADPCM Cutscenes** | 101 files | `extracted/audio/<scene>.wav` | `translation/subtitles/en/<scene>.json` | `cues[i].jp` |
| **Battle Taunts** | 118 clips (13 battles) | `extracted/audio/battle_taunts/<battle_key>_<clip_id>.wav` | `translation/subtitles/battle_taunts.json` | `battles.<battle_key>.clips[j].cues[i].jp` |
| **Battle Attacks** | 26 clips | `extracted/audio/battle_attacks/<clip_id>.wav` | `translation/subtitles/battle_attacks.json` | `clips[j].cues[i].jp` |

- **Excluded**: `translation/subtitles/en/opening_chala.json` (CD-DA song already in romaji on `line1`).
- Menus, system warnings, and credits (`translation/en/*.json`) already have `"original_jp"` / `"role_jp"` / `"actor_jp"`.

---

## 2. Optimal Whisper Settings (`tools/transcribe_jp.py`)

4-bit 16,044 Hz ADPCM audio contains shouts, music, and battle sound effects. The following settings are **already built into** [tools/transcribe_jp.py](../tools/transcribe_jp.py):

- **Backend & Model**: `faster-whisper` with `large-v3-turbo` (or `large-v3` on difficult passages), `device="cpu"`, `compute_type="int8"`. *(Avoid `base` and `small` for final production.)*
- **Decoding parameters**:
  - `language="ja"`, `task="transcribe"`
  - `beam_size=5`, `best_of=5`, `temperature=0.0` (deterministic, avoids hallucinations)
  - `condition_on_previous_text=False` (prevents loops during sound effects)
  - `compression_ratio_threshold=2.4`, `repetition_penalty=1.1` (blocks repetition loops, complemented by an automatic `has_repetition_loop` guard in `transcribe_jp.py`)
  - `vad_filter=False`, `no_speech_threshold=0.8` (avoids cutting off short shouts or attacks under music)
  - **DBZ `initial_prompt`**: official Japanese lexicon (`孫悟空`, `ピッコロ大魔王`, `フリーザ`, `セル`, `かめはめ波`, `どどん波`, `元気玉`, `気円斬`, `ギャリック砲`, etc.) to reduce homophone errors.
- **Automatic two-pass alignment**:
  1. Full `.wav` pass to display the full-sentence context.
  2. Exact slicing of each `[max(0, start_sec - 0.15), end_sec + 0.15]` window for 1-to-1 alignment with existing cues.

> [!NOTE]
> On the very first run of `large-v3-turbo` with `faster-whisper`, HuggingFace downloads the model (~1.6 GB) into `~/.cache/huggingface/hub/`. This download requires a network connection once.

---

## 3. Step-by-Step Procedure

### Step 1 — Check progress
```bash
python3 tools/transcribe_jp.py --status
```

### Step 2 — Preview (dry-run, no writes)
```bash
# Cutscenes (1 or more scenes)
python3 tools/transcribe_jp.py --cutscene prologue tao_intro_p1

# Battle Taunts (per battle, e.g. tao1, tien1, or all)
python3 tools/transcribe_jp.py --taunts tao1

# Battle Attacks (per clip or all)
python3 tools/transcribe_jp.py --attacks all
```

### Step 3 — Write the `"jp"` field into JSON files
Add `--write` (by default, cues that already have a non-empty `"jp"` are skipped; add `--overwrite` to replace them):
```bash
python3 tools/transcribe_jp.py --cutscene prologue tao_intro_p1 --write
```
`transcribe_jp.py` automatically verifies via `safe_update_cues_jp()` that **no key other than `"jp"`** was added, removed, or modified before writing the JSON.

### Step 4 — Proofreading & fixing homophones
1. Compare each generated `"jp"` with:
   - the full-sentence context shown at the top of the output,
   - the English `line1` / `line2` fields (strictly as a **consistency hint** to spot a wrong Whisper kanji/homophone, **never** to back-translate English into Japanese).
2. If a line remains uncertain or drowned out by sound effects:
   - retry with `--model large-v3`, or
   - mark the uncertain transcription with ` [?]` at the end (or `[inaudible]` if nothing is intelligible). Never invent dialogue.

### Step 5 — Mandatory validation after each batch
```bash
python3 -B -m unittest discover -s tests
python3 tools/transcribe_jp.py --status
```
