"""Switching forts has to refresh BOTH tabs.

The bug: `_build_charts` only ever mounted widgets, never removed them. That
was invisible while a log was chosen once at startup into an empty pane --
but once forts became switchable, switching appended the new fort's charts
BELOW the old ones, so the Data tab still showed the previous fort at the
top while the Liner notes tab had already moved on.

Silent, like most of the bugs in this repo: nothing errors, every chart
drawn is a real chart, and the pane looks populated. It's just showing a
different fort than the one you selected.

Driven through textual's `run_test()` pilot. asyncio.run() rather than
pytest-asyncio, which isn't a dependency and isn't worth adding for this.

Every snapshot below waits on `app.workers` first. The fort is read by a
thread worker now (so the UI paints while it loads), which means
`pilot.pause()` returns while the charts are still being built -- without
the wait, "before" is an empty pane and the accumulation check compares
nothing to something and passes for the wrong reason. This is a real
property of the app, not test scaffolding: the charts are the LAST stage of
the load, so anything asserting on them has to let the load finish.
"""

import asyncio
import json

import pytest

from bard.app import BardApp, ChartPanel


def write_fort(directory, name, entity_id, deaths, race="dwarf", fort=None):
    """A log with enough shape for the Data tab to have something to draw.

    `name` is the file's, and the fort's unless `fort` says otherwise.
    """
    lines = [{"tick": 1, "year": 100, "season": "spring",
              "event_type": "session_started",
              "payload": {"world_name": "W", "fort_name": fort or name,
                          "fort_entity_id": entity_id}}]
    for i in range(deaths):
        lines.append({
            "tick": 10 + i, "year": 100, "season": "spring",
            "event_type": "unit_arrival",
            "payload": {"unit_id": i, "name": f"Dwarf {i}", "race": 100,
                        "race_name": race, "is_citizen": True,
                        "is_animal": False},
        })
        lines.append({
            "tick": 500 + i, "year": 100, "season": "spring",
            "event_type": "unit_death",
            "payload": {"unit_id": i, "name": f"Dwarf {i}", "race": 100,
                        "race_name": race, "cause": "STRUCK", "is_citizen": True,
                        "is_animal": False},
        })
    path = directory / f"session_{name}.jsonl"
    path.write_text("\n".join(json.dumps(line) for line in lines) + "\n",
                    encoding="utf-8")
    return path


def run_switch(log_dir, first_log):
    """Boot on `first_log`, switch to the other fort, report before/after."""

    async def drive():
        app = BardApp(first_log)
        async with app.run_test() as pilot:

            async def settled():
                """Wait out the staged load, then read the charts.

                Via the shared `settle`, which also waits for the charts to
                be MOUNTED — since phase 20 they arrive one refresh after the
                worker finishes, so `wait_for_complete()` alone returned
                while the panes were still empty and this read the previous
                fort about one run in fifteen.
                """
                from tests.test_app_loading import settle
                await settle(app, pilot)
                return [(p._chart.title,
                         sum(p._chart.values) if getattr(p._chart, "values", None) else None)
                        for p in app.query(ChartPanel)]

            before = await settled()
            before_label = app.source["label"]

            start = next(i for i, s in enumerate(app.sources)
                         if s["key"] == app.source["key"])
            target = 1 - start  # only two forts in these fixtures

            await pilot.press("l")
            await pilot.pause()
            await pilot.press("down" if target > start else "up")
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()

            return before, before_label, await settled(), app.source["label"]

    return asyncio.run(drive())


@pytest.fixture
def two_forts(tmp_path):
    big = write_fort(tmp_path, "Bigfort", 1, deaths=12)
    write_fort(tmp_path, "Smallfort", 2, deaths=3)
    return tmp_path, big


def test_switching_forts_changes_the_charts(two_forts):
    """The regression. Before the fix the new fort's charts were appended,
    so the pane grew and kept showing the old fort at the top."""
    log_dir, first = two_forts
    before, before_label, after, after_label = run_switch(log_dir, first)

    assert before_label != after_label, "the fixture did not actually switch"
    assert before != after


def test_charts_do_not_accumulate_across_switches(two_forts):
    """The mechanism, stated directly: mounting without removing grows the
    container every time you switch."""
    log_dir, first = two_forts
    before, _, after, _ = run_switch(log_dir, first)

    assert len(after) <= len(before) + 1


def test_the_charts_show_the_fort_that_was_selected(two_forts):
    """Not merely 'something changed' -- the numbers have to be the NEW
    fort's. 12 deaths against 3 is unmistakable."""
    log_dir, first = two_forts
    _, _, after, after_label = run_switch(log_dir, first)

    totals = [total for _title, total in after if total]
    assert totals, "no countable chart to check"
    assert max(totals) == 3, f"charts still show the previous fort: {after}"
