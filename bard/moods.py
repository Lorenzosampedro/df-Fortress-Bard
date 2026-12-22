"""Moods: who is getting better, and who is breaking.

The words are shared with the Engraving. `render` is a pure function of what
was found and where the reader is, and `MoodsPanel` turns keys into that.

HOW everybody is comes from `analysis.moods`; nothing here works it out. It
never says why a mood changed: what the log holds of a dwarf is listed beside
the line, dated, and the reader may think what they like.
"""

import collections

from rich.style import Style
from rich.text import Text
from textual.message import Message
from textual.widget import Widget

from analysis.seasons import quarter
from bard import notes, phrasing
from bard.charts import day_words, evenly
from bard.chronicle import BAR, DEATH, DIM, INK, LINE, LIT, clip, kin, wrap

MIN_WIDTH, MIN_HEIGHT = 40, 16
KEYS = "↑ ↓ choose · enter their line · g notes"
KEYS_OPEN = "↑ ↓ choose · enter close · g notes"

BETTER, WORSE = "better", "worse"
GREEN = "#7a9a4a"

# Readings a line keeps, at one a day. No surface has room for more.
MOST_READINGS = 400




# -- the words ---------------------------------------------------------

def span(found):
    """"winter 118 to spring 119, 93 readings"."""
    first, last = (notes.dated(quarter(found[end])) for end in ("first", "last"))
    return (first if first == last else f"{first} to {last}") + (
        f", {len(found['days'])} readings")


def headline(found):
    """"The totals barely move. Underneath them, 15 dwarves changed mood: ..."""
    if not found:
        return ("Moods need a week of the fort's daily count, "
                "and this log does not hold one.")
    up = sum(d["now"] > d["then"] for d in found["dwarves"])
    down = sum(d["now"] < d["then"] for d in found["dwarves"])
    if not up + down:
        return "Nobody's mood is different from what it was."
    said = f"{kin(found, up + down)} changed mood"
    said += (f": {up} for the better, {down} for the worse." if up and down else
             f", {'all ' if up + down > 1 else ''}for the {BETTER if up else WORSE}.")
    # How many would have to move for the first count to become the last.
    moved = sum(abs(row["now"] - row["then"]) for row in found["levels"]) / 2
    if up and down and moved * 10 <= sum(row["then"] for row in found["levels"]):
        return "The totals barely move. Underneath them, " + said
    return said


def label(dwarf):
    """"Asën Lorbamunâl, planter"."""
    if not dwarf["name"]:
        return "somebody the log never named"
    role = notes.post(dwarf["name"])
    return notes.reader_name(dwarf["name"]) + (f", {role}" if role else "")


def _name(found, level):
    return found["levels"][len(found["levels"]) - 1 - level]["name"]


def change(found, dwarf):
    """"Displeased to Pleased", or "Miserable, as before"."""
    then, now = _name(found, dwarf["then"]), _name(found, dwarf["now"])
    return f"{now}, as before" if then == now else f"{then} to {now}"


def verdict(dwarf):
    return (BETTER if dwarf["now"] > dwarf["then"] else
            WORSE if dwarf["now"] < dwarf["then"] else "")


def rows_of(found):
    """Everybody: the furthest moved first, then the rest from the worst up."""
    return sorted(found["dwarves"], key=lambda d: (
        -abs(d["now"] - d["then"]), -(d["now"] - d["then"]), d["now"], label(d),
        d["unit_id"]))


_ONCE = {"tantrum": "threw a tantrum", "depression": "slipped into depression",
         "oblivious": "stumbled around obliviously"}


def held(dwarf):
    """[(when, what)], oldest first: what the log holds of them. A thing that
    kept happening is one line, dated from its first time to its last."""
    lines, again = [], collections.defaultdict(list)
    for beat in dwarf["beats"]:
        if beat["kind"] in _ONCE:
            again[beat["kind"]].append(beat["tick"])
        else:
            said = (notes.took(beat["how"]) if beat["kind"] == "mood" else
                    notes.made(beat) if beat["kind"] == "made" else
                    "was found dead" if beat["kind"] == "found" else
                    f"threw a tantrum, possessed by the ghost of {beat['ghost']}")
            lines.append((beat["tick"], notes.dated(quarter(beat["tick"])), said))
    for kind, ticks in again.items():
        first, last = (notes.dated(quarter(tick)) for tick in (ticks[0], ticks[-1]))
        lines.append((ticks[0], first if first == last else f"{first} to {last}",
                      _ONCE[kind] + ("" if len(ticks) == 1 else " twice"
                                     if len(ticks) == 2 else f" {len(ticks)} times")))
    for other in dwarf["lost"]:
        said = (f"their {other['tie']} {notes.titled(other['name'])} "
                f"{'was killed' if other['killed'] else 'died'}")
        # A death the log came to late has a year and no day.
        late = other["buried"] is not None
        when = other["buried"] * 336 * 1200 if late else other["died"]
        lines.append((when, str(other["buried"]) if late
                      else notes.dated(quarter(when)), said))
    return [(when, said) for _tick, when, said in sorted(lines)]


