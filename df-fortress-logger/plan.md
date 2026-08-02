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

## Phase 4 — Remaining event types

Add to `fortress-logger.lua`, one event type at a time, each cited per
CLAUDE.md's API-accuracy rule. Relevant EventManager events are already
identified (see `dfhack_api_research` memory / `docs/dev/Lua API.rst`):

- **Strange moods / possessions** — `onSyndrome(unit_id, syndrome_index)`
  is the closest documented hook; moods themselves may need a different
  signal (job type `STRANGE_MOOD` seen via `onJobInitiated`/
  `onJobCompleted`, or `unit.mood`/`unit.flags1.has_mood` polled on a
  timer) — needs its own research pass before writing anything, per
  CLAUDE.md. Outcome (artifact vs death vs insanity) likely needs to
  correlate a mood's start with either `onItemCreated` (artifact) or a
  later `onUnitDeath`/insanity state on the same unit.
- **Combat events** (sieges, ambushes, notable kills) —
  `onInvasion(invasion_id)` for sieges; ambush detection likely needs
  `unit.flags1.hidden_in_ambush` or similar rather than a dedicated
  event; `onUnitAttack(attackerId, defenderId, woundId)` for notable
  kills, filtered by whether the defender then dies.
- **Artifact creation** — `onItemCreated(item_id)`, filtered to artifact
  items only (need to confirm the exact flag/field for "this item is an
  artifact" — likely `item.flags.artifact` on `df.item`, unverified).
- **Tantrums / trauma spirals** — no direct EventManager event found yet;
  likely needs `onJobInitiated`/`onReport` filtering for tantrum-related
  job types or unit thought/stress fields — research needed.
- **Nobility / leadership changes** — likely `onJobCompleted` for the
  relevant assignment job, or a poll of `df.global.world.entities` /
  the fort's position holders — research needed.
- **Trade caravan arrival/departure** (lower priority) — likely
  `onUnitNewActive` combined with `unit.flags1.merchant`, which is
  already partially captured in phase 2's `unit_arrival` payload; may not
  need a dedicated event type at all, just a Python-side view.

For each: research first (cite sources, flag anything unverified),
explain the approach before writing code (CLAUDE.md working-style rule),
implement, update README, then stop for review before moving to the next
one — don't batch all of phase 4 into one uninterrupted pass.

## Phase 5 — Presentation (survivability visualization)

Goal: answer "how survivable is each unit type, and what's killing them" with
an actual chart, not just a dataframe. Kept as its own phase, separate from
phase 3's data plumbing, so the ingestion layer stays presentation-agnostic
(same reasoning as Lua staying "dumb" and pushing interpretation to Python —
each layer does one job).

- Survival curve per unit type/race, using `lifelines`' `KaplanMeierFitter`
  fit on the phase-3 deaths dataframe's `duration` column, grouped by
  `race` (one curve per race, showing fraction still alive over time since
  arrival). Censored units (no death yet, or death with no matched
  arrival) handled via `lifelines`' built-in censoring support, not dropped.
- Bar chart of most common `cause` values, overall and optionally broken
  down by race.
- First pass: plain/functional plotting in `analysis/notebooks/exploration.ipynb`
  (`plotly`, already in requirements.txt). Confirm the chart actually
  answers the survivability/cause-of-death question before investing in
  styling.
- Stretch, only after the plain version works: a Dwarf-Fortress-flavored
  visual skin (color/font/framing choices reminiscent of the game) layered
  on top of the working plain chart — not baked into the data layer, and
  not a blocker for calling phase 5 "done."
- Known limitation to flag, not solve here: `race` is logged as DF's raw
  integer race id (see a real `session_region2.jsonl` line — `"race":637`),
  not a readable name. Resolving it to something like "dwarf"/"giant rat
  man" needs the creature raws, which are mod/world-dependent and not
  captured by the Lua script today. Group/plot by raw race id unless this
  gets revisited.

## Ongoing / not phase-bound

- Suggest `/session-report` after each major change lands (CLAUDE.md rule).
- Keep README in sync as event types/payloads change.
