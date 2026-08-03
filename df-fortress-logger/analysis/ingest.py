# ingest.py
# Loads session JSONL logs into pandas dataframes. Logic added in phase 3.
#
# This file owns FILE I/O and DATAFRAME SHAPING: finding session files,
# reading/parsing their lines (via schema.py), and building both the raw
# per-event-type tables and the derived views phase 3 exists for (a deaths
# table ready for lifelines survival analysis, an arrivals table with a
# first-pass classification).

import json
from pathlib import Path

import pandas as pd

from . import schema

# Fortress mode is a fixed 403,200 ticks/year. `tick` alone resets every
# year, so comparing durations across a year boundary needs this. See
# GOTCHAS.md.
TICKS_PER_YEAR = 403200


def _find_session_files(path):
    path = Path(path)
    if path.is_dir():
        return sorted(path.glob("session_*.jsonl"))
    return [path]


def load_creature_names(path):
    """Race id -> readable name, from `dump-creature-raws` output.

    `race` in a log line is an index into the world's loaded creature raws,
    so the same id means different creatures in different worlds/mod sets
    and no static table can be shipped. `dfhack_script/dump-creature-raws.lua`
    dumps the mapping for one world; this reads it back.

    Files are matched by world: session_<world>.jsonl pairs with
    creature_raws_<world>.json, so two forts with different mods can't
    resolve each other's ids. Given a directory, every dump in it is
    merged. Returns {} when there's nothing to read -- an absent dump is
    the normal case, not an error, since logs written by the current Lua
    script already carry `race_name` inline.
    """
    path = Path(path)
    if path.is_dir():
        dumps = sorted(path.glob("creature_raws_*.json"))
    else:
        dumps = [path.parent / f"creature_raws_{path.stem[len('session_'):]}.json"]
        if not path.stem.startswith("session_") or not dumps[0].exists():
            # Fall back to any dump sitting beside the log. A single-fort
            # logs/raw is the common case and shouldn't need exact naming.
            dumps = sorted(path.parent.glob("creature_raws_*.json"))

    names = {}
    for dump in dumps:
        if not dump.exists():
            continue
        try:
            # errors="replace" for the same reason _read_envelopes uses it.
            with open(dump, "r", encoding="utf-8", errors="replace") as f:
                payload = json.load(f)
        except (OSError, ValueError):
            continue  # a corrupt dump shouldn't break loading the logs
        creatures = payload.get("creatures")
        # Lua can't distinguish an empty list from an empty map, so an
        # empty dump encodes as [] rather than {}. See GOTCHAS.md.
        if not isinstance(creatures, dict):
            continue
        for race_id, entry in creatures.items():
            name = entry.get("name") if isinstance(entry, dict) else entry
            if name:
                try:
                    names[int(race_id)] = name
                except (TypeError, ValueError):
                    continue
    return names


def _backfill_race_names(df, creature_names):
    """Fill in `race_name` from a raws dump wherever the log didn't carry it.

    Logs written before race_name was added to fortress-logger.lua have the
    integer `race` but no name, which is what turns a chart into a wall of
    "creature #637". Only fills gaps -- a name the Lua script logged at the
    time is always more trustworthy than one resolved from a dump taken
    later, since the raws could have changed in between.
    """
    if df.empty or not creature_names or "race" not in df:
        return df

    df = df.copy()
    resolved = df["race"].map(creature_names)
    if "race_name" in df:
        df["race_name"] = df["race_name"].fillna(resolved)
    else:
        df["race_name"] = resolved
    return df


def _read_envelopes(session_files):
    envelopes = []
    for file_path in session_files:
        # DF unit names can contain non-UTF-8 bytes (leftover CP437-era
        # special characters from DF's internal string encoding) inside
        # otherwise-valid JSON. errors="replace" swaps just those bytes for
        # U+FFFD rather than failing the whole file -- only the `name`
        # field is affected, not unit_id/race/cause/duration. See GOTCHAS.md.
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            for raw_line in f:
                envelope = schema.parse_line(raw_line)
                if envelope is not None:
                    envelopes.append(envelope)
    return envelopes


