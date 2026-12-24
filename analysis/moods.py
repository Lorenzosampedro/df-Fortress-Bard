"""How the fort's own are bearing up: who got better, and who is breaking.

From `citizen_census`, which has every citizen's stress once a day. DF counts
stress upward for worse and cuts it into seven moods at uneven places, so the
raw figure is never handed on: a reader gets the mood, or how far up inside it
somebody stands.

Facts only; the words are `bard/moods.py`'s.
"""

import collections

from .chronicle import plain
from .fort_views import STRESS_NAMES as NAMES
from .fort_views import records_of, stress_category
from .kin import READS, build_kin
from .kin import of as kin_of
from .losses import build_losses, payloads, text
from .seasons import read_beats

TICKS_PER_DAY = 1200
# Fewer days than this and "then" and "now" are the same day.
MIN_DAYS = 7
# Where DF stops counting. Only the top of the worst mood needs it.
WORST = 100000
# What the log can hold of a dwarf that belongs beside their mood.
TOLD = ("tantrum", "possessed", "depression", "oblivious", "mood", "made", "found")


def standing(stress, cutoffs):
    """How high somebody stands, 0 to 7: the whole part is the mood (0 is
    Miserable, 6 Ecstatic), the rest how near they are to the one above."""
    level = stress_category(stress, cutoffs)
    top, floor = cutoffs[level - 1] if level else WORST, cutoffs[level]
    return level + min(.99, max(0, (top - stress) / (top - floor)))


def _readings(events):
    """[(tick, {unit: how high they stand})], oldest first."""
    found = {}
    for tick, _kind, payload in payloads(events, "citizen_census"):
        units, stress, cutoffs = (payload.get(key) for key in
                                  ("unit_ids", "stress", "stress_cutoffs"))
        # The names belong to a scale of seven. On any other, nothing is said.
        # A dwarf without a soul is in the head count and not in either list.
        if not units or not stress or len(units) != len(stress) \
                or len(cutoffs or ()) != len(NAMES):
            continue
        found[tick] = {unit: standing(value, cutoffs)
                       for unit, value in zip(units, stress) if value is not None}
    return sorted(found.items())


def _who(events):
    """(who(unit, tick), names, figures): DF hands a dead dwarf's id on, so a
    person is an id and how many had died under it by then."""
    ends, names, figures = collections.defaultdict(list), {}, {}
    rows = payloads(events, "unit_death", "report_attribution", "unit_arrival",
                    "citizen_life")
    for tick, kind, payload in rows:
        if kind == "unit_death":
            ends[payload.get("unit_id")].append(tick)

    def who(unit, tick):
        return unit, sum(end < tick for end in ends.get(unit, ()))

    for tick, kind, payload in rows:
        person, name = who(payload.get("unit_id"), tick), text(payload.get("name"))
        # A name out of a fight is the weakest: see `fort_views.build_unit_names`.
        if name and (kind != "report_attribution" or person not in names):
            names[person] = name
        if kind == "citizen_life" and payload.get("hist_figure_id") is not None:
            figures[person] = payload["hist_figure_id"]
    return who, names, figures


def build_moods(events):
    """The fort's moods between its first daily count and its last, or None
    when the log holds less than MIN_DAYS of them.

    {race, plural, mixed, first, last, days, levels, dwarves, once}:
        days      the tick of every reading
        levels    [{name, then, now}], Ecstatic first, how many were in each
        dwarves   everybody counted at both ends: {unit_id, name, hf, then, now,
                  line, beats, lost}. `then` and `now` are moods, 0 the worst;
                  `line` is how high they stood at each reading, None where they
                  were not counted; `beats` as `seasons.read_beats` has them;
                  `lost` those close to them who died, as `kin.of` has them
        once      how many were counted at one end only
    """
    if events is None or getattr(events, "empty", True):
        return None
    readings = _readings(events)
    if len(readings) < 2 or readings[-1][0] - readings[0][0] < MIN_DAYS * TICKS_PER_DAY:
        return None
    who, names, figures = _who(events)
    lines = collections.defaultdict(lambda: [None] * len(readings))
    for n, (tick, standings) in enumerate(readings):
        for unit, high in standings.items():
            lines[who(unit, tick)][n] = high

    losses = build_losses(events)
    kin = build_kin(records_of(events, *READS))
    # DF's announcements give a name and no id. Two of one name, and neither
    # may be told what one of them did.
    called = collections.Counter(plain(name) for name in names.values())
    beats = collections.defaultdict(list)
    for beat in read_beats(events):
        if beat["kind"] in TOLD and beat.get("who"):
            beats[beat["who"]].append(beat)

    dwarves = []
    for person, line in lines.items():
        if line[0] is None or line[-1] is None:
            continue
        name, figure = names.get(person), figures.get(person)
        dwarves.append({
            "unit_id": person[0], "name": name, "hf": figure,
            "then": int(line[0]), "now": int(line[-1]), "line": line,
            "beats": beats[plain(name)] if name and called[plain(name)] == 1 else [],
            "lost": [other for other in kin_of(kin, figure)
                     if other["died"] is not None or other["buried"] is not None]
            if figure is not None else []})
    then, now = (collections.Counter(int(line[end]) for line in lines.values()
                                     if line[end] is not None) for end in (0, -1))
    return {
        "race": losses["race"], "plural": losses["plurals"].get(losses["race"]),
        "mixed": losses["mixed"], "first": readings[0][0], "last": readings[-1][0],
        "days": [tick for tick, _standings in readings],
        "levels": [{"name": NAMES[level], "then": then[level], "now": now[level]}
                   for level in reversed(range(len(NAMES)))],
        "dwarves": dwarves,
        "once": sum((line[0] is None) != (line[-1] is None) for line in lines.values())}
