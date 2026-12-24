"""The liner notes: one story to a season, and nothing the log cannot back.

Every rule here was a wrong sentence on a real page first: a dwarf mourned two
years late, a peasant who killed "three" in one line and "four" in the next, a
mood in progress told as one that came to nothing.
"""

import asyncio

import pandas as pd
import pytest
from textual.widgets import ListView

from analysis.seasons import _untitled, build_seasons, season_slices
from bard import curate, notes
from bard.app import BardApp
from tests.test_app_loading import settle
from tests.test_chronicle import TICKS_PER_QUARTER, _log, day, event

SPRING, SUMMER, AUTUMN, WINTER = (n * TICKS_PER_QUARTER for n in range(4))
GRISH = 'Grish Skullbane "Doom the Red", Goblin Lasher'


def dies(tick, unit, name, race="dwarf", killer=None, by=None, cause="STRUCK_DOWN",
         **extra):
    return event(tick, "unit_death", unit_id=unit, name=name, race_name=race,
                 killer_unit_id=killer, killer_race_name=by, cause=cause, **extra)


def said(tick, kind, text):
    return event(tick, kind, text=text)


def seasons(*events):
    rows = sorted(events, key=lambda e: e["absolute_tick"])
    return build_seasons(pd.DataFrame(rows))


def told(*events, season=0, width=None):
    return notes.render(seasons(*events)[season], width)


# -- the dead ----------------------------------------------------------

def _fight():
    return [
        said(day(1), "conflict_conversation",
             "Goblin Lasher: I was released from confinement.  Such a relief!"),
        dies(day(1) + 10, 90, "Goblin Lasher", "goblin", 1, "dwarf"),
        dies(day(1) + 20, 91, "Goblin Lasher", "goblin", 1, "dwarf"),
        dies(day(1) + 30, 1, "Urist Bo, Peasant", killer=50, by="goblin", cause="BLEED"),
        dies(day(1) + 40, 2, "Kol Ax, Miner", killer=50, by="goblin"),
        dies(day(1) + 50, 3, "Id Oz, Cook", killer=50, by="goblin"),
        # Of a wound Urist gave it, after Urist was dead.
        dies(day(1) + 60, 92, "Goblin Lasher", "goblin", 1, "dwarf"),
        dies(day(2), 50, GRISH, "goblin", 7, "dwarf")]


def test_a_killing_is_told_as_one_story():
    page = notes.compose(seasons(*_fight())[0])
    assert page["gist"] == "three dead in one fight"
    assert page["paragraphs"] == [
        "“I was released from confinement,” said a goblin lasher. "
        "Grish Doom the Red killed three dwarves. "
        "Urist Bo, a peasant, killed two goblins and then bled to death. "
        "The dwarves killed four goblins in all. "
        "Kol Ax and Id Oz died as well. "
        "Grish was killed by a dwarf."]


def test_two_counts_of_one_dwarfs_kills_never_disagree():
    """The foe that outlived Urist is in the total, not credited beside him."""
    assert "three of them" not in told(*_fight())


def test_a_death_the_log_cannot_explain_says_so():
    assert "Urist Bo, a miner, died, and the log does not say how." in told(
        dies(day(1), 1, "Urist Bo, Miner", cause="unknown"))


def test_a_death_from_before_the_log_is_not_mourned_in_the_season_it_was_reported():
    page = told(dies(day(40), 1, "Urist Bo, Miner", death_year=98),
                dies(day(41), 2, "Kol Ax, Cook", death_year=100))
    assert "the death of Kol Ax" in page
    assert "Urist Bo was found to have died in year 98." in page


def test_a_winter_death_reported_in_early_spring_is_a_death_of_spring():
    assert "the death of Urist Bo" in told(
        dies(day(3), 1, "Urist Bo, Miner", death_year=99))


# -- moods -------------------------------------------------------------

FEY = "Urist Bo, Miner is taken by a fey mood!"


def test_a_mood_still_going_on_has_not_come_to_nothing():
    assert "Nothing they made" not in told(said(day(1), "strange_mood", FEY))


def test_a_mood_with_nothing_to_show_is_said_once_the_season_is_over():
    assert "Nothing they made is in the log." in told(
        said(day(1), "strange_mood", FEY), said(SUMMER, "season_summer", "Summer."))


