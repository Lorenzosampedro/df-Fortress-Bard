"""The Codex: the fort as one web page.

What can go wrong quietly is a page that says something else than the app, a
fort too small to fill it, and a page that reaches for the network. How it
looks is checked by looking.
"""

import asyncio
import inspect
import json
import re

import pandas as pd
import pytest

from analysis import ingest
from analysis.beasts import build_bestiary
from analysis.places import build_places
from bard import app as app_module
from bard import charts, codex, curate
from bard.app import BardApp, load_timeline_sessions
from tests.test_app_switching import write_fort


def _known(tmp_path, **fort):
    write_fort(tmp_path, "Alpha", 1, **{"deaths": 3, **fort})
    (source,) = ingest.list_log_sources(tmp_path)
    read = ingest.load_fort(source["files"])
    timeline, frames = read["timeline"], read["dataframes"]
    return {
        "source": source, "sessions": load_timeline_sessions(timeline),
        "events": len(timeline), "dataframes": frames,
        "survival": ingest.build_survival_table(
            frames.get("arrivals"), frames.get("deaths")),
        "cemetery": ingest.build_cemetery(timeline),
        "museum": ingest.build_museum(timeline),
        "bestiary": build_bestiary(timeline),
        "overview": ingest.build_overview(timeline),
        "places": build_places(timeline),
        "indexes": {
            "attribution": ingest.build_report_attribution(timeline),
            "unit_names": ingest.build_unit_names(timeline),
            "first_read": ingest.build_artifact_scene_reads(timeline),
            "later_reads": ingest.build_artifact_commemoration_reads(timeline)},
    }


def _data(page):
    return json.loads(re.search(r"const D = (\{.*\}), P = ", page).group(1))


def test_the_page_says_what_the_app_says(tmp_path):
    known = _known(tmp_path)
    data = _data(codex.page(codex.build_codex(**known)))
    (session,) = known["sessions"]
    told = [entry.text for entry in curate.curate(
        session["events"], *known["indexes"].values())]
    assert [entry[3] for entry in data["notes"][0]["entries"]] == told
    assert sum(sum(season) for season in data["seasons"]) == 3
    assert data["events"] == known["events"]
    assert len(data["charts"]) == sum(
        1 for chart in charts.build_all(
            known["dataframes"], known["survival"]).values() if chart)


