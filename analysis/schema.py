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
# payload["report_type"] and is decided here instead. See IMPLEMENTED.md phase 7.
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


# What killed a unit, as a stable token -- NOT a phrase.
#
# This lives in the analysis layer, not in the Bard, because two consumers
# need to agree: `bard/charts.py` groups deaths by it, and `bard/curate.py`
# turns it into prose. If each derived its own answer they would drift, and
# a chart that disagreed with the account it sits next to is worse than
# either alone. Tokens here, wording there -- the same split the log itself
# uses.
#
# Why this is needed at all: DF records a cause code only for *special*
# deaths (drowning, collision, cave-in, old age). Death by wounds is the
# default and gets none -- 586 of 614 real deaths. The old Lua wrote the
# string "unknown" for those, which read as missing data and produced one
# enormous "unknown" bar, while 489 of them knew their killer perfectly
# well.
UNRECORDED_DEATH = "unrecorded"


def _present(value):
    """Truthiness that survives a pandas round-trip.

    `classify_death` is called two ways: on a raw payload dict straight off
    the JSONL (from curate.py), where a missing field is absent or None, and
    on a dataframe row (from charts.py), where pandas has filled it with
    NaN. **`bool(float("nan"))` is True**, so a plain `if row.get(...)` reads
    "no killer was recorded" as "a killer was recorded".

    Not hypothetical: it classified 91 of 550 real deaths as death-by-wounds
    on the strength of a killer id that was NaN, which is how the chart came
    to show 529 wound deaths when only 489 rows have a killer at all. It
    raises nothing and the number stays plausible, which is exactly why it
    needs a named helper rather than care at each call site.
    """
    if value is None:
        return False
    if isinstance(value, float) and value != value:  # NaN != NaN
        return False
    return bool(value)


# DF sets this on every part of every corpse, so it is not damage (GOTCHAS.md).
_DEAD_FLAG = "missing"


def _injured(autopsy):
    """Did the body show damage?

    Reads `damaged_parts` and NOT `wound_count`. `unit.body.wounds` is
    already empty when `onUnitDeath` fires -- DF frees the wound records
    during its death cleanup, which runs before the unit stops being active
    and therefore before the hook -- so `wound_count` is 0 on every death
    ever logged, including two troglodytes with shattered skulls. Anything
    branching on it silently never fires.

    `damaged_parts` comes from `body.components.body_part_status`, which is
    body *state* rather than an event list and survives for the same reason
    blood does. Both are still accepted so the two log eras classify alike.

    A part whose only flag is `missing` is not damaged, it is dead: counting
    it charted every butchered animal as killed by wounds.
    """
    if not isinstance(autopsy, dict):
        return False
    parts = autopsy.get("damaged_parts")
    if isinstance(parts, (list, tuple)) and any(
            set(part.get("flags") or ()) - {_DEAD_FLAG}
            for part in parts if isinstance(part, dict)):
        return True
    return _present(autopsy.get("wound_count"))


def classify_death(row):
    """Best available account of what killed a unit, as a token.

    Ordered by how much the answer can be trusted, most first. Deliberately
    conservative: where DF declined to give a verdict and no *documented*
    signal contradicts it, this returns a wounds/unrecorded token rather
    than inventing a threshold. The numbers behind the judgement are all in
    the payload, so a future version can be less cautious without needing
    the fort replayed.
    """
    if not isinstance(row, dict):
        return UNRECORDED_DEATH

    # 1. DF's own verdict, when it gave one. Nothing beats it.
    #    _present matters here too: a NaN cause stringifies to the label
    #    "nan", which would put a bar called "nan" on the chart.
    cause = row.get("cause")
    if _present(cause) and cause != "unknown":  # "unknown" == pre-phase-9 logs
        cause = str(cause).upper()
        # DF has its own SLAUGHTER death_type (df.d_basics.xml, near the end
        # of the enum -- easy to miss if you stop reading at COLLISION, which
        # is what happened here first time round). When it IS set, it says
        # exactly what the marked_for_slaughter heuristic below is guessing
        # at, so both must land on the same token -- otherwise butchered
        # livestock splits across two bars on the chart depending on whether
        # DF felt like naming it.
        if cause == "SLAUGHTER":
            return "butchered"
        return cause.lower()

    autopsy = row.get("autopsy")
    if not isinstance(autopsy, dict):
        autopsy = {}

    # 2. Butchery. DF files no incident and emits no announcement for it, so
    #    absence-of-everything plus the slaughter mark is all there is. The
    #    flag alone is not enough -- it means "marked for slaughter", and an
    #    animal marked for slaughter can still be eaten by a goblin first --
    #    so a known killer or a recorded wound outranks it.
    if (_present(row.get("marked_for_slaughter"))
            and not _present(row.get("killer_unit_id"))
            and not _injured(autopsy)):
        return "butchered"

    # 3. Starvation. The one inference with a documented threshold:
    #    counters2.stored_fat's own df-structures comment reads "hunger
    #    leads to death only when 0". Thirst has no such documented point,
    #    so dehydration is deliberately NOT guessed at here.
    if autopsy.get("stored_fat") == 0:
        return "starvation"

    # 4. Wounds. Not a cause DF names, but a fact: something injured this
    #    unit and then it died. Far more honest than "unknown", and the
    #    killer/body part are in the payload for the prose to use.
    if _injured(autopsy):
        return "wounds"

    # 5. A killer but no wound record -- still not a mystery.
    if _present(row.get("killer_unit_id")):
        return "wounds"

    return UNRECORDED_DEATH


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
# fixing the Lua alone look like it had changed nothing (IMPLEMENTED.md phase 7).
#
# Phase 4's report-based event types (moods/combat/tantrums/nobility/trade,
# see IMPLEMENTED.md and README) and artifact_creation all use the generic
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

    # Phase 16's censuses of current state. Like memorial_slab and
    # artifact_image these describe what the fort IS, not what happened in
    # it, and all three carry LIST-valued fields -- `regions` is a list of
    # dicts, and citizen_census/level_activity use parallel arrays because
    # json.lua turns a numeric-keyed table into a JSON array (GOTCHAS). They
    # are flattened like everything else and read by build_terrain /
    # build_spirits / build_depths, never narrated: bard/curate.py lists them
    # in DATA_EVENTS so a fort's headline event count doesn't grow by two a
    # day for bookkeeping nobody reads.
    "fort_terrain": _flatten,
    "citizen_census": _flatten,
    "level_activity": _flatten,

    # Logger 18 (docs/events.md). Captured and loaded, not yet told: nobody
    # has seen what DF writes in them.
    "logger_check": _flatten,
    "capture_failed": _flatten,
    "citizen_life": _flatten,
    "death_record": _flatten,
    "fort_wealth": _flatten,
    "writing": _flatten,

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
