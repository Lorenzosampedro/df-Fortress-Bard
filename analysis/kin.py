"""Who the fort's own were to each other.

Read from `citizen_life`, which logger 18 writes for every living citizen. A
tie is told from both ends: a child killed in 113 was never read, but the
parent who was read in 119 names that child.

Dwarves are joined by `hist_figure_id`, never by name. Older deaths carry none,
so the memorial slab, which knows both ids, is asked for them.

Only those the log has met are named: somebody whose life it read, whose death
it saw, or whose stone stands in the fort. For a dwarf in neither, there is no answer here. That is
"unknown", and never "had no family".

Takes plain rows, so that `ingest` can use it without a circle.
"""

import collections

# The event types `build_kin` reads.
READS = ("citizen_life", "unit_death", "memorial_slab", "citizen_census")

# How strongly both must hold a bond, out of 100, to be called friends.
FRIENDS = 50
# Ticks into a year, 28 days, past which a death of the year before is late news.
LATE = 28 * 1200

_TIES = ("spouse", "child", "parent", "sibling", "friend")
# DF's word for what THEY are to the dwarf, as ours.
_MEANS = {"SPOUSE": "spouse", "DECEASED_SPOUSE": "spouse", "CHILD": "child",
          "MOTHER": "parent", "FATHER": "parent"}
_BACK = {"spouse": "spouse", "child": "parent", "parent": "child"}


def _id(value):
    """An id as an int, or None. DF writes -1 for nobody."""
    return (int(value) if isinstance(value, (int, float)) and value >= 0
            else None)  # NaN is not >= 0, and 0 is an id


def _whom(name):
    """A full name less the profession, which changes over a life."""
    return (name or "").rsplit(", ", 1)[0]


def build_kin(rows):
    """{hf_of, dead, names, ties, seen, died}, from rows of the types in `READS`.

    hf_of  unit id -> historical figure, where any event says so
    dead   (unit id, name) of a death -> historical figure. DF hands a unit id
           out again after a reload, so an id alone does not say who died
    names  figure -> DF's full name, the newest reading
    ties   figure -> {spouse, child, parent, sibling, friend: [figure, ...]}
           with `child` meaning "their children"; only figures the log has met
    seen   figure -> the last tick it was known alive
    died   figure -> the tick of its death
    killed figures whose death has a killer on record
    buried figure -> the year alone, for a death the log did not see happen: off
           its stone, or because the body was reported a year or more late
    shared {(figure, figure): {"MOTHER", "FATHER"}}, what siblings have in common
    """
    hf_of, dead, names, seen, died = {}, {}, {}, {}, {}
    family, bonds, slabs, counts = {}, {}, {}, []
    killed, buried, late = set(), {}, {}
    for row in sorted(rows, key=lambda row: row["absolute_tick"]):
        payload, kind, tick = row["payload"], row["event_type"], row["absolute_tick"]
        if not isinstance(payload, dict):
            continue
        unit = _id(payload.get("unit_id"))
        if kind == "citizen_census":
            counts.append((tick, payload.get("unit_ids") or ()))
        elif kind == "memorial_slab":
            unit = _id(payload.get("topic_unit_id"))
            who = _id(payload.get("topic_hf_id"))
            if unit is not None and who is not None:
                slabs[unit] = who, payload.get("topic_name")
            if who is not None and payload.get("topic_name"):
                buried[who] = payload["topic_name"], _id(payload.get("topic_died_year"))
        elif kind == "citizen_life":
            who = _id(payload.get("hist_figure_id"))
            if who is None:
                continue
            seen[who] = tick
            names[who] = payload.get("name") or names.get(who)
            if unit is not None:
                hf_of[unit] = who
            # Each part is written again only when it changed.
            if isinstance(payload.get("family"), list):
                family[who] = payload["family"]
            if isinstance(payload.get("bonds"), list):
                bonds[who] = {b.get("hf"): b.get("love") or 0 for b in payload["bonds"]}
    for row in rows:
        payload = row["payload"]
        if row["event_type"] != "unit_death" or not isinstance(payload, dict):
            continue
        unit, who = _id(payload.get("unit_id")), _id(payload.get("hist_figure_id"))
        if who is None:
            read = slabs.get(unit), (hf_of.get(unit), names.get(hf_of.get(unit)))
            who = next((known[0] for known in read if known and known[0] is not None
                        and _whom(known[1]) == _whom(payload.get("name"))), None)
        if who is None:
            continue
        dead[unit, payload.get("name")] = who
        died[who] = row["absolute_tick"]
        year = _id(payload.get("death_year"))
        # As in `seasons._before_the_log`: the last days of winter are not late.
        if year and year < row["year"] and row["tick"] > LATE:
            late[who] = year
        if _id(payload.get("killer_unit_id")) is not None:
            killed.add(who)
        names.setdefault(who, payload.get("name"))
    for who, (name, _year) in buried.items():
        names.setdefault(who, name)
    if family or bonds:
        unit_seen = {}
        for tick, units in counts:
            unit_seen.update(dict.fromkeys(units, tick))
        for unit, who in hf_of.items():
            if unit in unit_seen:
                seen[who] = max(seen.get(who, 0), unit_seen[unit])

    ties = collections.defaultdict(lambda: {tie: [] for tie in _TIES})

    def tie(who, what, other):
        if who in names and other in names and other != who \
                and other not in ties[who][what]:
            ties[who][what].append(other)

    parents = collections.defaultdict(dict)
    for who, links in family.items():
        for link in links:
            other, what = _id(link.get("hf")), _MEANS.get(link.get("type"))
            if other is None or what is None:
                continue
            tie(who, what, other)
            tie(other, _BACK[what], who)
            if what == "parent":
                parents[who][link["type"]] = other
    shared = {}
    for who, own in parents.items():
        for other, theirs in parents.items():
            same = {side for side in own if own[side] == theirs.get(side)}
            if who != other and same:
                tie(who, "sibling", other)
                shared[who, other] = same
    for who, held in bonds.items():
        for other, love in held.items():
            if love >= FRIENDS and bonds.get(other, {}).get(who, 0) >= FRIENDS \
                    and not any(other in found for found in ties[who].values()):
                tie(who, "friend", other)
    return {"hf_of": hf_of, "dead": dead, "names": names, "ties": dict(ties), "seen": seen,
            "died": died, "shared": shared, "killed": killed,
            "buried": {who: year for who, (_name, year) in buried.items()
                       if who not in died and who not in seen} | late}


def of(kin, who, tick=None):
    """[{tie, hf, name, died, buried, killed, same, gone, outlived}] for one
    figure, closest first. `gone` is true of one who died before `tick`, or
    before this figure did, or at all while this figure lives.

    `outlived` is True only when the log saw the other one alive, or die,
    after `tick`; None when it cannot say."""
    found = []
    end_of_who = kin["died"].get(who) if tick is None else tick
    for what, others in kin["ties"].get(who, {}).items():
        for other in others:
            end = kin["died"].get(other)
            last = max(kin["seen"].get(other, -1), end if end is not None else -1)
            found.append({
                "tie": what, "hf": other, "name": kin["names"][other], "died": end,
                "buried": kin["buried"].get(other), "killed": other in kin["killed"],
                "gone": end is None and other in kin["buried"] or end is not None and (
                    end_of_who is None or end < end_of_who),
                "same": kin["shared"].get((who, other)) or set(),
                "outlived": None if tick is None or last <= tick else True})
    return found
