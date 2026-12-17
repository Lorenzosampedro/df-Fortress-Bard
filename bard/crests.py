"""Crests — the small ASCII emblems each view opens with.

One drawing per view, set to the LEFT of that view's heading rather than
above it. Beside, not above, is the whole reason these are affordable: a
banner across the page costs seven rows plus the heading on every one of
five views, and the State of the fort's sub-tabs would have spent a third
of a terminal on the same picture four times over. Set beside the heading
the emblem costs five rows TOTAL, heading included, and reads as a
bookplate — which is what it is.

The drawings are fixed. They say nothing about the fort, on purpose. Every
other number this program prints is earned from a sweep and dated to it
(see fort_state._section_heading), and a drawing that varied with the data
would be read the same way — a shaft drawn three levels down would become a
claim about the fort's depth that nothing measured. Ornament that is
obviously ornament makes no claim and cannot go stale. The Depths section
already draws the real elevations, a few rows below, where the numbers are.

Every glyph here is drawn from the set the rest of the program already
prints — box drawing, ░▒▓█, ≈, ASCII slashes — so a terminal that renders
the cemetery's ⚰ or the mood bars renders these too. Nothing here is
East-Asian wide; that matters more than it sounds, because one ambiguous
glyph shifts every row below it by a column and the drawing falls apart.
`tests/test_crests.py` pins both the widths and the alignment.
"""

import textwrap

# Five rows each, and no row wider than CREST_WIDTH. The blank leading row
# on most of them is deliberate: it lets the heading sit on rows 1-3, which
# centres three lines of text against five of drawing.
CRESTS = {
    # The fortress: a peak, the gate cut into its face, the mountain's
    # stone shading out to either side.
    "fort": [
        "       /\\",
        "    __/  \\__",
        "   /▓▓╔══╗▓▓\\",
        "  /▓▓▓║╬╬║▓▓▓\\",
        " /▓░░░╨──╨░░░▓\\",
    ],
    # The Depths: a shaft leaving the surface, stepping sideways once, and
    # ending at the magma sea. The one drawing that reads top to bottom,
    # because the section under it does too.
    "depths": [
        " ═════╤════════",
        " ▓▓░░░│░░░░▓▓▓▓",
        " ▓▓▓▓░└──┬░░░░▓",
        " ░░▓▓▓▓▓▓│▓▓░░▓",
        " ▓≈≈≈≈≈≈≈┴≈≈≈▓▓",
    ],
    # The Cemetery: three slabs standing in the ground, the tallest
    # engraved. The engraving is two rules rather than letters — at this
    # size a legible word would be a specific epitaph, and the section
    # below quotes the real ones.
    "cemetery": [
        "     ╔════╗",
        "   ╔═╣ ── ╠═╗",
        "   ║ ║ ── ║ ║",
        "   ║ ║    ║ ║",
        " ▓▓▓▓▓▓▓▓▓▓▓▓▓▓",
    ],
    # The Bestiary: a horned skull.
    "bestiary": [
        "  |\\         /|",
        "  \\ \\╔═════╗/ /",
        "   \\_╣▓▓ ▓▓╠_/",
        "     ╚╗ ─ ╔╝",
        "      ╚╩╩╩╝",
    ],
    # The Museum: a cut gem on a plinth. A gem rather than a crown or a
    # weapon because it is the one artifact shape that is unmistakable in
    # nine glyphs.
    "museum": [
        "       /\\",
        "      /░░\\",
        "      \\██/",
        "    ════════",
        " ▓▓▓▓▓▓▓▓▓▓▓▓▓▓",
    ],
    # The liner notes: a scroll, both ends curled, ragged lines of writing
    # on it. This was a lyre first and the lyre was unreadable — double-line
    # arms against single-line strings gave joins that do not connect, so
    # the whole thing collapsed into a box with a lump under it. Two lessons
    # kept here because they are general: at five rows an object is
    # recognised by its SILHOUETTE, not its detail (the curled ends are what
    # make this a scroll rather than a bordered box), and one drawing should
    # use one weight of box-drawing line throughout. The ragged line lengths
    # are what make it read as writing instead of as a grid.
    "bard": [
        "   ╭─────────╮",
        "  ╭╯ ─────── ╰╮",
        "  │  ──────   │",
        "  ╰╮ ─────   ╭╯",
        "   ╰─────────╯",
    ],
}

