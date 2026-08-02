"""Mode (a) -- the curated event log ("liner notes").

Turns a session's raw event timeline into readable, chronological prose.
Curated, not a dump: a real session is ~75% combat spam, and a wall of
"the militia commander hacks the wrestler in the left upper leg" is not a
story. The rules for what survives are documented in plan.md (phase 5).

Two things keep this extensible rather than a fixed list, per plan.md's
"built to grow" principle:

1. FORMATTERS -- one function per event type, looked up by name (same
   pattern as schema.EVENT_PARSERS). Adding an event type to the story is
   adding one entry here. Anything unregistered is simply not narrated.
2. Aggregators -- pre-passes that collapse high-volume event types into
   summaries before formatting (migrant waves, battles, population).
   These exist because some events are only interesting in bulk.

A useful thing to know when reading the formatters: DF already writes
prose for report-based events -- `payload["text"]` is the exact sentence
the game showed the player. Where that exists it's used verbatim; there's
no improving on the game's own voice. Only events built from struct
fields (deaths, arrivals, artifacts, population) need composing here.
"""

from analysis.ingest import TICKS_PER_YEAR, classify_arrival

# Fortress mode runs 1200 ticks per day (403,200 ticks / 336 days).
TICKS_PER_DAY = 1200

# Migrants in one wave don't arrive on the same tick -- real logs show a
# wave trickling in over several hundred ticks (~100 apart). Anything
# within a day of the previous arrival is treated as the same wave.
WAVE_WINDOW_TICKS = TICKS_PER_DAY

# A strike is treated as the killing blow if a death follows within this
# many ticks. A proxy, not ground truth: combat reports and death events
# aren't linked by unit id, so this correlates them by time alone.
KILLING_BLOW_WINDOW_TICKS = 100

# Combat separated by more than a day is a separate fight.
BATTLE_GAP_TICKS = TICKS_PER_DAY

SEASON_ORDER = {"spring": 0, "summer": 1, "autumn": 2, "winter": 3}

COMBAT_EVENTS = ("combat_strike", "combat_grab_tear", "ambush")

# Used only to scope which events belong to a session, never narrated.
SCOPING_EVENTS = ("session_started", "session_ended", "bard_requested")


class Entry:
    """One line of the finished account."""

    __slots__ = ("absolute_tick", "year", "season", "text", "kind")

    def __init__(self, absolute_tick, year, season, text, kind):
        self.absolute_tick = absolute_tick
        self.year = year
        self.season = season
        self.text = text
        self.kind = kind


# ------------------------------------------------------------------
# Small shared helpers
# ------------------------------------------------------------------

def _race_label(payload, prefix="race_"):
    """Readable species name, falling back to the raw id.

    race_name is logged by the Lua script, but only since phase 5 -- rows
    logged before that carry the integer id alone and can't be resolved
    after the fact (the raws live in the game process, not the log).
    """
    name = payload.get(prefix + "name")
    if name:
        return str(name)
    raw_id = payload.get(prefix.rstrip("_"))
    return f"creature #{raw_id}" if raw_id not in (None, -1) else None


def _who(payload):
    return payload.get("name") or _race_label(payload) or "someone"


def _readable_cause(cause):
    if not cause or cause == "unknown":
        return None
    return str(cause).replace("_", " ").lower()


def _join(items):
    """Comma-join with a trailing 'and', for lists inside a sentence."""
    items = [i for i in items if i]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


# ------------------------------------------------------------------
# Formatters -- one per event type. Return a string, or None to skip.
# ------------------------------------------------------------------

def _fmt_report_text(payload):
    """For event types DF already wrote a sentence for."""
    text = payload.get("text")
    return text.strip() if text else None


def _fmt_unit_death(payload):
    line = f"{_who(payload)} died"
    cause = _readable_cause(payload.get("cause"))
    if cause:
        line += f" of {cause}"
    killer = _race_label(payload, prefix="killer_race_")
    if killer:
        line += f", slain by a {killer}"
    return line + "."


def _fmt_artifact_creation(payload):
    description = payload.get("description")
    if not description:
        description = f"an artifact ({payload.get('item_type', 'unknown')})"
    line = f"⚒ {description} was completed"
    quality = payload.get("quality")
    if quality is not None:
        line += f" (quality {quality})"
    return line + "."