def _build_event_dataframes(envelopes):
    """One dataframe per event_type, using schema.py's parser registry."""
    rows_by_type = {}
    for envelope in envelopes:
        event_type = envelope["event_type"]
        parser = schema.EVENT_PARSERS.get(event_type)
        if parser is None:
            continue  # not yet supported by schema.py (future phase-4 type)
        rows_by_type.setdefault(event_type, []).append(parser(envelope))

    return {
        event_type: pd.DataFrame(rows)
        for event_type, rows in rows_by_type.items()
    }


def _add_absolute_tick(df):
    df = df.copy()
    if df.empty:
        # An event type can be absent from a log entirely -- a session with
        # deaths but no logged arrivals is ordinary, not an error. Such a
        # frame has no `year`/`tick` columns at all, so compute nothing and
        # just declare the column, keeping the shape valid for callers.
        df["absolute_tick"] = pd.Series(dtype="int64")
        return df
    df["absolute_tick"] = df["year"] * TICKS_PER_YEAR + df["tick"]
    return df


def classify_arrival(row):
    """Label one arrival (migrant/born_in_fort/visitor/merchant/diplomat).

    Public because the Bard's curation layer classifies arrivals too, and
    two independent definitions of "migrant" would inevitably drift apart.
    Takes a dict-like with the unit_arrival payload fields plus `year`.

    Order matters. The visitor/merchant/diplomat flags are all false for
    wildlife AND for livestock, so testing those first would file a
    vulture as a migrant -- which is exactly what real logged data did
    before is_animal/is_citizen were added to the Lua script.
    """
    if row.get("is_animal"):
        return "animal"
    # civ_id -1 means the unit belongs to no civilization at all: wild
    # creatures that wandered onto the map. Confirmed against real logged
    # arrivals (vultures, cave crocodiles and giant cave spiders all -1,
    # while dwarves and tame camels shared the fort's civ_id of 255).
    if row.get("civ_id") == -1:
        return "wildlife"
    if row.get("is_visitor"):
        return "visitor"
    if row.get("is_merchant"):
        return "merchant"
    if row.get("is_diplomat"):
        return "diplomat"
    if row.get("birth_year") == row.get("year"):
        return "born_in_fort"
    # is_citizen is absent in logs written before it was added, so a
    # missing value falls through to "migrant" (the old behaviour) rather
    # than being treated as False, which would misfile every historic
    # migrant as "other".
    if row.get("is_citizen") is False:
        return "other"
    return "migrant"


def _build_arrivals(unit_arrival_df):
    arrivals = _add_absolute_tick(unit_arrival_df)
    if arrivals.empty:
        arrivals["arrival_type"] = pd.Series(dtype="object")
        return arrivals
    arrivals["arrival_type"] = arrivals.apply(classify_arrival, axis=1)
    return arrivals


def _build_deaths(unit_death_df, arrivals_df):
    deaths = _add_absolute_tick(unit_death_df)
    if deaths.empty:
        deaths["duration"] = pd.Series(dtype="int64")
        return deaths

    # A unit could in principle have more than one arrival row logged
    # (e.g. re-triggered onUnitNewActive); keep the first one so the merge
    # below can't fan a single death out into duplicate rows.
    if arrivals_df.empty or "unit_id" not in arrivals_df:
        # No arrivals logged at all: every death is unmatched, which the
        # left join below already handles as a null duration. Build the
        # lookup explicitly so the column selection can't KeyError.
        arrival_lookup = pd.DataFrame(columns=["unit_id", "arrival_absolute_tick"])
    else:
        arrival_lookup = (
            arrivals_df[["unit_id", "absolute_tick"]]
            .drop_duplicates(subset="unit_id", keep="first")
            .rename(columns={"absolute_tick": "arrival_absolute_tick"})
        )

    # Left join: keep every death, even ones with no matching arrival
    # (embark-starting dwarves, or arrivals logged before this script ran).
    # duration stays null for those rather than dropping the row --
    # lifelines handles censored/missing data, it shouldn't be discarded.
    deaths = deaths.merge(arrival_lookup, on="unit_id", how="left")
    deaths["duration"] = deaths["absolute_tick"] - deaths["arrival_absolute_tick"]
    return deaths


