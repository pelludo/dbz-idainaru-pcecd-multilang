# Hardware Architecture, Memory Mapping & Verification Matrix

Reference technical specification covering **PC Engine CD / Super CD-ROM² hardware**, **resident & Work RAM memory maps**, **Track 02 free-space allocation**, **critical hardware quirks**, and the **hardware/emulator verification matrix**.

See [DEVELOPMENT.md](DEVELOPMENT.md) for the project overview and build instructions; [CUTSCENE_SUBTITLES.md](CUTSCENE_SUBTITLES.md) for the cutscene subtitle engine and catalog; and [BATTLE_TAUNTS.md](BATTLE_TAUNTS.md) for in-battle move-selection taunts.

This file is the **single source of truth** for memory maps (resident sectors, Work RAM, Track 02 free sectors). Other docs reference these ranges and must not redefine them.

---

## 1. Target Platform & Technical Specifications

- **Console**: NEC PC Engine CD-ROM² / TurboGrafx-CD.
- **Requirement**: Super CD-ROM² System Card (Version 3.00).
- **CPU**: HuC6280 (6502-compatible 8-bit CPU clocked at 7.16 MHz with block instructions `TMA`, `TAM`, `ST0`, `ST1`, `ST2`, `TST`, `CLA`, `CSH`, `CSL`, `SET`).
- **Video Display Controller (VDC)**: HuC6270.
  - Video RAM (VRAM): 64 KB (32,768 16-bit words addressed from `$0000` to `$7FFF`).
  - Screen resolution: 256×224 (`VDW` original: 160 scanlines `$009F` in cutscenes, expanded to 192 scanlines `$00BF` for subtitles; 224/232 scanlines in battle/menus).
  - Background Attribute Table (BAT): `$0000..$07FF` (`64x32`) or `$0000..$0FFF` (`64x64`).
  - Sprite Attribute Table (SATB): 64 hardware sprites located at `$0F00..$0FFF` (low VRAM, `$5E = $0F`) or `$7F00..$7FFF` (high VRAM, `$5E = $7F`).
- **Video Color Encoder (VCE)**: HuC6260 (512 total colors: 16 BG palettes × 16 + 16 Sprite palettes × 16).
- **Audio**: HuC6280 6-channel PSG, OKI MSM5205 ADPCM (`16,043.75 Hz`), and Redbook CD-DA audio.
- **Disc Format**: Yellow-Book CD-ROM Mode 1 (`2,352` bytes/sector = `16 B` header + `2,048 B` payload + `4 B` EDC + `8 B` reserved + `276 B` ECC); **Track 02** has `44,390` sectors (~104.4 MB), `CD_BASE_OFFSET = 225`.

---

## 2. Resident Sector Layouts, Work RAM & Track 02 Free Space

Multiple subsystems share resident Super CD-ROM² sectors (**Sector 230** and **Sector 227**) and Work RAM. `tools/sector_patcher.py` enforces non-overlapping byte ranges and recalculates Mode 1 EDC/ECC checksums across modified sectors.

