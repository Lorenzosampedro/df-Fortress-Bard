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

from analysis import fort_views, ingest
from analysis.beasts import build_bestiary
from analysis.places import build_places
from analysis.seasons import build_seasons, season_slices
from bard import app as app_module
from bard import charts, codex, curate, notes
from bard.app import BardApp
from tests.test_app_switching import write_fort


def _known(tmp_path, **fort):
    write_fort(tmp_path, "Alpha", 1, **{"deaths": 3, **fort})
    (source,) = ingest.list_log_sources(tmp_path)
    read = ingest.load_fort(source["files"])
    timeline, frames = read["timeline"], read["dataframes"]
    return {
        "source": source, "pages": season_slices(timeline),
        "seasons": {s["q"]: s for s in build_seasons(timeline)},
        "events": len(timeline), "dataframes": frames,
        "survival": ingest.build_survival_table(
            frames.get("arrivals"), frames.get("deaths")),
        "cemetery": fort_views.build_cemetery(timeline),
        "museum": fort_views.build_museum(timeline),
        "bestiary": build_bestiary(timeline),
        "overview": fort_views.build_overview(timeline),
        "places": build_places(timeline),
        "indexes": {
            "attribution": fort_views.build_report_attribution(timeline),
            "unit_names": fort_views.build_unit_names(timeline),
            "first_read": fort_views.build_artifact_scene_reads(timeline),
            "later_reads": fort_views.build_artifact_commemoration_reads(timeline)},
    }


def _data(page):
    return json.loads(re.search(r"const D = (\{.*\}), P = ", page).group(1))


def test_the_page_says_what_the_app_says(tmp_path):
    known = _known(tmp_path)
    data = _data(codex.page(codex.build_codex(**known)))
    page = known["pages"][0]
    season = notes.compose(known["seasons"][page["q"]])
    told = [entry.text for entry in curate.curate(
        page["events"], *known["indexes"].values())]
    assert [text for _family, text in data["notes"][0]["entries"]] == told
    assert data["notes"][0]["paragraphs"] == season["paragraphs"]
    assert data["notes"][0]["gist"] == season["gist"]
    assert sum(sum(season) for season in data["seasons"]) == 3
    assert data["events"] == known["events"]
    assert len(data["charts"]) == sum(
        1 for chart in charts.build_all(
            known["dataframes"], known["survival"]).values() if chart)


def _links(graves=(), units=(), lives=(), works=()):
    """What `_names` links, as {name: [kind, ...]}."""
    found = {}
    for name, kind, _n in codex._names(
            [{"who": who} for who in lives],
            [{"name": name, "born": born, "died": 100, "known": known}
             for name, born, known in graves],
            [{"name": name} for name in works], {"beasts": []}, None,
            dict(enumerate(units))):
        found.setdefault(name, []).append(kind)
    return found


def test_a_name_leads_to_its_life_first_and_its_stone_too():
    bo = 'Urist Bo "Oddthe", Miner'
    assert _links([(bo, 50, True)], [bo], ["Urist Bo"]) == {"Urist Bo": ["life", "grave"]}


def test_a_name_two_dwarves_answer_to_is_no_link():
    one, other = 'Urist Bo "Oddthe", Miner', 'Urist Bo "Mudbeard", Cook'
    assert _links([(one, 50, True)], [one, other]) == {}
    assert _links([(one, 50, True), (other, 60, True)]) == {}


def test_a_second_stone_for_one_dwarf_does_not_cost_the_link():
    bo = 'Urist Bo "Oddthe", Miner'
    assert _links([(bo, 50, True), (bo, 50, True)], [bo], ["Urist Bo"]) == {
        "Urist Bo": ["life", "grave"]}


def test_an_old_stone_is_not_linked_to_somebody_living_with_the_name():
    bo = "Urist Bo, Miner"
    assert _links([(bo, 5, False)], [bo]) == {}
    assert _links([(bo, 5, False)]) == {"Urist Bo": ["grave"]}


def test_a_dwarf_told_without_their_title_still_leads_to_their_life():
    full, short = "Rakust Sital Urthaz Emäth", "Rakust Sital"
    links = codex._names([{"who": full}], [], [], {"beasts": []}, None, {},
                         {full: short, "Kol Ax Bemb": "Kol Ax"})
    # Kol has no page here, so there is nowhere to lead.
    assert sorted(links) == [[short, "life", 0], [full, "life", 0]]


def test_a_work_is_linked_by_the_word_the_notes_use():
    assert _links(works=["Eshomumer, Silentblush (Shield)"]) == {"Eshomumer": ["work"]}
    # A sock named for a dwarf: which one is meant is not ours to say.
    assert _links([("Urist Bo, Miner", 50, True)], works=["Urist Bo, Hero (Sock)"]) == {}


