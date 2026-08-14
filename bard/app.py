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

from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.worker import get_current_worker
from textual.containers import Horizontal, ScrollableContainer, VerticalScroll
from textual.widgets import (
    Footer, Header, Label, ListItem, ListView, Static, TabbedContent, TabPane,
)
from textual_plotext import PlotextPlot

from textual.css.query import NoMatches
from textual.screen import ModalScreen

from analysis.ingest import (
    build_artifact_commemoration_reads,
    build_artifact_scene_reads,
    build_cemetery,
    build_depths,
    build_museum,
    build_overview,
    build_report_attribution,
    build_survival_table,
    build_unit_names,
    list_log_sources,
    load_fort,
)
from bard import charts as charts_module
from bard import crests
from bard import curate as curate_module
from bard import fort_state as fort_state_module
from bard import phrasing
from bard.prompt import build_prompt

DEFAULT_LOG_DIR = Path(__file__).resolve().parent.parent / "logs" / "raw"
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "logs" / "bard"

# Below this a plot stops being a plot: the axes and legend eat the columns
# and the data has nowhere left to go.
MIN_CHART_WIDTH = 80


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


# The sitting's counts, in the order a reader wants them: how much happened,
# then what kind. Singular forms, because the plural is derived and the
# singular is not -- "1 artifacts" was what this looked like when the nouns
# were hardcoded plural.
_TALLY_FIELDS = (
    ("events", "event"),
    ("deaths", "death"),
    ("arrivals", "arrival"),
    ("artifacts", "artifact"),
    ("combat_reports", "combat report"),
)


def _tally(summary):
    """A sitting's counts as one line, each noun agreeing with its number.

    Zeroes are kept: "0 deaths" is a fact about the sitting and reads as
    one. Notes are the exception and appear only when there are some -- a
    "0 notes" would read as a nag to write some rather than as a count.
    """
    parts = [
        f"{summary.get(key, 0)} "
        f"{noun if summary.get(key, 0) == 1 else phrasing.pluralize(noun)}"
        for key, noun in _TALLY_FIELDS
    ]
    if summary.get("notes"):
        count = summary["notes"]
        parts.append(f"{count} {'note' if count == 1 else 'notes'}")
    return "  ·  ".join(parts)


def chart_width(chart):
    """The number of columns this chart needs before plotext crushes it.

    plotext draws at exactly the width it is handed -- PlotextPlot.render()
    calls plotsize(self.size.width, ...) and plotext applies no minimum of
    its own -- so a chart in a narrow pane silently squeezes instead of
    overflowing. Claiming a floor here is what gives the container something
    to scroll horizontally in the first place.
    """
    if chart.kind == "bars" and chart.labels:
        widest = max(len(str(label)) for label in chart.labels)
        # Axis gutter, then enough room per bar for its label to sit under it.
        return max(MIN_CHART_WIDTH, 12 + len(chart.labels) * (widest + 2))
    return MIN_CHART_WIDTH


class ChartPanel(PlotextPlot):
    """One chart, drawn inside the terminal with plotext."""

    def __init__(self, chart, **kwargs):
        super().__init__(**kwargs)
        self._chart = chart

    def on_mount(self):
        self.styles.min_width = chart_width(self._chart)
        self._draw()

    def _draw(self):
        chart = self._chart
        plt = self.plt
        plt.clear_figure()
        # Title only -- plotext drops a title that doesn't fit the plot width
        # rather than wrapping it, and the notes are long enough to trigger
        # that at any sane terminal size. The note is a caption instead.
        plt.title(chart.title)

        if chart.kind == "lines" and chart.series:
            for series in chart.series:
                plt.plot(series["x"], series["y"], label=series["label"])
            plt.xlabel(chart.x_label)
            plt.ylabel(chart.y_label)
        elif chart.kind == "bars" and chart.labels:
            plt.bar(chart.labels, chart.values)
            plt.xlabel(chart.x_label)
            plt.ylabel(chart.y_label)
        else:
            # Nothing to draw. The caption underneath explains why, so keep
            # this short rather than repeating the whole note inside the box.
            plt.text("not enough data yet", 0.5, 0.5)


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
                f"{source['label']}  ({source['events']:,} events{spread}){here}"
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


