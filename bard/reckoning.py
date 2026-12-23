"""The Reckoning: the fort told in scenes, out of what the page already knows.

The Codex opens its Data chapter on these. Each scene is a finding and the
picture that shows it. In the page, every death in the log is one particle,
and the same particles become every scene in turn (`bard/codex.html`).

A scene is a dict:

    {"kind": "causes", "says": [line, line], ...what its picture needs}

`says` is two lines: the finding, then the count behind it. Where a chart
or the Chronicle already says the finding, the scene splits that very
sentence rather than writing its own, so the Bard and the page cannot
disagree. A scene the fort has no data for is left out, not drawn empty:
a fort with no crisis has no crisis scene.

Pure: it reads the tables `bard/codex.py` has already built and owns
nothing.
"""

from analysis.ingest import TICKS_PER_YEAR
from bard import bestiary as bestiary_words
from bard import charts as charts_module
from bard import chronicle as chronicle_words
from bard import phrasing
from bard.bestiary import short_name

# A beast shown by name in its scene. Past this the rest are a count.
MOST_BEASTS = 24

# Fewer known killers than this is not a crowd worth drawing.
MIN_KILLERS = 3

# Columns of coin. Each is drawn on every frame, so a day each would not do.
MOST_COFFERS = 60


def _split(sentence, at):
    """"Seven deaths in ten were from wounds: 464 of 664." -> two lines."""
    if not sentence:
        return ["", ""]
    head, sep, tail = sentence.partition(at)
    if not sep:
        return [sentence.rstrip("."), ""]
    return [head.rstrip("."), tail.strip().rstrip(".")]


def _bars(chart, plural=None):
    return [[plural(label) if plural else label, int(value)]
            for label, value in zip(chart.labels, chart.values)]


def _year(tick):
    """An absolute tick as a fractional year, for a picture's time axis."""
    return round(tick / TICKS_PER_YEAR, 4)


