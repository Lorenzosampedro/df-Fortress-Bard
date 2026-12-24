"""The liner notes: what a season was about, in sentences.

A season has one LEAD, the thing it will be remembered for; then the LIVES
whose turning point it holds, each told across every season the log saw them
in; then one paragraph for the rest. What happened comes from
`analysis.seasons`; nothing here works it out.

It says in what order things happened and never why. When the log does not
know, it says that rather than a guess. The full log (`curate.py`) keeps every
event these pages leave out.
"""

import re
import textwrap

from analysis.beasts import own_name
from analysis.chronicle import plain
from analysis.seasons import SEASONS, TICKS_PER_DAY, quarter
from bard import phrasing
from bard.bestiary import short_name, species
from bard.curate import CAUSE_PHRASES, UNREMEMBERED_MARKER

WIDTH = 72
# Past this many a list of the dead is a register, and the Cemetery has one.
MOST_NAMED = 6
# Sentences on the rest of the season. Past it the least of them go first.
MOST_ASIDES = 6
# This few of them are one paragraph; more are grouped by what they are about.
FEW_ASIDES = 3
# Animals dead in a season, or killed by one beast, before that is news.
MANY = 10
# Sentences on who the dead were to each other, and names in any of them.
MOST_TIES = 3
MOST_KIN = 3
# Dwarves, or ghosts, whose doings one sentence can hold.
MOST_LISTED = 5
# More dead than this in a season is a killing, told as one story.
FEW_DEAD = 2
# A killing this quick reads as one fight.
ONE_FIGHT_DAYS = 2

_NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven",
            "eight", "nine", "ten")


def number(n):
    return _NUMBERS[n] if n < len(_NUMBERS) else f"{n:,}"


# Posts one dwarf holds at a time, so "the broker" and not "a broker".
_ONLY_ONE = re.compile(r"chief medical|militia commander|broker|bookkeeper|manager"
                       r"|mayor|sheriff|expedition leader|captain of the guard"
                       r"|hammerer|baron|count|duke|king|queen|champion")


def _a(noun):
    return f"{phrasing.article(noun)} {noun}"


def _cap(words):
    return words[:1].upper() + words[1:]


def _proper(name):
    """A dwarf's name with every part raised; DF raises only plain A to Z, so
    it writes "Nomal åblelokun"."""
    return " ".join(_cap(part) for part in name.split(" "))


def post(name):
    """"planter", or "duke of Dangledmines", out of DF's full name."""
    if not own_name(name):
        return ""
    role, of, place = name.rsplit(", ", 1)[1].removeprefix("Ghostly ").partition(" of ")
    return role.lower() + of + place


def dated(q):
    return f"{SEASONS[q % 4]} {q // 4}"


def _plural(season, race, n=2):
    return race if n == 1 else (season["plurals"].get(race)
                                or phrasing.pluralize(race))


def _some(season, race, n):
    """"an olm man", "four olm men"."""
    return _a(race) if n == 1 else f"{number(n)} {_plural(season, race)}"


def _tally(season, pairs):
    return phrasing.join([_some(season, race, n) for race, n in pairs])


def _person(name, role):
    """"Domas Athelmuzish, a peasant," -- the comma closes the aside."""
    if not role:
        return name
    role = role.lower()
    return f"{name}, {'the ' + role if _ONLY_ONE.search(role) else _a(role)},"


def called(name):
    """"Kulur the Ashen Heart", for a creature DF named "The Ashen Heart"."""
    return short_name(name).replace(" The ", " the ")


def _series(clauses):
    """Whole clauses in a row, with a comma before the last when one of them has
    an "and" of its own."""
    if len(clauses) > 1 and any(" and " in clause for clause in clauses):
        return f"{', '.join(clauses[:-1])}, and {clauses[-1]}"
    return phrasing.join(clauses)


def _individual(name):
    """A creature by DF's name for it: "Dolek, a giantess," or "an olm man"."""
    if own_name(name):
        kind = name.rsplit(", ", 1)[1].lower()
        return f"{called(name)}, {_a(kind)},"
    return _a(name.lower())


def _closed(words):
    """An aside's closing comma goes when the sentence ends on it."""
    return words.rstrip(",") + "."


# -- the dead ----------------------------------------------------------

def _dying(death):
    """How one of them died, as a verb: "bled to death"."""
    if death["found"]:
        return f"was found dead, {death['found']}"
    return CAUSE_PHRASES.get(death["cause"])


def _by_hand(season, death):
    """Who killed them, after a verb, or ""."""
    if not death["killer_race"]:
        return ""
    known = next((k for k in season["killers"]
                  if k["unit_id"] == death["killer_id"] and own_name(k["name"])), None)
    return ("by " + (f"the {death['killer_race']} {called(known['name'])}" if known
                     else _a(death["killer_race"])))


def _death(season, death):
    """"was struck down by an olm man"; never a cause the log did not give."""
    how, by = _dying(death), _by_hand(season, death)
    if not how:
        by += f" with {_weapon(death)}" if by and _weapon(death) else ""
        return f"was killed {by}" if by else "died, and the log does not say how"
    if not by:
        return how
    if _weapon(death):
        by += f" with {_weapon(death)}"
    return f"{how} {by}" if how.startswith("was ") else f"{how}, killed {by}"


