"""Nemesis: who has killed the fort's own, and whether the fort got them back.

The words are shared with the Codex. `render` is a pure function of what was
found and where the reader is, and `NemesisPanel` turns keys into that.

WHO killed whom comes from `analysis.nemesis`; nothing here works it out.
"""

from rich.style import Style
from rich.text import Text
from textual.message import Message
from textual.widget import Widget

from analysis.beasts import own_name
from analysis.chronicle import SEASONS, TICKS_PER_DAY
from bard import phrasing
from bard.bestiary import short_name
from bard.chronicle import BAR, DEATH, DIM, INK, LIT, clip, kin, plain_name, wrap

MIN_WIDTH, MIN_HEIGHT = 40, 10
WIDEST_BAR = 40

KEYS = "↑ ↓ choose · enter victims · t chronicle · g notes · m map"
KEYS_OPEN = "enter close · ↑ ↓ scroll · t chronicle · g notes · m map"
KEY_BEAST = " · b bestiary"


# -- the words ---------------------------------------------------------

def _plural(found, race):
    return found["plurals"].get(race) or phrasing.pluralize(race)


def headline(found):
    """"82 dwarves lost. Of 42 known killers, 39 are since dead."""
    if not found:
        return "Nobody of the fort's own has died in this log."
    said = f"{kin(found, found['lost'])} lost."
    killers = sum(row["killers"] for row in found["races"])
    dead = sum(row["dead"] for row in found["races"])
    if not killers:
        return said + " The log names no killer for any of them."
    if killers == 1:
        return said + (" The one known killer is since dead." if dead else
                       " The one known killer was not seen to die.")
    if dead == killers:
        return said + f" All {killers} known killers are since dead."
    if not dead:
        return said + f" None of the {killers} known killers was seen to die."
    return said + (f" Of {killers} known killers, {dead} "
                   f"{'is' if dead == 1 else 'are'} since dead.")


def label(found, row):
    """"olm men", "a forgotten beast", "Thomo Hateevils the Murky, Forgotten Beast"."""
    race = row["race"]
    if row["key"].startswith("unit"):
        if own_name(row["name"]):
            return f"{short_name(row['name'])}, {row['name'].rsplit(', ', 1)[1]}"
        # Nothing else tells two nameless goblins apart.
        return f"{_one(race)}, {when(found, row['worst_q'])}"
    if race is None:
        return "no killer recorded"
    if race == "unknown":
        return "kind not recorded"
    return _one(race) if row["killers"] == 1 else _plural(found, race)


def _one(race):
    return f"{phrasing.article(race)} {race}" if race and race != "unknown" else "a nameless killer"


def fate(row):
    """What became of it. Never "alive": the log can only fail to see a death."""
    if row["race"] is None and not row["key"].startswith("unit"):
        return ""
    if not row["key"].startswith("unit"):
        killers, dead = row["killers"], row["dead"]
        if not killers:
            return ""
        if killers == 1:
            return "1 killer, " + ("since dead" if dead else "not seen to die")
        return f"{killers} killers, " + (
            "none seen to die" if not dead else
            "all since dead" if dead == killers else f"{dead} since dead")
    if row["died"] is None:
        return "not seen to die"
    by = row["slain_by"]
    ended = f"slain by {phrasing.article(by)} {by}" if by else "died"
    days = (row["died"] - row["last_kill"]) / TICKS_PER_DAY
    if days < 0:
        # The wounded can outlive whoever wounded them.
        return f"{ended} before its last victim did"
    if days < 1:
        return f"{ended} within a day"
    return f"{ended} {phrasing.days(round(days))} after its last kill"


def when(found, q):
    return f"{SEASONS[q % 4]} {found['first_year'] + q // 4}"


def victims(found, row):
    """[[season, [who, ...]]], in the order they died."""
    seasons = {}
    for death in row["fallen"]:
        said = plain_name(death["name"])
        if row["key"].startswith("race"):
            if row["killers"] > 1 and own_name(death["killer"]):
                said += f", by {short_name(death['killer'])}"
        elif row["key"] == "none" and phrasing.readable_cause(death["cause"]):
            said += f", {phrasing.readable_cause(death['cause'])}"
        seasons.setdefault(when(found, death["q"]), []).append(said)
    return [[season, who] for season, who in seasons.items()]


def others(found):
    """The killers with no line, so that leaving them out is not a secret."""
    n = found["others"]
    if not n:
        return ""
    return (f"{n} more, with no name of "
            f"{'its' if n == 1 else 'their'} own, killed one or two"
            f"{'' if n == 1 else ' each'}.")


def beast_of(row, bestiary):
    """This killer's place in the Bestiary's list, or None."""
    if row["unit_id"] is None or not bestiary:
        return None
    return next((i for i, beast in enumerate(bestiary["beasts"])
                 if beast["unit_id"] == row["unit_id"]
                 and beast["race_name"] == row["race"]), None)


# -- the drawing -------------------------------------------------------

class View:
    """Where the reader is. The row is kept by key, so a refresh keeps it."""

    def __init__(self):
        self.key = None
        self.open = False
        self.scroll = 0


def rows_of(found):
    return found["races"] + found["killers"]


def selected(found, view):
    rows = rows_of(found)
    return next((row for row in rows if row["key"] == view.key), rows[0])


