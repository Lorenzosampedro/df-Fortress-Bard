"""Naming the units that actually fight.

`unit_arrival` and `unit_death` only name units that arrived or died while
the logger was running. A fort's veterans predate that, so the units most
worth naming in a battle account were exactly the ones that couldn't be:
on the real Region4 fort, 4 of the 11 units in combat attribution were
unnameable, and they were the whole military (a Spearmaster, a champion,
the militia commander, the bookkeeper).

`report_attribution` now carries a `name`, because it fires for precisely
the units doing the fighting. These cover the precedence rules that follow
from it being a weaker source than arrival/death -- it repeats, and the
name embeds a profession that changes on promotion.
"""

import json

import pandas as pd
import pytest

from analysis.fort_views import build_unit_names


def frame(rows):
    """A timeline-shaped frame: rows are (event_type, payload), in game order."""
    return pd.DataFrame(
        [{"event_type": t, "payload": p} for t, p in rows])


def attribution(unit_id, name=None, report_ids=(1,)):
    payload = {"unit_id": unit_id, "category": "Combat",
               "report_ids": list(report_ids)}
    if name is not None:
        payload["name"] = name
    return ("report_attribution", payload)


def arrival(unit_id, name):
    return ("unit_arrival", {"unit_id": unit_id, "name": name})


def death(unit_id, name):
    return ("unit_death", {"unit_id": unit_id, "name": name})


def test_a_veteran_is_named_by_the_attribution_alone():
    """The whole point of B. This unit never arrived and never died while
    logging ran, so before the `name` field it was `unit #408` forever."""
    names = build_unit_names(frame([
        attribution(408, 'Olin Shorastthum "Wiremuscle", Spearmaster'),
    ]))

    assert names[408] == 'Olin Shorastthum "Wiremuscle", Spearmaster'


def test_arrival_still_names_units_that_have_no_attribution():
    """Regression: the older, stronger source must keep working."""
    names = build_unit_names(frame([arrival(10, "Urist McArrival")]))

    assert names[10] == "Urist McArrival"


def test_arrival_wins_over_attribution():
    """Arrival fires once, at a definite moment. Attribution repeats and
    carries whatever profession the unit held at snapshot time, so it must
    not overwrite the unambiguous name."""
    names = build_unit_names(frame([
        arrival(10, "Urist McArrival"),
        attribution(10, "Urist McArrival, Peasant"),
    ]))

    assert names[10] == "Urist McArrival"


def test_arrival_wins_even_when_the_attribution_comes_first():
    """Precedence is by SOURCE, not by position -- a snapshot taken before
    the arrival event is logged must not win on ordering alone."""
    names = build_unit_names(frame([
        attribution(10, "Urist McArrival, Peasant"),
        arrival(10, "Urist McArrival"),
    ]))

    assert names[10] == "Urist McArrival"


def test_death_wins_over_attribution():
    names = build_unit_names(frame([
        attribution(10, "Urist, Recruit"),
        death(10, "Urist McDead"),
    ]))

    assert names[10] == "Urist McDead"


def test_the_latest_attribution_name_wins():
    """A promotion changes the readable name. That is a NEW fact about the
    unit, not the same fact recorded twice, so `_drop_repeat_events`'
    "keep the first" rule deliberately does not apply here -- keeping the
    first would freeze a dwarf as a Recruit for the rest of the fort."""
    names = build_unit_names(frame([
        attribution(408, "Olin, Recruit"),
        attribution(408, "Olin, Spearmaster"),
    ]))

    assert names[408] == "Olin, Spearmaster"


def test_an_attribution_without_a_name_is_ignored():
    """Every log written before B has no `name` field. Those must not
    produce empty names or crash -- they just stay unnameable."""
    names = build_unit_names(frame([
        attribution(408, None),
    ]))

    assert 408 not in names


def test_a_nameless_attribution_does_not_erase_a_known_name():
    """Mixed logs: an old file and a new one loaded as one fort."""
    names = build_unit_names(frame([
        attribution(408, "Olin, Spearmaster"),
        attribution(408, None),
    ]))

    assert names[408] == "Olin, Spearmaster"


def test_no_events_is_not_an_error():
    assert build_unit_names(frame([])) == {}
    assert build_unit_names(None) == {}


def test_names_survive_the_real_load_path(tmp_path):
    """The unit tests above build a frame by hand. This one goes through the
    actual reader, so a payload that stops arriving as a dict -- or an
    ordering the loader imposes -- is caught rather than assumed away.
    """
    from analysis.ingest import load_timeline

    events = [
        {"tick": 10, "year": 113, "season": "spring",
         "event_type": "report_attribution",
         "payload": {"unit_id": 408, "name": "Olin, Recruit",
                     "category": "Combat", "report_ids": [1]}},
        {"tick": 20, "year": 113, "season": "spring",
         "event_type": "report_attribution",
         "payload": {"unit_id": 408, "name": "Olin, Spearmaster",
                     "category": "Combat", "report_ids": [2]}},
    ]
    path = tmp_path / "session_fort.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n",
                    encoding="utf-8")

    names = build_unit_names(load_timeline([path]))

    assert names[408] == "Olin, Spearmaster"