def test_a_mood_is_followed_into_the_season_its_work_was_finished():
    page = told(said(day(1), "strange_mood", FEY),
                said(SUMMER, "made_artifact", "Urist Bo, Miner has created Rath, "
                     "a olivine mug!  He offers it to The Hall."), season=1)
    assert "the making of Rath" in page
    assert "Urist Bo, a miner, in a mood since spring 100, made Rath, an olivine mug." in page


# -- lives -------------------------------------------------------------

def _haunting():
    return [said(day(1), "stressed_citizen", "Urist Bo, Miner has slipped into depression..."),
            said(SUMMER + 5, "conflict_conversation", "Urist Bo, Miner: I must withdraw!"),
            said(SUMMER + 6, "conflict_conversation",
                 "Urist Bo, Miner: I've been injured badly.  I will not lose hope."),
            dies(SUMMER + 9, 1, 'Urist Bo "Oddthe", Miner', killer=50, by="goblin"),
            said(WINTER, "possessed_tantrum", "Kol Ax, Cook is throwing a tantrum, "
                 "possessed by Urist Bo, Ghostly Miner!")]


def test_a_life_is_told_across_seasons_at_its_turning_point():
    spring, summer, _autumn, winter = seasons(*_haunting())
    assert not spring["lives"] and not winter["lives"]
    (life,) = notes.compose(summer)["lives"]
    assert (life["who"], life["role"]) == ("Urist Bo", "miner")
    assert life["beats"] == [
        ("spring 100", "slipped into depression"),
        ("summer 100", "“I've been injured badly. I will not lose hope.”"),
        ("", "was struck down by a goblin"),
        ("winter 100", "came back as a ghost, and possessed Kol Ax")]


def test_a_haunting_remembers_when_the_ghost_died():
    assert ("The ghost of Urist Bo, dead since summer 100, possessed Kol Ax."
            in told(*_haunting(), season=3))


def test_two_dwarves_of_one_name_get_no_shared_life():
    """Announcements carry no id, so half the story would be the other's."""
    other = dies(AUTUMN, 2, 'Urist Bo "Mudbeard", Cook')
    assert not any(s["lives"] for s in seasons(*_haunting(), other))


def test_a_story_that_fits_in_one_season_is_told_there_and_not_as_a_life():
    events = [said(day(1), "stressed_citizen", "Urist Bo, Miner has slipped into depression..."),
              said(day(2), "possessed_tantrum", "Urist Bo, Miner is throwing a tantrum, "
                   "possessed by Kol Ax, Ghostly Cook!"),
              dies(day(2) + 5, 1, "Urist Bo, Miner", killer=50, by="goblin")]
    assert not seasons(*events)[0]["lives"]


def test_a_life_without_room_in_its_season_still_has_a_page():
    names = ("Urist Bo", "Kol Ax", "Id Oz", "Rith Em", "Zon Ul", "Lor Ib")
    events = []
    for n, who in enumerate(names):
        events += [said(day(1 + n), "stressed_citizen", f"{who}, Miner has slipped into depression..."),
                   said(day(9 + n), "possessed_tantrum", f"{who}, Miner is throwing a tantrum, "
                        "possessed by Ast Ur, Ghostly Cook!"),
                   dies(SUMMER + n, n, f"{who}, Miner", killer=50, by="goblin")]
    built = seasons(*events)
    told = [life["who"] for season in built for life in season["lives"]]
    paged = [life["who"] for season in built for life in notes.lives(season)]
    assert set(names) - set(told), "nobody was crowded out"
    assert sorted(set(paged) & set(names)) == sorted(names)
    assert len(paged) == len(set(paged))


# -- beasts ------------------------------------------------------------

def test_two_beasts_that_killed_each_other_are_one_sentence():
    omot, kulur = "Omot Ax \"Waves\", Forgotten Beast", "Kulur Bo \"The Ash\", Forgotten Beast"
    page = told(
        event(day(1), "unit_arrival", unit_id=1, name=omot, race_name="forgotten beast"),
        event(day(1), "unit_arrival", unit_id=2, name=kulur, race_name="forgotten beast"),
        dies(day(2), 1, omot, "forgotten beast", 2, "forgotten beast"),
        dies(day(2), 2, kulur, "forgotten beast", 1, "forgotten beast"))
    assert page.count("killed each other") == 1
    assert "was killed by" not in page and "the Ash" in page


