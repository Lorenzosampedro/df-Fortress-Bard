"""Mode (b) -- the data view.

Computes chart-ready series; it does not draw anything. Rendering is the
UI's job (app.py draws these with plotext, inside the terminal), which
keeps the same computations reusable from
analysis/notebooks/exploration.ipynb with plotly for deeper work.

Charts are registered in CHARTS rather than hard-coded into the UI, per
IMPLEMENTED.md's "open slot, not a fixed pair" note -- adding a chart is adding a
builder function and one registry entry, with no UI changes. The UI builds
its tab row from that registry too, so a new entry arrives as a new tab.

Every builder takes the dict of dataframes from ingest.load_sessions()
plus the survival table, and returns either a Series spec or None when
there isn't enough data (a chart that can't be drawn should say so, not
crash or draw an empty box).
"""

from analysis import schema
from analysis.ingest import TICKS_PER_YEAR
from bard import phrasing

TICKS_PER_DAY = 1200

# Calendar order, matching the SEASON_NAMES table the Lua script assigns
# seasons from (dfhack_script/fortress_logger_common.lua) -- they describe
# the same calendar, so they have to agree.
SEASON_ORDER = ["spring", "summer", "autumn", "winter"]

# A Kaplan-Meier curve fitted to one or two units is noise dressed up as a
# statistic. Groups smaller than this are pooled out of the chart.
MIN_UNITS_PER_CURVE = 3

# Below this, an artifact timeline is a record of individual events rather
# than evidence of a rate. The chart still draws -- it just says so.
MIN_ARTIFACTS_FOR_PACE = 3


class ChartData:
    """A chart's computed content, in a form any plotting library can draw.

    kind is "lines" (list of named x/y series) or "bars" (labels + values).

    `orientation` applies to bars only. Horizontal is not decoration: it is
    how a chart with long category labels stops paying for them in width
    (see deaths_by_race), so it belongs with the data rather than with
    whichever UI happens to draw it.

    `picker` names the thing a reader may want to filter the series down to
    ("races"), or None when the chart has nothing to choose between. The
    chart still carries EVERY series when it is set -- filtering is a view
    on this data, not a different computation, which is what lets a race be
    ticked back on without refitting anything.

    `y_range` pins the y axis for charts measured on a fixed scale (a
    fraction runs 0 to 1 whether or not anything currently reaches either
    end). Left None, the axis fits the data, which is right for a count.

    `x_ticks` / `y_ticks` are (position, label) pairs, for an axis whose
    natural marks are not where a plotting library would put them: years
    rather than "463.7", whole dwarves rather than 52.8. None leaves the
    library to choose.
    """

    def __init__(self, kind, title, x_label, y_label, series=None,
                 labels=None, values=None, note=None, orientation="vertical",
                 picker=None, y_range=None, x_ticks=None, y_ticks=None,
                 says=None, start=None, view=None, other=None, refit=False):
        self.kind = kind
        self.title = title
        self.x_label = x_label
        self.y_label = y_label
        self.series = series or []
        self.labels = labels or []
        self.values = values or []
        self.note = note
        self.orientation = orientation
        self.picker = picker
        self.y_range = y_range
        self.x_ticks = x_ticks
        self.y_ticks = y_ticks
        # What the chart found, in one or two sentences, for the line over it.
        # Most charts get it in build_all, from the very labels and values
        # they draw, so the sentence and the bars cannot disagree. A builder
        # sets it itself only when it needs what the chart does not keep: the
        # year each point fell in.
        self.says = says
        # The in-game day x = 0 stands for, counted from year 0, where a
        # surface needs to date a point the ticks do not name.
        self.start = start
        # The same chart read another way (wealth for each dwarf), as a whole
        # ChartData with the same series keys. `view` names each reading.
        self.view = view
        self.other = other
        # Whether the y axis fits the series on screen rather than staying
        # put. Right where the parts are far smaller than the whole.
        self.refit = refit

    def y_axis(self, shown=None):
        """(range, ticks) with only the series in `shown` drawn; None is all."""
        if not self.refit or shown is None:
            return self.y_range, self.y_ticks
        seen = [max(s["y"]) for s in self.series if s["key"] in shown and s["y"]]
        return _count_axis(max(seen)) if seen else (self.y_range, self.y_ticks)


DAYS_PER_YEAR = TICKS_PER_YEAR // TICKS_PER_DAY

# More marks than this along an axis and they start to collide.
MAX_TICKS = 8


