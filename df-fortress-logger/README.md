# df-fortress-logger

A [DFHack](https://docs.dfhack.org/)-based session journal logger for Dwarf Fortress.

It captures notable in-game events (arrivals, deaths, strange moods, combat,
artifacts, tantrums, nobility changes, and more) into structured JSONL logs
while you play. Those logs can later be used to:

- **Generate a readable journal/narrative** of a fort's history.
- **Run data science analysis** on the fort — starting with survival analysis
  on dwarves (time from arrival to death, cause of death, etc.) using
  [lifelines](https://lifelines.readthedocs.io/).

## How it works

- A DFHack Lua script (`dfhack_script/fortress-logger.lua`) hooks into the
  `eventful` plugin's `EventManager` and, whenever a notable event fires,
  appends one JSON line to the current session's log file in `logs/raw/`.
  The script is intentionally "dumb" — it does no filtering, scoring, or
  interpretation. That logic lives in Python.
- A new log file is started each time a new world/fort is loaded
  (`SC_WORLD_LOADED`), named `logs/raw/session_<fort-name-or-timestamp>.jsonl`.
- Python code in `analysis/` (`ingest.py`, `schema.py`) loads one or many
  JSONL session files into pandas dataframes, with per-event-type parsing
  into typed sub-dataframes (e.g. a dedicated deaths dataframe with
  `unit_id`/`duration`/`cause`, ready for survival analysis).

### Log line envelope

Every JSONL line shares a common envelope:

```json
{
  "tick": 123456,
  "year": 250,
  "season": "autumn",
  "event_type": "unit_death",
  "payload": { "unit_id": 42, "cause": "..." }
}
```

`tick` is ticks-since-start-of-the-current-year (`dfhack.world.ReadCurrentTick()`),
not an absolute counter — it resets every year, so anything computing a
duration across a year boundary needs to combine `year` and `tick` itself.

### Event types implemented so far

**`unit_arrival`** (from `eventful.onUnitNewActive`) — fires for any unit
becoming active: migrants, born-in-fort, visitors, merchants, diplomats,
wildlife, invaders. The Lua script logs raw fields only; deciding *which*
of those categories an arrival belongs to is left to Python
(`analysis/schema.py`, phase 3+), not decided in Lua. Payload: `unit_id`,
`name`, `race`, `caste`, `race_description` (species/caste flavor text
from the creature raws, e.g. "This gigantic reptilian is often mistaken
for a wingless dragon..." — logged for every arrival, not just notable
ones), `civ_id`, `birth_year`, `birth_time`, `is_visitor`,
`is_visitor_uninvited`, `is_merchant`, `is_diplomat`, `is_resident`.

**`unit_death`** (from `eventful.onUnitDeath`) — payload: `unit_id`,
`name`, `race`, `caste`, `civ_id`, `birth_year`, `death_year`,
`cause_id`/`cause` (resolved from `unit.counters.death_cause` at the time
of death, since this can't be looked up later from just the JSONL),
`killer_unit_id`/`killer_race` (if a killer was recorded).

**`artifact_creation`** (from `eventful.onItemCreated`, filtered to
`item.flags.artifact`) — `onItemCreated` fires for every item creation
(except traders/migrants/invaders/spider webs), so the Lua handler filters
to artifacts before logging. Payload: `item_id`, `item_type`,
`item_subtype` (raw subtype int — resolving to a readable name is left to
Python, same "Lua stays dumb" principle as arrival classification),
`creator_hf_id` (a **historical figure** id, not a unit id — from
`item:getMaker()`), `quality`, `description` (the full translated/decorated
description string, via `dfhack.items.getReadableDescription()` — this is
the item's *name*, e.g. "Dolil Tokthat, The Locks of Scorning (Crown)",
not the engraved scene described below).

**`artifact_image`** (from the same `onItemCreated` handler, fired
alongside `artifact_creation` when present) — the engraved/decorated
scene on the item (e.g. "a lion killing a dwarf, commemorating..."),
which lives in a genuinely different place than the item's own
description: `item.improvements` → the entry where
`imp:getType() == ART_IMAGE` → `art_image_chunk`/`art_image`
(`elements`/`properties`/`event`). Only covers items whose image comes
via `.improvements` (weapons, armor, crowns, etc.) — statues/figurines
carry an `.image` field directly instead, not yet handled. Payload:
`item_id`, `elements` (rendered text per depicted subject, e.g. `["a
lion", "a dwarf"]`), `properties` (rendered verb text, e.g. `["killing"]`
— matches up with `elements` by position/index, not resolved further
here), `artist_hf_id`, `image_year`, `quality`, `event_type`/`event_year`
(the linked historical event's type name and year only — DF's
history-event system has dozens of polymorphic subtypes with their own
specific fields, so fully resolving "commemorating the death of X" is
left as a known follow-up, not attempted here).

**Fort reports** (from `eventful.onReport`) — DF generates a `report` for
almost everything notable that happens, each with a `.type` category and
a pre-written `.text` line. Rather than one dedicated EventManager hook
per category, the Lua script filters `report.type` to a curated allow-list
and emits **one `event_type` per category** (see `plan.md` phase 4 for the
full design reasoning from the `/grilling` pass that settled this).
Every report-based event shares this payload shape: `report_id`,
`report_type` (the raw DF category name, e.g. `"AMBUSH_THIEF"` — kept
even when several categories map to the same `event_type`), `text` (DF's
own generated line), `pos_x`/`pos_y`/`pos_z` (map tile; `-30000` is DF's
"no location" sentinel, not a real coordinate). Categories currently
logged, and their `event_type`:
- Moods: `strange_mood`, `artifact_begun`, `made_artifact`, `named_artifact`
- Combat: `beast_ambush`, `megabeast_arrival`, `werebeast_arrival`,
  `ambush` (consolidates 14 raw `AMBUSH_*` categories — thief/snatcher/
  ambusher variants — under one type; the specific variant survives in
  `report_type`), `combat_strike` (wound/dismemberment flavor text —
  high volume during a fight, logged in full rather than sampled),
  `combat_grab_tear`
- Tantrums: `tantrum`
- Nobility: `noble_arrival` (a noble arriving from outside), plus
  `noble_position_change`/`election_results` (an existing citizen's
  position changing — added after the original `announcement_type` scan
  turned out to be incomplete, see GOTCHAS.md)
- Trade: `caravan_arrival`, `diplomat_arrival`, `trade_diplomat_arrival`
- Bonus flavor: `birth_citizen`, `masterpiece_construction`

**`invasion`** (from `eventful.onInvasion`) — a separate hook from the
report system above, since nothing in the report categories signals "a
siege force has arrived" as one macro event. Payload: `invasion_id`,
`civ_id` (attacking historical entity), `size` (invader count at start),
`is_siege`, `mission` (`"NONE"`/`"SUPPORT_THIEVES"`/`"KILL_ALL_AT_SITE"`).

**`bard_requested`** (from `gui/bard`, see Setup step 3 below) — payload
empty; the envelope's own `tick`/`year`/`season` already capture *when*
the player asked for a recap. Not fired by `fortress-logger.lua` at all —
this is the only event type written by a different, player-run script.

**`session_started`** / **`session_ended`** (from `fortress-logger.lua`'s
own `SC_WORLD_LOADED`/`SC_WORLD_UNLOADED` handling) — payload empty. A
single fort's log file can span multiple separate play sessions (the
file is opened in append mode, keyed only by the save's world-folder
name), so these mark where one sitting ends and the next begins within
that same file — needed for Phase 5's Bard to scope "this session"
rather than a fort's entire history.

**Known limitations, deliberately deferred (see `plan.md` phase 4):**
mood failure outcomes (insanity/ghosts) have no clean report category to
key off; nobility *promotion* of an existing citizen isn't covered, only
arrival; pairing a `combat_strike` report with the death it caused means
correlating two separate report lines, left to Phase 5 curation rather
than solved at the logging layer.

## Setup

### 1. Configure and install the Lua scripts into DFHack

First, open `dfhack_script/fortress_logger_common.lua` and edit the
`LOG_DIR` constant near the top to the **absolute path** of this repo's
`logs/raw` folder on your machine. The scripts run inside DFHack's own
process, whose working directory is the DF install — not this repo — so
this path can't be resolved automatically and must be set once per
machine. (Both `fortress-logger.lua` and `gui/bard.lua` read `LOG_DIR`
from this one shared file — you only need to set it here, not per script.)

This repo's `dfhack_script/` folder now has more than one file
(`fortress-logger.lua`, `fortress_logger_common.lua`, and `gui/bard.lua`
in a subfolder), so it needs to be made available to DFHack as a whole
folder, not symlinked file-by-file.

**Option A — register the folder as a script path (recommended):** add a
line to your DFHack install's `dfhack-config/script-paths.txt`:

```
+C:/path/to/df-fortress-logger/dfhack_script
```

(The leading `+` searches this path before DFHack's built-in ones; see
`docs/Core.rst` "Custom script paths" in DFHack's own source. This scans
subfolders like `gui/` automatically, and — per DFHack's own documented
tip for this exact workflow — changes in this repo take effect
immediately without any copying.) Requires a DFHack restart after editing
this file, since it's only read at startup.

**Option B — symlink the whole folder:**

Windows (run as Administrator, from this repo's root):

```powershell
New-Item -ItemType SymbolicLink `
  -Path "C:\path\to\Dwarf Fortress\hack\scripts\df-fortress-logger" `
  -Target "$PWD\df-fortress-logger\dfhack_script"
```

macOS/Linux:

```bash
ln -s "$(pwd)/df-fortress-logger/dfhack_script" \
  "/path/to/Dwarf Fortress/hack/scripts/df-fortress-logger"
```

**Option C — copy:** copy the entire `dfhack_script/` folder (keeping
`gui/bard.lua` nested inside it) into your DFHack install's
`hack/scripts/` folder. You'll need to re-copy the whole folder after
making any changes.

### 2. Run it in-game

1. Launch Dwarf Fortress with DFHack.
2. Load or start a fort.
3. In the DFHack console, run:

   ```
   fortress-logger
   ```

   (Or add it to your `dfhack-config/init/onMapLoad.init` to auto-start every
   session.)
4. Play. Events will be appended to
   `logs/raw/session_<fort-name-or-timestamp>.jsonl` in this repo as they
   happen.

### 3. Ask the Bard for a recap (optional)

Whenever you want a recap of the current session (Phase 5, "The Bard" —
see `plan.md`), run in the DFHack console:

```
gui/bard
```

This shows an in-game confirmation dialog; accepting it logs one more
`bard_requested` event into the current session's log — nothing more
happens on the DFHack side (DFHack's Lua can't run the Python analysis
itself, see GOTCHAS.md), so the actual recap is produced later, from
Python, whenever you get to it. You can also bind `gui/bard` to a hotkey
via DFHack's built-in `gui/hotkeys` menu instead of typing the command
each time.

### 4. Run the Python ingestion

Install dependencies (Python 3.9+ recommended):

```bash
pip install -r requirements.txt
```

Load session logs into dataframes:

```python
from analysis.ingest import load_sessions

dfs = load_sessions("logs/raw/")          # all sessions
# or
dfs = load_sessions("logs/raw/session_myfort.jsonl")  # a single session
```

`load_sessions` returns a dict of dataframes: one raw table per event type
as logged (`dfs["unit_arrival"]`, `dfs["unit_death"]`, ...), plus two
derived views built for analysis:

- `dfs["arrivals"]` — `unit_arrival` rows plus `absolute_tick`
  (`year * 403200 + tick`, since `tick` alone resets every year) and a
  first-pass `arrival_type` classification (`migrant` / `born_in_fort` /
  `visitor` / `merchant` / `diplomat`), decided in Python per this
  project's "Lua stays dumb" principle.
- `dfs["deaths"]` — `unit_death` rows joined back to `arrivals` by
  `unit_id`, adding `duration` (ticks from arrival to death) for use with
  `lifelines`. Deaths with no matching arrival (embark-starting dwarves,
  or units that arrived before logging started) are kept with `duration`
  as `NaN` rather than dropped — `lifelines` treats that as censored data.

Then explore in `analysis/notebooks/exploration.ipynb`, or run survival
analysis on the deaths dataframe with `lifelines`.

## Project status

Built in phases:

1. ✅ Scaffold folder structure, README, requirements.txt
2. ✅ Lua script: unit arrival + unit death events
3. ✅ `ingest.py`/`schema.py`: load JSONL into pandas, with `deaths`/`arrivals` views ready for survival analysis
4. ✅ Remaining event types — artifact creation, plus `onReport`-based
   moods/combat/tantrums/nobility/trade and `onInvasion` (see Event types
   above; a few outcomes deliberately deferred, see Known limitations)
5. ⬜ The Bard — a player-run command, manually triggered, with three modes:
   (a) a curated, copyable event log for the player's own narrative or an
   LLM of their choice, (b) survival curves + cause-of-death charts
   (extensible as new event types/questions come up), (c) tentative
   stretch — an actual AI-generated song, undecided pending an API/cost
   decision
