"""Nemesis: every dead dwarf on one row, and no claim the log cannot back.

What breaks here breaks quietly: a killer called alive because its death was
missed, or a row that drops the deaths nobody was blamed for.
"""

import asyncio
import json

import pandas as pd
import pytest
from textual.widgets import ListView

from analysis.beasts import build_bestiary
from analysis.nemesis import build_nemesis
from bard import codex
from bard import nemesis as words
from bard.app import BardApp
from bard.chronicle import ChroniclePanel
from bard.fort_map import FortMap
from bard.nemesis import NemesisPanel, View, render, render_killer
from tests.test_app_loading import settle
from tests.test_chronicle import TICKS_PER_QUARTER, YEAR, _log, day, death, event
from tests.test_codex import _data, _known

THOMO = 'Thomo Atacxubkib "Hateevils the Murky", Forgotten Beast'


def end(tick, unit, race, name=None, by="dwarf"):
    """The death of somebody who is not the fort's."""
    return event(tick, "unit_death", unit_id=unit, name=name or race.title(),
                 race_name=race, killer_unit_id=1, killer_race_name=by, civ_id=-1)


def nemesis(*events):
    return build_nemesis(pd.DataFrame(list(events)))


def row(found, start):
    return next(r for r in words.rows_of(found) if words.label(found, r).startswith(start))


def test_every_death_is_on_exactly_one_of_the_first_rows():
    found = nemesis(
        death(day(1), 1, killer=50, by="goblin"), death(day(2), 2, killer=51, by="goblin"),
        death(day(3), 3, killer=60, by="troll"), death(day(4), 4),
        death(day(5), 5, killer=70), death(day(6), 6, by="elk"))
    assert found["lost"] == sum(r["kills"] for r in found["races"]) == 6
    assert [words.label(found, r) for r in found["races"]] == [
        "goblins", "elks", "a troll", "kind not recorded", "no killer recorded"]


def test_a_killer_with_no_logged_death_is_never_called_alive():
    found = nemesis(*(death(day(n), n, killer=50, by="goblin") for n in range(3)))
    assert words.fate(found["killers"][0]) == "not seen to die"
    assert words.fate(found["races"][0]) == "1 killer, not seen to die"
    assert words.headline(found).endswith("The one known killer was not seen to die.")


@pytest.mark.parametrize("after, said", [
    (day(5), "slain by a dwarf 5 days after its last kill"),
    (100, "slain by a dwarf within a day"),
    (day(1), "slain by a dwarf 1 day after its last kill"),
    # One real mechanic outlived the olm woman who had killed her.
    (-57, "slain by a dwarf before its last victim did"),
])
def test_what_became_of_a_killer(after, said):
    last = day(40)
    found = nemesis(death(day(38), 3, killer=50, by="goblin"),
                    death(day(39), 1, killer=50, by="goblin"),
                    death(last, 2, killer=50, by="goblin"), end(last + after, 50, "goblin"))
    assert words.fate(found["killers"][0]) == said


def test_an_id_dealt_twice_does_not_give_a_killer_anothers_death():
    found = nemesis(
        end(day(1), 50, "troglodyte"), death(day(99), 3, killer=50, by="goblin"),
        death(day(100), 1, killer=50, by="goblin"), death(day(101), 2, killer=50, by="goblin"),
        end(day(102), 50, "troglodyte"))
    assert found["killers"][0]["died"] is None
    later = nemesis(
        end(day(1), 50, "goblin"), death(day(99), 3, killer=50, by="goblin"),
        death(day(100), 1, killer=50, by="goblin"), death(day(101), 2, killer=50, by="goblin"),
        end(day(103), 50, "goblin"))
    assert words.fate(later["killers"][0]) == "slain by a dwarf 2 days after its last kill"


def test_who_gets_a_line_and_who_is_only_counted():
    found = nemesis(
        death(day(1), 1, killer=50, by="forgotten beast"), end(day(2), 50, "forgotten beast", THOMO),
        death(day(3), 2, killer=51, by="goblin"), death(day(4), 3, killer=51, by="goblin"),
        death(day(4), 6, killer=51, by="goblin"),
        death(day(5), 4, killer=52, by="goblin"), death(day(6), 5, killer=53, by="goblin"),
        death(day(7), 7, killer=54, by="goblin"))
    assert [words.label(found, r) for r in found["killers"]] == [
        "a goblin, spring 100", "Thomo Hateevils the Murky, Forgotten Beast"]
    assert words.others(found) == "3 more, with no name of their own, killed one or two each."


def test_a_murder_inside_the_fort_is_the_forts_own_race():
    found = nemesis(*(death(day(n), n, killer=9, by="dwarf") for n in range(2)))
    assert words.label(found, found["races"][0]) == "a dwarf"


def test_a_fort_that_lost_nobody_has_no_killers():
    assert build_nemesis(pd.DataFrame()) is None
    assert nemesis(event(0, "session_started"), end(5, 8, "goblin")) is None
    assert words.headline(None) == "Nobody of the fort's own has died in this log."


