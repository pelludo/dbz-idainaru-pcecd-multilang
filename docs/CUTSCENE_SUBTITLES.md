# Cutscene Subtitles & VRAM Analysis Workflow

Detailed technical specification for the **Cutscene Subtitle Engine v3.5**, the **Static & Dynamic VRAM Analyzers**, the **5 Engineering Protocols**, the **Step-by-Step Translation Workflow**, and the **Complete Cutscene Sequence Catalog** (`#01`–`#65`).

See [DEVELOPMENT.md](DEVELOPMENT.md) for the project layout and build commands; [TRANSLATION_STYLE.md](TRANSLATION_STYLE.md) for wording/naming rules; [BATTLE_TAUNTS.md](BATTLE_TAUNTS.md) for in-battle move-selection taunts; and [HARDWARE_AND_MEMORY.md](HARDWARE_AND_MEMORY.md) for resident memory maps and hardware constraints.

This file is the **single source of truth** for cutscene authoring protocols and for per-sequence translation status (§ 5 catalog).

---

## 1. Reusable Cutscene Subtitle Engine v3.5

- **Files**: `tools/subtitle_engine.py`, `tools/patch_opening_subtitles.py`
- **Architecture**:
  - Written in hand-optimized HuC6280 machine code (`CODE_ORIGIN = $355C`).
  - Resident RAM memory layout (global map and neighbouring allocations — actor state `$3513..$3544`, Font BIOS scratch `$3560..$357F` — in [HARDWARE_AND_MEMORY.md § 2](HARDWARE_AND_MEMORY.md#work-ram-allocations-mpr1--f8-20003fff)):
    - `BASE_ADDR = $3545`: Load destination for `CD_READ` (`$3545..$3FFF`, 2,747 bytes).
    - Active subtitle engine runtime state resides at `$3545..$355B` (`SUB_ACTIVE = $3549`, 18 zero-initialized bytes at `$354A..$355B` cleared by `SUB_INIT`), with ADPCM clock/anchor variables embedded in the `sync_mode == 0` payload.
  - Hooked via 59-byte resident trampolines in Sector 230 (`$5A79..$5AB3`) plus an 11-byte VBlank fallback hook (`$597C..$5986`) intercepting:
    - `$40B4` (VSync hook)
    - `$40C0` (VSync fallback hook when `$52 != 0`)
    - `$40F9` (RCR scanline split hook)
    - `$410A` (RCR post-dispatch hook)
    - `$4118` (Main idle loop hook)
    - `$415F` (Scene transition / exit hook)
  - **Bounded-Retry Cutscene Loaders**:
    - CD-DA Loader (Scene 37, 57 bytes at `$7DD5`): Calls original `$427F` palette clear, executes up to 5 bounded `CD_READ` retries using a stack counter (`LDA #5; PHA`), pops counter and jumps to `SUB_INIT` on success; on give-up, leaves `SUB_ACTIVE = 0` and executes `RTS` with a balanced stack.
    - ADPCM Loader (81 bytes `patA` / 77 bytes `patB` at `$7F80`, or `$7F00` for mid-battle overlays): Executes bounded `CD_READ` before audio stream start (up to 5 retries on stack). For mid-battle overlays (`preserve_ram=True`), stashes the pre-loaded engine to Super CD RAM bank `$51+$1D` (`$B000`) and restores original battle Work RAM `$3545..$3FFF` with `SUB_ACTIVE = 0` so Frame 0 HUD init (`$6301`) reads live fighter HP/Ki pointers (`$3555,Y`/`$35D5,Y`), then swaps `$B000 -> $3545` once `$57 != 0` and jumps to `SUB_INIT`. On give-up, starts `AD_CPLAY` (`$4758`), balances stack and returns safely with `SUB_ACTIVE = 0`.
  - **Triple-Stage Scanline Interrupt (RCR) Engine**:
    - Standard letterbox cutscenes render at 160 scanlines (`VDW = $009F`). Subtitles extend to 192 scanlines (`VDW = $00BF`), leaving a 32-scanline bottom letterbox area.
    - **Stage 0 (Scanline 160)**: Turns BG OFF and SPR OFF, waits inside invisible H-Blank, and blacks out VCE color 0 (`$000`). If `SUB_VISIBLE == 0`, disarms `RCR = $0000`.
    - **Stage 1 (Scanline 168)**: Turns SPR ON to display subtitle sprites in the pitch-black letterbox bar.
    - **Stage 2 (Scanline 184)**: Turns SPR OFF at the end of the subtitle area and disarms `RCR = $0000` until VBlank (no RCR is ever armed inside VBlank).
    - **VBlank Restore (`SUB_VSYNC` at `$40B4` / `SUB_VSYNC_FB` fallback at `$40C0`)**: Restores VCE `$000`, `VDC CR` (`$4D | $C4` if Display ON), and re-arms `RCR_Y159` (or saved parallax band) on every VBlank — including frames where `$52 != 0` skips `SUB_VSYNC` — preventing HuC6270 `burst_mode` black flashes without risking stale `VDCS_RR` during SATB auto-DMA stalls.
  - **Battle Event Overlay Mode (`"overlay_mode": true`, `"satb_y": 221` or `225`)**:
    - Used for mid-battle dialogue events (full 224-line viewport `VDW = $00DF`, no letterbox black bar, live Battle HUD split by resident RCR `$58AD`).
    - Leaves RCR (`sub_rcr` passes `$57 != 0` directly to `$40FD`), `VDW`, and VCE color 0 completely untouched.
    - Renders 12 text sprites (Slots `0..11`, sets `$60 = $30`) positioned directly over the arena (`SATB_Y = 221..229`) with white foreground (`$1F1 = $1FF`, `$1F3 = $1FF`) and a crisp 1px down + down-right black drop-shadow rasterized into Sprite Plane 1 (`$1F2 = $000`). VRAM `$7000..$7EFF` is reserved by the Battle HUD (BG tiles, Ki bar sprites at `$7C00..$7DFF`, and BAT tile `$7D00`); battle events must use verified zero/free VRAM slots below `$7000` (e.g., `$6CC0`, `$5C00`, `$5500`, or `$2C00`).

### Synchronization Modes
- `sync_mode = 0` (ADPCM story cutscenes): High-precision unfrozen fractional VSync clock synchronized directly with physical MSM5205 playback.
  - **Physical Audio Start Loader Chaining (`$7F80`)**:
    - Standard `patA` modules (`include_init_calls=True`, 81 B): `CD_READ -> JSR $4758 -> JSR $427F -> JSR $42BB -> JSR SUB_INIT -> JMP $4118`, starting `SUB_TIME` at frame 0 at the exact CPU cycle audio starts playing and interrupts are unmasked.
    - Pre-IRQ `patB` modules (`include_init_calls=False`, 77 B, e.g. Seq 07 Part 2 sector 13195 where Bank 0 calls `$427F/$42BB` before jumping to `$7F80`): sets `$52 = 2` to pause the resident VSync script dispatcher during `CD_READ`, calls `JSR SUB_INIT` (hooking `$43D5` and arming `RCR_Y159`) before `STZ $52 -> JSR $4758 -> JMP $4118` so Shot #0 never runs with the bottom bar unmasked, while `sub_started` still waits cleanly for ADPCM playback (`$180D/$180C`).
    - Deferred-ADPCM `patC` modules (`call_adpcm=False`, 76 B, e.g. Seq 39 Parts 2–3 sectors 18219/18347 where `JSR $4758` is deferred into VSync Shot #0): `CD_READ -> JSR $427F -> JSR SUB_INIT -> JSR $42BB -> JMP $4118`, hooking `$43D5` before `$42BB` unmasks IRQs while `sub_started` waits for `$4758` to start ADPCM playback.
  - **Hardware `$22A3` ADPCM Anchor Across `SEI` Freezes**: During `SEI` critical sections (16-sector `AD_CPLAY` CD refills and RLE decompressions), CPU VSync counter `$5C` freezes for 15–30 frames while the MSM5205 chip plays continuously. The engine pairs the `$2ACA` fractional VSync clock with a **System Card 3.0 BIOS `$22A3` hardware sector anchor** (advancing by `40.8483` deciseconds per 16-sector half-buffer refill) to eliminate cumulative drift across long cutscenes.
  - Drives deciseconds with a 16-bit fractional accumulator (`K = $2ACA = 10,954`, yielding exact `59.8284 fps` matching PCE NTSC `59.826 Hz`).
- `sync_mode = 1` (CD-DA songs): Polled at ~15 Hz via hardware `CD_SUBQ` (`$E01E`) reading minutes/seconds/frames directly from optical disc Redbook subcode, calibrated to audio playback time and using 16-bit minute math.
  - **Known emulator bug (`Geargrafx <= 1.6.4-11-g351c544`)**: `opening_chala` is the sole cutscene using `sync_mode = 1` (`CD_SUBQ` `$E01E`). In Geargrafx `1.6.4-11-g351c544` (`src/scsi_controller.cpp`, `CommandReadSubcodeQ()`), `current_lba` read `m_cdrom_media->GetCurrentSector()` (Track 02 data) instead of `m_cdrom_audio->GetSubcodeLBA()` (Track 03 audio), and `lba_offset` used an inverted subtraction (`GetFirstSectorOfTrack() - current_lba`), so `subq_buf[2]` never matched Track `03`. Fixed upstream in `drhelius/Geargrafx` `master`; unaffected on real hardware, Mesen, Mednafen, and Beetle PCE / Beetle PCE FAST.
- **Universal Zero-Blink Shot Cut Protection**: In both modes, the engine intercepts the `$43D5` cutscene jump table (`$4458` c3, `$445C` c5, `$4462` c8, `$4472` c16) and chains parallax RCR splits (`sub_rcr_post`) so camera transitions never wipe subtitle palettes or clobber subtitle SATB slots.
- **2-Frame SATB-DMA Reveal & ABA-Proof Async Handshake**: `SUB_NEED_RND` uses a 3-state atomic handshake (`0` = idle, `2` = queued by VSync, `1` = claimed under `SEI` by `sub_idle`). Upon clean completion, `SUB_READY = 2` schedules SATB emission on Frame N while `SUB_VISIBLE = 0`, allowing HuC6270 VBlank DMA to populate internal Sprite RAM before `SUB_VISIBLE` flips to `1` on Frame N+1 — eliminating 1-frame game-sprite leaks inside the bottom letterbox bar.

### Dynamic Per-Cue VRAM Relocation
- Unified 7-byte cue structure in both ADPCM and CD-DA modes: `[start_t:H, dur_u8:B, idx_l1:B, idx_l2:B, cue_vram:H]`.
- Subtitle sprites are dynamically rasterized to collision-free VRAM addresses per cue in `$4118` with CLI enabled and atomic `SEI` VRAM transfers (zero VBlank overrun / zero frame drops).

---

## 2. Automated VRAM & Shot Analyzer (Static & Dynamic Profilers)

- **Static Analyzer**: `tools/scan_scene_vram.py`
- **Dynamic Hardware Profiler (MesenCE)**: `tools/profile_vram.lua` & `tools/profile_vram_mesen.py`

### Dynamic Profiler (MesenCE Headless Runner)
- Captures ground-truth BAT + SATB occupancy under MesenCE headless `--testRunner` to feed `scan_scene_vram.py`.
- Automates headless testing (`--testRunner`) with automated joypad sequences navigating to any scene.
- Lua script records plan-by-plan (`$38`) true HuC6270 active VRAM allocations:
  - Active hardware sprites in SATB (`$5E * 256`, `$5E` re-read dynamically each shot): full 4-word stride per sprite, CGX pattern decoding, multi-block width/height calculation, discarding off-screen sprites.
  - Subtitle sprite guard: automatically ignores slots 0..15 matching subtitle strip signatures (`Y=232`, Palette 15).
  - Active BAT tiles: full `columnCount × rowCount` BAT scan (excluding SATB `$0F00..$0FFF`), mapped through visible virtual dimensions (`32x28` tiles) and scroll registers.
- Audits subtitle JSON allocations against dynamic ground-truth VRAM dumps with `--auto-fix` safe slot recalculation across upper and mid-VRAM (`$3400..$7BFF`); `--export-profile <path>` dumps the raw profile.
- **Live sync measurement**: `tools/measure_adpcm_sync.py` (MesenCE Lua) measures ADPCM start, `SUB_INIT` and `SUB_TIME` drift vs real elapsed time (e.g. `python3 tools/measure_adpcm_sync.py both`).

### Static Analysis Capabilities (`scan_scene_vram.py`)
1. **Systematic Sector Resolution**: Resolves exact `n_sec` through `KNOWN_SCENES_BY_SEC` -> `theater_catalog.json` -> Sector 237 TOC -> blocking exception.
2. **High SATB Protection**: Marks `$0000..$0FFF` (BAT/Low SATB) and `$7F00..$7FFF` (High SATB) as strictly occupied in `vram_occ` and bounds slot searches to `0x7F00 - SUB_WORDS + 1`, prioritizing upper VRAM ($\ge \$5000$, preferring `$7A80`).
3. **Full BAT Decompression & Multi-Shot BG Persistence**: Decompresses full $W_d \times H_d$ BAT area (including 64x64 scrolling planes) across all `cmd 3` uploads and inherits background tiles across shots that omit `cmd 3`.
4. **Table-Boundary-Aware Metasprite Frame Scanning**: Scans Bank 1 actor frame tables up to 256 frames (`collect_bank1_table_boundaries`) using exact HuC6270 sprite stride (+2 H, +4 V) and CGX alignment masking.
5. **Resident Command Disassembly & Auditing (`$43D5` Table, Resident Bank `$87` Sectors 227–230 `$4452`)**:
   - `cmd 17` (`$55AE`): Direct rectangular VDC write in raw 16-bit word units (`--cmd17-unit-words 1`).
   - `cmd 0` (`$53AA`) & `cmd 14` (`$453A`): VCE palette updates only.
   - `cmd 13` (`$4A19`): VDC BAT upload to `$0000..$0FFF`.
   - `cmd 1` (`$4CF3`) & `cmd 2` (`$4B8A`): Incremental and RLE pattern uploads.
6. **Temporal Safety Margin**: Configurable window (`--margin`, default `0.8s`) via `find_overlapping_shots`.
7. **Dedicated CD-DA vs ADPCM Allocation**:
   - `sync_mode == 1` (CD-DA): Single global VRAM intersection written to root `vram_sub_spr`.
   - `sync_mode == 0` (ADPCM): Granular per-cue collision-free VRAM allocations (with root `vram_sub_spr` matching Cue 0).
8. **Calibrated NTSC Timeline Duration Parsing**: Resolves exact shot pointer tables across offsets `(0x45, 0x48, 0x4B, 0x4D, 0x50, 0x53, 0x55)` with `(vs_addr - 0x6000 - cand) % 4 == 0`, calibrated to `PCE_NTSC_FPS = 59.826` Hz.

### CLI Options (`scan_scene_vram.py`)
- `--check <json>`: Audit a subtitle JSON file against cutscene VRAM without modifying it.
- `--auto-assign <json>`: Auto-assign collision-free VRAM slots to subtitle JSON cues.
- `--margin <sec>`: Temporal safety margin around each cue (default: `0.8s`).
- `--cmd17-unit-words <mult>`: Word multiplier for cmd 17 sizing (default: `1`).
- `--verbose`: Detailed shot breakdown with BAT dimensions, duration tiers, and watched commands.
- `--export-json <path>`: Export full per-shot audit summary across all scenes to JSON.

---

## 3. Mandatory Engineering Protocols (Cutscenes)

### Protocol 1: Direct Audio Audit, Waveform Onset & ASR Calibration
- **Do not estimate timestamps from video cuts or RMS/bandpass filters alone**: In DBZ cutscenes, voices typically begin **0.5s to 2.0s after a camera cut**, and power auras/wind trigger false positives in simple RMS filters.
- **Never trust Whisper (`base`/`small`) or Silero VAD blindly**:
  - Under heavy battle SFX, screaming, or 16 kHz 4-bit ADPCM distortion, Whisper + `vad=True` frequently **drops entire spoken lines or whole scenes** (e.g. `vegeta_vic_p2` returned 0 text despite 7 spoken lines; `vegeta_intro_p1` dropped its opening line; `vegeta_vic_p1` misheard `"Times four!!"` as `"Kamehameha!!"` and missed `"I-I'm being pushed back!!"`), and produces Japanese homophone errors (`トランクス君のパパ` -> `"Goku's dad"`, `動物` -> `"buildings"`, `台風` -> `"Unbelievable"`, `大気の震え` -> `"ki shaking"`).
  - Whisper segment starts also frequently pad into pre-speech silence (`0.3s`–`1.0s` early). Adding `--lead-in 0.2` on top of an already padded ASR start causes cues (especially Cue 0) to appear noticeably too early.
- **Mandatory Audit & Calibration Workflow**:
  1. Extract ADPCM voice audio at exact hardware **16,044 Hz** via `tools/extract_adpcm.py` (appending any newly discovered streams to `streams`).
  2. Run `tools/detect_voice_timestamps.py` (or `--model small` comparing `vad=True` vs `vad=False`) only as a rough draft:
     ```bash
     python3 tools/detect_voice_timestamps.py extracted/audio/<scene_name>.wav \
         --export-srt translation/subtitles/srt/<scene_name>.srt \
         --lead-in 0.0 --hold 0.3
     ```
  3. **Direct Audio + Waveform Onset Verification (Required)**: Listen directly to the `16,044 Hz` WAV and verify exact speech attacks/endings against a `0.2s`–`0.25s` RMS envelope (the decoded 16-bit PCM ADPCM silence floor is ~`2700`–`2800`). Never mark a part as SFX-only unless verified by listening to the WAV. Align each cue tightly (`0.0s` to `-0.1s` from true vocal onset, especially Cue 0), and split monologues longer than ~5–6s at natural clause pauses.
  4. Edit line breaks in Aegisub or a text editor, then sync to JSON via `tools/srt_to_subtitles.py` (Aegisub `.srt` pipeline decoupling translation authoring from ASR timing; accepts positional paths or `--srt` / `--target`, plus `--auto-assign`):
     ```bash
     python3 tools/srt_to_subtitles.py translation/subtitles/srt/<scene_name>.srt \
         translation/subtitles/en/<scene_name>.json --auto-assign
     ```
     This rounds timings to 0.1s deciseconds, validates `measure_line_px <= 192 px` and `RAW_FONT_5X7` glyphs, enforces non-overlapping cues, and preserves root metadata. *(Do NOT pass `--auto-assign` for `overlay_mode` scenes — keep each battle event's verified `< $7000` slot such as `0x6CC0`, `0x5C00`, `0x5500`, or `0x2C00` fixed.)*
  5. Re-run `python3 tools/scan_scene_vram.py --auto-assign <json>` whenever timings change across shot cuts (for letterbox scenes).

### Protocol 2: Symmetrical Horizontal Centering Mathematics
- Active display width: **256 px** (`HPR = $041F`, 32 tiles).
- Subtitle strip width: **192 px** (`12 × 16` sprites).
- Horizontal SATB anchor: $\text{Screen Left} = (256 - 192)/2 = 32 \text{ px} \implies \text{SATB\_X0} = 32 + 32 = 64 \ (\$0040)$. Never use `56` (causes an 8 px leftward bias).
- Inside the 192 px strip, each line centers at $\text{start\_x} = (192 - \text{measure\_line\_px}(s)) / 2$.

### Protocol 3: Continuous Multi-Shot Sequences & `first_shot` Detection
- Multi-part sequences share a continuous shot index table (e.g. Opening Intro Part 1: Shots `0..5`, Part 2: Shots `6..24`, Part 3: Shots `25..32`).
- At `vs_addr + 4` in Bank 0, the scene executes `LDA #<first_shot>; JSR <shot_loader>`. `scan_scene_vram.py` reads `first_shot` automatically so timeline durations start at `0.0s`.

### Protocol 4: Collision-Free VRAM Allocation & Shot Transitions
- Always verify letterbox cues with `scan_scene_vram.py --check` / `--auto-assign` and confirm via `profile_vram_mesen.py` when dynamic streaming is present. If a subtitle spans a shot cut, its VRAM slot must be free in **all** spanned shots.

### Protocol 5: Pre-Flight Bank 0 Inspection & Safe `scenes.json` Integrity
- **Bank 0 Pre-Flight Check (`abs_sec..abs_sec+3`)**: Before authoring a new cutscene:
  1. Extract `(adpcm_sec, adpcm_n_sec, _dh)` from the Bank 0 `$7B/$7C` ADPCM pointer table and append it to `tools/extract_adpcm.py`.
  2. Resolve exact `n_sec`: use Sector 237 TOC for Part 1, or read the previous part's Bank 0 chain loader for chained parts — **never guess placeholder `128`**.
  3. Check `detect_par_hi`: if `0x58` is present (Battle HUD RCR), the scene is a mid-battle overlay (`"overlay_mode": true`, `"satb_y": 225`, fixed `"vram_sub_spr"` in a verified zero/free slot `< 0x7000`, never `$7000..$7EFF`).
- **Append/Modify-In-Place Only for `translation/subtitles/scenes.json`**: Never overwrite `scenes.json` from memory or a stale git snapshot (which silently drops previously translated scenes from `patch_opening_subtitles.py`). Always verify that every `.json` in `translation/subtitles/en/` stays registered in `scenes.json` and confirm `build_english_v3.py` patches the expected total scene count (`old_count + new_count`).

---

## 4. Step-by-Step Translation Execution

1. **Pre-flight & extract**: Inspect Bank 0 (`abs_sec..abs_sec+3`) for `n_sec`, `par_hi` / `overlay_mode`, and `(adpcm_sec, adpcm_n_sec, _dh)`, append the stream to `tools/extract_adpcm.py`, and extract the `16,044 Hz` WAV.
2. **Audit audio & author `.srt`**: Listen to the WAV, draft/cross-check Japanese dialogue (`vad=True` vs `vad=False`), align cue starts tightly against the `0.2s`–`0.25s` RMS waveform onset (Protocol 1), and split long monologues at natural pauses.
3. **Create & sync `translation/subtitles/en/<scene_name>.json`**:
   ```json
   {
     "scene": "scene_name",
     "abs_sec": 19883,
     "n_sec": 83,
     "adpcm_sec": 43097,
     "title": "Scene Title",
     "style": "dialogue",
     "vram_sub_spr": 31360,
     "cues": []
   }
   ```
   Sync via `python3 tools/srt_to_subtitles.py translation/subtitles/srt/<scene_name>.srt translation/subtitles/en/<scene_name>.json --auto-assign` (omit `--auto-assign` for `overlay_mode` scenes and keep their verified `< $7000` slot fixed).
   - **Canonical timings & stable cue IDs (`Option 1`)**: `translation/subtitles/en/<scene_name>.json` (and root `translation/subtitles/battle_taunts.json` / `battle_attacks.json`) is the **single canonical source** for `start_sec`, `end_sec`, and `vram_sub_spr`. Every cue carries a stable `"id"` (`"c00"`, `"c01"`, …). Localized files (`fr`, `es-419`, `pt-BR`, `it`, `de`) store only `"id"` + translated text (plus optional explicit overrides) and are merged at load/build time via `tools/config.py` (`load_scene_subtitles`, `load_battle_taunts`, `load_battle_attacks`). `srt_to_subtitles.py` preserves `"id"` when syncing `.srt` files with matching cue counts.
4. **Append to `translation/subtitles/scenes.json` & update docs**: Append the new scene (`name`, `abs_sec`, `n_sec`, `json_path`, `payload_sec`, `duration_sec`, `preview_png`, `vram_sub_spr`, `sync_mode`, plus `overlay_mode`/`satb_y` if overlay) **without removing any existing entries**, and update the catalog table below. The build verifies payload sector ranges never overlap and remain within Track 02 free space (`44240..44389`).
5. **Audit, build & test**: Run `python3 tools/scan_scene_vram.py --check <json>` (letterbox), `python3 tools/build.py --lang <lang> --strict` (verifying total patched scene count), and `python3 -m unittest tests/test_tools.py`.

---

## 5. Complete Sequence Catalog & Translation Tracker (`#01`–`#65`)

All **64 cutscene sequences** (covering 100% of all 101 animated cutscene modules on Track 02) plus `#65` (`BATTLE TAUNTS (TEST MENU)`) in exact Theater Mode chronological order (`SELECT` on Title Screen):

| # | Saga / Arc | Sequence Title | Start Sector (`abs_sec`) | Sector Count (`n_sec`) | Chained Parts / Sectors | Translation Status | Subtitle Spec File |
| :-: | :--- | :--- | :-: | :-: | :--- | :--- | :--- |
| **01** | `OPENING` | Opening: Intro | 19883 | 83 | 19883, 20011, 20139 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/opening_intro_p1..p3.json` |
| **02** | `OPENING` | Cha-La Head-Cha-La | 4598 | 124 | 4598 | ✅ Subtitled (CD-DA Karaoke) | `translation/subtitles/en/opening_chala.json` |
| **03** | `PROLOGUE` | Prologue | 12683 | 124 | 12683 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/prologue.json` |
| **04** | `RED RIBBON` | RR Army: Tao Pai Pai Intro | 12811 | 72 | 12811, 12939 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/tao_intro_p1..p2.json` |
| **05** | `RED RIBBON` | RR Army: Tao Pai Pai Ev 1 | 8523 | 24 | 8523 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/tao_ev1.json` |
| **06** | `RED RIBBON` | RR Army: Tao Pai Pai Ev 2 | 8651 | 24 | 8651 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/tao_ev2.json` |
| **07** | `RED RIBBON` | RR Army: Victory Ending | 13067 | 99 | 13067, 13195, 13323 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/tao_vic_p1..p3.json` |
| **08** | `22ND BUDOKAI` | 22nd Budokai: Intro | 13451 | 74 | 13451, 13579 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/tien1_intro_p1..p2.json` |
| **09** | `22ND BUDOKAI` | 22nd Budokai: Tenshinhan | 8779 | 24 | 8779 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/tien1_ev1.json` |
| **10** | `22ND BUDOKAI` | 22nd Budokai: Victory | 8907 | 24 | 8907, 9035 (SFX), 13707, 13835 | ✅ Subtitled (ADPCM Overlay + ADPCM) | `translation/subtitles/en/tien1_vic_p1..p4.json` |
| **11** | `PICC. DAIMAO` | Daimao: Fight 1 Intro | 13963 | 94 | 13963, 14091 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/daimao1_intro_p1..p2.json` |
| **12** | `PICC. DAIMAO` | Daimao: Fight 1 Event | 9163 | 23 | 9163 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/daimao1_ev1.json` |
| **13** | `PICC. DAIMAO` | Daimao: Fight 2 Intro | 14219 | 90 | 14219, 14347, 14475 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/daimao2_intro_p1..p3.json` |
| **14** | `PICC. DAIMAO` | Daimao: Fight 2 Event 1 | 9291 | 26 | 9291 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/daimao2_ev1.json` |
| **15** | `PICC. DAIMAO` | Daimao: Fight 2 Event 2 | 9419 | 25 | 9419 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/daimao2_ev2.json` |
| **16** | `PICC. DAIMAO` | Daimao: Fight 2 Event 3 | 9547 | 23 | 9547 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/daimao2_ev3.json` |
| **17** | `PICC. DAIMAO` | Daimao: Victory Ending | 14603 | 112 | 14603 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/daimao2_vic.json` |
| **18** | `23RD BUDOKAI` | 23rd Budokai: Intro | 14731 | 90 | 14731 (SFX), 14859, 14987, 15115 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/budokai23_intro_p2..p4.json` |
| **19** | `23RD BUDOKAI` | 23rd Budokai: Tenshinhan 1 | 9675 | 23 | 9675 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/tien2_ev1.json` |
| **20** | `23RD BUDOKAI` | 23rd Budokai: Tenshinhan 2 | 9803 | 92 | 9803 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/tien2_ev2.json` |
| **21** | `23RD BUDOKAI` | 23rd: Piccolo Jr Intro | 15243 | 26 | 15243, 15371 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/piccolojr_intro_p1..p2.json` |
| **22** | `23RD BUDOKAI` | 23rd: Piccolo Jr Event 1 | 9931 | 119 | 9931 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/piccolojr_ev1.json` |
| **23** | `23RD BUDOKAI` | 23rd: Piccolo Jr Event 2 | 10059 | 25 | 10059 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/piccolojr_ev2.json` |
| **24** | `23RD BUDOKAI` | 23rd: Piccolo Jr Event 3 | 10187 | 65 | 10187 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/piccolojr_ev3.json` |
| **25** | `23RD BUDOKAI` | 23rd Budokai: Victory | 15499 | 123 | 15499 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/budokai23_vic.json` |
| **26** | `SAIYAN SAGA` | Saiyan: Vegeta Intro | 15627 | 61 | 15627, 15755, 15883 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/vegeta_intro_p1..p3.json` |
| **27** | `SAIYAN SAGA` | Saiyan: Vegeta Event 1 | 10315 | 51 | 10315 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/vegeta_ev1.json` |
| **28** | `SAIYAN SAGA` | Saiyan: Vegeta Event 2 | 10443 | 23 | 10443 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/vegeta_ev2.json` |
| **29** | `SAIYAN SAGA` | Saiyan: Victory Ending | 20395 | 47 | 20395, 10571, 16011, 16139, 16267 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/vegeta_vic_p1..p5.json` |
| **30** | `NAMEK SAGA` | Namek: Freeza Intro | 16811 | 74 | 16811, 16939, 17067, 17195, 17323 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/namek_freeza_intro_p1..p5.json` |
| **31** | `NAMEK SAGA` | Namek: Freeza Air Event | 10699 | 22 | 10699, 20523 | ✅ Subtitled (ADPCM Overlay + ADPCM) | `translation/subtitles/en/namek_freeza_air_ev_p1..p2.json` |
| **32** | `NAMEK SAGA` | Namek: Freeza Ground Event | 10827 | 22 | 10827 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/namek_freeza_ground_ev.json` |
| **33** | `NAMEK SAGA` | Namek: Super Saiyan! | 20651 | 55 | 20651, 17451, 17579 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/namek_super_saiyan_p1..p3.json` |
| **34** | `NAMEK SAGA` | Namek: SS Goku vs Freeza 1 | 10955 | 24 | 10955 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/namek_ss_goku_vs_freeza_1.json` |
| **35** | `NAMEK SAGA` | Namek: SS Goku vs Freeza 2 | 11083 | 23 | 11083 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/namek_ss_goku_vs_freeza_2.json` |
| **36** | `NAMEK SAGA` | Namek: SS Goku vs Freeza 3 | 20779 | 59 | 20779 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/namek_ss_goku_vs_freeza_3.json` |
| **37** | `NAMEK SAGA` | Namek: SS Goku vs Freeza 4 | 20907 | 24 | 20907 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/namek_ss_goku_vs_freeza_4.json` |
| **38** | `NAMEK SAGA` | Namek: Victory Ending | 17707 | 84 | 17707 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/namek_vic.json` |
| **39** | `CELL GAMES` | Cell Games: Story Intro | 18091 | 66 | 18091, 18219, 18347, 18475 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/cellgames_intro_p1..p4.json` |
| **40** | `CELL GAMES` | Cell Games: Goku vs Cell 1 | 21035 | 23 | 21035 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/cellgames_ev1.json` |
| **41** | `CELL GAMES` | Cell Games: Goku vs Cell 2 | 21163 | 33 | 21163 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/cellgames_ev2.json` |
| **42** | `CELL GAMES` | Cell Games: Gohan Steps In | 18603 | 108 | 18603 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/cellgames_ev3.json` |
| **43** | `CELL GAMES` | Cell Games: Gohan vs Cell 1 | 21291 | 25 | 21291 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/cellgames_ev4.json` |
| **44** | `CELL GAMES` | Cell Games: Gohan vs Cell 2 | 21419 | 85 | 21419, 21547 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/cellgames_ev5_p1..p2.json` |
| **45** | `CELL GAMES` | Cell Games: Gohan vs Cell 3 | 21675 | 23 | 21675 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/cellgames_ev6.json` |
| **46** | `CELL GAMES` | Cell Games: Gohan SS2! | 21803 | 93 | 21803, 18731, 18859, 18987, 19115 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/cellgames_gohan_ss2_p1..p5.json` |
| **47** | `ENDING` | Final Ending | 21931 | 19 | 21931, 22059, 19243, 19371, 20267 | ✅ Subtitled (ADPCM Overlay + ADPCM) | `translation/subtitles/en/ending_p1..p5.json` |
| **48** | `CREDITS` | End Credits | 32085 | 122 | 32085 | 🎵 Music only (20 EN cards patched) | - |
| **49** | `GAME OVER` | Defeat: Tao Pai Pai | 11787 | 45 | 11787 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_tao.json` |
| **50** | `GAME OVER` | Defeat: Tenshinhan 1 | 11915 | 26 | 11915 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_tien1.json` |
| **51** | `GAME OVER` | Defeat: Piccolo Daimao 1 | 12043 | 69 | 12043 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_daimao1.json` |
| **52** | `GAME OVER` | Defeat: Piccolo Daimao 2 | 12171 | 56 | 12171 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_daimao2.json` |
| **53** | `GAME OVER` | Defeat: Tenshinhan 2 | 12299 | 16 | 12299 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_tien2.json` |
| **54** | `GAME OVER` | Defeat: Piccolo Jr | 12427 | 61 | 12427 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_piccolojr.json` |
| **55** | `GAME OVER` | Defeat: Vegeta | 12555 | 81 | 12555 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_vegeta.json` |
| **56** | `GAME OVER` | Defeat: Freeza 1 | 17835 | 43 | 17835 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_freeza1.json` |
| **57** | `GAME OVER` | Defeat: Final Freeza | 17963 | 45 | 17963 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_freeza_final.json` |
| **58** | `GAME OVER` | Defeat: Goku vs Cell | 19499 | 53 | 19499 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_goku_cell.json` |
| **59** | `GAME OVER` | Defeat: Gohan vs Cell 1 | 19627 | 44 | 19627 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_gohan_cell1.json` |
| **60** | `GAME OVER` | Defeat: Gohan vs Cell 2 | 19755 | 34 | 19755 | ✅ Subtitled (ADPCM) | `translation/subtitles/en/defeat_gohan_cell2.json` |
| **61** | `BONUS` | Wrong SysCard Egg #1 | 44168 | 16 | 44168 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/syscard_egg_4.json` |
| **62** | `BONUS` | Wrong SysCard Egg #2 | 44188 | 16 | 44188 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/syscard_egg_3.json` |
| **63** | `BONUS` | Wrong SysCard Egg #3 | 44204 | 16 | 44204 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/syscard_egg_2.json` |
| **64** | `BONUS` | Wrong SysCard Egg #4 | 44220 | 16 | 44220 | ✅ Subtitled (ADPCM Overlay) | `translation/subtitles/en/syscard_egg_1.json` |
| **65** | `TEST MENU` | Battle Taunts (Test Menu) | 44384 | 4 | 44384 | 🧪 Prototype (Tenshinhan #1 subtitled + all 118 clips) | [battle_taunts.json](../translation/subtitles/battle_taunts.json) |

---

## 6. JP VRAM Reference Logs (Static & Optional Full Live Scan)

### Static JP Reference (98 Original Scenes, ~4–10 s)

Generate a complete, reproducible VRAM & memory reference from the unmodified Japanese Track 02 (`ORIG_TRACK2`), excluding the 4 injected `payload_only` Easter Egg scenes:

```bash
python3 -B tools/scan_scene_vram.py --verbose --export-dir extracted/jp_vram_reference
```

Outputs (stored locally under gitignored `extracted/jp_vram_reference/` — purely factual technical metadata, zero ROM/graphic/audio/script data):
- **`<scene_id>.json`** (98 files: 77 standard + 21 overlay): per-shot timings, BAT dimensions, sprite/BG tile counts, `unhandled_vram_cmds`, `occupied_ranges_hex`, `free_ranges_hex`, and recommended slot.
- **`index.json`**: global summary (`total_jp_scenes: 98`, `total_duration_sec: 4131.0` / 68.8 min, `scenes_with_7a80_blocked`, `scenes_with_rec_none`).
- **`jp_vram_scan.log`**: full human-readable `--verbose` log across all 98 scenes.

### Full Live Scan (Accurate Beetle PCE, `SUB_ACTIVE = 0`)

The static scan does not execute runtime HuC6280 code and therefore cannot observe dynamic `MWR` changes, runtime `cmd 1`/`cmd 2` VRAM writes, native >16-sprite/scanline hardware limits (e.g. `vegeta_intro_p2` Shot #5 on Raditz), or exact ADPCM half-buffer refill `$52` windows.

Generate the full live hardware reference across all **59 Theater Mode cutscene sequences** (`#01..#60` excl. `#48 End Credits`) with `SUB_ACTIVE` and `SUB_VISIBLE` forced to `0` on every frame:

```bash
python3 -B tools/scan_jp_live_beetle.py --all --workers 4 --output-dir extracted/jp_vram_reference_live
```

Measured baseline (4 CPU cores, 5 Hz VDC sampling + 60 Hz `$52` tracking, strictly local under gitignored `extracted/jp_vram_reference_live/`):
- **Wall time**: **216.76 s (~3 min 37 s)** (all 59/59 sequences returned cleanly to Theater Mode).
- **Disk size**: **1.3 MB** (`<id>_<slug>.json` + `index_live.json` + `jp_vram_live_scan.log`).
- **Coverage**: **680 shots** profiled — **31** sequences with `$7A80` blocked, **1** sequence with `Rec=NONE` (`#52`), and **4** sequences with native HuC6270 `>16` sprite cells/scanline (`#13`, `#26`, `#40`, `#58`).

*(Tip: pass `--seq 10 26 --workers 2` to re-run targeted sequences quickly.)*
