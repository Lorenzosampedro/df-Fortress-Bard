# Implemented

The record of work already shipped — what was built, what was **rejected and
why**, and the bugs found along the way.

**Read this when reworking an existing feature.** The reasoning behind a
decision usually lives here rather than in the code, and the rejected
alternatives are the part most likely to save you from re-litigating a
settled question. You do *not* need it to start new work — `plan.md` holds
live plans, `GOTCHAS.md` holds the non-obvious behaviour you need before
writing a DFHack call.

## Find it by area

| If you're touching… | Read |
|---|---|
| ingestion, session splitting, the JSONL envelope | Phase 3 |
| any event type, `onReport`, invasions | Phase 4, Phase 7 |
| the Bard TUI, curation, charts, the LLM prompt | Phase 5 |
| the Bard feeling slow, or the staged load | Opening a large fort |
| combat attribution, naming fighters, sparring | Phase 6 |
| announcement coverage, noise filtering | Phase 7 |
| artifacts, improvements, art images | Phase 4, Phase 8, Phases 11 and 15 |
| death causes, the autopsy, butchery | Phases 9 and 10, Phase 46 |
| encoding / CP437 | Phase 8 (and `GOTCHAS.md`) |
| State of the fort: cemetery, museum, overview, depths, bestiary | Phases 13, 14, 16 and 27, Next — "State of the fort" |
| charts and their tabs, survival | Phase 19, Phases 31 and 32 |
| Chronicle, Nemesis, Moods, Wealth | Phases 29, 30, 31 and 43 |
| following a running game | Phase 20 |
| the Map, and the scanned rock | Phases 21, 44, 45 and 49 |
| the Engraving, called the Codex at first | Phases 25, 26, 28, 33 to 35, and 38; Phase A |
| which saves and sittings are true | Phase 36a, Logger 18 |
| the liner notes | Phases 37, 46 and 47, Phase C |
| the prompt for an AI | Phase 5, Phase B |
| kin, dreams, a dwarf's page | Phases 41 and 42 |
| installing, the demo, where logs go, the README | Phase D (24), Phase E |
| splitting a file, moving code | Phase 17, Phase F |
| the test gate | Phase G |

Chronological below, oldest first, since later phases reference earlier ones.

---

## Done

1. **Scaffold** — folder structure, README, requirements.txt, .gitignore, CLAUDE.md.
2. **Lua script (`dfhack_script/fortress-logger.lua`)** — `unit_arrival`
   (`eventful.onUnitNewActive`) and `unit_death` (`eventful.onUnitDeath`),
   session file rollover on `SC_WORLD_LOADED`/`SC_WORLD_UNLOADED` plus a
   same-session-load fallback via `dfhack.isWorldLoaded()`. Verified
   working in-game — `logs/raw/session_region2.jsonl` exists and is
   receiving events.


## Phase 3 — `analysis/ingest.py` + `analysis/schema.py` (done)

Goal: load one or many `logs/raw/*.jsonl` files into pandas, with
`unit_arrival`/`unit_death` parsed into typed sub-dataframes ready for
`lifelines` survival analysis. Only these two event types exist yet —
build the loader to be extensible to more (phase 4), not hardcoded to
just these two.

**`schema.py`**
- Define the envelope shape and a registry mapping `event_type` string →
  a parser function that flattens that event's `payload` into a row
  (plus the shared `tick`/`year`/`season` fields).
- Validation: skip/warn on lines that don't parse as JSON or are missing
  required envelope fields, rather than crashing the whole load — session
  files come from a live game process, partial/corrupt lines are possible
  if DF crashes mid-write.

**`ingest.py`**
- `load_sessions(path)` — accepts a single `.jsonl` file or a directory
  (loads all `session_*.jsonl` within it), returns a dict of dataframes
  keyed by event type (or a combined raw dataframe + per-type views —
  decide during implementation, whichever is more ergonomic for the
  notebook).
- Compute an `absolute_tick` column (`year * 403200 + tick` — 403,200
  ticks/year is fortress mode's fixed tick-per-year count, see
  `dfhack_api_research` memory) so durations spanning a year boundary are
  correct. `tick` alone resets every year and is NOT directly comparable
  across rows from different years.
- Deaths dataframe: join `unit_arrival` and `unit_death` on `unit_id` to
  get `duration = death.absolute_tick - arrival.absolute_tick`, plus
  `cause`, `race`, `killer_race`. Units with a death but no matching
  arrival (embark starting dwarves, or arrivals logged before this script
  was running) should still appear, with `duration` left null rather than
  dropped — `lifelines` handles censored/missing data, don't silently
  discard rows.