def load_timeline(path):
    """Every event in chronological order, as one dataframe.

    The per-event-type dataframes load_sessions() returns are the right
    shape for analysis (one table per thing you're measuring), but the
    wrong shape for narrative: telling the story of a fort means walking
    events of MIXED types in the order they happened. This is that view.

    `payload` is deliberately kept as a dict column rather than exploded
    into columns. Payload fields are heterogeneous across ~28 event types,
    so flattening them into one table gives a very wide, mostly-empty
    frame; narrative code wants each event's own fields intact anyway.

    Columns: absolute_tick, year, season, tick, event_type, payload.
    """
    envelopes = _read_envelopes(_find_session_files(path))
    rows = [
        {
            "tick": e["tick"],
            "year": e["year"],
            "season": e["season"],
            "event_type": e["event_type"],
            # Empty Lua tables serialize as [] rather than {} (Lua can't
            # tell an empty list from an empty map), so normalize here --
            # payload consumers should always get a dict.
            "payload": e["payload"] if isinstance(e["payload"], dict) else {},
        }
        for e in envelopes
    ]
    timeline = pd.DataFrame(rows, columns=["tick", "year", "season", "event_type", "payload"])
    if timeline.empty:
        timeline["absolute_tick"] = []
        return timeline

    timeline = _add_absolute_tick(timeline)
    # Stable sort: events logged at the same tick keep their file order,
    # which is the order the game actually fired them.
    return timeline.sort_values("absolute_tick", kind="stable").reset_index(drop=True)


def split_sessions(timeline):
    """Split a timeline into play sessions, using the session_started /
    session_ended markers the Lua script writes.

    One fort's log file accumulates across many separate sittings (it's
    opened in append mode, keyed only by the save name), so "sing of this
    session" needs boundaries. Returns a list of dicts, oldest first:
    {label, start_tick, end_tick, events (a timeline slice), complete}.

    Two real cases this has to survive, both present in the actual logs:
    - Events logged BEFORE the first session_started, because the markers
      were added to the script partway through an existing fort. Those are
      returned as a leading "unmarked early history" entry rather than
      being silently dropped.
    - A session_started with no matching session_ended, because the game
      is still running (or crashed). That session runs to the end of the
      file and is flagged complete=False.
    """
    if timeline.empty:
        return []

    starts = timeline.index[timeline["event_type"] == "session_started"].tolist()
    ends = timeline.index[timeline["event_type"] == "session_ended"].tolist()

    sessions = []

    def _make(slice_df, label_prefix, complete):
        if slice_df.empty:
            return None
        first, last = slice_df.iloc[0], slice_df.iloc[-1]
        return {
            "label": (
                f"{label_prefix}: {first['season']} {first['year']}"
                f" → {last['season']} {last['year']}"
            ),
            "start_tick": int(first["absolute_tick"]),
            "end_tick": int(last["absolute_tick"]),
            "events": slice_df.reset_index(drop=True),
            "complete": complete,
        }

    if not starts:
        # No markers at all -- the whole file is one unmarked stretch.
        entry = _make(timeline, "Unmarked history", False)
        return [entry] if entry else []

    early = _make(timeline.iloc[: starts[0]], "Unmarked early history", False)
    if early:
        sessions.append(early)

    for n, start in enumerate(starts):
        # This session ends at the first session_ended after its start,
        # or at the next session_started, or at the end of the file.
        following_end = next((i for i in ends if i > start), None)
        next_start = starts[n + 1] if n + 1 < len(starts) else None

        stop = len(timeline)
        complete = False
        if following_end is not None and (next_start is None or following_end < next_start):
            stop = following_end + 1  # inclusive of the marker itself
            complete = True
        elif next_start is not None:
            stop = next_start

        entry = _make(timeline.iloc[start:stop], f"Session {n + 1}", complete)
        if entry:
            sessions.append(entry)

    return sessions


