"""What an engraving commemorates, and the join it buys.

Phase 15 logs the participants of the `history_event` an art image links,
mapped onto one shared vocabulary. Two things need guarding and they pull in
opposite directions:

**The enrichment must work** on a payload shaped the way the Lua writes it.
Nothing here can run that Lua, so these tests are the specification of the
contract between the two halves — if the Lua writes a different shape, these
pass and the feature is dead. `VERIFY.md` covers that side.

**Old logs must not change.** All 334 `artifact_image` rows on the real fort
predate this phase, carry none of these fields, and never can — the ids they
would need are in the game, not the log. Every enriched branch therefore has
a matching degradation test.
"""

import pandas as pd

from analysis.fort_views import build_museum
from bard import fort_state
from bard.curate import (
    _fmt_artifact_image, _fmt_artifact_scene, _fmt_commemoration,
)


def scene_payload(**payload):
    base = {"item_id": 100, "improvement": 1, "resolved": True,
            "elements": ["Geshud Relicecru", "Tulon Lancedorgans"]}
    base.update(payload)
    return base


# ------------------------------------------------- the enriched vocabulary

def test_a_death_names_the_victim_and_the_slayer_with_their_roles():
    """The reason the phase exists. The elements already name both figures —
    what they cannot say is which one killed the other."""
    line = _fmt_commemoration(scene_payload(
        event_type="HIST_FIGURE_DIED", event_year=100,
        event_subject_name='Geshud Zanegutal "Relicecru"',
        event_actor_name="Tulon Lancedorgans"))
    assert line == ('It commemorates the death of Geshud Zanegutal '
                    '"Relicecru" at the hands of Tulon Lancedorgans in the '
                    'year 100.')


def test_a_slayer_with_no_name_still_gives_its_race():
    """A killer who is no historical figure — a wild beast, an unnamed
    goblin — has `slayer_hf == -1` but still has a race. Same degradation
    the death formatter already makes for `killer_race_name`."""
    line = _fmt_commemoration(scene_payload(
        event_type="HIST_FIGURE_DIED", event_year=114,
        event_subject_name="Urist Toolmirror",
        event_slayer_race="giant cave spider"))
    assert "at the hands of a giant cave spider" in line


def test_a_founding_names_the_settlement():
    """The one case the elements genuinely cannot cover: all three real
    CREATED_SITE scenes read `['the dwarves']` and nothing more."""
    line = _fmt_commemoration(scene_payload(
        event_type="CREATED_SITE", event_year=100,
        event_site_name="Boatmurdered"))
    assert line == "It commemorates the founding of Boatmurdered in the year 100."


def test_the_remaining_three_subtypes_render():
    assert "the making of Suitorwiped by Cilob Scorchringed" in _fmt_commemoration(
        scene_payload(event_type="ARTIFACT_CREATED", event_year=110,
                      event_object_name="Suitorwiped",
                      event_subject_name="Cilob Scorchringed"))
    assert "a masterwork by Nomal Bustshrines" in _fmt_commemoration(
        scene_payload(event_type="MASTERPIECE_CREATED_ITEM", event_year=114,
                      event_subject_name="Nomal Bustshrines"))
    assert "Rakust Treatybrim joining The Bronze Gates" in _fmt_commemoration(
        scene_payload(event_type="ADD_HF_ENTITY_LINK", event_year=97,
                      event_subject_name="Rakust Treatybrim",
                      event_entity_name="The Bronze Gates"))


# ------------------------------------------------- old logs must not change

def test_a_pre_phase_15_death_still_reads_as_it_always_did():
    """334 real rows look exactly like this and always will."""
    line = _fmt_commemoration(scene_payload(
        event_type="HIST_FIGURE_DIED", event_year=100))
    assert line == "It commemorates a death in the year 100."


