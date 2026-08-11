-- fortress-logger.lua
-- DFHack script: hooks eventful/EventManager to log notable fort events
-- as JSONL. Phase 2: unit_arrival + unit_death. Phase 4: artifact_creation,
-- onReport-based events (moods/combat/tantrums/nobility/trade), and
-- onInvasion added (see CLAUDE.md and plan.md for the phased build plan).
-- Phase 5: LOG_DIR/envelope-building/current-session-path moved into
-- fortress_logger_common.lua (loaded via reqscript, not require -- see
-- that file's header comment) so gui/bard.lua can share them without
-- duplicating a machine-specific path the README already says to set
-- "once per machine".
-- No filtering/scoring here -- Lua just records raw fields; classification
-- (e.g. "was this a migrant or born-in-fort") happens later in Python.
--
-- DFHack version this was written against: 53.15-r2. API sources are
-- cited inline per this repo's CLAUDE.md accuracy rule.

local eventful = require('plugins.eventful')
local common = reqscript('fortress_logger_common')

-- Stamped into every session_started. Bump on any change to what a payload
-- contains, so a reader can tell which build wrote a given sitting rather
-- than guessing from which fields happen to be present. Numbered by the
-- phase that last changed the payloads (see IMPLEMENTED.md).
-- 15: artifact_image gained the commemoration vocabulary (event_subject_*,
-- event_actor_*, event_object_name, event_site_name, event_entity_name,
-- event_slayer_race, event_link_type). Skips 14, which was Python-only --
-- the numbering follows the phase that last changed a PAYLOAD, so a gap
-- here is a phase that touched no capture code.
-- 16: three new census events -- fort_terrain (once per session),
-- citizen_census and level_activity (both recurring). See the census
-- section near the bottom of this file.
-- 17: fort_terrain gained region_x/region_y/region_z. Without region_z a log
-- cannot be converted to the elevations DF's own UI shows, so every level in
-- the Depths section was labelled with a raw map index -- correct data under
-- a number the player has never seen. See the note at survey_terrain.
LOGGER_VERSION = 17

-- ============================================================
-- Envelope
-- ============================================================
-- Defined before the session log handling below (which calls it to log
-- session_started/session_ended) since Lua's `local function`s aren't
-- visible until after their definition point.

local log_file = nil

local function write_event(event_type, payload)
    if not log_file then
        return
    end

    local line = common.encode_event(event_type, payload)
    log_file:write(line .. '\n')
    log_file:flush()
end

-- ============================================================
-- Population tracking (dfhack.units.getCitizens())
-- ============================================================

-- Source: docs/dev/Lua API.rst -- dfhack.units.getCitizens([exclude_residents[,include_insane]]):
-- "Returns a list of all living, sane citizens and residents that are
-- currently on the map." This is DF's own notion of population, not a
-- reconstruction from arrival/death events -- deliberately chosen after
-- discussion: deriving population from unit_arrival minus unit_death
-- would need to correctly classify every arrival as citizen-or-not and
-- would miss things this project doesn't otherwise log (kidnapping,
-- emigration), where just asking DFHack directly does not.
--
-- Checked from the two handlers that can actually change it
-- (onUnitNewActive, onUnitDeath) rather than a separate polled event --
-- only writes population_change when the count actually differs from
-- the last-logged value, so a wildlife/visitor arrival (which doesn't
-- change citizen count) correctly produces no event.
local last_population = nil

-- Declared up here, not next to the combat-attribution code that owns it
-- further down, because start_new_session_log() below has to clear it on a
-- world change. A `local` at its natural home would be a SECOND local in
-- the same chunk scope: the reset would quietly write to a different table
-- than flush_unit_reports() reads, and baselines would survive a world
-- change. Same forward-reference hazard the session-log functions document.
local report_log_seen = {}

-- [item_id] = { [improvement index] = true } for scenes already READ.
--
-- Declared up here for the same reason as report_log_seen: the daily sweep
-- that owns it lives far below, and start_new_session_log() has to clear it
-- on a world change. Item ids are per-world, so carrying this across a world
-- change would mark another fort's artifacts as already captured.
--
-- Only successful reads go in. An improvement that failed stays absent so
-- the next sweep tries it again -- which is the whole design: chunk
-- residency is transient, so "not now" is never "not ever".
local artifact_image_seen = {}

-- [building_id] = true for erected slabs already examined.
--
-- Declared up here for the same reason as the two above: the daily sweep
-- that owns it is far below and start_new_session_log() has to clear it on a
-- world change, since building ids are per-world.
--
-- A slab is engraved once and its text never changes, so "have I seen this
-- building id" IS the whole delta logic -- which is why the cemetery is the
-- right first census subject and `unit_roster` was not (see plan.md: ~540
-- units per snapshot, and a readable name embeds the profession, so it
-- changes on promotion).
--
-- Only slabs whose ITEM was reachable go in. A building with no slab item
-- yet stays absent so the next sweep tries again, the same "not now is never
-- not ever" rule the artifact sweep uses for chunk residency.
local memorial_seen = {}

-- ------------------------------------------------------------
-- Phase 16 census state. All of it lives up here for the same reason as
-- the three tables above: start_new_session_log() has to clear it on a
-- world change, and a `local` at its natural home further down would be a
-- second local in the same chunk scope -- the reset would write to one and
-- the census would read the other.
-- ------------------------------------------------------------

-- Has this session already surveyed the map's terrain? Terrain does not
-- change, so one survey per session is the whole delta logic -- the same
-- shape as memorial_seen, one step simpler because the subject is the map
-- rather than a set of buildings.
--
-- Per SESSION rather than once ever, because a DFHack reload is how a fix
-- to the survey reaches a fort that has already been played: a log written
-- by a build whose region lookup was wrong is re-surveyed by the next
-- sitting rather than being stuck with the first answer forever.
local terrain_surveyed = false

-- Where citizens have been seen this in-game day, accumulated across the
-- sub-day samples and flushed as one level_activity event.
--   level_seen[z] = {present = n, working = n, outside = n}
local level_seen = {}
local level_sample_count = 0
-- Total ms spent sampling since the last flush, so the cost of the new
-- timer is a measurement rather than the estimate in plan.md.
local level_sample_ms = 0
-- Has this session printed its one level-sampling timing line? Same
-- reasoning as sweep_reported below: an unconditional positive reading is
-- the only thing that makes a later silence mean anything.
local level_reported = false

-- Has this session already printed its one artifact-sweep timing line?
--
-- The line is unconditional rather than threshold-gated, once per session,
-- and that is the point: silence from a threshold cannot tell "the sweep is
-- fast" from "the build with the timing in it never ran". Editing the Lua
-- changes nothing until the script re-executes, and this change does not
-- alter any payload, so LOGGER_VERSION cannot move and the verifier has no
-- way to date the build. A positive reading every session is the only thing
-- that makes a later silence mean anything -- the same lesson the art_image
-- residency census taught (GOTCHAS: an instrument that can only ever return
-- "nothing" agrees with every hypothesis of absence).
local sweep_reported = false

local function check_population_change()
    local population = #dfhack.units.getCitizens()
    if population ~= last_population then
        write_event('population_change', {
            population = population,
            previous = last_population,
        })
        last_population = population
    end
end

-- ============================================================
-- Session log file handling
-- ============================================================

-- session_started/session_ended: the same fort's log file can span
-- multiple separate play sessions (load, play, quit, reload...), since
-- start_new_session_log() opens the file in APPEND mode keyed only by
-- the save's world-folder name -- without an explicit marker, there'd be
-- no way to tell where one sitting ends and the next begins within that
-- one file. Needed so Phase 5's Bard can scope "this session" instead of
-- guessing from the first/last event in the whole fort's history.
--
-- Forward-declared as locals first (Lua idiom for functions that
-- reference each other before both are defined) -- start_new_session_log
-- calls stop_session_log, defined further down. A plain
-- `local function start_new_session_log() ... end` here would compile
-- its call to stop_session_log() as a global-variable lookup instead of
-- the local defined below, since that local doesn't exist yet at this
-- point in the file -- it would fail at runtime with "attempt to call a
-- nil value" the first time a session actually starts.
local start_new_session_log
local stop_session_log
-- Forward-declared for the same reason: stop_session_log calls it, but it
-- is defined further down (it needs write_event and the save-watch state).
local check_world_saved
-- And again: the daily timer below calls this, but it is defined down with
-- the rest of the artifact-image code, which needs df.art_image_chunk and
-- the improvement traversal.
local sweep_artifact_images
-- Same again for the memorial-slab census, which rides the same timer.
local sweep_memorial_slabs
-- And again for phase 16's three censuses. The first two ride the daily
-- timer beside the sweeps above; the level sampler has its own faster timer
-- (see LEVEL_SAMPLE_TICKS) and flush_level_activity is also called from
-- stop_session_log, so a sitting that ends mid-day does not lose its
-- accumulated sightings.
local survey_terrain
local take_citizen_census
local flush_level_activity

-- What the save folder looked like the last time we looked at it.
-- `path` is cached because dfhack.getSavePath() returns nil once the world
-- has unloaded, and unloading is exactly when the final save needs checking.
local save_watch = { path = nil, stamp = nil }

function start_new_session_log()
    -- Reuses stop_session_log() rather than closing log_file inline, so
    -- a session_ended marker always gets written for whatever file this
    -- replaces -- e.g. if a new world loads without an intervening
    -- SC_WORLD_UNLOADED (a save loaded directly, or this script reloaded
    -- manually mid-session).
    stop_session_log()

    -- Named for the FORT, not the save folder. Naming it for the folder
    -- (what this used to do) forked a new log on every save-as and every
    -- autosave, splitting one fort across six files in a real case -- which
    -- breaks the timeline, the fort-wide analysis, and the
    -- report_attribution join. See common.fort_identity for the details and
    -- the sources.
    local identity = common.fort_identity()
    local name = common.fort_log_key(identity)

    local path = common.LOG_DIR .. '/session_' .. name .. '.jsonl'
    log_file = io.open(path, 'a')
    if not log_file then
        dfhack.printerr('fortress-logger: could not open log file at ' .. path)
    else
        dfhack.println('fortress-logger: logging to ' .. path)
        -- Shared with gui/bard.lua so it always targets the exact file
        -- this session is actually writing to, rather than an
        -- independently recomputed (and possibly drifted) guess.
        common.current_log_path = path
        -- The identity goes INTO the log, not just into its name. A
        -- filename can be renamed, and files written before this change
        -- are named for a save folder -- so the only durable way for Python
        -- to know which fort a session belongs to is for the session to say
        -- so itself. This is what lets sessions be grouped by fort rather
        -- than by whatever the file happens to be called.
        -- Which build of this script wrote the sitting that follows.
        --
        -- Added after getting the same question wrong three times: a log
        -- file appends every sitting a fort has ever had, so it mixes
        -- script versions, and "does this log contain field X" cannot
        -- distinguish "the code is broken" from "the code did not exist
        -- yet". Both previous answers were heuristics -- sniffing for a
        -- key that a given phase started emitting -- and each worked until
        -- the next phase added a field that could legitimately be absent.
        -- `damaged_parts` is exactly that: nil when nothing was damaged.
        --
        -- A version stamp settles the whole class structurally instead of
        -- one field at a time. Bump it whenever a change to this script
        -- alters what a payload contains.
        identity.logger_version = LOGGER_VERSION
        write_event('session_started', identity)
        -- Reset so a stale count from a previous fort (if DFHack has
        -- been running across multiple loads) can't suppress or
        -- misreport this fort's first real population_change.
        last_population = nil
        -- Same reasoning for combat attribution: unit ids are per-world, so
        -- carrying baselines across a world change would compare one fort's
        -- log lengths against another fort's units. Clearing means the next
        -- snapshot re-baselines (recording lengths, emitting nothing), which
        -- is what we want -- reports from before this session were never
        -- logged as events, so there is nothing to join them to.
        report_log_seen = {}
        -- Item ids are per-world too, so a previous fort's captured scenes
        -- would mark this fort's artifacts as already read.
        artifact_image_seen = {}
        -- And building ids, for the cemetery census. Re-emitting every
        -- sitting is not waste here: it is what makes "this slab is still
        -- standing as of <date>" a fact rather than an assumption, since a
        -- deconstructed slab simply stops appearing.
        memorial_seen = {}
        -- So each session announces its sweep cost once, which is also how
        -- you know the running build has the timing in it at all.
        sweep_reported = false
        -- Phase 16. The map is per-world, so a survey must not carry over;
        -- z levels are per-world too, so accumulated sightings must not
        -- either -- level 108 of one fort is nothing to do with level 108
        -- of the next.
        terrain_surveyed = false
        level_seen, level_sample_count, level_sample_ms = {}, 0, 0
        level_reported = false
        -- Baseline the save watch against the world we just loaded, so the
        -- next change to the save folder reads as a NEW save rather than as
        -- the one this session was loaded from.
        save_watch.path, save_watch.stamp = nil, nil
        check_world_saved('session_start')
    end
end

