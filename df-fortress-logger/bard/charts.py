"""Mode (b) -- the data view.

Computes chart-ready series; it does not draw anything. Rendering is the
UI's job (app.py draws these with plotext, inside the terminal), which
keeps the same computations reusable from
analysis/notebooks/exploration.ipynb with plotly for deeper work.

Charts are registered in CHARTS rather than hard-coded into the UI, per
plan.md's "open slot, not a fixed pair" note -- adding a chart is adding a
builder function and one registry entry, with no UI changes.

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
    """

    def __init__(self, kind, title, x_label, y_label, series=None,
                 labels=None, values=None, note=None):
        self.kind = kind
        self.title = title
        self.x_label = x_label
        self.y_label = y_label
        self.series = series or []
        self.labels = labels or []
        self.values = values or []
        self.note = note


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
            "label": f"{label} (n={len(group)})",
            "x": [float(v) for v in function.index],
            "y": [float(v) for v in function.iloc[:, 0]],
        })

    if not series:
        return ChartData(
            "lines", "Survival by race", "days since arrival", "fraction surviving",
            note=(
                f"No race has {MIN_UNITS_PER_CURVE}+ tracked units yet. "
                "Survival only counts units whose arrival was logged, so this "
                "fills in as the fort runs longer."
            ),
        )

    note = None
    if skipped:
        note = f"{skipped} race(s) hidden: fewer than {MIN_UNITS_PER_CURVE} tracked units."
    return ChartData("lines", "Survival by race", "days since arrival",
                     "fraction surviving", series=series, note=note)


# A fort can produce a lot of distinct causes. `death_type` has 55 values;
# 46 of them are reachable in fortress mode once worldgen-only executions
# and the four DF marks "does not happen anymore?" are excluded, and
# classify_death adds wounds/butchered/starvation/unrecorded on top. Most
# are exotic (boil, condense, encase_lava), but a long fort will still
# accumulate a tail of one-death causes.
#
# That matters because app.py sizes a bar chart as
# `12 + len(labels) * (widest + 2)` -- width grows linearly with the number
# of bars, so an uncapped cause chart gets unreadable rather than dense.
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
    return ChartData("bars", "Deaths by cause", "cause", "deaths",
                     labels=labels, values=values,
                     note=" ".join(notes) or None)


def deaths_by_race(dataframes, survival):
    """Who is doing the dying -- separates a dangerous fort from a fort
    that merely borders a lot of wildlife."""
    deaths = dataframes.get("deaths")
    if deaths is None or deaths.empty:
        return None

    labels_series = deaths.apply(
        lambda r: _group_label(r.get("race_name"), r.get("race")), axis=1
    )
    counts = labels_series.value_counts().head(12)
    return ChartData("bars", "Deaths by race", "race", "deaths",
                     labels=[str(i) for i in counts.index],
                     values=[int(v) for v in counts.values])


def population_over_time(dataframes, survival):
    """The fort's own population count over the log's span."""
    population = dataframes.get("population_change")
    if population is None or population.empty or "population" not in population:
        return None

    frame = population.copy()
    frame["absolute_tick"] = frame["year"] * TICKS_PER_YEAR + frame["tick"]
    frame = frame.sort_values("absolute_tick")
    return ChartData(
        "lines", "Population over time", "days", "dwarves",
        series=[{
            "label": "population",
            "x": [float(t) / TICKS_PER_DAY for t in frame["absolute_tick"]],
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
    start_tick = _log_start_tick(dataframes)
    first_tick = int(frame["absolute_tick"].iloc[0])
    if start_tick is not None and start_tick < first_tick:
        x.append(float(start_tick) / TICKS_PER_DAY)
        y.append(0.0)

    for count, tick in enumerate(frame["absolute_tick"]):
        day = float(tick) / TICKS_PER_DAY
        x.extend([day, day])
        y.extend([float(count), float(count + 1)])

    total = len(frame)
    note = None
    if total < MIN_ARTIFACTS_FOR_PACE:
        note = (
            f"Only {total} artifact(s) so far — this shows when they happened, "
            "not yet a rate worth reading a trend into."
        )

    return ChartData("lines", "Artifacts over time", "days", "artifacts",
                     series=[{"label": f"artifacts (total {total})", "x": x, "y": y}],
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

    return ChartData("bars", "Deaths per season", "season", "deaths",
                     labels=labels, values=values, note=note)


# The open slot. Order here is the order shown in the UI.
CHARTS = [
    ("survival", survival_by_race),
    ("causes", deaths_by_cause),
    ("victims", deaths_by_race),
    ("population", population_over_time),
    ("season deaths", deaths_per_season),
    ("artifacts", artifacts_over_time),
]


def build_all(dataframes, survival):
    """Every chart that has data, as a list of ChartData."""
    built = []
    for _key, builder in CHARTS:
        try:
            chart = builder(dataframes, survival)
        except Exception as error:  # a broken chart shouldn't kill the view
            chart = ChartData("bars", getattr(builder, "__name__", "chart"),
                              "", "", note=f"could not be built: {error}")
        if chart is not None:
            built.append(chart)
    return built
