"""The museum: the union of two streams, and how a plaque reads.

Split like `test_cemetery`, and for the same reason. The first half tests
`build_museum` — merging, dating and counting, which can be asserted on. The
second renders whole plaques and asserts on the finished text, because a
museum is pure reading experience and a formatter can be individually
correct while composing into something nobody would want to read. Both
defects fixed while building this were invisible to any unit test and
obvious on the first real render: a header hand-wrapped to 72 columns that
the TUI then wrapped again into "or made here / before the / logger ran.",
and scene lines sitting one column left of the object line above them.

The population this covers is genuinely two-sided, which is what most of
these tests are about. `artifact_creation` sees only what the fort was
watched making, but sees it completely; the daily sweep reaches everything
the fort holds, but knows only the engraving. Neither is a superset.
"""

import pandas as pd

from analysis.fort_views import build_museum
from bard import fort_state


def ev(tick, event_type, payload, year=118, season="autumn"):
    return {"absolute_tick": tick, "year": year, "season": season,
            "tick": tick, "event_type": event_type, "payload": payload}


def creation(item_id=100, tick=500, year=117, season="spring", **payload):
    base = {"item_id": item_id, "description": "Eshomumer, Silentblush (Shield)",
            "item_type": "SHIELD"}
    base.update(payload)
    return ev(tick, "artifact_creation", base, year=year, season=season)


def scene(item_id=100, improvement=1, tick=900, year=118, season="autumn",
          resolved=True, **payload):
    base = {"item_id": item_id, "improvement": improvement, "resolved": resolved}
    base.update(payload)
    return ev(tick, "artifact_image", base, year=year, season=season)


def museum(*rows):
    return build_museum(pd.DataFrame(list(rows)))


# --------------------------------------------------------- the two streams

def test_the_two_streams_describe_one_object():
    """`artifact_creation` holds the material and decorations; the sweep holds
    the engraved scene. A piece is the union, not whichever arrived first."""
    result = museum(
        creation(material="llama leather",
                 improvements=[{"type": "ART_IMAGE", "material": "llama leather"},
                               {"type": "BANDS", "material": "horse leather"}]),
        scene(elements=["the two point cut gems"]),
    )
    assert len(result["pieces"]) == 1
    work = result["pieces"][0]
    assert work["material"] == "llama leather"
    assert work["made_here"] is True
    assert [s["elements"] for s in work["scenes"]] == [["the two point cut gems"]]


def test_a_swept_artifact_the_fort_never_made_is_still_a_piece():
    """Roughly 23 of one real fort's 29 works. They arrive by trade, on a
    migrant's back, or predate the logger, so `onItemCreated` never fires and
    the sweep is the only thing that will ever see them."""
    result = museum(scene(item_id=77, name="Guiltdale (Door)",
                          elements=["the two giant hippos"], image_year=103))
    work = result["pieces"][0]
    assert work["made_here"] is False
    assert work["name"] == "Guiltdale (Door)"
    assert result["made_here"] == 0 and result["acquired"] == 1


def test_the_creation_name_beats_the_sweeps():
    """Both streams carry a readable name and they can disagree. The creation
    row's is the one the liner notes print, so the museum uses it too rather
    than letting the two views name one object differently."""
    result = museum(
        scene(name="swept name"),
        creation(description="created name"),
    )
    assert result["pieces"][0]["name"] == "created name"


def test_the_earliest_reading_of_a_scene_wins():
    """Every sitting re-sweeps from scratch, so one scene is read again in
    every session it survives into -- 334 image events for 28 objects on the
    real fort. Same rule as curate._index_artifact_scenes."""
    result = museum(
        scene(improvement=1, tick=100, elements=["the stoat"], image_year=105),
        scene(improvement=1, tick=900, elements=["the stoat"], image_year=105),
    )
    assert len(result["pieces"][0]["scenes"]) == 1


def test_two_improvements_are_two_scenes():
    result = museum(
        scene(improvement=1, elements=["the blade weed"]),
        scene(improvement=2, elements=["the many-pointed star"]),
    )
    assert len(result["pieces"][0]["scenes"]) == 2


# ------------------------------------------------------ what is not claimed