# -- the page ----------------------------------------------------------

def test_a_name_df_left_in_lower_case_is_written_with_a_capital():
    page = told(dies(day(1), 1, "îton Bo, Miner"), dies(day(2), 2, "Kol Ax, Cook"))
    assert "Îton Bo" in page and "îton" not in page


@pytest.mark.parametrize("width", [30, 60, 200])
def test_no_line_is_wider_than_it_was_given(width):
    lines = told(*_fight(), *_haunting(), width=width).split("\n")
    assert max(map(len, lines)) <= min(width, notes.WIDTH)


def test_a_season_with_nothing_in_it_says_so():
    assert "a quiet season" in told(said(day(1), "season_spring", "Spring."))


def test_every_event_is_in_exactly_one_season():
    events = pd.DataFrame(_haunting())
    slices = season_slices(events)
    assert sum(len(s["events"]) for s in slices) == len(events)
    assert [(s["season"], s["year"]) for s in slices] == [
        ("spring", 100), ("summer", 100), ("winter", 100)]


def test_the_full_log_never_says_died_of_trap():
    trolls = [dies(day(1) + n, 90 + n, "Troglodyte", "troglodyte", cause="TRAP")
              for n in range(4)]
    (line,) = [e.text for e in curate.curate(pd.DataFrame(trolls)) if "troglodyte" in e.text]
    assert "of trap" not in line and line.startswith("4 troglodytes were ")


# -- in the app --------------------------------------------------------

def test_d_swaps_the_notes_for_every_event_and_back(tmp_path):
    async def run():
        app = BardApp(_log(tmp_path))
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(app, pilot)
            app.query_one("#sessions", ListView).index = 2
            pages = []
            for key in ("", "d", "d"):
                if key:
                    await pilot.press(key)
                await pilot.pause()
                await pilot.pause()
                pages.append((app.current_text, app._current_stem))
            return pages
    notes_page, full, again = asyncio.run(run())
    assert notes_page == again != full
    assert full[0].startswith("Every event of autumn 100")
    assert full[1] == notes_page[1] + "_full-log"


# -- minds lost, and weddings ------------------------------------------

# DF's own words, out of the game's program file.
MAD = "Urist Bo, Miner has gone stark raving mad!"
WED = "The Miner Urist Bo and the Expedition leader Kol Ax have married.  Congratulations!"


def test_a_season_of_madness_is_not_a_quiet_one():
    for words, gist, line in (
            ("has gone stark raving mad!", "gone mad", "went stark raving mad"),
            ("has gone berserk!", "gone berserk", "went berserk"),
            ("is stricken by melancholy!", "stricken by melancholy",
             "was stricken by melancholy")):
        for kind in ("citizen_lost_to_stress", "tantrum"):
            page = notes.compose(seasons(said(day(1), kind, f"Urist Bo, Miner {words}"))[0])
            assert page["gist"] == f"Urist Bo {gist}"
            assert page["paragraphs"] == [f"Urist Bo, a miner, {line}."]


def test_a_death_is_told_with_the_madness_before_it():
    dead = dies(day(9), 1, "Urist Bo, Miner", cause="THIRST")
    lost = said(day(1), "citizen_lost_to_stress", MAD)
    page = told(lost, dead)
    assert "Urist Bo, a miner, went stark raving mad and died of" in page
    assert page.count("raving mad") == 1
    slew = dies(day(2), 60, "Dog (tame)", "dog", 1, "dwarf")
    assert "went stark raving mad, killed a dog and died of" in told(lost, slew, dead)
    later = dies(SUMMER + 5, 1, "Urist Bo, Miner", cause="THIRST")
    assert ("had gone stark raving mad in spring 100 and died of"
            in told(lost, later, season=1, width=500))


def test_a_madness_is_not_given_to_a_namesake():
    page = told(said(day(1), "citizen_lost_to_stress", MAD),
                dies(day(9), 1, "Urist Bo, Miner"), dies(day(10), 2, "Urist Bo, Cook"),
                width=500)
    assert "mad and" not in page
    assert "Urist Bo, a miner, went stark raving mad." in page


