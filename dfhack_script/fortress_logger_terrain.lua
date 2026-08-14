-- fortress_logger_terrain.lua
-- The ground the fort sits on: map dimensions, where it sits in the world,
-- and which world regions (biomes) its tiles belong to.
--
-- Split out of fortress-logger.lua on the same rule as the art module (see
-- its header, and the reqscript entry in GOTCHAS.md): everything here is
-- pure sampling, so it can live in a module safely, while the
-- once-per-session `terrain_surveyed` flag and the write stayed behind with
-- the script that owns the session.
--
-- That is why `survey()` RETURNS a payload rather than logging one. It is
-- the same function that used to be `survey_terrain()`, minus its last two
-- statements. The signature is `payload, region_count` and the payload is
-- **nil** when the map is not ready or no region resolved -- which is a
-- normal answer, not an error: the caller must not mark the survey done, so
-- the next daily sweep tries again. That "not now is never not ever" rule is
-- the same one the artifact and slab sweeps use, and moving the flag to the
-- caller is what keeps it honest.
--
-- DFHack version this was written against: 53.15-r2.
--@module = true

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
function survey()
    local map = df.global.world.map
    if not map or map.x_count == 0 or map.z_count == 0 then
        -- Not an error, and deliberately not marked surveyed: the next
        -- sweep tries again. Same "not now is never not ever" rule the
        -- artifact and slab sweeps use.
        return nil, 0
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
        return nil, 0
    end

    -- Biggest share first, so the display's "a temperate marsh, on the edge
    -- of taiga forest" reads off the order rather than re-deriving it.
    table.sort(order, function(a, b) return a.samples > b.samples end)

    return {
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
    }, #order
end
