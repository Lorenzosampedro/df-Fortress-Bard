"""Where in the fort things happened, from positions already in the logs.

Every `report` carries pos_x/pos_y/pos_z and every `memorial_slab` x/y/z
(docs/events.md). A `unit_death` has carried its own x/y/z only since logger
18, so a death is placed by the best evidence there is, and says which:

  logged    the death's own x/y/z
  exact     the unit's own attributed combat report, within a day of dying
  inferred  the last blow within 100 ticks whose text names this kind of unit
  (neither) counted in `unplaced`, never drawn

Measured on a real fort: where a death has both, `inferred` lands a median of
0 tiles from `exact`, 5 at worst, never on the wrong level (n=58).

Presentation-agnostic, like the rest of `analysis/`: this says where, and the
Bard's map and its web page decide how that looks.
"""

import bisect
import collections
import re

from .fort_views import (
    build_depths,
    build_report_attribution,
    build_terrain,
    records_of,
)
from .ingest import TICKS_PER_YEAR

TICKS_PER_DAY = 1200
TICKS_PER_QUARTER = TICKS_PER_YEAR // 4

# How long before a death a blow may land and still be taken as the place.
INFER_WINDOW_TICKS = 100

ANNOUNCED = ("megabeast_arrival", "ambush")
FIGHTING = ("combat_strike", "combat_grab_tear")

# What to assume when no survey says how big the map is: a standard 4x4 embark.
DEFAULT_SIDE = 192


def _placed_reports(events):
    """(tick, (x, y, z), event_type, text, report_id), oldest first.

    DF writes -30000 for a report that happened nowhere in particular. Zero is
    a real coordinate: the edge of the map, where beasts walk in.
    """
    rows = []
    for year, tick, kind, payload in zip(
            events["year"], events["tick"], events["event_type"],
            events["payload"]):
        if not isinstance(payload, dict):
            continue
        x, y, z = (payload.get(k) for k in ("pos_x", "pos_y", "pos_z"))
        if x is None or y is None or z is None or min(x, y, z) < 0:
            continue
        rows.append((int(year) * TICKS_PER_YEAR + int(tick),
                     (int(x), int(y), int(z)), kind,
                     payload.get("text") or "", payload.get("report_id")))
    rows.sort(key=lambda row: row[0])
    return rows


def _text(value):
    """A logged string, or "" for the None and NaN that stand in for one."""
    return value if isinstance(value, str) else ""


def _labels(payload):
    """The words DF's combat prose might call this unit by, as a pattern."""
    title = _text(payload.get("name")).split(", ")[-1]
    names = {title.lower(), _text(payload.get("race_name")).lower()} - {""}
    if not names:
        return None
    return re.compile("|".join(r"\b" + re.escape(name) + r"\b" for name in names))


def _place_of(payload, tick, reports, ticks, by_unit):
    """((x, y, z), "logged" | "exact" | "inferred"), or (None, None)."""
    own = [payload.get(axis) for axis in "xyz"]
    if all(isinstance(n, (int, float)) and n >= 0 for n in own):
        return tuple(int(n) for n in own), "logged"
    near = [report for report in by_unit.get(payload.get("unit_id"), ())
            if abs(tick - report[0]) <= TICKS_PER_DAY]
    if near:
        return min(near, key=lambda r: abs(tick - r[0]))[1], "exact"
    words = _labels(payload)
    index = bisect.bisect_right(ticks, tick + 2) - 1
    while words and index >= 0 and tick - ticks[index] <= INFER_WINDOW_TICKS:
        report = reports[index]
        if report[2] in FIGHTING and words.search(report[3].lower()):
            return report[1], "inferred"
        index -= 1
    return None, None


