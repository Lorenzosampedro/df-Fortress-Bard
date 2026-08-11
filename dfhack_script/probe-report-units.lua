-- probe-report-units.lua
-- Measurement only. Writes nothing to the session log and does not touch
-- fortress-logger.lua -- run it alongside a fight, read the numbers, then
-- decide whether attributing combat reports to units is worth doing for
-- real. Per CLAUDE.md, unverified API calls get tried in isolation in the
-- :lua console before they go anywhere near the logger.
--
-- The question it answers
-- ----------------------
-- Combat reports carry no unit ids (GOTCHAS.md), so the Bard currently
-- reads combatants out of DF's prose -- and "Spearmaster" is a job title,
-- not a person. In one real region4 siege, 1,031 strikes named a
-- "Spearmaster" AFTER the only dwarf holding that title died, and DF's own
-- wording used both "his" and "her" for that same label before the death.
-- So the label is neither unique nor stable, and combat can't be joined to
-- unit_death (which does have a unit_id) for survival analysis.
--
-- Units DO keep a back-index of the reports they were involved in, so the
-- attribution is recoverable without adding a second event stream. Three
-- things have to be true before that's worth building:
--
--   1. TIMING -- is the report already in the units' logs when onReport
--      fires? EventManager's manageReportEvent (EventManager.cpp:1102)
--      just walks new reports and calls handlers; unlike
--      manageUnitAttackEvent (:1156) it never calls
--      updateReportToRelevantUnits first. So nothing guarantees the
--      back-index is populated yet at the moment we get the callback.
--      This is the risk that would make the whole idea fail silently:
--      every lookup returns nothing and we log null ids forever.
--   2. COST -- it's a reverse lookup (we have unit->reports, we want
--      report->units), so it means scanning units on every combat report.
--      During a siege that's ~10 reports/tick.
--   3. QUALITY -- how often does a report resolve to a usable pair? A
--      weapon trap strike involves one unit and a machine; DFHack's own
--      code gives up unless it finds exactly 2 (EventManager.cpp:1175).
--
-- Sources
-- -------
--   df.unit.xml:3038-3041 -- unit.reports is a compound holding
--     `log`, a static-array indexed by unit_report_type, each entry an
--     stl-vector of int32_t with ref-target='report'. This is the
--     back-index; it's what updateReportToRelevantUnits
--     (EventManager.cpp:1081-1100) inverts to build its report->units map.
--   df.unit.xml:2162-2167 -- enum unit_report_type: NONE(-1), Combat,
--     Sparring, Hunting. Only three real categories, so scanning them is
--     cheap. Sparring is skipped here for the same reason DFHack skips it
--     (EventManager.cpp:1090) -- training bouts aren't combat.
--   library/LuaTypes.cpp:879-923 -- how an index-enum array is indexed from
--     Lua, which is load-bearing here and easy to get silently wrong.
--     lookup_container_field: "Numbers are indices and handled directly"
--     -- NO offset is applied for the index_enum. check_container_index
--     then rejects idx < 0 outright. So the enum's NONE(-1) is not a slot,
--     and because an explicit value='-1' makes the next item 0, Combat IS
--     index 0. `log[df.unit_report_type.Combat]` is therefore the right
--     slot, and a wrong guess here would silently read Sparring (training
--     bouts) instead of real fights. Confirmed against DFHack's own C++
--     usage, which indexes with the bare enum value: Gui.cpp:1939
--     `unit->reports.log[slot].push_back(report->id)`.
--   df.unit.xml:3170-3172 -- world.units.all is every unit the world
--     knows; world.units.active is "play", the ones on the map. Active is
--     the right set (a besieger swinging an axe is on the map) and is
--     orders of magnitude smaller.
--   docs/dev/Lua API.rst:957 -- dfhack.getTickCount() returns ms.
--   docs/dev/Lua API.rst:3621-3631 -- dfhack.timeout(time, mode, callback),
--     mode 'ticks' = unpaused FPS; cancelled on world unload.
--   docs/dev/Lua API.rst:244-267 -- container refs are 0-based, so the
--     log vectors index 0..#log-1.
--
-- Usage:
--   probe-report-units          start probing (resets counts)
--   probe-report-units report   print what's been measured so far
--   probe-report-units stop     unhook (keeps counts readable)
--   probe-report-units bench    time the lookup in a tight loop

