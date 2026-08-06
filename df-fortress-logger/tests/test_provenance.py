"""Provenance, and the playthroughs a reload threw away.

Dwarf Fortress history is a tree of saves, not a line: loading an older
save abandons everything played after it. The log is append-only, so it
flattens that tree and the narrative ends up telling both versions.

The real Region4 logs contain five reloads. Two consequences measured
there, and both are covered below:
  * Aban Gusilolon "Coppergear", Clothier died only in a branch that was
    reloaded away from -- the account mourned a dwarf who is alive.
  * A troglodyte died at tick 289381 in the abandoned branch and 344335 in
    the surviving one. "Keep the first death" kept the abandoned time,
    quietly shortening that unit's lifetime by 46 in-game days in exactly
    the column the survival analysis fits.

`source_file` is the other half: once several files load as one fort,
"which log did this come from" is the first question any duplicate or gap
investigation needs, and it was unanswerable.
"""

import json

import pytest

from analysis.ingest import (
    BRANCH_ABANDONED,
    BRANCH_KEPT,
    load_sessions,
    load_timeline,
)

TICKS_PER_YEAR = 403200


def event(event_type, tick, year=100, **payload):
    return {"tick": tick, "year": year, "season": "spring",
            "event_type": event_type, "payload": payload}


def write(directory, name, events):
    path = directory / f"session_{name}.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n",
                    encoding="utf-8")
    return path


# ------------------------------------------------------------------
# Provenance
# ------------------------------------------------------------------

def test_every_event_records_which_file_it_came_from(tmp_path):
    write(tmp_path, "fort", [event("population_change", 10, population=40)])

    timeline = load_timeline(tmp_path)

    assert timeline.iloc[0]["source_file"] == "session_fort.jsonl"


def test_provenance_survives_several_files_loading_as_one_fort(tmp_path):
    """The case it exists for -- after grouping, the events are interleaved
    by game time and nothing else says where each came from."""
    a = write(tmp_path, "aaa", [event("population_change", 10, population=1)])
    b = write(tmp_path, "bbb", [event("population_change", 20, population=2)])

    timeline = load_timeline([a, b])

    assert set(timeline["source_file"]) == {"session_aaa.jsonl",
                                            "session_bbb.jsonl"}


def test_the_analysis_path_gets_provenance_too(tmp_path):
    """A survival curve fitted over the wrong branch is wrong in a way
    nothing downstream would reveal, so load_sessions needs this as much as
    the narrative path does."""
    write(tmp_path, "fort", [
        event("unit_death", 10, unit_id=1, name="Urist", race=100)])

    deaths = load_sessions(tmp_path)["deaths"]

    assert deaths.iloc[0]["source_file"] == "session_fort.jsonl"
    assert deaths.iloc[0]["branch"] == BRANCH_KEPT


# ------------------------------------------------------------------
# Branch detection
# ------------------------------------------------------------------

def test_a_normal_fort_abandons_nothing(tmp_path):
    """Time only moves forward, so there is no branch to detect. This is
    the common case and it must stay untouched."""
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("unit_death", 20, unit_id=1),
        event("session_ended", 30),
        event("session_started", 40),
        event("unit_death", 50, unit_id=2),
    ])

    timeline = load_timeline(tmp_path, include_abandoned=True)

    assert set(timeline["branch"]) == {BRANCH_KEPT}


def test_a_reload_to_an_earlier_point_abandons_what_came_after(tmp_path):
    """The core rule. The session starting at tick 20 rewinds past the
    death at 50, so that death is on a branch that no longer exists."""
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("unit_death", 50, unit_id=1, name="Doomed"),
        event("session_started", 20),
        event("unit_death", 60, unit_id=2, name="Real"),
    ])

    timeline = load_timeline(tmp_path, include_abandoned=True)
    by_name = {r["payload"].get("name"): r["branch"]
               for _, r in timeline.iterrows()
               if r["event_type"] == "unit_death"}

    assert by_name["Doomed"] == BRANCH_ABANDONED
    assert by_name["Real"] == BRANCH_KEPT


def test_events_before_the_rewind_point_are_untouched(tmp_path):
    """Rewinding to tick 20 does not un-happen the first 20 ticks."""
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("unit_death", 15, unit_id=1, name="Early"),
        event("unit_death", 50, unit_id=2, name="Late"),
        event("session_started", 20),
    ])

    timeline = load_timeline(tmp_path, include_abandoned=True)
    by_name = {r["payload"].get("name"): r["branch"]
               for _, r in timeline.iterrows()
               if r["event_type"] == "unit_death"}

    assert by_name["Early"] == BRANCH_KEPT
    assert by_name["Late"] == BRANCH_ABANDONED


