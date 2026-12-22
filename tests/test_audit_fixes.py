"""Phase 23: things the app got wrong while every other test was green.

Each was found by opening the real app on a real fort and reading it, so each
check here asks about what a reader ends up with -- a file on disk, a row on
screen, a count in a chart -- rather than about the function behind it.
"""

import asyncio
import os
import time

import pandas as pd
import pytest

from analysis.ingest import build_survival_table, describe_source
from textual.widgets import ListView

from bard import app as app_module
from bard import charts, live, phrasing
from bard.app import BardApp, _season_row, bar_rows
from tests.test_app_switching import write_fort


async def _loaded(app, pilot):
    for _ in range(200):
        await pilot.pause(0.02)
        if app.survival is not None and app.current_text:
            return
    raise AssertionError("the fort never finished loading")


# -- saving ----------------------------------------------------------------

def test_saving_another_fort_does_not_overwrite_the_first(tmp_path, monkeypatch):
    """Files were named after the log the app was OPENED on, so every fort and
    every sitting saved over the same two files."""
    out = tmp_path / "out"
    monkeypatch.setattr(app_module, "OUTPUT_DIR", out)
    write_fort(tmp_path, "Alpha", 1, deaths=3)
    write_fort(tmp_path, "Beta", 2, deaths=3)

    async def drive():
        app = BardApp(tmp_path / "session_Alpha.jsonl")
        async with app.run_test(size=(120, 36)) as pilot:
            await _loaded(app, pilot)
            await pilot.press("s")
            app.source = next(s for s in app.sources if "Beta" in s["label"])
            app.survival = None
            app._load_source()
            await _loaded(app, pilot)
            await pilot.press("s")
            await pilot.pause()

    asyncio.run(drive())
    saved = sorted(p.name for p in out.glob("*_liner_notes.txt"))
    assert len(saved) == 2, saved
    assert saved[0].startswith("Alpha") and saved[1].startswith("Beta"), saved


# -- horizontal bars -------------------------------------------------------

@pytest.mark.parametrize("height", [15, 22, 40])
def test_every_bar_is_on_its_own_labels_row(height):
    """"cat" (43) was drawn as long as "dwarf" (82): it sat on dwarf's row."""
    values = {"olm man": 350, "dwarf": 82, "cat": 43, "horse": 1, "ghost": 0}
    chart = charts.ChartData("bars", "Deaths by race", "deaths", "race",
                             labels=list(values), values=list(values.values()),
                             orientation="horizontal")
    rows = bar_rows(chart, 70, height).plain.splitlines()
    cells = {}
    for name, value in values.items():
        (row,) = [r for r in rows if r.strip().startswith(name)]
        assert row.endswith(f" {value}"), row
        assert len(row) <= 70
        cells[name] = row.count("█")
    assert cells["olm man"] > cells["dwarf"] > cells["cat"] > cells["horse"]
    assert cells["horse"] == 1, "one death must not round away to nothing"
    assert cells["ghost"] == 0
    assert cells["cat"] / cells["dwarf"] == pytest.approx(43 / 82, abs=0.1)


# -- who is still alive ----------------------------------------------------

def _arrival(unit, kind, name="X", race="dwarf", civ=5, **extra):
    return {"unit_id": unit, "name": name, "race": 1, "race_name": race,
            "civ_id": civ, "arrival_type": kind, "absolute_tick": 100 + unit,
            **extra}


def test_survival_only_trusts_silence_from_those_who_stayed():
    arrivals = pd.DataFrame([
        _arrival(1, "migrant"), _arrival(2, "born_in_fort"),
        _arrival(3, "merchant", is_merchant=True),
        _arrival(4, "other", "Urist, Ghostly Miner"),
        _arrival(5, "migrant", "Urist, Ghostly Miner"),
        _arrival(6, "animal", "Llama", "llama"),
        _arrival(7, "animal", "Yak", "yak", is_merchant=True),
        _arrival(8, "animal", "Magma Crab", "magma crab", civ=-1),
        _arrival(9, "wildlife", "Crundle", "crundle", civ=-1),
        _arrival(10, "animal", "Beak Dog", "beak dog", civ=9),
        _arrival(11, "animal", "Cat", "cat", civ=None),
    ])
    deaths = pd.DataFrame([{"unit_id": 1, "absolute_tick": 900}])
    table = build_survival_table(arrivals, deaths)
    assert set(table[table["resident"]]["unit_id"]) == {1, 2, 6, 11}, (
        "a missing civ is not evidence that an animal is somebody else's")


def test_survival_chart_leaves_out_everyone_whose_leaving_goes_unseen():
    table = pd.DataFrame([
        {"unit_id": i, "race": 1, "race_name": "dwarf", "duration": 1200 * i,
         "observed": 1, "resident": i <= 4} for i in range(1, 8)])
    chart = charts.survival_by_race({}, table)
    assert [s["n"] for s in chart.series] == [4]
    assert "3 visitors, ghosts and wild creatures left out" in chart.note


# -- is anybody writing this? ----------------------------------------------

