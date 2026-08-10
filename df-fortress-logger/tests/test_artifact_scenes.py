"""Phase 11: where an engraved scene goes, and which copy of it wins.

The scene is the richest lore in the log and the hardest thing in the
project to capture -- three separate defects, each hiding the next, over
three phases. The Lua half needs a running DF and cannot be tested here.
What is testable is everything that happens once the events exist, and two
of those decisions are load-bearing:

1. **A scene is dated by the artifact, not by the reading.** Chunk
   residency is transient, so a scene is read whenever DF next happens to
   open the chunk it lives in -- possibly a season after the artifact was
   made. Narrating it chronologically would date the artifact wrongly and
   nothing would look wrong.

2. **The same scene arrives more than once.** The creation handler writes a
   record per improvement whatever the outcome (almost always
   `no_image_id`, since DF assigns the ids afterwards) and the daily sweep
   writes the real one later; and every sitting re-sweeps from scratch, so
   a scene can be read again in each session it survives into.
"""

from bard import curate


TICKS_PER_YEAR = 403200


def _row(event_type, payload, year=117, season="spring", tick=1000):
    return {
        "event_type": event_type,
        "payload": payload,
        "year": year,
        "season": season,
        "absolute_tick": year * TICKS_PER_YEAR + tick,
    }


def _creation(item_id=133739, tick=1000, **extra):
    payload = {
        "item_id": item_id,
        "item_type": "COAT",
        "description": "Edodshar Shukarshan, Boredommiles the Tall Family (Coat)",
        "quality": 5,
    }
    payload.update(extra)
    return _row("artifact_creation", payload, tick=tick)


def _scene(item_id=133739, improvement=2, tick=90000, elements=("the primeval fire",),
           resolved=True, **extra):
    payload = {
        "item_id": item_id,
        "improvement": improvement,
        "captured": "deferred",
        "name": "Edodshar Shukarshan, Boredommiles the Tall Family (Coat)",
        "image_id": 3,
        "image_subid": 116,
        "resolved": resolved,
    }
    if resolved:
        payload["elements"] = list(elements)
        payload["properties"] = []
    payload.update(extra)
    return _row("artifact_image", payload, tick=tick)


def _texts(entries):
    return [entry.text for entry in entries]


# ------------------------------------------------------------------
# Placement.
# ------------------------------------------------------------------

def test_a_scene_sits_under_its_artifact_not_where_it_was_read():
    """The artifact is made on day 1 and its chunk only loads on day 75.
    Sorted by its own tick, the scene would land two months later with
    nothing on the line saying what it describes."""
    entries = curate._aggregate_artifacts(
        [_creation(tick=1000)], [_scene(tick=90000)])
    entries.sort(key=lambda e: e.absolute_tick)
    texts = _texts(entries)
    assert texts[0].startswith("⚒ Edodshar Shukarshan")
    assert texts[1] == "   It bears the primeval fire."
    # Same tick, so the sort cannot separate them however the log is ordered.
    assert entries[0].absolute_tick == entries[1].absolute_tick


def test_several_scenes_on_one_artifact_all_appear():
    """The coat carries five distinct engravings. The pre-phase-11 handler
    `break`ed on the first ART_IMAGE improvement and dropped the other
    four."""
    entries = curate._aggregate_artifacts([_creation()], [
        _scene(improvement=2, elements=("the primeval fire",)),
        _scene(improvement=4, elements=("a dwarf", "a forgotten beast")),
        _scene(improvement=8, elements=("a mountain",)),
    ])
    texts = _texts(entries)
    assert "   It bears the primeval fire." in texts
    assert "   It bears a dwarf and a forgotten beast." in texts
    assert "   It bears a mountain." in texts


def test_scenes_are_ordered_by_improvement_not_by_arrival():
    """They resolve on whatever day their chunk happens to load, so log
    order is the order DF got round to it. The artifact's own order is the
    stable one."""
    entries = curate._aggregate_artifacts([_creation()], [
        _scene(improvement=8, elements=("a mountain",), tick=99000),
        _scene(improvement=2, elements=("the primeval fire",), tick=90000),
    ])
    texts = _texts(entries)
    assert texts.index("   It bears the primeval fire.") < \
        texts.index("   It bears a mountain.")


