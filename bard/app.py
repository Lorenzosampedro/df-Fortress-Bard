"""The Bard's terminal UI.

A curses-style terminal app rather than a web page or a desktop window,
chosen because it's the closest visual match to DF itself (see plan.md,
phase 5). It reads the JSONL logs the DFHack script writes; it never talks
to the game. That's not a limitation of this file, it's the architecture:
DFHack's Lua can't launch a process and there's no reverse bridge, so the
log file is the only channel between the two halves of this project.

Scope note, deliberate: the liner notes (mode a) are scoped to the session
you pick, because "sing of this session" is the whole point. The data view
(mode b) is always fort-wide across every session in the log, because
survival statistics fitted to one sitting are too thin to mean anything.
Both scopes are labelled in the UI so it's never ambiguous which you're
looking at.
"""

import re
import time
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.worker import get_current_worker
from textual.containers import Horizontal, ScrollableContainer, VerticalScroll
from textual.widgets import (
    Footer, Header, Label, ListItem, ListView, SelectionList, Static,
    TabbedContent, TabPane,
)
from textual.widgets.selection_list import Selection
from textual_plotext import PlotextPlot

from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.theme import Theme

from analysis.beasts import build_bestiary
from analysis.chronicle import SEASONS, build_chronicle
from analysis.ground import scans
from analysis.logfiles import log_stem, session_files
from analysis.moods import build_moods
from analysis.nemesis import build_nemesis
from analysis.places import build_places
from analysis.people import build_people
from analysis.seasons import build_seasons, season_slices
from analysis.ingest import (
    TICKS_PER_YEAR,
    build_artifact_commemoration_reads,
    build_artifact_scene_reads,
    build_cemetery,
    build_depths,
    build_museum,
    build_overview,
    build_report_attribution,
    build_survival_table,
    build_unit_names,
    describe_source,
    list_log_sources,
    load_fort,
)
from bard import charts as charts_module
from bard import crests
from bard import codex as codex_module
from bard import curate as curate_module
from bard import fort_state as fort_state_module
from bard import live as live_module
from bard import nemesis as nemesis_module
from bard import notes as notes_module
from bard import phrasing
from bard.chronicle import ChroniclePanel
from bard.moods import MoodsPanel
from bard.nemesis import NemesisPanel
from bard.fort_map import FortMap
from bard.prompt import build_prompt

DEFAULT_LOG_DIR = Path(__file__).resolve().parent.parent / "logs" / "raw"
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "logs" / "bard"

# Below this a plot stops being a plot: the axes and legend eat the columns
# and the data has nowhere left to go.
MIN_CHART_WIDTH = 44

# Below this many columns the footer drops its spacing.
WIDE_SCREEN = 100

# The seasons list: border 2, item padding 2, scrollbar 2, then "summer 1117".
SESSIONS_WIDTH = 18

# The app's own palette, so that the parts Textual draws (tabs, selection,
# scrollbars, plot backgrounds) belong to the same page as the parts we do.
BARD_THEME = Theme(
    name="bard", dark=True,
    primary="#c98500", secondary="#7a6a4f", accent="#c98500",
    foreground="#d8c9a3", background="#14100c", surface="#14100c",
    panel="#1b1611", warning="#c98500", error="#d95926", success="#199e70",
    variables={
        "block-cursor-background": "#4a3b22",
        "block-cursor-foreground": "#f2e6c4",
        "block-cursor-blurred-background": "#2e2618",
        "block-cursor-blurred-foreground": "#d8c9a3",
        "scrollbar": "#4a3b22",
        "scrollbar-hover": "#7a6a4f",
        "scrollbar-active": "#c98500",
        "scrollbar-background": "#1b1611",
        "scrollbar-background-hover": "#1b1611",
        "scrollbar-background-active": "#1b1611",
        "scrollbar-corner-color": "#1b1611",
    },
)

# The picker's width, as arithmetic rather than as a number that looked
# about right. It is a legend, so it is worth only the part of each line
# that survives -- and the widget CLIPS an option that does not fit, from
# the end, where the count is. "dwarf  n=106" came back as "dwarf  n=1…"
# twice while this was being sized by eye, once at 26 columns and again at
# 30 after the scrollbar was forgotten.
PICKER_NAME_WIDTH = 14          # ellipsised past this -- see _shorten
PICKER_COUNT_WIDTH = len(" n=999")
PICKER_SWATCH_WIDTH = len("● ")
# Border 2, padding 2, the checkbox and its trailing space, and the
# scrollbar the list always ends up with (thirty races never fit).
PICKER_CHROME = 2 + 2 + 4 + 1
PICKER_WIDTH = (PICKER_CHROME + PICKER_SWATCH_WIDTH + PICKER_NAME_WIDTH
                + PICKER_COUNT_WIDTH)


def _shorten(name, width):
    """`name` in at most `width` columns, ellipsised rather than clipped."""
    name = str(name)
    if len(name) <= width:
        return name
    return name[:width - 1] + "…"


# One hue for every chart that measures magnitude rather than identity --
# bars, and the two single-line charts. Colour there would be decoration:
# the categories are already named on the axis, so a second encoding of the
# same fact only competes with it. Amber because the app is amber.
ACCENT_COLOUR = charts_module.SERIES_COLOURS[3]


def _total_size(files):
    """How much log this fort is, as a phrase.

    Shown while loading because it is the one number that explains the wait
    honestly -- a fort is slow to open because it is big, and "8 log files ·
    24.8 MB" says that where a spinner says nothing. Missing files count as
    nothing rather than raising: this is a caption, and failing to render it
    must never be what stops a fort from loading.
    """
    total = 0
    for path in files:
        try:
            total += Path(path).stat().st_size
        except OSError:
            pass
    if total >= 1024 * 1024:
        return f"{total / (1024 * 1024):.1f} MB"
    if total >= 1024:
        return f"{total / 1024:.0f} KB"
    return f"{total} bytes"


def _slug(text):
    """`text` as part of a file name: letters and digits, dashes between."""
    return re.sub(r"[^\w]+", "-", str(text)).strip("-_") or "fort"


def _season_row(page):
    """One line of the list beside the notes: "summer 117"."""
    return f"{page['season']} {page['year']}"


# A title, a blank line, and a blank line under the last bar.
BAR_CHART_CHROME = 3

# What is left of a bar once its label and value are paid for, at worst.
MIN_BAR_WIDTH = 12


def bar_rows(chart, width, height):
    """A horizontal bar chart as text: one bar per row, its value beside it.

    Drawn here rather than by plotext, which spreads N bars over however many
    rows the pane has. The shares are fractional, so a bar two rows tall ran
    into its neighbour's label: "cat" (43 deaths) was drawn exactly as long
    as "dwarf" (82). A row per bar cannot drift from its label, and a printed
    value does not have to be read off an axis.
    """
    names = [str(label) for label in chart.labels]
    figures = [f"{value:,}" for value in chart.values]
    gutter = max(map(len, names))
    room = max(MIN_BAR_WIDTH, width - gutter - max(map(len, figures)) - 5)
    longest = max(chart.values) or 1
    airy = height >= len(names) * 2 + BAR_CHART_CHROME
    out = Text(f" {chart.title}", style="bold", no_wrap=True)
    out.append("\n")
    colour = "rgb({},{},{})".format(*ACCENT_COLOUR)
    for name, value, figure in zip(names, chart.values, figures):
        # Never rounded away: one death is still a death.
        cells = max(1, round(value / longest * room)) if value else 0
        out.append("\n" + ("\n" if airy else ""))
        out.append(f" {name:>{gutter}}  ", style="not bold")
        out.append("█" * cells, style=f"not bold {colour}")
        out.append(f" {figure}", style="not bold")
    return out


def chart_width(chart):
    """The number of columns this chart needs before plotext crushes it.

    plotext draws at exactly the width it is handed -- PlotextPlot.render()
    calls plotsize(self.size.width, ...) and plotext applies no minimum of
    its own -- so a chart in a narrow pane silently squeezes instead of
    overflowing. Claiming a floor here is what gives the container something
    to scroll horizontally in the first place.

    Only VERTICAL bars pay for their labels in width. A horizontal chart
    writes them down the y axis, where a long species name costs the same
    gutter whether there are three of them or twelve.
    """
    if chart.kind == "bars" and chart.labels:
        if chart.orientation == "horizontal":
            return (max(len(str(label)) for label in chart.labels)
                    + max(len(f"{value:,}") for value in chart.values)
                    + MIN_BAR_WIDTH + 5)
        widest = max(len(str(label)) for label in chart.labels)
        # Axis gutter, then enough room per bar for its label to sit under it.
        return max(MIN_CHART_WIDTH, 12 + len(chart.labels) * (widest + 2))
    return MIN_CHART_WIDTH


# Rows a drawn plot needs. A line chart has no per-series height cost, so
# this is simply the point below which the y axis has too few ticks to read.
MIN_CHART_HEIGHT = 10


def chart_height(chart):
    """The number of rows this chart needs, for the same reason as width."""
    if (chart.kind == "bars" and chart.labels
            and chart.orientation == "horizontal"):
        # What a horizontal chart pays instead of columns: a row per bar.
        return BAR_CHART_CHROME + len(chart.labels)
    return MIN_CHART_HEIGHT


