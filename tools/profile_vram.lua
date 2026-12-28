-- tools/profile_vram.lua - Dynamic VRAM & SATB profiler for PC Engine CD cutscenes in MesenCE.
--
-- Measures plan-by-plan ($38) active graphical resources in HuC6270 VRAM:
--   1. Active hardware sprites in SATB ($5E * 256, sampled dynamically every 4 frames):
--      * Uses true HuC6270 4-word (8-byte) stride per sprite.
--      * Applies hardware CGX alignment masking (& ~2 for W=2, & ~4 for H=2, & ~12 for H=4)
--        and exact cell strides (+2 horizontal, +4 vertical).
--      * Handles h_code == 2 and 3 both as 4 blocks (64 px tall).
--      * Discards off-screen sprites (y outside -32..240, x outside -32..256).
--   2. Active Background Attribute Table (BAT) tiles:
--      * Scans full BAT ($0000..$0EFF, 3840 entries covering 64x32 and 64x64 scrolling maps
--        while excluding SATB $0F00..$0FFF) and masks tile index with & 0x07FF.
--   3. Outputs a clean JSON report of all occupied VRAM word ranges per shot ($38).

local frames = 0
local in_cutscene = false
local current_shot = -1
local shot_data = {}
local target_shots_seen = 0

-- Automated joypad navigation sequence to boot directly to Prologue in DBZ PCE-CD
emu.addEventCallback(function()
    if frames >= 60 and frames <= 90 then
        emu.setInput({ run = true }, 0)           -- Boot Super CD-ROM System Card 3.0
    elseif frames >= 200 and frames <= 230 then
        emu.setInput({ run = true }, 0)           -- Skip Bandai logo
    elseif frames >= 850 and frames <= 880 then
        emu.setInput({ run = true }, 0)           -- Skip Cha-La opening song
    elseif frames >= 1350 and frames <= 1380 then
        emu.setInput({ run = true }, 0)           -- Title Screen: press RUN -> Story Mode Menu
    elseif frames >= 1850 and frames <= 1880 then
        emu.setInput({ i = true }, 0)             -- Story Menu: select Goku (Button I)
    elseif frames >= 2100 and frames <= 2130 then
        emu.setInput({ run = true }, 0)           -- Story Menu: confirm (RUN) -> Launches Prologue!
    elseif frames >= 2350 and frames <= 2380 then
        emu.setInput({ run = true }, 0)           -- Extra safety confirm
    else
        emu.setInput({ run = false, i = false }, 0)
    end
end, emu.eventType.inputPolled)