def test_unresolved_rows_do_not_mean_unread_when_something_resolved():
    """The vintage trap. Phase-10 rows carry NO `improvement` key -- a -1
    image id was misreported as `lookup_raised` back then -- so they cannot be
    matched against the resolved rows that superseded them. Two such rows sit
    on a real artifact whose scenes all read fine, and keying unread-detection
    off improvement indices would have reported it as unreadable forever."""
    result = museum(
        ev(50, "artifact_image", {"item_id": 100, "resolved": False,
                                  "unresolved_reason": "lookup_raised"}),
        scene(improvement=1, tick=900, elements=["the thick crescents"]),
    )
    assert result["pieces"][0]["unread"] is False
    assert result["unread"] == 0


def test_an_artifact_whose_every_scene_failed_is_unread():
    result = museum(scene(resolved=False, unresolved_reason="chunk_not_loaded"))
    assert result["pieces"][0]["unread"] is True
    assert result["unread"] == 1


def test_no_engraving_is_only_claimed_when_a_creation_row_proves_it():
    """Measured: the real Shoe has ZERO `ART_IMAGE` improvements, so it bears
    no engraving at all -- a fact about the object, not about our reading.
    Only an `artifact_creation` row lists every improvement, so without one
    "has no engraving" is indistinguishable from "not swept yet"."""
    made = museum(creation(improvements=[{"type": "SPIKES", "material": "silver"}]))
    assert made["pieces"][0]["no_engraving"] is True

    swept_only = museum(scene(resolved=False))
    assert swept_only["pieces"][0]["no_engraving"] is False


def test_the_maker_is_named_only_when_the_log_can_name_them():
    """`creator_hf_id` resolves against the same hf->name map the cemetery
    builds, which only holds the dead. A living maker is the normal case and
    renders as no maker rather than as an id."""
    named = museum(
        ev(10, "unit_death", {"hist_figure_id": 3503, "unit_id": 5,
                              "name": "Urist, Weaponsmith"}),
        creation(creator_hf_id=3503),
    )
    assert named["pieces"][0]["maker"] == "Urist, Weaponsmith"
    assert museum(creation(creator_hf_id=3503))["pieces"][0]["maker"] is None


# --------------------------------------------------------------- the order

def test_the_collection_is_walked_oldest_first():
    """One chronological walk, made and acquired together -- the cemetery's
    rule. It puts works older than the fort itself at the front, which on the
    real fort means year 102 against an embark around 117."""
    result = museum(
        creation(item_id=1, description="Made 117", year=117),
        scene(item_id=2, name="Engraved 102", image_year=102,
              elements=["the thick crescents"]),
        scene(item_id=3, name="Undated", elements=["the fly"]),
    )
    assert [p["name"] for p in result["pieces"]] == ["Engraved 102", "Made 117",
                                                     "Undated"]


def test_within_a_year_the_forts_own_work_keeps_its_season_order():
    """Both are dated to year 118 and only a creation row carries a tick, so
    without this a spring crown sorted after a summer chain on name alone."""
    result = museum(
        creation(item_id=1, description="Chain", year=118, season="summer",
                 tick=900),
        creation(item_id=2, description="Crown", year=118, season="spring",
                 tick=100),
    )
    assert [p["name"] for p in result["pieces"]] == ["Crown", "Chain"]


def test_an_empty_log_gives_an_empty_museum_rather_than_raising():
    assert museum(ev(1, "unit_death", {"unit_id": 1}))["pieces"] == []
    assert build_museum(None)["pieces"] == []


# ------------------------------------------------------------- the reading

def render(*rows):
    return fort_state.render_museum_page(museum(*rows), "Dangledmines")


def test_a_plaque_carries_its_object_scene_and_ledger():
    text = render(
        creation(material="llama bone", improvements=[{"type": "ART_IMAGE"}],
                 description="Lithrushibruk, The Fetid Ash (Helm)",
                 year=117, season="summer"),
        scene(elements=["the giant tortoise man"]),
    )
    assert "✦ Lithrushibruk, The Fetid Ash (Helm)" in text
    assert "Made of llama bone." in text
    assert "It bears the giant tortoise man." in text
    assert "made here · summer 117" in text


