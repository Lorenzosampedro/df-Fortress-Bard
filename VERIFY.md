# Verify — what to check next time you play

Three phases of Lua changes shipped without ever running. Their checks used
to live as prose scattered through `IMPLEMENTED.md`, which made "verify this
next playtest" a note nobody could act on without re-reading three write-ups.

This file is the short version. The long version is code:

```
python -m analysis.verify_playtest
```

It reads the newest log and reports **PASS / FAIL / SKIP** per
claim. `SKIP` means the fort never exercised it — not a pass. That
distinction is the whole point: "verified" must not quietly come to mean
"didn't crash".

It also detects the log's **vintage** from field presence, so running it
against an old log says "this predates phase 9" instead of reporting four
fake failures.

## Let the game check itself first

`python tools/playtest.py` plays a copy of your last save in a copy of the
game, by itself, in about six minutes, and prints this same report. Your saves
and logs are only read. What it leaves as `SKIP` is what is worth doing by hand.
With `--installed` it sets the copy up as a new player would (phase 24).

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

As of the third playtest (2026-08-08, 17,950 events) **every check has been
exercised at least once** — artifacts, butchery, combat, deaths and accented
names all turned up. What remains is not "make it happen in the game" but
"fix what happened": the engraved scene on an artifact still doesn't resolve
(see phase 10), and `damaged_parts` is present but not discriminative.

### If you edited the Lua since the last world load

The running script is whatever was on disk when it last executed — editing
the file changes nothing until it runs again, and the verifier will keep
reporting the old vintage while you assume you're testing the new build.
**You do not need to restart DF.** Run `fortress-logger` again in the DFHack
console: handlers are named-key assignments so they're replaced rather than
stacked, the snapshot generation counter retires the old timer,
`report_log_seen` is cleared and re-baselined so nothing double-reports, and
the old run's log is closed with its `session_ended`, and a new file is opened
carrying the current `logger_version`. The verifier grades that newest file.

What a reload **cannot** do is backfill. `artifact_image` fires off
`ITEM_CREATED`; an artifact created under the old build is gone for good.
Reload first, then go make the thing happen.

If you play more than one fort, it grades whichever log is newest by
modification time. Pass a path explicitly to pick a different one.

---

## Before anything else: does the script still load?

The tests parse and run the scripts in DFHack's own Lua, against a fake game
(`tests/luahost.py`). That rules out syntax errors, not wrong guesses about
what the real game holds.

- [ ] DFHack console shows `fortress-logger: loaded, version 18` on load
- [ ] and, just before it, `all N captures work`. `OFF until fixed: …` names
      what does not; everything else is still logged
- [ ] no red error text in the console or `stderr.log`

If it fails here, nothing else in this file matters.

---

## Logger 19 — the map itself (PLAYED 2026-12-22)

Played by script in the real game on a copy of Dangledmines.

- [x] The file agrees with a second, separately written reading of the same save:
      explored or not, tiletype, water and magma, on all 1,590,654 explored tiles
- [x] 4.0 ms a frame, 22 at worst, 8 to 16 s of reading in all, paused and playing
- [x] The full playtest, eight days: 28 PASS, 0 FAIL, 6 SKIP
- [ ] You do not notice it: play normally for the first half minute after loading
- [ ] An embark of another size, and one with no volcano

---

## Logger 18 — sittings, lives, and captures that fail alone (PLAYED 2026-12-22)

Played by script in the real game, DF 53.17 with DFHack 53.17-r1, on a copy of
Dangledmines (60 dwarves). Nothing here is left for you except the last line.

- [x] All 16 captures work, none untested
- [x] The record follows an autosave, a save-as, a killed game, a quit without
      saving and a re-run of the script: every sitting names its true parent
- [x] Deaths in unsaved time are not told
- [x] Family: 31 of 31 spouses, mothers and fathers agree with
      `unit.relationship_ids`, a field the logger does not read
- [x] Six dwarves killed by olm spears: the body and the world's record name
      the same weapon each time, and the record names the killer
- [x] `fort_wealth`: the first seven parts add up to `total` exactly
- [x] `fort_wealth` is what the game shows: all nine figures agreed, 2026-12-22,
  on a copy. Point at the fort's name, top left, to see them. The game shows
  guesses ("2000 ?") until the broker is good at appraising, so a mismatch there
  says nothing about the log.
- [x] `citizen_census` moods are the counts in the game's top bar, all seven
- [x] First sweep 31 to 47 ms
- [ ] An adventurer opens no log. Tested only against the fake game

To repeat it, after a DFHack update above all:

```
python tools/playtest.py
```

---

## Repo flattened — `LOG_DIR` moved (NEW, unrun)

The repo was flattened on **2026-08-11**: everything under
`df-Fortress-Bard/df-fortress-logger/` moved up to `df-Fortress-Bard/`. So
`LOG_DIR` in `fortress_logger_common.lua` changed, and **DFHack was running
at the time** — the session open then kept writing to the old path, and the
old `logs/raw/session_Dangledmines_425.jsonl` could not be moved with it.

- [x] `dfhack-config/script-paths.txt` points at the new
      `.../df-Fortress-Bard/dfhack_script` (no `df-fortress-logger` segment)
      — done 2026-08-11, verified all 7 `.lua` files resolve under it, and
      that no stale symlink or copy in `hack/scripts/` can shadow them
- [x] `df-Fortress-Bard/df-fortress-logger/` emptied — the two stranded logs
      were recovered (see below)
- [ ] **DFHack restarted**, so both the script path and the new `LOG_DIR` are
      read. Neither takes effect until then.
- [ ] a **new** session file appears in `df-Fortress-Bard/logs/raw/` on world
      load, and grows as you play

**Two logs were stranded in the old folder and had to be recovered by hand**,
because the DFHack process running at the time had already read the old
`LOG_DIR` at load and kept writing there:

- `session_Dangledmines_425.jsonl` (19 MB, 68,570 lines) — moved intact,
  byte count and line count checked on both sides.
- `session_The_Portentous_Domain.jsonl` — a **second file of the same name**
  appeared in the old folder after the first had already been moved, since
  the logger recreated the path it could no longer see. Same fort
  (`fort_entity_id` 425, save `region4`); 15 lines in the moved copy ending
  spring 118, 2 lines in the stranded one ending winter 118. Concatenated
  in that order, which is exactly what would have been on disk had the file
  never moved, and re-checked: 17 lines, all parsing as JSON.

The general lesson, worth keeping: **`LOG_DIR` is read once at script load,
so editing it while DF is running changes nothing and silently splits the
log across two paths.** Close the game before moving the log directory.

**There is deliberately no `verify_playtest` assertion for this**, unlike
every other Lua change. That tool reads the newest log *in* `logs/raw`, so if
`LOG_DIR` were wrong it would have nothing to read at all — the check would
have to be "did this tool find anything", which is every other check's
precondition rather than a claim of its own. The script also prints
`LOG_DIR does not exist or is not a directory` at load time if the path is
bad, which is a louder and earlier signal than a post-hoc assertion.

