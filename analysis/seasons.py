"""What each season of a fort's life held, and the lives that run through it.

Facts only, as plain values; the words are `bard/notes.py`'s. Two shapes come
out of here. A SEASON gathers its dead, its beasts, its moods and its griefs. A
LIFE is one dwarf's beats in order, across every season the log saw them in.

DF's announcements name people in prose and carry no unit id, so a life is
joined on the name without nickname or profession. Two of the fort's own with
the same such name get no life at all: half of each would be worse.

Order is all this claims. Nothing here says one thing caused another.
"""

import collections
import re

from .beasts import build_bestiary, own_name
from .chronicle import build_chronicle, plain
from .fort_views import records_of
from .ingest import TICKS_PER_YEAR, classify_arrival
from .kin import READS, build_kin
from .kin import of as kin_of
from .losses import build_losses, name_of, payloads, text
from .schema import _present

TICKS_PER_DAY = 1200
TICKS_PER_QUARTER = TICKS_PER_YEAR // 4
SEASONS = ("spring", "summer", "autumn", "winter")

# A life worth telling: this many beats, in more than one season.
LIFE_BEATS = 3
LIVES_PER_SEASON = 2
# How long before a death a dwarf's last words can have been said.
LAST_WORDS_TICKS = 3 * TICKS_PER_DAY

# "Oddom Tangathzuglar, Planter" and what follows it. DF quotes a nickname
# inside the name and never puts a comma there.
_WHO = r"(?P<who>[^,]+), (?P<role>.+?)"
_GHOST = r"(?P<ghost>[^,]+), Ghostly (?P<was>.+?)"
# How a mind goes, in DF's own words: "stark raving mad" and the rest are in its
# program file, and either event type can carry any of them.
_BROKE = (("broke", re.compile(
    _WHO + r" (?:has gone|is stricken by) (?P<how>berserk|stark raving mad|melancholy)!")),)
# A first name, a nickname in quotes when there is one, and a last name.
_NAME = r"\S+ (?:[\"`'].+?[\"`'] )?\S+"
_SAID = {
    "citizen_lost_to_stress": _BROKE,
    "tantrum": _BROKE,
    "marriage": (("married", re.compile(
        rf"The (?P<role>.+?) (?P<who>{_NAME}) and the (?P<other_role>.+?) "
        rf"(?P<other>{_NAME}) have married")),),
    "stressed_citizen": (
        ("depression", re.compile(_WHO + r" has slipped into depression")),
        ("oblivious", re.compile(_WHO + r" is stumbling around obliviously"))),
    "citizen_tantrum": (("tantrum", re.compile(_WHO + r" is throwing a tantrum")),),
    "possessed_tantrum": (("possessed", re.compile(
        _WHO + r" is throwing a tantrum, possessed by " + _GHOST + "!")),),
    "strange_mood": (("mood", re.compile(
        _WHO + r" (?P<how>is taken by an? \w+ mood|has been possessed"
               r"|withdraws from society|begins to stalk and brood)")),),
    "made_artifact": (("made", re.compile(
        _WHO + r" has created (?P<item>.+), an? (?P<what>[^,]+?)!"
               r"(?:\s+(?P<gift>(?:He|She|It|They) .+?)\.?)?$")),),
    "named_artifact": (("named", re.compile(
        _WHO + r" has bestowed the name (?P<item>.+) upon an? (?P<what>.+?)!")),),
    "item_attachment": (("attached", re.compile(
        _WHO + r" has grown attached to an? (?P<what>.+?)!")),),
    "building_destroyed_or_toppled": (("wrecked", re.compile(
        r"(?P<what>.+?) (?P<verb>destroyed|toppled) by " + _WHO + r"\.")),),
    "ghost_attack": (
        ("howled", re.compile(_GHOST + r" can be heard howling")),
        ("followed", re.compile(_GHOST + r" is following " + _WHO + "!")),
        ("battered", re.compile(_GHOST + r" batters " + _WHO + "!"))),
    "building_toppled_by_ghost": (("haunted", re.compile(
        r"(?P<what>.+?) toppled by " + _GHOST + r"\.")),),
    "citizen_death": (
        ("rested", re.compile(_GHOST + r" has been put to rest")),
        ("found", re.compile(_WHO + r" has been found dead(?:, (?P<how>\w+))?"))),
    "election_results": (("office", re.compile(
        _WHO + r" has been (?P<how>(?:re-)?elected)")),),
}
# Beats a ghost performs; the rest are the living's.
GHOSTLY = ("possessed", "howled", "followed", "battered", "haunted", "rested")

