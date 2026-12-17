"""PROTOTYPE -- where things happened, from positions already in the logs.

Not wired into the Bard. It exists to show a finished picture of phase 21
(see plan.md) on a real fort before anything is built for keeps.

Every `report` carries pos_x/pos_y/pos_z and every `memorial_slab` x/y/z
(docs/events.md). `unit_death` carries NO position, so a death is placed by
the best evidence available, and says which:

  exact     the unit's own attributed combat report, within a day
  inferred  the last blow within 100 ticks whose text names this kind of unit
  (none)    not drawn, only counted

Measured on Dangledmines: where a death has both, inferred lands a median of
0 tiles from exact, 5 at worst, never on the wrong level (n=58).
"""

import bisect
import collections
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from analysis.ingest import (  # noqa: E402
    TICKS_PER_YEAR, build_depths, build_report_attribution,
    list_log_sources, load_fort)

DAY = 1200
QUARTER = TICKS_PER_YEAR // 4
INFER_WINDOW = 100
ANNOUNCED = ("megabeast_arrival", "ambush")
FIGHTING = ("combat_strike", "combat_grab_tear")


def _placed_reports(timeline):
    rows = []
    for row in timeline.itertuples():
        p = row.payload
        # DF writes -30000 for a report that happened nowhere in particular.
        # (0 is a real coordinate: the map edge, where beasts walk in.)
        if isinstance(p, dict) and p.get("pos_x") is not None and p["pos_x"] >= 0:
            rows.append((row.year * TICKS_PER_YEAR + row.tick,
                         (int(p["pos_x"]), int(p["pos_y"]), int(p["pos_z"])),
                         row.event_type, p.get("text") or "",
                         p.get("report_id")))
    rows.sort(key=lambda r: r[0])
    return rows


def _labels(payload):
    """The words DF's combat prose might call this unit by."""
    title = (payload.get("name") or "").split(", ")[-1]
    names = {title.lower(), (payload.get("race_name") or "").lower()} - {""}
    if not names:
        return None
    return re.compile("|".join(r"\b" + re.escape(n) + r"\b" for n in names))


