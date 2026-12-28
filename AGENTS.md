# agent.md — Entry Point for AI Agents

English fan translation of **Dragon Ball Z: Idainaru Son Gokuu Densetsu** (PC Engine CD, HuC6280). Python tooling rebuilds a patched Track 02 from the untouched Japanese image. End-user readme: [README.md](README.md). Layout, build & test commands: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

This file holds **rules and navigation only**. Every technical fact lives in exactly one place (see map below) — link to it, never copy it.

---

## 1. Where Each Piece of Information Lives

| Need | Single source of truth |
| :--- | :--- |
| Repo layout, subsystems overview, build / test / CLI commands | [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) |
| End-user info: what the patch does, how to patch, Theater Mode, coverage summary | [README.md](README.md) |
| Memory maps (resident sectors `227`/`230`, Work RAM, Track 02 free sectors), hardware constraints, emulator test matrix | [docs/HARDWARE_AND_MEMORY.md](docs/HARDWARE_AND_MEMORY.md) |
| Cutscene engine, VRAM profilers, **authoring protocols**, workflow, per-scene status catalog | [docs/CUTSCENE_SUBTITLES.md](docs/CUTSCENE_SUBTITLES.md) |
| Battle taunt engine, `battle_taunts.json` schema, `#65` controls, per-clip status | [docs/BATTLE_TAUNTS.md](docs/BATTLE_TAUNTS.md) |
| Battle attack engine, `battle_attacks.json` schema, `#66` controls, 26-clip inventory | [docs/BATTLE_ATTACKS.md](docs/BATTLE_ATTACKS.md) |
| Wording: romaji techniques & names, forms of address, punctuation, width limits | [docs/TRANSLATION_STYLE.md](docs/TRANSLATION_STYLE.md) |
| French wording: Perfect Edition keigo, romaji names, FR typography | [docs/TRANSLATION_STYLE_FR.md](docs/TRANSLATION_STYLE_FR.md) |
| Spanish (`es-419`) wording: Neutral LatAm, FR+JP base, romaji names, ES typography | [docs/TRANSLATION_STYLE_ES.md](docs/TRANSLATION_STYLE_ES.md) |
| Portuguese (`pt-BR`) wording: Neutral PT-BR, FR+JP base, romaji names, PT typography | [docs/TRANSLATION_STYLE_PT.md](docs/TRANSLATION_STYLE_PT.md) |
| Italian (`it`) wording: Standard IT (Star Comics Perfect Edition), FR+JP base, romaji names, IT typography | [docs/TRANSLATION_STYLE_IT.md](docs/TRANSLATION_STYLE_IT.md) |
| German (`de`) wording: Standard DE (Hochdeutsch, Carlsen Manga), FR+JP base, romaji names, Komposita & `max_word_length` | [docs/TRANSLATION_STYLE_DE.md](docs/TRANSLATION_STYLE_DE.md) |
| Adding a new language: engine prep & 7-phase translation blueprint (110 files → `--strict`) | [docs/TRANSLATION_PLAN.md](docs/TRANSLATION_PLAN.md) |
| Japanese voice transcription (`"jp"` fields) & Whisper settings | [docs/JP_TRANSCRIPTION.md](docs/JP_TRANSCRIPTION.md) |
| History of fixes / root-cause reports | [docs/CHANGELOG.md](docs/CHANGELOG.md), `git log` |
| Paths & constants in code | `tools/config.py` |
| Cutscene sector allocation registry | `translation/subtitles/scenes.json` |

---

## 2. Mandatory Rules

1. **Keep docs in sync, in the same turn/commit**, using the matrix in § 3. Never duplicate a fact across files; add a link instead.
2. **Never modify the original image** (`Dragon Ball Z - Idainaru ... (FABT)/`). Everything is rebuilt from it; ROM/CD data, `build/` and `mesen/` are git-ignored and must never be committed.
3. **Patch sectors only through `tools/sector_patcher.py`** (disjoint ranges, automatic Mode 1 EDC/ECC). Respect the ranges and constraints in [HARDWARE_AND_MEMORY.md](docs/HARDWARE_AND_MEMORY.md) — read § 3 there before touching machine code.
4. **Take paths/constants from `tools/config.py`**; never hardcode them.
5. **Cutscene subtitles**: follow the 5 protocols in [CUTSCENE_SUBTITLES.md § 3](docs/CUTSCENE_SUBTITLES.md#3-mandatory-engineering-protocols-cutscenes) (notably: never trust ASR blindly, never overwrite `scenes.json` from a stale snapshot, inspect Bank 0 first).
6. **Wording** follows [TRANSLATION_STYLE.md](docs/TRANSLATION_STYLE.md) (including preserving `"jp"` transcriptions when checking or editing dialogue from Japanese audio).
7. Don't touch `tools/legacy/` or `build_english_v1.py` / `build_english_v2.py` unless explicitly asked.

---

## 3. Documentation Update Matrix

| When you… | Update |
| :--- | :--- |
| Translate / retime a cutscene | Catalog row in `CUTSCENE_SUBTITLES.md § 5` → summary table in `README.md` |
| Translate battle taunts / add pack coordinates | Inventory & status in `BATTLE_TAUNTS.md § 6` (+ coordinates table § 3) → `README.md` summary |
| Translate battle attacks / update `#66` | Inventory & schema in `BATTLE_ATTACKS.md § 4` → `README.md` summary |
| Allocate RAM, VRAM or Track 02 sectors | `HARDWARE_AND_MEMORY.md § 2` (only there) |
| Discover a hardware quirk / constraint | `HARDWARE_AND_MEMORY.md § 3` |
| Change an authoring procedure or tool CLI | `CUTSCENE_SUBTITLES.md §§ 2–4` (and `DEVELOPMENT.md` command list) |
| Add / rename a tool or folder | `DEVELOPMENT.md` Repository Layout |
| Add a naming / wording rule | `TRANSLATION_STYLE.md` |
| Add a new language (`<lang>`) | Follow `docs/TRANSLATION_PLAN.md` → add `TRANSLATION_STYLE_<LANG>.md`, update `AGENTS.md § 1`, `DEVELOPMENT.md`, `README.md` |
| Fix a notable bug (root cause worth remembering) | Entry in `CHANGELOG.md`; fold any durable rule into the topic doc |
| Bump the patch version | `tools/config.py` (`PATCH_OUT`), `README.md`, `tests/golden.json` |

---

## 4. Definition of Done

Run the verification commands listed in [DEVELOPMENT.md § 4](docs/DEVELOPMENT.md#4-build-system--tests) (golden rebuild, pytest, taunt VM tests, subtitle engine VM tests). If the output intentionally changes, refresh `tests/golden.json`. Commit messages follow `vX.Y: summary` or `Task N.M: summary`.

---

## 5. Known Documentation Gaps

- `verify_battle_taunts.lua`, referenced by test `TC-06` in [HARDWARE_AND_MEMORY.md § 4](docs/HARDWARE_AND_MEMORY.md#4-hardware--emulator-verification-matrix), is not in the repository.
- `freeza1c` in [BATTLE_TAUNTS.md § 6](docs/BATTLE_TAUNTS.md#6-complete-inventory-13-battle-groups-118-clips--38-patched-modules) lists 2 clips but 4 WAV files (3 unique), while the note below the table mentions only one `freeza1c` alias — to be reconciled with `tools/extract_battle_taunts.py`.
