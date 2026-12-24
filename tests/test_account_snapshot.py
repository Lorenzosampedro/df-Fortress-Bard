"""The whole account, rendered, diffed against a committed golden file.

Every other test in this suite checks one function against inputs chosen to
exercise it. That catches a lot, and it missed three real bugs in one
afternoon -- all of which were found instead by rendering sample output and
reading it:

  * `classify_death` returned "starvation" while the account beside it said
    only "Kadol died", because the formatter never consulted the classifier.
    Both were individually correct and individually tested.
  * `death_type.SLAUGHTER` was unhandled, so DF-named butchery and inferred
    butchery produced different tokens.
  * "died of cavein" read as an enum rather than as English.

None of those are unit-testable failures in one function. They are failures
of *composition* -- the pieces agreeing with each other and adding up to
something a person would want to read. The only way to see them is to look
at the finished thing.

So this test is the finished thing. It renders a fixture session through the
exact path `python -m bard --text` uses and diffs it against
`session_snapshot.expected.txt`. A change in output is not automatically a
failure -- most will be deliberate -- but it must be *seen* and consciously
re-blessed rather than discovered three phases later.

To re-bless after an intentional change:

    UPDATE_SNAPSHOT=1 python -m pytest tests/test_account_snapshot.py

then read the diff in `git diff` before committing it. That reading is the
point of the test; skipping it makes the file a rubber stamp.
"""

import difflib
import io
import os
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
LOG = FIXTURES / "session_snapshot.jsonl"
GOLDEN = FIXTURES / "session_snapshot.expected.txt"


def render_account(log_path):
    """Mirror of bard.__main__._print_text, minus argument parsing and I/O.

    Deliberately built from the same calls in the same order rather than by
    invoking main(): the indexes are built from the WHOLE timeline, not the
    session being rendered, and that distinction is load-bearing (a
    session-scoped index silently drops most joins -- see curate.curate).
    Rebuilding it here keeps that visible; calling main() would hide it.
    """
    from analysis.fort_views import (
        build_report_attribution,
        build_unit_names,
    )
    from analysis.ingest import (
        load_timeline,
        split_sessions,
    )
    from bard import curate

    timeline = load_timeline(str(log_path))
    sessions = split_sessions(timeline)
    attribution = build_report_attribution(timeline)
    unit_names = build_unit_names(timeline)

    session = sessions[-1]
    return curate.render(
        curate.curate(session["events"], attribution, unit_names),
        f"The Bard sings of {session['label']}",
    )


def test_the_account_matches_the_golden_file():
    actual = render_account(LOG)

    if os.environ.get("UPDATE_SNAPSHOT"):
        io.open(GOLDEN, "w", encoding="utf-8", newline="\n").write(actual)
        pytest.skip("snapshot re-blessed — review `git diff` before committing")

    if not GOLDEN.exists():
        io.open(GOLDEN, "w", encoding="utf-8", newline="\n").write(actual)
        pytest.fail(
            f"no golden file yet; wrote one to {GOLDEN.name}. "
            "Read it, and commit it if it is what the Bard should say."
        )

    expected = io.open(GOLDEN, encoding="utf-8").read()
    if actual != expected:
        diff = "\n".join(difflib.unified_diff(
            expected.splitlines(), actual.splitlines(),
            fromfile="expected", tofile="actual", lineterm="",
        ))
        pytest.fail(
            "The rendered account changed.\n\n"
            f"{diff}\n\n"
            "If this is intended, re-bless with:\n"
            "  UPDATE_SNAPSHOT=1 python -m pytest tests/test_account_snapshot.py"
        )


# ------------------------------------------------------------------
# Invariants the golden file can't express on its own. A snapshot proves
# the output didn't change; these say what has to be true of any version
# of it, so an accidental re-blessing of a broken account still fails.
# ------------------------------------------------------------------

def test_the_account_never_leaks_placeholder_text():
    """The failure shape this whole suite keeps meeting: a value that
    renders as something plausible-looking rather than raising."""
    account = render_account(LOG)
    for leak in ("None", "nan", "unknown", "unrecorded", "{", "}"):
        assert leak not in account, f"{leak!r} leaked into the account"


def test_every_season_of_the_fixture_is_represented():
    """A silently dropped event type would most likely take a whole season
    heading with it."""
    account = render_account(LOG)
    for season in ("Spring", "Summer", "Autumn", "Winter"):
        assert f"{season}, Year 250" in account


def test_noise_stays_out_of_the_account():
    """CANCEL_JOB is in the fixture on purpose -- it is the single noisiest
    real report type and must not be narrated."""
    account = render_account(LOG)
    assert "cancels" not in account.lower()
    assert "stockpile" not in account.lower()


def test_the_fixture_still_covers_what_it_claims_to():
    """Guards the fixture itself. A snapshot is only as good as the paths
    it exercises, and a fixture quietly losing coverage would make this
    whole file weaker without failing anything."""
    import json

    types = set()
    with io.open(LOG, encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            types.add(row["event_type"])
            if row["event_type"] == "report":
                types.add(row["payload"]["report_type"])

    required = {
        "session_started", "unit_arrival", "population_change", "unit_death",
        "artifact_creation", "artifact_image", "invasion",
        "report_attribution", "player_note", "world_saved", "session_ended",
        "STRANGE_MOOD", "COMBAT_STRIKE_DETAILS", "GHOST_ATTACK",
        "STRESSED_CITIZEN", "CAVE_COLLAPSE", "CARAVAN_ARRIVAL", "CANCEL_JOB",
    }
    assert required <= types, f"fixture lost coverage of {required - types}"
