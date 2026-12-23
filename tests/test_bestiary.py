"""The Bestiary: who is let into the book, and what is said of them.

The quiet failures here are a wild boar with a page of its own, one beast
told as two, and a creature said to be alive because nobody logged its death.
"""

import pandas as pd

from analysis import ingest
from analysis.beasts import build_bestiary
from analysis.seasons import SEASONS
from bard import bestiary as words
from bard import codex, phrasing

DIMETRODON = ("An enormous dimetrodon with external ribs.  It has two short "
              "tails and it squirms and fidgets.  Beware its webs!")


def timeline(*events):
    """(year, event_type, payload) triples, in order."""
    return pd.DataFrame([
        {"absolute_tick": i, "year": year, "season": "summer", "tick": i,
         "event_type": kind, "payload": payload}
        for i, (year, kind, payload) in enumerate(events)])


def arrival(unit, name, race, **more):
    return (114, "unit_arrival", {"unit_id": unit, "name": name,
                                  "race_name": race, "civ_id": -1, **more})


def death(unit, name, race, killer=None, killer_race=None, year=114):
    return (year, "unit_death", {
        "unit_id": unit, "name": name, "race_name": race, "cause": "unknown",
        "killer_unit_id": killer, "killer_race_name": killer_race})


DWARF = arrival(1, 'Urist Kol "Axegold", Miner', "dwarf", is_citizen=True)
THOMO = arrival(9, 'Thomo Atac "Hateevils", Forgotten Beast', "forgotten beast",
                race_description=DIMETRODON, birth_year=-285)


def fallen(n, killer, race, first=100):
    return [death(first + i, f'Dorf{i} Kol "Stone{i}", Miner', "dwarf",
                  killer, race) for i in range(n)]


def only(book):
    (beast,) = book["beasts"]
    return beast


def test_common_creatures_stay_out_however_many_they_kill():
    book = build_bestiary(timeline(
        DWARF, arrival(5, "Wild Boar", "wild boar",
                       race_description="A medium-sized beast, known for its tusks."),
        *fallen(4, 5, "wild boar"),
        arrival(6, "Goblin Lasher", "goblin"), *fallen(4, 6, "goblin", 200)))
    assert book["beasts"] == [] and book["kinds"] == []


def test_a_named_foe_needs_three_of_the_fort():
    foe = arrival(5, 'Bax Um "Dread", Goblin Lasher', "goblin")
    book = build_bestiary(timeline(DWARF, foe, *fallen(2, 5, "goblin")))
    assert (book["beasts"], book["lesser"]) == ([], 1)
    assert "1 more named foe killed one or two dwarves" in words.lesser(book)
    beast = only(build_bestiary(timeline(DWARF, foe, *fallen(3, 5, "goblin"))))
    assert (beast["tier"], beast["kills"]) == ("foe", {"dwarf": 3})


def test_a_dwarf_who_kills_dwarves_is_not_a_beast():
    book = build_bestiary(timeline(DWARF, *fallen(5, 1, "dwarf")))
    assert book["beasts"] == []


def test_a_beast_that_earned_a_name_is_still_one_beast():
    """Announced without the name it died with, and shortened on a slab."""
    later = 'Thomo Atac Sedme "Hateevils the Murky", Forgotten Beast'
    beast = only(build_bestiary(timeline(
        DWARF,
        (114, "megabeast_arrival", {
            "text": f"The Forgotten Beast Thomo Atac has come!  {DIMETRODON}",
            "pos_x": 4, "pos_y": 5, "pos_z": 6}),
        THOMO, *fallen(1, 9, "forgotten beast"),
        death(9, later, "forgotten beast", 1, "dwarf"),
        (115, "memorial_slab", {
            "building_id": 1, "topic_name": "Dorf", "description":
            "In memory of Dorf / Struck down by the forgotten beast Thomo "
            "Hateevils the Murky in The Rampage of the forgotten beast "
            "Thomo Hateevils the Murky in Alpha"}))))
    assert (beast["stones"], beast["at"]) == (1, (4, 5, 6))
    said = words.facts(beast, {})
    assert said[0] == "Came in summer 114, 399 years old."
    assert said[-1] == "Slain in summer 114 by Urist Axegold, a miner."


def test_a_beast_only_the_stones_remember():
    beast = only(build_bestiary(timeline(DWARF, (115, "memorial_slab", {
        "building_id": 1, "topic_name": "Dorf", "topic_died_year": 110,
        "description": "In memory of Dorf / slain by the giant Sportbristle "
        "the Hale in The Rampage of the giant Sportbristle the Hale"}))))
    assert (beast["tier"], beast["name"]) == ("stone", "Sportbristle the Hale")
    assert not any("never logged" in line for line in words.facts(beast, {}))


def test_no_logged_death_is_not_called_alive():
    beast = only(build_bestiary(timeline(DWARF, THOMO)))
    assert words.facts(beast, {})[-1].startswith("Its death was never logged.")


def test_a_death_with_no_killer_blames_nobody():
    """pandas hands a missing killer over as NaN, which is not an id."""
    nan = float("nan")
    beast = only(build_bestiary(timeline(
        DWARF, THOMO, death(9, THOMO[2]["name"], "forgotten beast", nan, nan))))
    assert words.facts(beast, {})[-1] == "Died in summer 114."


