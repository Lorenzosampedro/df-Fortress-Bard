# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project context
DFHack-based Dwarf Fortress session journal logger. Captures broad fort events
(not just deaths) as JSONL for later narrative generation and data science
(survival analysis on dwarves, etc).

## DFHack API accuracy rules
- Before writing any call to a DFHack Lua API function (dfhack.*, eventful.*,
  df.global.*), cite the specific doc page or source file it comes from.
  If you can't point to a source, flag it as unverified rather than writing it.
- Reference docs: https://docs.dfhack.org/en/stable/docs/Lua%20API.html
  and plugin-specific pages (e.g. eventful.lua in DFHack source).
- Pinned DFHack version: 53.15-r2 (installed here: 53.17-r1) — API details can shift
  between releases, so check the docs version-selector matches.
- New/unverified API calls should be isolated (one function per test) so
  they can be tried in the in-game :lua console before being committed to
  the script file.

## Working style
- **Write the expected output before writing the code.** For anything that
  changes what a human reads or a chart shows, the first artifact is a
  sample of the finished thing — the actual log lines, the actual rendered
  sentences, the actual bar labels — put in `plan.md` and agreed before
  implementation starts. That sample is the acceptance criterion.
  This is not ceremony. Phase 9 shipped with three defects that a green
  278-test suite did not catch (a classifier and a formatter disagreeing, an
  unhandled enum value, and prose that read as an enum name). All three were
  found afterwards by writing sample output and reading it. Written first,
  they would have been decisions rather than bugs. Unit tests check that a
  function does what it was told; only the finished output shows whether
  what it was told was right.
- Check GOTCHAS.md before writing new DFHack calls or touching the
  ingestion pipeline — it holds non-obvious behavior already discovered
  (undocumented API gaps, silent footguns) so it doesn't get rediscovered.
  When a new one turns up, add it there immediately, not just in a
  conversation reply or commit message.
- Before implementing a new DFHack hook or event type, explain what the
  underlying API actually does and why it's needed, before writing the code.
- Build in the phases we've agreed on; stop for review after each phase
  rather than continuing to the next unprompted.
- **Run it on real data before claiming it works.** The highest-yield check
  in this repo has repeatedly been loading `logs/raw` and reading the
  output, not adding another unit test — that is how the NaN-truthiness bug
  (91 of 550 deaths misfiled, nothing raised) was found. Prefer one real
  render over three more assertions.
- **Lua changes can be run here, but not verified.** `tests/test_lua_runs.py`
  runs the scripts in DFHack's own `lua53.dll` against a fake game, which
  proves they parse and flow, not that DF's structs hold what the fake says.
  `python tools/playtest.py` does prove it: the real game, scripted, on copies.
  Run it before asking Lorenzo to check anything in-game by hand.
  When a change touches the Lua, add it to those tests, its check to
  `VERIFY.md` and a matching
  assertion to `analysis/verify_playtest.py` in the same pass. A phase that
  ships without one becomes an unverifiable claim nobody remembers to test;
  three of them had accumulated before that file existed.
- `plan.md` is **live work only**. When a phase ships, move its section to
  `IMPLEMENTED.md` rather than letting `plan.md` grow — it reached 1,040
  lines before being split, at which point the history was drowning the
  plan. Read `IMPLEMENTED.md` when reworking an existing feature; don't
  load it to start something new.
- Update the docs whenever a major feature or change lands — new event
  types, changed log format/envelope, new setup steps, etc. Keep them in
  sync rather than letting them drift. Almost always that means a page under
  `docs/` (see Repo layout for which), not README.md.
- After a major feature or change lands, suggest Lorenzo run `/session-report`
  to log what happened and why to Notion — don't run it yourself, just
  mention it's available.

## Changing the shape of existing code
The rules above are about building a feature. These are about moving one —
splitting a file, extracting a module, drawing a seam. They came out of
phase 17 (`bard/phrasing.py` and the `fortress-logger.lua` split) and each
one is here because doing it the other way had already cost something.

- **A refactor's acceptance criterion is that nothing changes.** Write it
  down that way before starting. `tests/fixtures/session_snapshot.expected.txt`
  is the contract for anything touching rendered output: if `git diff` moves
  it during a pure code move, the refactor is **wrong and gets reverted** —
  a snapshot diff there is evidence of a bug, never something to re-bless.
- **Map the dependencies before choosing a boundary; never draw one from a
  file listing or a line count.** The phase-17 plan said "move each
  subsystem together with its state." Twenty lines of script — which names
  does this region actually use from outside it? — showed `write_event` and
  every mutable table were touched *only* inside the sweeps, never in the
  computation beneath them. The real seam was "the pure lookup moves, the
  sweep that owns something stays," which is smaller, safer and nothing like
  the plan. Measure first; the file will tell you where it wants to split.
