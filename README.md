# Dragon Ball Z: Idainaru Son Gokuu Densetsu (PC Engine CD) — Multilingual Fan Translation v1.0

Multilingual fan translation of **Dragon Ball Z: Idainaru Son Gokuu Densetsu** (*PC Engine CD / Super CD-ROM²*, 1994, Bandai), available in **6 languages at 100% coverage** (**English, French, Latin American Spanish, Brazilian Portuguese, Italian, and German**), plus an experimental **Multi-6 v1.0** single-disc build.

> [!NOTE]
> Developers, contributors and AI agents: see [AGENTS.md](AGENTS.md) and [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

---

## About the Game

*Dragon Ball Z: Idainaru Son Gokuu Densetsu* ("The Great Legend of Son Goku") is a Japan-only Super CD-ROM² game released by Bandai in 1994 for the PC Engine CD. It retells the Dragon Ball Z saga, from the Saiyan arrival through Namek and the Androids, up to the Cell Games, as a mix of fully voiced animated cutscenes and one-on-one fighting battles. Characters pick moves from a menu in battle and the fights are punctuated by voiced taunts and attack calls. Its story scenes use the original voice cast and animation, which are what this patch subtitles.

---

## Supported Languages

All 6 standalone builds are at **100% coverage** (`--strict`):

| Language | Build Flag | BPS Patch | Status |
| :--- | :--- | :--- | :--- |
| English | `--lang en` | `Dragon_Ball_Z_English_v1.0.bps` | 100% (`--strict`) |
| French | `--lang fr` | `Dragon_Ball_Z_French_v1.0.bps` | 100% (`--strict`) |
| Spanish (Latin America) | `--lang es-419` | `Dragon_Ball_Z_Spanish_LatAm_v1.0.bps` | 100% (`--strict`) |
| Portuguese (Brazil) | `--lang pt-BR` | `Dragon_Ball_Z_Portuguese_BR_v1.0.bps` | 100% (`--strict`) |
| Italian | `--lang it` | `Dragon_Ball_Z_Italian_v1.0.bps` | 100% (`--strict`) |
| German | `--lang de` | `Dragon_Ball_Z_German_v1.0.bps` | 100% (`--strict`) |

> [!NOTE]
> An **experimental Multi-6 v1.0** build (`build_multi6.py`, `Dragon_Ball_Z_Multi6_v1.0.bps`, all 6 languages on one disc via an expanded Track 02 `+01:00:00` + standard 15-track CUE + `SELECT` Options menu) is also available, sharing the same engine, timings, and subtitles as the monolingual `v1.0` patches, with slight extra CD seek times on non-English languages — **single-language builds above remain the recommended builds**. Details and side effects: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#experimental-multi-6-v10-build-build_multi6py).

---

## What the Patch Does

- **Localized text everywhere**: menus, system warnings, chapter/battle/event menus and end credits, using a new half-width 8×16 font (full ASCII plus accented glyphs for FR/ES/PT/IT/DE).
- **Localized redrawn graphics**: battle HUD, move cards, story banners and title screen subtitle adapted for each language.
- **Subtitled cutscenes**: all story cutscenes, defeat scenes and Easter eggs are subtitled in sync with the Japanese voices (karaoke-style subtitles for the Cha-La opening).
- **Battle voice subtitles**: all 118 move-selection taunt clips and all 26 spoken battle attack clips are subtitled.
- **Secret Theater Mode**: replay any cutscene or voice clip from the title screen.
- Your **save games (Backup RAM) stay compatible**.

### Translation Coverage

| Area | Coverage |
| :--- | :--- |
| Menus, system warnings, credits, HUDs, move cards | 100% |
| Story cutscenes (`#01`–`#47`) | 47 / 47 |
| End credits (`#48`) | Music only (localized credit cards patched) |
| Game over / defeats (`#49`–`#60`) | 12 / 12 |
| Easter eggs (`#61`–`#64`) | 4 / 4 |
| Battle taunts (`#65`) | 118 / 118 clips |
| Battle attacks (`#66`) | 26 / 26 spoken clips (`21` in-game + `5` unused `[CUT]`) |

---

## How to Patch

You need:
- A dump of the **original Japanese game** (`Dragon Ball Z - Idainaru Son Gokuu Densetsu`), **Track 02** (data track) with CRC-32 `0x493418A5`.
- A BPS patcher (e.g. [RomPatcher.js](https://www.marcrobledo.com/RomPatcher.js/) in your browser, or Floating IPS / Flips) and the `.bps` patch for your language (e.g. `Dragon_Ball_Z_French_v1.0.bps`, `Dragon_Ball_Z_English_v1.0.bps`, … — see [Supported Languages](#supported-languages)) from **GitHub Releases** (or built locally into `patches/`).

Steps:
1. Apply the `.bps` patch to the original Track 02 `.bin` with your BPS patcher, saving the result under a new name.
2. Replace the Track 02 file in the `.cue` (keep the audio tracks untouched).
3. Load the `.cue` in a Super CD-ROM² emulator (e.g. Mesen, Mednafen) or on a flash cart/ODE.

Requires the **Super CD-ROM² System Card v3.00**.

Building the patch from source: see [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#4-build-system--tests). Want to add another language? See [docs/TRANSLATION_PLAN.md](docs/TRANSLATION_PLAN.md).

---

## Secret Theater Mode

Press **`SELECT` on the Title Screen** to open the Theater (`#01`–`#66`).

| Button | Action |
| :--- | :--- |
| `UP` / `DOWN` | Move in the list |
| `LEFT` / `RIGHT` | Page ±16 |
| `I` / `RUN` | Play the sequence (or open `#65` / `#66`) |
| `SELECT` | Play Saga (continuous playback) |
| `II` | Back to the Title Screen |

- **`#65` Battle Taunts**: test menu to listen to all move-selection voice clips with their subtitles. Controls: [BATTLE_TAUNTS.md § 5](docs/BATTLE_TAUNTS.md#5-65-battle-taunts-test-menu-submenu-toolspatch_theater_modepy).
- **`#66` Battle Attacks**: scene-test menu for the 26 spoken battle attack clips with their subtitles (`21` animated scenes + `5` unused JP `[CUT]` previews). Controls: [BATTLE_ATTACKS.md § 3](docs/BATTLE_ATTACKS.md#3-66-battle-attacks-test-menu-submenu-toolspatch_theater_modepy).

---

## Notes

- The original game is not included; you must supply your own dump.
- Only emulators/hardware compatible with Super CD-ROM² v3.00 are supported.
- **Emulator note (Cha-La opening subtitles / Geargrafx)**: *Cha-La Head-Cha-La* (`opening_chala`) is the only cutscene synchronized via Redbook CD-DA subcode (`CD_SUBQ` `$E01E`). Older **Geargrafx** builds (such as RetroArch `1.6.4-11-g351c544`) contain an upstream emulation bug in `ScsiController::CommandReadSubcodeQ()` (returning the last data sector instead of the playing CD-DA Track 03 LBA, with an inverted relative LBA subtraction), which prevents Cha-La subtitles from appearing. Use **Beetle PCE** / **Beetle PCE FAST**, **Mesen**, **Mednafen**, or a newer **Geargrafx** build that includes the upstream `CommandReadSubcodeQ()` fix.

---

## Legal Disclaimer & License

- This is an unofficial, non-profit fan translation project and is not affiliated with, endorsed by, or connected to Bandai, Bird Studio, Shueisha, or Toei Animation.
- No copyrighted game assets (ROMs, CD images, audio, or graphics) are distributed in this repository.
- Tooling and scripts are licensed under the [MIT License](LICENSE). Forks for other languages or experiments are welcome.
