#!/usr/bin/env python3
"""
build_multi6.py - Isolated master builder for Dragon Ball Z (PCE-CD) Multi-6 (Expanded Track 02).
Appends exactly +4,500 full-ECC Mode 1 sectors (+01:00:00) to Track 02 and compensates CD-DA
MSF timestamps (+1 BCD minute) via a single 22-byte hook at $423A.

Generates:
  - build/Dragon Ball Z (<Tag>) (Track 02).bin  (48,890 sectors, full Yellow Book P/Q ECC)
  - build/Dragon Ball Z (<Tag>).cue             (standard 15-track Redump multi-bin CUE)
  - patches/Dragon_Ball_Z_<Slug>_v1.0.bps       (single 100% legal BPS1 patch vs JP Track 02)

ZERO modifications to tools/ monolingual scripts or existing monolingual builds.
"""

import argparse
import os
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import build as mono_build
import cd_mode1
import config as mono_config

from multi6.config_multi6 import (
    BOOT_HOOK_ADDR,
    BOOT_SEC,
    BUILD_DIR,
    CD_BASE_OFFSET,
    M6_BASE_REL_LBA,
    M6_OPTIONS_SEC,
    MULTI6_LANGS,
    MULTI6_VERSION,
    ORIG_TRACK2,
    PATCHES_DIR,
    RES_CD_PLAY_CALL,
    RES_CD_READ_CALL,
    TRACK02_EXPAND_SECTORS,
    TRACK02_ORIG_SECTORS,
    get_output_paths,
)
from multi6.m6_dispatcher_asm import (
    build_boot_hook,
    build_dispatcher_sector,
    build_resident_trampoline,
)
from multi6.m6_options_menu import build_options_menu_scene
from multi6.m6_title_hint import patch_title_options_hint
from multi6.track16_packer import (
    append_expansion_to_track02,
    collect_diff_runs,
    create_bps_expanded_track02,
    serialize_patch_table,
)
from multi6.verify_multi6 import run_all_checks


def _ensure_mono_builds(langs: list[str], rebuild_mono: bool = False) -> dict[str, str]:
    paths = {}
    for lang in langs:
        cfg = mono_config.get_lang_config(lang)
        if rebuild_mono or not os.path.exists(cfg.target_track2):
            print(f"[Multi] Building missing monolingual artifact for '{lang}'...")
            mono_build.build(lang=lang, strict=True)
        paths[lang] = cfg.target_track2
    return paths


