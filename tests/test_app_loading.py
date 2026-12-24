"""The fort loads in stages, and a superseded load never paints.

Opening a fort used to happen inline in `on_mount`, so Textual could not
paint until every builder had run — 13 seconds of black terminal on a real
25 MB fort, indistinguishable from a hang. The load now runs on a thread
worker and paints in four stages, cheapest-useful first.

That buys responsiveness and introduces two failure modes that did not exist
while everything was synchronous, both silent:

1. **Rendering an account before its indexes exist.** The sittings list is
   populated in stage 1, selecting a row fires `on_list_view_highlighted`
   immediately, and the attribution/name indexes only arrive in stage 2. An
   account rendered in that window is not obviously early — it is a
   complete-looking account in which every fighter is a job title and every
   combat report is unattributed, which is precisely the defect phase 6
   exists to fix.

2. **A superseded load painting over the one that replaced it.** Press `u`
   twice, or switch forts mid-load, and two workers are reading. Whichever
   finishes last wins unless the older one is stopped — so the fort on
   screen could be the one you switched *away* from, with the header naming
   the other.

Neither raises. Both are tested here by making the read slow enough to
observe, rather than by racing a fast fixture and hoping.
"""

import asyncio
import threading
import time

# The first load in a process imports this, about 5 s of CPU. Paid for here, so
# that `settle` times the load and not the import.
import lifelines  # noqa: F401
import pytest

from bard.app import BardApp, ChartPanel
from tests.test_app_switching import write_fort


@pytest.fixture
def two_forts(tmp_path):
    big = write_fort(tmp_path, "Bigfort", 1, deaths=12)
    write_fort(tmp_path, "Smallfort", 2, deaths=3)
    return tmp_path, big


def pane_text(app, selector):
    """The text of a pane, whether the pane IS a Static or merely holds one.

    A chart pane (`#chart-survival` and friends) is a ScrollableContainer
    that the waiting state mounts a Static into, where the other panes are
    Statics themselves.
    """
    from textual.widgets import Static

    node = app.query_one(selector)
    if not isinstance(node, Static):
        statics = node.query(Static)
        if not statics:
            return ""
        node = statics.first()
    content = node.content
    return str(getattr(content, "plain", content))


async def settle(app, pilot, timeout=30):
    """Wait until no load is still in flight AND its charts have mounted.

    Not `app.workers.wait_for_complete()`, which raises `WorkerCancelled` if
    any worker in the set was cancelled — and cancelling a superseded load is
    the behaviour half of this file is about, so raising on it would make the
    tests unable to observe their own subject.

    "No worker running" stopped being the whole of "settled" in phase 20.
    `_build_charts` now clears the chart panes and defers the mount to
    `call_after_refresh`, because removing a widget and mounting its
    replacement in one call leaves the removed one findable by `query_one`
    and wedges the screen (GOTCHAS). So there is a real window, after the
    worker has finished, in which the panes are EMPTY — and a test that read
    the charts during it saw the previous fort's numbers, or none. Waiting on
    the panes being populated is waiting on the actual end of the load.
    """
    from textual.containers import ScrollableContainer
    from bard import charts as charts_module

    def charts_mounted():
        return all(
            app.query_one(f"#chart-{key}", ScrollableContainer).children
            for key, _title, _builder in charts_module.CHARTS
        )

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await pilot.pause()
        await asyncio.sleep(0.05)
        if not any(w.is_running for w in app.workers) and charts_mounted():
            await pilot.pause()
            return
    raise AssertionError("the fort never finished loading")


def slow_reader(monkeypatch, delay, only=None):
    """Make the fort read take `delay` seconds, so stages are observable.

    `only` names a fort whose read is slowed while every other fort stays
    fast. That asymmetry is what makes the cancellation test able to fail:
    with both forts equally slow, the load started second finishes second and
    wins on timing alone, so the test passes whether or not the first load
    was ever cancelled. Verified — it did exactly that before `only` existed.
    """
    from bard import app as app_module

    real = app_module.load_fort

    def slow(files, *args, **kwargs):
        if only is None or any(only in str(f) for f in files):
            time.sleep(delay)
        return real(files, *args, **kwargs)

    monkeypatch.setattr(app_module, "load_fort", slow)


def held_reader(monkeypatch):
    """Make the fort read wait until the returned event is set.

    A gate, not a delay: the read cannot finish until the waiting screen has
    been looked at. Two tests used to sleep 0.6s and lost that race on a busy
    machine. The timeout is what makes an inline load FAIL here instead of
    deadlocking: the app would block, then show the finished account.
    """
    from bard import app as app_module
    looked = threading.Event()
    real = app_module.load_fort

    def held(files, *args, **kwargs):
        looked.wait(30)
        return real(files, *args, **kwargs)

    monkeypatch.setattr(app_module, "load_fort", held)
    return looked