def _count_axis(highest):
    """(range, ticks) for an axis that counts whole things from zero."""
    highest = max(1, int(highest))
    step = next(s * 10 ** e for e in range(12) for s in (1, 2, 5)
                if highest <= s * 10 ** e * 5)
    top = -(-highest // step) * step
    return (0, top), [(v, f"{v:,}") for v in range(0, top + 1, step)]


def _thinned(ticks):
    """Every nth tick, so that at most MAX_TICKS remain."""
    return ticks[::-(-len(ticks) // MAX_TICKS)] if ticks else ticks


def _calendar_ticks(origin, last_day):
    """In-game dates along an axis measured in days since `origin`.

    Years for a log that spans them, seasons for one that does not.
    """
    quarter = TICKS_PER_YEAR // 4
    end = origin + last_day * TICKS_PER_DAY
    seasons = [(tick, divmod(tick, TICKS_PER_YEAR))
               for tick in range(-(-origin // quarter) * quarter,
                                 int(end) + 1, quarter)]
    ticks = [((tick - origin) / TICKS_PER_DAY, str(year))
             for tick, (year, rest) in seasons if rest == 0]
    if len(ticks) < 2:
        ticks = [((tick - origin) / TICKS_PER_DAY,
                  f"{SEASON_ORDER[rest // quarter]} {year}")
                 for tick, (year, rest) in seasons]
    return _thinned(ticks) or None


def _group_label(race_name, race_id):
    if race_name and str(race_name) != "nan":
        return str(race_name)
    return f"creature #{race_id}"


def survival_by_race(dataframes, survival):
    """Kaplan-Meier survival curves, one per race.

    Kaplan-Meier is the right tool here specifically because most units are
    still alive when the log ends. Those are censored observations, not
    missing data -- "arrived 200 days ago and still going" is real evidence
    about survival, and a naive mean-lifespan-of-the-dead would throw it
    away and report a far grimmer fort than the truth.
    """
    if survival is None or survival.empty:
        return None

    # Only those who came to stay: for anyone else "no death logged" is not
    # evidence of being alive. See ingest._belongs_to_fort.
    passing = 0
    if "resident" in survival:
        passing = int((~survival["resident"].astype(bool)).sum())
        survival = survival[survival["resident"].astype(bool)]
        if survival.empty:
            return None

    try:
        from lifelines import KaplanMeierFitter
    except ImportError:
        return ChartData("lines", "Survival by race", "days", "surviving",
                         note="lifelines is not installed (pip install -r requirements.txt)")

    series = []
    skipped = 0
    grouped = survival.groupby(
        survival.apply(lambda r: _group_label(r.get("race_name"), r.get("race")), axis=1)
    )

    for label, group in grouped:
        if len(group) < MIN_UNITS_PER_CURVE:
            skipped += 1
            continue
        fitter = KaplanMeierFitter()
        fitter.fit(
            group["duration"] / TICKS_PER_DAY,
            event_observed=group["observed"],
            label=label,
        )
        function = fitter.survival_function_
        series.append({
            # `key` is what a picker ticks and what a colour is assigned to,
            # so it is the race itself -- `label` carries the count and would
            # change the moment another llama arrives, which would re-key and
            # therefore recolour a race for no reason a reader can see.
            "key": label,
            "name": label,
            "n": len(group),
            "label": f"{label} (n={len(group)})",
            "x": [float(v) for v in function.index],
            "y": [float(v) for v in function.iloc[:, 0]],
        })

    # Biggest cohort first. The order is the order the picker lists races in
    # and the order colours are handed out in, and "most units tracked" is
    # the only ranking that means anything before you know what you're
    # looking for. groupby returns alphabetical, which puts alpaca above
    # dwarf on a dwarf fortress.
    series.sort(key=lambda s: (-s["n"], s["key"]))

    if not series:
        return ChartData(
            "lines", "Survival by race", "days since arrival", "fraction surviving",
            note=(
                f"No race has {MIN_UNITS_PER_CURVE}+ tracked units yet. "
                "Survival only counts units whose arrival was logged, so this "
                "fills in as the fort runs longer."
            ),
        )

    notes = []
    if skipped:
        notes.append(f"{skipped} {'race' if skipped == 1 else 'races'} hidden: "
                     f"fewer than {MIN_UNITS_PER_CURVE} tracked units.")
    if passing:
        notes.append(f"{passing} visitors, ghosts and wild creatures left out: "
                     "the log never sees them leave.")

    longest = max(s["x"][-1] for s in series)
    years = int(longest // DAYS_PER_YEAR)
    x_label, x_ticks = "days since arrival", None
    if years >= 1:
        x_label = "years since arrival"
        x_ticks = _thinned([(y * DAYS_PER_YEAR, str(y)) for y in range(years + 1)])
    return ChartData("lines", "Survival by race", x_label,
                     "still alive", series=series, note="  ".join(notes) or None,
                     picker="races", y_range=(0, 1.02), x_ticks=x_ticks,
                     y_ticks=[(q / 4, f"{q * 25}%") for q in range(5)])


# A fort can produce a lot of distinct causes. `death_type` has 55 values;
# 46 of them are reachable in fortress mode once worldgen-only executions
# and the four DF marks "does not happen anymore?" are excluded, and
# classify_death adds wounds/butchered/starvation/unrecorded on top. Most
# are exotic (boil, condense, encase_lava), but a long fort will still
# accumulate a tail of one-death causes.
#
# The cap outlived the reason it was introduced with. Vertical bars made
# width grow as `12 + len(labels) * (widest + 2)`, so an uncapped cause
# chart panned off the screen; horizontal bars put the labels on the y axis
# and that cost went away. What remains is height, at roughly two rows per
# bar, and a chart past a dozen bars stops being a shape you take in at a
# glance and becomes a table drawn in blocks.
MAX_CAUSE_BARS = 12


def _cap_with_other(counts, limit):
    """Keep the largest `limit - 1` entries; sum the rest into "other".

    Returns (counts, folded_count).

    Deliberately NOT `.head(n)`, which is what deaths_by_race does. Dropping
    the tail is fine for races -- nobody reads that chart as a census -- but
    this chart exists to account for every death, and bars that silently
    stop summing to the death count would misreport the fort. Folding keeps
    the total honest and still bounds the width.
    """
    if len(counts) <= limit:
        return counts, 0

    head = counts.iloc[:limit - 1]
    tail = counts.iloc[limit - 1:]
    # Appended last rather than sorted into place: "other" is a bucket, not
    # a cause, and readers scan a bar chart left to right expecting the
    # ranking to be real.
    capped = head.copy()
    capped["other"] = int(tail.sum())
    return capped, len(tail)


# Prose for each token schema.classify_death can return. Kept here rather
# than in the classifier so the wording stays a presentation choice.
_CAUSE_LABELS = {
    "wounds": "killed by wounds",
    "butchered": "butchered",
    "starvation": "starvation",
    schema.UNRECORDED_DEATH: "no cause recorded",
}


def deaths_by_cause(dataframes, survival):
    """What actually kills things in this fort.

    This used to read `cause` straight off the row and bucket everything
    else as "unknown", which produced one bar taller than all the others
    combined -- 586 of 614 on a real fort. That bar was a lie of omission:
    DF simply doesn't assign a cause code to death by wounds, and 489 of
    those deaths knew exactly who did the killing. Grouping now goes
    through schema.classify_death so the chart says the same thing the
    account beside it does.
    """
    deaths = dataframes.get("deaths")
    if deaths is None or deaths.empty:
        return None
    if "cause" not in deaths and "autopsy" not in deaths:
        return None

    tokens = deaths.apply(
        lambda row: schema.classify_death(row.to_dict()), axis=1
    )
    counts = tokens.value_counts()

    # Counted before any capping, so the note below reports the fort rather
    # than the part of it that fit on screen.
    unrecorded = int(counts.get(schema.UNRECORDED_DEATH, 0))
    total = int(counts.sum())

    counts, folded = _cap_with_other(counts, MAX_CAUSE_BARS)
    labels = [
        _CAUSE_LABELS.get(c, str(c).replace("_", " ").lower())
        for c in counts.index
    ]
    values = [int(v) for v in counts.values]

    notes = []
    if unrecorded and unrecorded / total > 0.25:
        # Still worth surfacing, but it now means what it says: these are
        # deaths with no cause, no killer, no wounds and no slaughter mark
        # -- a genuinely empty record, not DF declining to name a cause.
        notes.append(
            f"{unrecorded} of {total} deaths left no trace at all — "
            "no cause, killer, wounds or slaughter mark."
        )
    if folded:
        notes.append(f"{folded} rarer causes grouped as 'other'.")
    # Horizontal: "killed by wounds" and "no cause recorded" are phrases,
    # and a phrase under a vertical bar is either turned on its side or
    # paid for in columns. See ChartData.orientation.
    return ChartData("bars", "Deaths by cause", "deaths", "cause",
                     labels=labels, values=values,
                     note=" ".join(notes) or None,
                     orientation="horizontal")


def deaths_by_race(dataframes, survival):
    """Who is doing the dying -- separates a dangerous fort from a fort
    that merely borders a lot of wildlife."""
    deaths = dataframes.get("deaths")
    if deaths is None or deaths.empty:
        return None

    labels_series = deaths.apply(
        lambda r: _group_label(r.get("race_name"), r.get("race")), axis=1
    )
    counts = labels_series.value_counts()
    rarer = len(counts) - 12
    counts = counts.head(12)
    # Horizontal, like deaths_by_cause: "cave crocodile" and "forgotten
    # beast" are what DF calls things, and they read beside a bar rather
    # than under one.
    return ChartData("bars", "Deaths by race", "deaths", "race",
                     labels=[str(i) for i in counts.index],
                     values=[int(v) for v in counts.values],
                     note=(f"{rarer} rarer {'race' if rarer == 1 else 'races'} "
                           "not shown." if rarer > 0 else None),
                     orientation="horizontal")


def population_over_time(dataframes, survival):
    """The fort's own population count over the log's span."""
    population = dataframes.get("population_change")
    if population is None or population.empty or "population" not in population:
        return None

    frame = population.copy()
    frame["absolute_tick"] = frame["year"] * TICKS_PER_YEAR + frame["tick"]
    frame = frame.sort_values("absolute_tick")
    origin = _log_start_tick(dataframes) or 0
    y_range, y_ticks = _count_axis(frame["population"].max())
    last_day = float(frame["absolute_tick"].max() - origin) / TICKS_PER_DAY
    return ChartData(
        "lines", "Population over time", "year", "dwarves",
        says=_population_says(frame, _fort_plural(dataframes, survival)),
        y_range=y_range, y_ticks=y_ticks,
        x_ticks=_calendar_ticks(origin, last_day),
        series=[{
            "key": "population",
            "label": "population",
            # Days since the log begins, NOT since worldgen. An absolute
            # tick counts from year 0, so this axis used to run 38,151 to
            # 39,995 -- true, unreadable, and about the world rather than
            # the fort. See _log_start_tick.
            "x": [float(t - origin) / TICKS_PER_DAY
                  for t in frame["absolute_tick"]],
            "y": [float(p) for p in frame["population"]],
        }],
    )

def _log_start_tick(dataframes):
    """The earliest absolute tick anywhere in the log, or None if empty.

    Every event type carries year/tick from the shared envelope, so this
    works without caring which event types a given log happens to have.
    """
    starts = []
    for frame in dataframes.values():
        if frame is None or frame.empty:
            continue
        if "year" not in frame or "tick" not in frame:
            continue
        starts.append(int((frame["year"] * TICKS_PER_YEAR + frame["tick"]).min()))
    return min(starts) if starts else None


def artifacts_over_time(dataframes, survival):
    """Running total of artifacts the fort has produced.

    Cumulative rather than a per-year count, because artifacts are rare
    enough that per-year bars are mostly empty and read as "nothing
    happened" rather than "this is a rare event". A total that only ever
    climbs shows both the pace and the tally in one line.

    Drawn as a staircase -- two points per artifact, at the old total and
    the new one -- since an artifact appears at an instant. Joining the
    points directly would slope between them and imply the fort was
    slowly accruing a crown.

    Uses artifact_creation, not made_artifact: they are two records of the
    same event (the structured item hook and DF's announcement text), so
    counting both would double every artifact.
    """
    artifacts = dataframes.get("artifact_creation")
    if artifacts is None or artifacts.empty:
        return None

    frame = artifacts.copy()
    frame["absolute_tick"] = frame["year"] * TICKS_PER_YEAR + frame["tick"]
    frame = frame.sort_values("absolute_tick")

    x, y = [], []
    # Anchor at the log's own start so a fort with one artifact still draws
    # a line with a visible step, rather than a single stranded dot. Skipped
    # when the first artifact IS the earliest thing logged, which would
    # otherwise emit two identical points and read as a glitch later.
    #
    # That same start is the axis origin: days are counted from the log, not
    # from worldgen, or the axis would describe the world's age instead of
    # the fort's life (see population_over_time).
    start_tick = _log_start_tick(dataframes)
    origin = start_tick or 0
    first_tick = int(frame["absolute_tick"].iloc[0])
    if start_tick is not None and start_tick < first_tick:
        x.append(0.0)
        y.append(0.0)

    for count, tick in enumerate(frame["absolute_tick"]):
        day = float(tick - origin) / TICKS_PER_DAY
        x.extend([day, day])
        y.extend([float(count), float(count + 1)])

    total = len(frame)
    # The total lives in the caption rather than in a series label: a single
    # line needs no legend (the title names it), and plotext would have drawn
    # one inside the plot to say it.
    if total < MIN_ARTIFACTS_FOR_PACE:
        note = (
            f"Only {total} artifact(s) so far — this shows when they happened, "
            "not yet a rate worth reading a trend into."
        )
    else:
        note = f"{total} artifacts made so far."

    y_range, y_ticks = _count_axis(total)
    first, latest = int(frame["year"].iloc[0]), int(frame["year"].iloc[-1])
    says = (f"One artifact made, {phrasing.in_year(first)}." if total == 1
            else f"{total} artifacts made, all {phrasing.in_year(first)}." if first == latest
            else f"{total} artifacts made, the first {phrasing.in_year(first)} "
                 f"and the latest {phrasing.in_year(latest)}.")
    return ChartData("lines", "Artifacts over time", "year", "artifacts",
                     says=says,
                     y_range=y_range, y_ticks=y_ticks,
                     x_ticks=_calendar_ticks(origin, x[-1]),
                     series=[{"key": "artifacts", "label": "artifacts",
                              "x": x, "y": y}],
                     note=note)


def deaths_per_season(dataframes, survival):
    """How many deaths happen in each season, pooled across the log.

    Calendar order, not frequency order like deaths_by_cause: causes have
    no natural sequence so ranking them IS the story, whereas seasons do,
    and the shape across that sequence is what's worth reading.

    Seasons with no deaths are kept at zero rather than dropped -- a
    quiet summer is a fact about the fort, and omitting the bar would
    make three deadly seasons look like a continuous massacre.
    """
    deaths = dataframes.get("deaths")
    if deaths is None or deaths.empty or "season" not in deaths:
        return None

    counts = deaths["season"].fillna("unknown").value_counts()

    # Look each season's count up BY NAME. Building labels and values as
    # two independently-ordered lists lets them drift out of alignment,
    # which mislabels every bar without failing.
    labels = list(SEASON_ORDER)
    values = [int(counts.get(season, 0)) for season in SEASON_ORDER]

    # Deaths whose season didn't parse aren't one of the four, so they'd
    # vanish from a chart keyed strictly to the calendar. Shown only when
    # they exist, so a clean log isn't cluttered with an empty category.
    unknown = int(counts.get("unknown", 0))
    note = None
    if unknown:
        labels.append("unknown")
        values.append(unknown)
        note = f"{unknown} death(s) have no season recorded."

    total_years = deaths["year"].nunique()
    if total_years < 2:
        # Pooling by season answers "which time of year is dangerous
        # here", which needs several years of it before it means much.
        note = ((note + "  ") if note else "") + (
            f"Only {total_years} year(s) logged — this is closer to a "
            "timeline than a seasonal pattern so far."
        )

    y_range, y_ticks = _count_axis(max(values))
    return ChartData("bars", "Deaths per season", "season", "deaths",
                     labels=labels, values=values, note=note,
                     y_range=y_range, y_ticks=y_ticks)


# Eight categorical hues, in a fixed order, stepped for a dark surface and
# validated as a set against this app's own background (#14100c): every hue
# inside the L 0.48-0.67 band, chroma >= 0.1, worst adjacent colour-blind
# separation dE 8.4, worst normal-vision separation dE 19.3, all >= 3:1
# contrast. RGB tuples because that is what plotext takes.
#
# Order is fixed and slots are handed out by ENTITY, never by rank -- see
# app.ChartPanel._colour_for. A palette cycled by position repaints the races
# you kept every time you untick one, which quietly invalidates the
# comparison the reader was in the middle of making.
SERIES_COLOURS = [
    (57, 135, 229),    # blue
    (217, 89, 38),     # orange
    (25, 158, 112),    # aqua
    (201, 133, 0),     # yellow
    (213, 81, 129),    # magenta
    (0, 131, 0),       # green
    (144, 133, 233),   # violet
    (230, 103, 103),   # red
]


# Fewer days than this and the line is a dash that says nothing.
MIN_WEALTH_DAYS = 7

# Points a wealth line keeps. It gains one a day, 336 a year, and no surface
# has room for more than this.
MOST_WEALTH_POINTS = 400

# DF's name for each part, and ours. They add up to its `total` exactly.
WEALTH_PARTS = [("furniture", "furniture"), ("armor", "armor"),
                ("architecture", "architecture"), ("weapons", "weapons"),
                ("displayed", "on display"), ("held", "held or worn"),
                ("other", "other objects")]


def evenly(rows, most):
    """At most `most` of `rows`, evenly spaced, always with first and last."""
    if len(rows) <= most:
        return rows
    step = (len(rows) - 1) / (most - 1)
    return [rows[round(i * step)] for i in range(most)]


def wealth_readings(dataframes):
    """[{at, year, total, <parts>, heads}], oldest first, or [] for too few days.

    Shared with the Engraving's scene, so both start on the same day. A total
    of 0 is DF not having counted yet, not a poor fort. `heads` is the census
    of the same tick, None where there was none.
    """
    frame = dataframes.get("fort_wealth")
    if frame is None or frame.empty or "total" not in frame:
        return []
    census = dataframes.get("citizen_census")
    heads = {}
    if census is not None and not census.empty and "population" in census:
        heads = {int(y) * TICKS_PER_YEAR + int(t): int(p) for y, t, p in zip(
            census["year"], census["tick"], census["population"]) if p == p}
    found = {}
    for row in frame.to_dict("records"):
        if not row["total"] > 0:  # NaN is not > 0 either
            continue
        at = int(row["year"]) * TICKS_PER_YEAR + int(row["tick"])
        parts = {key: row.get(key) for key, _label in WEALTH_PARTS}
        found[at] = {"at": at, "year": int(row["year"]), "total": int(row["total"]),
                     "heads": heads.get(at),
                     **{key: int(v) if v is not None and v == v else 0
                        for key, v in parts.items()}}
    rows = [found[at] for at in sorted(found)]
    days = {row["at"] // TICKS_PER_DAY for row in rows}
    return rows if len(days) >= MIN_WEALTH_DAYS else []


def day_words(at, after=None):
    """"day 2, spring 119"; only "day 12" when `after` is in the same season."""
    def season(tick):
        return tick // (TICKS_PER_YEAR // 4)

    day = f"day {at % (TICKS_PER_YEAR // 4) // TICKS_PER_DAY + 1}"
    if after is not None and season(after) == season(at):
        return day
    return f"{day}, {SEASON_ORDER[season(at) % 4]} {at // TICKS_PER_YEAR}"


def _short(value):
    """1203737 as "1.2M", for a list with six columns to spare."""
    for size, letter in ((10 ** 6, "M"), (10 ** 3, "K")):
        if value >= size:
            count = value / size
            return f"{count:.1f}{letter}" if count < 10 else f"{count:.0f}{letter}"
    return str(value)


def wealth_over_time(dataframes, survival):
    """What the fort is worth, in all and for each of its own, and in what.

    Its days are counted from the first reading, not from the log's start
    like the other lines: wealth is only logged since logger 18, and a week
    of it at the end of six years would be one column wide.
    """
    rows = wealth_readings(dataframes)
    if not rows:
        return None
    race = _fort_race(dataframes, survival) or "dwarf"
    origin, end = rows[0]["at"], rows[-1]["at"]
    last_day = (end - origin) / TICKS_PER_DAY
    x_ticks = _calendar_ticks(origin, last_day)
    if not x_ticks or len(x_ticks) < 2:
        x_ticks = [(0, day_words(origin)), (last_day, day_words(end, origin))]
    named = [("total", "total")] + sorted(
        ((key, label) for key, label in WEALTH_PARTS
         if any(row[key] for row in rows)),
        key=lambda part: -rows[-1][part[0]])
    counted = [row for row in rows if row["heads"]]

    def reading(view, title, rows, value, says, other=None):
        rows = evenly(rows, MOST_WEALTH_POINTS)
        x = [round((row["at"] - origin) / TICKS_PER_DAY, 2) for row in rows]
        series = [{"key": key, "label": label, "name": label, "x": x,
                   "y": [value(row, key) for row in rows],
                   "tail": _short(value(rows[-1], key))} for key, label in named]
        y_range, y_ticks = _count_axis(max(max(s["y"]) for s in series))
        return ChartData(
            "lines", title, "", "worth", series=series, picker="kinds",
            y_range=y_range, y_ticks=y_ticks, x_ticks=x_ticks, says=says,
            note=f"Counted once a day, from {day_words(origin)}.",
            start=origin / TICKS_PER_DAY, view=view, other=other, refit=True)

    says = f"The fort is worth {rows[-1]['total']:,} in all"
    each = None
    if counted:
        last = counted[-1]
        # The newest day with a head count, which is the newest day.
        if last is rows[-1]:
            says += f", {round(last['total'] / last['heads']):,} for each {race}"
        each = reading(f"per {race}", f"Wealth for each {race}", counted,
                       lambda row, key: round(row[key] / row["heads"]), says + ".")
    whole = reading("in all", "Wealth", rows, lambda row, key: row[key],
                    says + ".", each)
    if each is not None:
        each.other = whole
    return whole


# The open slot. Order here is the order of the tabs in the UI, and `key`
# is what the UI names its widgets after -- so it has to stay a valid
# Textual id: letters, digits, dashes, no spaces.
#
# The middle field is the tab's label. Short on purpose: six of these sit
# in one row of tabs, and "Deaths per season" spends the width that keeps
# the row from wrapping. The chart's own title inside the plot is the long
# form and says which deaths.
CHARTS = [
    ("survival", "Survival", survival_by_race),
    ("causes", "Causes", deaths_by_cause),
    ("victims", "Victims", deaths_by_race),
    ("population", "Population", population_over_time),
    ("seasons", "Seasons", deaths_per_season),
    ("artifacts", "Artifacts", artifacts_over_time),
    ("wealth", "Wealth", wealth_over_time),
]

# Charts whose tab is not shown until they can be drawn. Every log written
# before logger 18 would otherwise carry a tab that can never fill.
HIDDEN_UNTIL_DRAWN = {"wealth"}


def build_all(dataframes, survival):
    """Every chart in CHARTS, keyed, with None for the ones that have no data.

    Keyed rather than a bare list, and keeping the Nones, because the UI now
    holds one tab per registry entry and has to be able to say WHICH chart
    has nothing to draw. A list of only the charts that built would leave
    the tabs guessing, and a fort with no artifacts yet would silently shift
    every tab after it onto the wrong chart.
    """
    built = {}
    fort = _fort_race(dataframes, survival)
    plurals = _plurals(dataframes, survival)
    for key, _title, builder in CHARTS:
        try:
            chart = builder(dataframes, survival)
            if chart is not None and chart.says is None and key in _SAYS:
                chart.says = _SAYS[key](chart, fort, plurals)
            built[key] = chart
        except Exception as error:  # a broken chart shouldn't kill the view
            built[key] = ChartData("bars", getattr(builder, "__name__", "chart"),
                                   "", "", note=f"could not be built: {error}")
    return built


# ---------------------------------------------------------- what each one says
#
# The rules, from IMPLEMENTED.md phase 34: a ratio a person would say aloud, then the
# exact count behind it; the denominator always there; never a bare
# percentage, only one in brackets beside a word; one sentence, a second only
# for a contrast that changes the reading.

_NUMBER = ["no", "one", "two", "three", "four", "five", "six", "seven",
           "eight", "nine", "ten"]

# Spaced at most 0.1 apart, so the nearest one is never more than 0.05 off;
# past 0.02 off it is said with "about".
_FRACTIONS = [(1, 10), (1, 5), (1, 4), (3, 10), (1, 3), (2, 5), (1, 2),
              (3, 5), (2, 3), (7, 10), (3, 4), (4, 5), (9, 10)]


def share(fraction, one, many):
    """(phrase, plural) for a share of a group, said as a person would.

    `one` and `many` are the noun: "death"/"deaths". The phrase is lower
    case and has no verb; `plural` says whether its verb takes "were".
    0.7 is ("seven deaths in ten", True), 0.5 ("half the deaths", True),
    0.97 ("nearly every death", False).
    """
    if fraction >= 1:
        return f"every {one}", False
    if fraction >= .95:
        return f"nearly every {one}", False
    if fraction <= 0:
        return f"no {one}", False
    if fraction < .07:
        return f"hardly any {many}", True
    a, b = min(_FRACTIONS, key=lambda f: abs(fraction - f[0] / f[1]))
    about = "about " if abs(fraction - a / b) > .02 else ""
    if (a, b) == (1, 2):
        return f"{about}half the {many}", True
    return (f"{about}{_NUMBER[a]} {one if a == 1 else many} in {_NUMBER[b]}",
            a != 1)


def _sentence(text):
    return text[0].upper() + text[1:]


def _fort_race(dataframes, survival):
    """The race the fort's citizens are, or None.

    Its residents are not all citizens: a fort the logger joined late had 18
    llamas arrive and 8 dwarves. They are asked only where no citizen arrived.
    """
    came = dataframes.get("arrivals")
    if came is not None and "is_citizen" in came and "race_name" in came:
        names = came.loc[came["is_citizen"].eq(True), "race_name"].dropna()
        if not names.empty:
            return str(names.mode().iloc[0])
    if survival is None or survival.empty or "race_name" not in survival:
        return None
    residents = survival
    if "resident" in survival:
        residents = survival[survival["resident"].astype(bool)]
    names = residents["race_name"].dropna()
    return str(names.mode().iloc[0]) if not names.empty else None


def _plurals(dataframes, survival):
    """race name -> DF's own plural, where a raws dump supplied one."""
    found = {}
    for frame in (dataframes.get("deaths"), survival):
        if frame is None or frame.empty:
            continue
        if "race_name" in frame and "race_name_plural" in frame:
            for name, plural in zip(frame["race_name"], frame["race_name_plural"]):
                if name and plural and str(plural) != "nan":
                    found[str(name)] = str(plural)
    return found


def _plural(name, plurals):
    return plurals.get(name) or phrasing.pluralize(name)


def _fort_plural(dataframes, survival):
    fort = _fort_race(dataframes, survival)
    return _plural(fort, _plurals(dataframes, survival)) if fort else "dwarves"


def _survival_at(series, day):
    """A Kaplan-Meier curve's value on `day`, or None past where it was seen."""
    if not series["x"] or day > series["x"][-1]:
        return None
    value = series["y"][0]
    for x, y in zip(series["x"], series["y"]):
        if x > day:
            break
        value = y
    return value


def _years_later(years):
    return "a year later" if years == 1 else f"{_NUMBER[years]} years later"


def _survival_says(chart, fort, plurals):
    if not chart.series:
        return None
    own = next((s for s in chart.series if s["key"] == fort), chart.series[0])
    name = own["key"]
    years = min(4, int(own["x"][-1] // DAYS_PER_YEAR))
    if years < 1:
        return (f"{own['n']} {_plural(name, plurals)} tracked, none of them for a "
                "year yet: too soon to say how long they last.")
    day = years * DAYS_PER_YEAR
    alive = _survival_at(own, day)
    many = _plural(name, plurals)
    said = _lasted(alive, name, many, _years_later(years))
    # The contrast: whichever other race, seen that long, lasted most
    # differently. Only when the gap would change how the first line reads,
    # and said as better or worse, so the reader knows why it is there.
    others = [(abs(v - alive), s, v) for s in chart.series if s is not own
              for v in [_survival_at(s, day)] if v is not None]
    if others:
        gap, other, value = max(others, key=lambda o: (o[0], o[1]["n"]))
        if gap >= .25:
            said += (f" {_sentence(_plural(other['key'], plurals))} fared far "
                     f"{'better' if value > alive else 'worse'}: {_how_many(value)}.")
    return said


def _ratio(fraction):
    """(a, b, about) for the nearest of _FRACTIONS, or None past either end."""
    if fraction >= .95 or fraction < .07:
        return None
    a, b = min(_FRACTIONS, key=lambda f: abs(fraction - f[0] / f[1]))
    return a, b, abs(fraction - a / b) > .02


def _lasted(fraction, one, many, when):
    """A share of a race said whole: "Of every three dwarves who came here,
    two were still alive four years later." A bare "two dwarves in three
    were alive" read as a count of dwarves, not as a share of them."""
    tail = f"still alive {when}."
    if fraction >= 1:
        return f"Every {one} who came here was {tail}"
    if fraction >= .95:
        return f"Nearly every {one} who came here was {tail}"
    if fraction < .07:
        return f"Hardly any {many} who came here were {tail}"
    a, b, about = _ratio(fraction)
    about = "about " if about else ""
    if (a, b) == (1, 2):
        return _sentence(f"{about}half the {many} who came here were {tail}")
    return (f"Of every {_NUMBER[b]} {many} who came here, {about}{_NUMBER[a]} "
            f"{'was' if a == 1 else 'were'} {tail}")


def _how_many(fraction):
    """The contrast's own share, as "nearly all of them did"."""
    if fraction >= 1:
        return "all of them did"
    if fraction >= .95:
        return "nearly all of them did"
    if fraction < .07:
        return "hardly any of them did"
    a, b, about = _ratio(fraction)
    if (a, b) == (1, 2):
        return f"{'about ' if about else ''}half of them did"
    return f"{'about ' if about else ''}{_NUMBER[a]} in {_NUMBER[b]} did"


# How each cause reads after "Seven deaths in ten". {be} is "were" or "was".
_CAUSE_SAYS = {
    "killed by wounds": "{be} from wounds",
    "struck down": "{be} struck down at once",
    "no cause recorded": "left no cause on record",
    "bleed": "{be} from bleeding",
    "butchered": "{be} butchered",
    "trap": "{be} in traps",
    "drown": "{be} by drowning",
    "old age": "{be} of old age",
}


def _causes_says(chart, fort, plurals):
    total = sum(chart.values)
    pairs = [(label, value) for label, value in zip(chart.labels, chart.values)
             if label != "other"]
    if not total or not pairs:
        return None
    label, value = pairs[0]
    phrase, plural = share(value / total, "death", "deaths")
    how = _CAUSE_SAYS.get(label, "{be} from " + label)
    return (f"{_sentence(phrase)} {how.format(be='were' if plural else 'was')}: "
            f"{value:,} of {total:,}.")


def _victims_says(chart, fort, plurals):
    if not chart.labels:
        return None
    top, most = chart.labels[0], chart.values[0]
    # The bar called "other" is not a race that can win or tie.
    tied = [race for race, n in zip(chart.labels, chart.values)
            if n == most and race != "other"]
    tied.sort(key=lambda race: race != fort)
    if len(tied) > 3:
        return (f"{_sentence(_NUMBER[len(tied)] if len(tied) <= 10 else str(len(tied)))} kinds of creature died here "
                f"equally often: {most:,} of each.")
    if top == fort and len(tied) < 2:
        return (f"{_sentence(_plural(fort, plurals))} died here more than "
                f"anything else: {most:,}.")
    said = f"More {_plural(top, plurals)} died here than anything else: {most:,}"
    if len(tied) > 1:
        said = (f"{_sentence(phrasing.join([_plural(race, plurals) for race in tied]))} "
                f"died here more than anything else: {most:,} of each")
    if fort in chart.labels and fort not in tied:
        said += (f", against {chart.values[chart.labels.index(fort)]:,} "
                 f"{_plural(fort, plurals)}")
    return said + "."


def _seasons_says(chart, fort, plurals):
    pairs = [(label, value) for label, value in zip(chart.labels, chart.values)
             if label in SEASON_ORDER]
    total = sum(value for _label, value in pairs)
    if not total:
        return None
    season, most = max(pairs, key=lambda p: p[1])
    if total < 5:
        return f"{total} death{'' if total == 1 else 's'} so far, {most} in {season}."
    if most / total < .4:
        return (f"Deaths came all year round; the most, {most:,} of {total:,}, "
                f"in {season}.")
    phrase, _plural_verb = share(most / total, "death", "deaths")
    return f"{_sentence(phrase)} came in {season}: {most:,} of {total:,}."


def _population_says(frame, plural):
    """"59 dwarves now. It fell to 17 in 114 and was back to 58 by 116.\""""
    counts = [int(p) for p in frame["population"]]
    years = [int(y) for y in frame["year"]]
    now = counts[-1]
    low = min(range(len(counts)), key=lambda i: (counts[i], i))
    before = max(counts[:low + 1])
    if counts[low] <= before * .6 and before - counts[low] >= 5:
        said = f"{now} {plural} now. It fell to {counts[low]} {phrasing.in_year(years[low])}"
        back = next((i for i in range(low, len(counts))
                     if counts[i] >= before * .9), None)
        return said + (f" and was back to {counts[back]} by {phrasing.year_of(years[back])}."
                       if back is not None else ".")
    peak = max(range(len(counts)), key=lambda i: (counts[i], -i))
    if counts[peak] == now:
        return f"{now} {plural} now, the most it has held."
    return f"{now} {plural} now; at most {counts[peak]}, {phrasing.in_year(years[peak])}."


_SAYS = {"survival": _survival_says, "causes": _causes_says,
         "victims": _victims_says, "seasons": _seasons_says}
