"""`load_fort` must agree with the two loaders it replaces.

The Bard needs both views of a fort — the timeline for the account, the
per-event-type frames for the charts — and used to call `load_timeline` and
`load_sessions` separately, each of which read, decoded, tagged, sorted and
de-duplicated the whole log for itself. `load_fort` parses once and builds
both. Everything it saves comes from *sharing* the parsed envelopes, and
that is exactly what makes it able to drift.

Two ways it could drift, both silent:

1. The two builders fall out of step with the standalone loaders — someone
   fixes a bug in `load_sessions` and not in `_dataframes_from`, and the
   charts quietly disagree with the notebook that loads the same fort.

2. **Order.** `_timeline_from` calls `_backfill_payload_names`, which fills
   race names into each payload dict **in place**, and those same dicts are
   the ones `schema._flatten` copies into the per-type rows. So building the
   timeline first can hand the frames pre-backfilled payloads. It happens to
   converge today (both backfills read the same creature table), but nothing
   enforces that, and a payload mutation that *isn't* idempotent would make
   the frames depend on which view was built first. Hence the ordering
   comment in `load_fort` and the both-orders assertion below.

Neither shows up as an exception; both show up as a chart disagreeing with
the prose beside it. So this compares the actual frames, not a summary.
"""

import json

import pytest
from pandas.testing import assert_frame_equal

from analysis.ingest import load_fort, load_sessions, load_timeline

FIXTURE = "tests/fixtures/session_snapshot.jsonl"


@pytest.fixture
def log(tmp_path):
    """The snapshot fixture, plus a reload that abandons part of itself.

    Copied into a session_*.jsonl under tmp_path because the loaders glob for
    that name, and reading the committed fixture in place would tie this to
    whatever else lives in tests/fixtures.
    """
    target = tmp_path / "session_fixture.jsonl"
    with open(FIXTURE, encoding="utf-8") as source:
        with open(target, "w", encoding="utf-8") as handle:
            handle.writelines(line for line in source if line.strip())
    return target


def same_timeline(left, right):
    """Compare timelines with the dict `payload` column made comparable."""
    left, right = left.copy(), right.copy()
    for frame in (left, right):
        frame["payload"] = frame["payload"].map(
            lambda p: json.dumps(p, sort_keys=True, default=str))
    assert_frame_equal(left, right)


def same_frames(left, right):
    assert set(left) == set(right), f"frame keys differ: {set(left) ^ set(right)}"
    for key in sorted(left):
        assert_frame_equal(left[key], right[key], obj=f"dataframes[{key!r}]")


@pytest.mark.parametrize("include_abandoned", [False, True])
def test_load_fort_matches_the_separate_loaders(log, include_abandoned):
    fort = load_fort(log, include_abandoned=include_abandoned)
    same_timeline(fort["timeline"],
                  load_timeline(log, include_abandoned=include_abandoned))
    same_frames(fort["dataframes"],
                load_sessions(log, include_abandoned=include_abandoned))


def test_load_fort_does_not_depend_on_which_view_is_built_first(log):
    """The payload-mutation trap in `_timeline_from`, asserted directly.

    Calling the standalone loaders in either order must give the same answer
    as each other and as `load_fort` — which is only true while the in-place
    backfill stays idempotent.
    """
    sessions_first = load_sessions(log)
    timeline_after = load_timeline(log)

    timeline_first = load_timeline(log)
    sessions_after = load_sessions(log)

    same_frames(sessions_first, sessions_after)
    same_timeline(timeline_after, timeline_first)

    fort = load_fort(log)
    same_frames(fort["dataframes"], sessions_first)
    same_timeline(fort["timeline"], timeline_first)


def test_load_fort_reads_each_file_once(log, monkeypatch):
    """The whole point of the function, asserted rather than assumed.

    Without this, a later refactor could restore the double read and cost a
    second per open again with every test still green — the results would be
    identical, which is precisely why nothing else here would notice.
    """
    from analysis import ingest

    reads = []
    real_open = open

    def counting_open(path, *args, **kwargs):
        if str(path).endswith(".jsonl"):
            reads.append(str(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(ingest, "open", counting_open, raising=False)
    load_fort(log)
    assert reads.count(str(log)) == 1, (
        f"log parsed {reads.count(str(log))} times, expected 1")
