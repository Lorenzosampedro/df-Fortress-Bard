# Verify — what to check next time you play

Three phases of Lua changes shipped without ever running. Their checks used
to live as prose scattered through `IMPLEMENTED.md`, which made "verify this
next playtest" a note nobody could act on without re-reading three write-ups.

This file is the short version. The long version is code:

```
python -m analysis.verify_playtest
```

It reads the newest log in `logs/raw` and reports **PASS / FAIL / SKIP** per
claim. `SKIP` means the fort never exercised it — not a pass. That
distinction is the whole point: "verified" must not quietly come to mean
"didn't crash".

It also detects the log's **vintage** from field presence, so running it
against an old log says "this predates phase 9" instead of reporting four
fake failures.

## When to run it

**Not once per checklist item.** The log is cumulative and `write_event`
flushes after every line, so a single run at the end of a session sees
everything that happened during it — a later run strictly subsumes an
earlier one, and running while DF is still open is fine (a half-written
final line is skipped, not fatal).

Three runs is the useful rhythm:

1. **Five minutes in.** Only to answer *did the Lua load at all*. A syntax
   error means **zero** capture, and finding that out after a three-hour
   session is the one genuinely bad outcome here. Cheap insurance.
2. **Midway, whenever convenient.** Read the `SKIP` lines as a to-do list.
   They're phrased as instructions on purpose — "no animal died — butcher
   something to test this".
3. **End of session.** The actual grading.

The thing to internalise: most SKIPs are not timing problems, they are
*"the fort never did this"* problems. Re-running cannot fix a session in
which nothing was butchered. **The checklist is a list of things to make
happen in the game**, not a list of times to run the script.

Two need deliberate action rather than luck: **butcher an animal** (the
`marked_for_slaughter` question — the only claim here that is genuinely
uncertain) and **see a strange mood through to an artifact**. Combat and
accented names tend to happen on their own.

If you play more than one fort, it grades whichever log is newest by
modification time. Pass a path explicitly to pick a different one.

---

## Before anything else: does the script still load?

Phases 8 and 9 both edited `fortress-logger.lua`, and there is **no Lua
interpreter on this machine** — nothing has parsed that file since the
edits. A syntax error means zero capture, not degraded capture.

- [ ] DFHack console shows the `fortress-logger: loaded (…)` line on world load
- [ ] no red error text in the console or `stderr.log`

If it fails here, nothing else in this file matters.

---

## Phase 8 — artifacts

Needs **an artifact to be created** during the session. A strange mood is
the usual route; a legendary craftsdwarf helps.

- [ ] `artifact_creation` carries `improvements` and `material`
      *(before phase 8 it carried only the name — `getReadableDescription`
      short-circuits on artifacts and never reaches the decorated form)*
- [ ] **`artifact_image` appears at all** — this is the important one. That
      event has fired **zero times in the project's history** because the
      traversal read `imp.id` where the ids live at `imp.image.id`, and
      reading an undeclared field raises. A single line proves the fix.
      Only checkable if the artifact has an engraved scene; crowns, goblets
      and weapons usually do.
- [ ] `art_description` on a statue, figurine or slab artifact *(rarer —
      don't wait for it)*

## Phase 8 — encoding

Needs **a dwarf with an accented name** to appear or die. Common enough not
to plan for.

- [x] **CONFIRMED 2026-08-08** — the session is valid UTF-8 end to end, and
      `Nish Tobulatár "Canyondye", Ghostly Dwarven Child` came through
      intact. `dfhack.df2utf` in `encode_event` works.

## Phase 9 — the autopsy

Needs **something to die**, ideally violently.

- [x] **CONFIRMED 2026-08-08** — 3/3 deaths carried an `autopsy` block.
- [ ] `autopsy.wound_count` is non-zero for a combat death
- [ ] **`last_wound.body_part` resolves to a readable word** ("head", "left
      lung") rather than null. This is the riskiest chain in the change —
      four hops through `body_plan.body_parts[].name_singular[0].value` —
      and it is the most likely thing to be silently nil.

### The one genuinely in doubt

- [x] **ANSWERED 2026-08-08 — yes, it survives.** 2/2 animal deaths were
      still marked at death, so butchery detection in
      `schema.classify_death` works as written and does **not** need to move
      to `was_killed`. That flag stays logged as corroboration, but nothing
      depends on it. The original question and reasoning:

  The flag's real name is `BUTCHERABLE` — "marked *for* slaughter". It is
  set when you mark the animal, and nothing in df-structures says whether DF
  clears it once the butcher actually kills it. If it's cleared, butchery
  detection in `schema.classify_death` is dead code and has to move to
  `was_killed` instead — which is precisely why that flag is logged
  alongside it.

  **To test:** mark a llama or a cow for slaughter, let the butcher work,
  then run the verifier. A `FAIL` here is a real finding, not a bug in the
  playtest.

## Phase 9 — the incident fallback

- [x] **ANSWERED 2026-08-08 — yes, it fires.** One death in the first
      playtest resolved its cause through `incident.death_cause` when
      `unit.counters.death_cause` was unset. The fallback earns its place;
      do not drop it. Original reasoning:

  `incident.death_cause` is a second copy of the cause on a record we were
  already fetching. Whether it's ever populated when `unit.counters.death_cause`
  is not was unknown when it was added — this is the measurement, and a
  `SKIP` forever is itself the answer (the fallback is useless, drop it).

## Phase 10 — what the body shows

`unit.body.wounds` is empty by the time `onUnitDeath` fires (confirmed
2026-08-08: two troglodytes with shattered skulls, `wound_count` 0 on both).
Route A reads `body.components.body_part_status` instead — body *state*
rather than an event list, so it should survive for the same reason blood
does. **That is an argument, not evidence.**

Needs **a violent death**.

- [ ] `autopsy.damaged_parts` is present on a death that clearly took damage
- [ ] each entry's `part` is a readable word ("head", "left arm"), not a
      number — that is the four-hop `body_plan.body_parts[].name_singular[0]`
      chain, still the most likely thing to come back nil
- [ ] the account reads e.g. *"died, slain by a goblin — the head shattered"*

**If `damaged_parts` is absent on a violent death, route A is dead** and
`onUnitAttack` (route B in `plan.md`) is the only remaining option. The
verifier says so in those words rather than shrugging.

## Phase 10 — artifact_image always writes

The event now fires whenever an `ART_IMAGE` improvement exists, carrying
`resolved` and `unresolved_reason` when the scene can't be read. Silence
used to mean both "no engraving" and "couldn't read the engraving".

- [ ] an `artifact_image` line appears for any artifact with an ART_IMAGE
      improvement — **even an unresolved one**
- [ ] if unresolved, `unresolved_reason` names the failing step
      (`chunk_not_loaded`, `lookup_raised`, `render_raised`)

## Phase 7 — announcements

**Verified**, kept for regression. Re-confirmed on the 2026-08-08 playtest:
11 report types, 9 of them non-combat, in a single 62-event sitting.

---

## After the playtest

1. `python -m analysis.verify_playtest`
2. For each `FAIL`, the detail line says what it implies — they're written
   as findings, not error codes.
3. For each `SKIP`, decide whether it's worth another session or whether the
   claim should just be marked unprovable and the code simplified.
4. Update the 🟡 phase markers in `README.md` to ✅ for whatever passed, and
   move the corresponding "Not verified" note out of `IMPLEMENTED.md`.