def _killing(season):
    """The lead of a season that lost several of the fort's own."""
    dead, killers = season["deaths"], season["killers"]
    said, total, armed = [], len(dead), []

    for words in season["alarms"][:1]:
        said.append(f"The call went up: “{words}”")
    if season["freed"]:
        said.append("“I was released from confinement,” said "
                    + _closed(phrasing.join([
                        _individual(label) for label in sorted(
                            season["freed"], key=own_name_last)])))
    top = killers[0] if killers else None
    beast = next((b for b in season["beasts"]
                  if top and b["unit_id"] == top["unit_id"]), None)
    if beast and beast["came_now"]:
        said.append(_arrival(beast))

    races = {}
    for killer in killers:
        races[killer["race"]] = races.get(killer["race"], 0) + killer["kills"]
    if races:
        race, n = max(races.items(), key=lambda pair: pair[1])
        known = top["race"] == race and own_name(top["name"])
        theirs = [d for d in dead if d["killer_id"] == top["unit_id"]
                  and d["killer_race"] == top["race"]]
        weapon = _one_weapon(theirs) if known else ""
        fort = _plural(season, season["race"])
        whole = (f"{number(n)} {_plural(season, season['race'], n)}" if n == total
                 else f"{number(n)} of the {number(total)} {fort} who died")
        if known and top["kills"] == n:
            said.append(f"{'It' if beast and beast['came_now'] else called(top['name'])}"
                        f" killed {whole}{' with ' + weapon if weapon else ''}.")
        elif weapon and len(theirs) <= MOST_KIN and not any(d["killed"] for d in theirs):
            armed = theirs
            said.append(f"The {_plural(season, race)} killed {whole}. "
                        f"{called(top['name'])} killed {number(len(theirs))} of them, "
                        f"{phrasing.join([_proper(d['who']) for d in theirs])}, "
                        f"with {weapon}.")
        else:
            line = f"The {_plural(season, race)} killed {whole}"
            if known and top["kills"] > 1:
                line += f", {called(top['name'])} {number(top['kills'])} of them"
            said.append(line + ".")
        said += _resistance(season, race, beast)

    named = [d for d in dead if not (d["killed"] and _stood(d)) and d not in armed]
    if len(named) <= MOST_NAMED:
        if named:
            said.append(_cap(phrasing.join([d["who"] for d in named]))
                        + (" died." if len(named) == total else
                           " died too." if armed else " died as well."))
    else:
        said.append(f"{_cap(_person(dead[0]['who'], dead[0]['role']))} was the "
                    f"first to die, and {_closed(_last(dead[-1]))}")

    said += _reckoning(season, top)
    return " ".join(said)


def own_name_last(label):
    """Sorts the nameless first, so an aside's comma lands at the end."""
    return own_name(label) is not None, label


def _last(death):
    return _person(death["who"], death["role"]) + " the last"


def _stood(death):
    return sum(n for _race, n in death["killed"]) > 1


def _resistance(season, race, beast):
    """What it cost whoever did it."""
    said = []
    for death in season["deaths"]:
        if death["killed"] and _stood(death):
            slain = _tally(season, death["killed"])
            how = _dying(death)
            said.append((sum(n for _r, n in death["killed"]), death["who"],
                         f"{_person(death['who'], death['role'])} killed {slain} "
                         + (f"and then {how}." if how else "before dying.")))
    said.sort(key=lambda row: -row[0])
    # In a siege everybody who fell took some with them; two are enough.
    lines = [_cap(line) for _n, _who, line in said[:2]]
    paid = season["foes"].get(race)
    if paid and paid["total"] > max(1, sum(n for n, _who, _line in said)):
        line = (f"The {_plural(season, season['race'])} killed "
                f"{_some(season, race, paid['total'])} in all")
        best, n = paid["best"][0]
        # Not of somebody just mentioned: a foe can die of a wound after the
        # dwarf who dealt it, and the two counts would seem to disagree.
        if own_name(best) and n > 1 and plain(best) not in [w for _n, w, _l in said]:
            line += f", {plain(best)} {number(n)} of them"
        lines.append(line + ".")
    return lines


def _reckoning(season, top):
    """How it ended: the killer's own end, who else fell, the heads left."""
    said, crisis = [], season["crisis"]
    # The worst of them, when it was most of the killing, and any other
    # captive that spoke: how each of those ended.
    for beast in season["beasts"]:
        worst = top and beast["unit_id"] == top["unit_id"] \
            and top["kills"] * 2 >= len(season["deaths"])
        spoke = any(own_name(label) and called(label) == called(beast["name"])
                    for label in season["freed"])
        if worst and beast["died"] and not beast["died_now"]:
            said.append(_beast_end(beast)[:-1]
                        + f" in {beast['died']['season']} {beast['died']['year']}.")
        elif beast["died_now"] and (worst or spoke):
            said.append(_beast_end(beast))
    # A named killer too slight to be one of the fort's beasts still has an end.
    if (top and own_name(top["name"]) and top["died"] is not None
            and top["kills"] * 2 >= len(season["deaths"])
            and top["unit_id"] not in [b["unit_id"] for b in season["beasts"]]):
        by = top["by"]
        by = by if not by or own_name(by) else _a(by)
        when = "" if quarter(top["died"]) == season["q"] else f" in {dated(quarter(top['died']))}"
        said.append(f"{called(top['name'])} "
                    + (f"was killed by {by}" if by else "died") + when + ".")
    if crisis and quarter(crisis["start"]) == quarter(crisis["end"]) == season["q"] \
            and crisis["before"] and crisis["after"] is not None:
        said.append(f"The fort had numbered {crisis['before']}; "
                    f"{crisis['after']} were left.")
    return said


def _went(how):
    """"went berserk", for the word DF had for it."""
    return "was stricken by melancholy" if how == "melancholy" else f"went {how}"


def _before_dying(season, death):
    """What they did first, up to the "and" that joins it to the death."""
    broke, deeds = death["broke"], []
    slain = _tally(season, death["killed"]) if death["killed"] else ""
    if not broke:
        return f" had killed {slain} and" if slain else ""
    if quarter(broke["tick"]) != season["q"]:
        went = ("had been stricken by melancholy" if broke["how"] == "melancholy"
                else f"had gone {broke['how']}")
        deeds = [f"{went} in {dated(quarter(broke['tick']))}"]
    else:
        deeds = [_went(broke["how"])]
    if slain and death["first_kill"] >= broke["tick"]:
        deeds.append(f"killed {slain}")
    elif slain:
        deeds.insert(0, f"had killed {slain}")
    return f" {', '.join(deeds)} and"


