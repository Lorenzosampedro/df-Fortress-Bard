"""The Codex: everything the Bard knows about a fort, as one web page.

One file, no server, no network, no library. The data is written into the
page itself, so it opens offline from disk and can be sent to somebody as it
is. It is a snapshot: it says what was known when it was written.

Nothing here reads a log. The app has already built every table the page
shows, so this only puts them in the page's shape -- which also means the two
cannot describe different forts.
"""

import collections
import json
from pathlib import Path

from analysis.ground import newest_ground
from analysis.ingest import TICKS_PER_YEAR, describe_source
from analysis.places import TICKS_PER_QUARTER
from analysis.seasons import SEASONS
from bard import bestiary as bestiary_module
from bard import bodies, charts, crests, curate, fort_map, fort_state, notes, phrasing
from bard import people as people_module
from bard import reckoning, rock, sites
from bard import chronicle as chronicle_module
from bard import moods as moods_module
from bard import nemesis as nemesis_module

TEMPLATE = Path(__file__).resolve().parent / "codex.html"
DATA_SLOT = "/*DATA*/null"

_CHART_FIELDS = ("kind", "title", "x_label", "y_label", "series", "labels",
                 "values", "note", "y_range", "x_ticks", "y_ticks", "says",
                 "start", "view", "refit")


def inline_json(data):
    """`data` as JSON that is safe inside a <script> block.

    A name containing "</script>" would otherwise end the block early, and
    names in these logs are DF's own or the player's.
    """
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")


def _notes(pages, seasons, indexes, people):
    """(seasons, lives): the terminal's pages, and every life as its own.

    A season keeps the places of the lives told in it; `entries` are every
    event it held, as `d` shows them in the terminal.
    """
    told, lives, have_page = [], [], set()
    for page in pages:
        season = seasons.get(page["q"])
        said = notes.compose(season) if season else {
            "gist": "", "paragraphs": [], "aside": [], "undone": False}
        whose = [life["hf"] for life in season["lives"] + season["crowded_out"]
                 ] if season else []
        own = [{**life, **_about(people, hf)} for life, hf in zip(
            notes.lives(season) if season else [], whose)]
        have_page.update(whose)
        shown = len(season["lives"]) if season else 0
        told.append({
            "q": page["q"], "season": page["season"], "year": page["year"],
            "gist": said["gist"], "paragraphs": said["paragraphs"],
            "aside": said["aside"], "undone": bool(said["undone"]),
            "lives": list(range(len(lives), len(lives) + shown)),
            "tally": curate.tally(curate.summarize(page["events"])),
            "entries": [[curate.family(entry.kind), entry.text]
                        for entry in curate.curate(
                            page["events"], indexes["attribution"],
                            indexes["unit_names"], indexes["first_read"],
                            indexes["later_reads"])]})
        lives += own
    return told, lives + _others(people, have_page, seasons)


def _about(people, hf):
    person = people.get(hf)
    return people_module.about(person) if person else {
        "family": "", "dream": "", "changed": []}


def _others(people, have_page, seasons):
    """Pages for those nothing befell that the notes tell, and who still had
    somebody here or were changed by something. Their death, if it came, is
    the one dated line."""
    deaths = {death["hf"]: (season, death) for season in seasons.values()
              for death in season["deaths"]}
    pages = []
    for hf, person in people.items():
        if hf in have_page or not people_module.worth_a_page(person):
            continue
        who, role = people_module.titles(person)
        season, death = deaths.get(hf, (None, None))
        pages.append({"who": who, "role": role, "beats": notes.end_of(season, death)
                      if death else [], **_about(people, hf)})
    return sorted(pages, key=lambda page: page["who"])


