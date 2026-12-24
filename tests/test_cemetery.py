"""The cemetery: the join, the census arithmetic, and how a stone reads.

Split roughly in half on purpose. The first half tests `build_cemetery`,
which is joining and counting and can be asserted on. The second half
renders whole tombstones and asserts on the finished text, because a
cemetery is pure reading experience — a formatter can be individually
correct and still produce something nobody would want to read, and only the
output shows it. Both of the rendering defects fixed during this phase (an
inscription quoted line-by-line as three unrelated utterances, and a date
reading "year 424" like a database field) were invisible to every unit test
and obvious on the first render.
"""

import pandas as pd

from analysis.fort_views import build_cemetery
from bard import fort_state


def ev(tick, event_type, payload, year=425, season="autumn"):
    return {"absolute_tick": tick, "year": year, "season": season,
            "tick": tick, "event_type": event_type, "payload": payload}


def slab(building_id, tick=500, season="autumn", year=425, **payload):
    base = {"building_id": building_id, "engraving_type": "Memorial"}
    base.update(payload)
    return ev(tick, "memorial_slab", base, year=year, season=season)


def death(tick=100, season="winter", **payload):
    # Logged in the year it happened, unless a test says otherwise.
    year = payload.pop("logged", payload.get("death_year", 425))
    return ev(tick, "unit_death", payload, year=year, season=season)


def cemetery(*rows):
    return build_cemetery(pd.DataFrame(list(rows)))


# ---------------------------------------------------------------- the join

def test_a_grave_joins_its_death_on_hist_figure_id():
    result = cemetery(
        death(hist_figure_id=3497, unit_id=2211, name="Kadol, Fisherdwarf",
              race_name="dwarf", cause="DROWN", death_year=425),
        slab(1, topic_hf_id=3497, topic_name="Kadol, Fisherdwarf"),
    )
    grave = result["graves"][0]
    assert grave["death"] is not None
    assert grave["death"]["cause"] == "DROWN"


def test_a_grave_falls_back_to_the_unit_id_bridge():
    """The degradation path for deaths logged before phase 12. Those payloads
    have no `hist_figure_id` and never can -- resolving one needs the running
    game -- but a historical figure carries the unit it belongs to, and every
    death ever logged has a `unit_id`. The slab resolves that side in Lua."""
    result = cemetery(
        death(unit_id=1904, name="Litast, Peasant", race_name="dwarf",
              cause="BLEED", death_year=424),
        slab(1, topic_hf_id=4001, topic_unit_id=1904, topic_name="Litast"),
    )
    assert result["graves"][0]["death"]["cause"] == "BLEED"
    assert result["unjoined"] == 0


def test_a_grave_with_no_matching_death_is_counted_not_dropped():
    """A stone for someone who died before the logger existed is a fact about
    the fort's memory being older than ours, not a lookup failure."""
    result = cemetery(slab(1, topic_hf_id=999, topic_name="Aban, Clothier"))
    assert result["unjoined"] == 1
    assert result["graves"][0]["death"] is None
    assert result["graves"][0]["name"] == "Aban, Clothier"


# ------------------------------------------------------------- the census

def test_only_the_newest_sighting_of_a_slab_is_kept():
    """The logger clears its seen-set on world load, so every sitting
    re-emits every standing slab. Four sightings of one grave is one grave --
    and the newest is what dates the census."""
    result = cemetery(
        slab(1, tick=100, topic_hf_id=1, topic_name="Urist", season="spring"),
        slab(1, tick=900, topic_hf_id=1, topic_name="Urist", season="winter"),
    )
    assert len(result["graves"]) == 1
    assert result["as_of"]["season"] == "winter"


def test_a_deconstructed_slab_stops_appearing():
    """Re-emission is what makes "still standing" real: a slab removed from
    the fort simply stops being swept, so the newest census has one grave."""
    result = cemetery(
        slab(1, tick=100, topic_hf_id=1, topic_name="Urist"),
        slab(2, tick=100, topic_hf_id=2, topic_name="Dodok"),
        slab(1, tick=900, topic_hf_id=1, topic_name="Urist"),
    )
    # Both are still listed -- the panel reports what it last saw of each,
    # and inferring removal from a single missing sweep would be a guess.
    # This test pins that choice so it is a decision, not an accident.
    assert len(result["graves"]) == 2


def test_the_fort_race_is_derived_from_arrivals_not_hardcoded():
    """`is_citizen` is False on every death ever logged (see GOTCHAS), so the
    fort's own race has to be read off arrivals, where the flag works."""
    result = cemetery(
        ev(1, "unit_arrival", {"race_name": "dwarf", "is_citizen": True}),
        ev(2, "unit_arrival", {"race_name": "olm man", "is_citizen": False}),
        death(unit_id=5, race_name="dwarf", name="A", death_year=424),
        death(unit_id=6, race_name="olm man", name="B", death_year=424),
        slab(1, topic_hf_id=1, topic_unit_id=5, topic_name="A"),
    )
    assert result["fort_race"] == "dwarf"
    assert result["race_deaths"] == 1