def _few_deaths(season):
    """The lead of a season with one or two of the fort's own dead."""
    said = []
    for death in season["deaths"]:
        who = _cap(_person(death["who"], death["role"]))
        said.append(f"{who}{_before_dying(season, death)} {_death(season, death)}.")
        if death["words"]:
            said.append(f"“{death['words']}”")
    return " ".join(said)


# -- who they were to each other ---------------------------------------

def _known_as(names):
    """{full name: what to call them once introduced}: the first name, unless
    two here share it or a nickname stands in its place."""
    names = {_proper(name) for name in names}
    firsts = [name.split(" ")[0] for name in names]
    return {name: name if first.startswith("`") or firsts.count(first) > 1 else first
            for name, first in ((name, name.split(" ")[0]) for name in names)}


def titled(name):
    """A relative's name, with the post when one dwarf holds it at a time."""
    who = _proper(plain(name))
    role = post(name)
    return f"{who}, the {role}" if role and _ONLY_ONE.search(role) else who


def _pairs(dead, tie):
    """[(one, other, their tie)] where both are among these dead, each once."""
    by_hf = {death["hf"]: death for death in dead if death["hf"] is not None}
    return [(death, by_hf[kin["hf"]], kin) for death in dead for kin in death["kin"]
            if kin["tie"] == tie and kin["hf"] in by_hf
            and dead.index(death) < dead.index(by_hf[kin["hf"]])]


def _same(kin):
    """What two siblings have in common, as far as the log knows."""
    return {frozenset({"MOTHER"}): "had the same mother",
            frozenset({"FATHER"}): "had the same father"}.get(
                frozenset(kin["same"]), "were siblings")


def _ties(season, lead):
    """Who the dead were to each other and to those they left, closest first.

    By first name for those the `lead` has named, in full for the rest."""
    dead, told = season["deaths"], {life["who"] for life in season["lives"]}
    gone = {death["hf"] for death in dead}
    called_ = _known_as([death["who"] for death in dead])
    short = {death["who"]: called_[_proper(death["who"])] if _proper(death["who"]) in lead
             or death["who"] in lead else _proper(death["who"]) for death in dead}

    def each(rows, words):
        return [f"{short[a['who']]} and {short[b['who']]} {words(kin)}."
                for a, b, kin in rows[:MOST_KIN]]

    def left(tie):
        # Those with a page of their own below have it said there.
        return [(death, kin) for death in dead if death["who"] not in told
                for kin in death["kin"] if kin["tie"] == tie and kin["hf"] not in gone
                and not (tie == "spouse" and kin["gone"])]

    said = [" ".join(each(_pairs(dead, "spouse"), lambda kin: "were married"))]
    widowed = left("spouse")
    if len(widowed) > MOST_KIN:
        said.append(f"{_cap(number(len(widowed)))} of the dead were married to "
                    "somebody who was not among them.")
    elif widowed:
        first, *rest = [(short[death["who"]], titled(kin["name"]))
                        for death, kin in widowed]
        line = f"{first[0]} was married to " + phrasing.join(
            [first[1]] + [f"{who} to {spouse}" for who, spouse in rest])
        if all(kin["outlived"] for _death, kin in widowed):
            line += {1: ", who outlived them", 2: ", who both outlived them"}.get(
                len(widowed), ", who all outlived them")
        said.append(line + ".")
    said.append(" ".join(
        f"{short[child['who']]} was a child of {short[parent['who']]}."
        for parent, child, _kin in (_pairs(dead, "child") + [
            (b, a, kin) for a, b, kin in _pairs(dead, "parent")])[:MOST_KIN]))
    of = {}
    for death, kin in left("parent"):
        of.setdefault(short[death["who"]], []).append(titled(kin["name"]))
    said.append(" ".join(f"{who} was a child of {phrasing.join(parents)}."
                         for who, parents in list(of.items())[:MOST_KIN]))
    said.append(" ".join(each(_pairs(dead, "sibling"), _same)))
    said.append(" ".join(each(_pairs(dead, "friend"), lambda kin: "were friends")))
    return " ".join([line for line in said if line][:MOST_TIES])


def kin_line(ties):
    """A dwarf's closest ties as one line under the name, or ""."""
    by = {}
    for kin in ties or ():
        tie = "lost" if kin["tie"] == "spouse" and kin["gone"] else kin["tie"]
        by.setdefault(tie, []).append(titled(kin["name"]))
    said = [f"{words} " + (phrasing.join(by[tie]) if len(by[tie]) <= MOST_KIN
                           else number(len(by[tie])))
            for tie, words in (("spouse", "married to"), ("lost", "widowed of"),
                               ("parent", "child of"),
                               ("child", "parent of")) if tie in by]
    if not said and "sibling" in by:
        said = ["sibling of " + phrasing.join(by["sibling"][:MOST_KIN])]
    return "; ".join(said)


def _weapon(death):
    """"a copper spear", or "" when no weapon is on record."""
    weapon = death["weapon"] or {}
    return _thing(weapon["name"]) if weapon.get("name") and weapon.get(
        "type") in ("WEAPON", "AMMO") else ""


def _one_weapon(deaths):
    """What one hand killed several with, or ""."""
    items = {(death["weapon"] or {}).get("item_id") for death in deaths}
    held = _weapon(deaths[0])
    return (f"the same {deaths[0]['weapon']['name']}"
            if len(deaths) > 1 and held and len(items) == 1 and None not in items else "")


# -- the beasts --------------------------------------------------------

def _look(beast):
    """DF's first sentence about it: "a towering humanoid composed of water"."""
    first = beast["description"].split(".")[0].strip()
    return first[:1].lower() + first[1:] if first.startswith(("A ", "An ")) else ""