def _names(lives, graves, works, bestiary, nemesis, unit_names, short=()):
    """[[name as the notes write it, chapter, place in it]], longest first.

    What the page can turn into a link. A name two things answer to is left
    out: the notes do not say which is meant, so neither may a link. `short` is
    what the notes call those with an earned title.
    """
    found = collections.defaultdict(set)
    for n, life in enumerate(lives):
        found[life["who"]].add(("life", n))
    people = collections.Counter(notes.reader_name(name)
                                 for name in set(unit_names.values()))
    stones = set()
    for n, grave in enumerate(graves):
        # A second stone for the same dwarf is not a second dwarf.
        whose = grave["name"], grave["born"], grave["died"]
        if whose in stones:
            continue
        stones.add(whose)
        name = notes.reader_name(grave["name"])
        if people[name] <= 1 and (grave["known"] or not people[name]):
            found[name].add(("grave", n))
    for n, work in enumerate(works):
        # "Eshomumer, Silentblush (Shield)": the notes use DF's own word for it.
        found[work["name"].split(" (")[0].split(", ")[0]].add(("work", n))
    known = set()
    for n, beast in enumerate(bestiary["beasts"]):
        if notes.own_name(beast["name"]):
            known.add(beast["name"])
            found[notes.called(beast["name"])].add(("beast", n))
    for n, killer in enumerate(nemesis_module.rows_of(nemesis) if nemesis else []):
        if notes.own_name(killer["name"]) and killer["name"] not in known:
            found[notes.called(killer["name"])].add(("foe", n))

    for full, name in dict(short).items():
        whole = found.get(notes.reader_name(full))
        if whole:
            found[notes.reader_words(name)] |= whole

    links = []
    for name, things in found.items():
        by_kind = collections.Counter(kind for kind, _n in things)
        # A dwarf's life and stone are one dwarf; anything else is two things.
        if " " not in name and not by_kind["work"] or max(by_kind.values()) > 1 \
                or len(set(by_kind) - {"life", "grave"}) + bool(
                    {"life", "grave"} & set(by_kind)) > 1:
            continue
        links += [[name, kind, n] for kind, n in sorted(things)]
    return sorted(links, key=lambda link: (-len(link[0]), link[0], link[1] != "life"))


def _beasts(bestiary):
    """The Bestiary's creatures, then the nameless kinds, one entry each."""
    fort, words = bestiary["fort_race"], bestiary_module
    rows = []
    for beast in bestiary["beasts"]:
        died = beast["died"]
        if died is None:
            # What only a stone remembers was never ours to lose sight of.
            fate = "unknown" if beast["tier"] == "stone" else "loose"
        elif died["killer_race"] is None:
            fate = "unknown"
        else:
            fate = "fort" if died["killer_race"] == fort else "beast"
        species = words.species(beast)
        blank = not beast["description"]
        rows.append({
            "name": beast["name"], "title": words.short_name(beast["name"]),
            "species": species,
            "role": str(beast["name"]).rsplit(", ", 1)[-1].lower(),
            "description": " ".join(beast["description"].split()),
            # A giant's race says what it was; a forgotten beast's does not.
            "shape": bodies.shape(beast["race_name"] or species,
                                  beast["description"]),
            "facts": ([words.NO_DESCRIPTION]
                      if blank and beast["tier"] == "great" else [])
            + words.facts(beast, bestiary["plurals"]),
            "fallen": words.dead(beast, fort), "slain": len(beast["victims"]),
            "fate": fate, "at": beast["at"], "many": 0})
    for kind in bestiary["kinds"]:
        rows.append({
            "name": words.kind_line(kind), "title": kind["race_name"],
            "species": words.kind_count(kind), "role": "",
            "description": " ".join(kind["description"].split()),
            "shape": bodies.shape(kind["race_name"], kind["description"]),
            "facts": [words.kind_note(kind)] if words.kind_note(kind) else [],
            "fallen": "", "slain": 0,
            "fate": "unknown", "at": None, "many": kind["most"]})
    return rows


def _charts(built):
    def told(key, tab, chart):
        return {"key": key, "tab": tab,
                **{name: getattr(chart, name) for name in _CHART_FIELDS}}

    # Each reading of a chart with two knows the other; the page is told once.
    return [{**told(key, tab, built[key]),
             "other": built[key].other and told(key, tab, built[key].other)}
            for key, tab, _builder in charts.CHARTS if built[key]]


