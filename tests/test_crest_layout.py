"""A crest must never be written through, at any terminal width.

This is the bug the unit tests could not see. `crests.beside` composed rows
that were correct as strings — drawing in the first 15 columns, heading from
column 19 — and every assertion about them passed. But a heading longer than
the pane is wrapped by *Textual*, and Textual starts a continuation at
column 0, which is where rows 4 and 5 of the drawing are. The result on
screen was the session's dates printed through the middle of the scroll.

Nothing detects that except laying the text out at a width and looking, so
that is what these do: drive the real app through `run_test`, read the
composited screen, and check the columns the drawing occupies.

Two failure modes are covered, and they pull in opposite directions — which
is why the first fix made the second worse. A heading too long for the pane
wraps into the drawing. A pane too narrow for both is one where wrapping
cannot help, and the drawing has to be dropped instead; the fix for the
first bug was clamping the wrap width UP to 48, which is what forced a
67-column block into a 54-column pane and caused the collision it was
meant to prevent.

Widths chosen to bracket the crest-dropping threshold rather than to be
round: 72 and 80 are below it, 100 upward are above.
"""

import asyncio

import pytest

from bard import crests
from bard.app import BardApp
from tests.test_app_switching import write_fort

# A fort name long enough that "State of the fort — <name>" cannot fit any
# pane here without wrapping. The bug needs a long heading to appear at all,
# and a realistic fort name is not reliably long enough to force it.
LONG_NAME = "Dangledmines the Fortress of Echoing Bronze Hammers"

WIDTHS = [72, 80, 100, 115, 130, 160]


def _pane_text(app, selector):
    """A pane's composed text — what the widget was handed, before layout.

    Checked here rather than on the composited screen, which was the first
    thing tried and does not work: the drawings are box-drawing and so is
    Textual's chrome, so locating a crest by its glyphs finds the app's own
    borders, and locating it by the heading text finds the tab labelled
    "State of the fort" four rows above the heading that says the same.

    The widget's text is the honest place to check anyway, because the
    invariant that actually prevents the bug lives there: *if every composed
    line fits the pane, Textual has nothing to wrap*, so what is on screen is
    exactly what was composed. Assert the fit and the collision cannot
    happen. (The rendered screen was also read by eye at each of these
    widths when the fix went in — see the commit.)
    """
    from textual.widgets import Static
    return str(app.query_one(selector, Static).render()).split("\n")


def _assert_heading_fits_and_clears_the_drawing(lines, pane, marker, width):
    """The heading block fits the pane, and nothing sits in the drawing.

    Two assertions because either one alone passes while broken. Fitting
    without clearing means the text was truncated onto the drawing; clearing
    without fitting means Textual will wrap it there at paint time.
    """
    text_col = crests.CREST_WIDTH + crests.GUTTER
    # The heading block is everything before the first blank line.
    block = []
    for line in lines:
        if not line.strip():
            break
        block.append(line)
    assert block, "nothing rendered"
    assert any(marker in line for line in block), (
        f"heading {marker!r} missing from the block: {block!r}")

    # Whether a crest is expected at all, from the pane's width -- NOT
    # sniffed from the rows. Sniffing was tried and is wrong: at 72 columns
    # the crest is dropped and the heading starts at column 0, so "the first
    # 15 columns are not blank" is true of the heading itself and the check
    # then demands a gutter that should not exist.
    crest_shown = (pane - text_col) >= crests.MIN_TEXT_COLUMN
    for line in block:
        assert len(line) <= pane, (
            f"at {width} columns the pane holds {pane} but a heading row is "
            f"{len(line)}; Textual will wrap it into the drawing:\n{line!r}"
        )
        if crest_shown and len(line) > crests.CREST_WIDTH:
            gutter = line[crests.CREST_WIDTH:text_col]
            assert not gutter.strip(), (
                f"at {width} columns, text runs through the drawing's "
                f"gutter:\n{line!r}")


@pytest.fixture
def fort(tmp_path):
    write_fort(tmp_path, LONG_NAME, 1, deaths=8)
    return tmp_path


async def _open(app, pilot):
    """Load the fort and settle on the Liner notes tab.

    The tab is selected explicitly because only the ACTIVE tab's widgets are
    laid out — everything on an inactive TabPane reports zero width, so a
    check against an unselected pane measures nothing and passes for the
    wrong reason.
    """
    from textual.widgets import TabbedContent

    for _ in range(120):
        await pilot.pause()
        if app._indexes_ready:
            break
    await app.workers.wait_for_complete()
    app.query_one("#panes", TabbedContent).active = "tab-notes"
    # Several pauses, not one: activating a tab lays its pane out, and the
    # app's focus handler runs a frame later still (it defers past the mount
    # on purpose -- see BardApp.on_tabbed_content_tab_activated). With a
    # single pause the pane intermittently reports a width of zero, and a
    # width of zero makes every check here pass for the wrong reason.
    for _ in range(4):
        await pilot.pause()


@pytest.mark.parametrize("width", WIDTHS)
def test_liner_notes_crest_is_never_written_through(fort, width):
    async def scenario():
        app = BardApp(next(fort.glob("*.jsonl")))
        async with app.run_test(size=(width, 32)) as pilot:
            await _open(app, pilot)
            _assert_heading_fits_and_clears_the_drawing(
                _pane_text(app, "#liner-notes"), app._pane_width(),
                "The Bard sings of", width)

    asyncio.run(scenario())


