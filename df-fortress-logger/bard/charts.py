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

from analysis.ingest import TICKS_PER_YEAR

TICKS_PER_DAY = 1200

# A Kaplan-Meier curve fitted to one or two units is noise dressed up as a
# statistic. Groups smaller than this are pooled out of the chart.
MIN_UNITS_PER_CURVE = 3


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


def deaths_by_cause(dataframes, survival):
    """What actually kills things in this fort."""
    deaths = dataframes.get("deaths")
    if deaths is None or deaths.empty or "cause" not in deaths:
        return None

    counts = deaths["cause"].fillna("unknown").value_counts()
    labels = [str(c).replace("_", " ").lower() for c in counts.index]
    values = [int(v) for v in counts.values]

    note = None
    unknown = counts.get("unknown", 0)
    if unknown and unknown / counts.sum() > 0.5:
        # Worth surfacing rather than hiding: it's a data-quality fact
        # about the log, not a fact about the fort.
        note = (
            f"{unknown} of {int(counts.sum())} deaths have no recorded cause — "
            "DF leaves death_cause unset for many non-combat deaths."
        )
    return ChartData("bars", "Deaths by cause", "cause", "deaths",
                     labels=labels, values=values, note=note)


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


# The open slot. Order here is the order shown in the UI.
CHARTS = [
    ("survival", survival_by_race),
    ("causes", deaths_by_cause),
    ("victims", deaths_by_race),
    ("population", population_over_time),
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