### Resident Sector 230 (`$5800..$5FFF`, 2,048 bytes)
- `0x0AD..0x159` (`$58AD..$5959`, 173 B): Compressed Battle HUD RCR routine (Theater Mode / Step 6, `st6` compacted via `TII`).
- `0x15A..0x17B` (`$595A..$597B`, 34 B): `SMART_SATB_HOOK` (`$595A`) — called by `hook_vsync` (`$5A79`); skips clearing subtitle slots `0..11` when `SUB_ACTIVE != 0 && SUB_VISIBLE != 0 && $5F == 0`, otherwise falls back to full 64-slot `$4F8A`.
- `0x17C..0x186` (`$597C..$5986`, 11 B): `VSYNC_FB_HOOK` (`$597C`) — called from `$40C0`, invokes `SUB_VSYNC_FB` (`CODE_ORIGIN + 18`) when `SUB_ACTIVE != 0` and jumps to `$457B`.
- `0x187` (`$5987`, 1 B): Padding byte.
- `0x188..0x1BE` (`$5988..$59BE`, 55 B): Theater Mode `cmd 5` interceptor and dispatch (`TH_CMD5_ADDR = $5988`).
- `0x1BF` (`$59BF`, 1 B): Padding byte.
- `0x1C0..0x1CE` (`$59C0..$59CE`, 15 B): Overlay Battle RAM Restore trampoline (restores `$3545..$3FFF` from bank `$51 + $1D` via `MPR5` on mid-battle event exit).
- `0x1CF..0x1D1` (`$59CF..$59D1`, 3 B): Free gap.
- `0x1D2..0x278` (`$59D2..$5A78`, 167 B): 8×16 font rendering engine machine code (Step 2).
- `0x279..0x2B3` (`$5A79..$5AB3`, 59 B): Resident subtitle trampolines (Step 5).
- `0x2B4..0x7FF` (`$5AB4..$5FFF`, 1,356 B): 113-glyph ASCII + French accented 8×12 font tile patterns (Step 2).

### Resident Sector 228 (`$4800..$4FFF`, 2,048 bytes)
- `0x78A..0x7C8` (`$4F8A..$4FC8`, 63 B): Parameterized Smart SATB Clear & atomic DCR re-arm (`$4F8A` = vanilla 64-slot clear, `$4F8E` = clear `Y` slots from `$5E:X`, `$4FB4` = zero-slot exit, `$4FB9..$4FC7` = `SATB_REARM_ADDR`: `SEI`, re-enable HuC6270 `DCR=$0010` when `SUB_ACTIVE != 0`, `STZ $52`, `JMP $410D`).

### Resident Sector 227 (`$4000..$47FF`, 2,048 bytes)
- `0x0B4..0x0B6` (`$40B4`): `JSR hook_vsync` (Subtitle Engine).
- `0x0C0..0x0C2` (`$40C0`): `JSR $597C` (`hook_vsync_fb`, Subtitle Engine VBlank fallback when `$52 != 0`).
- `0x0F1..0x0F4` (`$40F1`): `JMP $4FB9; NOP` (`hook_satb_rearm`, atomically re-arms `DCR=$0010` when `SUB_ACTIVE != 0` after `($2053)` finishes).
- `0x0F9..0x0FC` (`$40F9`): `JMP hook_rcr; NOP` (Subtitle Engine).
- `0x10A..0x10C` (`$410A`): `JMP hook_rcr_post` (Subtitle Engine).
- `0x118..0x11A` (`$4118`): `JSR hook_idle` (Subtitle Engine).
- `0x14E..0x14F` (`$414E`): `cmd 5` vector redirected to `$5988` (Theater Mode).
- `0x15F..0x16E` (`$415F`): Scene exit cleanup hook (Subtitle Engine).

### Work RAM Allocations (`MPR1 = $F8`, `$2000..$3FFF`)
- `$20CC..$20DF`: Transient Zero Page scratch used by Subtitle Engine v3.5 (`$CC..$DF` in ZP alias `ZP_PTR0..VS_TMP0`), reused safely by the Battle Taunts Engine when cutscenes are inactive.
- `$264D..$2662`: Original game Backup RAM save struct (100% preserved).
- `$2668..$2670`: Theater Mode & Battle Taunts Test state:
  - `$2668` `TH_MODE` (`0` = normal game, `1` = Theater Single-Play, `2` = Theater Play-Saga, `3` = Battle Taunts Test, `4` = Battle Attacks Test)
  - `$2669` `TH_IDX`, `$266A` `TH_CHAIN`, `$266B` `TH_SCROLL`
  - `$266C` `TH_TAUNT_IDX`, `$266D` `TH_TAUNT_SCROLL`, `$266E` `TH_TAUNT_BG`, `$266F` `TH_TAUNT_BANK`, `$2670` `TH_TAUNT_CLIP`
