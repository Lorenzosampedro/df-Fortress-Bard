"""The sitting's tally line, and the tab-focus crash.

Two unrelated defects, both found by reading real output rather than by a
failing test, and both of the kind this repo keeps catching late: one prints
something slightly wrong on every screen, the other kills the app on a click
nobody made in the right order.

`1 artifacts` was the first. The nouns in the header were hardcoded plural,
so every count of exactly one disagreed with itself. Nothing raised, the
number was right, and the suite was green.

The second is `_focus_pane`. Activating a tab mounts its content, and the
TabActivated handler could run before that mount finished -- so focusing the
new pane's scroller raised NoMatches out of an event handler, which takes the
whole app down rather than being caught anywhere.
"""

import asyncio

import pytest
from textual.widgets import Static, TabbedContent

from bard import crests, curate
from bard.app import BardApp
from tests.test_app_switching import write_fort


@pytest.fixture
def fort(tmp_path):
    write_fort(tmp_path, "Tallyfort", 1, deaths=3)
    return next(tmp_path.glob("*.jsonl"))


# -- the tally line --------------------------------------------------


def test_a_count_of_one_takes_a_singular_noun():
    line = curate.tally({"events": 1, "deaths": 1, "arrivals": 1, "artifacts": 1,
                   "combat_reports": 1})
    assert line == ("1 event  ·  1 death  ·  1 arrival  ·  1 artifact  ·  "
                    "1 combat report")


def test_other_counts_take_a_plural_noun():
    line = curate.tally({"events": 0, "deaths": 2, "arrivals": 0, "artifacts": 12,
                   "combat_reports": 585})
    assert line == ("0 events  ·  2 deaths  ·  0 arrivals  ·  12 artifacts  "
                    "·  585 combat reports")


def test_zeroes_are_kept_but_zero_notes_are_not():
    """A zero count is a fact; a zero notes count reads as a nag to write some."""
    assert "0 deaths" in curate.tally({})
    assert "note" not in curate.tally({})
    assert "1 note" in curate.tally({"notes": 1})
    assert "3 notes" in curate.tally({"notes": 3})


def test_a_missing_field_counts_as_none_rather_than_raising():
    """`summarize` is free to stop emitting a key; the header must survive it."""
    assert curate.tally({"deaths": 4}) == (
        "0 events  ·  4 deaths  ·  0 arrivals  ·  0 artifacts  ·  "
        "0 combat reports")


def test_the_tally_reaches_the_screen(fort):
    """Wired up, not just correct in isolation.

    Compared against `_tally`'s own output for the session rather than
    scanned for "1 artifacts". Scanning was the first version and it passed
    against the unfixed code, because this fixture happens to hold no count
    of exactly one -- a test that only fails for some fixtures is not
    testing the thing it names.
    """
    async def scenario():
        app = BardApp(fort)
        async with app.run_test(size=(130, 32)) as pilot:
            for _ in range(120):
                await pilot.pause()
                if app._indexes_ready:
                    break
            await app.workers.wait_for_complete()
            app.query_one("#panes", TabbedContent).active = "tab-notes"
            await pilot.press("d")  # the tally heads the full log
            await pilot.pause()
            shown = str(app.query_one("#liner-notes", Static).render())
            expected = curate.tally(curate.summarize(app.pages[-1]["events"]))
            # Read out of the heading COLUMN, with the drawing's 19 columns
            # stripped off and whitespace collapsed. A plain substring match
            # fails for the right reason: the tally is long enough that the
            # crest wraps it across two rows, so on screen it is split by the
            # scroll's own glyphs.
            block = []
            for line in shown.split("\n"):
                if not line.strip():
                    break
                block.append(line[crests.CREST_WIDTH + crests.GUTTER:])
            heading = " ".join(" ".join(block).split())
            assert " ".join(expected.split()) in heading, (
                f"expected tally {expected!r} not in heading {heading!r}")

    asyncio.run(scenario())


# -- the focus crash -------------------------------------------------


