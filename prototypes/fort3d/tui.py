"""PROTOTYPE -- the 3D fort inside the terminal, in braille.

    python prototypes/fort3d/tui.py

A braille cell is 2x4 dots, so a 120x36 terminal is a 240x144 canvas. Marks
that must stay tellable apart without colour (deaths, beasts, graves) are
drawn as their own character on top of it.

    arrows turn   + - zoom   [ ] isolate a band of levels   0 whole fort
    1-5 layers    space spin
"""

import math
from pathlib import Path

from rich.style import Style
from rich.text import Text
from textual.app import App
from textual.widgets import Footer, Static

from space import build_space

TAN, DIM, LINE = "#d8c9a3", "#8a7a5a", "#5a4a33"
DEATH, BEAST, GRAVE = "#d95926", "#3987e5", "#199e70"
DOTS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))
LAYERS = {"1": "life", "2": "deaths", "3": "beasts", "4": "graves", "5": "blows"}


class Canvas:
    """Braille dots with one colour per cell; the nearest thing drawn wins."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        self.bits = [[0] * width for _ in range(height)]
        self.ink = [[None] * width for _ in range(height)]
        self.glyph = {}

    def dot(self, x, y, colour):
        column, row = int(x) // 2, int(y) // 4
        if 0 <= column < self.width and 0 <= row < self.height:
            self.bits[row][column] |= DOTS[int(y) % 4][int(x) % 2]
            self.ink[row][column] = colour

    def line(self, a, b, colour, gap=1):
        steps = int(max(abs(a[0] - b[0]), abs(a[1] - b[1]))) + 1
        for i in range(0, min(steps, 4000) + 1, gap):
            self.dot(a[0] + (b[0] - a[0]) * i / steps,
                     a[1] + (b[1] - a[1]) * i / steps, colour)

    def put(self, x, y, text, colour, bold=False):
        column, row = int(x) // 2, int(y) // 4
        for i, char in enumerate(text):
            if 0 <= column + i < self.width and 0 <= row < self.height:
                self.glyph[row, column + i] = (char, colour, bold)

    def text(self):
        out = Text(no_wrap=True)
        for row in range(self.height):
            for column in range(self.width):
                if (row, column) in self.glyph:
                    char, colour, bold = self.glyph[row, column]
                    out.append(char, Style(color=colour, bold=bold))
                elif self.bits[row][column]:
                    out.append(chr(0x2800 + self.bits[row][column]),
                               Style(color=self.ink[row][column]))
                else:
                    out.append(" ")
            if row < self.height - 1:
                out.append("\n")
        return out


def render(space, width, height, yaw=-0.7, pitch=0.42, zoom=1.0, band=None,
           layers=frozenset(LAYERS.values())):
    size_x, size_y, size_z = space["size"]
    low, high = band or (0, size_z - 1)
    stretch = max(1, min(9, 110 / (high - low + 1)))
    canvas = Canvas(width, height)
    scale = min(width * 2 / 330, height * 4 / 285) * zoom
    cos_y, sin_y = math.cos(yaw), math.sin(yaw)
    cos_p, sin_p = math.cos(pitch), math.sin(pitch)

    def project(x, y, z):
        ax, ay = x - size_x / 2, y - size_y / 2
        az = (z - (low + high) / 2) * stretch
        rx, ry = ax * cos_y - ay * sin_y, ax * sin_y + ay * cos_y
        depth = ry * cos_p - az * sin_p
        k = 620 / (620 + depth) * scale
        return (width + rx * k, height * 2 - (az * cos_p + ry * sin_p) * k, depth)

    corners = [(0, 0), (size_x, 0), (size_x, size_y), (0, size_y)]

    def floor(z, colour, gap=1):
        points = [project(x, y, z) for x, y in corners]
        for i in range(4):
            canvas.line(points[i], points[(i + 1) % 4], colour, gap)
        return points

    bottom, top = floor(low, LINE, 2), floor(high, LINE, 2)
    for a, b in zip(bottom, top):
        canvas.line(a, b, LINE, 2)

    shown = lambda z: low <= z <= high  # noqa: E731
    labels = []
    if "life" in layers:
        for z, _present, share in space["levels"]:
            if share >= 0.05 and shown(z):
                points = floor(z, TAN)
                right = max(points, key=lambda p: p[0])
                labels.append((right, f" {z + space['offset']} · {share:.0%} of life"))
    if "blows" in layers:
        for x, y, z, _q, state, _n in space["fights"]:
            if state != "training" and shown(z):
                px, py, _ = project(x, y, z)
                canvas.dot(px, py, DIM)
    marks = []
    if "deaths" in layers:
        marks += [(d["p"], "x" if d["dwarf"] else "·", DEATH, d["dwarf"])
                  for d in space["deaths"]]
    if "beasts" in layers:
        marks += [(c["p"], "◆" if c["kind"] == "announced" else "◇", BEAST, True)
                  for c in space["creatures"]]
    if "graves" in layers:
        marks += [(g["p"], "∩", GRAVE, True) for g in space["graves"]]
    # Far to near, but the small "other death" dots never cover a named mark.
    placed = [(project(*p), char, colour, bold) for p, char, colour, bold in marks
              if shown(p[2])]
    placed.sort(key=lambda m: (m[1] != "·", -m[0][2]))
    for (px, py, _depth), char, colour, bold in placed:
        canvas.put(px, py, char, colour, bold)
    used = set()
    for (px, py, _depth), label in labels:
        if int(py) // 4 not in used:
            used.add(int(py) // 4)
            canvas.put(min(px, width * 2 - len(label) * 2 - 2), py, label, TAN)
    return canvas.text()


class Fort3D(App):
    CSS = """
    Screen { background: #14100c; }
    #view { width: 1fr; height: 1fr; }
    #key { height: 1; padding: 0 1; }
    Footer { background: #1b1611; }
    """
    BINDINGS = [("left", "turn(-0.1,0)", "Turn"), ("right", "turn(0.1,0)"),
                ("up", "turn(0,0.08)", "Tilt"), ("down", "turn(0,-0.08)"),
                ("plus,equals_sign", "zoom(1.2)", "Zoom in"), ("minus", "zoom(0.83)", "Zoom out"),
                ("left_square_bracket", "band(-1)", "Deeper"),
                ("right_square_bracket", "band(1)", "Higher"),
                ("0", "whole", "Whole fort"), ("space", "spin", "Spin"),
                ("q", "quit", "Quit")]

    def __init__(self, space):
        super().__init__()
        self.space = space
        self.yaw, self.pitch, self.magnify = -0.7, 0.42, 1.0
        self.band, self.spinning = None, False
        self.layers = set(LAYERS.values())

    def compose(self):
        yield Static(id="view")
        yield Static(id="key")
        yield Footer()

    def on_mount(self):
        self.set_interval(0.1, self._spin)
        self.call_after_refresh(self.paint)

    def on_resize(self):
        self.call_after_refresh(self.paint)

    def _spin(self):
        if self.spinning:
            self.yaw += 0.03
            self.paint()

    def paint(self):
        view = self.query_one("#view")
        if view.size.width < 10:
            return
        view.update(render(self.space, view.size.width, view.size.height,
                           self.yaw, self.pitch, self.magnify, self.band, self.layers))
        key = Text()
        for number, name, char, colour in (
                ("1", "life", "▱", TAN), ("2", "deaths", "x", DEATH),
                ("3", "beasts", "◆", BEAST), ("4", "graves", "∩", GRAVE),
                ("5", "blows", "⠿", DIM)):
            live = name in self.layers
            key.append(f" {number} ", "bold" if live else "dim")
            key.append(char + " ", colour if live else LINE)
            key.append(name + "  ", TAN if live else LINE)
        offset = self.space["offset"]
        key.append("  whole fort" if self.band is None else
                   f"  elevation {self.band[1] + offset} to {self.band[0] + offset}", TAN)
        self.query_one("#key").update(key)

    def on_key(self, event):
        if event.key in LAYERS:
            self.layers ^= {LAYERS[event.key]}
            self.paint()

    def action_turn(self, yaw, pitch):
        self.yaw += yaw
        self.pitch = max(-0.1, min(1.57, self.pitch + pitch))
        self.paint()

    def action_zoom(self, by):
        self.magnify = max(0.5, min(8, self.magnify * by))
        self.paint()

    def action_band(self, direction):
        # Steps through windows of twelve levels, starting from the busiest.
        top = self.space["size"][2]
        if self.band is None:
            deaths = [d["p"][2] for d in self.space["deaths"] if d["dwarf"]]
            middle = (sorted(deaths)[len(deaths) // 2] if direction < 0 and deaths
                      else self.space["levels"][0][0] if self.space["levels"] else top // 2)
        else:
            middle = sum(self.band) // 2 + direction * 6
        low = max(0, min(top - 12, middle - 6))
        self.band = (low, low + 11)
        self.paint()

    def action_whole(self):
        self.band, self.magnify = None, 1.0
        self.paint()

    def action_spin(self):
        self.spinning = not self.spinning


if __name__ == "__main__":
    Fort3D(build_space(Path(__file__).resolve().parents[2] / "logs" / "raw")).run()