def test_a_partially_enriched_event_falls_back_rather_than_half_naming():
    """`getReadableName` is behind a pcall in the Lua, so a subject id can
    arrive with no name. Naming half the sentence would read worse than the
    generic one."""
    line = _fmt_commemoration(scene_payload(
        event_type="HIST_FIGURE_DIED", event_year=100,
        event_subject_hf=2821, event_actor_name="Tulon Lancedorgans"))
    assert line == "It commemorates a death in the year 100."


def test_a_nan_name_is_not_a_name():
    """A payload read back through pandas can give the float NaN, whose
    truthiness is True — the bug that once misfiled 91 of 550 deaths with
    nothing raised."""
    line = _fmt_commemoration(scene_payload(
        event_type="CREATED_SITE", event_year=47, event_site_name=float("nan")))
    assert line == "It commemorates the founding of a settlement in the year 47."


def test_an_unmapped_type_says_less_rather_than_an_enum_name():
    line = _fmt_commemoration(scene_payload(
        event_type="SOME_FUTURE_DF_EVENT", event_year=123))
    assert line == "It commemorates an event of the year 123."


def test_three_types_that_had_no_phrase_now_degrade_to_prose():
    """These three account for 6 of the 10 event-carrying scenes on the real
    fort and previously all rendered as the bare "an event of the year N".
    They improve OLD logs, with no Lua involved."""
    for event_type, expected in [
            ("ARTIFACT_CREATED", "the making of an artifact"),
            ("MASTERPIECE_CREATED_ITEM", "the making of a masterwork"),
            ("ADD_HF_ENTITY_LINK", "a figure joining a civilization")]:
        line = _fmt_commemoration(scene_payload(event_type=event_type,
                                                event_year=110))
        assert expected in line, event_type


# ------------------------------------------------------ the split, and its
#                                                        one-line contract

def test_the_liner_notes_still_get_one_composed_line():
    """`_fmt_artifact_image` is the account's single call and its output
    shape is unchanged — the split exists for the Museum's layout only."""
    payload = scene_payload(event_type="HIST_FIGURE_DIED", event_year=100,
                            event_subject_name="Geshud",
                            event_actor_name="Tulon")
    full = _fmt_artifact_image(payload)
    assert "\n" not in full
    assert full.endswith(_fmt_commemoration(payload))
    assert full.startswith("   It bears")


def test_the_scene_alone_drops_the_commemoration():
    payload = scene_payload(event_type="HIST_FIGURE_DIED", event_year=100,
                            event_subject_name="Geshud")
    scene = _fmt_artifact_scene(payload)
    assert "commemorates" not in scene
    assert "It bears Geshud Relicecru" in scene


def test_a_scene_with_no_depiction_is_still_nothing():
    """An event with no elements and no properties is not a scene. The
    commemoration must not resurrect it as one."""
    assert _fmt_artifact_image({"event_type": "HIST_FIGURE_DIED",
                                "event_year": 100,
                                "event_subject_name": "Geshud"}) is None


# ------------------------------------------------------------- the join

def ev(tick, event_type, payload, year=118, season="autumn"):
    return {"absolute_tick": tick, "year": year, "season": season,
            "tick": tick, "event_type": event_type, "payload": payload}


def museum_text(*rows):
    return fort_state.render_museum_page(
        build_museum(pd.DataFrame(list(rows))), "Dangledmines")


JOIN_LINE = "a slab in this fort's cemetery names the same figure"


def test_a_commemorated_death_joins_its_slab_on_the_id():
    """The payoff line, and the whole argument for logging `event_subject_hf`
    alongside the name. Verified against the real fort: the engraving on The
    Rhythm of Respect commemorates the death of hf 2821, and slab 1 stands
    for the same figure."""
    text = museum_text(
        ev(10, "memorial_slab", {"building_id": 1, "topic_hf_id": 2821,
                                 "topic_name": 'Geshud Zanegutal "Relicecru"'}),
        ev(20, "artifact_image", scene_payload(
            event_type="HIST_FIGURE_DIED", event_year=100,
            event_subject_hf=2821,
            event_subject_name='Geshud Zanegutal "Relicecru"',
            event_actor_name="Tulon Lancedorgans")),
    )
    assert JOIN_LINE in text