def _arrival(beast):
    kind, look = species(beast), _look(beast)
    return (f"The {kind} {called(beast['name'])} came"
            + (f", {look}." if look else "."))


def _beast_end(beast):
    died = beast["died"]
    name, by = called(beast["name"]), ""
    if own_name(died["killer"]):
        by = plain(died["killer"])
        role = died["killer"].rsplit(", ", 1)[1].lower().removeprefix("ghostly ")
        if beast["race_name"] != died["killer_race"]:
            by = _person(by if died["killer_race"] == "dwarf"
                         else called(died["killer"]), role).rstrip(",")
        else:
            by = called(died["killer"])
    elif died["killer_race"]:
        by = _a(died["killer_race"])
    return f"{name} was killed by {by}." if by else f"{name} died."


def _came(season, rows):
    """Who came, those of one kind in one sentence."""
    kinds = {}
    for beast in rows:
        kinds.setdefault(species(beast), []).append(beast)
    said = []
    for kind, them in kinds.items():
        if len(them) == 1:
            said.append(_arrival(them[0]))
            continue
        each = [", ".join(filter(None, (called(b["name"]), _look(b)))) for b in them]
        said.append(f"{_cap(number(len(them)))} {_plural(season, kind)} came: "
                    f"{'; '.join(each[:-1])}; and {each[-1]}.")
    return said


def _prey(season, beast):
    """What it killed that is worth telling. Wildlife is, when there is a lot of
    it or the beast did nothing else; a pet or a visitor always is."""
    slain = [(race, n) for race, n in beast["slain"] if race != season["race"]]
    hunted = sum(n for race, n in slain if race in beast["wild"])
    idle = not (beast["came_now"] or beast["died_now"] or beast["rivals"])
    return slain if idle or hunted >= MANY else [
        (race, n) for race, n in slain if race not in beast["wild"]]


def _beasts(season):
    """Who came, then what each did to the others and to the wildlife."""
    rows = sorted(season["beasts"], key=lambda b: -len(b["rivals"]))
    came = [beast for beast in rows if beast["came_now"]]
    said, told, met = _came(season, came), set(), {beast["name"] for beast in came}
    killed = {beast["name"]: beast["rivals"] for beast in rows}
    # Rivals last, so that nobody hunts on after being killed.
    for beast in reversed(rows):
        rivals = [r for r in beast["rivals"] if r not in told]
        each_other = next((r for r in rivals if beast["name"] in killed.get(r, ())), None)
        if each_other:
            said.append(f"{called(beast['name'])} and {called(each_other)} "
                        "killed each other.")
            told.update((beast["name"], each_other))
            met.update((beast["name"], each_other))
            rivals.remove(each_other)
        told.update(rivals)
        deeds = []
        if rivals:
            names = phrasing.join([called(r) for r in rivals])
            same = all(r.lower().endswith(species(beast)) for r in rivals)
            deeds.append(names if not same else f"another, {names}," if len(rivals) == 1
                         else f"{number(len(rivals))} others, {names},")
        if _prey(season, beast):
            deeds.append(_tally(season, _prey(season, beast)))
        if not deeds:
            continue
        did = f"killed {_closed(phrasing.join(deeds))}"
        alone = _arrival(beast)
        if alone in said and not each_other:
            said[said.index(alone)] = (
                alone[:-1] + (", and " if _look(beast) else " and ") + did)
            continue
        name = called(beast["name"])
        if beast["name"] not in met:
            name = f"The {species(beast)} {name}"
            met.add(beast["name"])
        said.append(f"{name} {did}")
    return said + [_beast_end(beast) for beast in rows
                   if beast["died_now"] and beast["name"] not in told]


def _beast_title(season):
    """What to call a season led by beasts: the ones that ended in it, or came."""
    rows = sorted(season["beasts"], key=lambda b: -len(b["rivals"]))[::-1]
    ended = [b for b in rows if b["died_now"]]
    what, those = ("end", ended) if ended else (
        "coming", [b for b in rows if b["came_now"]])
    title = f"the {what} of {phrasing.join([called(b['name']) for b in those])}"
    if len(those) == 1 or len(title) <= WIDTH - len("Autumn 1000") - 3:
        return title
    kinds = {species(b) for b in those}
    return (f"the {what} of {number(len(those))} "
            + (_plural(season, kinds.pop(), len(those)) if len(kinds) == 1 else "beasts"))


# -- moods, griefs, ghosts ---------------------------------------------

_MOOD = {"has been possessed": "was possessed by a mood",
         "withdraws from society": "withdrew from society",
         "begins to stalk and brood": "began to stalk and brood"}


def took(how):
    return _MOOD.get(how) or how.replace("is taken", "was taken")


def _thing(what):
    """"a llama bone helm"; DF writes "a garnierite mechanisms"."""
    return what if what.endswith("s") and not what.endswith("ss") else _a(what)


def made(mood):
    english = f", {mood['english']}" if mood.get("english") else ""
    return f"made {mood['item']}{english}, {_thing(mood['what'])}"


def _mood(season, mood):
    """One strange mood, as far as this season has got with it."""
    who = _cap(_person(mood["who"], mood["role"]))
    here = mood["began"] is not None and quarter(mood["began"]) == season["q"]
    if mood["made"] is None:
        said = f"{who} {took(mood['how'])}."
        died = season["died_at"].get(mood["who"])
        if died is not None and died > mood["began"]:
            return said + (" The log shows nothing made, and a death in "
                           f"{dated(quarter(died))}.")
        # A mood still going on has not come to nothing yet.
        return said if season["latest"] else said + " Nothing they made is in the log."
    if quarter(mood["made"]) != season["q"]:
        return f"{who} {took(mood['how'])}."
    since = "" if here or mood["began"] is None else (
        f", in a mood since {dated(quarter(mood['began']))},")
    if here:
        return f"{who} {took(mood['how'])} and {made(mood)}."
    return f"{who.rstrip(',') if since else who}{since} {made(mood)}."