- Arrivals dataframe: raw fields as logged (`is_visitor`, `is_merchant`,
  etc.) — classification into "migrant wave / born-in-fort / visitor"
  happens here in Python, not in Lua (see README's design principles).
  A reasonable first pass: `is_visitor` → visitor; `is_merchant` →
  merchant; `is_diplomat` → diplomat; `birth_year == year` at arrival →
  born-in-fort; else → migrant. Treat this as a first cut to sanity-check
  against real data, not a final rule.

**Proof of round-trip**: once built, run it against the real
`session_region2.jsonl` this repo already has, not just synthetic data.

**Result:** built and verified against the real `session_region2.jsonl`.
Turned up one unplanned issue: some DF unit names contain non-UTF-8 bytes,
which crashed a plain `utf-8` file read — fixed with `errors='replace'`
in `ingest.py` (see GOTCHAS.md). Real data in that session has 6 deaths
but only 1 arrival logged, so 5 of 6 `duration` values are `NaN` (no
matching arrival) — correctly kept as censored rows rather than dropped.


## Phase 4 — Remaining event types (done)

Design settled via a `/grilling` pass (2026-08-01) before writing any code.
Superseded the original per-category-guesswork approach below with a
single primary mechanism, once research turned up how much it actually
covers.

**Primary mechanism: `onReport(reportId)`.** `df.report` (`df.item.xml`
struct `report`, instance-vector `$global.world.status.reports`, key
`id`) carries `.text` — DF's own pre-written human-readable line — and
`.type`, an `announcement_type` enum with ~121 categories
(`df.g_src.basics.xml`). Most of Phase 4's originally-separate,
individually-researched hooks turn out to be specific categories of this
one event. `manageReportEvent` (`EventManager.cpp` line ~1102) is a cheap
incremental check (binary-search from the last-seen report id, same
pattern as `ITEM_CREATED`'s `manageItemCreationEvent`) — frequency isn't
cost-sensitive here either.

**Mapping rule: one `event_type` per `report.type` category**, decided
in Lua (e.g. `report.type == STRANGE_MOOD` → `event_type: "strange_mood"`).
This isn't a judgment call the way arrival classification was — `type` is
already an unambiguous, named fact straight from the game, so relabeling
it in Lua is the same reasoning that already justified filtering
`item.flags.artifact` in Lua rather than deferring to Python.

**Categories in scope for this pass**, grouped by the original phase-4
targets plus bonus finds surfaced while scoping:
- **Moods** — `STRANGE_MOOD` (start), `ARTIFACT_BEGUN`, `MADE_ARTIFACT` /
  `NAMED_ARTIFACT` (outcome). Gives the start→outcome arc that was
  previously unresolved, alongside the existing `onItemCreated` +
  artifact-filter hook (phase 4 already shipped) for the created item's
  structured facts.
- **Combat** — `BEAST_AMBUSH`, `MEGABEAST_ARRIVAL`, `WEREBEAST_ARRIVAL`,
  the `AMBUSH_*` family for notable-attacker arrivals; plus
  `COMBAT_STRIKE_DETAILS`, `COMBAT_STRIKE_DETAILS_2`, `COMBAT_GRAB_TEAR`
  for the actual wound/dismemberment flavor text (funny/gory hit
  descriptions) — these carry real log-volume cost (a single fight can
  produce dozens of strike-detail reports), accepted deliberately rather
  than capped/sampled. Purely mechanical categories (dodge/block/parry,
  wrestling-hold mechanics, charge-collision physics) are excluded —
  narratively flat and numerous.
  - `onInvasion(invasion_id)` kept as a **separate**, additional hook —
    nothing in the report categories signals "a siege/invasion force has
    arrived" as a macro event (the categories above are about individual
    notable creatures, not a coordinated wave).
  - `onUnitAttack(attackerId, defenderId, woundId)` **dropped** — its own
    C++ (`manageUnitAttackEvent`) scans the same `reports` list looking
    for wound-related lines, so it's re-deriving what the
    `COMBAT_STRIKE_DETAILS`/`COMBAT_GRAB_TEAR` categories already give us
    directly.
  - Identifying "this strike detail is the one that killed them" means
    correlating a strike-detail report with a nearby `CITIZEN_DEATH`/
    `PET_DEATH` report on the same unit — deferred to Phase 5 curation,
    not solved at the logging layer.
- **Tantrums** — `BERSERK_CITIZEN`. (Plan previously said "no direct
  event found yet" — it exists, just inside the report system.)
- **Nobility** — `NOBLE_ARRIVAL`.
- **Trade** — `CARAVAN_ARRIVAL`, `DIPLOMAT_ARRIVAL`, `TRADE_DIPLOMAT_ARRIVAL`.
- **Bonus, not on the original list** — `BIRTH_CITIZEN` (complements
  `unit_arrival`), `MASTERPIECE_CONSTRUCTION` (a skill-milestone tier
  below true artifacts, still a good story beat).
- Lower priority, deliberately left out of this pass: `CAVE_COLLAPSE`,
  `PET_DEATH`, `MAGMA_DEFACES_ENGRAVING`, `ENGRAVING_MELTS`,
  `MASTER_ARCHITECTURE_LOST`/`MASTER_CONSTRUCTION_LOST`.

**Rich detail lookups, once we have the relevant unit/item in hand:**
- Artifacts — `dfhack.items.getReadableDescription(item)`
  (`Lua API.rst` ~line 2199): the actual translated, decorated
  description string, no manual assembly needed.
- Creatures/megabeasts — `caste_raw.description` (`df.creature.xml` line
  1021, raw `DESCRIPTION` token), reached via
  `df.global.world.raws.creatures.all[unit.race].caste[unit.caste].description`.
  Per-caste, not per-species.

**Known unsolved, deliberately deferred — revisit once an MVP of phase 4
is running, not before:**
- Mood failure outcomes (insanity, becoming a ghost, etc.) — no clean
  `report.type` category sits next to `STRANGE_MOOD`/`MADE_ARTIFACT` for
  this; needs its own research pass when it's actually blocking something.
- Trade caravan *departure* — lower priority, unchanged from the original
  phase 4 note; may not need a dedicated signal at all.

**Resolved (2026-08-02):** nobility *promotion* was listed above as
unsolved ("no report category found for the internal case") — that was
wrong, not actually true. The original `announcement_type` scan only
covered 121 of the enum's real 357 categories (a fixed grep line-window
that happened to stop partway through, with no signal at the time that
it was incomplete — see GOTCHAS.md). `FORT_POSITION_SUCCESSION` and
`ELECTION_RESULTS` were sitting past that cutoff and cover exactly this.
Found only by playing the game and noticing a real mayor election never
got logged — not by re-reading the source more carefully on purpose.
Added as `noble_position_change`/`election_results` (kept as two separate
event_types rather than merged, since both are tagged
`alert_type='NOBLE'` with no comment distinguishing them further).
**Open question this raises:** the same incomplete scan likely missed
other categories worth having (marriages, more tantrum-spectrum states,
crime/rumor events, military rank changes were all spotted in the
now-complete 357-item list but not yet evaluated for inclusion) — a
decision for whenever phase 4's category list gets revisited again, not
resolved here.

**Also added this session, from real in-game play:**
- `session_started`/`session_ended` events (`fortress-logger.lua`'s
  `SC_WORLD_LOADED`/`SC_WORLD_UNLOADED` handlers) — a single fort's log
  can span multiple separate sittings (append-mode, keyed only by save
  name), so these mark session boundaries within one file. Needed before
  Phase 5's Bard can know what "this session" even means.
- Confirmed (not assumed) that `artifact_creation`'s `description` field
  (added earlier in phase 4) is working correctly in real logged data —
  see `session_region2.jsonl`, e.g. `"description":"Dolil Tokthat, The
  Locks of Scorning (Crown)"`. If it's not visible in-game, the likely
  cause is an install still running an older copy of the script (see
  README's updated Setup section — the whole `dfhack_script/` folder
  needs to be on DFHack's script path now, not a single symlinked file).
- **`artifact_image`** — a new event type, distinct from the above. That
  `description` field is the item's translated *name*, not the
  engraved/decorated scene an artifact often carries (e.g. "a crown made
  of gold with an image of a lion killing a dwarf, commemorating the
  death of Tulon McUrist in the year 4" — this was the actual, specific
  ask that led to this research). Real chain confirmed via
  `df-structures`: `item.improvements` → the entry where
  `imp:getType() == df.improvement_type.ART_IMAGE` → `imp.id`/`imp.subid`
  → `df.art_image_chunk.find(id).images[subid].art_image` → that
  `art_image`'s `.elements`/`.properties`/`.event`/`.artist`/`.year`.
  Rendering an element/property to text needs
  `df.new('string')` + `obj:getName(str, ...)` + `str.value` (the C++
  string-output-parameter calling convention, confirmed via
  `DFHack/scripts/feature.lua` — wrapped in `dfhack.with_temp_object` for
  guaranteed cleanup). One real correction made mid-research: a
  same-looking traversal in `Tachytaenius/df-hacking-modding/
  megabeast-source-ritual.lua` looked like precedent at first, but that
  script's own relevant code path is gated behind a top-level
  `qerror("TODO: Properly load art image")` that fires immediately — its
  author never actually exercised that code either, so it was evidence
  of plausible shape, not proof; the final implementation follows
  `df.art_image.xml`'s actual struct definition instead (`chunk.images[i]`
  is an `art_image_chunk_memberst` wrapper with one field, `.art_image`
  — not the image itself, which that script's version assumed).
  **Scope boundary, deliberately not solved:** the linked `.event` is a
  `history_event`, whose polymorphic subtypes (dozens of them, each with
  their own specific fields) have no generic "describe this event"
  function — only the cheap base-class fields (`getType()` name, `year`)
  are logged; fully resolving "commemorating the death of X" is a
  follow-up. Also not covered: statues/figurines carry an `.image` field
  directly rather than via `.improvements` — a second follow-up case.

For each category actually implemented: cite the source (CLAUDE.md's
API-accuracy rule), explain the approach before writing code, implement,
update README, then stop for review before moving to the next — don't
batch all of phase 4 into one uninterrupted pass.

**Result:** implemented in one pass (Lorenzo opted to batch, since the
`/grilling` session above already did the per-category research/design
step for all of them up front — the substance of "explain before
implementing" was already satisfied, just not spread across separate
stop-and-review checkpoints). Added to `fortress-logger.lua`: the
`onReport` handler with the full `REPORT_EVENT_NAMES` mapping table, the
separate `onInvasion` handler, and enrichment of the two existing hooks
(`artifact_creation` gained `description` via
`dfhack.items.getReadableDescription`; `unit_arrival` gained
`race_description` via `caste_raw.description`). Also closed a gap this
surfaced: `analysis/schema.py`'s `EVENT_PARSERS` registry only had
`unit_arrival`/`unit_death` — every other event type, including the
already-shipped `artifact_creation`, was being silently dropped by
`ingest.py`. All current event types are now registered (using the
generic `_flatten`, no per-type reshaping needed yet). Re-ran the phase-3
round-trip test against `session_region2.jsonl` to confirm nothing broke.
**Not yet done:** in-game verification of any phase 4 event actually
firing — everything here is sourced/verified against DFHack source, not
seen live yet, same caveat as `artifact_creation` had after phase 4's
first pass.


## Phase 5 — The Bard (player-facing narrative command)

Goal: a manually-triggered, player-run command ("sing me a song of this
session") that presents a fort's recent history back to the player, with
multiple output modes. Trigger is deliberately manual, not automatic on
`SC_WORLD_UNLOADED` — the player decides when the bard performs, same
reasoning as any other opt-in tool.

**Product direction, settled 2026-08-02: a standalone Python app, not an
embedded in-game companion.** The original vision was for the Bard to
feel embedded in the game itself. That's not actually buildable — DFHack's
Lua has no way to run Python (confirmed live: `os.execute`/`io.popen`
both `nil`) and there's no reverse bridge either, so Lua and Python can
only ever communicate through the JSONL file, asynchronously. Given that,
the Bard is a standalone app the player opens themselves — before,
during, or after a session — pointed at a log range, producing (a)/(b)/
(c). `gui/bard`'s `bard_requested` bookmark is downgraded to an optional
flourish, not a core mechanic: the app defaults to summarizing the most
recent complete session (via `session_started`/`session_ended`) without
needing any in-game step at all.

**Interface: a terminal UI, via `textual`** (the same authors' library as
`rich`, built on top of it, with actual interactive widgets/panels — not
just colored print statements). Chosen over a local web app (Streamlit —
better fit for `plotly`'s interactivity, but needs deliberate work to not
look like a generic dashboard) or a full desktop GUI (Tkinter/PyQt — most
effort, and the least natural fit, since DF itself has never been a
windowed app) specifically because a curses-style terminal UI is the most
authentic match to DF's own visual identity, and the cheapest real "GUI"
of the options. Needs `textual` added to `requirements.txt` (not yet
done).

**Trigger mechanism (decided and implemented, 2026-08-02):** `gui/bard`
(`dfhack_script/gui/bard.lua`), a DFHack console command (or bindable to
a hotkey via DFHack's own `gui/hotkeys` menu). Two things were confirmed
live in-game before settling on this shape, not guessed:
- `os.execute`/`io.popen` both return `nil` in DFHack's embedded Lua —
  confirmed via the `:lua` console. This rules out Lua shelling out to
  run the Python pipeline directly (see GOTCHAS.md). The bridge instead
  reuses the exact envelope mechanism already built: on accepting the
  in-game `showYesNoPrompt` confirmation, `gui/bard` writes one more
  `bard_requested` event into the same session's JSONL log — no new file
  format, no new bridge. The Python side reads that event later, run
  separately by the player on their own schedule (not yet built).
- Auto-popping the confirmation dialog automatically at `SC_WORLD_UNLOADED`
  was considered and set aside: every real `showYesNoPrompt` usage found
  in `DFHack/scripts` triggers it from a player-run command, none from a
  state-change callback during world teardown — untested territory, and
  there's a real sequencing risk (the log file closes in the same
  handler before an interactive dialog could resolve). Went with the
  fully-precedented shape instead: a plain player-run command, matching
  every real example found.

Shipped alongside this: `dfhack_script/fortress_logger_common.lua`, a
`reqscript()`-shared module (`require()` is for `hack/lua/` library
modules, not sibling scripts — see GOTCHAS.md) holding `LOG_DIR`, envelope
encoding, and `current_log_path` (the currently-open session file, set by
`fortress-logger.lua`, read by `gui/bard.lua` — avoids a second,
independently-recomputed guess at the path that could drift from the
real one). `fortress-logger.lua` refactored to use it; behavior/output
format unchanged. README's setup instructions updated accordingly (the
whole `dfhack_script/` folder now needs to be on DFHack's script path,
not just `fortress-logger.lua` symlinked alone, since `gui/` and the
common module both need to be discoverable too).

**Not yet built:** the Python-side consumption of `bard_requested` — i.e.
modes (a)/(b)/(c) themselves. That's the next real design pass for this
phase.

Kept as its own phase, separate from phase 3's data plumbing, so the
ingestion layer stays presentation-agnostic (same reasoning as Lua staying
"dumb" and pushing interpretation to Python — each layer does one job).

**Design principle: all three modes below should be built to grow, not as
a fixed one-time list.** New event types (phase 4), new chart ideas, new
curation rules — all should be able to slot in later without restructuring
the mode itself.

**(a) Curated event log ("liner notes")** — a readable, *curated* text
pull of what happened (not a raw JSONL dump, not a dataframe). Output is
plain text, copyable to clipboard, meant for the player to either read
directly or paste into an LLM of their own choosing to generate a
narrative.
- To make that second use case actually easy without requiring this
  project to hold an API key or incur any cost: bundle a **fixed,
  pre-written prompt template** alongside the curated log when the player
  chooses the copy-to-clipboard option — the player pastes both the
  template and the log into whatever LLM they already use. This is the
  low-cost workaround for mode (c) below, and should ship before (c) is
  ever attempted.

**Curation rule, settled 2026-08-02 (first cut, to be sanity-checked
against real data, not a final rule):**
- Always include: `unit_death`, `artifact_creation`/`artifact_image`, the
  mood arc (`strange_mood`→`artifact_begun`→`made_artifact`/`named_artifact`),
  `megabeast_arrival`/`werebeast_arrival`/`beast_ambush`, `invasion`,
  `tantrum`, `noble_arrival`/`noble_position_change`/`election_results`,
  `birth_citizen`, `masterpiece_construction`, `population_change`.
- `unit_arrival`: migrant waves are included after all (not filtered
  out) — grouped by matching `(year, tick)` into one wave and reported as
  a count ("a migrant wave of 6 dwarves arrived..."), rather than either
  dropping them or listing each migrant as a separate line. Heuristic
  assumes DF spawns a whole wave in one instant; needs checking against
  real data. Non-migrant arrivals (visitor/diplomat/merchant) still
  filtered to notable ones only.
- `combat_strike`/`combat_grab_tear`/`ambush`: too high-volume to list
  individually (a single fight can produce dozens). First cut: correlate
  strikes landing within a few ticks of a `unit_death` (a proxy for "the
  killing blow") and include only those, plus a plain count of the rest.
- Excluded from the text itself, used only for scoping: `session_started`/
  `session_ended` (define the range), `bard_requested` (optional
  bookmark, downgraded to a flourish — see the product-direction note
  above).

**`population_change` deliberately isn't derived in Python from arrivals
minus deaths.** That was the first idea, but it doesn't match "what the
game considers population" (`dfhack.units.getCitizens()` — "all living,
sane citizens and residents currently on the map") — a Python-side
reconstruction would need correctly classifying every arrival as
citizen-or-not, and would miss population changes this project doesn't
otherwise capture (kidnapping, emigration). Logged directly in Lua
instead, checked from the same `onUnitNewActive`/`onUnitDeath` handlers
(the only two places population can change), only written when the count
actually differs from the last-logged value.

**(b) Data view** — survival curves per unit type/race (`lifelines`'
`KaplanMeierFitter` on the phase-3 deaths dataframe's `duration` column,
grouped by `race`; censored units handled via `lifelines`' built-in
support, not dropped) and a bar chart of most common `cause` values.
First pass: plain/functional plotting in
`analysis/notebooks/exploration.ipynb` (`plotly`). DF-flavored visual
styling is a stretch layered on top after the plain version answers the
question, not a blocker.
- Built as an open slot, not a fixed pair of charts — more graphs/data
  experiments should be addable here over time as phase 4 unlocks new
  event types (e.g. combat kill counts, artifact creation timelines) or
  as new questions come up.
- Known limitation to flag, not solve here: `race` is logged as DF's raw
  integer race id (see a real `session_region2.jsonl` line — `"race":637`),
  not a readable name. Resolving it needs the creature raws, which live in
  the game process, not the JSONL — group/plot by raw race id unless this
  gets revisited at the Lua layer.

**(c) Stretch, tentative: AI-generated dwarven song** — actually call an
LLM (feeding it mode (a)'s curated log with a prompt tuned for a "dwarven
bard" voice) to generate a stylized song/poem, rather than leaving that to
the player via mode (a)'s copy-paste workflow. Deliberately left
undecided/tentative: this is the only mode requiring this project itself
to manage an API key and absorb real per-call cost, which is a decision
to make on purpose, not default into. Mode (a)'s fixed-prompt-template
workaround exists specifically so this stays optional rather than
necessary — (b) and (a) should both be considered "phase 5 done" without
(c) ever being built.


### Phase 5 (a) + (b) — implemented 2026-08-02

Shipped as `bard/`, a standalone package run with `python -m bard`
(`--text` prints mode (a) without the UI, which keeps the curation logic
testable without driving a TUI and gives dumb terminals a fallback).
Layering is one-directional — `bard` depends on `analysis`, never the
reverse — so the ingestion layer stays presentation-agnostic, the same
principle as Lua staying dumb.

**New in `analysis/ingest.py`**, because mode (a) and (b) each needed a
view that didn't exist:
- `load_timeline()` — all events in order, `payload` left as a dict
  column. The per-type dataframes are the right shape for *measuring* one
  thing and the wrong shape for *narrating*, where the whole point is that
  types interleave.
- `split_sessions()` — splits on the `session_started`/`session_ended`
  markers, handling both messes real logs have: events before the first
  marker (the markers were added mid-fort) and a session with no end
  marker (game still running).
- `build_survival_table()` — see below.
- `_classify_arrival` promoted to public `classify_arrival`, since the
  Bard classifies arrivals too and two definitions of "migrant" would drift.

**Three plan assumptions that real data falsified**, all found by running
against `session_region2.jsonl` rather than by re-reading anything:
1. *Migrant waves don't share a tick.* The curation rule above said group
   by exact `(year, tick)`. Real waves trickle in ~100 ticks apart over
   ~550 ticks, so exact grouping reported six waves of one dwarf. Now
   chained on a one-in-game-day (1200 tick) window.
2. *Arrival flags don't identify migrants.* `is_visitor`/`is_merchant`/
   `is_diplomat` are false for vultures and tame camels exactly as they
   are for real migrants, so wildlife was being counted into migrant
   waves. `civ_id == -1` separates wild creatures but livestock share the
   fort's civ_id. Fixed at the Lua layer with `dfhack.units.isCitizen` and
   `isAnimal` (`Lua API.rst` 1505/1656) — a raw-lookup, not
   interpretation, so it doesn't breach "Lua stays dumb".
3. *`dfs["deaths"]` cannot support survival analysis.* Only 1 of 35 real
   deaths had a non-null `duration`, and the table has no censored rows at
   all — units still alive simply aren't in it. Fitting it would measure
   how long the *dead* lived. `build_survival_table()` builds the real
   population at risk (everyone whose arrival was logged, censored at the
   last observed tick if they didn't die): 28 usable rows instead of 1.

Also added to the Lua script while there: `race_name` and
`killer_race_name`, resolving DF's raw integer race id via
`creature_raw.name[0]` (`df.creature.xml` ~1490). plan.md previously said
to live with integer ids "unless this gets revisited at the Lua layer" —
this is that revisit. Ids are unresolvable after the fact (the raws live
in the game process, never in the JSONL), so this only fixes data logged
from now on.

**Curation decisions made during implementation, not settled beforehand:**
- Combat: a per-battle blow count placed at the battle's first blow
  (battles chained on a one-day gap), with killing blows — strikes within
  100 ticks before a death — quoted verbatim. The plan said "a plain count
  of the rest"; per-battle reads far better than one global number and is
  still bounded.
- `population_change`: one line per season, not one per change. Population
  is checked on every arrival and death, so a busy season yields dozens;
  the story only needs where it landed. Still "always included", just
  collapsed.
- Report-based events use DF's own `payload["text"]` verbatim. The game
  already writes the prose and there's no improving on its voice; only
  struct-derived events (deaths, arrivals, artifacts, population) are
  composed here.
- Mode (b) is always fort-wide, mode (a) is session-scoped. Survival
  curves fitted to one sitting are too thin to mean anything. Both scopes
  are labelled in the UI so it's never ambiguous.

**Extensibility, per the "built to grow" principle:** mode (a) has a
`FORMATTERS` registry keyed by event type (same pattern as
`schema.EVENT_PARSERS`) plus separate aggregators for high-volume types;
mode (b) has a `CHARTS` list of builder functions. Adding an event to the
story, or a chart to the data view, is one function and one registry entry
with no UI changes.

**Not yet done:** none of this has been driven from a real terminal — the
UI is verified through Textual's headless `run_test()` harness (session
list, chart mounting, tab switching, session re-selection and save all
pass), not by a human looking at it. The new Lua fields
(`race_name`, `is_citizen`, `is_animal`, `killer_race_name`) are sourced
and cited but, like the rest of phase 4/5's Lua, haven't been seen firing
in-game yet. Mode (c) remains deliberately unbuilt.


## Opening a large fort — the three-phase speed/UX pass (done)

Reported symptom: "opening the bard app takes a long while with a large
jsonl." Measured before touching anything, on the real Dangledmines fort
(8 files, 24.8 MB, 88,284 events): **13.0 seconds, every one of them a black
terminal.** The whole load ran inline in `on_mount`, so Textual could not
paint so much as a header until it finished.

Three separate causes, fixed as three phases. Numbers are wall-clock on that
fort, measured through Textual's headless `run_test()` harness. The
loading text itself was read in a real terminal and confirmed
2026-08-13 — the one part a headless harness cannot grade.

### A — filter before converting (5.2s → 0.29s)

Every census and index called `events.to_dict("records")` on the *whole*
timeline and then filtered to one event type. pandas boxes every cell of
every row through `maybe_box_native`; there is no lazy path. A log is
overwhelmingly combat chatter (78% here), so `build_depths` was converting
88,284 rows to reach 35 `level_activity` events. `_records_of(events,
*types)` filters first — measured 0.478s → 0.001s on that call.

`build_overview` had a second, dumber version of the same waste: its `empty`
fallback was built as a local *above* the guard that returns it, and that
dict literal calls `build_terrain(events)` and `build_spirits(events)`. Both
therefore ran twice on every non-empty fort — the profiler showed
`ncalls=2` — and the second pair was discarded. About 2 of that function's
2.6 seconds.

### B — parse the log once (`load_fort`, 2.95s → 1.90s)

`load_timeline` (narrative) and `load_sessions` (analysis) each read,
decoded, tagged, sorted and de-duplicated the entire log for themselves, and
the app called both. `load_fort` parses once and builds both views.

**Rejected: memoizing `_read_envelopes`.** It would have fixed the same
second and also helped fort-switching, but a cache keyed on file identity
goes stale against a log DFHack is still appending to, and the failure mode
is showing a fort that no longer matches its file. An explicit
"both views, one read" entry point has no lifetime to get wrong. Both
standalone loaders were kept — notebooks and `--text` want one view and
shouldn't pay to build the other.

**The trap it exposed, now in GOTCHAS:** `_backfill_payload_names` fills race
names into payload dicts *in place*, and `schema._flatten` copies those same
dicts into the per-type rows. So sharing one parse has an ordering
dependency — `load_fort` builds the frames **before** the timeline. It only
converges because both backfills read the same table and are idempotent; a
non-idempotent payload mutation would make the analysis frames depend on
which view was built first, silently. `tests/test_load_fort.py` pins both
orders.

### C — stage the load so the app is usable while it works

A/B halved the wait; it was still a freeze. The load now runs on a
`@work(thread=True, exclusive=True, group="load")` worker and paints in four
stages, cheapest-useful first. A thread rather than an async worker because
every step is CPU-bound pandas with no await points — on the event loop it
would block painting exactly as the inline version did.

| | before | after |
|---|---|---|
| first paint (app responsive) | 13.0s | **0.2s** |
| liner notes — the tab you land on | 13.0s | **2.7s** |
| state of the fort | 13.0s | 2.8s |
| charts | 13.0s | 4.9s |
| fully loaded | 13.0s | 4.9s |

Charts go last deliberately: they cost the most (2.6s of it importing
`lifelines`) and they are on the tab you did not open.

Each pane says what it is waiting for in its own words — `Reading 8 log
files · 24.8 MB`, then `✓ 88,284 events · 28 sittings`, while the census and
chart panes name their own wait. **Rejected: a progress bar.** Four stages
with known, unequal costs is not a continuum, and a bar that jumps
0 → 30 → 32 → 100 is a worse lie than naming the stage. **Rejected: a bare
spinner** — that is what the freeze already communicated, minus the freeze.

Two silent failure modes are created by making the load asynchronous, and
both are tested in `tests/test_app_loading.py`:

- **An account rendered before its indexes exist.** The sittings list fills
  in stage 1 and selecting a row fires `on_list_view_highlighted`
  immediately, but attribution and unit names arrive in stage 2. The result
  would not look early — it would look finished, with every fighter a job
  title. Hence the `_indexes_ready` guard in `_show_session`.
- **A superseded load painting over the one that replaced it.** Switching
  forts or double-pressing `u` leaves two workers reading; the loser wins if
  it finishes last. `exclusive=True` plus a `worker.is_cancelled` check
  before every paint. The test rigs the *abandoned* fort to be the slow one —
  with both equally slow it passed against a deliberately broken build,
  because the second load finished second on timing alone.

The stage-1 event count is the whole timeline, **not** the sum over the
sittings listed: `load_timeline_sessions` hides marker-only stubs (18 of 46
here), whose events still feed the fort-wide tabs.

### What this pass did NOT change

Nothing a reader sees. Verified by dumping every builder's structure, every
rendered fort-state page and every session's liner notes, for every fort in
`logs/raw`, in both branch modes, plus empty/`None` inputs — 13.2 MB — before
and after: **byte-identical.** A speed change that alters output is a
different change wearing a disguise.

**Deferred: an on-disk parsed cache.** Would make repeat opens of an
unchanged fort near-instant, and matters more as logs grow (this one reached
24.8 MB in a week). Not built: correctness risk (a stale cache shows the
wrong fort) against a 1.9s prize, when the visible wait is already 0.2s.

## Phase 6 — Naming the fighters (done; a save made by hand is still to be tried)

Combat reports carry no unit id, so the account can only name job titles.
That's not cosmetic: "Spearmaster" is a *role*, reassigned when its holder
dies and held by several dwarves at once. One real siege logged 1,031
strikes crediting a "Spearmaster" after the only dwarf with that title had
died, and DF's own wording used both "his" and "her" for it beforehand.
The same gap keeps combat out of the survival analysis entirely, since
`unit_death` has a `unit_id` and combat has nothing to join on.

Done:
- **Attribution capture** (`report_attribution`). Lua snapshots each unit's
  `reports.log` on a timer; Python inverts it into
  `report_id -> {unit_ids, category}`. Chosen over per-report lookup and
  per-frame batching after measuring all three — 5.17 ms per in-game day
  against 2.77 ms *per report*. See GOTCHAS and `probe-report-units.lua`.
- **Sparring filter.** DF emits identical `COMBAT_STRIKE_DETAILS` text for
  weapon drill and for a siege; the per-unit log category is the only
  thing that separates them. Training no longer reads as battle.
- **Whole-fort indexes.** `curate()` now takes `attribution`/`unit_names`
  built from the entire fort rather than the session being rendered. Both
  are keyed by world-global ids while a session is a slice, so a
  session-scoped index dropped joins the log already contained.

### Remaining

**B — name on the attribution payload. DONE and CONFIRMED 2026-08-10.**
Both halves landed: `flush_unit_reports` writes `name` (built lazily, since
most flushes emit nothing), and `build_unit_names` now reads
`report_attribution` as a weaker source than `unit_arrival`/`unit_death` —
arrival/death wins where it exists, and among attribution names the
*latest* wins, because a promotion is a new fact rather than a duplicate.

**Measured on the whole Dangledmines fort: 76 of 76 combat units named,
none unnamed.** The baseline was 15 of 19, with `[408, 544, 560, 717]`
unnameable — the bookkeeper, champion, Spearmaster and militia commander,
i.e. the entire military, all of whom predated the logger and therefore had
no `unit_arrival` or `unit_death` to carry a name. All four now resolve:

```
408  Nish Likottôsed "Inkystops", bookkeeper
544  `Asmel Giantbane' … "Truepaddled the Primitive Cave of Distance", champion
560  Nomal åblelokun Esästdumed "Bustshrines the Evaporated Fortification", Spearmaster
717  Vabôk Batôkåblel Nekik "Problembust the Cold", militia commander
```

The measurement could not move until the logger was reloaded and played,
because every `report_attribution` event written before the field carries no
name — the sequencing hazard noted below, seen through.

Note the sequencing hazard this exposed — a capture-side change is only
verifiable by playing, so `pytest` passing says nothing about whether it
works. See the `fortress_entity` entry in GOTCHAS.md, where a capture bug
sat undetected for a day precisely because nothing in the Python suite
could see it.

Original rationale, kept for the record:

Names only enter the log through
`unit_arrival`/`unit_death`, so any unit that predates the logger has no
name anywhere in it. In the current fort that is exactly the military —
the Spearmaster, champion, militia commander and bookkeeper are all
unnameable, which is why their rosters still read as roles. Fix: add
`name` to the `report_attribution` payload. `flush_unit_reports` already
iterates precisely the units involved and already emits one event per
unit, so this is one field, no new event type, no extra pass, no new
timer.

A separate `unit_roster` stream was considered and rejected as over-built:
it would emit ~540 units per snapshot (needing its own delta logic), and
a readable name embeds the profession, so it changes on promotion — once-
only emission freezes a stale name while emit-on-change needs per-unit
string comparison. Worth revisiting only if population-level analysis over
non-combatants is ever wanted, which is not currently planned.

**Provenance + branch detection — DONE.** Every event now carries
`source_file` and `branch`. A fort's history is a tree of saves, and the
append-only log was flattening it into a line, so a reloaded fort held two
versions of the same period and the account told both. Detection uses the
one signal that exists: game time running backwards, visible only in file
order — which is why tagging runs *before* the sort that previously
destroyed it. Measured on Region4: 5 reloads, 146 abandoned events, 4
deaths that never happened (including a named dwarf, Aban Gusilolon
"Coppergear", Clothier, who is alive in the canonical history). It also
corrected a survival-analysis error nobody would have seen — a unit whose
death was recorded from the abandoned branch, 46 in-game days early.

**Save markers + unremembered history — DONE.** `world_saved` events now
record when the save folder on disk changes, via `dfhack.getSavePath()` and
the newest `dfhack.filesystem.mtime()` across it, checked on the existing
once-per-in-game-day timer and again at world unload. That makes "events
after the last save were never written to disk" decidable, exposed as a
`saved` column (True/False/None-for-unknown, independent of `branch`).
The Bard gained `u` / `--unremembered`, which curates the discarded
playthroughs *separately* and marks them `✧` — blending them would be the
same failure branch detection exists to prevent. Ten such lines on Region4.

Verified in-game only as far as the logger loading cleanly; the save
detection itself has NOT been exercised yet — it needs a real save, an
autosave and a save-as to confirm all three register.

**Bug found while building it: `split_sessions` was dropping 1,034 events
(5% of Region4) — fixed.** Events falling between one session's end marker
and the next session's start were covered by nothing. Invisible because a
fort isn't played between sessions — except that once several files load
as one timeline and sort by game time, one file's events land inside
another file's gap. The invariant test had eleven arrangements and none
had that shape. Two now do.

**Fort naming corrected.** `fort_name` was the fortress ENTITY's name
(`your_site_civ`, the group of dwarves) rather than the fortress site's —
so a fort the player calls Dangledmines was logged as "The Boat of
Grooving". Now reads `plotinfo.main.fortress_site.name`, keeping the
entity's name as `group_name`. Future logs become
`session_Dangledmines_425.jsonl`; that rename does not re-fragment the
fort because grouping keys on `fort_entity_id`, and the manifest lists the
future filename in advance.

Also folded the year-116 log into the Dangledmines group. It turned out
not to be a new fort at all: same years, 4 identical `(unit_id, name)`
pairs with the legacy files, and 4 more ids matching with names that
changed by aging (Ghostly Mechanic → Mechanic, Horse Foal → Horse) —
continuity evidence rather than contradiction.

**Third item — partial-pair labelling. NOT NEEDED, measured 2026-08-10.**
`_attributed_pair` requires BOTH units to be named or it falls back entirely
to prose, so one unknown combatant hides a known one. This was deliberately
deferred until B landed, on the reasoning that if B named nearly everyone the
case would mostly disappear. It disappeared completely:

```
blows                                 12,117
  reach attribution with a unit pair  11,920
  both units named (real ids)         11,920
  fell back to prose labels                0
```

So the heuristic never has to be written, and the difficulty that made it
worth deferring — a blow gives an unordered pair of ids and an unordered pair
of text labels, with nothing saying which belongs to which — never has to be
guessed at. Worth keeping as the case for deferring rather than building:
the feature was designed, costed, and then deleted by a measurement.

Revisit only if a fort ever produces named-vs-unnamed pairs at volume, which
would mean units fighting who never arrived, never died, and never appeared
in an attribution snapshot.

**Still unproven in-game.** The `unit_death` flush and the
invader-arrives-and-dies-same-day path have never been exercised: the only
attribution data so far is sparring, where nothing dies. Real
`Combat`-category volume is 15 reports. Keep `probe-report-units` handy
for a siege, but do NOT leave it running during one — it costs ~2.77 ms
per report against a ~10 ms frame budget.

**Save detection still unexercised.** `world_saved` needs a real save, an
autosave and a save-as to confirm all three register. This is the last thing
in phase 6 that has never been tested.

## Phase 7 — Log every announcement (planned, not started)

Written 2026-08-06, before any code changes. Triggered by four reported
gaps in the logs — ghosts, artifacts, moods and warnings — which turned
out to be one structural cause, not four.

### The problem

`fortress-logger.lua` maps `report.type` through a 33-entry
`REPORT_EVENT_NAMES` table and returns early on a miss. DF has **357**
announcement types, so **324 are dropped at the source, irreversibly.**

GOTCHAS.md:283 already records that this table came from a scan that
covered ~121 of 357 categories. Mayor elections were found missing later,
in-game, and patched in. Ghosts, tantrums and masterworks are the same
bug — nobody had hit the moment that revealed each one.

An in-game census of `world.status.reports` on a live fort confirmed it:

| recorded by DF | logged by us |
|---|---|
| 12 `GHOST_ATTACK`, 2 `BUILDING_TOPPLED_BY_GHOST` | 0 |
| 21 `STRESSED_CITIZEN`, 1 `CITIZEN_TANTRUM`, 4 `POSSESSED_TANTRUM`, 1 `CITIZEN_LOST_TO_STRESS` | 0 |
| 4 `MOOD_BUILDING_CLAIMED` (the workshop-claim step of the mood arc) | 0 |
| 5 `MASTERPIECE_CRAFTED`, 2 `CAVE_COLLAPSE` | 0 |

Overall: 10,000 reports in the vector, 2,926 captured (29%), 7,074
dropped. The narrative payload — 52 distinct types covering ghosts, moods,
mandates, migrants, seasons, discoveries — is only **358 events (3.6%)**.
The rest is blow-by-blow combat (87%) and `CANCEL_JOB` spam (10%).

**The census total was exactly 10,000** — DF caps the report vector and
discards the oldest. So the game itself forgets; the JSONL is the only
durable record. This also means capture must happen live: there is no
backfill.

### Why a whitelist at all is the bug

`onReport` dropping unknown categories is filtering in Lua, on
unreplayable data — the one thing CLAUDE.md says the Lua must not do.
Adding ghosts + masterworks + tantrums yields a 40-entry whitelist with
the identical bug for the remaining ~315.

Verified from DFHack source (`library/modules/EventManager.cpp`,
`manageReportEvent`): it walks every new entry in
`df::global::world->status.reports` and fires every handler, consulting no
announcement flags. DFHack hands us 100% of what it sees. The loss is
entirely ours.

### There are TWO whitelists

`schema.py`'s `EVENT_PARSERS` comment: *"Anything missing from this dict
is silently dropped by ingest.py's `_build_event_dataframes`."* Fixing
only the Lua moves the loss one layer down and changes nothing
observable. Both must go in the same phase.

### Design

**Lua — a deletion.** Remove `REPORT_EVENT_NAMES` and the early return.
Every report is written as `event_type: "report"` with `report_type`
carrying the announcement name (already logged today), plus the existing
text/pos/report_id.

**Python — where the choosing moves.** `schema.py` gains a
`report_type -> event_type` mapping seeded with today's exact 33 names, so
downstream sees identical `event_type` values. Unmapped categories default
to the lowercased announcement name (`GHOST_ATTACK` -> `ghost_attack`).
`EVENT_PARSERS` stops being a whitelist: anything without a special parser
falls back to `_flatten` instead of being dropped.

The point of moving it: the mapping becomes revisable against forts
already recorded, without replaying anything.

**Backward compatibility.** Old logs carry a specific `event_type` and no
`"report"` envelope — normalisation is a no-op. New logs normalise to the
same names. `curate.py`, `charts.py` and `ingest.py` need no changes in
this phase.

**Optional, same handler:** log `report.flags.continuation`
(df.announcement.xml:32, already cited in GOTCHAS.md:176). `curate.py`
currently *infers* continuation with a text regex; logging the real flag
replaces a heuristic with a fact. Small and adjacent — veto if it feels
like scope creep.

### Risks

1. **Volume ~3.4x** report events. Accepted: the corpus is 6.9 MB and
   storage was separately evaluated and dismissed on 2026-08-06.
2. **Write throughput during a siege** — the handler does a JSON encode
   and file write per report, and would go from ~2,900 to ~10,000 per
   session. Currently handles the majority already. Measure for stalls
   rather than assume.
3. **Death double-counting (phase B).** `CITIZEN_DEATH` (11) and
   `PET_DEATH` (11) announcements would now be logged *alongside* the
   existing `unit_death` events from the separate `onUnitDeath` hook. The
   Bard could narrate every death twice.
4. **`_fold_continuations` behaviour shifts.** curate.py:434 drops orphan
   continuations whose parent was an unlogged category. Logging everything
   makes orphans nearly extinct — an improvement, but it changes existing
   combat summaries.

### Phases

- **7A — capture.** Lua inversion, schema normalisation, `EVENT_PARSERS`
  default. Verify in-game that `GHOST_ATTACK` reaches the JSONL. Stop for
  review. *Note: 7A alone will not change what the Bard shows.*
- **7B — narrate.** `curate.py` decides what surfaces: the mood arc with
  its claim step, the stress -> tantrum -> lost-to-stress spiral, ghosts,
  masterworks. Resolve the death double-count. Decide whether combat
  minutiae (dodge/parry/block) enriches a fight or drowns it.
- **7C — docs.** README event-type table, GOTCHAS entries for the 10,000
  cap and the two-whitelist trap.

### Tests

- An old-format line and a new-format `"report"` line for the same
  announcement normalise to the same `event_type`.
- An unmapped `report_type` still lands in a dataframe — proves the
  `EVENT_PARSERS` whitelist is genuinely dead, which is the failure that
  would otherwise be silent.
- Existing session fixtures ingest identically before and after.

### Phase 7 — implemented 2026-08-06

**7A (capture).** `REPORT_EVENT_NAMES` and its early return deleted from
`fortress-logger.lua`; every report now writes as `event_type: "report"`
with `report_type` carrying the category (falling back to the raw int if
outside the pinned enum). `schema.py` resolves it in `parse_line` — the
one point every line passes through — defaulting to the lowercased
category, with `REPORT_EVENT_OVERRIDES` holding only the deliberate
consolidations. `schema.parser_for()` replaces the `EVENT_PARSERS`
whitelist so nothing is dropped for lack of an entry.

**7B (narrate).** ~40 new FORMATTERS entries, all using DF's own prose.
`_aggregate_stress` collapses stress-warning runs (a week's window) since
that was the only new category with real volume risk. `DUPLICATE_EVENTS`
closes the death double-count — `unit_death` wins over DF's death
announcements, being the source with unit_id/cause/killer that the
survival table keys on. `NOISE_EVENTS` and `COMBAT_DETAIL_EVENTS` list the
rejected categories explicitly, and are excluded from `summarize()`'s
headline count.

**Deliberately deferred:** folding dodges/parries/blocks into
`_aggregate_combat`. It would enrich rosters and attribution coverage, but
it changes what "N blows struck" claims on every existing battle line, so
it deserves its own evidence rather than riding along here.

**Tests.** `test_report_normalization.py` (18) and `test_curate_phase7.py`
(20). Checked against the unfixed code: 17 of 18 and 15 of 20 fail there.
The 5 that pass either way are regression guards — uncurated types were
already skipped by omission, so they document the intent (someone adding
`citizen_death` to FORMATTERS later gets caught) rather than proving
today's fix.

**Not verified.** The Lua has not been executed — no interpreter locally.
In-game check: confirm `"event_type": "report"` lines appear, and that
`GHOST_ATTACK` or `STRESSED_CITIZEN` is among them. Phase 6's unconfirmed
`name`-on-attribution measurement becomes checkable in the same session.


## Phase 8 — Artifact descriptions (done, unverified in-game)

Written 2026-08-07. Triggered by "artifacts are still lacking" — the
descriptions in the log were just names. The starting question was whether
DF's flavour prose could be captured at all, since DFHack's own
`markdown.lua` only gets it by simulating mouse clicks.

### What the research settled

The prose ("This object menaces with spikes of steel") is composed into
`main_interface.view_sheets` on demand, when the player opens the item
sheet. It is not stored. `markdown.lua` reads it by writing
`df.global.gps.mouse_x/mouse_y` and firing `gui.simulateInput(screen,
'_MOUSE_L')` three times to walk the tabs, then reading the buffer — a
screen-scraper with hardcoded per-mode offsets its own comment admits may
break on DF updates. **Unusable from an event hook**: the synthetic clicks
land on whatever the player is actually looking at.

But the prose is generated from data that is on the struct permanently:
`item_constructed.improvements`, one improvement ≈ one clause. Capturing
those and composing the sentence in Python is both possible headlessly and
the better fit for this project — the log holds facts, `curate.py` holds
wording, and the wording stays revisable without replaying a fort.

### Three silent failures found on the way

1. **`getReadableDescription()` short-circuits on artifacts.**
   `Items.cpp:751-758` tries book title → artifact name → decorated
   description, and the artifact branch returns early. For the one case
   this handler filters to, it yields the name alone. Six real artifacts
   were logged this way and nothing looked wrong, because a name *is* a
   description. The comment in the Lua had noticed the symptom and
   explained it as the two functions being different data; they are the
   same function, on the wrong side of a branch.
2. **`artifact_image` had never fired.** The traversal read `imp.id`, but
   `itemimprovement_art_imagest` nests the ids under a `compound name=
   'image'` (`df.item.xml:258-265`) and the base class declares no `id`.
   Reading an undeclared field *raises* in DFHack Lua. Since
   `artifact_creation` is written first, the raise aborted the rest of the
   handler after the creation event had landed: 6 creations, 0 images, no
   visible error. DF's own logs neither confirm nor deny it — they only
   cover sessions later than those artifacts — but df-structures settles
   it independently.
3. **Only the first `ART_IMAGE` improvement was read**, then `break`.
   Every band, spike and encrustation on every artifact was dropped.

### What landed

**Lua.** `improvements_of()` walks the whole vector, reading base-class
fields only (`mat_type`/`mat_index`/`maker`/`quality`/`getType()`) with
subtype fields behind `is_instance` guards. `art_description_of()` reads
the plain `description` string that statues, figurines and slabs already
carry. `artifact_creation` gains `decorated_description`, `material`,
`improvements`, `art_description`. The image traversal is fixed and both
loops now guard with `df.item_constructed:is_instance(item)` rather than
`if item.improvements then` — which was never a guard, since that line is
itself the raise it was meant to prevent.

**Python.** `_IMPROVEMENT_CLAUSES` maps each `improvement_type` to one
participial clause, composed in `_fmt_artifact_creation`. Identical
clauses collapse (DF records three separate bands of the same cloth);
same type in different materials stays separate. `ART_IMAGE` is
deliberately unmapped — the engraved scene has its own richer event.
Unknown types are skipped rather than guessed at, so a future DF version
adding one can't produce invented prose.

**Tests.** `test_artifact_descriptions.py` (18). Against the unfixed code
11 fail; the 7 that pass are regression guards — chiefly that artifacts
logged before this phase, which have none of the new keys, still render
the old line rather than crashing.

**Not verified.** The Lua has not been executed; no interpreter locally.
In-game check: create or wait for an artifact and confirm
`artifact_creation` now carries `improvements`/`material`, and that an
`artifact_image` line appears at all for an item with an engraved scene.

### Deferred, deliberately

- **Artifact census over `df.global.world.artifacts.all`.**
  `onItemCreated` is documented as skipping "traders, migrants, invaders,
  and spider webs", so artifacts that arrive with visitors or caravans
  never fire it, and nothing predating the logger is covered. The vector is
  global and readable headlessly (`exportlegends.lua` walks it the same
  way). Folded into the "state of the fort" work below rather than done
  standalone — it needs its own thinking about deduplicating against
  `artifact_creation`.
- **UI simulation** for the real prose. Viable only as a player-invoked
  `bard-describe` command, never from a hook, and fragile across DF UI
  patches. Options 1+3 above get the same content without touching the
  screen, so this stays unbuilt.
- **Resolving `written_content_ids` to titles.** Ids are logged; the
  lookup is a separate piece of research, same boundary as the history
  events on `artifact_image`.
- **Statues/figurines whose image comes via `.image` directly** rather than
  through `.improvements` — still unhandled, unchanged from phase 4.


## Phase 9 — Death causes (done, autopsy unverified in-game)

Written 2026-08-07. Triggered by "unknown is polluting the data" — deaths
from obvious in-game causes (combat, butchery) logged with no cause.

### What the measurement showed

Not a capture bug. `unit.counters.death_cause` is `-1` for **586 of 614**
real deaths, and `-1` is DF's normal value: it assigns a cause code only
for *special* deaths (drowning, collision, cave-in, old age, thirst).
Death from weapon wounds is the default and gets none. DFHack's own
`deathcause.lua` renders `-1` as literally `"died"`.

The pipeline was in better shape than the chart suggested:

| | count |
|---|---|
| deaths | 614 |
| incident record found | 580 |
| **killer known** | **489 (80%)** |
| neither cause nor killer | 112 (45 of them animals) |

So four deaths in five already knew who did the killing. The Lua wrote the
string `"unknown"` for all 586, and `charts.py` bucketed on it, producing
one bar taller than every other combined. The Bard's *prose* was already
fine — `_readable_cause` mapped `"unknown"` to `None` — so the complaint
was entirely about the chart and the dataframe.

### Routes considered

- **Autopsy** (`unit.body.wounds`/`blood_count`/`counters2.stored_fat`) —
  chosen. Works on **animals**, which is what the causeless deaths mostly
  are (337 olm men in one fort).
- **`history_event_hist_figure_diedst`** — richer (slayer *and* the weapon
  item, which is what `deathcause.lua` prefers) but exists **only for
  historical figures**. Rejected as primary, kept as a future enrichment
  for dwarves. This reversed the initial recommendation, which had led with
  the histfig event before the coverage question was asked.
- **`eventful.onUnitAttack(attacker, defender, wound)`** — the most precise
  option available: the last landed blow before a death *is* the killing
  blow, no correlation needed. Deferred because it is also the noisiest
  hook in the API and deserves a volume measurement of its own, not a
  ride-along.
- **`onSyndrome`** — forgotten-beast extract deaths currently read as
  causeless. Deferred.
- **Parsing DF's death announcement text** — cheap and retroactive, but
  English string-matching. Rejected as a primary source.
- **Incident census over `world.incidents.all`** — folded into the "state
  of the fort" work with the artifact census, same shape.

### What landed

**Lua.** `cause` is `nil` when DF recorded none (never the fake string);
`cause_id` keeps the raw `-1`; `cause_source` says which field answered.
`incident.death_cause` read as a fallback — a second copy on a record that
was *already being fetched* for `event_year`/`criminal` and simply never
read. `marked_for_slaughter`/`was_killed` flags. `autopsy_of()` reads
wounds (newest by `age` = the killing blow, with body part resolved through
`body_plan.body_parts[].name_singular[0]`), blood, and starvation state.

**Python.** `schema.classify_death()` — one classifier, tokens not prose,
in the analysis layer because both `charts.py` and `curate.py` need to
agree. Deliberately conservative: DF's verdict wins outright; starvation is
claimed only at `stored_fat == 0` (the one threshold df-structures actually
documents); low blood is *not* second-guessed into "bled out", because DF
has a `BLEED` cause and does set it.

### The NaN bug, found on real data

`classify_death` ran on both raw payload dicts and dataframe rows.
**`bool(float("nan"))` is `True`**, so `if row.get("killer_unit_id")` read
a missing killer as a present one — 91 of 550 deaths misfiled as
death-by-wounds, and the chart reported 529 wound deaths when only 489 rows
have a killer at all. Nothing raised; the number stayed plausible. Found by
checking the output against the earlier measurement rather than by a test —
the unit tests all used plain dicts with `None` and could never have hit
it. `schema._present()` now handles it, and five tests cover the seam
including one that asserts the dict and dataframe paths agree.

**Result, retroactive on existing logs:** one `unknown` bar of 586 becomes
445 killed by wounds / 84 no cause recorded / 11 struck down / 6 collision
/ 4 bleed.

**Tests.** `test_death_causes.py` (24).

**Not verified.** The `autopsy` block has not run in-game. In-game check:
confirm `autopsy.wound_count` is non-zero for a combat death and that
`last_wound.body_part` resolves to a readable name; confirm
`marked_for_slaughter` is still set at death for a butchered animal (it is
"marked for", so it may be cleared by the time the unit dies — if so,
butchery detection needs `was_killed` instead, which is why that flag is
logged).

### Also measured

Phase 6's open question: `name` is present on **36 of 274** attribution
events (13%).

### Phase 9 addendum — found while writing worked examples

Generating sample output rather than describing it surfaced three things
the implementation had wrong:

1. **`death_type` has a `SLAUGHTER` value**, near the end of the enum —
   missed by reading only as far as `COLLISION`. So DF sometimes names
   butchery itself. Left unhandled, a butchered animal would land on
   `slaughter` when DF labelled it and `butchered` when the heuristic
   guessed, splitting one real category across two chart bars.
   `classify_death` now maps both to `butchered`. (Same
   stop-reading-early mistake as the earlier `announcement_type` scan;
   now recorded in GOTCHAS as a pattern rather than a one-off.)
2. **`classify_death` said "starvation" while the account said "died".**
   The formatter read `payload["cause"]`, which DF leaves unset for
   starvation — so the token never reached the prose. Exactly the chart-vs-
   account drift the shared classifier was introduced to prevent, sitting
   in the code that introduced it.
3. **"died of cavein" / "died of drown"** — lowercasing an enum name reads
   as an enum. DFHack's own `DEATH_TYPES` table
   (`gui/unit-info-viewer.lua`) has canonical verb phrases; `_CAUSE_PHRASES`
   now mirrors it, minus its "experienced death by X" placeholders.

Worth noting the method: none of the three came from a test or a review
pass. They came from rendering real sentences and reading them. Tests
confirmed the code did what it was told; only the output showed that what
it was told was wrong.

### Phase 9 addendum 2 — capping the cause chart

`death_type` has 55 values; 46 are reachable in fortress mode once the
eight worldgen-only executions and the four DF marks "does not happen
anymore?" are excluded. With classify_death's own four tokens on top, the
chart's theoretical maximum is **58 bars**. `app.py` sizes a bar chart as
`12 + len(labels) * (widest + 2)`, so width grows linearly with bar count
and an uncapped chart gets unreadable rather than dense.

Capped at `MAX_CAUSE_BARS = 12` via `_cap_with_other()`: top 11 plus an
explicit "other" summing the tail. Deliberately **not** `.head(12)`, which
is what `deaths_by_race` does — dropping the tail is fine for races, which
nobody reads as a census, but this chart exists to account for every death
and bars that stop summing to the death count would misreport the fort.
"other" is appended last rather than sorted into place, since it's a bucket
rather than a cause and readers expect a bar chart's ranking to be real.

The unrecorded-share note is computed *before* capping, so its denominator
is every death rather than the visible ones.

Two test-writing notes worth keeping:
- The first version of the "counted before capping" test asserted a >25%
  unrecorded share could be folded away. It can't — anything over 25% of
  the total cannot be crowded out of the top 11. The test was rewritten to
  pin the denominator, which is the property that actually breaks if
  capping ever switches from folding to dropping.
- An earlier version used 400 of 1600 unrecorded and expected the warning.
  That's exactly 0.25 and the threshold is strictly greater, so the code
  was right and the test's arithmetic was wrong.

## Phase 10 — What the body shows (built, unverified in-game)

**Question it answers:** what actually happened to this creature, now that
`unit.body.wounds` has turned out to be unreadable at death.

### Why the current autopsy is half dead code

Verified on the 2026-08-08 playtest: `wound_count` is **0 on every death**,
including two troglodytes whose skulls a speardwarf shattered. Blood is
populated on the same records (4774 of 5880 — real loss), so `unit.body` is
readable; specifically the `wounds` vector is empty.

`manageUnitDeathEvent` fires when a unit stops being *active*, not at the
instant of death, so DF has already run its cleanup by the time we get the
callback. Blood is a plain int on the body and survives; `wounds` is a list
of allocated wound objects and gets freed.

So `last_wound`, `severed_parts` and `infection` are **unreachable**, not
untested. They ship today as fields that can never be populated.

### Two routes

**A — `unit.body.components.body_part_status`** (df.unit.xml:2792), a vector
of `body_part_status` bitfields indexed by the same body-part ids the
autopsy already resolves to names: `missing`, `bone_loss`, `bone_damage`,
`organ_loss`, `organ_damage`, `muscle_loss`, `spilled_guts`,
`motor_nerve_severed`. Read at death like the rest of the autopsy.

Why it should survive when `wounds` did not: it is a fixed-size vector of
flags describing the body's *state*, not a list of allocated event records.
DF has no reason to zero it — a corpse still shows its missing parts. That
is an argument, not evidence, and it carries exactly the same risk the
wounds field did.

**B — `eventful.onUnitAttack(attacker, defender, wound)`**, capturing the
wound while the defender is still alive, kept in an in-memory ring buffer
per unit and flushed into `unit_death` — the same shape as
`flush_unit_reports`. Log volume unchanged; only callback cost.

Measured volume on a real fort: **22,130 landed strikes against 301
blocked/dodged/parried**, so 98.7% of attacks land and this fires ~22k times
over a fort's life.

### Recommendation: A first, B only if A fails

A covers **every** death — drowning, fire, a cave-in — where B only covers
combat. A needs no new hook and no state. And A's one risk is now cheap to
settle: `verify_playtest.py` answers it in a single session, the same way it
just caught the wounds problem. B is the bigger commitment and mostly buys
*which blow*, where the narrative wants *what state the body was in*.

### What the log will hold

```json
{"tick": 118344, "year": 116, "season": "autumn", "event_type": "unit_death",
 "payload": {
   "unit_id": 4412, "name": "Urist Ducimlolor, Miner",
   "cause_id": -1, "cause": null, "killer_race_name": "goblin",
   "autopsy": {
     "blood_count": 112, "blood_max": 1400, "infection_level": 0,
     "stored_fat": 4200, "wound_count": 0,
     "damaged_parts": [
       {"part": "head",     "flags": ["bone_loss", "organ_damage", "muscle_loss"]},
       {"part": "left arm", "flags": ["missing"]}
     ]}}}
```

Flags only, no severity verdict — ranking them is Python's job and stays
revisable. `wound_count` is **kept deliberately** even though it is always
0: if a DF update ever populates it, that is something we want to find out
rather than have silently work.

### What the reader will see

```
  Urist Ducimlolor, Miner died, slain by a goblin — the head shattered and the left arm missing.
  Kadol Rimtar, Fisherdwarf drowned.
  Avuz Kìraredëm, Gem Cutter died — the right lung destroyed.
```

Severity mapping (most severe flag per part wins):
`missing` → "missing", `bone_loss` → "shattered", `spilled_guts` → "torn
open", `organ_loss` → "destroyed", `bone_damage` → "fractured",
`organ_damage` → "damaged", `muscle_loss` → "mangled". At most two parts
named per death.

### What the charts will show

Unchanged. `classify_death` keeps its current ladder; `damaged_parts` is
narrative detail, not a new cause. The one internal change: the `wounds`
branch stops reading `wound_count` (always 0) and reads `damaged_parts`
instead, so autopsy-only deaths with no killer can still classify as
`wounds` rather than falling through to `unrecorded`.

### Refuses to say

- **Which blow caused which injury.** `body_part_status` is cumulative, so a
  veteran's old missing finger is indistinguishable from a fresh wound. The
  account says what the body showed, never "the killing blow was".
- **A cause of death inferred from damage.** DF's verdict still wins
  outright; a dwarf can drown with an old scar.
- **Minor damage.** `skin_damage` and bare `muscle_damage` are bruising —
  every sparring session would produce them and drown the real signal.
- **Which of several damaged parts was fatal.**

### Unverifiable until playtest

- Whether `body_part_status` survives death **at all** — the identical
  question `wounds` just failed. If it does not, route A is dead and B is
  the only option left.
- Whether the body-part index still aligns with `body_plan.body_parts`
  after death.

Both go into `VERIFY.md` and `verify_playtest.py` in the same pass, per the
CLAUDE.md rule — this is precisely the phase that rule was written for.

### Phase 10 — implemented 2026-08-08

Built as specced above, plus two things the spec did not anticipate.

**`artifact_image` now always writes.** The playtest FAIL (`1 artifacts have
an ART_IMAGE improvement but no artifact_image event`) turned out to be
unanswerable from the log: the old handler wrote nothing unless the whole
chunk-lookup-then-render chain succeeded, so "no engraving" and "couldn't
read the engraving" produced identical silence. It now writes whenever the
improvement exists, carrying `resolved` plus an `unresolved_reason` of
`chunk_not_loaded` / `lookup_raised` / `render_raised`. The traversal also
moved to `df.art_image.find(id, subid)` — the accessor df-structures
generates from art_image's own `find-instance` helper — instead of
hand-rolling chunk lookup, and the render is behind `pcall` so a vmethod
raise costs the scene's text rather than the whole handler.

Root cause is still unknown, which is the point: the next playtest will
name the failing step instead of leaving another silence to reason about.
`art_image_chunk.id` carries the comment `art_image_*.dat`, so chunks
probably live in separate files and may not be loaded when an item is
created — a hypothesis the `chunk_not_loaded` reason exists to confirm.

**`logger_version` in `session_started`.** Third time getting log vintage
wrong: whole-file, then across sittings inside one file, then key-sniffing.
Key-sniffing broke on `damaged_parts`, which is legitimately absent when
nothing was damaged, so "field missing" started meaning two things at once.
The stamp settles the class structurally. Bump it whenever a payload
changes.

**Two dead tests removed.** `test_a_severed_part_is_reported...` and
`test_a_stuck_weapon_is_reported` asserted `last_wound` prose and **passed
for the entire life of a field that was never once populated in a real
game**. Worth remembering as the sharpest example yet of what a unit test
cannot see: it confirms the code does what it was told, never that the code
runs at all.

## Phase 11 — Reading the engraving (spec, not built)

**Question it answers:** what scene is carved on this artifact — the thing
DF writes into its own item sheet and nowhere else.

### Why it has never worked

Three separate defects, each hiding the next, all found 2026-08-08/10:

1. **Wrong accessor.** Phase 10 replaced the hand-rolled chunk traversal
   with `df.art_image.find(id, subid)` to make correctness df-structures'
   problem. Measured head to head: **`find` 0 ok / 57 failed; the traversal
   `df.art_image_chunk.find(id).images[subid].art_image` 19 ok**. `image.id`
   spans only 0–3 across 134 artifacts while `subid` runs to 499 — a chunk
   id and a member index, as the `original-name` attributes say, not a
   composite key.
2. **Ids lag creation.** At `onItemCreated` every ART_IMAGE improvement
   reads `-1`. Watched filling in live: a buckler went `-1,-1,-1` →
   `id=3 subid=178/179/180` across two probe runs minutes apart.
3. **Chunks are transient.** Residency was `NONE` on three separate days,
   and a forced strange mood flipped chunks 0 and 3 resident in one step,
   resolving exactly the 16 images living in them. It decays back overnight.

So creation time is the one moment guaranteed to have the chunk and
guaranteed *not* to have the ids. Hence a retry rather than a timed read.

### Design

**Retry on the existing daily snapshot.** Each in-game day, walk
`world.artifacts.all`, and for any artifact whose scene this session hasn't
captured, try to resolve every one of its ART_IMAGE improvements. Emit on
first success and stop trying that artifact. ~60 `find` calls per in-game
day on a loop that already walks the fort.

Rejected — **timed `dfhack.timeout` from the creation handler**: needs a
guessed delay landing inside an overlap of unknown width, gets one attempt,
and does nothing for the ~100 artifacts that predate the logger or arrive by
trade (`onItemCreated` skips traders/migrants/invaders entirely).

Duplicates across sittings are allowed rather than prevented — the Lua would
have to read back its own log to know what a previous session captured. The
consumer resolves them; see the dedup rule below.

### The two calls, settled 2026-08-10

**One event per SCENE, not one event per artifact carrying a `scenes` list.**
The list shape looks tidier and breaks on the retry. Chunk residency is per
chunk and transient, so partial resolution is the *normal* case: the coat's
five improvements can resolve on five different days. A `scenes` list then
forces one of three bad options — stop after the first success and lose the
rest (what the spec originally said), re-emit the whole event each time and
make Python merge two partial records per artifact, or withhold everything
until the last sibling resolves, so one stuck scene hides four readable ones
*and the log looks like the artifact has no engraving at all*. Per-scene
events make the retry per-improvement: stop retrying one once it resolves,
keep trying its siblings, nothing to merge and nothing lost. Volume is
~270 events over a fort's life.

**The scene attaches to the artifact's line, not to its own place in time.**
A deferred capture is timestamped when the chunk happened to load, which can
be a season after the artifact was made — narrating it chronologically dates
the artifact wrongly, quietly, in exactly the way branch detection exists to
prevent. `curate` indexes `artifact_image` by `item_id` in a pre-pass (the
same shape as the existing aggregators) and `_fmt_artifact_creation` prints
the scenes under the artifact. An artifact made in an *earlier* session has
no line here to attach to, so its scene gets one of its own, stated as the
reading it is.

That fallback needs the artifact's name on the image payload — the account
cannot say "the engraving on Lithrushibruk" from an `item_id`, and the
`artifact_creation` that holds the name may be in a different session's
slice. One `getReadableDescription` call per emitted event, which GOTCHAS
already records as returning exactly the artifact's name.

**What the log will hold** (one event per ART_IMAGE improvement):

```json
{"tick": 41200, "year": 117, "season": "spring", "event_type": "artifact_image",
 "payload": {"item_id": 133739, "improvement": 2, "captured": "deferred",
   "name": "Edodshar Shukarshan, Boredommiles the Tall Family (Coat)",
   "image_id": 3, "image_subid": 116, "resolved": true,
   "elements": ["the primeval fire"], "properties": [],
   "artist_hf_id": 3520, "image_year": 116, "quality": "Masterful"}}

{"tick": 3600, "year": 117, "season": "spring", "event_type": "artifact_image",
 "payload": {"item_id": 133739, "improvement": 8, "captured": "immediate",
   "image_id": -1, "image_subid": -1,
   "resolved": false, "unresolved_reason": "no_image_id"}}
```

`captured` is `"immediate"` when the creation handler got it and
`"deferred"` when the retry did. `-1` ids record as `no_image_id`, never
`lookup_raised` — five improvements on this fort are genuinely imageless,
and phase 9 already learned that a sentinel is a fact, not an error.

**Write volume is bounded at two events per improvement**, which is what
keeps the retry from spamming the log. The creation handler writes once for
every ART_IMAGE improvement whatever the outcome (phase 10's always-write
rule: silence cannot distinguish "no engraving" from "couldn't read it"), and
the daily sweep writes *only on success*. An improvement that never resolves
therefore appears exactly once, as the `no_image_id` record from creation.

Consequence accepted: an artifact that predates the logger and never resolves
produces no line at all, since the sweep is its only observer and the sweep
stays quiet on failure. Emitting a daily "still couldn't read it" for ~100
such artifacts would be ~270 events per sitting to say nothing new. The
account already refuses to claim a completion percentage, so nothing
downstream reads that silence as absence.

**The dedup rule: resolved beats unresolved, for the same
`(item_id, improvement)`.** An improvement normally produces the creation
record and then the resolved one, so the consumer has to prefer the second.
This is a *third* rule alongside the two already in the loaders — first-wins
for DFHack's re-reported deaths, last-wins for reloaded branches — so it
lives in `curate`, next to the rendering that needs it, rather than being
added to `schema` where it would look like a general policy.

**What the reader will see.** The scene attaches to the artifact's own line
rather than appearing where it was *read* — a deferred capture is dated
whenever the chunk happened to load, which could be a season after the
artifact was made:

```
✦ Edodshar Shukarshan, Boredommiles the Tall Family — a masterful cave
  spider silk coat, encircled with bands of olivine and menacing with
  spikes of silver.
   It bears the primeval fire.
   It bears a dwarf and a forgotten beast — slaying, commemorating a death
   in 114.
```

When the artifact was made in an earlier session and only its scene arrives
now, it gets its own line instead, stated as the reading it is:

```
✦ The engraving on Lithrushibruk, The Fetid Ash was read: a dwarf.
```

**What the charts will show:** nothing new. Scenes are lore, not counts.

**Refuses to say:**
- *which* element a property acts on — `properties` relate to `elements` by
  index and DF's own resolution isn't reproduced, so "a dwarf and a
  forgotten beast — slaying" claims only what is known, never "a dwarf
  slaying a forgotten beast".
- that an unread scene doesn't exist. ~2/3 of this fort's images sit in
  chunks DF hasn't loaded; the log records `chunk_not_loaded` and the
  account stays silent rather than implying a plain artifact.
- a completion percentage for the fort's artifacts, for the same reason.

**Unverifiable until playtest:**
- whether `properties` render at all — every scene the probe resolved had
  elements, and the property path has never once produced a string.
- whether the daily retry actually catches chunks in practice, or whether
  residency is so brief that only a mood in the same tick window hits it.
- the cost of the sweep on a fort with hundreds of artifacts.

### Phase 11 — implemented 2026-08-10 (Lua NEVER executed)

Built as specced above, with the two calls settled as recorded. Five Lua
changes: the chunk traversal restored, every ART_IMAGE improvement walked
instead of the first, `-1` recorded as `no_image_id`, the daily sweep added,
`LOGGER_VERSION` bumped to 11. Python side: `curate._aggregate_artifacts`
attaches scenes to the artifact's line and gives an orphan its own heading;
`_index_artifact_scenes` holds the resolved-beats-unresolved dedup.

Two things the spec did not anticipate, both found while writing the code:

**The sweep must not re-render what it has already read.** Resolving a scene
allocates a native string and calls a vmethod per element, and the sweep
walks every artifact in the fort every in-game day — so without a skip
predicate consulted *before* resolving, the cost is every scene on every
artifact re-rendered daily, forever. `artifact_image_payloads` takes a
`skip(index)` for this.

**The sweep is wrapped in `pcall` where its two timer-mates are not.** It
walks DF structures that have already surprised this project twice, and a
raise inside the timer callback would kill the loop that also drives combat
attribution and save detection. That is the `fortress_entity` failure
exactly — one bad field lookup in metadata stopped the logger writing
anything for a day of play. A scene is worth less than the capture it would
silence.

**Not verifiable here.** There is no Lua interpreter on this machine, so
nothing has parsed the file. `VERIFY.md` has the phase 11 checklist and
`verify_playtest.py` has two new checks (`-1 id is no_image_id`, `deferred
scene retry`), both currently SKIPping the version-10 log as predating the
code — which is itself the signal that the script has not been reloaded yet.

---

## Phase 13 — The Cemetery (SHIPPED 2026-08-10, unverified in-game)

The first concrete piece of "State of the fort". Narrow on purpose: it
validates the census idea cheaply, and it creates the tab with exactly one
occupant, which teaches more about the container than designing the
container in the abstract would.

**Question it answers:** which of this fort's dead are remembered in stone,
and what does the stone say?

**Why slabs and not something bigger.** A slab is engraved once and its text
never changes, so *"have I seen this building id"* is the entire delta
logic. The churn that sank `unit_roster` — ~540 units per snapshot, names
that change on promotion, so once-only emission freezes a stale name while
emit-on-change needs per-unit string comparison — does not apply at all. A
fort has tens of slabs, not hundreds.

### Decisions taken as given (not reopened)

a) **Erected only.** Not slabs in a stockpile, not one in a hauler's arms.
b) A tombstone must reference the death it commemorates.
c) It lives as a **subsection of a new "State of the fort" tab** — not a
   session entry, not its own top-level tab.
d) **`Secrets` slabs are out of scope.** A slab from the gods teaching the
   secrets of life and death is not a tombstone; it gets its own section
   later.

Two findings sharpen (a) and (d) beyond what was assumed:

- **The SLAB building vector includes slabs that were merely *ordered*.**
  `building_flags.exists` (`df.building.xml:287`, original-name
  `DONEFIRSTBUILD`, comment *"actually built, not just ordered"*) is the
  field that separates them. Choosing the building vector over the item
  vector rules out the stockpile; it does **not** rule out "a slab
  placement is queued here". This flag does.
- **Excluding `Secrets` is type safety, not only taste.** `item_slabst.topic`
  is documented as *"or interaction id for secrets"* (`df.item.xml:1551`).
  On a `Secrets` slab the field is not a historical figure at all, so
  joining it to deaths would silently produce garbage rather than nothing.

### What the log will hold

One event per erected memorial slab, per sitting. A real line (line breaks
added here for reading; it is one line in the file):

```json
{"tick": 118800, "year": 425, "season": "autumn",
 "event_type": "memorial_slab",
 "payload": {"building_id": 4127, "item_id": 140892,
   "engraving_type": "Memorial", "use_mode": "PERM",
   "description": "<DF's engraved text — see the note below>",
   "topic_hf_id": 3497,
   "topic_name": "Kadol Rimtar \"Boltcairns\", Fisherdwarf",
   "topic_unit_id": 2211, "topic_race_name": "dwarf",
   "topic_died_year": 425, "topic_born_year": 402,
   "x": 114, "y": 97, "z": 132}}
```

Sources, all read from the pinned df-structures and confirmed rather than
assumed:

| field | source |
|---|---|
| the census vector | `world.buildings.other.SLAB` → `building_slabst` (`df.building.xml:2700`) |
| erected test | `building.flags.exists` (`:287`) |
| the item | `building_actual.contained_items[j]` (`:1103`) → `buildingitemst` (`:1093-1096`), a **wrapper** with `.item` and `.use_mode` — not the item |
| text / topic / type | `item_slabst.description`, `.topic`, `.engraving_type` (`df.item.xml:1548-1552`) |
| the filter | `slab_engraving_type.Memorial` (`df.g_src.graphics.xml:155`) |
| the person | `df.historical_figure.find(topic)` (`df.history_figure.xml:1021`) → `.race` `:1025`, `.born_year` `:1032`, `.died_year` `:1042`, `.name` `:1045`, `.unit_id` `:1063` |
| the name | `dfhack.units.getReadableName(unit **or historical_figure**)` — `Lua API.rst:1854` says so explicitly |

Note `contained_items[j]` is the same wrapper shape as
`art_image_chunk.images[i].art_image`, which this project got wrong once.

**`topic_unit_id` is the degradation bridge.** A historical figure carries
`unit_id` (`:1063`), so the slab can be joined to `unit_death.unit_id` —
which *every* death in the log has ever had — as well as to
`hist_figure_id`, which only deaths from `logger_version 12` onward carry.
Whether it survives for a long-dead figure is unknown and is exactly the
kind of thing to log and find out rather than reason about. Step 1 is not
made redundant by it: this resolves only while the game is running, which is
the same reason step 1 had to be capture-side.

**`getReadableName` on a histfig can name a different profession** than the
same dwarf's death line — the docs say so (*"the profession may be different
(e.g., 'Monk') from what is displayed in fort mode"*). Expect the odd
tombstone reading `Monk` where the death read `Fisherdwarf`. That is DF's
answer to two different questions, not a bug to chase.

### What the reader will see

A new third tab, fort-wide like Data, with one section in it:

```
State of the fort — Dangledmines
Fort-wide, every session in this log.  Census taken autumn 425.

── The Cemetery ──────────────────────────────────────────────────

  9 slabs stand. 81 dwarves have died here; 7 are named in stone.

  ⚰ Kadol Rimtar "Boltcairns", Fisherdwarf
    ❝ Engraved on the slab is a memorial to Kadol Rimtar, Fisherdwarf,
      who died in the winter of 425. ❞
    drowned · winter 425 · lived 3 years in the fort

  ⚰ Litast Ishendîshmab "Ringmartyred", Peasant
    ❝ … ❞
    bled to death, slain by an olm man · autumn 425 · 220 days in the fort

  ⚰ Aban Gusilolon "Coppergear", Clothier
    ❝ … ❞
    no death in this log — the stone remembers someone the logger never
    saw die

  2 stones name a figure this fort never recorded dying.
  1 slab bears the secrets of life and death; it is not a tombstone and
  is not shown here.
```

Three lines per grave, in three registers that never compete: **who** (ours,
always correct), **the engraving** (DF's voice, verbatim), **the ledger**
(what the log knows and the stone cannot).

Ordering: by year of death, oldest first — a cemetery read as the fort's
history. (The alternative, newest first, is the more usual "state" ordering;
say if you'd rather have that.)

### The one thing that is genuinely unknown

**No memorial slab has ever been captured by this project, so nobody has
seen what `item_slabst.description` actually contains.** `art_description_of`
already reads that exact field, but only from `onItemCreated` behind
`item.flags.artifact` — and ordinary memorial slabs are not artifacts, so
that path has never once fired on one. (The stale VERIFY.md box waiting on
an artifact slab is superseded by this: it was waiting on a rarity while
every real tombstone went unlogged.) There is no DFHack script that reads or
writes it either — the scripts repo has nothing touching slabs at all, so
there is no precedent to copy.

The `❝ … ❞` above is therefore honest, not lazy. Rather than invent a string
and design around a guess, the renderer is **shape-agnostic** and handles
all three possibilities:

| what DF turns out to hold | how it renders |
|---|---|
| one short line | as shown above |
| several lines (DF may store the engraving with newlines) | each line inside the quotes, indented alike |
| empty | the quote block is dropped entirely; the who-line and ledger line carry the grave on their own |

Whitespace is collapsed per line and the ends stripped, but the **text is
otherwise used verbatim** — the `_tidy_df_text` treatment for art elements is
deliberately *not* applied, since that exists for `getName` output glued from
clauses, and this is a stored string DF wrote as prose. Same call the project
already makes for `payload["text"]` announcements.

If the real string reads badly, fixing it costs a Python edit against logs
already on disk. That is the whole reason to get the *payload* right now and
the prose later.

### What it refuses to say

- **Nothing about who is buried where.** `COFFIN` sits one line from `SLAB`
  in the same vector (`df.building.xml:2701`), and pairing a coffin's
  occupant with a slab is a different feature. A memorial slab is often
  raised precisely *because* there is no body.
- **No inference from a missing stone.** "6 dwarves lie unmourned" is a
  count of dwarf deaths without a matching slab, printed as that count and
  not as a judgement — a dwarf may be memorialised on a slab engraved before
  the logger existed and never re-swept, or buried in a coffin instead.
- **Nothing about `Secrets` slabs beyond that one exists.** Its `topic` is
  an interaction id and this section will not pretend otherwise.
- **No claim a slab still stands after the last sweep that saw it.** The
  census is dated (*"as of autumn 425"*), because a deconstructed slab
  simply stops being emitted and the panel would otherwise quietly age.

### How it is built

**Lua** (`LOGGER_VERSION` 12 → 13): `sweep_memorial_slabs()` on the existing
once-per-in-game-day timer, beside `sweep_artifact_images`, in its own
`pcall` for the same reason — a raise there would kill the timer loop and
take combat attribution and save-watching with it. `memorial_seen`
(building id → true) cleared on world load, like `artifact_image_seen`; item
and building ids are per-world. The existing first-sweep console line gains
the slab counts rather than a second line being added.

Cost is not a concern and does not need measuring first: the artifact sweep
walks 135 artifacts in under 1 ms, and a fort has tens of slabs.

**No whole-fort first-read index is needed** — unlike `artifact_image`. That
index exists because re-emitting a scene every sitting made the *account*
reprint the fort's back catalogue, and decision (c) keeps the cemetery out of
the account entirely. A state view just takes the newest row per building id,
and the re-emission becomes useful: it is what makes "still standing" and the
census date real.

**Python:** `ingest.build_cemetery(timeline)` (whole-fort, newest row per
building id, joined to deaths on `hist_figure_id` then `unit_id`), a new
`bard/fort_state.py` for the tab's sections, a third `TabPane` in `app.py`,
and `python -m bard --fort` for the text path so the rendering is testable
without driving the TUI — the same reason `--text` exists.

**Verification** (VERIFY.md + `verify_playtest.py`, same pass, per the rule):

- `Phase 13 — memorial slabs captured` — FAIL if a captured slab is not
  `Memorial` (the filter leaked) or carries no `topic_hf_id`.
- `Phase 13 — the engraving has text` — **the check that matters.** FAIL if
  slabs are captured and not one carries a non-empty `description`, because
  then the reading experience has no source and the feature needs a
  different one. This is the unknown above, made falsifiable.
- `Phase 13 — a grave joins its death` — PASS when a slab's `topic_hf_id`
  matches a logged death. Scoped to the **whole file**, not the last
  session: slabs re-emit every sitting but deaths do not, so a
  session-scoped join would report SKIP almost always. `hist_figure_id` is
  world-global, so any death in the file is a valid candidate.

### Unverifiable until playtest

Everything Lua, as always — there is no interpreter here. Specifically: that
`flags.exists` behaves as its comment says, that `contained_items` holds the
slab item at all (a slab building might reference its item another way),
that `getReadableName` accepts a histfig in this DFHack build, and above all
what `description` actually contains.

### Decisions taken, 2026-08-10

1. **Ordering: oldest death first** — the cemetery read as a chronicle
   rather than as a status panel. Undated graves sort last, not to year
   zero: unknown is not ancient.
2. **The unmourned count stays.** *"81 dwarves have died here; 7 are named
   in stone"* is the line with the most force in the panel and the one most
   able to mislead — slabs raised before the logger existed are invisible
   until a sweep sees them. It self-corrects after one sitting, because the
   sweep walks every standing slab rather than only new ones.
3. **Silence on `Secrets`.** No acknowledgement line; they simply are not
   tombstones. They get their own section when one is built.

### VERIFIED IN-GAME 2026-08-10 — and reading it changed the render again

All three checks PASS on the first playtest. **57 erected memorial slabs**,
all 57 naming a historical figure, all 57 carrying text. Two things the real
data settled, neither of which any test could have:

- **`item_slabst.description` is a biography, and DF's line separator is
  `" / "`, never a newline.** Zero newlines across 57 stones, up to 379
  characters. The renderer split on newlines alone, so every epitaph came
  out as one enormous line. See GOTCHAS for the measured format.
- **The ledger line was echoing the stone.** DF already names the cause, the
  killer, the *weapon* and the year — so "struck down, slain by a dwarf ·
  autumn 113" underneath was a worse-worded repeat of the line above it. It
  now adds only the season and the fact of being in the log. Both lines were
  individually correct; the composition was not.

**The `unit_id` bridge works: 39 of 57 graves join, 39 of 39 verified by
name** (the stone's `topic_name` against the death's own `name`). Only 4
join on `hist_figure_id` — the rest are dwarves who died long before that
field existed, which is exactly the degradation case it was logged for, and
it was an open question rather than an expectation.

`use_mode` is `PERM` on all 57, confirming the decision to type-check the
item rather than filter on the role.

### What reading the output changed, before anyone played

Three things were wrong in the first render and none was visible to a test:

- **A multi-line inscription was quoted line by line**, turning one
  three-sentence memorial into three unrelated utterances. `_quoted` now
  opens on the first line and closes on the last. `_engraving_lines` was
  correct throughout; the composition was not.
- **The date read `year 424`**, a database field where a date belonged.
  Fixed by carrying the death's *envelope* season — the payload has no death
  season and never did.
- **The census counted any joined grave as a dwarf remembered**, so a
  beloved cat's stone would have been counted inside the sentence *"N
  dwarves have died here; M are named in stone"*, making the two halves
  measure different populations. `remembered` is now per-race.

### The correction that came with it

Grounding the sample's numbers in the real log turned up that
**`dfhack.units.isCitizen()` is `False` on every death ever logged** — 624
of 624, all 81 dwarves included. The phase-12 check written an hour earlier
keyed its FAIL arm on exactly that, so it was an arm no data could reach.
Re-keyed on DF giving the unit a personal name, which splits the real data
cleanly (3 of 3 named carried an id, 6 of 6 anonymous did not). See GOTCHAS.

---

## Phase 14 — The Museum, and the tab becomes tabs (SHIPPED 2026-08-10)

**Question it answers:** what has this fortress made, and what has it come
to hold? The cemetery says who the fort lost; this says what it produced —
the other half of a fort's estate.

**Structure change.** "State of the fort" stops being one page and becomes
a page with sub-tabs, the first two being **The Cemetery** (moved
unchanged) and **The Museum** (new). This is the container question the
cemetery deliberately left open — it was built narrow so that a second
occupant would be the thing that told us the shape, rather than a guess.
The second occupant says: sections do not stack, they sit side by side, and
**each carries its own census date**, because the slab sweep and the
artifact sweep are separate sweeps that succeed at different moments.

**No Lua.** This phase writes no DFHack code and adds nothing to VERIFY.md.
Every fact below comes from `artifact_creation` and `artifact_image`, which
the daily sweep (`sweep_artifact_images`, phases 8/11) already writes. The
whole phase is Python over events already on disk — which is why the sample
below is *real output from `session_Dangledmines_425.jsonl`*, not a mockup.

**What the reader will see** (real, 29 works, abridged in the middle):

```
State of the fort — Dangledmines
════════════════════════════════
Fort-wide, every session in this log.  Census taken autumn 118.

── The Museum ───────────────────────────────────────────────────

  29 works have been seen in this fort.
  6 the fort was seen to make; 23 arrived some other way — carried
  by a migrant, bought from a caravan, or made here before the logger ran.

  ✦ Gimtimnär Kogsak Atot, Twisttapered the Palisade of Chopping (Figurine)
     It bears the thick crescents.
    engraved in year 102

  ✦ Shuthrazleshal, Ectomourned (Etom)
     It bears the stoat.
     It bears Rakust Treatybrim and the dwarves — Rakust Treatybrim is
       surrounded by the dwarves. It commemorates an event of the year 97.
    engraved in year 105

  ✦ Irid Rirnöl, The Rhythm of Respect (Otel)
     It bears Geshud Relicecru and Tulon Lancedorgans — Geshud Relicecru is
       making a plaintive gesture and Tulon Lancedorgans is striking a
       menacing pose. It commemorates a death in the year 100.
    engraved in year 109

  ✦ Eshomumer, Silentblush (Shield)
    Made of llama leather, encircled with bands of horse leather, encrusted
    with pear wood, encrusted with llama bone, encrusted with olivine, hung
    with rings of citrine, encircled with bands of pecan wood, encrusted
    with pyrite and encrusted with peach wood.
     It bears the two point cut gems.
    made here · spring 117

  ✦ Borik Koman, The Trench of Spreading (Shoe)
    Made of cave spider silk, covered in cave spider silk, threaded with
    cave spider silk, ... and menacing with spikes of almandine.
    made here · autumn 117 · bears no engraved scene

  ✦ Stibmergigin Debbenevost, Shoreflies the Cheerful Sect (Crown)
    Made of silver, encircled with bands of pecan wood, encrusted with llama
    leather, menacing with spikes of bayberry wood, menacing with spikes of
    prase, menacing with spikes of llama bone and encrusted with llama bone.
     It bears the thin cross.
     It bears Dîshmab Scalecopper and the blood gnats — Dîshmab Scalecopper
       is surrounded by the blood gnats and Dîshmab Scalecopper looks
       terrified.
    made here · spring 118
```

**Four registers per piece**, the same discipline as a grave, and for the
same reason — they must never compete to say the same thing:

| register | whose voice | source |
|---|---|---|
| the name | ours | `description` / image `name` |
| the object | DF's facts, our sentence | `material` + `improvements` |
| the scene | DF's own art prose | `elements` / `properties` |
| the ledger | what the *log* knows | envelope year/season |

**Reuses `curate`, does not reimplement it.** `_improvement_clauses`,
`_fmt_artifact_image` and `_scene_lines` are called as they stand, so the
Museum and the liner notes can never disagree about how an artifact reads —
the composition failure `test_account_snapshot` exists to catch.

**Ordering:** oldest first, one chronological walk, exactly like the
cemetery. A made-here piece is dated by its `artifact_creation` envelope; an
acquired one by the earliest `image_year` on it. Undated sorts last — unknown
is not ancient. This mixes made and acquired works in one list on purpose:
the fort's holdings are one collection, and it puts pieces older than the
fort itself (year 102, against an embark around 117) at the front, which is
the true and more interesting fact.

**Refuses to say:**
- **"currently held".** Unlike a slab — where re-emission every sweep makes
  "still standing" free — `artifact_image_seen` suppresses re-emission
  within a session, so an artifact stolen, traded or melted does *not* stop
  appearing. The Museum reports what the log has *seen*, and the header says
  so in those words.
- **the engraving's quality.** All 328 real scenes on this fort report
  `Masterful`; a field with one value is praise the game did not intend.
- **the artist.** `artist_hf_id` is `-1` on all 328. The maker of a
  *made-here* piece is attempted (`creator_hf_id` against the same hf→name
  map the cemetery builds from deaths and slabs) and simply omitted when it
  misses — which will be most of the time, since makers are usually alive
  and only the dead have a name in this log.
- **which element a property acts on.** Properties relate elements by index
  and this project deliberately does not resolve that (`curate`'s existing
  rule); the em-dash join is kept.
- **"an engraving we could not read"** where the piece simply has none.
  Measured: the Shoe has *zero* `ART_IMAGE` improvements. Reported as
  `bears no engraved scene`, which is a fact about the object. A piece with
  unresolved image rows and no resolved one gets the *other* sentence.

**Unverifiable until playtest:** nothing. No Lua changes.

### What building it changed

The spec above was agreed before any code, and survived — but four things
were only visible once the real 29-work render existed, three of which no
unit test could have reached.

1. **Every header line was hand-wrapped, and the TUI wrapped it again.**
   Pre-wrapping at 72 columns produced, on a real screen, *"carried by a
   migrant, bought from a caravan, or made here / before the / logger
   ran."* One sentence per line now; the layout does the wrapping. This is
   the same class of defect as phase 9's — a function doing exactly what it
   was told, composing into something nobody would want to read.
2. **Scene lines hung one column left of everything around them.**
   `curate._fmt_artifact_image` carries a 3-space inset that hangs a scene
   under an artifact in the liner notes; the museum's object and ledger
   lines sit at 4. Reused verbatim, the plaque read as a broken list rather
   than as three registers. Re-indented on use rather than by changing
   curate, since the liner notes' inset is right for the liner notes.
3. **Repeats came back the moment `_scene_lines` was not used.** The first
   draft rendered each scene payload directly and a real braies printed
   "It bears Medtob Thinaxes." twice. That function already knew — the fix
   was to call it rather than to re-derive it, which is the whole argument
   for sharing the formatters.
4. **Within a year, the fort's own work sorted by name.** A spring crown
   landed after a summer chain. Only made-here pieces carry a tick, so the
   tie-break uses it where it exists and acquired pieces — which have no
   intra-year information at all — sort ahead rather than claiming a
   position between two works whose order we do know.

**An unplanned interaction with branch detection, and it is correct.** The
real fort has 7 `artifact_creation` events but the museum reports 6 made
here. Item 141193 (*Fortunenut the Riddle of Respect*, a bracelet) was
created in an **abandoned branch** — a playthrough a later reload discarded.
In the history the fort actually has, it was never made here; but the sweep
read its engraving in the kept branch, so the object hangs in the museum as
an acquired piece dated by its engraving. Nothing was written to make that
happen: `load_timeline` filters the creation event and the union simply
falls back to what the other stream knows.

**Rejected: keying "unread engraving" off improvement indices.** The obvious
implementation — an improvement with unresolved rows and no resolved one has
an unread engraving — is wrong on real data. Phase-10 rows carry no
`improvement` key at all, because a `-1` image id was misreported as
`lookup_raised` before phase 11, and two such rows sit on an artifact whose
scenes all read fine. It would have reported that piece unreadable forever.
The rule that survives is coarser and true: unresolved rows are evidence of
an unread engraving only when nothing on the object ever resolved.

**Rejected: naming the maker from `creator_hf_id` as a first-class field.**
It resolves against the same hf→name map the cemetery builds, which holds
only the dead — so a living maker, the normal case, gets nothing. Kept as a
degradable join that renders no maker rather than an id, on the grounds that
the one time it fires is exactly the piece worth naming: a work whose maker
the fort later buried, linking the museum to the cemetery.

**No Lua, no VERIFY entry.** The phase read events already on disk, which is
why every number quoted here is measured rather than projected — and why,
unusually for this project, there is nothing to check next playtest.

---

## Next — "State of the fort" (two sections, room for more)

**The cemetery shipped 2026-08-10**, and **the museum the same day**, at
which point the tab became a tab *of* tabs — see `IMPLEMENTED.md` (phases 13
and 14) for both specs, the decisions and what reading the output changed.
Fort-wide, fed by census sweeps rather than events, reachable as the third
TUI tab or `python -m bard --fort`.

What the two occupants have taught, worth applying to whatever goes in next:

- **A census section has to be dated, and dated by its OWN sweep.** The
  cemetery alone made this look like a page-level fact; the museum proved it
  is a section-level one, since the slab sweep and the artifact sweep
  succeed at different moments and one shared "as of" would be right for at
  most one of them.
- **Sections do not stack, they sit side by side.** One section scrolled
  fine. Two of comparable length turn the view into a document you have to
  travel through to reach half of. Sub-tabs from here on.
- **Re-emitting the whole census every sitting is right**, and needs none of
  the machinery `artifact_image` needed, because nothing narrates it
  chronologically. Newest row per id, and "still standing" comes free.
  **But only where the sweep actually re-emits** — the artifact sweep
  suppresses re-emission within a session, so the museum gets no equivalent
  of "still standing" and must not imply one.
- **Resolve every id to a readable string in Lua**, at capture. A section
  that degrades to "historical figure #3497" has not degraded, it has
  broken.
- **The line worth building a section around is the one that joins two
  streams** — *"81 dwarves have died here; 7 are named in stone"* is the
  cemetery, and it needed a field on `unit_death` to exist at all. The
  museum's is *"6 the fort was seen to make; 23 arrived some other way"*,
  and it needed no new field at all: the join was already on disk between
  `artifact_creation` and the daily sweep, unnoticed.
- **A section's ledger should say as little as it can.** "This fort never
  logged its making" is true of 23 of 29 works and, printed on each, stops
  being information. Put the count in the header; let absence carry the
  rest.

Still open for the tab: what else belongs in it. Candidates worth costing
before choosing — the fort's rooms and their quality, the stockpile/food
situation, standing military and their equipment, current nobles and
mandates. Each is a census of a `world.buildings.other.*` or an entity
vector, so each is the same shape of work as the cemetery. **Coffins
(`world.buildings.other.COFFIN`, one line from SLAB in the same vector) are
the obvious neighbour** and were deliberately left out: pairing a coffin's
occupant to a slab is a second feature, and a memorial slab is often raised
precisely *because* there is no body.

### Original intent, kept

Lorenzo's stated goal, 2026-08-07: an overview of the fort's *current*
condition, displayed transversally to the per-session liner notes rather
than inside one. Two open questions, both to be settled before any code:
what data it contains, and how it surfaces in the TUI. Likely needs
census-style hooks that sweep world state on load rather than reacting to
events — the artifact census above is the natural first piece. The logger
is event-driven by design, so it captures *change* well and *current
state* not at all.

---

## Phase 15 — What the engraving commemorates (SHIPPED 2026-08-11, UNVERIFIED in-game)

**Question it answers:** an engraving says it commemorates "a death in the
year 100". Whose death, and at whose hands?

### The finding that reshaped this phase

The obvious pitch is "resolve the history event so the line can name the
people". **That pitch is wrong, and reading the real data is what showed
it** — the names are already there. All ten event-carrying scenes on
Dangledmines, with the elements DF already gives us:

```
HIST_FIGURE_DIED   100  ['Geshud Relicecru', 'Tulon Lancedorgans']
HIST_FIGURE_DIED   114  ['Urist Toolmirror']
ARTIFACT_CREATED   110  ['Cilob Scorchringed', 'Suitorwiped']
MASTERPIECE_ITEM   114  ['Nomal Bustshrines the Evaporated Fortification',
                         'the horse bone scepter']
ADD_HF_ENTITY_LINK  97  ['Rakust Treatybrim', 'the dwarves']
ADD_HF_ENTITY_LINK   1  ['Melbil Strappingcloisters', 'the dwarves']
ADD_HF_ENTITY_LINK  52  ['èzum Pageswallowed', 'the dwarves']
CREATED_SITE       100  ['the dwarves']
CREATED_SITE        47  ['the dwarves']
CREATED_SITE       100  ['the dwarves']
```

The depiction already names the victim and the slayer, the creator and the
artifact, the figure and the civ. So the phase is **not** worth building for
the names. It is worth building for three things the elements genuinely
cannot give:

1. **Roles.** "It bears Geshud Relicecru and Tulon Lancedorgans" does not
   say who killed whom. `victim_hf`/`slayer_hf` does. Note what this
   changes: `curate` deliberately joins elements and properties with an
   em-dash *because* properties relate elements by index and the project
   refuses to guess which acts on which. This phase is the first thing that
   can stop guessing and actually **know** — for one event type.
2. **Ids, for the join.** Elements are display strings; `victim_hf` is a
   key. The Cemetery already stores `topic_hf_id`. An exact id join between
   the two sections is only possible with the id.
3. **The site name.** `CREATED_SITE` is the one case where the elements say
   nothing useful — all three read `['the dwarves']`. The settlement's name
   exists only on the event.

**Honest payoff, measured:** 10 of 57 scenes, on 9 of 29 works. Of those,
**2 are transformed** (the deaths), **1 gains a real name** (a settlement
×3), and the rest gain role clarity of modest value. It grows with the fort.
See "Scoping decision" below — a two-subtype version captures most of this.

### The normalized event vocabulary (the main design decision)

Five subtypes with five bespoke payload shapes would mean five renderers in
Python and a Python change every time a sixth appears. Instead the Lua maps
each subtype onto **one small common vocabulary**, so Python has one
renderer and a new subtype is a Lua-side mapping addition only:

| slot | meaning | per-subtype source |
| --- | --- | --- |
| `event_subject_hf` / `_name` | who it is *about* | `victim_hf` / `builder_hf` / `creator_hfid` / `maker` / `histfig` |
| `event_actor_hf` / `_name` | who *did* it, where distinct | `slayer_hf` / `appointer_hfid` |
| `event_object_name` | the thing made or used | `artifact_id` / `item_id` |
| `event_site_name` | the settlement | `site` |
| `event_entity_name` | the civ or group | `civ` / `entity` / `maker_entity` |
| `event_slayer_race` | for a killer who is no histfig | `slayer_race` |

Ids **and** names are both logged, mirroring the slab payload's existing
`topic_hf_id` + `topic_name` idiom: the name is what makes it readable, the
id is what makes it joinable. Resolving to a name in Lua at capture is
non-negotiable — Python only ever sees the JSONL (GOTCHAS, `race_name`).

### What the log will hold

Additive only. `event_type` and `event_year` keep their current flat names
and meanings, so **every one of the 334 existing `artifact_image` rows keeps
rendering exactly as it does today**:

```json
{"event_type": "artifact_image",
 "payload": {"item_id": 105832, "improvement": 2, "resolved": true,
             "elements": ["Geshud Relicecru", "Tulon Lancedorgans"],
             "event_type": "HIST_FIGURE_DIED", "event_year": 100,
             "event_subject_hf": 3488, "event_subject_name": "Geshud Zanegutal \"Relicecru\"",
             "event_actor_hf": 3502,   "event_actor_name": "Tulon Lancedorgans",
             "event_site_name": "Dangledmines"}}
```

### What the reader will see

Real "before" from `session_Dangledmines_425.jsonl`; **"after" is projected,
not measured** — these fields do not exist in any log yet, and cannot until
the logger runs in-game. That is the honest difference between this phase
and phase 14, where every line was rendered from data already on disk.

```
BEFORE  ✦ Irid Rirnöl, The Rhythm of Respect (Otel)
          It bears Geshud Relicecru and Tulon Lancedorgans — Geshud
          Relicecru is making a plaintive gesture and Tulon Lancedorgans is
          striking a menacing pose. It commemorates a death in the year 100.

AFTER   ✦ Irid Rirnöl, The Rhythm of Respect (Otel)
          It bears Geshud Relicecru and Tulon Lancedorgans — Geshud
          Relicecru is making a plaintive gesture and Tulon Lancedorgans is
          striking a menacing pose.
          It commemorates the death of Geshud Relicecru at the hands of
          Tulon Lancedorgans, in the year 100.
          a slab in this fort's cemetery names the same figure
```

```
BEFORE    It bears the dwarves — The dwarves are traveling. It commemorates
          the founding of a settlement in the year 100.

AFTER     It bears the dwarves — The dwarves are traveling.
          It commemorates the founding of Dangledmines in the year 100.
```

The cemetery cross-reference is the payoff line and is **pure Python** —
`build_museum` already has the graves available. Verified today that the
join has a real target: the Cemetery holds a slab reading *"In memory of
Geshud Zanegutal / Born 42 / Suffocated, slain by the dwarf Tulon
Lancedorgans in the year 100"*. Same event, two sections, currently
unconnected.

### API sources (CLAUDE.md rule) — all verified against the pinned commit

Read from the local `df-structures` clone at `4955a6488713…`, the commit
DFHack 53.15-r2 pins. `df.history_event.xml:742` matches the citation
already in GOTCHAS, so the clone is version-correct.

- `history_event_hist_figure_diedst` :742 — `victim_hf`, `slayer_hf`,
  `slayer_race`, `slayer_caste`, `weapon` (compound: `item`, `item_type`,
  `shooter_item`), `site`
- `history_event_created_sitest` :482 — `civ`, `site_civ`,
  `resident_civ_id`, `site`, `builder_hf`
- `history_event_artifact_createdst` :1139 — `artifact_id`,
  `creator_unit_id`, `creator_hfid`, `entity`, `site`, plus `circumstance`
  (`unit_thought_type`) and `reason` (`history_event_reason`) — richer than
  first reported, and deliberately **not** in scope below
- `history_event_masterpiece_created_itemst` :1316, inheriting
  `history_event_masterpiece_createdst` :1302 — `maker`, `maker_entity`,
  `site`, `skill_at_time`, `item_id`
- `history_event_add_hf_entity_linkst` :830 — `civ`, `histfig`, `link_type`
  (`histfig_entity_link_type`), `position_id`, `appointer_hfid`
- `world_site` df.site.xml:306 — `key-field='id'`, instance-vector
  `$global.world.world_data.sites`, so `df.world_site.find(id)` resolves;
  `name` is a `language_name` compound :309
- `historical_entity` df.entity.xml:1406 — same shape; `name` :1419

**This phase introduces no new DFHack API calls.** Both resolvers are
already proven in this codebase:

- `dfhack.units.getReadableName(hf)` — `Lua API.rst:1854`, already used by
  `unit_arrival`, `unit_death` and the slab sweep
- `dfhack.translation.translateName(name, true)` — `Lua API.rst:1057`,
  already used by `fortress_logger_common.lua:130,144` for the fort's site
  and group names

That matters more than it sounds: a phase whose Lua cannot be executed here
normally carries API risk, and this one carries almost none. The residual
risk is **field reads on subtypes**, since reading a field a DF class does
not declare *raises* (the phase-8 lesson) — so each subtype resolver sits
behind its own `pcall` and a raise costs one scene's enrichment, not the
sweep.

### Cost

Near zero, and naturally lazy. The sweep already calls
`df.history_event.find(art_image.event)` and throws away everything but
`getType()` and `year`. Enrichment adds a handful of `find` +
`getReadableName` calls **only on scenes that carry an event** — 10 of 57
here — and only on first read, since `artifact_image_seen` means each scene
resolves once per session. This is exactly the shape phase 11's memoization
lesson demanded: never pay `getReadableName` for artifacts you will not emit.

### Refuses to say

- **Which element a property acts on**, still — except for the one event
  type that states it outright. `HIST_FIGURE_DIED` gives victim and slayer
  authoritatively; nothing here starts inferring roles from element order.
- **That the commemorated figure is the same as a depicted element.** The
  elements are display strings and the event gives ids; matching them by
  name is the fuzzy join this project distrusts. The cemetery cross-
  reference uses `event_subject_hf` against `topic_hf_id`, or it is not made.
- **`circumstance` / `reason` on `ARTIFACT_CREATED`.** Genuinely richer
  (why the artifact was made) but a second vocabulary of its own, and one
  real scene to test it on. Deferred deliberately.
- **The weapon on a death.** `weapon.item` is an item id whose item may be
  long gone; resolving it is a separate question from the roles this phase
  is about.
- **Anything for the 47 scenes with no event.** They render exactly as today.

### Scoping decision — AGREED: all five subtypes

The vocabulary is designed for all five, but the measured value is
concentrated. Two options:

- **(a) Deaths + sites only** (`HIST_FIGURE_DIED`, `CREATED_SITE`) — 5 of
  the 10 scenes, and captures both transformed lines *and* the cemetery
  join. Roughly half the Lua, one fewer vocabulary slot needed.
- **(b) All five subtypes** — the other 5 scenes gain role clarity of
  modest value, but the mapping table is written once and a sixth subtype
  later costs nothing.

**Chosen: (b), all five.** Only because the per-subtype cost after the
first two is a few lines each — not because the extra scenes are valuable.
If the Lua grows awkward, (a) is the honest stopping point.

### Unverifiable until playtest

Everything Lua-side. Per CLAUDE.md this ships with a `VERIFY.md` entry and a
matching `analysis/verify_playtest.py` assertion **in the same pass**. The
specific claims to grade:

1. `artifact_image` rows carrying an event now also carry
   `event_subject_name` (the phase did anything at all).
2. `event_subject_hf` is present and joins to a `memorial_slab`'s
   `topic_hf_id` for at least one scene (the payoff line is reachable).
3. `event_site_name` is a readable string, not empty — i.e.
   `translateName` on a `world_site` behaves as it does on the fort's own.
4. No `artifact_image` row *lost* its `event_type`/`event_year` (the
   additive guarantee held).

Python-side is testable here as usual, including old-log degradation.

### What building it changed

**The pitch was wrong, and one query showed it.** The phase was proposed as
"resolve the event so the line can name the people". Listing all ten
event-carrying scenes with their `elements` killed that immediately — the
names were already there. The phase survived because the *real* value is
narrower and better: roles, ids, and the one field the elements lack. Worth
noting how cheap the correction was (a ten-row print) against how much it
would have cost to discover after implementation, when the enriched line
would have read as a redundant restatement of the depiction.

**A defect the agreed sample structurally could not show.** The spec's
sample was a single-scene work, so putting the commemoration on its own line
looked fine. Rendered against a work with *five* engravings (the Boredommiles
coat), a commemoration at the same indent as the depictions floats between
them and reads as belonging to all of them:

```
It bears the dwarves — The dwarves are traveling.
It commemorates the founding of Boatmurdered in the year 100.
It bears the forgotten beast.        <- one flat list; which scene was
It bears the guineafowls.               founded in year 100?
```

Fixed by subordinating the commemoration and the join line two columns.
Note the inline form the liner notes use never had this ambiguity — the bug
was *created* by splitting the line, and only in the multi-scene case. This
is the second phase running where the agreed sample was right and incomplete.

**A wrong call caught by reading the helper, not by a test.**
`_commemoration_phrase` first called `_article(slayer_race)` on the
assumption that `_article` returns "a giant cave spider". It returns only the
article, so the line read "at the hands of a" with the race dropped. Every
test still passed because the test was written after the code and asserted
the same wrong shape — caught by checking the helper's existing call site
(`f", slain by {_article(killer)} {killer}"`), not by the suite.

**A free improvement to old logs.** Three of the five subtypes
(`ARTIFACT_CREATED`, `MASTERPIECE_CREATED_ITEM`, `ADD_HF_ENTITY_LINK`) had no
entry in `_HISTORY_EVENT_PHRASES` at all, so 6 of the 10 real scenes rendered
as the bare "an event of the year 110". Adding fallback phrases improves
every log already on disk with no Lua involved — which is the payoff for
keeping wording in Python, exactly as phase 8 argued.

**The split, and why it is not duplication.** `_fmt_artifact_image` still
composes the single line the liner notes use; it is now `_fmt_artifact_scene`
+ `_fmt_commemoration`. One place builds each sentence and two places choose
the layout. `fort_state._scene_block` is the one place that deliberately does
NOT reuse `curate._scene_lines`: it needs the payload that produced each line
in order to hang the cemetery join off it, and `_scene_lines` returns
finished strings with the payloads discarded. The dedup rule is copied and
commented as needing to stay identical.

### Verification status

**Nothing Lua-side has executed.** No Lua interpreter exists on the dev
machine, so `pytest` (403 passing) proves only that Python renders the shape
it was told to expect — if `commemoration_into` writes a different shape,
every test still passes and the feature is silently dead. What *was* done
short of a playtest:

1. **A block-balance check on the edited Lua**, validated by running it
   against the known-good file at HEAD as a control. Both balance. It cannot
   find a bad expression, only a missing `end` — which is the common
   hand-editing error in a 1,900-line file.
2. **A simulated phase-15 log**, built by enriching the real Dangledmines
   rows with the payload shape the Lua is written to produce (using the real
   slab id 2821), then rendered end to end. This is what confirmed the
   cemetery join fires and the five subtypes read correctly.
3. **The three new `verify_playtest` checks run against that simulated log**
   — all three PASS — and the additive check's FAIL arm exercised by
   deliberately stripping `event_type` from enriched rows. A check that can
   only PASS or SKIP is not a check.

### Playtested 2026-08-11 — all three checks PASS, and one real bug

```
[PASS] Phase 15 — commemoration resolved   4/4 commemorations resolved a name;
       types: ARTIFACT_CREATED, CREATED_SITE, HIST_FIGURE_DIED, MASTERPIECE_CREATED_ITEM
[PASS] Phase 15 — engraving joins a grave  1 engraving(s) commemorate a figure with
       a slab in this fort, e.g. 'Cilob Othlestathel "Scorchringed", Bone Carver'
[PASS] Phase 15 — enrichment is additive   4 enriched scenes all kept event_type/year
```

The riskiest call held: `translateName` on a `world_site` from a history
event resolved cleanly. `ADD_HF_ENTITY_LINK` was the one subtype the session
never exercised — still unproven.

**The join fired on a case neither of us anticipated, and the wording
survived it by luck.** It matched `Cilob Othlestathel "Scorchringed"` — the
*creator* on an `ARTIFACT_CREATED` engraving, not a death victim. The
engraving commemorates the making of Suitorwiped; Cilob has since died and
been memorialised. The agreed line, *"a slab in this fort's cemetery names
the same figure"*, is exactly right for that. The rejected alternative —
*"commemorates a death also marked in the cemetery"* — would have been
flatly **wrong**, since no death is commemorated here at all. Worth
recording as an argument for wording a cross-reference around what was
actually joined (a figure) rather than around the case that motivated it
(a death).

**And the bug the PASSes hid.** The museum went on rendering the
*unenriched* text: scene (133739, 2) had been read seven times and
`build_museum` kept the earliest, so the plaque said "a death in the year
114" while the log held "the death of Urist Lòrònul \"Toolmirror\", Dwarven
Child". Every phase-15 check passed (they grade the log, which was correct);
405 unit tests passed (they render one payload, which was correct). Only the
composed view was wrong. Fixed by ranking readings — richest first, earliest
as tie-break (`_better_reading`) — on the principle that a museum is a STATE
view and should show the best the fort currently knows, not the first thing
it happened to learn. See GOTCHAS.

**Follow-up shipped in the same pass:** `event_site_id` / `event_entity_id`
now ride alongside the names, which the spec called for and the first
implementation only did for historical figures. The playtest showed why it
matters — all four events returned `event_site_name = 'Dangledmines'`, which
is either true or a resolver always returning the fort's own site, and with
no id in the log there is no way to tell. Needs one more sitting to read.

**Resolved: the liner notes report it where it was LEARNED.** Lorenzo's
call, and it is the better answer — the account gains a new entry in the
sitting that resolved the commemoration, and older sessions keep exactly the
text they had:

```
  ✦ More was read of the engraving on Irid Rirnöl, The Rhythm of Respect (Otel).
     It commemorates the death of Geshud Zanegutal "Relicecru", Peasant at the
     hands of Tulon Kûbukinash "Lancedorgans", Dwarven Child in the year 100.
```

Note this is the **opposite** of what the museum does, for the opposite
reason, and the pair is worth keeping straight:

| view | question it answers | rule |
| --- | --- | --- |
| The Museum | what does the fort hold *now* | best reading wins (`_better_reading`) |
| Liner notes | what did this sitting learn | reading appears where it landed |

Rewriting an old session's entry would silently change notes the player has
already read, and "we read this engraving months ago and only now know what
it means" is itself a thing that happened to the fort — which is the only
kind of thing the account is supposed to report. The depiction is not
reprinted: it was told in the session that read it, and repeating it would
be the phase-11 back-catalogue bug in miniature. New index:
`ingest.build_artifact_commemoration_reads`, which deliberately excludes
scenes enriched in the same sitting that first read them (those render
inline in the normal path). Eight such entries on the real fort.

**Still open:** nothing from this phase.

`VERIFY.md` carries the in-game list. The single riskiest call is
`translateName` on a `world_site` from a history event: every other resolver
is one this project already makes daily, and that combination is the only
untested one.

---

## Phase 16 — The Overview and the Depths (SHIPPED 2026-08-11, Lua UNVERIFIED)

Asked for 2026-08-11: biome, current population, dwarves per mood plus an
average, artifact count, dwarves dead, dwarves with a slab — and **which
levels of the fort see the most activity, tracked over time.**

Three of those seven already exist and need no capture: artifacts, deaths
and slabs are what `build_museum` and `build_cemetery` already count, and
population is already a time series (`population_change`, 178 events on
Dangledmines). So this phase is **one new display that gathers what is
already known, plus two genuinely new censuses: terrain and citizens.**

**Question it answers:** what is this place, who lives in it and how are
they — and where in the rock does the fort actually happen?

### Shape: two new sub-tabs, "Overview" first

The tab already holds The Cemetery and The Museum as sub-tabs, for the
reason recorded above — two sections of comparable length turn one pane
into a document you travel through. So: **Overview**, **The Depths**, The
Cemetery, The Museum. Overview leads because it is the only section that
answers "how is my fort" in one screen, and it is the one that links to
the other three by repeating their headline numbers.

**Every number carries the date of the sweep that produced it, not a page
date.** The Overview is the hardest case for that rule and the one that
proves it: on the real Dangledmines log the cemetery's newest sweep is
autumn 118 and the museum's is winter 118 — one shared "as of" would be
wrong for one of them on a page whose whole job is to be trusted at a
glance. Numbers are therefore grouped by the census that produced them,
with the date on the group's rule.

Note the vocabulary collision, and why the UI says **Spirits** and never
"mood": `strange_mood` is already an event type in this log and means the
fey/possessed mood that makes an artifact. What was asked for here is
DF's happiness/stress, a different thing entirely, and a section called
"Mood" sitting next to a museum full of mood-made artifacts would be a
trap for the reader — and for us in six months.

### What the reader will see

Real numbers where the log already has them (Dangledmines, 8 files, 87,717
events). **The Spirits block, the terrain block and the whole Depths
section are invented numbers** — nothing has swept them yet, and marking
which is which is the point of writing this first.

```
State of the fort — Dangledmines (years 113-116)
════════════════════════════════════════════════
Fort-wide, every session in this log.

── The Fort ──────────────────────────────────────────────────────
  Dangledmines, in the world of The Portentous Domain.
  113 to 118 in this log, six years.

── The Ground ───────────────────────── surveyed spring 118 ──────
  A temperate freshwater marsh, on the edge of taiga forest.
  The region is called Ustuthkiwed, "The Bogs of Whispering".
  Untamed wilds, neutral ground · rainfall 78 · drainage 21
  · vegetation 66 · temperate.
  The map is 192 × 192 tiles across and 138 levels deep.

── The Living ───────────────────────── census winter 118 ────────
  60 citizens, the most this fort has held. It has been as few as 17.

  Ecstatic     4  ████
  Happy        9  █████████
  Pleased     22  ██████████████████████
  Content     19  ███████████████████
  Displeased   5  █████
  Unhappy      1  █
  Miserable    0

  Pleased on average — 41 of 60 above content, 6 below it.

── The Estate ────────────────────────────────────────────────────
  30 works of art have been seen here; 12 the fort was seen to make.
                                                     winter 118
  81 dwarves have died here; 39 are named in stone.   autumn 118
  57 memorial slabs stand, 18 of them for a figure no logged death
  matches.
```

And the second sub-tab, all of it invented:

```
State of the fort — Dangledmines (years 113-116)
════════════════════════════════════════════════
Fort-wide, every session in this log.

── The Depths ──────────── 1,412 sightings, autumn 116 to winter 118 ──
  Where the fort spends its days. Every citizen's level is noted twelve
  times an in-game day and totalled; this is presence, not work done.

   level                                        share    at work
  ─────────────────────────────────────────────────────────────────
   112  open air   ████████████░░░░░░░░░░░░░░░░░   24%      31%
   108  −4         ███████████████░░░░░░░░░░░░░░   29%      68%
   107  −5         ██████░░░░░░░░░░░░░░░░░░░░░░░   12%      12%
   103  −9         █████░░░░░░░░░░░░░░░░░░░░░░░░   10%      74%
    96  −16        ███░░░░░░░░░░░░░░░░░░░░░░░░░░    7%      55%
    95  −17        ██░░░░░░░░░░░░░░░░░░░░░░░░░░░    4%      81%
   ... 9 quieter levels, 14% between them

  Busiest: level 108, 4 below the surface.
  Deepest anyone was seen: level 71, 41 below the surface.
```

`−4` is levels below the deepest level that still sees open sky, which is
what "the surface" means here and is derived, not assumed — see below.

### What the log will hold

Two new event types, both real JSONL lines (fields invented, shape real):

`fort_terrain` — **once per session**, on the first daily sweep after the
map is loaded. Terrain does not change, and a session is the smallest unit
that can re-survey it after a DFHack reload.

```json
{"tick": 122880, "year": 118, "season": "spring",
 "event_type": "fort_terrain",
 "payload": {"x_count": 192, "y_count": 192, "z_count": 138,
   "tiles_sampled": 144,
   "regions": [
     {"region_x": 47, "region_y": 122, "tiles": 96,
      "biome_type": "Temperate Freshwater Marsh",
      "region_id": 311, "region_name": "Ustuthkiwed",
      "region_english": "The Bogs of Whispering",
      "region_type": "Swamp", "elevation": 104, "rainfall": 78,
      "vegetation": 66, "temperature": 10054, "evilness": 44,
      "drainage": 21, "volcanism": 12, "savagery": 71, "salinity": 8},
     {"region_x": 48, "region_y": 122, "tiles": 48,
      "biome_type": "Taiga Forest", "...": "..."}]}}
```

`citizen_census` — once per in-game day, on the existing daily sweep.
Parallel arrays rather than a list of objects, and rather than a map keyed
by unit id: `json.lua` encodes numeric-keyed tables as JSON **arrays**
(GOTCHAS), so an id-keyed map would silently become a 700-element sparse
list.

```json
{"tick": 47904120, "year": 118, "season": "winter",
 "event_type": "citizen_census",
 "payload": {"population": 60,
   "stress_cutoffs": [50000, 25000, 10000, -10000, -25000, -50000, -100000],
   "unit_ids": [408, 544, 560, 717, "..."],
   "stress": [-14200, 3100, -52000, null, "..."],
   "soulless": 1}}
```

`level_activity` — once per in-game day, but **accumulated from twelve
sub-day samples**, which is the one new timer this phase adds.

```json
{"tick": 47904120, "year": 118, "season": "winter",
 "event_type": "level_activity",
 "payload": {"samples": 12,
   "z":       [112, 108, 107, 103, 96],
   "present": [ 96, 141,  52,  38, 22],
   "working": [ 30,  96,   6,  28, 12],
   "outside": [ 96,   0,   0,   0,  0]}}
```

### Why sampling, and why twelve times a day

"Activity" has no field in DF. What exists is where each citizen *is*, so
the honest measure is **occupancy sampled through time**: count citizens
per z, repeatedly, and total. Three things follow from that, all of which
shape the capture rather than the display:

- **Once a day is not enough, and is biased rather than merely noisy.**
  The existing timer fires every 1,200 ticks — exactly one in-game day —
  so it lands at the *same time of day* forever. Sample only there and a
  fort whose sample happens to fall at night reports its bedrooms as the
  centre of the fortress, every day, consistently, with no way to see the
  error from the output. 100 ticks divides the day into twelve even parts
  and covers day and night both.
- **Presence is not work**, so `working` is counted separately
  (`unit.job.current_job ~= nil`). A level holding twenty sleeping
  dwarves is the opposite of busy, and without this column the display
  cannot tell that from a masons' hall.
- **The surface is derived, not assumed.** There is no "surface z" field
  in DF and no DFHack call for one. What exists is the per-tile
  `outside` bit (SKY_VIEW), so each sighting also records whether that
  citizen stood under open sky; the deepest level with sky-view sightings
  is the surface, in Python, from data. A level nobody has ever visited
  gets no depth label — correct, since we genuinely do not know.

Cost: 12 × (one `getCitizens` over ~550 active units, then one position
and one tile-designation read per citizen) ≈ 7,000 flag checks and 720
designation reads per in-game day, against a ~10 ms frame budget and the
5.17 ms/day the report snapshot already costs. Expected to be under 2 ms
per day but **that is a prediction, not a measurement** — it gets the
same unconditional first-sample timing line the artifact sweep has, for
the reason in GOTCHAS: a threshold-gated print cannot distinguish "fast"
from "this build never ran".

### API sources (CLAUDE.md rule) — all verified against the pinned 53.15-r2 clones

- `dfhack.units.getStressCategory(unit)` → **0-6, 0 most stressed, 6
  least** — `docs/dev/Lua API.rst:1992`. Cutoffs
  `{50000, 25000, 10000, -10000, -25000, -50000, -100000}` —
  `library/modules/Units.cpp:2117`, read live via
  `dfhack.units.getStressCutoffs()` (`Lua API.rst:2003`).
  **Not used directly, deliberately:** `Units::getStressCategory` returns
  the *middle* category for a unit with no soul (`Units.cpp:2119-2123`),
  so a soulless citizen would be indistinguishable from a genuinely
  content one. Raw `unit.status.current_soul.personality.stress` is
  logged instead, with the cutoffs beside it, and the binning happens in
  Python — where a soulless unit is `null` and counted as `soulless`.
- Category names, DF's own: 0 Miserable, 1 Unhappy, 2 Displeased,
  3 Content, 4 Pleased, 5 Happy, 6 Ecstatic —
  `docs/plugins/spectate.rst:185-217` and `plugins/lua/spectate.lua:65-71`.
- `dfhack.units.getCitizens([exclude_residents[,include_insane]])` —
  `Lua API.rst:1730`; iterates `world.units.active`
  (`Units.cpp:751-755`). Same call `check_population_change` already
  makes, so census and time series agree by construction.
- `dfhack.units.getPosition(unit)` — `Lua API.rst:1736`, and the docs say
  to prefer it over `unit.pos`, which is wrong for a caged unit.
- `unit.job.current_job`, a `job` pointer — `df.unit.xml:2783`.
- `dfhack.maps.getTileBiomeRgn(x,y,z)` → *x, y* for the two calls below —
  `Lua API.rst:2440`. Implementation reads the tile's own `biome`
  designation index into `block.region_offset`
  (`library/modules/Maps.cpp:956-971`), which is why per-tile sampling is
  the right way to enumerate an embark's biomes and a single map-corner
  read is not.
- `dfhack.maps.getBiomeType(x,y)` → `df.biome_type`, whose `caption`
  attribute is the readable string ("Temperate Freshwater Marsh") —
  `Lua API.rst:2419`, enum at `df.d_basics.xml:4746`.
- `dfhack.maps.getRegionBiome(x,y)` → `region_map_entry` with
  `elevation` / `rainfall` / `vegetation` / `temperature` (Urists, 10000 =
  0 °C) / `evilness` / `drainage` / `volcanism` / `savagery` /
  `salinity` / `region_id` — `Lua API.rst:2415`, fields
  `df.region.xml:278-313`.
- `world_region` (`$global.world.world_data.regions`, key `region_id`)
  carries `name` (a `language_name`) and `type`
  (`world_region_type`: Swamp/Desert/Forest/Mountains/Ocean/Lake/
  Glacier/Tundra/Grassland/Hills) — `df.region.xml:328-338`, enum
  `df.d_basics.xml:4704`.
- `tile_designation.outside` (original name SKY_VIEW) —
  `df.d_basics.xml:11010`; read via `dfhack.maps.getTileDesignation(pos)`
  (`Lua API.rst:2411`).
- `df.global.world.map.x_count` / `y_count` / `z_count` —
  `df.world.xml:592-594`.

### What it refuses to say

- **No "average mood" as a mean of raw stress.** Stress runs from below
  −100,000 to above +50,000 and the categories are cut at uneven
  thresholds, so a mean is dominated by one broken dwarf and reads as
  precision. The average reported is the **median category** plus the
  count above and below Content — which is what a player can act on.
- **No claim that a level is busy because dwarves stand on it.** The
  Depths says "presence", and prints `at work` next to it rather than
  folding the two into one score. Any single "activity" number would be a
  weighting we invented.
- **No depth for a level nobody visited**, and no surface level at all
  until some citizen has been seen under open sky. Both would be
  guesses dressed as measurements.
- **No aquifer, no ore, no layer geology.** All reachable, none asked
  for, and `isTileAquifer` per tile over a 192×192×138 map is a different
  order of cost. `prospect` already exists for that.
- **Nothing about the fort's whole population**, only its citizens.
  Livestock, visitors and invaders are all on the map and none of them
  are "who lives here"; `getCitizens` is the line already drawn by
  `population_change` and this keeps it.

### Unverifiable until playtest

Everything in the two new censuses — no Lua on this machine ever runs.
`VERIFY.md` gains four checks and `analysis/verify_playtest.py` the
matching assertions, in the same pass as the Lua (CLAUDE.md rule):

1. `fort_terrain` appears exactly once per session, with ≥1 region and a
   `biome_type` that is a string, not a number.
2. `citizen_census` population equals the newest `population_change` on
   the same day — the two calls must not disagree.
3. `level_activity.samples` is 12 (not 1, which would mean the new timer
   never fired and the daily sweep is doing the sampling alone).
4. At least one `outside` sighting exists, without which the Depths has
   no surface and every depth label is absent.

Genuinely uncertain, i.e. what the playtest is actually for:
- whether `getTileBiomeRgn` returns a valid region for a grid sample at a
  mid-map z, or whether unrevealed/un-dug rock reads as `(0,0)`;
- whether `region_map_entry.region_id` resolves through
  `world_data.regions` on a real save (the vector is indexed, not
  `find`-able by id, and the two may not coincide);
- the real cost of 12 samples a day.

### What building it changed

Four things the spec had wrong, all found by rendering the finished view
against the real fort rather than by a test. The 437-test suite was green for
every one of them.

- **A section's date has to say what KIND of number it is dating.** The spec
  had one `_section_heading`, so the terrain survey printed "Census taken
  spring 117" — terrain is surveyed once and does not move — and the Depths
  printed "Census taken winter 118" over totals accumulated across two years,
  describing a whole fort's history as a moment. `_section_heading` now takes
  a verb, and the Depths refuses a single date outright in favour of
  "Sightings from year 117 to 118."
- **The ledger line ran past 100 characters** and the TUI wrapped it at
  whatever column the pane happened to be, which reads as a broken line
  rather than as data. Split on meaning — danger, then climate — because
  that survives any pane width, where a hand-broken line gets broken twice
  (the same defect the museum's header shipped with).
- **`untamed wilds` lowercased at the head of a line read as a typo.** DF's
  surroundings are proper nouns and the ledger register is lowercase; the
  register loses. Kept next to the raw savagery and evilness numbers, because
  the nine combined labels come from the DF wiki rather than from
  df-structures, and a wrong band should be wrong beside its evidence.
- **"70% of it is this one" made the reader hold the previous sentence in
  mind** to learn which one. The share moved inside the clause it describes —
  "A temperate freshwater marsh (70%), edged with taiga forest (30%)" — and
  the extra line went away.

And one defect found in a neighbour, which is the more useful finding:

- **`analysis/verify_playtest.py` had been silently truncating its own report
  on Windows for six phases.** The phase-12 check's PASS detail contains a
  `→`, cp1252 cannot encode it, and `print` raised UnicodeEncodeError partway
  down the list — so every check after phase 10 never printed, and the
  traceback landed above the report where it read as unrelated noise. The tool
  whose whole job is "did this actually run" was itself not running, and
  looked fine doing it. Found only because four new checks were appended to
  the end of the list and never appeared. See GOTCHAS.

### The decisions Lorenzo took, 2026-08-11

- **Twelve samples an in-game day**, over 60 (sharper, 5x the cost) and over
  riding the existing daily timer (free, and biased to one hour of the day
  forever).
- **Lifetime totals with a "last year" column**, over lifetime-only (says
  nothing about drift) and over a per-season heatmap (richest, hardest to read
  in a terminal, and arguably belongs in the Data tab).
- **Counts only in the Spirits block, no named dwarves.** The log holds
  per-citizen stress with unit ids, so naming the extremes stays available to
  a chart or a query later; the Overview stays a dashboard.

### Still open for the tab

Coffins (`world.buildings.other.COFFIN`, one line from SLAB in the same
vector), the fort's rooms and their quality, the stockpile/food situation,
standing military and their equipment, current nobles and mandates. Each is a
census of a `world.buildings.other.*` or an entity vector, so each is the same
shape of work as this phase. Coffins remain deliberately excluded: pairing a
coffin's occupant to a slab is a second feature, and a memorial slab is often
raised precisely *because* there is no body.

### Playtested 2026-08-11 — four PASS, and two bugs no check could reach

All four phase-16 checks passed on the first sitting, and both calls flagged as
genuinely uncertain resolved: `df.biome_type.attrs[id].caption` returns the
readable caption, and `region_map_entry.region_id` does index
`world_data.regions`. The sampler measured **0.27 ms per pass** — ~3.2 ms per
in-game day, against the report snapshot's existing 5.17 — so the one real
cost question in the phase is settled, and 60 passes over 5 flushes confirmed
the 100-tick timer fires exactly twelve times per flush.

**Then reading the output found two bugs, and the second was found by the
player rather than by anything here.**

1. **Temperature rendered as "-5528 °C on average".**
   `region_map_entry.temperature` is a 0-100 worldgen slider; the field's own
   df-structures comment claims Urists, and the line one above the block says
   these fields are `worldgen_range_type` values. A citation is not a
   verification, and a unit conversion has no failure mode short of reading the
   number it produces — a unit test would have asserted the same wrong
   arithmetic. See GOTCHAS.

2. **Every level was labelled with a raw map index instead of DF's
   elevation.** The section reported the fort's busiest level as **142**; the
   player's own screen calls it **13**. `unit.pos.z` counts up from the bottom
   of the map, DF's UI shows `z + region_z - 100`, and `region_z` was not
   logged — so the offset (−129 on this fort) was unrecoverable from any log
   already on disk. Fixed as `LOGGER_VERSION 17`, one field on the survey.

   **This is the most instructive failure in the phase.** Every total was
   correct. The ranking, the shape, the percentages, the `at work` column, the
   open-air counts — all right. The only symptom available to a reader was
   that the number they recognised was absent, which reads as *"my fort is
   missing from this table"* rather than as a coordinate bug. No assertion
   about the pipeline could have caught it, because the pipeline was correct;
   the units were not. The rule worth keeping: **when a value is also shown to
   the player by the game, log whatever is needed to render it in the game's
   own units.**

   It also **retired the open surface-datum question** rather than answering
   it. The Depths no longer prints depth-below-a-derived-surface at all — DF's
   own numbers carry it (13 against −106 needs no annotation), and the derived
   surface was chosen by where dwarves happened to walk outdoors, so it could
   move between sittings and silently renumber every row. What replaced it is
   a fact rather than a datum: *"Open sky was seen at elevation 10 up to 13."*
   `surface_z` and `depth` survive only on the fallback path for logs written
   before `region_z`, where a raw index needs something beside it to mean
   anything.

Two smaller things the same read fixed: the depth column was exactly as wide
as its widest value (`24  115 down█`, no gutter), and bars scaled against the
whole fort drew a single cell for every level except the one holding 64% —
true, and showing nothing. Bars now scale to the busiest level, the same rule
the Spirits histogram already used.

## Phase 16 — VERIFIED IN-GAME 2026-08-11

Spec, sample output and decisions are in `IMPLEMENTED.md`. All four checks
PASS on the first sitting; both genuinely uncertain calls resolved
(`df.biome_type.attrs[id].caption` and the `region_id` vector index), and the
sampler measured **0.27 ms per pass** — ~3.2 ms per in-game day, against the
2 ms/pass budget and the report snapshot's existing 5.17 ms/day.

Reading the output found one bug the checks could not: temperature rendered as
**"-5528 °C on average"**, because `region_map_entry.temperature` is a 0-100
worldgen slider and its own df-structures comment claims Urists. Fixed; see
GOTCHAS.

### The level-numbering bug, and what it retired

**Playtest reported the fort's busiest level as 142; the player's own screen
calls it 13.** `unit.pos.z` is a raw map index and DF's UI shows
`z + region_z - 100` (DFHack prospector.cpp:654-655, aquifer.cpp:178-184).
Fixed by logging `region_x`/`region_y`/`region_z` on `fort_terrain`
(`LOGGER_VERSION` 17) and labelling every level with DF's own elevation. See
GOTCHAS — a whole-table constant offset is close to invisible, because the
shape, the ranking and the percentages all stay right.

**This retired the surface-datum question rather than answering it.** The
Depths no longer prints depth-below-a-derived-surface at all: DF's own numbers
carry it (13 against -106 needs no annotation), and the derived surface was
chosen by *where dwarves happened to walk outdoors*, so it could move between
sittings and silently renumber every row. What replaced it is a fact rather
than a datum — *"Open sky was seen at elevation 10 up to 13."*

`surface_z` and `depth` remain in `build_depths` and are still used, but only
on the fallback path for logs written before `region_z`, where a raw index
needs something beside it to mean anything.

### Next playtest needs

- **`LOGGER_VERSION` 17** and one `fort_terrain` carrying `region_z`, after
  which the Depths prints elevations. `verify_playtest` grades this.
- Save, autosave and save-as, to exercise `world_saved` — still outstanding
  from phase 6.

## Phase 17 — Cleanup: one seam in Python, one in Lua

A maintainability pass, not a feature. Scope was chosen from a survey of
the whole tree against current practice; the parts deliberately **not**
done are listed at the end so they read as decisions rather than misses.

The output spec for a refactor is unusual and worth stating plainly:
**the acceptance criterion is that nothing changes.** `render()` output
is the product, so the golden file in `tests/fixtures/` is the contract —
if `git diff` touches it, the refactor was wrong and gets reverted, not
re-blessed. (CLAUDE.md's "never bless output you know is wrong" applies
doubly here: a snapshot diff during a pure move is *evidence of a bug*,
and blessing it would destroy the only signal the phase has.)

### 17a — `bard/phrasing.py` — SHIPPED

**Question it answers:** where does a sentence-fragment helper live, when
three modules need it?

**The defect that motivated it,** which is the interesting part. `curate`
and `fort_state` had each grown their own `_article()`:

```
curate:      article("unicorn") -> "a"    # knows "uni-" opens on a consonant
fort_state:  article("unicorn") -> "an"
```

Both were correct against their own tests. Neither test could see the
other. That is precisely the composition failure CLAUDE.md says unit tests
are blind to — and it was reachable in the product, since `fort_state`'s
copy spells the biome line ("A untamed wilds") while `curate`'s spells the
casualty list.

Underneath it was a layering problem, not a duplication problem:
`fort_state.py` **and** `app.py` were both importing `curate`'s
underscore-private helpers by name. Three modules deep in one module's
privates means the seam was already there and simply undrawn.

**What moved** — the helpers that are about *English* rather than about DF
events: `race_label`, `who`, `is_named_individual`, `pluralize`,
`race_plural`, `article`, `readable_cause`, `join`, `count`,
`tidy_df_text`, `named`. The test for the naming heuristic moved with it.

**What deliberately did not move:** the `_fmt_*` event formatters.
`fort_state` reuses four of them so the museum and the liner notes can
never word one artifact differently — a documented dependency, not a leak.
What was wrong was expressing it through the underscore, so `curate` now
ends with a short block of public aliases that names its intended external
surface. Aliases rather than renames: those four sit in a row of thirty-odd
sibling formatters registered in `FORMATTERS`, and renaming only the four
with an outside caller would make them look special inside the file, when
what is special about them is outside it.

**Verified:** golden snapshot byte-identical (`git diff` empty), 504/504.

### 17b — splitting `fortress-logger.lua` — SHIPPED, VERIFIED IN-GAME 2026-08-14

2,720 lines to 1,859, across three new `reqscript` modules.

**Verified on a real fort, 2026-08-14.** `Phase 18 — split modules reported`
PASS with `citizen_census x23, level_activity x23` (the counts climbing
across re-runs is what proves the timers *rescheduled* rather than firing
once), `fort_terrain x1` as designed, and 62 artifact_image across 32
artifacts. Every moved subsystem executed: `terrain.survey()` returned a
captioned and named region, `census.sample_into` accumulated 149 levels,
`art.artifact_image_payloads` resolved 62/62 scenes, and
`art.commemoration_into` resolved 11/11 across five event subtypes
including `HIST_FIGURE_DIED` and `ARTIFACT_CREATED` — the two resolvers
that call the relocated `common.race_name_of` and `artifact_record_name`.
DFHack console clean at load: no "Could not find script", no "attempt to
call a nil value". Sampling cost 0.86 ms/pass, so the module indirection
is not measurable.

**The seam moved once the code was measured, and the measurement is the
interesting part.** The plan above assumed whole subsystems would move,
with their state, and that the risk was the state. A dependency scan showed
something better: `write_event` and the mutable tables are touched **only**
inside the sweeps, never in the computation underneath them. So the split
is not "art moves out" but *"the pure lookup moves out and the sweep that
owns something stays"*:

| module | lines | owns |
|---|---|---|
| `fortress_logger_art.lua` | 576 | nothing — pure lookups |
| `fortress_logger_terrain.lua` | 244 | nothing |
| `fortress_logger_census.lua` | 145 | nothing |
| `fortress-logger.lua` | 1,859 | the file handle, every counter, every `_seen` table |

That makes the GOTCHAS reqscript hazard structurally unreachable for the
new modules rather than merely avoided: a module holding no state cannot
have state silently reset by a reload, and the worst an environment rebuild
can cost is re-running some function definitions.

Three consequences worth recording:

- `survey_terrain()` became `terrain.survey()` **returning** a payload
  instead of logging one, with `nil` for "map not ready". The
  once-per-session flag stays with the caller, which is what keeps the
  "not now is never not ever" retry honest.
- `sample_into(level_seen)` takes the accumulator **as an argument**. Level
  activity genuinely accumulates across twelve passes, so the table stays
  owned by the script that clears it on a world change; Lua passes tables
  by reference, so the counting still happens in the module.
- `race_name_of` moved to `fortress_logger_common.lua`. Five call sites in
  three files now need it, and injecting a DF-raws lookup into three
  signatures to avoid one shared pure function was the worse trade.

**`LOGGER_VERSION` stays 17.** No payload changed, so bumping it would
falsely tell a reader the log's shape moved.

**What replaces the Lua interpreter this machine doesn't have:**
`tests/test_lua_modules.py` (11 tests) asserts the module contract that
block-counting cannot see — every `--@module = true` present and
column-anchored, every `art.foo()` call resolving to a real global in that
module's file, and **no module declaring chunk-scope mutable state**. That
last one enforces the design rule rather than documenting it; a later
`local seen = {}` added to a module would look innocent in review and
reintroduce exactly the hazard the split was shaped around. Both checks
were confirmed to fail against a deliberately broken file before being
kept — an export demoted back to `local`, and a table added to a module.

`analysis/verify_playtest.py` gains `check_module_split`, which is built
not to SKIP: `fort_terrain`, `citizen_census` and `level_activity` fire on
timers rather than on player action, so their absence is a FAIL for any
session of real length. The art module has no timer, so it is judged only
when the session proves a decorated artifact existed — stated in the detail
line rather than hidden.

**Not moved:** the memorial-slab sweep (~115 lines). It is the same shape
as the others and would split the same way; it was outside the three
modules agreed here, and bundling it in would have widened an already
unverifiable change.

### Surveyed and deliberately not done

- **`src/` layout.** Its purpose is to stop a distributed library
  importing its working copy instead of the installed one. This is an app
  run from the checkout; flat is the right call and migrating would be
  churn for a problem the project does not have.
- **A blanket type-hint pass.** 0 of ~250 functions are annotated, but the
  docstrings genuinely carry the weight here. Worth doing only at the
  layer boundaries (`ingest.build_*` returns), where "what shape is this"
  is a real question — not as a sweep.
- **`pyproject.toml` / ruff / CI.** The right next cleanup, and the lowest
  risk of any of them: it would also retire the `sys.path` insert in
  `tests/conftest.py`, which is the pattern pytest's own docs steer away
  from (`pythonpath` ini option or an editable install instead).
- **Splitting `ingest.py`** (2,049 lines; source discovery / envelope
  reading / eight `build_*` view builders that share almost nothing).
- **The docs archive.** `IMPLEMENTED.md` is 2,630 lines — it is now what
  `plan.md` was before the split that CLAUDE.md records.

## Phase 19 — The Data tab becomes tabs (SHIPPED 2026-08-15)

**Question it answers:** can I read one chart at a time, and can I choose
which races the survival curve compares?

**The measurement that motivated it,** taken on the real Dangledmines log
rather than guessed: `survival_by_race` draws **30 curves in one plot**
(dwarf n=106 · magma crab n=70 · crundle n=55 · llama n=39 · horse n=38 ·
troglodyte n=38 · … · yak n=3), and 21 further races are already dropped
for having fewer than 3 tracked units. Two separate failures come out of
that, and only the first is the one that gets noticed:

* plotext draws its legend *inside* the canvas, top-left. Ten labelled
  series covered ten of twenty plot rows in a probe — the legend was
  eating half the chart it was labelling.
* the six charts share one scrolling pane, so reading the seasons chart
  means travelling past three others, and every chart is 22 rows tall
  whatever the terminal is.

**What the reader will see.** The Data tab gains sub-tabs, one per entry
in the `CHARTS` registry, and each chart gets the whole pane:

```
 Liner notes │ Data │ State of the fort
 ┌ Survival │ Causes │ Victims │ Population │ Seasons │ Artifacts ───────┐
 │ Fort-wide — every session in this log, not just the one selected.    │
 │ ┌ races (30) ──┬────────────────────────────────────────────────────┐│
 │ │[X] ● dwarf   │                 Survival by race                   ││
 │ │        n=106 │ 1.00┤⡀                                             ││
 │ │[X] ● magma c │     │⠈⠑⠒⠤⢄⣀⣀⣀⡀                                     ││
 │ │        n=70  │ 0.50┤       ⠈⠉⠒⠤⣀⡀⠤⣀⣀⠒⠒⠤⢄⣀                        ││
 │ │[ ] ● crundle │     └──────────────────────────────────────────    ││
 │ │        n=55  │     0.0      500.0      1000.0      1500.0         ││
 │ └──────────────┴─── days since arrival ───────────────────────────── ┘│
 │ 29 of 30 races shown.  Colours repeat past 8 curves.  21 race(s)      │
 │ hidden: fewer than 3 tracked units.                                   │
 └───────────────────────────────────────────────────────────────────────┘
```

Every race starts ticked — the chart opens saying what the fort contains,
and narrowing it is the reader's move, not a default that quietly hides
data. `space` toggles a race, `a` ticks all, `n` clears them.

The picker is the legend. plotext's own legend box is dropped for this
chart, because with 30 curves it *is* the clutter; the coloured dot beside
each name in the panel carries the same information without covering the
data, and it stays readable at any number of races. That also means
identity is never colour-alone, which matters once colours repeat.

**Colour follows the race, not its rank.** Slots are assigned over the
full n-sorted race list once, so unticking dwarf never repaints crundle.
A filter that recolours the survivors makes every comparison you just made
wrong. Eight-slot categorical palette, validated (dark mode, against this
app's `#14100c` surface: lightness band, chroma floor, adjacent CVD ΔE
8.4, normal-vision ΔE 19.3, contrast ≥ 3:1 — all pass).

**Bars turn sideways.** `Deaths by cause` and `Deaths by race` carry long
labels, and vertical bars paid for them in width — `12 + len(labels) *
(widest + 2)` columns, which is why that pane had to pan at all:

```
               Deaths by race
               ┌──────────────────────────────────────────┐
          raven┤███████                                   │
     magma crab┤█████████                                 │
   pond grabber┤████████████                              │
forgotten beast┤███████████████                           │
 cave crocodile┤██████████████████                        │
     troglodyte┤████████████████████████████              │
        crundle┤████████████████████████████████████████  │
          dwarf┤██████████████████████████████████████████│
               └┬──────────┬──────────┬──────────┬───────┬┘
               0.0       10.2       20.5       30.8   41.0
                                deaths
```

`Deaths per season` stays vertical: four short labels in calendar order,
and the shape across that sequence is the whole point of the chart.

**Refuses to say:** nothing new is computed — no new statistic, no new
event, no change to what counts as a death or an arrival. This phase moves
what is already measured onto surfaces a person can read.

**Unverifiable until playtest:** none. This is Python only; the suite and
a real render on the Dangledmines log cover it.

## Phase 20 — Live follow (SHIPPED 2026-08-16; playtested same day, one crash found)

**Question it answered:** can the Bard stay open on a second monitor while
you play, keep up, and be provably incapable of touching your game?

Yes to all three, with the safety claim now enforced by a test rather than
asserted in prose. What is *not* yet known is whether DF's frame rate
notices — that needs two processes running at once and is in `VERIFY.md` as
a human check, the first claim in this project that `verify_playtest.py`
cannot grade even in principle.

### What shipped

`bard/live.py` (new, 190 lines, no Textual in it) — `LiveState`,
`status_line`, `fingerprint`, `quiet_torn_lines`, and the two intervals.
`app.py` gained the status widget, the poll, the pinned test and the F key.

The seam paid for itself immediately: because `status_line` is a pure
function of a small record, the seven agreed status strings are asserted
**as literal strings** by unit tests, with no Textual pilot. The output spec
became the test rather than a picture of one.

### The measurements, on the real 8-file / 91,820-event fort

| | |
|---|---|
| cold load | 3.39 s |
| live refresh (200 new events) | 2.56 s |
| **5 poll ticks over an unchanged fort** | **16 ms total** |

That last row is the whole argument for follow-on-by-default. A finished
fort is stat() calls and nothing else, so leaving it running costs nothing.

### Two bugs, and neither was found by a test

Both came out of driving the real logs, which is the CLAUDE.md rule that
keeps earning its place.

**1. A latent Textual bug that live refresh made reachable.**
`remove_children()` is deferred, so `_build_charts` removing a `ChartPanel`
and mounting its replacement in the same call left both in the tree —
and `query_one` returned the outgoing one, whose message pump had stopped.
Drawing into it wedged the entire screen: no exception, no wrong chart,
just an app that stops repainting. It had been latent since charts existed,
because every rebuild used to be preceded by `_paint_waiting`, which
replaced the panel with a placeholder one refresh earlier. Skipping that
paint while pinned — the whole point of the feature — turned it into a
10-second timer on a hang. Only the survival chart wedged, because it is
the only one with a picker and therefore the only one drawn into after
mounting. Fixed by splitting `_build_charts` in two across a
`call_after_refresh`. See GOTCHAS.

**2. `quiet` and `live` were the same flag, and should not have been.**
Torn-line suppression was tied to "is this a live refresh", but a fort
*switch* is not one — it repaints everything, because everything is about
to belong to another fort. It is still a read follow mode asked for, of the
file DF is writing *right now*, which is the likeliest place of all to
catch a half-written line. The real logs put a `UserWarning` straight
through the running TUI. Now two parameters:
`_load_source(live=..., quiet=...)`, defaulting `quiet` to `live`, with the
swap passing `quiet=True`. `tests/test_live_follow.py::
test_a_follow_triggered_fort_switch_is_silent_too` was confirmed to fail
against the unfixed code.

### The three checks, each shown failing before it was kept

- **`test_never_writes.py`** — an AST scan of every module in `bard/` and
  `analysis/` for any filesystem write, allowlisted per *function* (only
  `action_save`, which writes to `logs/bard`). Shown red by adding a real
  `open(..., "a")` to `bard/live.py`. Its second half — the allowlist must
  hold nothing stale — was shown red by adding an exemption for a function
  that does not write, so the list can never rot into a blanket pass.
  Its own discrimination tests found a genuine hole while being written:
  `path.open("wb")` puts the mode in a different argument position than
  `open(f, "wb")`, so every `Path.open` write in the tree was invisible.
- **refresh == cold load** — shown red twice, once per failure mode it
  claims to cover: a refresh reading only the newest *file* of a multi-file
  fort (9 events against 17), and a refresh dropping `include_abandoned`
  (needs a fixture with an actual rewound branch, which is why `_reload`
  exists — without one the flag changes nothing and the test would pass
  while blind).
- **torn-line recovery** — shown red in both directions: suppression doing
  nothing (the warning reaches the TUI), and suppression applied globally
  (the batch path goes silent, which would be worse — for `--text` there is
  no next refresh coming).

### Departures from the agreed spec, all deliberate

- **One test does use the Textual pilot**, against the spec's "no pilot
  test". Equality between the app's own live and cold paths cannot be
  asserted any other way, and the failures worth catching are in what the
  app *passes* to the loader, not in the loader. One test, not a suite;
  the pause/resume key behaviour is still deliberately untested.
- **Two status strings were added** to the seven agreed. `◐ LIVE reading…`
  covers the ~2.5 s a rebuild takes, which the given set had no state for
  and which is invisible while pinned. `● LIVE … · F to follow it` covers
  being pinned with a swap still on offer — reachable by resuming while an
  offer stands, and without it the second `F` is unexplained.
- **`⏸ paused · nothing new yet`** for the degenerate case. "0 new events"
  is the arithmetic rather than the fact.

### Refused, and still refused

Incremental reading, sub-10s polling, and in-place widget reconciliation.
The reasons are in the phase brief and none of them moved: three passes in
`_read_envelopes` retroactively mutate already-read events, a battle cannot
settle inside `BATTLE_GAP_TICKS`, and pausing is both cheaper and more
honest than reconciling. Full rebuild is also self-healing on torn lines,
which an incremental reader would have to be taught to be.

### The playtest, same day — and the third bug

Five of the six `VERIFY.md` checks passed at the keyboard, frame rate
included. Then clicking the sittings list crashed the app, inside Textual's
text-selection code: `get_widget_and_offset_at` returned a `ListItem` with
`parent is None`, and Textual does `container.region` on it unguarded.

**It was the chart bug again, in the widget that had not been fixed with the
charts.** `_apply_sessions` cleared the `ListView` and re-appended in the
same call; `clear()` is deferred, so the old rows were detached while the
screen's cached spatial map still pointed at them. `_paint_waiting` used to
do that clearing a refresh earlier — skipping it while pinned is what made
this reachable, exactly as with `_build_charts`. Having written the GOTCHAS
entry for one widget and not looked for the same pattern in the other is the
lesson worth keeping.

The fix goes further than the chart one, because it turned out the work was
unnecessary in the first place: the sittings list is compared as text and
**not rebuilt at all unless the rows changed**, which on a live refresh they
almost never do (a row appears once per world load; the refresh runs every
ten seconds). When they do change, clear and fill are split across a
refresh.

**This fix is reasoned from the traceback, not proven.** Four reproduction
attempts failed — clicks driven through refreshes, raw `MouseDown` posted
into the rebuild window, a 25-sitting fixture, and looking for orphans with
`app.query` (which cannot see them: a detached widget is not in the DOM).
The headless pilot rebuilds its spatial map too eagerly to reach the window.
That is recorded in `VERIFY.md` as an outstanding re-test rather than
claimed as fixed — and after a further play session it had
**not recurred**, which is weak evidence rather than a clean bill: the
original was a single occurrence, so the base rate was never known. The
dossier there (traceback signature, the four failed reproduction attempts,
the containment steps in order) exists so this can be resumed cold if it
comes back.

### A pre-existing flake this surfaced, measured rather than guessed

`test_the_arrow_keys_still_reach_the_pane_that_was_opened` started failing
intermittently. Measured across variants rather than theorised about:

| code | failures |
|---|---|
| pre-phase-20 | 2 in 15 |
| with the deferred `_fill_sessions` | 5 in 15 |
| + a "newest focus request wins" token | 8 in 20 |
| + the test waiting for the sub-tabs to settle | 3 in 25 |

So: **pre-existing, and phase 20 tripled it** by adding another deferred
callback during load. The token was an incorrect hypothesis about message
ordering and was reverted rather than kept — it made things worse, which is
the only reason that was knowable.

A second flake was found the same way and this one WAS phase 20's, with a
real cause rather than a timing one: deferring the chart mount means "the
load worker finished" no longer implies "the charts exist". There is now a
genuine window in which the panes are empty, and `test_app_switching` read
the previous fort's numbers through it about one run in fifteen. The shared
`settle()` helper now waits for the chart panes to be populated as well as
for the workers to stop, which is waiting on the actual end of a load —
0 failures in 20 runs after, and it is the honest description of the
lifecycle rather than a fudge. Worth noting as a contract change: anything
asserting on charts must wait for the mount, not the worker.

Tracing the real mechanism showed it is not a focus bug at all: a nested
`TabbedContent` mounts lazily and posts its own default activation when it
finishes, which can arrive *after* an explicit sub-tab selection and revert
it — tab and focus together. `#state-tabs.active` reads `tab-overview` at
the end of a failing run. The test now waits for that default to land, which
returns it to the pre-existing rate; the underlying bug is real, is in
GOTCHAS, and is deliberately left open in `plan.md` rather than papered over.

## Closing the project — audit and phases 22 and 24 (PROPOSED 2026-12-16)

Audited by running the real app on the 96,958-event Dangledmines fort at
120x36 and 80x24 and reading every screen.

Phases 21, 23, 25 and 26 have shipped and are in `IMPLEMENTED.md`. Phase 23 fixed
fifteen of the sixteen findings.
Still open, and part of phase 24: the README has no screenshot, and a fresh
clone has no log to open, because `logs/raw` is gitignored.

### Phase 22 — Positions at the source (Lua, needs a playtest)

**The places are built** (logger 18). The 16x16 blocks are not.

`x`/`y`/`z` on `unit_death` and `unit_arrival`, and citizen presence per 16x16
block beside each level. Gives real movement heatmaps and exact places for
every death, hunger included. `dfhack.units.getPosition` is already cited in
`fortress_logger_census.lua` (Lua API.rst:1736); whether it still answers
inside `onUnitDeath` is **UNVERIFIED** and needs a one-line console test.

```
{"event_type": "unit_death", "payload": {"unit_id": 42, "x": 88, "y": 144, "z": 23, ...}}
```

**Suggested order:** 24 (release), then 22 whenever the
next playtest happens.

## Phase 23 — The audit fixes (SHIPPED 2026-12-16)

The app was run on the 96,958-event Dangledmines fort at 120x36 and 80x24 and
every screen read. 599 tests passed; none of these was visible to them.

### Findings, worst first

**Wrong — the app states something untrue, or loses work**

| # | Finding | Evidence |
|---|---|---|
| 1 | `s` overwrites other forts' notes | `action_save` names files from `self.log_path`, which never changes. Save Dangledmines, switch to region2, save: region2's notes replace Dangledmines'. Every sitting shares the one file too |
| 2 | Bar charts misattribute bars | In **Victims**, the row labelled `cat` is drawn as long as `dwarf` (82); cats are 43. Bars touch, each spans a fractional number of rows, some go unlabelled, and no value is printed |
| 3 | Survival counts visitors as immortal | 28 of the 106 "dwarves" are ghosts, non-citizen soldiers and a few visitors. All are censored at the end of the log, as if still here. All 106: 27 died (25%). Migrants only: 26 of 78 (33%). Wildlife (magma crab, n=70) has the same fault |
| 4 | "LIVE" on a log nobody is writing | The last sitting has no end marker, so a log untouched since August reads `● LIVE … updated 2s ago`. The age is that of our read, not of the log |
| 5 | Fort titled "years 113-116" holds 113-119 | Hand-written label in `fort_groups.json`, contradicted by the page under it |

**Hard to use**

| # | Finding |
|---|---|
| 6 | The sittings list cuts off the last digit of the end year on most rows (`spring 118 → spring 11`), the part that tells rows apart |
| 7 | At 80x24 the list takes half the screen and survival has about 5 columns of plot left |
| 8 | Survival opens with 30 curves in 8 repeating colours. Dwarves are the question; the rest is opt-in |
| 9 | The sittings list stays up on Data and State, where it does nothing |
| 10 | The footer overflows: `q Quit` is never visible at 120 columns |
| 11 | Axes: survival up to `1.02`, `52.8` dwarves, time as `days logged 463.7` rather than years |
| 12 | Long lines wrap to column 0, breaking the account's indentation |

**Rough**

| # | Finding |
|---|---|
| 13 | Textual's default blue (tabs, selection, scrollbars) sits on the parchment palette |
| 14 | `no death in this log — the stone remembers someone…` is repeated under 18 graves after the header already gives the count |
| 15 | `Fighting broke out — 1 blow struck.` A one-blow scuffle gets the battle treatment |

### The samples agreed first

```
1   logs/bard/Dangledmines_session-44_liner_notes.txt
2   olm man   ██████████████████████████████████████████  350
    dwarf     ██████████                                   82
    cat       █████                                        43
3   Survival of migrants — 78 arrived, 26 died.
4   ○ IDLE  nothing written since 16 Aug · 96,958 events
5   Dangledmines (years 113-119)
6   44  spring 119
    43  winter 118 → spring 119
15  A scuffle: Lokum "Ownerbridge" and Zas "Mergedpage", one blow.
```

### What shipped differently

- **3** is the survival chart's own caption ("344 visitors, ghosts and wild
  creatures left out: the log never sees them leave."), not a new title.
- **8** needed no change of its own. Once visitors and wildlife were out, 30
  curves became 9. "Every race starts ticked" stays, because live follow
  pauses when one is unticked. Curves are also drawn smallest cohort first, so
  dwarves are on top where lines overlap.
- **15** keeps the account's dash and full names: "⚔ A scuffle — A and B, one
  blow." Only when both can be named and nobody died of it.

### Rejected

- **Fixing plotext's bar spacing** by claiming exact heights. The shares are
  fractional at any height that is not a multiple of the bar count, and the
  pane's height belongs to the terminal. Text rows cannot drift.
- **Keeping the sittings list beside the tabs and hiding it** on Data and
  State: the tab strip jumps sideways on every switch. It lives inside the
  Liner notes tab instead.
- **Wrapping inside `curate.render`.** That text is copied, saved, sent to an
  LLM and pinned by the snapshot, so wrapping happens at display time only.

### Found on the way

- Moving the list gave the outer tab strip a focusable child, and Textual's
  focus sync began pulling the reader back to Liner notes. The outer strip is
  now a `SettledTabbedContent` like the nested two.
- Sixteen deliberate breaks, one per fix, were used to see a test go red. Two
  were not caught at first (the status bar asking the idle rule, the list's
  width) and gained checks.
- Two older tests raced the screen, and now wait for the thing they are about.

## Phase 21 — The Map (SHIPPED 2026-12-16)

The plan as agreed:

**Question it answers:** where in the fort do things happen?

**What made it possible:** every `report` already carries `pos_x/y/z` (92,625
placed on this fort) and every slab `x/y/z`. Nothing has ever read them.

**What the reader will see** — working prototypes on the real fort:

```
python prototypes/fort3d/web.py    # writes logs/bard/fort3d.html, offline
python prototypes/fort3d/tui.py    # the same fort in braille, ~14 ms a frame
```

```
Dangledmines lives at 13, dies at −106 and buries its dead at 14.
The Portentous Domain, years 113 to 119 · 489 of 664 deaths placed

  1 dwarf death · elevation −105
  Domas Bomrekuzol "Whipoil", Planter, slain by olm man · autumn 113 · place inferred
```

| by elevation | life | dwarf deaths | graves |
|---|---|---|---|
| 13 to 17 | 50% | 0 | 57 |
| −105 to −108 | ~22% | 62 of 69 placed | 0 |

In the Bard it is a fifth State sub-tab, **The Map**; `o` there writes the web
version and opens it. Placement logic moves to `analysis/` (presentation-
agnostic), both renderers to `bard/`.

**How a death is placed:** `exact` from the victim's own attributed report
within a day (66), else `inferred` from the last blow within 100 ticks naming
its kind (423), else not drawn (175). Where both methods apply they agree to a
median of 0 tiles, 5 at worst, never a wrong level (n=58). That check comes
from 116 onward; the 113 siege is denser and could be worse.

**Refuses to say:**
- Where a death happened with no fight nearby. 13 of 82 dwarf deaths are
  counted, not drawn, so the picture leans toward violent deaths.
- Where on a level the dwarves walk. `level_activity` logs z only, so daily
  life is drawn as whole floors, never as points.
- That early blows were battle. 16,440 predate attribution and are labelled.

### What shipped

`analysis/places.py` (where), `bard/fort_map.py` (the braille map and its
widget), `bard/web.py` + `bard/map_page.html` (the page `o` opened; phase 25's
Codex replaced both the same day). The
prototype in `prototypes/fort3d/` was deleted; every death, blow and creature
was checked to land exactly where it had put them.

- The dead are placed in 0.4 s on the 96,958-event fort, down from about a
  second, by not building a row object per event.
- A fort whose log has no `region_z` says "level 25", never "elevation 25".
  The prototype added an offset of zero there, which is a wrong number.
- The map prints its own keys under itself. In the footer they would have
  pushed Quit off the screen, as finding 10 did.
- `o` opens the page with Textual's `open_url`. `webbrowser.open` trips the
  check that nothing here opens a file it cannot prove is read-only, and the
  check was right to be that blunt.
- `write_map_page` is the second function allowed to write. It refuses any
  path that is not `.html`, so it cannot be pointed at a log.

## Phase 25 — The Codex (SHIPPED 2026-12-16)

The plan as it stood:

**Question it answers:** can I read my whole fort in a browser, offline?

Everything the Bard knows about a fort as one local web page: no server, no
network, no library. The sample runs on the real fort:

```
python -X utf8 prototypes/codex/build.py    # writes logs/bard/<fort>_codex.html
```

**What the reader will see.** Six chapters with the terminal's own names, each
on the key lit in its name, as in the game's menus:

| Chapter | Holds |
|---|---|
| Overview | The sentence, the ground, the living, the estate, and dwarves lost each season; choosing a season opens its notes |
| Liner notes | Every sitting, filtered by kind, with a search across all of them |
| Map | The 3D fort set in glyphs, with the fort's levels as a shaft beside it |
| Data | All six charts, the curves drawn as stairs of box lines |
| Cemetery | Every slab as a solid stone set in glyphs, its epitaph carved on the face; drag to turn it, and "Find on the map" |
| Museum | Every work, with its scenes |

**How it looks.** The game's character screen in the pigments of an
illuminated page: gold, vermilion, lapis and verdigris on lampblack. Headings
are an uncial alphabet cut on a nine-row grid for this page. Death, beast and
grave keep the colours they have in the terminal.

**The stones.** Asked for on 2026-12-16. Each is a block with a cut outline,
lit from one side, drawn a character cell at a time. What varies is read from
the log, and the page says so above them: a broken stone for a death in a
named beast's rampage, a pointed one for any other killing, an uncut one for
the missing, a round one for the rest; a stepped foot for an officeholder, and
moss by the years since the death. DF itself has only the one slab.

**Look:** not approved. The author finds it good but possibly still generic.

**To decide or do if it is kept:**
- Today only the script above makes the page; the Bard does not know of it.
- `o` would work from every tab and write this page instead of the map alone,
  and `map_page.html` would be deleted.
- `fort_state`'s private helpers, which the sample borrows, become public
  first. `curate`'s kinds get their families there, not in the page.
- Forts with no positions, no graves, or only an old log need a pass: the
  sample has only met the big one.
- Building it means curating every sitting, about 7 s with the read on this fort, so it runs
  in a worker.
- It is a snapshot and says nothing about being live.

### What shipped

`bard/codex.py` (the data) and `bard/codex.html` (the page), written by `o`
from any tab. It took the place of phase 21's map page, whose `bard/web.py`
and `bard/map_page.html` are gone, and of the script the sample was made with.

- **The page is built from the tables the app already holds**, not from a
  second read of the log. Pressing `o` on the 96,958-event fort takes about
  three seconds, nearly all of it curating the 30 sittings.
- Six things moved so that two modules could share them: ten `fort_state`
  helpers lost their underscore, `tally` went to `curate`, the series colours
  to `charts`. No rendered text changed; the snapshot did not move.
- `curate.FAMILIES` says which kinds of entry a reader filters by. A test
  holds every name in it to a kind the account really produces.
- The key costs a footer column at 80, so `f` is now labelled "Live", the
  word the status bar already used.
- A failure inside the thread is said on screen, and `o` works again after it.

### The solids

Every gravestone and artifact is a distance function, marched once per
character cell: no image, no library. 48 forms cover DF's item nouns, listed
in `NOUNS` in `codex.html`; a word that matches none gets the shroud. To add a
form, add it to `FORMS` inside roughly x ±15, y 0 to 34, z ±10, and a pattern
to `NOUNS`.

- Text on stone cannot be foreshortened by half a letter, so a carved line
  stays whole until the stone is well turned, then loses letters.
- A box answers for the far half of every ray. Without it a large artifact
  took 72 ms a frame.
- Rejected: drawing the decorations themselves on the object. The log gives
  their number and material, never their place.

## Phase 26 — The first page is the mountain (SHIPPED 2026-12-16)

The sample written before the code:

**Question it answers:** what kind of place was this fort, before reading a word.

**What the reader will see** (on the real fort, from the top down): a crag
under a moon, cut open, with beside it

```
14 to 17, the crypts             56 graves
13, the living halls             50% of daily life
10 to 12, the living halls       5% of daily life
3, the living halls              7% of daily life
        107 levels of rock
−108 to −105, the killing ground  62 dwarves died
−112 to −109, the lair            31 creatures met
```

A torch is a tenth of the life seen; a stone, a skull and a pair of eyes are a
fixed number of graves, deaths and creatures, and the page says how many.

**Refuses to say:** what the rock or the rooms look like, or how far apart the
halls are to scale. Where the log has no positions the rock stays closed.

### What shipped

`codex._halls` chooses the halls and words them; `massif()` in `codex.html`
sculpts them with the renderer the stones and the artifacts already use.

- Each level goes to whatever it holds the largest part of, neighbours given
  to the same thing merge, and the six weightiest are drawn. On the real fort
  that differs from the sample: 10 to 13 became one hall, and two deaths at
  −31 earned one of their own.
- A death weighs 1.5 and a creature 0.5. Unweighted, the squad standing in the
  caverns would turn the killing ground into living halls.
- Nothing is drawn to look measured: the legend says what a torch, a stone, a
  skull and a pair of eyes stand for, and that the depth is folded.
- A fine frame takes a few hundred milliseconds, so turning the mountain draws
  it at half the detail and it sharpens when let go.
- Two older faults went with it: a name with a digit lost it in the title
  ("region2"), and a fort with no world name had a line starting with a comma.
- Rejected: the surface at its true height. The log does not say where it is.


## Phase 27 — the Bestiary (done)

**Question it answers:** what came out of the dark, whom did it kill, and how
did it end?

The sample of finished output is in `docs/bard.md`; it was read against the
real fort before the statues were begun.

- `analysis/beasts.py` decides who is of renown and joins arrivals,
  announcements, deaths, slabs and player notes. `bard/bestiary.py` holds the
  words, so the terminal and the Codex cannot tell different stories.
- **One beast, three names.** Thomo was announced as "Thomo Atacxubkib", died
  as "Thomo Atacxubkib Sedme" and is "Thomo Hateevils the Murky" on twelve
  slabs. It first came out as three creatures.
- **The bar for a named foe is three kills** (`FOE_KILLS`). At one, 37 named
  olm men would have buried the fourteen beasts.
- **Statues are built from the description**, not drawn per beast: a body
  shape from the noun, then horns, tails, shells, wings, trunks, eyes, colour
  and substance from the rest. A new beast gets a statue with no new code. The
  page says they are made up. A forgotten beast with no description stands
  under a shroud, since nothing says what it was.
- **Found by reading the output:** "8 green brutes" made of flame, which were
  scorching fiends. Plurals were looked up by race id in another world's dump.
  See GOTCHAS.md.

**Refuses to say** that a beast is alive. No logged death means nobody saw one.

Rejected: a threshold on description length. Every horse has a description;
what marks the strange ones is the generator's phrasing ("composed of",
"twisted into humanoid form"), so that is what is matched.


## Phase 28 — standard bodies (done)

**Question it answers:** what does the Codex draw for a creature it has never
met?

Until now, usually a horse. Checked against the game's own files, 65 of the 74
birds its generator can pick became quadrupeds, as did merpeople, fish and
bats, and "giant toad" became a human. Anything unknown was silently given
four legs.

The sample of finished output is the table in `docs/bard.md`.

- **The list is the game's.** DF's generator ships as Lua in the install
  (`data/vanilla/vanilla_procedural/scripts/generators/creatures/rcp.lua`): a
  closed list of nouns in 18 classes, built on 13 body templates. The 16 bodies
  follow those, plus a bird, a fish and a merperson for the hand-written raws.
- **The words are read in Python** (`bard/bodies.py`), once, into a small spec.
  The page used to parse the sentences itself, where nothing could test it. Now
  it only draws.
- **Unknown means a shroud**, not a default body.
- `tests/test_bodies.py` runs all 1,202 names against the body DF gives them.
  Five differ on purpose (`ODD`): DF builds a mantis on a quadruped.
- **Legibility.** Thomo could not be read, worse enlarged than small. Heads are
  a size larger, animals stand in profile, whatever is behind a nearer thing is
  drawn dark along the join, the colour behind the letters carries the shape,
  and webs stay on the far side. The sword has a long clear blade, a gold
  guard, and leans out into empty air.

Rejected: a model per famous creature. It looks better for ten animals and
leaves the other thousand wrong.

**Not drawn:** vague phrases such as "joints that bend backward" or "limbs that
jut at strange angles". They stay in the text beside the statue.

## Phase 29 — The Chronicle, and its crises (SHIPPED 2026-12-17)

**Question it answers:** what happened to this fort, and when?

```
  The Chronicle of Dangledmines         82 dwarves lost, 72 of them in 4 crises

       50                         ▄  ▄  ▄  ▄  ▄  ▄  ▄  ▄  ▁  ▄  ▄  █  █  █  █  ▄
       40                      ▄  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █
       30          ▄           █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █
       20    ▁  ▁  █  ▁  ▄  ▄  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █
       10    █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █
        0    █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █
             113   114         115         116         117         118         119
  lost      38  2  2 21  6  1  1  ·  ·  1  1  ·  ·  1  ·  6  1  ·  ·  ·  ·  ·  1
  crises     ①        ②  ③                                ④
                      ▲
  summer 114: 21 dwarves lost, 24 left at the season's end.
  ② Thomo Hateevils. Enter opens the crisis.
```

One column is a season. Opening a crisis, in either place:

```
  ② Thomo Hateevils                                  summer 114, 15 days
  36 dwarves before, 17 after. 20 died.

  day  -1   The Forgotten Beast Thomo Atacxubkib has come!
  day   0   Monom Eralmomuz, Cook, is the first to die
  day   6   Thomo has killed 18
  day  11   Thomo is slain by a dwarf
  day  15   Urist Lòrònul, Dwarven Child, is the last to die

  Before it   ① the olm men took 40, from 58 dwarves down to 21
  After it    ③ the olm men returned 2 months later and 6 more died
```

The four it finds:

| | from | lost | population | who |
|---|---|---|---|---|
| ① | autumn 113 | 40 | 58 to 21 | 33 different olm men, 3 days after an ambush |
| ② | summer 114 | 20 | 36 to 17 | Thomo Hateevils, 18 of the 20 |
| ③ | autumn 114 | 6 | 23 to 17 | 4 olm men, and 2 deaths with no killer recorded |
| ④ | summer 117 | 6 | 58 to 53 | Bumaludiz Worrypresent 5, another olm man 1 |

**How a crisis is recorded:** worked out from the log, so old forts get theirs
too and nothing changes in the Lua. Three or more dwarf deaths, each within 20
days of the one before. The threshold was measured: gaps of 10, 20 and 30 days
all find 4 crises here, and 45 runs ② and ③ together. The chain is then built
from what surrounds it: arrivals and ambushes up to 30 days before, tantrums
and depressions up to a season after, and the crisis on either side. A
`player_note` written in that window joins the chain in the player's own words.

**Refuses to say:**
- that one thing *caused* another. It gives the order and the days between.
  Two of the six who died in ④ had been reported depressed for months; that
  is a fact worth printing, and not an explanation.
- a population for a season with no reading. The bar carries the last one,
  drawn dim.
- "a battle" from a count of blows. Most attributed blows are sparring, and
  the 113 and 114 logs carry no attribution at all, so a battle row would show
  training as war and say nothing of the worst year. Deaths carry it instead.

### What shipped

`analysis/chronicle.py` works it out, `bard/chronicle.py` holds the words and
the terminal widget, and the Codex takes the same words. The Chronicle is the
first Data sub-tab but not in the `CHARTS` registry: it has keys of its own, as
the Map does. The Map gained a season filter in both places.

Lorenzo approved the sample with one condition: it must work for any fort. So
the race, its plural and whose dead count come from the log, and it was read on
three invented forts as well as the real ones: 70 years of elves with 31
crises, 12 years of gnomes, and one quiet year.

### What building it changed

- **The counts before a crisis are one higher than in the sample** (37, not
  36). The sample used a reading taken after the first death.
- **Days count whole days from the first death**, so the last to die in ② is
  day 14 of a 15-day crisis, where the sample said 15.
- **83 dead became 82.** DF deals unit ids again after a reload, and a cook and
  a baby troglodyte shared one. A citizen is now an id *and* a race.
- **"36 before, 36 after, 4 died."** The invented forts are counted less often
  than the real one, so the last reading still had the dead in it. A count from
  before the end of a crisis is no longer used for what was left after it.
- Past ⑳ the mark is a bare number, because `#21` pushed its row out of line.

### Not done

The six older charts are untouched; Lorenzo decided on
2026-12-17 that all of them stay.

## Phase 30 — Nemesis (SHIPPED 2026-12-17)

**Question it answers:** who has killed our dwarves, and did we get them back?

```
  Nemesis                                                  82 dwarves lost

  olm men              52  ██████████████████████████  41 killers, 38 since dead
  a forgotten beast    18  █████████                   1 killer, since dead
  no killer recorded   12  ██████

  Thomo Hateevils, Forgotten Beast    18   slain by a dwarf 5 days after its last kill
  Bumaludiz Worrypresent, Olm Man      5   slain by a dwarf within a day
  Tögumolin Versetongs, Olm Man        4   slain by a dwarf within a day
  Avuztath Minedusk, Olm Woman         3   slain by a dwarf within a day
```

**Interactive:** choosing a killer lists its victims, marks its kills on the
Chronicle, and links to its Bestiary entry when it has one.

**Refuses to say:** that a killer is still alive. Without a death in the log
it is "not seen to die". The 12 with no killer stay on the chart.

### What shipped

`analysis/nemesis.py` works it out and `bard/nemesis.py` holds the words and the
widget, as for the Chronicle. Whose dead they are and who killed them moved out
of `analysis/chronicle.py` into `analysis/losses.py`, because a second chart
needed them. Every chronicle, real and invented, came out identical after it.

### What building it changed

- **A killer can die before its victim.** Looking only after the last kill found
  37 dead olm men instead of 38.
- **Nameless killers need three kills for a line**, and carry the season of
  their worst. An invented fort had sixty lines reading "a goblin, 2".
- The names are in full, "Thomo Hateevils the Murky, Forgotten Beast", as the
  Bestiary and the memorial slabs have them.
- "Marks its kills on the Chronicle" is a row of its own under `lost`, named
  `of those`.

## Phases 31 and 32 — Charts that say what happened (PROPOSED 2026-12-17)

Direction agreed with Lorenzo: a Chronicle of the population, a way to record
chained crises, Nemesis, mood per dwarf, and wealth in total and per dwarf,
interactive in both the TUI and the Codex. Phases 29 and 30, the Chronicle and
Nemesis, shipped 2026-12-17 and are in `IMPLEMENTED.md`. Every chart has to work for any fort the logger
runs on, not only the one the samples come from. Every figure is measured
on the whole Dangledmines fort (all its files, years 113 to 119, loaded with
`ingest.load_fort`, so abandoned playthroughs are already out).

### One interaction, shared by all of them

A chart here is a way into the story, not a picture of it. **One moment is
selected at a time, and every chart marks that same moment.**

| | TUI | Codex |
|---|---|---|
| move through time | `←` `→`, one season | hover, or drag along the axis |
| next or previous crisis | `[` `]` | click its number |
| open what is selected | `Enter` | click |
| go to the account of it | `g` | "Read this in the notes" |
| see where it happened | `m` | "Show it on the map" |

The last two reuse what exists: the Liner notes' sittings, and the Map, whose
Codex version already has a season slider. Keys act only while a chart has
focus, as the Map's do. The computation is shared, in `analysis/`; each
surface only draws.

### Phase 31 — Moods: SHIPPED 2026-12-22, see `IMPLEMENTED.md`.

### Phase 32 — Wealth: SHIPPED 2026-12-22 with phase 43, see `IMPLEMENTED.md`.

### Today's six charts stay

Decided by Lorenzo, 2026-12-17: none of them goes.

## Phases 33 to 35 — A Codex with its own face (PROPOSED 2026-12-17)

Lorenzo's brief: the Codex should not look like a generic AI-made page. Three
references: sumslab.com (data made human-readable, one thread drawn down the
page as you scroll), unhued.4wide.jp (a title screen you pass through into the
world), and mingshendu.com (a world you steer through, each island a section
with a card and "Step inside").

**What already gives the Codex an identity, and stays:** the uncial letters
cut on a nine-row grid, lampblack and gold, one monospace face, and the ASCII
renderer (`paint`/`slate`) that draws the mountain, the tombs, the beasts and
the museum pieces. Each phase grows from those. None adds a library or a web
font: the Codex stays one offline file.

**The idea that ties them together:** what you see is *this* fort's, not a
backdrop. The land you fly over comes from the fort's own region (`D.ground`:
biome, vegetation, savagery, evil), the mountain you enter is the one
`massif()` already builds from its halls, and the numbers are its own.


### Phase 33 — The threshold: SHIPPED 2026-12-17, see `IMPLEMENTED.md`.

### Phase 34 — Numbers that land: SHIPPED 2026-12-17, see `IMPLEMENTED.md`.

### Phase 34b — The Reckoning: SHIPPED 2026-12-17, see `IMPLEMENTED.md`.

### Phase 35 — The world: SHIPPED 2026-12-17, see `IMPLEMENTED.md`.

Still open from its sample, for a phase of their own if wanted:
- The museum and the worst crisis as stations of their own, at the level
  where most of it happened.
- One line from the Chronicle on a hall's card (the killing ground: "the
  olm men in autumn 113 took 40 of 59"), by matching crises to halls by level.

**Order:** nothing queued; the two open items above, the wealth event in the logger, or the new scenes' sentences in the Bard.

## Phase 33 — The threshold (SHIPPED 2026-12-17)

**Question it answers:** whose fort is this, and what is it known for, before
any detail?

**What the reader will see** (Dangledmines, real figures):

Revised after the first mockup (Lorenzo, 2026-12-17): fewer words, no
figures, no "Bard's Codex", no button. The first version's subtitles and
`[Enter]` key read as an AI-made page, both in wording and in type.

```
        [ ASCII land in motion: a valley at night, pines below,
          snow on the far ridges, mist in the low ground, a moon ]

                      The Portentous Domain

                  D A N G L E D M I N E S      (uncial, kindled left to right, gold glow)

                     113 ───────────────── 119

                   ↑ temperate conifer forest ↑

                               (                (one torch, flickering; nothing written)
                               ╥
```

**The rule that answers "it looks AI":** only the fort's name is type laid
over the page. Every other word is cells of the same ASCII grid as the land:
it surfaces out of the terrain's own glyphs (`.:-=+*#%`) and settles, and the
land thins around it in a dithered clearing instead of a CSS fade. Nothing
says "press" or "enter". The torch is the way in; it burns brighter under the
pointer. A click anywhere, Enter or Space goes in.

Going in: the camera pitches down, the clearing closes, the words crumble
back into terrain, the torch goes out, the screen goes to black, and the
Overview opens on the mountain cut open, as it is today. The nav stays hidden
on the threshold. `#overview` and every other hash still go straight to their
chapter, so links skip it.

The biome line is `D.ground`'s first line without its share ("A temperate
conifer forest (100%)" becomes "temperate conifer forest"). Its glyph is the
one Dwarf Fortress draws for that kind of tree: `↑` conifer, `♣` broadleaf,
`"` grass, `≈` water, `~` sand. **Unverified from memory**: check each
against the classic ASCII tileset in-game before it ships.

**The land follows the region**, from `D.ground`, so no two forts open alike:

| region says | the land shows |
|---|---|
| conifer / taiga | pines, `^` on the near ridges |
| broadleaf / jungle | rounder canopy, denser |
| grassland / savanna | no trees, long low hills |
| desert / badland | bare dunes, no mist, a warm moon |
| glacier / tundra | snow down to the valley floor |
| evil above 66 | the moon turns red, the mist darker |
| savagery above 66 | the forest thicker and closer to the path |

**Refuses to say:** that this *is* the fort's map. The land is the region's
kind of country, not its terrain: the log holds no height map.

**Open questions for Lorenzo:**
- Shown on every open, or only the first time?
- A fort with several biomes ("conifer forest (60%), grassland (40%)"): name
  only the largest, or both?

**Reduced motion:** one still frame, the name and words already in place.

### What shipped

`fort_state.land(terrain)` gives the Codex the lead region's biome, the
thirds its evilness and savagery fall in (the Surroundings cuts), and its
vegetation, or None with no captioned survey. Everything else is in
`codex.html`: the flight over a height field drawn one character cell at a
time, the words surfacing in the grid, and the gate, a solid for the same
`paint()` the tombs and the museum use, whose lintel carries the fort's name as
a carving. Tested in `test_fort_overview.py`; the page was checked by eye on
Dangledmines and on a fort with no survey.

### What building it changed

- **The gate came from Lorenzo after the first build was approved:** going in
  now turns toward two lights on a far ridge, then the gate of the fort between
  two stone dwarves, and the camera zooms through the door. The first version
  only pitched down into the land.
- **The keepers needed niches.** Pale stone against rock textured with `%#@`
  could not be seen at all. Dark arched niches, the sparse `GRIT` for the rock,
  and keepers a third taller than the door (horned helms, a sword set point
  down) made them read as dwarves. See GOTCHAS.md.
- **The first frame was half floor seen from inside.** `paint()` is
  orthographic, and rays starting under the floor hit it at once. The view now
  opens just above the ground and settles on the doorway as it closes in.
- **The lintel name loses its spaces while the zoom draws at half
  resolution**, or it overran the stone.
- **Shown on every load, a reload too.** The first build skipped it whenever
  the address named a chapter, and the chapter buttons put one there, so a
  reloaded tab never showed it: Lorenzo could not find it. Now going in lands
  on the chapter the address names, the Overview if none.
- **A fort with no survey** flies over bare hills and names no biome; a fort
  of one year shows the year alone.

### Not done

- The biome glyphs (`↑` `♣` `"` `~`) are from memory: check them against the
  classic tileset in game.
- Only the lead region is named. A fort on several biomes still shows one.
- `mockups/threshold.html` is the agreed sample. Delete it when nobody needs it.

## Phase 34 — Numbers that land (SHIPPED 2026-12-17)

**Question it answers:** what does this number mean for the fort, in words a
person would use?

Neither half changes what is computed, only how it is said and how it moves.

### Said: every chart opens on what it found, not on what it is

Today each chart is named for its axes ("Deaths by cause"). The name becomes
the small label it already is on the button, and the line over the chart says
what the chart shows about *this* fort. Real figures, Dangledmines, all files:

| chart | today's title | what it will say |
|---|---|---|
| Survival | Survival by race | Two in three dwarves who came here were alive four years later. Nearly every horse was (97%). |
| Causes | Deaths by cause | Seven deaths in ten were from wounds: 464 of 664. |
| Victims | Deaths by race | Most of the dead were the fort's enemies: 350 olm men, against 82 dwarves. |
| Population | Population over time | 59 dwarves now. The fort fell to 17 in 114 and was full again by 116. |
| Seasons | Deaths per season | Two deaths in three came in autumn: 445 of 664. |
| Artifacts | Artifacts over time | 12 artifacts made in five years, the first in 114. |
| Chronicle | *(already says it)* | 82 dwarves lost, 72 of them in 4 crises. The worst, the olm men in autumn 113, took 40 of 59 in 76 days. |
| Nemesis | *(already says it)* | 82 dwarves lost. Of 42 known killers, 39 are since dead. *(unchanged)* |

The rules the lines follow, so a new fort gets the same voice:

- **A ratio a person would say aloud** ("two in three", "seven in ten",
  "most", "nearly every"), then the exact count behind it. Never a bare
  percentage in the sentence; a percentage only in brackets, beside a word.
- **The denominator is always there.** "464 of 664", never "464 deaths" alone.
- **The fort's own nouns.** "olm men", "dwarves", the fort's year numbers.
- **One sentence, two at most.** The second only for a contrast that
  changes the reading (the horse beside the dwarf).
- **Said in Python** (`bard/charts.py`, beside each builder), so the TUI's
  Data tab and the Codex say the same words. Tested against the fixture fort,
  and read on Dangledmines before it ships.

When the figure cannot carry a ratio (too few, all one kind), the line falls
back to the plain count: "3 dwarves tracked; too few to say how long they
last."

The Overview's lines already speak this way ("59 citizens, down from 60 in
116. It has been as few as 17, in 114.") and stay as they are.

### Moving: the numbers surface the way the threshold's words do

The threshold set the Codex's own motion: characters surface out of other
characters and settle. The Data chapter uses that, and nothing else:

```
  switching from Causes to Seasons

  0 ms     the sentence scrambles out:  S.v=n #e%-h+ i: *e: ...
  0-200    the old bars drain to the axis, right end first
  200-650  the new bars grow, each 40 ms after the one above it;
           each count beside its bar counts up as the bar grows
  150-650  the new sentence surfaces from the scramble, left to right
           ("Two deaths in three came in autumn: 445 of 664.")
```

- **Lines** draw left to right over 600 ms, as if inked.
- **The selected moment** (a season, chosen in the Chronicle or by hovering)
  is one gold vertical thread, drawn top to bottom through every chart that
  has time on its x axis. It moves when the moment moves.
- **Reduced motion:** everything lands at once.

**Refuses to say:** an average that hides the crises. No "a dwarf every
month": 72 of the 82 died in four crises, and an average over the quiet years
between them would be false. A rate is said only beside the crisis count,
never instead of it.

### Where the shipped words differ from the sample

Read on Dangledmines before shipping. Four lines came out differently, each
because the sample's wording claimed something the data cannot carry:

| chart | sample | shipped | why |
|---|---|---|---|
| Victims | Most of the dead were the fort's enemies: 350 olm men, against 82 dwarves. | More olm men died here than anything else: 350, against 82 dwarves. | "Most" is 350 of 664, 53%: true but thin. "Enemies" is a judgement no field holds: a fort whose top victim is its own cats would be called enemies too. |
| Population | …and was full again by 116. | …and was back to 54 by 115. | "Back" has one rule: 90% of the most it held before the fall. 54 is 90% of 59, in 115. "Full" has no definition. |
| Artifacts | 12 artifacts made in five years, the first in 114. | 12 artifacts made, the first in 114 and the latest in 118. | Two years read straight off the log, instead of a span that needs rounding. |
| Chronicle | …took 40 of 59 in 76 days. | …took 40 of 59 in 3 months. | `phrasing.days`, the same wording every other span in the Bard uses. |

### What shipped

- `ChartData.says` (`bard/charts.py`): one or two sentences per chart.
  Survival, Causes, Victims and Seasons are said in `build_all` from the very
  labels and values the chart draws, so the sentence and the bars cannot
  disagree. Population and Artifacts set it in their builders, since they
  need the year each point fell in, which the chart does not keep.
- `charts.share()`: a fraction said the way a person would ("seven deaths in
  ten", "half the deaths", "nearly every horse"), with "about" when the
  nearest fraction is more than 0.02 off, and whether its verb is "were".
- Survival reads each race at four years (or fewer, if the fort's own race
  has not been seen that long). It names a second race only when that race
  lasted at least 25 points differently. Lorenzo's question, "the most
  different race, or only the dwarves?", was answered by default with the
  most different one; on Dangledmines that is the horse.
- The Chronicle's headline adds its worst crisis, against the heads there
  were before it, when there is more than one crisis.
- The TUI shows the sentence over each chart (`#chart-says-<key>`, bold,
  gold). The chart's title stays in the plot.
- The Codex shows it in place of the title, and moves:
  - the sentence surfaces out of `.:-=+*#%`, left to right, about 0.5 s;
    a visually hidden copy carries the real words for screen readers;
  - switching chart drains the old bars (200 ms), then grows the new ones,
    40 ms apart, with each count climbing alongside its bar;
  - lines ink left to right over 600 ms when the chart is chosen; hovering
    redraws them whole;
  - the Chronicle's chosen season is a dotted gold thread, named at its top
    ("autumn 113"), on every chart whose x axis is the calendar
    (Population, Artifacts). It moves when another season is chosen.
  - With reduced motion everything lands at once.

### Not done

- The Liner notes were left as they are (the second open question, answered
  by default). A header line per sitting is still possible.
- The sentence does not scramble *out* at 0 ms as the sample drew it: it
  holds through the 200 ms drain, then surfaces.
- Only seen in the browser pane, about 700 px wide. Not seen full screen.

## Phase 34b — The Reckoning: the fort told in scenes (SHIPPED 2026-12-17)

**Why:** phase 34 put the right words over the charts but kept their frame,
and Lorenzo found it correct, not spectacular. sumslab's force is that the
data *is* the page and the scroll tells the story. The agreed sample was a
page, `mockups/data-scenes.html`. Lorenzo's notes on it widened the story:
use the Chronicle's crises, say how many artifacts were made and where
dwarves die (with a nod to the 3D map), show the creatures of renown and the
deadliest of them, bring in Nemesis, and leave a slot for wealth.

**The idea:** every death in the log is one particle, and the same particles
become every scene in turn. A gold thread comes down into what each scene
found; in the population scene it is the pen that draws the line.

**The scenes on Dangledmines, in order:**

| kind | the dead become | the words |
|---|---|---|
| count | the number itself, gathering out of the dark | 664 deaths written down / Dangledmines, years 113 to 119 |
| crises | one pile per season, the crises in red, each named | 82 dwarves lost, 72 of them in 4 crises / The other 10 died in the quiet between them |
| crisis | 59 dwarves; 40 of them fall to `†`; the crisis's chain under them | The worst, the olm men in autumn 113 / took 40 of 59 in 3 months |
| population | dust; the living a line inked by the thread, crises banded | 59 dwarves now / It fell to 17 in 114 and was back to 54 by 115 |
| causes | one block, a run of rows per cause | Seven deaths in ten were from wounds / 464 of 664 |
| victims | a pile per creature | More olm men died here than anything else / 350, against 82 dwarves |
| seasons | a pile per season | Two deaths in three came in autumn / 445 of 664 |
| depth | the dwarves' dead on turning level planes, as the Map draws them | Two dwarf deaths in three were at elevation -106 / 45 of the 69 whose place is known. Life is lived at 13, 119 levels above |
| beasts | each creature its initial on a timeline, the deadliest's dead under it | 11 forgotten beasts and a giantess came here / The deadliest, Thomo Hateevils the Murky, killed 18 dwarves |
| killers | the 42 known killers; 39 fall | Of 42 known killers, 39 are since dead / The olm men alone killed 52 of the 82 |
| survival | three dwarves; one crumbles | Of every three dwarves who came here, two were still alive four years later / Horses fared far better: nearly all of them did |
| artifacts | a `☼` for each, by the year it was made | 12 artifacts made, the first in 114 and the latest in 118 / 33 works of art have been seen here in all |
| wealth | *(open slot: absent until the logger records it)* coffers filling year by year | The fort is worth 71,000 now / It has never been richer *(invented figures, browser check only)* |
| coda | one line of the dead, coloured by cause | Every one of them is in the charts below |

### What shipped

- `bard/reckoning.py`: the scene list, pure, from tables `build_codex`
  already holds. Where a chart or the Chronicle already says the finding,
  the scene splits that sentence instead of writing its own. A scene with
  no data is left out: the small test fort gets count, causes, victims,
  seasons, coda.
- `bard/codex.html`, the Data chapter opens on the Reckoning: a sticky
  canvas over a scroll track 1.5 screens per scene. The engine sits inside
  one function (`Reckon`), so none of its helpers can replace a page
  function of the same name. The depth scene carries a button to the Map.
  Wide screens scroll `main`, narrow ones the page under the stuck menu;
  the engine measures against whichever does.
- The survival sentence, in the Bard and the Codex both, now says a share
  whole: "Of every three dwarves who came here, two were still alive four
  years later. Horses fared far better: nearly all of them did." Lorenzo
  could not read "Two dwarves in three were alive… Nearly every horse was
  (97%)": it read as a count, and the horse came with no reason.
- **Map fix:** the threshold's block-level `function loop` was hoisted over
  the Map's `loop`, so the Map never drew after phase 33. Renamed `soar`;
  `test_no_two_parts_of_the_page_declare_the_same_function` fails on any
  repeat; the trap is in GOTCHAS.md.

### Not done

- Only seen in the browser pane, about 700 px wide, so in its narrow layout.
  Not seen full screen.
- The wealth scene is drawn and was checked with invented figures; no log
  has the data. It needs a `fort_wealth` event with a `value` (a Lua change,
  not started).
- The new scenes' sentences (depth, beasts, killers) live only in the
  Codex; the Bard has no tab that says them.
- `mockups/data-scenes.html` is the agreed sample. Delete it when nobody
  needs it.

### Renamed: the Codex is now the Engraving (2026-12-17)

Lorenzo found "Codex" generic. Dwarves engrave their history on the fort's
walls, and the page is that history cut in glyphs. Renamed where a person
sees it: the `o` key's label, the Bard's notices, the file it writes
(`<fort>_engraving.html`), the page's title, and the docs. The code keeps
`codex` (`bard/codex.py`, `bard/codex.html`, `build_codex`); renaming those
changes nothing anyone sees and is a refactor of its own.

### Fixed: a scene drew itself twice

Reported by Lorenzo after 34b shipped: a scene appeared, was wiped, and
drew itself again more slowly. The next scene's words and marks were faded
in on one clock during the last tenth of the scene before it, then, once
the scroll crossed into it, on another clock that started from zero. Every
scene now reads one clock off the scroll itself (`pos - n`), the same on
both sides of the line. Checked at 4.97, 5.03 and 5.3: the caption keeps
surfacing across the boundary.

## Phase 35 — The fort as a world you travel (SHIPPED 2026-12-17)

Chosen 2026-12-17: way A. The feasibility notes (renderer exists, speed is
the risk, B and C rejected for now) are kept in `IMPLEMENTED.md` once this
ships.

**The sample** was a page: the real Dangledmines Engraving with the world
added, built by a scratch script (deleted once the world shipped).

**What it is.** The mountain from the Overview, full screen. The camera stands
at one *station* at a time and glides to the next. In flight it pulls back
and comes in again, the picture goes coarse, and a large elevation counts
down beside it (13 … −96 … −105), so going deep is felt. Arrived, it turns
sharp and a card rises in the lower left:

| station | over the name | the card | Step inside |
|---|---|---|---|
| gate | THE WAY IN | **Dangledmines** · Dangledmines lives at elevation 13, dies at −106 and buries its dead at 14. | Go down ↓ |
| 17 to 14 | WHERE THEY LIE | **the crypts** · 56 graves · 5 creatures met | The Cemetery → |
| 13 to 10 | WHERE THEY LIVE | **the living halls** · 55% of daily life · 1 grave · 5 creatures met | The Map, at these levels → |
| 3 | WHERE THEY LIVE | **the living halls** · 7% of daily life | The Map, at these levels → |
| −31 to −32 | WHERE THEY DIED | **the killing ground** · 2 dwarves died | The Map, at these levels → |
| −105 to −108 | WHERE THEY DIED | **the killing ground** · 62 dwarves died · 22% of daily life · 29 creatures met | The Map, at these levels → |
| −111 to −112 | WHERE THE BEASTS ARE | **the lair** · 29 creatures met | The Bestiary → |
| all | 6 HALLS, 130 LEVELS | **The whole of it** · 82 dwarves lost, 72 of them in 4 crises. The other 10 died in the quiet between them. | The Data chapter, told in scenes → |

Travel: the wheel, ↑ ↓ (or space / page keys), a station on the rail at the
right, or clicking a hall in the picture. Enter steps inside. Esc, or *Read it
as pages*, leaves the world for the chapters as they are today.

Stations are the halls `massif()` already builds, so every fort gets its own
route without anything made by hand; a fort with no places logged gets the
gate and the whole.

**Speed, measured in the browser pane:** about 112 columns whatever the screen
(bigger screens get bigger letters, not more cells). In flight 26–56 ms a
picture; arrived, 160–400 ms once. The fine picture is drawn a frame after
a half-fine one, so arrival never stalls.

**Where it lives, decided:** (a), through the threshold's door. The questions
as they were put:
1. *Where it lives.* (a) It is where you land after the threshold's door,
   with the chapters one Esc away; (b) it replaces the mountain in the
   Overview; (c) a chapter of its own, as in the mockup. Recommended: (a).
2. *More stations?* The museum (artifacts) and the worst crisis have no hall
   of their own. They could be stations placed at the level where most of
   it happened, or left to the "whole of it" card.
3. Should the card carry one line from the Reckoning or Chronicle for its
   hall (e.g. the killing ground: "the olm men in autumn 113 took 40 of 59")?
   It needs a link between halls and crises by level, which the data has.

**What shipping it means:** `paint()` learns to look at any point (`t.at`,
two lines; the Overview and turntables are unchanged when it is absent),
the world goes into `codex.html` as one closed function like the Reckoning,
a test that the page gains no duplicate globals (exists), and a browser pass
on a fort without places.

### What shipped

- `paint()` looks at any point: `t.at = [x, y]`, read once per picture. The
  Overview, the turntables and the gate set none and are unchanged.
- `World` in `bard/codex.html`, one closed function after the Overview's
  mountain, with its markup (`#world`) beside the threshold's and under it,
  so the gate fades into it. The address is `#world`, so Back and a reload
  return to it. Esc and *Read it as pages* land on the chapter that was
  open; a chapter's letter leaves for that chapter; **The fort, travelled**
  and `w` come back.
- `test_the_world_leads_only_to_chapters_the_page_has_and_its_key_is_free`,
  seen failing on a misspelt chapter.
- Checked in the browser pane (≈700 px and 1280 px wide): Dangledmines from
  the door through all eight stations, Step inside to the Map (framed at
  −102 to −111) and the Bestiary, Esc, `w`, a chapter letter and Back; the
  test fort with no places (gate and the whole). No console errors.

### Not done

- Questions 2 and 3 above were not answered; they are in `plan.md`.
- Not seen full screen on a large monitor; the speed figures are the pane's.
- Touch: a tap on a hall or the rail travels, but there is no swipe.

### Way A over B and C (the feasibility, kept)

The renderer existed (`paint()` raymarches distance functions into cells;
`massif()` builds each fort's mountain from `D.halls`). Speed was the risk:
one ray per cell, up to 64 steps. B (free orbit) risks frame rate on slow
machines; C (WebGL) means every distance function rewritten in GLSL and a
second renderer nothing here can test. A needed one camera path; it can
grow into B.


---

## Phases 36 to 40 — Audit of 2026-12-22 (all built and checked)

Measured on `logs/raw`, on DFHack source at 53.15-r2 and 53.18-r1, and on the
saved Engraving in a browser. 785 tests pass; none of the faults below fails one.

### Phase 36 — One fort, one history

**Question it answers:** can two forts, or two saves of one fort, ever be told
as one?

Today they can:

| Fault | Evidence |
|---|---|
| Two forts from copies of one world share an entity id, so they are grouped as one and the later one is marked abandoned | reproduced with synthetic logs: one fort's dead vanish |
| Same fort name and entity id in two worlds write to ONE file (the name has no world in it) | reproduced: same loss |
| `_drop_repeat_events` treats a repeated `report_id` as a repeat | 259 ids repeat across the Dangledmines files, all 259 with different text; 277 real events dropped |
| Two saves played over the same dates in different files are both kept (`dig` and `autosave 1`) | Id Mersethathel "died" in winter 115 and is in 93 censuses of the living from 118 |
| The log opens on `SC_WORLD_LOADED`, before the fort's name is readable | 23 stub markers in `session_The_Portentous_Domain.jsonl` |
| Nothing checks for fortress mode | adventure or legends play would open a log too |

**36a, Python: SHIPPED**, see `IMPLEMENTED.md`. It answers the first four rows
of the table for logs already on disk. What only 36b can settle: two forts with
the same name, id and world name, and overlapping saves that no census decides.

**36b: built with 39 and 40 as logger version 18**, below.

### Phase 37 — Liner notes that are notes: SHIPPED 2026-12-22, see `IMPLEMENTED.md`.

### Phase 38 — The Engraving's weakest chapter: SHIPPED 2026-12-22, see `IMPLEMENTED.md`.

### Logger 18 — phases 36b, 39 and 40: BUILT AND PLAYED BY SCRIPT 2026-12-22

See `IMPLEMENTED.md` and `VERIFY.md`. It also covers the Lua halves of phase 22 (places, not the 16x16
blocks) and phase 32 (wealth, not its chart).

### Phases 41 to 43 — Tell what logger 18 captured (PROPOSED 2026-12-22)

Every name and number below is from the scripted playtest of Dangledmines.
Three phases, reviewed one at a time. No Lua: all of it is already logged.

### Phase 41 — Who they were to each other: SHIPPED 2026-12-22, see `IMPLEMENTED.md`.

### Phase 42 — A dwarf's page: SHIPPED 2026-12-22, see `IMPLEMENTED.md`.

### Phase 43 — Wealth: SHIPPED 2026-12-22, see `IMPLEMENTED.md`.

### Books, waiting for one

**Books wait for a book.** None was written in the playtest, so there is no real
line to copy. Planned words, INVENTED: "Kûbuk Lolokidos wrote a poem, The Copper
Rain." The sample is agreed again when the first one is logged.

### Considered and left out

- **A family tree chapter.** Most parents never lived in the fort, so it would be
  mostly stubs. Worth another look once phase 42's links exist.
- **Every memory on the page.** That is the log again, which phase 37 removed.

## Phase 36a — One fort, one history (Python half)

**Question it answers:** can two forts, or two saves of one fort, be told as
one? In the logs already on disk, no longer, short of the case under *Not done*.

### What shipped

- **A fort is world + entity id + fort name**, read from each
  `session_started`, so one file can hold two forts. `list_log_sources` gives
  each its own source, and a source (not its `files`) is what the loaders take:
  `load_timeline(source)`. A path or list still reads everything in it.
- One fort that signed itself differently stays one: the older scripts' group
  name, and a log opened before the fort had a name. Ambiguous ones are listed
  apart, never guessed.
- `fort_groups.json` still wins, for unsigned logs and the fort each named file
  begins with. A new file signed by that fort joins without being listed.
- A file of nothing but markers and no fort name is not offered. The menu lost
  "The Portentous Domain", 23 lines that were never a fort.
- A report repeats only when id AND text match; each file's report ids are
  renumbered so attribution cannot cross saves (`_separate_report_ids`).
- `_tag_undone_deaths`: a death is abandoned when another file covers that
  moment, a census in another file counts the same creature alive later, and
  nothing gives the id to anyone else. `u` in the Bard still shows it.

### On Dangledmines

| | before | after |
|---|---|---|
| events told | 96,958 | 97,234 |
| dwarves lost | 82 | 81 (Id Mersethathel, alive in 93 later censuses) |
| moods begun | 16 | 17 (Iteb Lolokzugob, a spinner) |
| blows matched to two saves' fighters | 1,313 | 0 |

Thirteen blows of early sparring now read "Fighting broke out". They only read
as drill through another save's ids, the same join that filed a broker's mood
under Sparring; their own file never says who fought. Phase 37 owns that line.

### Not done

- Overlapping saves are still both told where no census decides. Only the
  record in the save (36b) can say which one the fort went on from.
- `tests/test_live_follow.py` wrote two fort names for what it meant as one
  fort; the fixture now writes one. Its assertions are unchanged.

### Rejected

- **Dropping the older of two overlapping files.** Nothing in them says which
  is the true one, and a wrong answer deletes real history.
- **Matching reports on tick.** The text already settles all 259.

## Phase 37 — Liner notes that are notes

**Question it answers:** what happened, to whom, and what came of it?

### What shipped

- **A page is a season, not a sitting.** The list beside the notes offers
  "summer 117"; the gist stands under the heading, one lead story follows, then
  at most two lives, then the rest as "Also this season".
- `analysis/seasons.py` holds the facts, `bard/notes.py` the words.
- **A life** is told once, at its turning point, with every season it ran
  through. It needs beats of several kinds in more than one season.
- `d` swaps the page for every event of that season and back. `c`, `p` and `s`
  take whichever is showing. `python -m bard --notes` prints every season.
- The Chronicle's and Nemesis' `g` open the season. Live follows the latest one.
- In the full log: "4 troglodytes died of trap" uses the words one death gets,
  and blows nobody filed and nobody died near read "Blows were traded — 40, and
  the log does not say whether in training."

### Where the log corrected the agreed sample

- "The olm men came" had nothing under it. What the log holds is an olm man, an
  olm woman and Dolek, a giantess, each saying "I was released from
  confinement". The page quotes them and claims no more.
- Domas Athelmuzish killed four olm men, not two: three before dying, and one
  that died after. Only the three are told beside the name, so two counts of one
  dwarf's kills never seem to disagree.

### Refuses to say

- "Because". Order is claimed, cause is not.
- How a death happened when the log does not hold it.
- A death reported a year or more late as this season's: "was found to have
  died in 112". See `death_year`.
- One life for two dwarves of one name, since announcements carry no unit id.
- That a mood came to nothing while its season is the latest one.

### Not done

- The Engraving still writes its notes from sittings. That is phase 38, and
  `notes.compose` returns its page in parts for it.
- Asides are still long in the busy years (summer 118).

## Phase 38 — The Engraving's weakest chapter

**Question it answers:** can you follow one dwarf, thing or beast through the
whole Engraving by clicking its name?

### What shipped

- **Liner notes is pages of seasons and pages of lives**, the terminal's own
  sentences set as prose (`notes.compose`, and `notes.lives` for every life,
  including those the terminal has no room for). Each page has an address
  (`#notes:s469`, `#notes:l3`), so the browser's Back works.
- **Names are links.** `codex._names` lists what the notes can name; the page
  finds those words in its text. A dwarf leads to its life, else its stone; a
  work to the Museum; a beast to the Bestiary; a lesser killer to Nemesis.
- "Named here" stands the stones, works and statues of a page under it. A
  stone, a work and a statue each say where the notes name them.
- "Every event of" a season is the old list; search still covers all of them.
- Two stations more in the mountain: the worst crisis, at the hall where most
  of it died, and the Museum, at the busiest living hall.

### Counts that were wrong

| | before | after |
|---|---|---|
| dwarves lost, in every chapter and tab | 81 | 80 (one had died in 112; the log begins in 113) |
| named in stone | 39 | 36 (that one, and two dwarves with two stones each) |

- A death from before the log is marked `before_log` where logs are read, and
  the losses, the deaths table, the map and the cemetery all leave it out. Its
  stone reads "died before this log began".
- A stone took its season from the report of the death, not the death. Reported
  in a later year, it now gives the year alone.

### Refuses to say

- Which of two dwarves with one name is meant: no link. The same goes for a
  sock that carries a dwarf's name.
- Where the works are kept. The log does not know, and the card says so.

### Not done

- Links are made from names in the text, so a dwarf with neither a life nor a
  stone has none.

---

## Logger 18 — phases 36b, 39 and 40 (BUILT and PLAYED BY SCRIPT 2026-12-22)

Three phases in one Lua change, so that one playtest answers for all of them.

**Question it answers:** which save did this come from, who was left behind,
and what broke when the game updated?

**What the log will hold.** One file per sitting,
`session_Dangledmines_425_20261222-140312_b71e.jsonl`. INVENTED values:

```
{"event_type": "session_started", "payload": {"fort_uid": "9f3c...", "session_id": "b71e...", "parent_session": "04aa...", "wall_time": 1797953162, "df_version": "v0.53.15 win64 STEAM", "dfhack_version": "53.15-r2", "logger_version": 18, ...}}
{"event_type": "logger_check", "payload": {"working": ["arrival", "death", ...], "untested": ["artifact"], "broken": []}}
{"event_type": "citizen_life", "payload": {"unit_id": 42, "hist_figure_id": 9001, "name": "Urist ...", "family": [{"type": "SPOUSE", "hf": 9002, "name": "Kol ..."}], "bonds": [{"hf": 9003, "name": "...", "love": 62}], "dreams": [{"type": "CRAFT_A_MASTERWORK", "accomplished": false}], "memories": [{"kind": "longterm", "emotion": "GRIEF", "thought": "WitnessDeath", "subthought": 7, "year": 114, "tick": 900}]}}
{"event_type": "unit_death", "payload": {"unit_id": 42, "x": 88, "y": 144, "z": 23, "last_attacker_unit_id": 77, "weapon": {"type": "WEAPON", "name": "iron spear", "material": "iron"}, ...}}
{"event_type": "death_record", "payload": {"victim_hf": 9001, "slayer_hf": 9100, "slayer_name": "...", "slayer_race_name": "goblin", "cause": "STRUCK_DOWN", "weapon": {...}}}
{"event_type": "fort_wealth", "payload": {"total": 412000, "weapons": 31000, ...}}
{"event_type": "writing", "payload": {"written_content_id": 5, "title": "...", "form": "Poem", "author_hf": 9001, "author_name": "..."}}
{"event_type": "capture_failed", "payload": {"capture": "weapon", "error": "..."}}
```

`parent_session` is read out of the save, so each load names the sitting it
goes on from. The date it starts at says where that sitting was cut: anything
later in it was never saved. No line counter is needed, because game time only
runs forward within a sitting.

**What the console will say:** `all 14 captures work`, or
`OFF until fixed: weapon (Cannot read field ...)`.

**What the reader will see:** the right history when a fort has several saves.
Nothing new in the notes yet. Kin, dreams, memories, weapons, wealth and books
are captured and loaded, and are told once a real log shows what DF writes.

**Refuses to say:** which of two old overlapping files is the true one; that a
book was written in the fort if it was there when the sitting began.

**Unverifiable until playtest:** that the record follows the save through an
autosave, a save-as and a reload; every field under `citizen_life`, `weapon`,
`death_record`, `fort_wealth` and `writing`.

### What shipped

- **One file per sitting**, started by `SC_MAP_LOADED` in fortress mode only.
  The save is signed through `dfhack.persistent.saveSiteData`, which DFHack
  writes in the same moment the game saves.
- `analysis/lineage.py` walks from the last sitting played back through its
  parents. A parent is cut at the date its child began. Old logs join the one
  signed fort with their name, world and id, and are cut the same way.
- `safely()` around every capture; a self-check at load.
- `fortress_logger_lives.lua`: stateless, nine readers.
- `analysis/logfiles.py`: every reader opens `.jsonl` and `.jsonl.gz`.
  `tools/compress_logs.py` makes the second from the first.
- `analysis/check_dfhack.py`: 283 game names in use, all still there in
  DFHack 53.18-r1.
- **The Lua now runs in the tests**, in DFHack's own `lua53.dll` against a
  small fake game (`tests/luahost.py`).

### On the real logs

Same 97,234 and 32 events as before, since no file is signed yet. A compressed
copy of `logs/raw` loads identically: 28.6 MB became 1.8 MB.

### What building it changed

- The parent is cut by **date**, not by a line or byte counter as planned.
  Game time only runs forward in one sitting, so the child's first date says
  the same thing with nothing to keep in step.
- `onMapLoad.init` runs the script right after the load event reaches it, so
  a plain handler would have opened two files. The handler waits one frame
  and gives way.
- A sitting shorter than a game day cannot become the fort's history. Looking
  into an old save would otherwise have hidden everything after it.
- A side-branch rule in `lineage.py` was deleted: breaking it on purpose
  turned no test red, because the date rule already covers it.

### Rejected

- **`tools/compress_logs.py` inside `analysis/`.** `test_never_writes.py`
  refuses any way to write a log in the app's packages, and it is right.
- **Compressing without being asked.** It replaces the only copy of a fort.
- **Short-term memories and daily moods.** Dozens per dwarf per day.

### Not done

- Nothing new is told to the reader.
- `check_dfhack` compares names. A field that keeps its name and changes its
  meaning passes.

### The scripted playtest, same day — two bugs the fake game could not show

The real game was driven through `dfhack-run`, in a copy of the install, on a
copy of the last autosave of Dangledmines. `VERIFY.md` lists what passed.

- **Nobody's life was written as they died.** The logger asked whether the dead
  were citizens, and DF strikes them off before it reports the death. The
  events reference already said so. The logger now remembers who was one, and
  `unit_death` carries `was_citizen`.
- **People out of the world's history had stale jobs**: a stonecutter of years'
  standing came out as "Peasant". Relatives, friends and slayers are now named
  without a profession.

The fake game now behaves like the real one in both, and three tests failed
until the logger was fixed.

Measured: a full round of lives for 60 dwarves is about 200 KB, once per
sitting. `tools/playtest.py` repeats the whole thing in one command.

Two old playtest checks were crying wolf, on Lorenzo's last log as well: a
llama that starved counted as "livestock killed on purpose", and two deaths
without a wound counted as proof that wounds never vary. Both now SKIP.

## Phase 41 — Who they were to each other

**Question it answers:** who did a death leave behind?

### What shipped

- `analysis/kin.py` works out the ties from `citizen_life`; the notes, the
  Cemetery tab and the Engraving take them from there. Words are `bard/notes.py`'s.
- A season with deaths says who among the dead, and who they left, were married,
  parent and child, siblings or friends. A life has its closest ties as its first
  line. A stone has them under what is carved.
- Old seasons gain: a parent read in 119 names a child killed in 113. Deaths from
  before the ids are joined through the memorial slab, which knows both.
- The weapon is told for one or two deaths, for a life, or when one hand killed
  several with one weapon.
- The world's record of a death wins over the body's, so a killer that left
  alive is named. This lives in `analysis/losses.py`, so Nemesis agrees with the
  notes. A killer known only from that record has a negative id.

### Where the real log corrected the agreed sample

- **Goden Ingishalåth is not told as Nomal's child.** The sample had it, but Goden
  has no slab and no figure id, so only the name matches. "Never by name" stands.
- "At most three ties a fight" contradicted a sample with five. It is three
  sentences, and three names in each; past three widowed they are counted.
- Somebody whose page stands below is not in the "was married to" sentence too.
- In a massacre most dead are not named, so a first name alone ("Inod was a
  child of ...") came from nowhere. It is the full name unless the lead gave it.
- DF gives a unit id out again after a reload. By id alone a dead miner took over
  a cook's marriage; the name has to agree as well.

### Refuses to say

Grief, or cause. "Outlived" unless the log saw them afterwards. Kin the log never
met. For a dwarf no logger 18 sitting has read: nothing, not "no family".

### Not checked

What the game calls a bond of 50 out of 100. "Friends" is this project's word.

## Phase 42 — A dwarf's page

**Question it answers:** who was this dwarf, before and besides the deaths?

### What shipped

- A page in the Engraving opens on the dwarf's family, their dream, and up to
  three things that changed them; the dated lines follow. On the playtest joined
  to the real logs there are 64 pages, where there were 21.
- `analysis/people.py` has the facts, `bard/people.py` the words. Every trait and
  value DF has is worded there, and the memories that matter.
- This is the one place where cause is told, because DF stores a memory and the
  trait it changed, before and after, as one record.
- A dwarf the notes tell nothing of gets a page for family in the fort or a change
  worth telling. A friend or a dream alone does not earn one.
- A stone standing in the fort now counts as having met somebody, so "Widowed of
  Tun Erallål", dead since 100, can be said. Phase 41's lines gain by it.

### Where real pages corrected the agreed sample

- "Saw the dead decay" was wrong. DF's name for that memory is
  BODY_OF_RELATION_ROTTED: it is "endured the decay of somebody close".
- A value starting at 0 was read as missing (`_present(0)` is False), and a third
  of the changes vanished without a word. Kûbuk's jailing was one.
- Parents were said to dream of raising a family: DF can leave that dream open for
  somebody with children. The page does not repeat it.
- A child reported dead in 114 had died in 113, as the notes say. Late deaths are
  dated by their year alone.
- Names are raised in every part, "Nomal Åblelokun", in the notes too.

### Refuses to say

When a dream came true, unless two readings differ. Whose body they saw. That a
dream failed. Any trait without words, rather than its DF name.

## Phase 43 (and 32) — Wealth

**Question it answers:** is the fort getting richer, or only bigger?

### What shipped

- **The Engraving's wealth scene**, drawn in phase 34b and never once seen: it read
  a field named `value`, and the logger writes `total`. Its own test used the
  invented name, so it passed.
- **A Wealth chart** in the terminal and the Engraving: "The fort is worth 1,200,868
  in all, 21,834 for each dwarf." Total and seven parts to tick, `t` for each
  dwarf's share. The parts add up to the total in every playtest reading.
- **The tab is hidden** until the log holds 7 days of it (`MIN_WEALTH_DAYS`).
  Logs from before logger 18 never show it.

### Where the real figures changed the plan

- The parts are a quarter of the total or less, so the axis fits what is ticked
  (`ChartData.refit`). Every other chart keeps its axis still.
- Its days count from the first reading, not the log's start: a week of wealth
  after six years was one column wide.
- One reading a day is 336 a year. A line keeps 400 points, the scene 60 columns,
  and the richest day is always one of them.
- The Engraving's axis cut "1,500,000" to "500,000". Its margin now fits the label.

### Refuses to say

Why the fort got richer. A share for a day with no head count. A total of 0,
which is DF not having counted yet. What was traded is not counted as held.

**Not built:** books. None has been written in any log, so there is no real line
to copy. See `plan.md`.

## Phase 31 — Moods

**Question it answers:** who is getting better, and who is breaking?

### What shipped

- A Moods tab in the terminal and the Engraving: how many were in each of DF's
  seven moods at the first daily count and the last, then everybody by name, the
  furthest moved first and the rest from the most miserable up.
- "The totals barely move. Underneath them, 15 dwarves changed mood: 10 for the
  better, 5 for the worse." The first half is said only when a tenth of the fort
  or fewer would have to move to turn one count into the other.
- Choosing a dwarf lights their line among everybody's, over what the log holds
  of them: tantrums, stress, strange moods, and the deaths of those close to them.
- Facts in `analysis/moods.py`, words in `bard/moods.py`. The real log gave the
  agreed sample's figures exactly.

### Decided on the way

- Everybody is listed, not only who moved. The five who have been Miserable all
  along are who the question is about.
- A stress warning can come 13 times. A thing that repeats is one line with a
  count, dated from its first time to its last.
- A line needs a week of counts (`MIN_DAYS`), like wealth.
- DF hands a dead dwarf's id on, so a person here is an id and how many had died
  under it. Two of one name are told nothing: the announcements give no id.
- No `m` for the map: a mood has no place.

### Refuses to say

Why a mood changed. The raw stress, which DF counts upward for worse. Anything
before the first census. A name for somebody the log never named.

## Phase 44 — The fort in its own rock (BUILT 2026-12-22)

**Question it answers:** what does this fort really look like, and what
happened in each part of it?

Replaces the picture in **The world** (phase 35, `#world`). The sample is a
working page on the real Dangledmines, open it in a browser:
`logs/bard/Dangledmines_cutaway_prototype.html` (not in git; its sources are in
`logs/bard/_prototype/`).

### Audit of the world as it is

Seen at 1600 x 900 on the real fort, every station.

| | Finding | Evidence |
|---|---|---|
| 1 | **Zooming enlarges the letters, not the detail.** This is the smudge | One letter covers about 1 unit of rock in the Overview (1.0) and at the main stations (0.9 to 1.1), but is 13.9 px wide instead of 5.9. The eye blends small letters into tone; it cannot blend these |
| 2 | **The letters mean nothing.** `@ # % *` are brightness plus random grain, so a throne, a grave and a cliff are the same texture | `paint()`, the `RAMP` line |
| 3 | **The close-up loses the whole.** The Overview works because the outline of the mountain is always in sight | stations frame one hall, cropped on all sides |
| 4 | **It draws a fort that is not this one** | see the next table |
| 5 | The names do not tell stations apart: two "living halls", two "killing grounds", a rail of bare numbers, and "worst" and "works" stand in the same hall as their neighbour | 10 stations, 7 places |
| 6 | It looks explorable and is not: no turning, no zoom, no hover, one step per 0.9 s of wheel | `World` handlers |
| 7 | Text over texture: the hint and the elevation sit on the rock with no ground of their own | top of every station |
| 8 | A sharp picture takes 160 to 400 ms, so motion has to be coarse | phase 35's own figures |

| The page draws | The save holds |
|---|---|
| a snowy peak | **a volcano**: a pipe of magma about 37 x 41 tiles from the top of the map to the magma sea |
| crypts cut in the rock at 17 to 14 | a graveyard: 53 of 57 graves are under open sky |
| a killing ground with a heap of skulls at -106 | a second settlement in the caverns: 238 buildings on that one level, bedrooms included |

### What the reader will see

- **The whole fort**: the real block of land, sawn through the volcano, trees on
  top, strata in the stone's own colours, every death, grave and creature where
  it happened. True to scale, nothing folded.
- Since 2026-12-22, at Lorenzo's asking, the whole fort is shown **uncut**, and
  *Cut open* (`x`) is a switch: seeing all of it comes first.
- **A hall**: everything above it lifted off, seen from above at a slant, as DF
  shows a level but with depth. Walls are outlined; what was never dug or seen
  is plain dark rock.
- **A letter is always a thing, never a shade**: `Θ` a bed, `æ` a chest, `π` a
  cabinet, `Ω` a statue, `╫` a door, `$` the depot. Light and colour do the
  shading.
- **The ruler** on the right is the fort's real depth: rock colours, daily life
  per level, the stations at their true height. Drag it to cut anywhere.
- Wheel or ↑ ↓ the next hall, `[` `]` one level (as on the Map), drag turns,
  ctrl + wheel zooms, hover says what a tile is, double-click goes there.

Cards, as rendered:

```
Where they live, elevation 13 to 10        One level
the living halls                           Elevation −32
55% of daily life                          1 dwarf died
1 grave                                    Cut through gabbro.
5 creatures met
```

### What it needs from DFHack

Checked 2026-12-22 on a copy of the `region4` save through `tools/playtest.py`.
Sources: Lua API "Maps module" (`getSize`, `getBlock`), `tiletype.attrs` as DFHack's
own scripts read it, `tile-material.lua` (`GetLayerMat`), `world.buildings.all`.

- One scan of 192 x 192 x 186 tiles: shape, material, water, magma, explored or
  not; buildings by kind; the stone of each layer. **156 KB** compressed; the
  whole page is 291 KB.
- It lines up with the log: all 69 placed dwarf deaths fall on explored tiles.
- **It froze the game for 25 s in one go**, so the logger spreads it, a few
  blocks a frame. Measured over three scans: 4.0 ms a frame, 22 at
  worst, 8 to 16 s of reading in all.
- One file per **sitting** beside the log, replaced each season and at each load.
  Not one per fort, as first planned: play that was never saved would then have
  overwritten the true map. The cost is about 1.1 MB a sitting.

The file on the real Dangledmines, cut short here (`docs/events.md` explains it):

```
{"ground":1,"region_z":-29,"x":192,"y":192,"z":186}
{"runs":"32*3 116 32*16 116*3 32*5 ...","z":142}
{"buildings":[["Bed",107,99,107,99,142], ...],"done":true,"kinds":{"215":["WALL","STONE","NORMAL"], ...},"stones":[[6,"gabbro",128,128,128], ...]}
```

### Refuses to say

- What the fort looked like in an earlier year. One scan is one day.
- What lies in unexplored rock. The scan drops it, so the page cannot spoil it.
- That the light is real. Torchlight is invented, laid around buildings.

### What 44b shows

**With a scan**, the page holds the real rock under `D.rock`, waiting for 44c.
What it says of Dangledmines, one line per thing 44c will draw:

```
192 x 192 x 186 tiles, raw level 29 is elevation -100
one byte a tile: 0 air, 1 unexplored, 2 stone, 5 soil, 40 water, 41 magma, 50 and up a building
strata: 142 -> gabbro #808080 ...   null where nobody has seen the level
```

**Which map**: the newest one that is part of the fort's true history. The file
says when it was taken; if that moment was never saved, an older sitting's map is
used, and if none is left there is no rock.

**Without a scan, and until 44c for everyone**, The world stops zooming: the
Overview's whole mountain, at the size where it reads, and a light that slides
from hall to hall while the card beside it changes. Finding 1 and 3 of the audit
end here, for every fort.

**Old maps** are kept and compressed with their logs (1.1 MB becomes 0.2). One a
sitting is also the only record of how the fort grew.

### What 44c shows

Asked for by Lorenzo on 2026-12-22 with 44c: move about it as in Blender.

| Hand | Does | In Blender |
|---|---|---|
| middle drag, or left drag | turn about the middle of the view | the same (left is ours, for a laptop) |
| shift + either, or right drag | **pan** | shift + middle |
| wheel, ctrl + drag | zoom, toward the pointer | the same |
| shift + wheel | pan up and down | the same |
| `1` `3` `7`, number pad or row | saw it from the front, from the side, lift the roof off, **through what you are looking at** | front, right, top |
| `4` `6` `8` `2`, `+` `-` | turn by 15 degrees, zoom | the same |
| `.` or `0` | back to this hall | frame selected |
| Home | the whole fort | frame all |
| the ball in the corner | drag turns, a letter is `1` `3` `7`; under it, pan and zoom to drag | the navigation gizmo |
| ↑ ↓, the names on the right | next hall | |
| `[` `]`, alt + wheel, the ruler | one level | |
| one finger, two fingers | turn, pan and zoom | |

What is grabbed follows the hand: drag right and the near side goes right. (The
prototype had this backwards.) The view cannot be panned off the fort.

The line at the foot: `drag to turn · shift + drag to pan · wheel to zoom · 1 3 7 to saw · ↑ ↓ halls · [ ] levels`

Stations: the whole fort, then each hall once. The works and the worst crisis no
longer stand as stops of their own in their neighbour's place; their lines and
their door go on that hall's card:

```
Where they live, elevation 13 to 10
the living halls
56% of daily life
1 grave
4 creatures met
Step inside: The Map, at these levels →
33 works of art
7 of them made here.
Step inside: The Museum →
```

Falls back to 44b's mountain with no scan, no WebGL 2, or a map too large for it
(over 48 million tiles, or 255 levels).

### What 44d shows

A hall is named for what the scan holds where it happened. Dangledmines:

```
before                               after
17 to 14, the crypts                 17 to 14, the graveyard
13 to 10, the living halls           13 to 10, the living halls
-31 to -32, the killing ground   \
-65, the killing ground           >  -31 to -83, the long stair
-82 to -83, the killing ground   /
(left out, seventh by weight)        -105 to -106, the cavern town
-107, the killing ground             -107, the cavern floor
(left out)                           -111 to -112, the cavern wilds
```

The three were one place: a stair of over a hundred levels, on which olm men
killed five dwarves in summer 117. Told as one hall, it leaves room for the town.

| Kind | Named | When true of the most of its places, and at least half |
|---|---|---|
| deaths | the long stair | on or beside a stair 10 levels deep or more; halls on one stair are one hall |
| graves | the graveyard, else the crypts | nothing over it but sky, leaves and trunks |
| life | the surface town, the cavern town, else the living halls | its buildings stand under the sky, or in a cavern |
| deaths | the magma's edge, the open field, the cavern floor, else the killing ground | magma within 3 tiles; under the sky; cavern growth within 12 |
| creatures | the wilds, the cavern wilds, else the lair | the same |

One line more where people live, counted on the day of the scan:
`53 beds, 27 workshops, 101 statues`. On the stair: `a stair of N levels`.
A level with beds belongs to those who sleep there, even where more creatures than
daily life were seen: elevation -106 of Dangledmines has 24 beds and 16 creatures.
A fort with no scan keeps the names it has: the log alone cannot tell.

### Built in this order, a review after each

1. **44a, Lua** (built): the scan, spread out; `VERIFY.md`, `verify_playtest`, the fake game.
2. **44b, Python** (built): read it, hand it to the Engraving. A fort with no scan keeps
   the Overview's mountain, whole and at the size where it reads.
3. **44c, the page** (built): the view above. Every ending stays: Step inside, Esc, `w`.
4. **44d** (built): names from what is really there. Whether the Map stays is
   Phase 45, below.

### Not checked yet

Another fort, one with no volcano, an embark of another size, a weak graphics
chip (measured only on an RTX 3050 Ti: 2 to 10 ms a picture at 1600 x 900), a
real phone (a phone's size and two fingers were tried in Chrome), any browser but
Chrome. With no WebGL 2 it falls back as it should. In the whole view, signs are
drawn on the face of the cut, whatever lies between.

### References, for what each one teaches

| Reference | Take | Leave |
|---|---|---|
| [BlueMap](https://bluecolored.de/bluemap/) (seen) | a block world in a browser that you simply grab; signs laid over it | its size: it streams gigabytes from a server |
| [Tube in 3D, Bruno Imbrizi](https://brunoimbrizi.com/experiments/#/07) (seen) | true depth as the subject; what is not chosen goes grey | no ground, so no sense of place |
| [The Deep Sea](https://neal.fun/deep-sea/) (read about, blocked to us) | depth as the story, a counter, something at every stop | a flat page |
| [swissgeol viewer](https://viewer.swissgeol.ch/) (only its first screen seen) | strata, cuts through real geology | a tool for experts, panels everywhere |
| [ASCII characters are not pixels](https://alexharri.com/blog/ascii-rendering) (seen) | why finding 2 happens; the cure if the Cemetery and Bestiary ever need it | shape-matched letters here: they would still be shade |
| [Exploded views of buildings](https://cacm.acm.org/?p=3164) (read about) | lift the storeys apart, axonometric | 100 empty levels do not explode well |
| [Vox Uristi](https://plule.github.io/vox-uristi/) (seen), [Armok Vision](https://github.com/RosaryMala/armok-vision), [Stonesense](https://github.com/DFHack/stonesense) | proof DFHack gives enough for a faithful fort | separate programs, no history in them |

### Considered and left out

- **Sharper ASCII** (more, smaller letters): slower still, and still an invented fort.
- **Stonesense's sprites**: its artists' work, not ours to ship in a page.
- **three.js**: a library inside an offline page, for what about 100 lines of
  shader do.

## Phase 45 — The Map gives way to the rock (BUILT 2026-12-22)

Lorenzo: "map seems a bit redundant now that we have the fort recreation". Compared
first, the Map alone still had time (season slider, Play, "only these seasons"), the
blows and training, the other deaths, and was where every "Find on the map" led.

```
[ ] Cut open  [x] X Deaths  [x] ∩ Graves  [x] & Creatures  [ ] • Other deaths  [ ] * Blows  [ ] + Training
Play  ──────●──────────  up to summer 117
```

- All of that moved to the rock. The seasons are the same two numbers the Map uses
  (`since`, `until`), said by one function (`spell`).
- One way to a place: `locate()` takes seasons, a tile or levels, and sends the
  reader to the rock or the Map. A scanned fort's menu has no Map, and `m` and `#map`
  open the fort.
- **Kept**: the Map, for a fort never scanned, and for a browser that turns out not
  to draw the rock: it returns to the menu and still opens where it was asked to.
- **Lost on purpose**: the table of levels (the ruler and a card for each level say
  it) and the slow turning by itself.
- **Refused**: the rock changing with the slider. The scan is one day.
- Blows were to be `▒`, as on the Map. Over real rock it was a brown slab that hid
  the hall under it, so it is `*`.

**The bug that came with the report**: step inside a chapter, come back, and the fort
was black. Coming back moves the camera in no time, and the move divided by its
length: 0 / 0, every number NaN, nothing in the console. Also fixed: leaving while
the rock was being raised and coming back raised it twice.

## Phase 46 — Four things the Bard said that were not so (SHIPPED 2026-12-23)

**Question it answers:** does every page say what the log says? Found by playing
Shimmerworks (see GOTCHAS.md, "A new fort can be founded by script").

**What the reader will see**, on that fort:

```
Causes of death   7 hunger · 4 butchered · 2 struck down · 1 bleed · 1 thirst
Map               15 of 15 deaths placed.
Cemetery          3 dwarves have died here, and none of them is named in stone.

Autumn 9            the deaths of Zuglar Kabïngiz and Momuz Ilraldodók
  Zuglar Kabïngiz, a blacksmith, went berserk and was struck down by the
  dwarf Athel Paintdied with a steel short sword.

Winter 9                               the death of Ònul Gusgashrigòth
  Ònul Gusgashrigòth, a bowyer, went stark raving mad and died of dehydration.
  Also this season: ... Stukos Urvadotam and Ast Thîkutraz married.
```

A season holding only a madness is "Ònul Gusgashrigòth gone mad"; only a wedding,
"a wedding"; never "a quiet season".

**Causes.** `schema._injured` counted DF's `missing` flag, which is on every part of
every corpse, so butchery read as wounds or starvation. On Dangledmines: butchered 2
to 27, starvation 6 to 0, wounds 464 to 445. `places.py` predated logger 18's x/y/z on
a death. `build_cemetery` returned zeros when no slab stood. `seasons._SAID` never read
`citizen_lost_to_stress`, `tantrum` (DF's BERSERK_CITIZEN) or `marriage`; the words it
now matches are the ones in the game's program file.

**Refuses to say:** that the madness caused the death. Both are told, in order.

## Phase 47 — One horror is not eight, and the smaller QA findings (SHIPPED 2026-12-23)

**Question it answers:** how many of a nameless creature were there really?
Lorenzo: "the fiend of fire or the boiling phantom ... I think it is the same
creature exiting and re-entering".

Measured: in one group they are different creatures. Shimmerworks' five phantoms
have five birth dates and came within half a day, four in the same tick on four tiles.
A creature that comes back under its own id was already counted once. But groups weeks
apart were added up: Dangledmines' "8 scorching fiends" are 3, then 5 twenty-five days
later, and nothing in the log says whether any of the 5 are the 3.

**What the reader will see:**

```
◇ 5 boiling phantoms, together in summer 9
◇ Scorching fiends: 3, then 5, all in autumn 113
  The log cannot say whether any of them had been here before.
```

In the Engraving, "5 together" and "at most 5 together" where it said "5 seen", "8 seen".

**The smaller findings:**

```
Victims      Dwarves and dogs died here more than anything else: 3 of each.
Founding     Summer 9    the founding    Seven dwarves founded the fort.
Biome        A temperate conifer forest (100%).
Roster       blacksmith hit by silver bolts (4)
Years        One artifact made, in year 10. / at most 26, in year 9. / Year 9 in this log.
Museum       dated by its newest work, not by its newest engraving
The rock     "x cuts it open" only where x does; "The rock as scanned in spring 10"
Menu         no Map for a scanned fort, as docs/bard.md says
```

**Refuses to say:** that a later group is the same creatures, or that it is not. A
year is "year 9" only below 100; "in 114" already reads as one.

**Left as it was:** founders still have no arrival, so survival leaves them out.

**Added after review:** a level takes three dwarves' deaths to be "the killing
ground"; below that it is "the scene of a death", or "of two deaths".

## Carried in plan.md until 2026-12-23, not phase-bound

- Suggest `/session-report` after each major change lands (CLAUDE.md rule).
- **Next playtest: run `python -m analysis.verify_playtest`.** `VERIFY.md`
  says what to do in-game to exercise each claim; the script grades the
  resulting log. Phases 7, 8, 9 and 18 have now all executed on a real fort.
- **ANSWERED 2026-08-14 — `marked_for_slaughter` survives to death.** This
  was the project's one genuinely uncertain claim, carried here for months:
  if the flag were cleared before the animal died, butchery detection would
  have to move to `was_killed`. It is not cleared. Measured over one fort's
  entire 127-death history (109 carrying the field):

  | | deaths | marked at death |
  |---|---|---|
  | fort livestock (`civ_id != -1`) | 39 | **29** |
  | wildlife (`civ_id == -1`) | 70 | **0** |

  `classify_death` stays on the flag. The 0-of-70 is the control and it is
  what exposed the check that was grading this: it counted any unmarked
  animal death as a failure, so a single wild boar — never eligible for the
  flag — reported a broken build. Fixed to weigh only fort livestock killed
  on purpose, with `tests/test_slaughter_flag.py` (8 tests, 5 of which fail
  against the old logic; one passes against both, on purpose, to prove the
  check kept its teeth rather than being silenced).

  The general lesson is recorded in CLAUDE.md: the question a check asks has
  to be the question you care about, and "no evidence" must not be able to
  render as "evidence of failure".
- Keep README in sync as event types/payloads change.
- **Phase 20 (live follow) shipped 2026-08-16. Five of six checks pass; one
  is outstanding.** It is the first claim in this project that no script can
  grade — it is about the Bard keeping up with a DF that is still running,
  and nothing in the log records whether it did — so it was watched beside a
  running fort instead, frame rate included. **Then it crashed on a click
  into the sittings list.** The cause is fixed (deferred `ListView.clear()`
  leaving detached rows in Textual's spatial map, the same hazard as the
  chart panels) but it was never reproducible on demand — 4 harness attempts
  failed — and **has not recurred in a play session since (2026-08-16)**.
  That is weak evidence, not a clean bill: the original was a single
  occurrence, so the base rate is unknown. Carried here rather than closed.
  `VERIFY.md` → "Phase 20" holds the full dossier — traceback signature,
  what was already tried, and the containment steps in order — so this can
  be picked up cold if it resurges. The spec and measurements are in
  `IMPLEMENTED.md`.
- **FIXED 2026-09-24 — a nested `TabbedContent` could revert an explicit
  sub-tab selection.** Click "State of the fort" then The Cemetery fast
  enough and it used to snap back to Overview. Root cause was not the
  original hypothesis (lazy default-activation racing the mount) but a
  stale `TabPane.Focused` echo from the app's own earlier `.focus()` call,
  confirmed by instrumenting Textual's reactive watchers and forcing a
  repro. Fixed with `SettledTabbedContent` in `bard/app.py`, which drops
  that echo for the two nested strips since the app's own focus-forwarding
  already owns the relationship. Verified 60/60 clean on the instrumented
  repro (vs. the ~1-in-8–15 baseline) and 10/10 on the real test,
  uninstrumented; full suite 599/599. GOTCHAS has the full mechanism,
  including the two ways a half-fix still failed (`event.stop()` alone
  doesn't disable a same-named base-class handler; dropping `event.stop()`
  crashed the outer `#panes` tab strip instead of fixing anything) before
  landing the version that closes it.

## Phase G — App tests that hold on a busy machine (BUILT 2026-12-23)

First of the seven phases (G, A to F) from the audit of 2026-12-23.

**Question it answers:** does a red app test mean a broken app, or a busy machine?

**What was measured.** The first load in a process also imports `lifelines`,
4.8 s of CPU, inside `settle()`'s 15 s. Beside 16 busy processes first loads
took 17 to 63 s and all of them finished. With the import paid for beforehand
the longest was 3.8 s.

**What the reader will see** when a load never finishes:

| What is stuck | Said by | After |
|---|---|---|
| the charts never mount | `AssertionError: the fort never finished loading` | 30 s |
| the reader thread never returns | `Timeout (0:01:40)!` and where each thread was | 100 s |

Both block the turn. The second used to run out the hook's 180 s, which lets
the turn end.

**Refuses to say:** that the hook always finishes. On a machine with no CPU to
spare the suite can still pass 180 s, and a hang that starts in the last 100 s
of it is not caught.

## Phase A — An Engraving you can find (BUILT 2026-12-23)

**Question it answers:** how does somebody who has never read the docs learn
that the fort can be a web page, and get one?

**What the reader will see, on the command line.** Times are from a prototype.

```
> python -m bard --engraving
Reading Dangledmines (years 113-119)…
The Engraving of Dangledmines: 23 seasons, 57 graves, 33 works, 25 beasts.
Saved to C:\...\logs\bard\Dangledmines_engraving.html
Opening it in your browser.
```

About 12 s for Dangledmines (97,234 events, a page of 731 KB), 6 s for
Shimmerworks. A fort with none of something leaves it out:

```
The Engraving of Shimmerworks — The Legendary Realm: 4 seasons, 2 works, 2 beasts.
```

`--out FILE` saves it there instead and opens nothing, for sharing or scripts:

```
> python -m bard --engraving --out dangledmines.html
Reading Dangledmines (years 113-119)…
The Engraving of Dangledmines: 23 seasons, 57 graves, 33 works, 25 beasts.
Saved to C:\...\dangledmines.html
```

When something is wrong (exit code 1 for a log with nothing in it, 2 for a
mistyped command):

```
No events found in Alpha.
bard: error: --out needs a name ending in .html, not dangledmines.txt
bard: error: --out only goes with --engraving
```

And if no browser answers, the last line is "Open that file in your browser."

`--help` says: `--engraving   write the whole fort as one web page, and open it`

**What the reader will see, in the app.** A box under the seasons, on the tab
the app opens on. Clicking it does what `o` does. At 80x24:

```
││ summer 9       │     ╭─────────╮
││ autumn 9       │    ╭╯ ─────── ╰╮    The Bard sings of spring 10
││ winter 9       │    │  ──────   │    ===========================
││ spring 10      │    ╰╮ ─────   ╭╯    the making of Otin Zes
││                │     ╰─────────╯
││                │
│╰────────────────╯
│╭─ o ────────────╮
││ The Engraving  │
││ this fort as   │
││ a web page     │
│╰────────────────╯
╰──────────────────────────────────────────────────────────────────────────────╯
 ○ IDLE  nothing written since 00:03 · 1,299 events
o Engraving f Live l Forts d Detail u Unremembered c Copy p Prompt s Save q Quit
```

`o` moves from eighth to first in the footer; every other key keeps its order.

**Decisions**
- The page from the command and the page from `o` are the same bytes. The
  prototype's already was. What a fort's page needs is gathered in one function
  that both call, and a test compares the two.
- Same file as `o` writes, replaced each time. `--unremembered` works as it does
  there and keeps its own file.
- `--engraving` takes no file name of its own: `--engraving LOG` would read the
  log as the name of the page.
- Not a new tab: the app has nothing to show in one but a button.

**Refuses to do:** open a browser when `--out` is given; touch a log.

**Left to phase D:** where `logs/bard` is once the Bard is installed and not a
checkout.

## Phase B — One AI prompt, made of the liner notes (BUILT 2026-12-23)

**Question it answers:** what do I paste into an AI to get a song of my fort?

**Today.** `--text --prompt` wraps the event list ("The militia drilled — 474
blows traded in training", three times over in spring 119) while the app's `p`
and `s` wrap the liner notes. Neither names the fort, neither can tell the whole
of it, and both ask for engraved scenes, which the notes never mention.

**On the command line:**

```
python -m bard --prompt                          the latest season
python -m bard --prompt --season "autumn 113"    that one
python -m bard --prompt --whole-fort             every season
```

Only the prompt is printed. (Not for `| clip` on Windows, as first proposed: stock
PowerShell spoils the accents in dwarven names. `p` and `P` copy them whole.)
`--text --prompt`, the old spelling, prints the same as `--prompt`. A season the
fort does not have, or a flag that goes with nothing, exits 2:

```
bard: error: no summer 120 in Dangledmines, which runs from autumn 113 to spring 119
bard: error: --season and --whole-fort only go with --prompt
```

**The prompt for one season** (spring 119):

```
You are a dwarven bard performing in the great hall of Dangledmines. Below is a
factual account of one season there, spring 119, taken from the fortress records.

Compose a song about it. Guidance:

- Stay faithful to the events. Do not invent deaths, artifacts or victories that
  are not in the record. You may invent detail, mood and imagery around what is
  there.
- Where the account says the log does not know something, leave it unknown. An
  unexplained death can be sung as one.
- Dwarves value craftsmanship, stone, industry, ancestry and grim endurance.
  Death is treated as fact rather than tragedy; a well-made object is worth as
  much praise as a battle won.
- Give weight to what is rare. What follows "Also this season" is background:
  use what serves the song and leave the rest.
- A dwarf's name with dated lines under it is that dwarf's whole life here, from
  before this season and after it. Sing this season; the rest is who they were
  and what became of them.
- Lines marked ✎ were written by the fortress's own overseer, by hand, at the
  moment they happened. Treat them as the song's spine.
- Any length and form you like, but favour something that sounds spoken aloud
  over something that reads as a poem on a page.

Here is the account:

---
Spring 119 — the death of Sazir Cattenorshar

Sazir Cattenorshar, a miner, bled to death.

Also this season: Zas Kirmörul, the chief medical dwarf, threw a tantrum. [...]
---
```

A guideline about something the account does not hold is left out: the one on ✎
with no such line, the one on dated lives with no life. Spring 119 has neither,
so its prompt has neither; both are shown here to be read.

**The prompt for the whole fort** differs in two places:

```
You are a dwarven bard performing in the great hall of Dangledmines. Below is a
factual account of its history, autumn 113 to spring 119, season by season, taken
from the fortress records.

Compose one song about all of it. Guidance:

- Do not go season by season. Choose the few events and the few dwarves the
  fortress would remember, and let the quiet years pass in a line.
[...]
- A dwarf's name with dated lines under it is that dwarf's whole life here. It
  stands under one season and is not repeated.
```

About 2,350 words of account for Dangledmines' 23 seasons, so nothing is cut.

**In the app.** `p` copies the season on screen, as now, and says there is more:

```
Copied the prompt for spring 119. Paste it into any AI. P copies the whole fort's.
Copied the prompt for all of Dangledmines, 23 seasons. Paste it into any AI.
```

`P` (shift) is not in the footer, which is already 80 columns wide. `s` saves
the season's notes and prompt as now, and the fort's prompt as a third file,
`<fort>_whole-fort_bard_prompt.txt`.

**What happens to plain `--text`: kept as it is (agreed 2026-12-23).** It is the
command-line form of the app's `d`: every event, for checking the notes against.
Its help changes from "print the curated log" to "print every event of the latest
sitting; for the story, use --notes". The snapshot does not move. With `d` on, `p`
still wraps the event list on screen, since that is what was asked for.

The alternative is to retire it and send people to `--notes`. That would lose the
only way to read every event without the app, and the snapshot test would guard
output no command prints.

**Refuses to do:** call an AI, hold a key, or cut a long fort in silence.

## Phase C — Notes you can read for years (BUILT 2026-12-23)

**Question it answers:** can I read a long fort start to finish and still tell
its seasons apart?

**What tires, counted over Dangledmines' 23 seasons.** "Animals died" in 15,
"the drills went on" in 12, "a mandate" in 8, "close to breaking" in 7. Spring
117, spring 118 and summer 118 share one title. The closing paragraph stops at
six sentences and drops whatever comes last, so autumn 117 lost six migrants and an ore strike and
kept the drills. A death learned of late is in the part that can be dropped.

**What changes:**

1. **Routine is told only when it is news.** Drills and mandates leave the notes,
   unless the season holds nothing else. Animal deaths are told from ten up.
   All of it stays in the full log (`d`, or `--text` for the latest sitting).
2. **The rest is grouped**, in up to three short paragraphs: the beasts; what was
   made and who came; the troubled and the dead who walk. Things of one kind share
   a sentence.
3. **Still six sentences, but the least go first**: re-elections, caravans,
   masterpieces, who was close to breaking. A death, even one learned of late, is
   never one of them, and does not count towards the six.
4. **A season led by beasts is titled by which one ended**, or came.
5. **Names.** A beast is named in full once a page, then by its first name.
   A dwarf's earned title is left to the heading of their life: "Asmel Giantbane",
   not "Asmel Giantbane Atoliden Stibbomäs Ruthösh". In full again if two dwarves
   would share the short name.
6. **What a beast hunts** is told when it did nothing else, or from ten up.

The Engraving shows the same words, its "Also this season" in the same short
paragraphs, and its links still work on a shortened name. The AI prompts get the
same notes. Lives are not touched.

**Spring 117, before** (135 words)

```
  Spring 117                                         beast against beast

  The forgotten beast Omot Wavecaves came, a great feathered newt
  twisted into humanoid form. The forgotten beast Kulur the Ashen Heart
  came, a gigantic hairy sauropod. The forgotten beast Zitha Spraysplash
  the Dead came, a gigantic blob composed of water. Kulur the Ashen
  Heart and Omot Wavecaves killed each other. Omot Wavecaves killed
  three pond grabbers.

  Also this season: Reg Ducimkizest, a leatherworker, in a mood since
  winter 116, made Eshomumer, Silentblush, a llama leather shield. The
  ghost of Nish Tobulatír toppled a microcline table. Îton Eraroddom,
  Oddom Tangathzuglar and Likot Uvarònul were close to breaking. Sibrek
  Rulkadôl made a masterpiece and Ïteb Lolokzugob one. The miners struck
  native platinum and native gold. A guildhall agreement was kept. Two
  mandates were given, two animals died and the drills went on.
```

**Spring 117, after** (113 words)

```
  Spring 117         the end of Kulur the Ashen Heart and Omot Wavecaves

  Three forgotten beasts came: Omot Wavecaves, a great feathered newt
  twisted into humanoid form; Kulur the Ashen Heart, a gigantic hairy
  sauropod; and Zitha Spraysplash the Dead, a gigantic blob composed of
  water. Kulur and Omot killed each other.

  Also this season: Reg Ducimkizest, a leatherworker, in a mood since
  winter 116, made Eshomumer, Silentblush, a llama leather shield.
  Sibrek Rulkadôl and Ïteb Lolokzugob made a masterpiece each. The
  miners struck native platinum and native gold. A guildhall agreement
  was kept.

  The ghost of Nish Tobulatír toppled a microcline table. Îton
  Eraroddom, Oddom Tangathzuglar and Likot Uvarònul were close to
  breaking.
```

**Autumn 117, before** (117 words)

```
  Autumn 117                              the death of Ingish Lesastudib

  Ingish Lesastudib, an animal dissector, bled to death.

  Îton Eraroddom, planter
    spring 117   stumbled around obliviously
    autumn 117   threw a tantrum, the first of two
                 destroyed a pecan wood door

  Also this season: The forgotten beast Nguslu Wereguise came, a
  towering scaly theropod. The forgotten beast Ugosh Gravedusts killed
  five crundles. Nguslu Wereguise killed one of its own kind, Ugosh
  Gravedusts, and ten crundles. Zitha Spraysplash the Dead was killed by
  a troglodyte. Sibrek Rulkadôl, a clothier, withdrew from society and
  made Borik Koman, The Trench of Spreading, a cave spider silk shoe.
  The ghost of Îton Uzolmeb howled through the fortress. An animal died
  and the drills went on.
```

**Autumn 117, after** (115 words)

```
  Autumn 117                              the death of Ingish Lesastudib

  Ingish Lesastudib, an animal dissector, bled to death.

  Îton Eraroddom, planter
    spring 117   stumbled around obliviously
    autumn 117   threw a tantrum, the first of two
                 destroyed a pecan wood door

  Also this season: The forgotten beast Nguslu Wereguise came, a
  towering scaly theropod, and killed another, Ugosh Gravedusts, and ten
  crundles. Zitha Spraysplash the Dead was killed by a troglodyte.

  Sibrek Rulkadôl, a clothier, withdrew from society and made Borik
  Koman, The Trench of Spreading, a cave spider silk shoe. Six migrants
  joined.

  The ghost of Îton Uzolmeb howled through the fortress, and that of
  Nish Tobulatír was put to rest. Doren Dodókrakust, a dyer, threw a
  tantrum.
```

**Winter 117, before** (35 words)

```
  Winter 117                                              a quiet season

  The forgotten beast Nguslu Wereguise killed a pond grabber. Kûbuk
  Lolokidos and Doren Dodókrakust were close to breaking. A mandate was
  given, 11 animals died and the drills went on.
```

**Winter 117, after** (26 words)

```
  Winter 117                                              a quiet season

  The forgotten beast Nguslu Wereguise killed a pond grabber. Kûbuk
  Lolokidos and Doren Dodókrakust were close to breaking. 11 animals
  died.
```

**Spring 118, before** (162 words)

```
  Spring 118                                         beast against beast

  The forgotten beast Simo killed four crundles. The forgotten beast
  Nguslu Wereguise killed one of its own kind, Simo, and a crundle.

  Ustuth Borushtun, planter
    autumn 113   was killed by an olm man
    spring 118   came back as a ghost, and possessed Rimtar Tâmoldeduk
    summer 118   possessed Îton Giginadil
    autumn 118   was put to rest

  Såkzul Kìrarlorbam, farmer
    spring 118   was taken by a fey mood
                 made Lisatushdish Velstingbol, Notchsaffron the Lined
                 Barbarian, a horse leather buckler
    summer 118   stumbled around obliviously
    winter 118   threw a tantrum

  Also this season: Datan Rakustkegeth, a planter, was taken by a fey
  mood and made Stibmergigin Debbenevost, Shoreflies the Cheerful Sect,
  a silver crown. Îton Eraroddom, a planter, threw a tantrum and
  destroyed a peach wood door. Six dwarves were close to breaking. Ïteb
  Lolokzugob made two masterpieces and Sibrek Rulkadôl one. Two migrants
  joined. The cavern collapsed in three places. Two mandates were given
  and the drills went on.
```

**Spring 118, after** (140 words)

```
  Spring 118                                             the end of Simo

  The forgotten beast Nguslu Wereguise killed another, Simo.

  Ustuth Borushtun, planter
    autumn 113   was killed by an olm man
    spring 118   came back as a ghost, and possessed Rimtar Tâmoldeduk
    summer 118   possessed Îton Giginadil
    autumn 118   was put to rest

  Såkzul Kìrarlorbam, farmer
    spring 118   was taken by a fey mood
                 made Lisatushdish Velstingbol, Notchsaffron the Lined
                 Barbarian, a horse leather buckler
    summer 118   stumbled around obliviously
    winter 118   threw a tantrum

  Also this season: Datan Rakustkegeth, a planter, was taken by a fey
  mood and made Stibmergigin Debbenevost, Shoreflies the Cheerful Sect,
  a silver crown. Ïteb Lolokzugob made two masterpieces and Sibrek
  Rulkadôl one. Two migrants joined. The cavern collapsed in three
  places.

  Îton Eraroddom, a planter, threw a tantrum and destroyed a peach wood
  door. Six dwarves were close to breaking.
```

**Summer 118, before** (187 words)

```
  Summer 118                                         beast against beast

  The forgotten beast Tofì Hatespiders the Black came, a towering blob
  composed of snow. The forgotten beast Rafovì came, a towering
  three-eyed elephant. The forgotten beast Snodub Demonpuzzling came, a
  towering humanoid composed of water. The forgotten beast Nguslu
  Wereguise killed two of its own kind, Snodub Demonpuzzling and Masli
  Witchsplashes, and four crundles.

  Vabôk Batôkåblel Nekik, militia commander
    autumn 113   killed 13 olm men
                 named a silver spear Udeshokang
    winter 113   killed four olm men
    spring 114   killed an olm man
    summer 118   was taken by a fey mood
                 made Låluthâst, Floodedfur, a cave spider silk rope

  Likot Uvarònul, bone carver
    winter 116   slipped into depression
    summer 118   threw a tantrum
                 toppled a rhyolite statue

  Also this season: The ghost of Lokum Mörulnum howled through the
  fortress. The ghost of Iden Kolfikod followed Reg Ducimkizest. Aban
  Gusilolon, a clothier, threw two tantrums. Doren Dodókrakust, a dyer,
  destroyed a farm plot. The ghost of Ustuth Borushtun, dead since
  autumn 113, possessed Îton Giginadil. Îton Eraroddom, a planter,
  toppled a schist statue. A mandate ended, three animals died and the
  drills went on.
```

**Summer 118, after** (182 words)

```
  Summer 118     the end of Snodub Demonpuzzling and Masli Witchsplashes

  Three forgotten beasts came: Tofì Hatespiders the Black, a towering
  blob composed of snow; Rafovì, a towering three-eyed elephant; and
  Snodub Demonpuzzling, a towering humanoid composed of water. The
  forgotten beast Nguslu Wereguise killed two others, Snodub and Masli
  Witchsplashes.

  Vabôk Batôkåblel Nekik, militia commander
    autumn 113   killed 13 olm men
                 named a silver spear Udeshokang
    winter 113   killed four olm men
    spring 114   killed an olm man
    summer 118   was taken by a fey mood
                 made Låluthâst, Floodedfur, a cave spider silk rope

  Likot Uvarònul, bone carver
    winter 116   slipped into depression
    summer 118   threw a tantrum
                 toppled a rhyolite statue

  Also this season: Ïteb Lolokzugob and Sibrek Rulkadôl made two
  masterpieces each and Vabôk Batôkåblel one. Dîshmab Kåtâkgusil was
  re-elected duke.

  Three ghosts walked: Lokum Mörulnum howled through the fortress, Iden
  Kolfikod followed Reg Ducimkizest, and Ustuth Borushtun possessed Îton
  Giginadil. Aban Gusilolon threw two tantrums, Doren Dodókrakust
  destroyed a farm plot and Îton Eraroddom toppled a schist statue. Zas
  Kirmörul, Îton Eraroddom and Såkzul Kìrarlorbam were close to
  breaking.
```

**Autumn 113 and summer 114** change mostly in their names: "Asmel Giantbane 87 of
them", "killed by Asmel Giantbane, the champion".

**Refuses to do:** drop a dwarf's death, vary the words for variety's sake, or
join two events with a "because".

## Phase D (24) — Something a stranger can open (BUILT 2026-12-23)

**BUILT 2026-12-23**, as phase D of the audit; waits for Lorenzo's own look.
Screenshots and the README are phase E.

**Question it answers:** can a stranger try it in a minute, and log their own fort
without editing a file?

**Trying it, without the game:**

```
git clone https://github.com/Lorenzosampedro/df-Fortress-Bard
cd df-Fortress-Bard
pip install .
python -m bard --demo
```

`--demo` opens the app on a bundled fort, and goes with the other commands:
`--demo --notes`, `--demo --engraving`. What `s` and `o` write goes to the
stranger's own folder, never into the bundled one.

**Logging a fort: two copies, nothing to edit, one restart at most.**

| Today | After |
|---|---|
| edit `LOG_DIR` in a Lua file | nothing |
| add a line to `script-paths.txt` | copy what is in `dfhack_script/` into `dfhack-config/scripts/` |
| add a line to `onMapLoad.init` | copy `onMapLoad.fortress-bard.init` into `dfhack-config/init/` |
| restart | start the game |

Both folders are DFHack's own and are searched by default: "By default, the
following folders are searched [...] 1. dfhack-config/scripts", and "DFHack looks
for files of the form onMapLoad*.init" (Core, *Script paths* and *Init files*,
shipped with 53.17-r1). The commands keep their short names, `gui/bard-note`. To
remove it, delete the same files. Registering the repo in `script-paths.txt`, as
Lorenzo does, stays documented for whoever wants to change the scripts.

**Where the logs go.** Both halves work out the same folder by the same rule:

1. `logs/raw` beside the code, if it already holds a session log. That is
   Lorenzo's folder, so nothing moves and every old log still opens.
2. Otherwise `Fortress-Bard/logs` in the user's home folder, made when needed.
   Saved notes and Engravings go beside it, in `Fortress-Bard/bard`.

In the DFHack console, the first time:

```
fortress-logger: logging to C:/Users/Urist/Fortress-Bard/logs/session_Dangledmines_425_20261223-160000_3b005f3e.jsonl
```

And the Bard, when there is nothing there yet:

```
bard: error: no fort logged yet in C:\Users\Urist\Fortress-Bard\logs. Play one with the
logger running (docs/setup.md), or see a finished one: python -m bard --demo
```

`python -m bard FOLDER` opens logs kept anywhere else. A fort logged under Proton
needs it, as its home folder is not Linux's.

DFHack calls, all in *Lua API* of 53.17-r1: `dfhack.findScript(name)` (:3183, the
absolute path of a script), `dfhack.filesystem.listdir(path)` (:3051, `{}` if
missing), `dfhack.filesystem.mkdir_recursive(path)` (:3039). The home folder is Lua's
own `os.getenv`, `USERPROFILE` or else `HOME`, which is what Python reads too.
A home folder with an accent in it logged nothing at all at first; found by the
playtest and mended (GOTCHAS.md).

**`pyproject.toml`.** `pip install .` brings pandas, lifelines, textual, plotext and
textual-plotext. Jupyter and plotly become `pip install .[notebook]`, pytest
`.[test]`. `requirements.txt` stays, and asks for all of it as today.

**The demo fort: Dangledmines, whole, with its real rock** (Lorenzo, 2026-12-23).
The rock was scanned by logger 19 from a copy of the `region4` save, spring 119 day
13; the log runs on to day 32, played and never saved. One line announces the scan,
and nothing else of that run is in the bundle. 1.95 MB in all.

What was weighed:

| | Size | Holds | Lacks |
|---|---|---|---|
| **Dangledmines, all 8 logs** | 1.7 MB | 23 seasons, a siege with 38 dead, named beasts, ghosts, 57 graves, 33 works, one note by hand | the scanned rock, families, wealth |
| Dangledmines, newest log | 1.4 MB | its last 11 seasons | also the siege and the note |
| The QA fort | 0.13 MB | 4 seasons, the scanned rock, families | siege, named beast, slab |
| A new fort, logger 19 | unknown | could hold everything | days of playing or scripting |

Compressed. The notes take 7 seconds and the Engraving 16. Its notes are the same,
byte for byte, as from the real folder.

Checked for anything personal: no user name, address or file path, and no time of
play. What it does hold: save folder names ("region4", "autosave 2") and Lorenzo's
one note, "The giantess fell into a trap, now caged".

**Proof before it is called done:** a fresh clone in a clean environment, on the
oldest and newest Python it claims; the demo there; and `tools/playtest.py` with
the scripts installed the stranger's way, not Lorenzo's.

**Refuses to do:** write into the game's folder by itself (an installer would, and
two copies are easier to undo), move or rename an existing log, publish to PyPI.

## Phase E — A README that shows it (BUILT 2026-12-23)

**Question it answers:** in half a minute, can a stranger see what this is, want it,
and try it?

**The README, whole:**

````markdown
# Fortress Bard

**Your Dwarf Fortress game, remembered.** A small script writes down what happens
in your fort while you play. The Bard turns it into something to read, and into one
web page you can walk through.

![Dangledmines cut open: the forest on top, the volcano beside the halls, a red X where each dwarf died](docs/images/fort.png)

*Dangledmines, seven years of a real game, in its own rock. Each red X is where
dwarves died.*

## Try it now, without the game

You need Python 3.10 or newer.

```bash
git clone https://github.com/Lorenzosampedro/df-Fortress-Bard
cd df-Fortress-Bard
pip install .
python -m bard --demo --engraving    # that fort as a web page, in your browser
python -m bard --demo                # the same fort in the terminal
```

## What you get

**The story, season by season.** Who came, who died and by whose hand, who came
back as a ghost:

```
  Summer 114                                                     21 dead

  The forgotten beast Thomo Hateevils the Murky came, an enormous
  dimetrodon with external ribs. It killed 18 of the 21 dwarves who
  died. Monom Eralmomuz, a cook, was the first to die, and Rith
  Izegeshtân, a dwarven child, the last. Thomo was killed by Asmel
  Giantbane, the champion. The fort had numbered 37; 17 were left.

  Rakust Sitalthob Urthazdudgoth Emäth, spearmaster
    autumn 113   named a silver spear Tatekanir
                 killed 59 olm men
    winter 113   killed six olm men
    spring 114   killed an olm man
    summer 114   was killed by the forgotten beast Thomo Hateevils the
                 Murky
    winter 116   came back as a ghost, and was put to rest
```

**The Engraving.** The whole fort as one web page, in one file that works offline
and can be sent to a friend. Walk its halls, and meet its dead, its beasts and its
works of art.

| | |
|---|---|
| ![The living halls seen from above, bedroom by bedroom](docs/images/halls.png) | ![The Bestiary: a forgotten beast as a statue, on a heap of skulls](docs/images/bestiary.png) |
| The living halls, elevation 13 | Thomo, who killed 18 dwarves |

**The terminal app.** The same story beside charts of who survives and who is close
to breaking. It follows your fort while you play.

**A prompt for an AI,** if you want a song of it. The Bard only writes the prompt:
nothing leaves your computer.

## Log your own fort

You need Dwarf Fortress with [DFHack](https://docs.dfhack.org/). In your Dwarf
Fortress folder:

1. Copy everything inside `dfhack_script/` into `dfhack-config/scripts/`.
2. Copy `dfhack_init/onMapLoad.fortress-bard.init` into `dfhack-config/init/`.
3. Load a fort and play.

Then, during the game or years later:

```bash
python -m bard                  # your fort, in the terminal
python -m bard --engraving      # your fort, as a web page
python -m bard --notes          # the story, printed
python -m bard --prompt         # the latest season, as a prompt for any AI
```

The logger only reads the game, apart from a small mark in your save that says which
log it belongs to. It cannot tell what happened before you installed it. It draws
your fort's real rock once a map scan is done, about a minute into play.

Tested on Windows with DFHack 53.17-r1. Linux, Mac and Proton are untested.
[More on setup](docs/setup.md), such as where the logs go and how to write notes of
your own while you play.

## Read more

| | |
|---|---|
| [Setup](docs/setup.md) | Installing, where the logs go, your own notes |
| [The Bard](docs/bard.md) | Every view, key and option |
| [What is logged](docs/events.md) | Every event and field |
| [Your own analysis](docs/analysis.md) | The logs as pandas tables, ready for survival analysis |
| [Tests](docs/testing.md) and [status](docs/status.md) | For anybody who wants to change it |

`dfhack_script/` is the logger (Lua), `analysis/` reads the logs, and `bard/` tells
them. The working notes are in [`plan.md`](plan.md), [`GOTCHAS.md`](GOTCHAS.md),
[`VERIFY.md`](VERIFY.md) and [`IMPLEMENTED.md`](IMPLEMENTED.md).

## License

[MIT](LICENSE).
````

**Three pictures,** 1280 x 800, taken of the demo fort's Engraving, about 1.5 MB in
all in `docs/images/`: the fort cut open, the living halls, the Bestiary. Every
chapter was looked at. The Overview is a drawn mountain, weaker than the real rock.
The Cemetery and the Museum are good but say the same thing as the Bestiary. Data is
made to be scrolled, and a still of it is mostly black.

**What leaves the README:** the JSON envelope, the Depths table, the battle and the
artifact samples, the file-by-file layout and the open threads. All of it is in
`docs/` already.

**Stale words mended in the same pass:**

- `--fort` help leaves out the bestiary, and says it prints "instead of the
  session's liner notes". It becomes: "print the State of the fort: its overview,
  depths, cemetery, bestiary and museum".
- The Map tab in the app says `o codex`; the page has been the Engraving since
  phase 34b.
- `docs/bard.md` says State of the fort has five sections. It has six, with the Map.
- `docs/setup.md` sends a player to `plan.md` for "Phase 5".

**A test keeps it true:** the notes quoted are the ones `--demo --notes` prints, every
`python -m bard` line in the README is a command that exists, and every picture and
link is there.

**Refuses to do:** a GIF (three stills load faster and show more), badges, a list of
features.

## Phase F — A plan that is only a plan, and one split (BUILT 2026-12-23)

**Question it answers:** can somebody open `plan.md` and see only what is still to
do, and does any of the four longest files want to be two?

### 1. `plan.md`, from about 1,400 lines to about 110

What it will hold, whole. "How a phase starts" stays word for word.

````markdown
# Plan

**Live work only.** (as today)

## How a phase starts — the output spec
(as today)

## Waiting for Lorenzo
The hand checks of phases A to F, one line each, crossed out as they pass.

## Never tried in the game
- **A save made by hand, and a save-as.** `world_saved` is in the logs nine times,
  every one an autosave.
- **Live follow's crash on a click in the sittings list.** Once, 2026-08-16, never
  since. `VERIFY.md`, phase 20, has all that is known.

## Ideas, none of them promised
- **Daily life by 16x16 block** (rest of phase 22): real movement maps. Needs Lua and
  a playtest.
- **The 3D view, thought again.** Lorenzo's, for a session of its own. Left from phase
  35: the museum and the worst crisis as stations, and a line from the Chronicle on a
  hall's card.
- **Books.** Logged since logger 18, and none written yet. The words are agreed when
  there is a real one.
- **More for State of the fort:** rooms and their quality, food, the standing
  military, nobles and their mandates, coffins.
- **A family tree chapter.** Most parents never lived in the fort, so it would be
  mostly stubs.
- **Ruff and a CI run,** once the repository is public.
````

Everything else moves to `IMPLEMENTED.md`, word for word: phases A to E, 6, 16
(verified), 17, 24, the audits, and the shared rules of 31 to 43. Two of phase 6's
open items are closed by the logs rather than by hand:

- "The `unit_death` flush has never been exercised": 77 units with combat records in
  the Dangledmines log also died in it.
- "Names on the attribution payload are unconfirmed" (`docs/status.md`): confirmed
  2026-08-10, 76 of 76. Its mark becomes ✅.

**So that things can still be found:** "Find it by area" at the top of
`IMPLEMENTED.md` stops at phase 9; it gets the later ones (State of the fort, the
Engraving, the notes, kin and wealth, the scanned rock, installing, refactors). About
20 comments and docs that say "see plan.md, phase 7" and the like will name
`IMPLEMENTED.md`, where those phases have long been. Comments only, no code.

### 2. The four files: split one

Measured by which names each part really uses from outside itself.

| File | Lines | What the map shows | Split? |
|---|---|---|---|
| `analysis/ingest.py` | 2,466 | Lines 1132 to 2171 use **nothing** from the rest, and the rest uses **nothing** from them | **Yes** |
| `bard/curate.py` | 2,076 | Combat needs 7 names from the rest. The words for deaths and artifacts could leave, but they sit in one row of formatters, and the 4 that others use already have public names | No |
| `bard/app.py` | 2,171 | 1,587 lines are one class whose methods share its state. The 447 lines of widgets above it could leave; the class would be as long as before | No |
| `fortress-logger.lua` | 2,160 | What could leave without its state left in phase 17. The rest is that state, and moving it needs a playtest | No |

**`ingest.py` is two files that share a name.** The first reads logs: finding them,
decoding lines, telling playthroughs apart, tables for pandas. The second answers
questions about a whole fort: its names, graves, works, ground, spirits and depths.
Seven modules already reach into the second for `_records_of`, which is marked private.

- The 22 definitions move to **`analysis/fort_views.py`**, in the same order, about
  1,050 lines. `ingest.py` keeps about 1,430.
- `_records_of`, `_stress_category` and `_STRESS_NAMES` lose their underscore, as
  others use them.
- Every caller names the new module. Nothing is left behind under the old name.

**It is right only if nothing changes.** Written before and after, and compared byte
for byte, on the demo and on `logs/raw`: `--notes`, `--text`, `--fort`, `--prompt` and
`--engraving`. `tests/fixtures/` does not move. A difference means the move is undone.

**A test keeps the seam:** `ingest.py` and `fort_views.py` may not import each other.

**Refuses to do:** rename anything else, tidy code on the way, or shorten the archive.

## Phase 49 — The rock opens into floors (BUILT 2026-12-23)

**Question it answers:** what are the places in this fort, and what is in each one?

The sample was a working page on the demo fort: `logs/bard/_layers/floors.html` (not in
git; built by `make.py` beside it from `floors.tpl.html`).

**What the reader will see**, in three steps:

1. **The whole rock**, uncut. One button: *Open the floors*.
2. **The floors.** The block parts at the levels that already have a name, and each
   piece slides out below the last like a stair. Pointing at one pulls it toward you.
   On Dangledmines, the names beside the seven pieces:

       The mountain above
       17 to 14         the graveyard           56 graves
       13 to 10         the living halls        55% of daily life
       3                the living halls        7% of daily life
       -31 to -83       the long stair          7 dwarves died
       -105 to -108     the cavern floor        62 dwarves died
       -111 to -112     the cavern wilds        29 creatures met

3. **Inside one.** Clicking a piece takes the others away and brings the camera down to
   it: turn, pan, zoom, one level at a time, and the other floors listed at the side.

**Refuses to say:** that a floor is as thick as it is drawn. Undug rock is folded so
the pieces fit on a screen, and the card says so. Opened, a floor is true to scale.

**Decided** (Lorenzo, 2026-12-23): the floors stand as a **stair**. A straight stack was
tried in the same page and dropped: each floor hid most of the one below.

It **replaces** *Cut open*: one way into the rock, not two. `1` `3` `7` still saw it.

### As built

- The prototype became part of `hew()` in `bard/codex.html`; it is no longer the
  sample, and nothing else in `bard/` changed.
- **The pieces exist only while they are apart.** Inside a floor there is one block
  again, cut at that floor: the view a hall already had. So levels, saws, the ruler,
  the seasons and "Find it in the fort" did not have to learn about pieces.
- **Nothing else moved.** Old page and new, drawn at the same six views: the whole and
  both saws identical, the halls within 26 pixels of 1,040,000. The prototype's rays
  started 1,200 tiles back instead of 900, and that rounding alone moved 0.3%.
- Esc goes up a step only for a reader who came by the floors. One sent to a hall by
  another chapter still leaves at once.
- One hall opens in two pieces, with the mountain above; no halls, no button.
- The README's main picture is the open stair with the living halls pulled out. Taking
  it showed the card covering a floor's name at 1280 wide, so the card is narrower there.
- 60 frames a second while it parts, none longer than 17 ms, in Chrome.
- 5 ms a picture for the whole rock, 9 for the open floors, at 1024 x 768 on the same
  RTX 3050 Ti.