# The column the heading starts in: the widest crest, plus a gutter. Fixed
# rather than measured per crest so all five views set their text in the
# same column -- switching sub-tabs should not slide the title sideways.
CREST_WIDTH = 15
GUTTER = 4

# The heading column to assume when the caller cannot measure its pane:
# 19 + 48 = 67, exactly the width of the section rules fort_state draws.
# Matching it on purpose -- it is the measure the rest of the page is
# written to, and it is what `--fort` should use, since that output goes to
# a file or a pipe and nobody is laying it out.
MIN_TEXT_WIDTH = 48

# Below this many columns for the heading, the crest is DROPPED rather than
# drawn. Nineteen columns of drawing against eleven of text does not
# degrade, it just breaks the heading into slivers -- and the heading is the
# part that carries meaning. Ornament yields to it, not the other way round.
MIN_TEXT_COLUMN = 24


def _fit(line, avail):
    """`line` broken to fit `avail` columns, as one or more lines.

    A rule (`═══…`) is SHORTENED rather than wrapped: wrapping one produces
    two rules on two rows, which reads as a heading that has been cut in
    half. Everything else wraps on spaces, and falls back to breaking mid
    word for the fort whose name has no spaces in it.
    """
    if len(line) <= avail:
        return [line]
    if line.strip() and len(set(line.strip())) == 1:
        return [line[:avail]]
    return textwrap.wrap(line, avail) or [line[:avail]]


def crest(name):
    """The named crest's rows, or None. Unknown names are not an error.

    Not raising is deliberate: a crest is decoration, and a view that asked
    for one that does not exist should lose its picture, not its heading.
    """
    rows = CRESTS.get(name)
    return list(rows) if rows else None


def beside(name, lines, width=None):
    """`lines` set to the right of the named crest, vertically centred.

    Returns the composed rows. An unknown or missing crest returns `lines`
    untouched, so a caller can pass a name through from configuration
    without guarding it.

    `width` is the total columns available, and wrapping to it is not a nicety
    -- it is the whole reason this function owns the wrapping instead of
    leaving it to the terminal. A heading longer than the pane gets wrapped by
    Textual, and Textual starts the continuation at **column 0**, which is
    where rows 4 and 5 of the drawing are. The result is the session's dates
    printed through the middle of the scroll. Wrapping here instead puts every
    continuation in the heading's own column, so the block degrades by getting
    taller rather than by being overwritten.

    Callers that cannot measure their pane may omit `width` and get
    MIN_TEXT_WIDTH, the measure the rest of the page is written to.

    A measured `width` is used as given and never widened to that default --
    widening it was the original bug: a 54-column pane got a 67-column block
    because 48 was being treated as a floor rather than as a fallback, so
    the wrapping meant to prevent the collision caused it. Too narrow to
    hold both, and the drawing is dropped; see MIN_TEXT_COLUMN.

    Centring is by whole rows, and the heading is usually shorter than the
    crest (three lines against five), which puts it on rows 1-3. A heading
    TALLER than the crest -- which is what wrapping produces -- is handled
    the other way round: the extra rows keep the same left margin rather
    than jumping back to column 0, because a title whose second half is not
    under its first half reads as two headings.
    """
    rows = crest(name)
    lines = list(lines)
    if not rows:
        return lines

    avail = MIN_TEXT_WIDTH if not width else width - (CREST_WIDTH + GUTTER)
    if avail < MIN_TEXT_COLUMN:
        # Too narrow for both. The heading still gets fitted, to the full
        # width it has now inherited -- dropping the crest must not also
        # hand the rule back to the terminal, which breaks it across two
        # rows and prints a heading that looks cut in half.
        return [fitted for line in lines for fitted in _fit(line, width)]
    lines = [fitted for line in lines for fitted in _fit(line, avail)]

    top = max(0, (len(rows) - len(lines)) // 2)
    height = max(len(rows), top + len(lines))

    out = []
    for i in range(height):
        art = rows[i] if i < len(rows) else ""
        text = lines[i - top] if 0 <= i - top < len(lines) else ""
        # Rstripped: an art-only row must not carry 19 columns of trailing
        # space into a file the player saves or pastes.
        out.append((art.ljust(CREST_WIDTH + GUTTER) + text).rstrip())
    return out
