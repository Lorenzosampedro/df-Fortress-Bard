# Plan

**Live work only.** Everything already shipped moved to `IMPLEMENTED.md` —
read that when reworking an existing feature, not before starting new work.

See CLAUDE.md for the working-style rules (spec-first, phase-stop, DFHack
API citation) governing how these get built.

## How a phase starts — the output spec

Before any code, a phase gets a block like this, agreed first. It is the
acceptance criterion, not documentation.

```
### Phase N — <name>

**Question it answers:** one sentence.

**What the log will hold** (a real JSONL line, not a field list):
{"tick": ..., "event_type": "...", "payload": {...}}

**What the reader will see** (the actual rendered lines):
  Urist Ducimlolor, Miner died, slain by a goblin — the head severed.
  3 llamas were slaughtered.

**What the charts will show** (actual bar labels and rough shape):
  445 killed by wounds / 84 no cause recorded / 11 struck down

**Refuses to say:** the claims we deliberately won't make, and why.
  e.g. no "bled out" from a blood threshold — DF has its own BLEED cause.

**Unverifiable until playtest:** what can only be checked in-game.
```

Writing the reader-facing lines is the part that pays. Phase 9's three
post-ship defects were all visible in one paragraph of sample output and
invisible to 278 passing unit tests.

## Ongoing / not phase-bound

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

## Phase 6 — Naming the fighters (in progress)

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

---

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

---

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

### Phase 24 — Something a stranger can open

A bundled sample fort (`python -m bard --demo`), screenshots and a GIF of the
Map at the top of the README, `pyproject.toml` so it installs with one command.

**Suggested order:** 24 (release), then 22 whenever the
next playtest happens.

---

## Phases 31 and 32 — Charts that say what happened (PROPOSED 2026-12-17)

Direction agreed with Lorenzo: a Chronicle of the population, a way to record
chained crises, Nemesis, mood per dwarf, and wealth in total and per dwarf,
interactive in both the TUI and the Codex. Phases 29 and 30, the Chronicle and
Nemesis, shipped 2026-12-17 and are in `IMPLEMENTED.md`. **The samples below await approval; no
code is written for them.** Every chart has to work for any fort the logger
runs on, not only the one the samples come from. Except in phase 32, every figure is measured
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

### Phase 31 — Moods

**Question it answers:** who is getting better, and who is breaking?

```
  Moods                             winter 118 to spring 119, 93 readings

              then   now
  Ecstatic       7     8
  Happy         15    15
  Pleased       11    10
  Content        5     6
  Displeased    10    11
  Unhappy        5     2
  Miserable      7     7

  The totals barely move. Underneath them, 15 dwarves changed mood.

  Asën Standardblunted, Planter        Displeased to Pleased    better
  Såkzul Rightstandard, Dyer           Unhappy to Displeased    better
  Udil Stabbedwind, Beekeeper          Unhappy to Miserable     worse
```

**Interactive:** every dwarf is a faint line; choosing one lights it and names
the deaths, tantrums and moods the log holds for that dwarf.

**Refuses to say:** why a mood changed, or anything before the first census
(here only about 3 months are covered). Raw stress is never printed: DF counts
it upward for worse, so a rising line reads backwards. The axis is the mood.

### Phase 32 — Wealth, in total and per dwarf (Lua, needs a playtest)

**The daily figures are built** (logger 18, without `population`, which the
census beside it has). The chart is not.

**Question it answers:** is the fort getting richer, or only bigger?

**What the log will hold**, beside the daily census. INVENTED figures:

```
{"tick": 1200, "year": 120, "season": "spring", "event_type": "fort_wealth", "payload": {"total": 412000, "weapons": 31000, "armor": 58000, "furniture": 90000, "other": 120000, "architecture": 88000, "displayed": 15000, "held": 10000, "imported": 42000, "offered": 0, "exported": 9000, "population": 59}}
```

**What the reader will see.** INVENTED figures, for shape only:

```
  Wealth                  412,000 in all, 6,983 for each dwarf
  [ total ]  per dwarf    furniture · armor · architecture · weapons · other
```

