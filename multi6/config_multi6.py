"""
config_multi6.py - Centralized constants and paths for the isolated Multi-6 pipeline
(Expanded Track 02: +4,500 sectors = +01:00:00 exact, 15-track Redump CUE, single BPS1 patch).
Zero modifications to tools/config.py or any monolingual build scripts.
"""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import config as mono_config

# Ordered Multi-6 language slots (LANG_ID 0..5)
MULTI6_LANGS = ("en", "fr", "es-419", "pt-BR", "it", "de")
MULTI6_DISPLAY_NAMES = {
    "en":     "ENGLISH   ",
    "fr":     "FRANCAIS  ",
    "es-419": "ESPANOL   ",
    "pt-BR":  "PORTUGUES ",
    "it":     "ITALIANO  ",
    "de":     "DEUTSCH   ",
}
MULTI6_VERSION = "v1.0"

# Disc geometry (verified byte-exact against original FABT image)
ORIG_DIR = Path(mono_config.ORIG_TRACK2).parent
ORIG_TRACK2 = mono_config.ORIG_TRACK2
CD_BASE_OFFSET = mono_config.CD_BASE_OFFSET  # 225 (Track 02 INDEX 01 offset inside Track 02)
TRACK01_SECTORS = 3365
TRACK02_ORIG_SECTORS = 44390
TRACK02_EXPAND_SECTORS = 4500  # Exact +01:00:00 (60s * 75 sectors/s) -> BCD +1 min on CD-DA Tracks 03..15!
TRACK02_MULTI_SECTORS = TRACK02_ORIG_SECTORS + TRACK02_EXPAND_SECTORS  # 48890

# Multi-6 expansion base inside expanded Track 02 (aligned to $AD00 so `LDA $FD; CMP #$AD; BCS orig` filters it)
M6_BASE_REL_LBA = 0xAD00  # 44,288 (strictly > max original rel_lba 44,164 = 0xAC84)
M6_BASE_ABS_SEC = M6_BASE_REL_LBA + CD_BASE_OFFSET  # 44,513 (123 zero-padded Mode 1 sectors at 44,390..44,512)
M6_BASE_REL_HI = (M6_BASE_REL_LBA >> 8) & 0xFF      # 0xAD

# Expansion internal fixed sectors (relative to M6_BASE_ABS_SEC / M6_BASE_REL_LBA)
M6_DISPATCHER_SEC = 0   # 2048 B: Multi-6 Dispatcher ASM + Sorted LBA Patch Table + "M6" sig
M6_GLYPHS_SEC = 1       # 2048 B: 6 x 216 B extended font glyphs (0xA0..0xB1) + metadata
M6_OPTIONS_SEC = 2      # 4 sectors (8 KB): Standalone OPTIONS Menu scene (@ $6000..$7FFF)
M6_OPTIONS_NUM_SECS = 4
M6_PAYLOADS_START = 6   # Localized sector runs start here

# Persistent Work RAM ($2666..$2667 & $2676..$267F, free gaps outside save struct & Theater state)
RAM_LOADED_FONT_LANG = 0x2666 # Currently loaded glyph table in Resident $5F28..$5FFF (0..5)
RAM_NUM_LANGS = 0x2667        # Active language count (2 for Multi-2, 6 for Multi-6)
RAM_LANG_ID = 0x2676          # 0=EN, 1=FR, 2=ES, 3=PT-BR, 4=IT, 5=DE
RAM_SUB_DISABLE = 0x2677      # 0=Subtitles ON (default), 1=Subtitles OFF
RAM_SAVED_F8 = 0x2678         # 8 contiguous bytes: saved $F8..$FF around CD_READ ($2678..$267F)
RAM_BRAM_TMP0 = 0x2678        # Transient 2-byte BRAM buffer (never concurrent with CD_READ)
RAM_BRAM_TMP1 = 0x2679
RAM_OPTIONS_DIRTY = 0x267A    # Transient flag (only used inside OPTIONS menu)

# Resident & Bank $86 addresses
RES_TRAMPOLINE_ADDR = 0x4000  # Dead one-time boot code ($4000..$4066, 103 B) reused after $4064 JMP $6000
RES_CD_READ_CALL = 0x4203     # Single central JSR $E009 in Resident Sector 227
RES_CD_PLAY_CALL = 0x423A     # Single central JSR $E012 in Resident Sector 227
RES_FONT_EXT_ADDR = 0x5F28    # 18 extended 8x12 glyphs (18 x 12 = 216 B: $5F28..$5FFF)
RES_FONT_EXT_LEN = 216
DISPATCH_BANK = 0x86          # Bank $51 + $1E ($86), top 2 KB ($D800..$DFFF in MPR6)
DISPATCH_ADDR = 0xD800        # Origin of Dispatcher Sec 0 when mapped in MPR6
DISPATCH_SIG_ADDR = 0xDFFE    # 2-byte cache signature: $4D, $36 ("M6")
DISPATCH_SIG_BYTES = (0x4D, 0x36)

# Boot hook in Sector 231 ($6000..$67FF, free tail $6380..$67FF = 1152 B)
BOOT_SEC = 231
BOOT_HOOK_ADDR = 0x6380

# Dedicated BRAM filename (12 bytes: 2-byte game prefix + 10-byte name; never touches original save)
BRAM_FILENAME = b"01DBZ_M6CFG "
assert len(BRAM_FILENAME) == 12

# Output paths (single Track 02 + standard 15-track CUE + single legal BPS1 patch!)
BUILD_DIR = REPO_ROOT / "build"
PATCHES_DIR = REPO_ROOT / "patches"


def get_output_paths(tag: str = "Multi-6") -> dict[str, Path]:
    slug = tag.replace("-", "")
    return {
        "track02": BUILD_DIR / f"Dragon Ball Z ({tag}) (Track 02).bin",
        "cue": BUILD_DIR / f"Dragon Ball Z ({tag}).cue",
        "bps": PATCHES_DIR / f"Dragon_Ball_Z_{slug}_{MULTI6_VERSION}.bps",
    }
