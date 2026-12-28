# Changelog & Session Reports

Historical record of notable fixes. Numbers below reflect the state **at the time of the entry** (current figures live in [DEVELOPMENT.md](DEVELOPMENT.md) and the topic docs). Durable rules discovered here have been folded into [HARDWARE_AND_MEMORY.md](HARDWARE_AND_MEMORY.md) and [CUTSCENE_SUBTITLES.md](CUTSCENE_SUBTITLES.md).

For the full commit history: `git log --oneline`.

---

## v1.0

- **End Credits (`#48`) Theater Mode `RUN` exit hook**:
  - End Credits (`abs_sec = 32085`) was the only Theater Mode sequence initializing `$33 = 0`, causing its `RUN` handler at `$7F2E` (`LDA $33; BEQ $7F58`) to ignore `RUN`. Added a 17-byte hook (`tools/patch_theater_mode.py`, `sec 32088`, `$7F2E -> $7FE4`) returning to Theater Mode (`A = 1 -> $7F32 -> cmd 5 -> $5988`) whenever `TH_MODE != 0`, while keeping Story Mode credits unskippable.
- **Piccolo Jr Bank 0 `$7F66` crash fix & `#66` `#24`/`#25` / `[CUT]` label cleanup**:
  - Fixed a critical crash affecting `#17 piccolojr_s1_c16` at frame `336` in `#66` **and** Piccolo Jr's super attack in Story Mode across all 4 Piccolo Jr Bank 0 modules (`6951`, `22746`, `22753`, `22760`): `B0_HOOKS_ORIGIN = $7F66` was overwriting the `$FF` terminator of the `$43D5` explosion-fade script (`$7F2E..$7F65`). Moved `B0_HOOKS_ORIGIN` to **`$7F67`** (`153 B` @ `$7F67..$7FFF`) and added a mandatory `0x00`/`0xFF` pre-sentinel guard across all 38 modules in `tools/patch_battle_attacks.py` and `tests/test_tools.py`.
  - Clarified `#24`/`#25` labels (`#25 cell1_s3_c1` = playable `Warp Kamehameha!`, `#24 cell1_s2_c1` = `[CUT]` `Par ici, Cell!` / `Over here!`) and shortened all `[CUT]` `menu_label` strings to `<= 22` printable ASCII chars across all 6 languages so no entry is truncated (enforced in `tools/validate_translation.py` and `tests/test_tools.py`).