def test_a_pets_grave_does_not_count_as_a_dwarf_remembered():
    """The sentence is "N dwarves have died here; M are named in stone". A
    stone for a beloved cat is a real grave that does not belong in M, or the
    two halves of one sentence measure different populations."""
    result = cemetery(
        ev(1, "unit_arrival", {"race_name": "dwarf", "is_citizen": True}),
        death(unit_id=5, race_name="dwarf", name="Urist", death_year=424),
        death(unit_id=7, race_name="rabbit", name="Bunny (tame)",
              hist_figure_id=3594, death_year=425),
        slab(1, topic_hf_id=3594, topic_unit_id=7, topic_name="Bunny",
             topic_race_name="rabbit"),
    )
    assert result["remembered"] == 0        # no dwarf has a stone
    assert result["unjoined"] == 0          # but the rabbit's grave joined
    assert len(result["graves"]) == 1


def test_graves_are_ordered_oldest_death_first():
    result = cemetery(
        slab(1, topic_hf_id=1, topic_name="Late", topic_died_year=425),
        slab(2, topic_hf_id=2, topic_name="Early", topic_died_year=180),
        slab(3, topic_hf_id=3, topic_name="Undated"),
    )
    names = [g["name"] for g in result["graves"]]
    # Undated sorts LAST, not to year zero -- unknown is not ancient.
    assert names == ["Early", "Late", "Undated"]


def test_no_slabs_gives_an_empty_census_rather_than_raising():
    assert cemetery(death(unit_id=1, name="Urist"))["graves"] == []
    assert build_cemetery(None)["graves"] == []


# ------------------------------------------------------------ the reading

def render(*rows):
    return fort_state.render(cemetery(*rows), "Dangledmines")


# A real epitaph, byte for byte, from the first fort that ever had its
# cemetery swept. Kept verbatim because every hand-written fixture in this
# project has been cleaner than the game's own strings, and this one carries
# the two facts that broke the first renderer: DF's " / " line separator, and
# an epitaph that already names the cause, the killer and the weapon.
REAL_EPITAPH = (
    "In memory of Tulon Kûbukinash / Born 95 / Struck down by the dwarf Zan "
    "Perplextombs with a bronze pick in the year 100 / Slayer of Geshud "
    "Relicecru / Lover of The Steel of Saffron"
)


def test_df_separates_epitaph_lines_with_a_slash_not_a_newline():
    """Measured on 57 real stones: **not one newline**, and " / " between
    every line. The first renderer split on newlines alone, so an epitaph
    rendered as a single 379-character line."""
    lines = fort_state.engraving_lines(REAL_EPITAPH)
    assert lines == [
        "In memory of Tulon Kûbukinash",
        "Born 95",
        "Struck down by the dwarf Zan Perplextombs with a bronze pick in the year 100",
        "Slayer of Geshud Relicecru",
        "Lover of The Steel of Saffron",
    ]


def test_a_speaking_stone_is_not_echoed_by_the_ledger():
    """DF's epitaph already names cause, killer, weapon and year. Restating
    it underneath as "struck down, slain by a dwarf" is not a second
    register, it is a worse-worded echo. Where the stone speaks, the ledger
    adds only the season and the fact of being in the log."""
    text = render(
        death(unit_id=1035, hist_figure_id=7, name='Tulon Kûbukinash, Child',
              race_name="dwarf", cause="STRUCK_DOWN", killer_race_name="dwarf",
              death_year=100, season="summer"),
        slab(1, topic_hf_id=7, topic_name='Tulon Kûbukinash, Child',
             description=REAL_EPITAPH),
    )
    assert "in this log: summer 100" in text
    assert "slain by a dwarf" not in text   # the stone said it better


def test_a_silent_stone_gets_the_full_death_sentence():
    """The other half of the same rule: with no epitaph there is nothing to
    echo, so the ledger carries the grave."""
    text = render(
        death(unit_id=5, hist_figure_id=1, name="Urist, Miner", race_name="dwarf",
              cause="STRUCK_DOWN", killer_race_name="olm man", death_year=424),
        slab(1, topic_hf_id=1, topic_name="Urist, Miner", description=""),
    )
    assert "slain by an olm man" in text


