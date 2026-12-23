"""Halls named for what is there, from a small mountain built by hand.

The quiet failure is a name that is wrong and reads well: a graveyard called a
crypt, or one stair told as three killing grounds.
"""

import numpy as np
import pytest

from bard import codex, sites

AIR, WALL, FLOOR, STAIR, GRASS, LEAVES = range(6)
KINDS = {AIR: ("EMPTY", "AIR", "NONE"), WALL: ("WALL", "STONE", "NORMAL"),
         FLOOR: ("FLOOR", "STONE", "NORMAL"),
         STAIR: ("STAIR_UPDOWN", "STONE", "NORMAL"),
         GRASS: ("FLOOR", "GRASS_LIGHT", "NORMAL"),
         LEAVES: ("BRANCH", "TREE", "NORMAL")}
GROUND = 40  # the grass; rock below it, sky above


def _mountain():
    tiles = np.full((50, 60, 60), WALL)
    tiles[GROUND] = GRASS
    tiles[GROUND + 1:] = AIR
    return {"tiles": tiles, "water": np.zeros_like(tiles),
            "magma": np.zeros_like(tiles), "kinds": KINDS, "buildings": [],
            "stones": {}}


def _places(**what):
    return {"levels": [], "deaths": [], "graves": [], "creatures": [],
            "elevation_offset": 0, **what}


def _rows(*spots):
    return [{"at": spot, "dwarf": True} for spot in spots]


def _names(places, ground):
    return [hall["name"] for hall in codex._halls(places, ground)]


def test_graves_under_the_sky_are_a_graveyard_and_under_rock_a_crypt():
    ground = _mountain()
    ground["tiles"][20, 10, 10:14] = FLOOR
    ground["tiles"][GROUND + 3] = LEAVES  # a tree is not a roof
    outside = _rows((10, 10, GROUND), (30, 30, GROUND))
    assert _names(_places(graves=outside), ground) == ["40, the graveyard"]
    inside = _rows((10, 10, 20), (12, 10, 20))
    assert _names(_places(graves=inside), ground) == ["20, the crypts"]


def test_deaths_on_the_landings_of_one_stair_are_one_hall():
    ground = _mountain()
    ground["tiles"][5:31, 10, 10] = STAIR
    ground["tiles"][5:31, 10, 11] = STAIR
    fell = _rows((10, 10, 28), (12, 10, 17), (11, 11, 8), (11, 11, 8))
    [hall] = codex._halls(_places(deaths=fell), ground)
    assert hall["name"] == "28 to 8, the long stair"
    assert hall["says"] == ["4 dwarves died", "a stair of 26 levels"]
    assert hall["stair"][2:] == (5, 30)


def test_two_stairs_apart_stay_two_halls():
    ground = _mountain()
    ground["tiles"][5:31, 10, 10] = ground["tiles"][5:31, 10, 40] = STAIR
    halls = _names(_places(deaths=_rows((10, 10, 28), (40, 10, 17))), ground)
    assert halls == ["28, the long stair", "17, the long stair"]


def test_what_happened_between_two_landings_is_not_the_stairs():
    ground = _mountain()
    ground["tiles"][5:31, 10, 10] = STAIR
    ground["tiles"][20, 40, 40] = FLOOR
    halls = codex._halls(_places(deaths=_rows((10, 10, 28), (10, 10, 8)),
                                 graves=_rows((40, 40, 20))), ground)
    assert [(hall["name"], hall["says"]) for hall in halls] == [
        ("28 to 8, the long stair", ["2 dwarves died", "a stair of 26 levels"]),
        ("20, the crypts", ["1 grave"])]


def test_a_few_steps_between_two_floors_are_not_a_place():
    ground = _mountain()
    ground["tiles"][15:15 + sites.LONG_STAIR - 1, 10, 10] = STAIR
    assert _names(_places(deaths=_rows(*[(10, 10, 16)] * 3)), ground) == [
        "16, the killing ground"]


def test_the_name_true_of_the_most_places_wins():
    ground = _mountain()
    ground["tiles"][20, 10:30, 10:30] = GRASS  # a cavern, for it is roofed
    ground["magma"][20, 12, 12] = 7
    near, far = (13, 12, 20), (28, 28, 20)
    assert _names(_places(deaths=_rows(near, near)), ground) == [
        "20, the magma's edge"]
    assert _names(_places(deaths=_rows(near, far)), ground) == [
        "20, the cavern floor"]


def test_beds_say_a_level_is_lived_on_and_what_stands_there_is_counted():
    ground = _mountain()
    ground["tiles"][20, 10:30, 10:30] = GRASS
    ground["buildings"] = [("Bed", 12, 12, 12, 12, 20), ("Bed", 14, 12, 14, 12, 20),
                           ("Workshop", 20, 20, 22, 22, 20),
                           *[("Civzone", 55, 55, 55, 55, 20)] * 9]
    met = _places(levels=[[20, .1, 0]], creatures=_rows((15, 15, 20)))
    [hall] = codex._halls(met, ground)
    assert (hall["kind"], hall["name"]) == ("life", "20, the cavern town")
    assert hall["says"] == ["10% of daily life", "2 beds, 1 workshop",
                            "1 creature met"]
    ground["buildings"] = []
    assert codex._halls(met, ground)[0]["kind"] == "beast"


@pytest.mark.parametrize("kind", ["death", "grave", "beast", "life"])
def test_with_nothing_to_go_on_the_map_gives_no_name(kind):
    assert sites.name(sites.Sites(_mountain()), kind, []) is None