class BardApp(App):
    """The Bard."""

    TITLE = "The Bard"
    SUB_TITLE = "songs and statistics of the fortress"

    CSS = """
    Screen { background: #14100c; }

    #sessions {
        width: 38;
        border: round #7a6a4f;
        background: #14100c;
    }
    #sessions > ListItem { padding: 0 1; }
    #sessions > ListItem.--highlight { background: #4a3b22; }

    /* 1fr, not the inherited 100%: TabbedContent sized itself to the full
       Horizontal and hung its right-hand 38 columns -- the session list's
       width -- off the edge of the screen, clipping every chart. */
    #panes {
        width: 1fr;
        height: 1fr;
        border: round #7a6a4f;
    }

    #liner-notes, #fort-overview, #fort-depths, #fort-cemetery,
    #fort-museum {
        padding: 1 2;
        color: #d8c9a3;
    }

    /* The nested sub-tabs sit inside a pane that already has the #panes
       border, so they carry none of their own -- two nested rounded boxes
       read as a rendering fault rather than as a hierarchy. */
    #state-tabs { border: none; }

    /* Charts claim their own width (see chart_width) and the container
       pans across them, rather than every chart squashing to fit. */
    #charts { overflow-x: auto; }
    #charts:focus { border: none; }

    .chart { height: 22; margin: 0 1; }

    /* Captions stay pinned to the pane width so they wrap and stay readable
       instead of sliding away when you pan the charts. */
    .chart-note {
        width: 100%;
        height: auto;
        color: #8a7a5a;
        padding: 0 2 1 2;
    }

    #scope-note {
        color: #8a7a5a;
        padding: 0 2;
    }
    """

    BINDINGS = [
        ("l", "pick_log", "Switch fort/log"),
        ("u", "toggle_unremembered", "Unremembered history"),
        ("c", "copy_log", "Copy notes"),
        ("p", "copy_prompt", "Copy notes + bard prompt"),
        ("s", "save", "Save to file"),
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
        self.attribution = {}
        self.unit_names = {}
        self.dataframes = {}
        self.survival = None
        self.cemetery = {}
        self.museum = {}
        self.overview = {}
        self.depths = {}
        self.first_read = {}
        self.later_reads = {}
        self.current_text = ""
        # False until the account's indexes are built. The sittings list is
        # clickable before that, and a click renders one -- see _show_session.
        self._indexes_ready = False
        # Which sitting is on screen, so a resize can re-render it.
        self._session_index = None

    def _source_for(self, log_path):
        """The source that owns `log_path`, or one wrapping it alone."""
        log_path = Path(log_path)
        for source in self.sources:
            if any(Path(f) == log_path for f in source["files"]):
                return source
        return {"key": f"file:{log_path.stem}", "label": log_path.stem,
                "files": [log_path], "events": 0, "identity": {}}

    # -- layout ----------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            yield ListView(id="sessions")
            with TabbedContent(id="panes"):
                with TabPane("Liner notes", id="tab-notes"):
                    with VerticalScroll(id="notes-scroll"):
                        yield Static(id="liner-notes")
                with TabPane("Data", id="tab-data"):
                    yield Static(
                        "Fort-wide — every session in this log, not just the "
                        "one selected.   ↑↓ scroll · ←→ pan",
                        id="scope-note",
                    )
                    # ScrollableContainer, not VerticalScroll: the latter is
                    # overflow-x: hidden, which is exactly what we need here.
                    yield ScrollableContainer(id="charts")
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
                    with TabbedContent(id="state-tabs"):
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
                        with TabPane("The Museum", id="tab-museum"):
                            with VerticalScroll(id="museum-scroll"):
                                yield Static(id="fort-museum")
        yield Footer()

    # -- data ------------------------------------------------------

    def on_mount(self):
        self._load_source()
        self._warn_if_probably_a_fragment()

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

    def _load_source(self):
        """(Re)read whatever source is selected and rebuild every tab.

        Paints the waiting state, then hands the actual reading to a thread
        worker. This used to do the whole load inline from `on_mount`, which
        meant Textual could not paint even the header until every builder had
        finished -- 13 seconds of black terminal on a real 25 MB fort, with no
        way to tell a slow load from a hung one.

        The worker is exclusive within the "load" group, so pressing `u`
        twice, or switching forts while one is still loading, cancels the
        load in flight instead of stacking two of them and letting whichever
        finished last win.
        """
        self._paint_waiting()
        self._load_worker(self.source, self.unremembered)

    def _paint_waiting(self):
        """The screen as it looks the instant a load starts.

        Every pane says what it is waiting for, in its own words. A single
        shared "Loading…" would be the same information the frozen screen
        already gave, and the panes genuinely wait on different things --
        the charts on `lifelines`, the census on its sweeps.
        """
        self.sub_title = self.source["label"]
        if self.unremembered:
            self.sub_title += "  ·  including unremembered history"

        self.sessions = []
        self.current_text = ""
        self._indexes_ready = False
        self.query_one("#sessions", ListView).clear()

        files = self.source["files"]
        count = f"{len(files)} log file" + ("" if len(files) == 1 else "s")
        self.query_one("#liner-notes", Static).update(Text(
            f"{self.source['label']}\n\nReading {count} · {_total_size(files)}"
        ))
        for pane in ("#fort-overview", "#fort-depths", "#fort-cemetery",
                     "#fort-museum"):
            self.query_one(pane, Static).update(
                Text("The fort's census is still being read…"))
        charts = self.query_one("#charts", ScrollableContainer)
        charts.remove_children()
        charts.mount(Static("The fort's charts are still being built…"))

    @work(thread=True, exclusive=True, group="load")
    def _load_worker(self, source, unremembered):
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
        files = source["files"]

        def paint(method, *args):
            """Run `method` on the main thread unless we've been superseded."""
            if worker.is_cancelled:
                return False
            self.call_from_thread(method, *args)
            return True

        try:
            # Stage 1 -- the read itself, which everything else waits on.
            fort = load_fort(files, include_abandoned=unremembered)
            timeline = fort["timeline"]
            sessions = load_timeline_sessions(timeline)
            if not paint(self._apply_sessions, sessions, fort["dataframes"],
                         len(timeline)):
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
            state = {
                "cemetery": build_cemetery(timeline),
                "museum": build_museum(timeline),
                "overview": build_overview(timeline),
                "depths": build_depths(timeline),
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

    def _apply_sessions(self, sessions, dataframes, events_read):
        self.sessions = sessions
        self.dataframes = dataframes

        listing = self.query_one("#sessions", ListView)
        listing.clear()
        for session in sessions:
            marker = "" if session["complete"] else "  (open)"
            listing.append(ListItem(Label(f"{session['label']}{marker}")))

        if not sessions:
            self.query_one("#liner-notes", Static).update(
                Text(f"No events found in {self.source['label']}."))
            return

        # Default to the most recent session -- the one you just played.
        # Selecting it fires on_list_view_highlighted, which is why
        # `_show_session` has to tolerate being called before stage 2.
        listing.index = len(sessions) - 1

        # The count is the whole timeline, NOT the sum over the sittings
        # listed. `load_timeline_sessions` hides sittings that hold nothing
        # but their own markers (13 of 27 on this fort), and their events are
        # still read and still feed the fort-wide tabs. Summing the visible
        # sittings would report a smaller fort than the Data tab measures.
        sittings = f"{len(sessions)} sitting" + ("" if len(sessions) == 1 else "s")
        self.query_one("#liner-notes", Static).update(Text(
            f"{self.source['label']}\n\n"
            f"✓ {events_read:,} events · {sittings}\n"
            f"Curating the latest sitting…"
        ))

    def _apply_indexes(self, indexes):
        self.attribution = indexes["attribution"]
        self.unit_names = indexes["unit_names"]
        self.first_read = indexes["first_read"]
        self.later_reads = indexes["later_reads"]
        self._indexes_ready = True
        # Whichever sitting is selected now, which is not necessarily the
        # default -- the list has been clickable since stage 1.
        listing = self.query_one("#sessions", ListView)
        index = listing.index if listing.index is not None else len(self.sessions) - 1
        self._show_session(index)

    def _apply_fort_state(self, state):
        self.cemetery = state["cemetery"]
        self.museum = state["museum"]
        self.overview = state["overview"]
        self.depths = state["depths"]
        self._build_fort_state()

    def _apply_charts(self, survival, built):
        self.survival = survival
        self._build_charts(built)

    def _apply_error(self, error):
        self.query_one("#liner-notes", Static).update(
            Text(f"Could not read {self.source['label']}:\n\n{error}")
        )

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
                self._load_source()

        self.push_screen(LogPicker(self.sources, self.source["key"]), switch)

    def _build_charts(self, built):
        """Mount the charts. `built` comes from the worker thread -- see
        `_load_worker` stage 4 for why they aren't computed here."""
        container = self.query_one("#charts", ScrollableContainer)
        # Clear first: this runs again on every fort switch, and mounting
        # without removing appends the new fort's charts BELOW the old ones,
        # leaving the previous fort's data at the top of the pane. It looked
        # correct until logs became switchable, because the container was
        # only ever built once into an empty pane. It now also clears the
        # "still being built" placeholder.
        container.remove_children()
        if not built:
            container.mount(Static("No chartable data in this log yet."))
            return
        for chart in built:
            container.mount(ChartPanel(chart, classes="chart"))
            if chart.note:
                container.mount(Static(Text(chart.note), classes="chart-note"))

    # Columns of chrome around a pane's text: the sessions list (38, fixed
    # in the CSS), #panes' border, the pane's own padding, and the vertical
    # scrollbar. Every one of those is a fixed width, which is what makes
    # this derivable at all -- see _pane_width.
    PANE_CHROME = 46

    def _pane_width(self):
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
        """
        return (self.size.width - self.PANE_CHROME) or None

    def _build_fort_state(self):
        # rich Text rather than markup, same as the liner notes: DF's own
        # strings carry brackets Textual would try to parse -- and a
        # tombstone's epitaph and an artifact's engraving are both DF's,
        # verbatim.
        label = self.source["label"]
        width = self._pane_width()
        self.query_one("#fort-overview", Static).update(
            Text(fort_state_module.render_overview_page(
                self.overview, label, self.cemetery, self.museum, width=width))
        )
        self.query_one("#fort-depths", Static).update(
            Text(fort_state_module.render_depths_page(
                self.depths, label, width=width))
        )
        self.query_one("#fort-cemetery", Static).update(
            Text(fort_state_module.render_cemetery_page(
                self.cemetery, label, width=width))
        )
        self.query_one("#fort-museum", Static).update(
            Text(fort_state_module.render_museum_page(
                self.museum, label, width=width))
        )

    def _show_session(self, index):
        # The sittings list is populated in stage 1 but the indexes it needs
        # arrive in stage 2, and selecting a row fires
        # on_list_view_highlighted immediately. Rendering anyway would print
        # an account with every fighter unnamed and every joined report
        # unattributed -- which looks like a finished account rather than an
        # early one. Stage 2 calls this again for whatever is selected then.
        if not self._indexes_ready:
            return
        if not (0 <= index < len(self.sessions)):
            return
        # Remembered so a resize can re-wrap the heading it is under.
        self._session_index = index
        session = self.sessions[index]
        entries = curate_module.curate(
            session["events"], self.attribution, self.unit_names,
            self.first_read, self.later_reads)
        summary = curate_module.summarize(session["events"])

        header = _tally(summary)
        title = f"The Bard sings of {session['label']}"
        body = curate_module.render(entries, title)
        self.current_text = body

        # The crest is added HERE and not in curate.render, which is why the
        # title is rebuilt rather than reused: render's output is what 'c'
        # copies, what 's' writes, what the bard prompt wraps, and what
        # tests/fixtures/session_snapshot.expected.txt pins. A scroll drawn
        # into that goes into an LLM's context as five lines of box-drawing
        # noise before the account it is supposed to read. current_text
        # stays the clean account; the picture is for the screen only.
        heading = crests.beside(
            "bard", [title, "=" * len(title), header],
            width=self._pane_width())
        shown = "\n".join(heading) + "\n\n" + curate_module.render(entries)
        # rich Text rather than markup: DF's own report strings contain
        # brackets and other characters Textual would try to parse.
        self.query_one("#liner-notes", Static).update(Text(shown))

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
        if not self._indexes_ready:
            return
        self._build_fort_state()
        if self._session_index is not None:
            self._show_session(self._session_index)

    # Which scroller owns the arrow keys once a given pane is showing.
    # "State of the fort" is not in here because it is no longer a pane with
    # content of its own -- it holds sub-tabs, and the answer depends on
    # which one of those is open. See _focus_pane.
    _PANE_FOCUS = {
        "tab-data": "#charts",
        "tab-overview": "#overview-scroll",
        "tab-depths": "#depths-scroll",
        "tab-cemetery": "#cemetery-scroll",
        "tab-museum": "#museum-scroll",
    }

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated):
        """Hand the arrow keys to whatever the open tab is showing.

        Without this, focus stays on the session list, which binds up/down --
        so on the Data tab the arrows changed the selected session instead of
        moving around the charts. On the notes tab picking a session *is* the
        navigation, so focus goes back to the list there.

        This now fires for the nested TabbedContent as well as the outer one,
        and the two need opposite treatment: activating an inner sub-tab
        names its own scroller, while activating "State of the fort" from
        outside names a pane that holds no content at all -- so that case has
        to be forwarded to whichever sub-tab is currently open, or the arrow
        keys would silently keep driving the session list.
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
        if pane_id not in self._PANE_FOCUS or pane_id == "tab-data":
            return outer == pane_id
        # Anything else in the map is a State of the fort sub-tab, so that
        # tab has to be open AND that sub-tab the open one.
        if outer != "tab-state":
            return False
        try:
            return self.query_one("#state-tabs", TabbedContent).active == pane_id
        except NoMatches:
            return False

    def _focus_pane(self, pane_id):
        if pane_id == "tab-state":
            try:
                active = self.query_one("#state-tabs", TabbedContent).active
            except NoMatches:
                active = ""
            # `active` is empty until the nested tabs have mounted, which is
            # the case on the very first activation.
            pane_id = active or "tab-overview"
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

    def action_save(self):
        if self._no_notes_yet():
            return
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        stem = self.log_path.stem
        notes_path = OUTPUT_DIR / f"{stem}_liner_notes.txt"
        prompt_path = OUTPUT_DIR / f"{stem}_bard_prompt.txt"
        notes_path.write_text(self.current_text, encoding="utf-8")
        prompt_path.write_text(build_prompt(self.current_text), encoding="utf-8")
        self.notify(f"Saved to {notes_path.parent}")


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
        DEFAULT_LOG_DIR.glob("session_*.jsonl"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return logs[0] if logs else None
