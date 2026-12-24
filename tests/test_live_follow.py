"""Following a fort DFHack is still writing to.

Three things are checked here, and they are not the same kind of thing.

1. **The status bar says exactly what it was specified to say.** The whole
   user-visible surface of this feature is one row of text, and CLAUDE.md's
   rule is that the sample output IS the acceptance criterion. Because
   `live.status_line` is a pure function of a small record, the sample can
   be the test rather than a picture of one — no Textual involved.

2. **A refresh produces exactly what a cold load would.** This is the
   promise that there is one ingest path. Decision 1 of the phase was full
   rebuild rather than incremental precisely so live and batch can never
   disagree, and this is what keeps that true against a later edit that
   "optimises" the refresh. It also catches the two mistakes actually
   reachable today: refreshing only the newest FILE instead of the whole
   fort, and dropping `include_abandoned` on the refresh path. Both were
   confirmed to turn this red before it was kept.

3. **A torn last line heals itself, silently.** DFHack flushes per event, so
   reading the file mid-write routinely gets half a JSON line. It must not
   raise, the event must appear once the line is complete, and — the part
   that is easy to miss — the warning must not reach stderr, because stderr
   through a running Textual app corrupts the screen every ten seconds.

Deliberately absent: a Textual pilot test of the pause/resume keys. It would
be the slowest and most brittle thing in the suite, and the pinned/paused
decision is a two-line predicate over widget state. Check 2 uses the pilot
because equality between the app's own two paths cannot be asserted any
other way — one test, not a suite of them.
"""

import asyncio
import json
import warnings

import pytest

from analysis.ingest import load_fort
from bard import live
from bard.app import BardApp
from tests.test_app_loading import settle
from tests.test_app_switching import write_fort


# -- 1. the status bar -------------------------------------------------
#
# These strings are the phase's agreed output spec, copied from IMPLEMENTED.md.
# Changing one here without changing it there is the thing this catches.

def test_live_line():
    assert live.status_line(live.LiveState(
        mode="live", events=92140, age_seconds=3)) == (
        "● LIVE  following the latest season · 92,140 events · updated 3s ago")


def test_reading_line():
    assert live.status_line(live.LiveState(
        mode="reading", new_events=118)) == "◐ LIVE  reading 118 new events…"


def test_reading_line_before_anything_is_known():
    """The first load of all, where there is no delta to name yet."""
    assert live.status_line(live.LiveState(
        mode="reading")) == "◐ LIVE  reading the fort…"


def test_paused_line():
    assert live.status_line(live.LiveState(
        mode="paused", new_events=118)) == (
        "⏸ paused · 118 new events · F to resume")


def test_paused_line_with_nothing_new():
    """Stepping off the live edge before anything has been appended. '0 new
    events' is the arithmetic rather than the fact."""
    assert live.status_line(live.LiveState(mode="paused")) == (
        "⏸ paused · nothing new yet · F to resume")


def test_paused_with_another_fort_being_written():
    assert live.status_line(live.LiveState(
        mode="paused_pending", pending_fort="Boatmurdered")) == (
        "⏸ paused · Boatmurdered is now being written · F F to follow it")


def test_switching_line():
    assert live.status_line(live.LiveState(
        mode="switching", pending_fort="Boatmurdered")) == (
        "● LIVE  Boatmurdered is now being written — switching…")


def test_pinned_with_an_offer_still_standing():
    """Reached by resuming while a swap was on offer: resuming rebuilds the
    fort you were reading, so the offer outlives it and has to be visible or
    the second `F` is unexplained."""
    assert live.status_line(live.LiveState(
        mode="live_pending", pending_fort="Boatmurdered")) == (
        "● LIVE  Boatmurdered is now being written · F to follow it")


def test_ended_line():
    assert live.status_line(live.LiveState(
        mode="ended", events=92140)) == (
        "■ the fort was put away · 92,140 events")


def test_off_line():
    assert live.status_line(live.LiveState(mode="off")) == "○ live off · F to follow"


