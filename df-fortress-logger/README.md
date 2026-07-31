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

## Setup

### 1. Install the Lua script into DFHack

DFHack loads scripts from folders configured in `dfhack-config/script-paths.txt`,
or you can copy/symlink directly into your DFHack install's `scripts/` folder.

**Option A — symlink (recommended, keeps the script in sync with this repo):**

Windows (run as Administrator, from this repo's root):

```powershell
New-Item -ItemType SymbolicLink `
  -Path "C:\path\to\Dwarf Fortress\hack\scripts\fortress-logger.lua" `
  -Target "$PWD\df-fortress-logger\dfhack_script\fortress-logger.lua"
```

macOS/Linux:

```bash
ln -s "$(pwd)/df-fortress-logger/dfhack_script/fortress-logger.lua" \
  "/path/to/Dwarf Fortress/hack/scripts/fortress-logger.lua"
```

**Option B — copy:** just copy `fortress-logger.lua` into your DFHack
install's `hack/scripts/` (or `dfhack-config/scripts/`) folder. You'll need
to re-copy it after making changes.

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

### 3. Run the Python ingestion

Install dependencies (Python 3.9+ recommended):

```bash
pip install -r requirements.txt
```

Load session logs into dataframes:

```python
from analysis.ingest import load_sessions

df = load_sessions("logs/raw/")          # all sessions
# or
df = load_sessions("logs/raw/session_myfort.jsonl")  # a single session
```

Then explore in `analysis/notebooks/exploration.ipynb`, or run survival
analysis on the deaths dataframe with `lifelines`.

## Project status

Built in phases:

1. ✅ Scaffold folder structure, README, requirements.txt
2. ⬜ Lua script: unit arrival + unit death events
3. ⬜ `ingest.py`: load JSONL into pandas
4. ⬜ Remaining event types (moods, combat, artifacts, tantrums, nobility, trade)