class ChartPanel(PlotextPlot):
    """One chart, drawn inside the terminal with plotext.

    A panel whose chart carries a `picker` can be shown with only some of
    its series (see `show_only`). It keeps every series either way: the
    filter is a view, so ticking a race back on redraws rather than
    recomputes, and a Kaplan-Meier fit is never repeated for a race that has
    already been fitted once.
    """

    def __init__(self, chart, **kwargs):
        super().__init__(**kwargs)
        self._chart = chart
        # None means "all of them", which is not the same as the set of every
        # key: it is what a chart without a picker has, and it survives a
        # rebuild that changes which series exist.
        self._shown = None
        # What the last draw actually put on the canvas, as (key, colour).
        # Recorded because plotext keeps no readable record of its own, and
        # "the colours did not move when I unticked one" is the property this
        # panel most needs to be able to prove -- see tests/test_chart_tabs.py.
        self.drawn = []

    def on_mount(self):
        self.styles.min_width = chart_width(self._chart)
        self.styles.min_height = chart_height(self._chart)
        self._draw()

    def show_only(self, keys):
        """Draw just these series keys, keeping every colour where it was."""
        self._shown = set(keys)
        self._draw()
        self.refresh()

    def read_as(self, chart):
        """Draw another reading of the same chart, keeping what is shown."""
        self._chart = chart
        self._draw()
        self.refresh()

    def render(self):
        chart = self._chart
        if (chart.kind == "bars" and chart.labels
                and chart.orientation == "horizontal"):
            return bar_rows(chart, self.size.width, self.size.height)
        return super().render()

    def _visible_series(self):
        if self._shown is None:
            return list(self._chart.series)
        return [s for s in self._chart.series if s.get("key") in self._shown]

    def _colour_for(self, series, index):
        """The slot this series owns, by its position in the FULL series list.

        Passed the index rather than searching, but the index is the one the
        series has in `chart.series` -- not in whatever subset is on screen.
        That is the whole rule: colour follows the race, so unticking dwarf
        cannot hand dwarf's blue to magma crab.
        """
        return charts_module.SERIES_COLOURS[index % len(charts_module.SERIES_COLOURS)]

    def _draw(self):
        chart = self._chart
        plt = self.plt
        plt.clear_figure()
        self.drawn = []
        # Title only -- plotext drops a title that doesn't fit the plot width
        # rather than wrapping it, and the notes are long enough to trigger
        # that at any sane terminal size. The note is a caption instead.
        plt.title(chart.title)

        if chart.kind == "lines" and chart.series:
            single = len(chart.series) == 1
            # Last to first, so where curves overlap the biggest cohort is the
            # one on top. `index` stays the series' own: it owns the colour.
            for index, series in reversed(list(enumerate(chart.series))):
                if self._shown is not None and series.get("key") not in self._shown:
                    continue
                colour = (ACCENT_COLOUR if single
                          else self._colour_for(series, index))
                # No `label`: plotext draws its legend INSIDE the canvas,
                # top-left, one row per series -- ten labelled series covered
                # half the plot in a probe, over the curves they named. A
                # picker chart is labelled by its picker (which is coloured to
                # match); a single-series chart is labelled by its title.
                plt.plot(series["x"], series["y"], color=colour,
                         # braille packs 2x4 dots into a cell, which is what
                         # makes a step function look like a step function
                         # rather than a row of dots.
                         marker="braille")
                self.drawn.append((series.get("key"), colour))
            plt.xlabel(chart.x_label)
            plt.ylabel(chart.y_label)
            self._draw_axes()
        elif chart.kind == "bars" and chart.labels:
            if chart.orientation == "horizontal":
                return  # drawn as text, row by row; see render and bar_rows
            labels = [f"{label} · {value:,}"
                      for label, value in zip(chart.labels, chart.values)]
            plt.bar(labels, list(chart.values), color=ACCENT_COLOUR)
            plt.xlabel(chart.x_label)
            plt.ylabel(chart.y_label)
            self._draw_axes()
        else:
            # Nothing to draw. The caption underneath explains why, so keep
            # this short rather than repeating the whole note inside the box.
            plt.text("not enough data yet", 0.5, 0.5)

    def _draw_axes(self):
        chart = self._chart
        y_range, y_ticks = chart.y_axis(self._shown)
        if y_range:
            # Pinned so ticking a race off doesn't rescale the chart under
            # the reader: a curve that fell to 0.4 has to still look like it
            # fell to 0.4 once the race above it is hidden. A chart of a
            # whole and its parts asks for the opposite (ChartData.refit).
            self.plt.ylim(*y_range)
        if y_ticks:
            self.plt.yticks(*zip(*y_ticks))
        if chart.x_ticks:
            self.plt.xticks(*zip(*chart.x_ticks))


class SeriesPicker(SelectionList):
    """The list of series a chart can be narrowed to -- and its legend.

    `space` toggles one (SelectionList's own binding). All/none are added
    here because a thirty-race fort makes "show me only this one" a two-key
    job (`n`, then `space`) instead of twenty-nine unticks.
    """

    BINDINGS = [
        ("a", "tick_all", "All"),
        ("n", "tick_none", "None"),
        ("t", "read_other", "Per head"),
    ]

    # Whether the chart beside it has a second reading (ChartData.other).
    two_readings = False

    def check_action(self, action, parameters):
        """`t` is in the footer only beside a chart with two readings."""
        return action != "read_other" or self.two_readings

    def action_read_other(self):
        self.app.action_read_other()

    def action_tick_all(self):
        self.select_all()

    def action_tick_none(self):
        self.deselect_all()


class LogPicker(ModalScreen):
    """Choose which fort's log to read.

    Exists because a fort's log is not reliably one file. The logger used to
    name the file after the save folder, which DF changes on every save-as
    and autosave, so one fort could end up spread over six files -- and the
    app, which opened whichever file was touched most recently, would show a
    600-event autosave fragment instead of the fort's 18,000-event history.

    Sessions now record their fort identity so those files regroup
    automatically (see list_log_sources), but logs written before that can't
    be attributed and stay separate. This is how you reach them either way,
    and the event count is shown precisely so a fragment looks like one.
    """

    BINDINGS = [("escape", "dismiss_picker", "Cancel")]

    DEFAULT_CSS = """
    LogPicker { align: center middle; }
    #picker-box {
        width: 72; height: auto; max-height: 80%;
        border: round #6a5a3a; background: #1c1a16; padding: 1 2;
    }
    #picker-title { color: #c8b58a; padding-bottom: 1; }
    #picker-list { height: auto; max-height: 20; }
    """

    def __init__(self, sources, current_key):
        super().__init__()
        self.sources = sources
        self.current_key = current_key

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="picker-box"):
            yield Static("Which fort?   ↑↓ choose · enter open · esc cancel",
                         id="picker-title")
            listing = ListView(id="picker-list")
            yield listing

    def on_mount(self):
        listing = self.query_one("#picker-list", ListView)
        for index, source in enumerate(self.sources):
            here = " ←" if source["key"] == self.current_key else ""
            spread = "" if len(source["files"]) == 1 else f", {len(source['files'])} files"
            listing.append(ListItem(Label(
                f"{describe_source(source)}  ({source['events']:,} events{spread}){here}"
            )))
            if source["key"] == self.current_key:
                listing.index = index
        listing.focus()

    def on_list_view_selected(self, event):
        index = self.query_one("#picker-list", ListView).index
        if index is not None and 0 <= index < len(self.sources):
            self.dismiss(self.sources[index])
        else:
            self.dismiss(None)

    def action_dismiss_picker(self):
        self.dismiss(None)


class SettledTabbedContent(TabbedContent):
    """A nested `TabbedContent` that does not re-derive `.active` from focus.

    Textual's `TabbedContent._on_tab_pane_focused` re-syncs `.active` to
    whichever pane last had a widget inside it receive focus -- but that
    notification (`TabPane.Focused`) is *posted*, not delivered
    synchronously: `TabPane._on_descendant_focus` queues it, so it can
    still be in flight several pump cycles after the focus() call that
    triggered it. Confirmed by instrumenting the reactive watchers and
    forcing a repro: `_focus_pane`'s call to `#overview-scroll.focus()`,
    made while Overview was genuinely showing, generated a `TabPane.Focused`
    that only arrived *after* the app had already switched to a different
    sub-tab -- and Textual's handler applied it unconditionally, snapping
    `.active` (and focus) back to Overview. See GOTCHAS.md.

    Comparing the message against the CURRENT focus at delivery time is
    not enough to tell stale from live: the same lag means "current focus"
    can still read as the old pane too, at the exact moment a message about
    that old pane arrives (measured, not assumed -- the first attempt at
    this fix used that comparison and still reproduced the bug). What
    actually distinguishes the two nested strips here is that neither
    needs Textual's auto-sync at all: `on_tabbed_content_tab_activated` /
    `_focus_pane` already own the active-tab <-> focused-widget
    relationship end to end, with their own staleness guard
    (`_pane_is_showing`). So rather than adjudicate which focus message is
    current, this drops the built-in re-derivation entirely for these two
    -- it has nothing left to do that isn't already done, correctly, by
    the app's own forwarding.

    `event.stop()` alone does NOT do this: Textual dispatches an `_on_*`
    handler once per class in the MRO that defines one
    (`MessagePump._get_dispatch_methods`), derived class first, not only
    the most-derived override -- so a same-named method in a subclass
    does not shadow the base class's version the way plain attribute
    lookup would, and `TabbedContent._on_tab_pane_focused` still ran
    right after this one (confirmed by re-running the instrumented repro:
    the first version of this fix, using only `event.stop()`, still
    reproduced the snap-back). `prevent_default()` is the call that
    actually skips the remaining MRO, because the dispatch loop checks
    `message._no_default_action` before invoking each further class's
    handler -- but it has to be paired with `event.stop()` too, or the
    message keeps bubbling past this widget to the *outer* `#panes`
    TabbedContent, whose own (un-overridden) handler then tries to
    activate a pane id -- "tab-overview" -- that isn't one of *its*
    tabs at all, and Textual raises rather than ignoring it. Also
    confirmed by re-running the repro: dropping `event.stop()` traded
    the snap-back for a crash instead of a fix.
    """

    def _on_tab_pane_focused(self, event: TabPane.Focused) -> None:
        event.stop()
        event.prevent_default()


