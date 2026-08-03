-- dump-creature-raws.lua
-- One-shot dump of the loaded world's creature raws: race id -> readable
-- name. Player-run, not hooked to anything -- type `dump-creature-raws` in
-- the DFHack console once per world (and again after changing mods).
--
-- Why this exists: `race` in the JSONL logs is an integer index into
-- df.global.world.raws.creatures.all, and that vector is built from the
-- raws the world actually loaded. The same id means different creatures in
-- different worlds/mod sets, so there is no static table Python could ship
-- and no way to resolve an id after the fact from the log alone --
-- fortress-logger.lua:152 says exactly this about the ids it writes.
-- fortress-logger.lua now resolves names inline at log time (race_name),
-- so this script is only needed for logs written before that landed, or
-- to resolve a killer_race / any other bare id.
--
-- Sources:
--   df.creature.xml:1486 -- `<stl-string name='creature_id'
--     original-name='str_TOKEN'/>`, the raw file's CREATURE token.
--   df.creature.xml:1490 -- `<static-array type-name='stl-string'
--     name='name' original-name='str_NAME' count='3'/>`, the NAME token:
--     [0] singular, [1] plural, [2] adjective. All three are dumped
--     because they cost nothing here and re-running this against a world
--     you may no longer have loaded is the expensive part.
--   docs/dev/Lua API.rst:244-267 -- "Container references": `#ref` is the
--     length and `ipairs(ref)` iterates numerical indices in order, with
--     `ref[index]` being 0-based. So the loop index IS the race id.
--     This is the load-bearing fact of this whole script -- a 1-based
--     iterator would shift every name by one, silently and wrongly -- so
--     it's confirmed in the C++ too: library/LuaTypes.cpp:998
--     `meta_container_nexti` (bound as `__ipairs` at :1694) calls
--     cur_iter_index(), which returns first_idx = -1 when the control
--     variable is nil (:456-461), then does `++idx` before the bounds
--     check. First index yielded is 0; it runs 0..len-1.
--   docs/dev/Lua API.rst, World module -- dfhack.world.ReadWorldFolder().
--
-- Same division of labour as the rest of dfhack_script/: this is a raw
-- id -> raw string dump with no interpretation, which is the only kind of
-- work that has to happen in Lua. Deciding what to do with a missing name
-- is Python's job (analysis/ingest.py).

local common = reqscript('fortress_logger_common')
local json = require('json')

if not dfhack.isWorldLoaded() then
    dfhack.printerr('dump-creature-raws: no world loaded -- load your save first.')
    dfhack.printerr('dump-creature-raws: the raws only exist in memory once a world is loaded.')
    return
end

if not dfhack.filesystem.isdir(common.LOG_DIR) then
    dfhack.printerr('dump-creature-raws: LOG_DIR does not exist: ' .. common.LOG_DIR)
    dfhack.printerr('dump-creature-raws: edit LOG_DIR in dfhack_script/fortress_logger_common.lua')
    return
end

local folder = dfhack.world.ReadWorldFolder()
if not folder or folder == '' then
    dfhack.printerr('dump-creature-raws: could not read the world folder name.')
    return
end
local world_name = common.sanitize_for_filename(folder)

-- Keyed to the world folder, matching session_<world>.jsonl, so a second
-- fort with a different mod set can't silently overwrite this one's
-- mapping with ids that mean something else.
local path = common.LOG_DIR .. '/creature_raws_' .. world_name .. '.json'

local creatures = {}
local count = 0
for race_id, creature_raw in ipairs(df.global.world.raws.creatures.all) do
    -- String keys, deliberately: json.lua encodes a table with numeric
    -- keys as an ARRAY, which for a sparse or 0-based id space would both
    -- shift every entry and bloat the file with nulls. Python casts back.
    creatures[tostring(race_id)] = {
        token = creature_raw.creature_id,
        name = creature_raw.name[0],
        name_plural = creature_raw.name[1],
        name_adjective = creature_raw.name[2],
    }
    count = count + 1
end

local file = io.open(path, 'w')
if not file then
    dfhack.printerr('dump-creature-raws: could not open ' .. path .. ' for writing.')
    return
end

file:write(json.encode({
    world_folder = folder,
    creature_count = count,
    creatures = creatures,
}, {pretty = true}))
file:close()

dfhack.println(('dump-creature-raws: wrote %d creatures to %s'):format(count, path))