function stop_session_log()
    if log_file then
        -- Whatever this sitting had accumulated but not yet flushed. A
        -- session almost never ends on a flush boundary, so without this
        -- every sitting silently discards up to a day of sightings -- and
        -- the last day of a fort's life is the one most likely to be
        -- interesting. pcall because a raise here would skip the
        -- session_ended marker below, and a lost marker breaks
        -- split_sessions for the whole file, not just this census.
        local flush_ok, flush_err = pcall(flush_level_activity, 'session_end')
        if not flush_ok then
            dfhack.printerr('fortress-logger: final level flush failed: '
                            .. tostring(flush_err))
        end
        -- Before session_ended, because DF writes the save and THEN unloads
        -- -- so at this point a save-and-quit is already on disk. There is
        -- no earlier hook available: SC_BEGIN_UNLOAD exists in DFHack's C++
        -- enum but is deliberately not exposed to Lua (library/lua/
        -- dfhack.lua defines codes 0-5, 7 and 8, skipping 6).
        check_world_saved('session_end')
        write_event('session_ended', {})
        log_file:close()
        log_file = nil
    end
    common.current_log_path = nil
end

-- ============================================================
-- Shared raw lookups
-- ============================================================

-- Resolve a raw integer race id to its readable species name.
-- Source: df.creature.xml line ~1490 -- `creature_raw` has
-- `<static-array type-name='stl-string' name='name' original-name='str_NAME'
-- count='3'/>`, the raw file's NAME token: [0] singular, [1] plural,
-- [2] adjective. Singular is what reads correctly in a sentence about one
-- unit ("a rodent woman died"), so that's the one logged.
--
-- This is a raw id -> raw string lookup, not interpretation, so it doesn't
-- break the "Lua stays dumb" rule (same shape as race_description below).
-- It has to happen here regardless: the raws live in the game process, and
-- Python only ever sees the JSONL file, so an unresolved id is unresolvable
-- later. Guarded with a nil check since DFHack doesn't validate race
-- indices.
local function race_name_of(race_id)
    if not race_id or race_id == -1 then
        return nil
    end
    local creature_raw = df.global.world.raws.creatures.all[race_id]
    if not creature_raw then
        return nil
    end
    return creature_raw.name[0]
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
        race_name = race_name_of(unit.race),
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
        -- Without these, Python can't tell an arriving migrant from a
        -- wandering vulture or a newborn camel: the raw flags above are
        -- all false for every one of them, and civ_id only separates
        -- wildlife (-1) from the fort -- tame livestock share the fort's
        -- civ_id. Real logged data confirmed this misfiled camels and
        -- cave crocodiles as migrants.
        -- Sources, both documented Lua functions: docs/dev/Lua API.rst
        -- line 1505 `dfhack.units.isCitizen(unit[,include_insane])` and
        -- line 1656 `dfhack.units.isAnimal(unit)`. isCitizen is
        -- Units::isOwnGroup plus sanity/exclusion flags; isAnimal tests
        -- the caste flags CAN_LEARN/CAN_SPEAK/PET (Units.cpp:560), which
        -- is what actually separates dwarves from livestock.
        is_citizen = dfhack.units.isCitizen(unit),
        is_animal = dfhack.units.isAnimal(unit),
    })

    check_population_change()
end

-- ============================================================
-- Combat report attribution (periodic snapshot)
-- ============================================================
--
-- What this solves: a combat report carries no unit id (GOTCHAS.md), only
-- DF's prose -- and the names in that prose are job titles, not people. In
-- one real siege 1,031 strikes named a "Spearmaster" after the only dwarf
-- holding that title had died. So combat can't be joined to unit_death
-- (which does have a unit_id), and can't feed the survival analysis.
--
-- Units keep the missing half: unit.reports.log, a per-unit list of the
-- report ids that unit was involved in, split by category
-- (Combat/Sparring/Hunting). Inverting that gives report_id -> unit_id.
-- Sources: df.unit.xml:3038-3041 (the log array, index-enum
-- unit_report_type, ref-target='report') and df.unit.xml:2162-2167 (the
-- enum). Indexing is by the raw enum value with no offset -- see GOTCHAS,
-- getting that wrong silently reads Sparring instead of Combat.
--
-- WHY A SNAPSHOT AND NOT A LOOKUP PER REPORT. This was measured with
-- dfhack_script/probe-report-units.lua over ~900 real reports rather than
-- guessed, and the per-report shapes all lost badly:
--
--   full scan per report    47.45 ms      <- unusable
--   tail scan per report     2.77 ms      <- ~28% of a frame, constantly
--   batched per frame        3.79 ms      <- amortised nothing (see below)
--   snapshot per game day    5.17 ms      <- this
--
-- Per-frame batching failed because sparring -- which runs continuously in
-- any fort with a military -- fires about one report per frame, so there
-- was nothing to batch (874 index rebuilds for 898 reports). Optimising
-- for report clustering optimises for the siege, which is the rare case.
-- The snapshot's cost doesn't scale with combat volume at all.
--
-- The probe also confirmed the two things that had to be true: reports
-- resolve to exactly 2 units 100% of the time, and they are already in the
-- unit logs when onReport fires (so nothing here has to be deferred).
--
-- Deliberately dumb, per this project's split: this writes raw
-- unit_id -> report_ids pairs and does NOT try to decide which reports
-- matter, pair attackers with defenders, or interpret the category.
-- analysis/ + bard/ do that.

-- Fortress mode runs 1200 ticks per in-game day (analysis matches this in
-- curate.py TICKS_PER_DAY). One snapshot per day was measured at ~5 ms.
local REPORT_SNAPSHOT_TICKS = 1200

-- Complain about the artifact sweep above this many milliseconds. Twice the
-- ~10 ms frame budget: one slow frame per in-game day is not a hitch anyone
-- can feel, and the number worth hearing about is the one that grows with a
-- fort's artifact count. Set deliberately above the 5.17 ms the report
-- snapshot on this same timer already costs, so a healthy sweep stays quiet.
local SWEEP_SLOW_MS = 20

-- How often citizens' levels are counted, and how many counts make one
-- level_activity event.
--
-- 100 ticks divides the in-game day into twelve even parts, and the evenness
-- is the whole point rather than a detail. The daily timer above fires every
-- 1200 ticks, i.e. at the SAME time of day forever, so a once-a-day sample
-- is not merely noisy -- it is systematically biased, and invisibly: a fort
-- whose sample happens to land at night reports its bedrooms as the centre
-- of the fortress, every day, consistently, with nothing in the output to
-- show the error. Twelve samples cover day and night both.
--
-- Flushing on a count rather than on the daily timer keeps this census
-- self-contained: `samples` is then a property of the event rather than of
-- how two independent timers happened to drift against each other.
local LEVEL_SAMPLE_TICKS = 100
local LEVEL_SAMPLES_PER_FLUSH = 12

-- Complain about the level sampler above this many milliseconds per sample.
-- One order of magnitude below the ~10 ms frame budget, because unlike the
-- daily sweep this fires twelve times a day: a cost that is forgivable once
-- per day is not forgivable twelve times.
local LEVEL_SAMPLE_SLOW_MS = 1

local REPORT_CATEGORIES = {
    {name = 'Combat', slot = df.unit_report_type.Combat},
    {name = 'Sparring', slot = df.unit_report_type.Sparring},
    {name = 'Hunting', slot = df.unit_report_type.Hunting},
}

-- The state this section owns is `report_log_seen`
-- (unit_id -> {category slot -> entries already written}), declared near
-- the top of the file so start_new_session_log() can clear it -- see the
-- comment there for why it can't be declared here.

-- Emit whatever this unit has added since it was last looked at.
--
-- A unit met for the first time is normally BASELINED, not dumped: its
-- current log length is recorded and nothing is written. Otherwise the
-- first snapshot of an established fort emits every unit's entire history
-- -- measured at 295,944 entries and a 188 ms stall, none of which belongs
-- to this session anyway (those reports were never logged as events, so
-- there is nothing for Python to join them to).
--
-- `include_history` overrides that and emits from the start of the log.
-- It exists for one case: a unit dying before it was ever baselined.
-- Baselining a corpse records a number nobody will ever read again, so
-- everything that unit did would be lost. Emitting its whole log instead
-- is bounded to one unit, and any stale ids from an earlier session simply
-- find no matching report event on the Python side and are ignored.
--
-- This matters most for exactly the units worth attributing: an invader
-- arrives and dies inside the same in-game day, so it is first seen and
-- killed between two snapshots and would otherwise never emit anything.
local function flush_unit_reports(unit, include_history)
    if not unit then
        return
    end
    local unit_id = unit.id
    -- Built lazily: most flushes emit nothing at all (a unit with no new
    -- reports since the last snapshot), and getReadableName constructs a
    -- string every call. `false` means "already tried, unit has no name",
    -- so a nameless unit isn't re-asked once per category per snapshot.
    local unit_name
    local seen = report_log_seen[unit_id]
    local first_sight = seen == nil
    if first_sight then
        seen = {}
        report_log_seen[unit_id] = seen
    end

    for _, category in ipairs(REPORT_CATEGORIES) do
        local log = unit.reports.log[category.slot]
        local length = #log

        if first_sight and not include_history then
            seen[category.slot] = length
        else
            local from = seen[category.slot] or 0
            if length > from then
                local report_ids = {}
                for i = from, length - 1 do
                    table.insert(report_ids, log[i])
                end
                if unit_name == nil then
                    unit_name = dfhack.units.getReadableName(unit) or false
                end
                write_event('report_attribution', {
                    unit_id = unit_id,
                    -- The whole point of naming here rather than relying on
                    -- unit_arrival/unit_death: this fires for precisely the
                    -- units that fight, including veterans who were already
                    -- in the fort before logging started and so have neither
                    -- of those events. In a real fort 4 of the 11 units in
                    -- combat attribution were unnameable without this, and
                    -- they were the entire military.
                    -- `or nil` so a nameless unit omits the field rather
                    -- than writing `false` into the payload.
                    name = unit_name or nil,
                    category = category.name,
                    -- Sequential integer keys, so json.lua encodes this as
                    -- a real JSON array. (A map keyed by unit id would hit
                    -- the numeric-keys-become-an-array trap instead -- see
                    -- GOTCHAS -- which is part of why this is one event per
                    -- unit rather than one big map per snapshot.)
                    report_ids = report_ids,
                })
                seen[category.slot] = length
            end
        end
    end
end

local function take_report_snapshot()
    for _, unit in ipairs(df.global.world.units.active) do
        flush_unit_reports(unit)
    end
end

-- Record every unit currently on the map as already-seen, writing nothing.
--
-- Run once when a session starts, so that from then on every unit already
-- has a baseline and any flush produces a real delta. Without it the first
-- periodic snapshot spends itself baselining and emits nothing, so no
-- attribution appears until the SECOND snapshot -- two in-game days in --
-- and anything that died in that window is unattributable.
--
-- If units.active isn't populated yet at world-load time this simply does
-- nothing and units get baselined lazily by the first snapshot, which is
-- the old behaviour: a weaker outcome, not a broken one.
local function baseline_all_units()
    for _, unit in ipairs(df.global.world.units.active) do
        flush_unit_reports(unit)
    end
end

-- Self-rescheduling. The generation guard is a GLOBAL on purpose: DFHack
-- reuses a script's environment across runs but re-executes the chunk, so
-- re-running fortress-logger would otherwise leave the previous run's
-- timer alive, firing into stale local state alongside the new one.
-- Bumping this on load retires the old timer at its next tick.
-- ============================================================
-- Save detection (dfhack.getSavePath + dfhack.filesystem.mtime)
-- ============================================================

-- Why this exists: a fort's real history is a TREE of saves, and the log is
-- append-only, so it records playthroughs that were later thrown away.
-- Reloading an older save is detectable after the fact (game time runs
-- backwards -- see _tag_branches in ingest.py), but QUITTING WITHOUT SAVING
-- is not: the log simply stops, exactly as it would after a normal save.
-- Distinguishing those needs a positive record of when saves happened.
--
-- There is no save event to hook. DFHack's state-change enum has nine
-- codes and none of them is a save, so a save can only be observed as a
-- side effect on disk.
--
-- Sources:
--   docs/dev/Lua API.rst:953 -- dfhack.getSavePath() "Returns the path to
--     the current save directory, or nil if no save loaded."
--   docs/dev/Lua API.rst:3304 -- dfhack.filesystem.mtime(path) "Returns the
--     modification time (in seconds) of the file or directory specified by
--     path, or -1 if path does not exist."
--   docs/dev/Lua API.rst:3310 -- dfhack.filesystem.listdir(path) "Lists
--     files/directories in a directory. Returns {} if path does not exist."
--     Returns base names only, hence the manual join below.
--
-- The directory's own mtime is not enough on its own: rewriting a file in
-- place doesn't necessarily bump the mtime of the folder containing it. So
-- take the newest timestamp across the folder AND its immediate entries.
local function save_stamp(path)
    local newest = dfhack.filesystem.mtime(path) or -1
    for _, entry in ipairs(dfhack.filesystem.listdir(path) or {}) do
        local stamp = dfhack.filesystem.mtime(path .. '/' .. entry)
        if stamp and stamp > newest then
            newest = stamp
        end
    end
    return newest
end

