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

## Phase 3 — `analysis/ingest.py` + `analysis/schema.py`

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

## Ongoing / not phase-bound

- Suggest `/session-report` after each major change lands (CLAUDE.md rule).
- Keep README in sync as event types/payloads change.
