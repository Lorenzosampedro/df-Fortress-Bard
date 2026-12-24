"""Two forts, or two saves of one fort, must never be told as one.

Phase 36a. None of this raised: one fort's dead were filed as "abandoned" by
the other's earlier start, and real announcements were dropped as repeats of
strangers that happened to share an id. The ids are DF's, and DF deals them
out again to every copy of a world and after every reload.
"""

import json

from analysis.fort_views import build_report_attribution
from analysis.ingest import list_log_sources, load_fort, load_timeline


def event(kind, year, tick, **payload):
    return {"event_type": kind, "year": year, "tick": tick,
            "season": "spring", "payload": payload}


def started(year, tick, name=None, world="W", entity=425, **more):
    payload = {"world_name": world, "fort_entity_id": entity, **more}
    if name:
        payload["fort_name"] = name
    return event("session_started", year, tick, **payload)


def died(year, tick, unit, name, race=572):
    return event("unit_death", year, tick, unit_id=unit, name=name, race=race)


def write(directory, name, *events):
    path = directory / f"session_{name}.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in events),
                    encoding="utf-8")
    return path


def dead(timeline):
    rows = timeline[timeline["event_type"] == "unit_death"]
    return sorted(payload["name"] for payload in rows["payload"])


def the_dead_of_each(directory):
    return {source["label"]: dead(load_timeline(source))
            for source in list_log_sources(directory)}


# -- two forts ---------------------------------------------------------------

def test_forts_from_two_copies_of_a_world_stay_apart(tmp_path):
    """Both embarks are dealt the same entity id under the same world name."""
    write(tmp_path, "Axe_425", started(105, 0, "Axe"), died(105, 5, 1, "Urist"))
    write(tmp_path, "Bell_425", started(100, 0, "Bell"), died(100, 5, 1, "Kol"))
    assert the_dead_of_each(tmp_path) == {"Axe — W": ["Urist"],
                                          "Bell — W": ["Kol"]}


def test_two_worlds_sharing_one_file_are_two_forts(tmp_path):
    """The file is named for the fort and the entity id, not for the world."""
    write(tmp_path, "Axe_425",
          started(105, 0, "Axe", "W1"), died(105, 5, 1, "Urist"),
          started(100, 0, "Axe", "W2"), died(100, 5, 1, "Kol"))
    assert the_dead_of_each(tmp_path) == {"Axe — W1": ["Urist"],
                                          "Axe — W2": ["Kol"]}


def test_nameless_forts_sharing_the_worlds_file_are_two_forts(tmp_path):
    write(tmp_path, "W",
          started(105, 0, entity=425), died(105, 5, 1, "Urist"),
          started(104, 0, entity=610), died(104, 5, 1, "Kol"))
    found = [dead(load_timeline(s)) for s in list_log_sources(tmp_path)]
    assert sorted(found) == [["Kol"], ["Urist"]]


def test_a_shared_file_read_whole_abandons_neither_fort(tmp_path):
    """A path names a file, and nobody has said which fort is wanted."""
    path = write(tmp_path, "Axe_425",
                 started(105, 0, "Axe", "W1"), died(105, 5, 1, "Urist"),
                 started(100, 0, "Axe", "W2"), died(100, 5, 1, "Kol"))
    assert dead(load_timeline(path)) == ["Kol", "Urist"]


def test_both_views_of_a_source_hold_the_same_fort(tmp_path):
    write(tmp_path, "Axe_425",
          started(105, 0, "Axe", "W1"), died(105, 5, 1, "Urist"),
          started(100, 0, "Axe", "W2"), died(100, 5, 1, "Kol"))
    for source in list_log_sources(tmp_path):
        fort = load_fort(source)
        assert list(fort["dataframes"]["deaths"]["name"]) == dead(fort["timeline"])
        assert source["events"] == len(fort["timeline"]) == 2


# -- one fort, still one -----------------------------------------------------

def test_a_fort_once_logged_under_its_groups_name_is_still_one(tmp_path):
    """Old logs put the group's name where the fort's belongs."""
    write(tmp_path, "Boat_425", started(100, 0, "The Boat"), died(100, 5, 1, "Kol"))
    write(tmp_path, "Axe_425", started(101, 0, "Axe", group_name="The Boat"),
          died(101, 5, 2, "Urist"))
    (source,) = list_log_sources(tmp_path)
    assert dead(load_timeline(source)) == ["Kol", "Urist"]


def test_a_nameless_log_joins_the_only_fort_it_can_be(tmp_path):
    write(tmp_path, "W", started(100, 0), died(100, 5, 1, "Kol"))
    write(tmp_path, "Axe_425", started(101, 0, "Axe"), died(101, 5, 2, "Urist"))
    (source,) = list_log_sources(tmp_path)
    assert dead(load_timeline(source)) == ["Kol", "Urist"]


def test_a_nameless_log_that_could_be_either_is_not_guessed(tmp_path):
    write(tmp_path, "W", started(100, 0), died(100, 5, 1, "Kol"))
    write(tmp_path, "Axe_425", started(101, 0, "Axe"), died(101, 5, 2, "Urist"))
    write(tmp_path, "Bell_425", started(101, 0, "Bell"), died(101, 5, 3, "Id"))
    assert sorted(dead(load_timeline(s)) for s in list_log_sources(tmp_path)) == [
        ["Id"], ["Kol"], ["Urist"]]


