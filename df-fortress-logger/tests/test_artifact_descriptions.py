"""Phase 8: the artifact descriptions that were silently never captured.

Three separate failures, all invisible from outside, all producing a log
that looked fine:

1. `dfhack.items.getReadableDescription()` short-circuits on artifacts.
   Items.cpp's `get_base_desc` tries book title, then artifact name, then
   the decorated item description -- and the artifact branch returns early.
   So for the one case the logger filters to, it yielded the name and
   nothing else. Six real artifacts were logged with no material, no
   quality markers and no decorations, and nothing looked broken.

2. The art-image traversal read `imp.id`/`imp.subid`, which live one level
   deeper (`imp.image.id`). Reading an undeclared field raises in DFHack
   Lua, and because artifact_creation is written first, the creation event
   landed and the image event just never appeared.

3. Only the first ART_IMAGE improvement was read; every band, spike and
   encrustation on every artifact was dropped.

The Lua half can't be exercised here -- it needs a running DF. What is
testable is the half that turns those structured facts back into prose,
plus the guarantee that artifacts logged BEFORE the fix still render.
"""

import pytest

from bard import curate


def _artifact(**payload):
    base = {
        "item_id": 1,
        "item_type": "CROWN",
        "description": "Dolil Tokthat, The Locks of Scorning (Crown)",
        "quality": 5,
    }
    base.update(payload)
    return base


# ------------------------------------------------------------------
# The regression that matters most: old logs must still read.
# ------------------------------------------------------------------

def test_artifacts_logged_before_the_fix_still_render():
    """Every artifact in logs/raw predates phase 8 and has none of the new
    keys. They must degrade to the old line, not crash and not invent."""
    line = curate._fmt_artifact_creation(_artifact())
    assert line == (
        "⚒ Dolil Tokthat, The Locks of Scorning (Crown) was completed "
        "(quality 5)."
    )


def test_a_missing_description_still_names_the_item_type():
    line = curate._fmt_artifact_creation(
        {"item_id": 1, "item_type": "GOBLET", "quality": 5}
    )
    assert "an artifact (GOBLET)" in line


# ------------------------------------------------------------------
# Material and decorations -- the data that was missing.
# ------------------------------------------------------------------

def test_material_alone_is_reported():
    line = curate._fmt_artifact_creation(_artifact(material="steel"))
    assert line.endswith("Made of steel.")


def test_decorations_compose_into_prose():
    line = curate._fmt_artifact_creation(_artifact(
        material="steel",
        improvements=[
            {"type": "BANDS", "material": "rope reed cloth"},
            {"type": "SPIKES", "material": "steel"},
        ],
    ))
    assert line.endswith(
        "Made of steel, encircled with bands of rope reed cloth "
        "and menacing with spikes of steel."
    )


def test_decorations_without_a_known_material_still_read():
    """No `material` on the item, but the decorations are known."""
    line = curate._fmt_artifact_creation(_artifact(
        improvements=[{"type": "COVERED", "material": "raw adamantine"}],
    ))
    assert line.endswith("It is encrusted with raw adamantine.")


def test_repeated_identical_decorations_collapse():
    """DF records three separate bands of the same cloth as three
    improvements. Read out verbatim that stutters."""
    line = curate._fmt_artifact_creation(_artifact(
        improvements=[
            {"type": "BANDS", "material": "pig tail cloth"},
            {"type": "BANDS", "material": "pig tail cloth"},
            {"type": "BANDS", "material": "pig tail cloth"},
        ],
    ))
    assert line.count("encircled with bands of pig tail cloth") == 1


def test_same_decoration_in_different_materials_is_kept():
    """Collapsing must not go so far as to lose a real detail."""
    line = curate._fmt_artifact_creation(_artifact(
        improvements=[
            {"type": "BANDS", "material": "pig tail cloth"},
            {"type": "BANDS", "material": "silver"},
        ],
    ))
    assert "bands of pig tail cloth" in line
    assert "bands of silver" in line


def test_art_image_is_not_flattened_into_a_clause():
    """The engraved scene is the richest lore in the log and has its own
    event; reducing it to 'decorated with an image' would lose it."""
    line = curate._fmt_artifact_creation(_artifact(
        improvements=[{"type": "ART_IMAGE", "material": "steel"}],
    ))
    assert "image" not in line.lower()


def test_a_material_clause_with_no_material_is_dropped():
    """Better to say nothing than 'encircled with bands of None'."""
    line = curate._fmt_artifact_creation(_artifact(
        improvements=[{"type": "BANDS"}],
    ))
    assert "None" not in line
    assert "bands" not in line


def test_materialless_decorations_still_read():
    """WRITING and PAGES name no material by design."""
    line = curate._fmt_artifact_creation(_artifact(
        improvements=[{"type": "WRITING"}, {"type": "PAGES"}],
    ))
    assert "inscribed with writing" in line
    assert "bound with pages" in line


def test_itemspecific_names_the_part_it_added():
    line = curate._fmt_artifact_creation(_artifact(
        improvements=[
            {"type": "ITEMSPECIFIC", "specific_type": "HANDLE",
             "material": "oak"},
        ],
    ))
    assert "fitted with a handle of oak" in line


def test_an_unknown_improvement_type_is_skipped_not_guessed():
    """A future DF version adding a type must not produce invented prose."""
    line = curate._fmt_artifact_creation(_artifact(
        material="steel",
        improvements=[
            {"type": "SOME_NEW_DF_THING", "material": "steel"},
            {"type": "SPIKES", "material": "steel"},
        ],
    ))
    assert "SOME_NEW_DF_THING" not in line
    assert "menacing with spikes of steel" in line


def test_malformed_improvements_do_not_crash():
    """The payload comes off disk; a hand-edited or truncated log must not
    take the whole account down."""
    line = curate._fmt_artifact_creation(_artifact(
        improvements=["not a dict", None, {"type": "SPIKES", "material": "steel"}],
    ))
    assert "menacing with spikes of steel" in line


# ------------------------------------------------------------------
# Prose DF already wrote (statues, figurines, slabs).
# ------------------------------------------------------------------

def test_a_slab_carries_its_engraving():
    line = curate._fmt_artifact_creation(_artifact(
        item_type="SLAB",
        description="Ustuth Rimtar, Wheeledmirror (Slab)",
        art_description="this slab is engraved with the symbols of Armok",
    ))
    assert line.endswith(
        "This slab is engraved with the symbols of Armok."
    )


def test_a_statue_description_survives_alongside_decorations():
    line = curate._fmt_artifact_creation(_artifact(
        item_type="STATUE",
        material="microcline",
        improvements=[{"type": "SPIKES", "material": "silver"}],
        art_description="an image of Urist McDwarf in microcline",
    ))
    assert "Made of microcline, menacing with spikes of silver." in line
    assert line.endswith("An image of Urist McDwarf in microcline.")


@pytest.mark.parametrize("value", ["", "   ", None])
def test_an_empty_art_description_adds_nothing(value):
    line = curate._fmt_artifact_creation(_artifact(art_description=value))
    assert line.endswith("(quality 5).")
