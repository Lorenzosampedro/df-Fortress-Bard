"""The Chronicle: the fort's population, season by season, and its crises.

Two halves. The words (`headline`, `crisis_name`, `crisis_page`, ...) are
shared with the Codex, so the two cannot tell different stories. `render` is a
pure function of the chronicle and where the reader is in it, and
`ChroniclePanel` is the widget that turns keys into changes to that.

WHAT happened comes from `analysis.chronicle`; nothing here works it out.
"""

import re

from rich.style import Style
from rich.text import Text
from textual.message import Message
from textual.widget import Widget

from analysis.beasts import own_name
from analysis.ingest import TICKS_PER_YEAR
from bard import phrasing
from bard.bestiary import short_name

INK, DIM, LINE = "#d8c9a3", "#8a7a5a", "#5a4a33"
BAR, CARRIED, DEATH, LIT = "#c98500", "#6b4a12", "#d95926", "#f2e6c4"

EIGHTHS = " ▁▂▃▄▅▆▇█"
GUTTER = 11          # the column of row names
TEXT_ROWS = 10       # every row of the chart that is words, not bar
MOST_ROWS = 12       # taller than this and the bars stop being a shape
MIN_WIDTH, MIN_HEIGHT = 40, TEXT_ROWS + 3

KEYS = "← → move · [ ] crises · enter open · g notes · m map · y years"
KEYS_OPEN = "enter close · [ ] crises · ↑ ↓ scroll · g notes · m map"


# -- the words ---------------------------------------------------------

def badge(number):
    """①, while Unicode has a narrow one to give."""
    return chr(0x245F + number) if number <= 20 else f"#{number}"


def kin(chronicle, number):
    """"1 dwarf", "82 dwarves", or "of its people" for a mixed fort."""
    if chronicle["mixed"]:
        return "1 citizen" if number == 1 else f"{number} citizens"
    race = chronicle["race"]
    return f"{number} " + (race if number == 1 else
                           chronicle["plural"] or phrasing.pluralize(race))


def _plural(chronicle, race):
    return chronicle["plurals"].get(race) or phrasing.pluralize(race)


def headline(chronicle):
    """82 dwarves lost, 72 of them in 4 crises. The worst, the olm men in
    autumn 113, took 40 of 59 in 3 months."""
    if not chronicle["lost"]:
        return "Nobody of the fort's own has died in this log."
    said = f"{kin(chronicle, chronicle['lost'])} lost"
    crises = chronicle["crises"]
    if crises:
        inside = sum(crisis["lost"] for crisis in crises)
        share = "all" if inside == chronicle["lost"] else inside
        said += (f", {share} of them in "
                 + ("1 crisis" if len(crises) == 1 else f"{len(crises)} crises"))
    said += "."
    if len(crises) > 1:
        # The worst one, as a share of the heads there were: "took 40 of 59"
        # is the scale of it, which "40 died" alone does not give.
        worst = max(crises, key=lambda c: (c["lost"], -c["q"]))
        took = (f"{worst['lost']} of {worst['before']}" if worst["before"]
                else f"{worst['lost']}")
        said += (f" The worst, {crisis_name(chronicle, worst)} in "
                 f"{when(chronicle, worst['q'])}, took {took} in "
                 f"{phrasing.days(worst['days'])}.")
    return said


def crisis_name(chronicle, crisis):
    """Who or what did at least half of it; failing that, only how many died."""
    half = crisis["lost"] / 2
    killers = crisis["killers"]
    if killers and killers[0]["kills"] >= half and own_name(killers[0]["name"]):
        return short_name(killers[0]["name"])
    race = next(((race, n) for race, n in crisis["races"] if race), None)
    if race and race[1] >= half:
        known = [k for k in killers if k["race"] == race[0]]
        if len(known) == 1:
            return f"{phrasing.article(race[0])} {race[0]}"
        if race[0] == chronicle["race"]:
            return f"{_plural(chronicle, race[0])} killing their own"
        return f"the {_plural(chronicle, race[0])}"
    cause = next(((c, n) for c, n in crisis["causes"]
                  if phrasing.readable_cause(c)), None)
    if cause and cause[1] >= half:
        return f"deaths by {phrasing.readable_cause(cause[0])}"
    return f"{crisis['lost']} deaths close together"


def when(chronicle, q):
    season = chronicle["seasons"][q - chronicle["seasons"][0]["q"]]
    return f"{season['season']} {season['year']}"