def _told_dying(season):
    """Whose madness their death already tells: the lead of a season with few."""
    return {death["who"] for death in season["deaths"]
            if death["broke"] and len(season["deaths"]) <= FEW_DEAD}


def _weddings(season):
    return [f"{beat['who']} and {beat['other']} married."
            for beat in season["beats"] if beat["kind"] == "married"]


def _griefs(season):
    """Minds lost, tantrums, possessions and what was broken, one dwarf to a
    sentence: the lead of a season with nothing worse in it."""
    said = _minds(season)
    for who, role, deeds, beats in _outbursts(season):
        if deeds:
            said.append(f"{_cap(_person(who, role))} {phrasing.join(deeds)}.")
        for beat in beats:
            if beat["kind"] == "possessed":
                said.append(f"The ghost of {beat['ghost']}{_since(season, beat)} "
                            f"possessed {who}.")
    return said


def _minds(season):
    told = _told_dying(season)
    return [f"{_cap(_person(beat['who'], beat['role']))} {_went(beat['how'])}."
            for beat in season["beats"]
            if beat["kind"] == "broke" and beat["who"] not in told]


def _outbursts(season):
    """[(who, role, what they did, their beats)], in the order they began."""
    by, rows = {}, []
    for beat in season["beats"]:
        if beat["kind"] in ("tantrum", "possessed", "wrecked"):
            by.setdefault(beat["who"], []).append(beat)
    for who, beats in by.items():
        fits = sum(beat["kind"] == "tantrum" for beat in beats)
        deeds = []
        if fits:
            deeds.append("threw a tantrum" if fits == 1
                         else f"threw {number(fits)} tantrums")
        broke = [b for b in beats if b["kind"] == "wrecked"]
        if broke:
            deeds.append(phrasing.join([
                f"{b['verb']} {_a(b['what'].lower())}" for b in broke]))
        rows.append((who, beats[0]["role"], deeds, beats))
    return rows


def _tantrums(season):
    """The same outbursts in one sentence, for a season that is about more."""
    rows = [(who, role, deeds) for who, role, deeds, _beats in _outbursts(season) if deeds]
    if not rows:
        return []
    if len(rows) > MOST_LISTED:
        return [f"{_cap(number(len(rows)))} {_plural(season, season['race'])} threw "
                "tantrums or broke things."]
    if len(rows) == 1:
        (who, role, deeds), = rows
        return [f"{_cap(_person(who, role))} {phrasing.join(deeds)}."]
    return [_cap(_series([f"{who} {phrasing.join(deeds)}" for who, _r, deeds in rows])) + "."]


def _since(season, beat):
    """", dead since summer 117," when the log saw the ghost's death."""
    died = season["died_at"].get(beat["ghost"])
    return (f", dead since {dated(quarter(died))}," if died is not None
            and quarter(died) != season["q"] and died < beat["tick"] else "")


def _ghosts(season, possessions=True):
    """What the dead did, in one sentence, and who of them was put to rest."""
    walked, rested = {}, []
    for beat in season["beats"]:
        kind, ghost = beat["kind"], beat.get("ghost")
        if kind == "rested":
            rested.append(ghost)
            continue
        did = {"howled": "howled through the fortress",
               "followed": f"followed {beat.get('who')}",
               "battered": f"battered {beat.get('who')}",
               "haunted": f"toppled {_a((beat.get('what') or '').lower())}",
               "possessed": f"possessed {beat.get('who')}" if possessions else None,
               }.get(kind)
        if did and did not in walked.setdefault(ghost, {}):
            walked[ghost][did] = beat
    walked = {ghost: deeds for ghost, deeds in walked.items() if deeds}
    rested, said = list(dict.fromkeys(rested)), []
    if len(walked) == 1:
        (ghost, deeds), = walked.items()
        first = next(iter(deeds.values()))
        since = _since(season, first) if first["kind"] == "possessed" else ""
        line = f"The ghost of {ghost}{since} {phrasing.join(list(deeds))}"
        if len(rested) == 1 and rested[0] != ghost:
            line += f", and that of {rested.pop()} was put to rest"
        said.append(line + ".")
    elif len(walked) > MOST_LISTED:
        said.append(f"{_cap(number(len(walked)))} ghosts walked.")
    elif walked:
        each = [f"{ghost} {phrasing.join(list(deeds))}" for ghost, deeds in walked.items()]
        said.append(f"{_cap(number(len(walked)))} ghosts walked: "
                    f"{', '.join(each[:-1])}, and {each[-1]}.")
    if rested:
        said.append(f"The {'ghost' if len(rested) == 1 else 'ghosts'} of "
                    f"{phrasing.join(rested)} {'was' if len(rested) == 1 else 'were'} "
                    "put to rest.")
    return said


def _sorrows(season):
    """Depression, by name while there are few of them."""
    low = list(dict.fromkeys(b["who"] for b in season["beats"]
                             if b["kind"] in ("depression", "oblivious")))
    if not low:
        return []
    who = phrasing.join(low) if len(low) <= 3 else f"{_cap(number(len(low)))} dwarves"
    if len(low) > 3 and season["race"] != "dwarf":
        who = f"{_cap(number(len(low)))} {_plural(season, season['race'])}"
    return [f"{who} {'was' if len(low) == 1 else 'were'} close to breaking."]


# -- the rest ----------------------------------------------------------

def _founding(season):
    n = season["founded"]
    return f"{_cap(number(n))} {_plural(season, season['race'], n)} founded the fort."