def _patch_multi6_hooks_into_track02(
    track02_path: Path,
    trampoline_bytes: bytes,
    cd_read_addr: int,
    cd_play_addr: int,
    num_langs: int,
) -> None:
    """
    Applies surgical Multi-6 hooks onto the copied EN Track 02 (before appending +4,500 secs):
      1. Resident Sec 227 ($4203): JSR $E009 -> JSR cd_read_addr
      2. Resident Sec 227 ($423A): JSR $E012 -> JSR cd_play_addr (+01:00:00 BCD MSF shift)
      3. Boot Sec 231 ($6000): JSR $42DB -> JSR $6380 + boot_hook @ $6380
      4. All 98 cutscene subtitle loaders: unify length to $0ABB + JSR $E009 -> JSR cd_read_addr
      5. Sector 44388 (Battle Taunt runtime): JSR $E009 -> JSR cd_read_addr
      6. Scene 32 (Sec 4726): redirect Title SELECT hook descriptor -> M6_BASE + 2 (OPTIONS Menu)
         + render discreet "SEL:OPTIONS" hint in bottom-right sky
      7. Theater Mode (Sec 44250): redirect II-exit descriptor -> M6_BASE + 2 (OPTIONS Menu)
    """
    boot_hook = build_boot_hook(trampoline_bytes, num_langs=num_langs)
    jsr_cd_read = bytes([0x20, cd_read_addr & 0xFF, (cd_read_addr >> 8) & 0xFF])
    jsr_cd_play = bytes([0x20, cd_play_addr & 0xFF, (cd_play_addr >> 8) & 0xFF])

    with open(track02_path, "r+b") as f:
        # 1 & 2. Resident Sector 227: $4203 (CD_READ) & $423A (CD_PLAY)
        s227 = bytearray(cd_mode1.read_user_sector(f, 227))
        off_read = RES_CD_READ_CALL - 0x4000
        off_play = RES_CD_PLAY_CALL - 0x4000
        assert s227[off_read : off_read + 3] == b"\x20\x09\xe0"
        assert s227[off_play : off_play + 3] == b"\x20\x12\xe0"
        s227[off_read : off_read + 3] = jsr_cd_read
        s227[off_play : off_play + 3] = jsr_cd_play
        cd_mode1.write_user_sector(f, 227, bytes(s227))

        # 3. Boot Sector 231: $6000 -> JSR $6380 + boot_hook
        s231 = bytearray(cd_mode1.read_user_sector(f, BOOT_SEC))
        assert s231[0:3] == b"\x20\xdb\x42"
        s231[0:3] = bytes([0x20, BOOT_HOOK_ADDR & 0xFF, (BOOT_HOOK_ADDR >> 8) & 0xFF])
        hook_off = BOOT_HOOK_ADDR - 0x6000
        assert all(b == 0xFF for b in s231[hook_off : hook_off + len(boot_hook)])
        s231[hook_off : hook_off + len(boot_hook)] = boot_hook
        cd_mode1.write_user_sector(f, BOOT_SEC, bytes(s231))

        # 4. Unify all cutscene subtitle loaders ($F8/$F9 -> $0ABB, JSR $E009 -> JSR cd_read_addr)
        needle_dst = b"\xa9\x45\x85\xfa\xa9\x35\x85\xfb"
        unified_count = 0
        for sec in range(CD_BASE_OFFSET, TRACK02_ORIG_SECTORS):
            u = cd_mode1.read_user_sector(f, sec)
            idx = u.find(needle_dst)
            if idx == -1 or idx < 8 or idx + 25 > 2048:
                continue
            if (
                u[idx - 8] == 0xA9
                and u[idx - 6 : idx - 4] == b"\x85\xf8"
                and u[idx - 4] == 0xA9
                and u[idx - 2 : idx] == b"\x85\xf9"
                and u[idx + 22 : idx + 25] == b"\x20\x09\xe0"
            ):
                u_mod = bytearray(u)
                u_mod[idx - 7] = 0xBB
                u_mod[idx - 3] = 0x0A
                u_mod[idx + 22 : idx + 25] = jsr_cd_read
                cd_mode1.write_user_sector(f, sec, bytes(u_mod))
                unified_count += 1
        assert unified_count >= 95, f"Expected ~98 cutscene loaders, only unified {unified_count}!"

        # 5. Sector 44388 (Battle Taunt Runtime): JSR $E009 -> JSR cd_read_addr
        s44388 = bytearray(cd_mode1.read_user_sector(f, 44388))
        r_idx = s44388.find(b"\x20\x09\xe0")
        assert r_idx != -1
        s44388[r_idx : r_idx + 3] = jsr_cd_read
        cd_mode1.write_user_sector(f, 44388, bytes(s44388))

        # 6. Scene 32 (Sec 4726): redirect Title SELECT descriptor -> M6_BASE + 2 (OPTIONS Menu)
        new_opt_rel = M6_BASE_REL_LBA + M6_OPTIONS_SEC
        new_opt_desc = bytes([
            0x04, 0x00, 0x00, 0x00,
            0x00, (new_opt_rel >> 8) & 0xFF, new_opt_rel & 0xFF,
            0x06,
        ])
        s4726 = bytearray(cd_mode1.read_user_sector(f, 4726))
        old_th_rel = 44250 - CD_BASE_OFFSET
        old_th_desc = bytes([
            0x04, 0x00, 0x00, 0x00,
            (old_th_rel >> 16) & 0xFF, (old_th_rel >> 8) & 0xFF, old_th_rel & 0xFF,
            0x06,
        ])
        d_idx = s4726.find(old_th_desc)
        assert d_idx != -1
        s4726[d_idx : d_idx + 8] = new_opt_desc
        cd_mode1.write_user_sector(f, 4726, bytes(s4726))

        # 7. Theater Mode (Sec 44250): redirect II-exit descriptor -> M6_BASE + 2 (OPTIONS Menu)
        s44250 = bytearray(cd_mode1.read_user_sector(f, 44250))
        rel_title = 4726 - CD_BASE_OFFSET
        old_title_desc = bytes([
            59, 0x00, 0x00, 0x00,
            (rel_title >> 16) & 0xFF, (rel_title >> 8) & 0xFF, rel_title & 0xFF,
            0x06,
        ])
        td_idx = s44250.find(old_title_desc)
        assert td_idx != -1
        s44250[td_idx : td_idx + 8] = new_opt_desc
        cd_mode1.write_user_sector(f, 44250, bytes(s44250))

    patch_title_options_hint(track02_path)
    print(
        f"Patched Multi-6 hooks: Sec 227 ($4203->${cd_read_addr:04X}, $423A->${cd_play_addr:04X}), "
        f"Sec 231 ($6380), {unified_count} cutscene loaders, Sec 44388, Sec 4726, Sec 44250"
    )


