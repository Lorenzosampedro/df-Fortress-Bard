"""Which creatures of renown the fort has met, and what became of each.

Nothing in a log says "this one matters", so it is decided here, by what DF
itself treats as singular. A creature is of renown when any of these holds:

  great   DF announced it ("The Forgotten Beast X has come!"), or it belongs
          to a race there is never a crowd of: forgotten beasts, titans,
          giants, dragons, demons with a name, were-creatures
  foe     it has a name of its own and killed at least FOE_KILLS of the fort
  stone   only the memorial slabs know it, as the owner of a Rampage

Creatures with no name of their own but a generated body ("A towering weevil
composed of ash") are kept as kinds, not as individuals. Everything else, a
wild boar or a goblin nobody heard of, is left out.

Presentation-agnostic, like the rest of `analysis/`.
"""

import collections
import re

from .fort_views import build_unit_names, records_of
from .ingest import TICKS_PER_YEAR
from .schema import _present

# How many of the fort's own a named creature has to kill to be a foe worth
# a page. On a real fort this separates 3 names from 24.
FOE_KILLS = 3

# Arrivals no further apart than this are one group, here at the same time.
GROUP_TICKS = 1200

ANNOUNCED = ("megabeast_arrival", "werebeast_arrival")
_HAS_COME = re.compile(r"^The (.+?) has come!\s*(.*)$", re.S)

# DF's megabeasts and semimegabeasts, and the generated races that carry the
# word in their name. Matched on `race_name`.
_GREAT_RACE = re.compile(
    r"forgotten beast|titan\b|^(giant|cyclops|ettin|minotaur|dragon|hydra|roc"
    r"|bronze colossus)$|^were|\bdemon\b")

# The sentences DF's generator writes and its hand-written raws do not.
_GENERATED = re.compile(
    r"composed of|twisted into humanoid form|Beware its |skinless"
    r"|(?:eyeless|one-eyed|two-eyed|three-eyed|four-eyed) "
    r"|It has [^.]+ and it (?:has|is|appears|squirms|undulates|moves|belches)")

# "... slain by the giant Sportbristle the Hale in The Rampage of ..."
_RAMPAGE = re.compile(
    r"(?:Struck down by|slain by) the ([a-z][a-z \-]*?) ([A-Z].*?) in The Rampage of")


def own_name(name):
    """`name` without DF's species suffix, or None for one that has no name.

    DF writes "Åleamena "Vigorsprings", Rodent Woman Spearman" for a named
    unit and a bare "Rodent Woman Spearman" for the rest (see GOTCHAS).
    """
    if not isinstance(name, str) or ", " not in name:
        return None
    return name.rsplit(", ", 1)[0]


def title_of(name):
    """The English half of a name, the one the stones use: "Hateevils the Murky"."""
    found = re.search(r'"([^"]+)"', name or "")
    return found.group(1) if found else None


def _new(unit, race):
    return {
        "unit_id": unit, "name": None, "race_name": race, "tier": None,
        "description": "", "born_year": None, "came": None, "at": None,
        "notes": [], "died": None, "kills": {}, "victims": [],
        "beasts_slain": [], "stones": 0}


def _when(row):
    return {"year": int(row["year"]), "season": row["season"]}


def _same_name(called, name):
    """Is the unit `name` the one DF announced as `called`?"""
    words = re.sub(r'\s*"[^"]*"', "", own_name(name) or "").split()
    # A beast earns names by killing: announced as Thomo Atacxubkib, it died
    # as Thomo Atacxubkib Sedme.
    return any(f" {called}".endswith(" " + " ".join(words[:n]))
               for n in range(len(words), 0, -1))


