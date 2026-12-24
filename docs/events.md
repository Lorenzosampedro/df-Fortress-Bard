# Event reference

Every event type the logger captures, what its payload carries, and — where
it matters — why a field is shaped the way it is rather than the obvious
alternative.

[← Back to the README](../README.md)

## Log line envelope

Every JSONL line shares a common envelope:

```json
{
  "tick": 123456,
  "year": 250,
  "season": "autumn",
  "event_type": "unit_death",
  "payload": { "unit_id": 42, "cause": "..." }
}
```

`tick` is ticks-since-start-of-the-current-year (`dfhack.world.ReadCurrentTick()`),
not an absolute counter — it resets every year, so anything computing a
duration across a year boundary needs to combine `year` and `tick` itself.

**One `event_type` is not final on disk.** Announcement-derived events are
written as `"event_type": "report"` with the DF category in
`payload.report_type`, and `analysis/schema.py` resolves them to a
specific type (`ghost_attack`, `combat_strike`, …) as each line is parsed.
Anything reading the JSONL directly rather than through `ingest.py` has to
do that itself — see **Fort reports** below. Logs written before phase 7
carry the specific `event_type` already and pass through untouched, so
both formats reach the rest of the pipeline identically.

## Event types implemented so far

**`unit_arrival`** (from `eventful.onUnitNewActive`) — fires for any unit
becoming active: migrants, born-in-fort, visitors, merchants, diplomats,
wildlife, invaders. The Lua script logs raw fields only; deciding *which*
of those categories an arrival belongs to is left to Python
(`analysis/schema.py`, phase 3+), not decided in Lua. Payload: `unit_id`,
`name`, `race`, `caste`, `race_description` (species/caste flavor text
from the creature raws, e.g. "This gigantic reptilian is often mistaken
for a wingless dragon..." — logged for every arrival, not just notable
ones), `race_name` (readable species name from the raws, e.g. "dwarf" —
without it the raw integer `race` id is unresolvable later, since the raws
live in the game process and never reach the JSONL), `civ_id`,
`birth_year`, `birth_time`, `is_visitor`, `is_visitor_uninvited`,
`is_merchant`, `is_diplomat`, `is_resident`, `is_citizen`, `is_animal`.

The last two matter more than they look: the visitor/merchant/diplomat
flags are all false for a wandering vulture and a tame camel just as they
are for a real migrant, so without `is_citizen`/`is_animal`
(`dfhack.units.isCitizen`/`isAnimal`) Python cannot tell a migrant wave
from local wildlife — and in real logged data it didn't.

