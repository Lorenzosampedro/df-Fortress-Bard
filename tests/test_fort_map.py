"""The Map: where a death is put, and what the picture is allowed to claim.

The failure to guard against is a map that looks right. A mark in the wrong
place, or a level number that disagrees with the game, is as convincing as a
true one, so these check the evidence rule and the labels rather than pixels.
"""

import asyncio
import json
import re

import pandas as pd
import pytest

from analysis.places import build_places, busiest_levels
from bard import app as app_module
from bard import fort_map
from bard.app import BardApp
from tests.test_app_switching import write_fort
from tests.test_app_loading import settle


def event(tick, kind, **payload):
    return {"year": 100, "tick": tick, "season": "spring", "event_type": kind,
            "absolute_tick": 100 * 403200 + tick, "payload": payload}


def blow(tick, text, at, report_id=1):
    return event(tick, "combat_strike", text=text, report_id=report_id,
                 pos_x=at[0], pos_y=at[1], pos_z=at[2])


def death(tick, unit, name="Urist, Miner", race="dwarf", **extra):
    return event(tick, "unit_death", unit_id=unit, name=name, race_name=race, **extra)


def places(*events):
    return build_places(pd.DataFrame(events))


# -- the evidence rule -----------------------------------------------------

def test_a_units_own_report_beats_a_nearer_blow_that_names_its_kind():
    found = places(
        event(0, "report_attribution", unit_id=7, category="Combat", report_ids=[1]),
        blow(100, "The olm man strikes the Miner!", (10, 11, 12), report_id=1),
        blow(190, "The olm man strikes the Miner!", (90, 91, 92), report_id=2),
        death(200, 7))
    (placed,) = found["deaths"]
    assert (placed["at"], placed["how"]) == ((10, 11, 12), "exact")


def test_a_blow_only_places_a_death_it_names_and_precedes():
    strike = "The olm man strikes the Miner!"
    near = places(blow(150, strike, (1, 2, 3)), death(200, 7))
    assert near["deaths"][0]["how"] == "inferred"
    for label, events in {
        "too long before": [blow(50, strike, (1, 2, 3)), death(200, 7)],
        "after it": [blow(260, strike, (1, 2, 3)), death(200, 7)],
        "names another kind": [blow(150, "The cat bites the crundle!", (1, 2, 3)),
                               death(200, 7)],
        "part of a longer word": [blow(150, "The Minermen gather!", (1, 2, 3)),
                                  death(200, 7, race=None)],
    }.items():
        found = places(*events)
        assert found["deaths"] == [], label
        assert found["unplaced"] == {"dwarf": label != "part of a longer word",
                                     "other": label == "part of a longer word"}, label


def test_nowhere_is_not_a_place_but_the_map_edge_is():
    """DF writes -30000 for "nowhere"; 0 is where a beast walks in."""
    found = places(
        event(5, "megabeast_arrival", text="A beast has come!",
              pos_x=-30000, pos_y=-30000, pos_z=-30000),
        event(6, "megabeast_arrival", text="Another!", pos_x=0, pos_y=40, pos_z=9))
    assert [c["at"] for c in found["creatures"]] == [(0, 40, 9)]


def test_unattributed_blows_are_not_called_battle():
    found = places(
        event(0, "report_attribution", unit_id=7, category="Sparring", report_ids=[1]),
        event(0, "report_attribution", unit_id=8, category="Combat", report_ids=[2]),
        blow(10, "x", (1, 1, 1), 1), blow(11, "x", (1, 1, 1), 2),
        blow(12, "x", (1, 1, 1), 3))
    assert sorted(b[4] for b in found["blows"]) == ["fight", "training", "unknown"]


def test_a_slab_swept_twice_is_one_grave():
    slab = dict(building_id=3, topic_name="Urist", topic_died_year=99, x=1, y=2)
    found = places(event(1, "memorial_slab", z=5, **slab),
                   event(2, "memorial_slab", z=6, **slab))
    assert [g["at"] for g in found["graves"]] == [(1, 2, 6)]


# -- what it says ----------------------------------------------------------

def _drawn(**changes):
    found = {"years": (100, 101), "quarters": 8, "size": (20, 20, 30),
             "elevation_offset": -10, "deaths": [], "graves": [],
             "unplaced": {"dwarf": 0, "other": 0}, "creatures": [],
             "blows": [], "levels": [], "level_years": (None, None)}
    found.update(changes)
    return found


def test_levels_are_never_called_elevations_when_dfs_own_is_unknown():
    grave = [{"at": (1, 1, 25), "name": "Urist", "year": 99}]
    assert fort_map.headline(_drawn(graves=grave), "Alpha") == (
        "Alpha buries its dead at elevation 15.")
    assert fort_map.headline(_drawn(graves=grave, elevation_offset=None), "Alpha") == (
        "Alpha buries its dead at level 25.")


