"""Tests for analysis.ingest.split_sessions.

These exist because of a real bug: split_sessions had a rescue path for
events logged BEFORE the first session_started but none for events logged
AFTER the final session_ended, and play does continue past one. On a real
367-event log that silently discarded 318 events -- 87% -- and the only
symptom was a Bard account that looked like a quiet fort.

Nothing threw. That's the point of the first test below: the function's
contract isn't "split on markers", it's "account for every event", and
only the second version is checkable.
"""

import pandas as pd
import pytest

from analysis.ingest import TICKS_PER_YEAR, split_sessions

DEATH = "unit_death"
START = "session_started"
END = "session_ended"


def timeline(event_types):
    """A minimal timeline dataframe, shaped like load_timeline's output.

    Ticks ascend so absolute_tick ordering matches list order, which keeps
    each case readable as a literal sequence of markers and events.
    """
    frame = pd.DataFrame([
        {"tick": i * 10, "year": 64, "season": "spring",
         "event_type": event_type, "payload": {}}
        for i, event_type in enumerate(event_types)
    ], columns=["tick", "year", "season", "event_type", "payload"])
    if frame.empty:
        frame["absolute_tick"] = pd.Series(dtype="int64")
        return frame
    frame["absolute_tick"] = frame["year"] * TICKS_PER_YEAR + frame["tick"]
    return frame


# Every shape a real log has been seen to take, plus the degenerate ones.
ARRANGEMENTS = {
    "no markers at all": [DEATH, DEATH, DEATH],
    "clean single session": [START, DEATH, DEATH, END],
    "trailing events after the last end": [START, DEATH, END, DEATH, DEATH],
    "events before the first start": [DEATH, DEATH, START, DEATH, END],
    "both leading and trailing": [DEATH, START, DEATH, END, DEATH],
    "start with no end (still playing)": [START, DEATH, DEATH],
    "two clean sessions": [START, DEATH, END, START, DEATH, END],
    "back-to-back starts (logger reloaded)": [START, START, DEATH, END],
    "end with no start": [DEATH, END, DEATH],
    "markers only, no events": [START, END],
    # Looks impossible -- a fort isn't played between sessions -- but once a
    # fort's several log files load as one timeline and sort by game time,
    # the markers from different files interleave and one file's events land
    # inside another file's gap. 1,034 events (5% of the fort) were being
    # dropped here on the real Region4 logs, and no arrangement above has
    # this shape, which is why the invariant passed while the bug was live.
    "events between one session's end and the next's start": [
        START, DEATH, END, DEATH, DEATH, START, DEATH, END,
    ],
    "a gap before a session that never ends": [START, END, DEATH, START, DEATH],
    "the real region2 shape": (
        [DEATH] * 27 + [START, START] + [DEATH] * 17 + [END, START, START, END]
        + [DEATH] * 318
    ),
}


@pytest.mark.parametrize("name", list(ARRANGEMENTS))
def test_every_event_lands_in_exactly_one_session(name):
    """The invariant the 87% bug violated.

    Stated as conservation rather than as a cutting rule, because that's
    the version you can check: "split on markers" is satisfied by a
    function that quietly drops the tail, "account for everything" isn't.
    """
    events = ARRANGEMENTS[name]
    sessions = split_sessions(timeline(events))
    covered = sum(len(session["events"]) for session in sessions)
    assert covered == len(events), (
        f"{name}: {len(events) - covered} of {len(events)} events "
        f"were dropped by split_sessions"
    )


@pytest.mark.parametrize("name", list(ARRANGEMENTS))
def test_sessions_are_returned_oldest_first(name):
    sessions = split_sessions(timeline(ARRANGEMENTS[name]))
    starts = [session["start_tick"] for session in sessions]
    assert starts == sorted(starts), f"{name}: sessions are out of order"


@pytest.mark.parametrize("name", list(ARRANGEMENTS))
def test_no_empty_sessions_are_returned(name):
    """An entry with no events is noise in the sidebar -- it can't be sung
    about and gives the player nothing to choose between."""
    sessions = split_sessions(timeline(ARRANGEMENTS[name]))
    assert all(len(session["events"]) > 0 for session in sessions), name


def test_empty_timeline_returns_nothing():
    assert split_sessions(timeline([])) == []
    assert split_sessions(pd.DataFrame()) == []


def test_events_before_the_first_marker_are_kept_as_early_history():
    sessions = split_sessions(timeline([DEATH, DEATH, START, DEATH, END]))
    assert sessions[0]["label"].startswith("Unmarked early history")
    assert len(sessions[0]["events"]) == 2


def test_events_after_the_last_marker_are_kept_as_later_history():
    """The regression test for the actual bug.

    Before the fix these two trailing deaths belonged to no session and
    vanished without a word.
    """
    sessions = split_sessions(timeline([START, DEATH, END, DEATH, DEATH]))
    assert sessions[-1]["label"].startswith("Unmarked later history")
    assert len(sessions[-1]["events"]) == 2


def test_trailing_history_is_flagged_incomplete():
    """It runs to the end of the file, so it can't be known to be finished
    -- same status as a session whose end marker never arrived."""
    sessions = split_sessions(timeline([START, DEATH, END, DEATH]))
    assert sessions[-1]["complete"] is False


def test_a_session_with_its_end_marker_is_complete():
    sessions = split_sessions(timeline([START, DEATH, END]))
    assert sessions[0]["complete"] is True


def test_a_session_still_running_is_incomplete():
    sessions = split_sessions(timeline([START, DEATH, DEATH]))
    assert sessions[0]["complete"] is False


def test_a_log_with_no_markers_is_one_unmarked_stretch():
    sessions = split_sessions(timeline([DEATH, DEATH, DEATH]))
    assert len(sessions) == 1
    assert sessions[0]["label"].startswith("Unmarked history")


def test_the_real_log_shape_recovers_the_bulk_of_its_events():
    """Guards the specific failure: the 318-event tail was the whole fort.

    A version of split_sessions that drops it would still pass a naive
    "returns some sessions" check, so assert where the mass actually is.
    """
    sessions = split_sessions(timeline(ARRANGEMENTS["the real region2 shape"]))
    biggest = max(len(session["events"]) for session in sessions)
    assert biggest == 318