def render(found, view, width, height, beast=None):
    """The races as bars, then the killers by name, in a window that follows."""
    here = selected(found, view)
    out = Text(no_wrap=True)
    out.append("  Nemesis\n", Style(color=LIT, bold=True))
    out.append(clip(f"  {headline(found)}", width) + "\n\n", DIM)

    names = {row["key"]: label(found, row) for row in rows_of(found)}
    most = max(row["kills"] for row in found["races"])
    digits = max(3, len(str(most)))
    race_names = min(28, max(len(names[row["key"]]) for row in found["races"]))
    fates = max(len(fate(row)) for row in found["races"])
    bar = max(5, min(WIDEST_BAR, width - race_names - digits - fates - 9))
    one_names = min(max(20, width - digits - 46),
                    max((len(names[row["key"]]) for row in found["killers"]), default=0))

    lines = []  # (row or None, [(text, colour), ...])
    for row in found["races"]:
        blocks = "█" * max(1, round(row["kills"] / most * bar))
        colour = BAR if row["race"] else DIM
        lines.append((row, [
            (f"{clip(names[row['key']], race_names):<{race_names}}  ", INK),
            (f"{row['kills']:>{digits}}  ", DEATH),
            (f"{blocks:<{bar}}  ", colour), (fate(row), DIM)]))
    if found["killers"]:
        lines.append((None, []))
    for row in found["killers"]:
        lines.append((row, [
            (f"{clip(names[row['key']], one_names):<{one_names}}  ", INK),
            (f"{row['kills']:>{digits}}  ", DEATH), (fate(row), DIM)]))
    if others(found):
        lines += [(None, []), (None, [(others(found), DIM)])]

    room = max(1, height - 5)
    at = next(i for i, (row, _parts) in enumerate(lines) if row is here)
    first = max(0, min(at - room // 2, len(lines) - room))
    for row, parts in lines[first:first + room]:
        left = width - 2
        out.append("▸ " if row is here else "  ", LIT)
        for text, colour in parts:
            text = clip(text, left) if left > 0 else ""
            left -= len(text)
            out.append(text, LIT if row is here and colour != DEATH else colour)
        out.append("\n")
    more = len(lines) - first - room
    out.append(clip(f"  ▼ {more} more" if more > 0 else "", width) + "\n", DIM)
    out.append(clip("  " + KEYS + (KEY_BEAST if beast is not None else ""), width), DIM)
    return out


def render_killer(found, row, view, width, height, beast=None):
    """One row, opened: everybody it killed."""
    kills = f"{kin(found, row['kills'])} {'lost' if row['key'] == 'none' else 'killed'}"
    lines = [(f"  {label(found, row)}", LIT),
             (f"  {kills}" + (f". {phrasing.sentence(fate(row))}" if fate(row) else "."), DIM)]
    for season, who in victims(found, row):
        lines += [("", DIM), (f"  {season}", BAR)]
        for name in who:
            lines += [(("    " if i == 0 else "      ") + part, INK)
                      for i, part in enumerate(wrap(name, width - 8))]
    room = max(1, height - 2)
    view.scroll = max(0, min(view.scroll, len(lines) - room))
    out = Text(no_wrap=True)
    for text, colour in lines[view.scroll:view.scroll + room]:
        out.append(clip(text, width) + "\n", colour)
    out.append("\n")
    out.append(clip("  " + KEYS_OPEN + (KEY_BEAST if beast is not None else ""), width), DIM)
    return out


class NemesisPanel(Widget, can_focus=True):
    """The killers, walked with the arrow keys."""

    BINDINGS = [(key, action, "") for key, action in (
        ("up", "move(-1)"), ("down", "move(1)"),
        ("pageup", "move(-10)"), ("pagedown", "move(10)"),
        ("home", "move(-100000)"), ("end", "move(100000)"),
        ("enter", "toggle"), ("escape", "close"),
        ("t", "go('chronicle')"), ("g", "go('notes')"),
        ("m", "go('map')"), ("b", "go('bestiary')"),
    )]

    DEFAULT_CSS = """
    NemesisPanel { width: 1fr; height: 1fr; padding: 0 1; }
    """

    class Go(Message):
        """The reader asked to see this killer's work somewhere else."""

        def __init__(self, where, row, name, beast):
            super().__init__()
            self.where, self.row, self.name, self.beast = where, row, name, beast

    WAITING = "The fort's dead are still being counted…"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.found, self.bestiary = None, None
        self.fort_name, self.waiting = "", self.WAITING
        self.view = View()

    def show_nemesis(self, found, bestiary, name):
        """Draw `found`. The place survives a refresh but not a new fort."""
        if name != self.fort_name:
            self.view = View()
        self.found, self.bestiary, self.fort_name = found, bestiary, name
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
            return Text("Nemesis needs a larger window.")
        row = selected(self.found, self.view)
        beast = beast_of(row, self.bestiary)
        if self.view.open:
            return render_killer(self.found, row, self.view, width, height, beast)
        return render(self.found, self.view, width, height, beast)

    # -- keys ------------------------------------------------------

    def action_move(self, by):
        if self.found is None:
            return
        if self.view.open:
            self.view.scroll = max(0, self.view.scroll + by)
        else:
            rows = rows_of(self.found)
            here = rows.index(selected(self.found, self.view)) + by
            self.view.key = rows[max(0, min(len(rows) - 1, here))]["key"]
        self.refresh()

    def action_toggle(self):
        if self.found is not None:
            self.view.open, self.view.scroll = not self.view.open, 0
            self.refresh()

    def action_close(self):
        self.view.open = False
        self.refresh()

    def action_go(self, where):
        if self.found is None:
            return
        row = selected(self.found, self.view)
        beast = beast_of(row, self.bestiary)
        if where == "bestiary" and beast is None:
            return
        self.post_message(self.Go(where, row, label(self.found, row), beast))