def test_the_app_paints_before_the_fort_has_loaded(two_forts, monkeypatch):
    """The whole point: chrome and a waiting message, not a frozen terminal."""
    log_dir, first = two_forts
    looked = held_reader(monkeypatch)

    async def drive():
        app = BardApp(first)
        async with app.run_test() as pilot:
            await pilot.pause()
            early = pane_text(app, "#liner-notes")
            early_charts = list(app.query(ChartPanel))
            early_text = app.current_text
            looked.set()

            await settle(app, pilot)
            return early, early_charts, early_text, app.current_text

    early, early_charts, early_text, final_text = asyncio.run(drive())

    assert "Reading" in early and "log file" in early, (
        f"no waiting message painted, got {early!r}")
    assert not early_charts, "charts were built before the fort was read"
    assert early_text == "", "an account existed before the log was read"
    assert final_text, "the account never arrived"


def test_every_pane_says_what_it_is_waiting_for(two_forts, monkeypatch):
    """Not one shared 'Loading…' — the panes wait on different things, and
    saying so is the only thing this screen offers over the old freeze."""
    log_dir, first = two_forts
    looked = held_reader(monkeypatch)

    async def drive():
        app = BardApp(first)
        async with app.run_test() as pilot:
            await pilot.pause()
            waiting = {pane: pane_text(app, pane) for pane in
                       ("#liner-notes", "#fort-overview", "#fort-cemetery")}
            charts = pane_text(app, "#chart-survival")
            looked.set()
            await settle(app, pilot)
            done = pane_text(app, "#fort-overview")
            return waiting, charts, done

    waiting, charts, done = asyncio.run(drive())

    assert "census" in waiting["#fort-overview"]
    assert "census" in waiting["#fort-cemetery"]
    assert "charts" in charts
    assert "census" not in done, "the census placeholder was never replaced"


def test_no_account_is_rendered_before_its_indexes_exist(two_forts):
    """Failure mode 1, asserted on the guard directly.

    A rendered-too-early account looks finished, so this cannot be caught by
    checking that *something* was rendered.
    """
    log_dir, first = two_forts

    async def drive():
        app = BardApp(first)
        async with app.run_test() as pilot:
            await settle(app, pilot)

            loaded = app.current_text
            assert loaded, "fixture never produced an account"

            # Exactly the stage-1 state: sittings known, indexes not yet.
            app._indexes_ready = False
            app.current_text = ""
            app._show_session(len(app.sessions) - 1)
            return app.current_text

    assert asyncio.run(drive()) == "", (
        "an account was rendered without its attribution/name indexes")


def test_switching_forts_mid_load_does_not_let_the_old_one_paint(two_forts,
                                                                monkeypatch):
    """Failure mode 2. The load in flight is cancelled, not merely ignored.

    Rigged so the ABANDONED load is the slow one: Bigfort takes a second,
    Smallfort is immediate, and we switch Bigfort → Smallfort straight away.
    Without cancellation Smallfort paints first and Bigfort then paints over
    it a second later, leaving Bigfort's 12 deaths in the charts under a
    header reading Smallfort. With it, Bigfort's stages are all suppressed.
    """
    log_dir, big = two_forts
    slow_reader(monkeypatch, 1.0, only="Bigfort")

    async def drive():
        app = BardApp(big)
        async with app.run_test() as pilot:
            await pilot.pause()
            started_on = app.source["label"]

            # Switch while the first (slow) fort is still being read.
            other = next(s for s in app.sources if s["key"] != app.source["key"])
            app.source = other
            app._load_source()

            await settle(app, pilot)
            # The cancelled worker is a THREAD -- it cannot be killed, only
            # told its paints are unwanted. Give it time to finish and try.
            await asyncio.sleep(1.2)
            await pilot.pause()

            totals = [sum(p._chart.values) for p in app.query(ChartPanel)
                      if getattr(p._chart, "values", None)]
            return started_on, app.source["label"], app.sub_title, totals

    started_on, ended_on, subtitle, totals = asyncio.run(drive())

    assert started_on.startswith("Bigfort"), f"fixture started on {started_on!r}"
    assert ended_on.startswith("Smallfort"), f"fixture ended on {ended_on!r}"
    assert ended_on in subtitle, (
        f"header says {subtitle!r} but the selected fort is {ended_on!r}")
    assert totals, "no countable chart to check"
    assert max(totals) == 3, (
        f"the superseded Bigfort load painted over Smallfort: {totals}")


def test_a_failed_read_reports_itself_rather_than_waiting_forever(two_forts,
                                                                 monkeypatch):
    """An exception on a worker thread has nowhere to surface on its own.

    Without the handler the panes would keep their waiting text indefinitely,
    which reads as the hang this whole phase set out to remove.
    """
    log_dir, first = two_forts
    from bard import app as app_module
    monkeypatch.setattr(app_module, "load_fort", lambda *a, **k: 1 / 0)

    async def drive():
        app = BardApp(first)
        async with app.run_test() as pilot:
            await settle(app, pilot)
            return pane_text(app, "#liner-notes")

    shown = asyncio.run(drive())
    assert "Could not read" in shown, f"failure was swallowed, pane says {shown!r}"