local eventful = require('plugins.eventful')
local common = reqscript('fortress_logger_common')

-- Results are written here as well as printed, so they can be read
-- straight off disk instead of copied out of the DFHack console. This is
-- NOT a session log and holds no events -- it's overwritten in place every
-- time a summary is produced, and is safe to delete.
local RESULT_PATH = common.LOG_DIR .. '/probe_report_units.json'

local PROBE_KEY = 'probe_report_units'
-- Print an early summary so it's obvious the probe is working, then settle
-- into a slower cadence so a siege doesn't spam the console.
local FIRST_SUMMARY_AT = 10
local SUMMARY_EVERY = 50
-- Long enough for DF to have finished writing the report out if it does so
-- after the event fires, short enough that the report is still fresh.
local RECHECK_TICKS = 10

-- The full scan costs ~42 ms; run it on one report in this many as a
-- correctness spot-check rather than on every one (see the handler).
local VERIFY_EVERY = 20

-- How often the snapshot approach walks the units. One in-game day in
-- fortress mode (1200 ticks), matching the granularity the rest of this
-- project already thinks in (curate.py's TICKS_PER_DAY).
local SNAPSHOT_TICKS = 1200

local args = {...}
local command = args[1]

-- Combat report categories this project logs. Kept as a set of the enum
-- values rather than names so the lookup below is a table hit.
local COMBAT_TYPES = {
    [df.announcement_type.COMBAT_STRIKE_DETAILS] = true,
    [df.announcement_type.COMBAT_STRIKE_DETAILS_2] = true,
    [df.announcement_type.COMBAT_GRAB_TEAR] = true,
}

-- ------------------------------------------------------------------
-- The lookup, in two forms
-- ------------------------------------------------------------------

-- Which per-unit log categories to search, and under what name to report
-- them. The first probe run scanned ONLY Combat and found 66% of reports
-- resolving to nobody -- during a stretch with no siege, when most fighting
-- is military sparring and animals hunting. DF files those under their own
-- categories, so a Combat-only scan would miss them by construction. Rather
-- than assume that's the explanation, each category is measured separately.
--
-- Note this is the opposite choice from DFHack's manageUnitAttackEvent,
-- which skips Sparring (EventManager.cpp:1090) because it only cares about
-- real fights. Here we want to know where the reports actually live, and
-- whether skipping Sparring is what's losing them.
local CATEGORIES = {
    {name = 'Combat', slot = df.unit_report_type.Combat},
    {name = 'Sparring', slot = df.unit_report_type.Sparring},
    {name = 'Hunting', slot = df.unit_report_type.Hunting},
}

-- Full scan: walk every entry of every active unit's log for one category.
-- Correct by construction, and the baseline the fast version is checked
-- against. Also the reason cost is a real question: this is O(units x log
-- length), and a unit's log grows all session.
local function units_for_report_full(report_id, slot)
    local found = {}
    for _, unit in ipairs(df.global.world.units.active) do
        local log = unit.reports.log[slot]
        for i = 0, #log - 1 do
            if log[i] == report_id then
                table.insert(found, unit.id)
                break
            end
        end
    end
    return found
end

-- Tail scan: DF appends to these logs, so a just-fired report should be at
-- the end and the ids should ascend -- which means we can walk backwards
-- and stop as soon as we drop below the id we want.
--
-- That "should" is an assumption about DF's write order, not something the
-- structures file states, so this probe runs BOTH forms and reports any
-- disagreement rather than trusting it. If they ever differ, the ascending
-- assumption is wrong and only the full scan is safe.
local function units_for_report_tail(report_id, slot)
    local found = {}
    for _, unit in ipairs(df.global.world.units.active) do
        local log = unit.reports.log[slot]
        for i = #log - 1, 0, -1 do
            local entry = log[i]
            if entry == report_id then
                table.insert(found, unit.id)
                break
            elseif entry < report_id then
                break -- ascending, so it can't appear earlier
            end
        end
    end
    return found
end

-- Resolve across every category, so a report filed under Sparring or
-- Hunting isn't counted as "resolved to nobody". Returns the combined unit
-- list and the name of the category that produced it.
local function units_for_report_any(report_id, use_tail)
    local lookup = use_tail and units_for_report_tail or units_for_report_full
    for _, category in ipairs(CATEGORIES) do
        local found = lookup(report_id, category.slot)
        if #found > 0 then
            return found, category.name
        end
    end
    return {}, 'none'
end

-- ------------------------------------------------------------------
-- Batched lookup -- the candidate for shipping
-- ------------------------------------------------------------------
--
-- Both scans above cost one full pass over every active unit PER REPORT,
-- which is the wrong shape: a siege fires ~10 reports on the same tick and
-- pays for the same walk ten times. Measured at ~2 ms/report even for the
-- tail scan, that's ~20 ms/tick against a ~10 ms frame budget.
--
-- So invert it: walk the units ONCE per frame and build report_id -> units
-- for every report in that batch at the same time. Cost stops scaling with
-- report volume, which is exactly where the pain is.
--
-- This is what DFHack does internally -- updateReportToRelevantUnits
-- (EventManager.cpp:1081-1086) guards its rebuild on
-- `world.frame_counter <= reportToRelevantUnitsTime`, i.e. at most one
-- rebuild per frame. df.world.xml:719 confirms frame_counter is a plain
-- int32 that advances with the simulation.
--
-- The walk is bounded from below by the lowest report id in the batch:
-- entries in these logs ascend, so walking a log backwards and stopping
-- once we drop below that id reads only the new tail, not the whole
-- session's history. That's what keeps the single pass cheap.

local index_frame = nil    -- frame_counter the cache was built for
local index_min_id = nil   -- lowest report id the cache covers
local report_index = {}    -- report_id -> {unit ids}
local report_category = {} -- report_id -> category name

local function build_report_index(min_report_id)
    report_index = {}
    report_category = {}
    index_min_id = min_report_id

    for _, unit in ipairs(df.global.world.units.active) do
        local unit_id = unit.id
        for _, category in ipairs(CATEGORIES) do
            local log = unit.reports.log[category.slot]
            for i = #log - 1, 0, -1 do
                local entry = log[i]
                if entry < min_report_id then
                    break -- ascending; everything earlier is older still
                end
                local bucket = report_index[entry]
                if not bucket then
                    bucket = {}
                    report_index[entry] = bucket
                end
                table.insert(bucket, unit_id)
                report_category[entry] = category.name
            end
        end
    end
end

-- Returns units, category, and whether this call had to rebuild the index
-- (which is the number that decides whether batching actually pays off).
local function units_for_report_batched(report_id)
    local frame = df.global.world.frame_counter
    local rebuilt = false

    if index_frame ~= frame or index_min_id == nil or report_id < index_min_id then
        build_report_index(report_id)
        index_frame = frame
        rebuilt = true
    end

    local found = report_index[report_id]
    if not found then
        -- Miss inside a frame we already indexed. Shouldn't happen if DF
        -- writes the unit logs before EventManager hands us the batch, but
        -- assuming that silently is how the earlier bugs happened -- so
        -- rebuild, and count it.
        build_report_index(report_id)
        index_frame = frame
        rebuilt = true
        found = report_index[report_id]
    end

    return found or {}, report_category[report_id] or 'none', rebuilt
end

-- ------------------------------------------------------------------
-- Snapshot -- the candidate that actually fits the architecture
-- ------------------------------------------------------------------
--
-- Batching per frame turned out to be the wrong shape: measured at 1.04
-- reports per rebuild during sparring, it amortised nothing and cost
-- slightly more than the plain scan. The reason is that sparring -- which
-- runs constantly in any fort with a military -- fires roughly one report
-- per frame. Clustering only happens during a siege, which is the rare case.
--
-- So stop resolving per report entirely. Walk the units on a fixed
-- interval, record each unit's NEW log entries since last time, and let
-- Python do the report_id -> unit_id join offline. That is also the
-- division of labour CLAUDE.md asks for: Lua dumps a raw fact only it can
-- see (the in-memory back-index), Python interprets it.
--
-- Cost stops scaling with combat volume altogether -- one pass per
-- SNAPSHOT_TICKS instead of one per report.
--
-- The risk this has to measure, and the reason it isn't obviously correct:
-- a unit that dies or leaves the map between snapshots is gone from
-- world.units.active, taking its unrecorded tail with it. Exactly the
-- units in the most interesting fights. `covered` vs `missed` below is
-- that risk, counted rather than assumed.

local snapshot_seen_len = {}  -- unit_id -> {category slot -> entries already recorded}
local snapshot_index = {}     -- report_id -> {unit ids}, accumulated
local snapshot_pending = {}   -- report_ids seen live but not yet snapshotted
local snapshot_live_units = {} -- report_id -> unit count the live scan found

local function take_snapshot()
    local started = dfhack.getTickCount()
    local new_entries = 0

    for _, unit in ipairs(df.global.world.units.active) do
        local unit_id = unit.id
        local seen = snapshot_seen_len[unit_id]
        if not seen then
            seen = {}
            snapshot_seen_len[unit_id] = seen
        end
        for _, category in ipairs(CATEGORIES) do
            local log = unit.reports.log[category.slot]
            local length = #log
            -- Only the entries added since last time. A unit seen for the
            -- first time dumps its whole history, which is correct (and is
            -- why the first snapshot is much more expensive than the rest).
            for i = (seen[category.slot] or 0), length - 1 do
                local report_id = log[i]
                local bucket = snapshot_index[report_id]
                if not bucket then
                    bucket = {}
                    snapshot_index[report_id] = bucket
                end
                table.insert(bucket, unit_id)
                new_entries = new_entries + 1
            end
            seen[category.slot] = length
        end
    end

    local elapsed = dfhack.getTickCount() - started
    stats.snapshots = stats.snapshots + 1
    stats.snapshot_entries = stats.snapshot_entries + new_entries
    if stats.snapshots == 1 then
        stats.snapshot_ms_first = elapsed
    else
        stats.snapshot_ms_later = stats.snapshot_ms_later + elapsed
    end

    -- Did the snapshot actually catch the reports we saw live? Anything
    -- missing here is a unit that left the map before we looked.
    for report_id, live_count in pairs(snapshot_pending) do
        local found = snapshot_index[report_id]
        if found then
            stats.covered = stats.covered + 1
            if #found ~= live_count then
                stats.snapshot_disagreements = stats.snapshot_disagreements + 1
            end
        else
            stats.missed = stats.missed + 1
        end
        snapshot_pending[report_id] = nil
    end
end

-- Reschedules itself. `probe_generation` is a global for the same
-- env-caching reason as `stats`, and is bumped on every start/stop so a
-- timer left over from a previous run retires instead of writing into the
-- new run's counts.
local function schedule_snapshot(generation)
    dfhack.timeout(SNAPSHOT_TICKS, 'ticks', function()
        if probe_generation ~= generation then
            return -- superseded by a restart or a stop
        end
        take_snapshot()
        schedule_snapshot(generation)
    end)
end

-- ------------------------------------------------------------------
-- Accumulated measurements
-- ------------------------------------------------------------------

-- `stats` below is deliberately a GLOBAL, not a local, and it's the one
-- thing in this file that would break silently if "tidied" into a local.
--
-- DFHack caches a script's environment table and reuses it on every
-- invocation (`local env = scripts[file].env`, library/lua/dfhack.lua:1087
-- -- only rebuilt when nil), but it re-runs the chunk each time. So a
-- `local stats` would be a fresh, empty table the moment you typed
-- `probe-report-units report`, and every summary would read zero while
-- looking perfectly healthy. A global lands in the cached env and survives
-- between runs, which is the only reason an on-demand summary can work.
-- Lua needs no declaration for it; it's created by the assignment further
-- down, and read defensively (nil-checked) before then.

local function new_stats()
    return {
        reports = 0,
        hist_now = {},      -- units resolved immediately, any category
        hist_later = {},    -- same, after RECHECK_TICKS
        by_category = {},   -- which log the report was actually filed under
        rechecked = 0,
        improved = 0,       -- resolved to more units later than immediately
        disagreements = 0,  -- full scan vs tail scan (sampled)
        verified = 0,       -- how many reports the full scan checked
        scan_ms = 0,          -- full scan, all categories
        scan_ms_tail = 0,     -- tail scan, all categories
        scan_ms_batched = 0,  -- batched index -- the candidate for shipping
        index_rebuilds = 0,   -- how often the batched path did the real work
        batched_disagreements = 0,  -- batched vs tail: correctness check

        -- Snapshot approach
        snapshots = 0,
        snapshot_ms_first = 0,   -- first pass dumps all history; separate on purpose
        snapshot_ms_later = 0,   -- the steady-state cost, which is the one that matters
        snapshot_entries = 0,    -- log entries recorded (proxy for log volume)
        covered = 0,             -- live reports the snapshot did catch
        missed = 0,              -- live reports lost -- the death-window risk
        snapshot_disagreements = 0,
        max_units_seen = 0,
    }
end

local function bump(hist, n)
    local key = n >= 3 and '3+' or tostring(n)
    hist[key] = (hist[key] or 0) + 1
end

local function write_result_file()
    if not stats then
        return
    end
    local json = require('json')
    local file = io.open(RESULT_PATH, 'w')
    if not file then
        dfhack.printerr('probe-report-units: could not write ' .. RESULT_PATH)
        return
    end
    -- pretty=true here, unlike the session log: this is one small object
    -- meant to be read by a human, not a JSONL line. The histogram keys are
    -- strings ('0'/'1'/'2'/'3+') on purpose -- json.lua encodes a table with
    -- NUMERIC keys as an array, which would turn a sparse histogram into a
    -- null-padded list (same trap dump-creature-raws.lua documents).
    file:write(json.encode({
        recheck_ticks = RECHECK_TICKS,
        reports_seen = stats.reports,
        active_units_peak = stats.max_units_seen,
        scan_ms_total = stats.scan_ms,
        scan_ms_tail_total = stats.scan_ms_tail,
        scan_ms_batched_total = stats.scan_ms_batched,
        index_rebuilds = stats.index_rebuilds,
        batched_vs_scan_disagreements = stats.batched_disagreements,

        snapshot_ticks = SNAPSHOT_TICKS,
        snapshots = stats.snapshots,
        snapshot_ms_first = stats.snapshot_ms_first,
        snapshot_ms_later_total = stats.snapshot_ms_later,
        snapshot_entries = stats.snapshot_entries,
        snapshot_covered = stats.covered,
        snapshot_missed = stats.missed,
        snapshot_disagreements = stats.snapshot_disagreements,
        resolved_immediately = stats.hist_now,
        resolved_after_recheck = stats.hist_later,
        filed_under_category = stats.by_category,
        full_scan_samples = stats.verified,
        rechecked = stats.rechecked,
        better_later = stats.improved,
        full_vs_tail_disagreements = stats.disagreements,
        bench = stats.bench,
    }, {pretty = true}))
    file:close()
end

local function print_summary()
    if not stats then
        dfhack.println('probe-report-units: not started yet -- run `probe-report-units` first.')
        return
    end
    local s = stats
    dfhack.println(('probe-report-units: %d combat reports seen'):format(s.reports))
    if s.reports == 0 then
        dfhack.println('  no combat reports yet -- this only measures during an actual fight.')
        return
    end
    dfhack.println(('  active units on map (peak): %d'):format(s.max_units_seen))
    dfhack.println(('  cost/report: full %.2f ms, tail %.2f ms, batched %.2f ms')
        :format(s.scan_ms / s.reports, s.scan_ms_tail / s.reports,
                s.scan_ms_batched / s.reports))
    dfhack.println(('  index rebuilds: %d for %d reports (%.1f reports per rebuild)')
        :format(s.index_rebuilds, s.reports,
                s.index_rebuilds > 0 and s.reports / s.index_rebuilds or 0))
    dfhack.println(('  batched-vs-scan disagreements: %d'):format(s.batched_disagreements))

    dfhack.println(('  snapshots: %d (first %d ms, later %d ms total, %d entries)')
        :format(s.snapshots, s.snapshot_ms_first, s.snapshot_ms_later, s.snapshot_entries))
    if s.snapshots > 1 then
        dfhack.println(('    steady-state: %.1f ms per snapshot')
            :format(s.snapshot_ms_later / (s.snapshots - 1)))
    end
    dfhack.println(('    live reports covered: %d, MISSED: %d, mismatched: %d')
        :format(s.covered, s.missed, s.snapshot_disagreements))
    if s.missed > 0 then
        dfhack.println('  >> NOTE: reports lost between snapshots -- units left the')
        dfhack.println('     map before being recorded. Snapshot needs a death flush.')
    end
    if s.snapshots == 0 then
        dfhack.println(('  >> no snapshot yet: the first lands %d ticks after start')
            :format(SNAPSHOT_TICKS))
        dfhack.println('     (in-game ticks -- the game must be UNPAUSED to reach it).')
    end

    local cats = {}
    for _, name in ipairs({'Combat', 'Sparring', 'Hunting', 'none'}) do
        if s.by_category[name] then
            table.insert(cats, ('%s: %d'):format(name, s.by_category[name]))
        end
    end
    dfhack.println('  filed under -- ' .. (#cats > 0 and table.concat(cats, ', ') or '(none)'))

    local function fmt(hist)
        local parts = {}
        for _, key in ipairs({'0', '1', '2', '3+'}) do
            if hist[key] then
                table.insert(parts, ('%s units: %d'):format(key, hist[key]))
            end
        end
        return #parts > 0 and table.concat(parts, ', ') or '(none)'
    end

    dfhack.println('  resolved immediately  -- ' .. fmt(s.hist_now))
    dfhack.println(('  resolved after %d ticks -- %s'):format(RECHECK_TICKS, fmt(s.hist_later)))
    dfhack.println(('  rechecked: %d, of which better later: %d')
        :format(s.rechecked, s.improved))
    dfhack.println(('  full-vs-tail scan disagreements: %d'):format(s.disagreements))

    -- The two findings that decide the design.
    if s.improved > 0 then
        dfhack.println('  >> NOTE: some reports only resolve later. Attribution')
        dfhack.println('     would have to be deferred, not done inline in onReport.')
    end
    if s.disagreements > 0 then
        dfhack.println('  >> WARNING: tail scan disagrees with full scan. The')
        dfhack.println('     ascending-id assumption is wrong; use the full scan.')
    end

    write_result_file()
    dfhack.println('  (also written to ' .. RESULT_PATH .. ')')
end

-- ------------------------------------------------------------------
-- Commands that don't start the probe
-- ------------------------------------------------------------------

if command == 'report' then
    print_summary()
    return
end

if command == 'stop' then
    eventful.onReport[PROBE_KEY] = nil
    -- Bumping the generation retires the self-rescheduling snapshot timer;
    -- dfhack.timeout has no cancel we can reach from a fresh invocation.
    probe_generation = (probe_generation or 0) + 1
    dfhack.println('probe-report-units: unhooked. Counts below are kept --')
    dfhack.println('  `probe-report-units report` will still print them.')
    print_summary()
    return
end

if command == 'bench' then
    if not dfhack.isWorldLoaded() then
        dfhack.printerr('probe-report-units: no world loaded.')
        return
    end
    local reports = df.global.world.status.reports
    if #reports == 0 then
        dfhack.printerr('probe-report-units: no reports to bench against.')
        return
    end
    local newest = reports[#reports - 1].id
    local unit_count = #df.global.world.units.active
    local REPEATS = 200

    -- Both go through units_for_report_any so the bench measures the same
    -- all-categories work the live handler does, not a single-log subset.
    local started = dfhack.getTickCount()
    for _ = 1, REPEATS do units_for_report_any(newest, false) end
    local full_ms = dfhack.getTickCount() - started

    started = dfhack.getTickCount()
    for _ = 1, REPEATS do units_for_report_any(newest, true) end
    local tail_ms = dfhack.getTickCount() - started

    dfhack.println(('probe-report-units: bench over %d active units, %d repeats')
        :format(unit_count, REPEATS))
    dfhack.println(('  full scan: %d ms total, %.4f ms per lookup')
        :format(full_ms, full_ms / REPEATS))
    dfhack.println(('  tail scan: %d ms total, %.4f ms per lookup')
        :format(tail_ms, tail_ms / REPEATS))
    dfhack.println('  (a siege runs ~10 combat reports/tick -- multiply accordingly)')

    -- Stash it on the shared stats so it lands in the same result file as
    -- the probe counts, rather than living only in console scrollback.
    -- Bench is usable without having started the probe, hence the fallback.
    stats = stats or new_stats()
    -- Integers only. json.lua formats numbers through Lua's locale-aware
    -- conversion, so a fractional value on a machine using a decimal comma
    -- is written as `37,815` -- which is not valid JSON and makes the whole
    -- file unparseable (this bit us on the first bench run). Totals and the
    -- repeat count are enough; the division belongs on the reading side.
    stats.bench = {
        active_units = unit_count,
        repeats = REPEATS,
        full_ms_total = full_ms,
        tail_ms_total = tail_ms,
    }
    write_result_file()
    dfhack.println('  (also written to ' .. RESULT_PATH .. ')')
    return
end

-- ------------------------------------------------------------------
-- Probe
-- ------------------------------------------------------------------

if not dfhack.isWorldLoaded() then
    dfhack.printerr('probe-report-units: no world loaded -- load your save first.')
    return
end

-- Starting fresh resets the counts: a probe run should measure one sitting
-- rather than silently pool several fights together.
stats = new_stats()

-- Retires any snapshot timer left over from a previous run before this one
-- starts, so two generations of timers can't both write into `stats`.
probe_generation = (probe_generation or 0) + 1
schedule_snapshot(probe_generation)

eventful.enableEvent(eventful.eventType.REPORT, 1)

eventful.onReport[PROBE_KEY] = function(report_id)
    local report = df.report.find(report_id)
    if not report or not COMBAT_TYPES[report.type] then
        return
    end

    stats.reports = stats.reports + 1
    local active = #df.global.world.units.active
    if active > stats.max_units_seen then
        stats.max_units_seen = active
    end

    -- The tail scan is the always-on baseline everything else is checked
    -- against: measured at ~2 ms it's affordable to run every report, and
    -- it has already agreed with the full scan 1,000+ times.
    local started = dfhack.getTickCount()
    local now_tail, category = units_for_report_any(report_id, true)
    stats.scan_ms_tail = stats.scan_ms_tail + (dfhack.getTickCount() - started)

    -- The full scan is SAMPLED, not run every report. At ~42 ms it costs
    -- more than a whole frame, so running it on every report during a siege
    -- would freeze the game being measured -- and the thing it proves (that
    -- the tail scan's ascending-id assumption holds) has already held over
    -- two runs. Sampling keeps the signal without the stall.
    if stats.reports % VERIFY_EVERY == 0 then
        started = dfhack.getTickCount()
        local now_full, full_category = units_for_report_any(report_id, false)
        stats.scan_ms = stats.scan_ms + (dfhack.getTickCount() - started)
        stats.verified = stats.verified + 1
        if #now_full ~= #now_tail or full_category ~= category then
            stats.disagreements = stats.disagreements + 1
        end
    end

    -- The candidate. Timed separately; only the index build costs anything,
    -- so a frame with ten reports should pay once rather than ten times.
    started = dfhack.getTickCount()
    local now_batched, batched_category, rebuilt = units_for_report_batched(report_id)
    stats.scan_ms_batched = stats.scan_ms_batched + (dfhack.getTickCount() - started)
    if rebuilt then
        stats.index_rebuilds = stats.index_rebuilds + 1
    end

    -- Correctness of the batched path, checked against the tail scan rather
    -- than assumed. Category has to match too: getting the units right but
    -- filing a siege under Sparring would be worse than failing outright.
    if #now_batched ~= #now_tail or batched_category ~= category then
        stats.batched_disagreements = stats.batched_disagreements + 1
    end

    bump(stats.hist_now, #now_tail)
    stats.by_category[category] = (stats.by_category[category] or 0) + 1

    -- Queue this report for the next snapshot to account for. The live tail
    -- scan is the ground truth the snapshot gets graded against.
    snapshot_pending[report_id] = #now_tail
    snapshot_live_units[report_id] = #now_tail

    -- The timing question: ask again once DF has had a few ticks to finish
    -- whatever it does after handing us the report.
    local immediate = #now_full
    dfhack.timeout(RECHECK_TICKS, 'ticks', function()
        if not df.report.find(report_id) then
            return -- report aged out
        end
        local later = units_for_report_any(report_id, false)
        stats.rechecked = stats.rechecked + 1
        bump(stats.hist_later, #later)
        if #later > immediate then
            stats.improved = stats.improved + 1
        end
    end)

    if stats.reports == FIRST_SUMMARY_AT or stats.reports % SUMMARY_EVERY == 0 then
        print_summary()
    end
end

dfhack.println('probe-report-units: probing combat reports (counts reset).')
dfhack.println(('  auto-summary at %d reports, then every %d.')
    :format(FIRST_SUMMARY_AT, SUMMARY_EVERY))
dfhack.println('  `probe-report-units report` prints on demand, any time.')
dfhack.println('  `probe-report-units stop` unhooks (counts stay readable).')
dfhack.println('  It only measures during an actual fight -- sparring does not count.')
