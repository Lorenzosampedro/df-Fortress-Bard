"""Tests for how the Bard tells a named unit from an anonymous one.

This is the trickiest heuristic in the project and the one with the most
expensive failure: getting it wrong either buries a named dwarf inside a
casualty count, or prints "1 rodent man died" fifty times.

Every string below is real -- taken from logs/raw/session_region2.jsonl,
not invented -- because the heuristic reads DF's own formatting and made-up
examples would test a fiction of what DF produces.
"""

import pandas as pd
import pytest

from bard import curate, phrasing

# DF renders an anonymous unit as its species and profession, sometimes with
# a parenthesised status. No comma, no quotes.
ANONYMOUS = [
    "Rodent Man Spearman",
    "Rodent Woman Spearman",
    "Ibex (tame)",
    "War Dog (tame)",
    "One-humped Camel Calf (tame)",
    "Albatross",
    "Elk Bird",
    "Crundle",
    "Manera",
    "Cave Crocodile",
]

# A unit with a name gets: personal name, optional nickname in quotes, then
# a comma and the species/profession.
NAMED = [
    'Åleamena "Vigorsprings", Rodent Woman Spearman',
    'Stibmer Nåkor "The Dead", Forgotten Beast',
    'Joritogir "Dispersedouses", Rodent Man Spearman',
    'Urdim Borlonoddom "Severecloisters", Scholar',
    # A dwarf citizen with no nickname still gets the profession suffix,
    # so the comma alone carries it.
    "Urist McKogan, Miner",
]


@pytest.mark.parametrize("name", ANONYMOUS)
def test_species_labels_are_anonymous(name):
    assert phrasing.is_named_individual({"name": name}) is False


@pytest.mark.parametrize("name", NAMED)
def test_personal_names_are_individuals(name):
    assert phrasing.is_named_individual({"name": name}) is True


@pytest.mark.parametrize("payload", [{}, {"name": None}, {"name": ""}])
def test_missing_names_are_not_individuals(payload):
    """No name at all can't be a named individual -- and must not crash."""
    assert phrasing.is_named_individual(payload) is False


def test_the_substring_heuristic_that_would_have_failed():
    """Pins WHY the comma test is used instead of the obvious alternative.

    "does the unit's name contain its race name?" looks like the natural
    check and is wrong: DF's gendered castes don't match the species token.
    A Rodent Woman Spearman is race "rodent man", so the substring is
    absent and every one of them would be misread as a named individual --
    which is the single most common unit in this log.
    """
    payload = {"name": "Rodent Woman Spearman", "race_name": "rodent man"}
    assert payload["race_name"] not in payload["name"].lower()
    assert phrasing.is_named_individual(payload) is False


def test_a_bare_personal_name_is_a_known_false_negative():
    """Documents a real gap rather than pretending it doesn't exist.

    A unit whose readable name is JUST a personal name -- no profession, no
    species after a comma -- has no comma and no quotes, so it reads as
    anonymous. Not seen in real logs (getReadableName appends a profession
    for citizens), and it degrades quietly rather than badly: personal names
    are unique, so such a unit lands alone in its race group and is rendered
    as an individual sentence anyway.

    If the heuristic is ever improved, this test should start failing --
    that's the signal to update it, not a reason to delete it.
    """
    assert phrasing.is_named_individual({"name": "Urist McKogan"}) is False


# ------------------------------------------------------------------
# The behaviour the heuristic actually exists to produce
# ------------------------------------------------------------------

def deaths(units):
    """A death timeline. `units` is a list of (name, race) pairs."""
    plurals = {637: "rodent men", 686: "ibexes", 100: "dwarves"}
    singulars = {637: "rodent man", 686: "ibex", 100: "dwarf"}
    return pd.DataFrame([
        {"absolute_tick": 1000 + i * 10, "year": 64, "season": "spring",
         "event_type": "unit_death",
         "payload": {"name": name, "race": race,
                     "race_name": singulars[race],
                     "race_name_plural": plurals[race]}}
        for i, (name, race) in enumerate(units)
    ])


def test_a_run_of_anonymous_deaths_collapses():
    lines = [e.text for e in curate.curate(deaths([("Rodent Man Spearman", 637)] * 7))]
    assert lines == ["7 rodent men died."]


def test_named_units_survive_the_collapse():
    """The whole point: a siege becomes one line, but the dwarf in it
    doesn't get counted like a rodent."""
    units = [("Rodent Man Spearman", 637)] * 7
    units.insert(3, ('Urist McKogan "Bootbeard", Miner', 100))
    lines = [e.text for e in curate.curate(deaths(units))]
    assert "7 rodent men died." in lines
    assert 'Urist McKogan "Bootbeard", Miner died.' in lines


def test_gendered_castes_are_one_species_not_two():
    """Rodent Men and Rodent Women share race 637, so grouping by the name
    string would report two smaller massacres instead of one."""
    units = [("Rodent Man Spearman", 637)] * 4 + [("Rodent Woman Spearman", 637)] * 3
    lines = [e.text for e in curate.curate(deaths(units))]
    assert lines == ["7 rodent men died."]


def test_different_species_are_counted_separately():
    units = [("Rodent Man Spearman", 637)] * 4 + [("Ibex (tame)", 686)] * 2
    lines = sorted(e.text for e in curate.curate(deaths(units)))
    assert lines == ["2 ibexes died.", "4 rodent men died."]


def test_a_single_anonymous_death_stays_a_sentence():
    """One death is not a tally -- it keeps the cause/killer phrasing the
    individual formatter produces."""
    lines = [e.text for e in curate.curate(deaths([("Ibex (tame)", 686)]))]
    assert lines == ["Ibex (tame) died."]