@pytest.mark.parametrize("seconds,expected", [
    (0, "0s ago"), (3, "3s ago"), (59, "59s ago"),
    (60, "1m ago"), (3599, "59m ago"), (3600, "1h ago"), (7200, "2h ago"),
    (None, "not read yet"),
])
def test_the_age_is_coarse_but_true(seconds, expected):
    line = live.status_line(live.LiveState(mode="live", age_seconds=seconds))
    assert line.endswith(f"updated {expected}")


# -- the gate ----------------------------------------------------------

def test_an_unchanged_directory_fingerprints_the_same(tmp_path):
    """What makes a finished fort free to keep watching, and therefore what
    makes follow-on-by-default defensible."""
    write_fort(tmp_path, "Quiet", 1, deaths=2)
    assert live.fingerprint(tmp_path) == live.fingerprint(tmp_path)


def test_an_appended_line_changes_the_fingerprint(tmp_path):
    path = write_fort(tmp_path, "Busy", 1, deaths=2)
    before = live.fingerprint(tmp_path)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "tick": 900, "year": 100, "season": "spring",
            "event_type": "unit_death",
            "payload": {"unit_id": 99, "name": "Late", "race": 100,
                        "race_name": "dwarf", "cause": "STRUCK"}}) + "\n")
    assert live.fingerprint(tmp_path) != before


def test_a_new_session_file_changes_the_fingerprint(tmp_path):
    """A fort switch is a new FILE, not a longer one — mtime alone would
    catch it and size alone might not, which is why the gate is both."""
    write_fort(tmp_path, "First", 1, deaths=2)
    before = live.fingerprint(tmp_path)
    write_fort(tmp_path, "Second", 2, deaths=2)
    assert live.fingerprint(tmp_path) != before


def test_a_missing_directory_is_not_an_error(tmp_path):
    """This runs on a timer against a directory another process owns."""
    assert live.fingerprint(tmp_path / "gone") == (0, 0.0)


# -- 2. a refresh is a cold load ---------------------------------------

def _append_events(path, unit_ids, tick=800):
    """More history, of the kind that changes what the account says."""
    with open(path, "a", encoding="utf-8") as handle:
        for offset, unit_id in enumerate(unit_ids):
            for event_type, at in (("unit_arrival", tick),
                                   ("unit_death", tick + 50)):
                handle.write(json.dumps({
                    "tick": at + offset, "year": 101, "season": "summer",
                    "event_type": event_type,
                    "payload": {"unit_id": unit_id, "name": f"Newcomer {unit_id}",
                                "race": 100, "race_name": "dwarf",
                                "cause": "STRUCK", "is_citizen": True,
                                "is_animal": False},
                }) + "\n")


def _reload(path, tick=20):
    """A reload of an earlier save: the thing `u` exists to show or hide.

    Game time running backwards at a `session_started` is the only signal
    there is that a fort was rewound (see `_tag_branches`), and it is what
    makes `include_abandoned` change the answer at all. Without one in the
    fixture, a refresh that dropped the flag would render identically to one
    that kept it, and the test below would pass while blind.
    """
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "tick": tick, "year": 100, "season": "spring",
            "event_type": "session_started",
            "payload": {"world_name": "W", "fort_name": "Dangledmines",
                        "fort_entity_id": 7}}) + "\n")
        for unit_id in (900, 901):
            handle.write(json.dumps({
                "tick": tick + unit_id, "year": 100, "season": "spring",
                "event_type": "unit_death",
                "payload": {"unit_id": unit_id, "name": f"Replayed {unit_id}",
                            "race": 100, "race_name": "dwarf",
                            "cause": "STRUCK", "is_citizen": True,
                            "is_animal": False}}) + "\n")


