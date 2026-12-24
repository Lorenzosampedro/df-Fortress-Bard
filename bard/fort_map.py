"""The Map: the fort in three dimensions, drawn in braille.

A braille cell is 2x4 dots, so a 120x36 terminal is a 240x144 canvas. Marks
that must stay tellable apart without colour (deaths, beasts, graves) are
characters of their own on top of it.

`render_map` is a pure function of the places and the view; `FortMap` is the
widget that owns the view and turns keys into changes to it. Everything about
WHERE comes from `analysis.places`, and this module never guesses at it.
"""

import math

from rich.style import Style
from rich.text import Text
from textual.widget import Widget

from analysis.chronicle import SEASONS
from analysis.places import busiest_levels
from bard import phrasing

INK, DIM, LINE = "#d8c9a3", "#8a7a5a", "#5a4a33"
DEATH, BEAST, GRAVE = "#d95926", "#3987e5", "#199e70"

# Which dot of a braille cell each (row, column) inside it lights.
DOTS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))

# key, name, sample glyph, colour
LAYERS = (
    ("1", "life", "─", INK),
    ("2", "deaths", "x·", DEATH),
    ("3", "beasts", "◆", BEAST),
    ("4", "graves", "∩", GRAVE),
    ("5", "blows", "⠿", DIM),
)

# A level holding less of the fort's life than this is not drawn as a floor:
# a real fort has 141 of them, and together they are a solid block.
MIN_FLOOR_SHARE = 0.05

# How many levels `[` and `]` show at a time.
BAND_LEVELS = 12

# Rows of the pane that are words rather than map.
TEXT_ROWS = 4

KEYS = ("arrows turn · + - zoom · [ ] levels · space spin · 0 reset · "
        "o engraving")

# The smallest pane worth drawing in.
MIN_WIDTH, MIN_HEIGHT = 30, TEXT_ROWS + 5