- `$2671..$2675`: Battle Attack Subtitle Engine state:
  - `$2671` `ATK_SUB_ACTIVE`, `$2672` `TH_ATK_IDX`, `$2673` `TH_ATK_SCROLL`, `$2674` `ATK_WARMUP`, `$2675` `ATK_IN_SCENE`
- `$2680..$274D`: `#66 BATTLE ATTACKS` 20 Hz HUD VSync helper (`hud_vsync_tick` copied by `am_launch_scene`: emits `WAIT`/`MELEE`/edge-mask sprites into `s00..s06` and rotates BG Palette 7 `$071..$07E`; strictly below `$274F..$276F` actor slots).
- **CD RAM Bank `$51 + $01` (`$69`)**: **`$AC00..$BBFF`** (`4,096 B`) holds the Shared Battle Attack Subtitle Engine + 26-clip cue payload (cached via `$A7/$5B` at `$BBFE..$BBFF`, free during both `#66` and live battle attack scenes after `$6014` `cmd 1B`); `$BC00..$BC04` holds the `#66` transient ADPCM slot header.
- **CD RAM Bank `$51 + $1D` (`$85`)**: `$A000..$A7FF` (`2,048 B`) holds the Shared Battle Taunts Bubble Rasterizer (`sector 44389`, cached via `$DB/$5A` at `$A7FE..$A7FF`) during move selection (`$A000..$AABA` is otherwise used transiently by mid-battle event overlay backup when cutscenes run, and `$A800..$BFFF` is overwritten by 110–112 sector `cmd 1B` attack loads).
- **CD RAM Bank `$51 + $1E` (`$86`)**: Reserved for the game's PSG sound driver (`$48F6` -> `PSG_BIOS $E0D8`). Never overwrite.
- `$3513..$3544`: Cutscene Bank 0 actor timers/frames (`max 16` actors, 100% untouched).
- `$3545..$3FFF` (2,747 B): Cutscene Subtitle Engine v3.5 destination (`BASE_ADDR = $3545`, `SUB_ACTIVE = $3549`, `CODE_ORIGIN = $355C`). During active battle (and Battle Taunts), `$3555..$3C55` holds the live battle actor heap and `$3D63..$3D6A` holds battle fighter flags — **the Battle Taunts Engine never writes to `$3545..$3FFF`** (running instead in Bank 1 RAM at `$9800..$9FFF` and `$9280..$97FF`).
- `$3560..$357F`: System Card Font BIOS (`EX_GETFNT` `$E060`) scratch, used only during system warnings/menus when `SUB_ACTIVE == 0` (no collision with the subtitle engine).
- `$3D63..$3D6A`: Battle fighter flags (`$3D63` side: `$00 = Player`, `$FF = Enemy`), also pre-initialized by the `#65` submenu.

