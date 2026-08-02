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
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import (
    Footer, Header, Label, ListItem, ListView, Static, TabbedContent, TabPane,
)
from textual_plotext import PlotextPlot

from analysis.ingest import build_survival_table, load_sessions, load_timeline
from bard import charts as charts_module
from bard import curate as curate_module
from bard.prompt import build_prompt

DEFAULT_LOG_DIR = Path(__file__).resolve().parent.parent / "logs" / "raw"
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "logs" / "bard"


class ChartPanel(PlotextPlot):
    """One chart, drawn inside the terminal with plotext."""

    def __init__(self, chart, **kwargs):
        super().__init__(**kwargs)
        self._chart = chart

    def on_mount(self):
        self._draw()

    def _draw(self):
        chart = self._chart
        plt = self.plt
        plt.clear_figure()
        title = chart.title
        if chart.note:
            title = f"{title}  —  {chart.note}"
        plt.title(title)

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
            # Nothing to draw -- the note in the title explains why.
            plt.text(chart.note or "not enough data yet", 0.5, 0.5)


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

    #panes { border: round #7a6a4f; }

    #liner-notes {
        padding: 1 2;
        color: #d8c9a3;
    }

    .chart { height: 22; margin: 0 1; }

    #scope-note {
        color: #8a7a5a;
        padding: 0 2;
    }
    """

    BINDINGS = [
        ("c", "copy_log", "Copy notes"),
        ("p", "copy_prompt", "Copy notes + bard prompt"),
        ("s", "save", "Save to file"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self, log_path):
        super().__init__()
        self.log_path = Path(log_path)
        self.sessions = []
        self.dataframes = {}
        self.survival = None
        self.current_text = ""

    # -- layout ----------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            yield ListView(id="sessions")
            with TabbedContent(id="panes"):
                with TabPane("Liner notes", id="tab-notes"):
                    with VerticalScroll():
                        yield Static(id="liner-notes")
                with TabPane("Data", id="tab-data"):
                    yield Static(
                        "Fort-wide — every session in this log, not just the "
                        "one selected.",
                        id="scope-note",
                    )
                    yield VerticalScroll(id="charts")
        yield Footer()

    # -- data ------------------------------------------------------

    def on_mount(self):
        try:
            timeline = load_timeline(self.log_path)
            self.sessions = load_timeline_sessions(timeline)
            self.dataframes = load_sessions(self.log_path)
            self.survival = build_survival_table(
                self.dataframes.get("arrivals"), self.dataframes.get("deaths")
            )
        except Exception as error:
            self.query_one("#liner-notes", Static).update(
                Text(f"Could not read {self.log_path}:\n\n{error}")
            )
            return

        listing = self.query_one("#sessions", ListView)
        for session in self.sessions:
            marker = "" if session["complete"] else "  (open)"
            listing.append(ListItem(Label(f"{session['label']}{marker}")))

        self._build_charts()

        if self.sessions:
            # Default to the most recent session -- the one you just played.
            listing.index = len(self.sessions) - 1
            self._show_session(len(self.sessions) - 1)
        else:
            self.query_one("#liner-notes", Static).update(
                Text(f"No events found in {self.log_path}.")
            )

    def _build_charts(self):
        container = self.query_one("#charts", VerticalScroll)
        built = charts_module.build_all(self.dataframes, self.survival)
        if not built:
            container.mount(Static("No chartable data in this log yet."))
            return
        for chart in built:
            container.mount(ChartPanel(chart, classes="chart"))

    def _show_session(self, index):
        if not (0 <= index < len(self.sessions)):
            return
        session = self.sessions[index]
        entries = curate_module.curate(session["events"])
        summary = curate_module.summarize(session["events"])

        header = (
            f"{summary.get('events', 0)} events  ·  "
            f"{summary.get('deaths', 0)} deaths  ·  "
            f"{summary.get('arrivals', 0)} arrivals  ·  "
            f"{summary.get('artifacts', 0)} artifacts  ·  "
            f"{summary.get('combat_reports', 0)} combat reports"
        )
        body = curate_module.render(entries, f"The Bard sings of {session['label']}")
        self.current_text = body
        # rich Text rather than markup: DF's own report strings contain
        # brackets and other characters Textual would try to parse.
        self.query_one("#liner-notes", Static).update(Text(f"{header}\n\n{body}"))

    def on_list_view_highlighted(self, event: ListView.Highlighted):
        if event.list_view.id == "sessions" and event.list_view.index is not None:
            self._show_session(event.list_view.index)

    # -- actions ---------------------------------------------------

    def action_copy_log(self):
        if not self.current_text:
            return
        self.copy_to_clipboard(self.current_text)
        self.notify("Liner notes copied to clipboard.")

    def action_copy_prompt(self):
        if not self.current_text:
            return
        self.copy_to_clipboard(build_prompt(self.current_text))
        self.notify("Notes + bard prompt copied — paste into any LLM.")

    def action_save(self):
        if not self.current_text:
            return
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        stem = self.log_path.stem
        notes_path = OUTPUT_DIR / f"{stem}_liner_notes.txt"
        prompt_path = OUTPUT_DIR / f"{stem}_bard_prompt.txt"
        notes_path.write_text(self.current_text, encoding="utf-8")
        prompt_path.write_text(build_prompt(self.current_text), encoding="utf-8")
        self.notify(f"Saved to {notes_path.parent}")


def load_timeline_sessions(timeline):
    from analysis.ingest import split_sessions
    return split_sessions(timeline)


def find_default_log():
    """The most recently modified session log, so the app opens on the
    fort you were just playing without needing an argument."""
    if not DEFAULT_LOG_DIR.is_dir():
        return None
    logs = sorted(
        DEFAULT_LOG_DIR.glob("session_*.jsonl"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return logs[0] if logs else None
