-- fortress-logger.lua
-- DFHack script: hooks eventful/EventManager to log notable fort events
-- as JSONL. Phase 2: unit_arrival + unit_death. Phase 4: artifact_creation,
-- onReport-based events (moods/combat/tantrums/nobility/trade), and
-- onInvasion added (see CLAUDE.md and plan.md for the phased build plan).
-- No filtering/scoring here -- Lua just records raw fields; classification
-- (e.g. "was this a migrant or born-in-fort") happens later in Python.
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

    -- Species/caste flavor text (the raw file's DESCRIPTION token, e.g.
    -- "This gigantic reptilian is often mistaken for a wingless dragon...").
    -- Source: df.creature.xml -- `description` is a field on `caste_raw`
    -- (line ~1021), NOT on `creature_raw` itself, so it's per-caste, not
    -- per-species: df.global.world.raws.creatures.all[race].caste[caste].
    -- This is what phase 4's "descriptions for megabeasts" need -- there is
    -- no per-individual biography field, only this species/caste-level
    -- text, reachable for ANY unit (not just megabeasts) since they all
    -- arrive through this same onUnitNewActive hook. Guarded with nil
    -- checks since race/caste indices aren't validated by DFHack itself.
    local race_description = nil
    local creature_raw = df.global.world.raws.creatures.all[unit.race]
    if creature_raw then
        local caste_raw = creature_raw.caste[unit.caste]
        if caste_raw then
            race_description = caste_raw.description
        end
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
        race_description = race_description,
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

    -- dfhack.items.getReadableDescription(item): "a string generally fit
    -- to usefully describe the item to the player" -- Lua API.rst line
    -- ~2199. This is the translated, decorated description (name +
    -- material/quality/improvement markers) exactly as DF's own UI would
    -- show it -- what phase 4's "descriptions for artifacts" needed, with
    -- no manual assembly from the generated `language_name` required.
    write_event('artifact_creation', {
        item_id = item_id,
        item_type = df.item_type[item:getType()],
        item_subtype = item:getSubtype(),
        creator_hf_id = item:getMaker(),
        quality = item:getQuality(),
        description = dfhack.items.getReadableDescription(item),
    })
end

-- ============================================================
-- Fort reports (eventful.onReport) -- moods, combat, tantrums,
-- nobility, trade
-- ============================================================

