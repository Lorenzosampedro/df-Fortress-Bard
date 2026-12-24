"""Entry point:  python -m bard  [log file or folder]  [--text]

With no arguments it opens the most recently modified session log the logger
wrote, which is almost always the fort you were just playing.

--demo opens a finished fort that comes with the Bard, so that it can be tried
without the game. It goes with every other option.

--engraving writes the whole fort as one web page, the one `o` writes in the
UI, and opens it.

--prompt prints the liner notes as a prompt for any AI, the one `p` copies.

--text prints mode (a) to stdout instead of starting the UI. That exists
for two real reasons: it makes the curation logic testable without driving
a TUI, and it's the fallback for terminals that can't host a full-screen
app (piping to a file, running inside a dumb terminal, etc).
"""

import argparse
import sys
import webbrowser
from pathlib import Path

from bard import app
from bard.app import BardApp, find_default_log


def _force_utf8_stdout():
    """Windows consoles default to cp1252, which cannot encode the U+FFFD
    that ingest.py substitutes for DF's non-UTF-8 name bytes -- printing a
    curated log would die with a UnicodeEncodeError partway through. The
    TUI is unaffected (Textual handles its own encoding); this only
    matters for what is printed, --help included.
    """
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # not a real stream (piped/captured) -- nothing to reconfigure


def main(argv=None):
    _force_utf8_stdout()  # first: --help itself holds a ✧
    parser = argparse.ArgumentParser(
        prog="bard",
        description="The Bard — read a Dwarf Fortress session log and tell its story.",
    )
    parser.add_argument(
        "log", nargs="?",
        help="a session .jsonl file, or a folder of them (default: the newest "
             "one the logger wrote)",
    )
    parser.add_argument(
        "--demo", action="store_true",
        help="open the finished fort that comes with the Bard",
    )
    parser.add_argument(
        "--text", action="store_true",
        help="print every event of the latest sitting; for the story, use --notes",
    )
    parser.add_argument(
        "--prompt", action="store_true",
        help="print the liner notes of the latest season as a prompt for any AI "
             "to make a song of",
    )
    which = parser.add_mutually_exclusive_group()
    which.add_argument(
        "--season", metavar="SEASON",
        help='with --prompt, the season to use, such as "autumn 113"',
    )
    which.add_argument(
        "--whole-fort", action="store_true",
        help="with --prompt, use every season",
    )
    parser.add_argument(
        "--session", type=int,
        help="with --text, which sitting to print (default: -1, the latest)",
    )
    parser.add_argument(
        "--notes", action="store_true",
        help="print the liner notes of every season, as the UI tells them",
    )
    parser.add_argument(
        "--fort", action="store_true",
        help="print the State of the fort: its overview, depths, cemetery, "
             "bestiary and museum",
    )
    parser.add_argument(
        "--unremembered", action="store_true",
        help="also tell the playthroughs a later reload discarded, marked "
             "with ✧ (in the UI this is the 'u' key)",
    )
    parser.add_argument(
        "--engraving", action="store_true",
        help="write the whole fort as one web page, and open it",
    )
    parser.add_argument(
        "--out", metavar="FILE",
        help="with --engraving, save the page there and do not open it",
    )
    args = parser.parse_args(argv)
    if args.out and not args.engraving:
        parser.error("--out only goes with --engraving")
    if args.out and Path(args.out).suffix != ".html":
        parser.error(f"--out needs a name ending in .html, not {args.out}")
    if (args.season or args.whole_fort) and not args.prompt:
        parser.error("--season and --whole-fort only go with --prompt")
    if args.session is not None and args.prompt:
        parser.error("--session does not go with --prompt; choose with --season")

    if args.demo and args.log:
        parser.error("--demo opens a fort of its own; leave out the log")
    folder = (app.DEMO_DIR if args.demo else
              app.DEFAULT_LOG_DIR if not args.log else
              args.log if Path(args.log).is_dir() else None)
    log_path = args.log if folder is None else find_default_log(folder)
    if not log_path:
        parser.error(
            f"no fort logged yet in {folder}. Play one with the logger running "
            "(docs/setup.md), or see a finished one: python -m bard --demo"
        )

    if args.engraving:
        return _write_engraving(log_path, args.out, args.unremembered)

    if args.fort:
        # Same reason --text exists: it makes the rendering testable without
        # driving a TUI, and a cemetery is pure reading experience -- no test
        # tells you whether a tombstone lands, only reading one does.
        return _print_fort_state(log_path, args.unremembered)

    if args.notes:
        return _print_notes(log_path, args.unremembered)

    if args.prompt:
        try:
            return _print_prompt(log_path, args.season, args.whole_fort,
                                 args.unremembered)
        except LookupError as missing:
            parser.error(missing.args[0])

    if args.text:
        return _print_text(log_path, -1 if args.session is None else args.session,
                           args.unremembered)

    BardApp(log_path).run()
    return 0


def _source_for(log_path):
    """The fort `log_path` belongs to, as `(label, source)`.

    A path names a FILE; every view here wants a FORT. Those differ because
    a fort's history is routinely spread over several logs -- the logger used
    to name each file after the save folder, which DF changes on every
    save-as and autosave, so one fort reached eight files. `list_log_sources`
    regroups them; this is the lookup from one member back to the group.

    Shared by both printers because they were drifting apart: `--fort`
    resolved the group and `--text` did not, so the same command line read
    the whole fort in one view and a single arbitrary file in the other.
    """
    from analysis.ingest import describe_source, list_log_sources
    from analysis.logfiles import log_stem
    from pathlib import Path

    log_path = Path(log_path)
    for source in list_log_sources(log_path.parent):
        if any(Path(f) == log_path for f in source["files"]):
            return describe_source(source), source
    return log_stem(log_path), {"files": [log_path]}