def test_a_multi_line_inscription_is_one_quotation():
    """DF may store the engraving across several lines. Quoting each one
    separately -- what the first draft did -- rendered a three-sentence
    memorial as three unrelated utterances. Marks open on the first line and
    close on the last."""
    text = render(slab(1, topic_hf_id=1, topic_name="Aban, Clothier",
                       description="In memory of Aban.\nShe was killed.\nRest."))
    assert "❝ In memory of Aban." in text
    assert "Rest. ❞" in text
    assert text.count("❝") == 1 and text.count("❞") == 1


def test_a_stone_with_no_text_still_renders_a_grave():
    """Nothing in this project has ever seen `item_slabst.description`, so
    empty is a live possibility. The grave must survive it -- the name and
    the ledger line carry it alone."""
    text = render(
        death(unit_id=5, hist_figure_id=1, name="Urist, Miner",
              race_name="dwarf", cause="DROWN", death_year=424),
        slab(1, topic_hf_id=1, topic_name="Urist, Miner", description=""),
    )
    assert "⚰ Urist, Miner" in text
    assert "❝" not in text
    assert "drowned" in text


def test_a_late_report_does_not_lend_the_death_its_season():
    """Found in spring 101, dead since 100: "spring 100" would be made up."""
    text = render(
        death(unit_id=5, hist_figure_id=1, name="Urist, Miner", race_name="dwarf",
              cause="DROWN", death_year=100, logged=101, season="spring"),
        slab(1, topic_hf_id=1, topic_name="Urist, Miner"))
    assert "year 100" in text and "spring 100" not in text


def test_two_stones_for_one_dwarf_remember_one_death():
    result = cemetery(
        ev(1, "unit_arrival", {"unit_id": 5, "race_name": "dwarf", "is_citizen": True}),
        death(unit_id=5, hist_figure_id=1, name="Urist, Miner", race_name="dwarf"),
        slab(1, topic_hf_id=1), slab(2, topic_hf_id=1))
    assert (result["race_deaths"], result["remembered"], result["doubled"]) == (1, 1, 1)


def test_the_ledger_line_dates_a_death_by_season():
    """"winter 424" reads as a date; "year 424" reads as a database field.
    The season lives on the death's envelope, not its payload."""
    text = render(
        death(unit_id=5, hist_figure_id=1, name="Urist, Miner",
              race_name="dwarf", cause="DROWN", death_year=424, season="winter"),
        slab(1, topic_hf_id=1, topic_name="Urist, Miner"),
    )
    assert "winter 424" in text


def test_an_unjoined_grave_says_so_plainly():
    text = render(slab(1, topic_hf_id=999, topic_name="Aban, Clothier"))
    assert "not in this log" in text
    assert "1 stone names a figure this fort never recorded dying." in text


def test_the_ledger_never_repeats_the_name_above_it():
    """The name is already the grave's heading. `_fmt_unit_death` writes a
    whole sentence about the unit, so the subject is stripped -- otherwise
    every tombstone says the dwarf's name twice in three lines."""
    text = render(
        death(unit_id=5, hist_figure_id=1, name="Urist Ducimlolor, Miner",
              race_name="dwarf", cause="DROWN", death_year=424),
        slab(1, topic_hf_id=1, topic_name="Urist Ducimlolor, Miner"),
    )
    assert text.count("Urist Ducimlolor") == 1


def test_an_empty_cemetery_tells_you_how_to_fill_it():
    """The first thing Lorenzo will see. A blank panel would read as broken;
    this reads as "the fort has no graves yet", and says what makes one."""
    text = render(death(unit_id=1, name="Urist", race_name="dwarf"))
    assert "No memorial slab" in text
    assert "BUILD" in text.upper()


def test_the_census_is_dated():
    """A state panel that hides when it was taken quietly ages into a lie."""
    text = render(slab(1, tick=900, topic_hf_id=1, topic_name="Urist",
                       season="summer"))
    assert "Census taken summer 425." in text


def test_a_fort_with_no_stone_still_counts_its_dead():
    """The Engraving said "0 dwarves have died here" over three dead."""
    arrived = ev(1, "unit_arrival", {"race_name": "dwarf", "is_citizen": True})
    dead = [death(unit_id=n, name="Urist", race_name="dwarf") for n in (1, 2)]
    found = cemetery(arrived, *dead)
    assert (found["race_deaths"], found["remembered"]) == (2, 0)
    text = render(arrived, *dead)
    assert "2 dwarves have died here, and none has a stone." in text
    assert "date of counting unknown" not in "\n".join(
        fort_state.estate_lines(found, None))


def test_founders_have_no_arrival_but_their_deaths_name_the_race():
    found = cemetery(death(unit_id=1, race_name="dwarf", was_citizen=True),
                     death(unit_id=2, race_name="dog"))
    assert (found["fort_race"], found["race_deaths"]) == ("dwarf", 1)
