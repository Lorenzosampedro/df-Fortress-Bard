"""Who of the fort's own died, and who killed them.

The one place that decides whose dead they are, so that every chart about
losses counts the same people. Nothing here knows which fort it is reading:
they are anybody the log ever recorded as a citizen, plus the fort's own race,
less the traders, envoys and visitors who merely share it.
"""

import collections

from .fort_views import build_unit_names, records_of
from .ingest import TICKS_PER_YEAR
from .schema import _present

# What to call the fort when no citizen's arrival was ever logged. Fortress
# mode is dwarves unless the game is modded.
DEFAULT_RACE = "dwarf"


def payloads(events, *kinds):
    """(absolute tick, event_type, payload), oldest first."""
    rows = [(int(row["year"]) * TICKS_PER_YEAR + int(row["tick"]),
             row["event_type"], row["payload"])
            for row in records_of(events, *kinds)
            if isinstance(row["payload"], dict)]
    rows.sort(key=lambda row: row[0])
    return rows


def text(value):
    return value.strip() if isinstance(value, str) else ""


def _whose(events):
    """(fort race, its plural, is this death one of ours?)"""
    races, citizens, passing, plurals = collections.Counter(), set(), set(), {}
    counted = set()
    for _tick, kind, payload in payloads(events, "unit_arrival", "unit_death"):
        race, unit = text(payload.get("race_name")), payload.get("unit_id")
        if race and text(payload.get("race_name_plural")):
            plurals[race] = text(payload["race_name_plural"])
        if payload.get("is_citizen") is True:
            # With the race, because DF hands an id out again after a reload:
            # one real fort had a cook and a baby troglodyte share one.
            citizens.add((unit, race))
            if kind == "unit_arrival":
                races[race] += 1
        elif any(payload.get(flag) is True for flag in
                 ("is_merchant", "is_diplomat", "is_visitor")):
            passing.add(unit)
    for _tick, _kind, payload in payloads(events, "citizen_census"):
        counted.update(payload.get("unit_ids") or ())
    race = next((name for name, _n in races.most_common() if name), DEFAULT_RACE)

    def ours(payload):
        unit = payload.get("unit_id")
        its = text(payload.get("race_name"))
        if (unit, its) in citizens:
            return True
        # A head count gives ids alone, so there the beast has to rule itself out.
        if unit in counted and not payload.get("is_animal") and payload.get("civ_id") != -1:
            return True
        return its == race and unit not in passing

    return race, plurals, ours


# The wounded can outlive whoever wounded them: one real olm woman was dead 57
# ticks before the mechanic she had killed was.
LINGERING_TICKS = 28 * 1200


def _end_of(ends, unit, race, last_kill):
    """How a killer ended, {tick, name, by}, or None if nobody saw it.

    An id can have belonged to several creatures, so it has to be the right
    race, and a death no longer before its last victim's than a wound can last.
    """
    return next((end for end in ends.get(unit, ())
                 if end["tick"] >= last_kill - LINGERING_TICKS
                 and (not race or not end["race"] or end["race"] == race)), None)


def name_of(unit, race, fallen, names, end=None):
    """The name a killer died under, the last it was heard by, or the one the
    world's history gives it. That last has no species, so it is added."""
    name = (end and end["name"]) or names.get(unit)
    slayer = next((death["slayer"] for death in reversed(fallen) if death["slayer"]), None)
    return name if ", " in (name or "") or not slayer else f"{slayer}, {race}"


def killers_of(run, names, ends):
    """Who did it, worst first: one row for each killer the log could tell apart.

    {unit_id, name, race, kills, last_kill, died, slain_by, fallen}. `died` is
    None when no death was logged, which is NOT the same as being alive.
    """
    by_unit = collections.defaultdict(list)
    for death in run:
        if death["killer_id"] is not None:
            by_unit[death["killer_id"], death["killer_race"]].append(death)
    rows = []
    for (unit, race), fallen in by_unit.items():
        end = _end_of(ends, unit, race, fallen[-1]["tick"])
        rows.append({
            # The name it died under is the fullest: killing earns a creature names.
            "unit_id": unit,
            "name": name_of(unit, race, fallen, names, end),
            "race": race, "kills": len(fallen), "last_kill": fallen[-1]["tick"],
            "died": end and end["tick"], "slain_by": end["by"] if end else "",
            "fallen": fallen})
    rows.sort(key=lambda row: (-row["kills"], row["last_kill"]))
    return rows


def _records(events):
    """({victim: the world's record of the death}, {slayer: its unit id}).

    The record knows its slayer as a historical figure and the body as a unit;
    a death that has both says which is which."""
    records, slayers = {}, {}
    for _tick, _kind, payload in payloads(events, "death_record"):
        if _present(payload.get("victim_hf")):
            records[payload["victim_hf"]] = payload
    for _tick, _kind, payload in payloads(events, "unit_death"):
        record = records.get(payload.get("hist_figure_id"), {})
        killer = payload.get("killer_unit_id")
        if (_present(record.get("slayer_hf")) and _present(killer) and int(killer) >= 0
                and text(record.get("slayer_race_name"))
                == text(payload.get("killer_race_name"))):
            slayers.setdefault(record["slayer_hf"], int(killer))
    return records, slayers


def build_losses(events):
    """{race, plurals, mixed, deaths, earlier, ends, names}, oldest death first.

    `deaths` are the fort's own: {tick, race, unit_id, name, cause,
    killer_id, killer_race, slayer, weapon}; a killer the log knows only from
    the world's history has a negative id. `ends` is how any unit at all met its end, unit -> [{tick,
    name, race, by}], for asking what became of a killer. `earlier` are the
    fort's own who died before the log began: {tick, name, year}, `tick` being
    when that came to light.
    """
    race, plurals, ours = _whose(events)
    deaths, earlier, ends = [], [], collections.defaultdict(list)
    records, slayers = _records(events)
    for tick, _kind, payload in payloads(events, "unit_death"):
        killer = payload.get("killer_unit_id")
        killer = int(killer) if _present(killer) and int(killer) >= 0 else None
        record = records.get(payload.get("hist_figure_id"), {})
        killer_race = text(payload.get("killer_race_name"))
        if _present(record.get("slayer_hf")):
            # The world's word over the body's: it names one who left alive.
            killer = slayers.get(record["slayer_hf"], -int(record["slayer_hf"]))
            killer_race = text(record.get("slayer_race_name")) or killer_race
        weapon = record.get("weapon") or payload.get("weapon")
        if _present(payload.get("unit_id")):
            ends[int(payload["unit_id"])].append({
                "tick": tick, "name": text(payload.get("name")),
                "race": text(payload.get("race_name")),
                "by": text(payload.get("killer_race_name"))})
        if ours(payload) and payload.get("before_log"):
            earlier.append({"tick": tick, "name": text(payload.get("name")),
                            "year": int(payload["death_year"])})
        elif ours(payload):
            deaths.append({
                "tick": tick, "race": text(payload.get("race_name")),
                "unit_id": payload.get("unit_id"),
                "name": (text(payload.get("name"))
                         or text(payload.get("race_name")) or "somebody"),
                "cause": text(payload.get("cause")), "killer_id": killer,
                "killer_race": killer_race,
                "slayer": text(record.get("slayer_name")) or None,
                "weapon": weapon if isinstance(weapon, dict) else None})
    return {"race": race, "plurals": plurals, "deaths": deaths, "ends": ends,
            "earlier": earlier,
            "mixed": any(death["race"] != race for death in deaths),
            "names": build_unit_names(events)}
