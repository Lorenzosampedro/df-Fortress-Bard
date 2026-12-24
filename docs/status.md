# Project status

The phase-by-phase build log: what shipped, what is still open, and what was
found in-game after the fact.

[← Back to the README](../README.md)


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
6. ✅ Naming the fighters — `report_attribution`, so combat is joined to
   real `unit_id`s instead of DF's reassignable job titles. Capture, the
   sparring filter, whole-fort indexes and names on the attribution payload
   are done: 76 of 76 fighters of a real fort are named. See `IMPLEMENTED.md`.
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
   into "eventually". See [VERIFY.md](../VERIFY.md) and [IMPLEMENTED.md](../IMPLEMENTED.md).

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

18. ✅ The Data tab becomes tabs — one sub-tab per chart, plus a race picker
   for the survival curves. Measured on the real fort first: `survival_by_race`
   was drawing **30 Kaplan-Meier curves in one plot** (dwarf n=106 down to yak
   n=3), and plotext puts its legend *inside* the canvas — ten labelled series
   covered half the plot in a probe. The picker down the left of the Survival
   tab is now that legend, coloured to match, and every race starts ticked so
   the chart still opens saying what the fort holds. Colours are assigned to
   the race rather than to its rank, so unticking one never repaints the
   others — a silent way to invalidate the comparison a reader has just made,
   and the property `ChartPanel.drawn` exists to let a test see.
   `Deaths by cause` and `Deaths by race` turned horizontal, which is what
   retired the pane's sideways panning: their labels are phrases and species
   names, and a vertical chart bought room for them in columns.
   Two defects were found by reading the rendered screen rather than by the
   suite: every chart's caption was being laid out three rows below the pane
   (invisible, nothing raised), and the population/artifact x axes counted
   days from **worldgen** — an axis running 38,151 to 39,995 on a fort four
   years old. ✅ 12 new tests, each shown failing against the behaviour it
   claims to protect.

19. ✅ Phase 23, the audit fixes — fifteen faults found by opening the Bard on
   a real fort and reading every screen while 599 tests passed. The worst:
   saving one fort overwrote another's notes, bars were drawn against the
   wrong label, and 28 of 106 "dwarves" in the survival curve were ghosts and
   visitors counted as alive. See `IMPLEMENTED.md`. Python only, so nothing
   here needs a playtest.

20. ✅ Phase 21, the Map — the fort in 3D as a fifth State sub-tab,
   in braille. Built from positions every log already carried and nothing read. See `IMPLEMENTED.md`.
21. ✅ Phase 25, the Codex — `o` writes the whole fort as one offline web
   page, with the gravestones and the artifacts as solids drawn in characters.
   See `IMPLEMENTED.md`.
22. ✅ Phase 26, the mountain — the Codex opens on the fort cut open, its halls
   chosen and filled from the log. See `IMPLEMENTED.md`.
23. ✅ Phase 27, the Bestiary — the creatures of renown as a State sub-tab and
   as statues in the Codex. Python only. See `IMPLEMENTED.md`.
24. ✅ Phase 28, standard bodies — every creature in the game maps to one of 16
   bodies plus parts, and the statues were redrawn to be read at a glance.
   Python and the Codex page only. See `IMPLEMENTED.md`.
25. ✅ Phase 29, the Chronicle — the fort's population by season with its crises
   numbered, opened, and followed into the notes and the Map, in the terminal
   and the Codex. Python only, for any fort. See `IMPLEMENTED.md`.
26. ✅ Phase 30, Nemesis — who killed the fort's own and what became of them,
   each killer leading to its victims, the Chronicle, the notes, the Map and
   the Bestiary. Python only, for any fort. See `IMPLEMENTED.md`.
27. ✅ Phase 33, the threshold — the Codex opens on the fort's own country
   flown over in ASCII, and goes in through a gate kept by two stone dwarves.
   Python and the Codex page only. See `IMPLEMENTED.md`.
