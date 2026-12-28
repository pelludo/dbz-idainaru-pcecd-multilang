# Battle Attack Voice Subtitles & Menu (`#66`)

Technical specification for the **Battle Attack Voice Subtitle Engine**, **CD RAM Bank `$69` (`$AC00..$BBFF`) layout**, **`translation/subtitles/battle_attacks.json` schema**, the **`#66 BATTLE ATTACKS (TEST MENU)` submenu**, and the **complete 14-module / 26-clip inventory**.

See [DEVELOPMENT.md](DEVELOPMENT.md) for project overview; [TRANSLATION_STYLE.md](TRANSLATION_STYLE.md) for Romaji naming and wording rules; [BATTLE_TAUNTS.md](BATTLE_TAUNTS.md) for move-selection taunts (`#65`); and [HARDWARE_AND_MEMORY.md](HARDWARE_AND_MEMORY.md) for global Work RAM and Track 02 sector budgets.

This file is the **single source of truth** for the Battle Attack Subtitle Engine, the `#66` submenu controls, and the 26-clip translation inventory.

> [!NOTE]
> **Current Build Status (`ENABLE_ATTACK_SUBTITLES = True`)**: Battle Attack voice subtitles are **enabled** across all 6 languages (`en`, `fr`, `es-419`, `pt-BR`, `it`, `de`) with time-sliced rendering, guarded `$60 = $30` (`b0_atk_pre`), bounded 5-retry `CD_READ`, and `$BBFE/$BBFF` signature checks. `#66 BATTLE ATTACKS: SCENE TEST` remains active with animated Battle HUD via `JSR $2680`.

---

## 1. Shared Engine Architecture (`$AC00..$BBFF`, Sectors `17061..17062`)

Implemented in `tools/patch_battle_attacks.py` (with self-contained Bank 0 hooks at `$7F67..$7FFF` across all 38 battle modules in `ALL_TAUNT_MODULE_SECTORS`):

- **Zero Cutscene/Battle RAM & Resident Sector 230 Collision**:
  - **Shared Attack Engine + Cue Table**: Stored in Track 02 free sectors `17061..17062` (`4,096 B` max), loaded on demand by `b0_atk_load` into **CD RAM Bank `$51 + $01` (`$69`) at `$AC00..$BBFF`** (completely free once `$6014` `cmd 1B` loads the attack module into Banks `2..29`, avoiding Bank `$51 + $1D` (`$85`) which is overwritten by 110–112 sector battles, and never touching Bank `$51 + $1E` (`$86`) used by the PSG sound driver).
  - **Work RAM State (`$2671..$2675`)**: `ATK_SUB_ACTIVE` (`$2671`), `TH_ATK_IDX` (`$2672`), `TH_ATK_SCROLL` (`$2673`), `ATK_WARMUP` (`$2674`), `ATK_IN_SCENE` (`$2675`). Never writes to `$3545..$3FFF` or Resident Sectors `227..230`.
  - **Self-Contained Bank 0 Hooks (`$7F67..$7FFF`, `153 B`, `<= 153 B`, 38 / 38 Modules)**:
    - `$6011`: `JMP $4118` → `JMP b0_atk_entry` (when `TH_MODE == 4`, redirects `$53/$54` to `$6014` to skip Bank 1 RNG/taunt menu and launch the attack deterministically).
    - `$6051`: `JMP $40F1` → `JMP b0_atk_load` (maps `MPR5 = $51 + $01`, caches `17061..17062` via bounded 5-retry `CD_READ` + `$A7/$5B` signature at `$BBFE..$BBFF`, resets `ATK_SUB_ACTIVE = 0`, restores `MPR5`, jumps to `$40F1`).
    - `$60BF`: `JMP $40F1` → `JMP b0_atk_vsync` (maps `MPR5 = $51 + $01`, verifies `$BBFE/$BBFF` signature, calls `atk_vsync` at `$AC03`, restores `MPR5`, jumps to `$40F1`). `atk_vsync` turns Display ON (`$42F4` when `($4D & $C0) != $C0`) once `$6061` is running, and calls `$4300` (Display OFF) + `$4884` (Stop ADPCM) on scene exit.
    - `b0_atk_pre`: reserves `s00..s11` (`$60 = $30`) **only** when `TH_MODE == 4` or `ATK_SUB_ACTIVE != 0`.
    - `~$69D3` (`8D 0C 35 20 13 48`): `JSR $4813` → `JSR b0_atk_play` (calls `$4813`, maps `MPR5 = $51 + $01`, verifies `$BBFE/$BBFF` signature, calls `atk_on_play` at `$AC00`, restores `MPR5`, returns).