def test_a_wedding_is_told():
    page = notes.compose(seasons(said(day(1), "marriage", WED))[0])
    assert (page["gist"], page["paragraphs"]) == (
        "a wedding", ["Urist Bo and Kol Ax married."])
    aside = told(said(day(1), "marriage", WED), dies(day(2), 5, "Id Oz, Cook"), width=500)
    assert "Also this season: Urist Bo and Kol Ax married." in aside


def test_both_of_a_couple_have_the_wedding_in_their_lives():
    events = [said(day(1), "marriage", WED)]
    for n, who in enumerate(("Urist Bo, Miner", "Kol Ax, Cook")):
        events += [said(SUMMER + n, "citizen_lost_to_stress", f"{who} has gone berserk!"),
                   dies(AUTUMN + n, n, who)]
    lives = {life["who"]: [line for _when, line in life["beats"]]
             for life in notes.compose(seasons(*events)[2])["lives"]}
    assert lives["Urist Bo"][:2] == ["married Kol Ax", "went berserk"]
    assert lives["Kol Ax"][:2] == ["married Urist Bo", "went berserk"]


# -- the founding ------------------------------------------------------

def _founded(buildings=1):
    return [event(5, "ground_scanned", buildings=buildings),
            event(9, "population_change", population=7)]


def test_a_new_fort_begins_with_its_founding():
    page = notes.compose(seasons(*_founded())[0])
    assert (page["gist"], page["paragraphs"]) == (
        "the founding", ["Seven dwarves founded the fort."])
    text = told(*_founded(), dies(day(3), 1, "Urist Bo, Miner"), width=500)
    assert "Also this season: Seven dwarves founded the fort." in text


def test_a_fort_the_logger_joined_late_is_not_founded_again():
    assert "founded" not in told(*_founded(buildings=40))
    later = [event(1, "session_started")] + [
        {**row, "absolute_tick": row["absolute_tick"] + SUMMER, "tick": SUMMER + 5,
         "season": "summer"} for row in _founded()]
    assert not any("founded" in notes.render(s, 500) for s in seasons(*later))


# -- a long fort, read start to finish ---------------------------------

BEAST = "forgotten beast"


def _came(tick, unit, name):
    return event(tick, "unit_arrival", unit_id=unit, name=f"{name}, Forgotten Beast",
                 race_name=BEAST)


def _wild(tick, unit, race, killer, **extra):
    return dies(tick, unit, race.title(), race, killer, BEAST,
                **{"is_animal": True, "civ_id": -1, **extra})


def _drills(tick):
    return event(tick, "report_attribution", category="Sparring")


def test_routine_is_told_only_by_a_season_with_nothing_else():
    dull = [_drills(day(1)), said(day(2), "new_mandate", "A mandate.")]
    assert "A mandate was given and the drills went on." in told(*dull)
    busy = told(*dull, dies(day(3), 1, "Urist Bo, Miner"))
    assert "drills" not in busy and "mandate" not in busy and "Also" not in busy


def test_animals_are_news_from_ten_up():
    def herd(n):
        return told(dies(1, 999, "Urist Bo, Miner"), *(
            dies(day(1) + i, i, "Horse Foal (tame)", "horse", is_animal=True, civ_id=2)
            for i in range(n)))
    assert "animals died" not in herd(9) and "Ten animals died." in herd(10)


def _crowded():
    """A season with more to tell than there is room for."""
    return [dies(day(1), 1, "Urist Bo, Miner"),
            *(said(day(2 + n), "strange_mood", f"Kol A{n}, Cook is taken by a fey mood!")
              for n in range(5)),
            said(day(10), "caravan_arrival", "A caravan."),
            said(day(11), "stressed_citizen", "Id Oz, Cook has slipped into depression..."),
            said(day(12), "citizen_tantrum", "Id Oz, Cook is throwing a tantrum!")]


def test_the_least_goes_first_and_a_death_never_does():
    built = seasons(*_crowded())
    season = {**built[0], "learned": [("Ast Ur", 112)]}
    aside = " ".join(notes.compose(season)["aside"])
    assert "Ast Ur was found to have died in 112." in aside
    assert "caravan" not in aside and "close to breaking" not in aside
    # Told after the caravan would have been, and worth more than it.
    assert aside.count("fey mood") == 5 and "Id Oz, a cook, threw a tantrum." in aside


