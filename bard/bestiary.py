"""The words about a beast, shared by the terminal's Bestiary and the Codex's.

`analysis.beasts` decides which creatures are of renown and what is known of
them. This only says it, one fact to a line, so the two views cannot tell
different stories about the same creature.
"""

from analysis.beasts import own_name, title_of
from bard import phrasing

NO_DESCRIPTION = "The log never saw what it looks like."

_DYING = {"BLEED": "Bled to death", "SUFFOCATE": "Suffocated",
          "DROWN": "Drowned", "HEAT": "Burned", "MELT": "Melted"}


def short_name(name):
    """"Thomo Hateevils the Murky", the way the memorial slabs shorten it."""
    own, title = own_name(name) or str(name), title_of(name)
    first = own.split(" ")[0].strip("`'")  # DF quotes a nickname
    return f"{first} {title}" if title else own


def species(beast):
    """"forgotten beast", or the word DF put after the name ("giantess")."""
    name = str(beast["name"])
    if beast["tier"] == "great" and ", " in name:
        return name.rsplit(", ", 1)[1].lower()
    return beast["race_name"] or "beast"


def tally(kills, plurals):
    """"18 dwarves, 2 cats and 1 dog"."""
    return phrasing.join([
        f"{n} {race if n == 1 else plurals.get(race) or phrasing.pluralize(race)}"
        for race, n in kills.items()])


def _by(died):
    """Who killed it, as far as the log can say."""
    if own_name(died["killer"]):
        return f" by {short_name(died['killer'])}, {_role(died['killer'])}"
    if died["killer_race"]:
        return f" by {phrasing.article(died['killer_race'])} {died['killer_race']}"
    return ""


def _role(name):
    role = name.rsplit(", ", 1)[1].lower()
    # DF renames the dead: "Ghostly Spearmaster" was a spearmaster then.
    role = role.removeprefix("ghostly ")
    return f"{phrasing.article(role)} {role}"


def facts(beast, plurals):
    """What the log knows of one creature, a sentence to a line."""
    said = []
    came, died, born = beast["came"], beast["died"], beast["born_year"]
    if came:
        age = came["year"] - born if born is not None else None
        said.append(f"Came in {came['season']} {came['year']}"
                    + (f", {age} years old." if age else "."))
    elif beast["tier"] == "stone":
        said.append("Only the stones remember it: it was before this log.")
    if beast["kills"]:
        said.append(f"Killed {tally(beast['kills'], plurals)}.")
    if beast["beasts_slain"]:
        slain = [short_name(name) for name in beast["beasts_slain"]]
        said.append("Among them " + ("another beast" if len(slain) == 1
                                     else f"{len(slain)} other beasts")
                    + f" of this book: {phrasing.join(slain)}.")
    if beast["stones"]:
        said.append(f"{phrasing.count(beast['stones'], 'memorial slab')} "
                    f"{'names' if beast['stones'] == 1 else 'name'} its rampage.")
    said += [f"You noted in {note['season']} {note['year']}: “{note['text']}”"
             for note in beast["notes"]]
    if died:
        how, by = _DYING.get(died["cause"]), _by(died)
        said.append(f"{how or ('Slain' if by else 'Died')} in {died['season']} "
                    f"{died['year']}{', slain' if how and by else ''}{by}.")
    elif beast["tier"] != "stone":
        said.append("Its death was never logged. It may still be down there.")
    return said


def dead(beast, fort_race):
    """The fort's own it killed: "Tosid Somkivish, Bim Bêngengshem and ..."."""
    if not beast["victims"]:
        return ""
    who = phrasing.join(
        [short_name(victim["name"]) for victim in beast["victims"]])
    return f"The fallen: {who}."


