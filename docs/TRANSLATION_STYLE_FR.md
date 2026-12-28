# French Translation Style Guide (`fr` — Style & Registers)

Reference guide for the French translation of **Dragon Ball Z: Idainaru Son Gokuu Densetsu** (cutscene subtitles, battle taunts, battle attacks, Theater Mode, menus, move cards, and credits).

Technical timing and VRAM rules remain defined in [CUTSCENE_SUBTITLES.md § 3](CUTSCENE_SUBTITLES.md#3-mandatory-engineering-protocols-cutscenes), [BATTLE_TAUNTS.md § 3](BATTLE_TAUNTS.md#3-speaker-detection--option-b-coordinate-positioning), and [BATTLE_ATTACKS.md](BATTLE_ATTACKS.md).

---

## 1. Editorial Philosophy

- **Direct JP → FR translation required**: every French translation (cutscenes, battle taunts, battle attacks, menus, move cards, banners) must be translated **directly from the original Japanese** (ADPCM audio / JP script), and **never by re-translating the English version (EN → FR)**, to avoid loss of nuance, mistranslations, and drift from relay translation. The English version serves only as a technical reference (timings, line breaks, width constraints).
- **Mandatory preservation of the Japanese script (`"jp"`)**: follow the global rule in [TRANSLATION_STYLE.md § 5](TRANSLATION_STYLE.md#5-preserving-japanese-source-scripts) (store `"jp"` in every cue and `"original_jp"` in menus/system/credits).
- **Reuse of timings and VRAM**: `start_sec`, `end_sec`, `vram_sub_spr`, and `speaker` fields in the base `en/` JSONs are already calibrated to the Japanese ADPCM audio; reuse them as the structural skeleton for `fr/`.
- **Register, tone, and *keigo* fidelity**: inspired by the **Dragon Ball Perfect Edition** (Glénat, translated by Fédoua Thalal), which faithfully reproduces Japanese politeness levels, speech registers, and character personalities.
- **Romaji names and attacks**: unlike the classic French anime dub (and matching the English version), all character and technique names strictly retain their romaji spelling defined in [TRANSLATION_STYLE.md §§ 1–2](TRANSLATION_STYLE.md#1-attack--technique-names--keep-authentic-romaji) (e.g., `Son Goku`, `Freeza`, `Kuririn`, `Tenshinhan`, `Kamesennin`, `Tsurusennin`, `Karin`, `Piccolo Daimao`, `Piccolo Jr`, `Tao Pai Pai`; `Kamehameha`, `Genkidama`, `Kienzan`, `Taiyoken`, `Gyarikku Ho`, `Kikoho`, `Makankosappo`, `Kaioken`, `Shunkan Ido`, `Dodonpa`, `Masenko`).

---

## 2. *Tu* vs. *Vous* (*Keigo* — Perfect Edition)

### Within the Z-Team
The general rule is informal *tutoiement* (`tu`) among peers, but several characters maintain a marked asymmetric *vouvoiement* (`vous`):

- **Son Goku**: uses `tu` with absolutely everyone, including his masters (`Kamesennin`, `Karin`, `Kaio`) and deities (`Kami-sama`, `Kaioshin`), reflecting his rural, informal Japanese lacking polite forms.
- **Son Gohan**: raised by Chichi, he is very polite and uses `vous` with almost all adults outside his immediate family (`Piccolo`, `Kuririn`, `Vegeta`, `Bulma`, `Tenshinhan`, `Kamesennin`). In return, everyone uses `tu` with him.
- **Future Trunks** *(general reference)*: very respectful, uses `vous` with all adult Z-Team members (`Goku`, `Vegeta`, `Piccolo`, `Kuririn`, adult `Gohan`), while they use `tu` with him.
- **Vegeta and Piccolo**: use `tu` with everyone on the team out of pride, distance, or assumed superiority.
- **Humans** (`Kuririn`, `Yamcha`, `Tenshinhan`, `Bulma`): use `tu` with each other out of camaraderie, but `vous` with authority figures or venerable elders (`Kamesennin`, `Karin`, `Kami-sama`).

| Pair | Who uses `tu`? | Who uses `vous`? | Main reason |
| :--- | :--- | :--- | :--- |
| **Goku ↔ Kamesennin / Kaio** | Both | Neither | Goku ignores politeness conventions. |
| **Gohan → Piccolo / Kuririn / Vegeta** | Piccolo, Kuririn, Vegeta | Gohan | Strict upbringing and respect for elders. |
| **Future Trunks → Z-Team** | Z-Team | Trunks | Respect for elders and his father. |
| **Kuririn / Yamcha → Kamesennin** | Kamesennin | Kuririn, Yamcha | Classic master–student relationship. |

### Main Antagonists & Game Characters
Switching between *vous* and *tu* conveys feigned politeness, aristocratic contempt, or battle rage:

- **Freeza**: icy, formal `vous` toward everyone (subordinates and enemies alike), reflecting his hyper-polite, condescending Japanese. Conversely, `Goku` and `Vegeta` address him with contemptuous, hostile `tu`.
- **Cell**: uses `vous` with adult opponents (`Piccolo`, `Vegeta`, `Goku`) with arrogant courtesy inherited from his "gentleman" persona and `Freeza`'s cells, but uses `tu` with `Gohan` (a child he calls *"gamin"*). His opponents use `tu` with him, except `Gohan`, who keeps using `vous` out of politeness even as Super Saiyan 2.
- **Vegeta (Saiyan arc) & Nappa**: systematically use `tu` toward Earthlings to assert superiority and contempt.
- **Tao Pai Pai** *(game-specific)*: arrogant, sadistic, contemptuous `tu` toward `Goku`.
- **Tenshinhan & Tsurusennin** *(game-specific — 22nd vs. 23rd Budokai)*: `Tsurusennin` uses arrogant `tu`; `Tenshinhan` uses `vous` with his master at the start of the 22nd Budokai before breaking with him, uses haughty `tu` with `Goku` in the 22nd, then respectful rival-to-rival `tu` in the 23rd (while using `vous` with `Kamesennin`).
- **Piccolo Daimao** *(game-specific)*: imperious, brutal, contemptuous `tu` toward all opponents.
- **Tenkaichi Budokai Announcer & Narrator** *(game-specific)*: the announcer uses `vous` with fighters and the audience (enthusiastic sports-commentator tone); the narrator uses an epic, elevated register.
- **General reference (outside the game / post-Cell)**: Androids `C-17` and `C-18` use casual `tu` with everyone, while `C-16` stays restrained and distant (`vous` or neutral tone); `Majin Buu` uses childish `tu` (often speaking in the 3rd person), `Super Buu` / `Kid Buu` keep brutal `tu`; `Babidi` uses insolent `tu` (occasionally flattering Buu with `vous`), and `Dabra` alternates between formal politeness and contempt.

---

## 3. Forms of Address & Narrative Fidelity

- `Piccolo` calls Goku `Son`.
- `Vegeta` calls Goku `Kakarot`.
- `Goten` calls Gohan `Grand frère` and Goku `Papa`.
- `Bulma` calls Goku `Goku`.
- Preserve `Tao Pai Pai`'s wordplay where the dialogue allows.
- **Do not break the 4th wall**: avoid meta or video-game terms in character dialogue (e.g., translate `次のステージだ` as `"En route pour la suite de l'histoire !"` rather than `"Au niveau suivant !"`).

---

## 4. Technical Constraints & French Typography

- **Available character sets**:
  - **8×16 engine** (`tools/font_8x16.py`, menus / system / credits): `é è ê ë à â ç ù û ô î ï É È Ê À Ç Ô` (no `œ` → write `oe`).
  - **Subtitle / Battle Taunts / Battle Attacks engine** (`tools/subtitle_engine.py`, `RAW_FONT_5X7`): `é è ê à â ç ù û ô î ï É` (does not include `ë`, `À`, `È`, `Ê`, `Ç`, `Ô`, `œ` — extend if needed or work around with `oe` and unaccented capitals).
  - **Bitmap graphic fonts** (`tools/patch_graphics_en.py`, `tools/patch_move_cards_and_cyan_hud.py`, `tools/patch_theater_mode.py`): uppercase ASCII `A–Z` only.
- **Width limits**: `<= 192 px` per line in cutscenes (validated by `tools/srt_to_subtitles.py`), `<= box_width` in battle taunts, `<= 72 px` on Move Cards.
- **Punctuation & quotation marks**: use straight quotes `"` (not `« »`); insert a space before `!`, `?`, `:`, and `;` per French typography (validated across 102/102 cutscenes and 38/38 Battle Taunts modules — omit only when strictly needed to stay within line width or the `2747 B` payload limit); keep pure English/romaji karaoke lines (`SPARKING!`) on `line1` only.