def test_a_silent_log_is_not_called_live():
    now = time.mktime((2026, 12, 16, 18, 0, 0, 0, 0, -1))
    august = time.mktime((2026, 8, 16, 23, 44, 0, 0, 0, -1))
    assert live.is_idle(august, now)
    assert not live.is_idle(now - 30, now)
    assert not live.is_idle(None, now), "an unknown age is not a long one"
    state = live.LiveState(mode="idle", events=96958, last_write=august)
    assert live.status_line(state, now) == (
        "○ IDLE  nothing written since 16 Aug · 96,958 events")
    earlier = live.LiveState(mode="idle", events=5, last_write=now - 3600)
    assert "since 17:00" in live.status_line(earlier, now)


def test_the_app_says_idle_when_the_log_has_gone_quiet(tmp_path):
    """The rule is no use unless the status bar asks it."""
    write_fort(tmp_path, "Alpha", 1, deaths=3)
    log = tmp_path / "session_Alpha.jsonl"
    # Without its end marker: what a crash or a hard quit leaves behind.
    lines = [line for line in log.read_text(encoding="utf-8").splitlines()
             if "session_ended" not in line]
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")

    async def mode():
        app = BardApp(log)
        async with app.run_test(size=(120, 36)) as pilot:
            await _loaded(app, pilot)
            return app._live_mode()

    assert asyncio.run(mode()) == "live"
    old = time.time() - 86400
    os.utime(log, (old, old))
    assert asyncio.run(mode()) == "idle"


def test_quitting_as_the_load_lands_is_not_a_crash(tmp_path):
    """A highlight still queued at quit found its pane already removed."""
    write_fort(tmp_path, "Alpha", 1, deaths=3)

    async def drive():
        app = BardApp(tmp_path / "session_Alpha.jsonl")
        async with app.run_test(size=(120, 36)) as pilot:
            await _loaded(app, pilot)
            listing = app.query_one("#sessions", ListView)
            # The notes can land before the list has its rows: the app fills
            # it one refresh later on purpose (see `_replace_sessions`).
            for _ in range(200):
                if listing.index is not None:
                    break
                await pilot.pause(0.02)
            late = ListView.Highlighted(listing, listing.highlighted_child)
            assert listing.index is not None
        app.on_list_view_highlighted(late)

    asyncio.run(drive())


def test_the_years_come_from_the_log():
    assert describe_source({"label": "Dangledmines", "years": (113, 119)}) == (
        "Dangledmines (years 113-119)")
    assert describe_source({"label": "Alpha", "years": (64, 64)}) == "Alpha (year 64)"
    assert describe_source({"label": "Alpha"}) == "Alpha"


# -- axes ------------------------------------------------------------------

@pytest.mark.parametrize("highest", [0, 1, 7, 12, 60, 445, 1000])
def test_counts_are_marked_in_whole_numbers(highest):
    (low, top), ticks = charts._count_axis(highest)
    assert low == 0 and top >= highest
    assert 2 <= len(ticks) <= charts.MAX_TICKS
    assert all(isinstance(at, int) for at, _ in ticks)
    assert ticks[-1][0] == top


def test_time_is_marked_in_years_or_seasons():
    year = charts.TICKS_PER_YEAR
    ticks = charts._calendar_ticks(113 * year + year // 2, 336 * 5)
    assert [label for _, label in ticks] == ["114", "115", "116", "117", "118"]
    assert ticks[0][0] == pytest.approx(168)
    short = charts._calendar_ticks(100 * year, 200)
    assert [label for _, label in short] == [
        "spring 100", "summer 100", "autumn 100"]


# -- what fits on the screen -----------------------------------------------

def test_wrapped_lines_keep_their_indentation():
    text = "    Blows traded — one dwarf vs another dwarf\n  ████░░ 5%  a wide row of a table"
    wrapped = phrasing.hang(text, 30).splitlines()
    assert wrapped[0].startswith("    Blows")
    assert wrapped[1].startswith("      ") and wrapped[1].strip()
    assert wrapped[-1] == text.splitlines()[-1], "a table row must not reflow"


@pytest.mark.parametrize("size", [(80, 24), (120, 36)])
def test_rows_and_keys_are_readable_at(tmp_path, size):
    """The list cut the end year off and the footer cut Quit off."""
    write_fort(tmp_path, "Alpha", 1, deaths=3)

    async def drive():
        app = BardApp(tmp_path / "session_Alpha.jsonl")
        async with app.run_test(size=size) as pilot:
            await _loaded(app, pilot)
            await pilot.pause()
            keys = {w.action: w.region.right for w in app.query("FooterKey")}
            inside = app.query_one("#sessions").size.width
            app.query_one("#panes").active = "tab-data"
            for _ in range(5):
                await pilot.pause(0.05)
            # Survival is the crowded footer: its picker brings two more keys.
            keys.update({w.action: w.region.right for w in app.query("FooterKey")})
            return (keys, inside,
                    app.query_one("#panes").active)

    keys, inside, active = asyncio.run(drive())
    quit_at = next(right for action, right in keys.items() if "quit" in action)
    assert quit_at <= size[0], f"Quit ends at column {quit_at} of {size[0]}"
    # The longest row a fort can have, not the fixture's short one.
    shown = _season_row({"season": "autumn", "year": 1118})
    assert len(shown) + 2 <= inside, f"{shown!r} does not fit {inside} columns"
    assert active == "tab-data", "the seasons list pulled the reader back"
