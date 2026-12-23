"""The verifier's discrimination check -- the one phase 10 needed.

Phase 10 shipped looking verified. Its checks asked whether `damaged_parts`
was present and whether a part resolved to a readable word; both were true,
both went green, and underneath, `missing` was set on 89 of 89 parts of every
dwarf and 43 of 43 of every llama. A butchered animal and a dwarf run through
with a spear produced identical words.

A presence check cannot see that, which is the whole point: these tests are
about a check that must FAIL on data that is present, well-formed, readable
and useless. A check that cannot fail is not a check.
"""

import pytest

from analysis import verify_playtest as verify


PHASE10 = {"phase8": True, "phase9": True, "phase10": True, "clean_utf8": True}


def _death(parts):
    """One unit_death envelope. `parts` is [(part name, [flags]), ...]."""
    return {
        "event_type": "unit_death",
        "payload": {"unit_id": 1, "autopsy": {"damaged_parts": [
            {"part": name, "flags": list(flags)} for name, flags in parts]}},
    }


def _body(total, severe, flags=("bone_loss",), always=("missing",)):
    """A creature of `total` parts, `severe` of them carrying `flags`.

    `always` is on every part, mirroring how DF really reports a corpse.
    """
    return _death([
        (f"part {i}", list(always) + (list(flags) if i < severe else []))
        for i in range(total)])


def _run(rows, known=None):
    """The check, with KNOWN_CONSTANT_FLAGS swapped out for the test."""
    saved = dict(verify.KNOWN_CONSTANT_FLAGS)
    verify.KNOWN_CONSTANT_FLAGS.clear()
    verify.KNOWN_CONSTANT_FLAGS.update(known or {})
    try:
        return verify.check_damage_discriminates(rows, PHASE10)
    finally:
        verify.KNOWN_CONSTANT_FLAGS.clear()
        verify.KNOWN_CONSTANT_FLAGS.update(saved)


def test_a_flag_on_every_part_of_every_body_fails():
    """The exact shape of the real data: `missing` on 89 of 89 parts, on
    every death, with nothing else to tell one corpse from another."""
    rows = [_body(89, 0, always=("missing",)) for _ in range(20)]
    status, detail = _run(rows)
    assert status == verify.FAIL
    assert "missing" in detail


def test_it_fails_on_the_real_shape_even_when_other_flags_vary():
    """Phase 10's actual situation. `bone_loss` did vary -- 0 to 76 parts --
    so "is there any signal here" would have gone green while the flag the
    account ranked first was a constant."""
    rows = [_body(89, severe, always=("missing",))
            for severe in (0, 4, 18, 41, 76, 76, 2, 33, 61, 8)]
    status, detail = _run(rows)
    assert status == verify.FAIL
    assert "missing" in detail


def test_a_recorded_constant_passes_and_is_still_named():
    """Knowledge is what turns this green -- not silence. The constant has
    to appear in the PASS text every run, because an allow-list that hides
    its contents is how this project lost 324 announcement categories for
    four phases."""
    rows = [_body(89, severe, always=("missing",))
            for severe in (0, 4, 18, 41, 76, 76, 2, 33, 61, 8)]
    status, detail = _run(rows, {"missing": "DF marks the whole body"})
    assert status == verify.PASS
    assert "missing" in detail
    assert "bone_loss" in detail


def test_data_where_nothing_varies_at_all_fails():
    """Every flag present is a constant, all of them recorded. There is
    nothing wrong with any single flag and the data still says nothing."""
    rows = [_body(50, 50, flags=(), always=("missing", "bone_loss"))
            for _ in range(12)]
    status, detail = _run(rows, {"missing": "known", "bone_loss": "known"})
    assert status == verify.FAIL
    assert "not one of them varies" in detail


def test_a_flag_that_varies_between_bodies_passes():
    rows = [_body(50, severe, always=()) for severe in (0, 3, 17, 44, 9, 25)]
    status, detail = _run(rows)
    assert status == verify.PASS
    assert "bone_loss" in detail


def test_a_flag_on_every_body_but_not_every_part_is_not_constant():
    """"On every death" alone is not the failure -- a wound every corpse
    has *somewhere* still separates a light one from a total one. Both
    halves have to be near-total before a flag stops meaning anything."""
    rows = [_body(50, severe, always=()) for severe in (1, 6, 22, 49, 3, 30)]
    status, _detail = _run(rows)
    assert status == verify.PASS


