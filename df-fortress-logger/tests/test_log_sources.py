"""Grouping session logs by fort.

The bug: the logger named each log after the SAVE FOLDER, which DF changes
on every save-as and every autosave. One real fort ended up spread across
six files -- session_region4, session_dig, session_drain,
session_gabbro_floodgate, session_autosave_1, session_autosave_2 -- which
splits the timeline, computes "fort-wide" stats on a fragment, and breaks
the report_attribution join outright, since an attribution event and the
combat report it describes can land in different files.

Sessions now carry their fort identity, so files regroup regardless of what
they are called. These cover that, and the fact that logs written BEFORE
the identity existed must not be guessed into groups.
"""

import json

import pytest

from analysis.ingest import list_log_sources


def write_log(directory, name, identity, events=3):
    """One session log: a session_started carrying `identity`, then events."""
    lines = [{"tick": 1, "year": 100, "season": "spring",
              "event_type": "session_started", "payload": identity}]
    lines += [{"tick": 10 + i, "year": 100, "season": "spring",
               "event_type": "unit_death", "payload": {"unit_id": i}}
              for i in range(events)]
    path = directory / f"session_{name}.jsonl"
    path.write_text(
        "\n".join(json.dumps(line) for line in lines) + "\n", encoding="utf-8")
    return path


FORT = {"world_name": "Bandedbolts", "fort_name": "Silverhalls",
        "fort_entity_id": 42}


def test_one_fort_saved_under_many_names_is_one_source(tmp_path):
    """The whole point. These are the real filenames from the fort that
    exposed this -- a save-as, an autosave, and the original."""
    write_log(tmp_path, "region4", FORT)
    write_log(tmp_path, "dig", FORT)
    write_log(tmp_path, "autosave_1", FORT)

    sources = list_log_sources(tmp_path)

    assert len(sources) == 1
    assert len(sources[0]["files"]) == 3


def test_a_grouped_fort_totals_the_events_of_all_its_files(tmp_path):
    write_log(tmp_path, "region4", FORT, events=10)
    write_log(tmp_path, "autosave_1", FORT, events=4)

    (source,) = list_log_sources(tmp_path)

    # 10 + 4 events, plus the two session_started lines.
    assert source["events"] == 16


def test_different_forts_stay_separate(tmp_path):
    write_log(tmp_path, "region4", FORT)
    write_log(tmp_path, "region2", {"world_name": "Bandedbolts",
                                    "fort_name": "Goldmine",
                                    "fort_entity_id": 7})

    assert len(list_log_sources(tmp_path)) == 2


def test_the_entity_id_separates_forts_that_share_a_name(tmp_path):
    """Two forts in one world can be called the same thing; the entity id
    is what actually identifies them."""
    write_log(tmp_path, "first", {"world_name": "W", "fort_name": "Hillhome",
                                  "fort_entity_id": 1})
    write_log(tmp_path, "second", {"world_name": "W", "fort_name": "Hillhome",
                                   "fort_entity_id": 2})

    assert len(list_log_sources(tmp_path)) == 2


def test_legacy_logs_are_not_guessed_into_groups(tmp_path):
    """Logs written before fort identity existed have an empty
    session_started payload. They genuinely cannot be attributed, and
    merging them on a hunch would splice two forts into one timeline --
    a far worse failure than leaving them listed separately."""
    write_log(tmp_path, "region4", {})
    write_log(tmp_path, "autosave_1", {})

    sources = list_log_sources(tmp_path)

    assert len(sources) == 2
    assert {s["label"] for s in sources} == {"region4", "autosave_1"}


def test_a_legacy_log_and_an_identified_one_do_not_merge(tmp_path):
    write_log(tmp_path, "region4", {})
    write_log(tmp_path, "silverhalls_42", FORT)

    assert len(list_log_sources(tmp_path)) == 2


def test_a_grouped_source_is_labelled_by_fort_not_filename(tmp_path):
    write_log(tmp_path, "autosave_1", FORT)

    (source,) = list_log_sources(tmp_path)

    assert source["label"] == "Silverhalls — Bandedbolts"


def test_empty_logs_are_not_offered(tmp_path):
    (tmp_path / "session_empty.jsonl").write_text("", encoding="utf-8")
    write_log(tmp_path, "region4", FORT)

    assert len(list_log_sources(tmp_path)) == 1


def test_sources_are_newest_first(tmp_path):
    import os
    old = write_log(tmp_path, "old", {"world_name": "W", "fort_entity_id": 1})
    new = write_log(tmp_path, "new", {"world_name": "W", "fort_entity_id": 2})
    os.utime(old, (1_000_000, 1_000_000))

    labels = [s["files"][0].name for s in list_log_sources(tmp_path)]

    assert labels[0] == new.name


def test_a_grouped_fort_loads_as_one_timeline(tmp_path):
    """Grouping is only useful if the loaders accept the file list it
    produces -- otherwise the fort is still read one fragment at a time."""
    from analysis.ingest import load_timeline

    write_log(tmp_path, "region4", FORT, events=5)
    write_log(tmp_path, "autosave_1", FORT, events=3)
    (source,) = list_log_sources(tmp_path)

    timeline = load_timeline(source["files"])

    assert len(timeline) == source["events"]