**Interactive:** switch between total and per dwarf, and tick the parts.

**API source:** `df.global.plotinfo.tasks.wealth`. `tasks` is an
`entity_activity_statistics` (df.plotinfo.xml:852) and `wealth` its compound
of the eleven figures above (df.report.xml:30-41), both read at df-structures
`4955a648`, the commit DFHack 53.15-r2 pins.

**Unverifiable until playtest:** how often DF refreshes these, whether they
match the number on the player's screen, and which parts add up to `total`.
Old logs can never have wealth, so the chart starts at the first playtest.
Ships with a check in `VERIFY.md` and `verify_playtest.py`. First, in the
in-game console:

```
:lua print(df.global.plotinfo.tasks.wealth.total)
```

### Today's six charts stay

Decided by Lorenzo, 2026-12-17: none of them goes.

**Order:** 31, 32, stopping for review after each.

---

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

### Phase 42 — A dwarf's page

**Question it answers:** who was this dwarf, before and besides the deaths?

The Engraving has a page for a dwarf only when things happened to them. In the
playtest, 36 of 60 have a change worth telling and 20 have kin in the fort. It gains
what they wanted and what changed them, above the dated lines:

```
  VABÔK BATÔKÅBLEL NEKIK, militia commander

  Widowed of Tun Erallål. Parent of Nish Tobulatír, killed in autumn 113.
  Dreamed of creating a great work of art, and did.

  What changed them
    100   their spouse miscarried    cared for others far more afterwards
    113   saw the dead decay         grew far more anxious

    autumn 113   named a silver spear Udeshokang
```

```
  NOMAL ÅBLELOKUN ESÄSTDUMED, spearmaster

  Parent of Goden Ingishalåth, killed in winter 113.
  Dreamed of mastering a skill, and did.

  What changed them
    113   saw the dead decay         grew far easier to shake
    117   was gravely hurt           gloom troubled them far less afterwards
```

```
  KÛBUK LOLOKIDOS, bone carver

  Married to Îton Eraroddom.
  Dreamed of creating a great work of art, and did.

  What changed them
    114   was jailed                 came to despise power
```

**Why so few memories.** 982 were read, and 172 are of a fine bedroom. DF marks
the ones that changed a dwarf, with the trait before and after: 148. Of those, 73
moved it by 30 or more. Rain and old clothes still make up about a third of
these, so they are dropped by name. At most three a dwarf, largest first.

This is the one place where cause may be told: DF itself stores the memory and
the change as one record.

**The rules**
- A page exists for a dwarf with a dated life, a tie to somebody of the fort, or
  a change worth telling. Not for all 60: an empty page is worse than none.
- Links both ways: spouse to spouse, parent to the child's stone, the dead to
  their killer in the Bestiary.
- A trait or value without words of its own is left out and counted in a test,
  never printed as `STRESS_VULNERABILITY`.
- In the terminal, a life in the notes gains the family line and nothing else.

**Refuses to say:** when a dream came true, unless two readings differ. Whose
body they saw: the log holds a number whose meaning is not confirmed. That
an unfulfilled dream failed, while the dwarf lives.

### Phase 43 — Wealth, and books

**Wealth has a picture that can never appear.** `bard/reckoning.py` waits for a
field named `value`; logger 18 writes `total`. With the name put right, the
Engraving's Data chapter opens on:

```
  The fort is worth 1,200,868 now
  At its richest, 1,203,737, in 119
```

The terminal gets the chart agreed as phase 32: total or per dwarf, parts ticked.
It must stay hidden until there are enough days to draw a line.

**Books wait for a book.** None was written in the playtest, so there is no real
line to copy. Planned words, INVENTED: "Kûbuk Lolokidos wrote a poem, The Copper
Rain." The sample is agreed again when the first one is logged.

### Considered and left out

- **A family tree chapter.** Most parents never lived in the fort, so it would be
  mostly stubs. Worth another look once phase 42's links exist.
- **Every memory on the page.** That is the log again, which phase 37 removed.