The failure mode to actually watch for is subtler than a missing directory:
the old path **still exists** until you delete it, so a stale
`script-paths.txt` would load a stale copy of the scripts writing to a stale
folder, and everything would look completely normal. Deleting the old folder
is what makes that impossible rather than merely unlikely.

---

## Phase 8 — artifacts

Needs **an artifact to be created** during the session. A strange mood is
the usual route; a legendary craftsdwarf helps.

- [x] **CONFIRMED 2026-08-08** — 2/2 artifacts enriched. One cave spider
      silk shoe carried `material` plus 10 improvements (CLOTH, THREAD,
      BANDS, SPIKES in silver / peach wood / plum wood / almandine) where a
      pre-phase-8 log would have held the name and nothing else.
- [x] **CONFIRMED 2026-08-08 — it fires.** After zero events in the
      project's history, one `artifact_image` line was written. The
      traversal fix and the always-write change both work.
      **The scene itself did not resolve** — see phase 10 below. That is a
      separate defect, and the only reason it is visible at all is that the
      event now writes even when it fails.
- [ ] `art_description` on a statue, figurine or slab artifact *(rarer —
      don't wait for it)*

## Phase 8 — encoding

Needs **a dwarf with an accented name** to appear or die. Common enough not
to plan for.

- [x] **CONFIRMED 2026-08-08** — the session is valid UTF-8 end to end, and
      `Nish Tobulatár "Canyondye", Ghostly Dwarven Child` came through
      intact. `dfhack.df2utf` in `encode_event` works. Re-confirmed on the
      second playtest: 8 accented names in one sitting, e.g.
      `Reg Dastotrìthar "Swordtrammels", Fishery Worker`.

## Phase 9 — the autopsy

Needs **something to die**, ideally violently.

- [x] **CONFIRMED 2026-08-08** — 62/62 deaths carried an `autopsy` block.
- [x] **ANSWERED — permanently no.** `autopsy.wound_count` is 0 even for
      violent combat deaths, because `unit.body.wounds` is freed during
      death cleanup before the hook fires. This is not a bug to chase; the
      field is kept only as a canary, and phase 10's `damaged_parts` is the
      replacement. `last_wound` was removed with it — don't look for it.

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

- [x] **ANSWERED 2026-08-08 — yes, and it is the primary source, not a
      fallback.** Across 62 deaths the split was `incident: 44` against
      `unit_counter: 2`. Dropping it would have cost 44 of 46 known causes.
      Original reasoning:

  `incident.death_cause` is a second copy of the cause on a record we were
  already fetching. Whether it's ever populated when `unit.counters.death_cause`
  is not was unknown when it was added — this is the measurement, and a
  `SKIP` forever is itself the answer (the fallback is useless, drop it).

## Phase 10 — what the body shows

`unit.body.wounds` is empty by the time `onUnitDeath` fires (confirmed
2026-08-08: two troglodytes with shattered skulls, `wound_count` 0 on both).
Route A reads `body.components.body_part_status` instead — body *state*
rather than an event list, so it should survive for the same reason blood
does. That was an argument, not evidence. **It is now evidence.**

- [x] **CONFIRMED 2026-08-08 — the field survives.** 25/25 deaths carried
      `damaged_parts`. `body_part_status` is readable at `onUnitDeath`.
- [x] **CONFIRMED 2026-08-08** — each entry's `part` resolves to a readable
      word (`upper body`), not an index. The four-hop
      `body_plan.body_parts[].name_singular[0]` chain was the single most
      likely thing to come back nil in the whole change, and it holds.
- [x] **FAILED 2026-08-08 — the data is not an injury signal.** This is the
      check that mattered and the verifier never asked it:
      - `missing` is set on **89 of 89 parts on every dwarf and troglodyte
        death**, no exceptions. It does not mean "severed" at this point.
      - the part count is a **species constant** — dwarf 89, olm man 50,
        llama 43, troll 93 — so four cage-trap deaths look identical to a
        dwarf run through with a spear.
      - `bone_loss`/`organ_loss`/`bone_damage` **do** vary (0–76 parts), so
        signal exists; whether it separates causes is unmeasured.
- [x] **FIXED 2026-08-10 — and it took both halves.** `missing` is gone from
      `curate._INJURY_SEVERITY` (see GOTCHAS), and the injury clause no
      longer waits for DF to name no cause at all. The two were one bug:
      of the 78 damaged deaths in the Dangledmines log, **62 had a cause and
      the 16 that did not were all butchered llamas carrying no flag but
      `missing`** — so dropping `missing` alone would have changed zero
      lines of real output. The clause now renders where DF named a
      *killing* (`STRUCK_DOWN`/`BLEED`/`SHOT`/`MURDER`/`TRAP`) or named
      nothing, and stays quiet for a circumstance (`DROWN`, `CAVEIN`,
      `OLD_AGE`, `HUNGER`), where cumulative body damage really would be an
      old scar described as a cause.
- [x] the account reads e.g. *"died, slain by a goblin — the head shattered"*
      **It does now, read off the real log rather than asserted:**
      ```
      Reg Dastotrìthar "Swordtrammels", Fishery Worker was struck down,
        slain by an olm man — the right and left upper arms shattered and
        the right and left lower arms shattered.
      Wild Boar bled to death, slain by a dwarf — the heart shattered and
        the liver shattered.
      Pond Grabber was struck down, slain by a forgotten beast — the guts
        torn open and the body mangled.
      Dolek, Giantess was struck down, slain by an olm man — the right and
        left lower arms shattered and the right hand shattered.
      Mule (tame) died of old age.          ← circumstance, stays quiet
      Domas Athelmuzish "Ringmartyred", Peasant bled to death, slain by an
        olm man.                            ← nothing severe, stays quiet
      ```
      Three prose defects were visible in that output on the first read and
      are fixed, each with a test:
      - **the left/right stutter.** DF's body plans are symmetric, so a blow
        that shatters one arm usually shatters its twin and the two-injury
        cap spent both slots on one limb — 9 of 78 deaths, plus the eyes,
        lower arms and front legs. `_merge_symmetric` collapses a pair that
        differs by nothing but the side word, so the same cap now reaches
        four parts (see Dolek above, where the freed slot named a third).
        Parts differing by more than the side stay separate.
      - **bathos.** Ranking always yields *something*, so a dwarf whose worst
        injury was a fractured finger read *"— the fourth finger, right hand
        fractured and the first toe, right foot fractured"*. `_SEVERE_FLAGS`
        now gates the clause on catastrophic tissue loss appearing somewhere
        on the body. Drops exactly 2 of 56 lines, keeps 54.
      - **`"slain by a olm man"`.** A literal article, pre-existing, and only
        loud once the clause put the phrase mid-sentence. `_article` handles
        the vowel-letter/consonant-sound cases DF actually has (a unicorn, a
        one-humped camel).
      - **naming two parts of a body broken everywhere.** Three dwarves died
        with `bone_loss` on 76 of 89 parts and read as two shattered arms —
        an arbitrary sample of a corpse with no undamaged parts left to pick
        from. Above `PERVASIVE_DAMAGE_FRACTION` the clause states the extent
        instead: *"most of the body shattered"*, 12 of the 54 rendering
        deaths. The 0.6 threshold sits in an **empty band in the real data**
        — twelve deaths at 0.82–1.00 of the body, and the next one down at
        0.46 — so it reads a shape rather than being fitted to one. A second
        condition (`severe_parts > MAX_INJURIES_NAMED`) guards the case
        where the fraction's assumption breaks: it holds only because
        `damaged_parts` lists the *whole* body, which is true only because
        `missing` is universal.

**Route A is not the settled answer it looked like.** `onUnitAttack` (route
B in `IMPLEMENTED.md`) goes back on the table — it is the noisiest hook in the API
(~22,130 landed strikes on one measured fort), but it is the only source
for an actual killing blow. Reading the body still costs nothing and still
covers non-combat deaths, so this is a "both, for different questions"
situation rather than a straight swap.

- [x] **The verifier has a discrimination check — `Phase 10 — damage
      discriminates`, added 2026-08-10.** The two checks above ask whether
      the field is *present* and whether a part resolves to a readable word.
      Both were true, both went green, and the data underneath could not
      separate a butchered llama from a dwarf run through with a spear. Same
      failure shape as the NaN bug: the signal was there and nothing was
      measuring it.

      It reads, per flag, the share of **bodies** carrying it and the share
      of each body's **parts** — coverage per creature, not a raw total,
      since part counts are a species constant and a flag tally otherwise
      says more about which animals died than about what happened to them.
      A flag at ≥98% on both is a constant, and a constant fails unless it
      is listed in `KNOWN_CONSTANT_FLAGS` **with its measurement**. There is
      a second failure arm for the case where every flag present is a
      recorded constant — no single flag is wrong and the data still says
      nothing.

      Verified to fail, not just assumed to: with the finding removed from
      `KNOWN_CONSTANT_FLAGS`, it reports
      `'missing' is set on ~every part of ~every body (78/78 deaths)` on the
      whole Dangledmines fort, and 4/4 on the last session alone. As shipped
      it PASSes — *because the constancy is now recorded*, which is the
      distinction the allow-list exists to draw. The allowed constants are
      printed in the PASS line every run, so they can never go quiet the way
      the 33-of-357 announcement whitelist did.

      Pinned by `tests/test_verify_playtest.py`, including the phase-10
      shape specifically: `bone_loss` genuinely varied 0–76 parts, so a
      naive "is there any signal here" check would have gone green while the
      flag the account ranked *first* was a constant.

## Phase 10 — artifact_image always writes

The event now fires whenever an `ART_IMAGE` improvement exists, carrying
`resolved` and `unresolved_reason` when the scene can't be read. Silence
used to mean both "no engraving" and "couldn't read the engraving".

- [x] **CONFIRMED 2026-08-08** — a line appeared for an artifact whose scene
      could not be read. Under the old code that was silence, and silence
      was indistinguishable from "this artifact has no engraving".
- [x] **CONFIRMED 2026-08-08 — and it paid for itself immediately.** The
      line read `resolved: false`, `unresolved_reason: "lookup_raised"`,
      `image_id: -1`, `image_subid: -1`. That is a diagnosis, not an error
      code: `df.art_image.find(-1, -1)` raised because `-1` is DF's "none"
      sentinel, so the lookup is fine and the *ids* are the problem.

### ANSWERED 2026-08-08 — and it was two bugs, not one

`probe-artifact-image` over 133 artifacts killed both candidate theories and
found a pair of independent defects:

1. **The ids are assigned *after* creation.** Bracelet 141193 logged
   `image_id: -1` from the hook; the probe read `image.id=3 image.subid=173`
   off the *same* `improvement[0]` later. The engraved scene is therefore
   **not capturable at `onItemCreated` at all** — a lifecycle problem, not a
   traversal one. It needs a deferred re-read (the once-per-in-game-day
   snapshot loop is the natural home) or the artifact census.
2. **`df.art_image.find(id, subid)` is the wrong accessor.** It raised on
   **every one of ~40 valid id pairs** — not one success. `image.id` only
   ever took values 0–3 across all 133 artifacts while `subid` ran to 499:
   that is a chunk id plus a member index, matching the `original-name`
   attributes (`art_image_chunk_id` / `art_image_chunk_member`). Phase 10
   swapped out the hand-rolled `df.art_image_chunk.find(id).images[subid]
   .art_image` traversal for this; the swap was the regression.

Neither was visible before, because bug 1 fed `-1` into bug 2 and the
`lookup_raised` reason covered both.

- [x] **SETTLED 2026-08-08 by head-to-head measurement.** Running both
      accessors over the same 54 ART_IMAGE improvements:
      **`df.art_image.find(id, subid)` resolved 0. The chunk traversal
      resolved 39.** Restore
      `df.art_image_chunk.find(id).images[subid].art_image`.
- [x] **ANSWERED 2026-08-09 — chunk residency is transient.** The evidence,
      including two wrong readings worth remembering:
      1. probe resolves **39 of 54**, failing only on chunks 0 and 1 — read
         at the time as "old chunks live on disk". One sample, one moment.
      2. minutes later, byte-identical code: **0 of 54**, chunks 2 and 3
         now failing too.
      3. **control — a save predating all probing: also 0 of 54.** So the
         probe did not cause it, and the earlier suspicion of its malformed
         `getName` call was wrong.

      The distinguishing feature of run 1 is *what the game had just done*:
      it followed `strangemood --force` completing and DF announcing new
      artifacts. Residency tracks **when DF last needed the chunk**.

      Residency is now measured by calling `df.art_image_chunk.find()` over
      ids 0–15, not by reading a container. Two container guesses failed —
      `world.art_image_chunks` exists but `#` raises on it, and
      `world.world_data.art_image_chunks` doesn't resolve — and an
      always-empty census briefly got written up as proof of absence.

- [x] **DEMONSTRATED 2026-08-09 — residency is caused by DF doing artifact
      work, and everything downstream works once it holds.** Directly
      before: `chunks resident now: NONE`, 0 of 54 resolved. Then
      `strangemood --force`. Directly after: `chunks resident now: 0, 3`,
      and **exactly** the 16 images living in chunks 0 and 3 resolved, all
      others still `chunk not found`. Cause and effect, in one step.
- [x] **The render path works.** First engraved scene ever read by this
      project: **`the primeval fire`**. `getName` with the logger's existing
      signature needs no change — the earlier `getName raised` was the
      probe's argument-order bug, now fixed.
- [x] **Re-confirmed on a brand-new artifact.** The buckler that mood
      produced (item 141771) carries three ART_IMAGE improvements, all
      reading `-1`. Ids lag creation; this is not an artefact of old saves.

#### The design this points at

Two independent conditions, decaying in opposite directions:

| | at `onItemCreated` | shortly after | days later |
|---|---|---|---|
| improvement image ids | `-1` | populated | populated |
| chunk resident | yes (DF just made it) | probably | **only if DF touches it again** |

A single deferred read has to land where both hold, and the width of that
overlap is unknown. **A retry is strictly better than a guessed delay**, and
the machinery already exists: the once-per-in-game-day snapshot loop can
re-attempt any artifact whose scene has not been captured yet, and emit
`artifact_image` the first time it succeeds. Cost is trivial (a few dozen
`find` calls per in-game day, on a loop that already walks the fort), it
needs no tuning, and it converts a narrow window into "eventually, whenever
DF next has that chunk open" — which the run above shows happens naturally
every time a mood completes.

- [x] **CONFIRMED 2026-08-10 — the overlap is real and was caught
      happening.** A day after the previous test, residency had decayed back
      to `NONE` (0 of 54), so transience is the steady state rather than a
      one-off. Another forced mood brought chunks 0 and 3 back. Then, across
      two probe runs *inside that same window*, the buckler created by the
      previous mood went from `id=-1` on all three of its ART_IMAGE
      improvements to `id=3, subid=178/179/180`, all three resolving —
      sentinels 5 → 2, resolved 16 → 19. **The ids fill in while the chunk
      is still resident**, which is exactly the overlap the fix needs.
## Phase 11 — reading the engraving (VERIFIED 2026-08-10)

**It works.** First playtest after the change, `logger_version 11`:

```
[PASS] Phase 8  — artifact_image fires    44/46 resolved (was silently 0 for
                                          the whole project)
[PASS] Phase 11 — -1 id is no_image_id    2/46 -1 ids recorded as no_image_id
[PASS] Phase 11 — deferred scene retry    44/44 scenes came from the retry,
                                          across 22 artifacts (best: 5
                                          improvements on one)
```

- [x] `Phase 11 — deferred scene retry` **PASS.** The headline claim, and the
      strongest possible form of it: **44 of 44 resolved scenes came from the
      sweep, none from the creation handler.** The retry is not a fallback
      here, it is the only thing that works — exactly as the two-decaying-
      conditions table predicted.
- [x] `Phase 11 — -1 id is no_image_id` **PASS.** 2 of 46 improvements are
      genuinely imageless and now say so instead of blaming the accessor.
- [x] `Phase 8 — artifact_image fires` **PASS.** The restored chunk traversal
      does its job: `df.art_image.find(id, subid)` measured 0 of 54,
      `df.art_image_chunk.find(id).images[subid].art_image` now 44 of 46 live.
- [x] **More than one scene per artifact.** Best was **5 improvements on one
      artifact** — the cave spider silk coat the spec was written around. The
      old handler `break`ed on the first and would have dropped four.
- [x] **`properties` render.** Listed as *unverifiable until playtest* since
      the property path had never once produced a string. It does:
      *"Geshud Relicecru is making a plaintive gesture and Tulon Lancedorgans
      is striking a menacing pose."*
- [x] **The account reads right** — after three fixes that only reading it
      revealed. All three are in GOTCHAS with the real strings:
      DF's rendered text arrives pre-punctuated and padded (`"...laboring.  "`
      became `"...laboring.  . It commemorates"`); two clauses glued with a
      full stop before a lowercase `and`; and two different images of the
      same subject printing the same sentence twice.