-- Emits `world_saved` when the save folder has changed since last checked.
-- The first call after a session starts only records a baseline: the folder
-- already carries the timestamp of the save this session was LOADED from,
-- which is not a save this session made.
--
-- getSavePath() is re-read every time rather than cached, so that a
-- save-as -- which writes a different folder entirely, leaving the old
-- one's mtime untouched -- still registers, as a changed path.
function check_world_saved(reason)
    local path = dfhack.getSavePath() or save_watch.path
    if not path then
        return
    end

    local ok, stamp = pcall(save_stamp, path)
    if not ok or not stamp or stamp < 0 then
        return  -- unreadable folder; never let save-watching break capture
    end

    if save_watch.stamp == nil then
        save_watch.path, save_watch.stamp = path, stamp
        return
    end

    if path ~= save_watch.path or stamp > save_watch.stamp then
        write_event('world_saved', {
            -- Basename only: the full path is machine-specific noise, and
            -- the folder name is the part that identifies a save-as.
            save_folder = path:match('([^/\\]+)[/\\]*$') or path,
            reason = reason,
        })
        save_watch.path, save_watch.stamp = path, stamp
    end
end

local function schedule_report_snapshot(generation)
    dfhack.timeout(REPORT_SNAPSHOT_TICKS, 'ticks', function()
        if fortress_logger_snapshot_generation ~= generation then
            return
        end
        take_report_snapshot()
        -- Rides the existing once-per-in-game-day timer rather than adding
        -- one: a save is not a thing that needs sub-day resolution, and the
        -- unload path catches the final save exactly.
        check_world_saved('periodic')
        -- Same timer again, for the artifact-scene retry (phase 11).
        --
        -- pcall, unlike its two neighbours, because this one walks DF
        -- structures that have already surprised us twice -- and a raise
        -- here would kill the timer loop itself, taking combat attribution
        -- and save-watching down with it. A scene is worth less than the
        -- capture it would silence: this is the `fortress_entity` lesson,
        -- where one bad field lookup in metadata stopped the logger writing
        -- anything for a day of play.
        --
        -- Timed against the frame budget. dfhack.getTickCount() returns ms
        -- (docs/dev/Lua API.rst:957) and is the same instrument
        -- probe-report-units used to bench the snapshot at 5.17 ms/day.
        --
        -- Threshold-printed, not always-printed: this fires once per in-game
        -- day forever, and a line every 12 seconds of real time would be
        -- scrollback noise that trains you to ignore the console -- which is
        -- where the sweep's `pcall` failure would appear.
        --
        -- Expect one slow sweep and then near-zero. The FIRST sweep of a
        -- session resolves every scene it can reach (44 on the first real
        -- run) and every sweep after it skips them, so first-sweep and
        -- steady-state are different measurements and only the second is
        -- what you live with.
        local started = dfhack.getTickCount()
        local art_ok, artifacts, scenes = pcall(sweep_artifact_images)
        -- The cemetery census (phase 13), on this same timer and behind its
        -- own pcall for the same reason -- a raise in either must not take
        -- down the other, nor the combat attribution and save-watching that
        -- share this loop.
        local slab_ok, slabs, memorials = pcall(sweep_memorial_slabs)
        -- Phase 16, both behind their own pcall for the same reason: a raise
        -- in one census must not take down the others, nor the combat
        -- attribution and save-watching that share this loop.
        --
        -- The terrain survey is once per session and returns 0 without
        -- writing anything once done, so calling it every day costs one
        -- boolean test. It is NOT run at session start: a world being loaded
        -- and its map being populated are different moments, and a survey
        -- that runs too early would write an empty answer the
        -- once-per-session guard then makes permanent.
        local terrain_ok, regions = true, 0
        if not terrain_surveyed then
            terrain_ok, regions = pcall(survey_terrain)
        end
        local census_ok, censused = pcall(take_citizen_census)
        local elapsed = dfhack.getTickCount() - started

        -- Each failure is reported on its own and then zeroed, so one broken
        -- sweep cannot suppress the other's numbers or feed an error STRING
        -- into the %d below. (The previous shape chained these as
        -- if/elseif, which silently skipped the timing line whenever the
        -- sweep failed -- fine with one sweep, wrong with two.)
        if not art_ok then
            -- `artifacts` holds the error message when pcall failed.
            dfhack.printerr('fortress-logger: artifact image sweep failed: '
                            .. tostring(artifacts))
            artifacts, scenes = 0, 0
        end
        if not slab_ok then
            dfhack.printerr('fortress-logger: memorial slab sweep failed: '
                            .. tostring(slabs))
            slabs, memorials = 0, 0
        end
        if not terrain_ok then
            dfhack.printerr('fortress-logger: terrain survey failed: '
                            .. tostring(regions))
            regions = 0
        end
        if not census_ok then
            dfhack.printerr('fortress-logger: citizen census failed: '
                            .. tostring(censused))
            censused = 0
        end

        if not sweep_reported then
            -- One line per session, whatever the numbers. This is the FIRST
            -- sweep, i.e. the worst case -- it reads every scene it can
            -- reach and examines every slab, and later sweeps skip them.
            sweep_reported = true
            dfhack.println(('fortress-logger: first sweep %d ms (%d artifacts, '
                            .. '%d scenes read; %d slabs, %d memorials logged; '
                            .. '%d regions surveyed, %d citizens censused)')
                           :format(elapsed, artifacts or 0, scenes or 0,
                                   slabs or 0, memorials or 0,
                                   regions or 0, censused or 0))
        elseif elapsed > SWEEP_SLOW_MS then
            dfhack.printerr(('fortress-logger: daily sweep took %d ms '
                             .. '(frame budget is ~10)'):format(elapsed))
        end
        schedule_report_snapshot(generation)
    end)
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

-- The body at the moment of death -- an autopsy, not a verdict.
--
-- Why this exists: `unit.counters.death_cause` is -1 for 586 of 614 real
-- logged deaths, and that is NOT missing data. DF only sets a cause code
-- for *special* deaths (drowning, collision, cave-in, old age, thirst).
-- Dying of weapon wounds is the default and gets no code at all --
-- DFHack's own deathcause.lua renders -1 as literally "died", treating it
-- as an expected outcome rather than an error. So asking DF for the cause
-- can never explain the majority of deaths; the body has to be read
-- instead.
--
-- Chosen over the richer history-event route (history_event_hist_figure_
-- diedst, which carries slayer AND the weapon item) because that only
-- exists for HISTORICAL FIGURES. The causeless deaths here are
-- overwhelmingly animals and olm men -- 337 olm men alone -- which are not
-- histfigs. A body has wounds regardless of whether the world remembers
-- the creature. The histfig event is still worth adding later, as an
-- enrichment for dwarves, not as the primary source.
--
-- Everything below is pre-death state, so it is already settled by the
-- time onUnitDeath fires -- unlike death_cause, which demonstrably is not
-- always populated yet. Facts only: no thresholds are invented here, and
-- the classification lives in analysis/schema.py where it can be revised
-- against logs already on disk.
--
-- Sources (df.unit.xml unless noted):
--   :2815  unit.body.wounds -- stl-vector<unit_wound*>
--   :2835-2836  unit.body.blood_max / blood_count
--   :2820  unit.body.body_plan -> caste_body_info (df.creature.xml:491),
--          whose .body_parts[] are body_part_raw (df.creature.xml:399)
--          with a `name_singular` vector -- same [0].value shape as
--          creature_raw.name used by race_name_of() above.
--   :2090  unit_wound -- id, parts (unit_wound_layerst, :1973, carrying
--          body_part_id), age, attacker_unit_id, attacker_hist_figure_id,
--          flags, syndrome_id
--   :2081  unit_wound_flag -- severed_part/popped_out/stuck_weapon/
--          diagnosed/sutured/infection
--   :2954  counters2.stored_fat, whose own comment reads "hunger leads to
--          death only when 0" -- the one starvation signal with a
--          documented threshold, which is why it is the only one used.
local function body_part_name(unit, body_part_id)
    if not body_part_id or body_part_id < 0 then
        return nil
    end
    local body_plan = unit.body.body_plan
    if not body_plan then
        return nil
    end
    local part = body_plan.body_parts[body_part_id]
    if not part or #part.name_singular == 0 then
        return nil
    end
    return part.name_singular[0].value
end

local function autopsy_of(unit)
    local autopsy = {}

    -- Blood is logged as both numbers rather than a ratio: DF's own BLEED
    -- death_type exists and does get set (4 real cases), so second-guessing
    -- it with a made-up "below X% means bled out" threshold would invent a
    -- verdict DF declined to give. Python can compute the ratio if it ever
    -- earns one.
    autopsy.blood_count = unit.body.blood_count
    autopsy.blood_max = unit.body.blood_max
    autopsy.infection_level = unit.body.infection_level

    autopsy.stored_fat = unit.counters2.stored_fat
    autopsy.hunger_timer = unit.counters2.hunger_timer
    autopsy.thirst_timer = unit.counters2.thirst_timer

    -- What the body SHOWS, as opposed to what wounded it.
    --
    -- Phase 10. `unit.body.wounds` is empty by the time this runs -- proved
    -- on a real playtest, where two troglodytes with shattered skulls both
    -- reported wound_count 0 while blood read 4774 of 5880 on the same
    -- record. `manageUnitDeathEvent` fires when a unit stops being ACTIVE,
    -- not at the instant of death, so DF's cleanup has already freed the
    -- wound objects. Blood survives because it is a plain int on the body;
    -- `wounds` is a list of allocated records and is not.
    --
    -- `components.body_part_status` (df.unit.xml:2792) survives for the
    -- same reason blood does: a fixed-size vector of flags describing the
    -- body's state rather than a list of event records, indexed by the same
    -- body-part ids body_part_name() already resolves. A corpse still shows
    -- its missing parts, so DF has no reason to zero it.
    --
    -- Flags only, no severity verdict -- ranking them is Python's job and
    -- stays revisable without replaying a fort. Cumulative by nature: a
    -- veteran's old missing finger is indistinguishable from a fresh wound,
    -- which is why nothing here claims to describe the killing blow.
    -- Sources: body_part_status bitfield df.unit.xml:1854 (missing,
    -- organ_loss, organ_damage, muscle_loss, muscle_damage, bone_loss,
    -- bone_damage, skin_damage, motor_nerve_severed, sensory_nerve_severed,
    -- spilled_guts, has_splint/has_bandage/has_plaster_cast).
    local damaged = {}
    local status = unit.body.components.body_part_status
    for index = 0, #status - 1 do
        local flags = status[index]
        local set = {}
        -- Bruising happens in every sparring session. Listing it would bury
        -- the real damage, so the minor flags are read and dropped here
        -- rather than logged and filtered later -- the one place in this
        -- script that filters, and only because the alternative is a
        -- payload where every soldier looks mortally wounded.
        for _, name in ipairs({'missing', 'bone_loss', 'organ_loss',
                               'spilled_guts', 'bone_damage', 'organ_damage',
                               'muscle_loss', 'motor_nerve_severed',
                               'sensory_nerve_severed'}) do
            if flags[name] then
                table.insert(set, name)
            end
        end
        if #set > 0 then
            table.insert(damaged, {
                part = body_part_name(unit, index) or index,
                flags = set,
            })
        end
    end
    if #damaged > 0 then
        autopsy.damaged_parts = damaged
    end

    -- Kept deliberately even though it is always 0 at death: if a DF update
    -- ever populates it, that is something to find out rather than have
    -- silently start working. Everything below only runs in that case.
    local wounds = unit.body.wounds
    autopsy.wound_count = #wounds
    if #wounds == 0 then
        return autopsy
    end

    -- `age` counts up from when the wound was inflicted, so the SMALLEST
    -- age is the most recent -- i.e. the killing blow, for anything that
    -- died fighting. Ties keep the first seen, which is arbitrary but
    -- stable; a unit taking two wounds on the same tick has no meaningful
    -- "last" one anyway.
    local newest, severed, infected = nil, 0, false
    for _, wound in ipairs(wounds) do
        if wound.flags.severed_part then
            severed = severed + 1
        end
        if wound.flags.infection then
            infected = true
        end
        if not newest or wound.age < newest.age then
            newest = wound
        end
    end

    autopsy.severed_parts = severed
    autopsy.infection = infected

    if newest then
        local part_id = nil
        if #newest.parts > 0 then
            part_id = newest.parts[0].body_part_id
        end
        autopsy.last_wound = {
            age = newest.age,
            attacker_unit_id = (newest.attacker_unit_id ~= -1)
                and newest.attacker_unit_id or nil,
            attacker_hf_id = (newest.attacker_hist_figure_id ~= -1)
                and newest.attacker_hist_figure_id or nil,
            body_part = body_part_name(unit, part_id),
            severed_part = newest.flags.severed_part,
            stuck_weapon = newest.flags.stuck_weapon,
            infection = newest.flags.infection,
            -- Links the wound to a syndrome (forgotten beast extract, a
            -- poison). The syndrome itself is not resolved here -- that is
            -- the eventful.onSyndrome hook's job if it ever lands.
            syndrome_id = (newest.syndrome_id ~= -1)
                and newest.syndrome_id or nil,
        }
    end

    return autopsy
end