emu.addEventCallback(function()
    frames = frames + 1

    local pc = emu.getState()["cpu.pc"] or 0
    local zp53 = emu.read(0x2053, emu.memType.pceDebug)
    local zp54 = emu.read(0x2054, emu.memType.pceDebug)
    local zp38 = emu.read(0x2038, emu.memType.pceDebug)

    -- Detect Prologue entry: Bank 0 shot list points to $6080 AND ADPCM playback has started
    local adpcm_on = ((emu.read(0x180D, emu.memType.pceDebug) & 0x20) ~= 0) or ((emu.read(0x180C, emu.memType.pceDebug) & 0x08) ~= 0)
    if zp53 == 0x80 and zp54 == 0x60 and adpcm_on and pc >= 0x4000 and pc < 0x8000 then
        if not in_cutscene then
            in_cutscene = true
        end
    end

    if in_cutscene then
        if zp38 ~= current_shot then
            current_shot = zp38
            target_shots_seen = target_shots_seen + 1
            local satb_hi = emu.read(0x205E, emu.memType.pceDebug)
            shot_data[current_shot] = {
                shot_idx = current_shot,
                first_frame = frames,
                last_frame = frames,
                satb_hi = satb_hi,
                satb_base_word = satb_hi * 256,
                sprite_ranges = {},
                bat_ranges = {},
            }
        end

        local cur = shot_data[current_shot]
        if cur then
            cur.last_frame = frames
            -- Sample rendered hardware SATB (pceSpriteRam) & full BAT every 2 frames at endFrame
            if frames % 2 == 0 and (emu.read(0x204D, emu.memType.pceDebug) & 0xC0) ~= 0 then
                local satb_hi_now = emu.read(0x205E, emu.memType.pceDebug)
                for sp = 0, 63 do
                    local off = sp * 8
                    local y_word = emu.read16(off, emu.memType.pceSpriteRam)
                    local x_word = emu.read16(off + 2, emu.memType.pceSpriteRam)
                    local cgx_word = emu.read16(off + 4, emu.memType.pceSpriteRam)
                    local flg_word = emu.read16(off + 6, emu.memType.pceSpriteRam)

                    local y = y_word - 64
                    local x = x_word - 32
                    -- Ignore subtitle engine sprites (slots 0..15 at y=168 with pal=15)
                    local is_sub_spr = (sp < 16 and y == 168 and (flg_word & 0x0F) == 15)
                    if not is_sub_spr and y >= -32 and y < 240 and x >= -32 and x < 256 then
                        local w_code = (flg_word >> 8) & 1
                        local h_code = (flg_word >> 12) & 3
                        local w_blocks = (w_code == 1) and 2 or 1
                        local h_blocks = (h_code == 0) and 1 or ((h_code == 1) and 2 or 4)
                        local pat_base = cgx_word & 0x7FE
                        if w_blocks == 2 then pat_base = pat_base & (~2) end
                        if h_blocks == 2 then
                            pat_base = pat_base & (~4)
                        elseif h_blocks == 4 then
                            pat_base = pat_base & (~12)
                        end

                        for yc = 0, h_blocks - 1 do
                            for xc = 0, w_blocks - 1 do
                                local cell_pat = pat_base + xc * 2 + yc * 4
                                local spr_start = cell_pat * 32
                                local spr_end = spr_start + 63
                                cur.sprite_ranges[spr_start] = math.max(cur.sprite_ranges[spr_start] or 0, spr_end)
                            end
                        end
                    end
                end

                -- Sample full active BAT using true hardware columnCount x rowCount
                local st = emu.getState()
                local cols = st["vdc.hvLatch.columnCount"] or 64
                local rows = st["vdc.hvLatch.rowCount"] or 32
                local bat_limit = cols * rows - 1
                if satb_hi_now == 0x0F and bat_limit >= 0x0F00 then
                    bat_limit = 0x0EFF
                end
                for i = 0, bat_limit do
                    local bat_word = emu.read16(i * 2, emu.memType.pceVideoRam)
                    local tile = bat_word & 0x07FF
                    if tile > 0 then
                        local t_start = tile * 16
                        local t_end = t_start + 15
                        cur.bat_ranges[t_start] = t_end
                    end
                end
            end
        end

        -- Stop once the full cutscene duration has been captured (default: 7500 frames ~= 125s from boot)
        if current_shot >= 13 and frames >= 7500 then
            print("\n=== MESEN_VRAM_PROFILE_START ===")
            local report = { scene = "prologue", total_shots = target_shots_seen, end_frame = frames, shots = {} }
            for s = 0, 13 do
                local sh = shot_data[s]
                if sh then
                    local spr_list = {}
                    for st, en in pairs(sh.sprite_ranges) do
                        table.insert(spr_list, { start_word = st, end_word = en })
                    end
                    table.sort(spr_list, function(a, b) return a.start_word < b.start_word end)

                    local bat_list = {}
                    for st, en in pairs(sh.bat_ranges) do
                        table.insert(bat_list, { start_word = st, end_word = en })
                    end
                    table.sort(bat_list, function(a, b) return a.start_word < b.start_word end)

                    table.insert(report.shots, {
                        shot_idx = s,
                        satb_base_word = sh.satb_base_word,
                        satb_hi = sh.satb_hi,
                        first_frame = sh.first_frame,
                        last_frame = sh.last_frame or sh.first_frame,
                        sprite_ranges = spr_list,
                        bat_ranges = bat_list
                    })
                end
            end

            local function json_encode_ranges(list)
                local parts = {}
                for _, r in ipairs(list) do
                    table.insert(parts, string.format('{"start_word":%d,"end_word":%d}', r.start_word, r.end_word))
                end
                return "[" .. table.concat(parts, ",") .. "]"
            end

            local shot_parts = {}
            for _, sh in ipairs(report.shots) do
                local s_str = string.format(
                    '{"shot_idx":%d,"satb_base_word":%d,"satb_hi":%d,"first_frame":%d,"last_frame":%d,"sprite_ranges":%s,"bat_ranges":%s}',
                    sh.shot_idx, sh.satb_base_word, sh.satb_hi, sh.first_frame, sh.last_frame,
                    json_encode_ranges(sh.sprite_ranges), json_encode_ranges(sh.bat_ranges)
                )
                table.insert(shot_parts, s_str)
            end
            local json_out = string.format('{"scene":"prologue","total_shots":%d,"end_frame":%d,"shots":[%s]}',
                report.total_shots, report.end_frame, table.concat(shot_parts, ","))
            print(json_out)
            print("=== MESEN_VRAM_PROFILE_END ===")
            emu.stop(0)
        end
    end

    if frames > 8000 then
        print("ERROR: Profiler timed out before completing all shots!")
        emu.stop(1)
    end
end, emu.eventType.endFrame)