- [x] **The scene sits under its artifact.** Confirmed on the crown made
      during the session — its two scenes render beneath its own line, while
      the 21 artifacts read off the back catalogue get `✦ The engraving on …
      was read.` headings of their own.
- [x] **The sweep does not become a treadmill.** It re-emits every reachable
      scene every sitting, which is right for a log and would have reprinted
      21 engraving blocks at the top of every session forever. Fixed with a
      whole-fort index; see GOTCHAS.
- [x] **MEASURED 2026-08-10 — the sweep is free.**

      ```
      fortress-logger: first artifact sweep 0 ms (135 artifacts, 17 scenes read)
      ```

      `getTickCount()` has millisecond resolution, so 0 means **under 1 ms**,
      not literally nothing — the measurement's floor, not the sweep's speed.
      That is the *first* sweep, the worst case, walking 135 artifacts and
      writing 17 events, against a ~10 ms frame budget. There is nothing here
      to optimise and no reason to revisit unless a fort gets an order of
      magnitude more artifacts. Note this is the cost *after* making the
      `getReadableDescription` name lookup lazy; before that it ran for every
      artifact on every sweep regardless of whether anything was emitted.

- [x] **The retry accumulates, which is the design's whole claim.** Resolved
      scenes per sitting on this fort: **44, 44, 27, 55, 28** — never the
      same set twice, because chunk residency is transient and depends on
      what DF happened to need. The **union is 55 distinct scenes**, and one
      sitting caught all 55 at once.

      Better still, it was caught working *within* a single session: the
      console reported **17 scenes on the first sweep** and that sitting
      ended having resolved **28**. Eleven more were picked up by later
      sweeps as DF loaded those chunks during play. A guessed delay from the
      creation handler gets one attempt at a window of unknown width; this
      gets one per in-game day, forever, and the coverage only grows.

