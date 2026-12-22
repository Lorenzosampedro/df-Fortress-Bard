-- fortress_logger_lives.lua
-- Who a dwarf loves, hates, dreams of being and cannot forget, and what
-- finally killed them.
--
-- Stateless, like the art, terrain and census modules (GOTCHAS.md, reqscript).
-- "Only what changed" needs a memory, and that memory belongs to
-- fortress-logger.lua: each reader here returns its finding with a signature
-- the caller can compare, or takes the table of what was already told.
--
-- Written against DFHack 53.15-r2 and df-structures 4955a648. Everything here
-- was read in the source and NONE of it has been tried in the game yet, so
-- the caller runs each function behind `safely`.
--@module = true

local common = reqscript('fortress_logger_common')

local function name_or_nil(name)
    return (name and name ~= '') and name or nil
end

-- {hf, name, race_name} of a historical figure; {hf} alone if DF forgot it.
--
-- Without the ", Profession" DFHack ends the name with: the one in the history
-- is as old as the figure's last entry there. In play a stonecutter of years'
-- standing came out as "Peasant".
--
-- dfhack.units.getReadableName accepts a historical_figure as well as a unit:
-- memorial_payload in fortress-logger.lua already relies on that in play.
function figure(hf_id)
    if not hf_id or hf_id == -1 then
        return nil
    end
    local hf = df.historical_figure.find(hf_id)
    if not hf then
        return {hf = hf_id}
    end
    return {
        hf = hf_id,
        name = name_or_nil((dfhack.units.getReadableName(hf)
                            :gsub(', [^,]*$', ''))),
        race_name = common.race_name_of(hf.race),
    }
end

