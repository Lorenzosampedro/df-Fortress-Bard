"""What the fort is worth: the terminal's chart and the Engraving's scene."""

import json

import pandas as pd
import pytest
from textual.widgets import TabbedContent

from bard import charts, codex, reckoning
from bard.app import BardApp, ChartPanel, SeriesPicker
from tests.test_app_switching import write_fort
from tests.test_chart_tabs import drive

PARTS = {"furniture": 100, "armor": 200, "architecture": 150, "weapons": 50,
         "displayed": 300, "held": 0, "other": 200}  # 1,000 in all


def day(n, times=1, year=100, **over):
    """What the logger writes on the nth day of `year`, parts times `times`."""
    parts = {key: value * times for key, value in PARTS.items()}
    return {"year": year, "tick": n * 1200, "season": "spring",
            "total": sum(parts.values()), **parts, "imported": 9, "offered": 0,
            "exported": 7, **over}


def frames(rows, heads=10):
    census = [{"year": r["year"], "tick": r["tick"], "population": heads} for r in rows]
    return {"fort_wealth": pd.DataFrame(rows), "citizen_census": pd.DataFrame(census)}


def chart(rows, heads=10):
    return charts.wealth_over_time(frames(rows, heads), None)


WEEK = [day(n, times=n) for n in range(1, 8)]


def test_the_name_the_logger_writes_is_the_name_that_is_read():
    """The scene waited a phase and a half for `value`; the field is `total`."""
    scene = reckoning._wealth(frames([*WEEK, day(8, times=3)]))
    assert scene["says"] == ["The fort is worth 3,000 now",
                             "At its richest, 7,000, in 100"]
    assert scene["ends"] == ["day 2, spring 100", "day 9"]


def test_too_few_days_draw_nothing_anywhere():
    # Two readings in one day, as a reload leaves, are one day.
    few = [*WEEK[:-1], day(6, tick=6 * 1200 + 100)]
    assert chart(few) is None and reckoning._wealth(frames(few)) is None
    assert charts.wealth_over_time({}, None) is None and reckoning._wealth({}) is None
    assert chart(WEEK) is not None and reckoning._wealth(frames(WEEK)) is not None


def test_a_total_of_nothing_is_not_a_poor_day():
    """DF writes 0 until it has counted; read as a figure, the fort was ruined."""
    built = chart([day(0, times=0), *WEEK])
    assert min(built.series[0]["y"]) == 1000


def test_the_sentence_and_the_parts():
    built = chart(WEEK)
    assert built.says == "The fort is worth 7,000 in all, 700 for each dwarf."
    # The total first, then by worth; what the fort has none of is not listed,
    # and trade is not a part of what it holds.
    assert [s["key"] for s in built.series] == [
        "total", "displayed", "armor", "other", "architecture", "furniture", "weapons"]
    assert [s["y"][-1] for s in built.other.series][:2] == [700, 210]
    assert [s["key"] for s in built.other.series] == [s["key"] for s in built.series]


def test_a_day_without_a_head_count_is_left_out_of_the_share():
    data = frames(WEEK)
    data["citizen_census"] = data["citizen_census"].iloc[:-1]
    built = charts.wealth_over_time(data, None)
    assert built.says == "The fort is worth 7,000 in all."
    assert len(built.other.series[0]["y"]) == 6 and len(built.series[0]["y"]) == 7
    data.pop("citizen_census")
    assert charts.wealth_over_time(data, None).other is None
    assert chart(WEEK, heads=0).other is None  # everybody is dead


def test_the_scale_follows_what_is_shown():
    built = chart(WEEK)
    assert built.y_axis()[0] == (0, 8000)
    assert built.y_axis({"weapons"})[0] == (0, 400)
    assert built.y_axis(set())[0] == (0, 8000)
    fixed = charts.ChartData("lines", "", "", "", series=built.series, y_range=(0, 1))
    assert fixed.y_axis({"weapons"})[0] == (0, 1)


def test_the_days_count_from_the_first_reading():
    data = frames(WEEK)
    data["deaths"] = pd.DataFrame([{"year": 94, "tick": 0}])
    built = charts.wealth_over_time(data, None)
    assert (built.series[0]["x"][0], built.series[0]["x"][-1]) == (0, 6)
    assert built.x_ticks == [(0, "day 2, spring 100"), (6, "day 8")]
    assert built.start == 100 * 336 + 1


