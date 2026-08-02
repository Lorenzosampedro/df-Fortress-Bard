-- fortress_logger_common.lua
-- Shared config/helpers between fortress-logger.lua (continuous event
-- capture) and gui/bard.lua (the player-triggered Bard command). Kept in
-- one place so LOG_DIR only needs to be set once per machine (see
-- README setup step 1), and so the Bard always targets the exact file
-- fortress-logger.lua currently has open -- not a second, independently
-- recomputed guess at the path, which could drift: dfhack.world.
-- ReadWorldFolder()'s os.time() fallback name is fixed once at session
-- start, not guaranteed identical if recomputed later from a different
-- script.
--
-- Source: docs/dev/Lua API.rst, "Importing scripts" (~line 7553) --
-- reqscript(name) is the mechanism for one script to import another
-- script's globals (unlike require(), which is for hack/lua/ library
-- modules like plugins.eventful/json). A reqscript()-importable script
-- must start with a `--@module = true` line (checked literally, must
-- begin the line with no leading whitespace) and guard any
-- side-effecting code behind `dfhack_flags.module`, confirmed against
-- the real pattern used by DFHack/scripts/remove-stress.lua.
--@module = true

-- Absolute path to this repo's logs/raw folder. The script runs inside
-- DFHack's own process (working directory is the DF install, not this
-- repo), so this can't be resolved automatically from the script's own
-- location -- set it once for your machine. Forward slashes work fine
-- on Windows.
LOG_DIR = 'C:/Users/LENOVO/Documents/GitHub/df-Fortress-Bard/df-fortress-logger/logs/raw'

-- Standard DF calendar: 12 months/year (0-11), 3 months per season.
SEASON_NAMES = {
    'spring', 'spring', 'spring',
    'summer', 'summer', 'summer',
    'autumn', 'autumn', 'autumn',
    'winter', 'winter', 'winter',
}

-- The path of the currently-open session log file, or nil if no session
-- is active. fortress-logger.lua sets this when it opens a session file
-- and clears it when it closes one; gui/bard.lua reads it directly
-- rather than recomputing the path itself.
current_log_path = nil

function sanitize_for_filename(s)
    return (s:gsub('[^%w%-_]', '_'))
end

-- Builds one JSON-encoded envelope line (tick/year/season/event_type/
-- payload) ready to append to a log file. Does not touch any file handle
-- -- callers manage their own (fortress-logger.lua keeps one open for the
-- whole session and flushes after each write; gui/bard.lua opens,
-- writes, and closes once per invocation, since it only ever writes a
-- single event).
function encode_event(event_type, payload)
    local json = require('json')

    -- dfhack.world.ReadCurrentYear/ReadCurrentMonth/ReadCurrentTick:
    -- source docs/dev/Lua API.rst, World module. See GOTCHAS.md for the
    -- ReadCurrentTick()-resets-every-year caveat.
    local year = dfhack.world.ReadCurrentYear()
    local month = dfhack.world.ReadCurrentMonth()
    local tick = dfhack.world.ReadCurrentTick()

    local envelope = {
        tick = tick,
        year = year,
        season = SEASON_NAMES[month + 1],
        event_type = event_type,
        payload = payload,
    }

    -- json.encode(data, {pretty=false}): source library/lua/json.lua.
    -- The wrapper's encode_defaults sets pretty=true, so pretty=false
    -- must be passed explicitly to get single-line output for JSONL.
    return json.encode(envelope, {pretty = false})
end

-- Side effect (printing a warning) -- guarded so it only runs when this
-- script is actually loaded standalone, not every time another script
-- reqscript()'s it.
if not dfhack_flags.module then
    if not dfhack.filesystem.isdir(LOG_DIR) then
        dfhack.printerr('fortress-logger: LOG_DIR does not exist or is not a directory: ' .. LOG_DIR)
        dfhack.printerr('fortress-logger: edit LOG_DIR in dfhack_script/fortress_logger_common.lua')
    end
end
