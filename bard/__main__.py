"""Entry point:  python -m bard  [log file]  [--text]

With no arguments it opens the most recently modified session log in
logs/raw/, which is almost always the fort you were just playing.

--text prints mode (a) to stdout instead of starting the UI. That exists
for two real reasons: it makes the curation logic testable without driving
a TUI, and it's the fallback for terminals that can't host a full-screen
app (piping to a file, running inside a dumb terminal, etc).
"""

import argparse
import sys

from bard.app import BardApp, find_default_log


def _force_utf8_stdout():
    """Windows consoles default to cp1252, which cannot encode the U+FFFD
    that ingest.py substitutes for DF's non-UTF-8 name bytes -- printing a
    curated log would die with a UnicodeEncodeError partway through. The
    TUI is unaffected (Textual handles its own encoding); this only
    matters for --text.
    """
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # not a real stream (piped/captured) -- nothing to reconfigure


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="bard",
        description="The Bard — read a Dwarf Fortress session log and tell its story.",
    )
    parser.add_argument(
        "log", nargs="?",
        help="session .jsonl file (default: the newest one in logs/raw/)",
    )
    parser.add_argument(
        "--text", action="store_true",
        help="print the curated log to stdout instead of opening the UI",
    )
    parser.add_argument(
        "--prompt", action="store_true",
        help="with --text, wrap the output in the bard prompt template",
    )
    parser.add_argument(
        "--session", type=int, default=-1,
        help="with --text, which session to render (default: -1, the latest)",
    )
    parser.add_argument(
        "--notes", action="store_true",
        help="print the liner notes of every season, as the UI tells them",
    )
    parser.add_argument(
        "--fort", action="store_true",
        help="print the State of the fort view (the overview, the depths, "
             "the cemetery and the museum) instead of the session's liner "
             "notes",
    )
    parser.add_argument(
        "--unremembered", action="store_true",
        help="also tell the playthroughs a later reload discarded, marked "
             "with ✧ (in the UI this is the 'u' key)",
    )
    args = parser.parse_args(argv)

    log_path = args.log or find_default_log()
    if not log_path:
        parser.error(
            "no session log found in logs/raw/ — play a fort with the DFHack "
            "script running first, or pass a path explicitly"
        )

    if args.fort:
        # Same reason --text exists: it makes the rendering testable without
        # driving a TUI, and a cemetery is pure reading experience -- no test
        # tells you whether a tombstone lands, only reading one does.
        _force_utf8_stdout()
        return _print_fort_state(log_path, args.unremembered)

    if args.notes:
        _force_utf8_stdout()
        return _print_notes(log_path, args.unremembered)

    if args.text:
        _force_utf8_stdout()
        return _print_text(log_path, args.session, args.prompt,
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
    from analysis.ingest import (
        build_cemetery, build_depths, build_museum, build_overview,
        load_timeline,
    )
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


def _print_notes(log_path, unremembered=False):
    """The liner notes of the whole fort, oldest season first."""
    from analysis.ingest import load_timeline
    from analysis.seasons import build_seasons
    from bard import notes

    label, source = _source_for(log_path)
    seasons = build_seasons(load_timeline(source, include_abandoned=unremembered))
    if not seasons:
        print(f"No events found in {label}.", file=sys.stderr)
        return 1
    print(f"{label}\n")
    print("\n\n\n".join(notes.render(season, notes.WIDTH) for season in seasons))
    return 0


def _print_text(log_path, session_index, wrap_in_prompt, unremembered=False):
    from analysis.ingest import (
        build_artifact_commemoration_reads, build_artifact_scene_reads,
        build_report_attribution, build_unit_names,
        load_timeline, split_sessions,
    )
    from bard import curate
    from bard.prompt import build_prompt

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
    print(build_prompt(text) if wrap_in_prompt else text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