def test_a_long_fort_stays_light_and_keeps_its_peak():
    long = [day(n % 336, times=1 + (n == 1234), year=100 + n // 336)
            for n in range(336 * 10)]
    built, scene = chart(long), reckoning._wealth(frames(long))
    assert len(built.series[0]["x"]) == charts.MOST_WEALTH_POINTS
    assert built.series[0]["x"][-1] == len(long) - 1
    assert len(scene["points"]) <= reckoning.MOST_COFFERS + 1
    assert max(worth for _year, worth in scene["points"]) == 2000
    assert built.x_ticks[0][1] == "100"


def test_the_page_carries_both_readings_once():
    told = codex._charts({key: None for key, _t, _b in charts.CHARTS}
                         | {"wealth": chart(WEEK)})
    assert json.loads(json.dumps(told))[0]["other"]["view"] == "per dwarf"
    assert "other" not in told[0]["other"]


@pytest.mark.parametrize("value, short", [
    (884, "884"), (5445, "5.4K"), (61139, "61K"), (1200868, "1.2M")])
def test_worth_fits_beside_its_name(value, short):
    assert charts._short(value) == short


def _fort(folder, days):
    write_fort(folder, "Rich", 1, deaths=3)
    lines = []
    for row in WEEK[:days]:
        head = {key: row[key] for key in ("year", "tick", "season")}
        lines += [json.dumps({**head, "event_type": kind, "payload": payload})
                  for kind, payload in (
                      ("fort_wealth", {k: v for k, v in row.items() if k not in head}),
                      ("citizen_census", {"population": 10}))]
    with open(folder / "session_Rich.jsonl", "a", encoding="utf-8") as out:
        out.write("\n".join(lines) + "\n")
    return folder / "session_Rich.jsonl"


def _shown(app):
    return app.query_one("#chart-tabs", TabbedContent).get_tab("chart-tab-wealth").display


def test_the_tab_waits_for_its_chart(tmp_path, monkeypatch):
    (tmp_path / "poor").mkdir()
    (tmp_path / "rich").mkdir()
    assert drive(_fort(tmp_path / "poor", 6), _shown) is False
    assert drive(_fort(tmp_path / "rich", 7), _shown) is True
    # And from the first frame, before anything has been read.
    monkeypatch.setattr(BardApp, "_build_charts", lambda self, built: None)
    assert drive(tmp_path / "rich" / "session_Rich.jsonl", _shown) is False


def test_t_turns_the_chart_and_back_and_keeps_the_ticks(tmp_path):
    async def turn(app, pilot):
        panel = app.query_one("#panel-wealth", ChartPanel)
        picker = app.query_one("#picker-wealth", SeriesPicker)
        seen = []
        picker.deselect("total")
        for _ in range(3):
            for _wait in range(5):
                await pilot.pause(0.02)
            seen.append((panel._chart.view, "total" in picker.selected,
                         len(picker.selected), "total" in dict(panel.drawn)))
            picker.action_read_other()
        other = app.query_one("#picker-survival", SeriesPicker)
        return seen, picker.check_action("read_other", ()), other.check_action(
            "read_other", ())

    seen, here, elsewhere = drive(_fort(tmp_path, 7), turn)
    assert seen == [("in all", False, 6, False), ("per dwarf", False, 6, False),
                    ("in all", False, 6, False)]
    assert here and not elsewhere


def test_wealth_is_shared_among_the_fort_s_own_and_not_its_llamas():
    """A nine-day playtest read "20,371 for each llama": more llamas came."""
    came = [("dwarf", True)] * 2 + [("llama", False)] * 5 + [("elf", False)] * 3
    arrivals = pd.DataFrame(came, columns=["race_name", "is_citizen"])
    herd = arrivals.assign(resident=arrivals["race_name"] != "elf")
    made = charts.wealth_over_time({**frames(WEEK), "arrivals": arrivals}, herd)
    assert made.says.endswith("for each dwarf.")
    assert made.other.title == "Wealth for each dwarf"