def crisis_span(chronicle, crisis):
    first, last = when(chronicle, crisis["q"]), when(chronicle, crisis["last_q"])
    span = first if first == last else f"{first} to {last}"
    return f"{span}, {crisis['days']} day{'' if crisis['days'] == 1 else 's'}"


def _tally(chronicle, crisis):
    """"36 dwarves before, 17 after. 20 died."""
    died = f"{crisis['lost']} died."
    before, after = crisis["before"], crisis["after"]
    if before is None and after is None:
        return f"{died} Nobody counted heads close enough to say out of how many."
    if before is None:
        return f"{died} {kin(chronicle, after)} left after."
    if after is None:
        return f"{kin(chronicle, before)} before. {died} Nobody counted heads after."
    return f"{kin(chronicle, before)} before, {after} after. {died}"


def plain_name(name):
    """"Monom Eralmomuz, Cook" from DF's full name for a unit."""
    own = own_name(name)
    if not own:
        return name
    # DF quotes a nickname standing in for a first name: 'Tustongbane' Vathez.
    plain = re.sub(r"^[`'](.+?)'(?= |$)", r"\1", own.split(' "')[0])
    return f"{plain}, {name.rsplit(', ', 1)[1].removeprefix('Ghostly ')}"


def _called(text):
    return short_name(text) if own_name(text) else f"the {text}"


def _link_words(link):
    """One link of the chain as a sentence."""
    kind, text, count = link["kind"], link["text"], link["count"]
    if kind == "first":
        return f"{plain_name(text)}, is the first to die"
    if kind == "last":
        return f"{plain_name(text)}, is the last to die"
    if kind == "toll":
        return f"{_called(text)} has killed {count}"
    if kind == "slain":
        by = link.get("by")
        return f"{_called(text)} " + (
            f"is slain by {phrasing.article(by)} {by}" if by else "dies")
    if kind == "tantrums":
        return (text if count == 1 else
                f"the first of {count} tantrums in the season that followed")
    if kind == "breaking":
        return (text if count == 1 else
                f"the first of {count} reports of somebody breaking under it")
    if kind == "note":
        return f"you noted: “{text}”"
    if kind == "invasion" and not text:
        size = link.get("size")
        return ("a siege begins" if link.get("siege") else "invaders arrive") + (
            f", {int(size)} strong" if size and size == size else "")
    # DF's own sentence; the body it goes on to describe is the Bestiary's.
    said = text.split("!")[0] + "!" if "!" in text else text or kind.replace("_", " ")
    return said + (f" ({count} times)" if count > 1 else "")


def crisis_page(chronicle, crisis):
    """One crisis in words: {name, span, tally, chain, around}.

    `chain` is [[day, sentence]]; `around` the crises either side of it.
    """
    crises, index = chronicle["crises"], crisis["number"] - 1
    around = []
    for label, at in (("Before it", index - 1), ("After it", index + 1)):
        if 0 <= at < len(crises):
            other = crises[at]
            gap = (crisis["start"] - other["end"] if at < index
                   else other["start"] - crisis["end"]) // 1200
            around.append(
                f"{label}, by {phrasing.days(gap)}: crisis {other['number']}, "
                f"{crisis_name(chronicle, other)}, {other['lost']} dead.")
    facts, killers = [], crisis["killers"]
    if len(killers) > 1 and killers[0]["kills"] * 2 < crisis["lost"]:
        said = f"{len(killers)} different killers had a hand in it"
        if killers[0]["kills"] > 1 and own_name(killers[0]["name"]):
            said += (f". The worst, {short_name(killers[0]['name'])}, "
                     f"killed {killers[0]['kills']}")
        facts.append(said + ".")
    broken = crisis["broken"]
    if broken:
        facts.append(f"{broken} of the {crisis['lost']} had been reported breaking "
                     "under stress in the year before they died.")
    return {"name": crisis_name(chronicle, crisis),
            "span": crisis_span(chronicle, crisis),
            "tally": _tally(chronicle, crisis),
            "chain": [[link["day"], _link_words(link)] for link in crisis["chain"]],
            "facts": facts, "around": around}