- [x] **The instrumentation itself (superseded note kept for the reasoning).**
      It prints
      to the DFHack console only when it exceeds `SWEEP_SLOW_MS` (20 ms,
      twice the ~10 ms frame budget):

      ```
      fortress-logger: artifact sweep took 84 ms (frame budget is ~10)
      ```

      **Silence alone is not the pass.** A first attempt threshold-printed
      only, and a session came back with no console lines at all — which
      cannot distinguish "the sweep is fast" from "the build with the timing
      in it never ran". Editing the Lua does nothing until the script
      re-executes, and this change altered no payload, so `LOGGER_VERSION`
      could not move and the verifier had no way to date the build. Exactly
      the trap GOTCHAS records for the art_image residency census: an
      instrument that can only ever return "nothing" agrees with every
      hypothesis of absence.

      So the first sweep of **every session** now prints unconditionally:

      ```
      fortress-logger: first artifact sweep 61 ms (134 artifacts, 44 scenes read)
      ```

      That line is the positive reading that makes a later silence mean
      something. **Seeing it is how you know the running build is current** —
      and the first sweep is the worst case, since it resolves everything
      reachable and later sweeps skip it. After that, silence really is the
      pass, and a `took N ms` line in the steady state is the finding.

      Two different numbers, and only one matters long-term: the **first**
      sweep of a session resolves every scene it can reach (44 on the first
      real run) and every sweep after skips them, so expect at most one slow
      line near session start and nothing after. A slow line in the *steady
      state* is the real finding — that is the cost that grows with the
      fort's artifact count.

      For a number rather than a threshold, drop the `elseif` and print
      unconditionally for one session. If you ever put a timing in the
      *log* rather than the console, **integers only** — `json.encode` uses
      the machine's locale decimal separator, so `37.815` is written as
      `37,815` on this box and the JSONL stops parsing (GOTCHAS).

      One cost was removed before measuring rather than measured and then
      removed: `getReadableDescription` was being called for every artifact
      on every sweep, before the skip predicate, to build a name only used on
      payloads actually emitted. It is lazy now, so a fully-read artifact
      costs its `is_instance` checks and nothing else.

