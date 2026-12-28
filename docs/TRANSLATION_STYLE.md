# Translation Style & Naming Guidelines

Single source of truth for **shared localization rules** (English baseline and reference notes for French, Spanish, Portuguese, Italian, etc.) applied to cutscene subtitles, battle taunts, Theater Mode, menus, move cards, HUD graphics, and End Credits.

Timing/VRAM authoring rules live in [CUTSCENE_SUBTITLES.md § 3](CUTSCENE_SUBTITLES.md#3-mandatory-engineering-protocols-cutscenes) (cutscenes) and [BATTLE_TAUNTS.md § 3](BATTLE_TAUNTS.md#3-speaker-detection--option-b-coordinate-positioning) (taunt placement).

---

## 1. Attack & Technique Names — Keep Authentic Romaji

Iconic techniques MUST stay in Japanese romaji across cutscenes, move cards, and battle taunts:

| Use | Never |
| :-- | :-- |
| `Kamehameha` | — |
| `Dodonpa` | "Dodon Ray" |
| `Genkidama` | "Spirit Bomb" |
| `Taiyoken` | "Solar Flare" |
| `Kienzan` | "Destructo Disc" |
| `Gyarikku Ho` | "Galick Gun" |
| `Masenko` | — |
| `Kikoho` | "Tri-Beam" |
| `Makankosappo` | "Special Beam Cannon" |
| `Kaioken` | — |
| `Shunkan Ido` | — |

## 2. Character Names — Romaji Only

Across Theater Mode, menus, End Credits, battle taunts, and subtitles, always use authentic Japanese romaji names rather than localized dub names: `Tao Pai Pai`, `Tenshinhan`, `Piccolo Daimao`, `Piccolo Jr`, `Freeza`, `Kuririn`, `Kamesennin`, `Tsurusennin`, `Karin`.

## 3. Character Forms of Address

- Piccolo calls Goku `Son`.
- Vegeta calls Goku `Kakarot`.
- Goten calls Gohan `Big bro` and Goku `Dad`.
- Bulma calls Goku `Goku`.
- `Tao Pai Pai` preserves the dialogue pun where appropriate.

## 4. Formatting

- Consistent punctuation: `?!`, `...`, `!!`.
- **Punctuation spacing**:
  - **English (and ES / PT / IT / DE)**: never insert a space before `!`, `?`, `:`, or `;`.
  - **French**: follow standard French typography by inserting a space before `!`, `?`, `:`, and `;` (` !`, ` ?`, ` :`, ` ;`) across cutscenes, battle taunts, menus, and headers (since `RAW_FONT_5X7` lacks `U+202F`, a standard space is used). Only omit it locally if a specific line would exceed a tight speech-bubble width or the `2747 B` payload limit.
- Naturally English karaoke lines (`SPARKING!`) go on `line1` only (`line2: ""`) in English, and can be translated on `line2` in other languages (e.g., FR `"Etincelant!"`). Similarly, `CHA-LA HEAD-CHA-LA` comes from Japanese `へっちゃら` (*hetchara*, "no worries / unfazed") and can be translated on `line2` (e.g., EN `"No worries!"`, FR `"Pas de souci!"`) while staying within the strict `2747 B` karaoke payload budget.
- Rendered width limits: `<= 192 px` for cutscenes (validated by `tools/srt_to_subtitles.py`); `<= box_width` for battle taunts.
- **Do not break the 4th wall**: avoid meta or video-game terminology in character dialogue (e.g., translate `次のステージだ` as `"On to the next story!"` rather than `"On to the next stage!"`).

## 5. Preserving Japanese Source Scripts

- Whenever transcribing, verifying, or editing spoken dialogue from the original Japanese `.wav` files (whether for **English** or **French** — `translation/subtitles/<lang>/*.json`, `battle_taunts.json`, `battle_attacks.json`), always save the Japanese transcription in a `"jp"` field inside each cue object (and keep `"original_jp"` in menus/system/credits).
- Binary compilers (`subtitle_engine.py`, `patch_battle_taunts.py`, `patch_battle_attacks.py`) ignore `"jp"`, so it adds **0 bytes** of ROM/RAM overhead while ensuring that checking or polishing JP → EN lines enriches the shared Japanese source archive for French and any future language.

---

## 6. Localization Notes for Future Languages (ES / PT / IT / ...)

### 6.1 Tao Pai Pai Name Pun (`tao_intro_p1`, cue `#01`)

- **Japanese script**: `兄ちゃん、タオパイパイってなんだかオッパイみたいな名前だね。` (*Nīchan, Tao Pai Pai tte nandaka oppai mitai na namae da ne.*)
- **Timing note**: Goten says `兄ちゃん` (*Big bro / Grand frère*) starting at **`start_sec: 17.3`** in `tao_intro_p1.wav` (not `18.4`).
- **Why literal translation fails**: In Japanese, **`パイパイ` (*Pai Pai*)** rhymes directly with **`オッパイ` (*oppai*, childish word for "boobies / tétés")**, which makes Goten think the name sounds silly and weak (leading into Gohan's reply: *"Yeah, it sure doesn't sound very tough..."*). Translating *oppai* literally destroys the phonetic pun because *Tao Pai Pai* does not rhyme with *boobies* or *tétés*.
- **Recommended localization strategy**: Substitute a harmless/silly word that **rhymes phonetically with *Pai Pai*** so the joke lands naturally:
  - **English**: `'apple pie'` (`"Big bro, 'Tao Pai Pai' / sounds like 'apple pie'!"`)
  - **French**: `'papaye'` (`"Grand frère, 'Tao Pai Pai', / on dirait 'papaye' comme nom!"`)
  - **Future ES / PT / IT**: `'papaya'` (ES) / `'papaia'` (PT / IT) work directly with the exact same rhythm and humor.

### 6.2 Battle HUD Commands & Stance Icons (`graphics_strings.json` & `move_cards.json`)

The battle screen uses **two separate HUD graphics** that must stay consistent in every language:
1. **Active Battle HUD** (`translation/<lang>/graphics_strings.json` → `stance_labels` & `buttons`, compiled by `tools/patch_graphics_en.py`).
2. **Dimmed Cyan Battle HUD** shown during move selection (`translation/<lang>/move_cards.json` → `cyan_hud`, compiled by `tools/patch_move_cards_and_cyan_hud.py`).

| Slot | Japanese | Meaning in Gameplay | English (Active / Cyan) | French (Active / Cyan) |
| :--- | :--- | :--- | :--- | :--- |
| Button 1 | `ブロー` (*Blow*) | Close-range melee attack | `MELEE` / `MEL` | `MELEE` / `MEL` |
| Button 2 | `シュート` (*Shoot*) | Ki / ranged attack | `SHOOT` / `SHT` | `TIR` / `TIR` |
| Button 3 | `ガード` (*Guard*) | Defensive guard | `GUARD` / `GRD` | `GARDE` / `GRD` |
| Button 4 | **`キープ`** (*Keep*) | **Accelerated Ki recovery stance** | **`REST`** / **`RST`** | **`REPOS`** / **`REP`** |
| Stance 0 | `静` (*Still*) | Waiting / neutral stance | `WAIT` / `WAIT` | `ATT` / `ATT` |
| Stance 1 | `攻` (*Attack*) | Offensive stance | `ATK` | `ATK` |
| Stance 2 | `追` (*Pursue*) | Rushing / chasing opponent | `RUSH` / `RSH` | `RUEE` / `RUE` |
| Stance 3 | `防` (*Defend*) | Defensive stance | `DEF` | `DEF` |
| Stance 4 | `間` (*Distance*) | Keeping distance | `DIST` / `DIST` | `DIST` / `DIST` |
| Stance 5 | `気` (*Ki*) | Ki charging / recovery | `KI` | `KI` |

Key pitfalls for future languages:
- **`キープ` (*Keep*) is *wasei-eigo***: A literal translation like `KEEP` (EN) or `STOCK` (FR) is ambiguous because players cannot tell it accelerates **Ki recovery**. Prefer clear action words meaning "rest / recover / charge" (`REST`/`RST`, `REPOS`/`REP`; e.g., `DESC`/`DES` or `CARG`/`CRG` in ES/PT, `RIP`/`REC` in IT).
- **Keep Active & Cyan HUDs in sync**: Always override `cyan_hud` keys (`rsh`, `wait`, `dist`, `mel`, `sht`, `grd`, `kep`) in `move_cards.json` so the dimmed HUD during move selection matches the active HUD.
- **ASCII bitmap font limits**: `FONT_MINI`, `FONT_BTN`, `FONT_HEADER` (`tools/patch_graphics_en.py`) and `FONT_3X6` (`tools/patch_move_cards_and_cyan_hud.py`) only contain subsets of uppercase ASCII glyphs—check missing characters before adding new labels, and note that 15 px wide stance labels in `FONT_MINI` (such as `RUSH` or `RUEE`) must be drawn at `x0 = 1` to preserve the 16×16 box border.
