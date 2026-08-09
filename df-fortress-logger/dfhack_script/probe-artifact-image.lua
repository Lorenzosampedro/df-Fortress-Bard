-- One-shot diagnostic: why does artifact_image never resolve a scene?
--
-- Read-only. Writes nothing to the session log and changes no game state.
--
-- ROUND 1 (2026-08-08) asked whether the image ids were missing because the
-- logger picked the wrong improvement, or because they weren't assigned yet
-- at onItemCreated. The answer was neither-and-both:
--
--   * Bracelet 141193 logged image_id = -1 at creation. This probe, run
--     later on the SAME improvement[0], read image.id=3 image.subid=173.
--     So the ids ARE populated -- just not yet when onItemCreated fires.
--   * Separately, df.art_image.find(id, subid) RAISED on every one of the
--     ~40 valid id pairs found. Not one succeeded. So the accessor phase 10
--     switched to is wrong independently of the timing problem.
--
-- The id distribution is the tell: image.id only ever took the values 0..3
-- across 133 artifacts while subid ran 0..499. That is a chunk id plus a
-- member index, matching the original-name attributes df-structures gives
-- those fields (art_image_chunk_id / art_image_chunk_member) -- not two
-- arguments to one find().
--
-- ROUND 2 (this version) tests the candidate replacement before it goes
-- anywhere near fortress-logger.lua, per this project's rule about trying
-- unverified DFHack calls in the console first. It runs BOTH accessors on
-- the same ids and prints which one works:
--
--   OLD: df.art_image.find(id, subid)
--   NEW: df.art_image_chunk.find(id).images[subid].art_image
--        (the traversal the pre-phase-10 code hand-rolled; .images[n] is an
--        art_image_chunk_memberst wrapper whose single field is .art_image,
--        per df.art_image.xml -- see fortress-logger.lua's own note)
--
-- Usage, with the fort loaded:
--     probe-artifact-image            -- every artifact currently in world
--     probe-artifact-image 141193     -- one specific item id
--     probe-artifact-image chunks     -- loaded-chunk census only, one line
--
-- The `chunks` form exists for the experiment described below: run it, do
-- something in-game, run it again, and see whether the loaded set moved.
--
-- Output is deliberately quiet: artifacts with no ART_IMAGE improvement are
-- counted, not listed. Round 1 printed all 133 and buried the finding.

local arg = ({...})[1]
-- `probe-artifact-image chunks` prints only the loaded-chunk census and
-- stops. The full sweep prints ~40 lines, which is too much to run over and
-- over while watching whether the loaded set changes -- and watching it
-- change is currently the whole question.
local chunks_only = (arg == 'chunks')
local target_id = tonumber(arg)

local function artifact_items()
    local items = {}
    if target_id then
        local item = df.item.find(target_id)
        if item then table.insert(items, item) end
        return items
    end
    for _, record in ipairs(df.global.world.artifacts.all) do
        if record.item then table.insert(items, record.item) end
    end
    return items
end

local function describe(item)
    local ok, name = pcall(dfhack.items.getReadableDescription, item)
    return ok and name or ('item #' .. tostring(item.id))
end

-- Copied verbatim from fortress-logger.lua so the probe exercises the real
-- calling convention: getName takes a pre-allocated native string by
-- reference, not a Lua string.
local function render(obj, ...)
    local args = {...}
    return dfhack.with_temp_object(df.new('string'), function(str)
        obj:getName(str, table.unpack(args))
        return str.value
    end)
end

-- The accessor phase 10 switched to, and which has never once succeeded.
local function lookup_old(id, subid)
    return df.art_image.find(id, subid)
end

-- The chunk-then-member traversal. Each step is separated so a failure
-- says WHICH hop broke rather than just "raised" -- if chunks turn out not
-- to be loaded at all, that is a different problem from the wrapper field
-- being named something else.
local function lookup_new(id, subid)
    local chunk = df.art_image_chunk.find(id)
    if not chunk then return nil, 'chunk not found' end
    local member = chunk.images[subid]
    if not member then return nil, 'no images[' .. tostring(subid) .. ']' end
    local image = member.art_image
    if not image then return nil, 'member has no .art_image' end
    return image, nil
end

print('--- probe-artifact-image ---')

-- WHAT CHUNKS ARE ACTUALLY IN MEMORY RIGHT NOW.
--
-- This exists because two runs of this probe, with an identical lookup
-- path, gave opposite answers minutes apart: 39 of 54 images resolved on
-- the first run and 0 of 54 on the second, every failure being
-- art_image_chunk.find() returning nil. The first run had just followed a
-- strange mood completing and the game announcing new artifacts.
--
-- If the loaded set below is empty (or missing the chunk ids the artifacts
-- reference), art image chunks are paged in on demand and freed again --
-- which would mean the scene is readable only in a window around the
-- moment DF itself needs it, and NO amount of retrying later fixes it.
-- That is a very different constraint from "old chunks live on disk", and
-- it decides whether a deferred re-read is viable at all.
--
-- world.art_image_chunks is read behind pcall: it is the one field here
-- this project has not exercised before.
-- CORRECTION: the first version of this census read only
-- df.global.world.art_image_chunks, found it empty, and that was reported as
-- evidence that chunks get freed. It is not evidence of anything. A run of
-- this probe resolved 39 images through df.art_image_chunk.find(), which
-- cannot be searching an empty vector -- so that field is simply not the
-- container find() uses. An always-empty reading is a broken instrument, and
-- a broken instrument that agrees with your hypothesis is the worst kind.
-- Several candidates are tried below; whichever is non-empty is the real one.
-- Residency is measured with df.art_image_chunk.find() itself rather than by
-- reading some container, because that is the call whose success we actually
-- care about, and because two attempts to find the right container failed:
-- world.art_image_chunks exists but `#` raises on it (it is not a vector),
-- and world.world_data.art_image_chunks does not resolve at all. Guessing at
-- storage was the wrong instinct -- ask the accessor.
do
    local resident, absent = {}, 0
    for id = 0, 15 do
        local ok, chunk = pcall(function() return df.art_image_chunk.find(id) end)
        if ok and chunk then
            table.insert(resident, tostring(id))
        else
            absent = absent + 1
        end
    end
    if #resident > 0 then
        print(('chunks resident now: %s   (of ids 0-15)')
              :format(table.concat(resident, ', ')))
    else
        print('chunks resident now: NONE of ids 0-15')
    end
end
print('')

if chunks_only then return end

local items = artifact_items()
if #items == 0 then
    print('No artifacts found. (If you passed an item id, it may not exist.)')
    return
end

local stats = {
    artifacts = #items,
    without_image = 0,
    improvements = 0,
    sentinel = 0,
    old_ok = 0,
    old_failed = 0,
    new_ok = 0,
    new_failed = 0,
}
local first_scene = nil

for _, item in ipairs(items) do
    local lines = {}

    if df.item_constructed:is_instance(item) then
        for index, imp in ipairs(item.improvements) do
            if df.itemimprovement_art_imagest:is_instance(imp) then
                stats.improvements = stats.improvements + 1

                local ok, id, subid = pcall(function()
                    return imp.image.id, imp.image.subid
                end)

                if not ok then
                    table.insert(lines, ('  improvement[%d]: reading imp.image RAISED'):format(index))
                elseif not id or id < 0 then
                    stats.sentinel = stats.sentinel + 1
                    table.insert(lines, ('  improvement[%d]: id=-1 (DF sentinel, no image)'):format(index))
                else
                    local old_ok = pcall(lookup_old, id, subid)
                    if old_ok then stats.old_ok = stats.old_ok + 1
                    else stats.old_failed = stats.old_failed + 1 end

                    local nok, image_or_err, why = pcall(lookup_new, id, subid)
                    local image = nok and image_or_err or nil
                    local note
                    if not nok then
                        note = 'RAISED'
                        stats.new_failed = stats.new_failed + 1
                    elseif not image then
                        note = why or 'nil'
                        stats.new_failed = stats.new_failed + 1
                    else
                        stats.new_ok = stats.new_ok + 1
                        local eok, count = pcall(function() return #image.elements end)
                        note = eok and (tostring(count) .. ' elements') or 'elements unreadable'

                        -- Capture one real scene so the payoff is visible,
                        -- not just a success count.
                        --
                        -- These calls mirror fortress-logger.lua EXACTLY,
                        -- deliberately: the point is to find out whether the
                        -- logger will work once the accessor is fixed, not
                        -- whether some other spelling would. Round 2 of this
                        -- probe got "getName raised" here purely because the
                        -- probe passed the image as the second argument for
                        -- an element -- elements take (str, definite,
                        -- full_desc, do_markup) and only PROPERTIES take the
                        -- image. That was the probe being wrong about the
                        -- logger, which is precisely the failure a probe
                        -- that diverges from the real call invites.
                        if not first_scene and eok and count > 0 then
                            local rendered = {}

                            local eok2, eerr = pcall(function()
                                for _, element in ipairs(image.elements) do
                                    table.insert(rendered,
                                        render(element, true, true, false))
                                end
                            end)
                            if not eok2 then
                                first_scene = 'elements RAISED: ' .. tostring(eerr)
                            end

                            local props = {}
                            local pok, perr = pcall(function()
                                for _, property in ipairs(image.properties) do
                                    table.insert(props,
                                        render(property, image, true, false))
                                end
                            end)

                            if eok2 then
                                first_scene = table.concat(rendered, ', ')
                                if pok then
                                    if #props > 0 then
                                        first_scene = first_scene ..
                                            '   [properties: ' ..
                                            table.concat(props, ', ') .. ']'
                                    end
                                else
                                    first_scene = first_scene ..
                                        '   [properties RAISED: ' ..
                                        tostring(perr) .. ']'
                                end
                            end
                        end
                    end

                    table.insert(lines, ('  improvement[%d]: id=%d subid=%d | old=%s | new=%s')
                        :format(index, id, subid, old_ok and 'ok' or 'RAISED', note))
                end
            end
        end
    end

    if #lines == 0 then
        stats.without_image = stats.without_image + 1
    else
        print('')
        print('== ' .. describe(item) .. '  [item ' .. tostring(item.id) .. ']')
        for _, line in ipairs(lines) do print(line) end
    end
end

print('')
print('--- summary ---')
print(('artifacts inspected      %d  (%d with no ART_IMAGE improvement)')
      :format(stats.artifacts, stats.without_image))
print(('ART_IMAGE improvements   %d  (%d hold DF\'s -1 sentinel)')
      :format(stats.improvements, stats.sentinel))
print(('OLD df.art_image.find    %d ok / %d failed'):format(stats.old_ok, stats.old_failed))
print(('NEW chunk traversal      %d ok / %d failed'):format(stats.new_ok, stats.new_failed))
if first_scene then
    print('')
    print('first scene rendered: ' .. tostring(first_scene))
end
print('')
if stats.new_ok > 0 and stats.old_ok == 0 then
    print('VERDICT: the chunk traversal is correct and find(id, subid) is not.')
    print('  -> restore it in fortress-logger.lua.')
    print('  Chunks that report "chunk not found" are not a bug: DF keeps')
    print('  older art_image_*.dat chunks on disk, which is what the')
    print('  logger\'s existing chunk_not_loaded reason already describes.')
elseif stats.new_ok == 0 and stats.old_ok == 0 then
    print('VERDICT: nothing resolved on THIS run.')
    print('  Compare against the loaded-chunk line at the top. The chunk')
    print('  traversal resolved 39/54 on an earlier run with the same code,')
    print('  so a zero here is evidence about WHEN chunks are in memory,')
    print('  not evidence that the traversal is wrong. If no chunks are')
    print('  loaded, a deferred re-read cannot work either and the scene is')
    print('  only readable in whatever window DF itself needs it.')
else
    print('VERDICT: mixed -- read the per-artifact lines above before changing')
    print('  anything. A partial success is a different story from either.')
end