- [x] **Retry built.** Design agreed: re-attempt on the existing daily
      snapshot for any artifact whose scene isn't captured yet, rather than
      a timed re-read from the creation handler. The retry needs one thing
      the creation-time event did not: the envelope timestamps when the
      scene was *read*, not when the artifact was made, so the payload must
      carry the creation reference or the account will date artifacts
      wrongly. Spec (with sample output) in `IMPLEMENTED.md`.

### Remaining work on this, in order

1. **Restore the chunk traversal** in `fortress-logger.lua`. This is settled
   regardless of the timing question — 39 successes against 0 is not close.
2. **Settle the chunk-lifetime question before choosing where the read
   goes.** The ids don't exist at `onItemCreated`, so the read must move —
   but if chunks are only loaded briefly, the snapshot loop may find nothing
   and the whole approach may be unworkable. Do not build the deferred read
   until the probe has shown a loaded chunk set at two different moments.
3. **Record a `-1` id as `no_image_id`, not `lookup_raised`.** Two of the 56
   improvements still read `-1` long after creation, so "DF has no image
   here" is a real state — the same distinction phase 9 drew for
   `death_cause`, and the reason the current message is misleading.
4. **Re-run the probe to confirm a scene renders end to end.** Round 2
   reported `getName raised`, which was the *probe's* error, not the
   logger's: it passed the image as `getName`'s second argument for
   elements, where only properties take it. The probe now copies the
   logger's `render` helper verbatim so it tests what will actually ship.

## Phase 12 — `hist_figure_id` on `unit_death` (NEW, unrun)

Needs **a dwarf to die**. Any citizen will do; an animal will not.

One field: `unit.hist_figure_id` (`df.unit.xml:3002`, `ref-target=
'historical_figure'`, top level inside struct-type `unit` opened at `:2607`)
on the `unit_death` payload, `nil` when it is `-1`. `LOGGER_VERSION` 11 → 12.

**Why this one is urgent rather than merely useful.** A memorial slab
records a *historical figure* (`item_slabst.topic`), and `unit_death`
records a *unit*. With no shared key a tombstone cannot be joined to the
death it commemorates — and unlike a bare `race` id, which
`dump-creature-raws` can still resolve afterwards, **this cannot be
backfilled at all**: turning a unit into a histfig needs the running game,
and a finished log holds only an integer. Every dwarf who dies before this
field ships is permanently unjoinable, so the cost of not having it is
measured in graves per session played.

- [ ] `Phase 12 — death carries a histfig` **PASS.** At least one death
      carries a real id, and every citizen death does.
- [ ] A **FAIL naming personal names** is the serious one: DF names
      historical figures, so a named unit dying with no id means the field is
      not being read — and those deaths are already lost.
      *(Corrected before it ever ran. This arm first keyed on `is_citizen`,
      which is `False` on every death this project has logged — 624 of 624,
      all 81 dwarves included — because a dead unit is no longer a member of
      the fort. It was an arm no data could reach. See GOTCHAS.)*
- [ ] A **FAIL naming `-1`** means the sentinel is being written instead of
      omitted. That is worse than absence: a `-1` join key matches every
      anonymous animal to every other one.
- [ ] A **SKIP** here means only animals died. Not a pass — the field is
      genuinely absent for wildlife and livestock, so the check has seen
      nothing.

## Phase 13 — the cemetery (VERIFIED 2026-08-10)

**It works, and the fort had 57 graves waiting.**

```
[PASS] Phase 13 — memorial slabs found     57 memorial slabs, 57 naming a
                                           historical figure
[PASS] Phase 13 — the engraving has text   57/57 stones carry text
[PASS] Phase 13 — a grave joins a death    4/57 on hist_figure_id, 6 more
                                           via the unit_id bridge
```

- [x] **The engraving resolves — and is a biography, not a label.** The one
      genuine unknown in the phase. `item_slabst.description` holds the
      whole epitaph: *"In memory of Tulon Kûbukinash / Born 95 / Struck down
      by the dwarf Zan Perplextombs with a bronze pick in the year 100 /
      Slayer of Geshud Relicecru / Lover of The Steel of Saffron"*.
- [x] **DF separates its lines with `" / "`, never a newline.** Zero
      newlines across 57 stones, up to 379 characters. The first renderer
      split on newlines alone and printed each epitaph as one enormous line.
      Fixed, with the real string pinned as a test fixture. **This is the
      phase's lesson repeating**: the capture was right, the composition was
      not, and only reading real output showed it.
- [x] **The ledger line was echoing the stone.** DF's text already names the
      cause, the killer, the weapon and the year, so restating it underneath
      was a worse-worded repeat. It now adds only the season and the fact of
      being in the log. Not a bug a test could have found — both lines were
      individually correct.
- [x] **The `unit_id` bridge works, measured 39 of 39.** Over the fort's
      whole history the Bard joins **39 of 57 graves**, and every one
      cross-checks by name (the stone's `topic_name` against the death's
      own `name`). Only 4 join on `hist_figure_id`; the rest are dwarves who
      died long before that field existed. This was logged as an open
      question and is now answered yes.
      - **The verifier under-reports this on purpose.** It grades one log
        file, while a fort's history is often spread over several — hence
        `4 + 6` there against `39` in the Bard. Its number is a floor, not
        a ceiling; `python -m bard --fort` is the real count.
- [x] **`use_mode` is `PERM` on all 57**, confirming the decision not to
      filter on it (the type check `df.item_slabst:is_instance` was used
      instead, since guessing wrong there yields a silently empty cemetery).
- [ ] **Still unexercised: a grave for someone who died under
      `logger_version 12+`.** All 57 stones predate it. Memorialise a dwarf
      who died recently and the `hist_figure_id` count should rise.
- [ ] **Still unexercised: `Secrets` and shop-sign exclusion.** No stone in
      this fort was either, so the filter has never had to reject anything.
      A `Bone Carver Shop` sign appearing as a grave is what failure looks
      like.

### The original checklist, kept

## Phase 13 — the cemetery (as specced)

Needs **a memorial slab engraved AND built**. Engrave one at a craftsdwarf's
workshop (`Engrave memorial slab`, pick a dead dwarf), then place and build
it. An engraved slab sitting in a stockpile is not a grave and will not be
captured — that is decision (a), enforced by sweeping
`world.buildings.other.SLAB` and requiring `building_flags.exists`.

Read the result with `python -m bard --fort`, or the new **State of the fort**
tab in the TUI.

- [ ] `Phase 13 — memorial slabs found` **PASS.** FAILs if a captured slab
      is not `Memorial` (the filter leaked and the cemetery is filling with
      `Bone Carver Shop` signs — most of `slab_engraving_type` is shop
      signage) or carries no `topic_hf_id`.