def test_seasons_led_by_beasts_are_told_apart():
    omot, kulur, simo = 'Omot Ax "Waves"', 'Kulur Bo "The Ash"', "Simo"
    built = seasons(
        _came(day(1), 1, omot), _came(day(1), 2, kulur),
        dies(day(2), 1, f"{omot}, Forgotten Beast", BEAST, 2, BEAST),
        _came(SUMMER, 3, simo),
        dies(AUTUMN, 3, f"{simo}, Forgotten Beast", BEAST, 2, BEAST))
    assert [notes.compose(s)["gist"] for s in built] == [
        "the end of Omot Waves", "the coming of Simo", "the end of Simo"]
    first = notes.compose(built[0])["paragraphs"][0]
    assert first.startswith("Two forgotten beasts came: ") and "; and " in first
    # Whole once, then by the first name.
    assert first.count("Omot Waves") == 1 and first.endswith("Kulur killed another, Omot.")


def test_a_title_too_long_for_its_line_counts_them():
    names = [f'{first} Ax "{first}breaker the Everlasting"' for first in ("Ab", "Ec", "Id")]
    page = notes.compose(seasons(
        *(_came(day(1), n, name) for n, name in enumerate(names)),
        *(dies(day(2), n, f"{name}, Forgotten Beast", BEAST)
          for n, name in enumerate(names)))[0])
    assert page["gist"] == "the end of three forgotten beasts"


def test_a_pet_or_a_visitor_is_never_told_as_hunting():
    came = _came(day(1), 1, "Simo")
    assert "crundle" not in told(came, _wild(day(2), 5, "crundle", 1))
    assert "killed ten crundles" in told(
        came, *(_wild(day(2), 5 + n, "crundle", 1) for n in range(10)))
    assert "killed a dog" in told(came, _wild(day(2), 5, "dog", 1, civ_id=2))
    assert "killed a human" in told(came, _wild(day(2), 5, "human", 1, is_animal=False))
    # With nothing else to its name, what it hunts is the news.
    later = told(came, _wild(SUMMER, 5, "crundle", 1), season=1)
    assert "The forgotten beast Simo killed a crundle." in later


HERO = 'Rakust Sital Urthaz Emäth "Gird the Brazen Bog"'


def _hero(*more):
    return [dies(day(1), 1, f"{HERO}, Spearmaster"), dies(day(2), 2, "Kol Ax, Cook"), *more]


def test_an_earned_title_is_left_to_the_life_it_heads():
    page = notes.compose(seasons(*_hero())[0])
    assert page["gist"] == "the deaths of Rakust Sital and Kol Ax"
    assert page["paragraphs"][0].startswith("Rakust Sital, a spearmaster, was")
    # Two of that name, so the short one would not say which.
    shared = notes.compose(seasons(*_hero(
        dies(SUMMER, 3, "Rakust Sital, Cook")))[0])
    assert "Rakust Sital Urthaz Emäth" in shared["gist"]


def test_a_nickname_stands_for_as_much_of_the_name_as_it_replaced():
    named = {1: '`Asmel Bane\' Atol Stib "True the Cave", champion',
             2: '`Tust\' Vathez Ked Ard "Mines the Naught", Miner',
             3: '`Olin\' Shor "Goldhand", Miner'}
    assert _untitled(named) == {"`Asmel Bane' Atol Stib": "`Asmel Bane'",
                                "`Tust' Vathez Ked Ard": "`Tust' Vathez"}


def test_the_dead_who_walk_share_a_sentence():
    season = seasons(dies(day(1), 9, "Urist Bo, Miner"))[0]
    beats = [{"kind": "howled", "ghost": "Ast Ur", "tick": 1},
             {"kind": "followed", "ghost": "Kol Ax", "who": "Id Oz", "tick": 2},
             {"kind": "rested", "ghost": "Ast Ur", "tick": 3}]
    assert notes._ghosts({**season, "beats": beats}) == [
        "Two ghosts walked: Ast Ur howled through the fortress, and Kol Ax followed Id Oz.",
        "The ghost of Ast Ur was put to rest."]
    assert notes._ghosts({**season, "beats": [beats[1], beats[2]]}) == [
        "The ghost of Kol Ax followed Id Oz, and that of Ast Ur was put to rest."]
