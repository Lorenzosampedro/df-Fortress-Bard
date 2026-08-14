"""The crests, and the two ways an ASCII drawing fails silently.

Both failures this pins are invisible to a human reading the source and
obvious only in a terminal, which is the worst combination — the drawing
looks right in the editor and falls apart on screen:

  * a glyph that is East-Asian Wide renders two columns wide, shifting
    every row below it by one and leaving the heading in a ragged column;
  * a row longer than CREST_WIDTH pushes its own heading line right while
    the other four stay put.

A third, which shipped broken and was caught by a human reading the screen:
a heading longer than the pane gets wrapped by *Textual*, which starts the
continuation at column 0 — where rows 4 and 5 of the drawing are. The
session's dates printed straight through the middle of the scroll. Every
unit test here passed while that was happening, because the collision does
not exist until the text is laid out at a width. `test_layout.py` pins it
where it lives, against the composited screen.

The last test is not about drawing at all. It pins that the scroll stays
OUT of `curate.render`, because that output is what the player copies, what
`--text` prints, and what the bard prompt feeds to an LLM.
"""

import unicodedata

from bard import crests, curate, fort_state


def _display_width(text):
    """Columns `text` occupies in a monospace terminal."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1
               for c in text)


def test_every_crest_row_is_one_column_per_character():
    for name, rows in crests.CRESTS.items():
        for row in rows:
            assert _display_width(row) == len(row), (
                f"{name!r} row {row!r} has a glyph that is not one column "
                "wide; it will shift every row under it"
            )


def test_no_crest_row_exceeds_the_reserved_width():
    for name, rows in crests.CRESTS.items():
        widest = max(len(row) for row in rows)
        assert widest <= crests.CREST_WIDTH, (
            f"{name!r} is {widest} columns wide, over the "
            f"{crests.CREST_WIDTH} reserved; its heading will not line up "
            "with the other crests'"
        )


def test_every_crest_sets_its_heading_in_the_same_column():
    """Switching sub-tabs must not slide the title sideways."""
    columns = set()
    for name in crests.CRESTS:
        composed = crests.beside(name, ["TITLE", "RULE", "THIRD"])
        for row in composed:
            if "TITLE" in row:
                columns.add(row.index("TITLE"))
    assert columns == {crests.CREST_WIDTH + crests.GUTTER}


def test_three_lines_of_heading_sit_against_five_of_drawing():
    """Centred, so the drawing frames the heading rather than hanging off it."""
    composed = crests.beside("fort", ["one", "two", "three"])
    assert len(composed) == 5
    assert "one" in composed[1] and "three" in composed[3]
    # The first and last rows are drawing only, and carry no trailing space
    # into a file the player saves.
    assert composed[0] == composed[0].rstrip()
    assert not composed[4].endswith(" ")


def test_an_unknown_crest_costs_the_picture_not_the_heading():
    lines = ["State of the fort", "═" * 17]
    assert crests.beside("no-such-crest", lines) == lines
    assert crests.beside(None, lines) == lines


def test_each_sub_tab_gets_its_own_drawing():
    """Four identical pictures would read as a page that failed to change."""
    pages = [
        fort_state.render_overview_page({}, "Fort"),
        fort_state.render_depths_page({}, "Fort"),
        fort_state.render_cemetery_page({}, "Fort"),
        fort_state.render_museum_page({}, "Fort"),
    ]
    # The whole drawing, not its first row: the fort's peak and the
    # museum's gem both open with the same "/\", and comparing one line
    # would call two different crests identical.
    drawings = [
        tuple(row[:crests.CREST_WIDTH].rstrip() for row in page.split("\n")[:5])
        for page in pages
    ]
    assert len(set(drawings)) == 4, f"sub-tabs share a crest: {drawings}"
    for page, name in zip(pages, ("fort", "depths", "cemetery", "museum")):
        assert page.startswith(crests.CRESTS[name][0])


def test_the_heading_still_names_the_fort_beside_the_drawing():
    page = fort_state.render_cemetery_page({}, "Dangledmines")
    assert "State of the fort — Dangledmines" in page
    assert "Fort-wide, every session in this log." in page


def test_no_crest_leaks_into_the_text_the_player_copies():
    """`curate.render` feeds the clipboard, `--text`, and the LLM prompt.

    A scroll in there is five rows of box-drawing noise at the top of an
    LLM's context, and it would break the committed snapshot besides. The
    liner-notes crest is composed in app.py at display time instead.
    """
    entry = curate.Entry(absolute_tick=1, year=250, season="spring",
                         text="A thing.", kind="note")
    body = curate.render([entry], "The Bard sings of Session 1")
    for rows in crests.CRESTS.values():
        for row in rows:
            assert row.strip() not in body
