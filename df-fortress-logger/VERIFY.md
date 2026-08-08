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

- [ ] the log file is valid UTF-8 end to end *(the `dfhack.df2utf` call in
      `encode_event`)*
- [ ] a name like `Nish Likottôsed` appears intact rather than as `Likott?sed`

## Phase 9 — the autopsy

Needs **something to die**, ideally violently.

- [ ] every `unit_death` carries an `autopsy` block
- [ ] `autopsy.wound_count` is non-zero for a combat death
- [ ] **`last_wound.body_part` resolves to a readable word** ("head", "left
      lung") rather than null. This is the riskiest chain in the change —
      four hops through `body_plan.body_parts[].name_singular[0].value` —
      and it is the most likely thing to be silently nil.

### The one genuinely in doubt

- [ ] **`marked_for_slaughter` is still `true` at the moment a butchered
      animal dies.**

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

- [ ] does `cause_source` ever read `incident`?

  `incident.death_cause` is a second copy of the cause on a record we were
  already fetching. Whether it's ever populated when `unit.counters.death_cause`
  is not was unknown when it was added — this is the measurement, and a
  `SKIP` forever is itself the answer (the fallback is useless, drop it).

## Phase 7 — announcements

**Already verified**, kept for regression. `session_Dangledmines_425.jsonl`
showed 757 of 779 lines as `report` events including `GHOST_ATTACK`,
`STRESSED_CITIZEN` and `CAVE_COLLAPSE`, and the verifier still passes it on
older logs (11 report types, 8 non-combat).

---

## After the playtest

1. `python -m analysis.verify_playtest`
2. For each `FAIL`, the detail line says what it implies — they're written
   as findings, not error codes.
3. For each `SKIP`, decide whether it's worth another session or whether the
   claim should just be marked unprovable and the code simplified.
4. Update the 🟡 phase markers in `README.md` to ✅ for whatever passed, and
   move the corresponding "Not verified" note out of `IMPLEMENTED.md`.