def test_switching_every_tab_and_sub_tab_never_raises(fort):
    """The crash was a timing one, so this switches without pausing between.

    Pausing after each switch is what hides it -- the mount completes and the
    handler finds its scroller. Real users produce the unpaused ordering by
    clicking faster than the app mounts, which is not a hard thing to do.
    """
    async def scenario():
        app = BardApp(fort)
        async with app.run_test(size=(130, 32)) as pilot:
            for _ in range(120):
                await pilot.pause()
                if app._indexes_ready:
                    break
            await app.workers.wait_for_complete()

            panes = app.query_one("#panes", TabbedContent)
            for tab in ("tab-data", "tab-state", "tab-notes", "tab-state"):
                panes.active = tab
            await pilot.pause()

            state = app.query_one("#state-tabs", TabbedContent)
            for sub in ("tab-depths", "tab-museum", "tab-cemetery",
                        "tab-overview", "tab-depths"):
                state.active = sub
            await pilot.pause()
            await pilot.pause()

    asyncio.run(scenario())


def test_focusing_a_pane_whose_scroller_is_gone_is_survivable(fort):
    """The guard itself, with the scroller actually removed.

    An earlier version just called `_focus_pane` for a tab that had not been
    opened, and passed against the unfixed code -- composing the app mounts
    every scroller whether its tab is active or not, so there was nothing
    missing to trip over. Removing one is what reproduces the state the
    handler hit during mounting.
    """
    async def scenario():
        app = BardApp(fort)
        async with app.run_test(size=(130, 32)) as pilot:
            await pilot.pause()
            await app.query_one("#museum-scroll").remove()
            await pilot.pause()
            app._focus_pane("tab-museum")
            app._focus_pane("no-such-pane")

    asyncio.run(scenario())


def test_a_pending_focus_never_drags_you_back_to_the_tab_you_left(fort):
    """The regression the deferred focus introduced, and the reason for the guard.

    Focusing a widget inside an INACTIVE TabPane makes Textual activate that
    tab. So a focus queued for the fort overview and delivered after you had
    already switched to the liner notes put the overview back on screen --
    the tab click looked like it had been ignored. Worse than the crash the
    deferral was added to fix, and just as silent.

    Switching without a pause in between is what queues the stale call.
    """
    async def scenario():
        app = BardApp(fort)
        async with app.run_test(size=(130, 32)) as pilot:
            for _ in range(120):
                await pilot.pause()
                if app._indexes_ready:
                    break
            await app.workers.wait_for_complete()

            panes = app.query_one("#panes", TabbedContent)
            panes.active = "tab-state"
            panes.active = "tab-notes"
            for _ in range(6):
                await pilot.pause()

            assert panes.active == "tab-notes", (
                f"a pending focus pulled the view back to {panes.active!r}")
            assert app.query_one("#liner-notes", Static).content_size.width, (
                "the liner notes pane is not laid out, so it is not showing")

    asyncio.run(scenario())


def test_the_arrow_keys_still_reach_the_pane_that_was_opened(fort):
    """Deferring the focus must not mean losing it.

    The cheap fix for the crash was to swallow NoMatches, which would have
    left the arrow keys driving the session list -- the exact bug the focus
    handler exists to fix. Deferring past the mount is what keeps both.

    The wait for `#state-tabs` to report an active tab is a real precondition
    and not padding. It used to be standing in for a second, unrelated bug:
    the app's own `_focus_pane` focusing Overview's scroller could make a
    stale `TabPane.Focused` echo arrive after a later, explicit sub-tab
    selection and silently revert it, tab and focus together (see GOTCHAS,
    fixed 2026-09-24 via `SettledTabbedContent`). That raced this test's own
    subject at about one run in seven-to-fifteen depending on what else was
    deferred. The wait stays -- it is still the correct precondition for the
    crash this test actually covers -- but it is no longer also load-bearing
    against the tab-revert bug.
    """
    async def scenario():
        app = BardApp(fort)
        async with app.run_test(size=(130, 32)) as pilot:
            for _ in range(120):
                await pilot.pause()
                if app._indexes_ready:
                    break
            await app.workers.wait_for_complete()

            app.query_one("#panes", TabbedContent).active = "tab-state"
            # Wait for the DEFAULT activation to have fully landed, focus and
            # all -- not merely for `.active` to read as set, which it does
            # while that activation's message is still in flight. Waiting on
            # the weaker condition still lost one run in ten.
            for _ in range(40):
                await pilot.pause()
                if app.focused is not None and app.focused.id == "overview-scroll":
                    break
            else:
                raise AssertionError("the fort's sub-tabs never settled")

            app.query_one("#state-tabs", TabbedContent).active = "tab-cemetery"
            await pilot.pause()
            await pilot.pause()
            assert app.focused is not None, "nothing has focus"
            assert app.focused.id == "cemetery-scroll", (
                f"arrow keys went to {app.focused.id!r}, not the cemetery")

    asyncio.run(scenario())
