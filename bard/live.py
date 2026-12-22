"""Following a fort while Dwarf Fortress is still writing to it.

This module is the part of live-follow that has no Textual in it: what the
status bar says, and the cheap test for "has anything been appended". The
widget, the timer and the pinned/paused decision live in `app.py`, which is
where the state and the widgets are (phase 17's rule: pure functions move,
state does not).

The seam is here for a specific reason. The status line is the entire
user-visible surface of this feature, and CLAUDE.md says the sample output
IS the acceptance criterion -- so making it a pure function of a small
record means `tests/test_live_follow.py` asserts those literal strings
directly, with no Textual pilot involved. The spec is executable rather
than a picture of one.

Nothing here reads or writes a log file. `fingerprint` stats; that is all
the contact this whole feature has with the directory DFHack is appending
to, and `tests/test_never_writes.py` is what keeps it that way.
"""

import time
import warnings
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from analysis.logfiles import session_files


# How often to look. Not faster, and the reason is in curate.py rather than
# in any performance number: a battle line is grouped with
# `_chain_group(rows, BATTLE_GAP_TICKS)` where BATTLE_GAP_TICKS is a whole
# in-game day, so a battle cannot settle until ~12 wall-seconds of silence.
# Polling faster than that re-renders the same unsettled fight and shows a
# line rewriting itself -- "1 blow struck" becoming "5 blows struck" -- which
# is flicker, not freshness. The Bard is retrospective by construction.
POLL_SECONDS = 10.0

# How long the log may stay silent before "LIVE" stops being true. The daily
# sweeps write about every twelve seconds of play, so five minutes of nothing
# means the game is closed or paused -- and a crash or a hard quit leaves no
# end marker, so silence is the only sign there will ever be.
IDLE_AFTER_SECONDS = 300.0

# How often the *string* is repainted, which is a different question. Only
# so "updated 3s ago" ages honestly; it re-renders text already in memory
# and never scans, loads or stats anything.
TICK_SECONDS = 1.0


@dataclass(frozen=True)
class LiveState:
    """Everything the status bar knows, and nothing else.

    Frozen because it is a message from the app to the renderer, not a place
    to keep score -- the app owns the running totals and builds one of these
    per repaint.

    `mode` is decided by the app (it is the only thing that can see whether
    the reader is pinned) and rendered here. The precedence between them is
    documented on `status_line`.
    """

    mode: str = "off"
    events: int = 0            # in the account on screen, as of the last read
    new_events: int = 0        # appended since, not yet read
    pending_fort: str = ""     # a fort DF is writing that we are not showing
    age_seconds: float = None  # since the last completed read; None = never
    last_write: float = None   # epoch seconds the log was last appended to


def _ago(seconds):
    """How long ago, in the coarsest unit that is still true.

    Coarse on purpose past a minute: a fort you finished playing two hours
    ago should say so rather than counting seconds at you forever, and the
    difference between 3s and 4s is the only place precision earns anything.
    """
    if seconds is None:
        return "not read yet"
    if seconds < 60:
        return f"{int(seconds)}s ago"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    return f"{int(seconds // 3600)}h ago"


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _since(stamp, now):
    """A wall-clock moment, as short as it can be and still be unambiguous."""
    then, today = time.localtime(stamp), time.localtime(now)
    if then[:3] == today[:3]:
        return f"{then.tm_hour:02d}:{then.tm_min:02d}"
    day = f"{then.tm_mday} {_MONTHS[then.tm_mon - 1]}"
    return day if then.tm_year == today.tm_year else f"{day} {then.tm_year}"


def is_idle(last_write, now):
    """Whether the log has been silent long enough to stop saying LIVE."""
    return bool(last_write) and now - last_write > IDLE_AFTER_SECONDS