def test_a_log_of_nothing_but_markers_is_not_a_fort(tmp_path):
    """Written at world load, before the fort has a name: 23 lines in one real
    file, offered in the menu as a fort of its own."""
    write(tmp_path, "W", started(100, 0), event("session_ended", 100, 0))
    write(tmp_path, "Axe_425", started(101, 0, "Axe"), died(101, 5, 2, "Urist"))
    (source,) = list_log_sources(tmp_path)
    assert source["label"] == "Axe — W" and len(source["files"]) == 1


# -- two saves of one fort ---------------------------------------------------

def said(year, tick, number, text):
    return event("combat_strike", year, tick, report_id=number, text=text)


def test_an_id_used_again_for_other_words_is_another_announcement(tmp_path):
    """259 ids repeat on the real fort, and all 259 say something else."""
    write(tmp_path, "a", started(100, 0, "Axe"), said(100, 5, 7, "A stabs B!"))
    write(tmp_path, "b", started(100, 0, "Axe"), said(100, 9, 7, "C kicks D!"),
          said(100, 9, 7, "C kicks D!"))
    (source,) = list_log_sources(tmp_path)
    texts = [p.get("text") for p in load_timeline(source)["payload"]]
    assert sorted(t for t in texts if t) == ["A stabs B!", "C kicks D!"]


def test_blows_are_joined_to_the_fighters_of_their_own_save(tmp_path):
    def fought(tick, unit, category):
        return event("report_attribution", 100, tick, unit_id=unit,
                     category=category, report_ids=[7])
    write(tmp_path, "a", started(100, 0, "Axe"), said(100, 5, 7, "A stabs B!"),
          fought(6, 1, "Combat"), fought(6, 2, "Combat"))
    write(tmp_path, "b", started(100, 0, "Axe"), said(100, 9, 7, "C kicks D!"),
          fought(10, 3, "Sparring"), fought(10, 4, "Sparring"))
    (source,) = list_log_sources(tmp_path)
    timeline = load_timeline(source)
    who = build_report_attribution(timeline)
    found = {p["text"]: (who[p["report_id"]]["unit_ids"],
                         who[p["report_id"]]["category"])
             for p in timeline["payload"] if "text" in p}
    assert found == {"A stabs B!": ([1, 2], "Combat"),
                     "C kicks D!": ([3, 4], "Sparring")}


def census(year, tick, *units):
    return event("citizen_census", year, tick, population=len(units),
                 unit_ids=list(units))


def test_a_dwarf_counted_alive_later_did_not_die_in_this_history(tmp_path):
    """Id Mersethathel: dead in one save, in 93 censuses of the living since."""
    write(tmp_path, "drain", started(100, 0, "Axe"),
          died(100, 50, 1, 'Id Mersethathel "Luckrings", Miner'),
          died(100, 60, 2, "Kol, Cook"))
    write(tmp_path, "main", started(100, 0, "Axe"),
          event("population_change", 100, 90, population=2),
          census(103, 5, 1))
    (source,) = list_log_sources(tmp_path)
    assert dead(load_timeline(source)) == ["Kol, Cook"]
    assert len(dead(load_timeline(source, include_abandoned=True))) == 2


def test_a_death_no_other_save_overlaps_is_left_alone(tmp_path):
    """The second file only picks up afterwards, so nothing shows there was
    another version of that day."""
    write(tmp_path, "a", started(100, 0, "Axe"), died(100, 50, 1, "Id, Miner"))
    write(tmp_path, "b", started(100, 60, "Axe"), census(103, 5, 1))
    (source,) = list_log_sources(tmp_path)
    assert dead(load_timeline(source)) == ["Id, Miner"]


def test_a_census_in_the_deaths_own_file_does_not_undo_it(tmp_path):
    """One file is one line of play, so that is a miscount and not a save."""
    write(tmp_path, "a", started(100, 0, "Axe"), died(100, 50, 1, "Id, Miner"),
          census(103, 5, 1))
    write(tmp_path, "b", started(100, 0, "Axe"), census(100, 90, 2))
    (source,) = list_log_sources(tmp_path)
    assert dead(load_timeline(source)) == ["Id, Miner"]


def test_an_id_dealt_to_another_creature_does_not_undo_a_death(tmp_path):
    """10758 was a baby troglodyte that died, then a cook who is alive."""
    write(tmp_path, "a", started(100, 0, "Axe"),
          died(100, 50, 1, "Troglodyte", race=9))
    write(tmp_path, "b", started(100, 0, "Axe"),
          event("unit_arrival", 101, 1, unit_id=1, name="Urist, Cook", race=572),
          census(103, 5, 1))
    (source,) = list_log_sources(tmp_path)
    assert dead(load_timeline(source)) == ["Troglodyte"]


def test_two_creatures_dealt_one_id_die_one_death_each(tmp_path):
    write(tmp_path, "a", started(100, 0, "Axe"),
          died(100, 50, 1, "Troglodyte", race=9), died(101, 5, 1, "Urist, Cook"))
    (source,) = list_log_sources(tmp_path)
    assert dead(load_timeline(source)) == ["Troglodyte", "Urist, Cook"]
