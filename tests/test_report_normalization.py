"""Phase 7: the Lua stopped choosing which announcements matter, Python starts.

Every bug this guards against is silent. Nothing raises when an event type
goes missing -- the fort just quietly has no ghosts in it, which is exactly
how the original 33-entry whitelist survived four phases without anyone
noticing it was dropping 324 of DF's 357 announcement categories.

The two formats under test:

  pre-phase-7   {"event_type": "combat_strike", "payload": {"report_type": ...}}
  post-phase-7  {"event_type": "report",        "payload": {"report_type": ...}}

Both have to reach the rest of the pipeline as the same event_type, because
old logs cannot be regenerated -- DF caps its report vector at 10,000 entries
and discards the oldest, so a session's announcements exist in the JSONL or
nowhere.
"""

import json

import pytest

from analysis import ingest, schema


def line(event_type, report_type=None, **payload):
    if report_type is not None:
        payload["report_type"] = report_type
    return json.dumps({
        "tick": 1000, "year": 250, "season": "autumn",
        "event_type": event_type, "payload": payload,
    })


# ------------------------------------------------------------------
# Normalisation: both log formats converge
# ------------------------------------------------------------------

@pytest.mark.parametrize("report_type,expected", [
    # Consolidations that must survive, or old logs stop matching.
    ("COMBAT_STRIKE_DETAILS", "combat_strike"),
    ("COMBAT_STRIKE_DETAILS_2", "combat_strike"),
    ("AMBUSH_THIEF", "ambush"),
    ("AMBUSH_INCAPACITATED", "ambush"),
    ("BERSERK_CITIZEN", "tantrum"),
    ("FORT_POSITION_SUCCESSION", "noble_position_change"),
    # The default rule: lowercase the DF category.
    ("STRANGE_MOOD", "strange_mood"),
    ("CARAVAN_ARRIVAL", "caravan_arrival"),
    # Categories that had never been logged before phase 7 -- the whole
    # point of the change.
    ("GHOST_ATTACK", "ghost_attack"),
    ("MOOD_BUILDING_CLAIMED", "mood_building_claimed"),
    ("STRESSED_CITIZEN", "stressed_citizen"),
    ("MASTERPIECE_CRAFTED", "masterpiece_crafted"),
])
def test_raw_report_resolves_to_event_type(report_type, expected):
    envelope = schema.parse_line(line("report", report_type=report_type))
    assert envelope["event_type"] == expected


def test_old_and_new_formats_agree():
    """A pre-phase-7 line and a post-phase-7 line for the same announcement
    have to land on the same event_type, or one fort's history splits in two
    across the change."""
    old = schema.parse_line(line("combat_strike", report_type="COMBAT_STRIKE_DETAILS"))
    new = schema.parse_line(line("report", report_type="COMBAT_STRIKE_DETAILS"))
    assert old["event_type"] == new["event_type"] == "combat_strike"


def test_non_report_events_untouched():
    """Events that never came from an announcement must not be rewritten."""
    for event_type in ("unit_death", "unit_arrival", "report_attribution",
                       "session_started", "player_note"):
        envelope = schema.parse_line(line(event_type, unit_id=7))
        assert envelope["event_type"] == event_type


def test_report_without_category_stays_identifiable():
    """A report whose category couldn't be named is still an event.

    Dropping it would be the original bug in miniature: silent loss of
    something the game recorded.
    """
    envelope = schema.parse_line(line("report", text="something happened"))
    assert envelope["event_type"] == schema.RAW_REPORT_EVENT


# ------------------------------------------------------------------
# The second whitelist: EVENT_PARSERS must no longer drop
# ------------------------------------------------------------------

def test_uncurated_event_type_still_has_a_parser():
    """schema.py must not silently drop what the Lua now captures.

    This was the trap: fixing only the Lua would have moved the loss one
    layer down, and the fix would have looked like it did nothing.
    """
    assert schema.parser_for("ghost_attack") is not None
    assert schema.parser_for("a_category_nobody_has_curated") is not None


def test_uncurated_events_reach_a_dataframe(tmp_path):
    """End to end: a ghost gets from a raw log line into pandas."""
    log = tmp_path / "session_haunted.jsonl"
    log.write_text("\n".join([
        line("session_started", world_name="W", fort_name="Haunted",
             fort_entity_id=1),
        line("report", report_type="GHOST_ATTACK",
             text="The ghost has attacked Urist!", report_id=5),
        line("report", report_type="MOOD_BUILDING_CLAIMED",
             text="A craftsdwarf has claimed a workshop.", report_id=6),
        line("report", report_type="COMBAT_STRIKE_DETAILS",
             text="The dwarf stabs the goblin!", report_id=7),
    ]), encoding="utf-8")

    frames = ingest.load_sessions(log)

    assert "ghost_attack" in frames, "ghosts still never reach the data"
    assert "mood_building_claimed" in frames
    assert "combat_strike" in frames
    assert len(frames["ghost_attack"]) == 1
    assert "ghost" in str(frames["ghost_attack"].iloc[0]["text"]).lower()


def test_no_event_is_lost_between_log_and_dataframes(tmp_path):
    """Every logged report has to be accounted for somewhere.

    Counting rather than spot-checking, because the failure mode is one
    category quietly vanishing while everything else looks healthy.
    """
    categories = ["GHOST_ATTACK", "STRESSED_CITIZEN", "CITIZEN_TANTRUM",
                  "MASTERPIECE_CRAFTED", "CAVE_COLLAPSE", "WEATHER_BECOMES_RAIN",
                  "CANCEL_JOB", "COMBAT_DODGE", "SEASON_WINTER"]
    log = tmp_path / "session_census.jsonl"
    log.write_text("\n".join(
        [line("session_started", world_name="W", fort_name="Census",
              fort_entity_id=1)]
        + [line("report", report_type=c, report_id=100 + i)
           for i, c in enumerate(categories)]
    ), encoding="utf-8")

    frames = ingest.load_sessions(log)
    landed = sum(len(frames[schema.report_event_type(c)])
                 for c in categories
                 if schema.report_event_type(c) in frames)
    assert landed == len(categories)
