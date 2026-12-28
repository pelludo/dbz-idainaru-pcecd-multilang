# Battle Move-Selection Taunts Architecture & Menu (`#65`)

Technical specification for the **Battle Move-Selection Taunt Subtitle Engine**, **per-speaker Option B positioning**, the **`translation/subtitles/battle_taunts.json` schema**, the **`#65 BATTLE TAUNTS (TEST MENU)` submenu**, and the **complete 38-module / 118-clip inventory**.

See [DEVELOPMENT.md](DEVELOPMENT.md) for project overview; [TRANSLATION_STYLE.md](TRANSLATION_STYLE.md) for Romaji naming and wording rules; [CUTSCENE_SUBTITLES.md](CUTSCENE_SUBTITLES.md) for full-screen cutscene subtitles; and [HARDWARE_AND_MEMORY.md](HARDWARE_AND_MEMORY.md) for global Work RAM and Track 02 sector budgets.

This file is the **single source of truth** for the taunt engine, the `#65` submenu controls, and battle-taunt translation status (§ 6).

---

## 1. Shared 2-Sector Architecture (`$9800..$9FFF` Sec `44388` + `$A000..$A7FF` Sec `44389`)

Implemented in `tools/patch_battle_taunts.py`:

- **Zero Cutscene/Battle RAM Collision**: Active move selection stores the live battle actor heap in Work RAM `$3555..$3C55` and fighter state in `$3D63..$3D6A` (`$3D63`: side, `$00 = Player`, `$FF = Enemy`). The Taunt Engine **never writes to `$3545..$3FFF`**:
  - **Shared Taunt Runtime (`44388`)**: Written to Track 02 sector `44388` (`ENG_ORIGIN = $9800`, `ENG_MAX_BYTES = 2048 B`, `881 B` used), loaded on demand into Bank 1 RAM via `CD_READ` (`$E009`, up to 5 bounded retries) right before `AD_PLAY` (`$4896`).
  - **Toriyama Bubble Rasterizer (`44389`)**: Written to Track 02 sector `44389` (`RAST_ORIGIN = $A000`, `RAST_MAX_BYTES = 2048 B`, including `$DB/$5A` cache signature at `$A7FE..$A7FF`), loaded once by `taunt_init` into Super CD RAM Bank `$51 + $1D` (`$A000..$A7FF`) and skipped on subsequent turns when already cached; invoked via `MPR5` on cue change (`activate_and_render_cue`).
  - **Private Zero Page**: Uses `$CC..$DF` (`ZP_PTR0..ZP_TMP`), disjoint from game/BIOS Zero Page (`$E0..$FF`) and active cutscenes.
- **VRAM `32×32` Manga Bubble Sprites & Fixed Top SATB Slots (`sp52..sp63`)**:
  - **Sprite Patterns**: Renders up to 6 dynamic `32×32` (`CGX=1, CGY=1`, `BUBBLE_SATB_ATTR = $118F`) octagonal Toriyama-style manga speech bubbles (`1,536` words max) into VRAM `$5800..$5DFF` (`BUBBLE_VRAM_SPR = 0x5800`, 256-word aligned so `CGX/CGY` pattern bits 1–2 are zero: `BUBBLE_PAT0_LO = $C0`, `BUBBLE_PAT0_HI = $02`, pattern stride `+8`), using the `5×7` font (`RAW_FONT_5X7`, including French accented glyphs).
  - **Palette 15 (Pure Manga Ink)**: `$1F1 = $000` (black outline), `$1F2 = $1FF` (white interior), `$1F3 = $000` (black `5×7` text over white Plane 1).
  - **SATB Placement (`$0FD0..$0FFF`)**: Active battle HUD occupies low SATB slots `0..6` (`$00..$1C`). `emit_satb_taunt` writes only the `ta_num_spr = ceil(total_w / 32)` active `32×32` sprites to top slots `sp52..sp57` (`TAUNT_SATB_OFF = 0xD0`, address `(($5E << 8) + $D0)`) and zeroes unused slots up to `sp63`. On hide, EOF, or scene exit, `clear_satb_taunt` zeroes the Y word of slots `$D0..$FC`.

---

## 2. Per-Module Hooks (`$9280..$97FF`) & 60 Hz Pre/Post VSync Sync

Every patched move-selection module installs local trampolines (`TRAMP_ORIGIN = $9280..$931F`) and local data (`LOCAL_DATA_ORIGIN = $9320..$97FF <= $9800`, currently `1098 / 1408 B` on subtitled packs) into Bank 1 Sector +2 offset `0x280`:

| Module Hook Site | Original Instruction | Patched Target | Purpose |
| :--- | :--- | :--- | :--- |
| **`$803A`** | `JSR $4758` (`AD_TRANS`) | `JSR hook_ad_trans` | Captures RNG ADPCM bank slot `0..7` into `cur_bank` (or forces `TH_TAUNT_BANK` if `TH_MODE == 3`). |
| **`$8045`** | `JSR $4896` (`AD_PLAY`) | `JSR hook_ad_play` | Captures RNG clip `0..1` into `cur_clip` (or forces `TH_TAUNT_CLIP` if `TH_MODE == 3`), loads sector `44388` -> `$9800`, executes `AD_PLAY`, and jumps to `taunt_init` (`$9800`) with `A = (cur_bank << 1) | cur_clip` (which also loads sector `44389` -> `$A000` in Bank `$51+$1D`). |
| **`$8063`** | `JSR $823C` / `$8244` | `JSR hook_vsync_pre` -> `taunt_pre` (`$9806`) -> orig | Re-emits Palette 15 + `sp52..sp63` **before** the game's VRAM DMA routine so subtitles remain solid at **60 FPS** instead of flickering at 30 Hz. |
| **`$8066`** | `JMP $40F1` | `JMP hook_vsync_jmp` -> `taunt_vsync` (`$9803`) | Advances 60 Hz fractional decisecond clock (`$2ACA`), runs the 7-byte cue state machine, polls MSM5205 status (`$180D` bit 5 / `$180C` bit 3) for auto-hide, clears SATB on exit (`$53/$54 == $6014`), and handles `RUN`/`II` return when `TH_MODE == 3`. |

- **Passthrough Modules** (`battle_data = None`): Emit a 4-byte default header + 16 zero cue pointers (`0x0000`). Inside `taunt_init`, `ta_warmup = 20` is set *before* `BEQ ti_done` so `JSR $42F4` (Display ON when `TH_MODE == 3`) and `RUN`/`II`/`I` return work identically across unsubtitled battles.

---

## 3. Speaker Detection & Option B Coordinate Positioning

### Speaker Detection & Per-Cue Override (`A < enemy_a_thresh` + Cue `flags` Bit 7)
Move-selection modules organize ADPCM bank slots around `enemy_off` (`b1[idx4758 - 10]` in `tools/extract_battle_taunts.py`):
- Standard modules have `8` slots (`enemy_off = 4`): `bank 0..3` belong to **Player**, `bank 4..7` belong to **Enemy**.
- Exception: **`Daimao2` (`3446`, `23473`)** uses `enemy_off = 2` (`4` slots total: `0..1` Player, `2..3` Enemy), handled dynamically via `enemy_a_thresh = enemy_off * 2` stored at `LOCAL_DATA + 4`.
- **Per-Cue Dynamic Speaker (`flags` Bit 7 = `0x80`)**: The last-slot `clip 1` in each battle (`s3_c1` / `s7_c1`, etc.) is a two-speaker dialogue exchange where the opponent replies mid-clip. Each 7-byte cue stores `flags = has_l2 | (0x80 if speaker == "enemy" else 0x00)` (JSON optional `"speaker": "player" | "enemy"`, defaulting to `player` if `bank < enemy_off` else `enemy`):
  - `flags` bit 7 = `0` -> `activate_and_render_cue` loads **Player** `(satb_y, satb_x)` from `LOCAL_DATA + 0..1`.
  - `flags` bit 7 = `1` -> `activate_and_render_cue` loads **Enemy** `(satb_y, satb_x)` from `LOCAL_DATA + 2..3`.

### Positioning Rules & Universal EN/FR Manga Bubble Geometry (`anchor_x`, `satb_y`, `align`, `tail`)
Each pack in `battle_taunts.json` defines `"player"` and `"enemy"` bubble placements arranged in **diagonal / staggered composition** (when the artwork allows) so speaker switches are immediately legible:
- **Bubble Dimensions (`<= 32 px` tall, `<= 192 px` wide)**:
  - **1-line**: `bh = 19 px` (`chamfer = 5 px`, `bw = w1 + 18`).
  - **2-line**: `bh = 25 px` (`chamfer = 6 px`, `bw = max(w1, w2) + 20`).
  - **Tail Directions (`TAIL_TO_ID`)**: `none` (`0`), `left_down` (`1`), `left_up` (`2`), `right_down` (`3`), `right_up` (`4`), `bottom_left` (`5`), `bottom_right` (`6`), `top_left` (`7`), `top_right` (`8`). Side beaks add `8 px` width; vertical tails add `6 px` height (`25 + 6 = 31 <= 32 px`).