eventful.onUnitDeath.fortress_logger = function(unit_id)
    local unit = df.unit.find(unit_id)
    if not unit then
        return
    end

    -- Flush this unit's combat log BEFORE anything else, while it is still
    -- reachable. The periodic snapshot only walks world.units.active, so a
    -- unit that dies and leaves the map between snapshots would take its
    -- unwritten tail with it -- and those are exactly the units in the
    -- fights worth attributing. Costs one unit's worth of work, not the
    -- whole map's, so it is effectively free.
    --
    -- Note the probe measured zero snapshot misses, but only over sparring,
    -- where nothing dies. That made the measurement necessary but not
    -- sufficient, so this is deliberate insurance against the case the
    -- probe could not exercise rather than a response to an observed loss.
    --
    -- include_history=true because a unit can die before it was ever
    -- baselined -- an invader that arrives and is killed between two
    -- snapshots. Baselining it here would record a length nobody reads
    -- again and silently discard everything it did. See flush_unit_reports.
    flush_unit_reports(unit, true)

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

    local killer_unit_id = nil
    local killer_race = nil
    local death_year = nil
    local incident = df.incident.find(unit.counters.death_id)
    if incident then
        death_year = incident.event_year

        -- SECOND copy of the cause, on the incident record
        -- (df.incident.xml:138 -- `<enum type-name='death_type'
        -- name='death_cause' original-name='kill_cause'/>`). This incident
        -- was already being fetched for event_year and criminal; the field
        -- was simply never read. Used only as a fallback, since the unit's
        -- own counter is what DFHack's deathcause.lua trusts first.
        -- Whether it is ever populated when the unit counter is not is
        -- genuinely unknown -- it costs one field read to find out, and
        -- `cause_source` below records which one answered.
        if (cause_id == nil or cause_id == -1)
            and incident.death_cause ~= nil and incident.death_cause ~= -1 then
            cause_id = incident.death_cause
        end

        if incident.criminal and incident.criminal ~= -1 then
            killer_unit_id = incident.criminal
            local killer = df.unit.find(killer_unit_id)
            if killer then
                killer_race = killer.race
            end
        end
    end

    -- nil, NOT the string 'unknown'.
    --
    -- The old code turned -1 into 'unknown', which claims ignorance where
    -- DF said "nothing special happened". It then became a single
    -- 586-tall "unknown" bar in the Bard's deaths-by-cause chart, burying
    -- the fact that 489 of those 614 deaths DO know their killer. `cause`
    -- is now absent when DF recorded none, and `cause_id` is kept as the
    -- raw -1 so a reader can tell "DF said no cause" apart from "this log
    -- predates the field".
    local cause_name = nil
    local cause_source = nil
    if cause_id and cause_id ~= -1 then
        cause_name = df.death_type[cause_id]
        cause_source = (cause_id == unit.counters.death_cause)
            and 'unit_counter' or 'incident'
    end

    write_event('unit_death', {
        unit_id = unit_id,
        -- The id the WORLD knows this creature by, as opposed to the id this
        -- map does. Source: df.unit.xml:3002 -- `hist_figure_id`, an int32_t
        -- with ref-target='historical_figure', declared at top level inside
        -- struct-type 'unit' (opened at :2607), not nested in a compound.
        --
        -- Logged because a memorial slab records a historical figure, never a
        -- unit: item_slabst.topic is a historical_figure ref. Without this,
        -- a tombstone and the death it commemorates have no shared key and
        -- the fort's graves can never be joined to the survival table.
        --
        -- **This cannot be backfilled.** Resolving a unit to its histfig
        -- needs the running game, and a unit id in a finished log is just an
        -- integer -- so every dwarf who dies before this field exists is
        -- permanently unjoinable. Same class of loss as `race` before
        -- `race_name` (GOTCHAS), except no later dump can rescue it.
        --
        -- nil rather than -1 when the world does not remember the creature,
        -- which is most animals -- matching killer_unit_id and last_wound's
        -- attacker ids above. Writing the sentinel would be worse than
        -- useless here: a join key of -1 would match every anonymous animal
        -- to every other one. `logger_version >= 12` is what distinguishes
        -- "not a historical figure" from "this log predates the field".
        hist_figure_id = (unit.hist_figure_id ~= -1)
            and unit.hist_figure_id or nil,
        name = dfhack.units.getReadableName(unit),
        race = unit.race,
        race_name = race_name_of(unit.race),
        caste = unit.caste,
        civ_id = unit.civ_id,
        birth_year = unit.birth_year,
        death_year = death_year,
        cause_id = cause_id,
        cause = cause_name,
        cause_source = cause_source,
        killer_unit_id = killer_unit_id,
        killer_race = killer_race,
        killer_race_name = race_name_of(killer_race),
        -- DF creates no death incident for butchery, and there is no
        -- slaughter announcement anywhere in the 357-entry announcement_type
        -- enum (checked) -- so a butchered animal has no cause, no killer
        -- and no report, and is indistinguishable from a mystery. This flag
        -- is the only signal available. Note it is BUTCHERABLE, "marked for
        -- slaughter" (df.unit.xml:1389) -- it means marked, not butchered,
        -- so it is a strong hint rather than proof and Python treats it as
        -- one (see schema.classify_death).
        marked_for_slaughter = unit.flags2.slaughter,
        -- HAS_BEEN_KILLED, "killed by kill function (slightly different
        -- from dead, not necessarily violent death)" (df.unit.xml:1375).
        -- Logged to find out empirically whether it separates butchery from
        -- death by wounds; nothing depends on it yet.
        was_killed = unit.flags2.killed,
        autopsy = autopsy_of(unit),
        -- Same reasoning as unit_arrival: lets the analysis layer separate
        -- "a dwarf died" from "a vulture died", which matters a lot for
        -- survival curves (see analysis/ingest.py build_survival_table).
        is_citizen = dfhack.units.isCitizen(unit),
        is_animal = dfhack.units.isAnimal(unit),
    })

    check_population_change()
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

-- The decorations DF composes its flavour prose FROM.
--
-- "This object menaces with spikes of steel. It is encircled with bands of
-- rope reed cloth." is generated on demand into a UI scratch buffer
-- (main_interface.view_sheets) when the player opens the item sheet -- which
-- is why DFHack's own markdown.lua has to fake three mouse clicks to read
-- it, and why it cannot be captured from an event hook without hijacking the
-- player's screen. But the FACTS behind it are a plain field:
-- item_constructed.improvements (df.item.xml:1462, a
-- stl-vector<itemimprovement*> declared on item_constructed, original-name
-- `improvement`). Each entry maps to roughly one clause of that prose, so
-- logging them structurally lets Python compose the sentence -- and lets the
-- phrasing be revised later without replaying the fort. That is the same
-- dumb-Lua/smart-Python split the rest of this script follows.
--
-- Fields read off the BASE class itemimprovement (df.item.xml:218-225), so
-- they are valid for every subtype: mat_type/mat_index, maker
-- (original-name artist_hfid), quality, and the getType() vmethod returning
-- the improvement_type enum (df.d_basics.xml:3869 -- ART_IMAGE, COVERED,
-- RINGS_HANGING, BANDS, SPIKES, ITEMSPECIFIC, THREAD, CLOTH, SEWN_IMAGE,
-- PAGES, ILLUSTRATION, INSTRUMENT_PIECE, WRITING, IMAGE_SET, COLORATION).
-- Subtype-specific fields are read only behind an is_instance check, since
-- reading a field a class does not declare RAISES in DFHack Lua rather than
-- returning nil.
--
-- That last point is also a bug fix: the previous version of this handler
-- guarded with `if item.improvements then`, which cannot be false -- for a
-- non-item_constructed artifact it raises "Cannot read field". Guarded with
-- df.item_constructed:is_instance(item) now, matching exportlegends.lua.
local function improvements_of(item)
    if not df.item_constructed:is_instance(item) then
        return nil
    end

    local improvements = {}
    for _, imp in ipairs(item.improvements) do
        local imp_type = imp:getType()
        local entry = {
            type = df.improvement_type[imp_type] or imp_type,
            quality = df.item_quality[imp.quality],
        }

        -- -1 is DF's "no material", same convention as elsewhere in this file.
        if imp.mat_type ~= -1 then
            local matinfo = dfhack.matinfo.decode(imp.mat_type, imp.mat_index)
            if matinfo then
                entry.material = matinfo:toString()
            end
        end
        if imp.maker ~= -1 then
            entry.maker_hf_id = imp.maker
        end

        -- itemimprovement_itemspecificst declares its own `type` field
        -- (df.item.xml:284-286, enum itemimprovement_specific_type,
        -- df.d_basics.xml:3888 -- HANDLE/ROLLERS/TRACTION_BENCH_*). Note it
        -- shadows nothing: the base class exposes getType() as a vmethod,
        -- not a field, so `imp.type` exists on this subtype ALONE.
        if df.itemimprovement_itemspecificst:is_instance(imp) then
            entry.specific_type = df.itemimprovement_specific_type[imp.type]
        end

        -- written_content ids, not the text -- resolving them to titles is a
        -- separate lookup this handler deliberately doesn't do (see the
        -- scope note on history events below; same reasoning). exportlegends
        -- .lua reads .contents off these two subtypes the same way.
        if df.itemimprovement_writingst:is_instance(imp)
            or df.itemimprovement_pagesst:is_instance(imp) then
            local contents = {}
            for _, content_id in ipairs(imp.contents) do
                table.insert(contents, content_id)
            end
            if #contents > 0 then
                entry.written_content_ids = contents
            end
        end

        table.insert(improvements, entry)
    end

    if #improvements == 0 then
        return nil
    end
    return improvements
end

-- Prose DF has ALREADY written and stored, for the three item classes that
-- carry it as a plain string field rather than generating it on demand:
--   item_statuest.description  (df.item.xml:1539, original-name art_string)
--   item_slabst.description    (df.item.xml:1546, original-name memorial --
--                               the engraved text, e.g. a death memorial)
--   item_figurinest.description (df.item.xml:1612, original-name art_string)
-- No UI, no generation, no assembly: it is sitting on the struct. Checked by
-- class rather than by pcall so this documents exactly which three have it
-- -- if a DF update adds a fourth, this silently skips it instead of
-- silently succeeding on something unverified.
local function art_description_of(item)
    if df.item_statuest:is_instance(item)
        or df.item_slabst:is_instance(item)
        or df.item_figurinest:is_instance(item) then
        local description = item.description
        if description and description ~= '' then
            return description
        end
    end
    return nil
end

