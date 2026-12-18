"""The Reckoning: which scenes a fort gets, and the words on them.

A scene with no data behind it would draw an empty stage and still look
deliberate, so the failures here are quiet ones: a crisis scene for a fort
that had none, a sentence that drifted from the chart it was split from.
"""

import pandas as pd

from analysis.chronicle import build_chronicle
from bard import charts, codex, reckoning
from tests.test_chronicle import day, death, heads
from tests.test_codex import _known


def _scenes(tmp_path, **fort):
    known = _known(tmp_path, **fort)
    data = codex.build_codex(**known)
    return data, {scene["kind"]: scene for scene in data["scenes"]}


def test_a_small_fort_gets_only_the_scenes_its_log_can_carry(tmp_path):
    data, kinds = _scenes(tmp_path)
    assert list(kinds)[0] == "count" and list(kinds)[-1] == "coda"
    # Three deaths, no crisis among them, no beast, no wealth logged.
    for absent in ("crises", "crisis", "beasts", "wealth"):
        assert absent not in kinds, absent
    assert kinds["count"]["says"][0] == "3 deaths written down"


def test_every_scene_has_two_lines_and_a_kind_the_page_can_draw(tmp_path):
    data, _kinds = _scenes(tmp_path)
    page = codex.TEMPLATE.read_text(encoding="utf-8")
    for scene in data["scenes"]:
        assert len(scene["says"]) == 2 and scene["says"][0], scene
        assert f"    {scene['kind']}(s) {{" in page, f"no picture for {scene['kind']}"


def test_a_scene_splits_its_charts_sentence_rather_than_writing_its_own(tmp_path):
    data, kinds = _scenes(tmp_path)
    said = {c["key"]: c["says"] for c in data["charts"]}
    head, tail = kinds["causes"]["says"]
    assert said["causes"] == f"{head}: {tail}."


def test_the_page_can_draw_every_kind_reckoning_can_write():
    page = codex.TEMPLATE.read_text(encoding="utf-8")
    source = open(reckoning.__file__, encoding="utf-8").read()
    import re
    for kind in set(re.findall(r'"kind": "(\w+)"', source)):
        assert f"    {kind}(s) {{" in page, f"reckoning writes {kind}, the page cannot draw it"


def test_the_crisis_scenes_come_from_the_chronicle_and_name_the_worst():
    first = [death(day(d), n) for n, d in enumerate((0, 1, 2))]
    worst = [death(day(200 + d), 10 + n, killer=90 + n, by="olm man")
             for n, d in enumerate((0, 5, 10, 15, 20))]
    told = build_chronicle(pd.DataFrame([heads(0, 30), *first, heads(day(150), 27), *worst]))
    chart = charts.ChartData("bars", "", "", "", labels=["struck down"], values=[8], says="x")
    scenes = reckoning.scenes(
        fort="Alpha", years=[100, 100], built={"causes": chart}, chronicle=told,
        nemesis=None, bestiary={"beasts": [], "fort_race": "dwarf", "plurals": {}},
        places=None, works=[], dataframes={}, kin="dwarf", kins="dwarves", plurals={})
    kinds = {scene["kind"]: scene for scene in scenes}
    assert kinds["crises"]["says"] == ["8 dwarves lost, all of them in 2 crises",
                                       "None of them died in the quiet between"]
    assert kinds["crisis"]["says"] == ["The worst, the olm men in autumn 100",
                                       "took 5 of 27 in 21 days"]
    assert (kinds["crisis"]["before"], kinds["crisis"]["lost"]) == (27, 5)


def test_wealth_is_an_open_slot_until_the_logger_records_it():
    assert reckoning._wealth({}) is None
    frame = pd.DataFrame([{"year": 100, "tick": 0, "value": 1200},
                          {"year": 101, "tick": 0, "value": 5400},
                          {"year": 102, "tick": 0, "value": 3100}])
    scene = reckoning._wealth({"fort_wealth": frame})
    assert scene["says"] == ["The fort is worth 3,100 now", "At its richest, 5,400, in 101"]
