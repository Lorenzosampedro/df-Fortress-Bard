"""The sentence over each chart: what it found, said as a person would say it.

Each of these fails quietly. A share rounded to the wrong fraction, a verb
that disagrees with its noun, or a denominator dropped still reads as a
sentence, so nothing raises; only the words are wrong.
"""

import pandas as pd
import pytest

from bard import charts
from bard.charts import ChartData, share


@pytest.mark.parametrize("fraction, said", [
    (464 / 664, ("seven deaths in ten", True)),
    (445 / 664, ("two deaths in three", True)),
    (.5, ("half the deaths", True)),
    (.53, ("about half the deaths", True)),
    (.97, ("nearly every death", False)),
    (1, ("every death", False)),
    (.03, ("hardly any deaths", True)),
    (.1, ("one death in ten", False)),
])
def test_a_share_is_the_fraction_a_person_would_say(fraction, said):
    assert share(fraction, "death", "deaths") == said


def test_the_causes_line_gives_the_count_behind_the_ratio():
    chart = ChartData("bars", "Deaths by cause", "deaths", "cause",
                      labels=["killed by wounds", "struck down", "other"],
                      values=[464, 196, 4])
    assert (charts._causes_says(chart, "dwarf", {})
            == "Seven deaths in ten were from wounds: 464 of 664.")


def test_other_is_never_named_as_the_leading_cause():
    chart = ChartData("bars", "", "", "", labels=["other", "trap"], values=[9, 3])
    assert "trap" in charts._causes_says(chart, "dwarf", {})


def test_the_victims_line_sets_the_enemy_against_the_forts_own():
    chart = ChartData("bars", "", "", "", labels=["olm man", "dwarf", "cat"],
                      values=[350, 82, 43])
    assert (charts._victims_says(chart, "dwarf", {})
            == "More olm men died here than anything else: 350, against 82 dwarves.")


def test_when_the_fort_itself_died_most_it_says_so():
    chart = ChartData("bars", "", "", "", labels=["dwarf", "cat"], values=[20, 3])
    assert charts._victims_says(chart, "dwarf", {}).startswith("Dwarves died here more")


def test_a_season_that_did_not_stand_out_is_not_made_to():
    chart = ChartData("bars", "", "", "", labels=charts.SEASON_ORDER,
                      values=[30, 25, 25, 20])
    assert charts._seasons_says(chart, None, {}).startswith("Deaths came all year round")


def test_the_seasons_line_names_the_deadly_one():
    chart = ChartData("bars", "", "", "", labels=charts.SEASON_ORDER,
                      values=[49, 60, 445, 110])
    assert (charts._seasons_says(chart, None, {})
            == "Two deaths in three came in autumn: 445 of 664.")


def _curve(key, n, points):
    days = charts.DAYS_PER_YEAR
    return {"key": key, "n": n, "x": [y * days for y, _ in points],
            "y": [v for _, v in points]}


def test_survival_is_read_at_four_years_and_contrasted_only_when_it_differs():
    chart = ChartData("lines", "", "", "", series=[
        _curve("dwarf", 78, [(0, 1), (1, .79), (4, .66), (5, .58)]),
        _curve("horse", 30, [(0, 1), (1, .97), (4.5, .97)]),
        _curve("cat", 10, [(0, 1), (2, .5)]),  # never seen four years: no contrast
    ])
    assert (charts._survival_says(chart, "dwarf", {})
            == "Of every three dwarves who came here, two were still alive four "
               "years later. Horses fared far better: nearly all of them did.")


@pytest.mark.parametrize("alive, said", [
    (.5, "Half the dwarves who came here were still alive a year later."),
    (.2, "Of every five dwarves who came here, one was still alive a year later."),
    (.97, "Nearly every dwarf who came here was still alive a year later."),
])
def test_survival_is_said_as_a_share_of_those_who_came(alive, said):
    assert charts._lasted(alive, "dwarf", "dwarves", "a year later") == said


def test_the_contrast_says_whether_the_other_race_did_better_or_worse():
    chart = ChartData("lines", "", "", "", series=[
        _curve("dwarf", 78, [(0, 1), (4, .9)]),
        _curve("cat", 30, [(0, 1), (4, .2)]),
    ])
    assert charts._survival_says(chart, "dwarf", {}).endswith(
        "Cats fared far worse: one in five did.")


def test_survival_draws_no_contrast_between_races_that_lasted_alike():
    chart = ChartData("lines", "", "", "", series=[
        _curve("dwarf", 78, [(0, 1), (4, .66)]),
        _curve("horse", 30, [(0, 1), (4, .7)]),
    ])
    assert "horse" not in charts._survival_says(chart, "dwarf", {})


def test_a_fort_not_a_year_old_does_not_guess_at_survival():
    chart = ChartData("lines", "", "", "", series=[_curve("dwarf", 7, [(0, 1), (.5, 1)])])
    assert "too soon" in charts._survival_says(chart, "dwarf", {})


def _heads(*pairs):
    return pd.DataFrame([{"year": y, "population": p} for y, p in pairs])


def test_population_names_the_fall_and_the_year_it_was_made_good():
    frame = _heads((113, 59), (114, 30), (114, 17), (115, 54), (116, 60), (118, 59))
    assert (charts._population_says(frame, "dwarves")
            == "59 dwarves now. It fell to 17 in 114 and was back to 54 by 115.")


def test_a_fort_that_only_grew_says_it_is_at_its_most():
    assert (charts._population_says(_heads((100, 7), (101, 20)), "dwarves")
            == "20 dwarves now, the most it has held.")


def test_a_tie_is_not_a_lead():
    """"More dogs died here than anything else: 3, against 3 dwarves.\""""
    def said(labels, values):
        return charts._victims_says(
            ChartData("bars", "", "", "", labels=labels, values=values), "dwarf", {})
    assert said(["dog", "dwarf", "yak"], [3, 3, 2]) == (
        "Dwarves and dogs died here more than anything else: 3 of each.")
    assert said(["cat", "dog", "dwarf"], [3, 3, 2]) == (
        "Cats and dogs died here more than anything else: 3 of each, against 2 dwarves.")
    assert said(["cat", "dog", "dwarf", "yak"], [1, 1, 1, 1]) == (
        "Four kinds of creature died here equally often: 1 of each.")


@pytest.mark.parametrize("year, said", [(9, "in year 9"), (99, "in year 99"), (114, "in 114")])
def test_a_young_worlds_year_is_called_one(year, said):
    frame = pd.DataFrame({"population": [7, 26, 24], "year": [year] * 3})
    assert charts._population_says(frame, "dwarves") == (
        f"24 dwarves now; at most 26, {said}.")
