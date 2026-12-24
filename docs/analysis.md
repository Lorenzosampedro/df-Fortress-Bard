# Loading logs into pandas

The Python half: `analysis/ingest.py` and `analysis/schema.py`. Everything
here is presentation-agnostic — the Bard sits on top of it, never the
reverse.

[← Back to the README](../README.md)


Python 3.10 or newer:

```bash
pip install .             # what the Bard needs
pip install .[notebook]   # and Jupyter and plotly, for analysis/notebooks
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
  `visitor` / `merchant` / `diplomat` / `animal` / `wildlife` / `other`),
  decided in Python per this project's "Lua stays dumb" principle.
- `dfs["deaths"]` — `unit_death` rows joined back to `arrivals` by
  `unit_id`, adding `duration` (ticks from arrival to death). Deaths with
  no matching arrival (embark-starting dwarves, or units that arrived
  before logging started) are kept with `duration` as `NaN` rather than
  dropped, so no death is lost from cause-of-death counts.

Three more functions cover the views the Bard needs:

```python
from analysis.ingest import load_timeline, split_sessions, build_survival_table

timeline = load_timeline("logs/raw/session_myfort.jsonl")  # all events, in order
sessions = split_sessions(timeline)                        # one entry per sitting
survival = build_survival_table(dfs["arrivals"], dfs["deaths"])
```

- `analysis.fort_views` — what a whole fort's timeline says: `build_cemetery`,
  `build_museum`, `build_overview`, `build_depths`, `build_unit_names` and others.
  Each takes the timeline.
- `analysis.seasons.build_seasons(timeline)` — one dict of facts per season:
  its dead and their killers, moods, beasts, and the lives that ran through
  it. `season_slices(timeline)` cuts the raw events the same way.
- A death from before the log began carries `before_log` in its payload. It is
  in the timeline, and left out of `dfs["deaths"]` and every count.
- `load_timeline` — every event of every type in one dataframe, in the
  order it happened, with `payload` kept as a dict column. The per-type
  tables above are the right shape for measuring one thing; this is the
  shape you need to *narrate* a fort, where the point is that events of
  different types interleave.
  Every frame from either loader carries two extra columns:
  - **`source_file`** — which log the event was read from. Once several
    files load as one fort this stops being obvious, and it's the first
    thing any duplicate-or-gap investigation needs: it's what separates
    save-overlap duplicates from DFHack's re-reported deaths, which look
    identical otherwise.
  - **`branch`** — `"kept"` or `"abandoned"`. A fort's history is a tree of
    saves: loading an older save throws away everything played after it,
    but the append-only log keeps both versions. Events from a playthrough
    a later reload discarded are marked `abandoned` and **excluded by
    default** from both loaders — otherwise the account narrates deaths
    that never happened (the real Region4 logs have 5 reloads and 146 such
    events). Pass `include_abandoned=True` to get them back; nothing is
    ever removed from the log files themselves. See [GOTCHAS](../GOTCHAS.md).
  - **`saved`** — `True`, `False`, or `None`. Whether a `world_saved` event
    covers this one, i.e. whether it was ever written to disk. `False`
    means provisional: played, but not saved yet — which is the normal
    state of the session you're currently playing, not a problem. `None`
    means unknown, which is every log written before `world_saved`
    existed. Independent of `branch`: they answer "was this written to
    disk" and "did a later reload throw this away".
  Two forts can share a log file, and one fort can be spread over several.
  `list_log_sources("logs/raw")` sorts that out; pass one of its entries whole
  (`load_timeline(source)`) to read exactly one fort. `source["files"]` reads
  everything in those files. `report_id` is renumbered per file, so it matches
  within a load but not against the raw log.
- `split_sessions` — splits that timeline on the `session_started` /
  `session_ended` markers. Handles three real-world messes, and is
  guaranteed to place **every** event in exactly one entry: events logged
  before the first marker ("unmarked early history"), events logged after
  the last one ("unmarked later history" — play continued past a
  `session_ended`), and a session with no end marker because the game is
  still running.
  Each entry carries `label`, plus `number` (`None` for an unmarked stretch)
  and `span` ("winter 118 → spring 119") for callers laying out their own row.
- `beasts.build_bestiary(timeline)` — the creatures of renown, with kills,
  victims, arrival, death and killer, plus the unnamed generated kinds.
- `chronicle.build_chronicle(timeline)` — the fort season by season (head count,
  own dead) and its crises, each with killers, causes and an ordered chain of
  what surrounded it. Works out the fort's own race from the log. Returns plain
  JSON-ready values, or `None` for an empty log.
- `nemesis.build_nemesis(timeline)` — who killed the fort's own, by race and by
  individual, with their victims and what became of them. `None` when nobody
  died.
- `losses.build_losses(timeline)` — the fort's own dead and how any unit met its
  end. The one place that decides whose dead they are; the two above use it.
- `load_creature_names` — reads a `creature_raws_<world>.json` dump (see
  [setup step 3b](setup.md#3b-dump-the-creature-raws-only-for-old-logs)) into `{race_id: name}`. Pass `form="name_plural"` for
  DF's own plurals ("rodent men", "ibexes"), which the Bard uses when
  collapsing casualties. `load_sessions` and `load_timeline` both call it
  automatically to fill in `race_name` on logs old enough to lack it; you
  only need it directly if you're resolving a bare id yourself (a
  `killer_race`, say). Returns `{}` when there's no dump, which is the
  normal case for current logs.
- `load_fort` — both views at once, reading each log file exactly once:
  `{"timeline": ..., "dataframes": ...}`, each identical to what the
  standalone loader returns. `load_timeline` and `load_sessions` each decode,
  tag, sort and de-duplicate the whole log for themselves, so a caller that
  wants both (the Bard does — the account needs the timeline, the charts need
  the frames) otherwise pays for two full parses, about a second each on a
  19 MB fort. Use the standalone loaders in a notebook where you only want
  one view; use this when you want both.
- `build_survival_table` — one row per unit with `duration` and `observed`,
  which is what `lifelines` actually needs. **Don't fit survival curves to
  `dfs["deaths"]` directly**: it contains only units that died, so it
  measures how long the dead lived, not how long dwarves live. Units still
  alive at the end of the log are censored observations — real evidence,
  not missing data — and this function includes them.
  **Filter on `resident` first.** "No death logged" only means "alive" for
  those who came to stay. Nothing logs a departure, so merchants, ghosts and
  wild animals would all read as survivors.
- `analysis.places.build_places` — where things happened, as plain JSON-ready
  values: deaths, graves, creatures, blows and levels, each with map
  coordinates and a season index. Every death says whether its place is
  `logged` (its own, since logger 18), `exact` or `inferred`, and the ones with no evidence are counted in
  `unplaced`. Add `elevation_offset` to a z for the number DF shows; it is
  `None` on logs that cannot say.

Then explore in `analysis/notebooks/exploration.ipynb`.