def build_places(events, attribution=None, depths=None):
    """Everything that can be drawn on a map of the fort, or None.

    None means the log holds no events at all. A fort with events and no
    positions comes back with empty lists, which is a fact worth showing.

    Returns a dict of plain, JSON-ready values:
        years         (first, last) the log covers
        quarters      how many seasons that is; every `q` below is an index
        size          (x, y, z) of the map in tiles
        elevation_offset  add to a z for DF's own elevation; None if unknown
        deaths        {at, q, dwarf, how, season, year, name, killer}
        unplaced      {"dwarf": n, "other": n}, deaths with no known place
        graves        {at, name, year, id}, the newest census of standing slabs
        creatures     {at, q, kind, text}: "announced" beasts and ambushes,
                      and "clash", a wild creature's first fight here
        blows         [x, y, z, q, state, count] with state "fight",
                      "training" or "unknown" (before attribution existed)
        levels        [z, share of sightings, share of those at work]
        level_years   (first, last) `levels` covers, which is often much
                      less than `years`
    """
    if events is None or getattr(events, "empty", True):
        return None
    if attribution is None:
        attribution = build_report_attribution(events)
    if depths is None:
        depths = build_depths(events)
    terrain = build_terrain(events)

    reports = _placed_reports(events)
    ticks = [report[0] for report in reports]
    by_unit = collections.defaultdict(list)
    for report in reports:
        for unit in (attribution.get(report[4]) or {}).get("unit_ids", ()):
            by_unit[unit].append(report)

    first, last = int(events["year"].min()), int(events["year"].max())
    ended = int((events["year"] * TICKS_PER_YEAR + events["tick"]).max())

    def quarter(tick):
        return int((tick - first * TICKS_PER_YEAR) // TICKS_PER_QUARTER)

    deaths, unplaced, units = [], collections.Counter(), {}
    for row in records_of(events, "unit_death", "unit_arrival"):
        payload = row["payload"]
        if not isinstance(payload, dict):
            continue
        units.setdefault(payload.get("unit_id"), payload)
        if row["event_type"] != "unit_death":
            continue
        if payload.get("before_log"):
            continue
        tick = int(row["year"]) * TICKS_PER_YEAR + int(row["tick"])
        dwarf = payload.get("race_name") == "dwarf"
        at, how = _place_of(payload, tick, reports, ticks, by_unit)
        if at is None:
            unplaced["dwarf" if dwarf else "other"] += 1
            continue
        deaths.append({
            "at": at, "q": quarter(tick), "dwarf": dwarf, "how": how,
            "season": row["season"], "year": int(row["year"]),
            "name": (_text(payload.get("name"))
                     or _text(payload.get("race_name")) or "unnamed"),
            "killer": _text(payload.get("killer_race_name"))})

    # An unattributed blow may have been weapon drill, so it is a state of its
    # own rather than being quietly counted as battle.
    tally = collections.Counter()
    for tick, at, kind, _prose, report_id in reports:
        if kind in FIGHTING:
            category = (attribution.get(report_id) or {}).get("category")
            state = {"Sparring": "training", None: "unknown"}.get(category, "fight")
            tally[at, quarter(tick), state] += 1

    creatures = [{"at": at, "q": quarter(tick), "kind": "announced", "text": prose}
                 for tick, at, kind, prose, _id in reports if kind in ANNOUNCED]
    for unit, seen in by_unit.items():
        payload = units.get(unit) or {}
        race = _text(payload.get("race_name"))
        if not race or race == "dwarf" or payload.get("civ_id") != -1:
            continue
        creatures.append({"at": seen[0][1], "q": quarter(seen[0][0]),
                          "kind": "clash", "text": race})

    # Every sweep re-emits every standing slab; the newest row wins.
    slabs = {}
    for row in records_of(events, "memorial_slab"):
        payload = row["payload"]
        if isinstance(payload, dict) and payload.get("x") is not None:
            slabs[payload.get("building_id")] = payload
    graves = [{"at": (int(p["x"]), int(p["y"]), int(p["z"])),
               "name": _text(p.get("topic_name")) or "unnamed",
               "year": p.get("topic_died_year"), "id": building}
              for building, p in slabs.items()]

    levels = [[level["z"], level["share"], level.get("working_share") or 0]
              for level in depths["levels"]]
    used = [at[2] for _tick, at, *_rest in reports] + [z for z, *_ in levels]
    used += [grave["at"][2] for grave in graves]
    size = (terrain.get("x_count") or DEFAULT_SIDE,
            terrain.get("y_count") or DEFAULT_SIDE,
            terrain.get("z_count") or max(used, default=0) + 1)
    return {
        "years": (first, last), "quarters": quarter(ended) + 1,
        "size": tuple(int(n) for n in size),
        "elevation_offset": depths["elevation_offset"],
        "deaths": deaths,
        "unplaced": {"dwarf": unplaced["dwarf"], "other": unplaced["other"]},
        "graves": graves, "creatures": creatures,
        "blows": [[*at, q, state, n] for (at, q, state), n in tally.items()],
        "levels": levels,
        "level_years": (depths["first_year"], depths["last_year"]),
    }


def busiest_levels(places):
    """{"life", "deaths", "graves"} -> the z holding most of each, or None.

    The three levels a fort is summed up by: where it lives, where its own
    die, and where it buries them.
    """
    def mode(levels):
        counts = collections.Counter(levels)
        # Ties go to the lower level, so the answer does not depend on order.
        return min(counts, key=lambda z: (-counts[z], z)) if counts else None

    life = max(places["levels"], key=lambda row: row[1], default=None)
    return {
        "life": life[0] if life else None,
        "deaths": mode(d["at"][2] for d in places["deaths"] if d["dwarf"]),
        "graves": mode(g["at"][2] for g in places["graves"]),
    }
