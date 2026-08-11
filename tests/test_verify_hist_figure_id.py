"""The verifier's phase-12 check: does a death carry a historical figure id?

Pinned because the failure it guards is silent and unrecoverable. A memorial
slab records a historical figure; `unit_death` records a unit. Without the
id, a tombstone can never be joined to the death it commemorates -- and it
cannot be backfilled, since resolving a unit to its histfig needs the running
game and a finished log holds only an integer.

So the check must FAIL rather than SKIP on the two shapes that look fine:
citizen deaths with the field simply absent, and the `-1` sentinel written
out as if it were an id.
"""

from analysis import verify_playtest as verify


PHASE12 = {"phase8": True, "phase9": True, "phase10": True, "phase11": True,
           "phase12": True, "clean_utf8": True}


def _death(**payload):
    return {"event_type": "unit_death", "payload": payload}


def _run(rows, ctx=None):
    return verify.check_hist_figure_id(rows, ctx or PHASE12)


def test_a_named_death_carrying_the_id_passes():
    rows = [_death(name='Urist Ducimlolor "Boltcairns", Miner',
                   hist_figure_id=4021)]
    status, detail = _run(rows)
    assert status == verify.PASS
    assert "4021" in detail


def test_named_units_dying_with_no_id_is_a_failure_not_a_skip():
    """DF names historical figures, so an absent id on a named unit is the
    field not being read -- and those graves are already lost."""
    rows = [_death(name='Urist Ducimlolor "Boltcairns", Miner')
            for _ in range(3)]
    status, detail = _run(rows)
    assert status == verify.FAIL
    assert "personal name" in detail


def test_is_citizen_cannot_be_the_discriminator():
    """The first version of this check keyed the FAIL arm on `is_citizen`,
    and `dfhack.units.isCitizen()` is False on EVERY death -- 624 of 624 on
    the real fort, all 81 dwarves included, because a dead unit is no longer
    a member of the fort. That arm could never fire.

    So: a dwarf who died, exactly as the logger records one, with no id. It
    has to FAIL on the name despite `is_citizen` being False.
    """
    rows = [_death(name='Kadol Rimtar "Boltcairns", Fisherdwarf',
                   race_name="dwarf", is_citizen=False, is_animal=False)]
    status, detail = _run(rows)
    assert status == verify.FAIL
    assert "personal name" in detail


def test_the_sentinel_written_as_an_id_fails():
    """-1 is DF saying "no historical figure". Logged as a join key it would
    match every anonymous animal to every other one -- worse than absence."""
    rows = [_death(name="Llama", is_animal=True, hist_figure_id=-1)]
    status, detail = _run(rows)
    assert status == verify.FAIL
    assert "-1" in detail


def test_only_anonymous_wildlife_dying_is_a_skip():
    """Wildlife genuinely has no histfig, so this is "the fort never
    exercised it" -- the check has seen nothing and must not go green."""
    rows = [_death(name="Cave Crocodile", is_animal=True) for _ in range(5)]
    status, detail = _run(rows)
    assert status == verify.SKIP
    assert "historical figure" in detail


def test_anonymous_animals_without_the_id_do_not_drag_down_a_named_one():
    rows = [_death(name="Crundle"),
            _death(name='Urist Ducimlolor, Miner', hist_figure_id=17)]
    status, detail = _run(rows)
    assert status == verify.PASS
    assert "1/2" in detail


def test_an_anonymous_pet_with_an_id_still_counts():
    """Two tame rabbits logged as a bare `Bunny (tame)` carried real ids, so
    "anonymous" must not be read as "should have no id" -- the claim only
    runs the other way."""
    rows = [_death(name="Bunny (tame)", is_animal=True, hist_figure_id=3594)]
    status, detail = _run(rows)
    assert status == verify.PASS
    assert "3594" in detail


def test_an_old_log_is_skipped_rather_than_failed():
    """A log written before the field existed must report its vintage, not
    four fake failures -- the mistake that made this project stamp a version
    in the first place."""
    rows = [_death(name="Urist Ducimlolor, Miner")]
    status, detail = _run(rows, dict(PHASE12, phase12=False))
    assert status == verify.SKIP
    assert "predates" in detail


def test_nothing_dying_is_a_skip():
    status, _detail = _run([{"event_type": "session_started", "payload": {}}])
    assert status == verify.SKIP
