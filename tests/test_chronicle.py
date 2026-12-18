"""The Chronicle: whose dead are counted, what a crisis is, and where keys lead.

Each of these fails silently: a wrong count is still a count, and a chart
built for one fort still draws something for the next.
"""

import asyncio
import json

import pandas as pd
import pytest
from textual.widgets import ListView

from analysis.chronicle import TICKS_PER_DAY, TICKS_PER_QUARTER, build_chronicle
from bard import chronicle as bard_chronicle
from bard import codex
from bard.app import BardApp
from bard.chronicle import ChroniclePanel, View, badge, render
from bard.fort_map import FortMap
from tests.test_app_loading import settle
from tests.test_codex import _data, _known

YEAR = 4 * TICKS_PER_QUARTER
SEASONS = ("spring", "summer", "autumn", "winter")


def event(tick, kind, **payload):
    """`tick` counts from the start of year 100."""
    year, within = 100 + tick // YEAR, tick % YEAR
    return {"year": year, "tick": within, "season": SEASONS[within // TICKS_PER_QUARTER],
            "event_type": kind, "absolute_tick": 100 * YEAR + tick, "payload": payload}


def day(n):
    return n * TICKS_PER_DAY


def death(tick, unit, race="dwarf", killer=None, by=None, **extra):
    return event(tick, "unit_death", unit_id=unit, name=f"Urist{unit} Bo, Miner",
                 race_name=race, killer_unit_id=killer, killer_race_name=by,
                 cause="STRUCK_DOWN", **extra)


def heads(tick, count):
    return event(tick, "population_change", population=count)


def chronicle(*events):
    return build_chronicle(pd.DataFrame(list(events)))


def screen(told, width=100, height=26, **where):
    view = View()
    view.q = told["seasons"][-1]["q"]
    for name, value in where.items():
        setattr(view, name, value)
    return render(told, view, width, height, "Somewhere").plain


# -- what a crisis is --------------------------------------------------

@pytest.mark.parametrize("days, found", [
    ((0, 20, 40), 1),       # each within twenty days of the last
    ((0, 20, 41), 0),       # one too late, so two deaths and one, not three
    ((0, 1), 0),
    ((0, 1, 2, 30, 31, 32), 2),
])
def test_a_crisis_is_three_deaths_with_no_long_quiet_between(days, found):
    told = chronicle(*(death(day(d), n) for n, d in enumerate(days)))
    assert len(told["crises"]) == found


def test_the_head_count_after_a_crisis_is_never_one_from_before_it():
    """An old count still has the dead in it: "36 before, 36 after, 4 died"."""
    deaths = [death(day(10 + n), n) for n in range(4)]
    late = chronicle(heads(0, 36), *deaths, heads(day(60), 32))["crises"][0]
    assert (late["before"], late["after"]) == (36, 32)
    never = chronicle(heads(0, 36), *deaths, event(day(60), "artifact_created"))
    assert never["crises"][0]["after"] is None
    said = bard_chronicle.crisis_page(never, never["crises"][0])["tally"]
    assert said == "36 dwarves before. 4 died. Nobody counted heads after."


def test_a_season_nobody_counted_carries_the_last_reading_and_says_so():
    told = chronicle(heads(0, 7), event(2 * TICKS_PER_QUARTER, "artifact_created"))
    assert [(s["population"], s["read"]) for s in told["seasons"]] == [
        (7, True), (7, False), (7, False)]
    assert "Last counted, 7 lived here" in screen(told)


# -- any fort, not one -------------------------------------------------

def test_a_fort_of_another_race_is_told_in_its_own_words():
    arrivals = [event(n, "unit_arrival", unit_id=n, name=f"Ali{n}", race_name="gnome",
                      race_name_plural="gnomes", is_citizen=True) for n in range(5)]
    told = chronicle(*arrivals, *(death(day(n), n, race="gnome") for n in range(4)),
                     death(day(5), 90, race="dwarf"))
    assert told["race"] == "gnome" and told["lost"] == 4
    assert bard_chronicle.headline(told) == "4 gnomes lost, all of them in 1 crisis."


def test_the_headline_gives_the_worst_crisis_against_the_heads_it_had():
    first = [death(day(d), n) for n, d in enumerate((0, 1, 2))]
    worst = [death(day(200 + d), 10 + n, killer=90 + n, by="olm man")
             for n, d in enumerate((0, 5, 10, 15, 20))]
    told = chronicle(heads(0, 30), *first, heads(day(150), 27), *worst)
    assert bard_chronicle.headline(told) == (
        "8 dwarves lost, all of them in 2 crises. "
        "The worst, the olm men in autumn 100, took 5 of 27 in 21 days.")


def test_a_visitor_of_the_forts_race_is_not_one_of_its_own():
    told = chronicle(
        event(0, "unit_arrival", unit_id=1, name="Urist", race_name="dwarf", is_citizen=True),
        event(0, "unit_arrival", unit_id=2, name="Bard", race_name="dwarf",
              is_citizen=False, is_visitor=True),
        death(day(1), 1), death(day(2), 2))
    assert told["lost"] == 1


def test_an_id_dealt_twice_does_not_make_a_beast_a_citizen():
    """A reload hands ids out again: one real cook shared hers with a troglodyte."""
    told = chronicle(
        death(0, 5, race="troglodyte", civ_id=-1),
        event(day(1), "unit_arrival", unit_id=5, name="Meng", race_name="dwarf",
              is_citizen=True))
    assert told["lost"] == 0 and not told["mixed"]


@pytest.mark.parametrize("killers, named", [
    ([(9, "goblin")] * 4, "a goblin"),
    ([(9, "goblin"), (10, "goblin"), (11, "troll"), (12, "goblin")], "the goblins"),
    ([(None, None)] * 4, "deaths by struck down"),
    ([(9, "goblin"), (10, "troll"), (11, "elk"), (12, "ogre")], "deaths by struck down"),
])
def test_a_crisis_is_named_after_whoever_did_at_least_half(killers, named):
    told = chronicle(*(death(day(n), n, killer=unit, by=race)
                       for n, (unit, race) in enumerate(killers)))
    assert bard_chronicle.crisis_name(told, told["crises"][0]) == named


def test_empty_quiet_and_uncounted_forts_still_have_a_page():
    assert build_chronicle(pd.DataFrame()) is None
    quiet = chronicle(event(0, "session_started"))
    assert "Nobody of the fort's own has died" in screen(quiet)
    assert "Nobody counted heads in this log." in screen(quiet)


@pytest.mark.parametrize("width, height", [(40, 13), (78, 16), (100, 26), (200, 60)])
@pytest.mark.parametrize("by_year", [False, True])
def test_a_sixty_year_fort_fits_any_window_with_its_columns_in_line(width, height, by_year):
    events = [heads(q * TICKS_PER_QUARTER, 10 + q * 3) for q in range(240)]
    for crisis in range(30):
        start = crisis * 2 * YEAR + day(3)
        events += [death(start + day(n), crisis * 100 + n) for n in range(12)]
    told = chronicle(*events)
    assert len(told["crises"]) == 30
    worst = told["crises"][25]
    drawn = screen(told, width, height, q=worst["worst_q"], by_year=by_year)
    lines = drawn.split("\n")
    assert len(lines) <= height and max(map(len, lines)) <= width
    column = next(line for line in lines if line.strip() == "▲").index("▲")
    marks = next(line for line in lines if line.startswith("  crises"))
    assert marks[:column + 1].endswith("26"), "the mark is not over its own column"
    assert "#" not in marks, "#25#26 would run together in three columns"


def test_the_circled_numbers_end_at_twenty():
    assert (badge(1), badge(20), badge(21)) == ("①", "⑳", "#21")


# -- the two surfaces --------------------------------------------------

def _log(directory):
    """A fort with a quiet first season and a crisis in its autumn."""
    events = [event(0, "session_started", world_name="W", fort_name="Keep", fort_entity_id=1)]
    events += [event(5 + n, "unit_arrival", unit_id=n, name=f"Urist{n} Bo, Miner",
                     race_name="dwarf", is_citizen=True, is_animal=False) for n in range(9)]
    autumn = 2 * TICKS_PER_QUARTER
    events += [heads(50, 9)]
    for n in range(4):
        events += [event(autumn + day(n) - 5, "combat_strike", report_id=n,
                         text="The goblin strikes the dwarf!", pos_x=n, pos_y=3, pos_z=7),
                   death(autumn + day(n), n, killer=77, by="goblin", is_animal=False)]
    events += [heads(autumn + day(4), 5), event(3 * TICKS_PER_QUARTER, "session_ended")]
    path = directory / "session_Keep.jsonl"
    path.write_text("".join(
        json.dumps({k: v for k, v in e.items() if k != "absolute_tick"}) + "\n"
        for e in events), encoding="utf-8")
    return path


def _walk(tmp_path, *keys):
    """Press `keys` on the Chronicle of a real app, then look at it."""
    async def run():
        app = BardApp(_log(tmp_path))
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(app, pilot)
            app.query_one("#panes").active = "tab-data"
            await pilot.pause()
            await pilot.pause()
            panel = app.query_one("#chronicle", ChroniclePanel)
            assert app.focused is panel
            for key in keys:
                await pilot.press(key)
                for _ in range(4):
                    await pilot.pause()
            return {"q": panel.view.q, "open": panel.view.open,
                    "pane": app.query_one("#panes").active,
                    "state": app.query_one("#state-tabs").active,
                    "seasons": app.query_one("#fort-map", FortMap).view.seasons,
                    "map": app.query_one("#fort-map", FortMap).render().plain,
                    "sitting": app.query_one("#sessions", ListView).index}
    return asyncio.run(run())


def test_it_opens_on_the_worst_crisis_and_the_arrows_stop_at_the_ends(tmp_path):
    assert _walk(tmp_path)["q"] == 2
    assert _walk(tmp_path, *["left"] * 5)["q"] == 0
    assert _walk(tmp_path, *["right"] * 5)["q"] == 3


def test_enter_opens_the_crisis_and_escape_closes_it(tmp_path):
    assert _walk(tmp_path, "enter")["open"] == 1
    assert _walk(tmp_path, "enter", "escape")["open"] is None
    assert _walk(tmp_path, "home", "enter")["open"] is None, "a quiet season has nothing to open"


def test_m_shows_only_that_season_on_the_map_until_it_is_reset(tmp_path):
    at = _walk(tmp_path, "m")
    assert (at["pane"], at["state"], at["seasons"]) == ("tab-state", "tab-map", (2, 2))
    assert "Only autumn 100: 4 deaths placed" in at["map"]
    quiet = _walk(tmp_path, "home", "m")
    assert "Only spring 100: 0 deaths placed" in quiet["map"]
    assert _walk(tmp_path, "m", "0")["seasons"] is None


def test_g_opens_the_notes(tmp_path):
    at = _walk(tmp_path, "g")
    assert (at["pane"], at["sitting"]) == ("tab-notes", 0)


def test_the_codex_tells_the_same_chronicle(tmp_path):
    known = _known(tmp_path, deaths=4)
    told = chronicle(heads(0, 9), *(death(day(n), n) for n in range(4)))
    data = _data(codex.page(codex.build_codex(**known, chronicle=told)))["chronicle"]
    page = bard_chronicle.crisis_page(told, told["crises"][0])
    assert data["says"] == bard_chronicle.headline(told)
    assert {key: data["crises"][0][key] for key in page} == json.loads(json.dumps(page))
    assert [c["lost"] for c in data["seasons"]] == [4]
    assert [c["lost"] for c in data["years"]] == [4]
