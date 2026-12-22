-- playtest.lua: the hands of tools/playtest.py. Runs inside the throwaway
-- copy of the game only, never installed with the logger's own scripts.
--
--   playtest state | load SAVE ROOT | play TICKS | kill | save
--
-- Sources: the title screen is clicked as DFHack's own ci/test.lua does
-- (load_first_save); saving is scripts/quicksave.lua. savegame_headerst's
-- full_path, is_portable and filename_noext were read in the running game.
local gui = require('gui')
local script = require('gui.script')
local args = {...}

local function now()
    return df.global.cur_year * 403200 + df.global.cur_year_tick
end

local function click_top_button(screen)
    local gps = df.global.gps
    local width, height = dfhack.screen.getWindowSize()
    gps.mouse_x = width // 2
    gps.mouse_y = height < 60 and 25 or (height // 2) + 3
    gps.precise_mouse_x = gps.mouse_x * gps.tile_pixel_x
    gps.precise_mouse_y = gps.mouse_y * gps.tile_pixel_y
    gui.simulateInput(screen, '_MOUSE_L')
end

local commands = {}

function commands.state()
    local focus = dfhack.gui.getCurFocus()[1] or ''
    print(('STATE %s %d'):format(focus:match('^[^/]*'),
                                 dfhack.isMapLoaded() and now() or -1))
end

-- The title screen also lists the player's real saves out of AppData, so
-- every entry outside ROOT is dropped from the list before anything is
-- clicked, and nothing is clicked unless exactly one save is left.
function commands.load(save, root)
    local function keep(list, same_name)
        for index = #list - 1, 0, -1 do
            local header = list[index]
            local path = tostring(header.full_path):gsub('\\', '/'):lower()
            if not (header.is_portable
                    and path:sub(1, #root) == root:lower()
                    and (not same_name or header.filename_noext == save)) then
                list:erase(index)
            end
        end
        return #list
    end
    script.start(function()
        local screen = dfhack.gui.getDFViewscreen(true)
        for step = 1, 3 do
            local left = keep(screen.savegame_header, true)
            if step == 2 then left = keep(screen.savegame_header_world, false) end
            if step == 3 then left = keep(screen.savegame_header_game, true) end
            if left ~= 1 then
                qerror(('step %d: %d saves of ours, not 1'):format(step, left))
            end
            click_top_button(screen)
            script.sleep(30, 'frames')
        end
    end)
end

-- Run for TICKS, unpausing whatever pauses, then pause.
function commands.play(ticks)
    local target = now() + tonumber(ticks)
    df.global.enabler.fps = 1000
    local function step()
        if not dfhack.isMapLoaded() then return end
        df.global.pause_state = now() >= target
        if df.global.pause_state then return end
        df.global.world.status.popups:resize(0)
        dfhack.timeout(5, 'frames', step)
    end
    step()
end

-- The first sane citizen bleeds out.
function commands.kill()
    local unit = dfhack.units.getCitizens(true, true)[1]
    print('KILLED ' .. unit.id)
    unit.body.blood_count = 0
end

function commands.save()
    dfhack.run_script('quicksave')
end

commands[args[1]](table.unpack(args, 2))