def _rendered(app):
    """Everything the app puts on screen that is made of the log.

    The account plus all four census pages, because a refresh that quietly
    reloaded less than the whole fort would show up in the census long
    before it showed up in one sitting's liner notes.
    """
    from textual.widgets import Static
    panes = ["#fort-overview", "#fort-depths", "#fort-cemetery", "#fort-museum"]
    text = [app.current_text]
    for pane in panes:
        content = app.query_one(pane, Static).content
        text.append(str(getattr(content, "plain", content)))
    return "\n".join(text)


def test_a_live_refresh_renders_what_a_cold_load_would(tmp_path):
    """The one-ingest-path promise, end to end.

    Driven through the real app rather than through a stand-in for it,
    because the failures worth catching are in what the app PASSES to the
    loader — the whole file list, and the unremembered flag — not in the
    loader itself. Two forts and two files, so "reloaded only the newest
    file" is a state this fixture can actually be in.
    """
    first = write_fort(tmp_path, "Dangledmines", 7, deaths=4)
    # A second file of the same fort (same id and name), which is the normal
    # case: DF renames the save folder and the logger opens a new log.
    second = write_fort(tmp_path, "Dangledmines2", 7, deaths=2,
                        fort="Dangledmines")
    _reload(first)

    async def refreshed():
        app = BardApp(first)
        async with app.run_test() as pilot:
            await settle(app, pilot)
            _append_events(second, [500, 501])
            # Straight to the tick rather than waiting ten seconds for it.
            app._live_tick()
            await settle(app, pilot)
            return _rendered(app), app._live_events

    async def cold():
        app = BardApp(first)
        async with app.run_test() as pilot:
            await settle(app, pilot)
            return _rendered(app), app._live_events

    live_text, live_events = asyncio.run(refreshed())
    cold_text, cold_events = asyncio.run(cold())

    assert live_events == cold_events, (
        f"the refresh read {live_events} events where a cold load reads "
        f"{cold_events} — it is not reading the whole fort")
    assert live_text == cold_text, "the live view and a cold load disagree"


def test_a_live_refresh_keeps_the_unremembered_setting(tmp_path):
    """The second reachable way for the two paths to disagree.

    `u` is read-time, not display-time: whether the playthroughs a reload
    threw away are in the account is decided by `include_abandoned` when the
    fort is READ. A refresh that forgot to carry the flag would silently
    delete ten lines of history from under a reader who had asked for them,
    and would look like nothing at all had happened.
    """
    first = write_fort(tmp_path, "Dangledmines", 7, deaths=4)
    _reload(first)

    async def refreshed():
        app = BardApp(first)
        async with app.run_test() as pilot:
            await settle(app, pilot)
            app.action_toggle_unremembered()
            await settle(app, pilot)
            _append_events(first, [500, 501])
            app._live_tick()
            await settle(app, pilot)
            return _rendered(app)

    async def cold():
        # No append here: `refreshed` has already left the file in its final
        # state, and this reads that same state from scratch. Appending again
        # would make the two runs read different forts, which is a fixture
        # bug that looks exactly like the defect being tested for -- it was
        # one, briefly.
        app = BardApp(first)
        async with app.run_test() as pilot:
            await settle(app, pilot)
            app.action_toggle_unremembered()
            await settle(app, pilot)
            return _rendered(app)

    assert asyncio.run(refreshed()) == asyncio.run(cold()), (
        "the refresh did not read the fort the way the reader had asked for it")


def test_the_refresh_actually_picked_up_the_new_events(tmp_path):
    """The control for the test above, which would otherwise pass just as
    happily if the refresh had done nothing at all."""
    first = write_fort(tmp_path, "Dangledmines", 7, deaths=4)

    async def drive():
        app = BardApp(first)
        async with app.run_test() as pilot:
            await settle(app, pilot)
            before = app._live_events
            _append_events(first, [500, 501])
            app._live_tick()
            await settle(app, pilot)
            return before, app._live_events

    before, after = asyncio.run(drive())
    assert after == before + 4, (
        f"appended 4 events, the refresh saw {after - before}")


# -- 3. a torn last line ------------------------------------------------

