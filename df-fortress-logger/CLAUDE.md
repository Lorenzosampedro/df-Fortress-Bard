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
- Pinned DFHack version: 53.15-r2 — API details can shift
  between releases, so check the docs version-selector matches.
- New/unverified API calls should be isolated (one function per test) so
  they can be tried in the in-game :lua console before being committed to
  the script file.

## Working style
- Check GOTCHAS.md before writing new DFHack calls or touching the
  ingestion pipeline — it holds non-obvious behavior already discovered
  (undocumented API gaps, silent footguns) so it doesn't get rediscovered.
  When a new one turns up, add it there immediately, not just in a
  conversation reply or commit message.
- Before implementing a new DFHack hook or event type, explain what the
  underlying API actually does and why it's needed, before writing the code.
- Build in the phases we've agreed on; stop for review after each phase
  rather than continuing to the next unprompted.
- Update README.md (and the root README if relevant) whenever a major
  feature or change lands — new event types, changed log format/envelope,
  new setup steps, etc. Keep it in sync rather than letting it drift.
- After a major feature or change lands, suggest Lorenzo run `/session-report`
  to log what happened and why to Notion — don't run it yourself, just
  mention it's available.

## Architecture

### Data flow
1. `dfhack_script/fortress-logger.lua` runs inside DFHack, hooks the
   `eventful` plugin's `EventManager`, and appends one JSON line per event to
   the current session's log file. It is intentionally "dumb": no filtering,
   scoring, or interpretation — that logic belongs in Python.
2. A new log file starts each time a new world/fort is loaded
   (`SC_WORLD_LOADED`), named `logs/raw/session_<fort-name-or-timestamp>.jsonl`.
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
- `dfhack_script/` — `fortress-logger.lua` (continuous event capture),
  `fortress_logger_common.lua` (shared config/helpers, loaded via
  `reqscript`), `gui/bard.lua` (the player-run Bard trigger command),
  `gui/bard-note.lua` (player-written `player_note` events), and
  `dump-creature-raws.lua` (one-shot race id → name dump, for logs written
  before `race_name` was logged inline).
  The whole folder is installed into a DFHack install's script path
  (symlinked, copied, or registered in `script-paths.txt` — see README).
- `logs/raw/` — one `.jsonl` per fort session; gitignored except `.gitkeep`.
- `analysis/` — Python ingestion (`ingest.py`), schema/validation
  (`schema.py`), and notebooks. Presentation-agnostic.
- `tests/` — pytest suite (`pytest` from the repo root). Covers the bugs
  that fail silently rather than loudly: `split_sessions`' every-event-
  accounted-for invariant, and the named-vs-anonymous unit heuristic in
  `curate.py`. When fixing a bug of that kind, add the test that would
  have caught it, and confirm it fails against the unfixed code.
- `bard/` — The Bard, a standalone `textual` terminal app
  (`python -m bard`): `curate.py` (mode a, the curated event log),
  `charts.py` (mode b, chart data), `prompt.py` (the bundled LLM prompt
  template), `app.py` (the UI). Depends on `analysis/`, never the reverse.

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
in-game is documented in README.md.