def season_words(chronicle, season, span=None):
    """What one column of the chart says, as a sentence."""
    place = span or f"{season['season']} {season['year']}"
    died = (f"{kin(chronicle, season['lost'])} lost" if season["lost"]
            else "nobody lost")
    heads = season["population"]
    if heads is None:
        return f"{place}: {died}. Nobody counted heads."
    if not season["read"]:
        return f"{place}: {died}. Last counted, {heads} lived here."
    return (f"{place}: {died}, {heads} "
            f"{'left' if season['lost'] else 'living here'} at the end of it.")


# -- the drawing -------------------------------------------------------

class View:
    """Where the reader is: a season, and whether a crisis is open."""

    def __init__(self):
        self.q = None          # the selected season
        self.open = None       # the number of the crisis being read, or None
        self.crisis = None     # the crisis last stepped to
        self.by_year = False
        self.scroll = 0
        self.marked = None     # {key, name, kills, seasons} of one killer


def columns(chronicle, by_year):
    """The seasons, or the years they add up to, one dict per column."""
    if not by_year:
        return [{**season, "last_q": season["q"]} for season in chronicle["seasons"]]
    years = {}
    for season in chronicle["seasons"]:
        column = years.setdefault(season["year"], {**season, "lost": 0, "read": False})
        column.update(last_q=season["q"], lost=column["lost"] + season["lost"],
                      population=season["population"],
                      read=column["read"] or season["read"])
    return list(years.values())