def _torn(path):
    """Truncate the file mid-JSON, as a per-event flush leaves it."""
    text = path.read_text(encoding="utf-8")
    path.write_text(text + '{"tick": 999, "year": 101, "season": "sum',
                    encoding="utf-8")


def _complete(path, unit_id=777):
    """Finish the line DFHack was in the middle of writing."""
    text = path.read_text(encoding="utf-8")
    rest = json.dumps({
        "tick": 999, "year": 101, "season": "summer",
        "event_type": "unit_death",
        "payload": {"unit_id": unit_id, "name": "Halfwritten Urist",
                    "race": 100, "race_name": "dwarf", "cause": "STRUCK",
                    "is_citizen": True, "is_animal": False},
    })
    path.write_text(text[:text.rindex("{")] + rest + "\n", encoding="utf-8")


def test_a_torn_line_does_not_stop_the_read(tmp_path):
    path = write_fort(tmp_path, "Torn", 1, deaths=3)
    _torn(path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fort = load_fort([path])
    assert len(fort["timeline"]) == 7, "the whole file was lost to one bad line"


def test_the_completed_line_arrives_on_the_next_refresh(tmp_path):
    """Self-healing, which is the property that made a full rebuild the
    right call rather than merely the simple one: an incremental reader that
    had consumed the torn bytes would have to know to go back for them."""
    path = write_fort(tmp_path, "Torn", 1, deaths=3)
    _torn(path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        torn = load_fort([path])
        _complete(path)
        fort = load_fort([path])

    # The control. Without it this test would pass just as happily against a
    # fixture that was never torn in the first place.
    assert 777 not in set(torn["dataframes"]["deaths"]["unit_id"]), (
        "the fixture's last line was readable, so nothing was recovered from")

    deaths = fort["dataframes"]["deaths"]
    assert 777 in set(deaths["unit_id"]), (
        "the event that was half-written when we first read it never arrived")


def test_a_live_read_of_a_torn_line_is_silent(tmp_path):
    """The warning is right and its destination is wrong: stderr through a
    running Textual app corrupts the screen, every ten seconds."""
    path = write_fort(tmp_path, "Torn", 1, deaths=3)
    _torn(path)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with live.quiet_torn_lines(True):
            load_fort([path])

    assert not caught, f"a live refresh warned into the TUI: {[str(w.message) for w in caught]}"


def test_a_follow_triggered_fort_switch_is_silent_too(tmp_path):
    """The bug that reading real output found, and unit tests did not.

    Suppression was tied to "is this a live refresh", and a fort SWITCH is
    not one -- it repaints the whole screen, because everything on it is
    about to belong to another fort. But it is still a read that follow mode
    asked for, of the file DF is writing to *right now*, which is the
    likeliest place of all to catch a half-written line. Driving the real
    logs put a UserWarning through the middle of the running app.
    """
    first = write_fort(tmp_path, "Alpha", 1, deaths=3)

    async def drive():
        app = BardApp(first)
        async with app.run_test() as pilot:
            await settle(app, pilot)
            # The second fort has to appear AFTER the app has read the first,
            # or the mtime gate correctly decides nothing has happened and
            # this tests the tick doing nothing.
            _torn(write_fort(tmp_path, "Beta", 2, deaths=2))
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                app._live_tick()
                await settle(app, pilot)
                switched = app.source["label"]
                return switched, [str(w.message) for w in caught]

    switched, caught = asyncio.run(drive())
    assert switched.startswith("Beta"), (
        f"the fixture never switched forts (still on {switched!r})")
    assert not caught, f"the switch warned into the TUI: {caught}"


def test_the_batch_path_still_warns(tmp_path):
    """The discrimination test, and the reason suppression is scoped to the
    call site rather than filtered globally: a torn line in `--text` is a
    real thing the reader should be told about, because for them there is no
    next refresh coming.
    """
    path = write_fort(tmp_path, "Torn", 1, deaths=3)
    _torn(path)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with live.quiet_torn_lines(False):
            load_fort([path])

    assert caught, "the fixture is not actually torn, so the test above proves nothing"
