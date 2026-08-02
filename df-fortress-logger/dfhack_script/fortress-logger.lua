-- fortress-logger.lua
-- DFHack script: hooks eventful/EventManager to log notable fort events
-- as JSONL. Phase 2: unit_arrival + unit_death. Phase 4: artifact_creation
-- added (see CLAUDE.md for the phased build plan). No filtering/scoring
-- here -- Lua just records raw fields; classification (e.g. "was this a
-- migrant or born-in-fort") happens later in Python.
--
-- DFHack version this was written against: 53.15-r2. API sources are
-- cited inline per this repo's CLAUDE.md accuracy rule.

local eventful = require('plugins.eventful')
local json = require('json')

-- ============================================================
-- Config
-- ============================================================

-- Absolute path to this repo's logs/raw folder. The script runs inside
-- DFHack's own process (working directory is the DF install, not this
-- repo), so this can't be resolved automatically from the script's own
-- location -- set it once for your machine. Forward slashes work fine
-- on Windows.
local LOG_DIR = 'C:/Users/LENOVO/Documents/GitHub/df-Fortress-Bard/df-fortress-logger/logs/raw'

if not dfhack.filesystem.isdir(LOG_DIR) then
    dfhack.printerr('fortress-logger: LOG_DIR does not exist or is not a directory: ' .. LOG_DIR)
    dfhack.printerr('fortress-logger: edit LOG_DIR at the top of fortress-logger.lua')
end

-- ============================================================
-- Session log file handling
-- ============================================================

local log_file = nil

local function sanitize_for_filename(s)
    return (s:gsub('[^%w%-_]', '_'))
end

local function start_new_session_log()
    if log_file then
        log_file:close()
        log_file = nil
    end

    -- dfhack.world.ReadWorldFolder(): "Returns the name of the directory
    -- the current saved game is under, or an empty string if no game was
    -- loaded this session." Source: docs/dev/Lua API.rst, World module.
    local folder = dfhack.world.ReadWorldFolder()
    local name
    if folder and folder ~= '' then
        name = sanitize_for_filename(folder)
    else
        name = tostring(os.time())
    end

    local path = LOG_DIR .. '/session_' .. name .. '.jsonl'
    log_file = io.open(path, 'a')
    if not log_file then
        dfhack.printerr('fortress-logger: could not open log file at ' .. path)
    else
        dfhack.println('fortress-logger: logging to ' .. path)
    end
end

local function stop_session_log()
    if log_file then
        log_file:close()
        log_file = nil
    end
end

-- ============================================================
-- Envelope
-- ============================================================

-- Standard DF calendar: 12 months/year (0-11), 3 months per season.
local SEASON_NAMES = {
    'spring', 'spring', 'spring',
    'summer', 'summer', 'summer',
    'autumn', 'autumn', 'autumn',
    'winter', 'winter', 'winter',
}

local function write_event(event_type, payload)
    if not log_file then
        return
    end

    -- dfhack.world.ReadCurrentYear/ReadCurrentMonth/ReadCurrentTick:
    -- source docs/dev/Lua API.rst, World module. NOTE: ReadCurrentTick()
    -- is ticks since the start of the CURRENT YEAR (it resets every
    -- year), not an absolute game tick -- anything computing a duration
    -- across a year boundary (e.g. survival analysis in Python) needs to
    -- combine `year` and `tick` itself, not just diff two tick values.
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
    local line = json.encode(envelope, {pretty = false})
    log_file:write(line .. '\n')
    log_file:flush()
end

-- ============================================================
-- Unit arrival (eventful.onUnitNewActive)
-- ============================================================

-- Source: plugins/eventful.cpp, DEFINE_LUA_EVENT_NH_1(onUnitNewActive,
-- int32_t) -- fires with the new unit's id. Not listed in the eventful
-- docs page (it appears to be undocumented there), but confirmed
-- directly against the C++ source and against real usage in
-- DFHack/scripts/agitation-rebalance.lua, which uses frequency 5.
eventful.enableEvent(eventful.eventType.UNIT_NEW_ACTIVE, 5)

eventful.onUnitNewActive.fortress_logger = function(unit_id)
    local unit = df.unit.find(unit_id)
    if not unit then
        return
    end

    -- Raw flags/fields only -- classifying "migrant wave vs born-in-fort
    -- vs visitor" is a judgment call that belongs in Python (this
    -- project's design keeps Lua "dumb", see README/CLAUDE.md).
    -- Field sources: df.unit.xml -- race, caste, civ_id, birth_year,
    -- birth_time are top-level unit fields; flags1.merchant/diplomat and
    -- flags2.visitor/visitor_uninvited/resident are documented bitfield
    -- flags on unit_flags1/unit_flags2.
    write_event('unit_arrival', {
        unit_id = unit_id,
        name = dfhack.units.getReadableName(unit),
        race = unit.race,
        caste = unit.caste,
        civ_id = unit.civ_id,
        birth_year = unit.birth_year,
        birth_time = unit.birth_time,
        is_visitor = unit.flags2.visitor,
        is_visitor_uninvited = unit.flags2.visitor_uninvited,
        is_merchant = unit.flags1.merchant,
        is_diplomat = unit.flags1.diplomat,
        is_resident = unit.flags2.resident,
    })
end

-- ============================================================
-- Unit death (eventful.onUnitDeath)
-- ============================================================

