"""Phase 9: "unknown" was a mislabel, not missing data.

`unit.counters.death_cause` is -1 for 586 of 614 real logged deaths, and
that is DF's normal value -- it assigns a cause code only for *special*
deaths (drowning, collision, cave-in, old age). Death by wounds is the
default and gets none. DFHack's own deathcause.lua renders -1 as literally
"died".

The Lua wrote the string "unknown" for all of them. That became a single
586-tall bar in the deaths-by-cause chart, which read as a broken pipeline
while 489 of those very deaths knew exactly who killed them.

Two things are tested here, both silent-failure shaped:

1. The classifier is conservative in the right direction. It must not
   invent a verdict DF declined to give, and must not let the slaughter
   mark overrule evidence of an actual killing.
2. Logs written before this phase -- every log in logs/raw -- still
   classify and render, since they carry the literal string "unknown" and
   no autopsy at all.
"""

import pytest

from analysis import schema
from bard import curate


def _death(**payload):
    base = {"unit_id": 1, "race": 1, "race_name": "llama", "cause_id": -1}
    base.update(payload)
    return base


# ------------------------------------------------------------------
# DF's own verdict wins whenever it gave one.
# ------------------------------------------------------------------

def test_a_recorded_cause_is_used_verbatim():
    assert schema.classify_death(_death(cause="DROWN", cause_id=5)) == "drown"


def test_a_recorded_cause_beats_the_autopsy():
    """DF said COLLISION; wounds are present too. DF wins."""
    row = _death(cause="COLLISION", cause_id=9,
                 autopsy={"wound_count": 3, "stored_fat": 0})
    assert schema.classify_death(row) == "collision"


# ------------------------------------------------------------------
# The pre-phase-9 sentinel.
# ------------------------------------------------------------------

def test_the_old_unknown_string_is_not_treated_as_a_cause():
    """Every existing log says cause="unknown". Taking that literally would
    keep the exact bar this phase exists to remove."""
    assert schema.classify_death(_death(cause="unknown")) == schema.UNRECORDED_DEATH


def test_an_old_log_with_a_killer_is_classified_as_wounds():
    """The 489-of-614 case: no cause, no autopsy, but a known killer."""
    row = _death(cause="unknown", killer_unit_id=77, killer_race_name="olm man")
    assert schema.classify_death(row) == "wounds"


# ------------------------------------------------------------------
# Butchery -- the only signal DF gives is the slaughter mark.
# ------------------------------------------------------------------

def test_a_marked_animal_with_no_killer_or_wounds_is_butchered():
    row = _death(marked_for_slaughter=True, autopsy={"wound_count": 0})
    assert schema.classify_death(row) == "butchered"


def test_a_marked_animal_that_was_killed_is_not_butchered():
    """`slaughter` is BUTCHERABLE -- "marked for slaughter". An animal
    marked for the butcher can still be eaten by a goblin first, and
    calling that butchery would erase the ambush."""
    row = _death(marked_for_slaughter=True, killer_unit_id=99,
                 autopsy={"wound_count": 0})
    assert schema.classify_death(row) == "wounds"


def test_a_marked_animal_with_wounds_is_not_butchered():
    row = _death(marked_for_slaughter=True, autopsy={"wound_count": 4})
    assert schema.classify_death(row) == "wounds"


# ------------------------------------------------------------------
# Inference stays conservative.
# ------------------------------------------------------------------

def test_starvation_is_claimed_only_at_the_documented_threshold():
    """stored_fat's own df-structures comment: "hunger leads to death only
    when 0". Anything above that is not starvation."""
    assert schema.classify_death(
        _death(autopsy={"stored_fat": 0})) == "starvation"
    assert schema.classify_death(
        _death(autopsy={"stored_fat": 1})) == schema.UNRECORDED_DEATH