- **Runtime Clip Identification (`$3019/$301A/$301B` + `$3511`)**:
  - Inside `atk_on_play` (`$AC00`), `$3511` holds `clip_idx`, and `$4758` (`AD_TRANS`) has already stored `slot_entry + 5` in `$3019/$301A` and its MPR bank in `$301B`.
  - `atk_on_play` maps `$301B` into `MPR6`, reads `(rel_mid, rel_lo)` of the active ADPCM bank, and looks up `(rel_mid, rel_lo, clip_idx)` in the 28-entry table (26 clips + 2 bank aliases).
  - Non-matching clips (SFX, kiai, attack names) return immediately without cancelling an already-active subtitle.
- **Dynamic SATB (`$5E`) & VRAM Sprites (`$7C00..$7EFF`)**:
  - MesenCE profiling and static scans confirmed battle attack animations & explosion FX use VRAM up to `$6FFF` (Actor 0/1/2 & explosion patterns at `$6C00..$6FFF`), Battle HUD sprites use `$7800..$7BFF`, and SATB sits at `$7F00..$7FFF` (`$5E = $7F` via `JSR $4721`), leaving **`$7C00..$7EFF`** (`ATK_PAT0 = $03E0`, `pat_lo = $E0..$F6 <= $FF`) and Palette 15 (`$1F0..$1FF`) 100% free.
  - `emit_satb_atk` reads `$5E` dynamically, placing up to 12 proportional 16×16 sprites (dynamically trimmed horizontally via `fo_spr_first` / `fo_spr_cnt` with unused trailing slots zero-Y'd) at `ATK_SATB_OFF = 0x00` (**`s00..s11`**, true foreground via `b0_atk_pre` setting `$60 = $30` when active), `SATB_X0 = 64`, **`ATK_SATB_Y = 76`** (`y = 12..27`, top of screen with 12 px overscan margin and 0 fighter/shadow sprites to eliminate 16-sprite/scanline shadow flicker, or `ATK_MENU_SATB_Y = 231` when `$5E == $0F` in `#66` `SELECT` preview) at **60 FPS**, rasterized with SysCard 3.0-style **8-direction 1 px black `full_outline`** in Plane 1 (1-line rows `4..10`, 2-line rows `1..7` & `8..14`).
  - Auto-hides on cue `end_ds` or MSM5205 EOF (`$180D` bit 5 / `$180C` bit 3).

---

## 2. `translation/subtitles/battle_attacks.json` Schema

```json
{
  "id": "cell1_s2_c1",
  "battle": "cell1",
  "battle_title": "SSJ Goku vs Cell",
  "module_sec": 8011,
  "taunt_b0_sec": 7883,
  "bank_abs_sec": 25917,
  "slot": 2,
  "clip": 1,
  "attack_id_3d55": 30,
  "side": "player",
  "speaker": "Cell/Goku",
  "menu_label": "Cell1: Over here!",
  "dur_sec": 12.46,
  "cues": [
    { "start_sec": 5.5, "end_sec": 9.2, "line1": "Stop! Firing a Kamehameha with", "line2": "your power raised that high...!" },
    { "start_sec": 11.0, "end_sec": 12.4, "line1": "Over here, Cell!", "line2": "" }
  ],
  "unused_in_game": true
}
```
- Optional `"aliases"` array maps identical ADPCM clips in other banks (e.g., `tao1_s1_c12` → `25084:12`, `daimao_s0_c18` → `25469:19`).

---

## 3. `#66 BATTLE ATTACKS (TEST MENU)` Submenu (`tools/patch_theater_mode.py`)

- **ROM Location**: Track 02 sectors `17057..17060` (`8,192 B` max @ `$6000`).
- **Work RAM State**: `TH_MODE = 4` (Battle Attacks Test), `TH_ATK_IDX` (`$2672`), `TH_ATK_SCROLL` (`$2673`), `ATK_WARMUP` (`$2674`), `ATK_IN_SCENE` (`$2675`).
- **Controls**:
  - **`UP` / `DOWN`**: Select clip `01..26` (wraps cleanly).
  - **`LEFT` / `RIGHT`**: Jump ±16 clips per page.
  - **`I` / `RUN`**: Launch the **full battle attack scene** deterministically for the **21** in-game animated clips (neutralizes `$53/$54=$40F1` before `CD_READ`, clears VCE `$000..$1FF` and full VRAM `$0000..$7FFF` under `SEI`, pre-initializes `$3D55`, `$3D63`, `$3D64`, `$44/$45 = $80/$00`, battle actor heap `$3555..$3754` / `$301C..$301D`, 64 actor slots `$32E0/$33E0 = $FF`, SATB `$7F00` / `$5E = $7F` via `JSR $4721`, and Battle VDC/RCR `$58AD`, blits the **authentic per-battle Battle HUD Pack** from free sectors `44376..44383` into VRAM `$0000..$00FF` / `$7000..$74FF` / `$7600..$77FF` / `$7800..$7BFF`, VCE BG palettes `6..10` and SPR palettes `13..14`, copies the `20 Hz` HUD helper `hud_vsync_tick` to Work RAM `$2680` to emit `WAIT`/`MELEE`/edge-mask sprites into `s00..s06` and rotate BG Palette 7 `$071..$07E`, then loads `taunt_b0_sec` via `cmd 1` -> `b0_atk_entry` -> `$6014`). Both natural scene completion (`$264B != 0`) and `RUN` / `II` early exit return cleanly to `#66` via `atk_menu_desc` in Bank `$51 + $01`. For the **5 unused JP ADPCM clips** (`daimao_s2_c12`, `daimao_s0_c11`, `daimao_s2_c13`, `tien2_s1_c11`, `cell1_s2_c1`, marked `"unused_in_game": true` and tagged **`[CUT]`** in `#66`), **`I` / `RUN`** directly plays their exact voice + subtitle in-menu (same as `SELECT`) so all **26/26** entries are testable.
  - **`SELECT`**: Quick in-menu voice + subtitle preview via BIOS `AD_TRANS` (`$E033`) + `AD_PLAY` (`$E03C`) and `$AC00`/`$AC03` (`$5E = $0F`, `BG + SPR` enabled).
  - **`II`**: Stop ADPCM and return to the main Theater Mode menu (`TH_MODE = 1`).

---

## 4. Complete Inventory: 14 Attack Modules (163 Unique Clips) & 26 Subtitled Spoken Clips

All **14 attack modules** contain **447 `(bank, clip)` entries**, which deduplicate by MD5 to **163 unique ADPCM clips**:
- **26 subtitled spoken dialogue clips** (all translated in `translation/subtitles/battle_attacks.json`; none are pure screams/kiai),
- **91 battle-specific unsubtitled clips** (kiai, grunts, laughs, attack names such as `Kamehameha` — including `cell1` `25948` `s3:c0`, `Taiyoken`, `Shishin no Ken`, plus unique battle SFX),
- **46 shared SFX** (reused across ≥3 battles).

### 4.1 All 14 Attack Modules Breakdown

| Battle Key | Title | Mod / Bank 0 | Slots / Clips | Unique (MD5) | Subtitled | Notes |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| `tao1` | Goku vs Tao Pai Pai | `3702` / `3830` | `3` / `51` | `36` | **4** | Translated (`#01`–`#04`) |
| `tien1` | Goku vs Tenshinhan #1 | `4086` / `3958` | `3` / `60` | `21` | **3** | Translated (`#05`–`#07`) |
| `daimao1` | Goku vs Daimao #1 | `4342` / `4214` | `4` / `68` | `21` | **8** | Translated (`#08`–`#15`) |
| `daimao2` | Goku vs Daimao #2 | `3574` / `3446` | `4` / `68` | `0` | *(shares 8)* | Shares ADPCM banks with `daimao1` |
| `tien2` | Goku vs Tenshinhan #2 | `6206` / `6334` | `2` / `40` | `17` | **1** | Translated (`#16`) |
| `piccolojr` | Goku vs Piccolo Jr | `6823` / `6951` | `2` / `43` | `15` | **1** | Translated (`#17`) |
| `vegeta` | Goku vs Vegeta | `7475` / `7347` | `2` / `39` | `11` | **2** | Translated (`#18`–`#19`) |
| `freeza1a` | Goku vs Freeza #1A | `5006` / `4878` | `2` / `39` | `12` | **4** | Translated (`#20`–`#23`) |
| `freeza1b` | Goku vs Freeza #1B | `24369` / `24497` | `2` / `39` | `0` | *(shares 4)* | Shares ADPCM banks with `freeza1a` |
| `freeza1c` | Goku vs Freeza #1C | `24721` / `23729` | `2` / `39` | `0` | *(shares 4)* | Shares ADPCM banks with `freeza1a` |
| `ffreeza` | SSJ Goku vs Freeza | `7755` / `7627` | `2` / `39` | `1` | **0** | 1 unique non-dialogue clip (`s0:c14`, `1.20s`) + shared clips |
| `cell1` | SSJ Goku vs Cell | `8011` / `7883` | `4` / `47` | `13` | **3** | Translated (`#24`–`#26`) |
| `cell2a` | SSJ2 Gohan vs Cell A | `8267` / `8395` | `2` / `42` | `16` | **0** | Kiai / grunts / attack shouts / SFX only |
| `cell2b` | SSJ2 Gohan vs Cell B | `23165` / `23345` | `2` / `42` | `0` | **0** | Shares ADPCM banks with `cell2a` |

### 4.2 The 26 Translated & Subtitled Spoken Clips

All 26 clips below are translated and active in `translation/subtitles/battle_attacks.json` (`#66` status: **21 Direct** scene launches, **5 Unused JP `[CUT]`** clips that play their exact voice + subtitle in-menu on both `I`/`RUN` and `SELECT`).

> [!NOTE]
> - **Unused slot 2 in `cell1` (`8011`) / `cell1b` (`16683`)**: In both original JP modules, none of the 96 entries in `$80BD..$811C` reference ADPCM slot `2` (`25917` / `0x645C`, `#24 cell1_s2_c1`). Both `$3D55 = 30` and `$3D55 = 78` load slot `3` (`25948` / `0x647B`, `#25 cell1_s3_c1`). `#24` is therefore marked `"unused_in_game": true` (`[CUT]`) so `I`/`RUN` and `SELECT` both play `#24`'s own Warp Kamehameha audio and subtitle.
> - **Shared scene `$3D55 = 85` in `tao1` (`3702`)**: `#3 tao1_s1_c12` and `#4 tao1_s2_c7` legitimately share the same animated sequence (`$3D55 = 85`, slot `2` / `25084`), which plays `#4` (*"Power Pole!"*) first and then `#3` (*"N-No way..."*, via alias `25084:12`).

| # | Battle | Mod / Bank | Slot:Clip | Dur | `$3D55` / Side | `#66` Launch | Speaker | Japanese (`jp`) | English Subtitle |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- | :--- | :--- |
| 01 | **Tao Pai Pai** | `3702` / `25053` | `s1:c13` | 4.17s | `82` / `enemy` | Direct | Tao | 死ねえ! / 必殺どどん波ー! | *"Die!"* / *"Finishing Dodonpa!"* |
| 02 | **Tao Pai Pai** | `3702` / `25053` | `s1:c11` | 0.97s | `33` / `enemy` | Direct | Tao | とどめだー! | *"This finishes it!"* |
| 03 | **Tao Pai Pai** | `3702` / `25053` (+`25084`) | `s1:c12` | 1.68s | `85` / `enemy` | Direct | Tao | ま、まさか! | *"N-No way..."* |
| 04 | **Tao Pai Pai** | `3702` / `25084` | `s2:c7` | 0.97s | `85` / `enemy` | Direct | Goku | 如意棒だー! | *"Power Pole!"* |
| 05 | **Tenshinhan #1** | `4086` / `25159` | `s2:c13` | 4.20s | `87` / `enemy` | Direct | Goku/Tenshinhan | おめえが4本でなら、オラ8本だ。 / 何? | *"If you've got four arms, I've got eight!"* / *"What?!"* |
| 06 | **Tenshinhan #1** | `4086` / `25099` | `s0:c14` | 1.89s | `33` / `enemy` | Direct | Goku | 裏の裏のそのまた裏だ! | *"The counter to the counter to the counter!"* |
| 07 | **Tenshinhan #1** | `4086` / `25131` | `s1:c13` | 1.12s | `32` / `enemy` | Direct | Tenshinhan | 排球拳いくわよ! | *"Here comes the Volleyball Fist!"* |
| 08 | **Daimaô #1/#2** | `3574` / `25533` | `s3:c8` | 3.57s | `39` / `enemy` | Direct | Daimao | ついに終わったぞ! / ピッコロ大魔王様の勝利だ! | *"It's finally over!"* / *"Victory belongs to the Great King Piccolo!"* |
| 09 | **Daimaô #1/#2** | `4342` / `25501` | `s2:c12` | 2.51s | `32` / `enemy` | Unused `[CUT]` | Daimao | おのれ、覚悟はできているだろうな。 | *"You wretch! You're ready for this, aren't you?!"* |
| 10 | **Daimaô #1/#2** | `3574` / `25469` | `s1:c17` | 2.22s | `64` / `player` | Direct | Daimao | その技は通用せんぞ。 | *"That technique won't work on me!"* |
| 11 | **Daimaô #1/#2** | `3574` / `25533` | `s3:c7` | 2.21s | `86` / `enemy` | Direct | Daimao | 俺様の爆力魔波をなめるなよ。 | *"Don't underestimate my Bakurikimaha!"* |
| 12 | **Daimaô #1/#2** | `4342` / `25437` | `s0:c11` | 1.63s | `52` / `player` | Unused `[CUT]` | Goku | ぜってえ許せねえ! | *"I'll never forgive you!"* |
| 13 | **Daimaô #1/#2** | `4342` / `25437` (+`25469`) | `s0:c18` | 1.54s | `60` / `player` | Direct | Daimao | 貴様一体…! | *"Ghh... Who the hell are you...?!"* |
| 14 | **Daimaô #1/#2** | `4342` / `25501` | `s2:c13` | 1.48s | `33` / `enemy` | Unused `[CUT]` | Daimao | 貴様もこれで最後だ。 | *"This is the end for you too!"* |
| 15 | **Daimaô #1/#2** | `4342` / `25437` | `s0:c17` | 1.09s | `52` / `player` | Direct | Daimao | やってくれたな! | *"You'll pay for that...!"* |
| 16 | **Tenshinhan #2** | `6206` / `25597` | `s1:c11` | 1.75s | `32` / `enemy` | Unused `[CUT]` | Tenshinhan | や、やめろ! | *"S-Stop!"* |
| 17 | **Piccolo Jr** | `6823` / `25657` | `s1:c16` | 0.85s | `38` / `enemy` | Direct | Piccolo Jr | 消えてなくなる! | *"Disappear forever!"* |
| 18 | **Vegeta** | `7475` / `25720` | `s1:c12` | 1.21s | `40` / `enemy` | Direct | Vegeta | 終わりだ、カカロット。 | *"It's over, Kakarot!"* |
| 19 | **Vegeta** | `7475` / `25720` | `s1:c13` | 0.94s | `32` / `enemy` | Direct | Vegeta | くたばっちまえ! | *"Drop dead!"* |
| 20 | **Freeza** | `5006` / `25791` | `s1:c16` | 1.46s | `35` / `enemy` | Direct | Freeza | もう許さんぞ! | *"I won't forgive you anymore!"* |
| 21 | **Freeza** | `5006` / `25791` | `s1:c14` | 0.93s | `43` / `enemy` | Direct | Freeza | かかったね。 | *"You fell for it..."* |
| 22 | **Freeza** | `5006` / `25759` | `s0:c14` | 0.88s | `51` / `player` | Direct | Freeza | むっときたよ。 | *"Now you've made me angry..."* |
| 23 | **Freeza** | `5006` / `25791` | `s1:c17` | 0.87s | `38` / `enemy` | Direct | Freeza | ふざけるな! | *"Don't mess with me!"* |
| 24 | **Cell #1** | `8011` / `25917` | `s2:c1` | 12.46s | `30` / `player` | Unused `[CUT]` | Cell/Goku | やめろ!そんなにパワーを上げた状態でかめはめ波を! / こっちだ、セル! | *"Stop! Firing a Kamehameha with your power raised that high...!"* / *"Over here, Cell!"* |
| 25 | **Cell #1** | `8011` / `25948` | `s3:c1` | 8.81s | `78` / `player` | Direct | Cell | 貴様にその位置からかめはめ波は撃てはせんぞ。 / 撃てば地球そのものが大変なことになる。 | *"You can't fire a Kamehameha from that position!"* / *"If you do, the Earth itself will be in terrible trouble!"* |
| 26 | **Cell #1** | `8011` / `25887` | `s1:c12` | 0.91s | `35` / `enemy` | Direct | Cell | ちょっとやりすぎたかな。 | *"Did I overdo it a little...?"* |

### 4.3 Unsubtitled Battle-Specific Clips (91 Clips)

Intentionally left unsubtitled (kiai, grunts, laughs, attack names, and battle-unique SFX); listed below per battle so no future re-scan is needed:
- **`tao1` (14)**: `s0:c12(0.30s)`, `s0:c16(0.35s)`, `s0:c17(0.44s)`, `s0:c18(0.47s)`, `s0:c19(0.64s)`, `s0:c20(0.46s)`, `s0:c21(0.45s)`, `s0:c22(0.38s)`, `s2:c0(1.34s)`, `s2:c1(0.33s)`, `s2:c2(0.31s)`, `s2:c3(0.22s)`, `s2:c4(0.25s)`, `s2:c5(0.27s)`
- **`tien1` (16)**: `s0:c18(0.37s)`, `s0:c19(0.81s)`, `s0:c20(0.44s)`, `s0:c21(0.40s)`, `s0:c22(0.16s)`, `s1:c11(0.29s)`, `s1:c14(0.41s)`, `s1:c15(0.27s)`, `s1:c16(0.27s)`, `s1:c17(0.45s)`, `s1:c18(0.49s)`, `s1:c19(0.74s)`, `s1:c20(0.49s)`, `s1:c21(0.78s)`, `s1:c22(0.49s)`, `s2:c10(0.64s)`
- **`daimao1` (11)**: `s0:c16(0.31s)`, `s1:c13(0.30s)`, `s1:c14(0.18s)`, `s1:c15(0.25s)`, `s1:c18(0.49s)`, `s1:c20(1.19s)`, `s2:c11(0.78s)`, `s2:c14(0.46s)`, `s2:c15(0.39s)`, `s3:c0(0.31s)`, `s3:c2(5.55s)`
- **`tien2` (6)**: `s0:c13(0.61s)`, `s0:c16(0.58s)`, `s1:c12(0.30s)`, `s1:c13(0.22s)`, `s1:c15(0.73s)`, `s1:c16(0.66s)`
- **`piccolojr` (13)**: `s0:c16(0.45s)`, `s0:c17(0.44s)`, `s0:c18(0.42s)`, `s1:c9(0.23s)`, `s1:c10(0.44s)`, `s1:c11(0.25s)`, `s1:c12(0.45s)`, `s1:c13(0.36s)`, `s1:c14(0.67s)`, `s1:c15(0.50s)`, `s1:c17(0.39s)`, `s1:c21(0.22s)`, `s1:c22(0.13s)`
- **`vegeta` (9)**: `s0:c7(1.24s)`, `s0:c17(0.17s)`, `s0:c18(0.29s)`, `s0:c19(0.66s)`, `s1:c9(2.28s)`, `s1:c10(0.25s)`, `s1:c11(0.31s)`, `s1:c14(0.83s)`, `s1:c15(0.37s)`
- **`ffreeza` (1)**: `s0:c14(1.20s)`
- **`cell1` (5)**: `s0:c14(0.38s)`, `s0:c16(0.85s)`, `s0:c18(0.16s)`, `s3:c0(3.62s)`, `s3:c2(2.80s)`
- **`cell2a` (16)**: `s0:c10(0.34s)`, `s0:c11(0.34s)`, `s0:c12(0.15s)`, `s0:c13(0.16s)`, `s0:c14(0.21s)`, `s0:c15(0.48s)`, `s0:c16(0.34s)`, `s0:c19(0.96s)`, `s0:c20(0.73s)`, `s0:c21(0.27s)`, `s0:c22(0.28s)`, `s0:c23(1.33s)`, `s1:c10(0.16s)`, `s1:c14(0.31s)`, `s1:c15(0.66s)`, `s1:c16(0.51s)`