- [ ] `Phase 13 — the engraving has text` **— the one that matters.**
      **Nobody has ever seen what `item_slabst.description` contains.**
      `art_description_of` reads that exact field but only from
      `onItemCreated` behind `item.flags.artifact`, and ordinary memorial
      slabs are not artifacts, so that path has never once fired on a real
      tombstone. There is no DFHack script that touches slabs either.
      A FAIL is a **finding, not a bug**: it means the engraved text is not
      a usable source and the cemetery must compose its lines from
      `topic_name`/`topic_died_year`, which are already on the payload.
      The PASS line prints the string and its line count — **read it**, and
      if it reads badly say so. Fixing the prose is a Python edit against
      logs already on disk; only the capture had to be right first.
      *(This supersedes the stale phase-8 box about `art_description` on a
      slab artifact, which was waiting on a rarity while every real
      tombstone went unlogged.)*
- [ ] `Phase 13 — a grave joins a death` **PASS.** Graded over the whole
      file, not the last session: slabs re-emit every sitting but the dead
      are spread over the fort's whole history. A SKIP is expected until
      somebody dies *and* is memorialised under `logger_version 12+`.
      The detail line separates the two join keys — `hist_figure_id` (the
      real one) and the `historical_figure.unit_id` bridge, whose survival
      for a long-dead figure is unknown and is being measured here.
- [ ] **The first-sweep console line changed shape** and now covers both
      sweeps. Seeing it is still how you know the running build is current:
      ```
      fortress-logger: first sweep 3 ms (135 artifacts, 17 scenes read; 9 slabs, 4 memorials logged)
      ```
      `9 slabs` counts every erected slab walked, `4 memorials` the ones
      actually written — the gap is shop signs and `Secrets`.
- [ ] **Read the cemetery, don't just grade it.** The panel is the whole
      point and no check can tell you it lands. Specifically worth looking
      at: does a tombstone read as one inscription or as disconnected
      fragments; does the ledger line beneath it repeat what the stone
      already said; and does *"N dwarves have died here; M are named in
      stone"* look right against the fort you remember.

## Phase 15 — what the engraving commemorates (NEW, unrun)

**This is the phase most in need of a playtest, because none of it has ever
executed.** Phase 14 (the museum) was pure Python over logs already on disk,
so every number in it was measured. This one adds Lua, and nothing on the
dev machine runs Lua — `pytest` passing proves only that Python renders the
shape it was *told* to expect. If `commemoration_into` writes a different
shape, all 403 tests still pass and the feature is silently dead.

**What it does.** An art image can link a `history_event`, and until now only
the type name and year were logged — "It commemorates a death in the year
100". The sweep now also resolves *who*, mapped onto one shared vocabulary
(`event_subject_*`, `event_actor_*`, `event_object_name`, `event_site_name`,
`event_entity_name`, `event_slayer_race`) across five subtypes.

**Note it is NOT about naming the participants.** The art image's `elements`
already name them — that death renders `['Geshud Relicecru', 'Tulon
Lancedorgans']` today. What the event adds is the *roles* (who killed whom),
the *ids* (for the cemetery join), and the site name for `CREATED_SITE`,
whose elements say only `['the dwarves']`. See GOTCHAS.

- [ ] **`LOGGER_VERSION` now reads 15.** First thing to confirm — the
      verifier's vintage line prints it, and every phase-15 check SKIPs as
      "predates phase 15" if the running build is stale. This is how you
      know DFHack loaded the new file rather than a cached old one.
- [ ] `Phase 15 — commemoration resolved` **PASS.** Graded on scenes that
      carry an event, not all scenes: 47 of 57 on the real fort link no
      event and correctly get nothing. A FAIL here means either
      `commemoration_into` never ran or every subtype present is unmapped —
      and **check the DFHack console for `commemoration resolve failed`**,
      which is printed there and deliberately silent in the payload.
- [ ] `Phase 15 — enrichment is additive` **PASS.** Guards the one
      regression that is invisible in the Bard: if `event_type`/`event_year`
      were displaced, a scene would simply print one sentence less, reading
      as "this engraving commemorates nothing" rather than as a bug.