def test_low_blood_is_not_guessed_into_a_verdict():
    """DF has its own BLEED cause and does set it. Second-guessing that
    with a made-up percentage would invent a cause DF declined to give."""
    row = _death(autopsy={"blood_count": 12, "blood_max": 1000,
                          "wound_count": 2})
    assert schema.classify_death(row) == "wounds"


def test_an_empty_record_says_so():
    assert schema.classify_death(_death()) == schema.UNRECORDED_DEATH
    assert schema.classify_death({}) == schema.UNRECORDED_DEATH
    assert schema.classify_death(None) == schema.UNRECORDED_DEATH


# ------------------------------------------------------------------
# Prose.
# ------------------------------------------------------------------

def test_a_butchered_animal_reads_as_slaughtered_not_died():
    row = _death(name="Llama (tame)", marked_for_slaughter=True,
                 autopsy={"wound_count": 0})
    assert curate._fmt_unit_death(row) == "Llama (tame) was slaughtered."


def test_damage_is_reported_when_df_named_no_cause():
    """Phase 10. These two assertions used to read `last_wound`, and they
    PASSED for the whole life of that field while it was never once
    populated in a real game -- `unit.body.wounds` is already empty when
    onUnitDeath fires. A test can only ever confirm the code does what it
    was told; it cannot notice that the code never runs."""
    row = _death(name="Urist", killer_race_name="goblin", killer_unit_id=5,
                 autopsy={"damaged_parts": [
                     {"part": "head", "flags": ["bone_loss", "muscle_loss"]}]})
    line = curate._fmt_unit_death(row)
    assert "slain by a goblin" in line
    assert "the head shattered" in line


def test_the_worst_flag_on_a_part_wins():
    """A part carrying both bone_loss and muscle_loss is shattered, not
    mangled. Taking whichever flag came first would under-report it."""
    row = _death(name="Urist", autopsy={"damaged_parts": [
        {"part": "left arm", "flags": ["muscle_loss", "missing", "bone_damage"]}]})
    assert "the left arm missing" in curate._fmt_unit_death(row)


def test_injuries_are_ranked_and_capped():
    """A cave-in damages nearly every body part; listing all of them is an
    inventory, not a sentence. The worst two survive, in order."""
    row = _death(name="Urist", autopsy={"damaged_parts": [
        {"part": "left foot", "flags": ["muscle_loss"]},
        {"part": "head", "flags": ["missing"]},
        {"part": "right lung", "flags": ["organ_loss"]},
        {"part": "nose", "flags": ["organ_damage"]},
    ]})
    line = curate._fmt_unit_death(row)
    assert "the head missing and the right lung destroyed" in line
    assert "foot" not in line and "nose" not in line


def test_bruising_is_not_an_injury():
    """skin_damage and bare muscle_damage happen in every sparring session.
    Reported, they would have each soldier reading as mortally wounded."""
    row = _death(name="Urist", autopsy={"damaged_parts": [
        {"part": "left arm", "flags": ["skin_damage", "muscle_damage"]}]})
    assert curate._fmt_unit_death(row) == "Urist died."


def test_damage_classifies_as_wounds_without_a_killer():
    row = _death(autopsy={"damaged_parts": [
        {"part": "head", "flags": ["bone_loss"]}]})
    assert schema.classify_death(row) == "wounds"


def test_a_wound_count_from_a_future_df_still_counts():
    """wound_count is kept as a canary: always 0 today, but if a DF update
    ever populates it we want that to register rather than be ignored."""
    assert schema.classify_death(_death(autopsy={"wound_count": 3})) == "wounds"


def test_the_autopsy_stays_quiet_when_df_named_a_cause():
    """DF's own verdict is the sentence; the wound detail would just make
    it longer without adding anything."""
    row = _death(name="Urist", cause="DROWN", cause_id=5,
                 autopsy={"wound_count": 1,
                          "last_wound": {"body_part": "head",
                                         "severed_part": True}})
    line = curate._fmt_unit_death(row)
    assert line == "Urist drowned."
    assert "severed" not in line


