# Development Guide

Developer-facing overview of the repository: documentation map, layout, subsystems, build pipeline and tests. End-user information (what the patch does, how to apply it, Theater Mode) lives in [README.md](../README.md).

---

## 1. Documentation Map

The map of which file owns which information lives in [AGENTS.md § 1](../AGENTS.md#1-where-each-piece-of-information-lives) (not duplicated here).

---

## 2. Repository Layout

```
.
├── AGENTS.md                                   # Entry point for AI agents (rules, doc map, checklist)
├── LICENSE                                     # MIT License
├── README.md                                   # End-user readme
├── build/                                      # Rebuilt Track 02 BIN + CUE (git-ignored)
├── build_multi6.py                             # [EXPERIMENTAL] Isolated Multi-6 (EN/FR/ES/PT/IT/DE) ISO & BPS builder
├── docs/                                       # Technical docs (DEVELOPMENT.md + topic specs)
├── extracted/                                  # Generated assets: ADPCM audio, gfx previews, scenes, VRAM profiles (git-ignored)
├── mesen/                                      # Mesen2 Linux (mesen/linux/Mesen) / MesenCE macOS + syscard3.pce (git-ignored)
├── multi6/                                     # [EXPERIMENTAL] Isolated Multi-6 Track 16 packer, HuC6280 dispatcher & OPTIONS menu
├── patches/                                    # Output directory for .bps patches (BPS binaries git-ignored; distributed via GitHub Releases)
├── tests/                                      # Automated tests & golden hash validation
│   ├── golden.json                             # Reference SHA-256 / CRC-32 for Track 02 & BPS
│   ├── check_golden.py                         # Full deterministic rebuild + hash verifier
│   └── test_tools.py                           # Unit tests (pytest / unittest)
├── translation/                                # Localized JSON scripts & catalogs
│   ├── move_cards_catalog.json                 # Sector/offset catalog for 131 unique Move Cards
│   ├── theater_catalog.json                    # 64 cutscene sequences for Theater Mode
│   ├── en/                                     # Menus, system messages, credits & extracted strings catalog
│   ├── fr/                                     # French localization scripts (menus, warnings, credits)
│   ├── es-419/                                 # Neutral LatAm Spanish localization scripts
│   ├── pt-BR/                                  # Neutral Brazilian Portuguese localization scripts
│   ├── it/                                     # Standard Italian localization scripts
│   ├── de/                                     # Standard German localization scripts
│   └── subtitles/
│       ├── battle_taunts.json                  # Battle move-selection taunts (all 13 groups / 118 clips subtitled)
│       ├── battle_attacks.json                 # Battle attack voice subtitles (26 spoken clips across 14 modules)
│       ├── scenes.json                         # Master cutscene sector allocation registry
│       ├── en/                                 # Translated cutscene subtitle specs (Seq 01..64)
│       ├── fr/                                 # French cutscene subtitle specs
│       ├── es-419/                             # Neutral LatAm Spanish cutscene subtitle specs
│       ├── pt-BR/                              # Neutral Brazilian Portuguese cutscene subtitle specs
│       ├── it/                                 # Standard Italian cutscene subtitle specs
│       ├── de/                                 # Standard German cutscene subtitle specs
│       └── srt/                                # Aegisub timing drafts (.srt)
├── tools/                                      # Build pipeline, patchers & analyzers
│   ├── build.py                                # Unified multi-lang builder (--lang en|fr|es-419|pt-BR|it|de, --strict)
│   ├── build_english_v3.py                     # Backward-compatible EN builder (delegates to build.py)
│   ├── build_english_v1.py / build_english_v2.py # Earlier builders (v1.0 / v2.0), kept for reference
│   ├── build_cd.py / create_bps_patch.py       # Working copy setup & BPS patch generator
│   ├── bec_rle.py / cd_mode1.py / png_util.py  # Custom RLE codec, Mode 1 EDC/ECC, indexed PNG I/O
│   ├── config.py / sector_patcher.py           # Paths, sector ranges, canonical timing loaders & safe patcher
│   ├── font_8x16.py / patch_8x16_engine_and_texts.py # 8x16 font engine, 48 menus, warnings & credits
│   ├── credits_layout.py                         # End Credits (#48) 20-card sprite/string layout & 32x16 packer
│   ├── patch_graphics_en.py                    # Active Battle HUD (36 copies), banners, title art
│   ├── patch_move_cards_and_cyan_hud.py        # 131 Move Cards (685 occurrences) + 22 Cyan HUDs
│   ├── patch_opening_subtitles.py              # Injects Subtitle Engine v3.5 payloads & loaders
│   ├── patch_theater_mode.py                   # Secret Theater Mode (#01..#66) & SysCard Eggs
│   ├── patch_battle_taunts.py                  # Battle Taunts engine ($9800) + 38 module patches
│   ├── patch_battle_attacks.py                 # Battle Attacks engine ($AC00) + Bank 0 hooks
│   ├── extract_scenes.py / scan_all_texts.py   # Scene/data block extraction & Shift-JIS text catalog
│   ├── extract_adpcm.py / extract_battle_taunts.py / extract_battle_attacks.py # ADPCM WAV & preview extractors
│   ├── detect_voice_timestamps.py / srt_to_subtitles.py # Local ASR timing & .srt -> JSON sync
│   ├── transcribe_jp.py                        # JP-only Whisper transcriber -> "jp" cue fields
│   ├── scan_scene_vram.py / profile_vram.lua / profile_vram_mesen.py # Static & dynamic VRAM auditors
│   ├── measure_adpcm_sync.py                   # Live MesenCE ADPCM / SUB_TIME drift measurement
│   ├── subtitle_engine.py / huc6280.py / trace_ram_range.py # Cutscene engine, disasm & RAM tracer
│   ├── validate_translation.py                 # Pre-build charset, width & max_word_length validator
│   └── legacy/                                 # Superseded fullwidth patchers
└── Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT)/ # Untouched original image (git-ignored)
```

---

## 3. Implemented Subsystems Overview

- **8×16 Half-Width Text Engine** (`tools/font_8x16.py`, `tools/patch_8x16_engine_and_texts.py`): Injected into Resident Sector 230 (engine code + glyph table, exact ranges in [HARDWARE_AND_MEMORY.md](HARDWARE_AND_MEMORY.md#resident-sector-230-58005fff-2048-bytes)) with full ASCII + French accented glyphs and Shift-JIS fallback; powers System Warnings (Sec `235`), 48 Chapter/Battle/Event menus (Sec `236–237`), and 20 End Credits cards (Sec `32085`/`32092`).
- **Battle HUD, Move Cards & Scene 32 Art** (`tools/patch_graphics_en.py`, `tools/patch_move_cards_and_cyan_hud.py`): Redrawn active Battle HUD (`bec_rle.py`) patched into all **36** Track 02 copies, **22** dimmed Cyan HUD copies (`MEL/SHT/GRD/KEP/RSH`), **131** unique Move Cards across **685** occurrences, Story Banners, and Title Screen subtitle.
- **Cutscene Subtitle Engine v3.5** (`tools/subtitle_engine.py`, `tools/patch_opening_subtitles.py`): Resident-hooked `$3545..$3FFF` engine with ADPCM `$22A3`/`$2ACA` sync, `CD_SUBQ` Redbook sync (Cha-La), zero-blink shot-cut protection, and mid-battle overlay mode — see [CUTSCENE_SUBTITLES.md](CUTSCENE_SUBTITLES.md).
- **Secret Theater Mode (`#01`–`#66`) & SysCard Easter Eggs** (`tools/patch_theater_mode.py`): Interactive sequence, taunt (`#65`), and attack (`#66`) player preserving Backup RAM save games intact.
- **Battle Move-Selection Taunts Engine** (`tools/patch_battle_taunts.py`): Patched across all **38** Track 02 move-selection modules, exposing all **118 unique voice clips** in `#65` with 60 FPS per-speaker subtitle placement — see [BATTLE_TAUNTS.md](BATTLE_TAUNTS.md).
- **Battle Attack Voice Subtitles Engine** (`tools/patch_battle_attacks.py`): Subtitles all **26 spoken dialogue clips** across the 14 battle attack modules (`$AC00..$BBFF` in Bank `$85`, sectors `17061..17062`), testable via `#66` — see [BATTLE_ATTACKS.md](BATTLE_ATTACKS.md).
- **Safe Sector Patcher & Integrity** (`tools/sector_patcher.py`, `tools/cd_mode1.py`): Enforces disjoint patch boundaries across Resident Sectors `227`/`230` and validates 100% of Mode 1 EDC/ECC checksums across all `44,390` Track 02 sectors — see [HARDWARE_AND_MEMORY.md](HARDWARE_AND_MEMORY.md).

---

## 4. Build System & Tests

### Prerequisites
- Python 3.10+ (standard library only for building; `pytest` optional for tests)
- Untouched Japanese CD image in `Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT)/` (Track 02 CRC-32: `0x493418A5`).

### End-to-End Build
```bash
# English v1.0 (default)
python3 tools/build.py --lang en
# Backward-compatible alias:
python3 tools/build_english_v3.py

# French v1.0 (falls back to EN for untranslated files; add --strict to require 100% FR)
python3 tools/build.py --lang fr

# Neutral LatAm Spanish v1.0 (falls back to EN for untranslated files; add --strict to require 100% ES-419)
python3 tools/build.py --lang es-419

# Neutral Brazilian Portuguese v1.0 (falls back to EN for untranslated files; add --strict to require 100% PT-BR)
python3 tools/build.py --lang pt-BR

# Standard Italian v1.0 (falls back to EN for untranslated files; add --strict to require 100% IT)
python3 tools/build.py --lang it

# Standard German v1.0 (falls back to EN for untranslated files; add --strict to require 100% DE)
python3 tools/build.py --lang de
```
Executes the reproducible 8-step pipeline (`8x16 Engine` -> `Graphics & Move Cards` -> `Cutscene Subtitles` -> `Theater Mode (#01..#66)` -> `Battle Taunts (38 modules)` -> `Battle Attacks (26 clips)` -> `44,390-sector Mode 1 EDC check` -> `BPS patch`), outputting `build/Dragon Ball Z (<Language>).cue` and the corresponding `.bps` patch in `patches/`.

Adding a new target language (`<lang>`): follow the end-to-end blueprint in [TRANSLATION_PLAN.md](TRANSLATION_PLAN.md).

### Experimental Multi-6 v1.0 Build (`build_multi6.py`)

> [!WARNING]
> **Status: Experimental (`v1.0`).** The **single-language ISOs (`tools/build.py --lang <lang>`) remain the primary, recommended builds**. `build_multi6.py` and `multi6/` are 100% isolated from the monolingual pipeline and do not affect its output.

```bash
# Experimental Multi-6 (0=EN, 1=FR, 2=ES-419, 3=PT-BR, 4=IT, 5=DE)
python3 build_multi6.py
```

Appends exactly `+4,500` full-ECC Mode 1 sectors (`+01:00:00`, growing Track 02 from `44,390` to `48,890` sectors = `109.66 MB`) with complete Yellow Book Reed-Solomon P/Q parity (`276 B`/sector), keeping a **standard 15-track Redump multi-bin `.cue`**. All 588 localized sectors × 5 extra languages (`2,940` sectors) live at `M6_BASE = $AD00` (`abs_sec = 44,513`), served by a cached HuC6280 `CD_READ` post-read overlay dispatcher (Bank `$86`, combined `103 B` trampoline @ `$4000`), a `21 B` BCD `+01:00:00` MSF hook on the single `CD_PLAY` call (`$423A -> $E012`), BRAM persistence (`"01DBZ_M6CFG "`), and a silent `SELECT → OPTIONS` menu (`LANGUAGE`, `SUBTITLES ON/OFF`, `THEATER MODE`). Outputs `build/Dragon Ball Z (Multi-6).cue` plus **one single legal BPS1 patch** (`patches/Dragon_Ball_Z_Multi6_v1.0.bps`, Track 02 JP → expanded Track 02 Multi-6 via `SourceCopy`).

**Known side effects & trade-offs:**
- **Slightly longer loading times on 1× optical drives / cycle-accurate emulators (non-EN languages)**: English (`LANG_ID = 0`) has zero runtime overhead; `FR/ES/PT/IT/DE` incur an extra seek within Track 02 (~`+0.4–1.0 s` on localized screens/cutscenes — ~3× faster than a Track 16 layout). Negligible on ODEs/MiSTer/fast-load emulators.
- **CD-DA TOC shift (+01:00:00)**: Tracks `03..15` shift by exactly `+01:00:00` in the disc TOC, compensated transparently at runtime by the BCD `CD_PLAY` hook at `$423A` (`CD_SUBQ` Cha-La sync uses track-relative time and is unaffected).
- **Limited test coverage**: verified in MesenCE for boot, BRAM persistence, CD-DA `+01:00:00` playback (Cha-La Track 03 & Title Track 04), `OPTIONS` ↔ Theater transitions, Cha-La 124-sector reload, and Scene 32 graphic overlays, but not full-playthrough tested across all 6 languages like the single-language builds.

### Verification Commands
```bash
# 1. Deterministic rebuild + golden SHA-256 / CRC-32 verification
python3 tests/check_golden.py

# 2. Full Python / HuC6280 VM unit test suite (93 tests)
python3 -B -m unittest discover -s tests

# 3. Standalone Battle Taunts VM tests (60 Hz hooks, per-speaker coords, passthrough)
python3 tools/patch_battle_taunts.py --test

# 4. Cutscene Subtitle Engine VM tests (Cha-La CD-DA + ADPCM scenes)
python3 tools/subtitle_engine.py
```

### Auxiliary CLI Tools
```bash
# Extract ADPCM voices (16,044 Hz) or detect speech timestamps
python3 tools/extract_adpcm.py
python3 tools/detect_voice_timestamps.py extracted/audio/<scene>.wav --export-srt translation/subtitles/srt/<scene>.srt

# Transcribe Japanese ADPCM voices into JSON "jp" fields (see JP_TRANSCRIPTION.md)
python3 tools/transcribe_jp.py --status
python3 tools/transcribe_jp.py --cutscene <scene_name> --write

# Extract Battle Taunt WAV clips + fixed illustration PNG previews
python3 tools/extract_battle_taunts.py

# Static, Beetle PCE live (SUB_ACTIVE=0), or MesenCE dynamic VRAM audit
python3 tools/scan_scene_vram.py --auto-assign translation/subtitles/en/<scene>.json
python3 -B tools/scan_scene_vram.py --verbose --export-dir extracted/jp_vram_reference
python3 -B tools/scan_jp_live_beetle.py --all --workers 4 --output-dir extracted/jp_vram_reference_live
python3 tools/profile_vram_mesen.py --frames 7500 --output extracted/vram_profile_<scene>.json

# Live ADPCM subtitle drift measurement (MesenCE)
python3 tools/measure_adpcm_sync.py both

# Pre-build localization audit (charset, pixel widths, max_word_length for compound words)
python3 tools/validate_translation.py --lang de --strict-words
```
Full authoring workflow: [CUTSCENE_SUBTITLES.md § 4](CUTSCENE_SUBTITLES.md#4-step-by-step-translation-execution).