def build_survival_table(arrivals_df, deaths_df, observed_until_tick=None):
    """One row per unit, shaped for lifelines: duration + observed.

    Kaplan-Meier needs BOTH units that died and units that are still alive
    -- a survivor isn't missing data, it's a censored observation ("lived
    at least this long"). The deaths dataframe alone can't express that:
    it only contains units that died, so fitting on it would answer "how
    long did the dead live", not "how long do dwarves live", and would
    badly understate survival.

    So the population at risk here is everyone we watched ARRIVE (the only
    units whose clock start we know). Each is matched to a death if one
    was logged; if not, they're censored at the last tick observed.

    Deaths with no matching arrival are excluded -- with no arrival tick
    there's no duration to measure. They're still valid for cause-of-death
    counts, just not for survival. In practice this drops most invaders and
    wildlife, which is arguably the right population to exclude anyway.

    Columns: unit_id, name, race, race_name, arrival_tick, duration,
    observed (1 = died, 0 = still alive at the end of observation).
    """
    columns = [
        "unit_id", "name", "race", "race_name",
        "arrival_tick", "duration", "observed",
    ]
    if arrivals_df.empty:
        return pd.DataFrame(columns=columns)

    if observed_until_tick is None:
        candidates = [arrivals_df["absolute_tick"].max()]
        if not deaths_df.empty:
            candidates.append(deaths_df["absolute_tick"].max())
        observed_until_tick = max(candidates)

    death_lookup = {}
    if not deaths_df.empty:
        for unit_id, tick in zip(deaths_df["unit_id"], deaths_df["absolute_tick"]):
            # Keep the earliest death per unit; a duplicate death row for
            # one unit would otherwise pick an arbitrary one.
            if unit_id not in death_lookup or tick < death_lookup[unit_id]:
                death_lookup[unit_id] = tick

    rows = []
    seen = set()
    for record in arrivals_df.to_dict("records"):
        unit_id = record.get("unit_id")
        if unit_id in seen:
            continue  # one row per unit, even if onUnitNewActive re-fired
        seen.add(unit_id)

        arrival_tick = record["absolute_tick"]
        death_tick = death_lookup.get(unit_id)
        end_tick = death_tick if death_tick is not None else observed_until_tick

        rows.append({
            "unit_id": unit_id,
            "name": record.get("name"),
            "race": record.get("race"),
            "race_name": record.get("race_name"),
            "arrival_tick": arrival_tick,
            "duration": end_tick - arrival_tick,
            "observed": 1 if death_tick is not None else 0,
        })

    table = pd.DataFrame(rows, columns=columns)
    # lifelines rejects negative durations. A negative one means the clocks
    # disagree (e.g. a death logged before its own arrival, possible when a
    # log spans a script restart), which is bad data rather than a censored
    # observation -- drop rather than clamp, so it can't silently distort a curve.
    return table[table["duration"] >= 0].reset_index(drop=True)


def load_sessions(path):
    """Load one session .jsonl file, or a directory of session_*.jsonl
    files, into a dict of dataframes.

    Returns a dict with:
    - one entry per raw event type present (e.g. "unit_arrival", "unit_death")
    - "arrivals": unit_arrival rows plus absolute_tick and a first-pass
      arrival_type classification (migrant/born_in_fort/visitor/merchant/diplomat)
    - "deaths": unit_death rows plus absolute_tick and duration (ticks from
      arrival to death; null if no matching arrival was found)

    If a `creature_raws_<world>.json` dump sits alongside the logs (written
    by the `dump-creature-raws` DFHack command), any row missing `race_name`
    has it filled in from there -- see load_creature_names().
    """
    session_files = _find_session_files(path)
    envelopes = _read_envelopes(session_files)
    dataframes = _build_event_dataframes(envelopes)

    creature_names = load_creature_names(path)
    for event_type, frame in dataframes.items():
        dataframes[event_type] = _backfill_race_names(frame, creature_names)

    empty = pd.DataFrame()
    arrivals = _build_arrivals(dataframes.get("unit_arrival", empty))
    deaths = _build_deaths(dataframes.get("unit_death", empty), arrivals)

    dataframes["arrivals"] = arrivals
    dataframes["deaths"] = deaths
    return dataframes
