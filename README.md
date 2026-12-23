# df-Fortress-Bard

**A [DFHack](https://docs.dfhack.org/) journal logger for Dwarf Fortress, and
a terminal app that reads the log back to you.**

Dwarf Fortress generates an enormous amount of story and then throws almost
all of it away — DF caps its own announcement log at 10,000 lines and
discards the oldest. This project has two halves:

- **The logger** — a Lua script running inside DFHack that appends one JSON
  line per event to `logs/raw/` while you play. Arrivals, deaths, strange
  moods, combat, artifacts, tantrums, nobility, sieges, plus daily censuses
  of the fort's population, stress, terrain and where its dwarves actually
  spend their time.
- **The Bard** — a standalone `textual` terminal app (`python -m bard`) that
  turns those logs into a readable account of the fort, a set of survival
  curves, and a "state of the fort" overview.

Two things the logs are for: **a readable history** of a fort, and **survival
analysis** on its dwarves — time from arrival to death, cause of death, race
— using [lifelines](https://lifelines.readthedocs.io/).

## What it looks like

Which levels of the fort see the most life, and how much of that is work:

```
── The Depths ──────────────────────────────────────────────────────
  Sightings from year 118.

  3,600 sightings of a citizen on a level, over 60 passes.
  Presence, not work done — a level can hold a quarter of the fort and none of its labour.

   elevation                      share  at work
  ──────────────────────────────────────────────
         13  ██████████████████   64%      39%
         10  █░░░░░░░░░░░░░░░░░    3%      45%
          3  █░░░░░░░░░░░░░░░░░    4%      71%
       -105  ██░░░░░░░░░░░░░░░░    6%      84%
       -106  █░░░░░░░░░░░░░░░░░    5%      90%
   133 quieter levels hold 13% between them.

  Busiest: elevation 13.
  Deepest anyone was seen: elevation -106.
  Open sky was seen at elevation 10 up to 13.
```

A siege writes thousands of strike reports. The account gives you the fight
instead of the transcript:

```
⚔ Fighting broke out — 1016 blows struck.
   Blows traded — olm woman spearman vs stray kitten (137), Spearmaster vs
   olm woman spearman (129), champion vs olm woman spearman (108), and 39
   other pairings.
```

And an artifact says what it commemorates, joined against the fort's own
cemetery:

```
✦ Irid Rirnöl, The Rhythm of Respect (Otel)
    It bears Geshud Relicecru and Tulon Lancedorgans — Geshud Relicecru is
    making a plaintive gesture and Tulon Lancedorgans is striking a menacing pose.
      It commemorates the death of Geshud Zanegutal "Relicecru" at the hands
      of Tulon Lancedorgans in the year 100.
      a slab in this fort's cemetery names the same figure
    engraved in year 109
```

## How it works

- `dfhack_script/fortress-logger.lua` hooks the `eventful` plugin's
  `EventManager` and appends one JSON line per event to the current session's
  log file. The script is intentionally **dumb** — no filtering, scoring or
  interpretation. That logic lives in Python, so it can be revised against
  forts already recorded rather than requiring a replay.
- A new log file starts each time a world is loaded, named
  `logs/raw/`, one file per sitting.
- `analysis/` (`ingest.py`, `schema.py`) loads one or many session files into
  pandas dataframes, with per-event-type parsing into typed sub-dataframes.
- `bard/` sits on top of `analysis/`, never the reverse — `analysis/` stays
  presentation-agnostic for the same reason the Lua stays dumb.

The two halves never talk directly. DFHack's Lua can't launch a process and
there is no reverse bridge, so the JSONL file is the only channel between
them. Run the Bard during a session or years later; it makes no difference.

Every log line shares one envelope:

```json
{
  "tick": 123456,
  "year": 250,
  "season": "autumn",
  "event_type": "unit_death",
  "payload": { "unit_id": 42, "cause": "..." }
}
```

## Quickstart

**1. Install the Lua scripts into DFHack.** Set `LOG_DIR` in
`dfhack_script/fortress_logger_common.lua` to this repo's `logs/raw` folder,
then register the folder in your DFHack install's
`dfhack-config/script-paths.txt`:

```
+C:/path/to/df-Fortress-Bard/dfhack_script
```

**2. Auto-start the logger.** Add one line to `dfhack-config/init/onMapLoad.init`:

```
fortress-logger
```

Restart DFHack, load a fort, and play. Events append automatically.

**3. Read it back.**

```bash
pip install -r requirements.txt

python -m bard                  # newest log, full terminal UI
python -m bard --notes          # print the liner notes, season by season
python -m bard --text           # print the curated account, no UI
python -m bard --fort           # the State of the fort view
```

Full instructions, including the optional in-game note-taking command, are in
**[docs/setup.md](docs/setup.md)**.

## Documentation

| | |
|---|---|
| **[Setup](docs/setup.md)** | Installing into DFHack, running in-game, writing your own notes |
| **[Event reference](docs/events.md)** | Every event type, every payload field, and why each is shaped the way it is |
| **[Loading logs](docs/analysis.md)** | The pandas ingestion API — dataframes, session splitting, survival tables |
| **[The Bard](docs/bard.md)** | The terminal app: liner notes, charts, State of the fort, reading a battle |
| **[Running the tests](docs/testing.md)** | What the suite covers and why those things specifically |
| **[Project status](docs/status.md)** | The phase-by-phase build log |

Working notes, kept at the root because they are the live working set:
[`plan.md`](plan.md) (current work), [`GOTCHAS.md`](GOTCHAS.md) (non-obvious
DFHack behavior discovered the hard way), [`VERIFY.md`](VERIFY.md) (what to
check in-game next playtest), [`IMPLEMENTED.md`](IMPLEMENTED.md) (the archive
of shipped phases, including rejected alternatives and why).

## Repo layout

```
dfhack_script/   Lua running inside DFHack — the capture half
  fortress-logger.lua          continuous event capture; owns the session
  fortress_logger_common.lua   shared config/helpers
  fortress_logger_art.lua      artifact decorations and engraved scenes
  fortress_logger_terrain.lua  the map and its biomes
  fortress_logger_census.lua   citizen stress and level activity
  fortress_logger_lives.lua    families, dreams, wealth, the world's records
  fortress_logger_ground.lua   the map itself, tile by tile
  gui/bard.lua, gui/bard-note.lua   player-run commands
analysis/        Python ingestion and schema. Presentation-agnostic.
bard/            The terminal app. Depends on analysis/, never the reverse.
tests/           pytest suite — run `pytest` from the repo root
logs/raw/        one .jsonl per fort session (gitignored)
docs/            the documentation above
```

## Status

Working, and used on real forts. The logger captures ~16 first-class event
types plus every one of DF's 357 announcement categories; the Bard's account,
charts and State-of-the-fort views all run against real multi-year sessions.

Open work is tracked in [`plan.md`](plan.md), with the full history in
[docs/status.md](docs/status.md). The notable open threads: naming combat
participants reliably (DF's reports carry job titles, not unit ids), mood
failure outcomes, and whether the post-mortem body-part flags actually
discriminate between causes of death.

## License

[MIT](LICENSE) — use it, modify it, bundle it into a mod pack, do what you
like with it. Keep the copyright notice and that's the whole obligation.