**`population_change`** (checked from the same `onUnitNewActive`/
`onUnitDeath` handlers, only written when the count actually differs from
the last-logged value) — DF's own notion of population
(`dfhack.units.getCitizens()`, "all living, sane citizens and residents
currently on the map"), not reconstructed from arrivals minus deaths.
Deliberately not derived in Python: that would need correctly classifying
every arrival as citizen-or-not and would miss things this project
doesn't otherwise log (kidnapping, emigration) — asking DFHack directly
sidesteps both. Payload: `population`, `previous`.

**`fort_terrain`** (once per session, on the first daily sweep) — the ground
the fort stands on, which never changes and so needs no re-emission within a
sitting. Payload: `x_count`/`y_count`/`z_count` (the map's own dimensions),
`sample_step`, `tiles_sampled`, and `regions` — one entry per world region the
embark sits across, each with `biome_type` (DF's readable caption, e.g.
"Temperate Freshwater Marsh"), `biome` (the enum key, for joining),
`region_name`/`region_english`/`region_type`, and the raw worldgen numbers
`elevation`, `rainfall`, `vegetation`, `temperature` (Urists; 10000 = 0 °C),
`evilness`, `drainage`, `volcanism`, `savagery`, `salinity`, plus `samples`
(how many grid points landed in that region). Sampled one point per 16×16 map
block, because a tile's biome is a per-tile index into its block's region
table — a single read at the map corner would name one region and miss the
rest.

**`citizen_census`** (once per in-game day, on the same sweep) — every
citizen's raw stress. Payload: `population`, `soulless`, `stress_cutoffs`
(read live from `dfhack.units.getStressCutoffs()` so a census is binned by the
scale of the DFHack that took it), and the parallel arrays `unit_ids` and
`stress`.

Raw stress rather than `dfhack.units.getStressCategory()`, deliberately: that
function returns the *middle* category for a unit with no soul, so a soulless
dwarf would be indistinguishable in the log from a genuinely content one.
Binning happens in Python, transcribed from DFHack's own algorithm, and the
soulless are counted separately rather than given a mood.

**`level_activity`** (twelve passes per in-game day, written as one event) —
where the fort spends its time. Payload: `samples` (passes in this flush),
`sample_ms` (their measured cost), `reason`, and the parallel arrays `z`,
`present`, `working` (citizens holding a job) and `outside` (citizens standing
on a tile with sky above it).

Sampled twelve times a day rather than once because the daily timer fires at
the *same time of day* forever: a once-a-day sample is not merely noisy, it is
systematically biased to whatever hour it lands on, and nothing in the output
would show it. `outside` is what lets Python find the surface — DF has no
surface-level field and DFHack no call for one, so depth is derived from the
sky-view tile bit or it is not claimed at all.

**`unit_death`** (from `eventful.onUnitDeath`) — payload: `unit_id`,
`hist_figure_id` (when the world remembers this creature), `name`, `race`,
`race_name`, `caste`, `civ_id`, `birth_year`,
`death_year`, `cause_id`/`cause`/`cause_source`,
`killer_unit_id`/`killer_race`/`killer_race_name` (if a killer was
recorded), `marked_for_slaughter`, `was_killed`, `autopsy`, `is_citizen`,
`is_animal`. All resolved at the time of death, since none of it can be
looked up later from just the JSONL.

`hist_figure_id` is the id the *world* knows the creature by, as opposed to
the id this map does — absent for most animals, since DF only remembers
historical figures. It is here because anything the world records about a
dwarf, a memorial slab most of all, references the historical figure and
never the unit; without it there is no shared key between a grave and the
death it commemorates. Note it **cannot be backfilled**: resolving a unit to
its histfig needs the running game, so a death logged without it is
unjoinable for good.

Since logger 18 also `was_citizen` (true, or absent), `x`/`y`/`z`, `last_attacker_unit_id`, and `weapon`
(`type`, `name`, `material`, and `shot_from` for a bow), read off the body, so
animals have them too. `unit_arrival` has `x`/`y`/`z` as well.

**`is_citizen` is always `false` here, and that is DF's answer, not a bug.**
`dfhack.units.isCitizen()` asks whether a unit is a *living* member of the
fort, and by the time the death hook fires it isn't — 624 of 624 real logged
deaths say `false`, all 81 dwarf deaths among them, while `unit_arrival`
records `true` for 79 units in the same fort. It is kept for symmetry with
arrivals and because a constant that is *known* to be constant is harmless;
what it cannot do is separate a dwarf from a vulture. Use `is_animal` for
that (it tests caste flags, not membership, and does vary), or the personal
name DF gives historical figures.

**On `cause`, and why most deaths don't have one.** DF assigns a cause code
only for *special* deaths — drowning, collision, cave-in, old age. **Death
from weapon wounds is the default and gets no code**, which is why
`unit.counters.death_cause` is `-1` for 586 of 614 real logged deaths.
That's DF's normal value, not missing data; DFHack's own `deathcause.lua`
renders `-1` as literally "died".

Logs written before **phase 9** put the string `"unknown"` there, which
claimed ignorance where DF had said "nothing special happened" — and
produced a single "unknown" bar taller than every other bar combined, while
489 of those same deaths knew exactly who did the killing. `cause` is now
absent when DF recorded none; `cause_id` keeps the raw `-1` so "DF said no
cause" stays distinguishable from "this log predates the field".
`cause_source` records which field answered — `unit_counter`, or `incident`
for the fallback read off `incident.death_cause`.

**`autopsy`** is the answer to "what killed this?" for everything DF
declines to name — read off the body rather than asked of the game. It
carries `blood_count`/`blood_max`, `infection_level`, `stored_fat`,
`hunger_timer`, `thirst_timer`, `wound_count`, `severed_parts`,
`infection`, and **`damaged_parts`** — one entry per injured body part,
each with a readable `part` name and the `body_part_status` flags set on it
(`missing`, `bone_loss`, `organ_loss`, `spilled_guts`, `bone_damage`,
`organ_damage`, `muscle_loss`, nerve severance).

`damaged_parts` replaced a `last_wound` field in **phase 10**, because
`unit.body.wounds` is already empty when `onUnitDeath` fires — DF frees the
wound records during death cleanup, which runs before a unit stops being
active and therefore before the hook. Confirmed on a real fort: two
troglodytes with shattered skulls, `wound_count` 0 on both, while blood read
4774 of 5880 on the same record. `wound_count` is kept as a canary.

`body.components.body_part_status` was the bet that replaced it — body
*state* rather than an event list, so it should survive death cleanup for
the same reason `blood_count` does. **It does survive** (2026-08-08: 25/25
deaths carried entries, and every `part` resolved to a readable word like
`upper body` rather than an index, which was the riskiest link in the
chain). **But surviving is not the same as being informative**, and on the
first log that actually contained this data it is only half usable:

- **`missing` is worthless at this point in the lifecycle.** It is set on
  *every part of every creature* — 89 of 89 parts on all 12 dwarf and
  troglodyte deaths, without exception. Whatever DF means by it once a unit
  is inactive, it is not "this part was severed".
- **The part *count* is a species constant, not an injury measure.** Every
  dwarf reads 89 damaged parts, every olm man 50, both llamas 43. Four
  troglodytes killed by a **cage trap** show the same 89 as a dwarf run
  through with a spear.
- **`bone_loss`, `organ_loss` and `bone_damage` do vary** — 0 to 76 parts
  across those same deaths — so there is real signal, just not in the flag
  that sounds most dramatic. Whether that variation actually separates
  causes is unmeasured.

The standing trade-off is unchanged and now compounded: `body_part_status`
is **cumulative**, so a veteran's old missing finger is indistinguishable
from a fresh wound. The account says what the body showed, never "the
killing blow was". `eventful.onUnitAttack` (route B in `IMPLEMENTED.md`) remains
the only route to a real killing blow, and this finding moves it from
"unnecessary" back to "open".

This was chosen over the richer `history_event_hist_figure_diedst` route —
which carries the slayer *and* the weapon item — for one reason:
**history events exist only for historical figures**, and the deaths that
need explaining are overwhelmingly animals and olm men. A body has wounds
whether or not the world remembers the creature. The histfig event is still
worth adding as an enrichment for dwarves; it just can't be the primary
source.

Deliberately facts only, no thresholds: blood is logged as both numbers
rather than a "bled out" verdict, because DF has its own `BLEED` cause and
does set it. `analysis/schema.py`'s `classify_death()` turns all of this
into a single token (`wounds`, `butchered`, `starvation`, a DF cause name,
or `unrecorded`), and both `bard/charts.py` and `bard/curate.py` go through
it so the chart and the account can't disagree.

**Butchery** has no source at all: DF files no death incident for it and
there is no slaughter entry anywhere in the 357-value `announcement_type`
enum. `marked_for_slaughter` (`unit.flags2.slaughter`) is the only signal,
and its original name is `BUTCHERABLE` — *marked for* slaughter, not
butchered — so `classify_death` lets any evidence of an actual killing
outrank it.

**`artifact_creation`** (from `eventful.onItemCreated`, filtered to
`item.flags.artifact`) — `onItemCreated` fires for every item creation
(except traders/migrants/invaders/spider webs), so the Lua handler filters
to artifacts before logging. Payload: `item_id`, `item_type`,
`item_subtype` (raw subtype int — resolving to a readable name is left to
Python, same "Lua stays dumb" principle as arrival classification),
`creator_hf_id` (a **historical figure** id, not a unit id — from
`item:getMaker()`), `quality`, `description` (via
`dfhack.items.getReadableDescription()` — this is the item's *name*, e.g.
"Dolil Tokthat, The Locks of Scorning (Crown)", not the engraved scene
described below).

Since **phase 8** it also carries what that name was hiding. For an
artifact — and only for an artifact — `getReadableDescription()` returns
the name and stops, because its helper short-circuits on the artifact
branch before reaching the decorated description (see [GOTCHAS](../GOTCHAS.md)). So the
payload adds: `decorated_description` (`dfhack.items.getDescription(item,
0, true)`, the item-description string with quality and improvement
markers), `material` (via `dfhack.matinfo.decode(item)`), `improvements`,
and `art_description`.

`improvements` is a list, one entry per decoration on the item, each with
`type` (the `improvement_type` enum name — `BANDS`, `SPIKES`, `COVERED`,
`RINGS_HANGING`, …), plus `material`, `maker_hf_id` and `quality` where
DF recorded them, `specific_type` for `ITEMSPECIFIC`, and
`written_content_ids` for `WRITING`/`PAGES`. **These are the facts DF's own
flavour prose is generated from** — one improvement is roughly one clause
of "This object menaces with spikes of steel. It is encircled with bands of
rope reed cloth." That sentence itself can't be captured: DF composes it
into a UI buffer only when the player opens the item sheet, and the only
way to read it is to fake mouse clicks (which is what DFHack's own
`markdown.lua` does). Logging the structured facts instead keeps to this
project's "Lua stays dumb" rule, and means `bard/curate.py` can rewrite the
phrasing later without replaying a fort.

`art_description` is prose DF *did* already write and store, for the three
item classes that keep it as a plain string field rather than generating
it: statues, figurines (an `art_string`) and slabs (the engraved
`memorial`). Absent on everything else.

**`artifact_image`** — the engraved/decorated scene on the item (e.g. "a
lion killing a dwarf, commemorating..."), which lives in a genuinely
different place than the item's own description: `item.improvements` → the
entries where `imp:getType() == ART_IMAGE` → `art_image_chunk`/`art_image`
(`elements`/`properties`/`event`). Only covers items whose image comes
via `.improvements` (weapons, armor, crowns, etc.) — statues/figurines
carry an `.image` field directly instead, not yet handled.

**What it commemorates, and who was in it** (phase 15, `logger_version` 15).
An art image can link a `history_event`. Until phase 15 only the cheap
base-class fields were logged — the type name and the year — which yields
*"It commemorates a death in the year 100"* and says nothing about whose.
The sweep now also resolves the participants, mapped onto **one shared
vocabulary** across five subtypes rather than five bespoke payload shapes:
`event_subject_hf`/`_name` (who it is about), `event_actor_hf`/`_name` (who
did it), `event_object_name`, `event_site_name`, `event_entity_name`,
`event_slayer_race`. Ids *and* names are both written, mirroring the slab
payload's `topic_hf_id` + `topic_name`: the name makes it readable, the id
makes it joinable.

This is **not** primarily about naming people, and measuring it is what
showed that — the `elements` already name them. What the event adds is the
**roles** (an element list is unordered and cannot say who killed whom), the
**ids** (for the join below), and the **site name** for `CREATED_SITE`,
whose real scenes read `['the dwarves']` and nothing else. Purely additive:
`event_type` and `event_year` keep their names and meanings, so the 334
rows written before phase 15 render exactly as they always did.

**One event per ART_IMAGE improvement, not one per artifact** (phase 11).
One real coat carries five distinct engravings, and they do not become
readable at the same time, so a single event holding a list of scenes would
have to either drop the late ones or be merged from several partial copies.

**Written from two places, because neither alone can see a scene.** The ids
on an improvement are DF's `-1` sentinel at `onItemCreated` and fill in
shortly afterwards, while the `art_image_chunk` holding the picture is
resident when DF has just used it and is unloaded again within a day. So:

- `onItemCreated` writes one record per improvement whatever the outcome —
  almost always `unresolved_reason: "no_image_id"`. Silence would be
  indistinguishable from "this artifact has no engraving".
- a sweep over `world.artifacts.all` on the once-per-in-game-day timer
  re-attempts anything not yet read, and writes **only on success**. This is
  also the only path that reaches artifacts predating the logger or arriving
  by trade, which `onItemCreated` never sees.

`captured` says which one got it (`"immediate"` / `"deferred"`). An
improvement therefore appears at most twice, and the reader prefers the
resolved copy for a given `(item_id, improvement)`.

**Never actually fired before phase 8.** The traversal read `imp.id`, but
`itemimprovement_art_imagest` nests those ids one level deeper
(`imp.image.id`), and reading an undeclared field raises in DFHack Lua
rather than returning nil. Because `artifact_creation` is written *first*,
the raise aborted the handler after the creation event had already landed
— so the logs show 6 `artifact_creation` and 0 `artifact_image`, with
nothing to suggest anything had gone wrong. Payload:
`item_id`, `improvement` (which ART_IMAGE improvement on the item — an
opaque key, stable across days, so a later retry can say *which* scene it
just read), `captured`, `name` (the artifact's own name, so a scene read
long after its artifact's line was written can still introduce itself),
`resolved`, `unresolved_reason` when it could not be read
(`no_image_id` / `chunk_not_loaded` / `no_chunk_member` / `lookup_raised` /
`render_raised` — the first two are ordinary states, not faults),
`elements` (rendered text per depicted subject, e.g. `["a
lion", "a dwarf"]`), `properties` (rendered verb text, e.g. `["killing"]`
— matches up with `elements` by position/index, not resolved further
here), `artist_hf_id`, `image_year`, `quality`, `event_type`/`event_year`
(the linked historical event's type name and year only — DF's
history-event system has dozens of polymorphic subtypes with their own
specific fields, so fully resolving "commemorating the death of X" is
left as a known follow-up, not attempted here).

**`memorial_slab`** (a census sweep, not an event hook) — one line per
**erected** memorial slab, once per sitting. The fort's cemetery: the graves
the dwarves themselves raised, as opposed to the deaths this logger noticed.

The census source is `world.buildings.other.SLAB`, not the item vector,
because only an erected slab is a grave — a slab in a stockpile or in a
hauler's arms is not. The building vector also holds slabs that were merely
*ordered*, so `building_flags.exists` (original-name `DONEFIRSTBUILD`,
*"actually built, not just ordered"*) is required too.

The text is **not on the building**. `building_slabst` carries one unused
flag; the engraving lives on the contained item — `contained_items[j]` is a
`buildingitemst` **wrapper** with `.item` and `.use_mode`, and `.item` is the
`item_slabst` holding `description`, `topic` and `engraving_type`.

Only `Memorial` slabs are logged. Most of `slab_engraving_type` is shop
signage (`BoneCarverShopSign`, `TavernSign`, …), and without the filter a
cemetery fills with signs. `Secrets` slabs are excluded too, and that is
type safety rather than taste: `topic` is documented as *"or interaction id
for secrets"*, so on those it is not a historical figure at all and joining
it to deaths would produce confident nonsense.

There is no creation hook for this — engraving and erecting are different
moments, and only the second makes a grave — so the daily sweep is the only
route. It costs nothing next to the artifact sweep already on that timer.

Payload: `building_id`, `item_id`, `engraving_type`, `use_mode`,
`description` (**DF's own engraved text, verbatim** — see below), the
historical figure the stone is for as `topic_hf_id` plus everything needed
to read it without a join (`topic_name`, `topic_race_name`,
`topic_born_year`, `topic_died_year`) and `topic_unit_id`, and the slab's
`x`/`y`/`z`.

Names are resolved **in Lua, at capture**, via
`dfhack.units.getReadableName`, which accepts a historical figure as well as
a unit. An id is meaningless without the world that produced it, so a grave
whose join fails still reads correctly — the join buys the link to the
survival table, not the readable line.

`topic_unit_id` is the bridge for old graves. Deaths logged before
`logger_version 12` have no `hist_figure_id` and never can, but a historical
figure carries the unit it belongs to, and every death ever logged has a
`unit_id`.

**`description` is a whole biography, and DF separates its lines with
`" / "`, never a newline.** Measured on the first 57 stones ever swept —
zero newlines, up to 379 characters:

```
In memory of Tulon Kûbukinash / Born 95 / Struck down by the dwarf Zan
Perplextombs with a bronze pick in the year 100 / Slayer of Geshud
Relicecru / Lover of The Steel of Saffron
```

The shape is stable: `In memory of NAME / Born YEAR / <how they died> in the
year YEAR / <roles and deeds> / <preferences and relationships>`. Nothing
had ever read one of these before — `art_description_of` reads the same
field but only from `onItemCreated` behind `item.flags.artifact`, and
ordinary memorial slabs are not artifacts.

It is richer than anything this project could compose, so the Bard quotes it
and gets out of the way: the line beneath a tombstone adds only the season
(DF gives the year alone) and whether the death is in the log at all.

**Fort reports** (from `eventful.onReport`) — DF generates a `report` for
almost everything notable that happens, each with a `.type` category and
a pre-written `.text` line. **All 357 categories are logged, unfiltered.**
Rather than one dedicated EventManager hook per category, the Lua script
writes every report as `event_type: "report"`, and `analysis/schema.py`
resolves it into a specific event type on the way in.

Every report-based event shares this payload shape: `report_id`,
`report_type` (the raw DF category name, e.g. `"AMBUSH_THIEF"` — kept
even when several categories map to the same `event_type`), `text` (DF's
own generated line), `pos_x`/`pos_y`/`pos_z` (map tile; `-30000` is DF's
"no location" sentinel, not a real coordinate).

*This used to be a 33-entry allow-list in the Lua, with unlisted
categories dropped on the spot — 324 of 357 thrown away at the source.
That is unrecoverable: DF caps its report vector at 10,000 entries and
discards the oldest, so an announcement reaches the JSONL or it is gone.
A census of a live fort found 12 `GHOST_ATTACK`, 21 `STRESSED_CITIZEN`,
4 `POSSESSED_TANTRUM`, 5 `MASTERPIECE_CRAFTED` and the
`MOOD_BUILDING_CLAIMED` step of the mood arc sitting in DF's own log,
none of which had ever been captured. Deciding in Python instead means
the mapping can be revised against forts already recorded. See [IMPLEMENTED.md](../IMPLEMENTED.md)
phase 7.*

**Resolving `report_type` → `event_type`** (`analysis/schema.py`): the
default is the lowercased DF category, so `GHOST_ATTACK` becomes
`ghost_attack` with no table entry needed. `REPORT_EVENT_OVERRIDES` holds
only the deliberate exceptions:
- `ambush` — consolidates 14 raw `AMBUSH_*` categories (thief/snatcher/
  ambusher variants) under one type; the specific variant survives in
  `report_type`
- `combat_strike` — `COMBAT_STRIKE_DETAILS` and `COMBAT_STRIKE_DETAILS_2`
  are the same event split across two categories
- `tantrum` (`BERSERK_CITIZEN`) and `noble_position_change`
  (`FORT_POSITION_SUCCESSION`) — names kept from the pre-phase-7 logs so
  old and new sessions match on the same strings

Categories curated for narration so far — moods (`strange_mood`,
`artifact_begun`, `made_artifact`, `named_artifact`), combat
(`beast_ambush`, `megabeast_arrival`, `werebeast_arrival`, `ambush`,
`combat_strike`, `combat_grab_tear`), `tantrum`, nobility
(`noble_arrival`, `noble_position_change`, `election_results`), trade
(`caravan_arrival`, `diplomat_arrival`, `trade_diplomat_arrival`) and
flavor (`birth_citizen`, `masterpiece_construction`). Everything else is
now **captured and queryable but not yet narrated** — the Bard ignores
event types it has no formatter for, so ghosts and stress warnings reach
the dataframes without appearing in the liner notes (phase 7B).

**`world_saved`** (disk watch, not an event hook) — records that the save
folder on disk changed. Payload: `save_folder`, `reason`
(`"session_start"`/`"periodic"`/`"session_end"`).

A fort's history is a tree of saves, and the log is append-only, so it
records playthroughs that were later thrown away. Reloading an older save
is detectable afterwards (game time runs backwards), but *quitting without
saving* is not — the log just stops, exactly as it would after a clean
save. This is the positive record that makes the difference decidable:
events after the last `world_saved` were never written to disk.

There is no save event to hook. DFHack's state-change enum has nine codes
and none is a save (and `SC_BEGIN_UNLOAD` isn't even exposed to Lua), so a
save is observed as a side effect: `dfhack.getSavePath()` plus the newest
`dfhack.filesystem.mtime()` across the save folder and its entries,
checked on the once-per-in-game-day snapshot timer and once more at world
unload — which is where a save-and-quit gets caught, since DF writes the
save before unloading.

**`report_attribution`** (periodic snapshot, not an event hook) — the only
event here that isn't something that happened in the fort. Payload:
`unit_id`, `name`, `category` (`"Combat"`/`"Sparring"`/`"Hunting"`),
`report_ids` (a list).

`name` is the unit's readable name at snapshot time. It's here rather than
being looked up from `unit_arrival`/`unit_death` because those only cover
units that arrived or died while the logger was running — a fort's
veterans predate that, so the units most worth naming in a battle were
exactly the ones that couldn't be. On one real fort, 4 of the 11 units in
combat attribution were unnameable without it, and they were the entire
military. It is absent from logs written before the field existed, and
from units DF gives no name.

Combat reports carry no unit id — only DF's prose, and the names in that
prose are *job titles*. In one real siege, 1,031 strikes named a
"Spearmaster" after the only dwarf holding that title had died. So the
narrative can't name actual dwarves, and combat can't be joined to
`unit_death` (which does have `unit_id`) for survival analysis.

Units keep the missing half: `unit.reports.log`, a per-unit list of the
report ids that unit was in, split by category. Once per in-game day the
logger records each unit's *new* entries, giving Python a
`report_id → unit_id` join.

Three rules keep that both cheap and complete:
- **Baselined, not dumped.** A unit's first sighting records its log length
  and writes nothing, so an established fort doesn't emit its entire
  history (measured at ~296,000 entries and a 188 ms stall).
- **Everything on the map is baselined at session start,** so the very
  first snapshot already produces real deltas rather than spending itself
  baselining.
- **A dying unit is flushed immediately** — the snapshot only walks
  `units.active`, so a corpse would otherwise leave with an unwritten tail.
  If that unit was never baselined (an invader that arrives and dies inside
  one in-game day) its whole log is emitted instead, since baselining a
  corpse records a number nobody will read again.

The category is the other half of the payoff: **`COMBAT_STRIKE_DETAILS` is
emitted for military sparring exactly as it is for a siege**, and nothing
in the report distinguishes them. A probe over 1,045 combat reports in a
fort with no siege found 100% were sparring. Which log the report was filed
under is the only way to tell weapon drill from a battle.

Snapshot rather than a per-report lookup because that was measured, not
assumed (`dfhack_script/probe-report-units.lua`, ~900 real reports):
resolving per report cost 2.77 ms *each* — roughly a quarter of a frame,
continuously — while one snapshot costs ~5 ms *per in-game day* and
doesn't scale with combat volume at all.

**`invasion`** (from `eventful.onInvasion`) — a separate hook from the
report system above, since nothing in the report categories signals "a
siege force has arrived" as one macro event. Payload: `invasion_id`,
`civ_id` (attacking historical entity), `size` (invader count at start),
`is_siege`, `mission` (`"NONE"`/`"SUPPORT_THIEVES"`/`"KILL_ALL_AT_SITE"`).

**`bard_requested`** (from `gui/bard`, see [setup step 3](setup.md#3-ask-the-bard-for-a-recap-optional)) — payload
empty; the envelope's own `tick`/`year`/`season` already capture *when*
the player asked for a recap. Not fired by `fortress-logger.lua` at all —
one of two event types written by a different, player-run script.

**`player_note`** (from `gui/bard-note`, see [setup step 3c](setup.md#3c-write-your-own-notes-optional-but-the-best-thing-in-the-log)) — payload
`text` (one line, verbatim). The only event type in the project that
isn't an *observation*: every other one is the game reporting what
happened, this one is the player asserting what mattered. "The Grand Hall
is finished" isn't derivable from any DF struct, and a fort's real story
is full of things like it. The envelope timestamps it at the in-game
moment it was written, so it sorts into the account alongside everything
else. The Bard never aggregates, counts or filters notes the way it does
combat and casualties — a note arrives already curated.

**`citizen_life`** (daily sweep, a seventh of the citizens each day; and at
death) — who they are tied to and what they carry. Holds only the parts that
changed since the last one: `family` (`type`, e.g. `SPOUSE`, `MOTHER`,
`DEITY`), `bonds` (friends and enemies, with DF's own `love` from -100 to 100;
acquaintances are left out), `dreams` (`type`, `accomplished`) and `memories`
(long-term and core ones, each told once, with the `emotion`, the `thought`
that caused it and its date). People are `hf` ids with a name.

**`death_record`** (daily sweep) — the world's own record of a death at this
site: `victim_hf`, `slayer_hf`, `slayer_name`, `cause`, `weapon`. Joins to
`unit_death` on `hist_figure_id`. Only historical figures get one.

**`fort_wealth`** (daily) — the eleven figures behind the wealth screen, as DF
last worked them out.

**`writing`** (daily sweep) — a book, poem or song by a citizen, finished since
the sitting began.

**`logger_check`** (at load) — which captures work on this fort, which are
`broken`, and which had nothing to be tried on (`untested`).

**`capture_failed`** — a capture raised, usually because a DF update moved a
field. Written once per capture and sitting; the rest goes on.

**`ground_scanned`** (logger 19; soon after load, then once a season) — the map
was read into a file beside the log. `file` names it; `tiles`, `seen` (explored)
and `buildings` count it; `busy_ms`, `frames` and `slowest_ms` are what it cost.

That file is `ground_…jsonl`, named like its log, about 1 MB, replaced by the
sitting's next scan. It holds no events:

- first line: the map's size in tiles, and `region_z` for elevations;
- one line per level, lowest first. `runs` walks it block by block (16 x 16,
  x before y, both between blocks and inside one): `?*256` is 256 tiles the player
  has never seen, `-` is no block at all, `215` a tiletype, `215w7` the same under
  water 7 deep, `215m7` under magma;
- last line: `year`, `tick`, `kinds` (tiletype → shape, material, special), `buildings` (kind,
  x1, y1, x2, y2, z) and `stones` (level, stone, red, green, blue).

Unexplored rock is written as unexplored, never as what it is, and so are the
buildings and the stone in it. The last line also has the `year` and `tick` of
the event, so `analysis/ground.py` can tell a map of play that was never saved.
`tools/compress_logs.py` compresses old maps with their logs.

The Bard tells `citizen_life`, `death_record` and `fort_wealth`; `writing` waits
for a real one. All were seen working in the real
game (`VERIFY.md`).

**`session_started`** / **`session_ended`** — one sitting, which since logger
18 is also one file. Older files hold every sitting of a fort in a row.

Since logger 18 `session_started` also says which save it came from. The
logger keeps `fort_uid` and `session_id` inside the save, so the next load
finds the `parent_session` it goes on from, and the date it starts at is where
that parent was cut: anything later in it was never saved. `record_kept` is
false if DFHack would not store them. `wall_time`, `df_version`,
`dfhack_version` and `logger_version` say when, and by what, it was written.

`session_started` also carries the fort's **identity**, so a log says
which fort it belongs to rather than relying on its filename: `fort_name`,
`group_name`, `world_name`, `fort_entity_id`, `save_folder`.

The two names are not the same thing, and picking the wrong one is easy.
`fortress_site` is the **fortress** — the name given at embark, the one
the player would recognise — and that's `fort_name`. `fortress_entity`
(`your_site_civ`) is the **group of dwarves living there**, logged as
`group_name`; it's what DF uses for the civilization in its own
announcements. One real fort's group is "The Boat of Grooving" while its
player calls it Dangledmines. `fort_entity_id` is what actually groups
logs, since it's stable across saves and renames.

**Known limitations, deliberately deferred (see `IMPLEMENTED.md` phase 4):**
mood failure outcomes (insanity/ghosts) have no clean report category to
key off; nobility *promotion* of an existing citizen isn't covered, only
arrival; pairing a `combat_strike` report with the death it caused means
correlating two separate report lines, left to Phase 5 curation rather
than solved at the logging layer.
