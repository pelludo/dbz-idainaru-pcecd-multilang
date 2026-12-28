# Translation Plan — Adding a New Language (`<lang>`)

Reusable end-to-end blueprint for localizing **Dragon Ball Z: Idainaru Son Gokuu Densetsu** (PCE-CD) into any new target language (`<lang>`, e.g. `it`, `de`, `es-ES`) from zero to a **100% `--strict`** build (**110 files**).

> Every technical specification lives in its single source of truth (see [AGENTS.md § 1](../AGENTS.md#1-where-each-piece-of-information-lives)). This document focuses strictly on the multi-language onboarding procedure, font/engine budgets, batching strategy, and validation checklist.

---

## 1. Editorial Baseline & Existing Languages

- **Currently shipped at 100% (`--strict`)**: `en` (English), `fr` (French), `es-419` (Neutral LatAm Spanish), `pt-BR` (Neutral Brazilian Portuguese), `it` (Standard Italian), `de` (Standard German).
- **Recommended editorial base**: start from **`translation/fr/`** and **`translation/subtitles/fr/`** (already refined in pacing, tone, and *keigo* fidelity) while always cross-checking the embedded Japanese **`"jp"`** (or `"original_jp"`) fields.
- **Mandatory rules**:
  - Preserve `"jp"` in every subtitle cue and `"original_jp"` in menus/system/credits ([TRANSLATION_STYLE.md § 5](TRANSLATION_STYLE.md#5-preserving-japanese-source-scripts)).
  - **Canonical timings & stable cue IDs**: Do **not** duplicate `start_sec`, `end_sec`, or `vram_sub_spr` in localized subtitle files (`translation/subtitles/<lang>/`). Keep each cue's stable `"id"` (`"c00"`, `"c01"`, …); `tools/config.py` (`load_scene_subtitles`, `load_battle_taunts`, `load_battle_attacks`) merges timings and VRAM slots from the canonical English cutscene JSONs (`translation/subtitles/en/<scene>.json`) and root `battle_taunts.json` / `battle_attacks.json` at load/build time. Reuse `speaker` and pack coordinates verbatim.
  - Keep authentic romaji character and technique names intact ([TRANSLATION_STYLE.md §§ 1–2](TRANSLATION_STYLE.md#1-attack--technique-names--keep-authentic-romaji)).

---

## 2. Phase 0 — Engine, Font & Toolchain Preparation

Complete and verify Phase 0 **before translating any content**. No HuC6280 assembly changes are required for Latin-script languages unless the 5×7 glyph count exceeds the Bubble Rasterizer cap.

### 2.1 Multi-Language Build Config
- **`tools/config.py`**:
  - Add `"<lang>"` to `SUPPORTED_LANGS`.
  - Add `"<lang>": "<Label>"` to `LANG_LABELS` (e.g. `"it": "Italian"`, producing `build/Dragon Ball Z (Italian).cue` and `patches/Dragon_Ball_Z_Italian_v1.0.bps`).
  - Add `"<lang>": "v1.0"` to `LANG_VERSIONS`.

### 2.2 Resident 8×16 Engine (System Warnings, 48 Menus, 20 Credits)
- **Hard hardware cap**: Sector 230 (`$5AB4..$5FFF`) holds exactly **113 glyphs** = 95 ASCII (`0x20..0x7E`) + **18 extended slots (`0xA0..0xB1`)** (see [HARDWARE_AND_MEMORY.md](HARDWARE_AND_MEMORY.md#resident-sector-230-58005fff-2048-bytes)).
- **`tools/font_8x16.py`**:
  - Define `<LANG>_ORDER` (18 chars: prioritize all lowercase accented letters used in mixed-case Credits, then the uppercase accented letters needed in ALL-CAPS System Warnings & Menus) and `<LANG>_MAP`.
  - Add missing 8×12 bitmaps to `GLYPHS_8X12` and route `lang.startswith("<prefix>")` in `get_ext_charset()`.
- **`tools/patch_8x16_engine_and_texts.py`**:
  - Add `"<lang>": "<field_name>"` to `lang_field` (used for `chapter_and_menus.json`).
  - Add an `elif lang.startswith("<prefix>"):` check in `unit_test_8x16_bytecode()`.

### 2.3 5×7 Subtitle Engine (Cutscenes, Battle Taunts, Battle Attacks)
- **Hard hardware cap**: The Battle Taunts **Bubble Rasterizer** (`$A000..$A7FD`, max `2,046 B` before the `$DB/$5A` cache signature) embeds the full `get_font_chars_order(lang)` table at **7 bytes/glyph**.
  - Reference budgets: `fr` (82 glyphs) = `1,950 B` (`96 B` free); `es-419` (86 glyphs) = `1,978 B` (`68 B` free); `pt-BR` (94 glyphs) = `2,034 B` (`12 B` free).
  - **Practical ceiling**: **~95 glyphs** (`70` base ASCII + up to **25** extended glyphs) without modifying HuC6280 assembly.
- **`tools/subtitle_engine.py`**:
  - Add any missing 5×7 glyphs to `RAW_FONT_5X7`.
  - Define `<LANG>_FONT_ORDER` (`_BASE_ASCII_5X7_KEYS + [...]`) and route it in `get_font_chars_order()`.
- **`tools/patch_battle_taunts.py`**:
  - Ensure `get_char_to_glyph()` resolves `subtitle_engine.get_font_chars_order(lang)` for `<lang>`.
  - Add a Bubble Rasterizer size & `encode_string` assertion for `<lang>` in `run_vm_tests()`.

### 2.4 Bitmap Pixel-Art Fonts (HUD, Story Banners, Move Cards, Theater Mode)
- **`tools/patch_graphics_en.py`**: add any language-specific uppercase diacritics (e.g. `Ñ`, `Ç`, `Ã`, `Õ`, `Ä`, `Ö`, `Ü`) to `FONT_BOLD_COND`, `FONT_BANNER_CLEAN`, and `FONT_HEADER` (all `A–Z` are already present).
- **`tools/patch_move_cards_and_cyan_hud.py`**: add the same uppercase glyphs to `FONT_CARD` (4×7) and `FONT_3X6` (3×6).
- **`tools/patch_theater_mode.py`**: `ARCADE_FONT_6X7` is strictly **7-bit pure ASCII (`0x20..0x7F`)** across all languages — no changes needed.

### 2.5 Style Guide, Directory Scaffolding & Unit Tests
- Create **`docs/TRANSLATION_STYLE_<LANG>.md`** documenting regional variant, pronouns/*keigo*, per-character registers, romaji rules, punctuation, and exact glyph sets per engine.
- Create `translation/<lang>/.gitkeep` and `translation/subtitles/<lang>/.gitkeep`.
- Add `Test<Language>Support` to **`tests/test_tools.py`** (testing `get_lang_config`, 8×16 encoding + strict rejection, 5×7 glyph order, and bitmap glyphs).
- **Phase 0 gate**: verify `pytest`, `patch_battle_taunts.py --test`, `subtitle_engine.py`, `check_golden.py` (EN bit-identical), and `python3 tools/build.py --lang <lang>` (EN fallback) all pass cleanly.

---

## 3. Phases 1–6 — Translating All 110 Files

### Phase 1 — UI, Menus, Credits, Graphics, Move Cards & Theater Mode (6 files)

Create all 6 files under `translation/<lang>/` from `translation/fr/`:

| File | Scope | Hard Constraints |
| :--- | :--- | :--- |
| `system_messages.json` | 2 System Warnings (Backup RAM, SysCard 3.0) | Exact lengths: **`128 B`** and **`108 B`**; 8×16 charset only |
| `chapter_and_menus.json` | 48 chapter/battle/event menus | Field `"<field_name>"`, `<= max_bytes`, `"original_jp"` kept; 8×16 charset |
| `credits_slots.json` | 30 `role_overrides` for End Credits (`#48`) | Fits Credits string pool (`<= 1,407 B`) & overflow (`<= 651 B`); 8×16 charset |
| `graphics_strings.json` | 6 stances, 4 buttons, 9 banners, header, title subtitle | BEC RLE slots must fit (`fits=True`); bitmap font charset |
| `move_cards.json` | 6 Cyan HUD labels + 131 Move Cards | **`<= 72 px`** per card; romaji Option A kept; `FONT_CARD`/`FONT_3X6` charset |
| `theater_catalog.json` | 64 Theater Mode sequences | **Pure 7-bit ASCII** (`0x20..0x7F`), `saga <= 12` chars, `title <= 27` chars |

*(Validate immediately with `python3 tools/build.py --lang <lang>` and inspect PNG previews in `extracted/gfx/preview/<lang>/`.)*

---

### Phase 2 — Battle Dialogue: Taunts (`#65`) & Attacks (`#66`) (2 files, 269 cues)

- **`translation/subtitles/<lang>/battle_taunts.json`**: 13 battles / 120 clips / 238 cues (from `fr/battle_taunts.json` + `"jp"`).
  - Every line must fit its pack `box_width`; every local module blob must fit **`<= 1,408 B`** (`build_module_local_blob`).
  - Keep `menu_label` (if present) pure 7-bit ASCII.
- **`translation/subtitles/<lang>/battle_attacks.json`**: 26 spoken clips / 31 cues (from `fr/battle_attacks.json` + `"jp"`).
  - Every line **`<= 192 px`**; assembled engine + string pool **`<= 4,094 B`** (`build_attack_engine_and_data`).
  - Keep `menu_label` pure 7-bit ASCII (`<= 27` chars for `#66` Theater submenu).

---

### Phases 3–6 — Cutscenes (102 files, 819 cues, 4 Parallel Batches)

Copy the cue skeleton from `translation/subtitles/fr/<scene>.json` (`"id"`, `speaker`, `"jp"`, top-level metadata — omitting `start_sec`, `end_sec`, and `vram_sub_spr`, which are merged from `en/<scene>.json` by `"id"`) into `translation/subtitles/<lang>/<scene>.json`. Because batches touch disjoint files, **Phases 3–6 can be translated in parallel**:

| Phase | Batch | Files | Cues | Prefixes / Notes |
| :--- | :--- | :---: | :---: | :--- |
| **Phase 3** | **Lot A** | 18 | 158 | `opening_*` (4, 38 — **keep karaoke `line1` EN/romaji intact** in `opening_chala.json`), `prologue.json` (1, 19), `tao_*` (7, 49), `tien1_*` (6, 52) |
| **Phase 4** | **Lot B** | 21 | 185 | `daimao1_*` (3, 20), `daimao2_*` (7, 52), `budokai23_*` (4, 48), `tien2_*` (2, 22), `piccolojr_*` (5, 43) |
| **Phase 5** | **Lot C** | 26 | 209 | `vegeta_*` (10, 68), `namek_*` (16, 141) |
| **Phase 6** | **Lot D** | 37 | 267 | `cellgames_*` (16, 153), `ending_*` (5, 54), `defeat_*` (12, 42), `syscard_egg_*` (4, 19) |

#### Known Hardware Bottlenecks to Watch
1. **Standard line width**: **`<= 192 px`** (`subtitle_engine.measure_line_px(line)`).
2. **`full_outline` mode (`syscard_egg_1..4.json`)**: capped at **8 sprites = `<= 128 px` per line** to prevent 16-sprite-per-scanline overflow — split longer lines cleanly across `line1`/`line2`.
3. **Tight 2,747 B payloads**: `opening_chala.json`, `prologue.json`, `daimao2_intro_p2.json`, `namek_freeza_ground_ev.json`, and `cellgames_intro_p2.json` sit closest to the `2,747 B` Work RAM ceiling (especially for languages ~5–10% longer than French). Always validate with the real `patch_opening_subtitles.ADPCM_SUBTITLE_SCENES` loop.

---

## 4. Phase 7 — Automated Audit, `--strict` Build & Documentation

### 4.1 Automated Audit Across All 110 Files
Before running the final build, run `python3 tools/validate_translation.py --lang <lang> --strict --strict-words` (plus a `"jp"` fidelity check vs `fr/`) verifying:
- **Completeness**: 6 files in `translation/<lang>/` + 104 files in `translation/subtitles/<lang>/` = **110 files**.
- **Charset & widths**: 0 characters outside `get_font_chars_order("<lang>")` / 8×16 / bitmap / ASCII tables; all lines `<= 192 px` (`<= 128 px` on `syscard_egg_*`), `<= box_width`, `<= 72 px`.
- **Source fidelity**: 100% exact match of `"jp"` / `"original_jp"` and cue counts vs `fr/`.
- **Language-specific checks**: romaji Option A consistency, punctuation rules (spacing, inverted marks), and forbidden pronouns/slang defined in `TRANSLATION_STYLE_<LANG>.md`.

### 4.2 Full Verification Suite
```bash
# 1. Full end-to-end strict build (0 EN fallback, 44,390-sector Mode 1 EDC, verified .bps)
python3 tools/build.py --lang <lang> --strict

# 2. Non-regression & VM unit tests
python3 tests/check_golden.py
python3 -m pytest tests/test_tools.py
python3 tools/patch_battle_taunts.py --test
python3 tools/subtitle_engine.py
```

### 4.3 Documentation Synchronization
Update in the same turn/commit (per [AGENTS.md § 3](../AGENTS.md#3-documentation-update-matrix)):
- **`AGENTS.md`**: add `docs/TRANSLATION_STYLE_<LANG>.md` to § 1.
- **`docs/DEVELOPMENT.md`**: add `<lang>/` to § 2 Repository Layout and `--lang <lang>` to § 4 Build Commands.
- **`README.md`**: add `Dragon_Ball_Z_<Label>_v1.0.bps` (`--lang <lang>`) to the 100% `--strict` languages line.