- **Subtitle refinements (`#47 ending_p4` `c01` & `#21 piccolojr_intro_p1` `c06`)**:
  - Shortened `#47 ending_p4` `c01` (`"今だー!"`) canonical `end_sec` from `10.5s` to `7.3s` (`5.8–7.3s`, ending right before the `7.49s` cut to Gohan's wordless scream) and aligned EN from `"Now!! Haaaaah!!"` to `"Now!!"`.
  - Refined Chi-Chi's `c06` (`"んだ!"`) tone away from rough slang across languages (`fr`: `"Ouaip !"` → `"Exactement !"`, `en`: `"Yep!"` → `"Exactly!"`, `es-419`: `"¡Ajá!"` → `"¡Exacto!"`, `pt-BR`: `"É isso aí!"` → `"Exatamente!"`, `it`: `"Già!"` → `"Esattamente!"`; `de` already `"Genau!"`).
- **Global fix for Banpresto's native `$52 == $0F` ADPCM-refill sprite drops (`DCR` auto-SATB-DMA guard)**:
  - Diagnosed 5 reported sprite-drop glitches across Daimao & 23rd Budokai (`#12 daimao1_ev1`, `#14 daimao2_ev1`, `#15 daimao2_ev2`, `#20 tien2_ev2`, `#25 budokai23_vic`) as the same **native 1994 Banpresto JP bug** (reproduced identically with `SUB_ACTIVE = 0` in Beetle PCE): an ADPCM half-buffer refill `IRQ2` stalls `($2053)` for 2–3 frames while HuC6270 `DCR` (`$0F` bit 4) auto VRAM→SATB DMA remains enabled, copying cleared/half-rebuilt SATB VRAM into internal SAT RAM.
  - Added a 19-byte hardware-accurate guard (`tools/subtitle_engine.py`, `tools/patch_opening_subtitles.py`): `SUB_VSYNC` disarms `DCR = $0000` (`ST0 #$0F; ST1 #$00`, 4 B) before `($2053)` runs, and Sector 227 `$40F1` jumps to Sector 228 `SATB_REARM_ADDR` (`$4FB9`, 15 B fitted inside the existing 63 B `$4F8A..$4FC8` slot by compacting `clr_lp`, moving `SATB_CLR_DONE` to `$4FB4`) to atomically re-arm `DCR = $0010` (`SUB_ACTIVE != 0` only) before `STZ $52; JMP $410D`. Fixes all 102 subtitled cutscenes globally across all sagas (`90/90` unit tests).
- **`#66 BATTLE ATTACKS` — `unused_in_game` (`[CUT]`) routing for 5 unused JP clips**:
  - Marked the 5 unused Banpresto ADPCM clips (`daimao_s2_c12`, `daimao_s0_c11`, `daimao_s2_c13`, `tien2_s1_c11`, and `cell1_s2_c1`) as `"unused_in_game": true` in `translation/subtitles/battle_attacks.json` (inherited by all 6 languages via `tools/config.py`), tagged them `[CUT]` in `#66`, and routed `I`/`RUN` directly to in-menu voice+subtitle preview (`am_do_voice`) so all **26/26** entries play their exact voice + subtitle (**21 Direct** + **5 `[CUT]`**). Added a static `$4758` slot-table regression test in `tests/test_tools.py` to prevent future mismatches.
- **Live Beetle PCE JP reference audit — 5 VRAM collision fixes**:
  - Cross-audited all 59 live JP cutscene sequences (`680` shots, `SUB_ACTIVE = 0`) against canonical subtitle VRAM allocations and fixed 5 real collisions in `translation/subtitles/en/` (inherited by all 6 languages): `cellgames_ev2` (root + `c00..c08` + `scenes.json`: `$5500` → `$64C0` → `$2C00`, after finding `$64C0` collided with Cell's post-ring-destruction sprites at `$6500..$66BF` after `t=28s`), `defeat_piccolojr` (`c01`: `$6C00` → `$7A80`), `defeat_daimao2` (`c01`: `$6080` → `$6500` with `compact_12_blocks=True` in `tools/subtitle_engine.py`, reusing blank Sprite 11 `$67C0` for the 4 mask sprites so block 13 `$6800..$683F` — Piccolo Daimao's raised right arm — is never overwritten), `namek_freeza_intro_p2` (`c02`: `$7A80` → `$6DC0`), and `namek_freeza_intro_p5` (`c02`: `$7A80` → `$3C80`). Verified pixel-clean in accurate Beetle PCE (`90/90` unit tests, 0 hard errors across 6 languages).
- **Battle Attack voice subtitles re-enabled (`ENABLE_ATTACK_SUBTITLES = True`)**:
  - Re-enabled all 26 spoken clips across the 14 battle attack modules in `tools/patch_battle_attacks.py` with time-sliced rendering, guarded `$60 = $30` (`b0_atk_pre` only when `TH_MODE == 4` or `ATK_SUB_ACTIVE != 0`), bounded 5-retry `CD_READ`, `$BBFE/$BBFF` signature checks, `ATK_SATB_Y = 76` (`y = 12..27`, 12 px overscan margin), and `153 B` Bank 0 hooks @ `$7F66..$7FFE` (38/38 modules).
- **22nd Budokai Victory Part 3 (`tien1_vic_p3`) Shot #3 VRAM collision & ADPCM refill phase fix**:
  - Split cue `c02` (`4.8..10.3s` at `$7A80`) into `c02` (`4.8..6.4s`, `$7A80`, Shot #2 — shortened from `6.8s` to avoid residual text in Geargrafx) and `c02b` (`7.1..10.3s`, `$2D00` / `11520`, Shot #3) across all 6 languages (`en`, `fr`, `es-419`, `pt-BR`, `it`, `de`) so subtitles no longer collide with Goku/Kamehameha sprite tiles at `$7A00..$7EC0` on Shot #3. The compound sentence (`まさか後ろにかめはめ波を放って、飛んで見事な逆転勝ち`) is split into two distinct single-line clauses (`c02` and `c02b`) synchronized with the Shot #2 → Shot #3 cut so the subtitle never disappears and reappears with identical text.
  - Added an optional 10-byte `adpcm_phase_delay` busy-wait loop immediately before `JSR $4758` in `build_adpcm_scene_loader()` (`tools/patch_opening_subtitles.py`, `pat_a` branch), set to `38` for `tien1_vic_p3` (`abs_sec = 13707`) so the `t = 7.8s` ADPCM half-buffer refill lands in the `$52 = $00` idle window instead of interrupting `$5200`. Verified `bad_52 = 0` in accurate Beetle PCE and clean in Geargrafx (`83/83` unit tests).
- **Daimao Victory Ending sprite-drop fix (`emit_satb_sub` 2× speedup + Smart `$4F8A` SATB clear)**:
  - Fixed a 2–3 frame missing-sprite glitch on Goku's top hair in `#17 Daimao: Victory Ending` (`daimao2_vic`, `D+391..393`, `t=3.7s`) where the ADPCM half-buffer refill `IRQ2` interrupted the game's `$5200` sprite emitter mid-frame (`$60=$6C`/`$68` instead of `$80`).
  - Rewrote `emit_satb_sub` (`tools/subtitle_engine.py`) as a tight 8-bit register loop (`max VSync` dropped `471 -> 296` insns, `−19 B` payload), compacted Battle HUD RCR `st6` in Sector 230 via `TII` to host `SMART_SATB_HOOK` (34 B at `$595A..$597B`), and replaced Sector 228 `$4F8A..$4FC8` with a parameterized clear (`$4F8E`, `0 B` payload growth) that skips already-overwritten subtitle slots `0..11` when `SUB_ACTIVE != 0 && SUB_VISIBLE != 0 && $5F == 0`, making VBlank + `SUB_VSYNC` ~2 scanlines faster than vanilla `$4F8A`.
- **Mid-shot black flash & accurate Beetle PCE black-screen fix (`$40C0` VBlank fallback hook)**:
  - Original bug: a 1–3 frame full-screen black flash occurring mid-illustration in cutscenes (e.g. `#17 Daimao: Victory`, `daimao2_vic` Shot 1, `dt=246..248`) whenever the resident VSync dispatcher sets `$52 = $0F` and skips `SUB_VSYNC` (`$40AD`), leaving `VDC CR` OFF after RCR Stage 2 (`y=183`) and latching HuC6270 `burst_mode` at `y=0`.
  - Regression in the first fix: `sub_rcr` Stage 3 (`RCR_Y202 = $010A`, `y=202`) passed Beetle PCE Fast, but caused a **persistent black screen during clips on accurate Beetle PCE (`mednafen_pce`)** because SATB auto-DMA at `y=192` (`1024` VDC clocks) stalls `$4F8A` VRAM writes past `RCRCount=202`, latching stale `VDCS_RR` under `SEI` which then fired Stage 0 (`cr_off`) immediately after `RTI` in VBlank and latched `burst_mode = true` at `y=0`.
  - Clean hardware-accurate fix: removed Stage 3 (`RCR_Y202`), disarmed `RCR = $0000` after Stage 2 (and after Stage 0 when `SUB_VISIBLE == 0`), compacted Battle HUD RCR `st2..st5` in Sector 230 to host an 11-byte `VSYNC_FB_HOOK` at `$597C..$5986`, and hooked resident Sector 227 `$40C0: JSR $597C` to run `SUB_VSYNC_FB` (`CODE_ORIGIN + 18`) whenever `$52 != 0`. All 6 languages fit within `MAX_PAYLOAD` (`es-419` Cha-La now has 25 B free).
- **Prologue timing recalibration, emulator compatibility & cleanup**:
  - Recalibrated all 19 canonical Prologue cues (`c00`–`c18`) in `translation/subtitles/en/prologue.json` and `translation/subtitles/srt/prologue.srt` against direct audio audit (`extracted/audio/prologue.wav`) and live Beetle PCE ADPCM clock trace (verified on iPhone RetroArch).
  - Documented the upstream `Geargrafx <= 1.6.4-11-g351c544` `ScsiController::CommandReadSubcodeQ()` bug affecting Cha-La CD-DA subtitles in `README.md`, `docs/CUTSCENE_SUBTITLES.md`, and `TESTS_A_FAIRE.md`.
  - Code cleanup: fixed unclosed JSON file handles (`tests/test_tools.py`, `tools/transcribe_jp.py` — 0 `ResourceWarning`s), narrowed bare `except:` to `except UnicodeDecodeError:` (`tools/extract_scenes.py`), and removed unused top-level imports across 12 active modules (`tools/` and `multi6/`).
- **Vagues 1–3 audit hardening & canonical timings**:
  - **Mode 1 P/Q ECC & BPS1 verification**: Ported full Yellow Book Reed-Solomon P/Q parity (`compute_mode1_ecc`, `verify_mode1_sector`) into `tools/cd_mode1.py` (deduplicated with `multi6/track16_packer.py`), fixed `SectorPatcher` dirty tracking and exception rollback, fixed `create_bps_patch.py` for `dst > src`, and added independent BPS1 decode verification in `tools/build.py`.
  - **VRAM bounds & fail-closed auditor**: Fixed illegal `vram_sub_spr = 0x0B00` on `tien1_vic_p3` cue 2 across all 6 languages (`→ 0x7A80`), added `validate_vram_sub_spr()` in `tools/subtitle_engine.py`, made `tools/scan_scene_vram.py` and `tools/profile_vram_mesen.py` fail-closed (no `+10 s`/`+8 s` extrapolation, `cmd 1`/`cmd 2` marked occupied, BAT RLE errors fail audit), and extended `tools/profile_vram.lua` past Shot 13.
  - **Gameplay & localization fixes**: Guarded `$60 = $30` behind `TH_MODE == 4` in `tools/patch_battle_attacks.py` (vanilla Story Mode), passed current-language `target_track2` without fallback to `build_battle_attack_hud_pack()` in `tools/patch_theater_mode.py`, preserved `$5C`/`$22A3` across `.wait_hud` in `preserve_ram` overlay loaders (`tools/patch_opening_subtitles.py`), and fixed `tools/validate_translation.py` for EN `system_messages.json`, `daimao2` `enemy_off = 2`, and exact `104`/`110` file counts.
  - **Mesen2 Linux support**: Compiled/installed `mesen/linux/Mesen` (dynamic `libstdc++`) and added Linux detection, `PceController` config enforcement, and `180 s` timeouts to `tools/profile_vram_mesen.py` and `tools/measure_adpcm_sync.py`.
  - **Canonical timings (Option 1)**: Added fail-closed cue-ID merge loaders (`load_scene_subtitles`, `load_battle_taunts`, `load_battle_attacks`) in `tools/config.py`, added stable `"id"` (`c00`, `c01`, …) across all 102 cutscenes, `battle_taunts.json`, and `battle_attacks.json`, stripped duplicated localized `start_sec`/`end_sec`/`vram_sub_spr` (4,100 cutscene + 1,190 taunt + 155 attack duplicates removed), reconciled `scenes.json` & `prologue.srt`, and aligned `ending_p4` cue 1 to `10.5 s` across all 6 languages (to verify in-game per `TESTS_A_FAIRE.md`).
  - **Code review hardening**: Wrapped `JSR SUB_INIT` + `wait_hud` anchor restore in `SEI`/`CLI` inside `preserve_ram=True` overlay loaders (`214 B → 216 B`, `BEQ +8` lands on `CLI`); passed `full_outline`/`preserve_ram` in payload sector pre-validation (`tools/patch_opening_subtitles.py`); unified CD-DA/ADPCM audit branch in `tools/scan_scene_vram.py` so CD-DA collisions fail `--check` and respect `parse_errors_all`; blocked writes to localized non-`en` subtitle JSONs in `scan_scene_vram.py`, `profile_vram_mesen.py`, and `srt_to_subtitles.py`; included root `battle_taunts.json` / `battle_attacks.json` in EN validation (`106` files); hardened `tools/config.py` merge checks (cue ID order, missing canonical file, battle keys, clip IDs, centralized `packs` inheritance, `n_sec`/`satb_y` inheritance); upgraded `multi6/verify_multi6.py` to full `verify_mode1_sector()` on modified original sectors; cleaned up `create_bps_patch.py` and remaining direct JSON readers (`subtitle_engine.py`, `patch_theater_mode.py`).
- **Standard German (`de`) 100% `--strict` localization**: Added complete German (*Hochdeutsch*, Carlsen Manga tone) support across all **110 files** (`translation/de/` + `translation/subtitles/de/`, 1,089 cues), 7 German glyphs (`ä ö ü ß Ä Ö Ü`) in 8×16 (`GERMAN_ORDER`), 5×7 (`DE_FONT_ORDER`, 77 glyphs, 133 B free in Bubble Rasterizer), and bitmap fonts (`Ä Ö Ü`), reusable pre-build validator `tools/validate_translation.py` with `max_word_length` *Komposita* check, style guide `docs/TRANSLATION_STYLE_DE.md`, and verified `patches/Dragon_Ball_Z_German_v1.0.bps`.
- **`v1.0` release**: Unified `v1.0` versioning across all 6 single-language patches and the experimental Multi-6 build.
- **Repository cleanup**: Moved `move_cards_catalog.json` into `translation/`, excluded generated `extracted/` assets and `.bps` binaries from Git via `.gitignore`, and added `LICENSE` (MIT) and CI tests.

---

9. **End Credits (`#48`, Sector `32085..32092`) Full Romaji Names & 4 Display Bug Fixes (`credits_layout.py`, `patch_8x16_engine_and_texts.py`, `translation/fr/credits_slots.json`)**:
   - **Root cause**: Original End Credits mapped each Japanese kanji cell (`16×16`) 1:1 to 2 half-width 8×16 chars (`$59D2`) without updating the metasprite tables (`$8000..$9248`), truncating 2–4 kanji names to 4–8 chars (`Chi2`, `Makoto`, `Ryo H.`, `Hikaru`, `Minaguc.`, `Shiraka.`, `K.Shima.`, etc.) and leaving 8–16 px mid-word kanji gaps (`T.Ao  no`, `M.Ta naka`, `Furu  ya`).
   - **4 display bugs fixed**:
     1. `$6334`: `c=4..8` (`オディレク`) were unused in `Obj 15`, cutting `"Audio Director"` / `"Dir. Audio"` to `"Audio Di"` / `"Dir. Aud"`.
     2. `$64B5`: `c=56..57` (`ゴリ`) were unused in `Obj 18`, cutting `"Music"` / `"Musique"` to `"c"` / `"que"`, and splitting `"CHA-LA HEAD-CHA-LA"` and `"Z Sound Project"` mid-word across lines.
     3. `$6287`: `c=28` (`司` of `佐々木浩司` Koji Sasaki) was at the end of the string, displaying `H.Sasakii` and `N.Isshik` instead of `K. Sasaki` and `N. Isshiki`.
     4. `$6205`/`$6224`: `鈴木永康` corrected from `H.Suzuki` to `N. Suzuki` (Nagayasu Suzuki).
   - **Fix**: Added `tools/credits_layout.py` to expand sprites in-place to `32×16` (`ATTR=$0180`, even VRAM cell enforced) with contiguous `X` coordinates, repack 19/20 metasprite objects in place, and pack overflow strings + `Card 18` (`$63FE`) `sub1` into Sector `32092`'s `651 B` free tail (`$9D75..$9FFF`) using `Initial. Surname` (`Option A`) across all 20 cards in EN & FR.

---

### `#66 BATTLE ATTACKS` Full Scene Launcher & Bank `$51+$01` Relocation

1. **Full Deterministic Battle Attack Scene Launch from `#66` (`patch_theater_mode.py`, `patch_battle_attacks.py`, `patch_battle_taunts.py`)**:
   - **`I` / `RUN`** in `#66 BATTLE ATTACKS` now launches the **complete battle attack scene** (backgrounds, sprites, animation, SFX/voice, 60 Hz subtitles) deterministically without Bank 1 RNG: pre-initializes `$3D55`, `$3D63`, `$3D64`, the battle actor heap (`$3555..$3754`, `$301C/$301D = $3755`), 64 free actor slots (`$32E0/$33E0 = $FF`), and Battle VDC/RCR (`$58AD`), then jumps via Bank 0 `b0_atk_entry` (`$6011 -> $7F70`) directly to `$6014`.
   - **`SELECT`** preserves the instant in-menu voice + subtitle preview; **`II`** returns to the main Theater Mode menu.
   - Both natural scene completion (`$264B != 0`) and `RUN` / `II` early exit return cleanly to `#66` via `atk_menu_desc` in Bank `$51 + $01`.
2. **Bank `$51 + $1D` (`$85`) Overwrite Bug Fix (`patch_battle_attacks.py`)**:
   - Auditing `cmd 1B` across all 10 attack modules revealed that 7/10 battles (`tien1`, `tien2` = 110 sectors; `daimao2`, `freeza1` = 111 sectors; `piccolojr`, `vegeta`, `cell1` = 112 sectors) fill Bank `$51 + $1D` (`$85`) up to `$B000..$C000`, overwriting the previous `$AC00..$BBFF` attack subtitle engine.
   - Relocated the Shared Battle Attack Engine (`17061..17062`) to **CD RAM Bank `$51 + $01` (`$69`)** (free once `$6014` `cmd 1B` finishes), replaced the Work RAM `$2680..$26B2` trampoline with self-contained Bank 0 hooks (`$7F70..$7FF2`, `131 B` across all 38 modules), and removed `ti_load_atk` coupling from `patch_battle_taunts.py`.
3. **Battle Attack Visual, Subtitle & Animation Fixes (`patch_theater_mode.py`, `patch_battle_attacks.py`, `battle_attacks.json`)**:
   - Fixed `#66` menu bleed by clearing VCE `$000..$1FF` and full VRAM `$0000..$7FFF` in `am_launch_scene`, zeroing `$52`/`$2F01..$2F04`, and moving Display ON (`$42F4`) from `b0_atk_load` (`$6051`, before `$8000` loads VRAM) into `atk_vsync` (`$AC03`, once `$6061` is running), plus Display OFF (`$4300`) on `av_scene_exit`.
   - Fixed corrupted arena BAT/sprites by calling `JSR $4721` (SATB at `$7F00`, `$5E = $7F`) instead of `$5E = $0F` (`$0F00`, which collided with the battle arena BAT loaded at `$0100..$30FF`).
   - Moved Battle Attack subtitle VRAM from `$58C0..$5BBF` (which collided with Actor 1's dynamic sprite double-buffer `$5800..$5C1F` in both `#66` and Story Mode) to **`$6C00..$6EFF`** (`ATK_PAT0 = $0360`), 100% free across all 14 attack modules and Battle HUD (`4502`).
   - Corrected `attack_id_3d55` and `side` across `battle_attacks.json` (removing `0` IDs and fixing player/enemy sides verified against Bank 5/6 timelines and Bank 2 distance tables; 5 unreferenced ADPCM clips launch a valid fallback battle scene on `I/RUN` and play exact voice+subtitle on `SELECT`).
   - Verified in live MesenCE (`--testRunner`, 11/11 tests + PNG visual inspection across `Tao1`, `Tien1`, `Daimao`, `PiccoloJr`, `Vegeta`, `Freeza1`, `Cell1`, and `SELECT` preview).
4. **Battle Attack Subtitles Disabled in Builds (`ENABLE_ATTACK_SUBTITLES = False`)**:
   - Disabled Battle Attack subtitles in EN & FR builds while preserving all translated scripts in `translation/subtitles/battle_attacks.json` and keeping `#66 BATTLE ATTACKS: SCENE TEST` in **scene-launch-only mode** (`build_bank0_launcher_only_hooks`, `112 B` @ `$7F70..$7FDF`, returning to `#66` via `b0_menu_desc` `$80 = 0x00`; sectors `17061..17062` and `JSR $4813` left untouched so Story Mode stays 100% vanilla).
   - Verified in live MesenCE (`--testRunner`, 6/6 launcher-only tests + PNG visual inspection confirming zero subtitles and zero menu bleed).
5. **Authentic Animated Per-Battle Battle HUD in `#66 BATTLE ATTACKS` (`patch_theater_mode.py`, `patch_battle_attacks.py`, Sectors `44376..44383`)**:
   - Added `build_battle_attack_hud_pack()` packing the shared 64×4 HUD BAT (stamped with full cyan HP `0xA72B` and full double-thick red Ki `0xA732` left / `0xA736` right), shared `$7000..$74FF` HUD BG tiles (`2,560 B`), translated EN/FR HUD sprites (`$7800` `WAIT`, `$7980` `MELEE`, `$7B80` edge masks) + SPR Palettes `13..14` (`$1D0..$1EF`, 100% free across all 9 attack modules), and 9 per-battle entries (`1,280 B` stride: Left Portrait `$7600`, Right Portrait `$7700`, BG Palettes `6..10` `$060..$0AF`) into free trailing sectors `44376..44383` (`8` sectors).
   - Added `build_hud_vsync_tick_blob()` in Work RAM `$2680..$274D` (called by `b0_atk_vsync` via `JSR $2680`, `115 B` @ `$7F70..$7FE2` when `TH_MODE == 4` & `ATK_IN_SCENE == 1`), emitting `WAIT`, `MELEE` L/R, and 4 edge-mask sprites into `s00..s06` (replacing the 7 invisible `32×64` blocker sprites) and rotating BG Palette 7 (`$071..$07E`, orange/yellow & blue/cyan rings) at 20 Hz.
   - Verified in live MesenCE (`--testRunner`) across both **EN & FR** (`Tao1`, `Tien1`, `Vegeta`, `Cell1`): `BG7_ANIM_DIFF_COLORS: 14/14`, crisp `WAIT`/`MELEE` on SPR Palettes `13..14`, zero bar overflow, authentic per-battle portraits, double-thick Ki bars, and intact animations.
6. **Battle Attack Subtitles Re-Enabled in English Build (`ENABLE_ATTACK_SUBTITLES = True`, `ATK_SATB_Y = 231`)**:
   - Re-enabled Battle Attack voice subtitles (`26` spoken clips, `2,987 / 4,096 B` in sectors `17061..17062`, `131 B` Bank 0 hooks @ `$7F70..$7FF2`) and added `JSR $2680` inside `atk_vsync` (`TH_MODE == 4` & `ATK_IN_SCENE == 1`) so `#66` keeps running the animated Battle HUD alongside subtitles.
   - Adjusted `ATK_SATB_Y` from `224` (`y = 160..175`) to **`231`** (`y = 167..182`), and moved Battle Attack subtitles to true foreground **`s00..s11` (`ATK_SATB_OFF = 0x00`)** via `b0_atk_pre` (`$6061` setting `$60 = $30` across all 38 modules, shifting `#66` HUD sprites to `s12..s18` and battle actors to `s20..s63`), so subtitles always render strictly in front of all fighters, shadows, auras, and beams.
   - Verified in live MesenCE on the English build (`Tao1`, `Tien1 #5`, `Daimao`, `Cell1`, `SELECT` preview): crisp foreground subtitles in front of shadows, `BG7_ANIM_DIFF_COLORS: 14/14`, intact Battle HUD, zero menu bleed, zero palette clash.
7. **Battle Attack Subtitles Moved to Top of Screen with 8-Direction `full_outline` (`ATK_SATB_Y = 72`, `patch_battle_attacks.py`)**:
   - **Root cause of remaining shadow flicker**: Even with foreground `s00..s11`, placing 12 subtitle sprites at `y = 167..182` collided with fighters' legs + floor shadows (`5..8` cells) on `y = 167..171` (`17..20 > 16` sprite cells/scanline VDC limit), causing the VDC to drop lower-priority shadow sprites.
   - **Fix**: Moved combat subtitles to the top of the screen (**`ATK_SATB_Y = 72`**, `y = 8..23`, 0 fighter/shadow sprites; keeping `ATK_MENU_SATB_Y = 231` for `$5E == $0F` `#66` `SELECT` preview), ported the SysCard 3.0-style **8-direction 1 px black `full_outline`** (`1-line` rows `4..10`, `2-line` rows `1..7` & `8..14` with `p1_ov0`/`p1_ov1` overlap merge) for crisp legibility over bright sky/clouds, and added dynamic horizontal sprite trimming (`fo_spr_first`/`fo_spr_cnt`, zero-Y'ing unused slots; `3,440 / 4,096 B` in sectors `17061..17062`).
   - Verified in live MesenCE on the English build (`Tao1`, `Tien1 #5`, `Daimao`, `Cell1`): **0 shadow flicker**, crisp 8-direction black outline on bright sky/clouds, dynamic trimming (`8` active / `4` zeroed sprites on tested 2-line cues), and intact animated HUD.
8. **Battle Attack Explosion FX VRAM Collision Fix (`$6C00..$6EFF` → `$7C00..$7EFF`, `patch_battle_attacks.py`)**:
   - **Root cause**: Explosion/impact FX in battles such as `#10` (`daimao_s1_c17`, mod `3574`) and `#25` (`cell1_s3_c1`, mod `8011`) overwrite VRAM `$6C00..$6EFF`, causing yellow/flipped subtitle fragments to appear inside explosions.
   - **Fix**: Relocated `ATK_VRAM_SPR` from `0x6C00` to **`0x7C00`** (`$7C00..$7EFF`, `ATK_PAT0 = 0x03E0`, `pat_lo = 0xE0..0xF6`), strictly above Battle HUD sprites (`$7800..$7BFF`) and below SATB (`$7F00..$7FFF`).
   - Verified in live MesenCE on `#10` (`daimao_s1_c17`) and `#25` (`cell1_s3_c1`) across full explosion frames (`ALL_7C00_PASS`, `0` SATB pattern collisions across `s12..s63`).
9. **French Battle Attack Translation & Full VF Build (`translation/subtitles/fr/battle_attacks.json`, `build.py --lang fr`)**:
   - Translated all `26` Battle Attack spoken clips directly from Japanese (`"jp"`) into French following `docs/TRANSLATION_STYLE_FR.md` (Perfect Edition *keigo* — Freeza & Cell *vouvoiement*, Goku/Daimao/Vegeta/Tao *tutoiement*, romaji names/techniques, French punctuation spacing, `<= 192 px` per line, ASCII `#66` `menu_label` `<= 25` chars; engine + data `3,454 / 4,096 B`).
   - Built `Dragon_Ball_Z_French_v1.0.bps` (`1,080` modified sectors, 100% valid Mode 1 EDC, `FR coverage: 110 translated, 0 fallback EN`) and verified visually in MesenCE (`fr_tao1`, `fr_daimao`, `fr_freeza1`, `fr_cell1` — `ALL_FR_ATTACKS_PASS`).
10. **Battle Attack `#66` Timeline Cutoff Fixes (`#18` Vegeta `38 → 40`, `#23` Freeza `32 → 38`, `#16` Tenshinhan #2 `36 → 32`)**:
   - **Root cause**: Live MesenCE `$4813` audit across `#66 BATTLE ATTACKS` revealed that `#18` (`vegeta_s1_c12`, `$3D55 = 38`) triggered `c12` at `f17` (`20 Hz`) only to be overwritten `3` frames (`0.15 s`) later by SFX `c2`, cutting off the spoken voice before it could be heard. Similarly, `#23` (`freeza1_s1_c17`, `$3D55 = 32`) was cut off after `6` frames (`0.30 s`) by `c12`.
   - **Fix**: Updated `attack_id_3d55` in both EN and FR `battle_attacks.json` (`#18`: `38 → 40` Gyarikku Ho, plays `c12` uninterrupted for `97` 60 Hz frames = `1.62 s`; `#23`: `32 → 38`, plays `c17` uninterrupted for `58` 60 Hz frames = `0.97 s`; `#16`: `36 → 32`). Rebuilt both EN & FR and verified live in MesenCE (`FIXED_3_PASS`).
11. **Battle Attack Subtitles Disabled Across All 6 Language Builds (`ENABLE_ATTACK_SUBTITLES = False`)**:
   - Disabled Battle Attack voice subtitles in `tools/patch_battle_attacks.py` (`126 B` launcher-only Bank 0 hooks @ `$7F70..$7FED` across 38 modules; `#66` scene launcher + animated Battle HUD kept active; all translated scripts preserved).
   - Rebuilt all 6 languages (`en`, `fr`, `es-419`, `pt-BR`, `it`, `de`) cleanly with 100% valid Mode 1 EDC, updated `tests/golden.json` (`MATCH`), and verified `pytest tests/` (`64 passed`).

---

### Cutscene Stage 0 RCR Bottom-Left 1 px Flicker Fix (`LDX #52` → `LDX #42`)

1. **Root cause**: On ~6.2% of frames (~every 43 frames), the sound driver's un-synchronized HuC6280 Timer IRQ delays entry into Stage 0 `sub_rcr` (`y = 159 → 160`) by up to +85 CPU cycles (+255 master clocks). With `LDX #52`, `STZ $0404; STZ $0405` was pushed past H-Blank into the left edge of scanline `160` (`sl=217, hc=318`), causing a 1 px-tall flicker on scenes with non-black VCE `$000` (e.g. `$1AB` green grass in Prologue `shot 6`).
2. **Fix**: Changed `LDX #52` to `LDX #42` in `tools/subtitle_engine.py`, shifting VCE `$000` blacking 60 CPU cycles (180 master clocks) earlier into early H-Blank (`sl=216, hc=1248` nominal; `sl=217, hc<=138` worst-case under Timer IRQ jitter), eliminating the scanline 160 flicker while keeping scanline 159's right edge 100% intact.

---

### Dynamic Toriyama Manga Speech Bubbles for Battle Taunts (EN & FR)

1. **`32×32` (`CGX=1, CGY=1`) 2-Sector Manga Bubble Engine (`patch_battle_taunts.py`, `battle_taunts.json`)**:
   - Replaced floating white-on-shadow `16×16` battle taunt subtitles with **Toriyama-style octagonal chamfered speech bubbles** (`19 px` 1-line, `25 px` 2-line, pure black/white ink on Palette 15, dynamic width `bw`, and 9 directional tail modes including `none` for off-screen speakers like Goku in `PICCOLO ROAR`).
   - Split the shared engine across Track 02 Sector `44388` (`$9800`, `881 B` runtime) and Sector `44389` (`$A000` in Bank `$51+$1D`, `2,048 B` bubble rasterizer + `5×7` font + `$DB/$5A` cache signature to skip redundant `CD_READ`s), using 256-word-aligned `32×32` (`CGX=1, CGY=1`, `$118F`) sprites in VRAM `$5800..$5DFF` (`PAT0 = $02C0`, stride `+8`) and fast byte-level white interior fill.
   - Configured diagonal / staggered Ennemi ↔ Joueur bubble composition across all **18 VRAM packs** (`20` pack entries), with universal EN/FR layout inheritance, string deduplication, and in-engine `[2, 254 - total_w]` horizontal clamping.
    - Fixed `X`-register clobber in `rb_vt_open_lp` (`phx`/`plx` around `clr_px_p0`/`set_px_p1`) eliminating the stray horizontal white streak on vertical-tail bubbles (`cell2`, `ffreeza`), aligned all side-tail packs to their tail side so short cues hug the speaker (`piccolojr`, `tien2`, `tao1`, `tien1`, `daimao2`, `vegeta`, `freeza1a/b/c`), and added missing Taunt `#110` (`cell1` `cell_s7_c1`, `bank=7, clip=1`).
    - Fixed ~0.5s early voice/subtitle desync before battle illustration display by deferring `AD_PLAY` (`JSR $4896`) until the end of `taunt_init` (after all `CD_READ`s and Cue 0 pre-render, anchoring `ta_prev_5c` to the exact `AD_PLAY` frame), and cached the Battle Attack Engine (`17061..17062` -> `$AC00..$BBFF` in Bank `$51+$1D`) via `$A7/$5B` at `$BBFE..$BBFF` to eliminate redundant per-turn CD seeks.

---

### Battle Event HUD Ki Bar VRAM & Work RAM Collision Fix (All 20/21 Battle Events)

1. **Garbled left Ki bar tiles & Right HP bar in mid-battle dialogue events (both Theater Mode and Story Mode)**:
   - **Work RAM overwrite before Frame 0 HUD draw (`$3545..$3FFF`)**: On Frame 0 (`$604F` / `$605B`), every battle event calls `$6301 -> $68F6`, which reads the live Battle Fighter struct pointers from `$3555,Y` / `$35D5,Y` to draw the HP & Ki bars. Previously, `build_adpcm_scene_loader(..., preserve_ram=True)` overwrote `$3545..$3FFF` via `CD_READ` *before* Frame 0 `$6301` ran, causing `$66B2` to index out-of-bounds past `$68D2,X` and write garbage tile IDs (`7D0:A` / `720:A`) into the Left Ki bar BAT. Additionally, Theater Mode left `$33E0`/`$3555`/`$35D5` zeroed when launching battle events directly.
   - **VRAM collision (`$7C00..$7DFF`)**: Live MesenCE VRAM profiling across all 21 `overlay_mode` battle events also showed active Battle HUD sprites occupying `$7C00..$7DFF` alongside a BAT tile at `$7D00..$7D0F`.
   - **Fix**:
     - Updated `build_adpcm_scene_loader` (`$7F00` for `preserve_ram=True`) to stash the pre-loaded Subtitle Engine in Super CD RAM bank `$51+$1D` (`$B000`), restore `$3545..$3FFF` with `SUB_ACTIVE = 0` while `$4758/$427F/$42BB` and Frame 0 `$6301` run (`LDA $57; BEQ -4`), and only then swap `$B000 -> $3545` and call `SUB_INIT`.
     - Initialized a clean default Battle Fighter struct (`$33E0 -> $3555/$35D5 -> $3600`, Level-1 full blue Ki + full cyan HP) in `patch_theater_mode.py` (`prep_launch_idx`).
     - Relocated all 20 affected battle events (`tao_ev1/2`, `tien1_ev1`, `tien1_vic_p1`, `daimao1_ev1`, `daimao2_ev1/2/3`, `tien2_ev1`, `piccolojr_ev2`, `vegeta_ev2`, `namek_freeza_air_ev_p1`, `namek_freeza_ground_ev`, `namek_ss_goku_vs_freeza_1/2/4`, `cellgames_ev1/2/4/6`) to verified zero/unreferenced VRAM slots below `$7000` (`0x6CC0`, `0x5C00`, `0x5500`, `0x2C00`), and strengthened `TestOverlayVramSafety` in `tests/test_tools.py` to assert `vram_sub_spr < 0x7000` for all non-`payload_only` overlay scenes.

---

### Seq 42, 44, 46 & 47 Sync, Wording & Dynamic VRAM/Sprite Fixes

1. **Seq 42 (`Cell Games: Gohan Steps In`) & Seq 44 (`Cell Games: Gohan vs Cell 2`, Parts 1–2) subtitle desyncs**:
   - Live MesenCE ADPCM sync profiling confirmed zero cumulative clock drift (`SUB_TIME` within `-0.08s..-0.40s`).
   - Desyncs were caused by early `.srt` cue timestamps (notably Seq 42 Cue 0 starting at `0.0s` during `3.2s` of Kamehameha SFX before Cell's scream at `3.3s`, and Seq 44 Part 2 cues `0.5s–0.9s` early, plus Cue 9 corrected from `"H-How could you..."` to `"H-He's changed!"`).
   - **Fix**: Re-aligned cue timestamps against DC-removed `0.1s` AC RMS audio onsets in `cellgames_ev3.srt`, `cellgames_ev5_p1.srt`, and `cellgames_ev5_p2.srt`.

2. **Seq 46 (`Cell Games: Gohan SS2!`) Opening Intro wording & dynamic VRAM collisions**:
   - **Wording alignment**: Updated `cellgames_gohan_ss2_p3` Cues 3–6 (`Bye-bye, everyone...` / `You've done so well, Gohan. / You were amazing!` / `Dad!!` / `Tell Mom I'm sorry...`) to match `opening_intro_p1.json` verbatim.
   - **Dynamic VRAM collisions**: Live MesenCE profiling revealed `cmd 1`/`cmd 2` RLE sprite uploads colliding with `$7A80` in Parts 3, 4, and 5. Reassigned per-cue `vram_sub_spr` to `$6EC0`/`$5CC0` (Part 3), `$5800` on Cue 5 trimmed to `24.4s` (Part 4), and `$4CC0` (Part 5).

3. **Seq 47 (`Final Ending`) dynamic VRAM collisions & overlay sprite-per-scanline overflow**:
   - **Overlay Mode (`ending_p1`)**: Relocated `vram_sub_spr` from `$7C00` (collided with sprites `$7B80-$7DFF` and BAT `$7D00`) to `$6CC0` (`$6010-$6FFF` free gap) and shifted `satb_y` from `225` to `229` to eliminate the `22`-cell/scanline overflow (`max_cells_y165_180 = 14 <= 16`).
   - **Letterbox Parts 3 & 4**: Relocated `ending_p3` Cue 0 to `$6CC0` and `ending_p4` Cues 0–1 to `$4CC0`, reducing live MesenCE VRAM collisions to **0** across all 5 parts.

---

### Overlay HUD VRAM Collision Fix (Seq 34, 35, 37 & 11 Others) + Seq 37 Shadow Flicker

### 1. Root causes identified

1. **Battle HUD bar overflow & portrait border text corruption (Seq 34, 35, 37, plus 11 other post-Namek `overlay_mode` scenes)**:
   - `tools/srt_to_subtitles.py` defaulted new cues' `vram_sub_spr` to `subtitle_engine.VRAM_SUB_SPR` (`31360` = `$7A80`) instead of inheriting the JSON root `vram_sub_spr` (`31744` = `$7C00`).
   - Because `subtitle_engine.py` reads per-cue `vram_sub_spr`, all cues in 14 `overlay_mode` JSONs (`namek_freeza_air_ev_p1`, `namek_freeza_ground_ev`, `namek_ss_goku_vs_freeza_1/2/4`, `cellgames_ev1/2/4/6`, `ending_p1`, `syscard_egg_1..4`) were rasterized to `$7A80..$7D7F`, overwriting Battle HUD bar and portrait/MELEE border tiles in `$7A80..$7BFF`.
   - **Fix**: Updated `tools/srt_to_subtitles.py` to inherit `data.get("vram_sub_spr", subtitle_engine.VRAM_SUB_SPR)`, corrected all 14 overlay JSONs' cue `vram_sub_spr` to `31744` (`$7C00`), and added `TestOverlayVramSafety` in `tests/test_tools.py`.

2. **Goku's shadow flickering (Seq 37, `Namek: SS Goku vs Freeza 4`)**:
   - With `satb_y = 225`, the 12 subtitle sprites (`y = 162..177`) overlapped the bottom 2 scanlines of Goku's and Freeza's ground shadows (`y = 155..163`), exceeding the HuC6270 hardware limit of 16 sprite cells per scanline.
   - **Fix**: Shifted `satb_y` from `225` to `229` in `translation/subtitles/scenes.json` for `Namek: SS Goku vs Freeza 4`, placing subtitles at `y = 166..181` cleanly between the shadows (`y = 163`) and the Battle HUD top border (`y = 185`).

---

### Full review: graphics bugs & ADPCM subtitle sync

*(Formerly `walkthrough.md` at the repo root, originally written in French.)*

### 1. Root causes identified

1. **ADPCM subtitle drift (`-2.37 s` over 25 s, `-3.30 s` over 70 s)**:
   - Disassembly of resident sector 227 (`$40AD: LDA $52; BNE $40C0`) showed that `hook_vsync` (`$40B4`) is **never called** while `$52 != 0`: the `+15 frames` overrun compensation introduced in `d4618a7` was dead code.
   - `SEI` critical sections during `AD_CPLAY` CD reads (16 sectors every 4.085 s) and RLE decompressions freeze the VSync counter `$5C` while the MSM5205 keeps playing.
   - **Fix**: System Card 3.0 hardware anchor **`$22A3`** (disassembly of `AD_CPLAY` `$E03F -> $F61F`), which advances by `40.8483` deciseconds on each 16-sector half-buffer refill. `SUB_TIME` stays locked to the physical audio with no cumulative drift.

2. **VRAM collisions & graphics bugs**:
   - `tools/profile_vram.lua` only read 896 BAT words (14 rows), miscomputed HuC6270 multi-block sprite occupancy and froze `$5E` at shot start. This polluted `extracted/vram_profile_prologue.json` and caused collisions on **18/18 cues** of *Prologue*.
   - `opening_intro_p1.json` also had 3 VRAM collisions (cues 1, 2, 3).
   - Commit `9aed9a9` had removed parallax RCR chaining (`sub_rcr_post`), the `sub_c8` guard and `STZ SUB_SAV_RCR` in `sub_c5` to save space (while ~160 bytes of dead `CD_SUBQ` code were being emitted in ADPCM payloads).

3. **Horizontal centering**:
   - `SATB_X0` restored to **`64` (`$0040`)**, the exact mathematical centering of the 192 px strip on the 256 px active display (`(256 - 192) / 2 + 32 = 64`).

### 2. Files modified

- `tools/subtitle_engine.py`: `$22A3` hardware anchor, removal of dead `CD_SUBQ` code in ADPCM mode, full restoration of `sub_rcr_post` / `sub_c5` / `sub_c8`, `SATB_X0 = 64`, updated VM tests.
- `tools/profile_vram.lua` & `tools/profile_vram_mesen.py`: full `columnCount × rowCount` BAT scan (excluding SATB `$0F00..$0FFF`), exact HuC6270 multi-block sprite computation, dynamic `$5E` read, `0.8 s` margin.
- `tools/measure_adpcm_sync.py` & `tools/trace_ram_range.py`: addresses aligned on `BASE_ADDR = $3545`, `SUB_ACTIVE = $3549`, live measurement without timeout.
- `translation/subtitles/en/prologue.json`, `translation/subtitles/en/opening_intro_p1.json`, `translation/subtitles/scenes.json`: full VRAM reassignment (**0 collisions** across the 5 scenes).
- `README.md` & `tests/golden.json`: documentation and reference hashes updated.

### 3. Verification results

- **HuC6280 VM tests (`python3 tools/subtitle_engine.py`)**:
  - *Cha-La Head-Cha-La* (CD-DA): **20/20** cues, `sub_c5`/`sub_c8`/`sub_c16` + Shenron parallax RCR self-heal **PASS**.
  - *Opening Intro P1..P3* & *Prologue* (ADPCM): **100% PASS**, including the `$5C` freeze test (-30% frames) with `$22A3` resync.
- **Live MesenCE measurement (`python3 tools/measure_adpcm_sync.py both`)**:
  - *Opening Intro Part 1*: drift at `20.88 s` reduced from `-1.64 s` to **`-0.08 s`**.
  - *Prologue*: drift at `69.62 s` reduced from `-3.30 s` to **`-0.32 s`** (zero cumulative drift).
- **VRAM audit (`scan_scene_vram.py --check`)**: **0 collisions** across the 5 scenes (*Cha-La*, *Intro P1*, *Intro P2*, *Intro P3*, *Prologue*).
- **Unit tests & build (`build_english_v3.py`, `pytest`, `check_golden.py`)**:
  - **29/29** unit tests **PASS** (suite has since grown).
  - **395/395** modified sectors with valid Mode 1 EDC/ECC.
  - `tests/golden.json` hashes **MATCH** (`Track 02 CRC32: 0xF6B721B6`, `BPS: 404278 B`).