# Lines DF gives everybody in a fight, which say nothing about who spoke.
_ANYBODY = re.compile(r"I must withdraw|I have improved")
# Worth more as a last line than what a dwarf thinks of the food.
_GRAVE = re.compile(r"injured|hope|end so quickly|life is|fragile|death|"
                    r"easily broken|wounds|panicking|press on", re.I)
_FREED = re.compile(r"I was released from confinement")


def quarter(tick):
    return int(tick // TICKS_PER_QUARTER)


def read_beats(events):
    """Every announcement above, read: {tick, kind, who, role, ...}."""
    found = []
    for tick, kind, payload in payloads(events, *_SAID):
        for beat, pattern in _SAID[kind]:
            said = pattern.match(text(payload.get("text")))
            if not said:
                continue
            fields = {k: v for k, v in said.groupdict().items() if v}
            for key in ("who", "ghost", "other"):
                if key in fields:
                    fields[key] = plain(fields[key])
            found.append({"tick": tick, "kind": beat, "unit_id": None, **fields})
            break
    return found


def _speech(events):
    """[(tick, plain name or None, label, words)] of everything said in a fight."""
    said = []
    for tick, _kind, payload in payloads(events, "conflict_conversation"):
        label, colon, words = text(payload.get("text")).partition(": ")
        if colon:
            named = "," in label
            said.append((tick, plain(label) if named else None, label,
                         " ".join(words.split())))
    return said


def _last_words(speech, name, died):
    """What they said nearest their death that was worth saying, or None."""
    theirs = [(bool(_GRAVE.search(words)), tick, words)
              for tick, who, _label, words in speech
              if who == name and died - LAST_WORDS_TICKS <= tick <= died
              and not _ANYBODY.search(words)]
    return max(theirs)[2] if theirs else None


def _role(name):
    """"planter" out of DF's full name, or None."""
    if not own_name(name):
        return None
    return name.rsplit(", ", 1)[1].removeprefix("Ghostly ")


def _before_the_log(events):
    """{unit id: the year it really died}, for deaths reported a year or more
    late. DFHack reports a body when it leaves the map, so somebody dead since
    112 can be logged as dying in 114."""
    return {payload.get("unit_id"): int(payload["death_year"])
            for tick, _kind, payload in payloads(events, "unit_death")
            if _present(payload.get("death_year"))
            and 0 < int(payload["death_year"]) < tick // TICKS_PER_YEAR
            # Dead in the last days of winter and reported in spring is not late.
            and tick % TICKS_PER_YEAR > 28 * TICKS_PER_DAY}


def _one_of_each(deaths, speech, kills, found, kin):
    """The fort's dead, each with what they did and said before it."""
    rows = []
    for death in deaths:
        name = plain(death["name"])
        slain = [kill for kill in kills.get(death["unit_id"], ())
                 if quarter(kill["tick"]) == quarter(death["tick"])
                 and kill["tick"] <= death["tick"]]
        figure = kin["dead"].get((death["unit_id"], death["name"]))
        rows.append({
            "tick": death["tick"], "who": name, "role": _role(death["name"]),
            "unit_id": death["unit_id"], "cause": death["cause"],
            "killer_id": death["killer_id"], "killer_race": death["killer_race"],
            "slayer": death["slayer"], "weapon": death["weapon"],
            "hf": figure, "kin": kin_of(kin, figure, death["tick"]),
            "found": found.get(name) if not death["cause"]
                     or death["cause"] == "unknown" else None,
            "killed": collections.Counter(k["race"] for k in slain).most_common(),
            "first_kill": min((k["tick"] for k in slain), default=None),
            "broke": None,
            "words": _last_words(speech, name, death["tick"])})
    return rows


def _moods(beats, artifacts):
    """One row per mood: {who, role, how, began, made, item, english, what,
    gift}. `made` is None when nothing it led to was ever logged."""
    moods, open_ = [], {}
    for beat in beats:
        if beat["kind"] == "mood":
            mood = {"who": beat["who"], "role": beat["role"], "how": beat["how"],
                    "began": beat["tick"], "made": None}
            open_[beat["who"]] = mood
            moods.append(mood)
        elif beat["kind"] == "made":
            mood = open_.pop(beat["who"], None)
            if mood is None:
                mood = {"who": beat["who"], "role": beat["role"], "how": None,
                        "began": None}
                moods.append(mood)
            mood.update(made=beat["tick"], item=beat["item"], what=beat["what"],
                        gift=beat.get("gift"), english=artifacts.get(beat["item"]))
    return moods


def _english_names(events):
    """{an artifact's own name: what it means}, from "Rath, Fist (Mug)"."""
    names = {}
    for _tick, _kind, payload in payloads(events, "artifact_creation"):
        said = re.match(r"(.+?), (.+) \([^)]*\)$", text(payload.get("description")))
        if said:
            names[said.group(1)] = said.group(2)
    return names


def _lives(beats, deaths, moods, kills_of, shared):
    """{name: [beat, ...]} for everybody with a story, oldest beat first."""
    lives = collections.defaultdict(list)
    roles = {}
    for beat in beats:
        if beat["kind"] in ("mood", "made", "office", "found"):
            continue  # told by the mood, the office's own line, or the death
        if "who" in beat and beat["kind"] not in ("followed", "battered"):
            lives[beat["who"]].append(beat)
            roles.setdefault(beat["who"], beat["role"])
        if "other" in beat:
            lives[beat["other"]].append({**beat, "who": beat["other"],
                                         "other": beat["who"]})
            roles.setdefault(beat["other"], beat["other_role"])
        if "ghost" in beat:
            lives[beat["ghost"]].append({**beat, "as_ghost": True})
            roles.setdefault(beat["ghost"], beat["was"])
    for mood in moods:
        began = mood["began"]
        if began is not None:
            lives[mood["who"]].append({"tick": began, "kind": "mood",
                                       "how": mood["how"]})
        if mood["made"] is not None:
            lives[mood["who"]].append({**mood, "tick": mood["made"], "kind": "made"})
        roles.setdefault(mood["who"], mood["role"])
    for death in deaths:
        lives[death["who"]].append({**death, "kind": "died"})
        roles[death["who"]] = death["role"] or roles.get(death["who"])
    for who, slain in kills_of.items():
        if who in lives:
            lives[who] += slain

    told = {}
    for who, all_beats in lives.items():
        if who in shared:
            continue
        # A ghost is only somebody's when the log saw them die, or never did.
        all_beats.sort(key=lambda beat: beat["tick"])
        if (len({beat["kind"] for beat in all_beats}) >= LIFE_BEATS
                and len({quarter(beat["tick"]) for beat in all_beats}) > 1):
            told[who] = {"who": who, "role": roles.get(who), "beats": all_beats}
    return told


# Which moment of a life it is told at: the one that mattered most.
_TURNING = ("died", "made", "possessed", "rested", "broke", "tantrum", "mood")


def _homes(lives):
    """{quarter: [life]} twice: each life once, at its turning point, a few to
    a season, the fullest choosing first; and those left without room, at the
    turning point they missed."""
    homes, crowded = collections.defaultdict(list), collections.defaultdict(list)

    def weight(life):
        kinds = {beat["kind"] for beat in life["beats"]}
        return (-("died" in kinds), -any(b.get("as_ghost") for b in life["beats"]),
                -len(kinds), life["beats"][0]["tick"], life["who"])

    for life in sorted(lives.values(), key=weight):
        first = None
        for kind in _TURNING:
            at = next((quarter(beat["tick"]) for beat in life["beats"]
                       if beat["kind"] == kind), None)
            if at is not None and len(homes[at]) < LIVES_PER_SEASON:
                homes[at].append(life)
                break
            first = at if first is None else first
        else:
            crowded[first if first is not None
                    else quarter(life["beats"][0]["tick"])].append(life)
    return homes, crowded


def _founding(events):
    """(tick, how many) when the log begins with the fort itself, else None.

    A scan on the log's first day that found nothing built but the wagon. A fort
    the logger joined later has more standing than that."""
    first = min(events["year"] * TICKS_PER_YEAR + events["tick"])
    scan = next(iter(payloads(events, "ground_scanned")), None)
    heads = next(iter(payloads(events, "population_change")), None)
    if not scan or not heads or max(scan[0], heads[0]) - first > TICKS_PER_DAY:
        return None
    built, n = scan[2].get("buildings"), heads[2].get("population")
    return (heads[0], int(n)) if built in (0, 1) and _present(n) else None


def season_slices(timeline, only_markers=frozenset()):
    """The timeline cut by season, oldest first: {q, season, year, start_tick,
    end_tick, events}. Every event is in exactly one. A season holding nothing
    but `only_markers` event types is left out."""
    if timeline is None or getattr(timeline, "empty", True):
        return []
    slices = []
    by_season = timeline.groupby(timeline["absolute_tick"] // TICKS_PER_QUARTER)
    for q, events in by_season:
        if set(events["event_type"]) <= set(only_markers):
            continue
        slices.append({
            "q": int(q), "season": SEASONS[int(q) % 4], "year": int(q) // 4,
            "start_tick": int(events["absolute_tick"].iloc[0]),
            "end_tick": int(events["absolute_tick"].iloc[-1]),
            "events": events.reset_index(drop=True)})
    return slices


def build_seasons(events):
    """The fort season by season, oldest first; [] for an empty log.

    {q, year, season, start, end, race, plurals, crisis, deaths, foes, freed,
     beasts, moods, beats, lives, notes, counts, drilled, learned, latest, ...}.
    `founded` is how many began the fort, in the season they did.
    `q` counts quarters from year 0. `learned` are deaths from before they were
    logged, (name, year); `latest` is the season still being played. `foes` is the fort's own kills {race: {total, best}}
    this season; `short` is {name: that name without its earned title};
    `beasts` are the creatures of renown that came, died or killed
    in it; `counts` is what is only worth a number.
    """
    chronicle = build_chronicle(events)
    if chronicle is None:
        return []
    losses, bestiary = build_losses(events), build_bestiary(events)
    names, beats, speech = losses["names"], read_beats(events), _speech(events)
    moods = _moods(beats, _english_names(events))
    # Announced deaths know how a body was found where the unit's does not.
    found = {beat["who"]: beat.get("how") for beat in beats if beat["kind"] == "found"}

    kills = collections.defaultdict(list)     # unit id -> [{tick, race, unit_id, name}]
    animals = collections.Counter()
    for tick, _kind, payload in payloads(events, "unit_death"):
        if payload.get("is_animal") and payload.get("civ_id") != -1:
            animals[quarter(tick)] += 1
        killer = payload.get("killer_unit_id")
        if _present(killer) and int(killer) >= 0:
            kills[int(killer)].append({
                "tick": tick, "race": text(payload.get("race_name")) or "creature",
                "killer_race": text(payload.get("killer_race_name")),
                "unit_id": payload.get("unit_id"), "name": text(payload.get("name")),
                "wild": payload.get("is_animal") is True and payload.get("civ_id") == -1})

    late = _before_the_log(events)
    kin = build_kin(records_of(events, *READS))
    deaths = _one_of_each([d for d in losses["deaths"] if d["unit_id"] not in late],
                          speech, kills, found, kin)
    learned = collections.defaultdict(list)
    for death in losses["deaths"]:
        if death["unit_id"] in late:
            learned[quarter(death["tick"])].append(
                (plain(death["name"]), late[death["unit_id"]]))
    for death in losses["earlier"]:
        learned[quarter(death["tick"])].append((plain(death["name"]), death["year"]))
    great = {beast["unit_id"]: beast for beast in bestiary["beasts"]
             if beast["unit_id"] is not None}
    race = losses["race"]

    own_ids = collections.defaultdict(set)
    migrants, first_seen = collections.Counter(), set()
    for tick, kind, payload in payloads(events, "unit_arrival", "unit_death"):
        unit = payload.get("unit_id")
        if text(payload.get("race_name")) == race and own_name(payload.get("name")):
            own_ids[plain(payload["name"])].add(unit)
        if kind == "unit_arrival" and unit not in first_seen:
            first_seen.add(unit)
            if (payload.get("is_citizen") is True and classify_arrival(
                    {**payload, "year": tick // TICKS_PER_YEAR}) == "migrant"):
                migrants[quarter(tick)] += 1
    shared = {name for name, units in own_ids.items() if len(units) > 1}

    # The last thing said of a mind before its death, when the name is one dwarf's.
    for death in deaths:
        if death["who"] not in shared:
            death["broke"] = next((
                {"tick": beat["tick"], "how": beat["how"]} for beat in reversed(beats)
                if beat["kind"] == "broke" and beat["who"] == death["who"]
                and beat["tick"] <= death["tick"]), None)

    # What the fort's own killed, a beat for each season they did.
    kills_of = {}
    foes = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for unit, slain in kills.items():
        mine = [k for k in slain if k["killer_race"] == race and k["race"] != race]
        by_season = collections.defaultdict(collections.Counter)
        for kill in mine:
            by_season[quarter(kill["tick"])][kill["race"]] += 1
            foes[quarter(kill["tick"])][kill["race"]][unit] += 1
        if own_name(names.get(unit)):
            kills_of[plain(names[unit])] = [
                {"kind": "killed", "slain": tally.most_common(),
                 "tick": max(k["tick"] for k in mine if quarter(k["tick"]) == q)}
                for q, tally in by_season.items()]
    lives = _lives(beats, deaths, moods, kills_of, shared)
    # A life is joined on its name, so its kin only when one figure has it.
    figures = collections.defaultdict(set)
    for who, name in kin["names"].items():
        figures[plain(name)].add(who)
    for who, life in lives.items():
        life["hf"] = next(iter(figures[who])) if len(figures[who]) == 1 else None
        life["kin"] = kin_of(kin, life["hf"])
    homes, crowded = _homes(lives)
    died_at = {death["who"]: death["tick"] for death in deaths}

    counts = collections.defaultdict(collections.Counter)
    made_well = collections.defaultdict(collections.Counter)
    ores = collections.defaultdict(list)
    drilled = set()
    for tick, kind, payload in payloads(
            events, "masterpiece_crafted", "caravan_arrival", "new_mandate",
            "mandate_ends", "cave_collapse", "birth_animal", "report_attribution",
            "struck_economic_mineral", "agreement_satisfied"):
        q, said = quarter(tick), text(payload.get("text"))
        if kind == "report_attribution":
            if payload.get("category") == "Sparring":
                drilled.add(q)
        elif kind == "masterpiece_crafted":
            made_well[q][plain(said.split(" has created")[0])] += 1
        elif kind == "struck_economic_mineral":
            ores[q].append(said.removeprefix("You have struck ").rstrip("!"))
        else:
            counts[q][kind] += 1
    founded, short = _founding(events), _untitled(names)
    notes = collections.defaultdict(list)
    for tick, _kind, payload in payloads(events, "player_note"):
        notes[quarter(tick)].append(text(payload.get("text")))
    undone = set()
    if "branch" in events:
        lost = events[events["branch"] == "abandoned"]
        undone = set((lost["absolute_tick"] // TICKS_PER_QUARTER).astype(int))

    seasons = []
    for row in chronicle["seasons"]:
        q = chronicle["first_year"] * 4 + row["q"]
        in_it = [d for d in deaths if quarter(d["tick"]) == q]
        crisis = next((c for c in chronicle["crises"]
                       if c["q"] <= row["q"] <= c["last_q"]), None)
        seasons.append({
            "q": q, "year": row["year"], "season": row["season"],
            "start": q * TICKS_PER_QUARTER, "end": (q + 1) * TICKS_PER_QUARTER - 1,
            "race": race, "plurals": {**losses["plurals"], **bestiary["plurals"]},
            "crisis": crisis, "deaths": in_it,
            "killers": _killers(in_it, names, losses["ends"]),
            "foes": {r: {"total": sum(c.values()),
                         "best": [(names.get(u), n) for u, n in c.most_common(1)]}
                     for r, c in foes[q].items()},
            "freed": _freed(speech, in_it, race),
            "alarms": _alarms(events, in_it),
            "beasts": _beasts_of(q, great, kills, names, bestiary["beasts"]),
            "moods": [m for m in moods if q in (
                m["began"] is not None and quarter(m["began"]),
                m["made"] is not None and quarter(m["made"]))],
            "beats": [b for b in beats if quarter(b["tick"]) == q],
            "died_at": died_at, "lives": homes.get(q, []),
            "crowded_out": crowded.get(q, []), "notes": notes[q],
            "masters": made_well[q].most_common(), "ores": ores[q],
            "founded": founded[1] if founded and quarter(founded[0]) == q else None,
            "migrants": migrants[q], "animals": animals[q],
            "counts": dict(counts[q]), "drilled": q in drilled,
            "learned": learned[q], "undone": q in undone, "short": short,
            "latest": row is chronicle["seasons"][-1]})
    return seasons


def _killers(deaths, names, ends):
    """[{unit_id, name, race, kills, died, by}], worst first, for one season."""
    tally = collections.Counter((d["killer_id"], d["killer_race"])
                                for d in deaths if d["killer_id"] is not None)
    last = deaths[-1]["tick"] if deaths else 0
    rows = []
    for (unit, race), n in tally.most_common():
        end = next((e for e in ends.get(unit, ())
                    if e["race"] == race and e["tick"] >= last - 28 * TICKS_PER_DAY),
                   None)
        rows.append({"unit_id": unit, "race": race, "kills": n,
                     "name": name_of(unit, race, [
                         d for d in deaths if d["killer_id"] == unit], names, end),
                     "died": end and end["tick"], "by": end["by"] if end else ""})
    return rows


def _freed(speech, deaths, race):
    """Who said, within a day of a killing, that they had been let out."""
    said = []
    for tick, _who, label, words in speech:
        if (_FREED.search(words) and race not in label.lower()
                and any(abs(tick - d["tick"]) <= TICKS_PER_DAY for d in deaths)
                and label not in said):
            said.append(label)
    return said


def _alarms(events, deaths):
    """The game's own words when attackers were seen, just before the dead."""
    said = []
    for tick, _kind, payload in payloads(events, "ambush", "invasion",
                                         "beast_ambush", "undead_attack"):
        words = " ".join(text(payload.get("text")).split())
        if deaths and words and words not in said and (
                deaths[0]["tick"] - 30 * TICKS_PER_DAY <= tick <= deaths[-1]["tick"]):
            said.append(words)
    return said


def _untitled(names):
    """{a name as announcements write it: the same without its earned title}.

    A dwarf of renown is "Rakust Sitalthob Urthazdudgoth Emäth", which DF puts
    in English as "Westgirders the Brazen Bog of Bands": a surname, then a title.
    One that two would then share is left whole.
    """
    short, uses = {}, collections.Counter()
    for name in names.values():
        if not own_name(name):
            continue
        full = plain(name)
        nick, rest = re.match(r"(`[^']+'\s+)?(.*)", full).groups()
        words = rest.split()
        kept = full
        if re.search(r'"[^"]* the [^"]*"', name) and len(words) > (1 if nick else 2):
            # A nickname stands in for the first name, or for the whole of it.
            kept = (nick.strip() if nick and " " in nick.strip() else
                    nick + words[0] if nick else " ".join(words[:2]))
            short[full] = kept
        uses[kept] += 1
    return {full: kept for full, kept in short.items() if uses[kept] == 1}


def _beasts_of(q, great, kills, names, beasts):
    """The creatures of renown with something to tell in this season."""
    rows = []
    for beast in beasts:
        wild = {k["race"] for k in kills.get(beast["unit_id"], ()) if k["wild"]}

        def then(when):
            return when is not None and (
                when["year"] * 4 + SEASONS.index(when["season"]) == q)
        slain = collections.Counter(
            k["race"] for k in kills.get(beast["unit_id"], ())
            if quarter(k["tick"]) == q and k["unit_id"] not in great)
        rivals = [names.get(k["unit_id"]) or k["name"]
                  for k in kills.get(beast["unit_id"], ())
                  if quarter(k["tick"]) == q and k["unit_id"] in great]
        if then(beast["came"]) or then(beast["died"]) or slain or rivals:
            rows.append({**beast, "came_now": then(beast["came"]),
                         "died_now": then(beast["died"]),
                         "slain": slain.most_common(), "wild": wild,
                         "rivals": rivals})
    return rows