def _masterpieces(season):
    """"Urist and Kol made two masterpieces each and Id one."."""
    if not season["masters"]:
        return []
    if len(season["masters"]) > MOST_LISTED:
        (best, n), total = season["masters"][0], sum(n for _w, n in season["masters"])
        return [f"{_cap(number(len(season['masters'])))} "
                f"{_plural(season, season['race'])} made {number(total)} masterpieces, "
                f"{best} {number(n)} of them."]
    by = {}
    for who, n in season["masters"]:
        by.setdefault(n, []).append(who)
    said = []
    for n, them in by.items():
        what = number(n) if said else (
            "a masterpiece" if n == 1 else f"{number(n)} masterpieces")
        said.append(f"{phrasing.join(them)} {'' if said else 'made '}{what}"
                    + (" each" if len(them) > 1 else ""))
    # "made two each and Id one", but "made six, and Kol and Id one each".
    crowded = any(" and " in line for line in said[1:])
    return [_cap(_series(said) if crowded else phrasing.join(said)) + "."]


# What the rest of a season is about, in the order it is told.
_BEASTS, _NEWS, _TROUBLED = range(3)
# How much it matters: the last go first when there is too much. What is ALWAYS
# told does not count towards MOST_ASIDES.
_ALWAYS, _MUCH, _SOME, _LITTLE, _LEAST = range(5)


def _news(season):
    """[(what it is about, how much it matters, sentence)]: things named and
    made, who came, and the season's smaller news."""
    said, counts = [], season["counts"]

    def tell(matters, *lines, about=_NEWS):
        said.extend((about, matters, line) for line in lines)

    if season["founded"] and _lead_kind(season) != "founding":
        tell(_ALWAYS, _founding(season))
    named = {}
    for beat in season["beats"]:
        if beat["kind"] == "named":
            named.setdefault(beat["who"], []).append(
                f"{_a(beat['what'])} {beat['item']}")
    tell(_SOME, *(f"{who} named {phrasing.join(what)}." for who, what in named.items()))
    tell(_LITTLE, *_masterpieces(season))
    if season["migrants"]:
        tell(_MUCH, "One migrant joined." if season["migrants"] == 1 else
             f"{_cap(number(season['migrants']))} migrants joined.")
    if season["ores"]:
        tell(_LITTLE, "The miners struck "
             f"{phrasing.join(list(dict.fromkeys(season['ores'])))}.")
    for beat in season["beats"]:
        if beat["kind"] == "office":
            tell(_LEAST if beat["how"].startswith("re-") else _SOME,
                 f"{beat['who']} was {beat['how']} {beat['role'].split(' of ')[0]}.")
    if counts.get("caravan_arrival"):
        tell(_LEAST, "A caravan came.")
    if counts.get("cave_collapse"):
        tell(_SOME, "A section of the cavern collapsed."
             if counts["cave_collapse"] == 1 else
             f"The cavern collapsed in {number(counts['cave_collapse'])} places.")
    if counts.get("agreement_satisfied"):
        tell(_LITTLE, "A guildhall agreement was kept.")
    # A death of the fort's own, whenever it was learned of.
    tell(_ALWAYS, *(f"{who} was found to have died {phrasing.in_year(year)}."
                    for who, year in season["learned"]), about=_TROUBLED)
    return said


def _animals(season):
    n = season["animals"]
    return "" if not n else "an animal died" if n == 1 else f"{number(n)} animals died"


def _routine(season):
    """What every season has, for one that has nothing else."""
    said, counts = [], season["counts"]
    if counts.get("new_mandate"):
        said.append("a mandate was given" if counts["new_mandate"] == 1
                    else f"{number(counts['new_mandate'])} mandates were given")
    elif counts.get("mandate_ends"):
        said.append("a mandate ended")
    said += filter(None, [_animals(season)])
    if season["drilled"]:
        said.append("the drills went on")
    return [_cap(phrasing.join(said)) + "."] if said else []


def _also(season, rows):
    """The rest of the season as paragraphs, from [(about, matters, sentence)]."""
    counted = sorted((row for row in rows if row[1] != _ALWAYS), key=lambda row: row[1])
    kept = [row for row in rows if row[1] == _ALWAYS or row in counted[:MOST_ASIDES]]
    animals = [_cap(_animals(season)) + "."] if season["animals"] >= MANY else []
    if len(kept) <= FEW_ASIDES:
        lines = [line for _about, _matters, line in sorted(kept, key=lambda row: row[0])]
        return [" ".join(lines + animals)] if lines or animals else []
    groups = [[line for about, _matters, line in kept if about == wanted]
              for wanted in (_BEASTS, _NEWS, _TROUBLED)]
    (groups[_NEWS] or groups[_TROUBLED] or groups[_BEASTS]).extend(animals)
    return [" ".join(group) for group in groups if group]


# -- lives -------------------------------------------------------------

def _beat(season, beat, times):
    """One line of a life. `times` is how often this kind of thing happened."""
    kind = beat["kind"]
    again = f", the first of {number(times)}" if times > 1 else ""
    if beat.get("as_ghost"):
        return {
            "possessed": f"possessed {beat.get('who')}",
            "howled": "howled through the fortress",
            "followed": f"followed {beat.get('who')}",
            "battered": f"battered {beat.get('who')}",
            "haunted": f"toppled {_a(beat.get('what', '').lower())}",
            "rested": "was put to rest"}[kind]
    if kind == "died":
        return _death(season, beat)
    if kind == "mood":
        return took(beat["how"])
    if kind == "made":
        return made(beat)
    if kind == "killed":
        return f"killed {_tally(season, beat['slain'])}"
    if kind == "wrecked":
        return f"{beat['verb']} {_a(beat['what'].lower())}"
    if kind == "possessed":
        return ("threw a tantrum, possessed by the ghost of "
                + (beat["ghost"] + _since(season, beat)).rstrip(","))
    if kind == "broke":
        return _went(beat["how"])
    return {"depression": "slipped into depression",
            "married": f"married {beat.get('other')}",
            "oblivious": "stumbled around obliviously",
            "tantrum": f"threw a tantrum{again}",
            "named": f"named {_a(beat.get('what', ''))} {beat.get('item')}",
            "attached": f"grew attached to {_a(beat.get('what', ''))}"}[kind]


