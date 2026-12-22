"""Who is getting better and who is breaking, and never why."""

import asyncio
import json

import pandas as pd
import pytest

from analysis.moods import build_moods, standing
from bard import codex, moods as words
from bard.app import BardApp
from bard.moods import MoodsPanel, View, render, render_dwarf
from tests.test_app_loading import settle
from tests.test_chronicle import day, event
from tests.test_kin import death, life

CUTOFFS = [50000, 25000, 10000, -10000, -25000, -50000, -100000]
MISERABLE, UNHAPPY, DISPLEASED, CONTENT, PLEASED, HAPPY, ECSTATIC = (
    60000, 30000, 15000, 0, -15000, -30000, -60000)


def count(n, stress, **over):
    return event(day(n), "citizen_census", **{
        "population": len(stress), "soulless": 0, "stress_cutoffs": CUTOFFS,
        "unit_ids": list(stress), "stress": list(stress.values()), **over})


def came(unit, name, tick=0):
    return event(tick, "unit_arrival", unit_id=unit, name=name, race_name="dwarf",
                 is_citizen=True)


def said(n, kind, words_):
    return event(day(n), kind, text=words_)


def found(*events):
    return build_moods(pd.DataFrame(sorted(events, key=lambda e: e["absolute_tick"])))


URIST, KOL = came(1, "Urist Bo, Miner"), came(2, "Kol Ax, Cook")


def test_a_mood_is_dfhacks_own_and_rises_as_stress_falls():
    levels = [int(standing(s, CUTOFFS)) for s in (
        100000, 50000, 49999, 25000, 10000, 9999, -10000, -10001, -25000,
        -50000, -50001, -100000, -999999)]
    assert levels == [0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 6, 6, 6]
    high = [standing(s, CUTOFFS) for s in range(120000, -120000, -500)]
    assert high == sorted(high) and 0 <= high[0] and high[-1] < 7


def test_the_totals_can_hide_who_moved():
    """The agreed sentence: as many in each mood as before, and not the same."""
    first = {n: CONTENT for n in range(3, 23)}
    all_of = [came(n, f"Dwarf{n} Ax, Cook") for n in first]
    told = found(URIST, KOL, *all_of,
                 count(1, {1: MISERABLE, 2: UNHAPPY, **first}),
                 count(9, {1: UNHAPPY, 2: MISERABLE, **first}))
    assert all(row["then"] == row["now"] for row in told["levels"])
    assert words.headline(told) == (
        "The totals barely move. Underneath them, 2 dwarves changed mood: "
        "1 for the better, 1 for the worse.")
    assert words.span(told) == "spring 100, 2 readings"


@pytest.mark.parametrize("after, says", [
    ({1: HAPPY, 2: HAPPY}, "2 dwarves changed mood, all for the better."),
    ({1: CONTENT, 2: MISERABLE}, "1 dwarf changed mood, for the worse."),
    ({1: CONTENT + 9, 2: CONTENT - 9}, "Nobody's mood is different from what it was."),
    ({1: HAPPY, 2: MISERABLE},
     "2 dwarves changed mood: 1 for the better, 1 for the worse.")])
def test_the_other_things_it_can_find(after, says):
    told = found(URIST, KOL, count(1, {1: CONTENT, 2: CONTENT}), count(9, after))
    assert words.headline(told) == says


def test_less_than_a_week_or_another_scale_says_nothing():
    first = count(1, {1: CONTENT})
    assert found(URIST, first, count(7, {1: HAPPY})) is None
    assert found(URIST, first, count(9, {1: HAPPY}, stress_cutoffs=[9, 5, 1])) is None
    assert found(URIST, first, count(9, {1: HAPPY})) is not None
    assert found(URIST) is None and build_moods(None) is None
    assert "a week" in words.headline(None)


def test_the_furthest_moved_first_then_the_rest_from_the_worst():
    told = found(*[came(n, f"D{n} Ax, Cook") for n in range(1, 7)],
                 count(1, {1: ECSTATIC, 2: MISERABLE, 3: UNHAPPY, 4: UNHAPPY,
                           5: DISPLEASED, 6: UNHAPPY}),
                 count(9, {1: ECSTATIC, 2: MISERABLE, 3: MISERABLE, 4: DISPLEASED,
                           5: PLEASED, 6: UNHAPPY}))
    assert [(words.label(d)[:2], words.change(told, d), words.verdict(d))
            for d in words.rows_of(told)] == [
        ("D5", "Displeased to Pleased", "better"),
        ("D4", "Unhappy to Displeased", "better"),
        ("D3", "Unhappy to Miserable", "worse"),
        ("D2", "Miserable, as before", ""), ("D6", "Unhappy, as before", ""),
        ("D1", "Ecstatic, as before", "")]


def test_a_dead_dwarfs_id_given_to_another_is_not_one_line():
    told = found(URIST, KOL, count(1, {1: MISERABLE, 2: CONTENT}),
                 death(day(3), 1, "Urist Bo, Miner"), came(1, "Id Oz, Mason", day(4)),
                 count(9, {1: ECSTATIC, 2: CONTENT}))
    assert [words.label(d) for d in told["dwarves"]] == ["Kol Ax, cook"]
    assert words.once(told) == "2 more were counted at one end only."


