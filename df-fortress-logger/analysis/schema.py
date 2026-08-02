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
# into a row. Add one entry here per new event type (phase 4) instead of
# growing an if/elif chain -- ingest.py looks functions up by name rather
# than needing to know every event type that exists.
EVENT_PARSERS = {
    "unit_arrival": parse_unit_arrival,
    "unit_death": parse_unit_death,
}
