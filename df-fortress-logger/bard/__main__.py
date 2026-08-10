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

    if args.text:
        _force_utf8_stdout()
        return _print_text(log_path, args.session, args.prompt,
                           args.unremembered)

    BardApp(log_path).run()
    return 0


def _print_text(log_path, session_index, wrap_in_prompt, unremembered=False):
    from analysis.ingest import (
        build_artifact_scene_reads, build_report_attribution, build_unit_names,
        load_timeline, split_sessions,
    )
    from bard import curate
    from bard.prompt import build_prompt

    timeline = load_timeline(log_path, include_abandoned=unremembered)
    sessions = split_sessions(timeline)
    # Whole-fort indexes, not per-session -- see curate.curate() for why
    # a session-scoped index drops most of the joins the log contains.
    attribution = build_report_attribution(timeline)
    unit_names = build_unit_names(timeline)
    # Also whole-fort: every sitting re-reads the scenes it can still reach,
    # so without this each session reprints the fort's entire back catalogue
    # of engravings.
    first_read = build_artifact_scene_reads(timeline)
    if not sessions:
        print(f"No events found in {log_path}.", file=sys.stderr)
        return 1

    try:
        session = sessions[session_index]
    except IndexError:
        print(
            f"No session {session_index}; this log has {len(sessions)}.",
            file=sys.stderr,
        )
        return 1

    text = curate.render(
        curate.curate(session["events"], attribution, unit_names, first_read),
        f"The Bard sings of {session['label']}",
    )
    print(build_prompt(text) if wrap_in_prompt else text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
