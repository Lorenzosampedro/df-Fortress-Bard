"""Mode (b) -- the data view.

Computes chart-ready series; it does not draw anything. Rendering is the
UI's job (app.py draws these with plotext, inside the terminal), which
keeps the same computations reusable from
analysis/notebooks/exploration.ipynb with plotly for deeper work.

Charts are registered in CHARTS rather than hard-coded into the UI, per
plan.md's "open slot, not a fixed pair" note -- adding a chart is adding a
builder function and one registry entry, with no UI changes. The UI builds
its tab row from that registry too, so a new entry arrives as a new tab.

Every builder takes the dict of dataframes from ingest.load_sessions()
plus the survival table, and returns either a Series spec or None when
there isn't enough data (a chart that can't be drawn should say so, not
crash or draw an empty box).
"""

from analysis import schema
from analysis.ingest import TICKS_PER_YEAR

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
                 picker=None, y_range=None, x_ticks=None, y_ticks=None):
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
    return ChartData("lines", "Artifacts over time", "year", "artifacts",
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
]


def build_all(dataframes, survival):
    """Every chart in CHARTS, keyed, with None for the ones that have no data.

    Keyed rather than a bare list, and keeping the Nones, because the UI now
    holds one tab per registry entry and has to be able to say WHICH chart
    has nothing to draw. A list of only the charts that built would leave
    the tabs guessing, and a fort with no artifacts yet would silently shift
    every tab after it onto the wrong chart.
    """
    built = {}
    for key, _title, builder in CHARTS:
        try:
            built[key] = builder(dataframes, survival)
        except Exception as error:  # a broken chart shouldn't kill the view
            built[key] = ChartData("bars", getattr(builder, "__name__", "chart"),
                                   "", "", note=f"could not be built: {error}")
    return built