def test_the_join_never_fires_on_names_alone():
    """The temptation this phase exists to resist. The depicted element reads
    "Geshud Relicecru" and the slab reads 'Geshud Zanegutal "Relicecru"' —
    close enough to tempt a string match, different enough to burn you. With
    no `event_subject_hf` there is no join, however well the names read."""
    text = museum_text(
        ev(10, "memorial_slab", {"building_id": 1, "topic_hf_id": 2821,
                                 "topic_name": 'Geshud Zanegutal "Relicecru"'}),
        ev(20, "artifact_image", scene_payload(
            event_type="HIST_FIGURE_DIED", event_year=100,
            event_subject_name='Geshud Zanegutal "Relicecru"')),
    )
    assert "It commemorates the death of" in text     # the prose still lands
    assert JOIN_LINE not in text                      # the claim does not


def test_a_commemorated_figure_with_no_slab_makes_no_claim():
    text = museum_text(
        ev(10, "memorial_slab", {"building_id": 1, "topic_hf_id": 999,
                                 "topic_name": "Someone Else"}),
        ev(20, "artifact_image", scene_payload(
            event_type="HIST_FIGURE_DIED", event_year=100,
            event_subject_hf=2821, event_subject_name="Geshud")),
    )
    assert JOIN_LINE not in text


def test_an_enriched_re_read_beats_the_older_reading_of_the_same_scene():
    """The bug the first playtest found, which every check had passed.

    A scene is re-read on every sitting it survives into — one real scene had
    been read SEVEN times — and `build_museum` kept the earliest. That was
    harmless while every re-read produced identical data, and became wrong
    the moment a reading could be *richer* than another: the museum went on
    printing "a death in the year 114" from a phase-14 row while the log
    already held "the death of Urist Lòrònul \"Toolmirror\"".

    Nothing caught it. All three phase-15 verify checks passed (they grade
    the log, and the log was correct), and 403 unit tests passed (they render
    one payload, and the payload was correct). Only the composed view was
    wrong, and only reading it showed that.
    """
    text = museum_text(
        ev(100, "artifact_image", scene_payload(
            event_type="HIST_FIGURE_DIED", event_year=114)),
        ev(900, "artifact_image", scene_payload(
            event_type="HIST_FIGURE_DIED", event_year=114,
            event_subject_name='Urist Lòrònul "Toolmirror"')),
    )
    assert 'the death of Urist Lòrònul "Toolmirror"' in text
    assert "It commemorates a death in the year 114." not in text


def test_among_equally_rich_readings_the_earliest_still_wins():
    """The old rule survives as the tie-break. Not "newest wins": a later
    sitting is not better informed for being later, only for resolving more,
    and keeping earliest makes the choice deterministic rather than dependent
    on sweep order."""
    museum = build_museum(pd.DataFrame([
        ev(900, "artifact_image", scene_payload(elements=["late"])),
        ev(100, "artifact_image", scene_payload(elements=["early"])),
    ]))
    assert museum["pieces"][0]["scenes"][0]["elements"] == ["early"]


# ------------------------------------ the account: learned later, told later

def session(*rows):
    return pd.DataFrame(list(rows))


def notes(all_rows, session_rows):
    """Curate `session_rows` with whole-fort indexes built from `all_rows`.

    Both indexes, because that is how the app calls it. An earlier version of
    this helper passed `first_read=None`, which switches off the whole-fort
    filter — so `_aggregate_artifacts` reprinted the depiction in every
    session and the "not reprinted" test failed against correct code. A test
    harness that calls the subject differently from production tests a
    configuration nothing runs.
    """
    from analysis.fort_views import (
        build_artifact_commemoration_reads,
        build_artifact_scene_reads,
    )
    from bard import curate as curate_module
    whole_fort = session(*all_rows)
    entries = curate_module.curate(
        session(*session_rows), {}, {},
        build_artifact_scene_reads(whole_fort),
        build_artifact_commemoration_reads(whole_fort))
    return "\n".join(e.text for e in entries)