-- Source: docs/dev/Lua API.rst, "Events from EventManager" #10:
-- onReport(reportId) -- "Gets called when a report happens. This happens
-- more often than you probably think, even if it doesn't show up in the
-- announcements." Design settled via a /grilling pass (see plan.md phase
-- 4): rather than researching a separate EventManager hook per category
-- (moods, combat, tantrums, nobility, trade), all of them turn out to be
-- specific categories of this ONE event, distinguished by `report.type`.
--
-- Sources: `df.report` (struct `report`, original-name `announcementst`,
-- instance-vector `$global.world.status.reports`, key-field `id` --
-- df.announcement.xml lines 39-70) has `.text` (the exact human-readable
-- line DF itself generated) and `.type` (enum `announcement_type`,
-- df.g_src.basics.xml, ~121 categories). NOTE: `report` has NO direct
-- pointer to the unit/item involved (only `speaker_id` for conversation
-- speaker and `activity_id`/`activity_event_id`) -- unlike unit_death or
-- artifact_creation, these events can't be enriched with a live
-- unit/item lookup without parsing `.text` (fragile) or correlating
-- against other logged events by tick/position, which is deliberately
-- deferred to Python/Phase 5, not attempted here.
--
-- Cost: `manageReportEvent` (EventManager.cpp ~line 1102) is a cheap
-- incremental check (binary-search from the last-seen report id, same
-- pattern as ITEM_CREATED's manageItemCreationEvent) -- frequency isn't
-- cost-sensitive, so a low value is used for prompt detection.
eventful.enableEvent(eventful.eventType.REPORT, 1)

-- One event_type per report.type category (a relabeling of an
-- unambiguous, already-named fact from the game, not a judgment call --
-- same reasoning as filtering item.flags.artifact in Lua). The AMBUSH_*
-- family (14 raw categories -- individual ambusher/thief/snatcher
-- variants) is consolidated under a single 'ambush' event_type rather
-- than fragmenting into 14 near-duplicate types; the raw category name
-- is still logged via `report_type` below so nothing is lost.
local REPORT_EVENT_NAMES = {
    -- Moods (start -> outcome arc)
    [df.announcement_type.STRANGE_MOOD] = 'strange_mood',
    [df.announcement_type.ARTIFACT_BEGUN] = 'artifact_begun',
    [df.announcement_type.MADE_ARTIFACT] = 'made_artifact',
    [df.announcement_type.NAMED_ARTIFACT] = 'named_artifact',

    -- Combat: notable-creature arrivals
    [df.announcement_type.BEAST_AMBUSH] = 'beast_ambush',
    [df.announcement_type.MEGABEAST_ARRIVAL] = 'megabeast_arrival',
    [df.announcement_type.WEREBEAST_ARRIVAL] = 'werebeast_arrival',
    -- Combat: the AMBUSH_* family, consolidated
    [df.announcement_type.AMBUSH_DEFENDER] = 'ambush',
    [df.announcement_type.AMBUSH_RESIDENT] = 'ambush',
    [df.announcement_type.AMBUSH_THIEF] = 'ambush',
    [df.announcement_type.AMBUSH_THIEF_SUPPORT_SKULKING] = 'ambush',
    [df.announcement_type.AMBUSH_THIEF_SUPPORT_NATURE] = 'ambush',
    [df.announcement_type.AMBUSH_THIEF_SUPPORT] = 'ambush',
    [df.announcement_type.AMBUSH_MISCHIEVOUS] = 'ambush',
    [df.announcement_type.AMBUSH_SNATCHER] = 'ambush',
    [df.announcement_type.AMBUSH_SNATCHER_SUPPORT] = 'ambush',
    [df.announcement_type.AMBUSH_AMBUSHER_NATURE] = 'ambush',
    [df.announcement_type.AMBUSH_AMBUSHER] = 'ambush',
    [df.announcement_type.AMBUSH_INJURED] = 'ambush',
    [df.announcement_type.AMBUSH_OTHER] = 'ambush',
    [df.announcement_type.AMBUSH_INCAPACITATED] = 'ambush',
    -- Combat: wound/dismemberment flavor text (funny/gory hit
    -- descriptions) -- high volume during a fight, accepted deliberately
    -- rather than capped (see plan.md). Pairing a strike with the death
    -- it caused is a Phase 5 curation task, not solved here.
    [df.announcement_type.COMBAT_STRIKE_DETAILS] = 'combat_strike',
    [df.announcement_type.COMBAT_STRIKE_DETAILS_2] = 'combat_strike',
    [df.announcement_type.COMBAT_GRAB_TEAR] = 'combat_grab_tear',

    -- Tantrums
    [df.announcement_type.BERSERK_CITIZEN] = 'tantrum',

    -- Nobility (arrival only -- internal promotion has no report
    -- category, see plan.md's known-unsolved list)
    [df.announcement_type.NOBLE_ARRIVAL] = 'noble_arrival',

    -- Trade
    [df.announcement_type.CARAVAN_ARRIVAL] = 'caravan_arrival',
    [df.announcement_type.DIPLOMAT_ARRIVAL] = 'diplomat_arrival',
    [df.announcement_type.TRADE_DIPLOMAT_ARRIVAL] = 'trade_diplomat_arrival',

    -- Bonus flavor, not on the original phase-4 list
    [df.announcement_type.BIRTH_CITIZEN] = 'birth_citizen',
    [df.announcement_type.MASTERPIECE_CONSTRUCTION] = 'masterpiece_construction',
}

eventful.onReport.fortress_logger = function(report_id)
    local report = df.report.find(report_id)
    if not report then
        return
    end

    local event_type = REPORT_EVENT_NAMES[report.type]
    if not event_type then
        return -- not a category this project logs
    end

    write_event(event_type, {
        report_id = report_id,
        report_type = df.announcement_type[report.type],
        text = report.text,
        pos_x = report.pos.x,
        pos_y = report.pos.y,
        pos_z = report.pos.z,
    })
end

-- ============================================================
-- Invasions/sieges (eventful.onInvasion)
-- ============================================================

-- Source: docs/dev/Lua API.rst, "Events from EventManager" #8:
-- onInvasion(invasion_id) -- "Gets called when new invasion happens."
-- Kept as a SEPARATE hook from the onReport system above: nothing in
-- the report categories signals "a siege/invasion force has arrived" as
-- a macro event (AMBUSH_*/MEGABEAST_ARRIVAL/BEAST_AMBUSH are about
-- individual notable creatures, not a coordinated wave). onUnitAttack
-- was considered and dropped instead (see plan.md) -- its C++
-- (manageUnitAttackEvent) scans the same report list our
-- combat_strike/combat_grab_tear categories already cover directly.
--
-- df.invasion_info (original-name plot_invasionst, instance-vector
-- $global.plotinfo.invasions.list, key-field id -- df.plotinfo.xml line
-- 324) has civ_id (attacking historical_entity), size (invader count at
-- start), flags.siege, and mission (enum mission_type: NONE/
-- SUPPORT_THIEVES/KILL_ALL_AT_SITE).
--
-- Cost: manageInvasionEvent (EventManager.cpp ~line 957) only checks a
-- next_id counter against plotinfo.invasions.next_id -- cheaper even
-- than the incremental-scan events, so frequency isn't a real tradeoff.
eventful.enableEvent(eventful.eventType.INVASION, 1)

eventful.onInvasion.fortress_logger = function(invasion_id)
    local invasion = df.invasion_info.find(invasion_id)
    if not invasion then
        return
    end

    write_event('invasion', {
        invasion_id = invasion_id,
        civ_id = invasion.civ_id,
        size = invasion.size,
        is_siege = invasion.flags.siege,
        mission = df.mission_type[invasion.mission],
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

print('fortress-logger: loaded (unit_arrival + unit_death + artifact_creation + fort reports (moods/combat/tantrums/nobility/trade) + invasion active)')