def build_bestiary(events):
    """The creatures of renown in a timeline.

    Returns a dict of plain values:
        beasts   list, deadliest to the fort first; each is
                 {unit_id, name, race_name, tier, description, born_year,
                  came, at, notes, died, kills, victims, beasts_slain, stones}
                 `came` is {year, season}; `died` adds killer, killer_race and
                 cause. Either is None when not logged: no `died` means no
                 death was seen, NOT that it lives. `notes` are the
                 player's own words about it, {year, season, text}.
                 `kills` counts by race, `victims` names the fort's own.
        kinds    [{race_name, plural, description, groups, most, kills, came}],
                 unnamed creatures with a generated body. `groups` is
                 [{n, year, season}] and `most` the largest n. The groups are
                 NOT to be added up: whether a later one is the first come
                 back, under new ids, is not in the log
        lesser   how many more named creatures killed some of the fort, but
                 fewer than FOE_KILLS
        plurals  race -> DF's own plural, for the races in any `kills`
        fort_race  the race the fort is made of, or None
    """
    empty = {"beasts": [], "kinds": [], "lesser": 0, "plurals": {}, "fort_race": None}
    if events is None or getattr(events, "empty", True):
        return empty
    names = build_unit_names(events)
    rows = records_of(events, "unit_arrival", "unit_death", "memorial_slab",
                       "player_note", *ANNOUNCED)
    rows = [row for row in rows if isinstance(row["payload"], dict)]

    races, citizens = collections.Counter(), set()
    seen = {}          # unit -> its first arrival
    deaths = {}        # unit -> its death row
    killed_by = collections.defaultdict(list)
    for row in rows:
        payload, unit = row["payload"], row["payload"].get("unit_id")
        if row["event_type"] == "unit_arrival":
            seen.setdefault(unit, row)
            if payload.get("is_citizen"):
                races[payload.get("race_name")] += 1
                citizens.add(unit)
        elif row["event_type"] == "unit_death":
            deaths.setdefault(unit, row)
            if _present(payload.get("killer_unit_id")):
                killed_by[int(payload["killer_unit_id"])].append(row)
    fort_race = races.most_common(1)[0][0] if races else None

    race_of = {unit: row["payload"].get("race_name")
               for unit, row in [*deaths.items(), *seen.items()]}
    for unit, fallen in killed_by.items():
        race_of.setdefault(unit, fallen[0]["payload"].get("killer_race_name"))

    beasts, lesser = {}, 0
    for unit, race in race_of.items():
        named = own_name(names.get(unit))
        if not race or race == fort_race or unit in citizens or not named:
            continue
        own = sum(row["payload"].get("race_name") == fort_race
                  for row in killed_by.get(unit, ()))
        if _GREAT_RACE.search(race) or _GENERATED.search(
                _text(seen.get(unit), "race_description")):
            tier = "great"
        elif own >= FOE_KILLS:
            tier = "foe"
        else:
            lesser += own > 0
            continue
        beasts[unit] = {**_new(unit, race), "name": names[unit], "tier": tier}

    for row in rows:
        if row["event_type"] in ANNOUNCED:
            _announce(beasts, names, seen, row)

    for unit, beast in beasts.items():
        arrival, death = seen.get(unit), deaths.get(unit)
        if arrival is not None:
            beast["came"] = beast["came"] or _when(arrival)
            beast["description"] = (beast["description"]
                                    or _text(arrival, "race_description"))
        for row in (arrival, death):
            if row is not None and _present(row["payload"].get("birth_year")):
                beast["born_year"] = int(row["payload"]["birth_year"])
        if death is not None:
            payload = death["payload"]
            killer = payload.get("killer_unit_id")
            beast["died"] = {
                **_when(death), "cause": payload.get("cause"),
                "killer": names.get(int(killer)) if _present(killer) else None,
                "killer_race": payload.get("killer_race_name")
                               if _present(killer) else None}
        kills = collections.Counter()
        for row in killed_by.get(unit, ()):
            fallen = row["payload"]
            kills[fallen.get("race_name") or "unknown"] += 1
            if fallen.get("race_name") == fort_race:
                beast["victims"].append(
                    {"name": own_name(fallen.get("name")) or fallen.get("name"),
                     "year": int(row["year"])})
            elif fallen.get("unit_id") in beasts:
                beast["beasts_slain"].append(names[fallen["unit_id"]])
        beast["kills"] = dict(kills.most_common())

    _quote_notes(beasts, rows)
    found = list(beasts.values()) + _from_stones(beasts.values(), rows)
    found.sort(key=lambda beast: (
        -max(beast["kills"].get(fort_race, 0), beast["stones"]),
        -len(beast["beasts_slain"]), -sum(beast["kills"].values()),
        (beast["came"] or beast["died"] or {"year": 0})["year"],
        str(beast["name"])))
    plurals = {row["payload"]["race_name"]: row["payload"]["race_name_plural"]
               for row in rows if row["payload"].get("race_name")
               and isinstance(row["payload"].get("race_name_plural"), str)}
    return {"beasts": found, "plurals": plurals, "kinds": _kinds(seen, beasts, killed_by, names),
            "lesser": lesser, "fort_race": fort_race}


def _text(row, field):
    value = row["payload"].get(field) if row is not None else None
    return value if isinstance(value, str) else ""