28. ✅ Phase 34, numbers that land — every chart opens on what it found, in
   words a person would say ("Seven deaths in ten were from wounds: 464 of
   664."), in the Bard and the Codex alike; in the Codex the words surface,
   the bars grow and the lines ink. See `IMPLEMENTED.md`.
29. ✅ Phase 34b, the Reckoning — the Codex's Data chapter opens on the fort
   told in scenes: every death a particle that becomes each finding in turn,
   the crises, the creatures, where dwarves die, what was made. Also fixed:
   the Map, which had stopped drawing in phase 33. See `IMPLEMENTED.md`.
30. ✅ Phase 35, the world — through the gate, the Engraving opens on the
   fort's mountain full screen, travelled hall by hall on rails, each hall a
   card and a step into its chapter. See `IMPLEMENTED.md`.
31. ✅ Phase 36a, one fort, one history — forts are told apart by world, id and
   name, two saves of one fort no longer share fighters or swallow each
   other's events, and a death a later census disproves is not mourned. Python
   only; the logger's half (36b) is proposed. See `IMPLEMENTED.md`.
32. ✅ Phase 37, liner notes that are notes — a page is a season with one lead
   story and the lives that run through it; `d` shows every event instead.
   Python only. See `IMPLEMENTED.md`.
33. ✅ Phase 38, the Engraving's notes — pages of seasons and of lives, every
   name a link to its life, stone, work or beast, and back. Two more stations
   in the mountain. Deaths from before the log are no longer counted. See
   `IMPLEMENTED.md`.
34. ✅ Logger 18 (phases 36b, 39 and 40) — one file per sitting, signed into
   the save, so unsaved play is never told; families, friends, dreams,
   memories, weapons, slayers, wealth and books captured; one broken field
   costs one capture. Played by script in the real game. See
   `IMPLEMENTED.md` and `VERIFY.md`.
35. ✅ Phase 41, who they were to each other — the notes, the lives and the stones
   name spouses, parents, siblings and friends, and one hand's one weapon.
   Python only; needs a logger 18 sitting. See `IMPLEMENTED.md`.
36. ✅ Phase 42, a dwarf's page — in the Engraving a dwarf has family, a dream and
   what changed them above the dated lines, and more dwarves have a page. Python
   only; needs a logger 18 sitting. See `IMPLEMENTED.md`.
37. ✅ Phases 43 and 32, wealth — the Engraving's wealth scene appears, and both
   surfaces have a Wealth chart, in all or for each dwarf. Python only; needs
   7 days of logger 18. See `IMPLEMENTED.md`.
38. ✅ Phase 31, moods — who got better and who is breaking, everybody a line and
   one of them lit, in the terminal and the Engraving. Python only; works on any
   log with a week of `citizen_census`. See `IMPLEMENTED.md`.
39. ✅ Phase 44, the fort in its own rock — 44a is built: the logger scans the real
   map, a few blocks a frame. 44b is built: the Engraving holds that map, and The
   world shows the whole mountain at once. 44c is built: a scanned fort is drawn
   in its own rock, and moved about as in Blender. 44d is built: halls are
   named for what the scan holds there. See `IMPLEMENTED.md`.
40. ✅ Phase 45, the Map gives way to the rock — a scanned fort shows its seasons,
   blows and other deaths in its own rock, every link to a place leads there, and
   the Map stays only for forts never scanned. Page only. See `IMPLEMENTED.md`.
41. ✅ Phase 46, four untruths found by a QA fort — butchered animals are no longer
   told as wounded or starved, a death is placed where the log says it happened, a
   fort with no slabs still counts its dead, and the liner notes tell madness and
   weddings. Python and page only; works on old logs. See `IMPLEMENTED.md`.
42. ✅ Phase 47, one horror is not eight — nameless creatures are told by the group they
   came in and never added up across groups; a new fort's first season tells its
   founding; and the smaller findings of the QA fort. Works on old logs, but the
   founding needs a logger 19 log. See `IMPLEMENTED.md`.
43. ✅ Phase A of the audit of 2026-12-23, an Engraving you can find —
   `python -m bard --engraving` writes it without opening the app, and a box under
   the seasons says what `o` is for. Python only; works on old logs.
44. ✅ Phase B of the same audit, one AI prompt made of the liner notes — the app
   and `python -m bard --prompt` give the same words, for a season or the whole
   fort. Plain `--text` still prints every event. Works on old logs.
45. ✅ Phase C of the same audit, notes you can read for years — routine is told only
   when it is news, the rest of a season is grouped and ranked, seasons of beasts
   have titles of their own, and long names are shortened. In the terminal, the
   Engraving and the AI prompts. Python and page only; works on old logs.
46. ✅ Phase D of the same audit (phase 24), something a stranger can open —
   `pip install .`, `python -m bard --demo` with a real fort and its rock, and a
   logger installed by copying, with nothing to edit. Logs already in `logs/raw`
   stay there.
47. ✅ Phase E of the same audit, a README that shows it — pictures of the demo
   fort, a season of its notes, and how to try it. The details it held are in
   `docs/`, and a test keeps its quotes, commands and links true.
48. ✅ Phase F of the same audit, housekeeping — `plan.md` holds only what is live,
   and the whole-fort views left `ingest.py` for `fort_views.py`. Nothing printed
   changed.
49. ✅ The rock opens into floors — a scanned fort parts at its halls into a stair of
   pieces, each pulled out and gone into. It replaces *Cut open*. Page only; works on
   old logs.
