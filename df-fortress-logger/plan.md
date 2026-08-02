# Plan

Status as of 2026-07-31. See CLAUDE.md for the working-style rules
(phase-stop, DFHack API citation) governing how these get built.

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
- Nobility *promotion* (an existing citizen elected/appointed to a noble
  position) vs. `NOBLE_ARRIVAL`'s narrower "a noble arrived from outside"
  — no report category found for the internal case.
- Trade caravan *departure* — lower priority, unchanged from the original
  phase 4 note; may not need a dedicated signal at all.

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
reasoning as any other opt-in tool. Exact command mechanism (DFHack
console command vs. a Python CLI entry point) is undecided — a design
question for when this phase starts, not fixed here.

Kept as its own phase, separate from phase 3's data plumbing, so the
ingestion layer stays presentation-agnostic (same reasoning as Lua staying
"dumb" and pushing interpretation to Python — each layer does one job).

**Design principle: all three modes below should be built to grow, not as
a fixed one-time list.** New event types (phase 4), new chart ideas, new
curation rules — all should be able to slot in later without restructuring
the mode itself.

**(a) Curated event log ("liner notes")** — a readable, *curated* text
pull of what happened (not a raw JSONL dump, not a dataframe). Needs a
real design pass of its own: what counts as "notable enough to include"
(e.g. first cut: all deaths + all artifacts, arrivals only if notable —
expands as phase 4 adds event types). Output is plain text, copyable to
clipboard, meant for the player to either read directly or paste into an
LLM of their own choosing to generate a narrative.
- To make that second use case actually easy without requiring this
  project to hold an API key or incur any cost: bundle a **fixed,
  pre-written prompt template** alongside the curated log when the player
  chooses the copy-to-clipboard option — the player pastes both the
  template and the log into whatever LLM they already use. This is the
  low-cost workaround for mode (c) below, and should ship before (c) is
  ever attempted.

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

## Ongoing / not phase-bound

- Suggest `/session-report` after each major change lands (CLAUDE.md rule).
- Keep README in sync as event types/payloads change.
