-- fortress_logger_census.lua
-- Counting the living: every citizen's stress once a day, and where in the
-- fort they physically are.
--
-- Split out of fortress-logger.lua on the same rule as the art and terrain
-- modules (see GOTCHAS.md on reqscript): the DF-API-heavy counting moved,
-- the state and the writes did not.
--
-- Two shapes, for two different reasons:
--
--   citizen_census_payload()  returns `payload, population`. A census is a
--     snapshot -- it accumulates nothing -- so it can simply hand back a
--     finished table for the caller to log.
--
--   sample_into(level_seen)   takes the accumulator table AS AN ARGUMENT and
--     mutates it, returning the milliseconds it took. Level activity is
--     summed across twelve passes before a flush, so it genuinely has
--     state -- and that state stays owned by fortress-logger.lua, which has
--     to clear it on a world change. Passing the table in (Lua tables are
--     references) keeps the counting here and the ownership there. The
--     `if not log_file` guard went with the ownership: whether a session is
--     open is the caller's question, and this file has no opinion about it.
--
-- DFHack version this was written against: 53.15-r2.
--@module = true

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
function stress_cutoffs()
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
function citizen_census_payload()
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

    return {
        population = #citizens,
        soulless = soulless,
        stress_cutoffs = stress_cutoffs(),
        unit_ids = unit_ids,
        stress = stress,
    }, #citizens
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
function sample_into(level_seen)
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
    return dfhack.getTickCount() - started
end
