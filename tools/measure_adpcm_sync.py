#!/usr/bin/env python3
"""
measure_adpcm_sync.py - MesenCE Lua Profiler to measure exact ADPCM start, SUB_INIT,
and SUB_TIME clock drift vs real hardware elapsed time.
"""

import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
from config import REPO_ROOT
from profile_vram_mesen import ensure_unthrottled_speed, restore_normal_speed, find_mesen_binary
import subtitle_engine

CUE_PATH = os.path.abspath(str(REPO_ROOT / "build" / "Dragon Ball Z (English).cue"))
GAME_DIR = os.path.dirname(CUE_PATH)
MESEN_BIN = find_mesen_binary()


def run_test(scene_name: str, max_frames: int) -> str:
    ensure_unthrottled_speed()

    is_prologue = (scene_name == "prologue")
    sub_act_addr = subtitle_engine.SUB_ACTIVE
    sub_time_lo = subtitle_engine.SUB_TIME_LO
    sub_time_hi = subtitle_engine.SUB_TIME_HI
    sub_vis_addr = subtitle_engine.SUB_VISIBLE

    lua_code = f"""
local frames = 0
local in_sub = false
local start_frame = 0
local last_sub_active = 0
local last_shot = -1
local last_22a3 = -1
local max_frames = {max_frames}
local is_prologue = {str(is_prologue).lower()}

emu.addEventCallback(function()
    frames = frames + 1

    if is_prologue then
        if frames >= 60 and frames <= 90 then emu.setInput({{ run = true }}, 0)
        elseif frames >= 200 and frames <= 230 then emu.setInput({{ run = true }}, 0)
        elseif frames >= 850 and frames <= 880 then emu.setInput({{ run = true }}, 0)
        elseif frames >= 1350 and frames <= 1380 then emu.setInput({{ run = true }}, 0)
        elseif frames >= 1850 and frames <= 1880 then emu.setInput({{ i = true }}, 0)
        elseif frames >= 2100 and frames <= 2130 then emu.setInput({{ run = true }}, 0)
        elseif frames >= 2350 and frames <= 2380 then emu.setInput({{ run = true }}, 0)
        else emu.setInput({{ run = false, i = false }}, 0) end
    else
        if frames >= 60 and frames <= 90 then emu.setInput({{ run = true }}, 0)
        else emu.setInput({{ run = false }}, 0) end
    end

    local sub_act = emu.read(0x{sub_act_addr:04X}, emu.memType.pceDebug)
    if sub_act ~= last_sub_active then
        last_sub_active = sub_act
        if sub_act == 1 then
            in_sub = true
            start_frame = frames
            last_shot = -1
            last_22a3 = emu.read(0x22A3, emu.memType.pceDebug)
            print(string.format(">>> [SUB_ACTIVE=1] F=%d shot=%d $22A3=$%02X",
                frames, emu.read(0x2038, emu.memType.pceDebug), last_22a3))
        else
            print(string.format(">>> [SUB_ACTIVE=0] F=%d", frames))
            in_sub = false
        end
    end

    if in_sub then
        local sub_time = emu.read(0x{sub_time_lo:04X}, emu.memType.pceDebug) + emu.read(0x{sub_time_hi:04X}, emu.memType.pceDebug) * 256
        local shot = emu.read(0x2038, emu.memType.pceDebug)
        local sub_vis = emu.read(0x{sub_vis_addr:04X}, emu.memType.pceDebug)
        local cur_22a3 = emu.read(0x22A3, emu.memType.pceDebug)
        local real_f = frames - start_frame
        local real_s = real_f / 59.826
        local sub_s = sub_time * 0.1

        if cur_22a3 ~= last_22a3 then
            last_22a3 = cur_22a3
            print(string.format(">>> [REFILL $22A3=$%02X] F=%4d | Real=%5.2fs | SUB_TIME=%5.2fs | Drift=%+5.2fs",
                cur_22a3, frames, real_s, sub_s, sub_s - real_s))
        end

        if shot ~= last_shot then
            last_shot = shot
            print(string.format(">>> [SHOT %2d] F=%4d | Real=%5.2fs | SUB_TIME=%5.2fs | Drift=%+5.2fs | vis=%d",
                shot, frames, real_s, sub_s, sub_s - real_s, sub_vis))
        end
    end

    if frames >= max_frames then
        emu.stop(0)
    end
end, emu.eventType.inputPolled)
"""

    with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False) as f:
        f.write(lua_code)
        lua_path = f.name

    cmd = [MESEN_BIN, "--testRunner", "--luaScript", lua_path, CUE_PATH]
    try:
        res = subprocess.run(cmd, cwd=GAME_DIR, capture_output=True, text=True, timeout=180)
        stdout = res.stdout
    finally:
        restore_normal_speed()
        if os.path.exists(lua_path):
            os.remove(lua_path)

    return stdout


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "both"

    if mode in ("intro_p1", "both"):
        print("=" * 70)
        print("MEASURING: Opening Intro Part 1 (27s)")
        print("=" * 70)
        out1 = run_test("opening_intro_p1", max_frames=2200)
        for line in out1.splitlines():
            if ">>>" in line:
                print(" ", line)

    if mode in ("prologue", "both"):
        print("\n" + "=" * 70)
        print("MEASURING: Prologue (76s)")
        print("=" * 70)
        out2 = run_test("prologue", max_frames=7300)
        for line in out2.splitlines():
            if ">>>" in line:
                print(" ", line)