def test_a_commemoration_learned_later_is_told_in_the_sitting_that_learned_it():
    """Lorenzo's call, and the opposite of what the museum does — for the
    opposite reason. The museum is a state view and shows the best reading
    outright; the account is a record of what each sitting learned, so
    rewriting an older session's entry would silently change notes already
    read. "We read this months ago and only now know what it means" is
    itself a thing that happened to the fort."""
    old = ev(100, "artifact_image", scene_payload(
        event_type="HIST_FIGURE_DIED", event_year=114))
    new = ev(900, "artifact_image", scene_payload(
        event_type="HIST_FIGURE_DIED", event_year=114,
        name="Boredommiles (Coat)",
        event_subject_name='Urist Lòrònul "Toolmirror"'))

    later_session = notes([old, new], [new])
    assert "More was read of the engraving on Boredommiles (Coat)." in later_session
    assert 'the death of Urist Lòrònul "Toolmirror"' in later_session

    earlier_session = notes([old, new], [old])
    assert "More was read" not in earlier_session


def test_the_depiction_is_not_reprinted_when_only_the_meaning_is_new():
    """The back-catalogue bug in miniature. The elements were told in the
    session that read them; only the newly-resolved sentence is new."""
    old = ev(100, "artifact_image", scene_payload(
        event_type="CREATED_SITE", event_year=100, elements=["the dwarves"]))
    new = ev(900, "artifact_image", scene_payload(
        event_type="CREATED_SITE", event_year=100, elements=["the dwarves"],
        event_site_name="Mountaingang"))
    text = notes([old, new], [new])
    assert "the founding of Mountaingang" in text
    assert "It bears the dwarves" not in text


def test_one_heading_per_artifact_even_when_two_scenes_resolve_together():
    """A real coat had two of its five engravings resolve on the same day. A
    heading each read as two unrelated discoveries about the same object."""
    old = [ev(100, "artifact_image", scene_payload(improvement=i,
                                                   event_type="HIST_FIGURE_DIED",
                                                   event_year=114))
           for i in (2, 4)]
    new = [ev(900, "artifact_image", scene_payload(
                improvement=2, event_type="HIST_FIGURE_DIED", event_year=114,
                name="Coat", event_subject_name="Urist")),
           ev(900, "artifact_image", scene_payload(
                improvement=4, event_type="MASTERPIECE_CREATED_ITEM",
                event_year=114, name="Coat", event_subject_name="Nomal"))]
    text = notes(old + new, new)
    assert text.count("More was read of the engraving on Coat.") == 1
    assert "the death of Urist" in text
    assert "a masterwork by Nomal" in text


def test_enrichment_in_the_same_sitting_that_first_read_it_makes_no_extra_entry():
    """It renders inline in the normal path. Announcing it twice would be
    the back-catalogue bug again."""
    from analysis.fort_views import build_artifact_commemoration_reads
    row = ev(900, "artifact_image", scene_payload(
        event_type="HIST_FIGURE_DIED", event_year=114,
        event_subject_name="Urist"))
    assert build_artifact_commemoration_reads(session(row)) == {}


def test_a_commemoration_hangs_under_the_scene_it_belongs_to():
    """Only visible on a work with several engravings, which is why the
    agreed sample — a single-scene death — could not show it. At the same
    indent as the depictions, a commemoration for scene 1 sits above scenes
    2 and 3 and reads as belonging to all of them."""
    text = museum_text(ev(20, "artifact_image", scene_payload(
        elements=["the dwarves"], event_type="CREATED_SITE", event_year=100,
        event_site_name="Boatmurdered")))
    depiction = next(line for line in text.splitlines() if "It bears" in line)
    commemoration = next(line for line in text.splitlines()
                         if "It commemorates" in line)
    depth = lambda line: len(line) - len(line.lstrip())
    assert depth(commemoration) > depth(depiction), (depiction, commemoration)
