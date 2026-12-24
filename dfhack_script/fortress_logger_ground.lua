-- fortress_logger_ground.lua
-- The fort's own rock: what every explored tile is, for the Engraving to draw
-- (IMPLEMENTED.md, phase 44). Written beside the log, not into it: it is a state, not
-- an event, and about a megabyte.
--
-- Reading the whole map at once froze the game for 25 s (GOTCHAS), so it is
-- read a few blocks per frame. This module is stateless like its siblings:
-- `begin` hands the caller a scan, and `step` moves that scan on.
--
-- It only reads. In particular it does not use hack/lua/tile-material.lua,
-- whose GetLayerMat calls ensureTileBlock, which creates missing blocks.
--
-- Sources, DFHack 53.17-r1, docs/dev/Lua API "Maps module" unless noted:
--   dfhack.maps.getSize(), in blocks; getBlock(x,y,z); isTileVisible(x,y,z)
--   bitfield `whole`, and names <-> shifts: "Bitfield references", "Named types"
--   block.tiletype[x][y], block.designation[x][y]: hack/scripts read them so
--   df.tiletype.attrs[tt].shape / .material / .special: hack/scripts
--   dfhack.world.ReadCurrentYear(), ReadCurrentTick(): "World module"
--   geolayer_index -> world_geo_biome.layers[i].mat_index: tile-material.lua:72
-- Checked in the game against the plain fields: no difference in 147,456 tiles.
--@module = true

-- The file, line by line (each a JSON object):
--   first   what map this is
--   levels  {"z": 142, "runs": "?*256 215 215m7*3 ..."}, bottom to top. Tiles go
--           block by block (x fastest, then y), and x fastest inside a block.
--           A run is a tile and how many follow each other:
--             ?      never seen by the player, whatever is there
--             -      the game holds no block there
--             215    a tiletype; 215w7 with water 7 deep, 215m7 with magma
--   last    when it was read, what the tiletypes are, the buildings, the stone
--           of each level. The moment is that of the ground_scanned event, so a
--           map of play that was never saved can be told from a true one.
--           A file without this line was cut short.
FORMAT = 1

local function name_of(enum, value)
    return enum[value] or tostring(value)
end

function begin()
    local bx, by, bz = dfhack.maps.getSize()
    if not bx or bx * by * bz == 0 then
        return nil
    end
    return {bx = bx, by = by, bz = bz, x = 0, y = 0, z = 0,
            runs = {}, code = nil, count = 0, kinds = {}, stones = {},
            seen = 0, busy_ms = 0, slowest_ms = 0, frames = 0}
end

function header(scan)
    return {ground = FORMAT, x = scan.bx * 16, y = scan.by * 16, z = scan.bz,
            region_z = df.global.world.map.region_z}
end

local function close_run(scan)
    if scan.count > 0 then
        scan.runs[#scan.runs + 1] = scan.count == 1 and scan.code
            or scan.code .. '*' .. scan.count
    end
    scan.count = 0
end

local function add(scan, code, count)
    if code ~= scan.code then
        close_run(scan)
        scan.code = code
    end
    scan.count = scan.count + count
end

-- The stone a level is cut in, read at a tile the player has seen. A level
-- nobody has seen into has none, or the file would tell what lies there.
local function stone_at(block, x, y)
    local origin = block.map_pos
    local biome = dfhack.maps.getRegionBiome(
        dfhack.maps.getTileBiomeRgn(origin.x + x, origin.y + y, origin.z))
    local layers = df.world_geo_biome.find(biome.geo_index).layers
    local layer = layers[block.designation[x][y].geolayer_index]
    local material = dfhack.matinfo.decode(0, layer.mat_index).material
    local color = df.global.world.raws.descriptors.colors[
        material.state_color.Solid]
    -- Whole numbers: where Windows writes decimals with a comma, so does Lua,
    -- and 0,5 is not JSON.
    local function whole(part) return math.floor(part * 255 + 0.5) end
    return {origin.z, material.state_name.Solid,
            whole(color.red), whole(color.green), whole(color.blue)}
end

local function read_block(scan, block)
    local hidden = 1 << df.tile_designation.hidden
    local magma = 1 << df.tile_designation.liquid_type
    local types, flags = {}, {}
    -- One fetch per column: indexing through `block` again for every tile
    -- took three times as long.
    for x = 0, 15 do
        types[x], flags[x] = block.tiletype[x], block.designation[x]
    end
    for y = 0, 15 do
        for x = 0, 15 do
            local flag = flags[x][y].whole
            if flag & hidden ~= 0 then
                add(scan, '?', 1)
            else
                local tile = types[x][y]
                local depth = flag & 7  -- flow_size, the lowest three bits
                local code = tostring(tile)
                if depth > 0 then
                    code = code .. (flag & magma ~= 0 and 'm' or 'w') .. depth
                end
                add(scan, code, 1)
                scan.seen = scan.seen + 1
                if not scan.kinds[tostring(tile)] then
                    local about = df.tiletype.attrs[tile]
                    scan.kinds[tostring(tile)] = {
                        name_of(df.tiletype_shape, about.shape),
                        name_of(df.tiletype_material, about.material),
                        name_of(df.tiletype_special, about.special)}
                end
                if not scan.stone then
                    scan.stone = {x = x, y = y}
                end
            end
        end
    end
    if scan.stone and not scan.stone_read then
        scan.stone_read = true
        -- A column of open sky may have no layer: then the level has no stone.
        local ok, stone = pcall(stone_at, block, scan.stone.x, scan.stone.y)
        if ok then
            scan.stones[#scan.stones + 1] = stone
        end
    end
end

-- Milliseconds, to the millisecond. Not dfhack.getTickCount: on Windows that
-- moves in steps of about 16, so a 4 ms budget was spent four times over.
local function now_ms()
    return math.floor(os.clock() * 1000)
end

-- Read blocks until `budget_ms` is spent, at least one. Each finished level is
-- handed to `write`. True once the whole map has been read.
function step(scan, budget_ms, write)
    local started = now_ms()
    repeat
        local block = dfhack.maps.getBlock(scan.x, scan.y, scan.z)
        if block then
            read_block(scan, block)
        else
            add(scan, '-', 256)
        end
        scan.x = scan.x + 1
        if scan.x == scan.bx then
            scan.x, scan.y = 0, scan.y + 1
        end
        if scan.y == scan.by then
            close_run(scan)
            write({z = scan.z, runs = table.concat(scan.runs, ' ')})
            scan.runs, scan.code, scan.count = {}, nil, 0
            scan.stone, scan.stone_read = nil, nil
            scan.y, scan.z = 0, scan.z + 1
        end
        local spent = now_ms() - started
    until scan.z == scan.bz or spent >= budget_ms
    local spent = now_ms() - started
    scan.frames = scan.frames + 1
    scan.busy_ms = scan.busy_ms + spent
    scan.slowest_ms = math.max(scan.slowest_ms, spent)
    return scan.z == scan.bz
end

-- The last line. Buildings the player cannot see are left out like their tiles.
function footer(scan)
    local buildings = {}
    for _, building in ipairs(df.global.world.buildings.all) do
        if dfhack.maps.isTileVisible(building.x1, building.y1, building.z) then
            buildings[#buildings + 1] = {
                name_of(df.building_type, building:getType()),
                building.x1, building.y1, building.x2, building.y2, building.z}
        end
    end
    return {done = true, year = dfhack.world.ReadCurrentYear(),
            tick = dfhack.world.ReadCurrentTick(), kinds = scan.kinds, stones = scan.stones,
            buildings = buildings}
end