@pytest.mark.parametrize("width, height", [(40, 10), (76, 15), (200, 60)])
def test_a_long_list_fits_any_window_and_keeps_the_chosen_line_in_it(width, height):
    events = []
    for unit in range(80):
        events += [death(day(unit) + n, unit * 10 + n, killer=900 + unit, by="goblin")
                   for n in range(3 + unit % 3)]
    found = nemesis(*events)
    for chosen in words.rows_of(found):
        view = View()
        view.key = chosen["key"]
        lines = render(found, view, width, height).plain.split("\n")
        assert len(lines) <= height and max(map(len, lines)) <= width
        assert sum(line.startswith("▸ ") for line in lines) == 1
    view.open = True
    lines = render_killer(found, found["races"][0], view, width, height).plain.split("\n")
    assert len(lines) <= height and max(map(len, lines)) <= width


# -- the two surfaces --------------------------------------------------

def _walk(tmp_path, *keys, more=()):
    """Press `keys` on Nemesis in a real app, then look at it."""
    path = _log(tmp_path)
    with path.open("a", encoding="utf-8") as log:
        for e in more:
            log.write(json.dumps({k: v for k, v in e.items() if k != "absolute_tick"}) + "\n")

    async def run():
        app = BardApp(path)
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(app, pilot)
            app.query_one("#panes").active = "tab-data"
            await pilot.pause()
            app.query_one("#chart-tabs").active = "chart-tab-nemesis"
            for _ in range(4):
                await pilot.pause()
            panel = app.query_one("#nemesis", NemesisPanel)
            assert app.focused is panel
            for key in keys:
                await pilot.press(key)
                for _ in range(4):
                    await pilot.pause()
            chronicle = app.query_one("#chronicle", ChroniclePanel)
            return {"key": panel.view.key, "open": panel.view.open,
                    "pane": app.query_one("#panes").active,
                    "state": app.query_one("#state-tabs").active,
                    "chart": app.query_one("#chart-tabs").active,
                    "marked": chronicle.view.marked, "q": chronicle.view.q,
                    "chronicle": chronicle.render().plain,
                    "seasons": app.query_one("#fort-map", FortMap).view.seasons,
                    "sitting": app.query_one("#sessions", ListView).index}
    return asyncio.run(run())


def test_the_arrows_choose_and_enter_opens(tmp_path):
    assert _walk(tmp_path, "down", "down", "down")["key"] == "unit 77 goblin"
    assert _walk(tmp_path, "enter")["open"] is True
    assert _walk(tmp_path, "enter", "escape")["open"] is False


def test_t_marks_the_kills_on_the_chronicle_until_escape(tmp_path):
    at = _walk(tmp_path, "down", "t")
    assert (at["chart"], at["q"], at["marked"]["kills"]) == ("chart-tab-chronicle", 2, 4)
    of_those = next(line for line in at["chronicle"].split("\n") if "of those" in line)
    assert of_those.split()[2:] == ["·", "·", "4", "·"]
    assert "Of those: a goblin, autumn 100, 4 in all" in at["chronicle"]
    cleared = _walk(tmp_path, "down", "t", "escape")
    assert cleared["marked"] is None and "of those" not in cleared["chronicle"]


def test_m_and_g_lead_to_where_and_when_it_killed(tmp_path):
    at = _walk(tmp_path, "m")
    assert (at["state"], at["seasons"]) == ("tab-map", (2, 2))
    at = _walk(tmp_path, "g")
    assert (at["pane"], at["sitting"]) == ("tab-notes", 0)


def test_b_opens_the_bestiary_only_for_a_creature_that_is_in_it(tmp_path):
    assert _walk(tmp_path, "down", "b")["pane"] == "tab-data"
    beast = [end(3 * TICKS_PER_QUARTER - day(5), 77, "goblin",
                 'Stasost "Evilgrin", Goblin Lasher')]
    at = _walk(tmp_path, "down", "b", more=beast)
    assert (at["pane"], at["state"]) == ("tab-state", "tab-bestiary")


def test_the_codex_tells_the_same_nemesis(tmp_path):
    events = pd.DataFrame([
        event(0, "unit_arrival", unit_id=1, name="Urist", race_name="dwarf", is_citizen=True),
        *(death(day(n), n, killer=50, by="forgotten beast") for n in range(1, 4)),
        end(day(9), 50, "forgotten beast", THOMO),
        # Deadlier, so it comes before Thomo in the book and must not be him.
        *(death(day(40 + n), 20 + n, killer=51, by="forgotten beast") for n in range(5)),
        end(day(50), 51, "forgotten beast", 'Omo "Firstpage", Forgotten Beast'),
        death(YEAR, 8)])
    found, bestiary = build_nemesis(events), build_bestiary(events)
    known = {**_known(tmp_path, deaths=4), "bestiary": bestiary}
    data = _data(codex.page(codex.build_codex(**known, nemesis=found)))
    said = data["nemesis"]
    assert said["says"] == words.headline(found)
    assert [r["kills"] for r in said["rows"]] == [8, 1, 5, 3]
    thomo = said["rows"][3]
    assert thomo["fate"] == "slain by a dwarf 6 days after its last kill"
    assert data["beasts"][thomo["beast"]]["name"] == THOMO
    assert said["rows"][1]["beast"] is None