def _chronicle(chronicle):
    """The fort by season and by year, and its crises, in the terminal's words."""
    if not chronicle:
        return None
    words = chronicle_module

    def columns(by_year):
        return [{"q": c["q"], "last_q": c["last_q"], "year": c["year"],
                 "heads": c["population"], "read": c["read"], "lost": c["lost"],
                 "says": words.season_words(
                     chronicle, c, f"year {c['year']}" if by_year else None)}
                for c in words.columns(chronicle, by_year)]

    return {
        "says": words.headline(chronicle),
        "seasons": columns(False), "years": columns(True),
        "crises": [{**words.crisis_page(chronicle, crisis),
                    "lost": crisis["lost"],
                    "q": crisis["q"], "last_q": crisis["last_q"],
                    "worst_q": crisis["worst_q"]}
                   for crisis in chronicle["crises"]]}


def _nemesis(found, bestiary):
    """The killers, in the terminal's words, each with its page in the book."""
    if not found:
        return None
    words = nemesis_module

    def row(killer):
        return {"name": words.label(found, killer), "kills": killer["kills"],
                "fate": words.fate(killer), "race": killer["key"][:4] != "unit",
                "known": killer["race"] is not None,
                "victims": words.victims(found, killer),
                "seasons": killer["seasons"], "worst_q": killer["worst_q"],
                "beast": words.beast_of(killer, bestiary)}

    return {"says": words.headline(found), "others": words.others(found),
            "rows": [row(killer) for killer in words.rows_of(found)]}


def _quarter(year, season):
    """A date as the notes count them, in quarters from year 0; None unknown."""
    if year is None or season not in SEASONS:
        return None
    return int(year) * 4 + SEASONS.index(season)


def _graves(cemetery):
    rows = []
    for grave in cemetery["graves"]:
        stone = fort_state.engraving_lines(grave["description"])
        rows.append({
            "id": grave["building_id"], "name": fort_state.grave_name(grave),
            "born": grave["born_year"], "died": grave["died_year"],
            "stone": stone,
            "q": _quarter(grave["died_year"], grave["death_season"]),
            "known": bool(grave["death"]) and not grave["death"].get("before_log"),
            "ledger": (fort_state.ledger_line(
                grave["death"], grave["death_season"], bool(stone))
                or "").strip(),
            "kin": fort_state.grave_kin(grave)})
    return rows


def _works(museum):
    return [{
        "name": fort_state.work_name(piece),
        "object": (fort_state.object_line(piece) or "").strip(),
        "here": bool(piece["made_here"]), "year": piece["year"],
        "q": _quarter(piece["made_year"], piece["made_season"]),
        "material": piece["material"],
        "decor": curate.improvement_clauses(piece["improvements"]),
        "scenes": [line.strip() for line in
                   fort_state.scene_block(piece, museum["remembered_hfs"])],
        "ledger": (fort_state.work_ledger(piece) or "").strip(),
    } for piece in museum["pieces"]]