def _and(parts):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def scenes(*, fort, years, built, chronicle, nemesis, bestiary, places,
           works, dataframes, kin, kins, plurals):
    """Every scene this fort has, in the order the story is told."""
    causes, victims, seasons = (built.get(key) for key in ("causes", "victims", "seasons"))
    if causes is None or not causes.values:
        return []
    total = sum(causes.values)
    plural = lambda name: charts_module._plural(name, plurals)  # noqa: E731
    found = []

    # 0. How many: the number itself.
    races = _bars(victims, plural) if victims else []
    shown = sum(n for _label, n in races)
    if total > shown:
        races.append(["others", total - shown])
    first, last = years
    found.append({
        "kind": "count",
        "says": [f"{total:,} deaths written down",
                 f"{fort}, years {first} to {last}" if first != last else f"{fort}, year {first}"],
        "causes": _bars(causes), "races": races,
        "seasons": _bars(seasons) if seasons else [],
        "kin": plural(kin) if kin else None})

    # 1-2. The Chronicle: the crises, then the worst of them.
    if chronicle and chronicle["crises"]:
        said = chronicle_words.headline(chronicle)
        head = said.split(". ")[0]
        inside = sum(crisis["lost"] for crisis in chronicle["crises"])
        between = chronicle["lost"] - inside
        cols = chronicle_words.columns(chronicle, False)
        q0 = cols[0]["q"]
        found.append({
            "kind": "crises",
            "says": [head, f"The other {between} died in the quiet between them"
                     if between else "None of them died in the quiet between"],
            "seasons": [[chronicle_words.when(chronicle, c["q"]), c["lost"]] for c in cols],
            "crises": [{"number": c["number"], "name": chronicle_words.crisis_name(chronicle, c),
                        "first": c["q"] - q0, "last": c["last_q"] - q0, "lost": c["lost"]}
                       for c in chronicle["crises"]]})
        worst = max(chronicle["crises"], key=lambda c: (c["lost"], -c["q"]))
        page = chronicle_words.crisis_page(chronicle, worst)
        took = f"{worst['lost']} of {worst['before']}" if worst["before"] else str(worst["lost"])
        found.append({
            "kind": "crisis",
            "says": [f"The worst, {page['name']} in {chronicle_words.when(chronicle, worst['q'])}",
                     f"took {took} in {phrasing.days(worst['days'])}"],
            "before": worst["before"] or worst["lost"], "lost": worst["lost"],
            "chain": [line for _day, line in page["chain"]][:3]})

    # 3. The living, and what the crises cost them.
    population = dataframes.get("population_change")
    if built.get("population") is not None and population is not None and not population.empty:
        frame = population.assign(at=population["year"] * TICKS_PER_YEAR + population["tick"]).sort_values("at")
        found.append({
            "kind": "population",
            "says": _split(built["population"].says, ". "),
            "points": [[_year(at), int(n)] for at, n in zip(frame["at"], frame["population"])],
            "crises": [[_year(c["start"]), _year(c["end"]), c["number"]]
                       for c in (chronicle or {}).get("crises", [])]})

    # 4-6. How, who and when.
    found.append({"kind": "causes", "says": _split(causes.says, ": ")})
    if victims is not None and victims.says:
        found.append({"kind": "victims", "says": _split(victims.says, ": ")})
    if seasons is not None and seasons.says:
        found.append({"kind": "seasons", "says": _split(seasons.says, ": ")})

    # 7. Where: the level the fort's own die on, against where they live.
    depth = _depth(places, kin, plural)
    if depth:
        found.append(depth)

    # 8. The creatures of renown that came.
    beasts = _beasts(bestiary, kin, plural)
    if beasts:
        found.append(beasts)

    # 9. What became of those who killed them.
    killers = _killers(nemesis, plural)
    if killers:
        found.append(killers)

    # 10. Who lasted.
    survival = built.get("survival")
    if survival is not None and survival.says and survival.series:
        share = _alive(survival, kin)
        if share:
            found.append({"kind": "survival", "says": _split(survival.says, ". "), **share})

    # 11. What they made.
    made = [w for w in works if w["here"] and w["year"] is not None]
    if built.get("artifacts") is not None and made:
        found.append({
            "kind": "artifacts",
            "says": [built["artifacts"].says.rstrip("."),
                     f"{len(works)} works of art have been seen here in all"],
            "made": [[w["year"], w["name"]] for w in sorted(made, key=lambda w: w["year"])]})

    # 12. What it is worth.
    wealth = _wealth(dataframes)
    if wealth:
        found.append(wealth)

    found.append({"kind": "coda", "says": ["Every one of them is in the charts below", ""]})
    return found


def _depth(places, kin, plural):
    """The level the fort's own die on most, beside the level it lives on."""
    if not places or not places.get("deaths"):
        return None
    offset = places.get("elevation_offset") or 0
    levels = {}
    for death in places["deaths"]:
        if death["dwarf"]:
            z = death["at"][2] + offset
            levels[z] = levels.get(z, 0) + 1
    placed = sum(levels.values())
    if placed < 3:
        return None
    worst = min(levels, key=lambda z: (-levels[z], z))
    life = [[z + offset, round(share, 3)] for z, share, *_rest in places.get("levels", [])[:6]]
    phrase, _many = charts_module.share(levels[worst] / placed, f"{kin} death", f"{kin} deaths")
    sub = f"{levels[worst]} of the {placed} whose place is known"
    if life and life[0][0] != worst:
        gap = life[0][0] - worst
        sub += (f". Life is lived at {life[0][0]}, {abs(gap)} levels "
                f"{'above' if gap > 0 else 'below'}")
    return {"kind": "depth",
            "says": [f"{charts_module._sentence(phrase)} {'were' if _many else 'was'} "
                     f"at elevation {worst}", sub],
            "levels": sorted([z, n] for z, n in levels.items()), "worst": worst, "life": life}