def _fmt_artifact_image(payload):
    """The engraved scene an artifact carries -- often the richest lore in
    the whole log, which is why it's logged as its own event rather than
    folded into artifact_creation."""
    parts = []
    elements = payload.get("elements") or []
    if elements:
        parts.append(f"It bears {_join([str(e) for e in elements])}")
    properties = payload.get("properties") or []
    if properties:
        parts.append(_join([str(p) for p in properties]))
    if not parts:
        return None

    line = "   " + ". ".join(parts).rstrip(".") + "."
    event_type = payload.get("event_type")
    event_year = payload.get("event_year")
    if event_type:
        commemorates = str(event_type).replace("_", " ").lower()
        line += f" It commemorates {commemorates}"
        if event_year not in (None, -1):
            line += f" in the year {event_year}"
        line += "."
    return line


def _fmt_invasion(payload):
    line = "⚔ An invading force arrived"
    size = payload.get("size")
    if size:
        line += f" ({size} strong)"
    if payload.get("is_siege"):
        line += " and laid siege to the fortress"
    return line + "."


def _fmt_arrival_single(payload):
    """A single notable (non-migrant) arrival."""
    kind = payload.get("_arrival_type")
    who = _who(payload)
    labels = {
        "visitor": f"{who} came visiting.",
        "merchant": f"{who} arrived with a caravan.",
        "diplomat": f"{who} arrived on diplomatic business.",
        "born_in_fort": f"{who} was born in the fortress.",
    }
    return labels.get(kind)


FORMATTERS = {
    # Composed from struct fields.
    "unit_death": _fmt_unit_death,
    "artifact_creation": _fmt_artifact_creation,
    "artifact_image": _fmt_artifact_image,
    "invasion": _fmt_invasion,

    # DF already wrote the sentence -- use its own voice.
    "strange_mood": _fmt_report_text,
    "artifact_begun": _fmt_report_text,
    "made_artifact": _fmt_report_text,
    "named_artifact": _fmt_report_text,
    "megabeast_arrival": _fmt_report_text,
    "werebeast_arrival": _fmt_report_text,
    "beast_ambush": _fmt_report_text,
    "tantrum": _fmt_report_text,
    "noble_arrival": _fmt_report_text,
    "noble_position_change": _fmt_report_text,
    "election_results": _fmt_report_text,
    "birth_citizen": _fmt_report_text,
    "masterpiece_construction": _fmt_report_text,
    "caravan_arrival": _fmt_report_text,
    "diplomat_arrival": _fmt_report_text,
    "trade_diplomat_arrival": _fmt_report_text,
}


# ------------------------------------------------------------------
# Aggregators -- collapse high-volume events into summaries
# ------------------------------------------------------------------

def _aggregate_arrivals(rows, has_birth_events):
    """Migrant waves become one line with a count; notable arrivals stay
    individual; the rest are dropped.

    Waves are grouped by a chained tick window rather than an exact tick
    match: real logs show one wave arriving over several hundred ticks, so
    exact-tick grouping reports six waves of one dwarf.
    """
    entries = []
    migrants = []

    for row in rows:
        payload = dict(row["payload"], year=row["year"])
        kind = classify_arrival(payload)

        if kind == "migrant":
            migrants.append(row)
            continue
        # born_in_fort duplicates the BIRTH_CITIZEN announcement, which is
        # better written; prefer DF's own wording when it's available.
        if kind == "born_in_fort" and has_birth_events:
            continue
        payload["_arrival_type"] = kind
        text = _fmt_arrival_single(payload)
        if text:
            entries.append(Entry(row["absolute_tick"], row["year"], row["season"], text, "arrival"))

    for wave in _chain_group(migrants, WAVE_WINDOW_TICKS):
        first = wave[0]
        count = len(wave)
        text = (
            f"➤ A migrant wave arrived: {count} new "
            f"{'dwarf' if count == 1 else 'dwarves'} joined the fortress."
        )
        entries.append(Entry(first["absolute_tick"], first["year"], first["season"], text, "migration"))

    return entries


def _aggregate_combat(rows, death_ticks):
    """Killing blows are quoted; everything else becomes a per-battle count.

    A single fight produces dozens of strike reports (193 of 253 events in
    a real log), so listing them individually would bury every other event.
    """
    entries = []
    sorted_deaths = sorted(death_ticks)

    for battle in _chain_group(rows, BATTLE_GAP_TICKS):
        first = battle[0]
        for row in battle:
            tick = row["absolute_tick"]
            # Was a death logged just after this blow landed?
            if any(tick <= d <= tick + KILLING_BLOW_WINDOW_TICKS for d in sorted_deaths):
                text = _fmt_report_text(row["payload"])
                if text:
                    entries.append(Entry(tick, row["year"], row["season"], text, "combat"))

        # Placed at the battle's first blow, so it introduces the fight
        # rather than trailing it. Counts every blow in the fight, quoted
        # ones included -- "12 blows struck" then a quoted killing blow
        # reads as a fight and its decisive moment, which is the intent.
        total = len(battle)
        entries.append(Entry(
            first["absolute_tick"], first["year"], first["season"],
            f"⚔ Fighting broke out — {total} "
            f"{'blow' if total == 1 else 'blows'} struck.",
            "combat",
        ))

    return entries


def _aggregate_population(rows):
    """One population line per season, not one per change.

    Population is checked on every arrival and death, so a busy season can
    produce dozens of changes. The story only needs where it landed.
    """
    by_season = {}
    for row in rows:
        by_season[(row["year"], row["season"])] = row  # last one wins

    entries = []
    for row in by_season.values():
        count = row["payload"].get("population")
        if count is None:
            continue
        entries.append(Entry(
            row["absolute_tick"], row["year"], row["season"],
            f"◆ The fortress numbers {count} "
            f"{'dwarf' if count == 1 else 'dwarves'}.",
            "population",
        ))
    return entries


def _chain_group(rows, window):
    """Group time-ordered rows into runs, breaking whenever the gap to the
    previous row exceeds `window`. Chained, not fixed-bucket, so a run
    that drifts past the window length isn't split arbitrarily."""
    groups = []
    current = []
    previous_tick = None

    for row in sorted(rows, key=lambda r: r["absolute_tick"]):
        tick = row["absolute_tick"]
        if previous_tick is not None and tick - previous_tick > window:
            groups.append(current)
            current = []
        current.append(row)
        previous_tick = tick

    if current:
        groups.append(current)
    return groups


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

def curate(events):
    """Turn a session's timeline dataframe into ordered Entry objects."""
    if events is None or events.empty:
        return []

    rows = events.to_dict("records")
    by_type = {}
    for row in rows:
        by_type.setdefault(row["event_type"], []).append(row)

    entries = []

    # Aggregated types first -- they consume whole groups of events.
    has_birth_events = bool(by_type.get("birth_citizen"))
    entries += _aggregate_arrivals(by_type.get("unit_arrival", []), has_birth_events)

    combat_rows = [r for t in COMBAT_EVENTS for r in by_type.get(t, [])]
    death_ticks = [r["absolute_tick"] for r in by_type.get("unit_death", [])]
    entries += _aggregate_combat(combat_rows, death_ticks)

    entries += _aggregate_population(by_type.get("population_change", []))

    # Everything else, one entry per event, via the formatter registry.
    handled = set(COMBAT_EVENTS) | {"unit_arrival", "population_change"} | set(SCOPING_EVENTS)
    for event_type, type_rows in by_type.items():
        if event_type in handled:
            continue
        formatter = FORMATTERS.get(event_type)
        if formatter is None:
            continue  # not part of the story (yet) -- see FORMATTERS
        for row in type_rows:
            text = formatter(row["payload"])
            if text:
                entries.append(Entry(
                    row["absolute_tick"], row["year"], row["season"], text, event_type,
                ))

    entries.sort(key=lambda e: e.absolute_tick)
    return entries


def summarize(events):
    """Headline counts for the session, shown above the account itself."""
    if events is None or events.empty:
        return {}
    counts = events["event_type"].value_counts().to_dict()
    return {
        "events": int(len(events)),
        "deaths": int(counts.get("unit_death", 0)),
        "arrivals": int(counts.get("unit_arrival", 0)),
        "artifacts": int(counts.get("artifact_creation", 0)),
        "combat_reports": int(sum(counts.get(t, 0) for t in COMBAT_EVENTS)),
    }


def render(entries, title=None):
    """Render entries as plain text, grouped under season/year headings.

    Plain text on purpose: this is the thing the player copies out, either
    to read or to paste into an LLM of their choosing (see prompt.py).
    """
    if not entries:
        return "The Bard has nothing to sing of — no events in this range."

    lines = []
    if title:
        lines += [title, "=" * len(title)]

    current = None
    for entry in entries:
        key = (entry.year, entry.season)
        if key != current:
            current = key
            if lines:
                lines.append("")
            lines.append(f"── {str(entry.season).capitalize()}, Year {entry.year} ──")
        lines.append(f"  {entry.text}")

    return "\n".join(lines).strip() + "\n"
