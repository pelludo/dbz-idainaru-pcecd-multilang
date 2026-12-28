# Brazilian Portuguese Translation Style Guide (`pt-BR`)

Reference guide for the neutral standard Brazilian Portuguese (`pt-BR`) translation of **Dragon Ball Z: Idainaru Son Gokuu Densetsu** (cutscene subtitles, battle taunts, battle attacks, Theater Mode, menus, move cards, and credits).

Technical timing and VRAM rules remain defined in [CUTSCENE_SUBTITLES.md § 3](CUTSCENE_SUBTITLES.md#3-mandatory-engineering-protocols-cutscenes), [BATTLE_TAUNTS.md § 3](BATTLE_TAUNTS.md#3-speaker-detection--option-b-coordinate-positioning), and [BATTLE_ATTACKS.md](BATTLE_ATTACKS.md).

---

## 1. Editorial Philosophy, Variant & Overall Tone

- **FR editorial base + JP (`"jp"`) reference**: the `pt-BR` translation uses the **French (`fr/`)** version—already refined for pacing, tone, and *keigo* fidelity—as its editorial baseline, while always checking the **original Japanese script (`"jp"`)** to validate nuance, intent, and semantic accuracy.
- **Mandatory preservation of the Japanese script (`"jp"`)**: follow the global rule in [TRANSLATION_STYLE.md § 5](TRANSLATION_STYLE.md#5-preserving-japanese-source-scripts) (keep `"jp"` in every cue and `"original_jp"` in menus/system/credits).
- **Reuse of timings and VRAM**: `start_sec`, `end_sec`, `vram_sub_spr`, and `speaker` fields in the base JSONs are already calibrated to the Japanese ADPCM audio; reuse them directly as the structural skeleton for `pt-BR/`.
- **Standard neutral Brazilian Portuguese (`pt-BR`)**: natural across all of Brazil and intelligible in Portugal, avoiding European Portuguese (which sounds stiff in Brazil).
- **Zero regional slang**: avoid regionalisms (Carioca, Paulista, etc.) and overly colloquial filler like *mano*.
- **Intact romaji**: strictly preserve all project character and technique names ([TRANSLATION_STYLE.md §§ 1–2](TRANSLATION_STYLE.md#1-attack--technique-names--keep-authentic-romaji)):
  - Characters: `Son Goku`, `Son Gohan`, `Goten`, `Freeza`, `Kuririn`, `Tenshinhan`, `Kamesennin`, `Tsurusennin`, `Karin`, `Piccolo Daimao`, `Piccolo Jr`, `Tao Pai Pai`, `Vegeta`, `Nappa`, `Cell`, `Ginyu`, `C-19`.
  - Techniques: `Kamehameha`, `Genkidama`, `Kienzan`, `Taiyoken`, `Gyarikku Ho`, `Kikoho`, `Makankosappo`, `Kaioken`, `Shunkan Ido`, `Dodonpa`, `Masenko`.
- **Punchy action**: prefer the *pretérito perfeito* in dynamic, tense dialogue (*Você conseguiu!*, *Acabou!*).

---

## 2. Pronouns & Grammar

- **Informal singular = `Você`**: always conjugated in the 3rd person singular (*Você é*, *Você vai*). **Avoid the pronoun `tu`** to keep the text consistent.
- **Formal singular = `O senhor` / `A senhora`**: also 3rd person singular, reserved for strict respect or icy politeness.
- **Plural = `Vocês`**: never `vós` (archaic/biblical).
- **Frequently explicit subject**: unlike Spanish or Italian, keep `você` more often to avoid ambiguity with *ele/ela* (expect ~+5% length vs. French in some lines and watch the 192 px limit).
- **Object pronouns by register**:
  - The spoken mix **`você` + `te`** (*Vou te derrotar!*) works very well for Goku and intense fights.
  - In elevated/polite registers (e.g., calm Freeza), strictly enforce **`o` / `a` / `lhe`** (*Vou eliminá-lo.*, *Permita-me mostrar-lhe.*).

---

## 3. Key Character Registers (through Cell)

| Character | Form of address | Tone, vocabulary, and nuances |
| :--- | :--- | :--- |
| **Son Goku** | `Você` with everyone (including deities and enemies) | Spontaneous, direct, and rural (*Ei!*, *Nossa!*, *Droga!*), `você + te` in battle. |
| **Son Gohan** | `O senhor` (`Senhor Piccolo`) for elders/masters; warm `você` with Goten | Strict upbringing with adults; cold, sharp, unfiltered switch against Cell in SSJ2 (*Você vai pagar!*). |
| **Goten** | Curious, childlike `Você` | Calls Gohan `Gohan` or `irmão`, and Goku `papai`. |
| **Vegeta** | Curt, haughty, princely `Você` | Arrogant vocabulary (*verme*, *inseto*, *maldito*, *lixo*), never street slang; calls Goku `Kakarot`. |
| **Piccolo** | Deep, laconic, gruff `Você` | Direct and restrained; calls Goku `Son`. |
| **Freeza** | `O senhor` / `Os senhores` or ultra-refined `você` with `o/a/lhe` | Icy, aristocratic politeness while in control; brutal shift to hateful, coarse language against SSJ Goku (*Seu maldito!*). |
| **Cell (Perfect)** | Elevated, theatrical `Você` | Arrogant and refined (*Esplêndido!*), before losing composure against SSJ2 Gohan. |
| **Ginyu Force & C-19** | Respectful `O senhor` (`Senhor` / `Grande Freeza`) for Ginyu Force; cold, mechanical `o senhor` for C-19 | Military/devotional formality (Ginyu) or robotic/impassive tone (C-19). |
| **Humans (`Kuririn`, `Yamcha`, `Tenshinhan`, `Bulma`)** | `Você` among peers; `o senhor` to masters/deities | Camaraderie among friends; respect for `Kamesennin`, `Karin`, `Kami-sama`. |
| **Tao Pai Pai / Piccolo Daimao** | Arrogant, brutal `Você` | Sadistic or imperious contempt toward everyone (preserve Tao Pai Pai's wordplay where possible). |
| **Tenkaichi Budokai Announcer / Narrator** | `Vocês` / `o senhor` (announcer); epic register (narrator) | Sports-commentator enthusiasm; do not break the 4th wall in character dialogue. |

---

## 4. Technical Constraints & Portuguese Typography

- **Attached punctuation**: **zero space** before `?`, `!`, `:`, and `;` (and no inverted `¿` / `¡`). Straight quotes `"..."`. Keep English/romaji karaoke lines (`SPARKING!`) intact.
- **Available character sets per engine**:
  - **5×7 engine — Cutscenes / Battle Taunts / Battle Attacks** (`tools/subtitle_engine.py`, `get_font_chars_order("pt-BR")`, **94 glyphs**): ASCII + all 24 PT-BR accented characters: `á à â ã é ê í ó ô õ ú ç` and `Á À Â Ã É Ê Í Ó Ô Õ Ú Ç` (fits in `2,034 / 2,046 B` in the Battle Taunts Bubble Rasterizer).
  - **8×16 engine — System warnings / 48 Menus / 20 Credits** (`tools/font_8x16.py`, `PORTUGUESE_ORDER`, **18 slots** `0xA0..0xB1` in Sector 230): ASCII `0x20..0x7E` + 12 lowercase (`á à â ã é ê í ó ô õ ú ç`) + 6 priority uppercase (`Á Ã É Í Ó Ç`, covering `ATENÇÃO`, `MEMÓRIA`, `NÃO`, `É`, `POSSÍVEL`, `NECESSÁRIO`, `HISTÓRIA`, `PRÓLOGO`, `TÍTULO`, `CONCLUÍDO`).
  - **Bitmap graphic fonts** (`tools/patch_graphics_en.py`, `tools/patch_move_cards_and_cyan_hud.py`): in `graphics_strings.json` and `move_cards.json`, use **uppercase `A–Z`** with support for **`Ç`, `Ã`, `Õ`** (e.g., `INVASÃO SAIYAN!`, `CANHÃO`, `EXPLOSÃO`, `FORÇA`).
  - **Theater Mode** (`tools/patch_theater_mode.py`, `ARCADE_FONT_6X7`): **pure 7-bit ASCII** (`0x20..0x7F`, no accents, matching FR and ES-419).
- **Width limits**: `<= 192 px` per line in cutscenes (validated by `tools/srt_to_subtitles.py`), `<= box_width` in battle taunts, `<= 72 px` on Move Cards.