def scale(highest, rows):
    """(people per row, rows used): the finest round step that still fits."""
    step = next(s * 10 ** e for e in range(9) for s in (1, 2, 5)
                if s * 10 ** e * rows >= highest)
    return step, max(1, -(-highest // step))


def crises_at(chronicle, column):
    return [c for c in chronicle["crises"]
            if column["q"] <= c["worst_q"] <= column["last_q"]]


def clip(line, width):
    return line if len(line) <= width else line[:width - 1] + "…"


def render(chronicle, view, width, height, name=""):
    """The chart, at most `height` rows of `width` columns."""
    cols = columns(chronicle, view.by_year)
    cell = max(3, *(len(str(c["lost"])) + 1 for c in cols))
    if view.by_year:
        cell = max(cell, *(len(str(c["year"])) + 1 for c in cols))
    here = next((i for i, c in enumerate(cols) if c["q"] <= view.q <= c["last_q"]), 0)
    # Five spare: a year runs three past its column, then the arrow.
    room = max(1, (width - GUTTER - 5) // cell)
    # The window follows the reader, and never shows an empty edge.
    first = max(0, min(here - room // 2, len(cols) - room))
    shown = cols[first:first + room]

    out = Text(no_wrap=True)
    text_rows = TEXT_ROWS + (2 if view.marked else 0)

    def row(label, cells, colour, styles=None):
        out.append(f"  {label:<{GUTTER - 2}}", DIM)
        for i, text in enumerate(cells):
            style = (styles or {}).get(i) or Style(color=colour)
            out.append(f"{text:>{cell}}", style)
        out.append("\n")

    out.append(clip(f"  The Chronicle of {name}" if name else "  The Chronicle", width)
               + "\n", Style(color=LIT, bold=True))
    out.append(clip(f"  {headline(chronicle)}", width) + "\n\n", DIM)

    heads = [c["population"] for c in cols if c["population"]]
    if heads:
        step, rows = scale(max(heads), max(1, min(MOST_ROWS, height - text_rows)))
        for level in range(rows - 1, -1, -1):
            cells, styles = [], {}
            for i, column in enumerate(shown):
                part = (column["population"] or 0) / step - level
                block = EIGHTHS[max(0, min(8, int(part * 8 + .5)))]
                cells.append(block)
                at = first + i == here
                styles[i] = Style(color=(LIT if at else BAR) if column["read"] else CARRIED)
            row(f"{(level + 1) * step:>7,}", cells, BAR, styles)
    else:
        out.append("  Nobody counted heads in this log.\n", DIM)

    before, after = first > 0, first + len(shown) < len(cols)
    marks = [" "] * (cell * len(shown) + 4)
    for i, column in enumerate(shown):
        if i == 0 or column["q"] % 4 == 0 or view.by_year:
            label, at = str(column["year"]), i * cell + cell - 1
            if all(mark == " " for mark in marks[max(0, at - 1):at + len(label)]):
                marks[at:at + len(label)] = label
    out.append(clip(f"  {'◄ more' if before else '':<{GUTTER - 2}}"
                     + "".join(marks).rstrip() + (" ►" if after else ""), width), DIM)
    out.append("\n")
    row("lost", [c["lost"] or "·" for c in shown], DEATH,
        {i: Style(color=LINE) for i, c in enumerate(shown) if not c["lost"]})
    if view.marked:
        theirs = [sum(n for q, n in view.marked["seasons"].items()
                      if c["q"] <= q <= c["last_q"]) for c in shown]
        row("of those", [n or "·" for n in theirs], LIT,
            {i: Style(color=LINE) for i, n in enumerate(theirs) if not n})
    named = []
    for column in shown:
        here_too = crises_at(chronicle, column)
        # Past ⑳ a bare number, which a column always has room for.
        marks = [badge(c["number"]).lstrip("#") for c in here_too]
        text = "".join(marks) if all(len(mark) == 1 for mark in marks) else marks[0]
        named.append(text if len(text) < cell else marks[0])
    row("crises", named, LIT)
    row("", ["▲" if first + i == here else "" for i in range(len(shown))], LIT)

    column = cols[here]
    out.append(clip("  " + season_words(
        chronicle, column, f"year {column['year']}" if view.by_year else None),
        width) + "\n", INK)
    crisis = selected_crisis(chronicle, view)
    if crisis:
        out.append(clip(f"  {badge(crisis['number'])} "
                         f"{crisis_name(chronicle, crisis)}, {crisis['lost']} dead. "
                         "Enter opens it.", width), LIT)
    if view.marked:
        out.append("\n" + clip(
            f"  Of those: {view.marked['name']}, {view.marked['kills']} in all. "
            "Esc clears it.", width), INK)
    out.append("\n" + clip("  " + KEYS, width), DIM)
    return out


def render_crisis(chronicle, crisis, view, width, height):
    """One crisis, opened."""
    page = crisis_page(chronicle, crisis)
    lines = [(f"  {badge(crisis['number'])} {page['name']}", LIT),
             (f"  {page['span']}", DIM), ("", DIM), (f"  {page['tally']}", INK), ("", DIM)]
    for day, said in page["chain"]:
        for i, part in enumerate(wrap(said, width - 14)):
            lines.append((f"  day {day:>4}   {part}" if i == 0 else " " * 13 + part, INK))
    for said in page["facts"] + page["around"]:
        lines.append(("", DIM))
        lines += [("  " + part, DIM) for part in wrap(said, width - 4)]
    room = max(1, height - 2)
    view.scroll = max(0, min(view.scroll, len(lines) - room))
    out = Text(no_wrap=True)
    for text, colour in lines[view.scroll:view.scroll + room]:
        out.append(text + "\n", colour)
    out.append("\n")
    out.append(clip("  " + KEYS_OPEN, width), DIM)
    return out


def wrap(text, width):
    lines = [""]
    for word in text.split():
        if lines[-1] and len(lines[-1]) + 1 + len(word) > max(12, width):
            lines.append(word)
        else:
            lines[-1] = f"{lines[-1]} {word}".strip()
    return lines


def selected_crisis(chronicle, view):
    """The crisis the reader is on, or None."""
    column = next((c for c in columns(chronicle, view.by_year)
                   if c["q"] <= view.q <= c["last_q"]), None)
    here = crises_at(chronicle, column) if column else []
    # A crisis long enough to span seasons is on all of them.
    here = here or [c for c in chronicle["crises"] if c["q"] <= view.q <= c["last_q"]]
    return next((c for c in here if c["number"] == view.crisis), here[0] if here else None)


class ChroniclePanel(Widget, can_focus=True):
    """The Chronicle, walked with the arrow keys."""

    # No descriptions, so the footer stays the app's; the panel prints its own.
    BINDINGS = [(key, action, "") for key, action in (
        ("left", "step(-1)"), ("right", "step(1)"),
        ("home", "edge(0)"), ("end", "edge(-1)"),
        ("left_square_bracket", "crisis(-1)"),
        ("right_square_bracket", "crisis(1)"),
        ("enter", "toggle"), ("escape", "close"), ("y", "years"),
        ("up", "scroll_by(-1)"), ("down", "scroll_by(1)"),
        ("g", "go('notes')"), ("m", "go('map')"),
    )]

    DEFAULT_CSS = """
    ChroniclePanel { width: 1fr; height: 1fr; padding: 0 1; }
    """

    class Go(Message):
        """The reader asked to see the selected moment somewhere else."""

        def __init__(self, where, first_q, last_q, start, end):
            super().__init__()
            self.where, self.first_q, self.last_q = where, first_q, last_q
            self.start, self.end = start, end

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.chronicle = None
        self.fort_name = ""
        self.waiting = "The fort's years are still being counted…"
        self.view = View()

    def show_chronicle(self, chronicle, name):
        """Draw `chronicle`. The place survives a refresh but not a new fort."""
        if name != self.fort_name:
            self.view = View()
        self.chronicle, self.fort_name = chronicle, name
        self.waiting = "This log holds no events."
        if chronicle and self.view.q is None:
            # Open on the worst of it, or on now for a fort that had none.
            worst = max(chronicle["crises"], key=lambda c: c["lost"], default=None)
            self.view.q = worst["worst_q"] if worst else chronicle["seasons"][-1]["q"]
        if chronicle and self.view.open and self.view.open > len(chronicle["crises"]):
            self.view.open = None
        self.refresh()

    def mark(self, row, name, follow=True):
        """Show one killer's kills under the fort's losses, or with None, stop.

        `follow` goes to the worst of them, which a live refresh must not do.
        """
        self.view.marked = row and {"key": row["key"], "name": name,
                                    "kills": row["kills"], "seasons": row["seasons"]}
        if row and follow:
            self.view.q, self.view.crisis, self.view.open = row["worst_q"], None, None
        self.refresh()

    def clear(self):
        self.chronicle = None
        self.waiting = "The fort's years are still being counted…"
        self.refresh()

    def render(self):
        width, height = self.size.width, self.size.height
        if self.chronicle is None:
            return Text(self.waiting)
        if self.view.open:
            return render_crisis(self.chronicle,
                                 self.chronicle["crises"][self.view.open - 1],
                                 self.view, width, height)
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            return Text("The Chronicle needs a larger window.")
        return render(self.chronicle, self.view, width, height,
                      self.fort_name.split(" — ")[0])

    # -- keys ------------------------------------------------------

    def _on(self):
        return self.chronicle is not None

    def action_step(self, by):
        if not self._on() or self.view.open:
            return
        cols = columns(self.chronicle, self.view.by_year)
        here = next(i for i, c in enumerate(cols)
                    if c["q"] <= self.view.q <= c["last_q"])
        self.view.q = cols[max(0, min(len(cols) - 1, here + by))]["q"]
        self.view.crisis = None
        self.refresh()

    def action_edge(self, index):
        if self._on() and not self.view.open:
            self.view.q = self.chronicle["seasons"][index]["q"]
            self.view.crisis = None
            self.refresh()

    def action_crisis(self, by):
        """The next crisis along, from wherever the reader is."""
        if not self._on() or not self.chronicle["crises"]:
            return
        crises, now = self.chronicle["crises"], selected_crisis(self.chronicle, self.view)
        if now:
            found = crises[max(0, min(len(crises) - 1, now["number"] - 1 + by))]
        else:
            ahead = [c for c in crises if (c["worst_q"] > self.view.q) == (by > 0)]
            found = (ahead or crises)[0 if by > 0 else -1]
        self.view.q, self.view.crisis = found["worst_q"], found["number"]
        self.view.scroll = 0
        if self.view.open:
            self.view.open = found["number"]
        self.refresh()

    def action_toggle(self):
        if not self._on():
            return
        crisis = selected_crisis(self.chronicle, self.view)
        self.view.open = None if self.view.open or not crisis else crisis["number"]
        self.view.scroll = 0
        self.refresh()

    def action_close(self):
        if self.view.open:
            self.view.open = None
        else:
            self.view.marked = None
        self.refresh()

    def action_years(self):
        self.view.by_year = not self.view.by_year
        self.refresh()

    def action_scroll_by(self, by):
        if self.view.open:
            self.view.scroll = max(0, self.view.scroll + by)
            self.refresh()

    def action_go(self, where):
        if not self._on():
            return
        quarter, zero = TICKS_PER_YEAR // 4, self.chronicle["first_year"] * TICKS_PER_YEAR
        crisis = selected_crisis(self.chronicle, self.view)
        if crisis:
            self.post_message(self.Go(where, crisis["q"], crisis["last_q"],
                                      crisis["start"], crisis["end"]))
            return
        column = next(c for c in columns(self.chronicle, self.view.by_year)
                      if c["q"] <= self.view.q <= c["last_q"])
        self.post_message(self.Go(
            where, column["q"], column["last_q"], zero + column["q"] * quarter,
            zero + (column["last_q"] + 1) * quarter - 1))
