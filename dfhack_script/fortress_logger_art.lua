-- fortress_logger_art.lua
-- Reading what DF engraved on an artifact: its decorations, its art images,
-- and what the depicted historical event commemorates.
--
-- Split out of fortress-logger.lua, which had reached 2,720 lines. The seam
-- is not "art code is a lot of lines" -- it is that ALL of this is pure
-- lookup. Nothing here opens the log file, writes an event, or keeps state
-- between calls; every function takes a DF object and returns a table. The
-- sweep that owns `artifact_image_seen` and calls write_event deliberately
-- stayed behind in fortress-logger.lua.
--
-- That division is load-bearing, not tidiness. See GOTCHAS.md: reqscript
-- rebuilds a module's environment whenever the file's mtime changes and
-- hands back a NEW table, so a module that owns mutable state can have that
-- state silently reset (or read through a stale handle) mid-session. A
-- module of pure functions cannot suffer that -- the worst a reload costs is
-- re-running the definitions. So state stays with the one script that owns
-- the session, and the modules stay stateless.
--
-- Exports only the three functions fortress-logger.lua actually calls
-- (improvements_of, art_description_of, artifact_image_payloads). Everything
-- else stays local: they are the internals of this file, and a global here
-- is reachable from every script in the DFHack process.
--
-- DFHack version this was written against: 53.15-r2. The API citations moved
-- with the code they document.
--
-- Source for the module mechanism: docs/dev/Lua API.rst, "Importing scripts"
-- -- the `--@module = true` line must begin the line with no leading
-- whitespace, and side-effecting code must sit behind dfhack_flags.module.
-- There is no side-effecting code in this file, so there is nothing to
-- guard: it defines functions and one resolver table and stops.
--@module = true

local common = reqscript('fortress_logger_common')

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
function improvements_of(item)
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
function art_description_of(item)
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
                slayer_race = common.race_name_of(event.slayer_race),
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
-- events make the retry per-improvement instead: see IMPLEMENTED.md phase 11.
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
function artifact_image_payloads(item, captured, skip)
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