# ------------------------------------------------------------------
# The artifact isn't in this session.
# ------------------------------------------------------------------

def test_a_scene_with_no_artifact_line_gets_one_of_its_own():
    """~100 of one fort's artifacts predate the logger or arrived by trade,
    so onItemCreated never saw them and only the sweep will ever read them.
    Attaching-or-nothing would capture those scenes and never show them."""
    entries = curate._aggregate_artifacts([], [_scene()])
    texts = _texts(entries)
    assert texts[0] == (
        "✦ The engraving on Edodshar Shukarshan, Boredommiles the Tall "
        "Family (Coat) was read.")
    assert texts[1] == "   It bears the primeval fire."


def test_an_orphan_scene_block_stays_together():
    """Two scenes off one artifact can be read days apart. At their own
    ticks they would scatter through the season, away from the heading that
    says which artifact they are on."""
    entries = curate._aggregate_artifacts([], [
        _scene(improvement=2, elements=("the primeval fire",), tick=90000),
        _scene(improvement=4, elements=("a mountain",), tick=140000),
    ])
    assert len({entry.absolute_tick for entry in entries}) == 1


def test_an_orphan_with_nothing_resolved_says_nothing():
    """Silence here is correct and "no engraving" would be a lie -- roughly
    two thirds of a fort's images sit in chunks DF has not loaded."""
    entries = curate._aggregate_artifacts(
        [], [_scene(resolved=False, unresolved_reason="chunk_not_loaded")])
    assert entries == []


def test_an_old_log_without_a_name_still_identifies_the_artifact():
    """Pre-phase-11 image events carry no `name`, and there is nothing to
    recover it from -- the item is in the game, not in the log."""
    scene = _scene()
    del scene["payload"]["name"]
    entries = curate._aggregate_artifacts([], [scene])
    assert _texts(entries)[0] == "✦ The engraving on artifact #133739 was read."


# ------------------------------------------------------------------
# Dedup: the same scene arrives more than once.
# ------------------------------------------------------------------

def test_the_resolved_copy_beats_the_unresolved_one():
    """The creation handler writes `no_image_id` for every improvement,
    because DF assigns the ids after creation. The sweep writes the real
    one later. Both are in the log, for the same improvement."""
    entries = curate._aggregate_artifacts([_creation()], [
        _scene(improvement=2, resolved=False, captured="immediate",
               unresolved_reason="no_image_id", image_id=-1, image_subid=-1,
               tick=1000),
        _scene(improvement=2, tick=90000),
    ])
    texts = _texts(entries)
    assert texts.count("   It bears the primeval fire.") == 1


def test_the_same_scene_read_in_two_sittings_prints_once():
    """artifact_image_seen is cleared on every world load, so each sitting
    re-sweeps from scratch and re-emits every scene it can still read."""
    entries = curate._aggregate_artifacts([_creation()], [
        _scene(improvement=2, tick=90000),
        _scene(improvement=2, tick=200000),
    ])
    assert _texts(entries).count("   It bears the primeval fire.") == 1


# ------------------------------------------------------------------
# DF's own text, as it really arrives.
#
# Every case below is a real string from the first session that ever
# resolved a scene. None of them could have come from a hand-written
# fixture, and none of them were caught by 330 passing tests -- only by
# rendering the log and reading it.
# ------------------------------------------------------------------

def test_a_property_arrives_already_punctuated_and_padded():
    """Real: "The dwarves are laboring.  ". Composed straight in, that gave
    "...are laboring.  . It commemorates the founding of a settlement"."""
    entries = curate._aggregate_artifacts([], [_scene(
        elements=("the dwarves",),
        properties=["The dwarves are laboring.  "],
        event_type="CREATED_SITE", event_year=47)])
    assert _texts(entries)[1] == (
        "   It bears the dwarves — The dwarves are laboring. It commemorates "
        "the founding of a settlement in the year 47.")


