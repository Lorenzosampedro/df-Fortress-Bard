"""What happened to a fort, season by season, and the crises inside it.

Nothing here knows which fort it is reading. Whose dead are counted is decided
in `losses.py`, from the log.

A crisis is worked out, not logged: CRISIS_DEATHS or more of the fort's own
dead, each within CRISIS_GAP_DAYS of the one before. On a real seven-year fort
a gap of 10, 20 or 30 days finds the same four, and 45 runs two together.

A crisis carries its CHAIN: what came before, during and after it, in order.
Order is all it claims. Nothing here says one thing caused another.

Presentation-agnostic, like the rest of `analysis/`: the words are the Bard's.
"""

import collections
import re

from .beasts import own_name
from .ingest import TICKS_PER_YEAR
from .losses import build_losses, killers_of, payloads, text
from .schema import _present

TICKS_PER_DAY = 1200
TICKS_PER_QUARTER = TICKS_PER_YEAR // 4
SEASONS = ("spring", "summer", "autumn", "winter")

CRISIS_DEATHS = 3
CRISIS_GAP_DAYS = 20

# How long before the first death an arrival still belongs to the crisis, and
# how long after the last one the fort's grief does.
HERALD_DAYS = 30
ECHO_DAYS = TICKS_PER_QUARTER // TICKS_PER_DAY

# A population read longer ago than this says nothing about the fort now.
STALE_TICKS = TICKS_PER_YEAR

HERALDS = ("megabeast_arrival", "werebeast_arrival", "invasion", "ambush",
           "beast_ambush", "undead_attack", "ghost_attack", "cave_collapse")
TANTRUMS = ("tantrum", "citizen_tantrum", "possessed_tantrum")
BREAKING = ("stressed_citizen", "citizen_lost_to_stress")

def _plain(name):
    """A name as DF's announcements write it: no nickname, no profession."""
    own = own_name(name) or text(name)
    return re.sub(r'\s*"[^"]*"', "", own).strip()


def _population(events):
    """(tick, head count), oldest first, from every event that carries one."""
    return [(tick, int(payload["population"])) for tick, _kind, payload in
            payloads(events, "population_change", "citizen_census")
            if _present(payload.get("population"))]


def _reading(readings, tick, before=False):
    """The newest head count at `tick`, or None when there is no recent one."""
    known = [row for row in readings
             if row[0] < tick or (row[0] == tick and not before)]
    if not known or tick - known[-1][0] > STALE_TICKS:
        return None
    return known[-1][1]


def _survivors(readings, end, until):
    """The head count once the last of them had died, or None.

    The log counts heads a little after a death rather than with it, so a few
    days' grace; failing that, the first count in the season that followed. A
    count from before the end is never used: it still has the dead in it.
    """
    later = [row for row in readings
             if end <= row[0] <= min(until, end + ECHO_DAYS * TICKS_PER_DAY)]
    soon = [row for row in later if row[0] <= end + 5 * TICKS_PER_DAY]
    return soon[-1][1] if soon else later[0][1] if later else None


def _runs(deaths):
    """The fort's deaths, cut into stretches with no long quiet in them."""
    runs = []
    for death in deaths:
        if runs and death["tick"] - runs[-1][-1]["tick"] <= CRISIS_GAP_DAYS * TICKS_PER_DAY:
            runs[-1].append(death)
        else:
            runs.append([death])
    return [run for run in runs if len(run) >= CRISIS_DEATHS]


def _chain(run, killers, heralds, griefs, notes, since, until):
    """What the log holds around one crisis, in the order it happened.

    Each link is {day, kind, text, count, ...} with day 0 the first death.
    `since` and `until` keep a link from being told by two crises at once.
    """
    first, last = run[0]["tick"], run[-1]["tick"]
    links = []

    def day(tick):
        return (tick - first) // TICKS_PER_DAY

    told = {}
    for tick, kind, payload in heralds:
        if not max(since, first - HERALD_DAYS * TICKS_PER_DAY) <= tick <= last:
            continue
        # DF announces one ambush once per squad, and the log keeps them all.
        key = (kind, text(payload.get("text")))
        if key in told and kind != "invasion":
            told[key]["count"] += 1
            continue
        told[key] = {"day": day(tick), "tick": tick, "kind": kind,
                     "text": key[1], "count": 1, "size": payload.get("size"),
                     "siege": payload.get("is_siege") is True}
        links.append(told[key])

    links.append({"day": 0, "tick": first, "kind": "first", "text": run[0]["name"], "count": 1})
    if killers and killers[0]["kills"] * 2 >= len(run):
        worst = killers[0]
        links.append({"day": day(worst["last_kill"]), "tick": worst["last_kill"],
                      "kind": "toll", "text": worst["name"] or worst["race"],
                      "count": worst["kills"]})
        if worst["died"] is not None and worst["died"] <= until:
            links.append({"day": day(worst["died"]), "tick": worst["died"],
                          "kind": "slain", "text": worst["name"] or worst["race"],
                          "by": worst["slain_by"], "count": 1})
    links.append({"day": day(last), "tick": last, "kind": "last",
                  "text": run[-1]["name"], "count": 1})

    # Grief comes in dozens, so it is one line for each kind of it.
    after = min(until, last + ECHO_DAYS * TICKS_PER_DAY)
    for kind, types in (("tantrums", TANTRUMS), ("breaking", BREAKING)):
        found = [(tick, payload) for tick, event, payload in griefs
                 if event in types and last < tick <= after]
        if found:
            links.append({"day": day(found[0][0]), "tick": found[0][0], "kind": kind,
                          "text": text(found[0][1].get("text")), "count": len(found)})
    for tick, _kind, payload in notes:
        if first - HERALD_DAYS * TICKS_PER_DAY <= tick <= after and tick >= since:
            links.append({"day": day(tick), "tick": tick, "kind": "note",
                          "text": text(payload.get("text")), "count": 1})
    order = {"first": 1, "toll": 2, "last": 3, "slain": 4}
    links.sort(key=lambda link: (link["tick"], order.get(link["kind"], 0)))
    return links