def test_every_link_on_the_page_leads_somewhere(tmp_path):
    data = codex.build_codex(**_known(tmp_path))
    held = {"life": data["lives"], "grave": data["graves"],
            "work": data["works"], "beast": data["beasts"]}
    assert all(n < len(held[kind]) for _name, kind, n in data["names"] if kind in held)
    assert all(n < len(data["lives"]) for note in data["notes"] for n in note["lives"])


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


def test_a_death_or_two_do_not_make_a_killing_ground():
    """One miner's accident named a whole level of a real fort for slaughter."""
    def named(n):
        (hall,) = codex._halls(_places(deaths=_at(40, n, dwarf=True)))
        return hall["kind"], hall["name"]
    assert named(1) == ("death", "\u221260, the scene of a death")
    assert named(2) == ("death", "\u221260, the scene of two deaths")
    assert named(3) == ("death", "\u221260, the killing ground")


def test_the_mountain_keeps_the_weightiest_halls_in_order_of_depth():
    halls = codex._halls(_places(
        levels=[[z * 2, z / 100, 0] for z in range(1, 11)]))
    assert [hall["high"] for hall in halls] == [20, 18, 16, 14, 12, 10]


def test_a_log_without_places_leaves_the_rock_closed():
    assert codex._halls(_places()) == []


def test_the_world_leads_only_to_chapters_the_page_has_and_its_key_is_free():
    # Phase 35: a station's "Step inside" that names a chapter the page does
    # not have would land on the Overview without a word.
    page = codex.TEMPLATE.read_text(encoding="utf-8")
    world = page[page.index("const World = (() => {"):page.index("/* ---------- the threshold ----------")]
    chapters = re.search(r"const CHAPTERS = (\[\[.*?\]\]);", page).group(1)
    ids = set(re.findall(r"\['(\w+)','", chapters))
    keys = set(re.findall(r"','(\w)'\]", chapters))
    led = set(re.findall(r"go\('(\w+)'\)", world))
    assert led and led <= ids, led - ids
    assert "w" not in keys


def test_a_move_of_no_length_is_never_divided_by():
    """Coming back to the fort puts the reader where they were in no time at
    all, and 0 / 0 turned every number of the camera into NaN: a black page,
    with nothing in the console. Whatever divides by a length says what no
    length does first.
    """
    page = codex.page({})
    body = page[page.index("function carry(to, long"):]
    assert "/ long" in body
    assert "!long" in body[:body.index("/ long")]


def test_a_fort_in_its_own_rock_is_sent_nowhere_but_the_rock():
    """Every way to a place goes through `locate`, which knows whether this
    fort has rock to stand in. A link that opened the Map by itself would
    open a chapter a scanned fort's menu does not have.
    """
    page = codex.page({})
    opens = [line.strip() for line in page.splitlines() if "go('map')" in line]
    assert len(opens) == 2, opens
    assert any(line.startswith("function locate(") for line in opens)
    assert any("reckongo" in line for line in opens)  # go() itself turns it aside
    assert "if (id === 'map' && rocky) return World.open()" in page
    # And if the rock cannot be drawn after all, the Map comes back.
    assert re.search(r"rocky = false;.*data-id=map\]'\)\.hidden = false", page)


def test_the_shader_has_room_for_every_floor():
    """The rock opens into a floor for each hall and one for the mountain above.
    One more than the shader holds is not drawn, and nothing says so.
    """
    page = codex.TEMPLATE.read_text(encoding="utf-8")
    assert int(re.search(r"const MOST = (\d+)", page).group(1)) >= codex.MOST_HALLS + 1


def test_every_view_of_the_rock_says_it_is_not_the_stair():
    """The camera keeps what a move does not name. A view that forgot `room` or
    `shaft` would stand off to the side, or lit as a shaft, only when reached
    from the floors.
    """
    page = codex.TEMPLATE.read_text(encoding="utf-8")
    rock = page[page.index("async function hew("):page.index("/* ---------- the world ----------")]
    views = re.findall(r"\{ x[:,][^{}]*?top:[^{}]*?\}", rock)
    assert len(views) == 3, views  # the whole, a level, a stair
    assert all("room:0" in view and "shaft:" in view for view in views), views


def test_a_hidden_button_in_the_menu_is_hidden():
    """A scanned fort kept its Map: `display:block` beats the hidden attribute."""
    assert "nav button[hidden] { display:none }" in codex.TEMPLATE.read_text(encoding="utf-8")