def test_a_generated_kind_is_one_entry():
    book = build_bestiary(timeline(DWARF, *[
        arrival(20 + i, "Phantom of Ash", "phantom of ash",
                race_description="A towering weevil composed of ash.")
        for i in range(3)]))
    (kind,) = book["kinds"]
    assert words.kind_line(kind) == "3 phantoms of ash, together in summer 114"


def test_a_note_is_quoted_only_when_it_can_mean_one_creature():
    def giantess(unit, name):
        return arrival(unit, f"{name}, Giantess", "giant")
    note = (115, "player_note", {"text": "The giantess fell into a trap"})
    book = build_bestiary(timeline(DWARF, giantess(5, "Dolek"), note))
    assert "The giantess fell into a trap" in " ".join(words.facts(only(book), {}))
    both = build_bestiary(timeline(
        DWARF, giantess(5, "Dolek"), giantess(6, "Amo"), note))
    assert not any(beast["notes"] for beast in both["beasts"])


def test_a_plural_from_another_worlds_dump_is_not_believed():
    """8 scorching fiends were "8 green brutes", by way of region2's raws."""
    names, plurals = {1047: "green brute", 1: "ibex"}, {1047: "green brutes", 1: "ibexes"}
    fiend = {"race": 1047, "race_name": "scorching fiend"}
    ingest._backfill_payload_names(fiend, names, plurals)
    assert phrasing.race_plural(fiend) == "scorching fiends"
    ibex = {"race": 1, "race_name": "ibex"}
    ingest._backfill_payload_names(ibex, names, plurals)
    assert phrasing.race_plural(ibex) == "ibexes"
    frame = ingest._backfill_race_names(
        pd.DataFrame([fiend, ibex]).drop(columns="race_name_plural"), names, plurals)
    assert pd.isna(frame["race_name_plural"][0])
    assert frame["race_name_plural"][1] == "ibexes"


def test_the_codex_marks_how_each_one_ended():
    book = build_bestiary(timeline(
        DWARF, THOMO, *fallen(2, 9, "forgotten beast"),
        arrival(10, "Arak, Forgotten Beast", "forgotten beast"),
        arrival(11, "Sor, Forgotten Beast", "forgotten beast"),
        death(10, "Arak, Forgotten Beast", "forgotten beast", 1, "dwarf"),
        death(11, "Sor, Forgotten Beast", "forgotten beast", 9, "forgotten beast")))
    rows = {row["title"]: row for row in codex._beasts(book)}
    assert {title: row["fate"] for title, row in rows.items()} == {
        "Thomo Hateevils": "loose", "Arak": "fort", "Sor": "beast"}
    assert rows["Thomo Hateevils"]["slain"] == 2
    assert rows["Arak"]["shape"]["body"] is None
    assert rows["Thomo Hateevils"]["shape"]["body"] == "slinky"


def test_an_empty_log_has_an_empty_book():
    for events in (None, pd.DataFrame(), timeline(DWARF)):
        book = build_bestiary(events)
        assert words.render(book) == [
            "  No creature of renown has been seen in this fort."]


def test_a_creature_with_no_description_is_shaped_by_its_race():
    book = build_bestiary(timeline(DWARF, arrival(12, "Dolek, Giant", "giant")))
    (row,) = codex._beasts(book)
    assert row["shape"]["body"] == "person"


# -- a horror that comes back ----------------------------------------------

def _fiends(*days):
    """One scorching fiend for each day given, each with an id of its own."""
    rows = []
    for unit, day in enumerate(days, 40):
        row = arrival(unit, "Scorching Fiend", "scorching fiend",
                      race_name_plural="scorching fiends",
                      race_description="A huge dog twisted into humanoid form.")
        rows.append((*row, int(day * 1200)))
    built = pd.DataFrame([{"year": year + tick // 403200, "tick": tick % 403200,
                           "season": SEASONS[tick % 403200 // 100800],
                           "event_type": kind, "payload": payload}
                          for year, kind, payload, tick in rows])
    built["absolute_tick"] = built["year"] * 403200 + built["tick"]
    return build_bestiary(built)["kinds"][0]


def test_groups_weeks_apart_are_never_added_up():
    """"8 scorching fiends" were 3, then 5 weeks later, which may be the same."""
    kind = _fiends(1, 1, 1, 100, 100, 100, 100.5, 101)
    assert kind["most"] == 5
    assert words.kind_line(kind) == (
        "Scorching fiends: 3 in spring 114, then 5 in summer 114")
    assert "cannot say" in words.kind_note(kind)
    assert "8" not in words.kind_line(kind)


def test_a_horror_that_keeps_coming_is_told_by_its_largest_group():
    kind = _fiends(1, 30, 30, 90, 200)
    assert words.kind_line(kind) == (
        "Scorching fiends, 4 times: at most 2 together, "
        "first in spring 114 and last in autumn 114")


def test_one_group_is_that_many_creatures():
    assert words.kind_line(_fiends(1, 1.4)) == "2 scorching fiends, together in spring 114"
    assert words.kind_line(_fiends(1)) == "1 scorching fiend, in spring 114"
    assert words.kind_note(_fiends(1, 1.4)) == ""
