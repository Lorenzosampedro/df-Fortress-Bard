"""Who has killed the fort's own, and what became of them.

Every one of the fort's dead is on exactly one of the `races` rows, the ones
with no recorded killer included: leaving those out would make the rest look
like the whole story. `killers` then singles out the individuals worth a line.

A killer with no death in the log is NOT alive. It was not seen to die, and
`died` is None. Nothing here may be read as more than that.

Presentation-agnostic, like the rest of `analysis/`: the words are the Bard's.
"""

import collections

from .beasts import own_name
from .ingest import TICKS_PER_YEAR
from .losses import build_losses, killers_of

# An unnamed killer is worth a line of its own once it has killed this many.
REPEAT_KILLS = 3


def _row(key, fallen, quarter, **known):
    """What every row has, whether it stands for one killer or a whole race."""
    seasons = collections.Counter(quarter(death["tick"]) for death in fallen)
    busiest = min(seasons, key=lambda q: (-seasons[q], q))
    then = [death["tick"] for death in fallen if quarter(death["tick"]) == busiest]
    return {"key": key, "race": None, "name": None, "unit_id": None,
            "died": None, "slain_by": "", "killers": 0, "dead": 0,
            "kills": len(fallen), "last_kill": fallen[-1]["tick"],
            "seasons": dict(sorted(seasons.items())), "worst_q": busiest,
            "worst": (then[0], then[-1]),
            "fallen": [{"name": death["name"], "tick": death["tick"],
                        "q": quarter(death["tick"]), "cause": death["cause"],
                        "killer": death["killer"]} for death in fallen],
            **known}


def build_nemesis(events):
    """The fort's killers, or None when none of its own has died.

    Returns a dict of plain values:
        race, plurals, mixed   as `losses.build_losses` gives them
        lost        how many of the fort's own died
        first_year  the year `q` 0 begins, the same one the Chronicle uses
        races       a row for each race that killed any, deadliest first, and
                    last the deaths with no killer recorded (`race` None)
        killers     a row for each individual with a name of its own, or
                    REPEAT_KILLS or more kills
        others      how many more individuals killed, and are in no row

    A row is {key, race, name, unit_id, kills, last_kill, died, slain_by,
    killers, dead, seasons, worst_q, worst, fallen}. `killers` and `dead` count
    the individuals of a race and how many of them were seen to die; `seasons`
    is season -> kills; `worst` the first and last tick of its worst season.
    """
    if events is None or getattr(events, "empty", True):
        return None
    losses = build_losses(events)
    deaths = losses["deaths"]
    if not deaths:
        return None
    first_year = int((events["year"] * TICKS_PER_YEAR + events["tick"]).min()) // TICKS_PER_YEAR

    def quarter(tick):
        return (tick - first_year * TICKS_PER_YEAR) * 4 // TICKS_PER_YEAR

    found = killers_of(deaths, losses["names"], losses["ends"])
    called = {id(death): row["name"] for row in found for death in row["fallen"]}
    deaths = [{**death, "killer": called.get(id(death))} for death in deaths]

    by_race = collections.defaultdict(list)
    for death in deaths:
        # An id with no race still names somebody, so it is not "no killer".
        known = death["killer_race"] or ("unknown" if death["killer_id"] is not None else None)
        by_race[known].append(death)
    races = []
    for race, fallen in by_race.items():
        hands = [row for row in found if race and (row["race"] or "unknown") == race]
        races.append(_row(f"race {race}" if race else "none", fallen, quarter, race=race,
                          killers=len(hands),
                          dead=sum(row["died"] is not None for row in hands)))
    races.sort(key=lambda row: (row["race"] is None, -row["kills"], row["race"] or ""))

    listed = [row for row in found
              if own_name(row["name"]) or row["kills"] >= REPEAT_KILLS]
    killers = [
        _row(f"unit {row['unit_id']} {row['race']}",
             [{**death, "killer": row["name"]} for death in row["fallen"]], quarter,
             **{key: row[key] for key in ("race", "name", "unit_id", "died", "slain_by")})
        for row in listed]
    return {"race": losses["race"], "plural": losses["plurals"].get(losses["race"]),
            "plurals": losses["plurals"], "mixed": losses["mixed"],
            "lost": len(deaths), "first_year": first_year, "races": races,
            "killers": killers, "others": len(found) - len(listed)}