def test_a_death_is_counted_in_its_own_season():
    year = ingest.TICKS_PER_YEAR
    deaths = pd.DataFrame({
        "absolute_tick": [5 * year, 5 * year + year // 2, 6 * year - 1],
        "race_name": ["dwarf", "olm man", "dwarf"]})
    assert codex._seasons(deaths, {"years": (5, 6), "quarters": 5}) == [
        [1, 0], [0, 0], [0, 1], [1, 0], [0, 0]]


def test_a_fort_with_nothing_in_it_still_has_a_page(tmp_path):
    data = codex.build_codex(**_known(tmp_path, deaths=0))
    assert data["graves"] == [] and data["works"] == []
    assert sum(sum(season) for season in data["seasons"]) == 0
    codex.page(data)


def test_a_name_cannot_break_out_of_the_page(tmp_path):
    data = codex.build_codex(**_known(tmp_path))
    data["people"] = "</script><script>alert(1)</script>"
    page = codex.page(data)
    assert page.count("</script>") == 1
    assert _data(page)["people"].startswith("</script>")


def test_the_page_asks_the_network_for_nothing(tmp_path):
    page = codex.page({})
    assert not re.search(r"\b(src|href)\s*=|https?://|@import|fetch\(", page)


def test_no_two_parts_of_the_page_declare_the_same_function():
    """The page is one classic script, so a `function` declared inside a
    block is still hoisted to the whole script. The threshold's `loop`
    replaced the Map's this way and the Map never drew again, with nothing
    in the console. Named function *expressions*, `(function step(...`,
    stay where they are and are not counted.
    """
    page = codex.page({})
    names = re.findall(r"(?<![(\w.])function ([A-Za-z_$][\w$]*)", page)
    twice = sorted({name for name in names if names.count(name) > 1})
    assert not twice, f"declared more than once: {twice}"


def test_the_page_writer_refuses_anything_but_a_page(tmp_path):
    with pytest.raises(ValueError):
        codex.write_codex({}, tmp_path / "session.jsonl")
    assert list(tmp_path.iterdir()) == []


def test_every_family_names_kinds_the_account_really_has():
    source = inspect.getsource(curate)
    table = source[source.index("FAMILIES = {"):source.index("_FAMILY_OF")]
    rest = source.replace(table, "")
    for kinds in curate.FAMILIES.values():
        for kind in kinds:
            assert f'"{kind}"' in rest, kind
    assert curate.family("combat") == "battle"
    assert curate.family("never heard of it") == "hall"


def _press_o(tmp_path, monkeypatch, then=None):
    out, opened = tmp_path / "out", []
    monkeypatch.setattr(app_module, "OUTPUT_DIR", out)
    monkeypatch.setattr(BardApp, "open_url",
                        lambda self, url, **_kw: opened.append(url))
    write_fort(tmp_path, "Alpha", 1, deaths=3)

    async def drive():
        app = BardApp(tmp_path / "session_Alpha.jsonl")
        async with app.run_test(size=(120, 36)) as pilot:
            for _ in range(200):
                await pilot.pause(0.02)
                if app.survival is not None and app.current_text:
                    break
            if then:
                then(app)
            await pilot.press("o")
            for _ in range(400):
                await pilot.pause(0.02)
                if not app._codex_writing:
                    break
            return [n.message for n in app._notifications]

    return asyncio.run(drive()), out, opened


def test_o_writes_a_page_named_after_the_fort_and_opens_it(tmp_path, monkeypatch):
    """From the Liner notes, the tab the app starts on."""
    _said, out, opened = _press_o(tmp_path, monkeypatch)
    (page,) = out.iterdir()
    assert re.fullmatch(r"Alpha.*_engraving\.html", page.name)
    assert opened == [page.resolve().as_uri()]


def test_o_before_the_fort_is_read_says_so(tmp_path, monkeypatch):
    def unread(app):
        app.survival = None

    said, out, opened = _press_o(tmp_path, monkeypatch, unread)
    assert not opened and not out.exists()
    assert any("still being read" in line for line in said)


def test_a_codex_that_fails_says_why_and_can_be_tried_again(tmp_path, monkeypatch):
    def break_it(app):
        app.places = {"years": (1, 1)}

    said, out, opened = _press_o(tmp_path, monkeypatch, break_it)
    assert not opened and not out.exists()
    assert any("Could not write the Engraving" in line for line in said)


def _places(**what):
    return {"levels": [], "deaths": [], "graves": [], "creatures": [],
            "elevation_offset": -100, **what}


def _at(z, times=1, **more):
    return [{"at": (1, 1, z), **more}] * times


def test_a_hall_is_what_its_levels_hold_the_most_of():
    halls = codex._halls(_places(
        levels=[[113, 0.8, 0.5], [40, 0.1, 1.0]],
        graves=_at(114, 3) + _at(115, 1), creatures=_at(30, 2),
        deaths=_at(40, 5, dwarf=True) + _at(41, 1, dwarf=True)
        + _at(113, 50, dwarf=False)))
    assert [(hall["kind"], hall["name"], hall["says"]) for hall in halls] == [
        ("grave", "15 to 14, the crypts", ["4 graves"]),
        ("life", "13, the living halls", ["80% of daily life"]),
        ("death", "−59 to −60, the killing ground",
         ["6 dwarves died", "10% of daily life"]),
        ("beast", "−70, the lair", ["2 creatures met"])]


def test_the_mountain_keeps_the_weightiest_halls_in_order_of_depth():
    halls = codex._halls(_places(
        levels=[[z * 2, z / 100, 0] for z in range(1, 11)]))
    assert [hall["high"] for hall in halls] == [20, 18, 16, 14, 12, 10]


def test_a_log_without_places_leaves_the_rock_closed():
    assert codex._halls(_places()) == []