def status_line(state, now=None):
    """One row, the whole feature's user-visible surface.

    The modes, in the precedence the app applies them:

    ``off``            following is switched off entirely.
    ``switching``      a fort swap is happening right now. Beats ``reading``
                       because the swap IS a read, and naming the fort being
                       moved to is the more useful of the two things to say.
    ``reading``        a refresh is in flight. The one state the handed-down
                       set did not have, and the only feedback during the
                       ~1.8s a rebuild takes -- while pinned we deliberately
                       skip the waiting placeholder, so without this the
                       screen sits unchanged with nothing saying why.
    ``paused_pending`` paused, and DF has started writing a different fort.
    ``paused``         paused: the reader moved off the live edge.
    ``live_pending``   pinned, but a fort swap is still on offer. Reached by
                       resuming while an offer stood -- resuming must not
                       teleport you, so the offer outlives it and needs
                       somewhere to be said.
    ``ended``          the log's newest sitting carries its end marker.
    ``idle``           no end marker, but nothing written for a while. Still
                       following: the next line DF writes turns it live.
    ``live``           pinned, following, nothing outstanding.
    """
    if state.mode == "off":
        return "○ live off · F to follow"
    if state.mode == "switching":
        return f"● LIVE  {state.pending_fort} is now being written — switching…"
    if state.mode == "reading":
        if state.new_events:
            return f"◐ LIVE  reading {state.new_events:,} new events…"
        return "◐ LIVE  reading the fort…"
    if state.mode == "paused_pending":
        return (f"⏸ paused · {state.pending_fort} is now being written · "
                "F F to follow it")
    if state.mode == "paused":
        if not state.new_events:
            # Reached by stepping off the live edge before anything has been
            # appended. "0 new events" is the arithmetic rather than the
            # fact, and reads as a count worth acting on.
            return "⏸ paused · nothing new yet · F to resume"
        return f"⏸ paused · {state.new_events:,} new events · F to resume"
    if state.mode == "live_pending":
        return f"● LIVE  {state.pending_fort} is now being written · F to follow it"
    if state.mode == "ended":
        return f"■ the fort was put away · {state.events:,} events"
    if state.mode == "idle":
        when = _since(state.last_write, time.time() if now is None else now)
        return f"○ IDLE  nothing written since {when} · {state.events:,} events"
    return (f"● LIVE  following the latest season · {state.events:,} events"
            f" · updated {_ago(state.age_seconds)}")


def fingerprint(directory):
    """`(total bytes, newest mtime)` across the logs in `directory`.

    The gate that makes polling free. A finished fort returns the same tuple
    every ten seconds forever, and the tick returns having done nothing --
    which is what lets follow mode be on by default.

    Size *and* mtime, not either alone. Append is the only write DFHack
    makes, so size is the signal that cannot be blurred by filesystem mtime
    granularity; mtime is what still moves when a brand-new session file
    replaces one of the same length. Missing or unreadable files count as
    nothing rather than raising: this runs on a timer against a directory
    another process is writing, so a file disappearing mid-glob is a normal
    event, not an error.
    """
    directory = Path(directory)
    if not directory.is_dir():
        return (0, 0.0)
    total = 0
    newest = 0.0
    for path in session_files(directory):
        try:
            stat = path.stat()
        except OSError:
            continue
        total += stat.st_size
        newest = max(newest, stat.st_mtime)
    return (total, newest)


@contextmanager
def quiet_torn_lines(enabled):
    """Silence `schema.parse_line`'s warnings, for live refreshes only.

    DFHack flushes per event, so the last line in the file is routinely half
    written when we read it. `parse_line` warns rather than raising (which is
    right -- the next refresh gets the whole line), but a `warnings.warn`
    goes to stderr, and stderr through a running Textual app corrupts the
    screen. Every ten seconds.

    Scoped to the call site rather than filtered globally, and never applied
    to the batch path: a torn line in `--text` is a real thing the reader
    should be told about, because there is no next refresh coming.

    The footgun, stated because it is invisible: `catch_warnings` mutates
    process-global state, so this is only safe while exactly one load runs at
    a time. It is -- `_load_worker` is `exclusive=True, group="load"` -- but
    a second concurrent worker would silently take this suppression with it.
    """
    if not enabled:
        yield
        return
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield
