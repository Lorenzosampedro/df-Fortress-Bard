"""What each of the fort's own wanted, and what changed them.

From `citizen_life` (logger 18). DF keeps, beside a memory that changed
somebody, the trait or value it changed and what that was before and after. So
"this did that to them" is the game's record here and not this project's
guess: the one place in the Bard where cause may be told.

Facts only, by historical figure; the words are `bard/people.py`'s.
"""

from .fort_views import records_of
from .ingest import TICKS_PER_YEAR
from .kin import READS, build_kin
from .kin import of as kin_of

# A change smaller than this, of 100, is a mood and not a turn.
TURN = 30
# DF lets the weather and old clothes change a dwarf for good. True, and not
# worth a line of anybody's life.
TRIVIAL = frozenset({"Rain", "SnowStorm", "FreakishWeather", "SunNausea",
                     "SunIrritated", "OldClothing", "TatteredClothing",
                     "RottedClothing", "Waterfall", "BedroomQuality", "DiningQuality"})


def _changes(memories):
    """The turns among these memories, largest first."""
    found = {}
    for memory in memories:
        before, after = memory.get("before"), memory.get("after")
        kind = "facet" if memory.get("facet") else "value"
        # Not `_present`: a value starts at 0 for most, and 0 is a reading.
        if before is None or after is None or not memory.get(kind) \
                or memory.get("thought") in TRIVIAL or abs(after - before) < TURN:
            continue
        key = memory["thought"], memory[kind], memory.get("year"), memory.get("tick")
        found[key] = {
            "tick": memory["year"] * TICKS_PER_YEAR + memory["tick"],
            "year": memory["year"], "thought": memory["thought"], "kind": kind,
            "trait": memory[kind], "before": before, "after": after}
    return sorted(found.values(), key=lambda c: (-abs(c["after"] - c["before"]),
                                                 c["tick"], c["trait"]))


def build_people(events):
    """{figure: {hf, name, died, kin, dreams, parent, changes}} for everybody whose life
    or death the log has read.

    `dreams` are {type, done, since}: `since` is the tick it was first read as
    come true, and None unless an earlier reading had it still to come.
    """
    rows = records_of(events, *READS)
    kin = build_kin(rows)
    dreams, memories, parents = {}, {}, set()
    for row in rows:
        payload = row["payload"]
        if row["event_type"] != "citizen_life" or not isinstance(payload, dict):
            continue
        who = payload.get("hist_figure_id")
        if isinstance(payload.get("memories"), list):
            memories.setdefault(who, []).extend(payload["memories"])
        if any(link.get("type") == "CHILD" for link in payload.get("family") or ()):
            parents.add(who)
        if isinstance(payload.get("dreams"), list):
            before = {dream["type"]: dream for dream in dreams.get(who, ())}
            dreams[who] = []
            for dream in payload["dreams"]:
                known, done = before.get(dream.get("type")), bool(dream.get("accomplished"))
                dreams[who].append({
                    "type": dream.get("type"), "done": done,
                    "since": known["since"] if known and known["done"]
                    else row["absolute_tick"] if known and done else None})
    return {who: {"hf": who, "name": kin["names"][who], "died": kin["died"].get(who),
                  "kin": kin_of(kin, who), "dreams": dreams.get(who, []),
                  "parent": who in parents, "changes": _changes(memories.get(who, ()))}
            for who in {*kin["seen"], *kin["died"]}}
