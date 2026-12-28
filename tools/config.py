"""
config.py - Centralized configuration, paths, and constants for DBZ PCE-CD translation toolchain.
Resolves repo root portably without depending on the current working directory.
"""

from dataclasses import dataclass, field
import json
from pathlib import Path

# Repository root directory
REPO_ROOT = Path(__file__).resolve().parent.parent

# Standard CD-ROM Mode 1 constants
SECTOR_SIZE_RAW = 2352
SECTOR_SIZE_USER = 2048
SECTOR_HEADER_SIZE = 16
CD_BASE_OFFSET = 225

# Standard file paths
ORIG_TRACK2 = str(
    REPO_ROOT
    / "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT)"
    / "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT) (Track 02).bin"
)
TARGET_TRACK2 = str(REPO_ROOT / "build" / "Dragon Ball Z (English) (Track 02).bin")
TARGET_CUE = str(REPO_ROOT / "build" / "Dragon Ball Z (English).cue")
PATCH_OUT = str(REPO_ROOT / "patches" / "Dragon_Ball_Z_English_v1.0.bps")
SCENES_JSON = str(REPO_ROOT / "translation" / "subtitles" / "scenes.json")
MOVE_CARDS_CATALOG = str(REPO_ROOT / "translation" / "move_cards_catalog.json")

# Free trailing sector boundaries on Track 02 (Mode 1)
FREE_SECTOR_START = 44240
FREE_SECTOR_END = 44389
FREE_SECTOR_RANGES = [
    (FREE_SECTOR_START, FREE_SECTOR_END),  # Trailing free space (150 sectors)
    (16885, 16938),  # Unused zero-padded tail of 16811 (n_sec=74, 54 free sectors)
    (17001, 17066),  # Unused zero-padded tail of 16939 (n_sec=62, 66 free sectors)
]