def test_the_headline_is_a_sentence_however_much_is_known():
    dead = [{"at": (1, 1, 4), "dwarf": True, "how": "exact"}]
    grave = [{"at": (1, 1, 25), "name": "Urist", "year": 99}]
    assert fort_map.headline(_drawn(
        levels=[[23, 0.5, 0.5]], deaths=dead, graves=grave), "Alpha") == (
        "Alpha lives at elevation 13, dies at -6 and buries its dead at 15.")
    assert "does not say" in fort_map.headline(_drawn(), "Alpha")
    # A source is labelled "fort — world"; the sentence is about the fort.
    assert fort_map.headline(_drawn(graves=grave), "Alpha — Realm").startswith(
        "Alpha buries")


def test_the_caption_counts_what_is_missing():
    dead = [{"at": (1, 1, 4), "dwarf": True, "how": how}
            for how in ("exact", "inferred", "inferred")]
    said = fort_map.caption(_drawn(deaths=dead, unplaced={"dwarf": 1, "other": 4},
                                   level_years=(101, 101)))
    assert said == ("3 of 8 deaths placed, 2 by the nearest blow. "
                    "Life seen in 101.")


def test_the_busiest_level_counts_dwarves_not_their_victims():
    dead = ([{"at": (1, 1, 4), "dwarf": True}]
            + [{"at": (1, 1, 9), "dwarf": False}] * 5)
    assert busiest_levels(_drawn(deaths=dead))["deaths"] == 4


# -- drawing ---------------------------------------------------------------

def test_a_mark_outside_the_chosen_levels_is_not_drawn():
    # Just under the band: far enough down, it would miss the canvas anyway.
    found = _drawn(deaths=[{"at": (10, 10, 17), "dwarf": True, "how": "exact"}],
                   graves=[{"at": (10, 10, 25), "name": "U", "year": 99}])
    view = fort_map.View()
    everything = fort_map.render_map(found, view, 80, 24).plain
    assert "x" in everything and "∩" in everything
    view.band = (20, 29)
    upper = fort_map.render_map(found, view, 80, 24).plain
    assert "x" not in upper and "∩" in upper


@pytest.mark.parametrize("yaw", [-0.7, 0.4, 2.0, 3.9])
@pytest.mark.parametrize("zoom", [0.5, 1, 8])
def test_the_drawing_is_exactly_the_size_asked_for(yaw, zoom):
    view = fort_map.View()
    view.yaw, view.zoom = yaw, zoom
    rows = fort_map.render_map(
        _drawn(levels=[[25, 0.6, 0.1]]), view, 70, 20).plain.split("\n")
    assert len(rows) == 20 and {len(row) for row in rows} == {70}


# -- in the app ------------------------------------------------------------

def _drive(path, body, size=(120, 36)):
    async def run():
        app = BardApp(path)
        async with app.run_test(size=size) as pilot:
            await settle(app, pilot)
            app.query_one("#panes").active = "tab-state"
            await pilot.pause()
            app.query_one("#state-tabs").active = "tab-map"
            for _ in range(4):
                await pilot.pause()
            return await body(app, pilot, app.query_one("#fort-map"))
    return asyncio.run(run())


def test_the_arrow_keys_turn_the_map(tmp_path):
    async def turn(app, pilot, chart):
        before = chart.view.yaw
        await pilot.press("right", "2", "left_square_bracket")
        await pilot.pause()
        return before, chart.view

    before, view = _drive(write_fort(tmp_path, "Alpha", 1, deaths=3), turn)
    assert view.yaw != before, "the map never got the keyboard"
    assert "deaths" not in view.layers and view.band is not None


def test_a_refresh_keeps_the_view_and_a_new_fort_resets_it(tmp_path):
    async def look(app, pilot, chart):
        chart.view.yaw = 2.5
        chart.show_places(chart.places, chart.fort_name)
        kept = chart.view.yaw
        chart.show_places(chart.places, "Another")
        return kept, chart.view.yaw

    kept, reset = _drive(write_fort(tmp_path, "Alpha", 1, deaths=3), look)
    assert kept == 2.5 and reset != 2.5


# -- a death that says where it happened -----------------------------------

def test_a_death_that_says_where_it_happened_is_believed_first():
    """Logger 18 writes x/y/z on the death itself. 13 of one fort's 15 deaths
    were called unplaced while saying where they were."""
    found = places(
        event(0, "report_attribution", unit_id=7, category="Combat", report_ids=[1]),
        blow(100, "The olm man strikes the Miner!", (10, 11, 12), report_id=1),
        death(200, 7, x=0, y=5, z=6), death(300, 8, x=-30000, y=-30000, z=-30000))
    (placed,) = found["deaths"]
    assert (placed["at"], placed["how"]) == ((0, 5, 6), "logged")
    assert found["unplaced"] == {"dwarf": 1, "other": 0}