# ------------------------------------------------------------------
# Phrasing. A bare lowercased enum name reads as an enum.
# ------------------------------------------------------------------

@pytest.mark.parametrize("cause,expected", [
    ("DROWN", "Urist drowned."),
    ("CAVEIN", "Urist was crushed by a cave-in."),
    ("OLD_AGE", "Urist died of old age."),
    ("STRUCK_DOWN", "Urist was struck down."),
    ("COLLISION", "Urist didn't survive a collision."),
    ("BLEED", "Urist bled to death."),
])
def test_df_causes_read_as_english(cause, expected):
    assert curate._fmt_unit_death(_death(name="Urist", cause=cause)) == expected


def test_an_unphrased_cause_falls_back_rather_than_breaking():
    """Enum values DFHack itself has no prose for, and anything a future DF
    version adds, must still produce a sentence."""
    line = curate._fmt_unit_death(_death(name="Urist", cause="SOME_NEW_THING"))
    assert line == "Urist died of some new thing."


# ------------------------------------------------------------------
# DF has its own SLAUGHTER cause -- it must not split the bar.
# ------------------------------------------------------------------

def test_dfs_own_slaughter_cause_agrees_with_the_inferred_one():
    """Missed on the first pass by reading only the head of the death_type
    enum. If DF names it and the heuristic guesses it, both have to land on
    the same token or butchered livestock splits across two chart bars."""
    named = _death(cause="SLAUGHTER", cause_id=42)
    inferred = _death(marked_for_slaughter=True, autopsy={"wound_count": 0})
    assert schema.classify_death(named) == "butchered"
    assert schema.classify_death(named) == schema.classify_death(inferred)


def test_dfs_own_slaughter_cause_reads_as_slaughtered():
    row = _death(name="Llama (tame)", cause="SLAUGHTER", cause_id=42)
    assert curate._fmt_unit_death(row) == "Llama (tame) was slaughtered."


# ------------------------------------------------------------------
# The chart and the account must not disagree.
# ------------------------------------------------------------------

def test_starvation_reaches_the_account_not_just_the_chart():
    """Regression: classify_death returned "starvation" while the prose said
    only "X died", because the formatter read `cause` and DF names none."""
    row = _death(name="Kadol", autopsy={"stored_fat": 0, "wound_count": 0})
    assert schema.classify_death(row) == "starvation"
    assert curate._fmt_unit_death(row) == "Kadol starved to death."


def test_old_logs_still_render():
    """No autopsy key at all -- the shape of every death in logs/raw."""
    row = _death(name="Troglodyte", cause="unknown",
                 killer_race_name="olm man", killer_unit_id=3)
    assert curate._fmt_unit_death(row) == "Troglodyte died, slain by a olm man."


@pytest.mark.parametrize("autopsy", [None, {}, "not a dict", []])
def test_a_malformed_autopsy_does_not_crash(autopsy):
    row = _death(name="Urist", autopsy=autopsy)
    assert curate._fmt_unit_death(row).endswith(".")
    assert schema.classify_death(row) in (schema.UNRECORDED_DEATH, "wounds")


# ------------------------------------------------------------------
# NaN. classify_death runs on raw payload dicts AND on dataframe rows,
# and pandas fills a missing field with NaN -- for which bool() is True.
# ------------------------------------------------------------------

NAN = float("nan")


def test_a_nan_killer_is_absent_not_present():
    """The bug this caught: `if row.get("killer_unit_id")` is True for NaN,
    so 91 of 550 real deaths were classified as death-by-wounds on the
    strength of a killer that wasn't there. Nothing raised; the chart just
    reported 529 wound deaths when only 489 rows have a killer."""
    row = _death(cause="unknown", killer_unit_id=NAN)
    assert schema.classify_death(row) == schema.UNRECORDED_DEATH


def test_a_nan_cause_does_not_become_a_bar_labelled_nan():
    assert schema.classify_death(_death(cause=NAN)) == schema.UNRECORDED_DEATH