### Track 02 Free Trailing Sectors (`44,240..44,389`, ~305 KB) & Cutscene Tail Pools
- `44240..44241`: Cha-La Head-Cha-La subtitle payload.
- `44250..44253`: Secret Theater Mode Menu scene (`8 KB`).
- `44260..44275`: Wrong System Card 3.0 Easter Egg (4 variants, `32 KB`).
- `44280..44383`: ADPCM cutscene subtitle payloads (currently up to `44374`; the authoritative per-scene `payload_sec` list is `translation/subtitles/scenes.json`).
- `44384..44387`: Battle Taunts Test Submenu `#65` (`8 KB` max @ `$6000`).
- `44388`: Shared Battle Taunt Runtime (`2 KB` max @ `$9800`, `881 B` used).
- `44389`: Shared Battle Taunt Toriyama Bubble Rasterizer (`2 KB` max @ `$A000` in Bank `$51+$1D`, `2,048 B` incl. `$DB/$5A` cache signature).
- `16885..16938` (`54` sectors): Unused zero-padded tail of module `16811` (`n_sec=74`), used for Namek Saga (`16885..16916`), Final Ending (`16917..16926`), and Wrong SysCard Easter Eggs (`16931..16938`) subtitle payloads.
- `17001..17066` (`66` sectors): Unused zero-padded tail of module `16939` (`n_sec=62`), used for Cell Games (`17001..17032`), all 12 Defeat (`17033..17056`) subtitle payloads, `#66 BATTLE ATTACKS` submenu (`17057..17060`), and Shared Battle Attack Subtitle Engine (`17061..17062`) (`17063..17066` remaining free).
- `32085..32092` (End Credits module, `$6000..$9FFF`):
  - Sector `32085` (`$6000..$67FF`): `$608C..$60B9` 23-entry string pointer table + `$60BA..$6638` (`1,407 B`) string pool (code starts at `$6639`).
  - Sector `32088` (`$7800..$7FFF`): `$7F2E` (`JMP $7FE4; NOP`) + 17 B hook at `$7FE4..$7FF4` allowing `RUN` exit back to Theater Mode when `TH_MODE != 0` (Story Mode remains unskippable).
  - Sectors `32089..32091` (`$8000..$97FF`): Metasprite tables (`$806D..$80A2` master pointers) patched in-place/repacked with `32×16` (`ATTR=$0180`, even VRAM cell enforced) + `16×16` (`ATTR=$0080`) sprites by `tools/credits_layout.py`.
  - Sector `32092` (`$9800..$9FFF`): `$9D15` (`JMP $59D2` 8×16 font hook) + `$9D75..$9FFF` (`651 B` free `0xFF` tail) used for End Credits overflow strings and relocated `Card 18` (`$63FE`) `sub1` sprites.

---

## 3. Hardware Quirks & Critical Constraints for AI Agents

When modifying machine code or engine parameters, keep these immutable hardware rules in mind:

1. **MWR and BAT Bounds**: Cutscenes run in `64x32` (`MWR = $01`, `$0000..$07FF`) or `64x64` (`MWR = $05`, `$0000..$0FFF`). Never place subtitle sprites or fonts below `$1000` in cutscenes.
2. **SATB Overwriting by Game**: In `64x64` mode, the game's RLE loader overwrites `$0F00..$0FFF`. Subtitle Engine intercepts `cmd 3` (`$4458` -> `sub_c3`) and `cmd 16` (`$4472` -> `sub_c16`) to re-emit slots `0..15` and zero `16..63`. In battle mode, the Battle Taunts Engine uses fixed top SATB slots `sp52..sp63` (`$0FD0..$0FFF`) above HUD slots `0..6`.
3. **VRAM Sprite Alignment**: Each 16×16 sprite consumes 64 words (128 B). Subtitle VRAM allocations must be **64-word aligned** (`address & 0x3F == 0`) with `pat_lo + 26 <= 0xFF` (`pat_index = address >> 5`).
4. **VCE Color 0 and H-Blank**: Writing VCE colors outside H-Blank causes visible glitches on real hardware. Stage 0 of the cutscene RCR mask waits inside early H-Blank (`LDX #42; DEX; BNE`) before blacking VCE `$000` (absorbing up to +85 CPU cycles of sound-driver Timer IRQ latency without leaking into scanline 160).
5. **Track 02 Free Space Boundaries**: Never inject payloads past sector `44,389`.
6. **Disc Sector Integrity (Mode 1)**: Any raw sector edit must recalculate 32-bit EDC and Reed-Solomon ECC via `cd_mode1.recompute_sector()` (handled automatically by `SectorPatcher`).
7. **Subtitle Horizontal Centering Geometry**: Centered 192 px strips use `SATB_X0 = 64` (`$0040`), never `56` — derivation in [CUTSCENE_SUBTITLES.md Protocol 2](CUTSCENE_SUBTITLES.md#protocol-2-symmetrical-horizontal-centering-mathematics).
8. **Hardware ADPCM Playback Detection & Unfrozen `$22A3` Clock**:
   - System Card 3.0 `AD_STAT` (`$E045` -> `$F6DB`) signals active ADPCM playback via `$180D` bit 5 (`0x20`) or `$180C` bit 3 (`0x08`) (bit 0 is buffer-empty / stop).
   - BIOS `$22A3` half-buffer refill counter (from `AD_CPLAY` `$E03F -> $F61F`) advances `40.8483` ds per 16-sector refill and keeps counting across `SEI` freezes; how the engine combines it with the `$2ACA` VSync clock is described in [CUTSCENE_SUBTITLES.md § Synchronization Modes](CUTSCENE_SUBTITLES.md#synchronization-modes).
9. **Universal Zero-Blink Shot-Cut Interceptors (`sync_mode == 0 & 1`)**: `sub_c3`, `sub_c5`, `sub_c8` (with `arm_mask_sub` + `$F7` VDC register restore), `sub_c16`, and `sub_rcr_post` stay active for all cutscenes, backed by 2-frame SATB-DMA reveal (`SUB_READY = 2 -> 1`, slots `0..15` with 4 blank scanline mask sprites) and ABA-proof atomic `SUB_NEED_RND` (`2 -> 1 -> 0`). Never strip these to save payload space (see [CHANGELOG.md](CHANGELOG.md)).
10. **Resident VSync Dispatcher Gate (`$52`)**: In resident sector 227, `$40AD: LDA $52; BNE $40C0` skips `JSR hook_vsync` (`$40B4`) whenever `$52 != 0` (e.g. `patB` loaders set `$52 = 2` during `CD_READ`, and the script dispatcher at `$40DE` sets `$52 = $0F` during multi-frame `JMP ($2053)` steps). Any per-frame logic or compensation placed in `hook_vsync` is dead code while `$52` is set; and `SEI` sections freeze the VSync counter `$5C` for 15–30 frames — rely on the `$22A3` anchor (constraint 8), not on frame counting. To prevent mid-shot full-frame black flashes when `$52 != 0` skips `SUB_VSYNC` while `VDC CR` is OFF after RCR Stage 2 (which would otherwise latch HuC6270 `burst_mode` at `y=0`), `sub_rcr` disarms `RCR` to `$0000` after Stage 2 (never arming an RCR inside VBlank, which could latch stale `VDCS_RR` during SATB auto-DMA stalls in `$4F8A`!) and the resident `$40C0` hook (`VSYNC_FB_HOOK` at `$597C`) calls `SUB_VSYNC_FB` (`CODE_ORIGIN + 18`) whenever `$52 != 0` to restore VCE `$000`, `VDC CR`, and `RCR_Y159` (or saved parallax band) before `$457B`/`$5330`.
11. **Absolute Prohibition Against Touching HuC6280 Timer (`$0C00/$0C01`)**: Monopolized by the game's sound driver; never read, write, or reset `$0C00`/`$0C01`.
12. **Verified Cutscene Bus Mapping**: `MPR1 = $F8` (Work RAM), `MPR2 = $87` (Resident CD RAM), `MPR7 = $00` (System Card BIOS); temporary `MPR5` usage for overlay `$3545..$3FFF` backup (`bank $51 + $1D`) must save/restore `MPR5` via `TMA`/`TAM #$20`.
13. **CD-DA Track 03 Subcode Q Synchronization**: `idle_chk_subq` queries BIOS `CD_SUBQ` (`$E01E`), enforces `buf[3] == 0x01` (ignoring the 2.0s `INDEX 00` pregap), and preserves `INDEX 00`/`INDEX 01` in `build/*.cue`.
14. **Register Safety & 16-Bit Minute Math**: Preserve `A/X/Y` and `$FA/$FB` around `CD_SUBQ`; accumulate minutes in 16 bits (`ADC #60`) and guard `tenth_loop` (`CPX #9; BEQ`).
15. **Zero-Latency Adjacent Cue Transitions**: `sub_vsync` advances `SUB_PTR` right after `do_hide` and jumps directly to `check_eof` in the same frame.
16. **Exact OKI MSM5205 ADPCM Frequency (16,044 Hz)**: With `_dh = $0E = 14`, hardware sample rate is $32087.5 / (16 - 14) = 16043.75\text{ Hz}$ (decoding at 16,000 Hz drifts `+186 ms` over 68s).

> [!NOTE]
> Authoring rules (direct audio audit / ASR calibration, `.srt` pipeline, VRAM profilers) are not hardware constraints and live in [CUTSCENE_SUBTITLES.md](CUTSCENE_SUBTITLES.md) §§ 2–3.

---

## 4. Hardware & Emulator Verification Matrix

| Test ID | Scenario / Feature | Test Procedure | Expected Hardware / Emulator Outcome |
| :--- | :--- | :--- | :--- |
| **TC-01** | **RUN Button Cutscene Skip (Opening Intro)** | Boot `build/Dragon Ball Z (English).cue`. Press `RUN` during Opening Intro Parts 1, 2, or 3. | `$415F` cleanup resets `SUB_ACTIVE=0` and SATB; next cutscene starts cleanly with subtitles in sync. |
| **TC-02** | **Opening Theme Loop (Cha-La Head-Cha-La)** | Let Opening Sequence play through completely without input. | All 20 karaoke cues render with zero frame drops; VDW restores cleanly without tearing or VCE artifacts. |
| **TC-03** | **Theater Mode Navigation & Transitions** | From Title Screen press `SELECT`. Play `#01`, `#02`, `#61..#64`, test `SELECT` (Play Saga), and return to Story Mode. | All 64 sequences and Play Saga work seamlessly; Backup RAM save games stay 100% intact. |
| **TC-04** | **Bounded Loader `CD_READ` Retry / Bad Sector** | Simulate CD read errors on payload sectors (`44240` or `44280`). | Loader performs up to 5 retries; on failure falls back cleanly with `SUB_ACTIVE=0` and balanced stack without hanging. |
| **TC-05** | **RAM Write Range Audit (`$3545..$3FFF`)** | Run `tools/trace_ram_range.py --start 0x3545 --end 0x3FFF` or set Mednafen `wbreak 0x3545 0x3FFF w`. | No cutscene code writes into `$3545..$3FFF` during playback; actor state `$3513..$3544` is preserved. |
| **TC-06** | **Battle Taunts `#65` Submenu, 60 Hz Subtitles & Passthrough** | Run `./mesen/Mesen.app/Contents/MacOS/Mesen --testRunner` with `verify_battle_taunts.lua` (⚠️ script not present in the repo — to be recreated or committed). Test `#65` pagination (`UP/DOWN`, `LEFT/RIGHT`, `SELECT` BG), subtitled Tenshinhan #1 clips (`3958`/`22718`/`22725`), non-Tenshinhan passthrough (`Piccolo Jr`), and `RUN` exit. | Subtitles stay solid at 60 FPS with per-speaker placement; passthrough modules turn Display ON cleanly (`ta_warmup=20`, `$42F4`); `RUN`/`II` returns cleanly to `#65`. |
| **TC-07** | **Battle Attacks `#66` Submenu, Full Scenes & 60 Hz Subtitles** | From Theater Mode, open `#66 BATTLE ATTACKS (TEST MENU)`. Launch representative scenes with `I`/`RUN` (`Tao1`, `Tien1`, `Daimao`, `PiccoloJr`, `Vegeta`, `Freeza1`, `Cell1` `cell1_s3_c1` / `cell1_s1_c12`), test natural exit and `RUN`/`II` early exit, and test in-menu voice+subtitle preview (`cell1_s2_c1 [CUT]` on `I`/`RUN`/`SELECT`). | Full attack animations render cleanly (`$5E=$7F` via `$4721`, zero `#66` menu bleed, Display ON in `atk_vsync`), 60 FPS subtitles at VRAM `$7C00..$7EFF` render crisply and auto-hide on EOF, natural & `RUN`/`II` exits return cleanly to `#66`, and all 5 `[CUT]` entries preview their exact audio+subtitles in-menu on both `I`/`RUN` and `SELECT`. |