def _print_fort_state(log_path, unremembered=False):
    """The State of the fort view, fort-wide — every section.

    Loads every file belonging to this fort rather than the one path given:
    a census spans sittings, and a fort's history is routinely spread over
    several files (see list_log_sources). Scoping it to one file would show
    whichever graves that file's sweeps happened to see first.

    Prints the sections one after another where the TUI puts them in
    sub-tabs. Sub-tabs are a navigation answer and stdout has no navigation,
    so the split would cost the reader a section rather than saving them a
    scroll.
    """
    from analysis.fort_views import (
        build_cemetery,
        build_depths,
        build_museum,
        build_overview,
    )
    from analysis.ingest import load_timeline
    from analysis.beasts import build_bestiary
    from bard import fort_state

    label, source = _source_for(log_path)
    timeline = load_timeline(source, include_abandoned=unremembered)
    cemetery = build_cemetery(timeline)
    museum = build_museum(timeline)
    print(fort_state.render(cemetery, label, museum,
                            build_overview(timeline), build_depths(timeline),
                            build_bestiary(timeline)))
    return 0


def _write_engraving(log_path, out=None, unremembered=False):
    """Write the page `o` writes, and open it unless told where to put it."""
    from bard import codex, gather

    label, source = _source_for(log_path)
    print(f"Reading {label}…", flush=True)
    try:
        known = gather.for_engraving(source, unremembered)
    except OSError as problem:
        print(f"Could not read {label}: {problem}", file=sys.stderr)
        return 1
    if known is None:
        print(f"No events found in {label}.", file=sys.stderr)
        return 1
    try:
        data = codex.build_codex(**known)
        path = codex.write_codex(
            data, out or app.OUTPUT_DIR / codex.file_name(source["label"], unremembered))
    except OSError as problem:
        print(f"Could not write the Engraving: {problem}", file=sys.stderr)
        return 1
    print(f"The Engraving of {source['label']}: {codex.holds(data)}.")
    print(f"Saved to {path}")
    if not out:
        opened = webbrowser.open_new_tab(path.as_uri())
        print("Opening it in your browser." if opened
              else "Open that file in your browser.")
    return 0


def _seasons_of(log_path, unremembered):
    """(label, source, seasons) of the fort `log_path` belongs to."""
    from analysis.ingest import load_timeline
    from analysis.seasons import build_seasons

    label, source = _source_for(log_path)
    return label, source, build_seasons(
        load_timeline(source, include_abandoned=unremembered))


def _print_prompt(log_path, wanted=None, whole=False, unremembered=False):
    """The prompt the app copies. LookupError if the fort has no such season."""
    from bard import prompt

    label, source, seasons = _seasons_of(log_path, unremembered)
    if not seasons:
        print(f"No events found in {label}.", file=sys.stderr)
        return 1
    if whole:
        print(prompt.fort_prompt(seasons, source["label"]), end="")
        return 0
    named = {prompt.season_name(season): season for season in seasons}
    first, *_, last = [*named, *named]
    season = named.get(" ".join(wanted.lower().split()) if wanted else last)
    if season is None:
        raise LookupError(f"no {wanted} in {source['label']}, which runs from "
                          f"{first} to {last}")
    print(prompt.season_prompt(season, source["label"]), end="")
    return 0


def _print_notes(log_path, unremembered=False):
    """The liner notes of the whole fort, oldest season first."""
    from bard import notes

    label, _source, seasons = _seasons_of(log_path, unremembered)
    if not seasons:
        print(f"No events found in {label}.", file=sys.stderr)
        return 1
    print(f"{label}\n")
    print("\n\n\n".join(notes.render(season, notes.WIDTH) for season in seasons))
    return 0


def _print_text(log_path, session_index, unremembered=False):
    """Every event of one sitting: the app's `d`, for checking the notes against."""
    from analysis.fort_views import (
        build_artifact_commemoration_reads,
        build_artifact_scene_reads,
        build_report_attribution,
        build_unit_names,
    )
    from analysis.ingest import (
        load_timeline,
        split_sessions,
    )
    from bard import curate

    # The whole fort, not the one file named. Previously this loaded only
    # `log_path`, so `python -m bard --text` rendered whichever file the
    # default picker happened to hand it -- on a real 8-file fort, an old
    # `session_region4.jsonl` -- while `--fort` on the same command line
    # showed the fort. Same fort, same invocation, two different answers.
    label, source = _source_for(log_path)
    timeline = load_timeline(source, include_abandoned=unremembered)
    sessions = split_sessions(timeline)
    # Whole-fort indexes, not per-session -- see curate.curate() for why
    # a session-scoped index drops most of the joins the log contains.
    attribution = build_report_attribution(timeline)
    unit_names = build_unit_names(timeline)
    # Also whole-fort: every sitting re-reads the scenes it can still reach,
    # so without this each session reprints the fort's entire back catalogue
    # of engravings.
    first_read = build_artifact_scene_reads(timeline)
    later_reads = build_artifact_commemoration_reads(timeline)
    if not sessions:
        print(f"No events found in {label}.", file=sys.stderr)
        return 1

    try:
        session = sessions[session_index]
    except IndexError:
        print(
            f"No session {session_index}; {label} has {len(sessions)}.",
            file=sys.stderr,
        )
        return 1

    text = curate.render(
        curate.curate(session["events"], attribution, unit_names,
                      first_read, later_reads),
        f"The Bard sings of {session['label']}",
    )
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
