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
- **Next playtest: run `python -m analysis.verify_playtest`.** Three phases
  of Lua (7, 8, 9) shipped without executing. `VERIFY.md` says what to do
  in-game to exercise each; the script grades the resulting log. The one
  genuinely uncertain claim is whether `marked_for_slaughter` survives to
  the moment a butchered animal dies — if it doesn't, butchery detection
  moves to `was_killed`.
- Keep README in sync as event types/payloads change.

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

**B — name on the attribution payload. DONE in code, not yet confirmed on
real data.** Both halves landed: `flush_unit_reports` writes `name` (built
lazily, since most flushes emit nothing), and `build_unit_names` now reads
`report_attribution` as a weaker source than `unit_arrival`/`unit_death` —
arrival/death wins where it exists, and among attribution names the
*latest* wins, because a promotion is a new fact rather than a duplicate.

The measurement cannot move until the logger is reloaded and played: every
existing `report_attribution` event predates the field and carries no
name. **Current baseline, on the whole Dangledmines fort (7 files, years
113-116): 15 of 19 combat units named, unnamed `[408, 544, 560, 717]`** —
the Spearmaster, champion, militia commander and bookkeeper, i.e. the
entire military, all predating the logger. The join itself is confirmed
healthy on real combat: 2,450 of 2,468 strikes in the year-116 log reach
attribution, so once names flow the rosters will use them.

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

**Third item — partial-pair labelling.** `_attributed_pair` currently
requires BOTH units to be named or it falls back entirely to prose, so one
unknown combatant hides a known one. Deliberately deferred until B lands:
if B names nearly everyone the case mostly disappears, and the fallback
has a real difficulty worth seeing real data on first — a blow gives an
unordered pair of ids and an unordered pair of text labels, with nothing
saying which label belongs to which id. Matching on the profession suffix
in a readable name is the obvious approach and exactly the kind of
plausible heuristic this project has repeatedly had to measure before
trusting.

**Still unproven in-game.** The `unit_death` flush and the
invader-arrives-and-dies-same-day path have never been exercised: the only
attribution data so far is sparring, where nothing dies. Real
`Combat`-category volume is 15 reports. Keep `probe-report-units` handy
for a siege, but do NOT leave it running during one — it costs ~2.77 ms
per report against a ~10 ms frame budget.

---

## Next — "State of the fort" (intent recorded, not started)

Lorenzo's stated goal, 2026-08-07: an overview of the fort's *current*
condition, displayed transversally to the per-session liner notes rather
than inside one. Two open questions, both to be settled before any code:
what data it contains, and how it surfaces in the TUI. Likely needs
census-style hooks that sweep world state on load rather than reacting to
events — the artifact census above is the natural first piece. The logger
is event-driven by design, so it captures *change* well and *current
state* not at all.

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
have to read back its own log to know what a previous session captured.
`schema.py` dedupes by `item_id`, the same way it already handles DFHack's
re-reported deaths.

**What the log will hold** (one event per artifact, `scenes` as a list —
the coat below genuinely carries five distinct engravings, and the current
one-scene-per-event shape drops four of them):

```json
{"tick": 41200, "year": 117, "season": "spring", "event_type": "artifact_image",
 "payload": {"item_id": 133739, "captured": "deferred",
   "scenes": [
     {"improvement": 2, "image_id": 3, "image_subid": 116, "resolved": true,
      "elements": ["the primeval fire"], "properties": [],
      "artist_hf_id": 3520, "image_year": 116, "quality": "Masterful"},
     {"improvement": 4, "image_id": 3, "image_subid": 117, "resolved": true,
      "elements": ["a dwarf", "a forgotten beast"], "properties": ["slaying"],
      "event_type": "HIST_FIGURE_DIED", "event_year": 114}],
   "unresolved": [
     {"improvement": 8, "image_id": 3, "image_subid": 118,
      "unresolved_reason": "chunk_not_loaded"}]}}
```

`captured` is `"immediate"` when the creation handler got it and
`"deferred"` when the retry did. `-1` ids record as `no_image_id`, never
`lookup_raised` — five improvements on this fort are genuinely imageless,
and phase 9 already learned that a sentinel is a fact, not an error.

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
