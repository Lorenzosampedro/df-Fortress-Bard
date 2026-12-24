"""A body found years late is not a death this log saw.

One real fort's log begins in 113 and reports, in 114, somebody dead since 112.
Every chapter counted that death; the stone dated it "spring 112", a season
taken from the late report.
"""

import json

import pytest

from analysis import fort_views, ingest
from analysis.losses import build_losses
from analysis.places import build_places
from bard import fort_state


@pytest.fixture
def read(tmp_path):
    def line(year, tick, kind, **payload):
        return json.dumps({"year": year, "tick": tick, "season": "spring",
                           "event_type": kind, "payload": payload}) + "\n"

    def death(unit, died):
        return line(114, 60000 + unit, "unit_death", unit_id=unit, race_name="dwarf",
                    name=f"Urist{unit} Bo, Miner", death_year=died, hist_figure_id=unit)

    path = tmp_path / "session_Keep.jsonl"
    path.write_text(
        line(113, 300000, "unit_arrival", unit_id=9, race_name="dwarf", is_citizen=True)
        + death(1, 112) + death(2, 113) + death(3, 114)
        + line(114, 90000, "memorial_slab", building_id=1, topic_hf_id=1,
               topic_name="Urist1 Bo, Miner", topic_died_year=112), encoding="utf-8")
    return ingest.load_fort(path)


def test_no_count_holds_it(read):
    timeline = read["timeline"]
    losses = build_losses(timeline)
    cemetery = fort_views.build_cemetery(timeline)
    assert len(losses["deaths"]) == len(read["dataframes"]["deaths"]) == 2
    assert cemetery["race_deaths"] == 2 and cemetery["remembered"] == 0
    assert build_places(timeline)["unplaced"]["dwarf"] == 2


def test_it_is_still_in_the_log_and_told_as_what_it_is(read):
    timeline = read["timeline"]
    assert (timeline["event_type"] == "unit_death").sum() == 3
    assert [d["year"] for d in build_losses(timeline)["earlier"]] == [112]
    (grave,) = fort_views.build_cemetery(timeline)["graves"]
    assert fort_state.ledger_line(grave["death"], grave["death_season"],
                                  stone_speaks=True) == "died before this log began"
