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


# The envelope the Lua script writes for every announcement it sees. It says
# only "this is a report"; which KIND of event it is lives in
# payload["report_type"] and is decided here instead. See plan.md phase 7.
RAW_REPORT_EVENT = "report"

# Deliberate consolidations, and nothing else.
#
# Every other announcement category becomes its lowercased name
# (GHOST_ATTACK -> ghost_attack), so this table holds only the cases where
# that rule would be wrong -- which makes each entry a decision someone made
# rather than a line of boilerplate.
#
# This used to live in fortress-logger.lua as a 33-entry whitelist, and
# anything missing from it was dropped at the source, forever: 324 of DF's
# 357 announcement types, including every ghost, every stress warning and
# the workshop-claim step of the mood arc. Deciding here instead means the
# mapping can be revised against forts already recorded -- announcements
# cannot be replayed, so this is the only layer where changing our minds is
# still possible.
REPORT_EVENT_OVERRIDES = {
    # 14 raw ambusher/thief/snatcher variants, one story beat.
    "AMBUSH_DEFENDER": "ambush",
    "AMBUSH_RESIDENT": "ambush",
    "AMBUSH_THIEF": "ambush",
    "AMBUSH_THIEF_SUPPORT_SKULKING": "ambush",
    "AMBUSH_THIEF_SUPPORT_NATURE": "ambush",
    "AMBUSH_THIEF_SUPPORT": "ambush",
    "AMBUSH_MISCHIEVOUS": "ambush",
    "AMBUSH_SNATCHER": "ambush",
    "AMBUSH_SNATCHER_SUPPORT": "ambush",
    "AMBUSH_AMBUSHER_NATURE": "ambush",
    "AMBUSH_AMBUSHER": "ambush",
    "AMBUSH_INJURED": "ambush",
    "AMBUSH_OTHER": "ambush",
    "AMBUSH_INCAPACITATED": "ambush",

    # DF splits one blow across two categories; they are the same event.
    "COMBAT_STRIKE_DETAILS": "combat_strike",
    "COMBAT_STRIKE_DETAILS_2": "combat_strike",

    # Names kept from the pre-phase-7 logs so existing sessions, curate.py
    # and charts.py all keep matching on the same strings.
    "BERSERK_CITIZEN": "tantrum",
    "FORT_POSITION_SUCCESSION": "noble_position_change",
}


def report_event_type(report_type):
    """`event_type` for one announcement category name.

    Falls back to the lowercased category rather than to a catch-all,
    because an unmapped category is a real event nobody has curated yet,
    not an error -- and a lowercased DF name is already a usable event type.
    """
    if not report_type:
        return RAW_REPORT_EVENT
    report_type = str(report_type)
    override = REPORT_EVENT_OVERRIDES.get(report_type)
    return override if override else report_type.lower()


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

    # Resolved here, at the one point every line passes through, so the rest
    # of the pipeline -- de-duplication, session splitting, the timeline,
    # the dataframes -- never has to know the raw form exists.
    #
    # Logs written before phase 7 already carry a specific event_type and no
    # "report" envelope, so this is a no-op for them: both log formats reach
    # the rest of the code as the same event_type strings.
    if envelope["event_type"] == RAW_REPORT_EVENT:
        payload = envelope.get("payload")
        if isinstance(payload, dict):
            envelope["event_type"] = report_event_type(payload.get("report_type"))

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
# to know every event type that exists.
#
# This dict is NOT a whitelist. Anything missing from it falls back to
# _flatten via parser_for() below; entries exist only for types needing
# reshaping beyond that. It used to be a whitelist, and that was a second
# silent filter sitting behind the Lua one -- an event could survive
# capture and still vanish on the way into pandas, which would have made
# fixing the Lua alone look like it had changed nothing (plan.md phase 7).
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


def parser_for(event_type):
    """The parser for an event type -- never None.

    The fallback is the point: DF has 357 announcement categories and this
    project has opinions about a few dozen. An uncurated category should
    still reach a dataframe, so the choice of what to narrate stays a
    curation decision in bard/curate.py rather than being silently pre-made
    here by omission.
    """
    return EVENT_PARSERS.get(event_type, _flatten)