def once(found):
    """Those with no line, so that leaving them out is not a secret."""
    n = found["once"]
    return (f"{n} more {'was' if n == 1 else 'were'} counted at one end only."
            if n else "")


# -- the drawing -------------------------------------------------------

class View:
    """Where the reader is. The dwarf is kept by id, so a refresh keeps it."""

    def __init__(self):
        self.key = None
        self.open = False


def selected(found, view):
    rows = rows_of(found)
    return next((row for row in rows if row["unit_id"] == view.key),
                rows[0] if rows else None)


_DOTS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))


def _plot(found, here, width, rows_each):
    """The seven moods as bands, everybody a faint line and `here` a bright
    one: [[(text, colour)]], one row of text each, best mood first."""
    levels = len(found["levels"])
    high, first = levels * rows_each * 4, found["first"]
    over = max(1, found["last"] - first)
    cells = {}

    def dot(x, y, ours):
        at = y // 4, x // 2
        bits, was = cells.get(at, (0, False))
        # A cell has one colour, so the bright line, drawn last, clears the
        # faint dots out of its way.
        if ours and not was:
            bits = 0
        cells[at] = bits | _DOTS[y % 4][x % 2], ours

    for dwarf in [d for d in found["dwarves"] if d is not here] + [here]:
        last = None
        for tick, stood in zip(found["days"], dwarf["line"]):
            if stood is None:
                last = None
                continue
            x = round((tick - first) / over * (width * 2 - 1))
            y = min(high - 1, int((levels - stood) * rows_each * 4))
            if last is None:
                dot(x, y, dwarf is here)
            else:
                steps = max(abs(x - last[0]), abs(y - last[1]), 1)
                for n in range(1, steps + 1):
                    dot(last[0] + (x - last[0]) * n // steps,
                        last[1] + (y - last[1]) * n // steps, dwarf is here)
            last = x, y
    out = []
    for row in range(levels * rows_each):
        line = []
        for column in range(width):
            bits, ours = cells.get((row, column), (0, False))
            line.append((chr(0x2800 + bits) if bits else " ", LIT if ours else LINE))
        out.append(line)
    return out


def _name_width(found, width):
    return min(max(20, width - 38),
               max((len(label(d)) for d in found["dwarves"]), default=0))


def _row(found, dwarf, names):
    said = verdict(dwarf)
    return [(f"{clip(label(dwarf), names):<{names}}  ", INK),
            (f"{change(found, dwarf):<24} ", INK if said else DIM),
            (said, GREEN if said == BETTER else DEATH)]


def _put(out, parts, width, lit=False):
    left = width - 2
    out.append("▸ " if lit else "  ", LIT)
    for text, colour in parts:
        text = clip(text, left) if left > 0 else ""
        left -= len(text)
        out.append(text, LIT if lit and colour in (INK, DIM) else colour)
    out.append("\n")


def _head(out, width, *lines):
    out.append(clip(f"  {lines[0]}", width) + "\n", Style(color=LIT, bold=True))
    for line in lines[1:]:
        out.append(clip(f"  {line}", width) + "\n", DIM)


def render(found, view, width, height):
    """How many are in each mood, then and now, and everybody by name."""
    here = selected(found, view)
    out = Text(no_wrap=True)
    _head(out, width, "Moods", span(found))
    said = wrap(headline(found), width - 4)
    # A short window gives up its blank lines before it gives up a name.
    gap = "\n" if height >= 20 else ""
    _put(out, [(f"{'':<12}{'then':>5}{'now':>6}", DIM)], width)
    for row in found["levels"]:
        _put(out, [(f"{row['name']:<12}{row['then']:>5}{row['now']:>6}",
                    INK if row["then"] or row["now"] else DIM)], width)
    out.append(gap)
    for line in said:
        out.append(f"  {line}\n", BAR)
    out.append(gap)

    names = _name_width(found, width)
    lines = [(dwarf, _row(found, dwarf, names)) for dwarf in rows_of(found)]
    split = sum(bool(verdict(dwarf)) for dwarf, _parts in lines)
    if 0 < split < len(lines):
        lines.insert(split, (None, []))
    if once(found):
        lines += [(None, []), (None, [(once(found), DIM)])]
    room = max(1, height - 12 - 2 * len(gap) - len(said))
    at = next((i for i, (row, _parts) in enumerate(lines)
               if here is not None and row is here), 0)
    first = max(0, min(at - room // 2, len(lines) - room))
    for row, parts in lines[first:first + room]:
        _put(out, parts, width, here is not None and row is here)
    more = len(lines) - first - room
    out.append(clip(f"  ▼ {more} more" if more > 0 else "", width) + "\n", DIM)
    out.append(clip("  " + KEYS, width), DIM)
    return out


def render_dwarf(found, dwarf, width, height):
    """One dwarf's line among everybody's, and what the log holds of them."""
    out = Text(no_wrap=True)
    said = verdict(dwarf)
    _head(out, width, label(dwarf),
          change(found, dwarf) + (f", {said}" if said else "") + f". {phrasing.sentence(span(found))}")
    out.append("\n")
    levels, gutter = found["levels"], 12
    rows_each = 2 if height >= 24 else 1
    wide = width - gutter - 3
    for n, line in enumerate(_plot(found, dwarf, wide, rows_each)):
        name = levels[n // rows_each]["name"] if n % rows_each == 0 else ""
        out.append(f"  {name:<{gutter - 2}} ",
                   LIT if name == _name(found, dwarf["now"]) else DIM)
        for text, colour in line:
            out.append(text, colour)
        out.append("\n")
    left, right = day_words(found["first"]), day_words(found["last"], found["first"])
    out.append(clip(" " * (gutter + 1) + left
                    + right.rjust(max(len(right) + 1, wide - len(left))), width) + "\n\n", DIM)

    lines = []
    for when, what in held(dwarf):
        first, *rest = wrap(what, max(10, width - 30))
        lines += [[(f"{when:<24}  ", DIM), (first, INK)]] + [
            [(" " * 26 + part, INK)] for part in rest]
    if not lines:
        lines = [[("The log holds no death, tantrum or strange mood of theirs.", DIM)]]
    room = max(1, height - 6 - len(levels) * rows_each)
    if len(lines) > room:
        lines = lines[:room - 1] + [[(f"▼ {len(lines) - room + 1} more", DIM)]]
    for parts in lines:
        _put(out, parts, width)
    out.append("\n" * (room - len(lines)))
    out.append(clip("  " + KEYS_OPEN, width), DIM)
    return out


class MoodsPanel(Widget, can_focus=True):
    """Everybody, walked with the arrow keys."""

    BINDINGS = [(key, action, "") for key, action in (
        ("up", "move(-1)"), ("down", "move(1)"),
        ("pageup", "move(-10)"), ("pagedown", "move(10)"),
        ("home", "move(-100000)"), ("end", "move(100000)"),
        ("enter", "toggle"), ("escape", "close"), ("g", "go"),
    )]

    DEFAULT_CSS = """
    MoodsPanel { width: 1fr; height: 1fr; padding: 0 1; }
    """

    class Go(Message):
        """The reader asked for the notes of the season the last count is in."""

        def __init__(self, tick):
            super().__init__()
            self.tick = tick

    WAITING = "The fort's moods are still being read…"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.found, self.fort_name, self.waiting = None, "", self.WAITING
        self.view = View()

    def show_moods(self, found, name):
        """Draw `found`. The place survives a refresh but not a new fort."""
        if name != self.fort_name:
            self.view = View()
        self.found, self.fort_name = found, name
        self.waiting = headline(None)
        self.refresh()

    def clear(self):
        self.found, self.waiting = None, self.WAITING
        self.refresh()

    def render(self):
        width, height = self.size.width, self.size.height
        if self.found is None:
            return Text(self.waiting)
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            return Text("Moods needs a larger window.")
        here = selected(self.found, self.view)
        if self.view.open and here is not None:
            return render_dwarf(self.found, here, width, height)
        return render(self.found, self.view, width, height)

    # -- keys ------------------------------------------------------

    def action_move(self, by):
        rows = rows_of(self.found) if self.found else []
        if rows:
            here = rows.index(selected(self.found, self.view)) + by
            self.view.key = rows[max(0, min(len(rows) - 1, here))]["unit_id"]
            self.refresh()

    def action_toggle(self):
        self.view.open = not self.view.open
        self.refresh()

    def action_close(self):
        self.view.open = False
        self.refresh()

    def action_go(self):
        if self.found is not None:
            self.post_message(self.Go(self.found["last"]))


# -- the Engraving -----------------------------------------------------

def page(found):
    """The same, as plain values for the web page."""
    if not found:
        return None
    at = evenly(list(range(len(found["days"]))), MOST_READINGS)
    over = found["last"] - found["first"]
    return {
        "says": headline(found), "span": span(found), "once": once(found),
        "levels": found["levels"],
        "ends": [day_words(found["first"]), day_words(found["last"], found["first"])],
        "x": [round((found["days"][n] - found["first"]) / over, 4) for n in at],
        "rows": [{"name": label(dwarf), "who": notes.reader_name(dwarf["name"])
                  if dwarf["name"] else None, "change": change(found, dwarf),
                  "verdict": verdict(dwarf), "held": held(dwarf),
                  "y": [None if dwarf["line"][n] is None else round(dwarf["line"][n], 2)
                        for n in at]} for dwarf in rows_of(found)]}