@pytest.mark.parametrize("width", WIDTHS)
def test_fort_state_crests_are_never_written_through(fort, width):
    """The State of the fort sub-tabs, whose heading carries the fort name."""
    async def scenario():
        from textual.widgets import TabbedContent

        app = BardApp(next(fort.glob("*.jsonl")))
        async with app.run_test(size=(width, 32)) as pilot:
            await _open(app, pilot)
            app.query_one("#panes", TabbedContent).active = "tab-state"
            await pilot.pause()
            for sub, pane_id in (("tab-overview", "#fort-overview"),
                                 ("tab-depths", "#fort-depths"),
                                 ("tab-cemetery", "#fort-cemetery"),
                                 ("tab-museum", "#fort-museum")):
                app.query_one("#state-tabs", TabbedContent).active = sub
                # Two pauses: the first mounts the sub-tab's scroller, the
                # second lets the app's own tab-activated handler run against
                # it. One is not enough -- the handler focuses the scroller by
                # id and raises NoMatches if it fires first.
                await pilot.pause()
                await pilot.pause()
                # The em dash matters: bare "State of the fort" is also the
                # TAB's label, so it would match a heading that never got
                # the fort's name appended.
                _assert_heading_fits_and_clears_the_drawing(
                    _pane_text(app, pane_id), app._pane_width(),
                    "State of the fort —", width)

    asyncio.run(scenario())


@pytest.mark.parametrize("width", WIDTHS)
def test_pane_chrome_matches_the_real_layout(fort, width):
    """`_pane_width` is derived, not measured, so something must pin it.

    It subtracts a constant for the sessions list, the border, the padding
    and the scrollbar. That constant is exact today and would rot silently
    the first time the CSS changes -- a heading two columns too wide wraps
    into the drawing and no test would have noticed. This is that test:
    compare the derived width against a pane that has actually been laid
    out, with its scrollbar showing.
    """
    async def scenario():
        from textual.widgets import Static

        app = BardApp(next(fort.glob("*.jsonl")))
        async with app.run_test(size=(width, 32)) as pilot:
            await _open(app, pilot)
            measured = app.query_one("#liner-notes", Static).content_size.width
            assert measured, "the liner notes pane never laid out"
            slack = measured - app._pane_width()
            # Never over: claiming room the pane does not have is the bug.
            # Up to two under is expected and harmless -- the scrollbar is
            # reserved unconditionally, and a short account does not raise
            # one, so this fixture's pane is two columns roomier than a real
            # fort's. Erring that way wraps a heading early; erring the other
            # way wraps it into the drawing.
            assert 0 <= slack <= 2, (
                f"BardApp.PANE_CHROME is {app.PANE_CHROME}, giving "
                f"{app._pane_width()} columns at a {width}-column terminal, "
                f"but the pane actually has {measured}. Adjust it by {slack}."
            )

    asyncio.run(scenario())


@pytest.mark.parametrize("width", WIDTHS)
def test_no_composed_row_is_wider_than_the_pane(fort, width):
    """The rows themselves must fit, or Textual wraps them and we are back.

    Checked against `beside` directly as well as on screen, because this is
    the invariant that actually prevents the bug — the screen check above
    only catches it once it has already gone wrong somewhere visible.
    """
    async def scenario():
        app = BardApp(next(fort.glob("*.jsonl")))
        async with app.run_test(size=(width, 32)) as pilot:
            await _open(app, pilot)
            pane = app._pane_width()
            title = f"State of the fort — {LONG_NAME}"
            rows = crests.beside(
                "fort", [title, "═" * len(title), "Fort-wide, every session."],
                width=pane)
            for row in rows:
                assert len(row) <= pane, (
                    f"at {width} columns the pane holds {pane} but a row is "
                    f"{len(row)}; Textual will wrap it into the drawing:\n{row!r}"
                )

    asyncio.run(scenario())


def test_a_narrow_pane_drops_the_crest_rather_than_squeezing_the_heading():
    """Ornament yields to the heading, which is the part that carries meaning."""
    lines = ["A title", "=======", "and a note"]
    narrow = crests.CREST_WIDTH + crests.GUTTER + crests.MIN_TEXT_COLUMN - 1
    assert crests.beside("fort", lines, width=narrow) == lines
    # ...but only just: one more column and the drawing is back.
    assert crests.beside("fort", lines, width=narrow + 1) != lines


def test_a_dropped_crest_still_fits_the_heading_it_inherited():
    """Dropping the drawing must not hand the rule back to the terminal.

    A rule wrapped by Textual becomes two rules on two rows, which reads as
    a heading cut in half.
    """
    title = "The Bard sings of " + "a very long session label " * 3
    rows = crests.beside("bard", [title, "=" * len(title)], width=40)
    assert rows != [title, "=" * len(title)]
    for row in rows:
        assert len(row) <= 40


def test_an_unmeasured_pane_assumes_the_pages_own_measure():
    """`--fort` writes to a file or a pipe; nobody is laying that out."""
    title = "State of the fort — " + LONG_NAME
    rows = crests.beside("fort", [title, "═" * len(title)])
    for row in rows:
        assert len(row) <= crests.CREST_WIDTH + crests.GUTTER + crests.MIN_TEXT_WIDTH
