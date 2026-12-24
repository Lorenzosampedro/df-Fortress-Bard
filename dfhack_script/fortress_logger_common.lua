-- fortress_logger_common.lua
-- Shared config/helpers between fortress-logger.lua (continuous event
-- capture) and gui/bard.lua (the player-triggered Bard command). Kept in
-- one place so there is one LOG_DIR, and so the Bard always targets the exact file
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

-- `path` as the disk spells it. Windows gives os.getenv a name like "Dórin" in
-- its old encoding, and every file call in here wants UTF-8 and raises on
-- anything else (tried in the game, see GOTCHAS.md). A folder listing is UTF-8,
-- so an accented part is looked up in the folder above it.
local function as_on_disk(path)
    local found = path:match('^[^/]*')
    for part in path:gmatch('/([^/]+)') do
        if part:find('[\128-\255?]') then
            local shape = '^' .. part:gsub('[%^%$%(%)%%%.%[%]%*%+%-]', '%%%0')
                                     :gsub('[\128-\255?]+', '[\128-\255]+') .. '$'
            local alike = {}
            for _, name in ipairs(dfhack.filesystem.listdir(found .. '/')) do
                if name:match(shape) then alike[#alike + 1] = name end
            end
            if #alike == 1 then part = alike[1] end
        end
        found = found .. '/' .. part
    end
    return found
end

-- Where the logs go: `logs/raw` beside this folder if it already holds some,
-- and otherwise Fortress-Bard/logs in the player's home folder. The Bard finds
-- them by the same rule, `log_folder` in analysis/logfiles.py: change both.
--
-- Sources, Lua API.rst: dfhack.findScript under dfhack.internal.findScript (the
-- absolute path of a script, forward slashes, nil on failure);
-- dfhack.filesystem.listdir ({} if the folder does not exist).
function default_log_dir()
    local here = dfhack.findScript('fortress_logger_common')
    local beside = here and here:gsub('[^/]*/[^/]*$', '') .. 'logs/raw'
    for _, name in ipairs(beside and dfhack.filesystem.listdir(beside) or {}) do
        if name:match('^session_.*%.jsonl$') or name:match('^session_.*%.jsonl%.gz$') then
            return beside
        end
    end
    local home = os.getenv('USERPROFILE') or os.getenv('HOME') or '.'
    return as_on_disk((home:gsub('\\', '/'))) .. '/Fortress-Bard/logs'
end

-- To keep them somewhere else, put that folder here, as 'D:/my/logs', and open
-- it with `python -m bard D:/my/logs`.
LOG_DIR = default_log_dir()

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

-- Every df-structures lookup in fort_identity() goes through this. Identity
-- is metadata ABOUT a log; the log itself is the part that cannot be
-- regenerated. A field that moved between DF versions must degrade to a
-- less-identified log, never stop capture.
--
-- That is not hypothetical. fortress_entity was read as a top-level
-- plotinfo field when it actually lives in plotinfo.main, and the error
-- propagated out of fort_identity -> start_new_session_log -> the script
-- body, so `fortress-logger` refused to start and NOTHING was captured for
-- about a day of play. A wrong fort name would have cost a label; the
-- crash cost the data.
local function try(fn)
    local ok, value = pcall(fn)
    if ok then
        return value
    end
end

-- Who this fort IS, independently of which file the player saved it under.
--
-- The problem this exists to fix: the session log used to be named from
-- dfhack.world.ReadWorldFolder(), the SAVE FOLDER name. That changes every
-- time you save under a new name, and DF's autosave uses its own folders,
-- so a single fort fragmented across session_region4.jsonl,
-- session_dig.jsonl, session_autosave_1.jsonl and so on -- six files for
-- one fort in a real case. That isn't cosmetic:
--   * the timeline splits mid-year, so the Bard shows a fragment;
--   * "fort-wide" survival analysis is computed on whichever piece loaded;
--   * the report_attribution join breaks outright, because the attribution
--     event and the combat report it describes can land in different files
--     with no way to match them.
--
-- The world's name is fixed at worldgen and the fortress entity outlives
-- any particular save file, so together they identify the fort no matter
-- how it was saved.
--
-- Sources:
--   df.region.xml:757-758 -- world_data (original-name regionst,
--     instance $global.world.world_data) carries
--     `<compound type-name='language_name' name='name'
--     comment='name of the world'/>`.
--   df.plotinfo.xml:1073 -- $global.plotinfo.main.fortress_entity, a
--     historical_entity pointer (original-name your_site_civ). Note the
--     `.main.`: it is declared inside <compound name='main'> (opened at
--     :898), NOT as a top-level plotinfost field. Reading it as
--     plotinfo.fortress_entity raises "Cannot read field
--     plotinfost.fortress_entity: not found".
--   df.plotinfo.xml:895 -- $global.plotinfo.group_id (original-name
--     yoursitecivid) IS top-level, and is the id of that same entity
--     ("entity pointed to by group_id"). Used as the backstop below.
--   df.plotinfo.xml:1074 -- $global.plotinfo.main.fortress_site
--     (original-name your_site), a world_site pointer, sitting directly
--     below fortress_entity in the same compound.
--   df.site.xml:306,309 -- world_site (original-name sitest) carries its
--     own `<compound type-name='language_name' name='name'/>`.
--   df.entity.xml:1411,1419 -- historical_entity has `id` (key-field) and
--     a language_name `name`.
--
-- THE SITE AND THE GROUP HAVE DIFFERENT NAMES, and only one of them is
-- the name the player knows. `fortress_entity` is `your_site_civ` -- the
-- group of dwarves living there -- while `fortress_site` is the fortress
-- itself, the name given at embark. A real fort logged them as
-- "The Boat of Grooving" (group) when the player calls it "Dangledmines"
-- (site). Both are worth keeping; only the site belongs in `fort_name`.
--   docs/dev/Lua API.rst:1057 -- dfhack.translation.translateName(name
--     [,in_english[,only_last_name]]) renders a df.language_name.
--     in_english=true so the key doesn't depend on the generated
--     language's spelling of the same name.
function fort_identity()
    local identity = {}

    local world_name = try(function()
        return dfhack.translation.translateName(df.global.world.world_data.name, true)
    end)
    if world_name and world_name ~= '' then
        identity.world_name = world_name
    end

    -- The fortress itself -- the name given at embark, and the only one the
    -- player would recognise.
    local site = try(function() return df.global.plotinfo.main.fortress_site end)
    if site then
        local site_name = try(function()
            return dfhack.translation.translateName(site.name, true)
        end)
        if site_name and site_name ~= '' then
            identity.fort_name = site_name
        end
    end

    -- The group of dwarves living at that site. Its id is what actually
    -- identifies the fort across saves (see _fort_key in ingest.py), so it
    -- matters more than its name -- but the name is logged too, since it is
    -- the one DF uses for the civilization in its own announcements.
    local entity = try(function() return df.global.plotinfo.main.fortress_entity end)
    if entity then
        local group_name = try(function()
            return dfhack.translation.translateName(entity.name, true)
        end)
        if group_name and group_name ~= '' then
            identity.group_name = group_name
            -- Fall back to it if the site had no readable name, so a fort
            -- still gets a label rather than dropping to the save folder.
            if not identity.fort_name then
                identity.fort_name = group_name
            end
        end
        identity.fort_entity_id = try(function() return entity.id end)
    end

    -- Top-level backstop for the id, so a fort still regroups correctly even
    -- if the nested pointer can't be read at all. -1 is DF's "none".
    if not identity.fort_entity_id then
        local group_id = try(function() return df.global.plotinfo.group_id end)
        if group_id and group_id ~= -1 then
            identity.fort_entity_id = group_id
        end
    end

    -- Kept for reference even though it's the thing that caused the
    -- fragmentation: it's how logs written before this change are named, so
    -- it's what lets anyone match an old file to a fort after the fact.
    local folder = try(function() return dfhack.world.ReadWorldFolder() end)
    if folder and folder ~= '' then
        identity.save_folder = folder
    end

    return identity
end

-- The part of a log's filename that names the fort. Falls through progressively weaker
-- identifiers so a log always gets written, even outside a normal fortress
-- (no fortress_entity before embark, no world name in odd states).
-- os.time() is the last resort only: it's unique but tells you nothing and
-- would itself fragment on every load, which is the bug being fixed.
function fort_log_key(identity)
    identity = identity or fort_identity()
    local base = identity.fort_name or identity.world_name or identity.save_folder
    if not base then
        return tostring(os.time())
    end
    -- The entity id disambiguates two forts sharing a name in one world,
    -- and costs nothing when there's only one.
    if identity.fort_name and identity.fort_entity_id then
        return sanitize_for_filename(base) .. '_' .. tostring(identity.fort_entity_id)
    end
    return sanitize_for_filename(base)
end

-- Where a fort remembers, inside its own save, who it is and which sitting
-- last played it. A save copied, renamed or reloaded carries this with it,
-- which no file name and no entity id does.
RECORD_KEY = 'fortress-logger'

-- Sixteen hex digits nobody else has: the clock and a random number.
-- Source: Lua API.rst:845 dfhack.random.new(), :858 rng:random([limit]).
function new_id()
    local rng = dfhack.random.new()
    return ('%08x%08x'):format(os.time() & 0xffffffff,
                               math.floor(rng:random(0x7fffffff)))
end

-- Read which sitting this save came from, and sign it with the new one.
--
-- Returns fort_uid, the parent sitting's id (nil the first time a fort is
-- logged) and whether the signature was really kept. The data lives in memory
-- and DFHack writes it in the same update that a save is asked for
-- (library/Core.cpp:1536-1541), so a sitting that quits without saving leaves
-- the old signature on disk, which is what makes the unsaved part provable.
--
-- Source: Lua API.rst:740 getSiteData(key), :757 saveSiteData(key, data).
-- Saving raises when no site is loaded (LuaApi.cpp:321).
function sign_save(session_id)
    local record = try(function()
        return dfhack.persistent.getSiteData(RECORD_KEY)
    end) or {}
    local fort_uid = record.fort_uid or new_id()
    local kept = try(function()
        dfhack.persistent.saveSiteData(RECORD_KEY,
            {fort_uid = fort_uid, session_id = session_id})
        return dfhack.persistent.getSiteData(RECORD_KEY).session_id == session_id
    end) or false
    return fort_uid, record.session_id, kept