def _generate_standard_15track_cue(cue_path: Path, track02_name: str) -> None:
    """Generates a standard 15-track Redump multi-bin CUE (Tracks 03..15 auto-shift +01:00:00 in TOC)."""
    orig_prefix = "Dragon Ball Z - Idainaru Son Gokuu Densetsu (Japan) (FABT)"
    lines = [
        f'FILE "{orig_prefix} (Track 01).bin" BINARY',
        "  TRACK 01 AUDIO",
        "    INDEX 01 00:00:00",
        f'FILE "{track02_name}" BINARY',
        "  TRACK 02 MODE1/2352",
        "    INDEX 00 00:00:00",
        "    INDEX 01 00:03:00",
        f'FILE "{orig_prefix} (Track 03).bin" BINARY',
        "  TRACK 03 AUDIO",
        "    INDEX 00 00:00:00",
        "    INDEX 01 00:02:00",
    ]
    for t in range(4, 16):
        lines.extend([
            f'FILE "{orig_prefix} (Track {t:02d}).bin" BINARY',
            f"  TRACK {t:02d} AUDIO",
            "    INDEX 01 00:00:00",
        ])
    cue_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_multi(langs: list[str], tag: str | None = None, rebuild_mono: bool = False, make_bps: bool = True):
    assert langs[0] == "en", "First language (LANG_ID=0) must be 'en'"
    for l in langs:
        assert l in MULTI6_LANGS, f"Unsupported language '{l}'"
    if tag is None:
        tag = f"Multi-{len(langs)}"

    out = get_output_paths(tag)
    os.makedirs(BUILD_DIR, exist_ok=True)
    os.makedirs(PATCHES_DIR, exist_ok=True)

    print(f"=== Step 1 [{tag}]: Ensure monolingual builds ({', '.join(langs)}) ===")
    mono_paths = _ensure_mono_builds(langs, rebuild_mono=rebuild_mono)

    print(f"\n=== Step 2 [{tag}]: Collect sector diffs & build LBA Dispatch Table ===")
    runs, sec_payloads, glyphs_sec = collect_diff_runs(langs, mono_paths)
    patch_table = serialize_patch_table(runs)
    print(
        f"Collected {sum(r.count for r in runs)} localized sectors in {len(runs)} sorted runs "
        f"(table={len(patch_table)} B)"
    )

    print(f"\n=== Step 3 [{tag}]: Assemble Combined Trampoline, Dispatcher & OPTIONS Menu ===")
    trampoline, cd_read_addr, cd_play_addr = build_resident_trampoline()
    dispatcher_sec = build_dispatcher_sector(patch_table)
    options_menu = build_options_menu_scene(num_langs=len(langs))
    print(
        f"Combined Trampoline={len(trampoline)}/103 B (CD_PLAY=${cd_play_addr:04X}, CD_READ=${cd_read_addr:04X}) | "
        f"Dispatcher Sec 0=2048 B | OPTIONS Menu=8192 B"
    )

    print(f"\n=== Step 4 [{tag}]: Build Expanded Track 02 (+{TRACK02_EXPAND_SECTORS} full-ECC secs) + 15-track CUE ===")
    shutil.copyfile(mono_paths["en"], out["track02"])
    _patch_multi6_hooks_into_track02(out["track02"], trampoline, cd_read_addr, cd_play_addr, num_langs=len(langs))

    used_secs, origin_map = append_expansion_to_track02(
        out["track02"],
        dispatcher_sec,
        glyphs_sec,
        options_menu,
        runs,
        sec_payloads,
        num_langs=len(langs),
    )
    _generate_standard_15track_cue(out["cue"], out["track02"].name)
    print(
        f"Expanded {out['track02'].name}: 44,390 + 4,500 = 48,890 sectors "
        f"({os.path.getsize(out['track02']) / 1048576:.2f} MB; {used_secs} Multi-6 sectors used)"
    )

    run_all_checks(out["cue"], out["track02"], runs, langs, mono_paths)

    if make_bps:
        print(f"\n=== Step 5 [{tag}]: Generate Single 100% Legal BPS1 Patch (Track 02 JP -> Track 02 {tag}) ===")
        meta = f"Dragon Ball Z (PCE-CD) {tag} {MULTI6_VERSION} Experimental (Expanded Track 02 +01:00:00: {','.join(langs)})"
        sz = create_bps_expanded_track02(ORIG_TRACK2, out["track02"], out["bps"], origin_map, metadata=meta)
        print(f"  Single BPS1 Patch (SourceCopy, verified byte-exact): {out['bps']} ({sz / 1024:.1f} KB)")

    print(f"\nBUILD {tag.upper()} {MULTI6_VERSION} COMPLETE! Ready to play: {out['cue']}")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build Dragon Ball Z (PCE-CD) Multi-6 Expanded Track 02 ISO & BPS.")
    parser.add_argument(
        "--langs",
        default=",".join(MULTI6_LANGS),
        help="Comma-separated language codes starting with 'en' (default: all 6)",
    )
    parser.add_argument("--tag", default=None, help="Output label (default: Multi-<N>)")
    parser.add_argument("--rebuild-mono", action="store_true", help="Force rebuild of monolingual Track 02 inputs")
    parser.add_argument("--no-bps", action="store_true", help="Skip BPS patch generation")
    args = parser.parse_args(argv)
    langs = [x.strip() for x in args.langs.split(",") if x.strip()]
    build_multi(langs=langs, tag=args.tag, rebuild_mono=args.rebuild_mono, make_bps=not args.no_bps)


if __name__ == "__main__":
    main()