def build_chronicle(events):
    """The fort's life in seasons, or None for a log with no events in it.

    Returns a dict of plain, JSON-ready values:
        race, plural    what the fort is made of ("dwarf", "dwarves" or None)
        mixed           whether any of the dead counted here were another race
        first_year      the year `q` 0 begins; every `q` counts seasons from it
        seasons         [{q, year, season, population, read, lost}], one for
                        each season between the first event and the last.
                        `read` is False when nobody counted heads that season
                        and `population` is the last count carried over; it is
                        None when there is none recent enough to carry
        lost            how many of the fort's own died in all
        crises          [{number, start, end, q, last_q, days, lost, before,
                        after, killers, races, causes, broken, chain, worst_q}]
    """
    if events is None or getattr(events, "empty", True):
        return None
    losses = build_losses(events)
    race, plurals, deaths = losses["race"], losses["plurals"], losses["deaths"]
    ticks = events["year"] * TICKS_PER_YEAR + events["tick"]
    began, ended = int(ticks.min()), int(ticks.max())
    first_year = began // TICKS_PER_YEAR

    def quarter(tick):
        return int((tick - first_year * TICKS_PER_YEAR) // TICKS_PER_QUARTER)

    readings = _population(events)
    lost = collections.Counter(quarter(death["tick"]) for death in deaths)
    latest = {quarter(tick): count for tick, count in readings}
    seasons = []
    for q in range(quarter(began), quarter(ended) + 1):
        ends_at = first_year * TICKS_PER_YEAR + (q + 1) * TICKS_PER_QUARTER - 1
        seasons.append({
            "q": q, "year": first_year + q // 4, "season": SEASONS[q % 4],
            "population": latest.get(q, _reading(readings, ends_at)),
            "read": q in latest, "lost": lost[q]})

    heralds = payloads(events, *HERALDS)
    griefs = payloads(events, *TANTRUMS, *BREAKING)
    notes = payloads(events, "player_note")
    runs, crises = _runs(deaths), []
    for index, run in enumerate(runs):
        start, end = run[0]["tick"], run[-1]["tick"]
        since = runs[index - 1][-1]["tick"] + 1 if index else began
        until = runs[index + 1][0]["tick"] - 1 if index + 1 < len(runs) else ended
        killers = killers_of(run, losses["names"], losses["ends"])
        # Named in a stress report within the year before they died.
        fallen = {_plain(death["name"]): death["tick"] for death in run}
        broken = {who for tick, kind, payload in griefs if kind in BREAKING
                  for who in [text(payload.get("text")).split(",")[0]]
                  if who in fallen and 0 <= fallen[who] - tick <= TICKS_PER_YEAR}
        by_season = collections.Counter(quarter(death["tick"]) for death in run)
        crises.append({
            "number": index + 1, "start": start, "end": end,
            "q": quarter(start), "last_q": quarter(end),
            "worst_q": min(by_season, key=lambda q: (-by_season[q], q)),
            "days": (end - start) // TICKS_PER_DAY + 1, "lost": len(run),
            "before": _reading(readings, start, before=True),
            "after": _survivors(readings, end, until),
            "killers": killers,
            "races": collections.Counter(
                d["killer_race"] or None for d in run).most_common(),
            "causes": collections.Counter(
                d["cause"] or "unknown" for d in run).most_common(),
            "broken": len(broken),
            "chain": _chain(run, killers, heralds, griefs, notes, since, until)})
    return {
        "race": race, "plural": plurals.get(race), "plurals": plurals,
        "mixed": losses["mixed"],
        "first_year": first_year, "seasons": seasons,
        "lost": len(deaths), "crises": crises}