def test_the_unreplayed_tail_of_a_cut_branch_is_still_abandoned(tmp_path):
    """Rewinding to 20 and only playing to 30 does not rescue the events at
    50-60 from the old branch. The branch was cut at 20; nothing after that
    point on it survives, replayed or not."""
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("unit_death", 50, unit_id=1, name="Far"),
        event("session_started", 20),
        event("unit_death", 30, unit_id=2, name="New"),
    ])

    timeline = load_timeline(tmp_path, include_abandoned=True)
    by_name = {r["payload"].get("name"): r["branch"]
               for _, r in timeline.iterrows()
               if r["event_type"] == "unit_death"}

    assert by_name["Far"] == BRANCH_ABANDONED
    assert by_name["New"] == BRANCH_KEPT


def test_only_a_session_start_counts_as_a_rewind(tmp_path):
    """Deliberately conservative. A false positive silently deletes real
    history from the account; a false negative just leaves things as they
    already are. An out-of-order event without a world load is not
    evidence of a reload."""
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("unit_death", 50, unit_id=1),
        event("population_change", 20, population=5),
    ])

    timeline = load_timeline(tmp_path, include_abandoned=True)

    assert set(timeline["branch"]) == {BRANCH_KEPT}


def test_rewinds_are_not_inferred_across_files(tmp_path):
    """Within a file, append order IS process order. Across files it is
    recoverable only from filesystem timestamps -- the kind of silent
    inference that would splice two histories together on a hunch."""
    a = write(tmp_path, "aaa", [
        event("session_started", 10),
        event("unit_death", 50, unit_id=1),
    ])
    b = write(tmp_path, "bbb", [
        event("session_started", 20),
        event("unit_death", 60, unit_id=2),
    ])

    timeline = load_timeline([a, b], include_abandoned=True)

    assert set(timeline["branch"]) == {BRANCH_KEPT}


# ------------------------------------------------------------------
# What the loaders return
# ------------------------------------------------------------------

def test_abandoned_events_are_excluded_by_default(tmp_path):
    """The bug this fixes: the account narrating things that did not
    happen in the history the fort actually has."""
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("unit_death", 50, unit_id=1, name="Doomed"),
        event("session_started", 20),
    ])

    timeline = load_timeline(tmp_path)

    assert len(timeline[timeline["event_type"] == "unit_death"]) == 0


def test_abandoned_events_can_be_asked_for(tmp_path):
    """Nothing is ever removed from the logs, so a "history the world does
    not remember" view stays possible."""
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("unit_death", 50, unit_id=1, name="Doomed"),
        event("session_started", 20),
    ])

    timeline = load_timeline(tmp_path, include_abandoned=True)

    assert len(timeline[timeline["event_type"] == "unit_death"]) == 1


def test_the_survival_table_excludes_abandoned_deaths(tmp_path):
    """Measured for real: Aban Gusilolon "Coppergear", Clothier died only
    in a branch that was reloaded away from, and is alive in the canonical
    history."""
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("unit_death", 50, unit_id=735, name="Aban", race=100),
        event("session_started", 20),
    ])

    assert len(load_sessions(tmp_path)["deaths"]) == 0


# ------------------------------------------------------------------
# The interaction with de-duplication
# ------------------------------------------------------------------

def test_a_death_replayed_at_a_different_time_keeps_the_surviving_one(tmp_path):
    """The troglodyte case, and the sharpest reason de-duplication had to
    become branch-aware.

    The unit dies at 50 in the branch that was thrown away and at 80 in the
    one that survived. De-duplicating on unit_id alone keeps whichever came
    first in GAME time -- the abandoned one -- so the death is recorded 30
    ticks early and `duration` (arrival -> death) is short by that much.
    That is the exact column the survival analysis fits, and nothing
    downstream would ever look wrong.
    """
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("unit_arrival", 5, unit_id=1, name="Trog", race=100),
        event("unit_death", 50, unit_id=1, name="Trog", race=100),
        event("session_started", 20),
        event("unit_death", 80, unit_id=1, name="Trog", race=100),
    ])

    deaths = load_sessions(tmp_path)["deaths"]

    assert len(deaths) == 1
    assert deaths.iloc[0]["tick"] == 80


def test_repeat_deaths_within_one_branch_still_collapse(tmp_path):
    """Regression: DFHack's per-process livingUnits bug re-reports a death
    long after the fact, with no reload involved. That must still collapse
    to the FIRST report -- the opposite rule to the replay case above, and
    the reason the two are told apart by branch rather than by id alone."""
    write(tmp_path, "fort", [
        event("session_started", 10),
        event("unit_death", 50, unit_id=1, name="Urist", race=100),
        event("unit_death", 900, unit_id=1, name="Urist", race=100),
    ])

    deaths = load_sessions(tmp_path)["deaths"]

    assert len(deaths) == 1
    assert deaths.iloc[0]["tick"] == 50
