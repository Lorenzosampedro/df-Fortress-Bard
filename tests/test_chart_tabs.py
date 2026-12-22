"""The Data tab: one chart per tab, and a picker that narrows the curves.

Three properties are checked here, and each one is silent when it breaks —
the chart still draws, it just says something else than it did:

1. **Every registered chart has a tab of its own, and the right chart is in
   it.** The panes are built from `charts.CHARTS`, but the charts are built
   by a worker and delivered as a dict. Zip the wrong way round — or drop
   the charts a fort has no data for, which the old list-shaped `build_all`
   did — and every tab after the missing one shows its neighbour's chart
   under its own name.

2. **Colour follows the race, not its rank.** Unticking dwarf must not hand
   dwarf's blue to the race below it. A repainted chart invalidates the
   comparison the reader has just made and gives no sign it happened, which
   is why `ChartPanel.drawn` records what was actually put on the canvas:
   plotext keeps no readable record of its own.

3. **Every race starts ticked.** A chart that opens pre-filtered is a chart
   that hides part of the fort behind a caption.
"""

import asyncio

import pytest

from bard import charts
from bard.app import (
    ACCENT_COLOUR, BardApp, ChartPanel, SeriesPicker, chart_height,
    chart_width,
)
from tests.test_app_switching import write_fort


@pytest.fixture
def fort(tmp_path):
    """One fort with three races, deliberately different sizes.

    Sizes matter: the picker lists races biggest-first, so equal counts
    would let an alphabetical ordering pass by accident.
    """
    write_fort(tmp_path, "Manyrace", 1, deaths=9, race="dwarf")
    path = tmp_path / "session_Manyrace.jsonl"
    import json
    lines = path.read_text(encoding="utf-8").splitlines()
    extra = []
    for index, (race, count) in enumerate((("cave crocodile", 6),
                                           ("crundle", 4))):
        for i in range(count):
            unit = 1000 * (index + 1) + i
            extra.append(json.dumps({
                "tick": 20 + i, "year": 100, "season": "spring",
                "event_type": "unit_arrival",
                "payload": {"unit_id": unit, "name": None, "race": 200 + index,
                            "race_name": race, "is_citizen": False,
                            "is_animal": True}}))
            extra.append(json.dumps({
                "tick": 400 + i * 7, "year": 100, "season": "summer",
                "event_type": "unit_death",
                "payload": {"unit_id": unit, "name": None, "race": 200 + index,
                            "race_name": race, "cause": "STRUCK",
                            "is_citizen": False, "is_animal": True}}))
    path.write_text("\n".join(lines + extra) + "\n", encoding="utf-8")
    return path


