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
from pathlib import Path

import pytest

from analysis.ingest import list_log_sources


def write_log(directory, name, identity, events=3, first_unit=0):
    """One session log: a session_started carrying `identity`, then events.

    `first_unit` keeps unit ids distinct between files. Reusing them makes
    the deaths look like the same unit reported twice, which ingest
    deliberately collapses (see _drop_repeat_events) -- so a fixture that
    reuses ids is testing the de-duplicator, not the grouping.
    """
    lines = [{"tick": 1, "year": 100, "season": "spring",
              "event_type": "session_started", "payload": identity}]
    lines += [{"tick": 10 + i, "year": 100, "season": "spring",
               "event_type": "unit_death", "payload": {"unit_id": first_unit + i}}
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

    write_log(tmp_path, "region4", FORT, events=5, first_unit=0)
    write_log(tmp_path, "autosave_1", FORT, events=3, first_unit=100)
    (source,) = list_log_sources(tmp_path)

    timeline = load_timeline(source["files"])

    assert len(timeline) == source["events"]


# ------------------------------------------------------------------
# Manual grouping, for logs that can't identify themselves
# ------------------------------------------------------------------

def write_manifest(directory, label, files):
    (directory / "fort_groups.json").write_text(
        json.dumps({"groups": [{"label": label, "files": files}]}),
        encoding="utf-8")


def test_a_manifest_groups_logs_that_carry_no_identity(tmp_path):
    """The real case: six legacy files, one fort, nothing in them saying so."""
    write_log(tmp_path, "region4", {}, first_unit=0)
    write_log(tmp_path, "autosave_1", {}, first_unit=100)
    write_log(tmp_path, "dig", {}, first_unit=200)
    write_manifest(tmp_path, "Region4 fort",
                   ["session_region4.jsonl", "session_autosave_1.jsonl",
                    "session_dig.jsonl"])

    (source,) = list_log_sources(tmp_path)

    assert source["label"] == "Region4 fort"
    assert len(source["files"]) == 3


def test_a_manifest_does_not_swallow_unrelated_logs(tmp_path):
    """region2 is a different world and must stay its own source even when
    a manifest is present."""
    write_log(tmp_path, "region4", {}, first_unit=0)
    write_log(tmp_path, "region2", {}, first_unit=100)
    write_manifest(tmp_path, "Region4 fort", ["session_region4.jsonl"])

    labels = {s["label"] for s in list_log_sources(tmp_path)}

    assert labels == {"Region4 fort", "region2"}


def test_a_manifest_naming_a_missing_file_still_works(tmp_path):
    """Deleting a log shouldn't break the manifest that mentions it."""
    write_log(tmp_path, "region4", {})
    write_manifest(tmp_path, "Region4 fort",
                   ["session_region4.jsonl", "session_gone.jsonl"])

    (source,) = list_log_sources(tmp_path)

    assert len(source["files"]) == 1


def test_a_manifest_can_bridge_legacy_logs_to_an_identified_one(tmp_path):
    """The real Dangledmines case, and the reason the manifest outranks
    identity rather than merely filling in for its absence.

    Six legacy files carry no identity; the seventh, written by the current
    script, carries its own. Nothing can group those automatically -- the
    legacy ones can't be matched to anything -- so without this the fort
    splits in two again, for a new reason. A human states the answer and it
    wins over the identity-based grouping.
    """
    write_log(tmp_path, "region4", {}, first_unit=0)
    write_log(tmp_path, "dig", {}, first_unit=100)
    write_log(tmp_path, "The_Boat_of_Grooving_425", FORT, first_unit=200)
    write_manifest(tmp_path, "Dangledmines",
                   ["session_region4.jsonl", "session_dig.jsonl",
                    "session_The_Boat_of_Grooving_425.jsonl"])

    (source,) = list_log_sources(tmp_path)

    assert source["label"] == "Dangledmines"
    assert len(source["files"]) == 3


def test_a_manifest_may_name_a_file_that_does_not_exist_yet(tmp_path):
    """How a rename lands without re-fragmenting the fort. The logger used
    to name logs after the fort's GROUP and now names them after the site,
    so the next log has a different filename -- listing it in advance means
    it joins the fort the moment it appears, rather than showing up as a
    separate source until someone notices."""
    write_log(tmp_path, "The_Boat_of_Grooving_425", FORT, first_unit=0)
    write_manifest(tmp_path, "Dangledmines",
                   ["session_The_Boat_of_Grooving_425.jsonl",
                    "session_Dangledmines_425.jsonl"])

    (source,) = list_log_sources(tmp_path)
    assert len(source["files"]) == 1

    # ...and once the renamed log appears, it joins without a manifest edit.
    write_log(tmp_path, "Dangledmines_425", FORT, first_unit=100)

    (source,) = list_log_sources(tmp_path)
    assert len(source["files"]) == 2


def test_a_corrupt_manifest_is_ignored_rather_than_fatal(tmp_path):
    write_log(tmp_path, "region4", {})
    (tmp_path / "fort_groups.json").write_text("{not json", encoding="utf-8")

    assert len(list_log_sources(tmp_path)) == 1


# ------------------------------------------------------------------
# Repeat deaths -- DFHack reports some units dead more than once
# ------------------------------------------------------------------

def death(unit_id, year, tick, name="Urist"):
    return {"tick": tick, "year": year, "season": "spring",
            "event_type": "unit_death",
            "payload": {"unit_id": unit_id, "name": name, "race": 100}}


def write_events(directory, name, events):
    path = directory / f"session_{name}.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n",
                    encoding="utf-8")
    return path