def test_what_the_log_holds_of_a_dwarf():
    told = found(
        URIST, KOL, count(1, {1: CONTENT}), count(9, {1: MISERABLE}),
        *[said(n, "citizen_tantrum", "Urist Bo, Miner is throwing a tantrum!")
          for n in (2, 3, 90)],
        said(4, "stressed_citizen", "Urist Bo, Miner has slipped into depression."),
        said(5, "strange_mood", "Urist Bo, Miner is taken by a fey mood!"),
        said(6, "stressed_citizen", "Kol Ax, Cook has slipped into depression."),
        life(day(1), 1, "Urist Bo, Miner", [("SPOUSE", 1002, "Kol Ax, Cook")]),
        life(day(1), 2, "Kol Ax, Cook"),
        death(day(8), 2, "Kol Ax, Cook", killer=9, by="goblin"))
    assert words.held(told["dwarves"][0]) == [
        ("spring 100 to summer 100", "threw a tantrum 3 times"),
        ("spring 100", "slipped into depression"),
        ("spring 100", "was taken by a fey mood"),
        ("spring 100", "their spouse Kol Ax was killed")]


def test_two_of_one_name_are_told_nothing_of_each_other():
    told = found(URIST, came(2, 'Urist Bo "Other", Cook'),
                 count(1, {1: CONTENT, 2: CONTENT}), count(9, {1: HAPPY, 2: HAPPY}),
                 said(2, "citizen_tantrum", "Urist Bo, Miner is throwing a tantrum!"))
    assert [words.held(d) for d in told["dwarves"]] == [[], []]


def test_nobody_is_left_out_for_having_no_name():
    told = found(URIST, count(1, {7: CONTENT}), count(9, {7: HAPPY}))
    assert words.label(told["dwarves"][0]) == "somebody the log never named"


def many():
    return found(*[came(n, f"Dwarf{n} Longbeardhammer, Cook") for n in range(1, 61)],
                 *[count(d, {n: (n * 7919 * d) % 160000 - 100000 for n in range(1, 61)})
                   for d in range(1, 40, 3)],
                 *[said(n, "strange_mood", "Dwarf1 Longbeardhammer, Cook is taken by a "
                        f"{'fey' if n % 2 else 'secretive'} mood!") for n in range(1, 30)])


@pytest.mark.parametrize("width, height", [(40, 16), (76, 24), (118, 30), (200, 60)])
def test_both_drawings_fit_any_window(width, height):
    told, view = many(), View()
    for dwarf in words.rows_of(told):
        view.key = dwarf["unit_id"]
        for page in (render(told, view, width, height),
                     render_dwarf(told, dwarf, width, height)):
            lines = page.plain.split("\n")
            assert len(lines) <= height and max(map(len, lines)) <= width
        assert sum(line.startswith("▸ ") for line in
                   render(told, view, width, height).plain.split("\n")) == 1


def test_the_chosen_line_is_the_bright_one_and_ends_in_its_mood():
    told = found(URIST, KOL, count(1, {1: ECSTATIC, 2: MISERABLE}),
                 count(9, {1: MISERABLE, 2: ECSTATIC}))
    here = next(d for d in told["dwarves"] if d["unit_id"] == 1)
    plot = words._plot(told, here, 40, 2)
    lit = [[n for n, row in enumerate(plot) if row[at][1] == words.LIT]
           for at in (0, 39)]
    assert lit == [[1], [12]]


def test_the_engraving_tells_the_same():
    told = many()
    page = json.loads(json.dumps(words.page(told)))
    assert page["says"] == words.headline(told)
    assert [r["name"] for r in page["rows"]] == [words.label(d) for d in words.rows_of(told)]
    assert page["x"][0] == 0 and page["x"][-1] == 1
    assert all(len(r["y"]) == len(page["x"]) for r in page["rows"])
    assert words.page(None) is None
    # DF counts upward for worse; the raw figure must reach no reader.
    assert max(v for r in page["rows"] for v in r["y"]) < 7
    assert "D.moods" in codex.TEMPLATE.read_text(encoding="utf-8")


def _walk(tmp_path, *keys):
    path = tmp_path / "session_Alpha.jsonl"
    events = [URIST, KOL, count(1, {1: UNHAPPY, 2: CONTENT}),
              count(9, {1: MISERABLE, 2: CONTENT}),
              said(2, "citizen_tantrum", "Urist Bo, Miner is throwing a tantrum!")]
    path.write_text("".join(json.dumps(
        {k: v for k, v in e.items() if k != "absolute_tick"}) + "\n"
        for e in events), encoding="utf-8")

    async def run():
        app = BardApp(path)
        async with app.run_test(size=(110, 40)) as pilot:
            await settle(app, pilot)
            app.query_one("#panes").active = "tab-data"
            await pilot.pause()
            app.query_one("#chart-tabs").active = "chart-tab-moods"
            for _ in range(4):
                await pilot.pause()
            panel = app.query_one("#moods", MoodsPanel)
            assert app.focused is panel
            for key in keys:
                await pilot.press(key)
                for _ in range(4):
                    await pilot.pause()
            return panel.render().plain, app.query_one("#panes").active
    return asyncio.run(run())


def test_the_keys(tmp_path):
    page, _pane = _walk(tmp_path)
    assert "▸ Urist Bo, miner" in page
    page, _pane = _walk(tmp_path, "down", "enter")
    assert page.startswith("  Kol Ax, cook\n  Content, as before. Spring 100, 2 readings.\n")
    assert "threw a tantrum" in _walk(tmp_path, "enter")[0]
    assert _walk(tmp_path, "g")[1] == "tab-notes"