- [ ] `Phase 15 — engraving joins a grave` — **a SKIP here is expected and
      fine.** It needs a fort that both memorialised a dwarf in stone *and*
      holds an artifact whose engraving commemorates that same dwarf's
      death. Rare, which is exactly why it is worth printing when it lands.
      The Dangledmines log already contains the pairing this was built for
      (the engraving on *The Rhythm of Respect* against Geshud
      Zanegutal's slab), so re-reading that fort with the new script is the
      fastest way to exercise it.
- [ ] **The riskiest single call is `translateName` on a `world_site`.**
      Every other resolver is a call this project already makes daily:
      `getReadableName` on a histfig is what the slab sweep uses, and
      `translateName` on the *fort's own* site is what `fort_identity` uses.
      A site pulled from a history event is the one untested combination.
      If `event_site_name` comes back empty or raises, that is where.
- [ ] **Read a plaque, don't just grade it.** Specifically: does the
      commemoration line hang clearly under the engraving it belongs to on a
      work with SEVERAL engravings (the Boredommiles coat has five), or does
      it read as floating between them?

## Phase 16 — the Overview and the Depths (VERIFIED 2026-08-11)

**All four checks PASS on the first sitting.** What the numbers settled:

| check | reading |
| --- | --- |
| terrain surveyed | 1 region, captioned `Temperate Conifer Forest`, named `The Skinny Jungle` |
| citizens censused | 5 censuses, 60 citizens, stress −100,000 … +97,540 |
| levels sampled | 5 flushes, 141 levels touched, 345 open-air sightings |
| sampling is cheap | **0.27 ms per pass** over 60 passes |

Both genuinely uncertain calls resolved on the first try:
`df.biome_type.attrs[id].caption` returns the readable string, and
`region_map_entry.region_id` does index `world_data.regions` correctly. The
cost is settled too — 0.27 ms × 12 passes is ~3.2 ms per in-game day, in the
same range as the report snapshot's 5.17, and 60 passes over 5 flushes
confirms the 100-tick timer fires exactly 12 times per flush.

**And the run found a bug no check could have.** Temperature rendered as
**"-5528 °C on average"**: `region_map_entry.temperature` is a 0-100 worldgen
slider, not Urists, despite its own df-structures comment saying otherwise.
See GOTCHAS. Fixed; it now prints `temperature 49` alongside its siblings.

**And a second bug, reported by the player rather than by any check: the
level numbers were not the game's.** The Depths called the busiest level
**142**; the fort's own screen calls it **13**. `unit.pos.z` is a raw map
index, DF's UI shows `z + region_z - 100`, and `region_z` was not being
logged, so the offset (−129 here) was unrecoverable. Fixed in
`LOGGER_VERSION 17`; see GOTCHAS. It also retired the surface-datum question
below — DF's own elevations carry depth, so nothing derives a surface any
more.

## Phase 18 — the module split (NEW, unrun, HIGHEST RISK HERE)

**Read this one first at the next playtest.** Every other section in this
file checks whether a *feature* works. This one checks whether the script
still runs at all, and it is the only change in the project's history that
touched all three of the timers, the artifact sweep and the terrain survey
in a single pass without executing once.

`fortress-logger.lua` went from 2,720 lines to 1,860; the artifact, terrain
and census code moved into `fortress_logger_art.lua`,
`fortress_logger_terrain.lua` and `fortress_logger_census.lua`, loaded with
`reqscript`. All session state — the log file handle, `terrain_surveyed`,
`artifact_image_seen`, `memorial_seen`, the level counters — deliberately
stayed behind (see GOTCHAS.md on why a module must not own state).

**What a failure looks like, so you recognise it:**

- *Nothing at all captured.* A module was not installed where DFHack can
  find it, and `reqscript` raised at load. The console says "Could not find
  script fortress_logger_art". This is the likely failure if you installed
  by symlinking individual files rather than the whole folder — see
  `docs/setup.md`, which now says so explicitly.
- *Everything captured except one subsystem.* A function was left `local`
  in its module, so the call raises the first time that path runs. The
  console says "attempt to call a nil value". `tests/test_lua_modules.py`
  is meant to make this impossible, but it reads the text of the files, not
  the running program.

- [ ] **`LOGGER_VERSION` still reads 17.** The split moved code; it changed
      no payload, so a bump would be wrong. If the log says anything else,
      something was edited that should not have been.
- [ ] **The script starts and the console is clean.** Watch the DFHack
      console as the fort loads, not just the log — a raise inside a timer
      prints there and nowhere else.
- [ ] `Phase 18 — split modules reported` **PASS**. This is the check
      written for this phase and it cannot politely SKIP: `fort_terrain`,
      `citizen_census` and `level_activity` all fire on timers rather than
      on anything you do, so for a session of any real length their absence
      is a FAIL. The art module is judged only if the fort actually had a
      decorated artifact, which is stated in the detail line.
- [ ] **The phase 16 checks still PASS** (terrain surveyed, citizens
      censused, levels sampled 12x/day, sampling is cheap). They are the
      per-subsystem view of the same thing and they carry the detail; phase
      18 is the one that refuses to skip.
- [ ] **`Phase 8 — artifact_image fires` and `Phase 11 — deferred scene
      retry` still PASS**, or SKIP for the honest reason (no artifact this
      session). These are the art module's real check, since it is the one
      moved subsystem with no timer of its own.
- [ ] **Play at least two in-game days.** One day is the minimum for the
      daily sweep; two means you see the *second* one, which is what proves
      the timers rescheduled rather than firing once and dying.

If the split is wrong, revert it — it bought maintainability, not
behaviour, so nothing is lost by going back to the single file and trying
again with the console output in hand.

## Phase 17 — levels carry elevations (NEW, unrun)

One field, one check, and the reason it needs a playtest at all is that
`region_z` has never been read by this project.

- [ ] **`LOGGER_VERSION` reads 17.**
- [ ] `Phase 17 — levels carry elevations` **PASS**, and the detail line
      states the offset — it prints what raw z 142 converts to, so you can
      check it against your own screen in one glance.
- [ ] **Then read the Depths and confirm the top row is the level you know
      your fort by.** That is the whole check. A constant offset across a
      whole table is close to invisible: the shape, the ranking and the
      percentages all stay correct, and the only symptom is that the number
      you recognise is missing.

### The original checklist, kept



**Three new censuses, none of which has ever executed.** Same exposure as
phase 15 and one step worse: this phase adds a **second timer**, firing
twelve times an in-game day, and a timer that misbehaves costs frames rather
than data. The Python half is measured (437 tests, and the whole view was
read end to end against a synthesised census over the real fort) but that
only proves Python renders the shape it was *told* to expect.

**What it adds.** `fort_terrain` (once per session: the map's size and the
world regions under it, biomes resolved to captions), `citizen_census` (once
an in-game day: every citizen's raw stress, plus DFHack's own cutoffs),
`level_activity` (twelve passes an in-game day, flushed as one event: where
citizens were, how many held a job, how many stood under open sky).

- [ ] **`LOGGER_VERSION` now reads 16.** First thing to confirm — the
      verifier prints it on the vintage line, and all four phase-16 checks
      SKIP as "predates phase 16" if DFHack loaded a cached old file.
- [ ] **Watch the console on the first sweep.** Two lines are printed
      unconditionally, once per session, and they are the only positive
      evidence the new code ran at all:
      `first sweep N ms (... N regions surveyed, N citizens censused)` and
      `level sampling N.NN ms per pass`. A threshold-gated print cannot
      distinguish "fast" from "never executed" — see GOTCHAS.
- [ ] `Phase 16 — sampling is cheap` **PASS, and read the number.** The
      prediction in `IMPLEMENTED.md` was under 2 ms per pass against a ~10 ms frame
      budget; the Lua logs `sample_ms` so this is graded rather than assumed.
      **If it FAILs, raise `LEVEL_SAMPLE_TICKS`** (fewer passes a day) before
      touching anything else.
- [ ] `Phase 16 — levels sampled 12x/day` **PASS.** The check that matters
      most, because its failure mode is invisible: if `samples` is 1 the new
      timer never fired and the daily sweep sampled alone, which still
      produces a full, plausible table — biased to whatever time of day that
      sweep happens to land on, forever, with nothing in the output to show
      it. A SKIP means nobody was seen outdoors; **send a dwarf above ground**
      and re-run, or every depth label in the section stays absent.
- [ ] `Phase 16 — terrain surveyed` **PASS with a caption**, e.g.
      `'Temperate Freshwater Marsh'`. **The riskiest call in the phase is
      `df.biome_type.attrs[id].caption`** — it is the one lookup here with no
      precedent anywhere in this project (`df.skill_rating.attrs[...].caption`
      in DFHack's own `orders.lua` is the pattern it copies). If it is wrong
      the Overview *silently* declines to write its biome sentence and prints
      the enum key on the data line instead, which is deliberate and which
      you would never notice. The check is what notices.
- [ ] **A SKIP with "no region NAME resolved" is the second thing to look
      at.** `region_map_entry.region_id` is an INDEX into
      `world_data.regions` rather than a findable id (world_region declares
      no key-field), so the lookup verifies `region.index == region_id` and
      falls back to a linear search. If both miss, the region is real and
      unnamed.
- [ ] **Read the Overview, don't just grade it** (`python -m bard --fort`, or
      the third tab). Specifically: does the biome sentence read as a place
      or as a field dump, and does "N in the middle — X above Content, Y
      below it" match what DF's own citizens screen says about the fort?
- [ ] **Save, autosave and save-as** — still outstanding from phase 6 and
      cheap to fold into the same sitting.

## Phase 20 — live follow (five checks PASSED 2026-08-16; one crash, fix NOT REPRODUCED SINCE)

**This one cannot be graded by `verify_playtest.py`, and that is not an
oversight.** Every other claim in this file is about what a log contains, so
a script can read the log and decide. This claim is about *two processes at
once* — a Bard keeping up with a DF that is still running — and nothing in
the log records whether it did. It had to be watched, and it was: Lorenzo
confirmed all five beside a running fort on 2026-08-16.

**Then the app crashed**, which is the part to read before trusting this.

### The crash of 2026-08-16 — dossier, so this can be resumed cold

**Status: fixed by reasoning, not reproduced since, never reproduced on
demand.** Read the "what this does not prove" line before closing it.

**Signature to match, if it comes back.** An `AttributeError` raised from
inside Textual, not from this repo's code, with this shape:

```
textual/app.py         on_event      -> self.screen._forward_event(event)
textual/screen.py:1914 _forward_event-> event.screen_offset - container.region.offset
    locals: container = None
            content_widget = ListItem()
            event = MouseDown(...)
```

The tell is `container = None` next to `content_widget = ListItem()`. Any
other Textual traceback is a different bug and this section does not apply.

**Trigger.** A mouse click into the sittings list (left-hand pane) while a
fort was being followed live. Reported as happening "when I paused the
game", though nothing in the code paths depends on DF being paused — a
paused game stops the log growing, which stops refreshes, so if anything
that is the *quiet* state. Treat the pause as coincidental unless a second
report also mentions it.

**Cause.** `_apply_sessions` called `ListView.clear()` and then re-appended
rows in the same call. `clear()` is deferred, so the old rows were detached
(`parent is None`) while the screen's cached spatial map still pointed at
them; `get_widget_and_offset_at` handed one of those orphans to Textual's
text-selection code, which does `container.region` on the `None` parent
without a guard. Identical hazard to the chart panels — see the
`remove_children()` entry in GOTCHAS — in the one widget that had not been
fixed alongside them. Latent for months; live refresh made it reachable by
skipping `_paint_waiting`, which used to do the clearing a refresh earlier.

**Fix applied.** `_apply_sessions` now compares the rows as text and does
not touch the ListView at all unless they changed (on a live refresh they
almost never do — a row appears once per world load, the refresh runs every
ten seconds). When they do change, `_replace_sessions` clears and then fills
from `call_after_refresh`, so removal completes first.

**Evidence for the fix, stated honestly:**

| | |
|---|---|
| reproduced on demand in the harness | **no** — 4 attempts, all failed |
| observed again after the fix | **no** — one play session, 2026-08-16/17 |
| the *cause* is provably gone | **not asserted by any test** |

Reproduction attempts that failed, so they are not repeated: `pilot.click`
driven through several refreshes; raw `MouseDown` posted into the rebuild
window without a pause; a 25-sitting fixture at real scale; and searching
for orphans with `app.query`, which *cannot* find them — a detached widget
is not in the DOM, so the query walks straight past it. The headless pilot
rebuilds its spatial map too eagerly to hold the window open.

**What this does not prove.** One session without a crash is weak evidence
at best: the original was itself a single occurrence, so the base rate is
unknown and could easily be "once every few hours of play". Absence of the
crash is not evidence the fix worked — it is only the absence of evidence
that it did not.

**If it resurges, in order:**

1. Capture the traceback and check it against the signature above.
2. Note what was clicked and whether a refresh was in flight (the status bar
   reads `◐ LIVE reading …` during one).
3. The cheap containment is `allow_select = False` on the sittings rows — a
   `ListItem` subclass — which disables Textual's selection path for exactly
   the widget that crashed while leaving text selection working on the liner
   notes, where a reader might actually want it. `ALLOW_SELECT = False` on
   the whole app is the bigger hammer if a *different* widget is implicated.
4. Only then look for a third instance of the deferred-removal pattern.

- [ ] **Optional, and the best value here: assert the cause instead of the
      crash.** Call `_apply_sessions` twice with identical sessions and
      assert the ListView holds the *same widget objects* both times
      (compare `id()`). That is the actual new invariant, it is cheap, it
      needs no mouse, and it would fail loudly if a future edit reinstated
      the churn. It would not have caught the original crash — but it does
      stop the fix from being silently undone, which is the realistic way
      this comes back.

### The five checks

Kept as a regression checklist. Run the Bard (`python -m bard`) beside a
fort you are actually playing, on a second monitor or another workspace:

- [x] **It keeps up.** The bar reads `● LIVE` with an event count, and within
      about ten seconds of something happening in the fort — a death, a
      migrant wave — the count moves and the account gains a line. Note
      roughly how long a refresh visibly takes; on the 8-file Dangledmines
      fort it measured 2.6s, and it grows with the log.
- [x] **DF does not stutter.** The Bard is a separate process doing a ~2s
      burst of pandas work every ten seconds while DF is single-threaded on
      a 16-core machine, so this *should* be invisible. Confirmed 2026-08-16:
      the FPS counter held across refreshes. If it ever does dip, that is the
      finding, and the answer is a longer poll interval
      (`live.POLL_SECONDS`), not a smaller read.
- [x] **Nothing appears that shouldn't.** No `UserWarning` text through the
      middle of the UI (torn last lines are routine and are suppressed on
      live reads), no flicker of the account blanking and re-appearing while
      pinned, and no stray characters in the status row. This is also the
      only confirmation that `●◐⏸■○` render in a real terminal — they cannot
      be checked from this machine, and they did.
- [x] **Pausing holds.** Select an older sitting. The bar must change to
      `⏸ paused · N new events · F to resume` and **stay** on that sitting
      while the fort keeps being played. Press `f`; it should jump forward
      to the newest sitting with everything since folded in.
- [x] **The end is noticed.** Save and quit DF. Within ten seconds the bar
      should read `■ the fort was put away`.

**What is still unproven:** all five were confirmed on one fort, on one
machine, at 91,820 events. The interval is fixed at ten seconds while the
rebuild grows linearly with the log (~16 µs/event), so a fort several times
this size eventually spends more time reading than waiting. Nothing breaks
when it does — a tick is skipped while a load is in flight — but the
"updated Ns ago" figure would start climbing, and that is the signal to
raise `live.POLL_SECONDS` rather than to make the read smaller.

The safety claim underneath all of this — that the Bard cannot write to
`logs/raw` — is checked by `tests/test_never_writes.py` on every run, so it
is not a playtest item. If anything ever appears in `logs/raw` that DFHack
did not write, that test has a hole and it is the highest-priority bug in
the repo.

## Phase 7 — announcements

**Verified**, kept for regression. Re-confirmed at real scale on the third
2026-08-08 playtest: **94 report types, 63 of them non-combat**, in a single
17,950-event sitting. The removed allow-list was 33 categories — so roughly
two thirds of that session's variety would have been dropped at the source,
and DF's 10,000-entry report cap means dropped is gone, not deferred.

---

## After the playtest

1. `python -m analysis.verify_playtest`
2. For each `FAIL`, the detail line says what it implies — they're written
   as findings, not error codes.
3. For each `SKIP`, decide whether it's worth another session or whether the
   claim should just be marked unprovable and the code simplified.
4. Update the 🟡 phase markers in `README.md` to ✅ for whatever passed, and
   move the corresponding "Not verified" note out of `IMPLEMENTED.md`.