def test_a_unit_reported_dead_twice_dies_once(tmp_path):
    """DFHack's manageUnitDeathEvent tracks living units per PROCESS, so a
    corpse still on the map at load is re-added as living and fires a second
    death when it's finally removed. Real logs had 7 of these in one file."""
    from analysis.ingest import load_sessions

    write_events(tmp_path, "fort", [death(288, 113, 1000), death(288, 115, 9000)])

    deaths = load_sessions(tmp_path)["deaths"]

    assert len(deaths) == 1


def test_the_first_death_is_the_one_kept(tmp_path):
    """The later report is of a unit that was already dead. Keeping it would
    stretch that unit's lifetime by however long the corpse lingered --
    which is exactly what the survival analysis measures."""
    from analysis.ingest import load_sessions

    write_events(tmp_path, "fort", [death(288, 115, 9000), death(288, 113, 1000)])

    deaths = load_sessions(tmp_path)["deaths"]

    assert deaths.iloc[0]["year"] == 113


def test_first_means_first_in_game_time_not_in_file_order(tmp_path):
    """Once several files load as one fort they arrive in filename order,
    which has nothing to do with chronology."""
    from analysis.ingest import load_sessions

    write_events(tmp_path, "a_later", [death(288, 115, 9000)])
    write_events(tmp_path, "b_earlier", [death(288, 113, 1000)])

    deaths = load_sessions(tmp_path)["deaths"]

    assert len(deaths) == 1
    assert deaths.iloc[0]["year"] == 113


def test_different_units_are_not_collapsed(tmp_path):
    from analysis.ingest import load_sessions

    write_events(tmp_path, "fort", [death(1, 113, 1000), death(2, 113, 1001)])

    assert len(load_sessions(tmp_path)["deaths"]) == 2


def test_deaths_without_a_unit_id_are_left_alone():
    """A death with no unit_id can't be matched to any other, so it must
    pass through rather than being collapsed into the previous one.

    Tested against the de-duplicator directly, not through load_sessions:
    the wider pipeline requires unit_id for other reasons, and every log the
    Lua script writes has one. This pins the de-duplicator's own rule
    without claiming the pipeline supports id-less deaths.
    """
    from analysis.ingest import _drop_repeat_events

    envelopes = [
        {"year": 113, "tick": 1, "event_type": "unit_death",
         "payload": {"name": "Nameless"}},
        {"year": 113, "tick": 2, "event_type": "unit_death",
         "payload": {"name": "Other"}},
    ]

    assert len(_drop_repeat_events(envelopes)) == 2


