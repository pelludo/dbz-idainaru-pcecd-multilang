# German Translation Style Guide (`de`)

Reference guide for the modern standard German (**Hochdeutsch**, `de`) translation of **Dragon Ball Z: Idainaru Son Gokuu Densetsu** (cutscene subtitles, battle taunts, battle attacks, Theater Mode, menus, move cards, and credits).

Technical timing, VRAM, and memory-budget rules remain defined in [CUTSCENE_SUBTITLES.md § 3](CUTSCENE_SUBTITLES.md#3-mandatory-engineering-protocols-cutscenes), [BATTLE_TAUNTS.md § 3](BATTLE_TAUNTS.md#3-speaker-detection--option-b-coordinate-positioning), and [BATTLE_ATTACKS.md](BATTLE_ATTACKS.md).

---

## 1. Editorial Base, Variant & Overall Tone

- **FR editorial base + JP (`"jp"`) verification**: the `de` translation uses the **French (`fr/`)** version—already tuned for pacing, tone, and *keigo* fidelity—as its editorial baseline, and cross-checks every line against the **original Japanese script (`"jp"`)**.
- **Preservation of the Japanese script (`"jp"`)**: per [TRANSLATION_STYLE.md § 5](TRANSLATION_STYLE.md#5-preserving-japanese-source-scripts), `"jp"` in every cue and `"original_jp"` in menus, system warnings, and credits must remain untouched.
- **Reuse of timings and VRAM**: `start_sec`, `end_sec`, `vram_sub_spr`, and `speaker` from `fr/` are calibrated to the Japanese ADPCM audio and are reused 1:1.
- **Standard German (Hochdeutsch, Carlsen Manga tone)**: follow the direct, uncensored tone of the German **Carlsen Manga** edition. Strictly avoid habits from the old **RTL II** TV dub (no euphemisms like *"in eine andere Dimension schicken"* instead of *töten*).
- **Intact romaji**: all unified project romaji names ([TRANSLATION_STYLE.md §§ 1–2](TRANSLATION_STYLE.md#1-attack--technique-names--keep-authentic-romaji)) stay untouched — no legacy localizations (no *Herr der Schildkröten*, no hyphenated *Son-Goku*):
  - Characters: `Son Goku`, `Son Gohan`, `Goten`, `Freeza`, `Kuririn`, `Tenshinhan`, `Kamesennin`, `Tsurusennin`, `Karin`, `Piccolo Daimao`, `Piccolo Jr`, `Tao Pai Pai`, `Vegeta`, `Nappa`, `Cell`, `Ginyu`, `C-19`.
  - Techniques: `Kamehameha`, `Genkidama`, `Kienzan`, `Taiyoken`, `Gyarikku Ho`, `Kikoho`, `Makankosappo`, `Kaioken`, `Shunkan Ido`, `Dodonpa`, `Masenko`.
- **Past tenses**:
  - **Perfekt** for spoken action dialogue (*Du hast es geschafft!*, *Ich habe gewonnen!*).
  - **Präteritum** for `sein`, `haben`, `werden`, and modal verbs (*Das war knapp!*, *Ich konnte nichts tun!*), which sound much more natural in spoken German than *Perfekt*.
- **Do not break the 4th wall**: no video-game meta terms in character dialogue (*Auf zur nächsten Geschichte!* instead of *Nächstes Level!*).

---

## 2. Pronouns, Grammar & Common Pitfalls

- **Informal = `du` (singular) / `ihr` (plural)**: under modern spelling rules, **always lowercase** (except at sentence start).
- **Formal = `Sie` (singular AND plural)**: conjugated in the 3rd person plural, **always capitalized** (`Sie`, `Ihnen`, `Ihr`, `Ihre`, `Ihren`). Missing capitalization changes the meaning to *sie* (feminine singular / 3rd person plural).
- **Always capitalize nouns**: strict German rule without exception (`Kraft`, `Kampf`, `Angriff`, `Gegner`). Because all text engines support mixed case, no lowercase noun may slip through.
- **Avoid verb-final subordinate clauses**: in subordinate clauses (`weil`, `dass`, `wenn`, `obwohl`), the conjugated verb moves to the very end — in narrow speech bubbles (or split across two lines) this hurts pacing and tension. **Guideline**: prefer short **main clauses** over nested subordinate chains.
- **`ß` (Eszett) vs. `ss`**: strict standard spelling (Germany/Austria):
  - **`ß`** after a long vowel or diphthong (`groß`, `weiß`, `heiß`, `heißen`, `büßen`).
  - **`ss`** after a short vowel (`dass`, `muss`, `vergessen`, `lassen`).
  - **No Swiss `ss` substitution** in mixed-case text; in pure **ALL-CAPS** graphics (banners, Move Cards, HUD), write `ß` as `SS` per German uppercase typography.

---

## 3. Key Character Registers (through Cell)

| Character | Form of address | Tone, vocabulary, and nuances |
| :--- | :--- | :--- |
| **Son Goku** | `du` with everyone without exception (including `Kaio`, masters, and enemies) | Direct, uncomplicated, spontaneous (*Hey!*, *Mist!*, *Unglaublich!*). |
| **Son Gohan** | Respectful `Sie` + `Herr Piccolo` with Piccolo and elders; warm `du` with Goten | Polite and well-mannered; as **SSJ2 against Cell**: ice-cold, merciless, terse **`du`** (*Dafür wirst du büßen!*). |
| **Goten** | Childlike, enthusiastic `du` | Calls Gohan `Gohan` or `großer Bruder`, and Goku `Papa`. |
| **Vegeta** | Haughty, sharp, cutting `du` | Contemptuous vocabulary (*Insekt*, `Wurm`, `Abschaum`, `Narr`, `Versager`); never street slang; calls Goku `Kakarot`. |
| **Piccolo** | Gruff `du` | Very short, dry sentences; calls Goku `Son`. |
| **Freeza** | Aristocratic, icy **`Sie`** (*Verzeihen Sie*, *Ich fürchte, Sie müssen sterben*) | Chilling politeness while in control; as soon as SSJ Goku pushes him into fury, **brutal shift to vulgar `du`** (*Du verdammter Affe!*, *Mistkerl!*). |
| **Cell (Perfect)** | `du` (or sarcastic `Sie`) | Theatrical, elevated vocabulary (*Prachtvoll!*, *Welche Enttäuschung...*), then total loss of control against SSJ2 Gohan. |
| **Ginyu Force & C-19** | Strict `Sie` + `Lord Freeza` / `Meister Freeza` (Ginyu); cold, clinical `Sie` (C-19) | Military-theatrical devotion (Ginyu) or robotic, sterile style (*Daten erfasst.*) for C-19. |
| **Humans (`Kuririn`, `Yamcha`, `Tenshinhan`, `Bulma`)** | `du` among peers; `Sie` toward masters and deities | Camaraderie among friends; respect for `Kamesennin`, `Karin`, `Kami-sama`. |
| **Tao Pai Pai / Piccolo Daimao** | Arrogant, brutal `du` | Sadistic or imperious contempt. **Wordplay in `tao_intro_p1.json`**: Goten's Japanese rhyme on `Tao Pai Pai` / `オッパイ` (*oppai*) is adapted in German as **`Eiapopeia`** (well-known lullaby word, phonetic similarity `-paia` + childlike touch for Goten), so Gohan's reply (*„wirklich stark klingt so ein Name echt nicht...“*) lands naturally. |
| **Tournament Announcer / Narrator** | `ihr` / `Sie` (announcer); epic register (narrator) | Sports-commentator energy; solemn narration (*Präteritum* is stylistically appropriate throughout). |

---

## 4. Technical Limits, VRAM, Typography & Compound Nouns

- **Attached punctuation**: **no space** before `?`, `!`, `:`, and `;`. Straight quotes `"..."`. Keep English/romaji karaoke lines (`SPARKING!`) on `line1`.
- **Text length**: German is on average **5–10% longer than French** (and up to **+20% longer than English**). Pay special attention to tight `2,747 B` Work-RAM payloads (`opening_chala.json`, `prologue.json`, `daimao2_intro_p2.json`, `namek_freeza_ground_ev.json`, `cellgames_intro_p2.json`).
- **Compound-noun rule (`max_word_length`) — mandatory check before every build**:
  - The subtitle engines do not auto-wrap. Long compound nouns (*Kampfkraft*, *Vernichtungsschlag*, *Entscheidungskampf*) overflow narrow manga speech bubbles or leave large gaps on the right.
  - **Word-length caps**:
    - **Battle Taunts (speech bubbles, `<= 164 px`) & `syscard_egg_1..4.json` (`<= 128 px`)**: max **16 characters per word** (`--max-word-length 16`).
    - **Standard cutscenes & Battle Attacks (`<= 192 px`)**: max **18 characters per word** (`--max-word-length 18`).
    - **Move Cards (`<= 72 px`)**: use very concise labels or established romaji names.
  - Whenever a compound exceeds the limit: pick a shorter synonym or rephrase into two words (e.g., *letzter Kampf* instead of *Entscheidungskampf*, *Todesstoß* instead of *Vernichtungsschlag*).
  - **Automated pre-build check**: always run before compiling the ISO:
    ```bash
    python3 tools/validate_translation.py --lang de --strict-words
    ```
- **Available character sets per engine**:
  - **5×7 engine — Cutscenes / Battle Taunts / Battle Attacks** (`tools/subtitle_engine.py`, `get_font_chars_order("de")`, **77 glyphs**): 70 base ASCII + exactly **7 German special characters**: `ä ö ü ß Ä Ö Ü`. Uses only `1,915 / 2,046 B` in the Battle Taunts Bubble Rasterizer (**131 B free**).
  - **8×16 engine — System warnings / 48 Menus / 20 Credits** (`tools/font_8x16.py`, `GERMAN_ORDER`, **18 slots** `0xA0..0xB1` in Sector 230): ASCII `0x20..0x7E` + `ä ö ü ß Ä Ö Ü` (+ 11 secondary glyphs `é è ê à â ç ô É À º ª` for loanwords/credits).
  - **Bitmap graphic fonts** (`tools/patch_graphics_en.py`, `tools/patch_move_cards_and_cyan_hud.py`): full support for `A–Z`, **`Ä Ö Ü`**, and `'` in `graphics_strings.json` and `move_cards.json` (in all-caps use `SS` instead of `ß`).
  - **Theater Mode** (`tools/patch_theater_mode.py`, `ARCADE_FONT_6X7`): **pure 7-bit ASCII** (`0x20..0x7F`, write umlauts as `AE`/`OE`/`UE` or use umlaut-free titles, matching FR/ES/PT/IT).
- **Width limits**: `<= 192 px` per line in standard cutscenes (`<= 128 px` in `full_outline` mode on `syscard_egg_1..4.json`), `<= 164 px` in Battle Taunts speech bubbles, `<= 72 px` on Move Cards.
