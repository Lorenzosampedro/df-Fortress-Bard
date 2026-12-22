"""A dwarf's page: what DF says changed them, in words, and nothing thin."""

import pandas as pd

from analysis.people import build_people
from analysis.seasons import build_seasons
from bard import codex, people
from tests.test_chronicle import YEAR, day, event
from tests.test_kin import death, life

# Every facet and value of df-structures' df.d_basics.xml, as shipped with
# DFHack 53.15-r2. A new one in a later DF fails here only when added here.
FACETS = """LOVE_PROPENSITY HATE_PROPENSITY ENVY_PROPENSITY CHEER_PROPENSITY
DEPRESSION_PROPENSITY ANGER_PROPENSITY ANXIETY_PROPENSITY LUST_PROPENSITY
STRESS_VULNERABILITY GREED IMMODERATION VIOLENT PERSEVERANCE WASTEFULNESS DISCORD
FRIENDLINESS POLITENESS DISDAIN_ADVICE BRAVERY CONFIDENCE VANITY AMBITION GRATITUDE
IMMODESTY HUMOR VENGEFUL PRIDE CRUELTY SINGLEMINDED HOPEFUL CURIOUS BASHFUL PRIVACY
PERFECTIONIST CLOSEMINDED TOLERANT EMOTIONALLY_OBSESSIVE SWAYED_BY_EMOTIONS ALTRUISM
DUTIFULNESS THOUGHTLESSNESS ORDERLINESS TRUST GREGARIOUSNESS ASSERTIVENESS
ACTIVITY_LEVEL EXCITEMENT_SEEKING IMAGINATION ABSTRACT_INCLINED ART_INCLINED""".split()
VALUES = """LAW LOYALTY FAMILY FRIENDSHIP POWER TRUTH CUNNING ELOQUENCE FAIRNESS DECORUM
TRADITION ARTWORK COOPERATION INDEPENDENCE STOICISM INTROSPECTION SELF_CONTROL
TRANQUILITY HARMONY MERRIMENT CRAFTSMANSHIP MARTIAL_PROWESS SKILL HARD_WORK SACRIFICE
COMPETITION PERSEVERANCE LEISURE_TIME COMMERCE ROMANCE NATURE PEACE KNOWLEDGE""".split()


def memory(thought, before, after, facet=None, value=None, year=100, tick=5):
    changed = {"facet": facet} if facet else {"value": value}
    return {"kind": "core", "emotion": "FEAR", "thought": thought, "year": year,
            "tick": tick, "before": before, "after": after, **changed}


def soul(tick, unit, name, memories=(), dreams=None):
    payload = {"unit_id": unit, "hist_figure_id": unit + 1000, "name": name,
               "memories": list(memories)}
    if dreams is not None:
        payload["dreams"] = [{"type": t, "accomplished": done} for t, done in dreams]
    return event(tick, "citizen_life", **payload)


def read(*events):
    return build_people(pd.DataFrame(sorted(events, key=lambda e: e["absolute_tick"])))


def about(*events, who=1001):
    return people.about(read(*events)[who])


def test_a_change_from_nothing_is_a_change():
    """0 is where most values start. Read as "missing", it lost a third of them."""
    page = about(soul(day(1), 1, "Urist Bo, Miner",
                      [memory("Jailed", 0, -49, value="POWER")]))
    assert page["changed"] == [("100", "was jailed", "came to scorn power")]


def test_rain_and_small_shifts_are_left_out():
    page = about(soul(day(1), 1, "Urist Bo, Miner", [
        memory("Rain", 10, 90, facet="ANXIETY_PROPENSITY"),
        memory("Decay", 40, 60, facet="ANGER_PROPENSITY")]))
    assert page["changed"] == []


def test_what_has_no_words_is_not_printed():
    page = about(soul(day(1), 1, "Urist Bo, Miner", [
        memory("Decay", 0, 50, facet="NEW_FACET"),
        memory("NewThought", 0, 50, facet="GREED")]))
    assert page["changed"] == []


def test_every_trait_and_value_has_words():
    assert set(people._FACETS) == set(FACETS) and set(people._VALUES) == set(VALUES)