def test_the_same_announcement_is_only_counted_once():
    """`report_id` is DF's own announcement id, unique per world -- so the
    same id twice is one announcement recorded twice, never two events.

    Files written under different save names overlap in time and re-record
    the same announcements, so this appears as soon as a fort's logs are
    read together: 274 ids appearing 2-3 times on one real stitched fort.
    It inflates the per-battle blow counts, which are what the account
    leans on once individual strikes stop being quoted.
    """
    from analysis.ingest import _drop_repeat_events

    envelopes = [
        {"year": 113, "tick": 1, "event_type": "combat_strike",
         "payload": {"report_id": 1}},
        {"year": 113, "tick": 1, "event_type": "combat_strike",
         "payload": {"report_id": 1}},
    ]

    assert len(_drop_repeat_events(envelopes)) == 1


def test_distinct_announcements_all_survive():
    """The bound has to be per id, not a blanket collapse of repeats --
    a fight is many separate reports that look much alike."""
    from analysis.ingest import _drop_repeat_events

    envelopes = [
        {"year": 113, "tick": 1, "event_type": "combat_strike",
         "payload": {"report_id": rid, "text": "The champion stabs."}}
        for rid in (1, 2, 3)
    ]

    assert len(_drop_repeat_events(envelopes)) == 3


def test_events_with_no_id_of_any_kind_pass_through():
    """population_change and friends carry neither unit_id nor report_id,
    and legitimately repeat. They must not be collapsed into one."""
    from analysis.ingest import _drop_repeat_events

    envelopes = [
        {"year": 113, "tick": 1, "event_type": "population_change",
         "payload": {"population": 40}},
        {"year": 113, "tick": 2, "event_type": "population_change",
         "payload": {"population": 41}},
    ]

    assert len(_drop_repeat_events(envelopes)) == 2


# ------------------------------------------------- from a file back to a fort

def test_the_default_log_is_the_newest_file_of_the_busiest_fort(tmp_path,
                                                                monkeypatch):
    """`find_default_log` returns a HANDLE on a fort, and it used to return
    `files[0]` — the order the grouping loop happened to build, not anything
    meaningful. On the real 8-file Dangledmines fort that was
    `session_region4.jsonl`, a log untouched for weeks, so `python -m bard
    --text` rendered an old file's sessions while every fort-wide view showed
    the fort. Newest is the file a player would recognise as "the one I was
    just playing".
    """
    import os
    from bard import app as app_module

    old = write_log(tmp_path, "region4", FORT, events=3, first_unit=0)
    new = write_log(tmp_path, "Silverhalls_425", FORT, events=3, first_unit=50)
    os.utime(old, (1_000_000, 1_000_000))
    os.utime(new, (2_000_000, 2_000_000))

    monkeypatch.setattr(app_module, "DEFAULT_LOG_DIR", tmp_path)
    assert app_module.find_default_log() == new


def test_a_member_file_resolves_back_to_the_whole_fort(tmp_path):
    """The fix for the other half: `--text` loaded only the file it was
    handed while `--fort` loaded the group, so one command line gave two
    different answers about the same fort. Both now resolve through here."""
    from bard.__main__ import _source_for

    first = write_log(tmp_path, "region4", FORT, events=3, first_unit=0)
    write_log(tmp_path, "dig", FORT, events=3, first_unit=50)
    write_log(tmp_path, "autosave_1", FORT, events=3, first_unit=100)

    label, source = _source_for(first)
    assert len(source["files"]) == 3, "one member must resolve to every file of its fort"
    assert "Silverhalls" in label


def test_an_ungrouped_file_resolves_to_itself(tmp_path):
    """Logs written before sessions carried a fort identity cannot be
    grouped, and must still be readable on their own rather than raising."""
    from bard.__main__ import _source_for

    lone = tmp_path / "session_ancient.jsonl"
    lone.write_text('{"tick": 1, "year": 100, "season": "spring", '
                    '"event_type": "unit_death", "payload": {"unit_id": 1}}\n',
                    encoding="utf-8")
    label, source = _source_for(lone)
    assert [Path(f) for f in source["files"]] == [lone]
    # `list_log_sources` still lists it, as a source of one, with the
    # `session_` prefix stripped -- so the literal-stem fallback inside
    # `_source_for` is only reached for a path outside the log directory.
    assert label == "ancient (year 100)"