def _seasons(deaths, places):
    """[dwarves, others] lost in each season, placed on the map or not."""
    seasons = [[0, 0] for _ in range(places["quarters"])]
    if deaths is None or deaths.empty:
        return seasons
    first = places["years"][0] * TICKS_PER_YEAR
    for tick, race in zip(deaths["absolute_tick"], deaths["race_name"]):
        seasons[int((tick - first) // TICKS_PER_QUARTER)][race != "dwarf"] += 1
    return seasons


# What a level has to amount to before it is worth a hall, and how many
# halls the mountain has room for.
HALL_FLOOR, MOST_HALLS = 0.01, 6
# A dwarf's death counts for more than the squad standing around it, and a
# creature for less than the hall it was met in.
_WEIGHT = {"life": 1, "death": 1.5, "grave": 1, "beast": 0.5}
_HALL = {"life": "living halls", "death": "killing ground",
         "grave": "crypts", "beast": "lair"}
# Fewer dwarves than this dying in one place is misfortune, not a killing ground.
KILLING_GROUND = 3


def _halls(places, ground=None):
    """The few places where most of it happened, from the top down.

    Every level is given to whatever it has the largest part of, neighbours
    given to the same thing are one hall, and the weightiest are kept. With a
    scanned map, the halls on one long stair are one hall too, and each is
    named for what is really there.
    """
    site = sites.Sites(ground) if ground else None
    tally = {"life": {level[0]: level[1] for level in places["levels"]}}
    working = {level[0]: level[1] * level[2] for level in places["levels"]}
    for kind, rows in (
            ("death", [d for d in places["deaths"] if d["dwarf"]]),
            ("grave", places["graves"]), ("beast", places["creatures"])):
        tally[kind] = collections.Counter(row["at"][2] for row in rows)
    whole = {kind: sum(found.values()) or 1 for kind, found in tally.items()}
    whole["life"] = 1  # already a share

    halls = []
    for z in sorted(set().union(*tally.values()), reverse=True):
        part = {kind: tally[kind].get(z, 0) / whole[kind] * _WEIGHT[kind]
                for kind in tally}
        kind = max(part, key=part.get)
        # Beds say who a level belongs to, however many beasts came by.
        if (kind == "beast" and site and part["life"] >= HALL_FLOOR
                and site.slept_on(z)):
            kind = "life"
        if part[kind] < HALL_FLOOR:
            continue
        if halls and halls[-1]["kind"] == kind and halls[-1]["low"] == z + 1:
            halls[-1]["low"] = z
            halls[-1]["weight"] += part[kind]
        else:
            halls.append({"kind": kind, "high": z, "low": z,
                          "weight": part[kind]})
    for hall in halls:
        hall["levels"] = list(range(hall["low"], hall["high"] + 1))
    if site:
        halls = _on_one_stair(halls, places, site)
    kept = sorted(halls, key=lambda hall: -hall["weight"])[:MOST_HALLS]
    return [_hall(hall, places, tally, working, site)
            for hall in halls if hall in kept]


def _spots(hall, places, site):
    """The tiles where what a hall is known for happened."""
    if hall["kind"] == "life":  # the log has only the level of daily life
        return site.built_on(hall["low"], hall["high"])
    rows = {"death": [d for d in places["deaths"] if d["dwarf"]],
            "grave": places["graves"], "beast": places["creatures"]}
    return [row["at"] for row in rows[hall["kind"]]
            if row["at"][2] in hall["levels"]]


def _on_one_stair(halls, places, site):
    """Deaths on several landings of a stair are one place, not several.

    What lies between two landings is not taken in: the stair passes it.
    """
    joined = []
    for hall in halls:
        if hall["kind"] == "death":
            hall["stair"] = sites.on_a_stair(site, _spots(hall, places, site))
        same = next((other for other in joined
                     if hall.get("stair") and other.get("stair")
                     and sites.same_stair(hall["stair"], other["stair"])), None)
        if same:
            same["low"] = hall["low"]
            same["levels"] += hall["levels"]
            same["weight"] += hall["weight"]
        else:
            joined.append(hall)
    return joined


def _hall(hall, places, tally, working, site=None):
    """One hall with what it holds, and the words beside it."""
    high, low, kind = hall["high"], hall["low"], hall["kind"]
    held = {name: sum(found.get(z, 0) for z in hall["levels"])
            for name, found in tally.items()}
    life = held["life"]
    said = {
        "life": f"{life:.0%} of daily life" if life >= 0.01 else "",
        "death": ("1 dwarf" if held["death"] == 1
                  else f"{held['death']} dwarves") + " died",
        "grave": phrasing.count(held["grave"], "grave"),
        "beast": phrasing.count(held["beast"], "creature") + " met"}
    order = [kind] + [name for name in said if name != kind]
    offset = places["elevation_offset"]
    top, bottom = (str(z + (offset or 0)).replace("-", "\u2212")
                   for z in (high, low))
    called, stair = _HALL[kind], hall.get("stair")
    if kind == "death" and held["death"] < KILLING_GROUND:
        called = "scene of " + ("a death" if held["death"] == 1 else "two deaths")
    says = [said[name] for name in order if held[name] and said[name]]
    if stair:
        called = "long stair"
        says.append(f"a stair of {stair[3] - stair[2] + 1} levels")
    elif site:
        called = sites.name(site, kind, _spots(hall, places, site)) or called
        if kind == "life" and site.counted(low, high):
            says.insert(1, site.counted(low, high))
    return {
        "kind": kind, "high": high, "low": low, "stair": stair,
        "count": life * 100 if kind == "life" else held[kind],
        "work": sum(working.get(z, 0) for z in hall["levels"])
                / life if life else 0,
        "name": (f"{top}, the {called}" if high == low
                 else f"{top} to {bottom}, the {called}"),
        "says": says}


def build_codex(source, *, pages, seasons, events, dataframes, survival, indexes,
                cemetery, museum, bestiary, overview, places, chronicle=None,
                nemesis=None, people=None, moods=None, scans=()):
    """The page's data, from the tables the app has already built."""
    built = charts.build_all(dataframes, survival)
    ground = newest_ground(scans)
    kins = (bestiary["plurals"].get(bestiary["fort_race"])
            or phrasing.pluralize(bestiary["fort_race"] or "dwarf"))
    works, graves = _works(museum), _graves(cemetery)
    told, lives = _notes(pages, seasons, indexes, people or {})
    return {
        "fort": source["label"], "described": describe_source(source),
        "world": overview["identity"].get("world_name") or "",
        "people": overview["identity"].get("group_name") or "",
        "headline": fort_map.headline(places, source["label"]),
        "events": events,
        "ground": fort_state.ground_lines(overview["terrain"]),
        "land": fort_state.land(overview["terrain"]),
        "living": fort_state.living_lines(overview),
        "estate": fort_state.estate_lines(cemetery, museum),
        "halls": _halls(places, ground),
        "seasons": _seasons(dataframes.get("deaths"), places),
        "notes": told, "lives": lives,
        "names": _names(lives, graves, works, bestiary, nemesis,
                        indexes["unit_names"],
                        next(iter(seasons.values()))["short"] if seasons else {}),
        "charts": _charts(built),
        "scenes": reckoning.scenes(
            fort=source["label"], years=places.get("years") or [0, 0], built=built,
            chronicle=chronicle, nemesis=nemesis, bestiary=bestiary,
            places=places, works=works, dataframes=dataframes,
            kin=bestiary["fort_race"] or "dwarf", kins=kins,
            plurals=bestiary["plurals"]),
        "chronicle": _chronicle(chronicle),
        "nemesis": _nemesis(nemesis, bestiary),
        "moods": moods_module.page(moods),
        "graves": graves,
        "deaths_here": (cemetery["fort_race"] or None) and [
            cemetery["race_deaths"], cemetery["remembered"]],
        "works": works,
        "beasts": _beasts(bestiary),
        "beastsay": " ".join(bestiary_module.headline(bestiary)),
        "lesser": bestiary_module.lesser(bestiary),
        "kin": bestiary["fort_race"] or "dwarf",
        "kins": bestiary["plurals"].get(bestiary["fort_race"])
                or phrasing.pluralize(bestiary["fort_race"] or "dwarf"),
        "places": places,
        "rock": rock.page(ground),
        "crests": {name: crests.crest(name) for name in crests.CRESTS},
        "colours": ["#%02x%02x%02x" % rgb for rgb in charts.SERIES_COLOURS],
    }


def page(data):
    """The whole page, as text."""
    return TEMPLATE.read_text(encoding="utf-8").replace(
        DATA_SLOT, inline_json(data))


def file_name(label, unremembered=False):
    """What the page of the fort called `label` is saved as."""
    return (f"{phrasing.slug(label)}_engraving"
            f"{'_unremembered' if unremembered else ''}.html")


def holds(data):
    """What is on the page, counted: "23 seasons, 57 graves". Nothing it has
    none of."""
    kinds = (("notes", "season"), ("graves", "grave"), ("works", "work"),
             ("beasts", "beast"))
    return ", ".join(f"{len(data[key])} {one}{'' if len(data[key]) == 1 else 's'}"
                     for key, one in kinds if data[key])


def write_codex(data, path):
    """Write the page to `path` and return it."""
    path = Path(path)
    if path.suffix != ".html":
        raise ValueError(f"not a web page: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page(data), encoding="utf-8")
    return path.resolve()
