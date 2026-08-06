"""Save markers, and telling the discarded history apart from the real one.

Reloading an older save is detectable after the fact -- game time runs
backwards. Quitting WITHOUT saving is not: the log simply stops, exactly as
it would after a clean save. `world_saved` events are the positive record
that makes the difference decidable.

The other half is what the Bard does with a discarded playthrough once it
can be asked for. Curating both histories together would blend a fort that
fell with the one that survived -- the same failure branch detection exists
to prevent -- so they are curated separately and marked.
"""

import json

import pandas as pd
import pytest

from analysis.ingest import (
    BRANCH_ABANDONED,
    BRANCH_KEPT,
    load_sessions,
    load_timeline,
)
from bard import curate


def is_true(value):
    """pandas hands back numpy bools, so `is True` would fail on a correct
    value. Distinguishes True/False from the None that means "unknown"."""
    return not pd.isna(value) and bool(value) is True


def is_false(value):
    return not pd.isna(value) and bool(value) is False


def event(event_type, tick, year=100, **payload):
    return {"tick": tick, "year": year, "season": "spring",
            "event_type": event_type, "payload": payload}


def write(directory, name, events):
    path = directory / f"session_{name}.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n",
                    encoding="utf-8")
    return path


# ------------------------------------------------------------------
# world_saved -> the `saved` column
# ------------------------------------------------------------------

def test_events_before_a_save_are_saved(tmp_path):
    write(tmp_path, "fort", [
        event("unit_death", 10, unit_id=1),
        event("world_saved", 20, save_folder="region1", reason="periodic"),
    ])

    timeline = load_timeline(tmp_path)
    death = timeline[timeline["event_type"] == "unit_death"].iloc[0]

    assert is_true(death["saved"])


def test_events_after_the_last_save_are_provisional(tmp_path):
    """The hypothetical that motivated this: a siege wipes the fort and the
    player quits without saving. Those events are on disk in the log but
    were never written to the save."""
    write(tmp_path, "fort", [
        event("world_saved", 10, save_folder="region1", reason="periodic"),
        event("unit_death", 20, unit_id=1),
    ])

    timeline = load_timeline(tmp_path)
    death = timeline[timeline["event_type"] == "unit_death"].iloc[0]

    assert is_false(death["saved"])


def test_logs_with_no_save_markers_claim_nothing(tmp_path):
    """Every log written before world_saved existed has no markers at all.
    Those must read as UNKNOWN, not as unsaved -- otherwise the whole
    existing history would be reported as never written to disk, which the
    data does not support."""
    write(tmp_path, "fort", [event("unit_death", 10, unit_id=1)])

    timeline = load_timeline(tmp_path)

    assert timeline["saved"].isna().all()


def test_a_later_save_covers_earlier_play(tmp_path):
    """Save, play, save again: everything is on disk."""
    write(tmp_path, "fort", [
        event("world_saved", 10, save_folder="region1"),
        event("unit_death", 20, unit_id=1),
        event("world_saved", 30, save_folder="region1"),
    ])

    timeline = load_timeline(tmp_path)

    assert timeline["saved"].all()


def test_the_analysis_path_carries_saved_too(tmp_path):
    write(tmp_path, "fort", [
        event("unit_death", 10, unit_id=1, name="Urist", race=100),
        event("world_saved", 20, save_folder="region1"),
    ])

    deaths = load_sessions(tmp_path)["deaths"]

    assert is_true(deaths.iloc[0]["saved"])


def test_saved_is_independent_of_branch(tmp_path):
    """They answer different questions -- "was this written to disk" versus
    "did a later reload throw this away" -- and an event can be any
    combination of the two."""
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("world_saved", 15, save_folder="region1"),
        event("unit_death", 50, unit_id=1, name="Doomed"),
        event("session_started", 20),
    ])

    timeline = load_timeline(tmp_path, include_abandoned=True)
    death = timeline[timeline["event_type"] == "unit_death"].iloc[0]

    assert death["branch"] == BRANCH_ABANDONED
    assert is_false(death["saved"])


# ------------------------------------------------------------------
# The Bard's unremembered history
# ------------------------------------------------------------------

def frame(rows):
    events = pd.DataFrame(rows)
    events["absolute_tick"] = events["year"] * 403200 + events["tick"]
    return events


def row(event_type, tick, branch=BRANCH_KEPT, **payload):
    return {"tick": tick, "year": 100, "season": "spring",
            "event_type": event_type, "payload": payload, "branch": branch}


def test_a_discarded_death_is_marked_not_silently_mixed_in():
    """The whole point of showing it at all. An unmarked abandoned death
    reads exactly like a real one, which is the bug being fixed, not a
    feature."""
    entries = curate.curate(frame([
        row("unit_death", 10, name="Real", race=100),
        row("unit_death", 20, branch=BRANCH_ABANDONED, name="Lost", race=100),
    ]))
    texts = [e.text for e in entries]

    assert any(t.startswith(curate.UNREMEMBERED_MARKER) for t in texts)
    assert any(not t.startswith(curate.UNREMEMBERED_MARKER) for t in texts)


def test_a_history_with_no_discarded_events_is_unchanged():
    """Regression: the ordinary case must not gain a marker or change
    shape just because the column exists."""
    entries = curate.curate(frame([
        row("unit_death", 10, name="Urist", race=100),
    ]))

    assert entries
    assert not any(e.text.startswith(curate.UNREMEMBERED_MARKER)
                   for e in entries)


def test_the_two_histories_are_not_aggregated_together():
    """Aggregators collapse many events into one line. If both branches
    went through them at once, a fight that was reloaded away would be
    summed into the count for the fight that really happened -- one number,
    no way to tell it was wrong."""
    entries = curate.curate(frame([
        row("population_change", 10, population=40),
        row("population_change", 20, branch=BRANCH_ABANDONED, population=12),
    ]))
    texts = [e.text for e in entries]

    assert any("40" in t and not t.startswith(curate.UNREMEMBERED_MARKER)
               for t in texts)
    assert any("12" in t and t.startswith(curate.UNREMEMBERED_MARKER)
               for t in texts)


def test_entries_from_both_histories_stay_in_time_order():
    entries = curate.curate(frame([
        row("unit_death", 30, name="Late", race=100),
        row("unit_death", 10, branch=BRANCH_ABANDONED, name="Early", race=100),
    ]))

    assert [e.absolute_tick for e in entries] == sorted(
        e.absolute_tick for e in entries)


def test_curate_still_works_without_a_branch_column():
    """A notebook slicing its own dataframe, or any caller predating this."""
    events = frame([row("unit_death", 10, name="Urist", race=100)])
    events = events.drop(columns=["branch"])

    assert curate.curate(events)
