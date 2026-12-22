"""`check_slaughter_flag` must not manufacture a failure out of wildlife.

The bug these tests would have caught: the check asked "did an animal die
without `marked_for_slaughter`" and called that a FAIL. Wildlife is never
marked — a wild boar is not livestock waiting on a butcher — so any session
where only wild animals died reported a broken flag on a build where the
flag worked perfectly.

That happened on a real session (one wild boar, killed by a dwarf hunter,
`civ_id: -1`) and the answer was to read the fort's whole history:

    fort livestock (civ_id != -1)   39 deaths    marked at death   29
    wildlife       (civ_id == -1)   70 deaths    marked at death    0

The 0-of-70 is what makes wildlife *useless* as evidence rather than merely
weak, and the 29 answer the original phase-9 question outright: the flag
survives to the moment of death.

The shape being asserted here is the three-way one, because the failure mode
is a check that cannot tell "the experiment disproved it" from "the fort
never ran the experiment":

    PASS   an animal died still marked
    FAIL   fort livestock was killed on purpose and was NOT marked
    SKIP   only wildlife/strays died — nothing that could carry the flag
"""

import pytest

from analysis import verify_playtest as verify

PHASE9 = {"phase8": True, "phase9": True, "phase10": True, "clean_utf8": True}


def _animal(civ_id=-1, marked=False, was_killed=True, race="wild boar",
            **more):
    """One animal unit_death. Defaults to the exact shape that caused the
    false FAIL: wildlife, unmarked, killed by someone."""
    return {
        "event_type": "unit_death",
        "payload": {
            "unit_id": 1, "is_animal": True, "race_name": race,
            "civ_id": civ_id, "marked_for_slaughter": marked,
            "was_killed": was_killed, **more,
        },
    }


def test_wildlife_dying_unmarked_is_not_a_failure():
    """The regression. A wild boar killed by a hunter proves nothing about
    the flag, because it was never eligible to carry one."""
    status, detail = verify.check_slaughter_flag([_animal()], PHASE9)
    assert status == verify.SKIP, f"got {status}: {detail}"
    assert "wildlife" in detail


def test_a_marked_death_still_passes():
    """The 29 real ones. Any marked death settles the question."""
    status, detail = verify.check_slaughter_flag(
        [_animal(civ_id=265, marked=True, race="llama")], PHASE9)
    assert status == verify.PASS
    assert "survives" in detail


def test_livestock_killed_on_purpose_and_unmarked_still_fails():
    """The check must keep its teeth. This is the real disproof — an owned
    animal the fort killed, with no flag on it — and it has to stay a FAIL,
    or the fix has merely silenced the instrument."""
    status, detail = verify.check_slaughter_flag(
        [_animal(civ_id=265, marked=False, was_killed=True, race="llama")],
        PHASE9)
    assert status == verify.FAIL
    assert "was_killed" in detail


def test_one_marked_llama_outweighs_a_herd_of_wild_boars():
    """Order and proportion must not matter: the claim is existential ("does
    the flag ever survive"), so one positive settles it however much
    irrelevant wildlife is around it."""
    rows = [_animal() for _ in range(20)]
    rows.insert(7, _animal(civ_id=265, marked=True, race="llama"))
    status, _ = verify.check_slaughter_flag(rows, PHASE9)
    assert status == verify.PASS


def test_an_owned_animal_that_died_of_something_else_is_not_evidence():
    """A pet cat dying of old age is livestock, but nobody killed it, so it
    was never a butchery candidate. Only `was_killed` makes it one."""
    status, detail = verify.check_slaughter_flag(
        [_animal(civ_id=265, marked=False, was_killed=False, race="cat")],
        PHASE9)
    assert status == verify.SKIP, f"got {status}: {detail}"


def test_no_animals_at_all_is_still_skip():
    status, _ = verify.check_slaughter_flag([], PHASE9)
    assert status == verify.SKIP


@pytest.mark.parametrize("civ_id", [-1, None])
def test_both_forms_of_no_civilization_count_as_wildlife(civ_id):
    """-1 is DF's sentinel; None is a log written before the field existed.
    Neither is a fort animal, and treating a missing field as ownership is
    how the old NaN-truthiness class of bug gets in (GOTCHAS)."""
    status, _ = verify.check_slaughter_flag([_animal(civ_id=civ_id)], PHASE9)
    assert status == verify.SKIP


@pytest.mark.parametrize("how", [{"cause": "HUNGER"},
                                 {"killer_race_name": "olm man"}])
def test_livestock_that_died_of_something_else_is_no_evidence(how):
    """`was_killed` is set on a starved llama too. All 29 butchered animals on
    the real fort have no cause and no killer; that is what butchery looks
    like, and only that can show the flag being cleared."""
    status, _ = verify.check_slaughter_flag(
        [_animal(civ_id=265, was_killed=True, **how)], PHASE9)
    assert status == verify.SKIP