- **Dynamic Alignment & Clamp**: `anchor_x` (`0..255` screen X) + `align` (`"left"` or `"right"`) adapts automatically to the exact pixel width of each cue in **any language** (EN or FR), with an in-engine `[2, 254 - total_w]` horizontal safety clamp. Localized `battle_taunts.json` files (e.g. `fr/`) automatically inherit the 18-pack layout if `"packs"` is omitted.
- **Tenshinhan #1 Reference Coordinates** (`battles.tien1.packs`):

| Pack ID | Layout | Player `(anchor_x, satb_y, align, tail)` | Enemy `(anchor_x, satb_y, align, tail)` |
| :--- | :--- | :--- | :--- |
| **`4566` / `22487`** | `SPLIT` (Tenshinhan top-left, Goku bottom-right) | `(138, 192, right, right_down)` | `(136, 78, left, left_down)` |
| **`22423`** | `GOKU DOWN` (Tenshinhan standing left, Goku down) | `(232, 178, right, bottom_right)` | `(102, 118, left, left_up)` |
| **`22455`** | `FACE-OFF` (Tenshinhan top-right, Goku bottom-left) | `(124, 182, left, left_down)` | `(140, 88, right, right_down)` |

---

## 4. `translation/subtitles/battle_taunts.json` Schema

```json
{
  "battles": {
    "tien1": {
      "title": "Goku vs Tenshinhan #1 (22nd Budokai)",
      "packs": {
        "4566": {
          "player": { "satb_x": 60,  "satb_y": 224, "box_width": 116 },
          "enemy":  { "satb_x": 164, "satb_y": 68,  "box_width": 118 },
          "satb_x": 60, "satb_y": 224, "box_width": 118,
          "label": "DEFAULT (Split)"
        }
      },
      "modules": [
        { "abs_sec": 3958, "pack": "4566", "label": "Default" }
      ],
      "clips": [
        {
          "id": "goku_s0_c0",
          "bank": 0, "clip": 0, "side": "goku",
          "menu_label": "Goku #1 (5.5s)", "dur_sec": 5.51,
          "cues": [
            { "start_sec": 0.0, "end_sec": 1.9, "line1": "You really are tough!", "line2": "" }
          ]
        }
      ]
    }
  }
}
```
Compiled binary local layout (`$9320..$97FF`):
- `$9320..$9326` (7 B): `[p_satb_y, p_anchor_x, p_style, e_satb_y, e_anchor_x, e_style, enemy_a_thresh]`.
- `$9327..$9346`: 16 little-endian cue-list pointers (for `slot * 2 + clip`, with dynamic `slot_aliases`).
- Cue records (`8 bytes` each, terminated by `0xFF`): `[start_ds:B, end_ds:B, flags:B, bw:B, l1_ptr:H, l2_ptr:H]` (`flags` bit 0 = `has_l2`, bit 7 = `0x80` for `enemy` speaker; `bw` = dynamic bubble width in px).
- Deduplicated encoded strings (`[start_x, glyph_0, ..., 0xFF]`).

---

## 5. `#65 BATTLE TAUNTS (TEST MENU)` Submenu (`tools/patch_theater_mode.py`)

