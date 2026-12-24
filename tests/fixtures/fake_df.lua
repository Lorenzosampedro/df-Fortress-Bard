-- A stand-in for Dwarf Fortress and DFHack, for tests/luahost.py.
--
-- Two habits of the real thing are copied on purpose, because the logger has
-- been hurt by each: reading a field a struct does not have RAISES, and DF
-- vectors count from 0.

console = {}
local function say(...)
    console[#console + 1] = table.concat({...}, '\t')
end
print = say

-- struct{a=1} raises on anything but `a`; list what may be nil in `maybe`.
function struct(fields, maybe)
    local allowed = {}
    for _, name in ipairs(maybe or {}) do allowed[name] = true end
    return setmetatable(fields, {__index = function(_, key)
        if allowed[key] or key == '_nothing' then return nil end
        error('Cannot read field ' .. tostring(key) .. ': not found', 2)
    end})
end

local Vector = {}
Vector.__index = function(self, key)
    if type(key) == 'number' then return rawget(self, 'items')[key + 1] end
end
Vector.__len = function(self) return #rawget(self, 'items') end
function vec(items) return setmetatable({items = items or {}}, Vector) end
function push(vector, value) table.insert(rawget(vector, 'items'), value) end

local plain_ipairs = ipairs
function ipairs(t)
    if getmetatable(t) ~= Vector then return plain_ipairs(t) end
    local items = rawget(t, 'items')
    return function(_, i)
        i = i + 1
        if items[i + 1] ~= nil then return i, items[i + 1] end
    end, t, -1
end

local function enum(...)
    local names = {}
    for i, name in plain_ipairs({...}) do
        names[i - 1], names[name] = name, i - 1
    end
    names[-1], names.NONE = 'NONE', -1
    return names
end

-- ---------------------------------------------------------------- the game
local function language(name) return {text = name} end

function figure(id, name, unit_id)
    local hf = struct({
        id = id, name = language(name), profession = 'Peasant', race = 0, unit_id = unit_id or -1,
        histfig_links = vec(), info = struct({
            relationships = struct{hf_visual = vec()}}, {'relationships'}),
    }, {'info'})
    world.figures[id] = hf
    return hf
end

function link(hf, kind, target)
    push(hf.histfig_links, struct{
        target_hf = target,
        getType = function() return df.histfig_hf_link_type[kind] end})
end

function feels(hf, target, love)
    push(hf.info.relationships.hf_visual, struct{
        histfig_id = target, core = struct{love = love}})
end

function memory(emotion, thought, year)
    return struct{type = df.emotion_type[emotion],
                  thought = df.unit_thought_type[thought], subthought = 7,
                  strength = 10, created_year = year, created_tick = 5}
end

function no_hit()
    return struct{item = -1, item_type = -1, item_subtype = -1, mattype = -1,
                  matindex = -1, shooter_item = -1, shooter_item_type = -1,
                  shooter_item_subtype = -1, shooter_mattype = -1,
                  shooter_matindex = -1}
end

function dwarf(id, name)
    local reports = {}
    for slot = 0, 2 do reports[slot] = vec() end
    local unit = struct{
        id = id, name = language(name), profession = 'Weaver', race = 0, caste = 0, civ_id = 255,
        birth_year = 50, birth_time = 0, hist_figure_id = 9000 + id,
        citizen = true, animal = false, pos = {id, 20, 30},
        flags1 = struct{merchant = false, diplomat = false},
        flags2 = struct{visitor = false, visitor_uninvited = false,
                        resident = false, slaughter = false, killed = false},
        counters = struct{death_cause = -1, death_id = -1},
        counters2 = struct{stored_fat = 100, hunger_timer = 0, thirst_timer = 0},
        relationship_ids = {[4] = -1}, last_hit = no_hit(),
        reports = struct{log = reports},
        job = struct({}, {'current_job'}),
        body = struct{blood_count = 10, blood_max = 10, infection_level = 0,
                      body_plan = struct{body_parts = vec()}, wounds = vec(),
                      components = struct{body_part_status = vec()}},
        status = struct({current_soul = struct{personality = struct({
            stress = 5, dreams = vec(), memories = struct{
                longterm = vec{memory('NONE', 'NONE', -1)},
                core_memories = vec()}}, {'memories'})}}, {'current_soul'}),
    }
    push(world.active, unit)
    world.units[id] = unit
    figure(unit.hist_figure_id, name, id)
    return unit
end

function die(unit)
    for i, other in plain_ipairs(rawget(world.active, 'items')) do
        if other == unit then table.remove(rawget(world.active, 'items'), i) break end
    end
    -- By the time DFHack reports a death, isCitizen() already says no.
    unit.citizen = false
    main_events.onUnitDeath.fortress_logger(unit.id)
end

-- A map of 2x1x3 blocks: rock nobody has seen, a floor with two tiles of magma
-- on it, and sky the game holds no block for. `map_reads` counts the blocks.
local function flags(whole)
    return struct{whole = whole, geolayer_index = 0}
end
function block(z)
    map_reads = (map_reads or 0) + 1
    if z == 2 then return nil end
    local types, marks = {}, {}
    for x = 0, 15 do
        types[x], marks[x] = {}, {}
        for y = 0, 15 do
            types[x][y] = 1
            marks[x][y] = flags(z == 0 and 1 << 9 or 0)
        end
    end
    if z == 1 then
        marks[3][0] = flags(1 << 21 | 7)
        marks[4][0] = flags(1 << 21 | 7)
        marks[5][0] = flags(2)
    end
    return struct{tiletype = types, designation = marks,
                  map_pos = {x = 0, y = 0, z = z}}
end

function new_world()
    world = {units = {}, figures = {}, active = vec(), reports = vec(),
             history = vec(), writings = vec(), artifacts = vec(),
             tick = 0, year = 100, mode = 'fort', record = {}}
    df.global = struct{
        world = struct{
            units = struct{active = world.active},
            artifacts = struct{all = world.artifacts},
            status = struct{reports = world.reports},
            history = struct{events = world.history},
            written_contents = struct{all = world.writings},
            buildings = struct{other = struct{SLAB = vec()}, all = vec{
                struct{x1 = 1, y1 = 2, x2 = 1, y2 = 2, z = 1,
                       getType = function() return 1 end},
                struct{x1 = 9, y1 = 9, x2 = 9, y2 = 9, z = 0,
                       getType = function() return 1 end}}},
            map = {x_count = 0, region_z = -29},
            world_data = struct{name = language('The World')},
            raws = struct{
                creatures = struct{all = vec{struct{
                    name = {[0] = 'dwarf'}, caste = vec{struct{description = 'short'}}}}},
                descriptors = struct{colors = {[0] = {red = 0.5, green = 0, blue = 1}}},
                itemdefs = struct{weapons = vec{struct{name = 'spear'}}}},
        },
        plotinfo = struct{
            site_id = 1, group_id = 425,
            main = struct{fortress_site = struct{name = language('Axe')},
                          fortress_entity = struct{name = language('The Group'), id = 425}},
            tasks = struct{wealth = struct{
                total = 100, weapons = 1, armor = 2, furniture = 3, other = 4,
                architecture = 5, displayed = 6, held = 7, imported = 8,
                offered = 9, exported = 10}}},
    }
end

local function finder(table_name)
    return {find = function(id) return world[table_name][id] end}
end
df = {
    unit = finder('units'), historical_figure = finder('figures'),
    item = {find = function(id) return id == 3 and {id = 3} or nil end},
    incident = {find = function() end}, report = {find = function(id)
        for _, report in ipairs(world.reports) do
            if report.id == id then return report end
        end
    end},
    unit_report_type = {Combat = 0, Sparring = 1, Hunting = 2},
    unit_relationship_type = {LastAttacker = 4},
    histfig_hf_link_type = enum('MOTHER', 'FATHER', 'SPOUSE', 'CHILD'),
    goal_type = enum('STAY_ALIVE', 'CRAFT_A_MASTERWORK'),
    emotion_type = enum('ACCEPTANCE', 'GRIEF'),
    unit_thought_type = enum('Conflict', 'WitnessDeath'),
    personality_facet_type = enum('ANXIETY'), value_type = enum('LAW'),
    building_type = enum('Chair', 'Bed'),
    tiletype = {attrs = {[1] = {shape = 0, material = 0, special = 0}}},
    tiletype_shape = enum('FLOOR'), tiletype_material = enum('STONE'),
    tiletype_special = enum('SMOOTH'),
    tile_designation = {hidden = 9, liquid_type = 21},
    world_geo_biome = {find = function()
        return {layers = {[0] = {mat_index = 0}}} end},
    item_type = enum('BAR', 'WEAPON'), death_type = enum('OLD_AGE', 'STRUCK_DOWN'),
    history_event_type = {HIST_FIGURE_DIED = 3},
    written_content_type = enum('Manual', 'Poem'),
    announcement_type = enum('BIRTH_CITIZEN'),
}

-- ---------------------------------------------------------------- DFHack
COLOR_LIGHTGREEN = 10
SC_WORLD_LOADED, SC_WORLD_UNLOADED, SC_MAP_LOADED, SC_MAP_UNLOADED = 0, 1, 2, 3
dfhack_flags = {module = true}

local clock, timers, loaded = 0, {}, false
save_changed = 0
local function citizens()
    local found = {}
    for _, unit in ipairs(world.active) do
        if unit.citizen then found[#found + 1] = unit end
    end
    return found
end
dfhack = {
    println = say, printerr = function(...) say('ERROR', ...) end,
    df2utf = function(s) return s end,
    getTickCount = function() clock = clock + 1 return clock end,
    getDFVersion = function() return 'v0.53.15 win64 STEAM' end,
    getDFHackVersion = function() return '53.15-r2' end,
    getSavePath = function() return loaded and 'save/region1' or nil end,
    isMapLoaded = function() return loaded end,
    findScript = function(name) return SCRIPT_DIR .. '/' .. name .. '.lua' end,
    onStateChange = {},
    timeout = function(time, mode, fn)
        if mode == 'ticks' and not loaded then return nil end
        timers[#timers + 1] = {due = clock_ticks + (mode == 'ticks' and time or 0),
                               mode = mode, fn = fn}
    end,
    filesystem = {
        mtime = function() return save_changed end,
        listdir = function() return {} end, isdir = function() return true end,
        mkdir_recursive = function() return true end},
    random = {new = function() return {random = function(_, n)
        drawn = (drawn or 0) + 1
        return (drawn * 7919) % n end} end},
    translation = {translateName = function(name) return name.text end},
    persistent = {
        getSiteData = function(key) return memory_record[key] end,
        saveSiteData = function(key, data)
            if cannot_sign then error('unable to save data in key') end
            memory_record[key] = data
        end},
    world = {
        isFortressMode = function() return world.mode == 'fort' end,
        ReadWorldFolder = function() return 'region1' end,
        ReadCurrentYear = function() return world.year end,
        ReadCurrentMonth = function() return world.tick // 33600 end,
        ReadCurrentTick = function() return world.tick end},
    units = {
        getCitizens = citizens,
        getReadableName = function(unit)
            return unit.name.text .. ', ' .. unit.profession end,
        getPosition = function(unit) return table.unpack(unit.pos) end,
        isCitizen = function(unit) return unit.citizen end,
        isAnimal = function(unit) return unit.animal end,
        getStressCutoffs = function() return {[0] = 50000, 25000} end},
    items = {getDescription = function() return 'iron spear' end},
    matinfo = {decode = function()
        return {toString = function() return 'iron' end, material = {
            state_color = {Solid = 0}, state_name = {Solid = 'gabbro'}}} end},
    maps = setmetatable({getTileFlags = function() return {outside = false} end,
                         getSize = function() return 2, 1, 3 end,
                         getBlock = function(_, _, z) return block(z) end,
                         getTileBiomeRgn = function() return 0, 0 end,
                         getRegionBiome = function() return {geo_index = 0} end,
                         isTileVisible = function(_, _, z) return z > 0 end},
                        {__index = function() return function() end end}),
}
clock_ticks, memory_record = 0, {}

local internal = dofile(HACK_DIR .. '/lua/json/internal.lua')
package.loaded.json = {encode = function(data, options)
    return internal:encode(data, nil, options)
end}
main_events = {eventType = {}, enableEvent = function() end,
               onUnitNewActive = {}, onUnitDeath = {}, onItemCreated = {},
               onReport = {}, onInvasion = {}}
package.loaded['plugins.eventful'] = main_events

local scripts = {}
local function run_script(name)
    local env = scripts[name] or setmetatable({}, {__index = _G})
    scripts[name] = env
    assert(loadfile(SCRIPT_DIR .. '/' .. name .. '.lua', 't', env))()
    return env
end
function reqscript(name)
    if scripts[name] then return scripts[name] end
    local env = run_script(name)
    if name == 'fortress_logger_common' then env.LOG_DIR = LOGS end
    return env
end
function logger() return run_script('fortress-logger') end

-- ---------------------------------------------------------------- playing
local function announce(code)
    for _, handler in pairs(dfhack.onStateChange) do handler(code) end
end
local function fire(until_tick)
    while true do
        local best
        for i, timer in plain_ipairs(timers) do
            if timer.due <= until_tick and (not best or timer.due < timers[best].due) then
                best = i
            end
        end
        if not best then return end
        local timer = table.remove(timers, best)
        world.tick = world.tick + (timer.due - math.min(timer.due, clock_ticks))
        clock_ticks = math.max(clock_ticks, timer.due)
        timer.fn()
    end
end
-- `on_load` false: a machine with no onMapLoad.init line.
function load_game(save, on_load)
    memory_record = {}
    for key, value in pairs(save and save.record or {}) do memory_record[key] = value end
    if save then world.tick, world.year = save.tick, save.year end
    announce(SC_WORLD_LOADED)
    loaded = true
    announce(SC_MAP_LOADED)
    if on_load ~= false then logger() end
    fire(clock_ticks)
end
function save_game()
    save_changed = save_changed + 1
    local record = {}
    for key, value in pairs(memory_record) do record[key] = value end
    return {record = record, tick = world.tick, year = world.year}
end
function quit_game()
    loaded = false
    announce(SC_MAP_UNLOADED)
    announce(SC_WORLD_UNLOADED)
    local kept = {}
    for _, timer in plain_ipairs(timers) do
        if timer.mode == 'frames' then kept[#kept + 1] = timer end
    end
    timers = kept
end
function pass(ticks)
    local target = clock_ticks + ticks
    fire(target)
    world.tick = world.tick + (target - clock_ticks)
    clock_ticks = target
end
new_world()
