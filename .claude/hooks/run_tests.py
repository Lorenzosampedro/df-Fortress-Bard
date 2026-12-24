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

import concurrent.futures
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

MAX_BLOCKS = 2
TIMEOUT_SECONDS = 180
# How many pytests run at once. In one go the suite passed the limit, and a
# gate that times out lets everything through. Measured on 16 threads: eight at
# once were slower than five.
WORKERS = 5
# One test running this long is stuck: pytest says where every thread was and
# exits 1. Without it a stuck thread uses up TIMEOUT_SECONDS, which blocks
# nothing. The slowest test on an overloaded machine took 82 s.
STUCK_SECONDS = 100


def parts_of(root):
    """Every test file, in exactly one list, in the order to run them.

    A file that starts the whole app can take a minute, and nothing about it
    says so beforehand. So each of those is a part of its own and a free worker
    takes the next one; the quick rest share a pytest, to pay for its start
    once. Found afresh each time, so a new file cannot be left out.
    """
    tests = pathlib.Path(root) / "tests"
    files = sorted({*tests.rglob("test_*.py"), *tests.rglob("*_test.py")},
                   key=lambda path: (-path.stat().st_size, str(path)))
    slow = [path for path in files
            if "BardApp" in path.read_text(encoding="utf-8", errors="replace")]
    quick = [path for path in files if path not in slow]
    return [[str(path)] for path in slow] + [
        [str(path) for path in quick[n::WORKERS]]
        for n in range(min(WORKERS, len(quick)))]


def where_stuck(errors, cwd):
    """Of a stuck test's threads, only the lines in this project's own files.

    The whole dump is longer than the 40 lines `main` passes on, so what
    mattered was cut off. Anything that is not such a dump is left as it is.
    """
    lines = errors.splitlines()
    if not any(line.startswith("Timeout (") for line in lines):
        return errors
    ours = str(pathlib.Path(cwd)).lower()
    return "\n" + "\n".join(line for line in lines if line.startswith("Timeout (")
                            or ours in line.lower())


def run_part(files, cwd, deadline):
    """(exit code, output) of pytest over these files; None if out of time."""
    left = deadline - time.monotonic()
    if left <= 0:
        return None, ""
    try:
        # No cache: the parts would all write the same one.
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--no-header", "-x",
             "-p", "no:cacheprovider",
             "-o", f"faulthandler_timeout={STUCK_SECONDS}",
             "-o", "faulthandler_exit_on_timeout=true", *files],
            cwd=cwd, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=left,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        return None, ""
    # Where a stuck test was goes to stderr, the rest of the report to stdout.
    return done.returncode, (done.stdout or "") + where_stuck(done.stderr or "", cwd)


def run_suite(cwd):
    """[(exit code or None, output)] of the parts, stopping at a failure."""
    deadline = time.monotonic() + TIMEOUT_SECONDS
    results = []
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        waiting = [pool.submit(run_part, files, cwd, deadline)
                   for files in parts_of(cwd) or [[]]]
        for done in concurrent.futures.as_completed(waiting):
            if done.cancelled():
                continue
            results.append(done.result())
            if results[-1][0]:
                for other in waiting:
                    other.cancel()
    return results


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
    # A subfolder is a real directory too, and has no tests in it to find.
    if not (cwd and os.path.isdir(os.path.join(cwd, "tests"))):
        cwd = root

    marker = state_path(payload.get("session_id", "unknown"))

    try:
        results = run_suite(cwd)
    except OSError as exc:
        print(f"test gate: could not run pytest ({exc}); not blocking",
              file=sys.stderr)
        return 1

    # A failure in one part counts even when another part ran out of time.
    failed = [output for code, output in results if code]
    if not failed and any(code is None for code, _output in results):
        # Don't block on a hung suite -- that's a slow test problem, not a
        # correctness signal, and blocking would make it worse.
        print(f"test gate: pytest exceeded {TIMEOUT_SECONDS}s; not blocking",
              file=sys.stderr)
        return 1
    if not failed:
        write_blocks(marker, 0)
        return 0

    blocks = read_blocks(marker) + 1
    write_blocks(marker, blocks)

    tail = "\n\n".join("\n".join(output.strip().splitlines()[-40:])
                       for output in failed)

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