- **ROM Location**: Track 02 sectors `44384..44387` (`8,192 B` max @ `$6000`, currently `7,348 B` used).
- **Work RAM State**: `TH_MODE = 3` (Battle Taunts Test) plus `TH_TAUNT_*` variables at `$266C..$2670` and `$3D63` side flag — full map in [HARDWARE_AND_MEMORY.md § 2](HARDWARE_AND_MEMORY.md#work-ram-allocations-mpr1--f8-20003fff).
- **UI & Controls**:
  - Title: `BATTLE TAUNTS: ALL CLIPS` | Status bar: `CLIP XXX/118 BG B/T <12-char BG>` | `16` visible rows per page.
  - **`UP` / `DOWN`**: Select clip `001..118` (wraps cleanly; changing battle group resets `TH_TAUNT_BG = 0`).
  - **`LEFT` / `RIGHT`**: Jump ±16 clips per page.
  - **`SELECT`**: Cycle background illustration `1..bg_count` within the active battle group.
  - **`I` / `RUN`**: Pre-initialize battle VDC/RCR/HUD state (`$58AD`, `$3D63..$3D68`, `$274F..$276F`) and launch the selected module. Inside playback, **`RUN`** or **`II`** (and **`I`** in menus) returns cleanly to `#65`.
  - **`II`**: Return to the main Theater Mode menu (`TH_MODE = 1`).

---

## 6. Complete Inventory: 13 Battle Groups, 118 Clips & 38 Patched Modules

### Chronological Battle Groups (`BATTLE_GROUPS_SPEC` — 13 Groups, 118 Clips, 19 BGs)

| Group | Prefix | Matchup | Clips | Unique BGs | Representative / Alt Module Sectors | Audio WAV (`extracted/audio/battle_taunts/`) | Subtitle Status |
| :---: | :--- | :--- | :---: | :---: | :--- | :--- | :--- |
| **0** | `Tao1` | Goku vs Tao Pai Pai | 12 | 2 | `3830` (`SPLIT`), `22711` (`CLASH`) | ✅ `tao1_*.wav` (12) | ✅ Subtitled (`tao1`) |
| **1** | `22nd` | Goku vs Tenshinhan | 12 | 3 | `3958` (`SPLIT`), `22718` (`GOKU DOWN`), `22725` (`FACE-OFF`) | ✅ `tien1_*.wav` (12) | ✅ Subtitled (`tien1`) |
| **2** | `Daimao1` | Goku vs Daimao | 4 | 1 | `4214` | ✅ `daimao1_*.wav` (4) | ✅ Subtitled (`daimao1`) |
| **3** | `Daimao2` | Goku vs Daimao (`4` slots) | 8 | 1 | `3446` | ✅ `daimao2_*.wav` (8) | ✅ Subtitled (`daimao2`) |
| **4** | `23rd` | Goku vs Tenshinhan | 12 | 1 | `6334` | ✅ `tien2_*.wav` (12) | ✅ Subtitled (`tien2`) |
| **5** | `23rd` | Goku vs Piccolo Jr | 12 | 4 | `6951`, `22746` (`SPLIT SKY`), `22753` (`FACE-OFF 2`), `22760` (`PICCOLO ROAR`) | ✅ `piccolojr_*.wav` (12) | ✅ Subtitled (`piccolojr`) |
| **6** | `Vegeta` | Goku vs Vegeta | 12 | 1 | `7347` | ✅ `vegeta_*.wav` (12) | ✅ Subtitled (`vegeta`) |
| **7** | `Freeza1A` | Goku vs Freeza | 8 | 1 | `4878` | ✅ `freeza1a_*.wav` (8) | ✅ Subtitled (`freeza1a`) |
| **8** | `Freeza1B` | Goku vs Freeza | 4 | 1 | `24497` | ✅ `freeza1b_*.wav` (4) | ✅ Subtitled (`freeza1b`) |
| **9** | `Freeza1C` | Goku vs Freeza | 2 | 1 | `23729` | ✅ `freeza1c_*.wav` (4 files, 3 unique contents) | ✅ Subtitled (`freeza1c`) |
| **10** | `FFreeza` | Goku vs Freeza | 12 | 1 | `7627` | ✅ `ffreeza_*.wav` (12) | ✅ Subtitled (`ffreeza`) |
| **11** | `Cell1` | Goku vs Cell | 12 | 1 | `7883` | ✅ `cell1_*.wav` (12) | ✅ Subtitled (`cell1`) |
| **12** | `Cell2` | Gohan vs Cell | 8 | 1 | `8395` | ✅ `cell2_*.wav` (8) | ✅ Subtitled (`cell2`) |

### Work Status (118 / 118 clips, 38 / 38 modules subtitled — 100% COMPLETE)

- **Done**: All **120 WAV files** extracted for the 13 groups (118 unique clips + 2 alias duplicates: `freeza1c_goku_s0_c1` = `s0_c0`, `cell1_cell_s7_c1` = `cell1_cell_s5_c1`), named `<group>_<speaker>_s<slot>_c<clip>.wav`. Subtitles authored and visually verified in MesenCE across **all 13 groups (118 unique clips, 38/38 Track 02 modules, 0 passthrough)** and **all 18 unique VRAM illustration packs**.

### All 38 Patched Track 02 Move-Selection Modules (`ALL_TAUNT_MODULE_SECTORS`)
- **Subtitled (38 / 38)**: `3446`, `3830`, `3958`, `4214`, `4878`, `6334`, `6951`, `7347`, `7627`, `7883`, `8395`, `16555`, `22711`, `22718`, `22725`, `22732`, `22746`, `22753`, `22760`, `22774`, `23037`, `23345`, `23473`, `23601`, `23729`, `23857`, `23985`, `24113`, `24497`, `24849`, `25181`, `25309`, `25752`, `31957`, `32213`, `32341`, `32469`, `32685`.
- **Passthrough (0)**: None — 100% complete!
