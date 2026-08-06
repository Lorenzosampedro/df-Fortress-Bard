# schema.py
# Event type definitions / validation for the fortress logger. Logic added in phase 3.
#
# This file knows about the SHAPE of one JSONL line -- the envelope fields
# every event shares, and how to flatten one event's payload into a flat
# row (a dict pandas can turn into a DataFrame row). It does not read files
# or join dataframes together -- that's ingest.py's job.

import json
import warnings

REQUIRED_ENVELOPE_FIELDS = ("tick", "year", "season", "event_type", "payload")


def parse_line(raw_line):
    """Parse one JSONL line into an envelope dict, or None if malformed.

    Session files come from a live game process -- a crash mid-write can
    leave a partial/corrupt last line. Skip and warn rather than raising,
    so one bad line doesn't lose an entire session's data.
    """
    raw_line = raw_line.strip()
    if not raw_line:
        return None

    try:
        envelope = json.loads(raw_line)
    except json.JSONDecodeError:
        warnings.warn(f"skipping malformed JSON line: {raw_line[:80]!r}")
        return None

    for field in REQUIRED_ENVELOPE_FIELDS:
        if field not in envelope:
            warnings.warn(f"skipping line missing '{field}': {raw_line[:80]!r}")
            return None

    return envelope


def _flatten(envelope):
    """Common row shape shared by every event type: envelope fields plus
    whatever the payload contains, merged into one flat dict."""
    row = {
        "tick": envelope["tick"],
        "year": envelope["year"],
        "season": envelope["season"],
    }
    row.update(envelope["payload"])
    return row


def parse_unit_arrival(envelope):
    return _flatten(envelope)


def parse_unit_death(envelope):
    return _flatten(envelope)


# Maps event_type string -> the function that flattens that event's payload
# into a row. Add one entry here per new event type instead of growing an
# if/elif chain -- ingest.py looks functions up by name rather than needing
# to know every event type that exists. Anything missing from this dict is
# silently dropped by ingest.py's _build_event_dataframes, so every
# event_type the Lua script can emit needs an entry here.
#
# Phase 4's report-based event types (moods/combat/tantrums/nobility/trade,
# see plan.md and README) and artifact_creation all use the generic
# _flatten directly -- none of them need special reshaping yet, unlike
# unit_arrival/unit_death which have dedicated parser functions as a
# placeholder for reshaping that hasn't been needed so far either, but
# keeps the door open per event type without changing this dict's shape.
EVENT_PARSERS = {
    "unit_arrival": parse_unit_arrival,
    "unit_death": parse_unit_death,
    "artifact_creation": _flatten,
    "strange_mood": _flatten,
    "artifact_begun": _flatten,
    "made_artifact": _flatten,
    "named_artifact": _flatten,
    "beast_ambush": _flatten,
    "megabeast_arrival": _flatten,
    "werebeast_arrival": _flatten,
    "ambush": _flatten,
    "combat_strike": _flatten,
    "combat_grab_tear": _flatten,
    "tantrum": _flatten,
    "noble_arrival": _flatten,
    "noble_position_change": _flatten,
    "election_results": _flatten,
    "caravan_arrival": _flatten,
    "diplomat_arrival": _flatten,
    "trade_diplomat_arrival": _flatten,
    "birth_citizen": _flatten,
    "masterpiece_construction": _flatten,
    "invasion": _flatten,
    "bard_requested": _flatten,
    "session_started": _flatten,
    "session_ended": _flatten,
    # Written when the save folder on disk changes. Not something that
    # happened in the fort -- it marks how far the fort's history was
    # actually written to disk, so events after the last one are
    # provisional. See ingest._tag_saved.
    "world_saved": _flatten,
    "artifact_image": _flatten,
    "population_change": _flatten,

    # Not a thing that happened in the fort -- a bookkeeping event carrying
    # the unit_id -> report_ids mapping the Lua script reads out of live DF
    # memory on a timer (see fortress-logger.lua, "Combat report
    # attribution"). It exists so combat reports, which carry no unit id of
    # their own, can be joined to the units in them: that's what lets the
    # narrative name actual dwarves instead of job titles, and what lets
    # combat reach the survival table, which keys on unit_id.
    #
    # Payload is {unit_id, category, report_ids} -- report_ids is a LIST,
    # so this row has a list-valued column. Nothing downstream should
    # narrate it; bard/curate.py skips it explicitly.
    "report_attribution": _flatten,

    # The only event type the game doesn't produce: written by the player
    # through gui/bard-note. Payload is {text}. Flattened like the rest --
    # it needs no special parsing, only special *treatment* downstream
    # (bard/curate.py never aggregates or filters it).
    "player_note": _flatten,
}