-- ------------------------------------------------------------
-- The engraved scene (phase 11)
-- ------------------------------------------------------------
--
-- Resolve one ART_IMAGE improvement's ids to the art_image DF holds them in.
--
-- RESTORED TRAVERSAL. Phase 10 replaced this with `df.art_image.find(id,
-- subid)`, reasoning that one call whose correctness is df-structures'
-- problem beats three assumptions of ours. Measured head to head over the
-- same 54 improvements on one fort: **`find` resolved 0, this resolved 39**.
-- The giveaway was in the data -- `image.id` only ever took the values 0-3
-- across 133 artifacts while `subid` ran to 499, which is a chunk id plus a
-- member index, exactly as the fields' own original-name attributes say
-- (`art_image_chunk_id` / `art_image_chunk_member`). A field named `id` next
-- to one named `subid` is not necessarily a composite key. See GOTCHAS.
--
-- Written to mirror probe-artifact-image.lua's `lookup_new` step for step,
-- deliberately: a diagnostic that re-spells the call it is diagnosing tests
-- the spelling rather than the code, which already cost this project one
-- invented bug (`getName raised`, which was the probe's own argument order).
--
-- Each hop returns its own reason, because the failures mean different
-- things and only one of them is a fault:
--   no_image_id      DF has no image here. -1 is a sentinel, not an error --
--                    five improvements on one fort read -1 long after
--                    creation. Phase 10 logged this as `lookup_raised`,
--                    which blamed the accessor for the absence of an input.
--   chunk_not_loaded the normal state. Chunks live in art_image_*.dat and
--                    DF loads them when it needs them; residency decays
--                    within a day. Not a fault -- the reason the retry
--                    below exists.
--   no_chunk_member  the chunk is loaded and does not hold that index.
--   lookup_raised    something genuinely unexpected.
local function find_art_image(image_id, image_subid)
    if image_id < 0 or image_subid < 0 then
        return nil, 'no_image_id'
    end
    local ok, image, reason = pcall(function()
        local chunk = df.art_image_chunk.find(image_id)
        if not chunk then return nil, 'chunk_not_loaded' end
        local member = chunk.images[image_subid]
        if not member then return nil, 'no_chunk_member' end
        -- art_image_chunk.images[i] is an art_image_chunk_memberst wrapper
        -- with exactly one field, NOT the art_image itself.
        return member.art_image, nil
    end)
    if not ok then
        return nil, 'lookup_raised'
    end
    if not image then
        return nil, reason or 'not_found'
    end
    return image, nil
end

-- getName is a vmethod taking a pre-allocated native string by reference,
-- not a Lua string -- the calling convention comes from DFHack/scripts/
-- feature.lua. Elements take (str, definite, full_desc, do_markup);
-- PROPERTIES take the art_image as their second argument and elements do
-- not. Getting that backwards is what made the probe report `getName
-- raised` on every scene while the logger was fine.
local function render_art_name(obj, ...)
    local args = {...}
    return dfhack.with_temp_object(df.new('string'), function(str)
        obj:getName(str, table.unpack(args))
        return str.value
    end)
end

-- ============================================================
-- What the engraving commemorates (phase 15)
-- ============================================================
--
-- An art image can link a history_event, and until now only the cheap
-- base-class fields were logged: the type name and the year. That yields
-- "It commemorates a death in the year 100" -- true, and silent about
-- whose death.
--
-- WHY THIS IS NOT ABOUT NAMING PEOPLE. The obvious pitch is that resolving
-- the event lets the line name the participants. Measured on the real fort,
-- that pitch is wrong: the art image's own `elements` ALREADY name them --
-- ['Geshud Relicecru', 'Tulon Lancedorgans'] for that very death. What the
-- event adds is three things the elements genuinely cannot:
--
--   1. ROLES. The elements are an unordered cast list; nothing in them says
--      who killed whom. Note what this changes -- `_fmt_artifact_image`
--      joins elements and properties with an em-dash precisely BECAUSE
--      properties relate elements by index and this project refuses to
--      guess which acts on which. victim_hf/slayer_hf is the first thing
--      that can stop guessing and know, for one event type.
--   2. IDS. Elements are display strings. The cemetery stores topic_hf_id.
--      An exact join between the museum and the cemetery needs the id.
--   3. THE SITE NAME. The one case the elements say nothing useful about:
--      all three CREATED_SITE scenes on the real fort read ['the dwarves'].
--
-- WHY ONE VOCABULARY RATHER THAN FIVE SHAPES. Five subtypes with five
-- bespoke payloads would mean five renderers in Python and a Python change
-- every time a sixth turns up. Each subtype is instead mapped onto a small
-- shared vocabulary -- subject / actor / object / site / entity -- so
-- Python has ONE renderer and a new subtype is a Lua-side addition only.
-- Both the id and the resolved name are written, mirroring the slab
-- payload's topic_hf_id + topic_name: the name is what makes it readable,
-- the id is what makes it joinable.
--
-- Sources, all read from df-structures at the commit DFHack 53.15-r2 pins:
--   history_event_hist_figure_diedst          df.history_event.xml:742
--   history_event_created_sitest              :482
--   history_event_artifact_createdst          :1139
--   history_event_masterpiece_created_itemst  :1316
--     (inherits history_event_masterpiece_createdst :1302 -- maker,
--      maker_entity, site live on the PARENT, not the child)
--   history_event_add_hf_entity_linkst        :830
--   world_site         df.site.xml:306, key-field id, instance-vector
--                      $global.world.world_data.sites; .name :309
--   historical_entity  df.entity.xml:1406, same shape; .name :1419
--
-- NO NEW DFHACK CALLS. Both resolvers are already proven in this file:
--   dfhack.units.getReadableName(hf)      Lua API.rst:1854 -- the same call
--     unit_arrival, unit_death and the slab sweep use.
--   dfhack.translation.translateName(nm)  Lua API.rst:1057 -- the same call
--     fortress_logger_common uses for the fort's own site and group names.

-- A historical figure's readable name, or nil.
--
-- pcall for the same reason the slab sweep pcalls it: a raise here should
-- cost one label, not the scene it sits on.
local function hf_name_of(hf_id)
    if not hf_id or hf_id == -1 then return nil end
    local hf = df.historical_figure.find(hf_id)
    if not hf then return nil end
    local ok, name = pcall(dfhack.units.getReadableName, hf)
    if ok and name and name ~= '' then return name end
    return nil
end

-- A world site's name. `translateName` on a language_name -- the same call
-- and the same `true` (English) argument fort_identity uses, so a
-- settlement here reads the way the fort's own name does in the envelope.
local function site_name_of(site_id)
    if not site_id or site_id == -1 then return nil end
    local site = df.world_site.find(site_id)
    if not site then return nil end
    local ok, name = pcall(dfhack.translation.translateName, site.name, true)
    if ok and name and name ~= '' then return name end
    return nil
end

local function entity_name_of(entity_id)
    if not entity_id or entity_id == -1 then return nil end
    local entity = df.historical_entity.find(entity_id)
    if not entity then return nil end
    local ok, name = pcall(dfhack.translation.translateName, entity.name, true)
    if ok and name and name ~= '' then return name end
    return nil
end

-- An artifact record's name, for ARTIFACT_CREATED. Distinct from the item
-- name the sweep already builds: this is the artifact the engraving is
-- ABOUT, which is generally not the artifact the engraving is ON.
-- df.item.xml:2425 -- artifact_record, key-field id, instance-vector
-- $global.world.artifacts.all (the same vector the sweep walks), .name :2433.
local function artifact_record_name(artifact_id)
    if not artifact_id or artifact_id == -1 then return nil end
    local record = df.artifact_record.find(artifact_id)
    if not record then return nil end
    local ok, name = pcall(dfhack.translation.translateName, record.name, true)
    if ok and name and name ~= '' then return name end
    return nil
end

-- One resolver per subtype, each returning the shared vocabulary. Keyed by
-- the df class rather than by the enum name, so a rename in the enum cannot
-- silently disable a resolver -- the class either exists or the file fails
-- loudly at load.
--
-- Every one of these reads fields that only exist on its own subtype, and
-- reading a field a DF class does not declare RAISES (the phase-8 lesson,
-- which cost 6 artifact_creation events and 0 artifact_image). Hence the
-- pcall in commemoration_into below: a raise costs this scene's enrichment,
-- never the sweep.
local COMMEMORATION_RESOLVERS = {
    {   -- Whose death, and at whose hands. The one subtype that states the
        -- roles outright, and the reason this phase exists.
        class = df.history_event_hist_figure_diedst,
        resolve = function(event)
            return {
                subject_hf = event.victim_hf,
                actor_hf = event.slayer_hf,
                -- A killer that is no historical figure -- a wild beast, an
                -- unnamed goblin -- has slayer_hf == -1 but still has a
                -- race. Logged separately so the renderer can say "slain by
                -- a dwarf" where it cannot say who.
                slayer_race = race_name_of(event.slayer_race),
                site_id = event.site,
            }
        end,
    },
    {   -- The founding of a settlement. The elements never name it.
        class = df.history_event_created_sitest,
        resolve = function(event)
            return {
                subject_hf = event.builder_hf,
                site_id = event.site,
                entity_id = event.civ,
            }
        end,
    },
    {   -- An artifact's making. `circumstance` and `reason` are richer
        -- still (WHY it was made) and deliberately out of scope: they are a
        -- second vocabulary of their own with one real scene to test on.
        class = df.history_event_artifact_createdst,
        resolve = function(event)
            return {
                subject_hf = event.creator_hfid,
                object_name = artifact_record_name(event.artifact_id),
                site_id = event.site,
                entity_id = event.entity,
            }
        end,
    },
    {   -- A masterwork. NOTE maker/maker_entity/site are declared on the
        -- PARENT class (history_event_masterpiece_createdst :1302), not on
        -- the _itemst child -- they are still reachable as plain fields
        -- because DFHack flattens inheritance, but the citation matters for
        -- anyone checking the xml.
        class = df.history_event_masterpiece_created_itemst,
        resolve = function(event)
            return {
                subject_hf = event.maker,
                site_id = event.site,
                entity_id = event.maker_entity,
            }
        end,
    },
    {   -- A figure joining a civ, or taking a position in one.
        class = df.history_event_add_hf_entity_linkst,
        resolve = function(event)
            return {
                subject_hf = event.histfig,
                actor_hf = event.appointer_hfid,
                entity_id = event.civ,
                link_type = df.histfig_entity_link_type[event.link_type],
            }
        end,
    },
}

-- Map whatever subtype this event is onto the shared vocabulary and write
-- it into `payload`. Writes nothing at all for a subtype with no resolver,
-- which is the common case -- 47 of 57 real scenes carry no event, and
-- plenty of the rest will be types nobody has mapped. Silence is correct
-- there: the existing event_type/event_year still render as they always did.
local function commemoration_into(payload, event)
    for _, entry in ipairs(COMMEMORATION_RESOLVERS) do
        if entry.class:is_instance(event) then
            local ok, fields = pcall(entry.resolve, event)
            if not ok or not fields then
                -- Deliberately quiet in the payload, loud in the console:
                -- an unreadable field is a bug worth seeing, but it must not
                -- cost the scene, which is already rendered by this point.
                dfhack.printerr(
                    'fortress-logger: commemoration resolve failed for '
                    .. tostring(payload.event_type) .. ': ' .. tostring(fields))
                return
            end
            -- nil rather than -1 throughout, so an absent participant is
            -- absent rather than a join key every unidentified event shares
            -- -- the same rule slab topic_hf_id follows.
            local subject_hf = fields.subject_hf
            if subject_hf == -1 then subject_hf = nil end
            local actor_hf = fields.actor_hf
            if actor_hf == -1 then actor_hf = nil end

            payload.event_subject_hf = subject_hf
            payload.event_subject_name = hf_name_of(subject_hf)
            payload.event_actor_hf = actor_hf
            payload.event_actor_name = hf_name_of(actor_hf)
            payload.event_object_name = fields.object_name
            -- The ids alongside the names, which the phase spec called for
            -- and the first implementation only did for historical figures.
            -- The first playtest showed why it matters: all four resolved
            -- events came back with event_site_name = 'Dangledmines', which
            -- is either true (they all happened at this site) or a resolver
            -- always returning the fort's own -- and with no id in the log
            -- there is no way to tell those apart. A name is for reading; an
            -- id is what makes a claim falsifiable.
            local site_id = fields.site_id
            if site_id == -1 then site_id = nil end
            local entity_id = fields.entity_id
            if entity_id == -1 then entity_id = nil end
            payload.event_site_id = site_id
            payload.event_entity_id = entity_id
            payload.event_site_name = site_name_of(site_id)
            payload.event_entity_name = entity_name_of(entity_id)
            payload.event_slayer_race = fields.slayer_race
            payload.event_link_type = fields.link_type
            return
        end
    end
end

-- One payload per ART_IMAGE improvement on the item -- never one payload
-- with a list of scenes.
--
-- The artifact's five improvements can resolve on five different days,
-- because chunk residency is per chunk and transient. A single event
-- carrying a `scenes` list would then have to either stop at the first
-- success (losing the rest), re-emit itself as more arrive (making the
-- reader merge partial records), or withhold everything until the last
-- sibling resolves (one stuck scene hiding four readable ones). Per-scene
-- events make the retry per-improvement instead: see plan.md phase 11.
--
-- `name` rides along because the account may have to introduce the artifact
-- itself. A scene read months later belongs on the artifact's line, and if
-- that line was written in an earlier session the reader has nothing but an
-- item_id to go on. getReadableDescription returns exactly the artifact's
-- name (and, for an artifact, nothing else -- see the note further down).
-- `skip(index)` lets the daily sweep decline an improvement it has already
-- read WITHOUT paying to resolve it. That is not a micro-optimisation: the
-- expensive part is rendering, which allocates a native string and calls a
-- vmethod per element, and without this the sweep would re-render every
-- scene of every artifact in the fort once per in-game day forever.
local function artifact_image_payloads(item, captured, skip)
    local payloads = {}
    if not df.item_constructed:is_instance(item) then
        return payloads
    end

    -- Lazy, and memoised, because the sweep calls this for EVERY artifact in
    -- the fort every in-game day and most of them have nothing left to read.
    -- getReadableDescription translates a language_name; read eagerly it
    -- charged that to all ~134 artifacts daily and forever, to build a string
    -- only ever used on a payload we actually emit. Hoisting it above the
    -- loop looked like the cheap thing to do and was the opposite -- the
    -- skip predicate exists precisely so a fully-read artifact costs nothing
    -- but its `is_instance` checks, and this walked straight past it.
    local name, name_read = nil, false
    local function artifact_name()
        if not name_read then
            name_read = true
            local ok, described = pcall(dfhack.items.getReadableDescription, item)
            if ok then
                name = described
            end
        end
        return name
    end

    for index, imp in ipairs(item.improvements) do
        if df.itemimprovement_art_imagest:is_instance(imp)
                and not (skip and skip(index)) then
            -- df.item.xml:258-265 nests the ids one level deeper than they
            -- look: itemimprovement_art_imagest declares <compound
            -- name='image'> holding id/subid, and the base itemimprovement
            -- class declares no `id` at all. So imp.image.id, never imp.id
            -- -- and reading a field a DF class doesn't declare RAISES.
            local image_id = imp.image.id
            local image_subid = imp.image.subid
            local payload = {
                item_id = item.id,
                -- The improvement's position as ipairs yields it. Whether
                -- DFHack numbers a df vector from 0 or 1 here is not
                -- checkable without the game and does not matter: what the
                -- retry needs is that the SAME improvement gets the same
                -- number on a later day, which holds because improvements
                -- are appended and never reordered. Treat it as an opaque
                -- key, not as an offset into anything.
                improvement = index,
                captured = captured,
                name = artifact_name(),
                image_id = image_id,
                image_subid = image_subid,
            }

            local art_image, reason = find_art_image(image_id, image_subid)
            if not art_image then
                payload.resolved = false
                payload.unresolved_reason = reason
            else
                -- Behind pcall so a raise costs this scene's text rather
                -- than the rest of the handler. An error partway through
                -- aborts what follows while leaving what came before
                -- written, which is how phase 8 produced 6 artifact_creation
                -- events and 0 artifact_image with nothing looking wrong.
                local rendered, err = pcall(function()
                    local elements = {}
                    for _, element in ipairs(art_image.elements) do
                        table.insert(elements,
                                     render_art_name(element, true, true, false))
                    end

                    local properties = {}
                    for _, property in ipairs(art_image.properties) do
                        table.insert(properties,
                                     render_art_name(property, art_image, true, false))
                    end

                    payload.elements = elements
                    payload.properties = properties
                    payload.artist_hf_id = art_image.artist
                    payload.image_year = art_image.year
                    payload.quality = df.item_quality[art_image.quality]

                    if art_image.event and art_image.event ~= -1 then
                        local event = df.history_event.find(art_image.event)
                        if event then
                            payload.event_type =
                                df.history_event_type[event:getType()]
                            payload.event_year = event.year
                            -- Phase 15. Additive: the two fields above keep
                            -- their names and meanings, so every row ever
                            -- written still reads the same.
                            commemoration_into(payload, event)
                        end
                    end
                    return true
                end)

                if rendered then
                    payload.resolved = true
                else
                    payload.resolved = false
                    payload.unresolved_reason = 'render_raised'
                    payload.error = tostring(err)
                end
            end

            table.insert(payloads, payload)
        end
    end
    return payloads
end

-- The retry. Walks every artifact in the world once per in-game day and
-- re-attempts any scene this session has not yet read.
--
-- Two conditions decay in OPPOSITE directions, and a read has to land where
-- both hold:
--                        at onItemCreated   shortly after   days later
--   improvement ids            -1             populated      populated
--   chunk resident            yes            probably       only if DF
--                                                           touches it again
--
-- The width of that overlap is unknown, so a retry beats any guessed delay:
-- it needs no tuning and converts a narrow window into "eventually, whenever
-- DF next opens that chunk" -- which was observed happening naturally every
-- time a mood completed. It also reaches the ~100 artifacts that predate the
-- logger or arrived by trade, which onItemCreated never sees at all.
--
-- Writes ONLY on success. The creation handler already wrote one record per
-- improvement whatever the outcome, so "this artifact has an engraving we
-- could not read" is on record; repeating that daily for every artifact in
-- the fort would be a few hundred events per sitting saying nothing new.
-- Returns (artifacts walked, scenes written), so the timing line can say
-- what the milliseconds bought rather than reporting a bare number.
function sweep_artifact_images()
    local walked, written = 0, 0
    for _, record in ipairs(df.global.world.artifacts.all) do
        local item = record.item
        if item then
            walked = walked + 1
            local seen = artifact_image_seen[item.id]
            local payloads = artifact_image_payloads(
                item, 'deferred',
                function(index) return seen ~= nil and seen[index] end)
            for _, payload in ipairs(payloads) do
                if payload.resolved then
                    write_event('artifact_image', payload)
                    written = written + 1
                    seen = seen or {}
                    seen[payload.improvement] = true
                    artifact_image_seen[item.id] = seen
                end
            end
        end
    end
    return walked, written
end

-- ============================================================
-- The cemetery (phase 13) -- erected memorial slabs
-- ============================================================
--
-- A memorial slab is the fort's own record of a death, written in stone by
-- the dwarves rather than by this logger. Capturing it is what lets the
-- Bard show which of the dead are remembered -- and joining a tombstone to
-- the death it commemorates is what `hist_figure_id` on unit_death (phase
-- 12) exists for.
--
-- WHY THE BUILDING VECTOR AND NOT THE ITEM VECTOR. `world.items.other.SLAB`
-- (df.item.xml:2341) is every slab in the fort, including ones sitting in a
-- stockpile or in a hauler's arms. Only an ERECTED slab is a grave, and
-- `world.buildings.other.SLAB` (df.building.xml:2700) is exactly the erected
-- ones -- with one catch below.
--
-- WHY `flags.exists` IS STILL NEEDED. The building vector also holds slabs
-- that have merely been ORDERED: `building_flags.exists`
-- (df.building.xml:287) has original-name `DONEFIRSTBUILD` and the comment
-- "actually built, not just ordered". Choosing the building vector rules out
-- the stockpile; this flag rules out "a slab placement is queued here".
--
-- WHY THE TEXT IS NOT ON THE BUILDING. `building_slabst`
-- (df.building.xml:1524) carries nothing but an unused flag. The engraving
-- lives on the contained ITEM: building -> contained_items[j] -> .item ->
-- item_slabst (df.item.xml:1548-1552), whose `description` (original-name
-- `memorial`) is the text DF already wrote.
--
-- `contained_items` holds `buildingitemst` (df.building.xml:1093-1096), a
-- WRAPPER with `.item` and `.use_mode` -- not the item itself. Same shape as
-- art_image_chunk.images[i].art_image, which this project got wrong once.
--
-- WHY onItemCreated IS NO HELP. Engraving and erecting are different
-- moments, and only the second makes a grave. A once-per-in-game-day sweep
-- is the only route, and it costs nothing: the artifact sweep on this same
-- timer walks 135 artifacts in under 1 ms, and a fort has tens of slabs.
--
-- Also note `art_description_of` above reads this very field, but only from
-- onItemCreated behind `item.flags.artifact` -- and ordinary memorial slabs
-- are not artifacts. That path has therefore never once fired on a real
-- tombstone, which is why nothing in this project has ever seen what
-- `item_slabst.description` actually contains.

-- The slab item installed in this slab building, plus how it is held.
--
-- Type-checked with is_instance rather than filtered on `use_mode == PERM`:
-- the permanent role is what a built slab's item ought to have, but guessing
-- wrong there silently yields an empty cemetery, while the type check cannot
-- exclude a real slab. `use_mode` is logged instead so the real value can be
-- read off the data rather than assumed.
local function slab_item_of(building)
    for _, contained in ipairs(building.contained_items) do
        local item = contained.item
        if item and df.item_slabst:is_instance(item) then
            return item, df.building_item_role_type[contained.use_mode]
        end
    end
    return nil, nil
end

-- Everything the stone says, plus who it says it about.
--
-- The historical figure is resolved to a NAME here, in Lua, not left as an
-- id: an id is meaningless without the world that produced it, and Python
-- only ever sees the JSONL (the same lesson `race_name` taught -- GOTCHAS).
-- A grave whose join fails still reads correctly because of this.
--
-- Sources (df.history_figure.xml:1021, historical_figure, instance-vector
-- $global.world.history.figures, key-field id -- so df.historical_figure
-- .find works): .race :1025, .born_year :1032, .died_year :1042, .name
-- :1045, .unit_id :1063.
--
-- `dfhack.units.getReadableName(unit OR historical_figure[, skip_english])`
-- -- Lua API.rst:1854 documents the histfig overload explicitly. It is the
-- same call unit_arrival/unit_death use, so a tombstone name reads in the
-- same format as every other name in the account. The docs do warn that for
-- a histfig "the profession may be different (e.g. 'Monk') from what is
-- displayed in fort mode" -- so a stone may name a different profession than
-- the death line did. That is DF answering two questions, not a defect.
--
-- pcall around the name only: a raise there should cost a label, not the
-- whole grave. Same reasoning as fort_identity's `try` helper, which exists
-- because one unreadable metadata field once stopped the logger writing
-- anything at all for a day of play.
local function memorial_payload(building, slab, use_mode)
    local payload = {
        building_id = building.id,
        item_id = slab.id,
        engraving_type = df.slab_engraving_type[slab.engraving_type],
        use_mode = use_mode,
        -- Verbatim. DF wrote this as prose and stored it; unlike the
        -- getName-rendered art text, it is not glued together from clauses,
        -- so it gets no tidying here or in Python beyond whitespace.
        description = (slab.description ~= '') and slab.description or nil,
        -- nil rather than -1, so an absent topic is absent rather than a
        -- join key every unidentified slab would share.
        topic_hf_id = (slab.topic ~= -1) and slab.topic or nil,
        -- Where the fort keeps its dead. Not rendered yet -- logged because
        -- "is there a cemetery, or are the graves scattered" is a
        -- state-of-the-fort question the tab will want, and because it costs
        -- three field reads. df.building.xml: centerx/centery/z.
        x = building.centerx,
        y = building.centery,
        z = building.z,
    }

    local hf = payload.topic_hf_id
        and df.historical_figure.find(payload.topic_hf_id) or nil
    if hf then
        local ok, name = pcall(dfhack.units.getReadableName, hf)
        if ok and name and name ~= '' then
            payload.topic_name = name
        end
        payload.topic_race_name = race_name_of(hf.race)
        -- The bridge for graves whose death predates phase 12. A histfig
        -- carries the unit id it belongs to, and EVERY death this project
        -- has ever logged has a unit_id -- so this is a second join key that
        -- can reach back further than hist_figure_id can. Whether it
        -- survives for a long-dead figure is unknown; logging it is how we
        -- find out, and it costs one field.
        payload.topic_unit_id = (hf.unit_id ~= -1) and hf.unit_id or nil
        payload.topic_born_year = (hf.born_year ~= -1) and hf.born_year or nil
        payload.topic_died_year = (hf.died_year ~= -1) and hf.died_year or nil
    end

    return payload
end

-- Walks every erected slab once per in-game day and writes the ones this
-- session has not yet examined.
--
-- Returns (slabs walked, memorials written) so the sweep timing line can say
-- what the milliseconds bought.
--
-- `Secrets` slabs are deliberately NOT written. A slab from the gods
-- teaching the secrets of life and death is not a tombstone, and excluding
-- it is type safety rather than taste: `item_slabst.topic` is documented as
-- "or interaction id for secrets" (df.item.xml:1551), so on those slabs the
-- field is not a historical figure at all and joining it to deaths would
-- produce confident nonsense rather than nothing. Shop signs -- the long
-- tail of slab_engraving_type, df.g_src.graphics.xml:162-181, everything
-- from BoneCarverShopSign to TavernSign -- are excluded by the same test;
-- without it a fort's cemetery fills up with signage.
function sweep_memorial_slabs()
    local walked, written = 0, 0
    for _, building in ipairs(df.global.world.buildings.other.SLAB) do
        walked = walked + 1
        if not memorial_seen[building.id] and building.flags.exists then
            local slab, use_mode = slab_item_of(building)
            if slab then
                -- Marked seen once the item was reachable, whatever it turns
                -- out to be engraved with: a shop sign is a settled answer,
                -- not a retry. A building with no reachable slab item stays
                -- unmarked so a later sweep tries again.
                memorial_seen[building.id] = true
                if slab.engraving_type == df.slab_engraving_type.Memorial then
                    write_event('memorial_slab',
                                memorial_payload(building, slab, use_mode))
                    written = written + 1
                end
            end
        end
    end
    return walked, written
end

-- ============================================================
-- Phase 16 census: the ground, the living, and the levels
-- ============================================================
--
-- Three censuses of things that are TRUE OF NOW rather than things that
-- happened. The logger is event-driven by design, so it captures change
-- well and current state not at all; the cemetery and the museum were the
-- first two answers to that and these are the next three.
--
-- All three stay dumb in the sense this project means it: they read raw
-- fields and resolve ids to readable strings (which can only be done here,
-- while the world is loaded), and they classify nothing. No stress category
-- is named, no biome is called pleasant, no level is called busy. Python
-- does that, where it can be revised against logs already on disk.

-- A language_name rendered, or nil. The same call and the same guarding as
-- site_name_of/entity_name_of above; separate because those take an id and
-- this takes the name struct itself (a world_region carries its name inline
-- rather than through a findable record).
local function translated_name(name, in_english)
    if not name then
        return nil
    end
    local ok, text = pcall(dfhack.translation.translateName, name, in_english)
    if ok and text and text ~= '' then
        return text
    end
    return nil
end

-- One biome sample per 16x16 map block. A block is the unit DF stores tile
-- data in, and `getTileBiomeRgn` reads a per-TILE designation index into the
-- containing block's `region_offset` table (Maps.cpp:956-971), so tiles in
-- one block can belong to different world regions -- but sampling finer than
-- a block buys resolution nobody reads, and the display only ever names the
-- regions and their share.
local BIOME_SAMPLE_STEP = 16

-- Where in the z column to try a biome sample.
--
-- Any loaded tile carries a biome index, so in fortress mode almost any z
-- works -- but "almost" is doing real work in that sentence, and a nil from
-- an unlucky z would silently drop a region from the survey. So each column
-- tries several depths before giving up. Ordered mid-map first because a
-- mid-map z is solid rock or fort in every embark, where the top of the map
-- is usually open sky and the bottom is sometimes hell.
local function biome_sample_zs(map)
    local mid = math.floor(map.z_count / 2)
    return {mid, math.floor(map.z_count / 4), math.floor(map.z_count * 3 / 4),
            map.z_count - 1, 0}
end

-- Everything DF knows about one world region, resolved to strings here.
--
-- Sources:
--   Lua API.rst:2415 -- dfhack.maps.getRegionBiome(x,y) -> region_map_entry
--   df.region.xml:278-313 -- region_map_entry fields: elevation (0-99 ocean,
--     150+ mountain), rainfall/vegetation/drainage/volcanism/savagery/
--     salinity all 0-100, evilness 0-32 good / 33-65 neutral / 66-100 evil,
--     temperature in Urists (10000 = 0 C), region_id (ref-target
--     world_region), geo_index.
--   Lua API.rst:2419 -- dfhack.maps.getBiomeType(x,y) -> df.biome_type,
--     whose `caption` attribute is the readable form. Both the enum KEY and
--     the caption are logged: the key is the stable join value, the caption
--     is the only thing fit to print. Phase 9 shipped prose that read as an
--     enum name; logging one and not the other is how that happens.
--   df.region.xml:328-338 -- world_region, instance-vector
--     $global.world.world_data.regions, carrying a language_name `name` and
--     a world_region_type `type` (Swamp/Desert/Forest/Mountains/Ocean/Lake/
--     Glacier/Tundra/Grassland/Hills).
--
-- The region lookup is by INDEX, not by find(): world_region declares no
-- key-field, so `region_id` is a position in that vector. Verified against
-- the record's own `index` field, with a linear search as the fallback --
-- this runs once per session, so the cost of being sure is nothing.
local function region_biome_payload(rx, ry)
    local entry = dfhack.maps.getRegionBiome(rx, ry)
    if not entry then
        return nil
    end

    local payload = {
        region_x = rx,
        region_y = ry,
        elevation = entry.elevation,
        rainfall = entry.rainfall,
        vegetation = entry.vegetation,
        temperature = entry.temperature,
        evilness = entry.evilness,
        drainage = entry.drainage,
        volcanism = entry.volcanism,
        savagery = entry.savagery,
        salinity = entry.salinity,
    }

    -- Guarded twice, because this is the one lookup in the phase with no
    -- precedent anywhere else in this project (the pattern is copied from
    -- DFHack's own orders.lua:318, `df.skill_rating.attrs[i].caption`).
    -- First the enum KEY: if getBiomeType hands back something outside the
    -- enum, `df.biome_type[id]` is nil and there is nothing worth logging.
    -- Then pcall around `.attrs`, since an out-of-range attribute index is
    -- exactly the shape of thing that raises rather than returning nil -- and
    -- a raise here would cost the whole region, not just its caption.
    local biome_id = dfhack.maps.getBiomeType(rx, ry)
    local biome_key = biome_id and df.biome_type[biome_id]
    if biome_key then
        payload.biome = biome_key
        local ok, attrs = pcall(function() return df.biome_type.attrs[biome_id] end)
        if ok and attrs and attrs.caption and attrs.caption ~= '' then
            payload.biome_type = attrs.caption
        end
    end

    local region_id = entry.region_id
    if region_id and region_id ~= -1 then
        payload.region_id = region_id
        local regions = df.global.world.world_data.regions
        local region = regions[region_id]
        if not region or region.index ~= region_id then
            region = nil
            for _, candidate in ipairs(regions) do
                if candidate.index == region_id then
                    region = candidate
                    break
                end
            end
        end
        if region then
            payload.region_type = df.world_region_type[region.type]
            -- Both forms, and the display uses English. DF shows a region
            -- as "The Bogs of Whispering" in-game while the dwarves' own
            -- word for it is "Ustuthkiwed"; the native form is the one that
            -- makes a fort sound like it belongs somewhere, and neither is
            -- recoverable later from the other. pcall on each for the same
            -- reason site_name_of does it -- a raise should cost a label.
            payload.region_english = translated_name(region.name, true)
            payload.region_name = translated_name(region.name, false)
        end
    end

    return payload
end

-- The map, and which world regions it sits across.
--
-- Runs once per session (terrain_surveyed), on the daily timer rather than
-- at SC_WORLD_LOADED, because the world being loaded is not the same event
-- as its map being populated -- and a survey that runs too early returns an
-- empty answer that the once-per-session guard would then make permanent.
--
-- Returns the number of regions found, for the timing line.
function survey_terrain()
    local map = df.global.world.map
    if not map or map.x_count == 0 or map.z_count == 0 then
        -- Not an error, and deliberately not marked surveyed: the next
        -- sweep tries again. Same "not now is never not ever" rule the
        -- artifact and slab sweeps use.
        return 0
    end

    local zs = biome_sample_zs(map)
    local found, order, sampled = {}, {}, 0
    for x = 0, map.x_count - 1, BIOME_SAMPLE_STEP do
        for y = 0, map.y_count - 1, BIOME_SAMPLE_STEP do
            local rx, ry
            for _, z in ipairs(zs) do
                -- Returns nil (not 0,0) when the tile has no resolvable
                -- biome: PushPosXY pushes nil for an invalid coord2d
                -- (LuaTools.cpp:207-213) and coord2d default-constructs to
                -- -30000,-30000 (df.dfhack.xml:578-580). So there is no
                -- ambiguity with the world's real (0,0) corner.
                rx, ry = dfhack.maps.getTileBiomeRgn(x, y, z)
                if rx then
                    break
                end
            end
            if rx then
                sampled = sampled + 1
                local key = rx .. ',' .. ry
                if not found[key] then
                    local payload = region_biome_payload(rx, ry)
                    if payload then
                        payload.samples = 0
                        found[key] = payload
                        order[#order + 1] = payload
                    end
                end
                if found[key] then
                    found[key].samples = found[key].samples + 1
                end
            end
        end
    end

    if #order == 0 then
        return 0
    end

    -- Biggest share first, so the display's "a temperate marsh, on the edge
    -- of taiga forest" reads off the order rather than re-deriving it.
    table.sort(order, function(a, b) return a.samples > b.samples end)

    terrain_surveyed = true
    write_event('fort_terrain', {
        x_count = map.x_count,
        y_count = map.y_count,
        z_count = map.z_count,
        -- WHERE THE MAP SITS IN THE WORLD, and the only reason the Depths
        -- section can print numbers a player recognises.
        --
        -- `unit.pos.z` is a raw map block index counting up from the bottom of
        -- the map; DF's UI shows an ELEVATION, and the two differ by a
        -- constant. The conversion is `elevation = z + region_z - 100`, where
        -- the 100 is DF v50's reported-elevation offset. Sourced from two
        -- DFHack plugins that report elevations to the player, one of which
        -- says so in a comment:
        --   plugins/prospector.cpp:654-655 -- "the '- 100' is because DF v50
        --     and later have a 100 offset in reported elevation";
        --     int global_z = world->map.region_z + z - 100;
        --   plugins/aquifer.cpp:178-184 -- int elev_off = region_z - 100,
        --     printed as "z-level {} (elevation {})".
        -- Fields: df.world.xml:595-597, region_x/region_y/region_z
        -- (original-name mmcorner_x/y/z), read off the same struct as the
        -- counts above.
        --
        -- Logged rather than converted here: this is a raw field, and the
        -- arithmetic is presentation. Logging it also makes every level in
        -- every past sitting convertible after the fact, which is the whole
        -- point -- the first real playtest reported the fort's busiest level
        -- as 142 when the player's own screen calls it 13.
        region_x = map.region_x,
        region_y = map.region_y,
        region_z = map.region_z,
        sample_step = BIOME_SAMPLE_STEP,
        tiles_sampled = sampled,
        regions = order,
    })
    return #order
end

-- DFHack's stress thresholds, as a dense 1-based array.
--
-- Source: library/modules/Units.cpp:2117 --
-- stress_cutoffs {50000, 25000, 10000, -10000, -25000, -50000, -100000},
-- read live via dfhack.units.getStressCutoffs() (Lua API.rst:2003) so a
-- census is binned by the cutoffs of the DFHack that took it rather than by
-- numbers copied into this file.
--
-- Re-indexed rather than logged as returned, because LuaApi.cpp:2407 inserts
-- them with keys 0..6 and json.lua encodes a numeric-keyed table as a JSON
-- ARRAY (GOTCHAS) -- so a 0-based table would arrive in Python shifted by
-- one, which is exactly the sort of error that reads as "everyone is
-- slightly happier than they are".
local function stress_cutoffs()
    local ok, raw = pcall(dfhack.units.getStressCutoffs)
    if not ok or type(raw) ~= 'table' then
        return nil
    end
    local first = (raw[0] ~= nil) and 0 or 1
    local out = {}
    for i = first, first + 63 do
        if raw[i] == nil then
            break
        end
        out[#out + 1] = raw[i]
    end
    return (#out > 0) and out or nil
end

-- Every citizen's stress, once per in-game day.
--
-- Raw stress, NOT dfhack.units.getStressCategory(unit). The function is the
-- obvious call and it is the wrong one here: Units.cpp:2119-2123 returns the
-- MIDDLE category for a unit with no soul, so a soulless citizen would be
-- indistinguishable in the log from a genuinely content one. Raw stress with
-- the cutoffs beside it lets Python bin exactly as DFHack does and count the
-- soulless separately. (Source for the field: unit.status.current_soul,
-- df.unit.xml:2973 -> unit_soul.personality, df.soul.xml:69 ->
-- unit_personality.stress, df.personality.xml:1491.)
--
-- Parallel arrays rather than a list of objects: 60 citizens a day for a
-- fort's whole life is the one payload here whose size is worth caring
-- about, and two flat arrays cost about a third of what 60 two-key objects
-- do. NOT a table keyed by unit id, for the json.lua reason above.
--
-- Citizens with no soul are simply absent from the arrays rather than
-- present with a null: a Lua array cannot hold nil without ending early, so
-- a "null" here would silently truncate everyone after the first soulless
-- dwarf. `population` and `soulless` are what make the arrays' length
-- explicable.
function take_citizen_census()
    local citizens = dfhack.units.getCitizens()
    local unit_ids, stress, soulless = {}, {}, 0
    for _, unit in ipairs(citizens) do
        local soul = unit.status.current_soul
        if soul then
            unit_ids[#unit_ids + 1] = unit.id
            stress[#stress + 1] = soul.personality.stress
        else
            soulless = soulless + 1
        end
    end

    write_event('citizen_census', {
        population = #citizens,
        soulless = soulless,
        stress_cutoffs = stress_cutoffs(),
        unit_ids = unit_ids,
        stress = stress,
    })
    return #citizens
end

-- One sighting pass: where every citizen is, right now.
--
-- Three counters per level, and the second is the reason this is not just a
-- head count. A level holding twenty sleeping dwarves is the opposite of
-- busy, so `working` (does this citizen hold a job) is counted separately
-- and the display prints it beside presence rather than folding them into
-- one invented score. `outside` is what lets Python find the surface without
-- being told where it is: DF has no "surface z" field and DFHack has no call
-- for one, but a tile knows whether it can see the sky.
--
-- Sources:
--   Lua API.rst:1730 -- dfhack.units.getCitizens(), the same call
--     check_population_change uses, so the two censuses cannot disagree
--     about who counts as a citizen.
--   Lua API.rst:1736 -- dfhack.units.getPosition(unit) returns x,y,z and the
--     docs say to prefer it over unit.pos, which is wrong for a caged unit.
--     Returns nil for an invalid position, hence the `if z` guard.
--   df.unit.xml:2783 -- unit.job.current_job, a job pointer.
--   Lua API.rst:2411 -- dfhack.maps.getTileFlags(x,y,z) returns the
--     designation and occupancy refs. NOTE the name: Maps.h has a
--     getTileDesignation but Lua does NOT expose it (LuaApi.cpp:3823-3841
--     lists getTileFlags and no designation entry), so the obvious guess
--     fails at runtime.
--   df.d_basics.xml:11010 -- tile_designation.outside, original name
--     SKY_VIEW.
local function sample_levels()
    if not log_file then
        return
    end
    local started = dfhack.getTickCount()
    for _, unit in ipairs(dfhack.units.getCitizens()) do
        local x, y, z = dfhack.units.getPosition(unit)
        if z then
            local level = level_seen[z]
            if not level then
                level = {present = 0, working = 0, outside = 0}
                level_seen[z] = level
            end
            level.present = level.present + 1
            if unit.job.current_job then
                level.working = level.working + 1
            end
            local designation = dfhack.maps.getTileFlags(x, y, z)
            if designation and designation.outside then
                level.outside = level.outside + 1
            end
        end
    end
    level_sample_count = level_sample_count + 1
    level_sample_ms = level_sample_ms + (dfhack.getTickCount() - started)
end

-- Write the sightings accumulated since the last flush, and start again.
--
-- `samples` travels with the event because a flush is not always twelve
-- passes: the session-end flush writes whatever a sitting had reached. So
-- Python must weight by the counts themselves and never assume a divisor --
-- which it gets for free by summing `present` rather than averaging it.
--
-- Sorted highest level first, the order a player thinks in (the surface is
-- the top of the map), so the display never has to reverse it.
function flush_level_activity(reason)
    if level_sample_count == 0 then
        return 0
    end

    local levels = {}
    for z in pairs(level_seen) do
        levels[#levels + 1] = z
    end
    -- A plain Lua table, so this is ordinary 1-based ipairs/sort territory
    -- -- unlike the DF containers everywhere else in this file, whose
    -- ipairs is 0-based (GOTCHAS).
    table.sort(levels, function(a, b) return a > b end)

    -- Four parallel arrays rather than a list of objects, and rather than a
    -- table keyed by z: json.lua encodes numeric keys as a JSON ARRAY
    -- (GOTCHAS), so a z-keyed map would arrive in Python as a ~140-element
    -- sparse list indexed by depth, with every level shifted by one.
    local zs, present, working, outside = {}, {}, {}, {}
    for _, level in ipairs(levels) do
        zs[#zs + 1] = level
        present[#present + 1] = level_seen[level].present
        working[#working + 1] = level_seen[level].working
        outside[#outside + 1] = level_seen[level].outside
    end

    write_event('level_activity', {
        samples = level_sample_count,
        reason = reason,
        -- Measured, not estimated. plan.md predicted "under 2 ms per day"
        -- for this sampler and a prediction in a plan is not a number: this
        -- puts the real cost in the log, where verify_playtest can read it.
        sample_ms = level_sample_ms,
        z = zs,
        present = present,
        working = working,
        outside = outside,
    })

    local written = #zs
    level_seen, level_sample_count, level_sample_ms = {}, 0, 0
    return written
end

-- The sampling loop. Its own timer, twelve times faster than the daily
-- sweep, for the reason documented at LEVEL_SAMPLE_TICKS: the daily timer
-- fires at the same time of day forever, so it cannot see a fort's day.
--
-- Shares `fortress_logger_snapshot_generation` with the report-snapshot loop
-- so that re-running this script retires both loops at once. Two loops with
-- two generations would let a stale one survive a reload and double-count
-- every sighting.
local function schedule_level_sample(generation)
    dfhack.timeout(LEVEL_SAMPLE_TICKS, 'ticks', function()
        if fortress_logger_snapshot_generation ~= generation then
            return
        end

        -- pcall for the reason the artifact sweep documents: a raise here
        -- would kill the timer loop, and this loop is now the only thing
        -- that flushes level_activity.
        local ok, err = pcall(sample_levels)
        if not ok then
            dfhack.printerr('fortress-logger: level sample failed: '
                            .. tostring(err))
        end

        if level_sample_count >= LEVEL_SAMPLES_PER_FLUSH then
            -- Both captured BEFORE the flush, which resets them. Reporting
            -- LEVEL_SAMPLES_PER_FLUSH instead of the real count would print
            -- the constant this code intends rather than what it did, and
            -- those differ exactly when a pass raised.
            local passes = level_sample_count
            local per_sample = level_sample_ms / passes
            local flush_ok, levels = pcall(flush_level_activity, 'daily')
            if not flush_ok then
                dfhack.printerr('fortress-logger: level flush failed: '
                                .. tostring(levels))
                -- Clear it anyway, or a payload that cannot be encoded
                -- fails identically forever and the census silently dies.
                level_seen, level_sample_count, level_sample_ms = {}, 0, 0
            elseif not level_reported then
                level_reported = true
                dfhack.println(('fortress-logger: level sampling %.2f ms per '
                                .. 'pass (%d levels seen in %d passes)')
                               :format(per_sample, levels, passes))
            elseif per_sample > LEVEL_SAMPLE_SLOW_MS then
                dfhack.printerr(('fortress-logger: level sampling %.2f ms per '
                                 .. 'pass, twelve times a day'):format(per_sample))
            end
        end

        schedule_level_sample(generation)
    end)
end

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
    -- ~2199.
    --
    -- CORRECTION (phase 8): the comment that stood here claimed this was
    -- "the translated, decorated description (name + material/quality/
    -- improvement markers)". It is not, and specifically not for the one
    -- case this handler filters to. library/modules/Items.cpp:751-758
    -- (`get_base_desc`, called by getReadableDescription) tries three
    -- things IN ORDER: book title, then artifact name, then
    -- Items::getDescription(item, 0, true). The artifact branch returns
    -- early:
    --     if (auto artifact = get_artifact(item); artifact && artifact->name.has_name)
    --         return translateName(...) + ", " + translateName(...) + " (" + type + ")";
    --     return Items::getDescription(item, 0, true);   // unreachable here
    -- so for an artifact -- and ONLY for an artifact -- it yields the name
    -- and nothing else. The earlier note below spotted the symptom (a real
    -- logged "Dolil Tokthat, The Locks of Scorning (Crown)" carries no
    -- material, quality or decoration) but read it as the two functions
    -- being different data. They are the same function; we were on the
    -- wrong side of a short-circuit.
    --
    -- Both are logged now because they genuinely differ and both are
    -- wanted: `description` is the name the player knows the artifact by,
    -- `decorated_description` is DF's item-description string with quality
    -- and improvement markers (Lua API.rst ~2191:
    -- dfhack.items.getDescription(item, type[, decorate]) -- "type of 0
    -- results in a string like `prickle berries [2]`", decorate "adds
    -- markings for quality and improvements").
    --
    -- dfhack.matinfo.decode(matinfo|item|plant|obj) -- Lua API.rst:815,
    -- the single-argument item overload -- plus info:toString()
    -- (Lua API.rst:302) gives the base material as readable text. The
    -- same pair is used on artifacts by DFHack's own exportlegends.lua.
    local material = nil
    local matinfo = dfhack.matinfo.decode(item)
    if matinfo then
        material = matinfo:toString()
    end

    write_event('artifact_creation', {
        item_id = item_id,
        item_type = df.item_type[item:getType()],
        item_subtype = item:getSubtype(),
        creator_hf_id = item:getMaker(),
        quality = item:getQuality(),
        description = dfhack.items.getReadableDescription(item),
        decorated_description = dfhack.items.getDescription(item, 0, true),
        material = material,
        art_description = art_description_of(item),
        improvements = improvements_of(item),
    })

    -- ------------------------------------------------------------
    -- Artifact image (the engraved/decorated scene, if any) -- a
    -- SEPARATE event_type, not folded into artifact_creation's payload,
    -- so Python can compose "an image of a lion killing a dwarf,
    -- commemorating..." from structured facts rather than this script
    -- guessing at prose. Design settled after research established:
    --
    -- 1. `dfhack.items.getReadableDescription()` above returns the
    --    item's translated NAME + material/quality, not this -- they are
    --    genuinely different data (real logged example: "Dolil Tokthat,
    --    The Locks of Scorning (Crown)" has no scene description in it).
    -- 2. The chain to reach it: item.improvements (item_constructed's
    --    field) -> find one where imp:getType() ==
    --    df.improvement_type.ART_IMAGE (enum in df.d_basics.xml) ->
    --    imp.id/imp.subid -> df.art_image_chunk.find(id).images[subid]
    --    .art_image -- that member is an art_image_chunk_memberst
    --    wrapper with exactly one field (.art_image), NOT the art_image
    --    itself -- confirmed from df.art_image.xml's struct definition
    --    directly, not from Tachytaenius/df-hacking-modding/
    --    megabeast-source-ritual.lua's similar-looking traversal, which
    --    looked like precedent for this at first glance but turned out
    --    to be gated behind a top-level `qerror("TODO: Properly load
    --    art image")` that fires immediately -- that script's own author
    --    never actually got this code path to run, so it's evidence of
    --    plausible shape, not proof of correctness. The .elements/
    --    .properties/.event/.artist/.year fields below are read off the
    --    unwrapped art_image, per df.art_image.xml.
    -- 3. Rendering an element/property to readable text
    --    (element:getName(str, definite, full_desc, do_markup)) needs a
    --    pre-allocated native string passed by reference, not a normal
    --    Lua string -- confirmed via the real calling convention in
    --    DFHack/scripts/feature.lua (`local name = df.new('string');
    --    feat:getName(name); ...; name.value`). dfhack.with_temp_object
    --    guarantees the allocated string is freed even on error.
    -- 4. Scope boundary, not solved here: the linked `.event` is a
    --    history_event, and DF's history-event system has dozens of
    --    polymorphic subtypes with their own specific fields -- no
    --    generic "describe this event" function exists (checked; not
    --    documented anywhere). Only the cheap, reliable base-class
    --    fields are logged (getType() name, year) -- fully resolving
    --    "commemorating the death of Tulon McUrist" needs per-subtype
    --    handling as a follow-up, not guessed at here. Also not covered:
    --    statues/figurines carry an `.image` field directly rather than
    --    via `.improvements` -- a second case for that follow-up too.
    -- FIXED (phase 8): this read `imp.id` / `imp.subid`. Those fields do not
    -- exist at that level. df.item.xml:258-265 declares
    -- itemimprovement_art_imagest with the ids nested one deeper:
    --     <class-type type-name='itemimprovement_art_imagest' inherits-from='itemimprovement'>
    --         <compound name='image'>
    --             <int32_t name='id' original-name='art_image_chunk_id' .../>
    --             <int16_t name='subid' original-name='art_image_chunk_member' .../>
    -- and the base itemimprovement class declares no `id` at all (it has
    -- mat_type/mat_index/maker/masterpiece_event/quality/skill_rating/
    -- age_counter and nothing else). Reading a field a DF class does not
    -- declare RAISES rather than returning nil, so this aborted the handler
    -- the first time an artifact with an engraved scene was created.
    --
    -- It failed silently from the outside because artifact_creation is
    -- written BEFORE this block: the creation event landed in the log, the
    -- image event never did, and nothing looked wrong. Consistent with the
    -- real logs -- 6 artifact_creation events, 0 artifact_image, including a
    -- crown and two goblets, item types that very often carry a scene.
    -- (DF's own error logs neither confirm nor deny it; they only cover
    -- sessions later than those artifacts.)
    --
    -- Also no longer `break`s on the first ART_IMAGE improvement, since
    -- improvements_of() above now needs to walk the whole vector anyway.
    -- The improvement that says an image EXISTS, separately from resolving
    -- what it depicts. Those are two different facts and the old code
    -- conflated them: it wrote nothing at all unless the whole chain
    -- succeeded, so "this item has no engraving" and "we could not read the
    -- engraving" produced identical logs -- silence.
    --
    -- That is how phase 8's fix looked verified when it was not. A real
    -- playtest logged a masterful llama leather shield carrying an
    -- ART_IMAGE improvement (alongside eight other decorations, all
    -- captured fine) and still emitted no artifact_image line, with no way
    -- to tell which step had failed. Now the event is always written when
    -- the improvement is present, and carries WHY it could not be resolved.
    for _, payload in ipairs(artifact_image_payloads(item, 'immediate')) do
        write_event('artifact_image', payload)
        if payload.resolved then
            local seen = artifact_image_seen[item_id] or {}
            seen[payload.improvement] = true
            artifact_image_seen[item_id] = seen
        end
    end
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
-- df.g_src.basics.xml, 357 categories total -- an earlier scan of this
-- enum stopped partway through and only reviewed 121 of them, see
-- GOTCHAS.md). NOTE: `report` has NO direct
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

-- Every report is logged, whatever its category. Which KIND of event it is
-- gets decided in analysis/schema.py, from the `report_type` below.
--
-- This used to be a 33-entry whitelist here, with unlisted categories
-- dropped on the spot. DF has 357 announcement categories, so 324 were
-- being thrown away at the source -- and thrown away permanently, because
-- DF caps world.status.reports at 10,000 entries and discards the oldest,
-- so nothing can be recovered after the fact. A census of a live fort
-- found 12 GHOST_ATTACK, 21 STRESSED_CITIZEN, 4 POSSESSED_TANTRUM, 5
-- MASTERPIECE_CRAFTED and the MOOD_BUILDING_CLAIMED step of the mood arc
-- sitting in DF's own log, none of which had ever reached the JSONL.
--
-- The whitelist was also the wrong SHAPE of decision for this file to be
-- making. Choosing which categories matter is interpretation, and this
-- script is deliberately dumb (see CLAUDE.md); Python can revise that
-- choice against forts already recorded, and Lua cannot. See plan.md
-- phase 7.
--
-- Listed here as the record of what phase 4 had curated, since those names
-- are now seeded into schema.REPORT_EVENT_OVERRIDES and each has to keep
-- mapping to the same string for old and new logs to line up:
--   moods:     STRANGE_MOOD, ARTIFACT_BEGUN, MADE_ARTIFACT, NAMED_ARTIFACT
--   creatures: BEAST_AMBUSH, MEGABEAST_ARRIVAL, WEREBEAST_ARRIVAL
--   ambush:    the 14 AMBUSH_* variants -> 'ambush'
--   combat:    COMBAT_STRIKE_DETAILS(_2) -> 'combat_strike', COMBAT_GRAB_TEAR
--   tantrum:   BERSERK_CITIZEN -> 'tantrum'
--   nobility:  NOBLE_ARRIVAL, FORT_POSITION_SUCCESSION, ELECTION_RESULTS
--   trade:     CARAVAN_ARRIVAL, DIPLOMAT_ARRIVAL, TRADE_DIPLOMAT_ARRIVAL
--   flavor:    BIRTH_CITIZEN, MASTERPIECE_CONSTRUCTION

eventful.onReport.fortress_logger = function(report_id)
    local report = df.report.find(report_id)
    if not report then
        return
    end

    -- No filtering: every category is written, and schema.py turns
    -- `report_type` into an event_type. There is deliberately no early
    -- return here any more -- see the note above the handler.
    --
    -- `df.announcement_type[...]` yields nil for a value outside the enum
    -- (a DF version newer than the pinned df-structures would do it), so
    -- fall back to the raw number rather than writing a null category that
    -- Python then can't name or group.
    local report_type = df.announcement_type[report.type] or report.type

    write_event('report', {
        report_id = report_id,
        report_type = report_type,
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
        -- Must follow start_new_session_log(), which clears report_log_seen
        -- for the new world. Called from here rather than from inside that
        -- function because flush_unit_reports is defined further down the
        -- file -- calling it from up there would compile to a global lookup
        -- and silently do nothing. Same hazard the session-log functions
        -- document, and the same one report_log_seen's declaration avoids.
        baseline_all_units()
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
    baseline_all_units()
end

-- Start the combat-attribution snapshot loop. Bumping the generation first
-- retires any timer still pending from a previous run of this script, so
-- re-running it mid-session doesn't leave two loops writing events.
fortress_logger_snapshot_generation = (fortress_logger_snapshot_generation or 0) + 1
schedule_report_snapshot(fortress_logger_snapshot_generation)
-- Phase 16's level sampler, on the same generation so one bump retires both
-- loops. Started here rather than from start_new_session_log for the same
-- reason the snapshot loop is: the timer is a property of this script
-- running, not of a fort being loaded, and sample_levels no-ops while there
-- is no session log open.
schedule_level_sample(fortress_logger_snapshot_generation)

print('fortress-logger: loaded (unit_arrival + unit_death + artifact_creation + fort reports (moods/combat/tantrums/nobility/trade) + invasion + combat attribution + terrain/citizen/level census active)')