def drive(fort, body):
    """Boot the app on `fort`, wait out the staged load, run `body(app)`.

    `body` may be a plain function or a coroutine function taking
    `(app, pilot)`. Anything that ticks a race needs the second form: the
    picker reports a change by POSTING a message, so the chart is redrawn a
    frame later and reading `drawn` straight after the toggle reads the
    render before the one you asked for.
    """

    async def run():
        app = BardApp(fort)
        async with app.run_test(size=(160, 46)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            app.query_one("#panes").active = "tab-data"
            await pilot.pause()
            if asyncio.iscoroutinefunction(body):
                result = await body(app, pilot)
            else:
                result = body(app)
            await pilot.pause()
            return result

    return asyncio.run(run())


def test_every_registered_chart_gets_its_own_tab(fort):
    """Property 1, structurally: a tab, a container and a caption per key.

    Plus the Chronicle, Nemesis and Moods, widgets of their own, not in the registry.
    """
    def check(app):
        from textual.widgets import TabPane
        panes = {pane.id for pane in app.query("#chart-tabs TabPane")}
        return panes, [app.query_one(f"#chart-{key}") is not None
                       for key, _t, _b in charts.CHARTS]

    panes, containers = drive(fort, check)
    expected = {f"chart-tab-{key}" for key, _t, _b in charts.CHARTS}
    expected |= {"chart-tab-chronicle", "chart-tab-nemesis", "chart-tab-moods"}
    assert panes == expected, f"tabs do not match the registry: {panes}"
    assert all(containers)


def test_each_chart_lands_in_the_tab_named_after_it(fort):
    """Property 1, by content. A chart in the wrong tab is not visibly wrong
    -- it is a real chart under a plausible heading."""
    def titles(app):
        found = {}
        for key, _title, _builder in charts.CHARTS:
            panels = app.query_one(f"#chart-{key}").query(ChartPanel)
            found[key] = panels.first()._chart.title if panels else None
        return found

    found = drive(fort, titles)
    assert found["survival"] == "Survival by race"
    assert found["causes"] == "Deaths by cause"
    assert found["victims"] == "Deaths by race"
    assert found["seasons"] == "Deaths per season"


def test_unticking_a_race_does_not_repaint_the_others(fort):
    """Property 2, the one that cannot be seen by looking at one render."""
    async def narrow(app, pilot):
        panel = app.query_one("#panel-survival", ChartPanel)
        picker = app.query_one("#picker-survival", SeriesPicker)
        before = dict(panel.drawn)
        picker.deselect(panel._chart.series[0]["key"])
        # The redraw arrives by message, and one pause does not always cover
        # it (2 runs in 9 read the old drawing). Bounded, so a toggle that
        # truly does nothing still fails below.
        for _ in range(100):
            await pilot.pause(0.02)
            if dict(panel.drawn) != before:
                break
        return before, dict(panel.drawn)

    before, after = drive(fort, narrow)
    assert len(before) > len(after), "unticking a race drew the same curves"
    assert after, "unticking one race emptied the chart"
    for key, colour in after.items():
        assert colour == before[key], (
            f"{key} was repainted from {before[key]} to {colour} because "
            "another race was hidden")


def test_every_race_starts_ticked(fort):
    def picked(app):
        panel = app.query_one("#panel-survival", ChartPanel)
        picker = app.query_one("#picker-survival", SeriesPicker)
        return set(picker.selected), {s["key"] for s in panel._chart.series}

    selected, available = drive(fort, picked)
    assert available, "the fixture produced no survival curves"
    assert selected == available


def test_the_picker_only_appears_where_there_is_something_to_pick(fort):
    """A picker beside a chart with one line is a control that does nothing."""
    def displayed(app):
        return {key: app.query_one(f"#picker-{key}", SeriesPicker).display
                for key, _t, _b in charts.CHARTS}

    displayed = drive(fort, displayed)
    assert displayed["survival"] is True
    assert not any(shown for key, shown in displayed.items()
                   if key != "survival"), displayed


def test_the_races_are_listed_biggest_first(fort):
    """The picker's order is also the order colours are handed out in, so
    'alphabetical' would put alpaca in slot one on a dwarf fortress."""
    def order(app):
        panel = app.query_one("#panel-survival", ChartPanel)
        return [(s["key"], s["n"]) for s in panel._chart.series]

    listed = drive(fort, order)
    assert [n for _key, n in listed] == sorted(
        (n for _key, n in listed), reverse=True), listed
    assert listed[0][0] == "dwarf"


def test_the_caption_is_on_screen(fort):
    """The caption carries what the chart cannot say: how many races are
    shown, how many are hidden and why.

    It was laid out at row 38 of a 40-row terminal -- under the footer, off
    the bottom of the pane -- for as long as the tab strip was allowed to
    size itself to the whole pane. Nothing errored and every chart drew; the
    text simply was not there. Widget sizes are checked rather than the
    text, because the widget reported the right content the whole time.
    """
    async def look(app, pilot):
        app.query_one("#chart-tabs").active = "chart-tab-survival"
        await pilot.pause()
        await pilot.pause()
        note = app.query_one("#chart-note-survival")
        # Against the Data pane, not the screen: a caption pushed past the
        # bottom of its own pane is clipped and invisible while still being
        # at a screen coordinate that exists.
        return note.region, app.query_one("#tab-data").region

    region, pane = drive(fort, look)
    assert region.height > 0, "the caption was given no rows"
    assert pane.contains_region(region), (
        f"the caption is laid out at {region}, outside its pane {pane}")


def test_no_race_line_is_clipped_by_the_picker(fort):
    """The picker is the chart's legend, and a legend clipped from the right
    loses the count -- the number that put the list in this order.

    Sized by eye it was wrong twice: at 26 columns "dwarf  n=106" rendered
    as "dwarf  n=1…", and at 30 it did it again because the scrollbar had
    not been counted. This is the check that made the width arithmetic.
    """
    from bard.app import PICKER_NAME_WIDTH, PICKER_WIDTH

    async def measure(app, pilot):
        app.query_one("#chart-tabs").active = "chart-tab-survival"
        # Two pauses: the picker's width is set when the charts land, and a
        # widget reports the size it was LAID OUT at, not the one it has just
        # been given. Measured a frame too early it reads 27 of an eventual
        # 31 -- which would make this check fail for a reason that has
        # nothing to do with clipping.
        await pilot.pause()
        await pilot.pause()
        picker = app.query_one("#picker-survival", SeriesPicker)
        widest = max(len(str(picker.get_option_at_index(i).prompt))
                     for i in range(picker.option_count))
        # `region` is the whole box; `size` is what is left inside the
        # border and padding, which is what an option actually gets.
        return widest, picker.region.width, picker.size.width

    widest, box, inside = drive(fort, measure)
    assert box == PICKER_WIDTH
    # Four columns for the checkbox and its space, one for the scrollbar.
    assert widest + 4 + 1 <= inside, (
        f"the longest option is {widest} columns and only {inside - 5} are "
        "left after the checkbox and scrollbar -- the count is being clipped")
    assert widest >= PICKER_NAME_WIDTH, (
        "the fixture never produced a name long enough to test the width")


# -- the two bar charts turned sideways -----------------------------------

def test_long_label_bar_charts_are_horizontal():
    """Vertical bars pay for their labels in width; these labels are
    species names and phrases."""
    import pandas as pd

    deaths = pd.DataFrame([{"race": 1, "race_name": "cave crocodile",
                            "cause": "STRUCK", "season": "spring",
                            "year": 100}] * 4)
    frames = {"deaths": deaths}
    assert charts.deaths_by_race(frames, None).orientation == "horizontal"
    assert charts.deaths_by_cause(frames, None).orientation == "horizontal"
    # Seasons stays vertical: four short labels whose ORDER is the point.
    assert charts.deaths_per_season(frames, None).orientation == "vertical"


def test_a_horizontal_chart_claims_rows_instead_of_columns():
    """The cost moved rather than vanished: plotext drops a bar's label when
    the bar has no row of its own, so height has to grow with the bar count
    -- and width must NOT, or the chart pans for labels it no longer has.

    Measured against plotext (see ROWS_PER_HORIZONTAL_BAR): twelve bars with
    a title and an axis label keep every label from 17 rows.
    """
    def horizontal(count):
        return charts.ChartData("bars", "t", "deaths", "race",
                                labels=[f"race {i}" for i in range(count)],
                                values=list(range(count)),
                                orientation="horizontal")

    vertical = charts.ChartData("bars", "t", "race", "deaths",
                                labels=[f"race {i}" for i in range(24)],
                                values=list(range(24)))

    assert chart_height(horizontal(24)) > chart_height(horizontal(12))
    assert chart_height(horizontal(24)) >= 24, "a bar with no row loses its label"
    assert chart_width(horizontal(24)) < chart_width(vertical), (
        "a horizontal chart should not also be claiming label width")
    # The twelve-bar charts this fort actually draws have to FIT a normal
    # pane, which is what the measured constants buy.
    assert chart_height(horizontal(12)) <= 20


def test_a_single_line_chart_uses_the_accent_not_a_series_colour():
    """Colour on a lone line encodes nothing; the title already names it."""
    chart = charts.ChartData(
        "lines", "Population over time", "days logged", "dwarves",
        series=[{"key": "population", "label": "population",
                 "x": [0.0, 1.0], "y": [7.0, 9.0]}])
    panel = ChartPanel(chart)
    panel._draw()
    assert panel.drawn == [("population", ACCENT_COLOUR)]


def test_days_are_counted_from_the_log_not_from_worldgen():
    """A tick is absolute, so an unshifted axis described the world's age:
    the population chart ran from day 38,151 to day 39,995."""
    import pandas as pd

    year = 100
    frames = {
        "population_change": pd.DataFrame([
            {"year": year, "tick": 1200, "population": 7},
            {"year": year, "tick": 2400, "population": 9},
        ]),
    }
    chart = charts.population_over_time(frames, None)
    assert chart.series[0]["x"][0] == 0.0, chart.series[0]["x"]
    assert chart.series[0]["x"][-1] == pytest.approx(1.0)


def test_each_tab_says_what_its_chart_found_over_it(fort):
    """The finding is the first thing read; the chart's name is only its tab.

    Checked against the chart each tab actually holds, so a sentence left
    over from another tab, or a tab that never had its sentence set, fails.
    """
    def look(app):
        said = {}
        for key, _title, _builder in charts.CHARTS:
            panels = app.query(f"#panel-{key}")
            line = str(app.query_one(f"#chart-says-{key}").render())
            said[key] = (panels.first()._chart.says if panels else None, line)
        return said

    said = drive(fort, look)
    assert said["causes"][0], "the cause chart was built with nothing to say"
    for key, (says, line) in said.items():
        assert line == (says or ""), f"{key}: shows {line!r}, its chart says {says!r}"
