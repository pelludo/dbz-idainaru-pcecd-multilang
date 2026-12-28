# Latin American Spanish Translation Style Guide (`es-419`)

Reference guide for the neutral Latin American Spanish (`es-419`) translation of **Dragon Ball Z: Idainaru Son Gokuu Densetsu** (cutscene subtitles, battle taunts, battle attacks, Theater Mode, menus, move cards, and credits).

Technical timing and VRAM rules remain defined in [CUTSCENE_SUBTITLES.md § 3](CUTSCENE_SUBTITLES.md#3-mandatory-engineering-protocols-cutscenes), [BATTLE_TAUNTS.md § 3](BATTLE_TAUNTS.md#3-speaker-detection--option-b-coordinate-positioning), and [BATTLE_ATTACKS.md](BATTLE_ATTACKS.md).

---

## 1. Editorial Philosophy

- **FR editorial base + JP (`"jp"`) reference**: the `es-419` translation uses the **French (`fr/`)** version—already refined for tone, pacing, and *keigo* fidelity—as its editorial baseline, while always checking the **original Japanese script (`"jp"`)** for nuance, intent, and semantic accuracy.
- **Mandatory preservation of the Japanese script (`"jp"`)**: follow the global rule in [TRANSLATION_STYLE.md § 5](TRANSLATION_STYLE.md#5-preserving-japanese-source-scripts) (keep `"jp"` in every cue and `"original_jp"` in menus/system/credits).
- **Reuse of timings and VRAM**: `start_sec`, `end_sec`, `vram_sub_spr`, and `speaker` fields in the base JSONs are already calibrated to the Japanese ADPCM audio; reuse them directly as the structural skeleton for `es-419/`.
- **Option A — Strict romaji names and techniques**: matching English ([TRANSLATION_STYLE.md §§ 1–2](TRANSLATION_STYLE.md#1-attack--technique-names--keep-authentic-romaji)) and French ([TRANSLATION_STYLE_FR.md § 1](TRANSLATION_STYLE_FR.md#1-editorial-philosophy)), all character and technique names keep the project's romaji spelling:
  - Characters: `Son Goku`, `Son Gohan`, `Freeza`, `Kuririn`, `Tenshinhan`, `Kamesennin`, `Tsurusennin`, `Karin`, `Piccolo Daimao`, `Piccolo Jr`, `Tao Pai Pai`, `Vegeta`, `Nappa`, `Cell`.
  - Techniques: `Kamehameha`, `Genkidama`, `Kienzan`, `Taiyoken`, `Gyarikku Ho`, `Kikoho`, `Makankosappo`, `Kaioken`, `Shunkan Ido`, `Dodonpa`, `Masenko`.

---

## 2. Neutral Latin American Spanish & *Keigo* (`tú` / `usted`)

- **Regional standard (`es-419`)**: neutral Latin American Spanish natural across all of Hispanic America:
  - Use **`tú`** or **`usted`** in the singular according to hierarchy, following the register and politeness choices established in the French translation ([TRANSLATION_STYLE_FR.md § 2](TRANSLATION_STYLE_FR.md#2-tu-vs-vous-keigo--perfect-edition)), with the Japanese script (`"jp"`) as reference.
  - Use **`ustedes`** exclusively for the plural (never `vosotros`, nor Peninsular conjugations like *tenéis* / *decid*).
  - Avoid *voseo* (`vos`, *tenés*, *decime*) and heavily regional slang (Mexicanisms, Argentinisms, etc.).

### Form-of-Address Matrix (*keigo* inherited from FR / JP)

| Relationship / Character | Form used | Main nuance |
| :--- | :--- | :--- |
| **Son Goku → everyone** | `tú` always | Rural, direct speech with no politeness markers (including `Kamesennin`, `Karin`, `Kaio`, `Kami-sama`). |
| **Son Gohan → adults / Piccolo / Vegeta / Cell** | `usted` (outside immediate family) | Strict upbringing instilled by Chichi; elders address him with `tú`. |
| **Vegeta / Piccolo → Z-Team** | `tú` | Pride, distance, or superiority. |
| **Humans (`Kuririn`, `Yamcha`, `Tenshinhan`, `Bulma`)** | `tú` among peers; `usted` to masters/deities | Camaraderie among peers; respect toward `Kamesennin`, `Karin`, `Kami-sama`. |
| **Freeza → everyone** | icy, polite `usted` | Reflects his hyper-polite, condescending Japanese; `Goku` and `Vegeta` reply with `tú`. |
| **Cell → adults vs. Gohan** | `usted` to adults; `tú` to Gohan | Arrogant courtesy toward `Piccolo`, `Vegeta`, `Goku`; disdain toward young Gohan (`tú`), who replies with `usted`. |
| **Tao Pai Pai / Piccolo Daimao** | arrogant, brutal `tú` | Sadistic or imperious contempt toward everyone. |
| **Tenshinhan (22nd vs. 23rd Budokai)** | `usted` to `Tsurusennin` at first; `tú` to Goku | Breaks with his master in the 22nd; respectful rivalry in the 23rd (and `usted` to `Kamesennin`). |
| **Tenkaichi Budokai Announcer / Narrator** | `usted` / `ustedes` (announcer); epic register (narrator) | Enthusiastic sports-commentator tone for the audience and fighters. |

---

## 3. Forms of Address & Narrative Fidelity

- `Piccolo` calls Goku `Son`.
- `Vegeta` calls Goku `Kakarot`.
- `Goten` calls Gohan `Hermano` / `Hermano mayor` and Goku `Papá`.
- `Bulma` calls Goku `Goku`.
- Preserve `Tao Pai Pai`'s wordplay where the dialogue allows.
- **Do not break the 4th wall**: avoid video-game terms in character dialogue (e.g., translate `次のステージだ` as `"¡Vamos hacia la siguiente batalla!"` rather than `"¡Al siguiente nivel!"`).

---

## 4. Technical Constraints & Spanish Typography

- **Available character sets**:
  - **8×16 engine** (`tools/font_8x16.py`, menus / system / credits): ASCII `0x20..0x7E` + 18 Spanish glyphs at `0xA0..0xB1` (`á é í ó ú ü ñ Á É Í Ó Ú Ü Ñ ¿ ¡ º ª`).
  - **Subtitle / Battle Taunts / Battle Attacks engine** (`tools/subtitle_engine.py`, `get_font_chars_order("es-419")`, 86 glyphs): ASCII + `á é í ó ú ü ñ Á É Í Ó Ú Ü Ñ ¿ ¡` (fits comfortably within the 2,048 B Battle Taunts Bubble Rasterizer limit).
  - **Bitmap graphic fonts** (`tools/patch_graphics_en.py`, `tools/patch_move_cards_and_cyan_hud.py`, `tools/patch_theater_mode.py`): `graphics_strings.json` and `move_cards.json` use **unaccented uppercase** (`A–Z`, keeping `Ñ`, `¿`, `¡`, e.g., `¿QUE HISTORIA ELIGES?`, `EJERCITO RED RIBBON`). `theater_catalog.json` (`ARCADE_FONT_6X7`) uses **pure ASCII** (`0x20..0x7F`, no accents, `Ñ`, `¿`, or `¡`, matching French).
- **Width limits**: `<= 192 px` per line in cutscenes (validated by `tools/srt_to_subtitles.py`), `<= box_width` in battle taunts, `<= 72 px` on Move Cards.
- **Punctuation**: use paired opening and closing marks **`¿...?`** and **`¡...!`** (no space before `?` or `!`), straight quotes `"..."`, and keep English/romaji karaoke lines (`SPARKING!`) intact on `line1`.