class Canvas:
    """Braille dots, one colour per cell, with characters laid over them."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        self.bits = [[0] * width for _ in range(height)]
        self.ink = [[None] * width for _ in range(height)]
        self.glyphs = {}

    def dot(self, x, y, colour):
        # floor, not int: int() rounds -0.5 to 0 and smears a line that
        # leaves the canvas down its first column.
        x, y = math.floor(x), math.floor(y)
        column, row = x // 2, y // 4
        if 0 <= column < self.width and 0 <= row < self.height:
            self.bits[row][column] |= DOTS[y % 4][x % 2]
            self.ink[row][column] = colour

    def line(self, a, b, colour, gap=1):
        steps = int(max(abs(a[0] - b[0]), abs(a[1] - b[1]))) + 1
        for i in range(0, min(steps, 4000) + 1, gap):
            self.dot(a[0] + (b[0] - a[0]) * i / steps,
                     a[1] + (b[1] - a[1]) * i / steps, colour)

    def put(self, x, y, text, colour, bold=False):
        column, row = math.floor(x) // 2, math.floor(y) // 4
        for i, char in enumerate(text):
            if 0 <= column + i < self.width and 0 <= row < self.height:
                self.glyphs[row, column + i] = (char, colour, bold)

    def text(self):
        out = Text(no_wrap=True)
        for row in range(self.height):
            for column in range(self.width):
                if (row, column) in self.glyphs:
                    char, colour, bold = self.glyphs[row, column]
                    out.append(char, Style(color=colour, bold=bold))
                elif self.bits[row][column]:
                    out.append(chr(0x2800 + self.bits[row][column]),
                               Style(color=self.ink[row][column]))
                else:
                    out.append(" ")
            if row < self.height - 1:
                out.append("\n")
        return out


class View:
    """Where the reader is looking from, and what they asked to see."""

    def __init__(self):
        self.yaw, self.pitch, self.zoom = -0.7, 0.42, 1.0
        self.band = None  # (lowest z, highest z), or None for the whole fort
        self.seasons = None  # (first q, last q), or None for all of them
        self.layers = {name for _key, name, _glyph, _colour in LAYERS}


def _clip(line, width):
    return line if len(line) <= width else line[:width - 1] + "…"


def level_name(places, z, bare=False):
    """"elevation 13", or the raw "level 142" when DF's own is unknown.

    Never the raw number under the word elevation: a map whose levels quietly
    disagree with the game is worse than one that says it is counting.
    """
    offset = places["elevation_offset"]
    number = z if offset is None else z + offset
    if bare:
        return str(number)
    return f"{'level' if offset is None else 'elevation'} {number}"


def within(places, seasons):
    """`places` with only what happened in those seasons.

    Daily life carries no season, so it stays as it is, and a grave only a
    year, so it is kept when that year is one of them.
    """
    if seasons is None:
        return places
    first, last = seasons
    years = [places["years"][0] + q // 4 for q in seasons]
    kept = {key: [row for row in places[key] if first <= row["q"] <= last]
            for key in ("deaths", "creatures")}
    return {**places, **kept,
            "blows": [row for row in places["blows"] if first <= row[3] <= last],
            "graves": [row for row in places["graves"]
                       if row["year"] is not None
                       and years[0] <= row["year"] <= years[1]]}


def season_caption(places, seasons):
    """What a map narrowed to some seasons is showing."""
    names = [f"{SEASONS[q % 4]} {places['years'][0] + q // 4}" for q in seasons]
    said = names[0] if names[0] == names[1] else " to ".join(names)
    placed = len(within(places, seasons)["deaths"])
    return (f"Only {said}: {placed} death{'' if placed == 1 else 's'} placed. "
            "0 shows every season.")


def headline(places, label):
    """"Dangledmines lives at elevation 13, dies at -106 and ..."."""
    name = label.split(" — ")[0]  # a label may name the world as well
    levels = busiest_levels(places)
    clauses = []
    for key, verb in (("life", "lives at"), ("deaths", "dies at"),
                      ("graves", "buries its dead at")):
        if levels[key] is not None:
            clauses.append(f"{verb} {level_name(places, levels[key], bool(clauses))}")
    if not clauses:
        return f"{name}: this log does not say where anything happened."
    last = clauses.pop()
    said = ", ".join(clauses) + " and " + last if clauses else last
    return f"{name} {said}."


def caption(places):
    """What the picture leaves out, in one line."""
    placed = len(places["deaths"])
    lost = sum(places["unplaced"].values())
    if not placed + lost:
        return "No deaths in this log."
    inferred = sum(d["how"] == "inferred" for d in places["deaths"])
    said = f"{placed} of {placed + lost} deaths placed"
    if inferred:
        said += f", {inferred} by the nearest blow"
    first, last = places["level_years"]
    if first is not None and (first, last) != places["years"]:
        said += f". Life seen in {first}-{last}" if first != last else (
            f". Life seen {phrasing.in_year(first)}")
    return said + "."


def render_map(places, view, width, height):
    """The map alone, `height` rows of `width` columns."""
    size_x, size_y, size_z = places["size"]
    low, high = view.band or (0, size_z - 1)
    # A whole fort is to scale. A narrow band is stretched so that its levels
    # separate.
    stretch = max(1, min(9, 110 / (high - low + 1)))
    canvas = Canvas(width, height)
    scale = min(width * 2 / 330, height * 4 / 285) * view.zoom
    cos_y, sin_y = math.cos(view.yaw), math.sin(view.yaw)
    cos_p, sin_p = math.cos(view.pitch), math.sin(view.pitch)

    def project(x, y, z):
        across, along = x - size_x / 2, y - size_y / 2
        up = (z - (low + high) / 2) * stretch
        right = across * cos_y - along * sin_y
        away = across * sin_y + along * cos_y
        depth = away * cos_p - up * sin_p
        k = 620 / max(60, 620 + depth) * scale
        return (width + right * k,
                height * 2 - (up * cos_p + away * sin_p) * k, depth)

    def floor(z, colour, gap=1):
        corners = [project(x, y, z) for x, y in
                   ((0, 0), (size_x, 0), (size_x, size_y), (0, size_y))]
        for i in range(4):
            canvas.line(corners[i], corners[(i + 1) % 4], colour, gap)
        return corners

    for a, b in zip(floor(low, LINE, 2), floor(high, LINE, 2)):
        canvas.line(a, b, LINE, 2)

    def shown(z):
        return low <= z <= high

    names = []
    if "life" in view.layers:
        for z, share, _working in places["levels"]:
            if share >= MIN_FLOOR_SHARE and shown(z):
                right = max(floor(z, INK), key=lambda p: p[0])
                names.append((right, f" {level_name(places, z, True)}"
                                     f" · {share:.0%} of life"))
    if "blows" in view.layers:
        for x, y, z, _q, state, _n in places["blows"]:
            if state != "training" and shown(z):
                px, py, _depth = project(x, y, z)
                canvas.dot(px, py, DIM)

    marks = []
    if "deaths" in view.layers:
        marks += [(d["at"], "x" if d["dwarf"] else "·", DEATH, d["dwarf"])
                  for d in places["deaths"]]
    if "beasts" in view.layers:
        marks += [(c["at"], "◆" if c["kind"] == "announced" else "◇", BEAST, True)
                  for c in places["creatures"]]
    if "graves" in view.layers:
        marks += [(g["at"], "∩", GRAVE, True) for g in places["graves"]]
    placed = [(project(*at), char, colour, bold)
              for at, char, colour, bold in marks if shown(at[2])]
    # Far to near, with the small dots of other creatures' deaths first so
    # that they never cover a mark that stands for somebody.
    placed.sort(key=lambda mark: (mark[1] != "·", -mark[0][2]))
    for (px, py, _depth), char, colour, bold in placed:
        canvas.put(px, py, char, colour, bold)

    taken = set()
    for (px, py, _depth), name in names:
        row = math.floor(py) // 4
        if row not in taken:
            taken.add(row)
            canvas.put(min(px, (width - len(name) - 1) * 2), py, name, INK)
    if view.band:
        canvas.put(0, 0, f"{level_name(places, high)} down to "
                         f"{level_name(places, low, True)}", INK)
    return canvas.text()


class FortMap(Widget, can_focus=True):
    """The fort, turned with the arrow keys."""

    # No descriptions, so the footer stays the app's: the map prints its own
    # keys under itself, where there is room to say what they do.
    BINDINGS = [(keys, action, "") for keys, action in (
        ("left", "turn(-0.1, 0)"), ("right", "turn(0.1, 0)"),
        ("up", "turn(0, 0.08)"), ("down", "turn(0, -0.08)"),
        ("plus,equals_sign", "zoom(1.2)"), ("minus", "zoom(0.83)"),
        ("left_square_bracket", "band(-1)"),
        ("right_square_bracket", "band(1)"),
        ("0", "whole"), ("space", "spin"),
        ("1", "layer('life')"), ("2", "layer('deaths')"),
        ("3", "layer('beasts')"), ("4", "layer('graves')"),
        ("5", "layer('blows')"),
    )]

    DEFAULT_CSS = """
    FortMap { width: 1fr; height: 1fr; padding: 0 1; }
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.places = None
        self.fort_name = ""
        self.waiting = "The fort's census is still being read…"
        self.view = View()
        self._spinner = None

    def show_places(self, places, name):
        """Draw `places`. The view survives a refresh but not a new fort."""
        if name != self.fort_name:
            self.view = View()
        self.places, self.fort_name = places, name
        self.refresh()

    def show_seasons(self, first, last):
        """Narrow the map to a stretch of time, until `0` is pressed."""
        self.view.seasons = (first, last)
        self.refresh()

    def clear(self):
        self.places = None
        self.refresh()

    # -- drawing ---------------------------------------------------

    def render(self):
        width, height = self.size.width, self.size.height
        if self.places is None:
            return Text(self.waiting)
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            return Text("The map needs a larger window.")
        out = Text(_clip(headline(self.places, self.fort_name), width) + "\n",
                   style=INK)
        seasons = self.view.seasons
        out.append_text(render_map(within(self.places, seasons), self.view,
                                   width, height - TEXT_ROWS))
        out.append("\n")
        for key, name, glyph, colour in LAYERS:
            live = name in self.view.layers
            out.append(f"{key} ", "bold" if live else LINE)
            out.append(f"{glyph} ", colour if live else LINE)
            out.append(f"{name}   ", INK if live else LINE)
        # Clipped, never wrapped: a line that wraps pushes the one under it
        # off the bottom of the pane.
        out.append("\n" + _clip(season_caption(self.places, seasons) if seasons
                                else caption(self.places), width), DIM)
        out.append("\n" + _clip(KEYS, width), DIM)
        return out

    # -- keys ------------------------------------------------------

    def action_turn(self, yaw, pitch):
        self.view.yaw += yaw
        self.view.pitch = max(-0.1, min(math.pi / 2, self.view.pitch + pitch))
        self.refresh()

    def action_zoom(self, by):
        self.view.zoom = max(0.5, min(8, self.view.zoom * by))
        self.refresh()

    def action_layer(self, name):
        self.view.layers ^= {name}
        self.refresh()

    def action_whole(self):
        layers = self.view.layers
        self.view = View()
        self.view.layers = layers
        self.refresh()

    def action_band(self, direction):
        """Step a window of levels down or up through the fort.

        The first press goes where something is: down to the deaths, or up to
        where the fort lives.
        """
        if self.places is None:
            return
        top = self.places["size"][2]
        if self.view.band is None:
            busy = busiest_levels(self.places)
            middle = busy["deaths" if direction < 0 else "life"]
            if middle is None:
                middle = top // 2
        else:
            middle = self.view.band[0] + BAND_LEVELS // 2 + direction * (BAND_LEVELS // 2)
        low = max(0, min(top - BAND_LEVELS, middle - BAND_LEVELS // 2))
        self.view.band = (low, min(top, low + BAND_LEVELS) - 1)
        self.refresh()

    def action_spin(self):
        if self._spinner is None:
            self._spinner = self.set_interval(0.1, self._spin)
        else:
            self._spinner.stop()
            self._spinner = None

    def _spin(self):
        # A hidden tab is zero columns wide, and turning it would be work
        # nobody sees.
        if self.size.width:
            self.view.yaw += 0.03
            self.refresh()