- **State gets exactly one owner. Pure functions move freely; state does
  not.** This is what makes a module safe to reload (see the `reqscript`
  entry in GOTCHAS.md) and it is the general rule, not a DFHack quirk. When
  a moved function needs to accumulate, pass the accumulator in — a Lua
  table and a Python dict are both references, so the counting can move
  while the ownership stays put.
- **A private helper reached by a third module is a seam, not an import.**
  `fort_state.py` and `app.py` both imported `curate`'s underscore-private
  helpers; underneath that, `curate` and `fort_state` had each grown their
  own `_article()` that disagreed about "a unicorn". Both were green against
  their own tests. When a second module wants a private, look for the module
  that should exist instead.
- **When you cannot run it, encode the design rule as an executable check.**
  Nothing at run time would show it, so "no module owns mutable state" is
  enforced by `tests/test_lua_modules.py`, not by a comment nobody re-reads.
  A rule that lives only in prose is a rule the next edit will break while
  looking perfectly innocent in review.
- **Show every new check failing before you keep it.** Break the thing on
  purpose, watch it go red, put it back. Three checks were kept this way in
  phase 17 (a demoted export, state added to a module, wildlife in the
  slaughter check). A check that has only ever passed is not evidence.
- **A check must never turn "no evidence" into "evidence of failure."**
  `check_slaughter_flag` counted any unmarked animal death as a FAIL, so one
  wild boar — an animal that can never carry the flag — reported a broken
  build for months. The three-way PASS/FAIL/SKIP split only works if the
  FAIL branch requires *evidence against*, and SKIP catches everything the
  fort never actually exercised. Ask what data could disprove the claim, and
  fail only on that.

## Architecture

### Data flow
1. `dfhack_script/fortress-logger.lua` runs inside DFHack, hooks the
   `eventful` plugin's `EventManager`, and appends one JSON line per event to
   the current session's log file. It is intentionally "dumb": no filtering,
   scoring, or interpretation — that logic belongs in Python.
2. A new log file starts each time a fort is loaded (`SC_MAP_LOADED`,
   fortress mode only), and names the sitting its save came from.
3. `analysis/ingest.py` loads one or many session JSONL files into pandas
   dataframes; `analysis/schema.py` defines/validates event types and parses
   the common envelope into typed, event-specific sub-dataframes (e.g. a
   deaths dataframe with `unit_id`/`duration`/`cause` shaped for `lifelines`
   survival analysis).
4. `analysis/notebooks/exploration.ipynb` is the entry point for ad hoc
   analysis on the ingested dataframes.

### JSONL envelope
Every log line shares this envelope, with event-specific fields in `payload`:
```json
{
  "tick": 123456,
  "year": 250,
  "season": "autumn",
  "event_type": "unit_death",
  "payload": { "unit_id": 42, "cause": "..." }
}
```

### Event types (target set)
unit arrival (migration/born-in-fort/visitor), unit death, strange
moods/possessions (start + outcome: artifact/death/insanity), combat
(sieges/ambushes/notable kills), artifact creation, tantrums/trauma spirals,
nobility/leadership changes, trade caravan arrival/departure (lower priority).

### Repo layout
- `dfhack_script/` — `fortress-logger.lua` (continuous event capture, and
  the owner of all session state), `fortress_logger_common.lua` (shared
  config/helpers, loaded via `reqscript`), the five stateless subsystem
  modules `fortress_logger_art.lua` / `fortress_logger_terrain.lua` /
  `fortress_logger_census.lua` / `fortress_logger_lives.lua` /
  `fortress_logger_ground.lua` (see GOTCHAS.md on why they hold no state), `gui/bard.lua` (the player-run Bard trigger command),
  `gui/bard-note.lua` (player-written `player_note` events), and
  `dump-creature-raws.lua` (one-shot race id → name dump, for logs written
  before `race_name` was logged inline).
  A player copies it into `dfhack-config/scripts/`; here it is registered in
  `script-paths.txt` (docs/setup.md).
- `dfhack_init/` — the init file a player copies to start the logger.
- `bard/demo/` — the fort `--demo` opens. Its logs are as written; only the map
  scan was made later. `pyproject.toml` lists what a normal install needs.
- `.github/workflows/pages.yml` — publishes the demo fort's Engraving to GitHub
  Pages, where the README links to it.
- `tools/` — `compress_logs.py`, the only thing that may replace a log, and
  `playtest.py` + `playtest.lua`, which play the real game in a copy.
- `logs/raw/` — one `.jsonl` (or `.jsonl.gz`) per sitting; gitignored except `.gitkeep`.
  Anyone without logs here gets `Fortress-Bard/logs` in their home folder. The rule
  is written twice, `default_log_dir` (Lua) and `log_folder` (`logfiles.py`).