def test_no_damaged_parts_is_skip_not_pass():
    """A fort where nothing died has not verified anything. SKIP exists so
    "verified" cannot quietly come to mean "didn't crash"."""
    status, _detail = _run([{"event_type": "unit_death", "payload": {}}])
    assert status == verify.SKIP


def test_an_old_log_is_skipped_rather_than_failed():
    """Grading a log written before the code is four fake failures and a
    tool nobody reads."""
    rows = [_body(89, 0)]  # constant `missing`, which a current log would fail on
    saved = dict(verify.KNOWN_CONSTANT_FLAGS)
    verify.KNOWN_CONSTANT_FLAGS.clear()
    try:
        status, detail = verify.check_damage_discriminates(
            rows, dict(PHASE10, phase10=False))
    finally:
        verify.KNOWN_CONSTANT_FLAGS.update(saved)
    assert status == verify.SKIP
    assert "predates" in detail


@pytest.mark.parametrize("bodies", [1, 60])
def test_one_spared_part_does_not_rescue_a_constant(bodies):
    """NEAR_ALL, not 1.0. One animal dying with a single undamaged part must
    not be the difference between "constant" and "signal" -- 99 of 100 parts
    on every body is 99%, and still says nothing about how anything died."""
    rows = [_body(100, 99, flags=(), always=("missing",)) for _ in range(bodies)]
    status, _detail = _run(rows)
    assert status == verify.FAIL


def test_two_deaths_are_too_few_to_say_nothing_varies():
    """The scripted playtest: a dwarf bled out and a llama starved, neither
    with a wound. That is no evidence against the wounds of the next one."""
    rows = [_body(50, 50, flags=(), always=("missing",)) for _ in range(2)]
    status, _detail = _run(rows, {"missing": "known"})
    assert status == verify.SKIP


# -- the map (logger 19) ------------------------------------------------------

def _ground(tmp_path, runs="?*200 1*50 1m7*6", done=True, tick=2, **changes):
    import json
    lines = [{"ground": 1, "x": 16, "y": 16, "z": 1, "region_z": 0},
             {"z": 0, "runs": runs}]
    if done:
        lines.append({"done": True, "buildings": [], "year": 1, "tick": 2})
    (tmp_path / "ground_x.jsonl").write_text(
        "\n".join(json.dumps(line) for line in lines), "utf-8")
    scan = {"file": "ground_x.jsonl", "tiles": 256, "seen": 56,
            "busy_ms": 40, "frames": 10, "slowest_ms": 9, **changes}
    return verify.check_ground(
        [{"event_type": "ground_scanned", "payload": scan, "year": 1,
          "tick": tick}],
        {"logger19": True, "path": str(tmp_path / "session_x.jsonl")})[0]


def test_a_whole_map_passes(tmp_path):
    assert _ground(tmp_path) == verify.PASS


@pytest.mark.parametrize("broken", [
    {"runs": "?*200 1*50"}, {"done": False}, {"seen": 57},
    {"runs": "?*256", "seen": 0}, {"busy_ms": 250},
    {"tick": 3}])
def test_a_map_that_is_wrong_fails(tmp_path, broken):
    assert _ground(tmp_path, **broken) == verify.FAIL


def test_no_scan_is_not_a_broken_scan(tmp_path):
    ctx = {"logger19": True, "path": str(tmp_path / "session_x.jsonl")}
    assert verify.check_ground([], ctx)[0] == verify.SKIP
    assert _ground(tmp_path, file="gone.jsonl") == verify.SKIP


def _wounds(rows):
    return verify.check_wounds_and_body_part(rows, PHASE10)


def test_a_corpse_is_not_proof_that_wounds_are_read():
    """The check passed on the one flag every corpse carries, 15 of 15, while
    four butchered animals were charted as wounded."""
    assert _wounds([_body(9, 0)] * 4)[0] == verify.SKIP
    status, detail = _wounds([_body(9, 0)] * 3 + [_body(9, 2)])
    assert status == verify.PASS and "1/4" in detail