class BardApp(App):
    """The Bard."""

    TITLE = "The Bard"
    SUB_TITLE = "songs and statistics of the fortress"

    CSS = """
    Screen { background: #14100c; }

    /* SESSIONS_WIDTH, which the notes' line width is worked out from. */
    #sessions {
        width: 18;
        border: round #4a3b22;
        background: #14100c;
    }
    #sessions:focus { border: round #7a6a4f; }
    #sessions > ListItem { padding: 0 1; }
    #notes-scroll { width: 1fr; }

    #panes {
        width: 1fr;
        height: 1fr;
        border: round #7a6a4f;
    }

    #liner-notes, #fort-overview, #fort-depths, #fort-cemetery,
    #fort-museum, #fort-bestiary {
        padding: 1 2;
        color: #d8c9a3;
    }

    /* The nested sub-tabs sit inside a pane that already has the #panes
       border, so they carry none of their own -- two nested rounded boxes
       read as a rendering fault rather than as a hierarchy. */
    #state-tabs, #chart-tabs { border: none; }

    /* 1fr, not the default: the Data pane holds the scope note AND the tab
       strip, and without this the strip sized itself to the whole pane --
       three rows too tall, which pushed each chart's caption off the bottom
       of the screen entirely. The caption was laid out at row 38 of a
       40-row terminal, under the footer, and simply never painted. */
    #chart-tabs { height: 1fr; }

    /* Charts claim their own width and height (see chart_width /
       chart_height) and the container pans across them, rather than every
       chart squashing to fit. */
    .chart-body { height: 1fr; }
    .chart-scroll { overflow: auto auto; }
    .chart-scroll:focus { border: none; }

    /* The picker is the survival chart's legend, so it is docked: panning
       the curves sideways must not carry the names off the screen. Hidden
       on every chart that has nothing to choose between. */
    /* Width is set in Python, from PICKER_WIDTH -- the one number here that
       is derived rather than chosen, and the one that was wrong twice. */
    .series-picker {
        dock: left;
        background: #14100c;
        border: round #7a6a4f;
        border-title-color: #d8c9a3;
        padding: 0 1;
        scrollbar-size-vertical: 1;
    }
    .series-picker > .selection-list--button { color: #7a6a4f; }
    .series-picker:focus > .selection-list--button-selected-highlighted,
    .series-picker:focus > .selection-list--button-highlighted {
        background: #4a3b22;
    }

    .chart { height: 1fr; margin: 0 1; }

    /* Captions stay pinned to the pane width so they wrap and stay readable
       instead of sliding away when you pan the charts. */
    .chart-note {
        width: 100%;
        height: auto;
        color: #8a7a5a;
        padding: 0 2 1 2;
    }

    .chart-says {
        width: 100%;
        height: auto;
        color: #e0c080;
        text-style: bold;
        padding: 1 2 0 2;
    }

    #scope-note {
        color: #8a7a5a;
        padding: 0 2;
    }

    /* One row, and the height is fixed rather than auto so the panes above
       never resize when the wording changes length. Rows are the scarce
       resource on this screen -- MIN_CHART_HEIGHT is already 18 and a
       caption has been laid out below the bottom of a 40-row terminal
       before now -- which is why this is a line and not a bordered box. */
    #live-status {
        height: 1;
        padding: 0 1;
        background: #14100c;
    }
    """

    BINDINGS = [
        # One word each: the long forms pushed Quit off a 120-column footer.
        ("f", "toggle_follow", "Live"),
        ("l", "pick_log", "Forts"),
        ("d", "toggle_detail", "Detail"),
        ("u", "toggle_unremembered", "Unremembered"),
        ("c", "copy_log", "Copy"),
        ("p", "copy_prompt", "Prompt"),
        ("s", "save", "Save"),
        ("o", "open_codex", "Engraving"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self, log_path):
        super().__init__()
        self.log_path = Path(log_path)
        # Every fort with a log beside this one, so the player can switch
        # without restarting. A single fort's history can span several files
        # (see list_log_sources), which is why a source carries a file LIST
        # rather than a path.
        self.sources = list_log_sources(self.log_path.parent)
        self.source = self._source_for(self.log_path)
        self.sessions = []
        # Whether to include playthroughs a later reload threw away. Off by
        # default: those events did not happen in the history this fort
        # actually has, and narrating them is the bug branch detection
        # exists to fix. On, they become a "history the world does not
        # remember" -- a fort that fell to a siege you reloaded away from is
        # still a real thing that happened to the player.
        self.unremembered = False
        self._codex_writing = False
        self.attribution = {}
        # Which reading of a chart with two is on screen. Kept here so that a
        # live refresh, which builds every panel anew, does not turn it back.
        self._read_other = False
        self.unit_names = {}
        self.dataframes = {}
        self.survival = None
        self.cemetery = {}
        self.museum = {}
        self.bestiary = None
        self.overview = {}
        self.depths = {}
        self.places = None
        self.chronicle = None
        self.nemesis = None
        self.people = None
        self.moods = None
        self.first_read = {}
        self.later_reads = {}
        self.current_text = ""
        self._notes_shown = ""  # the same, as wrapped on screen
        # What to call `current_text` in a file: the fort and the sitting it
        # belongs to, fixed when it is rendered rather than when it is saved.
        self._current_stem = ""
        # False until the account's indexes are built. The sittings list is
        # clickable before that, and a click renders one -- see _show_session.
        self._indexes_ready = False
        # Which sitting is on screen, so a resize can re-render it.
        self._session_index = None
        # The seasons the list offers, and what each page says. `sessions`
        # stays the sittings: the Engraving is still written from those.
        self.pages = []
        self.seasons = {}
        # Whether the page is the season's every event instead of its notes.
        self.detailed = False
        # The sittings list as text, so a refresh that would rebuild it
        # identically can decline to. See _replace_sessions.
        self._session_rows = []

        # -- live follow. On by default, which is only defensible because a
        # tick over an unchanged directory is a handful of stat() calls: a
        # fort you have finished playing costs nothing to keep watching.
        self.following = True
        # The last (size, mtime) seen, i.e. the gate. None means "look next
        # tick regardless", which is what re-enabling follow wants.
        self._live_fingerprint = None
        # Two counts, deliberately from different sources. `_live_events` is
        # what the account on screen holds and matches the number the liner
        # notes print; `_scan_events` is lines on disk, which is the only
        # thing a delta can honestly be computed from (the timeline drops
        # abandoned branches, so it is not a running total of the file).
        self._live_events = 0
        self._scan_events = 0
        self._live_new = 0
        self._live_updated_at = None
        self._live_reading = False
        self._live_ended = False
        # A fort DF has started writing that we are not showing. Set instead
        # of swapped to whenever the reader was not pinned when it appeared,
        # and then it stays an offer -- it never becomes automatic later.
        self._pending_fort = None
        # The label being switched TO, while that switch's read is in flight.
        self._switching_to = None
        # Whether the fort on screen was chosen by hand with `l`. A deliberate
        # choice outranks "follow whatever DF is writing": without this the
        # next tick would drag the reader straight back off the fort they
        # just picked, which is the same teleport the pause rule exists to
        # prevent.
        self._fort_pinned_by_hand = False

    def _source_for(self, log_path):
        """The source that owns `log_path`, or one wrapping it alone."""
        log_path = Path(log_path)
        for source in self.sources:
            if any(Path(f) == log_path for f in source["files"]):
                return source
        return {"key": f"file:{log_stem(log_path)}", "label": log_stem(log_path),
                "files": [log_path], "events": 0, "identity": {}}

    # -- layout ----------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            with SettledTabbedContent(id="panes"):
                # The sittings list lives in here and not beside the tabs: it
                # picks a sitting, and only this tab is about one. Beside
                # them it took a third of the screen from every fort-wide
                # view while doing nothing in any of them.
                with TabPane("Liner notes", id="tab-notes"):
                    with Horizontal():
                        yield ListView(id="sessions")
                        with VerticalScroll(id="notes-scroll"):
                            yield Static(id="liner-notes")
                # One sub-tab per chart, built from the CHARTS registry so a
                # new chart arrives as a new tab with no UI change (the open
                # slot the registry exists for). They shared one scrolling
                # pane until phase 19, which meant reading the seasons chart
                # was a journey past three others and every chart was 22 rows
                # tall however big the terminal was.
                with TabPane("Data", id="tab-data"):
                    yield Static(
                        "Fort-wide — every session in this log, not just the "
                        "one selected.",
                        id="scope-note",
                    )
                    with SettledTabbedContent(id="chart-tabs"):
                        # First, and not in the registry: it is walked through
                        # rather than looked at, so it is a widget with keys
                        # of its own, the way the Map is.
                        with TabPane("Chronicle", id="chart-tab-chronicle"):
                            yield ChroniclePanel(id="chronicle")
                        with TabPane("Nemesis", id="chart-tab-nemesis"):
                            yield NemesisPanel(id="nemesis")
                        with TabPane("Moods", id="chart-tab-moods"):
                            yield MoodsPanel(id="moods")
                        for key, title, _builder in charts_module.CHARTS:
                            with TabPane(title, id=f"chart-tab-{key}"):
                                yield from self._compose_chart_pane(key)
                # The third view: what the fortress IS, rather than what
                # happened to it. Fort-wide like Data, since a census of the
                # current state is not a property of one sitting. Built from
                # the Lua's sweep events rather than from things that
                # happened, because the logger is event-driven by design and
                # therefore captures change well and state not at all.
                #
                # Sub-tabs rather than one long page. The cemetery alone
                # scrolled fine; a second section of comparable length turns
                # the view into a document you have to travel through to
                # reach half of it, and the two answer different questions.
                # They are also dated by different sweeps, so stacking them
                # under one "as of" would have made one of the dates a lie.
                with TabPane("State of the fort", id="tab-state"):
                    with SettledTabbedContent(id="state-tabs"):
                        # Overview leads: it is the only section that answers
                        # "how is my fort" in one screen, and the only one
                        # that points at the others (its Estate block prints
                        # the cemetery's and the museum's own numbers rather
                        # than recomputing them).
                        with TabPane("Overview", id="tab-overview"):
                            with VerticalScroll(id="overview-scroll"):
                                yield Static(id="fort-overview")
                        with TabPane("The Depths", id="tab-depths"):
                            with VerticalScroll(id="depths-scroll"):
                                yield Static(id="fort-depths")
                        with TabPane("The Cemetery", id="tab-cemetery"):
                            with VerticalScroll(id="cemetery-scroll"):
                                yield Static(id="fort-cemetery")
                        with TabPane("The Bestiary", id="tab-bestiary"):
                            with VerticalScroll(id="bestiary-scroll"):
                                yield Static(id="fort-bestiary")
                        with TabPane("The Museum", id="tab-museum"):
                            with VerticalScroll(id="museum-scroll"):
                                yield Static(id="fort-museum")
                        # Last because it is the one that is not a page: the
                        # others scroll under the arrow keys, this one turns.
                        with TabPane("The Map", id="tab-map"):
                            yield FortMap(id="fort-map")
        # Footer-adjacent rather than inside a pane: what the app is doing
        # with the log is true of the whole app, not of the tab you happen to
        # be on, and it has to stay readable while you are three charts deep.
        yield Static(id="live-status")
        yield Footer(show_command_palette=False)

    def _compose_chart_pane(self, key):
        """One chart's pane: picker, chart, caption.

        Every pane gets a picker widget and most never show one -- whether a
        chart HAS series worth choosing between is a property of the built
        chart (`ChartData.picker`), and compose runs long before the fort has
        been read. Composing it hidden and revealing it in `_build_charts` is
        what lets the layout stay declarative; mounting a widget into a pane
        later, from a worker's paint, is the thing that has repeatedly gone
        wrong in this file.

        The caption sits OUTSIDE the horizontal row, so it spans the pane and
        stays put while the chart pans.
        """
        # What the chart found, said over it (charts.ChartData.says). Outside
        # the row for the same reason as the caption: it is read, not panned.
        yield Static("", id=f"chart-says-{key}", classes="chart-says")
        with Horizontal(classes="chart-body"):
            yield SeriesPicker(id=f"picker-{key}", classes="series-picker")
            # ScrollableContainer, not VerticalScroll: the latter is
            # overflow-x: hidden, which is exactly what we need here.
            yield ScrollableContainer(id=f"chart-{key}", classes="chart-scroll")
        yield Static("", id=f"chart-note-{key}", classes="chart-note")

    # -- data ------------------------------------------------------

    def on_mount(self):
        for key in charts_module.HIDDEN_UNTIL_DRAWN:
            self.query_one("#chart-tabs", TabbedContent).hide_tab(f"chart-tab-{key}")
        self.register_theme(BARD_THEME)
        self.theme = BARD_THEME.name
        self._fit_footer()
        self._load_source()
        self._warn_if_probably_a_fragment()
        # The fingerprint is taken NOW rather than left at None, so the first
        # tick after a load of an idle fort does nothing. Left unset, every
        # startup would spend a scan proving the file it just read had not
        # changed since it read it.
        self._live_fingerprint = live_module.fingerprint(self.log_path.parent)
        self.set_interval(live_module.POLL_SECONDS, self._live_tick)
        self.set_interval(live_module.TICK_SECONDS, self._paint_status)
        self._paint_status()

    def _warn_if_probably_a_fragment(self):
        """Say so when the log we opened looks like a piece of a bigger one.

        Logs written before sessions recorded their fort identity can't be
        grouped, so a fort split across files stays split -- and the newest
        piece is often a small autosave. Opening it is defensible (it IS the
        most recent activity) but silently showing 600 events of an 18,000
        event fort is how you conclude the tool is broken.

        This doesn't guess or auto-switch. It points at the discrepancy and
        leaves the choice where it belongs.
        """
        bigger = [s for s in self.sources
                  if s["events"] > max(self.source["events"] * 5, 100)
                  and s["key"] != self.source["key"]]
        if not bigger:
            return
        biggest = max(bigger, key=lambda s: s["events"])
        self.notify(
            f"Showing {self.source['label']} ({self.source['events']:,} events). "
            f"{biggest['label']} has {biggest['events']:,} — press L to switch.",
            title="This may be part of a larger log",
            timeout=12,
        )

    def _load_source(self, live=False, quiet=None):
        """(Re)read whatever source is selected and rebuild every tab.

        Paints the waiting state, then hands the actual reading to a thread
        worker. This used to do the whole load inline from `on_mount`, which
        meant Textual could not paint even the header until every builder had
        finished -- a black terminal with no way to tell a slow load from a
        hung one.

        The cost, measured on the 8-file / 27 MB / 91,820-event Dangledmines
        fort (warm file cache): ~3.3s in a cold process, of which ~1.4s is
        the read and ~1.1s is stage 4 paying for the first `lifelines`
        import. A reload in the same process is ~1.8s, those imports being
        already bought. An earlier version of this docstring claimed 13s;
        nothing here reproduces that, and it made the load look an order of
        magnitude more expensive than it measures.

        The worker is exclusive within the "load" group, so pressing `u`
        twice, or switching forts while one is still loading, cancels the
        load in flight instead of stacking two of them and letting whichever
        finished last win.

        `live` is a refresh of the fort already on screen, and skips the
        waiting paint entirely: the data is still there and still true, so
        blanking it for 1.8 seconds every ten would be a flash that costs
        the reader their place and buys nothing. A fort SWITCH is not a live
        refresh even when follow mode triggered it -- there the screen must
        be reset, because everything on it is about to become another fort's.

        `quiet` is a separate question from `live`, and conflating them was a
        bug: it suppresses the torn-line warnings, which is right for ANY
        read follow mode triggered -- including a fort switch, which reads a
        file DF is actively writing and is exactly where a half-written last
        line is most likely. Seen on the real logs, where a follow-triggered
        switch put a UserWarning through the middle of the running TUI.
        Defaults to `live`; the user-initiated loads (startup, `u`, `l`) stay
        loud, because for them nothing is coming along behind to fix it.
        """
        quiet = live if quiet is None else quiet
        self._live_reading = True
        # The one place the "new events" baseline is set, whatever kind of
        # load this is: we are about to read the fort as it stands, so
        # anything appended after this moment is what "new" means. Keeping
        # this in one place is what stops the count drifting -- an earlier
        # arrangement set it at three call sites and one of them was a
        # different number.
        self._scan_events = self.source.get("events", self._scan_events)
        if not live:
            self._paint_waiting()
        self._paint_status()
        self._load_worker(self.source, self.unremembered, live, quiet)

    def _paint_title(self):
        self.sub_title = describe_source(self.source)
        if self.unremembered:
            self.sub_title += "  ·  including unremembered history"

    def _fit_footer(self):
        # The race picker adds two keys of its own, which at 80 columns is
        # what it takes to push Quit off the end.
        self.query_one(Footer).compact = self.size.width < WIDE_SCREEN

    def _paint_waiting(self):
        """The screen as it looks the instant a load starts.

        Every pane says what it is waiting for, in its own words. A single
        shared "Loading…" would be the same information the frozen screen
        already gave, and the panes genuinely wait on different things --
        the charts on `lifelines`, the census on its sweeps.
        """
        self._paint_title()
        self.sessions = []
        self.pages = []
        self.current_text = ""
        self._indexes_ready = False
        # Emptied here AND recorded as empty: `_apply_sessions` decides
        # whether to rebuild the list by comparing against this, so leaving
        # the old rows recorded after clearing the widget would convince the
        # next load that the list it can no longer see is already correct.
        self._session_rows = []
        self.query_one("#sessions", ListView).clear()

        files = self.source["files"]
        count = f"{len(files)} log file" + ("" if len(files) == 1 else "s")
        self.query_one("#liner-notes", Static).update(Text(
            f"{describe_source(self.source)}\n\nReading {count} · {_total_size(files)}"
        ))
        for pane in ("#fort-overview", "#fort-depths", "#fort-cemetery",
                     "#fort-bestiary", "#fort-museum"):
            self.query_one(pane, Static).update(
                Text("The fort's census is still being read…"))
        self.places = None
        self.query_one("#fort-map", FortMap).clear()
        self.chronicle = None
        self.query_one("#chronicle", ChroniclePanel).clear()
        self.nemesis = None
        self.people = None
        self.query_one("#nemesis", NemesisPanel).clear()
        self.moods = None
        self.query_one("#moods", MoodsPanel).clear()
        for key, _title, _builder in charts_module.CHARTS:
            container = self.query_one(f"#chart-{key}", ScrollableContainer)
            container.remove_children()
            container.mount(Static("The fort's charts are still being built…"))
            self.query_one(f"#chart-note-{key}", Static).update("")
            self.query_one(f"#chart-says-{key}", Static).update("")
            picker = self.query_one(f"#picker-{key}", SeriesPicker)
            picker.display = False

    @work(thread=True, exclusive=True, group="load")
    def _load_worker(self, source, unremembered, live=False, quiet=False):
        """Read the fort in stages, painting each one as it lands.

        A thread rather than an async worker because every step is
        CPU-bound pandas work with no await points -- on the event loop it
        would block painting exactly as the old inline version did.

        The stage order is cheapest-useful-first, not arbitrary: the tab you
        land on is the Liner notes, and the charts (which cost the most,
        mostly importing `lifelines`) are the ones you have not looked at
        yet. Each stage checks for cancellation before it paints, so a
        superseded load can never overwrite the one that replaced it.
        """
        worker = get_current_worker()

        def paint(method, *args):
            """Run `method` on the main thread unless we've been superseded."""
            if worker.is_cancelled:
                return False
            self.call_from_thread(method, *args)
            return True

        try:
            # Stage 1 -- the read itself, which everything else waits on.
            # `quiet_torn_lines` only silences anything on a read follow mode
            # asked for, where the last line in the file is routinely
            # half-written and the warning would go to stderr through a
            # running TUI. The batch path keeps its warnings; see
            # bard/live.py.
            with live_module.quiet_torn_lines(quiet):
                fort = load_fort(source, include_abandoned=unremembered)
            timeline = fort["timeline"]
            sessions = load_timeline_sessions(timeline)
            pages = season_slices(timeline, _EMPTY_SESSION_EVENTS) or season_slices(timeline)
            if not paint(self._apply_sessions, sessions, pages, fort["dataframes"],
                         len(timeline), live):
                return

            # Stage 2 -- the indexes the account needs, then the account.
            #
            # Built from the whole fort, not per session. report_id and
            # unit_id are world-global, but a snapshot covering a fight
            # routinely lands in a different session than the fight, and a
            # unit's name is only recorded in the session it arrived or died
            # in -- so a per-session index silently drops most of the joins
            # the log already contains. See curate.curate().
            #
            # The artifact reads are whole-fort for a related reason: every
            # sitting re-reads the scenes it can still reach, so per session
            # the account would reprint the fort's whole back catalogue of
            # engravings. `later_reads` covers scenes whose commemoration
            # resolved in a LATER sitting than the one that read them -- the
            # account reports those where they were learned.
            indexes = {
                "attribution": build_report_attribution(timeline),
                "unit_names": build_unit_names(timeline),
                "first_read": build_artifact_scene_reads(timeline),
                "later_reads": build_artifact_commemoration_reads(timeline),
                "seasons": {season["q"]: season for season in build_seasons(timeline)},
            }
            if not paint(self._apply_indexes, indexes):
                return

            # Stage 3 -- the census. Whole-fort for a stronger reason than the
            # indexes above: a census describes the fort's CURRENT state, and
            # the sweeps that establish it are spread across every sitting
            # that ever ran. The Depths differs in one way worth noting: it
            # ACCUMULATES across sittings where the other three take the
            # newest sweep, because "where does this fort happen" is a
            # question about elapsed time.
            depths = build_depths(timeline)
            state = {
                "cemetery": build_cemetery(timeline),
                "museum": build_museum(timeline),
                "bestiary": build_bestiary(timeline),
                "overview": build_overview(timeline),
                "depths": depths,
                "places": build_places(timeline, indexes["attribution"], depths),
                "chronicle": build_chronicle(timeline),
                "nemesis": build_nemesis(timeline),
                "people": build_people(timeline),
                "moods": build_moods(timeline),
                "scans": scans(timeline, source["files"]),
            }
            if not paint(self._apply_fort_state, state):
                return

            # Stage 4 -- charts, last because they cost the most and are on
            # the tab you did not open. Built here rather than on the main
            # thread: `charts.build_all` is where `lifelines` is first
            # imported, which alone is ~2.6s.
            dataframes = fort["dataframes"]
            survival = build_survival_table(
                dataframes.get("arrivals"), dataframes.get("deaths"))
            paint(self._apply_charts, survival, charts_module.build_all(
                dataframes, survival))
        except Exception as error:
            # Without this the traceback would die inside the worker thread
            # and the panes would sit on their waiting text forever, which
            # reads as a hang rather than as the failure it is.
            paint(self._apply_error, error)

    # -- stages, each applied on the main thread --------------------

    def _apply_sessions(self, sessions, pages, dataframes, events_read, live=False):
        self.sessions = sessions
        self.pages = pages
        self.dataframes = dataframes
        self._live_events = events_read
        # The fort has been put away when its newest sitting carries an end
        # marker -- `split_sessions` sets `complete` from the `session_ended`
        # the Lua writes on world unload. Nothing else in the log says the
        # game is no longer running.
        self._live_ended = bool(sessions) and bool(sessions[-1]["complete"])

        # The rows this fort wants, as text. Compared against what is already
        # on screen rather than rebuilt unconditionally, because a live
        # refresh almost never changes them: a new row appears only when DF
        # reaches a new season, a few times an hour, while the
        # refresh runs every ten seconds. Rebuilding 23 identical rows on a
        # timer is not merely wasted work -- see `_replace_sessions` for what
        # it cost.
        self._paint_title()  # a live fort can reach a new year
        rows = [_season_row(page) for page in pages]
        if rows != self._session_rows:
            self._replace_sessions(rows)

        if not sessions:
            self.query_one("#liner-notes", Static).update(
                Text(f"No events found in {self.source['label']}."))
            return

        # On a live refresh the account already on screen stays there until
        # stage 2 replaces it with the re-curated one. It is the same
        # reasoning as skipping `_paint_waiting`: the reader is pinned to
        # this sitting, so replacing a page of prose with a progress line
        # for a quarter of a second is a flash and nothing more.
        if live:
            return

        # The count is the whole timeline, NOT the sum over the sittings
        # listed. `load_timeline_sessions` hides sittings that hold nothing
        # but their own markers (13 of 27 on this fort), and their events are
        # still read and still feed the fort-wide tabs. Summing the visible
        # sittings would report a smaller fort than the Data tab measures.
        told = f"{len(pages)} season" + ("" if len(pages) == 1 else "s")
        self.query_one("#liner-notes", Static).update(Text(
            f"{describe_source(self.source)}\n\n"
            f"✓ {events_read:,} events · {told}\n"
            f"Writing up the latest season…"
        ))

    def _replace_sessions(self, rows):
        """Rebuild the sittings list, in the two halves it has to be in.

        This is `_build_charts`' hazard in the other widget, and it reached a
        player before the pattern was recognised here: `ListView.clear()` is
        DEFERRED, so clearing and appending in one call leaves the old rows
        detached -- `parent is None` -- while the screen's cached spatial map
        still points at them. Textual's text-selection code then resolves a
        MouseDown to one of those orphans and does `container.region` on the
        `None` parent, which takes the app down. Clicking the sittings list
        during a refresh crashed the Bard exactly that way (2026-08-16).

        It was invisible before live follow for the same reason the chart
        version was: every rebuild used to be preceded by `_paint_waiting`,
        which had already cleared this list one refresh earlier.

        So: clear now, fill after a refresh. And the guard in `_fill_sessions`
        matters -- two loads in quick succession would otherwise queue two
        fills and stack one fort's rows on top of another's.
        """
        self._session_rows = rows
        self.query_one("#sessions", ListView).clear()
        self.call_after_refresh(self._fill_sessions, rows)

    def _fill_sessions(self, rows):
        if rows != self._session_rows:
            return  # a newer load has already claimed the list
        listing = self.query_one("#sessions", ListView)
        for row in rows:
            listing.append(ListItem(Label(row)))
        if rows:
            # Default to the latest season -- the one you just played.
            # Selecting it fires on_list_view_highlighted, which is why
            # `_show_session` has to tolerate being called before stage 2.
            listing.index = len(rows) - 1

    def _apply_indexes(self, indexes):
        self.attribution = indexes["attribution"]
        self.unit_names = indexes["unit_names"]
        self.first_read = indexes["first_read"]
        self.later_reads = indexes["later_reads"]
        self.seasons = indexes["seasons"]
        self._indexes_ready = True
        # Whichever season is selected now, which is not necessarily the
        # default -- the list has been clickable since stage 1.
        listing = self.query_one("#sessions", ListView)
        index = listing.index if listing.index is not None else len(self.pages) - 1
        self._show_session(index)

    def _apply_fort_state(self, state):
        self.cemetery = state["cemetery"]
        self.museum = state["museum"]
        self.bestiary = state["bestiary"]
        self.overview = state["overview"]
        self.depths = state["depths"]
        self.places = state["places"]
        self.query_one("#fort-map", FortMap).show_places(
            self.places, self.source["label"])
        self.chronicle = state["chronicle"]
        self.nemesis = state["nemesis"]
        self.people = state["people"]
        self.query_one("#chronicle", ChroniclePanel).show_chronicle(
            self.chronicle, self.source["label"])
        self.query_one("#nemesis", NemesisPanel).show_nemesis(
            self.nemesis, self.bestiary, self.source["label"])
        self.moods = state["moods"]
        self.scans = state["scans"]
        self.query_one("#moods", MoodsPanel).show_moods(
            self.moods, self.source["label"])
        self._refresh_mark()
        self._build_fort_state()

    def _apply_charts(self, survival, built):
        self.survival = survival
        self._build_charts(built)
        # The last stage, so this is where a read is finished -- including a
        # fort with no chartable data at all, which still lands here.
        self._read_finished()

    def _apply_error(self, error):
        self.query_one("#liner-notes", Static).update(
            Text(f"Could not read {self.source['label']}:\n\n{error}")
        )
        self._read_finished()

    def _read_finished(self):
        """Whatever the read was, it is over: stop saying it is happening."""
        self._live_reading = False
        self._switching_to = None
        self._live_new = 0
        self._live_updated_at = time.monotonic()
        self._paint_status()

    # -- live follow -----------------------------------------------
    #
    # The rule the whole feature turns on: a refresh is only allowed while
    # the reader is pinned to the live edge. A rebuild is destructive by
    # construction -- it clears the sittings list, re-selects the newest,
    # and destroys and re-mounts every chart widget -- so doing it under a
    # reader who has navigated somewhere would take them off it every ten
    # seconds. Pausing is deliberately cheaper than reconciling widget state
    # in place, and it is also the more honest thing to show.

    def _is_pinned(self):
        """Whether live may repaint: latest season, nothing filtered.

        Compared as sets rather than tracked with a "the user touched
        something" flag, and that is not a style choice. `_build_picker`
        re-ticks every option programmatically on every rebuild, so a flag
        fed by SelectionList's changed message would latch on the app's own
        repaint and pause live permanently -- while looking entirely correct
        in review. The set comparison also gives the resume gesture for
        free: tick everything back on and you are pinned again.
        """
        if not self.pages:
            return True  # nothing yet to be off the edge of
        try:
            listing = self.query_one("#sessions", ListView)
        except NoMatches:
            return True
        if listing.index is not None and listing.index != len(self.pages) - 1:
            return False
        for key, _title, _builder in charts_module.CHARTS:
            try:
                picker = self.query_one(f"#picker-{key}", SeriesPicker)
            except NoMatches:
                continue
            # A hidden picker has nothing to choose between, so it can never
            # be "filtered" -- only the ones actually offered to the reader
            # count against being pinned.
            if picker.display and len(picker.selected) != picker.option_count:
                return False
        return True

    def _load_in_flight(self):
        # Only reads: writing the Codex must not hold up the live view.
        return any(worker.is_running for worker in self.workers
                   if worker.group == "load")

    def _live_mode(self):
        """Which status the bar is in. Precedence is documented on
        `live.status_line`; this is the only place that can decide it,
        because it is the only place that can see whether we are pinned."""
        if not self.following:
            return "off"
        if self._switching_to:
            return "switching"
        if self._live_reading:
            return "reading"
        pinned = self._is_pinned()
        if not pinned:
            return "paused_pending" if self._pending_fort else "paused"
        if self._pending_fort:
            return "live_pending"
        if self._live_ended:
            return "ended"
        if live_module.is_idle(self.source.get("modified"), time.time()):
            return "idle"
        return "live"

    def _paint_status(self):
        try:
            bar = self.query_one("#live-status", Static)
        except NoMatches:
            return
        mode = self._live_mode()
        age = (None if self._live_updated_at is None
               else time.monotonic() - self._live_updated_at)
        pending = self._switching_to or (
            self._pending_fort["label"] if self._pending_fort else "")
        line = live_module.status_line(live_module.LiveState(
            mode=mode,
            events=self._live_events,
            new_events=self._live_new,
            pending_fort=pending,
            age_seconds=age,
            last_write=self.source.get("modified"),
        ))
        bar.update(Text(line, style=self._STATUS_COLOURS.get(mode, "#8a7a5a")))

    # Dim for everything that is not currently following, bright for the two
    # states where something is actually happening to the screen.
    _STATUS_COLOURS = {
        "live": "#d8c9a3",
        "reading": "#d8c9a3",
        "switching": "#d8c9a3",
        "live_pending": "#d8c9a3",
        "paused": "#8a7a5a",
        "paused_pending": "#8a7a5a",
        "ended": "#8a7a5a",
        "idle": "#8a7a5a",
        "off": "#6a5a3a",
    }

    def _live_tick(self):
        """Ten seconds have passed. Usually this does nothing, on purpose.

        The order here is the cost order. A `stat()` per log file gates
        everything else, so a fort nobody is playing costs a few syscalls
        every ten seconds forever -- which is what makes follow mode
        defensible as a default. Only once the directory has actually grown
        do we pay the 0.05s scan, and only if the reader is pinned do we pay
        the ~1.8s rebuild.
        """
        if not self.following:
            return
        # A read still in flight means the last tick's work has not landed.
        # Starting another would cancel it (the worker is exclusive), so a
        # fort slower than its own poll would rebuild forever and never
        # paint. Skipping degrades it to back-to-back rebuilds instead.
        if self._load_in_flight():
            return

        seen = live_module.fingerprint(self.log_path.parent)
        if seen == self._live_fingerprint:
            return
        self._live_fingerprint = seen

        sources = list_log_sources(self.log_path.parent)
        if not sources:
            return
        self.sources = sources

        # Re-resolve our own fort rather than trusting the dict we hold: a
        # new session file is a new member of the group, so the source's file
        # list and event count both move while the key stays put.
        current = next((s for s in sources if s["key"] == self.source["key"]),
                       None)
        if current is None:
            # The fort we were reading is no longer offered -- it regrouped
            # under a new identity, or its files were moved out from under
            # us. Nothing to follow, so leave the account alone and let the
            # next tick (or `l`) sort it out.
            self._paint_status()
            return
        self.source = current

        pinned = self._is_pinned()
        newest = max(sources, key=lambda s: s["modified"])
        if newest["key"] != current["key"]:
            if pinned and not self._fort_pinned_by_hand:
                self._switch_to(newest)
                return
            # Offered rather than taken. Once offered it stays an offer: a
            # swap the reader was not pinned for must never become automatic
            # later, or resuming would teleport them to a fort they never
            # asked to see.
            self._pending_fort = newest

        new = current["events"] - self._scan_events
        if new <= 0:
            self._paint_status()
            return
        self._live_new = new
        if pinned:
            self._load_source(live=True)
        else:
            self._paint_status()

    def _switch_to(self, source):
        """Follow a fort DF has started writing instead of this one."""
        self.source = source
        self._pending_fort = None
        self._fort_pinned_by_hand = False
        self._switching_to = source["label"]
        self._live_new = 0
        # NOT a live refresh -- everything on screen is about to belong to
        # another fort, so the waiting paint is exactly right here -- but
        # still a quiet one: this reads a file DF is writing to right now,
        # which is the likeliest place of all to catch a half-written line.
        self._load_source(quiet=True)

    def action_toggle_follow(self):
        """`f`, which means four different things and only one at a time.

        off        -> follow.
        paused     -> resume: back to the newest sitting, every series ticked.
        pending    -> take the fort DF is writing (the second `f`).
        following  -> stop.

        Resuming and accepting a swap are separated on purpose. Resuming
        rebuilds the fort you were READING; only the next press moves you to
        another one. That is the whole of "resuming must not teleport you",
        and it is why an offer outlives the resume that ignored it.
        """
        if not self.following:
            self.following = True
            # Forget the gate so the next tick looks properly, rather than
            # comparing against whatever the directory looked like when
            # follow was switched off.
            self._live_fingerprint = None
            self._paint_status()
            self._live_tick()
            return

        if not self._is_pinned():
            self._resume()
            return

        if self._pending_fort is not None:
            self._switch_to(self._pending_fort)
            return

        self.following = False
        self._paint_status()

    def _resume(self):
        """Back to the live edge: newest sitting, every series shown."""
        for key, _title, _builder in charts_module.CHARTS:
            try:
                picker = self.query_one(f"#picker-{key}", SeriesPicker)
            except NoMatches:
                continue
            if picker.display and len(picker.selected) != picker.option_count:
                picker.select_all()
        if self.pages:
            self.query_one("#sessions", ListView).index = len(self.pages) - 1
        # Rebuild immediately rather than waiting up to ten seconds for the
        # next tick: `f` was a request to see what has happened since, and
        # the count in the bar has already promised there is something.
        if self._live_new:
            self._load_source(live=True)
        else:
            self._paint_status()

    def action_toggle_unremembered(self):
        """Show or hide the playthroughs a later reload discarded.

        Reloads the source rather than filtering what's already loaded: the
        survival table, the charts and the report/name indexes are all built
        from the timeline, so including abandoned events has to happen at
        the read, not after it.
        """
        self.unremembered = not self.unremembered
        self._load_source()

    def action_pick_log(self):
        if not self.sources:
            self.notify("No other logs found beside this one.")
            return

        def switch(source):
            if source is not None and source["key"] != self.source["key"]:
                self.source = source
                # Chosen by hand, so follow mode stops choosing: it keeps
                # refreshing THIS fort, and a fort DF starts writing becomes
                # an offer rather than a swap. Without this the next tick
                # would drag the reader off the fort they just picked.
                self._fort_pinned_by_hand = True
                self._pending_fort = None
                self._load_source()

        self.push_screen(LogPicker(self.sources, self.source["key"]), switch)

    def _build_charts(self, built):
        """Replace every chart. `built` comes from the worker thread -- see
        `_load_worker` stage 4 for why they aren't computed here -- and is
        keyed by CHARTS key, with None for a chart this fort has no data for.

        Clearing first matters: this runs again on every fort switch, and
        mounting without removing appends the new fort's chart BELOW the old
        one, leaving the previous fort's data at the top of the pane. It
        looked correct until logs became switchable, because the container
        was only ever built once into an empty pane.

        The removal and the mount are a refresh apart, and that is the part
        that is load-bearing rather than tidy. `remove_children()` is
        DEFERRED, so mounting in the same call leaves the container holding
        two widgets with id `panel-<key>` -- the one on its way out and the
        one just arriving -- and the outgoing one, whose message pump has
        already stopped, is the one `query_one` finds. Drawing into it posts
        messages nothing will ever read, and the screen wedges: not an
        exception, not a wrong chart, just an app that stops repainting.

        This was invisible until live refresh existed, because every rebuild
        used to be preceded by `_paint_waiting`, which had already swapped
        the old panel for a placeholder one cycle earlier. Skipping that
        paint is exactly what phase 20 does while pinned, so the latent bug
        became a reachable one.
        """
        for key, _title, _builder in charts_module.CHARTS:
            self.query_one(f"#chart-{key}", ScrollableContainer).remove_children()
        self.call_after_refresh(self._mount_charts, built)

    def _mount_charts(self, built):
        """The second half of `_build_charts`, once the old panels are gone."""
        for key, _title, _builder in charts_module.CHARTS:
            container = self.query_one(f"#chart-{key}", ScrollableContainer)
            chart = built.get(key)
            if key in charts_module.HIDDEN_UNTIL_DRAWN:
                strip = self.query_one("#chart-tabs", TabbedContent)
                (strip.hide_tab if chart is None else strip.show_tab)(
                    f"chart-tab-{key}")
            if chart is not None and chart.other and self._read_other:
                chart = chart.other
            if chart is None:
                container.mount(Static(
                    "Nothing to draw here yet — this fort's log holds no "
                    "events of the kind this chart is made of."))
                self._set_chart_note(key, "")
                self.query_one(f"#chart-says-{key}", Static).update("")
                self._build_picker(key, None)
                continue
            panel = ChartPanel(chart, classes="chart", id=f"panel-{key}")
            container.mount(panel)
            self._set_chart_note(key, chart.note or "")
            self.query_one(f"#chart-says-{key}", Static).update(Text(chart.says or ""))
            self._build_picker(key, chart, panel)

    def action_read_other(self):
        """Switch a chart with two readings to the other one."""
        for key, _title, _builder in charts_module.CHARTS:
            try:
                panel = self.query_one(f"#panel-{key}", ChartPanel)
            except NoMatches:
                continue
            if panel._chart.other is None:
                continue
            self._read_other = not self._read_other
            picker = self.query_one(f"#picker-{key}", SeriesPicker)
            ticked, at = set(picker.selected), picker.highlighted
            panel.read_as(panel._chart.other)
            self._build_picker(key, panel._chart, panel, ticked)
            picker.highlighted = at

    def _set_chart_note(self, key, text):
        self.query_one(f"#chart-note-{key}", Static).update(Text(text))

    def _build_picker(self, key, chart, panel=None, ticked=None):
        """Fill (or hide) a chart's series picker.

        Every series is ticked, unless `ticked` carries over what the reader
        had chosen in the chart's other reading. A chart that opens with half its data
        already filtered out is a chart that lies by default: the reader has
        to notice a caption to learn that the fort holds more than this. The
        clutter of thirty curves is a true thing about the fort, and the
        picker is how you cut it down deliberately.
        """
        picker = self.query_one(f"#picker-{key}", SeriesPicker)
        picker.clear_options()
        if chart is None or not chart.picker or not chart.series:
            picker.display = False
            return

        picker.display = True
        picker.two_readings = chart.other is not None
        picker.styles.width = PICKER_WIDTH
        picker.border_title = f"{chart.picker} ({len(chart.series)})"
        options = []
        for index, series in enumerate(chart.series):
            colour = charts_module.SERIES_COLOURS[index % len(charts_module.SERIES_COLOURS)]
            swatch = Text("● ", style=f"rgb({colour[0]},{colour[1]},{colour[2]})")
            # The dot is the legend entry and the name beside it is what
            # keeps identity from being colour-alone -- which matters most
            # exactly when there are more races than colours.
            #
            # The name is truncated HERE rather than left to the widget,
            # which clips the end of the line: "forgotten beast n=11" became
            # "forgotten beas…", losing the count. The count is the reason
            # the list is in this order, so it is the part that has to
            # survive a narrow panel.
            name = _shorten(series.get("name", series["key"]), PICKER_NAME_WIDTH)
            label = Text.assemble(swatch, name.ljust(PICKER_NAME_WIDTH),
                                  (f" {series.get('tail') or 'n=' + str(series.get('n', '?'))}",
                                   "dim"))
            options.append(Selection(label, series["key"],
                                     ticked is None or series["key"] in ticked))
        picker.add_options(options)
        self._apply_picker(key, panel)

    def _apply_picker(self, key, panel=None):
        """Draw the panel with whatever the picker currently has ticked.

        `panel` is passed while a rebuild is in flight, when looking it up by
        id would find the outgoing one -- see `_build_charts`. Every other
        caller is an event on a settled screen, where the lookup is right.
        """
        try:
            if panel is None:
                panel = self.query_one(f"#panel-{key}", ChartPanel)
            picker = self.query_one(f"#picker-{key}", SeriesPicker)
        except NoMatches:
            return
        if not picker.display:
            return
        selected = set(picker.selected)
        panel.show_only(selected)

        chart = panel._chart
        total = len(chart.series)
        parts = [f"{len(selected)} of {total} {chart.picker} shown."]
        if len(selected) > len(charts_module.SERIES_COLOURS):
            # Said plainly rather than hidden, because the alternative --
            # inventing a ninth hue -- produces two curves a reader cannot
            # tell apart and no warning that they can't.
            parts.append(
                f"Colours repeat past {len(charts_module.SERIES_COLOURS)} curves; "
                "untick some to tell them apart.")
        if chart.note:
            parts.append(chart.note)
        self._set_chart_note(key, "  ".join(parts))

    def on_selection_list_selected_changed(self, event):
        """A race was ticked or unticked -- redraw that chart."""
        picker_id = event.selection_list.id or ""
        if not picker_id.startswith("picker-"):
            return
        self._apply_picker(picker_id[len("picker-"):])

    # Columns of chrome around a pane's text: #panes' border, the pane's own
    # padding, and the vertical scrollbar. The liner notes pay for the
    # sittings list as well. Every one of those is a known width, which is
    # what makes this derivable at all -- see _pane_width.
    PANE_CHROME = 8

    def _pane_width(self, tab=None):
        """Columns a pane has for text, for wrapping the crest headings.

        Derived from the terminal rather than measured off the widgets, which
        is the opposite of the obvious choice and was arrived at the hard way.
        Measuring looks more robust and is not, for two reasons:

        * only panes on the ACTIVE tab report a size at all -- an inactive
          TabPane's widgets are all zero -- so the fort sections cannot
          measure themselves while the liner notes are showing;
        * a pane reports 56 columns before its vertical scrollbar appears and
          54 after, and the scrollbar appears BECAUSE the content overflows.
          Measuring while composing that content always reads the roomier of
          the two, so the heading is wrapped two columns wider than the pane
          it lands in -- and two columns is all it takes.

        The terminal's own width has neither problem. PANE_CHROME is exact
        and pinned by test_crest_layout, which fails if the CSS drifts.

        `tab` is the outer tab being composed for, defaulting to the open one.
        Pages are composed while another tab is showing, so callers that
        know which they are writing say so.
        """
        if tab is None:
            tab = self.query_one("#panes", TabbedContent).active
        beside = SESSIONS_WIDTH if tab == "tab-notes" else 0
        return (self.size.width - self.PANE_CHROME - beside) or None

    def _build_fort_state(self):
        # rich Text rather than markup, same as the liner notes: DF's own
        # strings carry brackets Textual would try to parse -- and a
        # tombstone's epitaph and an artifact's engraving are both DF's,
        # verbatim.
        label = describe_source(self.source)
        width = self._pane_width("tab-state")
        state = fort_state_module
        for pane, page in (
                ("#fort-overview", state.render_overview_page(
                    self.overview, label, self.cemetery, self.museum, width=width)),
                ("#fort-depths", state.render_depths_page(
                    self.depths, label, width=width)),
                ("#fort-cemetery", state.render_cemetery_page(
                    self.cemetery, label, width=width)),
                ("#fort-bestiary", state.render_bestiary_page(
                    self.bestiary, label, width=width)),
                ("#fort-museum", state.render_museum_page(
                    self.museum, label, width=width))):
            self.query_one(pane, Static).update(Text(phrasing.hang(page, width)))

    def _show_session(self, index):
        # The sittings list is populated in stage 1 but the indexes it needs
        # arrive in stage 2, and selecting a row fires
        # on_list_view_highlighted immediately. Rendering anyway would print
        # an account with every fighter unnamed and every joined report
        # unattributed -- which looks like a finished account rather than an
        # early one. Stage 2 calls this again for whatever is selected then.
        if not self._indexes_ready:
            return
        # Quitting removes the panes before the queue is empty, so a row
        # highlighted by the last repaint can be told to a screen that has
        # already gone. Asked of the app and not caught as NoMatches, so a
        # pane that is missing while the app runs still says so.
        if not self.is_running:
            return
        if not (0 <= index < len(self.pages)):
            return
        moved = index != self._session_index
        # Remembered so a resize can re-wrap the heading it is under.
        self._session_index = index
        page = self.pages[index]
        season = self.seasons.get(page["q"])
        width = self._pane_width("tab-notes")
        name = _season_row(page)
        if self.detailed or season is None:
            entries = curate_module.curate(
                page["events"], self.attribution, self.unit_names,
                self.first_read, self.later_reads)
            title = f"Every event of {name}"
            under = curate_module.tally(curate_module.summarize(page["events"]))
            self.current_text = curate_module.render(entries, title)
            body = phrasing.hang(curate_module.render(entries), width)
        else:
            title = f"The Bard sings of {name}"
            under = notes_module.compose(season)["gist"]
            self.current_text = notes_module.render(season)
            body = notes_module.render(season, width, heading=False)
        # The marker keeps an account that includes discarded history from
        # overwriting the one that does not.
        self._current_stem = (
            f"{_slug(self.source['label'])}_{page['year']}-{page['q'] % 4 + 1}"
            f"-{page['season']}" + ("_full-log" if self.detailed else "")
            + ("_unremembered" if self.unremembered else ""))

        # The crest is added HERE and not in the renderers, whose output is
        # what 'c' copies, what 's' writes and what the bard prompt wraps. A
        # scroll drawn into that goes into an LLM's context as five lines of
        # box-drawing noise before the account it is supposed to read.
        # current_text stays the clean account; the picture is for the screen.
        heading = crests.beside("bard", [title, "=" * len(title), under], width=width)
        shown = "\n".join(heading) + "\n\n" + body.lstrip("\n")
        if moved:
            self.query_one("#notes-scroll", VerticalScroll).scroll_home(animate=False)
        # rich Text rather than markup: DF's own report strings contain
        # brackets and other characters Textual would try to parse.
        self._notes_shown = shown
        self.query_one("#liner-notes", Static).update(Text(shown))

    def on_chronicle_panel_go(self, event: ChroniclePanel.Go):
        """Show the moment picked on the Chronicle in the notes or the map."""
        if event.where == "map":
            self._open_map(event.first_q, event.last_q)
        else:
            self._open_notes(event.start, event.end)

    def on_nemesis_panel_go(self, event: NemesisPanel.Go):
        """Show one killer's work on the Chronicle, the map or the notes, or
        its own page in the Bestiary."""
        row = event.row
        if event.where == "chronicle":
            self.query_one("#chronicle", ChroniclePanel).mark(row, event.name)
            self.query_one("#chart-tabs", TabbedContent).active = "chart-tab-chronicle"
        elif event.where == "map":
            self._open_map(min(row["seasons"]), max(row["seasons"]))
        elif event.where == "notes":
            self._open_notes(*row["worst"])
        else:
            self._open_state("tab-bestiary")
            self.call_after_refresh(self.call_after_refresh, self._scroll_bestiary_to,
                                    self.bestiary["beasts"][event.beast]["name"])

    def on_moods_panel_go(self, event: MoodsPanel.Go):
        self._open_notes(event.tick, event.tick)

    def _refresh_mark(self):
        """Keep a killer marked on the Chronicle counted up to date."""
        panel = self.query_one("#chronicle", ChroniclePanel)
        marked = panel.view.marked
        if marked:
            rows = nemesis_module.rows_of(self.nemesis) if self.nemesis else []
            row = next((row for row in rows if row["key"] == marked["key"]), None)
            panel.mark(row, marked["name"], follow=False)

    def _open_state(self, tab):
        self.query_one("#state-tabs", TabbedContent).active = tab
        self.query_one("#panes", TabbedContent).active = "tab-state"

    def _scroll_bestiary_to(self, name):
        if not self.is_running:
            return
        page = str(self.query_one("#fort-bestiary", Static).render())
        for at, line in enumerate(page.split("\n")):
            # A long name is wrapped, so its first line only begins it.
            if line.startswith("  ◆ ") and f"{name},".startswith(line[4:].strip()):
                self.query_one("#bestiary-scroll", VerticalScroll).scroll_to(
                    y=at, animate=False)
                return

    def _open_map(self, first_q, last_q):
        self.query_one("#fort-map", FortMap).show_seasons(first_q, last_q)
        self._open_state("tab-map")

    def _open_notes(self, start, end):
        index = self._season_telling(start, end)
        if index is None:
            self.notify("The liner notes have nothing from that season.")
            return
        self.query_one("#panes", TabbedContent).active = "tab-notes"
        listing = self.query_one("#sessions", ListView)
        if listing.index != index:
            listing.index = index
        # Two refreshes: the list says it moved, then the page is laid out.
        self.call_after_refresh(self.call_after_refresh,
                                self._scroll_notes_to, start)

    def _season_telling(self, start, end):
        """The season that tells most of a stretch: its deaths, then anything."""
        best, most = None, (0, 0)
        for index, page in enumerate(self.pages):
            if page["end_tick"] < start or page["start_tick"] > end:
                continue
            events = page["events"]
            inside = events[events["absolute_tick"].between(start, end)]
            told = (int((inside["event_type"] == "unit_death").sum()), len(inside))
            if told > most:
                best, most = index, told
        return best

    def _scroll_notes_to(self, tick):
        """Bring a season's heading to the top, when the full log is showing."""
        if not self.is_running:
            return
        season = SEASONS[tick % TICKS_PER_YEAR * 4 // TICKS_PER_YEAR]
        heading = f"{season}, year {tick // TICKS_PER_YEAR}"
        for row, line in enumerate(self._notes_shown.split("\n")):
            if line.startswith("──") and heading in line.lower():
                self.query_one("#notes-scroll", VerticalScroll).scroll_to(
                    y=row, animate=False)
                return

    def on_list_view_highlighted(self, event: ListView.Highlighted):
        if event.list_view.id == "sessions" and event.list_view.index is not None:
            self._show_session(event.list_view.index)

    def on_resize(self, event):
        """Re-wrap the crest headings against the new pane width.

        Only the headings need this. Everything else on these pages is
        written to a fixed measure and scrolls or pans when it does not fit,
        but a heading is composed against a drawing sitting in the first 19
        columns, so the width it was wrapped at has to be the width it is
        shown at. Without this, widening the terminal leaves the heading
        broken across two rows and narrowing it puts the second row back
        through the drawing.

        Cheap enough to do on every resize: it re-renders text that is
        already in memory, and does not re-read the log.
        """
        self._fit_footer()
        if not self._indexes_ready:
            return
        self._build_fort_state()
        if self._session_index is not None:
            self._show_session(self._session_index)

    # The two panes that hold sub-tabs instead of content, and the sub-tab
    # each falls back to before its nested tabs have mounted. Neither can
    # take the focus itself, so activating one has to be forwarded -- see
    # _focus_pane.
    _NESTED_TABS = {
        "tab-state": ("#state-tabs", "tab-overview"),
        "tab-data": ("#chart-tabs", "chart-tab-chronicle"),
    }

    # Which widget owns the arrow keys once a given pane is showing.
    #
    # On a chart tab that is the chart's own scroller -- except the survival
    # tab, where it is the race picker: the picker is the only thing on that
    # screen you can act on, and a chart that fits needs no arrows at all.
    _PANE_FOCUS = {
        "tab-overview": "#overview-scroll",
        "tab-depths": "#depths-scroll",
        "tab-cemetery": "#cemetery-scroll",
        "tab-bestiary": "#bestiary-scroll",
        "tab-museum": "#museum-scroll",
        "tab-map": "#fort-map",
        **{f"chart-tab-{key}": f"#chart-{key}"
           for key, _title, _builder in charts_module.CHARTS},
        "chart-tab-survival": "#picker-survival",
        "chart-tab-wealth": "#picker-wealth",
        "chart-tab-chronicle": "#chronicle",
        "chart-tab-nemesis": "#nemesis",
        "chart-tab-moods": "#moods",
    }

    # Every sub-tab, mapped back to the outer pane and the nested tab strip
    # that owns it. Derived rather than written out, so a new chart cannot
    # arrive with a tab and no answer to "is this pane on screen".
    _PARENT_TABS = {
        **{pane: ("tab-state", "#state-tabs")
           for pane in ("tab-overview", "tab-depths", "tab-cemetery",
                        "tab-bestiary", "tab-museum", "tab-map")},
        **{f"chart-tab-{key}": ("tab-data", "#chart-tabs")
           for key, _title, _builder in charts_module.CHARTS},
        "chart-tab-chronicle": ("tab-data", "#chart-tabs"),
        "chart-tab-nemesis": ("tab-data", "#chart-tabs"),
        "chart-tab-moods": ("tab-data", "#chart-tabs"),
    }

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated):
        """Hand the arrow keys to whatever the open tab is showing.

        Without this, focus stays on the session list, which binds up/down --
        so on the Data tab the arrows changed the selected session instead of
        moving around the charts. On the notes tab picking a session *is* the
        navigation, so focus goes back to the list there.

        This fires for the nested TabbedContents as well as the outer one,
        and the two need opposite treatment: activating an inner sub-tab
        names its own scroller, while activating "Data" or "State of the
        fort" from outside names a pane that holds no content at all -- so
        those cases have to be forwarded to whichever sub-tab is currently
        open, or the arrow keys would silently keep driving the session list.
        """
        # After the refresh rather than during it. Activating a tab mounts
        # its content, and this handler can run before that mount finishes --
        # at which point the scroller does not exist yet and focusing it
        # raised NoMatches out of an event handler, which takes the whole app
        # down. Deferring means the pane is there by the time we look, so the
        # arrow keys actually land where they should; the guards below are
        # what stops a miss from being fatal if it ever happens anyway.
        self.call_after_refresh(self._focus_pane, event.pane.id)

    def _pane_is_showing(self, pane_id):
        """Whether `pane_id` is the pane actually on screen right now.

        Needed because the focus is deferred, and a deferred call can arrive
        after you have moved on. That matters more than it sounds: focusing a
        widget inside an INACTIVE TabPane makes Textual activate that tab, so
        a stale callback does not merely focus the wrong thing -- it drags the
        view back to a tab you already left. Switching to the liner notes
        while a queued focus for the fort overview was still pending put the
        fort overview back on screen, which looked like the tab click being
        ignored. Dropping the stale call is this method's whole job.
        """
        try:
            outer = self.query_one("#panes", TabbedContent).active
        except NoMatches:
            return False
        parent = self._PARENT_TABS.get(pane_id)
        if parent is None:
            return outer == pane_id
        # A sub-tab: its own pane has to be open AND it has to be the open
        # one within it.
        outer_id, tabs = parent
        if outer != outer_id:
            return False
        try:
            return self.query_one(tabs, TabbedContent).active == pane_id
        except NoMatches:
            return False

    def _focus_pane(self, pane_id):
        if pane_id in self._NESTED_TABS:
            tabs, fallback = self._NESTED_TABS[pane_id]
            try:
                active = self.query_one(tabs, TabbedContent).active
            except NoMatches:
                active = ""
            # `active` is empty until the nested tabs have mounted, which is
            # the case on the very first activation.
            pane_id = active or fallback
        if not self._pane_is_showing(pane_id):
            return
        try:
            self.query_one(self._PANE_FOCUS.get(pane_id, "#sessions")).focus()
        except NoMatches:
            # Nothing to focus yet. The arrow keys keep driving the session
            # list for one more keystroke, which is a small wrong thing;
            # crashing on a tab click is a large one.
            pass

    # -- actions ---------------------------------------------------

    def action_toggle_detail(self):
        """Swap the season's notes for every event it held, and back."""
        self.detailed = not self.detailed
        self.query_one("#panes", TabbedContent).active = "tab-notes"
        if self._session_index is not None:
            self._show_session(self._session_index)
        self.query_one("#notes-scroll", VerticalScroll).scroll_home(animate=False)

    def _no_notes_yet(self):
        """True (having said so) when there is nothing to copy or save.

        These three used to return silently. That was fine when the notes
        existed by the time you could press a key; now the app is usable
        while the account is still being curated, and a key that does
        nothing at all reads as a broken binding.
        """
        if self.current_text:
            return False
        self.notify("The liner notes are still being curated — one moment.")
        return True

    def action_copy_log(self):
        if self._no_notes_yet():
            return
        self.copy_to_clipboard(self.current_text)
        self.notify("Liner notes copied to clipboard.")

    def action_copy_prompt(self):
        if self._no_notes_yet():
            return
        self.copy_to_clipboard(build_prompt(self.current_text))
        self.notify("Notes + bard prompt copied — paste into any LLM.")

    def action_open_codex(self):
        """Write everything known about this fort as a web page, and open it."""
        if self.places is None or self.survival is None:
            self.notify("This fort is still being read — one moment.")
            return
        if self._codex_writing:
            return
        self._codex_writing = True
        self.notify("Writing the Engraving — it opens in your browser when done.")
        remembered = "_unremembered" if self.unremembered else ""
        # Gathered here and not in the thread, so a live refresh landing
        # halfway cannot put two readings of the fort on one page.
        self._codex_worker(
            OUTPUT_DIR / f"{_slug(self.source['label'])}_engraving{remembered}.html",
            {"source": self.source, "pages": self.pages,
             "seasons": self.seasons, "events": self._live_events, "dataframes": self.dataframes,
             "survival": self.survival, "cemetery": self.cemetery,
             "museum": self.museum,
             "bestiary": self.bestiary, "overview": self.overview,
             "places": self.places, "chronicle": self.chronicle,
             "nemesis": self.nemesis, "people": self.people,
             "moods": self.moods, "scans": self.scans,
             "indexes": {"attribution": self.attribution,
                         "unit_names": self.unit_names,
                         "first_read": self.first_read,
                         "later_reads": self.later_reads}})

    @work(thread=True, group="codex")
    def _codex_worker(self, path, known):
        """A thread because it curates every season, seconds on a big fort."""
        worker = get_current_worker()
        try:
            written, error = codex_module.write_codex(
                codex_module.build_codex(**known), path), None
        except Exception as problem:
            # Said on screen: from a thread it would otherwise vanish.
            written, error = None, problem
        if not worker.is_cancelled:
            self.call_from_thread(self._codex_written, written, error)

    def _codex_written(self, path, error):
        self._codex_writing = False
        if error is not None:
            self.notify(f"Could not write the Engraving: {error}", severity="error")
            return
        self.open_url(path.as_uri())
        self.notify(f"Opened {path.name}, saved in {OUTPUT_DIR}")

    def action_save(self):
        if self._no_notes_yet():
            return
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        stem = self._current_stem
        notes_path = OUTPUT_DIR / f"{stem}_liner_notes.txt"
        prompt_path = OUTPUT_DIR / f"{stem}_bard_prompt.txt"
        notes_path.write_text(self.current_text, encoding="utf-8")
        prompt_path.write_text(build_prompt(self.current_text), encoding="utf-8")
        self.notify(f"Saved {notes_path.name} and its prompt to {OUTPUT_DIR}")


# Events that mean "the logger was running", not "something happened in the
# fort". A session containing only these is a stub.
_EMPTY_SESSION_EVENTS = frozenset({
    "session_started", "session_ended", "world_saved", "bard_requested",
    "report_attribution",
})


def load_timeline_sessions(timeline):
    """The sessions worth offering in the picker.

    Reloading the Lua script starts a new session, so a stretch of
    development leaves behind a run of 1-2 event stubs -- 13 of 27 sessions
    on the Dangledmines fort, each holding nothing but its own markers.
    They aren't wrong, they're just not sittings anyone wants to hear about.

    Filtered HERE rather than in split_sessions, which guarantees every
    event lands in exactly one session and is tested on that. This drops
    nothing: the timeline, attribution, unit names and dataframes are all
    built from the whole fort before this runs, so a hidden stub's events
    still reach the analysis. It only decides what the list offers.
    """
    from analysis.ingest import split_sessions

    sessions = split_sessions(timeline)
    worth_showing = [
        s for s in sessions
        if not set(s["events"]["event_type"]).issubset(_EMPTY_SESSION_EVENTS)
    ]
    # A fort whose every session is a stub (a fresh embark, or a log that
    # only ever recorded markers) would otherwise render an empty picker
    # and no account at all. Showing the stubs beats showing nothing.
    return worth_showing or sessions


def find_default_log():
    """A file belonging to the fort to open on startup.

    "Most recently modified" is the intent -- the fort you were just
    playing -- but applying it per FILE picks wrong whenever a fort's log is
    split, which it always was before sessions recorded their fort identity:
    a 604-event autosave fragment is newer than the 18,000-event history it
    was split from, so the app opened the fragment.

    So rank grouped sources instead, and break ties by size. Two files
    written seconds apart are two halves of one afternoon; the bigger one is
    the fort, the smaller is an autosave that happened to land last.
    """
    if not DEFAULT_LOG_DIR.is_dir():
        return None

    sources = list_log_sources(DEFAULT_LOG_DIR)
    if sources:
        newest = max(s["modified"] for s in sources)
        # Same-afternoon writes count as contemporary; an hour is well
        # inside one play session and well outside two different forts.
        recent = [s for s in sources if newest - s["modified"] < 3600]
        best = max(recent, key=lambda s: s["events"])
        # The most recently written file in that fort, NOT files[0]. The
        # list is in the order the grouping happened to build it, so
        # files[0] was effectively arbitrary -- on a real 8-file fort it
        # returned `session_region4.jsonl`, a log the player had not touched
        # in weeks, and `--text` then rendered that file's sessions while
        # every fort-wide view showed the fort. The file returned here is a
        # HANDLE on a fort, and callers resolve it back to the whole group
        # (see __main__._source_for), so this only has to be a member the
        # player would recognise. Newest is that.
        return max(best["files"], key=lambda f: Path(f).stat().st_mtime)

    logs = sorted(
        session_files(DEFAULT_LOG_DIR),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return logs[0] if logs else None