def _life(season, life):
    """[(when or "", line)]: each kind of thing once, where it first happened,
    save for what a ghost does, which is never the same twice."""
    times, told, lines, ghost = {}, set(), [], False
    for beat in life["beats"]:
        times[beat["kind"]] = times.get(beat["kind"], 0) + 1
    at = None
    for beat in life["beats"]:
        said = _beat(season, beat, times[beat["kind"]])
        key = said if beat.get("as_ghost") or beat["kind"] in (
            "killed", "named", "made", "mood") else beat["kind"]
        if key in told or (key == "depression" and "oblivious" in told) or (
                key == "oblivious" and "depression" in told):
            continue
        told.add(key)
        if beat.get("as_ghost") and not ghost:
            ghost = True
            said = ("came back as a ghost, and " + said if beat["kind"] != "rested"
                    else "came back as a ghost, and was put to rest")
        when = dated(quarter(beat["tick"]))
        if beat["kind"] == "died" and beat["words"]:
            lines.append((when if when != at else "", f"“{beat['words']}”"))
            at = when
        lines.append((when if when != at else "", said))
        at = when
    return lines


# -- the page ----------------------------------------------------------

def _gist(season):
    """The few words beside the season's name."""
    dead, kind = season["deaths"], _lead_kind(season)
    if kind == "killing":
        days = (dead[-1]["tick"] - dead[0]["tick"]) // TICKS_PER_DAY + 1
        n = f"{number(len(dead))} dead"
        return f"{n} in one fight" if days <= ONE_FIGHT_DAYS else (
            f"{n} in {phrasing.days(days)}" if days < 28 else n)
    if kind == "deaths":
        return f"the death of {dead[0]['who']}" if len(dead) == 1 else (
            f"the deaths of {phrasing.join([d['who'] for d in dead])}")
    if kind == "beasts":
        return _beast_title(season)
    if kind == "mood":
        mood = next(m for m in season["moods"] if m["made"] is not None
                    and quarter(m["made"]) == season["q"])
        return f"the making of {mood['item']}"
    if kind == "griefs":
        lost = [b for b in season["beats"] if b["kind"] == "broke"]
        if len(lost) > 1:
            return f"{number(len(lost))} minds lost"
        if lost:
            how = lost[0]["how"].removeprefix("stark raving ")
            return f"{lost[0]['who']} " + ("stricken by melancholy" if how == "melancholy"
                                           else f"gone {how}")
        return "a season of tantrums" if len(_griefs(season)) > 1 else "a tantrum"
    if kind == "founding":
        return "the founding"
    if kind == "weddings":
        n = len(_weddings(season))
        return "a wedding" if n == 1 else f"{number(n)} weddings"
    if kind == "moods":
        return "a strange mood" if len(season["moods"]) == 1 else "strange moods"
    return "a quiet season"


def _lead_kind(season):
    """What the season will be remembered for."""
    if len(season["deaths"]) > FEW_DEAD:
        return "killing"
    if season["deaths"]:
        return "deaths"
    if any(b["came_now"] or b["died_now"] or b["rivals"] for b in season["beasts"]):
        return "beasts"
    if any(b["kind"] in ("broke", "tantrum", "possessed") for b in season["beats"]):
        return "griefs"
    if any(m["made"] is not None and quarter(m["made"]) == season["q"]
           for m in season["moods"]):
        return "mood"
    if season["founded"]:
        return "founding"
    if _weddings(season):
        return "weddings"
    return "moods" if season["moods"] else "quiet"


def compose(season):
    """{title, gist, paragraphs, lives, aside, undone}: the page as parts, so
    the terminal and the Engraving say the same thing. `aside` is the rest of
    the season, a list of paragraphs."""
    kind, ties = _lead_kind(season), ""
    # What a life below tells is not told again in the closing paragraph.
    owners = {life["who"] for life in season["lives"]}
    rest = {**season,
            "moods": [m for m in season["moods"] if m["who"] not in owners],
            "beats": [b for b in season["beats"]
                      if (b.get("who") not in owners or b["kind"] == "office")
                      and b.get("ghost") not in owners]}
    parts = {"beasts": _beasts(season),
             "griefs": _griefs(season),
             "founding": [_founding(season)] if season["founded"] else [],
             "weddings": _weddings(season if kind == "weddings" else rest),
             "mood": [_mood(rest, mood) for mood in rest["moods"]]}
    parts["moods"] = parts["mood"]
    if kind == "killing":
        lead = _killing(season)
        ties = _ties(season, lead)
        # The beasts inside the killing were told there.
        in_it = {k["unit_id"] for k in season["killers"]}
        parts["beasts"] = _beasts({**season, "beasts": [
            b for b in season["beasts"] if b["unit_id"] not in in_it
            and _beast_end_safe(b) not in lead]})
    elif kind == "deaths":
        lead = _few_deaths(season)
        lead = " ".join(filter(None, (lead, _ties(season, lead))))
    elif kind == "quiet":
        lead = ""
    else:
        lead = " ".join(parts[kind])
        parts["beasts" if kind == "beasts" else kind] = []
        if kind in ("mood", "moods"):
            parts["mood"] = parts["moods"] = []
    rows = [(_BEASTS, _MUCH, line) for line in parts["beasts"]]
    rows += [(_NEWS, _MUCH, line) for line in parts["mood"] + parts["weddings"]]
    rows += _news(rest)
    if kind != "griefs":
        rows += [(_TROUBLED, _MUCH, line) for line in _minds(rest)]
    rows += [(_TROUBLED, _SOME, line) for line in _ghosts(rest, kind != "griefs")]
    if kind != "griefs":
        rows += [(_TROUBLED, _SOME, line) for line in _tantrums(rest)]
    rows += [(_TROUBLED, _LITTLE, line) for line in _sorrows(rest)]
    paragraphs = [part for part in (lead, ties) if part]
    said = _names_once(season, paragraphs + _also(season, rows))
    paragraphs, asides = said[:len(paragraphs)], said[len(paragraphs):]
    paragraphs += [f"✎ “{note}”" for note in season["notes"]]
    if not paragraphs and not asides and not season["lives"]:
        asides = _routine(season)
    if not paragraphs and not asides and not season["lives"]:
        paragraphs = ["The log holds nothing worth a line."]
    page = {
        "title": f"{_cap(season['season'])} {season['year']}",
        "gist": _untitled(season, _gist(season)), "paragraphs": paragraphs,
        "lives": [_page_of(season, life) for life in season["lives"]],
        "aside": asides, "undone": season["undone"]}
    return _spelled(page, _lowered(season))


