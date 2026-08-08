"""Stop hook: run the test suite before the turn is allowed to end.

Closes the gap between "I believe the tests pass" and "the tests pass".
Nothing here is clever; the value is that it is not optional.

Exit codes (per Claude Code's hook contract):
  0  let the turn end
  2  BLOCK the turn ending; stderr is fed back to Claude, which then has to
     deal with the failure rather than reporting success

The loop guard is the only subtle part. Exit 2 on a `Stop` hook prevents
stopping, so a suite that cannot be made green would trap the agent in a
fix-fail-fix cycle forever. Claude Code's docs describe no `stop_hook_active`
field to detect re-entry with, so the guard is ours: block at most
MAX_BLOCKS times per session, then step aside and let the human see it.

That limit encodes a judgement. Two attempts is enough for a genuine
oversight (a typo, a stale assertion); a third failure means something needs
a decision the agent should not be making alone — a test that encodes the
wrong expectation, an intentionally broken interface, a half-finished
refactor. Blocking past that point isn't rigour, it's a hang.
"""

import json
import os
import subprocess
import sys
import tempfile

MAX_BLOCKS = 2
TIMEOUT_SECONDS = 180


def state_path(session_id):
    safe = "".join(c for c in str(session_id) if c.isalnum() or c in "-_")[:64]
    return os.path.join(tempfile.gettempdir(), f"df-logger-testgate-{safe}.json")


def read_blocks(path):
    try:
        with open(path) as handle:
            return int(json.load(handle).get("blocks", 0))
    except (OSError, ValueError, TypeError):
        return 0


def write_blocks(path, blocks):
    try:
        with open(path, "w") as handle:
            json.dump({"blocks": blocks}, handle)
    except OSError:
        pass  # a hook that can't write its own state must not break the turn


def main():
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        payload = {}

    # The repo root, derived from this file's own location (.claude/hooks/).
    # The `cwd` on stdin is normally right, but it is whatever the harness
    # was launched with -- and on Windows a POSIX-style path from a Git Bash
    # session is not a directory Python can chdir into. Trusting our own
    # location means the gate runs the right suite no matter where it was
    # invoked from; `cwd` is used only if it is genuinely a directory.
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    cwd = payload.get("cwd")
    if not (cwd and os.path.isdir(cwd)):
        cwd = root

    marker = state_path(payload.get("session_id", "unknown"))

    try:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--no-header", "-x"],
            cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        # Don't block on a hung suite -- that's a slow test problem, not a
        # correctness signal, and blocking would make it worse.
        print(f"test gate: pytest exceeded {TIMEOUT_SECONDS}s; not blocking",
              file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"test gate: could not run pytest ({exc}); not blocking",
              file=sys.stderr)
        return 1

    if result.returncode == 0:
        write_blocks(marker, 0)
        return 0

    blocks = read_blocks(marker) + 1
    write_blocks(marker, blocks)

    tail = "\n".join((result.stdout or "").strip().splitlines()[-40:])

    if blocks > MAX_BLOCKS:
        print(
            "test gate: suite still failing after "
            f"{MAX_BLOCKS} attempts — not blocking again, handing this to the "
            "human.\n\n" + tail,
            file=sys.stderr,
        )
        return 1  # non-blocking: shown in the transcript, turn proceeds

    print(
        f"The test suite is failing (attempt {blocks}/{MAX_BLOCKS}). Do not "
        "report this work as complete.\n\n"
        f"{tail}\n\n"
        "Fix the failure, or if the test itself encodes the wrong "
        "expectation, say so explicitly rather than quietly changing it.",
        file=sys.stderr,
    )
    return 2  # blocks the turn ending; stderr goes back to Claude


if __name__ == "__main__":
    sys.exit(main())
