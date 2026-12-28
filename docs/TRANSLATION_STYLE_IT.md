# Italian Translation Style Guide (`it`)

Reference guide for the contemporary standard Italian (`it`) translation of **Dragon Ball Z: Idainaru Son Gokuu Densetsu** (cutscene subtitles, battle taunts, battle attacks, Theater Mode, menus, move cards, and credits).

Technical timing and VRAM rules remain defined in [CUTSCENE_SUBTITLES.md § 3](CUTSCENE_SUBTITLES.md#3-mandatory-engineering-protocols-cutscenes), [BATTLE_TAUNTS.md § 3](BATTLE_TAUNTS.md#3-speaker-detection--option-b-coordinate-positioning), and [BATTLE_ATTACKS.md](BATTLE_ATTACKS.md).

---

## 1. Editorial Philosophy, Variant & Overall Tone

- **FR editorial base + JP (`"jp"`) verification**: the `it` translation uses the **French (`fr/`)** version—already refined for pacing, tone, and *keigo* fidelity—as its editorial baseline, while always checking the **original Japanese script (`"jp"`)** to confirm nuance, intent, and semantic accuracy.
- **Mandatory preservation of the Japanese script (`"jp"`)**: follow the global rule in [TRANSLATION_STYLE.md § 5](TRANSLATION_STYLE.md#5-preserving-japanese-source-scripts) (keep `"jp"` in every cue and `"original_jp"` in menus/system/credits).
- **Reuse of timings and VRAM**: `start_sec`, `end_sec`, `vram_sub_spr`, and `speaker` fields in the base JSONs are already calibrated to the Japanese ADPCM audio; reuse them as-is as the structural skeleton for `it/`.
- **Contemporary standard Italian (Star Comics Perfect Edition)**: align the tone with the **Star Comics Perfect Edition**—direct, faithful, and **uncensored**. Strictly avoid habits from the old Mediaset TV dub (no *"mandare in un'altra dimensione"* instead of *uccidere*, and no legacy localizations like *Junior*, *Crili*, or *Onda Energetica*).
- **Intact romaji**: strictly preserve all project character and technique names ([TRANSLATION_STYLE.md §§ 1–2](TRANSLATION_STYLE.md#1-attack--technique-names--keep-authentic-romaji)):
  - Characters: `Son Goku`, `Son Gohan`, `Goten`, `Freeza`, `Kuririn`, `Tenshinhan`, `Kamesennin`, `Tsurusennin`, `Karin`, `Piccolo Daimao`, `Piccolo Jr`, `Tao Pai Pai`, `Vegeta`, `Nappa`, `Cell`, `Ginyu`, `C-19`.
  - Techniques: `Kamehameha`, `Genkidama`, `Kienzan`, `Taiyoken`, `Gyarikku Ho`, `Kikoho`, `Makankosappo`, `Kaioken`, `Shunkan Ido`, `Dodonpa`, `Masenko`.
- **Past tenses**: prefer the **passato prossimo** in action dialogue (*Ce l'hai fatta!*, *Ho vinto!*). Avoid the **passato remoto** in fights (too literary or regionally marked), reserving it at most for solemn mythic narration (e.g., the legend of the Super Saiyan).
- **Do not break the 4th wall**: avoid meta or video-game terms in character dialogue (e.g., *Avanti verso la prossima storia!* instead of *Al prossimo livello!*).

---

## 2. Pronouns, Grammar & Common Pitfalls

- **Informal singular = `Tu`**: 2nd person singular, standard for most fights and exchanges among allies.
- **Formal singular = `Lei`**: 3rd person singular (capitalized `Lei` for clarity).
  - **Masculine agreement**: when addressing a man with `Lei`, adjectives and past participles **always take masculine agreement** (*Lei è diventato fortissimo*, **never** *diventata*).
- **Strict prohibitions**:
  - **Never singular `Voi`** (archaic / heavy historical connotation).
  - **Never formal plural `Loro`** (obsolete). The plural is always **`Voi`**.
- **No redundant subject pronouns**: Italian almost always omits subject pronouns (*Ti batterò!*, *Sei forte!*). Keeping them systematically as in French (*Io ti batterò!*) bloats lines and adds unnatural emphasis.
- **Mandatory apostrophes (never grave accents)**:
  - Truncated imperatives: **`Fa'`**, **`va'`**, **`di'`**, **`sta'`**, **`da'`** (*Sta' zitto!*, *Va' via!*). **Never** *Và*, *Stà*, *Fà*, *Dà*.
  - Abbreviation of *poco*: always **`po'`** (apostrophe), **never** *pò*.
- **Grave vs. acute accent on `E`**:
  - **`è`** (grave): verb *essere* (`è`, `c'è`, `È`) and `cioè`.
  - **`é`** (acute): `perché`, `poiché`, `finché`, `né`, `sé`, `affinché`, `benché`.

---

## 3. Key Character Registers (through Cell)

| Character | Register | Tone, vocabulary, and nuances |
| :--- | :--- | :--- |
| **Son Goku** | `Tu` with everyone without exception (including `Kaio`, masters, and enemies) | Spontaneous, direct, and warm (*Ehi!*, *Accidenti!*, *Incredibile!*). |
| **Son Gohan** | Very respectful `Tu` (or `Lei` initially) + `Signor Piccolo` with Piccolo and elders; brotherly `tu` with Goten | Strict upbringing with adults; as **SSJ2 against Cell**: switches to a **cold, scornful, unfiltered `Tu`** (*Te la farò pagare!*). |
| **Goten** | Curious, childlike `Tu` | Calls Gohan `Gohan` or `fratellone`, and Goku `papà`. |
| **Vegeta** | Imperious, haughty `Tu` | Contemptuous vocabulary (*insetto*, *verme*, *miserabile*, *razza inferiore*); calls Goku `Kakarot`. |
| **Piccolo** | Gruff `Tu` | Short, dry, sharp sentences; calls Goku `Son`. |
| **Freeza** | Icy, aristocratic `Lei` (*Mi perdoni*, *Temo che dovrà morire*) | Chilling politeness while in control, then a **brutal switch to hateful, vulgar `tu`** as soon as SSJ Goku pushes him over the edge (*Maledetto!*). |
| **Cell (Perfect)** | `Tu` (occasionally ironic `Lei`) | Theatrical, smug tone (*Magnifico!*, *Che delusione...*), collapsing into furious panic against SSJ2 Gohan. |
| **Ginyu Force & C-19** | `Lei` + `Sommo Freeza` / `Signor Freeza` for Ginyu Force; cold, clinical `Lei` for C-19 | Military/theatrical devotion (Ginyu) or robotic, sterile style (*Dati acquisiti.*) for C-19. |
| **Humans (`Kuririn`, `Yamcha`, `Tenshinhan`, `Bulma`)** | `Tu` among peers; `Lei` toward masters and deities | Camaraderie among friends; respect toward `Kamesennin`, `Karin`, `Kami-sama`. |
| **Tao Pai Pai / Piccolo Daimao** | Arrogant, brutal `Tu` | Sadistic or imperious contempt (preserve Tao Pai Pai's wordplay where possible). |
| **Tenkaichi Budokai Announcer / Narrator** | `Voi` / `Lei` (announcer); epic register (narrator) | Sports-commentator enthusiasm; solemn narration (the only context where mythic *passato remoto* is acceptable). |

---

## 4. Technical Constraints, VRAM & Italian Typography

- **Attached punctuation**: **zero space** before `?`, `!`, `:`, and `;`. Straight quotes `"..."`. Keep English/romaji karaoke lines (`SPARKING!`) intact.
- **Line breaks & apostrophe elisions (mandatory rule)**: the subtitle engines do not auto-wrap (`line1`/`line2` are pre-split in JSON). **Never break a line immediately after an apostrophe** leaving an orphaned elision at line end (`l'`, `un'`, `d'`, `c'`, `dell'`, `all'`, `sull'`, `quest'`, etc.): always move the entire elided unit (`l'aura`, `un'altra`, `c'è`, `dell'universo`) to the next line.
- **Average length**: Italian is on average **5–10% shorter than French** in tight dialogue; lines that fit in `fr/` fit comfortably in `it/`.
- **Available character sets per engine**:
  - **5×7 engine — Cutscenes / Battle Taunts / Battle Attacks** (`tools/subtitle_engine.py`, `get_font_chars_order("it")`, **82 glyphs**): ASCII + all 12 lowercase and uppercase Italian accents: `à è é ì ò ù` and **`À È É Ì Ò Ù`** (including real uppercase **`È`** — **never** write `E'` with an apostrophe!). Uses `1,950 / 2,046 B` in the Battle Taunts Bubble Rasterizer (**96 B free**).
  - **8×16 engine — System warnings / 48 Menus / 20 Credits** (`tools/font_8x16.py`, `ITALIAN_ORDER`, **18 slots** `0xA0..0xB1` in Sector 230): ASCII `0x20..0x7E` + `à è é ì ò ù À È É Ì Ò Ù º ª í ó ú î`.
  - **Bitmap graphic fonts** (`tools/patch_graphics_en.py`, `tools/patch_move_cards_and_cyan_hud.py`): full support for uppercase `A–Z`, **`À È É Ì Ò Ù`**, and apostrophe **`'`** in `graphics_strings.json` and `move_cards.json` (e.g., `L'INVASIONE SAIYAN!`, `ONDA D'URTO`, `VELOCITÀ`, `È FINITA!`).
  - **Theater Mode** (`tools/patch_theater_mode.py`, `ARCADE_FONT_6X7`): **pure 7-bit ASCII** (`0x20..0x7F`, no accents, matching FR, ES-419, and PT-BR).
- **Width limits**: `<= 192 px` per line in standard cutscenes (`<= 128 px` in `full_outline` mode on `syscard_egg_1..4.json`), `<= box_width` in battle taunts, `<= 72 px` on Move Cards.