def test_the_largest_three_in_the_order_they_came():
    page = about(soul(day(1), 1, "Urist Bo, Miner", [
        memory("Decay", 0, 90, facet="GREED", year=103),
        memory("Death", 0, 80, facet="HUMOR", year=101),
        memory("Kill", 0, 31, facet="VANITY", year=100),
        memory("Attacked", 0, 70, facet="PRIDE", year=102)]))
    assert [year for year, _what, _did in page["changed"]] == ["101", "102", "103"]


def test_a_dream_is_dated_only_when_it_was_seen_to_come_true():
    before = soul(day(1), 1, "Urist Bo, Miner", dreams=[("MASTER_A_SKILL", False)])
    after = soul(day(90), 1, "Urist Bo, Miner", dreams=[("MASTER_A_SKILL", True)])
    assert about(before)["dream"] == "Dreams of mastering a skill."
    assert about(after)["dream"] == "Dreamed of mastering a skill, and did."
    assert about(before, after)["dream"] == (
        "Dreamed of mastering a skill, and did, by summer 100.")
    assert about(before, death(day(2), 1, "Urist Bo, Miner"))["dream"] == (
        "Dreamed of mastering a skill.")


def test_a_parent_is_not_said_to_dream_of_children():
    page = about(soul(day(1), 1, "Urist Bo, Miner", dreams=[("START_A_FAMILY", False)]),
                 life(day(2), 1, "Urist Bo, Miner", [("CHILD", 1002, "Kol Ax, Child")]),
                 life(day(2), 2, "Kol Ax, Child"))
    assert page == {"family": "Parent of Kol Ax.", "dream": "", "changed": []}


def test_a_death_learned_late_is_dated_by_its_year():
    events = [life(day(1), 1, "Urist Bo, Miner", [("CHILD", 1002, "Kol Ax, Child")]),
              death(YEAR * 2 + day(50), 2, "Kol Ax, Child", death_year=101,
                    killer=9, by="goblin")]
    assert about(*events)["family"] == "Parent of Kol Ax, who died in 101."


def test_the_widowed_are_told_from_the_married():
    wed = [life(day(1), 1, "Urist Bo, Miner", [("SPOUSE", 1002, "Kol Ax, Cook")]),
           life(day(1), 2, "Kol Ax, Cook", [("SPOUSE", 1001, "Urist Bo, Miner")]),
           death(day(2), 2, "Kol Ax, Cook")]
    assert about(*wed)["family"] == "Widowed of Kol Ax."
    assert about(*wed, who=1002)["family"] == "Married to Urist Bo."


def test_a_name_is_raised_in_every_part():
    page = about(life(day(1), 1, "Urist Bo, Miner",
                      [("SPOUSE", 1002, "Inod ùshrir, duke of Bo")]),
                 life(day(1), 2, "Inod ùshrir, duke of Bo"))
    assert page["family"] == "Married to Inod Ùshrir, the duke of Bo."


def test_only_family_or_a_change_earns_a_page():
    events = [life(day(1), 1, "Urist Bo, Miner", friends=[(1002, 80)]),
              life(day(1), 2, "Kol Ax, Cook", friends=[(1001, 80)]),
              soul(day(2), 1, "Urist Bo, Miner", dreams=[("MASTER_A_SKILL", True)]),
              soul(day(2), 3, "Id Oz, Cook", [memory("Decay", 0, 50, facet="GREED")]),
              life(day(1), 4, "Ast Un, Cook", [("SPOUSE", 1005, "Bim Ur, Miner")]),
              life(day(1), 5, "Bim Ur, Miner"), death(day(3), 5, "Bim Ur, Miner")]
    timeline = pd.DataFrame(sorted(events, key=lambda e: e["absolute_tick"]))
    pages = codex._others(build_people(timeline), set(),
                          {s["q"]: s for s in build_seasons(timeline)})
    assert [page["who"] for page in pages] == ["Ast Un", "Bim Ur", "Id Oz"]
    assert pages[1]["beats"][-1] == ("spring 100", "was struck down")
    assert codex._others(build_people(timeline), {1003, 1004, 1005}, {}) == []