end

-- A creature raw id -> its readable name. Moved here from
-- fortress-logger.lua when the art and cemetery code split into their own
-- modules: five call sites across three files now need it, and a pure raw
-- lookup with no state is exactly what belongs in the shared module.
-- The alternative was passing it into each module as an argument, which
-- would have put a DF-raws dependency in three signatures to avoid one
-- shared function.
-- [2] adjective. Singular is what reads correctly in a sentence about one
-- unit ("a rodent woman died"), so that's the one logged.
--
-- This is a raw id -> raw string lookup, not interpretation, so it doesn't
-- break the "Lua stays dumb" rule (same shape as race_description below).
-- It has to happen here regardless: the raws live in the game process, and
-- Python only ever sees the JSONL file, so an unresolved id is unresolvable
-- later. Guarded with a nil check since DFHack doesn't validate race
-- indices.
function race_name_of(race_id)
    if not race_id or race_id == -1 then
        return nil
    end
    local creature_raw = df.global.world.raws.creatures.all[race_id]
    if not creature_raw then
        return nil
    end
    return creature_raw.name[0]
end


-- Builds one JSON-encoded envelope line (tick/year/season/event_type/
-- payload) ready to append to a log file. Does not touch any file handle
-- -- callers manage their own (fortress-logger.lua keeps one open for the
-- whole session and flushes after each write; gui/bard.lua opens,
-- writes, and closes once per invocation, since it only ever writes a
-- single event).
-- DF stores text in CP437, not UTF-8, so a dwarf named Nish Likottôsed
-- reaches Lua as the byte 0x93 where the ô belongs. Written straight to the
-- log that byte is not valid UTF-8, and every reader downstream has to cope
-- with a file that is *almost* UTF-8 -- Python's json/open both choke on it,
-- and `errors='replace'` turned real names into "Nish Likott?sed" in the
-- Bard. Converting once, here, means the JSONL is simply a UTF-8 file.
--
-- Source: library/LuaApi.cpp:1368,1393 -- `static string df2utf(string s)`,
-- exposed to Lua via WRAP(df2utf). Note the name is `df2utf`, NOT
-- `df2utf8`. Documented in docs/dev/Lua API.rst as "Convert a string from
-- DF's CP437 encoding to UTF-8".
--
-- Applied to every string in the payload rather than at each call site, so
-- a new event type can't forget. ASCII is identical in both encodings, so
-- this is a no-op for everything except the accented characters in names
-- and DF's own report prose. Player notes go through it too: they come from
-- DFHack's showInputPrompt, which is a DF-side text field and so is also
-- CP437.
local function payload_to_utf8(value)
    local kind = type(value)
    if kind == 'string' then
        return dfhack.df2utf(value)
    elseif kind == 'table' then
        -- Keys are this project's own ASCII identifiers, so only values are
        -- converted. Keys are copied across unchanged, which also preserves
        -- the sequential-integer shape json.lua uses to decide list-vs-map
        -- (see the report_ids note in GOTCHAS).
        local converted = {}
        for k, v in pairs(value) do
            converted[k] = payload_to_utf8(v)
        end
        return converted
    end
    return value
end


-- One JSON object on one line, for a file that is not made of events.
function encode_line(data)
    return require('json').encode(payload_to_utf8(data), {pretty = false})
end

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
        payload = payload_to_utf8(payload),
    }

    -- json.encode(data, {pretty=false}): source library/lua/json.lua.
    -- The wrapper's encode_defaults sets pretty=true, so pretty=false
    -- must be passed explicitly to get single-line output for JSONL.
    return json.encode(envelope, {pretty = false})
end

-- Make the folder. False, and said on the console, if that cannot be done.
-- Source: Lua API.rst, dfhack.filesystem.mkdir_recursive (true if the folder was
-- created or already existed).
function have_log_dir()
    local ok, made = pcall(dfhack.filesystem.mkdir_recursive, LOG_DIR)
    if ok and made then
        return true
    end
    dfhack.printerr('fortress-logger: cannot make the folder ' .. LOG_DIR)
    dfhack.printerr('fortress-logger: set LOG_DIR in fortress_logger_common.lua to one you can write to')
    return false
end

-- Typed as a command, this script says where the logs go.
if not dfhack_flags.module then
    dfhack.println('fortress-logger: logs go to ' .. LOG_DIR)
end