def test_a_nan_slaughter_mark_does_not_butcher_anything():
    row = _death(marked_for_slaughter=NAN, autopsy={"wound_count": NAN})
    assert schema.classify_death(row) == schema.UNRECORDED_DEATH


def test_a_nan_wound_count_is_not_a_wound():
    row = _death(cause="unknown", autopsy={"wound_count": NAN,
                                           "stored_fat": NAN})
    assert schema.classify_death(row) == schema.UNRECORDED_DEATH


def test_real_dataframe_rows_classify_the_same_as_payload_dicts():
    """The two call paths must agree; this is the seam the NaN bug lived in."""
    pd = pytest.importorskip("pandas")
    payloads = [
        _death(cause="unknown", killer_unit_id=7),
        _death(cause="unknown"),
        _death(cause="DROWN", cause_id=5),
    ]
    frame = pd.DataFrame(payloads)
    from_rows = [schema.classify_death(r.to_dict())
                 for _, r in frame.iterrows()]
    from_dicts = [schema.classify_death(p) for p in payloads]
    assert from_rows == from_dicts == ["wounds", schema.UNRECORDED_DEATH, "drown"]


# ------------------------------------------------------------------
# Chart capping. `death_type` has 55 values and 46 are reachable in a
# fort, while app.py sizes a bar chart as 12 + bars * (widest + 2) --
# so an uncapped cause chart widens until it's unreadable.
# ------------------------------------------------------------------

def _chart(payloads):
    pd = pytest.importorskip("pandas")
    from bard import charts
    return charts.deaths_by_cause({"deaths": pd.DataFrame(payloads)}, None)


def _many_causes(n, per=5):
    return [{"cause": f"CAUSE_{i:02d}", "cause_id": 1}
            for i in range(n) for _ in range(per)]


def test_a_short_cause_list_is_not_capped():
    chart = _chart(_many_causes(5))
    assert len(chart.labels) == 5
    assert "other" not in chart.labels


def test_a_long_cause_list_is_capped():
    from bard import charts
    chart = _chart(_many_causes(30))
    assert len(chart.labels) == charts.MAX_CAUSE_BARS
    assert chart.labels[-1] == "other"


def test_capping_preserves_the_death_count():
    """The whole reason this doesn't use .head() like deaths_by_race does:
    bars that stop summing to the number of deaths misreport the fort."""
    payloads = _many_causes(30, per=5)
    chart = _chart(payloads)
    assert sum(chart.values) == len(payloads)


def test_other_is_last_even_when_it_outweighs_kept_bars():
    """Readers scan a bar chart expecting the ranking to be real, and
    "other" is a bucket rather than a cause -- so it stays at the end even
    when the folded tail is the biggest single bar."""
    payloads = [{"cause": "COMMON", "cause_id": 1}] * 40
    payloads += _many_causes(30, per=9)  # tail sums far above COMMON
    chart = _chart(payloads)
    assert chart.labels[-1] == "other"
    assert chart.values[-1] > max(chart.values[:-1])


def test_the_note_says_how_many_were_folded():
    chart = _chart(_many_causes(30))
    assert "19 rarer causes grouped as 'other'." in chart.note


def test_the_unrecorded_warning_counts_the_whole_fort_not_the_visible_bars():
    """The share is a fact about the fort, so its denominator has to be
    every death -- including any folded into "other".

    Note the warning's own subject can't actually be folded: anything over
    25% of the total cannot be crowded out of the top 11. What this pins
    down is the denominator, which *would* go wrong the moment capping
    switched from folding to dropping (the way deaths_by_race's .head(12)
    does), since the note is built from the same counts the bars are.
    """
    payloads = [{"cause": None} for _ in range(600)]      # -> unrecorded
    payloads += _many_causes(30, per=30)                  # 900 more
    chart = _chart(payloads)
    assert "left no trace at all" in chart.note
    assert "600 of 1500" in chart.note
    assert sum(chart.values) == 1500
