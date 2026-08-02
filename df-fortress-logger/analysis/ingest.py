# ingest.py
# Loads session JSONL logs into pandas dataframes. Logic added in phase 3.
#
# This file owns FILE I/O and DATAFRAME SHAPING: finding session files,
# reading/parsing their lines (via schema.py), and building both the raw
# per-event-type tables and the derived views phase 3 exists for (a deaths
# table ready for lifelines survival analysis, an arrivals table with a
# first-pass classification).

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
    df["absolute_tick"] = df["year"] * TICKS_PER_YEAR + df["tick"]
    return df


def _classify_arrival(row):
    if row.get("is_visitor"):
        return "visitor"
    if row.get("is_merchant"):
        return "merchant"
    if row.get("is_diplomat"):
        return "diplomat"
    if row.get("birth_year") == row.get("year"):
        return "born_in_fort"
    return "migrant"


def _build_arrivals(unit_arrival_df):
    arrivals = _add_absolute_tick(unit_arrival_df)
    arrivals["arrival_type"] = arrivals.apply(_classify_arrival, axis=1)
    return arrivals


def _build_deaths(unit_death_df, arrivals_df):
    deaths = _add_absolute_tick(unit_death_df)

    # A unit could in principle have more than one arrival row logged
    # (e.g. re-triggered onUnitNewActive); keep the first one so the merge
    # below can't fan a single death out into duplicate rows.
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


def load_sessions(path):
    """Load one session .jsonl file, or a directory of session_*.jsonl
    files, into a dict of dataframes.

    Returns a dict with:
    - one entry per raw event type present (e.g. "unit_arrival", "unit_death")
    - "arrivals": unit_arrival rows plus absolute_tick and a first-pass
      arrival_type classification (migrant/born_in_fort/visitor/merchant/diplomat)
    - "deaths": unit_death rows plus absolute_tick and duration (ticks from
      arrival to death; null if no matching arrival was found)
    """
    session_files = _find_session_files(path)
    envelopes = _read_envelopes(session_files)
    dataframes = _build_event_dataframes(envelopes)

    empty = pd.DataFrame()
    arrivals = _build_arrivals(dataframes.get("unit_arrival", empty))
    deaths = _build_deaths(dataframes.get("unit_death", empty), arrivals)

    dataframes["arrivals"] = arrivals
    dataframes["deaths"] = deaths
    return dataframes