-- Source: docs/dev/Lua API.rst, "Events from EventManager" #5:
-- onUnitDeath(unit_id) -- "Gets called on unit death." Frequency 1
-- matches DFHack/scripts/modtools/invader-item-destroyer.lua, which
-- notes UNIT_DEATH "requires iterating through all units" so a low
-- frequency keeps detection prompt.
eventful.enableEvent(eventful.eventType.UNIT_DEATH, 1)

eventful.onUnitDeath.fortress_logger = function(unit_id)
    local unit = df.unit.find(unit_id)
    if not unit then
        return
    end

    -- unit.counters.death_cause (enum death_type; -1 means no specific
    -- cause was recorded) and unit.counters.death_id (-> df.incident,
    -- for event_year/criminal) are resolved HERE rather than deferred to
    -- Python, because Python only ever reads the JSONL file -- it has no
    -- live DF memory access once the session ends, so anything not
    -- captured now is gone for good. Sources: df.unit.xml
    -- (counters.death_cause, counters.death_id) and
    -- DFHack/scripts/deathcause.lua, a real script reading both fields
    -- together and resolving death_id via df.incident.find(). Enum
    -- int-to-string lookup via df.death_type[id] is the standard
    -- DFHack/df-structures convention (docs/dev/Lua API.rst: "enum and
    -- bitfield types contain a bi-directional mapping between key
    -- strings and values").
    local cause_id = unit.counters.death_cause
    local cause_name = 'unknown'
    if cause_id and cause_id ~= -1 then
        cause_name = df.death_type[cause_id] or 'unknown'
    end

    local killer_unit_id = nil
    local killer_race = nil
    local death_year = nil
    local incident = df.incident.find(unit.counters.death_id)
    if incident then
        death_year = incident.event_year
        if incident.criminal and incident.criminal ~= -1 then
            killer_unit_id = incident.criminal
            local killer = df.unit.find(killer_unit_id)
            if killer then
                killer_race = killer.race
            end
        end
    end

    write_event('unit_death', {
        unit_id = unit_id,
        name = dfhack.units.getReadableName(unit),
        race = unit.race,
        caste = unit.caste,
        civ_id = unit.civ_id,
        birth_year = unit.birth_year,
        death_year = death_year,
        cause_id = cause_id,
        cause = cause_name,
        killer_unit_id = killer_unit_id,
        killer_race = killer_race,
    })
end

-- ============================================================
-- Artifact creation (eventful.onItemCreated)
-- ============================================================

-- Source: docs/dev/Lua API.rst, "Events from EventManager" #6:
-- onItemCreated(item_id) -- "Gets called when item is created (except due
-- to traders, migrants, invaders, and spider webs)." This fires for EVERY
-- item creation, so we filter to item.flags.artifact (IS_ARTIFACT bitflag)
-- to match this project's phase-4 scope of artifacts specifically.
-- Sources: eventType/onItemCreated wiring confirmed via
-- plugins/lua/eventful.lua (eventType table) and plugins/eventful.cpp
-- (DEFINE_LUA_EVENT_NH_1(onItemCreated, int32_t), ev_mng_itemCreate).
-- item.flags.artifact and the item field/vmethod split below (getType,
-- getSubtype, getMaker, getQuality are virtual methods on the base `item`
-- class; quality/creator are NOT plain fields there, only on some
-- subclasses) are confirmed via df.item.xml. Frequency 4 is a judgment
-- call, not backed by a real-usage precedent -- manageItemCreationEvent
-- (EventManager.cpp) is a cheap incremental check (tracks the last-seen
-- item id rather than scanning all items), so it isn't cost-sensitive the
-- way UNIT_DEATH's full-unit-list scan is.
eventful.enableEvent(eventful.eventType.ITEM_CREATED, 4)

eventful.onItemCreated.fortress_logger = function(item_id)
    local item = df.item.find(item_id)
    if not item then
        return
    end

    if not item.flags.artifact then
        return
    end

    write_event('artifact_creation', {
        item_id = item_id,
        item_type = df.item_type[item:getType()],
        item_subtype = item:getSubtype(),
        creator_hf_id = item:getMaker(),
        quality = item:getQuality(),
    })
end

-- ============================================================
-- New session on world load
-- ============================================================

-- Source: docs/dev/Lua API.rst (~lines 3653-3762) -- dfhack.onStateChange
-- registers a handler receiving SC_* codes (available in the core
-- context, as here); SC_WORLD_LOADED/SC_WORLD_UNLOADED are among the
-- documented codes. A new world/fort load should start a fresh session
-- file, matching this project's one-file-per-session design.
dfhack.onStateChange.fortress_logger = function(code)
    if code == SC_WORLD_LOADED then
        start_new_session_log()
    elseif code == SC_WORLD_UNLOADED then
        stop_session_log()
    end
end

-- If a fort is already loaded when this script is (re)run -- the normal
-- case when enabling it manually from the DFHack console mid-session --
-- SC_WORLD_LOADED already fired before the handler above was attached
-- and won't fire again, so log_file would stay nil forever. Catch that
-- case explicitly. Source: dfhack.isWorldLoaded(), docs/dev/Lua API.rst
-- ("Checks if the world is loaded."); the "no events triggered
-- immediately after loading" caveat for late listeners is documented
-- directly above the EventManager events list in the same file.
if dfhack.isWorldLoaded() then
    start_new_session_log()
end

print('fortress-logger: loaded (unit_arrival + unit_death + artifact_creation active)')