def build_space(directory="logs/raw"):
    """Everything the 3D views draw, for the biggest fort in `directory`."""
    source = max(list_log_sources(directory), key=lambda s: s["events"])
    timeline = load_fort(source["files"])["timeline"]
    reports = _placed_reports(timeline)
    ticks = [r[0] for r in reports]
    attribution = build_report_attribution(timeline)
    by_unit = collections.defaultdict(list)
    for report in reports:
        for unit in (attribution.get(report[4]) or {}).get("unit_ids", ()):
            by_unit[unit].append(report)

    first, last = int(timeline["year"].min()), int(timeline["year"].max())

    def quarter(tick):
        return int((tick - first * TICKS_PER_YEAR) // QUARTER)

    deaths, unplaced, units = [], collections.Counter(), {}
    rows = timeline[timeline["event_type"].isin(["unit_death", "unit_arrival"])]
    for row in rows.itertuples():
        p = row.payload
        units.setdefault(p.get("unit_id"), p)
        if row.event_type != "unit_death":
            continue
        tick = row.year * TICKS_PER_YEAR + row.tick
        where = how = None
        near = [r for r in by_unit.get(p.get("unit_id"), ())
                if abs(tick - r[0]) <= DAY]
        if near:
            where = min(near, key=lambda r: abs(tick - r[0]))[1]
            how = "exact"
        else:
            words = _labels(p)
            index = bisect.bisect_right(ticks, tick + 2) - 1
            while words and index >= 0 and tick - ticks[index] <= INFER_WINDOW:
                report = reports[index]
                if report[2] in FIGHTING and words.search(report[3].lower()):
                    where, how = report[1], "inferred"
                    break
                index -= 1
        dwarf = p.get("race_name") == "dwarf"
        if where is None:
            unplaced["dwarf" if dwarf else "other"] += 1
            continue
        killer = p.get("killer_race_name")
        deaths.append({
            "p": where, "q": quarter(tick), "dwarf": dwarf, "how": how,
            "when": f"{row.season} {int(row.year)}",
            "name": p.get("name") or p.get("race_name") or "unnamed",
            "killer": killer if isinstance(killer, str) else ""})

    # An unattributed blow may have been weapon drill, so it is its own
    # state rather than being quietly counted as battle.
    fights = collections.Counter()
    for tick, where, kind, _text, report_id in reports:
        if kind in FIGHTING:
            category = (attribution.get(report_id) or {}).get("category")
            state = {"Sparring": "training", None: "unknown"}.get(category, "fight")
            fights[(where, quarter(tick), state)] += 1

    creatures = [{"p": w, "q": quarter(t), "kind": "announced", "text": text}
                 for t, w, kind, text, _id in reports if kind in ANNOUNCED]
    for unit, seen in by_unit.items():
        p = units.get(unit) or {}
        if p.get("race_name") in (None, "dwarf") or p.get("civ_id") != -1:
            continue
        creatures.append({"p": seen[0][1], "q": quarter(seen[0][0]),
                          "kind": "clash", "text": p["race_name"]})

    # Every sweep re-emits every standing slab; the newest row wins.
    slabs = {}
    for p in timeline[timeline["event_type"] == "memorial_slab"]["payload"]:
        slabs[p["building_id"]] = p
    graves = [{"p": (int(p["x"]), int(p["y"]), int(p["z"])),
               "name": p.get("topic_name") or "unnamed",
               "year": p.get("topic_died_year")} for p in slabs.values()]

    terrain = list(timeline[timeline["event_type"] == "fort_terrain"]["payload"])
    depths = build_depths(timeline)
    end = timeline.iloc[-1]
    # The newest name, not source["identity"]: that merges oldest-wins, and
    # early logs called this fort by its group, "The Boat of Grooving".
    started = timeline[timeline["event_type"] == "session_started"]["payload"]
    identity = {}
    for p in started:
        identity.update({k: v for k, v in p.items() if v})
    return {
        "fort": identity.get("fort_name") or source["label"],
        "world": identity.get("world_name") or "",
        "years": [first, last],
        "quarters": quarter(int(end["year"]) * TICKS_PER_YEAR + int(end["tick"])) + 1,
        "size": ([terrain[-1][k] for k in ("x_count", "y_count", "z_count")]
                 if terrain else [192, 192, 200]),
        "offset": depths["elevation_offset"] or 0,
        "deaths": deaths, "unplaced": dict(unplaced),
        "graves": graves, "creatures": creatures,
        "fights": [[*w, q, s, n] for (w, q, s), n in fights.items()],
        "levels": [[v["z"], v["present"], v["share"]] for v in depths["levels"]],
        "level_years": [depths["first_year"], depths["last_year"]],
    }


def _report():
    space = build_space()
    count = collections.Counter
    print(space["fort"], space["years"], space["size"], space["quarters"], "quarters")
    print("deaths", count((d["dwarf"], d["how"]) for d in space["deaths"]),
          "unplaced", space["unplaced"])
    print("creatures", count(c["kind"] for c in space["creatures"]),
          "graves", len(space["graves"]))
    blows = count()
    for row in space["fights"]:
        blows[row[4]] += row[5]
    print("blows", blows, "in", len(space["fights"]), "rows")
    for label, rows in (
            ("dwarf deaths", [d for d in space["deaths"] if d["dwarf"]]),
            ("other deaths", [d for d in space["deaths"] if not d["dwarf"]]),
            ("graves", space["graves"]), ("creatures", space["creatures"])):
        print(label, "by elevation",
              count(r["p"][2] + space["offset"] for r in rows).most_common(8))


if __name__ == "__main__":
    _report()