def _beasts(bestiary, kin, plural):
    """The creatures of renown that came, and the one that cost the most."""
    met = [b for b in bestiary["beasts"] if b["tier"] != "stone" and b["came"]]
    if not met:
        return None
    fort = bestiary["fort_race"]
    kinds = {}
    for beast in met:
        kind = bestiary_words.species(beast)
        kinds[kind] = kinds.get(kind, 0) + 1
    parts = [f"{n} {plural(race)}" if n > 1 else f"{phrasing.article(race)} {race}"
             for race, n in sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))]
    deadliest = max(met, key=lambda b: (b["kills"].get(fort, 0), -b["came"]["year"]))
    killed = deadliest["kills"].get(fort, 0)
    sub = (f"The deadliest, {short_name(deadliest['name'])}, killed {killed} "
           f"{plural(kin) if killed != 1 else kin}" if killed else
           f"None of them killed {phrasing.article(kin)} {kin}")
    season = {name: i for i, name in enumerate(charts_module.SEASON_ORDER)}
    shown = sorted(met, key=lambda b: (b["came"]["year"], season.get(b["came"]["season"], 0)))[:MOST_BEASTS]
    return {"kind": "beasts",
            "says": [charts_module._sentence(f"{_and(parts)} came here"), sub],
            "beasts": [{"name": short_name(b["name"]), "glyph": bestiary_words.species(b)[0].upper(),
                        "year": b["came"]["year"] + season.get(b["came"]["season"], 0) / 4,
                        "kills": b["kills"].get(fort, 0), "dead": b["died"] is not None,
                        "worst": b is deadliest}
                       for b in shown],
            "nameless": [[plural(k["race_name"]) if k["most"] > 1 else k["race_name"], k["most"]]
                         for k in bestiary.get("kinds", [])][:6]}


def _killers(nemesis, plural):
    """How many of the fort's killers are known, and how many are dead."""
    if not nemesis:
        return None
    rows = [row for row in nemesis["races"] if row["race"] and row["killers"]]
    killers = sum(row["killers"] for row in rows)
    dead = sum(row["dead"] for row in rows)
    if killers < MIN_KILLERS:
        return None
    top = max(rows, key=lambda row: row["kills"])
    return {"kind": "killers",
            "says": [f"Of {killers} known killers, {dead} {'is' if dead == 1 else 'are'} since dead",
                     f"The {plural(top['race'])} alone killed {top['kills']} of the {nemesis['lost']}"],
            "rows": [[plural(row["race"]), row["killers"], row["dead"]] for row in rows]}


def _alive(chart, kin):
    """The share of the fort's own still alive, as `of` faces with `alive` lit."""
    own = next((s for s in chart.series if s["key"] == kin), chart.series[0])
    years = min(4, int(own["x"][-1] // charts_module.DAYS_PER_YEAR))
    if years < 1:
        return None
    fraction = charts_module._survival_at(own, years * charts_module.DAYS_PER_YEAR)
    ratio = charts_module._ratio(fraction)
    of, alive = (ratio[1], ratio[0]) if ratio and ratio[:2] != (1, 2) else (
        (2, 1) if ratio else (10, round(fraction * 10)))
    return {"of": of, "alive": alive, "years": years}


def _wealth(dataframes):
    """The coffers filling and emptying: what the fort was worth each day.

    None until the log holds enough days (charts.wealth_readings), so the
    scene and the chart below it arrive together.
    """
    rows = charts_module.wealth_readings(dataframes)
    if not rows:
        return None
    now, peak = rows[-1], max(rows, key=lambda row: (row["total"], -row["at"]))
    sub = ("It has never been richer" if peak["total"] == now["total"]
           else f"At its richest, {peak['total']:,}, {phrasing.in_year(peak['year'])}")
    drawn = charts_module.evenly(rows, MOST_COFFERS)
    if peak not in drawn:
        drawn = sorted([*drawn, peak], key=lambda row: row["at"])
    return {"kind": "wealth",
            "says": [f"The fort is worth {now['total']:,} now", sub],
            "ends": [charts_module.day_words(rows[0]["at"]),
                     charts_module.day_words(now["at"], rows[0]["at"])],
            "points": [[_year(row["at"]), row["total"]] for row in drawn]}