def test_every_line_of_a_plaque_hangs_at_one_indent():
    """curate's scene lines carry a 3-space inset that hangs them under an
    artifact in the liner notes. Left alone here they sat one column left of
    the object and ledger around them, which reads as a broken list rather
    than as three registers of one plaque. Invisible to every assertion about
    the formatters, obvious on the first render."""
    text = render(
        creation(material="silver", improvements=[{"type": "ART_IMAGE"}],
                 year=118, season="spring"),
        scene(elements=["the thin cross"]),
    )
    lines = {line.strip(): len(line) - len(line.lstrip())
             for line in text.splitlines() if line.strip()}
    # Selected by CONTENT, never by indent -- an earlier version of this test
    # filtered for lines starting with four spaces and then asserted they
    # started with four spaces, so the three-space scene lines it existed to
    # catch were excluded from the sample and it passed against the bug.
    assert lines["Made of silver."] == 4                    # the object
    assert lines["It bears the thin cross."] == 4           # the scene
    assert lines["made here · spring 118"] == 4             # the ledger


def test_a_repeated_scene_is_printed_once():
    """Two ART_IMAGE improvements can be genuinely different images that
    depict the same subject -- a real braies carries "Medtob Thinaxes" twice.
    Printed as-is they read as a rendering bug. curate._scene_lines already
    knows this, which is why it is called rather than reimplemented."""
    text = render(
        scene(improvement=1, elements=["Medtob Thinaxes"]),
        scene(improvement=2, elements=["Medtob Thinaxes"]),
    )
    assert text.count("It bears Medtob Thinaxes.") == 1


def test_the_ledger_does_not_drone_on_acquired_pieces():
    """"This fort never logged its making" is true of 23 of 29 real works, and
    printed on each of them it stops being information. The header already
    gives the count and the missing object line already says which ones, so an
    acquired piece gets its engraving's date alone."""
    text = render(scene(name="Guiltdale (Door)", image_year=103,
                        elements=["the two giant hippos"]))
    assert "engraved in year 103" in text
    assert "never logged" not in text


def test_a_piece_with_no_engraving_says_so_as_a_fact_about_the_object():
    text = render(creation(description="Borik Koman, The Trench of Spreading (Shoe)",
                           material="cave spider silk",
                           improvements=[{"type": "SPIKES", "material": "silver"}],
                           year=117, season="autumn"))
    assert "bears no engraved scene" in text
    assert "has not been read" not in text


def test_an_unread_engraving_is_a_different_sentence_from_no_engraving():
    text = render(scene(name="Elderbog (Grate)", resolved=False,
                        unresolved_reason="chunk_not_loaded"))
    assert "its engraving has not been read yet" in text
    assert "bears no engraved scene" not in text


def test_the_header_says_seen_rather_than_held():
    """The one claim the museum must not make. Unlike a slab -- where
    re-emission every sweep makes "still standing" free -- the sweep
    suppresses re-emission within a session, so an artifact stolen, traded or
    melted goes on appearing exactly as before."""
    text = render(creation(), scene())
    assert "have been seen in this fort" in text or \
           "has been seen in this fort" in text
    assert "are held" not in text


def test_no_header_line_is_hand_wrapped():
    """A line broken to fit 72 columns gets wrapped a second time by the TUI,
    which produced "or made here / before the / logger ran." on a real screen.
    One sentence per line; the layout does the wrapping."""
    text = render(creation(item_id=1), scene(item_id=2, name="Elsewhere",
                                             elements=["the fly"]))
    header = [line for line in text.splitlines()
              if line.startswith("  ") and not line.startswith("    ")
              and "✦" not in line and "──" not in line]
    for line in header:
        assert line.rstrip().endswith(".") or line.rstrip().endswith(":"), line


def test_an_empty_museum_tells_you_how_it_fills():
    text = render(ev(1, "unit_death", {"unit_id": 1}))
    assert "No artifact has been seen" in text
    assert "sweep" in text


def test_the_museum_is_dated_by_its_own_sweep():
    """Sections are dated per sweep, not per page: the slab sweep and the
    artifact sweep succeed at different moments, so one shared "as of" would
    be right for at most one of them."""
    text = render(scene(tick=900, year=118, season="summer",
                        elements=["the fly"]))
    assert "Census taken summer 118." in text


def test_the_museum_is_as_new_as_its_newest_work():
    """It read "Census taken autumn 9" over a shield made in spring 10."""
    from analysis.fort_views import build_museum
    rows = [{"absolute_tick": tick, "tick": tick, "year": year, "season": season,
             "event_type": kind, "payload": {"item_id": item, "description": "Rath"}}
            for tick, year, season, kind, item in (
                (1, 9, "autumn", "artifact_image", 1),
                (9, 10, "spring", "artifact_creation", 2))]
    as_of = build_museum(pd.DataFrame(rows))["as_of"]
    assert (as_of["season"], as_of["year"]) == ("spring", 10)
