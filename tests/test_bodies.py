"""Every creature in the game gets the right standard body, or an honest none.

The quiet failure is a wrong statue: an eagle on four legs raises nothing.
`fixtures/creature_names.json` holds DF's own answer, names only: the nouns
its generator can pick, by the body it builds them on, and every hand-written
creature by the first body token in its raws.
"""

import json
import re
from pathlib import Path

import pytest

from bard.bodies import _BODY_OF, _PARTS_OF, BODIES, shape

HERE = Path(__file__).parent
NAMES = json.loads((HERE / "fixtures/creature_names.json").read_text("utf8"))
PAGE = (HERE.parent / "bard/codex.html").read_text("utf8")

# Which of our bodies may stand for each of the game's.
FITS = {
    "AMORPHOUS": "blob", "QUADRUPED": "bulky slinky ape", "HUMANOID": "person",
    "INSECT": "insect", "INSECT_LARVA": "worm", "SPIDER": "spider scorpion",
    "SCORPION": "scorpion", "TEN_LEGGED": "spider",
    "TEN_LEGGED_LOBSTERFORM": "scorpion",
    "EIGHT_LEGGED_LOBSTERFORM": "scorpion", "EIGHT_LEGGED": "crab",
    "WORM": "worm", "SNAKE": "snake", "TWO_LEGS_NO_ARMS": "bird",
    "BIPEDAL_DINOSAUR": "dinosaur", "QUADRUPED_FRONT_GRASP": "ape",
    "TWO_LEGS_NO_ARMS_HUMANOID": "bird", "NO_LIMB": "finned",
    "QUADRUPED_NECK": "bulky slinky ape", "QUADRUPED_NECK_HOOF": "bulky",
    "QUADRUPED_NECK_FRONT_GRASP": "ape",
    "HUMANOID_ARMLESS_NECK": "bird dinosaur",
    "HUMANOID_NECK": "person dinosaur", "HUMANOID_SIMPLE": "person blob",
    "BASIC_2PARTBODY": "fish snake finned",
    "BASIC_1PARTBODY": "worm blob snake", "CRAB_BODY": "crab",
}
# The game's own odd ones, where the animal beats its template.
ODD = {"mantis": "insect", "kangaroo": "dinosaur", "antlion larva": "worm",
       "tiktaalik": "slinky", "crab man": "person"}
ALL = [(source, token, name) for source, by in NAMES.items()
       for token, names in by.items() for name in names]


def test_the_list_is_the_whole_game():
    assert len(ALL) > 1150


def test_every_creature_in_the_game_has_a_fitting_body():
    wrong = []
    for _, token, name in ALL:
        body = shape(name)["body"]
        fits = ODD.get(name) or ("person merfolk" if name.endswith(" man")
                                 else FITS.get(token, " ".join(BODIES)))
        if body not in fits.split():
            wrong.append((name, token, body))
    assert not wrong


def test_a_generated_beast_is_shaped_by_its_sentence_not_its_race():
    for token, nouns in NAMES["generated"].items():
        for noun in nouns:
            got = shape("forgotten beast", f"A towering {noun}.  It squirms "
                        "and fidgets.  Beware its poisonous vapors!")
            assert got["body"] in (ODD.get(noun) or FITS[token]).split(), noun
            twisted = shape("forgotten beast", f"A great {noun} twisted into "
                            "humanoid form.  It is ravening.")
            assert twisted["body"] == "person", noun


@pytest.mark.parametrize("name, description", [
    ("forgotten beast", ""), ("zorblax", ""), ("green brute", ""),
    ("merchant", ""), ("zorblax", "A distant and important thing."),
    ("zorblax", "A thing that wears a medallion."), (None, None)])
def test_what_nothing_describes_gets_no_body(name, description):
    assert shape(name, description)["body"] is None


def test_an_unknown_name_is_placed_by_its_description():
    assert shape("zorblax", "A small insect of the deep.")["body"] == "insect"


@pytest.mark.parametrize("name, body, parts", [
    ("triton", "merfolk", {}), ("rhinoceros beetle", "insect", {"horns": 1}),
    ("giant toad", "bulky", {}), ("giant", "person", {}),
    ("lyrebird", "bird", {}), ("spider monkey", "ape", {}),
    ("olm man", "person", {"head": "slinky"}),
    ("elephant", "bulky", {"trunk": "long", "tusks": 2})])
def test_names_that_hold_another_animal(name, body, parts):
    got = shape(name)
    assert got["body"] == body
    assert parts.items() <= got.items()


def test_the_games_own_animal_is_not_bent_by_a_vague_sentence():
    got = shape("dragonfly", "A tiny insect with wings and a long tail.")
    assert got["wings"] == "insect" and "tails" not in got


def test_the_sentence_gives_the_parts():
    thomo = shape("forgotten beast", "An enormous dimetrodon with external "
                  "ribs.  It has two short tails and it squirms and fidgets.  "
                  "Beware its webs!")
    assert thomo == {"body": "slinky", "noun": "dimetrodon", "eyes": 2,
                     "sail": True, "ribs": True, "tails": 2,
                     "tailsize": "short", "webs": True}
    kulur = shape("forgotten beast", "A gigantic hairy sauropod.  It has three "
                  "long, straight horns.  Its lemon hair is very curly.  "
                  "Beware its deadly spittle!")
    assert (kulur["neck"], kulur["horns"], kulur["hornsize"], kulur["colour"],
            kulur["fumes"]) == ("long", 3, "long", "lemon", "venom")


def test_the_page_can_draw_every_body_and_every_part():
    block = PAGE[PAGE.index("const BODIES = {"):PAGE.index("let foe = null;")]
    drawn = set(re.findall(r"^  ([a-z]+): \(?[ow]", block, re.M))
    assert drawn == set(BODIES) == set(_BODY_OF.values())
    parts = {part.split("=")[0] for had in _PARTS_OF.values() for part in had}
    assert not {p for p in parts if not re.search(rf"\bw\.{p}\b", block)}
    assert set(_PARTS_OF) <= set(_BODY_OF)