def _untitled(season, words):
    """Every dwarf in it without the title they earned, which stays in the
    heading of their life."""
    for full, short in season["short"].items():
        for name in {full, _proper(full)}:
            words = words.replace(name, short if name == full else _proper(short))
    return words


def _names_once(season, paragraphs):
    """A creature by its whole name once a page, then by its first."""
    creatures = {called(name) for name in (
        *(b["name"] for b in season["beasts"]),
        *(rival for b in season["beasts"] for rival in b["rivals"]),
        *(k["name"] for k in season["killers"] if k["race"] != season["race"]),
        *season["freed"]) if name and own_name(name)}
    others = {*season["died_at"], *(who for who, _n in season["masters"]),
              *(d["who"] for d in season["deaths"]), *(m["who"] for m in season["moods"]),
              *(beat.get(key) for beat in season["beats"]
                for key in ("who", "ghost", "other"))}
    firsts = [name.split(" ")[0].strip("`'").lower()
              for name in (*creatures, *others) if name]
    paragraphs = [_untitled(season, words) for words in paragraphs]
    for name in sorted(creatures, key=len, reverse=True):
        first = name.split(" ")[0]
        if first == name or firsts.count(first.lower()) > 1:
            continue
        seen = []

        def shorter(match):
            seen.append(match)
            return match[0] if len(seen) == 1 else first

        paragraphs = [re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", shorter, words)
                      for words in paragraphs]
    return paragraphs


def reader_name(name):
    """A dwarf's name as these pages write it, from DF's full one."""
    who = plain(name)
    return _spelled(who, [who] if _proper(who) != who else [])


def reader_words(words):
    """Words holding names that need no more than their nickname tidied."""
    return _spelled(words, [])


def _page_of(season, life):
    return {"who": life["who"], "role": life["role"].lower() if life["role"] else "",
            "beats": [("", line) for line in [kin_line(life["kin"])] if line]
                     + _life(season, life)}


def end_of(season, death):
    """The dated lines of somebody whose death is all the notes have of them."""
    return _spelled(_life(season, {"beats": [{**death, "kind": "died"}]}),
                    _lowered(season))


def lives(season):
    """The pages of every life with its turning point in this season, those
    `compose` had no room for among them."""
    return [_spelled(_page_of(season, life), _lowered(season))
            for life in season["lives"] + season["crowded_out"]]


def _lowered(season):
    """Names DF left uncapitalised: it only raises plain A to Z, so "îton"."""
    told = season["lives"] + season["crowded_out"]
    names = {*season["died_at"], *(life["who"] for life in told),
             *(who for who, _n in season["masters"])}
    names.update(plain(kin["name"]) for row in (*season["deaths"], *told)
                 for kin in row["kin"])
    for row in (*season["beats"], *season["moods"]):
        names.update(row.get(key) for key in ("who", "ghost", "other"))
    for life in told:
        for beat in life["beats"]:
            names.update(beat.get(key) for key in ("who", "ghost", "other"))
    return sorted((name for name in names if name and _proper(name) != name), key=len,
                  reverse=True)


def _spelled(part, lowered):
    """Every name in a page as a reader would write it."""
    if isinstance(part, str):
        for name in lowered:
            part = part.replace(name, _proper(name))
        # DF quotes a nickname standing in for a first name: `Asmel' Vathez.
        return re.sub(r"`([^`']+)'", r"\1", part)
    if isinstance(part, dict):
        return {key: _spelled(value, lowered) for key, value in part.items()}
    if isinstance(part, (list, tuple)):
        return type(part)(_spelled(value, lowered) for value in part)
    return part


def _beast_end_safe(beast):
    return _beast_end(beast) if beast["died_now"] else "\0"


def render(season, width=None, heading=True):
    """The page as text. With a `width` it is wrapped and the gist set to the
    right; without one each paragraph is a line, for copying and prompts."""
    page = compose(season)
    width = max(width, 24) if width else None

    def flow(words, indent="  ", hang=None):
        if not width:
            return [indent + words]
        return textwrap.wrap(words, min(width, WIDTH), initial_indent=indent,
                             subsequent_indent=hang or indent,
                             break_on_hyphens=False)

    measure = min(width, WIDTH) if width else 0
    room = measure - len(page["title"]) - len(page["gist"]) - 2
    out = ([f"  {page['title']}{' ' * room}{page['gist']}"] if room > 1 else
           [f"  {page['title']} — {page['gist']}"] if not width else
           [f"  {page['title']}", *flow(page["gist"])]) if heading else []
    for paragraph in page["paragraphs"]:
        out += ["", *flow(paragraph)]
    for life in page["lives"]:
        out += ["", "  " + life["who"] + (f", {life['role']}" if life["role"] else "")]
        for when, line in life["beats"]:
            out += flow(line, f"    {when:<12} ", " " * 17)
    if page["aside"]:
        alone = not (page["paragraphs"] or page["lives"])
        first, *others = page["aside"]
        for words in (first if alone else "Also this season: " + first, *others):
            out += ["", *flow(words)]
    if page["undone"]:
        out += ["", *flow(f"{UNREMEMBERED_MARKER} Some of this was undone by a later "
                          "reload; the full log marks which.")]
    return "\n".join(out if heading else out[1:])
