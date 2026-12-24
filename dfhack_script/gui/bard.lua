-- gui/bard.lua
-- The Bard's trigger command (IMPLEMENTED.md Phase 5). Player-run only -- typed
-- as `gui/bard` in the DFHack console, or bound to a hotkey via DFHack's
-- own `gui/hotkeys` menu (no extra code needed for that part). Not
-- automatic on session end: the player decides when the bard performs,
-- confirmed as the safer, fully-precedented design after researching
-- what real DFHack scripts do (see IMPLEMENTED.md's /grilling notes on this
-- phase).
--
-- Source: library/lua/gui/dialogs.lua, showYesNoPrompt(title, text,
-- tcolor, on_accept, on_cancel) -- confirmed via real usage across
-- DFHack/scripts (confirm.lua, gui/autobutcher.lua, gui/mod-manager.lua,
-- among others), all of which trigger it from a player-run command, not
-- a state-change callback -- the same pattern followed here.
--
-- Bridging note: DFHack's Lua environment has no os.execute/io.popen
-- (confirmed live via the in-game :lua console -- both returned nil), so
-- this script cannot itself run the Python analysis pipeline. It only
-- records that the player asked for a recap, as one more event in the
-- same JSONL log fortress-logger.lua is already writing -- reusing the
-- exact same envelope mechanism rather than inventing a new file/format.
-- The Python side reads that event later, run separately by the player
-- on their own schedule (see analysis/ -- not yet built for this event
-- type).

local dialogs = require('gui.dialogs')
local common = reqscript('fortress_logger_common')

if not common.current_log_path then
    dfhack.printerr('gui/bard: no active session log -- load a fort first.')
    return
end

local function write_bard_requested()
    -- Opened, written, and closed once here rather than keeping a
    -- persistent handle like fortress-logger.lua does -- this script
    -- only ever writes a single event per invocation.
    local file = io.open(common.current_log_path, 'a')
    if not file then
        dfhack.printerr('gui/bard: could not open log file at ' .. common.current_log_path)
        return
    end

    local line = common.encode_event('bard_requested', {})
    file:write(line .. '\n')
    file:flush()
    file:close()

    dfhack.println('gui/bard: request logged. Run the Bard from Python whenever you like.')
end

dialogs.showYesNoPrompt(
    'The Bard',
    'Would you like the Bard to sing of this session?',
    COLOR_LIGHTGREEN,
    write_bard_requested
)