def load_scenes(scenes_path: str = SCENES_JSON) -> list[dict]:
    """
    Loads consolidated cutscene metadata from translation/subtitles/scenes.json.
    Normalizes hex string addresses (such as '0x3880') to integers.
    """
    with open(scenes_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    scenes = data.get("scenes", data) if isinstance(data, dict) else data
    for s in scenes:
        if "vram_sub_spr" in s and isinstance(s["vram_sub_spr"], str):
            s["vram_sub_spr"] = int(s["vram_sub_spr"], 0)
    return scenes


SUPPORTED_LANGS = ("en", "fr", "es-419", "pt-BR", "it", "de")
LANG_LABELS = {
    "en": "English",
    "fr": "French",
    "es-419": "Spanish_LatAm",
    "pt-BR": "Portuguese_BR",
    "it": "Italian",
    "de": "German",
}
LANG_VERSIONS = {"en": "v1.0", "fr": "v1.0", "es-419": "v1.0", "pt-BR": "v1.0", "it": "v1.0", "de": "v1.0"}


@dataclass
class LangConfig:
    """Language-specific paths and resolution helpers for unified multi-lang builds."""

    lang: str
    label: str
    version: str
    strict: bool
    target_track2: str
    target_cue: str
    patch_out: str
    translation_dir: Path
    subtitles_dir: Path
    preview_dir: Path
    translated_files: list[str] = field(default_factory=list)
    fallback_files: list[str] = field(default_factory=list)

    def _record_translated(self, key: str):
        if key not in self.translated_files:
            self.translated_files.append(key)

    def _record_fallback(self, key: str):
        if key not in self.fallback_files:
            self.fallback_files.append(key)

    def resolve_file(
        self,
        lang_path: str | Path,
        en_fallback_path: str | Path,
        track: bool = True,
    ) -> str:
        """Resolves a localized file, falling back to EN unless strict=True."""
        if self.lang == "en":
            return str(en_fallback_path)

        p = Path(lang_path)
        abs_p = p if p.is_absolute() else (REPO_ROOT / p)
        try:
            rel_key = str(abs_p.relative_to(REPO_ROOT))
        except ValueError:
            rel_key = str(abs_p)

        if abs_p.exists():
            if track:
                self._record_translated(rel_key)
            return str(abs_p)

        if self.strict:
            raise FileNotFoundError(
                f"Missing {self.lang.upper()} translation file (strict mode): {rel_key}"
            )

        if track:
            self._record_fallback(rel_key)
        fb = Path(en_fallback_path)
        return str(fb if fb.is_absolute() else (REPO_ROOT / fb))

    def resolve_optional_file(self, lang_path: str | Path, track: bool = True) -> str | None:
        """Resolves an optional override file for non-EN languages; returns None if absent."""
        if self.lang == "en":
            return None

        p = Path(lang_path)
        abs_p = p if p.is_absolute() else (REPO_ROOT / p)
        try:
            rel_key = str(abs_p.relative_to(REPO_ROOT))
        except ValueError:
            rel_key = str(abs_p)

        if abs_p.exists():
            if track:
                self._record_translated(rel_key)
            return str(abs_p)

        if self.strict:
            raise FileNotFoundError(
                f"Missing {self.lang.upper()} translation file (strict mode): {rel_key}"
            )

        if track:
            self._record_fallback(rel_key)
        return None

    def resolve_scene_json(self, scene_json_path: str) -> str:
        """Redirects translation/subtitles/en/<name>.json -> translation/subtitles/<lang>/<name>.json."""
        if self.lang == "en":
            return scene_json_path
        norm = scene_json_path.replace("\\", "/")
        prefix = "translation/subtitles/en/"
        if prefix in norm:
            target_rel = norm.replace(prefix, f"translation/subtitles/{self.lang}/", 1)
        else:
            target_rel = str(self.subtitles_dir / Path(norm).name)
        return self.resolve_file(target_rel, scene_json_path)

    def resolve_preview_png(self, preview_png: str | None) -> str | None:
        """Keeps EN previews in extracted/gfx/preview/ and isolates other languages under preview/<lang>/."""
        if preview_png is None or self.lang == "en":
            return preview_png
        return str(self.preview_dir / Path(preview_png).name)

    def summary(self) -> str:
        return (
            f"{self.lang.upper()} coverage: {len(self.translated_files)} translated, "
            f"{len(self.fallback_files)} fallback EN"
        )


def get_lang_config(lang: str = "en", strict: bool = False) -> LangConfig:
    """Builds a LangConfig for any language in SUPPORTED_LANGS."""
    if lang not in SUPPORTED_LANGS:
        raise ValueError(f"Unsupported language '{lang}'. Expected one of: {SUPPORTED_LANGS}")
    label = LANG_LABELS[lang]
    version = LANG_VERSIONS[lang]
    if lang == "en":
        target_track2 = TARGET_TRACK2
        target_cue = TARGET_CUE
        patch_out = PATCH_OUT
        preview_dir = REPO_ROOT / "extracted" / "gfx" / "preview"
    else:
        target_track2 = str(REPO_ROOT / "build" / f"Dragon Ball Z ({label}) (Track 02).bin")
        target_cue = str(REPO_ROOT / "build" / f"Dragon Ball Z ({label}).cue")
        patch_out = str(REPO_ROOT / "patches" / f"Dragon_Ball_Z_{label}_{version}.bps")
        preview_dir = REPO_ROOT / "extracted" / "gfx" / "preview" / lang
    return LangConfig(
        lang=lang,
        label=label,
        version=version,
        strict=strict,
        target_track2=target_track2,
        target_cue=target_cue,
        patch_out=patch_out,
        translation_dir=REPO_ROOT / "translation" / lang,
        subtitles_dir=REPO_ROOT / "translation" / "subtitles" / lang,
        preview_dir=preview_dir,
    )


def _merge_cues_by_id(
    canonical_cues: list[dict],
    local_cues: list[dict],
    context: str,
    inherit_fields: tuple[str, ...] = ("start_sec", "end_sec", "vram_sub_spr", "speaker"),
) -> list[dict]:
    """
    Merges localized cues with canonical cues by stable 'id'.
    Raises ValueError on missing/duplicate/unknown IDs or cue count mismatch.
    Explicit fields present in a localized cue override the canonical default.
    """
    if len(local_cues) != len(canonical_cues):
        raise ValueError(
            f"{context}: cue count mismatch (local={len(local_cues)} vs canonical={len(canonical_cues)})"
        )
    canon_map: dict[str, dict] = {}
    for idx, c in enumerate(canonical_cues):
        cid = c.get("id")
        if not cid:
            raise ValueError(f"{context}: canonical cue index {idx} is missing stable 'id'")
        if cid in canon_map:
            raise ValueError(f"{context}: duplicate canonical cue id {cid!r}")
        canon_map[cid] = c

    merged: list[dict] = []
    seen_local: set[str] = set()
    for idx, lc in enumerate(local_cues):
        cid = lc.get("id")
        if not cid:
            raise ValueError(f"{context}: localized cue index {idx} is missing stable 'id'")
        if cid in seen_local:
            raise ValueError(f"{context}: duplicate localized cue id {cid!r}")
        if cid not in canon_map:
            raise ValueError(f"{context}: unknown localized cue id {cid!r} (not in canonical source)")
        seen_local.add(cid)
        cc = canon_map[cid]
        out = dict(lc)
        for fld in inherit_fields:
            if fld not in out and fld in cc:
                out[fld] = cc[fld]
        merged.append(out)
    canon_order = [c["id"] for c in canonical_cues]
    local_order = [c["id"] for c in local_cues]
    if local_order != canon_order:
        raise ValueError(
            f"{context}: localized cue id order mismatch (local={local_order[:5]} vs canonical={canon_order[:5]})"
        )
    return merged


def _detect_localized_subtitle_path(json_path: str | Path) -> tuple[Path, str | None]:
    """Returns (abs_path, lang) if json_path sits under translation/subtitles/<non-en-lang>/, else (abs_path, None)."""
    p = Path(json_path)
    abs_p = p.resolve() if p.exists() else (p if p.is_absolute() else (REPO_ROOT / p))
    sub_root = (REPO_ROOT / "translation" / "subtitles").resolve()
    try:
        rel = abs_p.resolve().relative_to(sub_root)
    except ValueError:
        return abs_p, None
    parts = rel.parts
    if len(parts) == 2 and parts[0] in SUPPORTED_LANGS and parts[0] != "en":
        return abs_p, parts[0]
    return abs_p, None


def load_scene_subtitles(json_path: str | Path) -> dict:
    """
    Loads a cutscene subtitle JSON. For localized files under translation/subtitles/<lang>/<scene>.json,
    inherits root metadata and merges canonical start_sec / end_sec / vram_sub_spr / speaker by stable
    cue 'id' from translation/subtitles/en/<scene>.json.
    """
    abs_p, lang = _detect_localized_subtitle_path(json_path)
    with open(abs_p, "r", encoding="utf-8") as f:
        data = json.load(f)
    if lang is None:
        return data
    canon_path = REPO_ROOT / "translation" / "subtitles" / "en" / abs_p.name
    if not canon_path.exists():
        raise FileNotFoundError(
            f"Canonical subtitle file not found for localized '{lang}/{abs_p.name}': {canon_path}"
        )
    with open(canon_path, "r", encoding="utf-8") as f:
        en_data = json.load(f)
    out = dict(data)
    for root_fld in ("vram_sub_spr", "abs_sec", "n_sec", "adpcm_sec", "style", "overlay_mode", "satb_y", "full_outline"):
        if root_fld not in out and root_fld in en_data:
            out[root_fld] = en_data[root_fld]
    out["cues"] = _merge_cues_by_id(
        en_data.get("cues", []),
        data.get("cues", []),
        context=f"{lang}/{abs_p.name}",
        inherit_fields=("start_sec", "end_sec", "vram_sub_spr", "speaker"),
    )
    return out


def load_battle_taunts(json_path: str | Path) -> dict:
    """
    Loads battle_taunts.json. For localized copies under translation/subtitles/<lang>/battle_taunts.json,
    inherits missing pack layouts and merges canonical start_sec / end_sec / speaker per clip cue by stable
    'id' from translation/subtitles/battle_taunts.json.
    """
    abs_p, lang = _detect_localized_subtitle_path(json_path)
    with open(abs_p, "r", encoding="utf-8") as f:
        data = json.load(f)
    if lang is None:
        return data
    canon_path = REPO_ROOT / "translation" / "subtitles" / "battle_taunts.json"
    if not canon_path.exists():
        raise FileNotFoundError(f"Canonical battle_taunts.json not found: {canon_path}")
    with open(canon_path, "r", encoding="utf-8") as f:
        canon = json.load(f)
    out = dict(data)
    canon_battles = canon.get("battles", {})
    out_battles = dict(data.get("battles", {}))
    missing_battles = sorted(set(canon_battles) - set(out_battles))
    extra_battles = sorted(set(out_battles) - set(canon_battles))
    if missing_battles or extra_battles:
        raise ValueError(
            f"{lang}/battle_taunts.json: battle key mismatch (missing={missing_battles}, extra={extra_battles})"
        )
    for bname, cb in canon_battles.items():
        lb = dict(out_battles[bname])
        en_packs = cb.get("packs", {})
        if "packs" not in lb:
            lb["packs"] = dict(en_packs)
        else:
            lb_packs = dict(lb["packs"])
            for pid, en_p in en_packs.items():
                if pid not in lb_packs:
                    lb_packs[pid] = en_p
            lb["packs"] = lb_packs
        c_clips = cb.get("clips", [])
        l_clips = lb.get("clips", [])
        if len(c_clips) != len(l_clips):
            raise ValueError(
                f"{lang}/battle_taunts.json[{bname}]: clip count mismatch (local={len(l_clips)} vs canonical={len(c_clips)})"
            )
        merged_clips = []
        for cidx, (cc, lc) in enumerate(zip(c_clips, l_clips)):
            if "id" in cc and lc.get("id") != cc.get("id"):
                raise ValueError(
                    f"{lang}/battle_taunts.json[{bname}][{cidx}]: clip id mismatch (local={lc.get('id')!r} vs canonical={cc.get('id')!r})"
                )
            mc = dict(lc)
            mc["cues"] = _merge_cues_by_id(
                cc.get("cues", []),
                lc.get("cues", []),
                context=f"{lang}/battle_taunts.json[{bname}][{cidx}]",
                inherit_fields=("start_sec", "end_sec", "speaker"),
            )
            merged_clips.append(mc)
        lb["clips"] = merged_clips
        out_battles[bname] = lb
    out["battles"] = out_battles
    return out


def load_battle_attacks(json_path: str | Path) -> dict:
    """
    Loads battle_attacks.json. For localized copies under translation/subtitles/<lang>/battle_attacks.json,
    merges canonical start_sec / end_sec / speaker per clip cue by stable 'id' from
    translation/subtitles/battle_attacks.json.
    """
    abs_p, lang = _detect_localized_subtitle_path(json_path)
    with open(abs_p, "r", encoding="utf-8") as f:
        data = json.load(f)
    if lang is None:
        return data
    canon_path = REPO_ROOT / "translation" / "subtitles" / "battle_attacks.json"
    if not canon_path.exists():
        raise FileNotFoundError(f"Canonical battle_attacks.json not found: {canon_path}")
    with open(canon_path, "r", encoding="utf-8") as f:
        canon = json.load(f)
    c_clips = canon.get("clips", [])
    l_clips = data.get("clips", [])
    if len(c_clips) != len(l_clips):
        raise ValueError(
            f"{lang}/battle_attacks.json: clip count mismatch (local={len(l_clips)} vs canonical={len(c_clips)})"
        )
    out = dict(data)
    merged_clips = []
    for cidx, (cc, lc) in enumerate(zip(c_clips, l_clips)):
        if "id" in cc and lc.get("id") != cc.get("id"):
            raise ValueError(
                f"{lang}/battle_attacks.json[{cidx}]: clip id mismatch (local={lc.get('id')!r} vs canonical={cc.get('id')!r})"
            )
        mc = dict(lc)
        if "unused_in_game" in cc:
            mc["unused_in_game"] = bool(cc["unused_in_game"])
        mc["cues"] = _merge_cues_by_id(
            cc.get("cues", []),
            lc.get("cues", []),
            context=f"{lang}/battle_attacks.json[{cidx}]",
            inherit_fields=("start_sec", "end_sec", "speaker"),
        )
        merged_clips.append(mc)
    out["clips"] = merged_clips
    return out