- `README.md` — the GitHub landing page: pitch, pictures (`docs/images/`, taken of
  the demo fort's Engraving), a season of the demo's notes, quickstart,
  and a map of `docs/`. Deliberately short. The detail it used to hold now
  lives in `docs/`, split by audience question: `events.md` (every event type
  and payload field), `setup.md` (installing into DFHack), `analysis.md` (the
  pandas ingestion API), `bard.md` (the terminal app), `testing.md`,
  `status.md` (the phase log). When a feature lands, update the docs page it
  belongs to — the README only changes if the pitch or quickstart changes.
- `plan.md` — live work only. `IMPLEMENTED.md` — the archive of shipped
  phases, including the alternatives that were rejected and why. Read the
  archive when reworking an existing feature, not to start new work.
- `VERIFY.md` — what to check in-game next playtest, and why each check
  matters. Its machine half is `analysis/verify_playtest.py`, which reads
  the newest log and reports PASS/FAIL/SKIP per claim (SKIP = the fort never
  exercised it, which is *not* a pass). It detects log vintage from field
  presence, so an old log reports "predates phase 9" rather than four fake
  failures.
- `.claude/settings.json` + `.claude/hooks/run_tests.py` — a `Stop` hook
  that runs the suite before a turn can end, five pytests at a
  time (in one go it is past the 180 s limit, and a gate that times out blocks
  nothing), so "tests pass" is a fact rather than a claim. It blocks twice and then steps aside: two attempts
  is enough for an oversight, and a third failure usually means a decision
  the agent shouldn't make alone.
- `analysis/` — Python ingestion (`ingest.py`), what a whole fort's timeline
  says: names, graves, works, ground, spirits, depths (`fort_views.py`; the two
  never import each other, `tests/test_seams.py`), schema/validation
  (`schema.py`), where things happened (`places.py`), the creatures of
  renown (`beasts.py`), the fort by season and its crises (`chronicle.py`),
  which sittings are true (`lineage.py`), finding and opening logs
  (`logfiles.py`), DFHack updates (`check_dfhack.py`),
  who killed whom (`nemesis.py`), what each season held (`seasons.py`), whose dead they are (`losses.py`, shared by
  both), who they were to each
  other (`kin.py`), what they dreamed of and what
  changed them (`people.py`), how they are
  bearing up (`moods.py`), the scanned map (`ground.py`), and notebooks.
  Presentation-agnostic.
- `tests/` — pytest suite (`pytest` from the repo root). Covers the bugs
  that fail silently rather than loudly: `split_sessions`' every-event-
  accounted-for invariant, and the named-vs-anonymous unit heuristic in
  `curate.py`. When fixing a bug of that kind, add the test that would
  have caught it, and confirm it fails against the unfixed code.
  - `test_account_snapshot.py` renders a whole fixture session through the
    same path as `python -m bard --text` and diffs it against a committed
    golden file. It exists because the other tests check one function at a
    time and therefore cannot see *composition* failures — a classifier and
    a formatter that are each correct and disagree with each other. Re-bless
    with `UPDATE_SNAPSHOT=1 pytest tests/test_account_snapshot.py`, then
    **read the `git diff`**; blessing without reading makes it a rubber
    stamp. Never bless output you know is wrong — fix it first, or the
    golden file enshrines the bug.
- `bard/` — The Bard, a standalone `textual` terminal app
  (`python -m bard`): `curate.py` (mode a, the curated event log),
  `charts.py` (mode b, chart data), `prompt.py` (the liner notes as a
  prompt for any AI), `notes.py` (the liner notes, a page per season), `fort_map.py` (the 3D map), `chronicle.py` (the
  Chronicle's words, shared with the Engraving, and its widget), `nemesis.py` (the
  same for the killers), `moods.py` (the same for the living),
  `people.py` (the words
  about a dwarf, for the Engraving), `bestiary.py` (the words
  about a beast, shared by the tab and the Engraving), `rock.py` (the
  scanned map, one byte a tile, for the Engraving), `sites.py` (what kind of
  place a hall is, read off that map), `bodies.py` (which of 16
  standard bodies a creature has, and its parts), `codex.py` + `codex.html`
  + `reckoning.py` (the Engraving, formerly the Codex: the whole fort as one
  offline web page; `reckoning.py` writes its Data chapter's opening scenes), `gather.py` (what a
  fort's views are made from, shared by the app and `--engraving`), `app.py` (the UI). Depends on `analysis/`, never the reverse.

### Build phases
This project is built incrementally, reviewed after each phase:
1. Scaffold (folders, README, requirements.txt) — done.
2. Lua script for unit arrival + unit death only.
3. `ingest.py` to load that JSONL into pandas.
4. Remaining event types (moods, combat, artifacts, tantrums, nobility, trade).

## Setup
```bash
pip install -r requirements.txt
```
Installing the Lua script into a local DFHack instance and running it
in-game is documented in docs/setup.md.