def test_two_clauses_glued_with_a_full_stop_read_as_one():
    """Real: "Geshud Relicecru is making a plaintive gesture.   and Tulon
    Lancedorgans is striking a menacing pose.  " -- one property string, a
    full stop in front of a lowercase "and", three spaces in the middle."""
    entries = curate._aggregate_artifacts([], [_scene(
        elements=("Geshud Relicecru", "Tulon Lancedorgans"),
        properties=["Geshud Relicecru is making a plaintive gesture.   and "
                    "Tulon Lancedorgans is striking a menacing pose.  "])])
    assert _texts(entries)[1] == (
        "   It bears Geshud Relicecru and Tulon Lancedorgans — Geshud "
        "Relicecru is making a plaintive gesture and Tulon Lancedorgans is "
        "striking a menacing pose.")


def test_df_announcement_prose_is_not_tidied():
    """The tidy applies to art element/property text only. DF's announcement
    text is a finished sentence used verbatim, and collapsing a full stop
    before a lowercase word would damage real prose."""
    text = "The dwarves are laboring. and so it goes.  "
    assert curate._fmt_report_text({"text": text}) == text.strip()


def test_two_images_depicting_the_same_thing_are_said_once():
    """Real: a braies carrying "Medtob Thinaxes" on improvements 2 AND 4 --
    different image_subids, so genuinely two engravings, rendering to the
    same words. Printed twice it reads as a bug."""
    entries = curate._aggregate_artifacts([], [
        _scene(improvement=2, image_subid=283, elements=("Medtob Thinaxes",)),
        _scene(improvement=4, image_subid=284, elements=("Medtob Thinaxes",)),
        _scene(improvement=6, image_subid=285,
               elements=("the square brilliant cut gem",)),
    ])
    texts = _texts(entries)
    assert texts.count("   It bears Medtob Thinaxes.") == 1
    assert "   It bears the square brilliant cut gem." in texts


# ------------------------------------------------------------------
# The treadmill: a scene is told once per fort, not once per sitting.
# ------------------------------------------------------------------

def test_a_scene_is_told_only_in_the_session_that_first_read_it():
    """The logger clears its captured-scene set on every world load, so each
    sitting re-sweeps and re-emits every scene it can still reach. Without a
    whole-fort index that is correct in the log and a treadmill in the
    account -- 21 engraving blocks reprinted at the top of every session."""
    early = _scene(tick=90000)
    late = _scene(tick=500000)
    first_read = {(133739, 2): early["absolute_tick"]}

    told = curate._aggregate_artifacts([], [early], first_read)
    assert _texts(told)[1] == "   It bears the primeval fire."

    retold = curate._aggregate_artifacts([], [late], first_read)
    assert retold == []


def test_without_the_index_a_session_still_tells_its_own_scenes():
    """Standalone use -- a notebook holding one session -- has no whole-fort
    timeline to build the index from, and must not go silent."""
    entries = curate._aggregate_artifacts([], [_scene(tick=500000)])
    assert _texts(entries)[1] == "   It bears the primeval fire."


def test_an_unresolved_row_is_never_treated_as_the_first_reading():
    """The creation-time placeholder is written at the artifact's own tick,
    long before the scene resolves. If it counted as the first read, the
    real reading would be filtered out and the scene lost entirely."""
    placeholder = _scene(improvement=2, resolved=False, captured="immediate",
                         unresolved_reason="no_image_id", tick=1000)
    reading = _scene(improvement=2, tick=90000)
    first_read = {(133739, 2): reading["absolute_tick"]}
    entries = curate._aggregate_artifacts(
        [], [placeholder, reading], first_read)
    assert "   It bears the primeval fire." in _texts(entries)


def test_an_unresolved_improvement_does_not_hide_a_resolved_sibling():
    """The failure mode that killed the `scenes`-as-a-list shape: one stuck
    improvement must not cost the readable ones."""
    entries = curate._aggregate_artifacts([_creation()], [
        _scene(improvement=2),
        _scene(improvement=4, resolved=False,
               unresolved_reason="chunk_not_loaded"),
    ])
    assert "   It bears the primeval fire." in _texts(entries)
