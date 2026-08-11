# df-fortress-logger

A [DFHack](https://docs.dfhack.org/)-based session journal logger for Dwarf Fortress.

It captures notable in-game events (arrivals, deaths, strange moods, combat,
artifacts, tantrums, nobility changes, and more) into structured JSONL logs
while you play. Those logs can later be used to:

- **Generate a readable journal/narrative** of a fort's history.
- **Run data science analysis** on the fort — starting with survival analysis
  on dwarves (time from arrival to death, cause of death, etc.) using
  [lifelines](https://lifelines.readthedocs.io/).

## How it works

- A DFHack Lua script (`dfhack_script/fortress-logger.lua`) hooks into the
  `eventful` plugin's `EventManager` and, whenever a notable event fires,
  appends one JSON line to the current session's log file in `logs/raw/`.
  The script is intentionally "dumb" — it does no filtering, scoring, or
  interpretation. That logic lives in Python.
- A new log file is started each time a new world/fort is loaded
  (`SC_WORLD_LOADED`), named `logs/raw/session_<fort-name-or-timestamp>.jsonl`.
- Python code in `analysis/` (`ingest.py`, `schema.py`) loads one or many
  JSONL session files into pandas dataframes, with per-event-type parsing
  into typed sub-dataframes (e.g. a dedicated deaths dataframe with
  `unit_id`/`duration`/`cause`, ready for survival analysis).
- The Bard (`bard/`) is a standalone terminal app on top of that: it turns
  a session into a readable account and into charts. It depends on
  `analysis/`, never the reverse — `analysis/` stays presentation-agnostic
  for the same reason the Lua script stays dumb.

### Log line envelope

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

### Event types implemented so far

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
killing blow was". `eventful.onUnitAttack` (route B in `plan.md`) remains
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
branch before reaching the decorated description (see GOTCHAS). So the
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
the mapping can be revised against forts already recorded. See `plan.md`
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

**`bard_requested`** (from `gui/bard`, see Setup step 3 below) — payload
empty; the envelope's own `tick`/`year`/`season` already capture *when*
the player asked for a recap. Not fired by `fortress-logger.lua` at all —
one of two event types written by a different, player-run script.

**`player_note`** (from `gui/bard-note`, see Setup step 3c) — payload
`text` (one line, verbatim). The only event type in the project that
isn't an *observation*: every other one is the game reporting what
happened, this one is the player asserting what mattered. "The Grand Hall
is finished" isn't derivable from any DF struct, and a fort's real story
is full of things like it. The envelope timestamps it at the in-game
moment it was written, so it sorts into the account alongside everything
else. The Bard never aggregates, counts or filters notes the way it does
combat and casualties — a note arrives already curated.

**`session_started`** / **`session_ended`** (from `fortress-logger.lua`'s
own `SC_WORLD_LOADED`/`SC_WORLD_UNLOADED` handling). A single fort's log
file spans multiple separate play sessions (it's opened in append mode),
so these mark where one sitting ends and the next begins within that same
file — needed for the Bard to scope "this session" rather than a fort's
entire history.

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

**Known limitations, deliberately deferred (see `plan.md` phase 4):**
mood failure outcomes (insanity/ghosts) have no clean report category to
key off; nobility *promotion* of an existing citizen isn't covered, only
arrival; pairing a `combat_strike` report with the death it caused means
correlating two separate report lines, left to Phase 5 curation rather
than solved at the logging layer.

## Setup

### 1. Configure and install the Lua scripts into DFHack

First, open `dfhack_script/fortress_logger_common.lua` and edit the
`LOG_DIR` constant near the top to the **absolute path** of this repo's
`logs/raw` folder on your machine. The scripts run inside DFHack's own
process, whose working directory is the DF install — not this repo — so
this path can't be resolved automatically and must be set once per
machine. (Both `fortress-logger.lua` and `gui/bard.lua` read `LOG_DIR`
from this one shared file — you only need to set it here, not per script.)

This repo's `dfhack_script/` folder now has more than one file
(`fortress-logger.lua`, `fortress_logger_common.lua`,
`dump-creature-raws.lua`, and `gui/bard.lua`
in a subfolder), so it needs to be made available to DFHack as a whole
folder, not symlinked file-by-file.

**Option A — register the folder as a script path (recommended):** add a
line to your DFHack install's `dfhack-config/script-paths.txt`:

```
+C:/path/to/df-fortress-logger/dfhack_script
```

(The leading `+` searches this path before DFHack's built-in ones; see
`docs/Core.rst` "Custom script paths" in DFHack's own source. This scans
subfolders like `gui/` automatically, and — per DFHack's own documented
tip for this exact workflow — changes in this repo take effect
immediately without any copying.) Requires a DFHack restart after editing
this file, since it's only read at startup.

**Option B — symlink the whole folder:**

Windows (run as Administrator, from this repo's root):

```powershell
New-Item -ItemType SymbolicLink `
  -Path "C:\path\to\Dwarf Fortress\hack\scripts\df-fortress-logger" `
  -Target "$PWD\df-fortress-logger\dfhack_script"
```

macOS/Linux:

```bash
ln -s "$(pwd)/df-fortress-logger/dfhack_script" \
  "/path/to/Dwarf Fortress/hack/scripts/df-fortress-logger"
```

**Option C — copy:** copy the entire `dfhack_script/` folder (keeping
`gui/bard.lua` nested inside it) into your DFHack install's
`hack/scripts/` folder. You'll need to re-copy the whole folder after
making any changes.

### 2. Run it in-game

`fortress-logger` isn't a step you run alongside the Bard — it's the
entire point of the project (every event type this repo captures goes
through it). If it isn't running, nothing gets logged for that session at
all, silently. So the recommended setup auto-starts it rather than
relying on remembering to type a command every time:

1. Add this single line to your DFHack install's
   `dfhack-config/init/onMapLoad.init`:

   ```
   fortress-logger
   ```

   (Requires a DFHack restart to take effect, same as `script-paths.txt`.)
2. Launch Dwarf Fortress with DFHack, load or start a fort, and play —
   events append to `logs/raw/session_<fort-name-or-timestamp>.jsonl`
   automatically, no command needed.

If you'd rather not auto-start it, you can instead run `fortress-logger`
manually from the DFHack console each time you load a fort — just know
that if you forget, that session's events won't be captured at all.

### 3. Ask the Bard for a recap (optional)

Whenever you want a recap of the current session (Phase 5, "The Bard" —
see `plan.md`), run in the DFHack console:

```
gui/bard
```

This shows an in-game confirmation dialog; accepting it logs one more
`bard_requested` event into the current session's log — nothing more
happens on the DFHack side (DFHack's Lua can't run the Python analysis
itself, see GOTCHAS.md), so the actual recap is produced later, from
Python, whenever you get to it. You can also bind `gui/bard` to a hotkey
via DFHack's built-in `gui/hotkeys` menu instead of typing the command
each time.

### 3b. Dump the creature raws (only for old logs)

Every event carries `race` as an integer, and `fortress-logger.lua`
resolves it to a readable `race_name` as it logs. If you have logs from
before that landed, they only have the bare id, and charts show
`creature #637` instead of `rodent woman`.

The id can't be resolved after the fact from the log alone: it's an index
into the creature raws *that world* loaded, so it means different things
under different mod sets. With the world loaded, run once in the DFHack
console:

```
dump-creature-raws
```

That writes `logs/raw/creature_raws_<world>.json` next to the session
logs. `ingest.py` picks it up automatically and fills in any missing
`race_name`. Re-run it if you change your mods. Names the Lua script
logged at the time always take precedence over the dump, since the raws
could have shifted in between.

### 3c. Write your own notes (optional, but the best thing in the log)

Whenever something happens that the game won't record — a hall finished, a
decision made, a plan that went wrong — run in the DFHack console:

```
gui/bard-note
```

A text box appears; type one line and press Enter. It's logged as a
`player_note` at the current in-game moment, and shows up in the Bard's
account marked `✎`, in chronological order with everything else. Escape
cancels, and an empty box logs nothing.

Worth binding to a hotkey via `gui/hotkeys` — the whole value depends on
it being fast enough to use in the moment, without breaking play to type a
command.

The input is a single line (DFHack's `showInputPrompt` is built on a
one-line edit field). That's deliberate rather than a limitation to work
around: a note is a headline, and the Bard's job is to expand headlines
into prose. If you want paragraphs, write several notes.

### 4. Run the Python ingestion

Install dependencies (Python 3.9+ recommended):

```bash
pip install -r requirements.txt
# on a system-wide Python install without admin rights, use:
pip install --user -r requirements.txt
```

Load session logs into dataframes:

```python
from analysis.ingest import load_sessions

dfs = load_sessions("logs/raw/")          # all sessions
# or
dfs = load_sessions("logs/raw/session_myfort.jsonl")  # a single session
```

`load_sessions` returns a dict of dataframes: one raw table per event type
as logged (`dfs["unit_arrival"]`, `dfs["unit_death"]`, ...), plus two
derived views built for analysis:

- `dfs["arrivals"]` — `unit_arrival` rows plus `absolute_tick`
  (`year * 403200 + tick`, since `tick` alone resets every year) and a
  first-pass `arrival_type` classification (`migrant` / `born_in_fort` /
  `visitor` / `merchant` / `diplomat` / `animal` / `wildlife` / `other`),
  decided in Python per this project's "Lua stays dumb" principle.
- `dfs["deaths"]` — `unit_death` rows joined back to `arrivals` by
  `unit_id`, adding `duration` (ticks from arrival to death). Deaths with
  no matching arrival (embark-starting dwarves, or units that arrived
  before logging started) are kept with `duration` as `NaN` rather than
  dropped, so no death is lost from cause-of-death counts.

Three more functions cover the views the Bard needs:

```python
from analysis.ingest import load_timeline, split_sessions, build_survival_table

timeline = load_timeline("logs/raw/session_myfort.jsonl")  # all events, in order
sessions = split_sessions(timeline)                        # one entry per sitting
survival = build_survival_table(dfs["arrivals"], dfs["deaths"])
```

- `load_timeline` — every event of every type in one dataframe, in the
  order it happened, with `payload` kept as a dict column. The per-type
  tables above are the right shape for measuring one thing; this is the
  shape you need to *narrate* a fort, where the point is that events of
  different types interleave.
  Every frame from either loader carries two extra columns:
  - **`source_file`** — which log the event was read from. Once several
    files load as one fort this stops being obvious, and it's the first
    thing any duplicate-or-gap investigation needs: it's what separates
    save-overlap duplicates from DFHack's re-reported deaths, which look
    identical otherwise.
  - **`branch`** — `"kept"` or `"abandoned"`. A fort's history is a tree of
    saves: loading an older save throws away everything played after it,
    but the append-only log keeps both versions. Events from a playthrough
    a later reload discarded are marked `abandoned` and **excluded by
    default** from both loaders — otherwise the account narrates deaths
    that never happened (the real Region4 logs have 5 reloads and 146 such
    events). Pass `include_abandoned=True` to get them back; nothing is
    ever removed from the log files themselves. See GOTCHAS.md.
  - **`saved`** — `True`, `False`, or `None`. Whether a `world_saved` event
    covers this one, i.e. whether it was ever written to disk. `False`
    means provisional: played, but not saved yet — which is the normal
    state of the session you're currently playing, not a problem. `None`
    means unknown, which is every log written before `world_saved`
    existed. Independent of `branch`: they answer "was this written to
    disk" and "did a later reload throw this away".
- `split_sessions` — splits that timeline on the `session_started` /
  `session_ended` markers. Handles three real-world messes, and is
  guaranteed to place **every** event in exactly one entry: events logged
  before the first marker ("unmarked early history"), events logged after
  the last one ("unmarked later history" — play continued past a
  `session_ended`), and a session with no end marker because the game is
  still running.
- `load_creature_names` — reads a `creature_raws_<world>.json` dump (see
  setup step 3b) into `{race_id: name}`. Pass `form="name_plural"` for
  DF's own plurals ("rodent men", "ibexes"), which the Bard uses when
  collapsing casualties. `load_sessions` and `load_timeline` both call it
  automatically to fill in `race_name` on logs old enough to lack it; you
  only need it directly if you're resolving a bare id yourself (a
  `killer_race`, say). Returns `{}` when there's no dump, which is the
  normal case for current logs.
- `build_survival_table` — one row per unit with `duration` and `observed`,
  which is what `lifelines` actually needs. **Don't fit survival curves to
  `dfs["deaths"]` directly**: it contains only units that died, so it
  measures how long the dead lived, not how long dwarves live. Units still
  alive at the end of the log are censored observations — real evidence,
  not missing data — and this function includes them.

Then explore in `analysis/notebooks/exploration.ipynb`.

### 5. Ask the Bard (the standalone app)

```bash
python -m bard                    # newest log in logs/raw/
python -m bard logs/raw/session_myfort.jsonl
python -m bard --text             # print the curated log, no UI
python -m bard --text --prompt    # ...wrapped in the LLM prompt template
python -m bard --text --unremembered   # include discarded playthroughs
python -m bard --fort             # print the State of the fort view
                                  #   (overview, depths, cemetery, museum)
```

A terminal app (built with `textual`) that reads the logs and tells you
what happened. It never talks to the running game — DFHack's Lua can't
launch a process and there's no reverse bridge, so the JSONL file is the
only channel between the two halves of this project. Run it during or
after a session, whenever you like.

Press `l` to switch which fort you're reading. A fort's log is not
necessarily one file: the logger used to name each log after the *save
folder*, which DF changes on every save-as and every autosave, so a single
fort could end up spread across six files — and the app, opening whichever
file was newest, would show a 600-event autosave fragment instead of the
fort's 18,000-event history. Sessions now record their fort identity, so
those files regroup automatically. Logs written before that can't be
attributed and stay listed separately; the picker shows event counts so a
fragment looks like one, and the app says so on startup if the log it
opened appears to be part of a much larger one.

For legacy logs, `logs/raw/fort_groups.json` states the answer by hand —
`{"groups": [{"label": ..., "files": [...]}]}`, paths relative to the log
directory. Nothing infers this: guessing wrong splices two forts into one
timeline, which is worse than leaving them apart. A missing or corrupt
manifest is ignored rather than fatal, and files it doesn't mention are
still listed on their own.

**State of the fort** is the third tab, and the first view that describes
what the fortress *is* rather than what happened to it. The logger is
event-driven by design, so it captures change well and current state not at
all; this tab is fed by census sweeps instead — the Lua walks the world once
per in-game day and records what it finds standing.

It holds four sections, each its own **sub-tab**, because they answer
different questions and are dated by different sweeps — one shared "as of"
line would have been right for at most one of them.

**Overview.** The fort in one screen: its name and world, the ground it stands
on (biome, region, surroundings, the map's size), its population against its
own peak and low, its citizens' spirits as DF's seven bands with an average,
and the headline counts from the two collections below.

```
── The Ground ──────────────────────────────────────────────────────
  Surveyed spring 117.

  A temperate freshwater marsh (70%), edged with taiga forest (30%).
  The region is The Bogs of Whispering — Ustuthkiwed in the tongue of the fort.
  Untamed Wilds · savagery 71 · evil 44
  rainfall 78 · drainage 21 · vegetation 66 · 9 °C on average
  The map is 192 × 192 tiles and 138 levels deep.

── The Living ──────────────────────────────────────────────────────
  Census taken winter 118.

  61 citizens, the most this fort has held.
  It has been as few as 17, in 114.

  Ecstatic     4  █████░░░░░░░░░░░░░░░░░
  Happy       10  ████████████░░░░░░░░░░
  Pleased     19  ██████████████████████
  Content     19  ██████████████████████
  Displeased   5  ██████░░░░░░░░░░░░░░░░
  Unhappy      2  ██░░░░░░░░░░░░░░░░░░░░
  Miserable    1  █░░░░░░░░░░░░░░░░░░░░░

  Pleased in the middle — 33 of 60 above Content, 8 below it.
```

The average is a **median category, never a mean of raw stress**: stress runs
from below −100,000 to above +50,000 and the bands are cut at uneven
thresholds, so one broken dwarf drags a mean anywhere he likes while reading
as precision. Every number in the Estate block is the Cemetery's or the
Museum's own, recomputed nowhere — two summaries of one collection that can
disagree is worse than no summary.

**The Depths.** Which levels of the fort see the most activity, and whether
that has moved. The only section built from accumulated sightings rather than
from the newest sweep, because "where does this fort happen" is a question
about elapsed time.

```
── The Depths ──────────────────────────────────────────────────────
  Sightings from year 118.

  3,600 sightings of a citizen on a level, over 60 passes.
  Presence, not work done — a level can hold a quarter of the fort and none of its labour.

   elevation                      share  at work
  ──────────────────────────────────────────────
         13  ██████████████████   64%      39%
         10  █░░░░░░░░░░░░░░░░░    3%      45%
          3  █░░░░░░░░░░░░░░░░░    4%      71%
       -105  ██░░░░░░░░░░░░░░░░    6%      84%
       -106  █░░░░░░░░░░░░░░░░░    5%      90%
   133 quieter levels hold 13% between them.

  Busiest: elevation 13.
  Deepest anyone was seen: elevation -106.
  Open sky was seen at elevation 10 up to 13.
```

Real numbers, from the first playtest. `at work` sits beside the share rather
than folded into it: any single "activity" score would be a weighting nobody
chose, and the two columns disagree in the way worth seeing — elevation 13
holds 64% of the fort's presence at 39% at work (bedrooms and halls), while
−105 and −106 hold 11% between them at 84–90% (the deep workshops).

**Levels are named by DF's own elevation**, not by the raw map index the log
stores — see `level_activity` above for why that distinction cost a bug.
Nothing derives a "surface" any more: elevations carry depth by themselves,
and a derived surface would be chosen by where dwarves happened to walk
outdoors, able to move between sittings and renumber every row. What replaced
it is a fact rather than a datum, the last line above.

**The Cemetery.** Every erected memorial slab, oldest death first, each with
DF's own engraved text and a line saying what the log knows about that
death. The line worth watching is *"81 dwarves have died here; 39 are named
in stone"*. That join is the entire reason `hist_figure_id` is logged on
`unit_death`: a slab records a historical figure, a death records a unit,
and without a shared key a grave and its death can never be the same event.
On the first fort swept it joined **39 of 57 graves**, all 39 cross-checking
by name — mostly through the `historical_figure.unit_id` bridge, since those
dwarves died long before `hist_figure_id` was ever logged.

**The Museum.** Every artifact the log has seen, oldest first, each with its
material and decorations, its engraved scenes in DF's own words, and a line
saying whether the fort was watched making it. Built from two streams that
cover different populations and neither of which is a superset of the other:
`artifact_creation` fires from `onItemCreated`, so it sees only what was made
while the logger ran — but sees it completely, down to every decoration and
the exact season. The daily `artifact_image` sweep reaches everything else the
fort holds, the pieces that arrived by trade, on a migrant's back, or were
made before the logger existed — but knows only the engraving. A work is
whatever the union of the two knows. On the first fort: **29 works, 6 the
fort was seen to make**, and the oldest engraved in year 102, well before the
embark.

**An engraving read in one sitting can be *understood* in a later one**, and
the two views handle that differently on purpose. The Museum shows the best
reading it has, because it answers "what does the fort hold now". The liner
notes instead gain a new entry in the sitting that resolved it, because they
answer "what did this sitting learn" — and rewriting an old session's notes
would silently change something already read:

```
✦ More was read of the engraving on Irid Rirnöl, The Rhythm of Respect (Otel).
   It commemorates the death of Geshud Zanegutal "Relicecru", Peasant at the
   hands of Tulon Kûbukinash "Lancedorgans", Dwarven Child in the year 100.
```

The depiction is not reprinted — it was told in the session that read it.

**The two sections are joined** (phase 15). When an engraving commemorates a
death, the Museum checks whether that historical figure also has a slab
standing in the Cemetery, and says so under the scene:

```
✦ Irid Rirnöl, The Rhythm of Respect (Otel)
    It bears Geshud Relicecru and Tulon Lancedorgans — Geshud Relicecru is
    making a plaintive gesture and Tulon Lancedorgans is striking a menacing pose.
      It commemorates the death of Geshud Zanegutal "Relicecru" at the hands
      of Tulon Lancedorgans in the year 100.
      a slab in this fort's cemetery names the same figure
    engraved in year 109
```

Joined on `event_subject_hf` against `topic_hf_id` — **never on the names**.
The depicted element reads "Geshud Relicecru" and the slab reads `Geshud
Zanegutal "Relicecru"`: close enough to tempt a string match and different
enough to prove why not.

One claim it deliberately refuses to make is *"currently held"*. A slab
census gets "still standing" for free, because every sweep re-emits every
standing slab and a deconstructed one simply stops appearing. Artifacts do
not work that way — `artifact_image_seen` suppresses re-emission within a
session, so an artifact stolen, traded away or melted goes on appearing
exactly as before. The header says "have been seen in this fort", and means
it literally.

Press `u` for **unremembered history**. Loading an older save throws away
everything played after it, but the append-only log keeps both versions —
so by default the account tells only the history the fort actually has.
Turn this on and the discarded playthroughs come back, every line prefixed
`✧`, curated separately so a fort that fell can never be blended into the
one that survived. On the real Region4 logs that surfaces ten lines,
including a clothier killed by an olm man in a timeline that no longer
exists.

- **Liner notes** — a curated, chronological account of the session you
  pick from the sidebar. Curated, not a dump: a real session is ~90%
  combat spam, so each fight collapses into a blow count, a roster of who
  fought whom, and at most three quoted blows (the last one struck before
  a death, ranked by how decisive the wound sounds — see "Reading a
  battle" below), migrant waves become one line with a headcount, anonymous
  casualties become one line per species ("7 rodent men died.") while
  named units keep their own line, and DF's own announcement wording is
  used verbatim wherever it exists. Press `c` to
  copy it, `p` to copy it wrapped in a ready-made "dwarven bard" prompt for
  whatever LLM you already use, or `s` to save both to `logs/bard/`.
- **Data** — survival curves per race and cause/victim breakdowns, drawn
  inside the terminal with `plotext`. Always fort-wide across every session
  in the log (survival statistics fitted to a single sitting are too thin
  to mean anything), which the UI labels explicitly. Each chart claims a
  minimum width instead of squashing to the pane, so a breakdown with a
  dozen races stays legible; use `←`/`→` to pan across it and `↑`/`↓` to
  move between charts. Switching tabs moves the keyboard focus with you —
  arrows pick sessions on the Liner notes tab and move the charts on the
  Data tab.

### Reading a battle

A siege writes thousands of strike reports; the account gives each fight
three things instead:

```
⚔ Fighting broke out — 1016 blows struck.
   Blows traded — olm woman spearman vs stray kitten (137), Spearmaster vs
   olm woman spearman (129), champion vs olm woman spearman (108), and 39
   other pairings.
The champion stabs the olm woman spearman in the lower body with his
(steel spear) and it is mostly cut away from the rest of the torso!
```

The roster is the part worth reading. Reports carry no unit ids (see
Gotchas), so combatants are read from DF's own wording and pairings are
unordered — "A struck B" and "B struck A" are one fight, not two. It's
also where the story usually is: a fort's 3,834 strike reports are only 67
pairings, and lines like *militia commander vs Spearmaster (186)* are a
mutiny that no single quoted strike would tell you about.

Two knobs in `bard/curate.py`, if a fight reads too thin or too noisy:
`MAX_QUOTED_BLOWS_PER_BATTLE` and `MAX_COMBATANT_PAIRS`.

## Running the tests

```bash
pytest
```

From the repo root. `tests/conftest.py` puts the root on `sys.path`, so
nothing needs installing beyond `requirements.txt`.

The suite covers the two places where a bug is invisible rather than loud:

- **`tests/test_split_sessions.py`** — the coverage invariant, *every event
  lands in exactly one session*, across every marker arrangement a real log
  has taken. This is the property a missing-tail bug violates while still
  looking like a working function; stating the contract as conservation
  ("account for everything") rather than as a cutting rule ("split on
  markers") is what makes it checkable at all.
- **`tests/test_curate_names.py`** — how the Bard tells a named unit from
  an anonymous one, using real name strings out of a session log rather
  than invented ones, since the heuristic reads DF's own formatting. Also
  pins *why* the obvious alternative (does the name contain the race name?)
  is wrong: DF's gendered castes don't match the species token, so a Rodent
  Woman Spearman — race `rodent man` — would be misread as a named
  individual, and that's the most common unit in the log.

- **`tests/test_lua_blocks.py`** — every Lua block keyword has its `end`.
  There is no Lua interpreter on this machine, so nothing parses
  `fortress-logger.lua` until DFHack loads it, and a syntax error there is
  not a degraded feature: it is **zero capture for the whole session**. This
  does not parse Lua and cannot replace running it; it catches the one error
  class a 2,400-line hand-edited file actually suffers, a missing or stray
  `end` after an edit deep inside a nested function.

Both of the first two suites were checked by breaking the code they cover and
confirming they fail: 6 failures without the trailing-history fix, 7 with the
naive name heuristic. A regression test that has never failed hasn't been
tested itself — which is why the Lua check includes a test that it *can*
fail, in both directions.

## Project status

Built in phases:

1. ✅ Scaffold folder structure, README, requirements.txt
2. ✅ Lua script: unit arrival + unit death events
3. ✅ `ingest.py`/`schema.py`: load JSONL into pandas, with `deaths`/`arrivals` views ready for survival analysis
4. ✅ Remaining event types — artifact creation, plus `onReport`-based
   moods/combat/tantrums/nobility/trade and `onInvasion` (see Event types
   above; a few outcomes deliberately deferred, see Known limitations)
5. 🟡 The Bard — a standalone `textual` terminal app (`python -m bard`),
   not an embedded in-game companion (DFHack's Lua can't reach Python, so
   that was never buildable). (a) ✅ curated, copyable event log with a
   bundled LLM prompt template, (b) ✅ survival curves + cause/victim
   charts drawn in-terminal, built as an open registry so new charts slot
   in, (c) ⬜ tentative stretch — an actual AI-generated song, still
   undecided pending an API/cost decision, and deliberately optional:
   (a)'s copy-paste workflow gets the same result at no cost.
6. 🟡 Naming the fighters — `report_attribution`, so combat is joined to
   real `unit_id`s instead of DF's reassignable job titles. Capture, the
   sparring filter and whole-fort indexes are done; names on the
   attribution payload have landed in code but are still unconfirmed on
   real data (every existing event predates the field), and partial-pair
   labelling is deferred. See `plan.md`.
7. ✅ Log every announcement — the Lua's 33-of-357 category allow-list was
   dropping ghosts, stress warnings, masterworks and the workshop-claim
   step of the mood arc, permanently. (a) ✅ capture: whitelist removed,
   `report_type` → `event_type` resolved in `schema.py`, and
   `EVENT_PARSERS` no longer silently drops uncurated types,
   (b) ✅ narrate: ~40 new event types in the account (ghosts, the mood
   arc's claim step, masterworks, the tantrum spiral, cave-ins, mandates,
   the trade arc), stress warnings collapsed into runs, the death
   double-count closed, and job-cancel spam plus blow-by-blow mechanics
   rejected explicitly rather than by omission, (c) ✅ docs.
   **Verified in-game 2026-08-08** — 94 report types, 63 of them non-combat,
   in a single 17,950-event sitting. The pre-phase-7 allow-list was 33
   categories, so nearly two thirds of that session's variety would have
   been dropped at the source, unrecoverably.
8. 🟡 Artifact descriptions — artifacts were logged with a name and nothing
   else. Three separate silent failures: `getReadableDescription()`
   short-circuits on artifacts and never reaches the decorated description;
   the `artifact_image` traversal read a field that doesn't exist at that
   level, raising mid-handler *after* `artifact_creation` had been written
   (6 creations logged, 0 images); and only the first `ART_IMAGE`
   improvement was read, so every band, spike and encrustation was dropped.
   ✅ `improvements`/`material`/`decorated_description`/`art_description` on
   the payload, the image traversal fixed, and `bard/curate.py` composing
   the decoration prose DF only ever writes into its own UI.
   **Verified in-game 2026-08-08** — 2/2 artifacts enriched, with `material`
   (`cave spider silk`) and 10 improvements on one shoe where the pre-phase-8
   log would have carried a name and nothing else. Encoding is separately
   confirmed (14 accented names, e.g. `Reg Dastotrìthar "Swordtrammels"`).
   **The engraved scene is still not readable** — see phase 10.
   Deferred: an artifact census over
   `df.global.world.artifacts.all` — `onItemCreated` explicitly skips
   traders, migrants and invaders, so imported artifacts never fire it at
   all, and nothing predating the logger is covered either. That census is
   the natural first piece of the planned "state of the fort" overview
   rather than a standalone errand.
9. ✅ Death causes — 586 of 614 deaths were logged as cause `"unknown"`,
   which read as a broken pipeline but was really DF's normal `-1` for
   "died of wounds", and buried the 489 of those that knew their killer.
   ✅ `cause` is `nil` rather than a fake `"unknown"`, `incident.death_cause`
   read as a fallback, `marked_for_slaughter`/`was_killed` captured so
   butchered livestock stops looking like a mystery, and an `autopsy` block
   (blood, starvation state, infection, and what the body showed) that
   works on animals — unlike the histfig death event, which only covers
   historical figures. `schema.classify_death()` is the one classifier both
   the chart and the account use. **The chart improvement is retroactive:**
   on existing logs it goes from one "unknown" bar of 586 to
   445 wounds / 84 no cause recorded / 11 struck down / 6 collision /
   4 bleed. **Fully verified in-game 2026-08-08:** 62/62 deaths carried an
   `autopsy`; `marked_for_slaughter` survives to death (16 of 40 animal
   deaths still marked), so butchery detection works as written; and the
   `incident.death_cause` fallback fires — 44 deaths resolved through it
   against 2 from `unit.counters` — which retires the open question of
   whether that second copy is ever populated when the first isn't. The
   ratio is the finding: the fallback isn't an edge case, it is the
   *primary* source, and dropping it would have cost 44 of 46 known causes.
   Deferred: `onSyndrome` (forgotten-beast extract deaths) and the histfig
   death event's weapon.
10. 🟡 What the body shows — phase 9's `autopsy` shipped with a `last_wound`
   field read from `unit.body.wounds`, which is **already freed** by the time
   `onUnitDeath` fires: DF clears the wound records during death cleanup,
   which runs before a unit stops being active and therefore before the hook.
   Two unit tests asserted prose built from that field and passed for the
   entire life of a field never once populated in a real game — a unit test
   can show a function does what it was told, never that it *runs*.
   ✅ replaced with `autopsy.damaged_parts`, read from
   `body.components.body_part_status` (body *state*, which survives cleanup
   for the same reason `blood_count` does), plus `artifact_image` now writing
   unconditionally with an `unresolved_reason` so silence stops meaning both
   "no engraving" and "couldn't read the engraving".
   **Partly verified in-game 2026-08-08, and the interesting half failed.**
   The mechanism works: 62/62 deaths carried entries and every `part`
   resolved to a readable word (`upper body`) — the four-hop
   `body_plan.body_parts[].name_singular[0]` chain was the likeliest thing
   to come back nil and didn't. The *data* is another matter: `missing` is
   set on all 89 parts of every dwarf and troglodyte that died, the part
   count is a per-species constant (dwarf 89, olm man 50, llama 43), and
   four cage-trap deaths are indistinguishable from spear deaths by it.
   `bone_loss`/`organ_loss`/`bone_damage` do vary (0–76) and are where any
   real signal lives. **The verifier passed this** — it asked "is the field
   present and does the name resolve", never "does it discriminate", which
   is the same shape of blind spot as the NaN bug. None of it reached the
   account: the injury clause in `_fmt_unit_death` is gated on there being
   no recorded cause, and phase 9's `incident` fallback now supplies one for
   nearly every death, so the gate silently suppressed the lot. That gate is
   the only reason the fort's liner notes don't currently read "the upper
   body missing" under every single casualty.
   Open: drop `missing`, decide whether the varying flags separate causes,
   and re-open `onUnitAttack` (route B).
   **The `artifact_image` half worked exactly as designed, and that is how
   we know it's broken.** The event fired for the first time in the
   project's history — one line, `resolved: false`,
   `unresolved_reason: "lookup_raised"`, `image_id: -1`, `image_subid: -1`.
   Under the old code this would have been silence, indistinguishable from
   an artifact with no engraving; instead it names the failing step and
   hands over the ids that caused it. `dfhack_script/probe-artifact-image.lua`
   then took that over 133 artifacts and found **two independent bugs**,
   each of which had been hiding the other:
   **(1) the image ids are assigned after creation** — the same improvement
   that logged `-1` from the hook reads `id=3, subid=173` afterwards, so the
   scene is not capturable at `onItemCreated` at all and the read has to
   move to the snapshot loop or an artifact census; and **(2)
   `df.art_image.find(id, subid)` is the wrong accessor**, raising on every
   one of ~40 valid id pairs. `image.id` spans only 0–3 across the whole
   fort while `subid` runs to 499 — a chunk id and a member index, exactly
   what the fields' `original-name` attributes say. Phase 10 had replaced
   the hand-rolled `art_image_chunk` traversal with that `find` to make
   correctness df-structures' problem; that swap was the regression.
   Settled head-to-head over the same 54 improvements: **`find(id, subid)`
   resolved 0, the chunk traversal resolved 39**.
   **Chunk residency turned out to be caused by DF doing artifact work**,
   demonstrated directly: probe immediately before a forced strange mood
   reported no resident chunks and resolved 0 of 54; immediately after, it
   reported chunks 0 and 3 resident and resolved *exactly* the 16 images
   living in those two. `chunk_not_loaded` is therefore the normal state,
   not a fault. The same run produced the project's **first engraved scene
   ever read — `the primeval fire`** — confirming the render path was
   correct all along.
   So both halves are **timing**, decaying in opposite directions: the ids
   don't exist yet at `onItemCreated`, while the chunk is guaranteed
   resident only at that moment. Rather than guess a delay that lands in the
   overlap, the planned fix is to **retry on the existing daily snapshot**
   for any artifact whose scene isn't captured yet — DF reopens the chunk
   every time it does artifact work, so a retry converts a narrow window
   into "eventually". See VERIFY.md and `plan.md`.

16. 🟡 The Overview and the Depths — the State of the fort tab could say what
   the fort *had* (artifacts, graves) and nothing about what it *is*. Three
   new censuses: `fort_terrain` (once per session — biome, region,
   surroundings, map size), `citizen_census` (daily — every citizen's raw
   stress, binned in Python against DFHack's own cutoffs, so the fort's
   spirits read as DF's seven bands with a median rather than a mean), and
   `level_activity` (twelve passes an in-game day — which levels of the fort
   see the most presence and how much of it is work, plus whether that has
   moved in the last year).
   ✅ capture, ✅ builders, ✅ two new sub-tabs, ✅ 25 new tests, ✅ four
   `verify_playtest` checks, ✅ **verified in-game 2026-08-11** — all four
   PASS on the first sitting. Both uncertain calls resolved
   (`df.biome_type.attrs[id].caption` returns the readable caption;
   `region_map_entry.region_id` does index `world_data.regions`), and the new
   timer measured **0.27 ms per pass**, i.e. ~3.2 ms per in-game day against
   the report snapshot's existing 5.17.
   Reading the output caught one bug the checks could not: temperature
   rendered as "-5528 °C" because `region_map_entry.temperature` is a 0-100
   worldgen slider and its own df-structures comment claims Urists (GOTCHAS).
   And a second bug the checks could not see either, reported by the player:
   **the level numbers were not the game's.** The Depths called the busiest
   level 142 where the fort's own screen calls it 13 — `unit.pos.z` is a raw
   map index and DF shows `z + region_z - 100`, with `region_z` unlogged and
   the offset (−129) therefore unrecoverable. Fixed in phase 17 below.
   Deferred deliberately: coffins (pairing an occupant to a slab is a second
   feature), rooms and their quality, the stockpile situation, standing
   military, nobles and mandates — each the same shape of census as this one.

17. 🟡 Levels carry elevations — one field (`region_z` on `fort_terrain`) and
   the reason the whole Depths section was unusable: every level was labelled
   with a raw map index, so a player looking for their own fort's elevation 13
   found numbers running 23 to 170 and concluded it was missing. A constant
   offset across a whole table is close to invisible — the shape, the ranking
   and the percentages all stay right.
   ✅ capture, ✅ conversion, ✅ elevation-first display with an explicit
   fallback for logs that predate the field, ✅ 5 new tests, ✅ a
   `verify_playtest` check that prints the offset so it can be read against
   the game in one glance. **Unrun** — needs one sitting on `LOGGER_VERSION`
   17.
   It also retired the surface-datum question: DF's elevations carry depth by
   themselves, so nothing derives a surface, and *"Open sky was seen at
   elevation 10 up to 13"* is a fact rather than a movable reference point.