def headline(bestiary):
    """The book in a sentence or three."""
    beasts, fort = bestiary["beasts"], bestiary["fort_race"]
    if not beasts:
        return ["No creature of renown has been seen in this fort."]
    met = [beast for beast in beasts if beast["tier"] != "stone"]
    killed = sum(beast["kills"].get(fort, 0) for beast in met)
    said = []
    if met:
        said.append(
            f"{phrasing.count(len(met), 'creature')} of renown "
            f"{'has' if len(met) == 1 else 'have'} been met here"
            + (f", and {tally({fort: killed}, bestiary['plurals'])} died by "
               f"{'it' if len(met) == 1 else 'them'}." if killed else "."))
    stones = len(beasts) - len(met)
    if stones:
        said.append(f"{stones} more {'is' if stones == 1 else 'are'} known only "
                    "from the memorial slabs." if met else
                    f"{phrasing.count(stones, 'creature')} of renown "
                    f"{'is' if stones == 1 else 'are'} known, only from the "
                    "memorial slabs.")
    loose = sum(beast["died"] is None for beast in met)
    if loose:
        said.append(f"{loose} {'was' if loose == 1 else 'were'} never seen to die.")
    return said


def lesser(bestiary):
    """The named killers left out, so that leaving them out is not a secret."""
    n, fort = bestiary["lesser"], bestiary["fort_race"]
    if not n:
        return ""
    plural = bestiary["plurals"].get(fort) or phrasing.pluralize(fort)
    return (f"{n} more named {'foe' if n == 1 else 'foes'} killed one or two "
            f"{plural} {'and is' if n == 1 else 'each and are'} not in this book.")


# More groups than this are counted rather than listed.
MOST_GROUPS = 3


def kind_line(kind):
    """"5 boiling phantoms, together in summer 9", or how many came each time."""
    race, groups = kind["race_name"], kind["groups"]
    many = kind["plural"] or phrasing.pluralize(race)
    dates = [f"{group['season']} {group['year']}" for group in groups]
    if len(groups) == 1:
        n = kind["most"]
        return f"1 {race}, in {dates[0]}" if n == 1 else f"{n} {many}, together in {dates[0]}"
    named = many[:1].upper() + many[1:]
    if len(groups) > MOST_GROUPS:
        return (f"{named}, {len(groups)} times: "
                + (f"at most {kind['most']} together" if kind["most"] > 1 else "one at a time")
                + f", first in {dates[0]} and last in {dates[-1]}")
    if len(set(dates)) == 1:
        return f"{named}: {', then '.join(str(g['n']) for g in groups)}, all in {dates[0]}"
    return f"{named}: " + ", then ".join(
        f"{group['n']} in {date}" for group, date in zip(groups, dates))


def kind_note(kind):
    """What the numbers leave open, when there was more than one group."""
    return ("The log cannot say whether any of them had been here before."
            if len(kind["groups"]) > 1 else "")


def kind_count(kind):
    """How many were here at one time: "at most 5 together"."""
    if kind["most"] == 1:
        return "1 seen" if len(kind["groups"]) == 1 else "one at a time"
    return ("" if len(kind["groups"]) == 1 else "at most ") + f"{kind['most']} together"


def render(bestiary):
    """The terminal's page body, as lines."""
    lines = ["  " + said for said in headline(bestiary)]
    for beast in bestiary["beasts"]:
        lines += ["", f"  ◆ {beast['name']}" + (
            "" if ", " in str(beast["name"]) else f", {species(beast)}")]
        described = beast["description"] or (
            NO_DESCRIPTION if beast["tier"] == "great" else "")
        if described:
            lines.append("    " + " ".join(described.split()))
        lines += ["    " + said for said in facts(beast, bestiary["plurals"])]
        fallen = dead(beast, bestiary["fort_race"])
        if fallen:
            lines.append("    " + fallen)
    if bestiary["kinds"]:
        lines += ["", "  Horrors with no name of their own:"]
        for kind in bestiary["kinds"]:
            lines += ["", f"  ◇ {kind_line(kind)}",
                      "    " + " ".join(kind["description"].split())]
            if kind_note(kind):
                lines.append("    " + kind_note(kind))
    if lesser(bestiary):
        lines += ["", "  " + lesser(bestiary)]
    return lines
