"""Who the dead were to each other: true, worth saying, and never guessed.

The fixture is cut from a scripted playtest of a real fort, five dwarves dead
in one fight, and the page below is the sample agreed for phase 41.
"""

from pathlib import Path

import pandas as pd

from analysis import fort_views, ingest, kin
from analysis.losses import build_losses
from analysis.seasons import build_seasons
from bard import fort_state, notes
from tests.test_chronicle import day, event
from tests.test_notes import dies, seasons

FIGHT = Path(__file__).parent / "fixtures" / "kin_dangledmines.jsonl"


def life(tick, unit, name, family=(), friends=(), hf=None):
    return event(tick, "citizen_life", unit_id=unit, hist_figure_id=hf or unit + 1000,
                 name=name,
                 family=[{"type": kind, "hf": of, "name": who} for kind, of, who in family],
                 bonds=[{"hf": of, "love": love} for of, love in friends])


def lead(*events):
    return " ".join(notes.compose(seasons(*events)[0])["paragraphs"])


def death(tick, unit, name, **extra):
    return dies(tick, unit, name, hist_figure_id=unit + 1000, **extra)


def test_the_agreed_page():
    page = notes.compose(build_seasons(ingest.load_timeline(FIGHT))[-1])
    assert page["paragraphs"] == [
        "The olm men killed five dwarves. Tathmörul Duskpage killed two of them, "
        "Rimtar Tâmoldeduk and Îton Giginadil, with the same copper spear. "
        "Dastot Litastsåkzul, Lokum Sanrebsazir and Kivish Akmeshkulet died too. "
        "The fort had numbered 60; 55 were left.",
        "Rimtar was married to Thob Obokgusil, Lokum to Mistêm Arekthîkut and "
        "Kivish to Litast Ishendîshmab, who all outlived them. Dastot and Îton had "
        "the same mother. Lokum and Kivish were friends."]


def test_a_death_older_than_the_ids_is_joined_by_its_stone():
    """Nish died in 113, before deaths carried a figure; the slab has both."""
    timeline = ingest.load_timeline(FIGHT)
    (grave,) = fort_views.build_cemetery(timeline)["graves"]
    assert fort_state.grave_kin(grave) == (
        "Child of Vabôk Batôkåblel Nekik, the militia commander.")
    assert "    Child of Vabôk" in "\n".join(
        fort_state.render_cemetery(fort_views.build_cemetery(timeline)))


def test_a_name_alone_never_joins_two_dwarves():
    said = lead(dies(day(1), 1, "Urist Bo, Child"),
                life(day(2), 2, "Kol Ax, Miner", [("CHILD", 1001, "Urist Bo, Child")]))
    assert "child of" not in said


def test_a_unit_id_given_out_twice_is_not_one_dwarf():
    said = lead(dies(day(1), 1, "Urist Bo, Miner"),
                life(day(2), 1, "Id Oz, Cook", [("SPOUSE", 1002, "Kol Ax, Miner")]),
                life(day(2), 2, "Kol Ax, Miner"))
    assert "married" not in said


def test_kin_the_log_never_met_are_not_named():
    said = lead(life(day(1), 1, "Urist Bo, Miner", [("MOTHER", 77, "Ast Far, mayor")]),
                death(day(2), 1, "Urist Bo, Miner"))
    assert "Ast" not in said


def test_outlived_needs_somebody_seen_afterwards():
    wed = [life(day(1), 1, "Urist Bo, Miner", [("SPOUSE", 1002, "Kol Ax, Cook")]),
           life(day(1), 2, "Kol Ax, Cook"), death(day(2), 1, "Urist Bo, Miner")]
    assert "Urist was married to Kol Ax." in lead(*wed)
    assert "Urist was married to Kol Ax, who outlived them." in lead(
        *wed, event(day(3), "citizen_census", population=1, unit_ids=[2]))


def test_a_couple_who_died_together_are_told_once():
    said = lead(life(day(1), 1, "Urist Bo, Miner", [("SPOUSE", 1002, "Kol Ax, Cook")]),
                life(day(1), 2, "Kol Ax, Cook", [("SPOUSE", 1001, "Urist Bo, Miner")]),
                death(day(2), 1, "Urist Bo, Miner"), death(day(2) + 5, 2, "Kol Ax, Cook"))
    assert said.count("married") == 1 and "Urist and Kol were married." in said


def test_friendship_needs_both():
    def told(back):
        return lead(life(day(1), 1, "Urist Bo, Miner", friends=[(1002, 80)]),
                    life(day(1), 2, "Kol Ax, Cook", friends=[(1001, back)]),
                    death(day(2), 1, "Urist Bo, Miner"),
                    death(day(2) + 5, 2, "Kol Ax, Cook"))
    assert "Urist and Kol were friends." in told(50)
    assert "friends" not in told(30)


def test_two_of_one_first_name_keep_their_whole_names():
    said = lead(life(day(1), 1, "Lokum Bo, Miner", friends=[(1002, 80)]),
                life(day(1), 2, "Lokum Ax, Cook", friends=[(1001, 80)]),
                death(day(2), 1, "Lokum Bo, Miner"), death(day(2) + 5, 2, "Lokum Ax, Cook"))
    assert "Lokum Bo and Lokum Ax were friends." in said


def test_a_massacre_counts_the_widowed_and_names_nobody():
    events = []
    for n in range(1, 6):
        events += [life(day(1), n, f"A{n} Bo, Miner", [("SPOUSE", 1050 + n, "")]),
                   life(day(1), 50 + n, f"Z{n} Ax, Cook"),
                   death(day(2) + n, n, f"A{n} Bo, Miner")]
    said = lead(*events)
    assert "Five of the dead were married to somebody who was not among them." in said
    assert "Z1" not in said


def test_one_weapon_is_told_only_when_it_is_known_to_be_one():
    def told(second):
        return lead(*(death(day(1) + n, n, f"{who}, Miner", killer=9, by="olm man",
                            weapon={"type": "WEAPON", "name": "iron spear", "item_id": item})
                      for n, who, item in ((1, "Urist Bo", 5), (2, "Kol Ax", second),
                                           (3, "Id Oz", 5))),
                    event(day(2), "death_record", victim_hf=1001, slayer_hf=70,
                          slayer_name='Tath "Dusk"', slayer_race_name="olm man"))
    assert "Tath Dusk killed three dwarves with the same iron spear." in told(5)
    assert "same" not in told(6)


def test_the_worlds_record_names_a_killer_the_body_does_not():
    events = [death(day(1), 1, "Urist Bo, Miner"),
              event(day(2), "death_record", victim_hf=1001, slayer_hf=70,
                    slayer_name='Tath "Dusk"', slayer_race_name="olm man",
                    weapon={"type": "WEAPON", "name": "copper spear", "item_id": 5})]
    assert "struck down by the olm man Tath Dusk with a copper spear." in lead(*events)
    (lost,) = build_losses(pd.DataFrame(events))["deaths"]
    assert lost["killer_id"] < 0, "a figure's id must not pass for a unit's"


def test_the_first_id_of_all_is_an_id():
    assert [kin._id(value) for value in (0, 7.0, -1, None, float("nan"))] == [
        0, 7, None, None, None]


def test_a_log_without_lives_has_no_kin():
    found = kin.build_kin([death(day(1), 1, "Urist Bo, Miner")])
    assert kin.of(found, 1001) == [] and kin.of(found, None) == []