def _announce(beasts, names, seen, row):
    """Give the announced creature its date and place, or add it."""
    said = _HAS_COME.match(_text(row, "text"))
    if not said:
        return
    called, description = said.group(1), said.group(2).strip()
    unit = next((unit for unit in beasts if _same_name(called, names[unit])), None)
    if unit is None:
        # A race this module never heard of, or a creature that came and
        # stayed unrecorded. DF thought it worth a notice, so it is.
        unit = next((unit for unit in seen if _same_name(called, names.get(unit))),
                    f"announced {called}")
        race = (seen[unit]["payload"].get("race_name") if unit in seen else None)
        beasts[unit] = {**_new(unit if unit in seen else None, race),
                        "name": names.get(unit) or called}
    beast = beasts[unit]
    beast["tier"] = "great"
    beast["description"] = beast["description"] or description
    if beast["came"] is None:
        beast["came"] = _when(row)
        place = [row["payload"].get(key) for key in ("pos_x", "pos_y", "pos_z")]
        if all(_present(value) and value >= 0 for value in place):
            beast["at"] = tuple(int(value) for value in place)


def _quote_notes(beasts, rows):
    """A player writes "the giantess", not a name, so a note is only taken
    as being about a creature when there is exactly one it could be."""
    for row in rows:
        if row["event_type"] != "player_note":
            continue
        said = _text(row, "text")
        could = [beast for beast in beasts.values()
                 if any(word and re.search(rf"\b{re.escape(word)}\b", said, re.I)
                        for word in _called(beast))]
        if len(could) == 1:
            could[0]["notes"].append({**_when(row), "text": said})


def _called(beast):
    """The words a player might call it by."""
    name = str(beast["name"])
    own = re.sub(r'\s*"[^"]*"', "", own_name(name) or name)
    return (own, title_of(name), own.split(" ")[0],
            name.rsplit(", ", 1)[-1] if ", " in name else None)


def _from_stones(beasts, rows):
    """Rampages the slabs name. Counts the stones of creatures already known,
    and returns the ones only the stones remember."""
    slabs = {row["payload"].get("building_id"): row["payload"] for row in rows
             if row["event_type"] == "memorial_slab"}
    # A slab shortens a name to its first word and the English of the rest.
    known = {f"{own_name(beast['name']).split(' ')[0]} {title_of(beast['name'])}":
             beast for beast in beasts if title_of(beast["name"])}
    only = {}
    for slab in slabs.values():
        said = _RAMPAGE.search(slab.get("description") or "")
        if not said:
            continue
        race, title = said.groups()
        beast = known.get(title) or only.get(title)
        # The unit's name may have been logged before it earned all of it:
        # "Hateevils" then, "Hateevils the Murky" on the stone.
        beast = beast or next((b for t, b in known.items()
                               if t and title.startswith(t + " ")), None)
        if beast is None:
            beast = only[title] = {**_new(None, race), "tier": "stone",
                                   "name": title}
        beast["stones"] += 1
        if beast["tier"] == "stone":
            beast["victims"].append({"name": slab.get("topic_name") or "unnamed",
                                     "year": slab.get("topic_died_year")})
    return list(only.values())


def _kinds(seen, beasts, killed_by, names):
    kinds = {}
    for unit, row in seen.items():
        payload, description = row["payload"], _text(row, "race_description")
        if unit in beasts or own_name(names.get(unit)) \
                or not _GENERATED.search(description):
            continue
        kind = kinds.setdefault(payload.get("race_name"), {
            "race_name": payload.get("race_name"),
            "plural": payload.get("race_name_plural"),
            "description": description, "arrivals": [], "kills": 0})
        kind["arrivals"].append((int(row["year"]) * TICKS_PER_YEAR + int(row["tick"]),
                                 row["season"]))
        kind["kills"] += len(killed_by.get(unit, ()))
    for kind in kinds.values():
        groups, last = [], None
        for tick, season in sorted(kind.pop("arrivals")):
            if last is None or tick - last > GROUP_TICKS:
                groups.append({"n": 0, "year": tick // TICKS_PER_YEAR, "season": season})
            groups[-1]["n"] += 1
            last = tick
        kind["groups"], kind["most"] = groups, max(group["n"] for group in groups)
        kind["came"] = {key: groups[0][key] for key in ("year", "season")}
    return sorted(kinds.values(), key=lambda kind: (-kind["kills"], -kind["most"],
                                                    str(kind["race_name"])))