-- Family, faith and masters, from the world's own record.
--
-- Sources: df.history_figure.xml:1070 (historical_figure.histfig_links, a
-- vector of histfig_hf_link), :944 (target_hf), :949 (getType, a
-- histfig_hf_link_type, df.d_basics.xml:4670). scripts/gui/family-affairs.lua
-- walks the same vector.
function family_of(hf)
    local family, signature = {}, {}
    for _, link in ipairs(hf.histfig_links) do
        local entry = figure(link.target_hf)
        if entry then
            entry.type = df.histfig_hf_link_type[link:getType()]
            family[#family + 1] = entry
            signature[#signature + 1] = tostring(entry.type) .. entry.hf
        end
    end
    return family, table.concat(signature, ' ')
end

-- The steps DF's own relationship screen names, from the comment on
-- core_hf_relationshipst.love (df.history_figure.xml:483): hatred to -75,
-- dislike to -50, acquaintance to 49, friend to 74, close friend to 99,
-- kindred spirit at 100. Acquaintances are left out; there are hundreds.
local function love_step(love)
    if love >= 100 then return 3 end
    if love >= 75 then return 2 end
    if love >= 50 then return 1 end
    if love <= -100 then return -3 end
    if love <= -75 then return -2 end
    if love <= -50 then return -1 end
    return 0
end

-- Friends and enemies. `love` is the raw number; the signature holds only the
-- step, so a friendship that drifts by a point a day is not written daily.
--
-- Sources: historical_figure.info (df.history_figure.xml:1072) .relationships
-- (:810) .hf_visual (:774), each with histfig_id (:495) and core.love (:483).
function bonds_of(hf)
    local bonds, signature = {}, {}
    local known = hf.info and hf.info.relationships
    if not known then
        return bonds, ''
    end
    for _, other in ipairs(known.hf_visual) do
        local love = other.core.love
        local step = love_step(love)
        if step ~= 0 then
            local entry = figure(other.histfig_id)
            if entry then
                entry.love = love
                bonds[#bonds + 1] = entry
                signature[#signature + 1] = entry.hf .. ':' .. step
            end
        end
    end
    return bonds, table.concat(signature, ' ')
end

-- What they hope for, and whether it came true.
--
-- Sources: unit_personality.dreams (df.personality.xml, original name `goal`),
-- a vector of personality_goalst with `type` (goal_type, df.d_basics.xml:1363)
-- and flags.accomplished (:1339).
function dreams_of(unit)
    local dreams, signature = {}, {}
    for _, dream in ipairs(unit.status.current_soul.personality.dreams) do
        local entry = {
            type = df.goal_type[dream.type],
            accomplished = dream.flags.accomplished,
        }
        dreams[#dreams + 1] = entry
        signature[#signature + 1] = tostring(entry.type)
                                    .. tostring(entry.accomplished)
    end
    return dreams, table.concat(signature, ' ')
end

-- The memories that stay, each told once: `told` is the caller's table.
--
-- Long-term and core memories only. The short-term ones and the daily moods
-- turn over by the dozen per dwarf per day.
--
-- Sources: unit_personality.memories -> personality_memory_handlerst
-- (df.personality.xml): `longterm`, a static array of 8 unit_emotion_memory,
-- and `core_memories`, pointers whose `.memory` is the same struct beside the
-- facet or value it changed. created_year/created_tick date the memory;
-- `year` is when it was last dwelt on, so it cannot identify one.
-- An unused slot has no thought (unit_thought_type.None, -1).
function memories_of(unit, told)
    local fresh = {}
    local kept = unit.status.current_soul.personality.memories
    if not kept then
        return fresh
    end
    local function add(kind, memory, changed)
        if memory.thought == -1 or memory.type == -1 then
            return
        end
        local key = table.concat({kind, memory.type, memory.thought,
                                  memory.subthought, memory.created_year,
                                  memory.created_tick}, ' ')
        if told[key] then
            return
        end
        told[key] = true
        local entry = changed or {}
        entry.kind = kind
        entry.emotion = df.emotion_type[memory.type]
        entry.thought = df.unit_thought_type[memory.thought]
        entry.subthought = memory.subthought
        entry.strength = memory.strength
        entry.year = memory.created_year
        entry.tick = memory.created_tick
        fresh[#fresh + 1] = entry
    end
    for _, memory in ipairs(kept.longterm) do
        add('longterm', memory)
    end
    for _, core in ipairs(kept.core_memories) do
        local changed = {}
        if core.changed_facet ~= -1 then
            changed.facet = df.personality_facet_type[core.changed_facet]
            changed.before, changed.after = core.facet_old, core.facet_new
        elseif core.changed_value ~= -1 then
            changed.value = df.value_type[core.changed_value]
            changed.before, changed.after = core.value_old, core.value_new
        end
        add('core', core.memory, changed)
    end
    return fresh
end

-- One item of a killing: {type, name, material}, or nil when there was none.
local function item_of(item_id, item_type, subtype, mat_type, mat_index)
    local kind = df.item_type[item_type]
    if not kind or kind == 'NONE' then
        return nil
    end
    local found = {type = kind}
    -- The item itself while it exists, else the name of its kind: the order
    -- scripts/deathcause.lua uses, down to getDescription's arguments.
    local item = item_id ~= -1 and df.item.find(item_id) or nil
    if item then
        found.item_id = item_id
        found.name = name_or_nil(dfhack.items.getDescription(item, 0, false))
    elseif kind == 'WEAPON' and subtype >= 0 then
        local def = df.global.world.raws.itemdefs.weapons[subtype]
        found.name = def and name_or_nil(def.name)
    end
    local material = mat_type ~= -1
        and dfhack.matinfo.decode(mat_type, mat_index) or nil
    found.material = material and material:toString() or nil
    return found
end

-- The weapon, and the bow that shot it. `hit` is either unit.last_hit
-- (df.unit.xml:2735) or the `weapon` of a death in the world's history
-- (df.history_event.xml:749): two compounds with the same ten fields.
function weapon_of(hit)
    local weapon = item_of(hit.item, hit.item_type, hit.item_subtype,
                           hit.mattype, hit.matindex)
    local shooter = item_of(hit.shooter_item, hit.shooter_item_type,
                            hit.shooter_item_subtype, hit.shooter_mattype,
                            hit.shooter_matindex)
    if shooter then
        weapon = weapon or {}
        weapon.shot_from = shooter
    end
    return weapon
end

-- The world's record of a death here, or nil for any other history event.
--
-- history_event_hist_figure_diedst (df.history_event.xml:742) names the slayer
-- even when they left alive, which nothing on the unit does. The world goes on
-- making history elsewhere, so only this fort's site counts
-- (plotinfo.site_id, df.plotinfo.xml:894).
function death_record_of(event)
    if event:getType() ~= df.history_event_type.HIST_FIGURE_DIED
            or event.site ~= df.global.plotinfo.site_id then
        return nil
    end
    local slayer = figure(event.slayer_hf) or {}
    return {
        victim_hf = event.victim_hf,
        slayer_hf = slayer.hf,
        slayer_name = slayer.name,
        slayer_race_name = slayer.race_name
            or common.race_name_of(event.slayer_race),
        cause = df.death_type[event.death_cause],
        weapon = weapon_of(event.weapon),
        died_year = event.year,
        died_tick = event.seconds,
    }
end

-- A book, poem or song by somebody of this fort, or nil.
-- Source: df.written_content.xml:2.
function writing_of(content)
    local author = df.historical_figure.find(content.author)
    local unit = author and df.unit.find(author.unit_id)
    if not unit or not dfhack.units.isCitizen(unit) then
        return nil
    end
    return {
        written_content_id = content.id,
        title = name_or_nil(content.title),
        form = df.written_content_type[content.type],
        author_hf = content.author,
        author_unit_id = unit.id,
        author_name = name_or_nil(dfhack.units.getReadableName(unit)),
    }
end

-- The eleven figures behind the wealth screen, as DF last worked them out.
-- Source: plotinfo.tasks (df.plotinfo.xml:852) .wealth (df.report.xml:30-41).
function wealth_payload()
    local wealth = df.global.plotinfo.tasks.wealth
    return {
        total = wealth.total,
        weapons = wealth.weapons,
        armor = wealth.armor,
        furniture = wealth.furniture,
        other = wealth.other,
        architecture = wealth.architecture,
        displayed = wealth.displayed,
        held = wealth.held,
        imported = wealth.imported,
        offered = wealth.offered,
        exported = wealth.exported,
    }
end
