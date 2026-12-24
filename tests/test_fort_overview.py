"""The Overview and the Depths: the two censuses of a fort's present.

Split the same way as `test_cemetery` and `test_museum` — the builders first,
because binning and accumulation can be asserted on, then the rendered text,
because a panel is a reading experience and a formatter can be individually
correct while composing into something nobody would want to read.

Most of what is tested here is chosen for one property: it fails **silently**.
A stress scale read the wrong way round reports a fort in crisis as ecstatic
and raises nothing. A share divided by an assumed twelve samples overstates
every level in the last partial day of every sitting, plausibly. A surface
taken as the highest level with any open sky rather than the busiest one
measures the whole fort's depth from the top of a hill one dwarf climbed once.
None of those look like bugs in the output; they look like facts about the
fort.
"""

import pandas as pd

from analysis.fort_views import (
    _STRESS_CUTOFFS,
    build_depths,
    build_overview,
    build_spirits,
    build_terrain,
    stress_category,
)
from bard import fort_state


def ev(tick, event_type, payload, year=118, season="autumn"):
    return {"absolute_tick": tick, "year": year, "season": season,
            "tick": tick, "event_type": event_type, "payload": payload}


def census(tick=1000, stress=(0,), population=None, soulless=0,
           cutoffs=_STRESS_CUTOFFS, year=118, season="winter"):
    stress = list(stress)
    payload = {
        "population": len(stress) + soulless if population is None else population,
        "soulless": soulless,
        "unit_ids": list(range(400, 400 + len(stress))),
        "stress": stress,
    }
    if cutoffs is not None:
        payload["stress_cutoffs"] = list(cutoffs)
    return ev(tick, "citizen_census", payload, year=year, season=season)


def activity(tick=1000, samples=12, z=(100,), present=(12,), working=None,
             outside=None, year=118, season="winter"):
    payload = {"samples": samples, "z": list(z), "present": list(present),
               "working": list(working if working is not None else present),
               "outside": list(outside if outside is not None
                               else [0] * len(z))}
    return ev(tick, "level_activity", payload, year=year, season=season)


def terrain(tick=100, regions=None, year=117, season="spring", **payload):
    base = {"x_count": 192, "y_count": 192, "z_count": 138,
            "tiles_sampled": 144,
            "regions": regions if regions is not None else [
                {"region_x": 47, "region_y": 122, "samples": 100,
                 "biome": "MARSH_TEMPERATE_FRESHWATER",
                 "biome_type": "Temperate Freshwater Marsh",
                 "region_english": "The Bogs of Whispering",
                 "region_name": "Ustuthkiwed", "region_type": "Swamp",
                 "savagery": 71, "evilness": 44, "rainfall": 78,
                 "drainage": 21, "vegetation": 66, "temperature": 16}]}
    base.update(payload)
    return ev(tick, "fort_terrain", base, year=year, season=season)


def frame(*rows):
    return pd.DataFrame(list(rows))


# ------------------------------------------------------------ stress binning

def test_zero_is_the_most_stressed_end_of_the_scale():
    """DFHack's scale runs 0 = Miserable to 6 = Ecstatic
    (docs/dev/Lua API.rst:1992). Read the other way round, a fort in crisis
    renders as blissful and nothing raises — the whole panel would be a lie
    that looks like good news.
    """
    assert stress_category(60000, _STRESS_CUTOFFS) == 0
    assert stress_category(-200000, _STRESS_CUTOFFS) == 6


def test_every_cutoff_boundary_falls_on_the_documented_side():
    """`Units::getStressCategoryRaw` uses `>=`, so a value exactly on a cutoff
    belongs to the MORE stressed band. Off by one here misfiles a whole
    band's worth of dwarves and the histogram still adds up."""
    for index, cutoff in enumerate(_STRESS_CUTOFFS):
        assert stress_category(cutoff, _STRESS_CUTOFFS) == index
    # Seven cutoffs make seven categories, 0-6: the last one is the floor
    # rather than a boundary into an eighth, so anything below it stays there.
    for index, cutoff in enumerate(_STRESS_CUTOFFS[:-1]):
        assert stress_category(cutoff - 1, _STRESS_CUTOFFS) == index + 1
    last = len(_STRESS_CUTOFFS) - 1
    assert stress_category(_STRESS_CUTOFFS[-1] - 1, _STRESS_CUTOFFS) == last


def test_names_follow_dfhacks_own_words():
    result = build_spirits(frame(census(stress=[60000, 0, -200000])))
    named = {row["name"]: row["count"] for row in result["categories"]}
    assert named["Miserable"] == 1
    assert named["Content"] == 1
    assert named["Ecstatic"] == 1


def test_an_unfamiliar_scale_is_binned_but_not_named():
    """A DFHack whose cutoffs changed length still bins correctly, and must
    not label the result with names describing a scale it no longer is."""
    result = build_spirits(frame(census(stress=[0], cutoffs=[100, -100, -200])))
    assert [row["name"] for row in result["categories"]] == [
        "level 2", "level 1", "level 0"]


def test_a_census_without_cutoffs_falls_back_rather_than_guessing():
    result = build_spirits(frame(census(stress=[60000], cutoffs=None)))
    assert result["cutoffs"] == list(_STRESS_CUTOFFS)
    assert result["categories"][-1]["name"] == "Miserable"


def test_soulless_citizens_are_counted_but_never_binned():
    """`Units::getStressCategory` returns the middle category for a unit with
    no soul (Units.cpp:2119-2123), which would file them as Content. The Lua
    leaves them out of the arrays; this is the assertion that the two numbers
    stay distinguishable."""
    result = build_spirits(frame(census(stress=[0, 0], soulless=3)))
    assert result["counted"] == 2
    assert result["soulless"] == 3
    assert result["population"] == 5
    assert sum(row["count"] for row in result["categories"]) == 2


def test_the_average_is_a_median_category_not_a_mean_of_stress():
    """One dwarf at +60,000 among nine calm ones drags a MEAN into the
    unhappy bands while the fort is fine. The median names the citizen in the
    middle, which is what a player can act on."""
    result = build_spirits(frame(census(stress=[60000] + [-30000] * 9)))
    assert result["median"]["name"] == "Happy"
    assert result["below"] == 1
    assert result["above"] == 9


def test_the_newest_census_wins_outright():
    result = build_spirits(frame(
        census(tick=100, stress=[60000] * 5),
        census(tick=900, stress=[-60000] * 3),
    ))
    assert result["counted"] == 3
    assert result["median"]["name"] == "Ecstatic"


# ---------------------------------------------------------------- the depths

def test_sightings_accumulate_across_every_flush():
    """The one state view that sums rather than superseding: "where does this
    fort happen" is a question about elapsed time."""
    result = build_depths(frame(
        activity(tick=100, z=[100], present=[6]),
        activity(tick=200, z=[100], present=[6]),
    ))
    assert result["sightings"] == 12
    assert result["levels"][0]["present"] == 12
    assert result["samples"] == 24


def test_a_partial_flush_is_weighted_by_what_it_holds():
    """A session-end flush writes however many passes it had reached, so
    nothing may divide by an assumed twelve. Dividing each flush by 12 and
    averaging would rate the five-pass level as heavily as the twelve-pass
    one — overstating the last partial day of every sitting, plausibly and
    invisibly."""
    result = build_depths(frame(
        activity(tick=100, samples=12, z=[100], present=[120]),
        activity(tick=200, samples=5, z=[90], present=[5]),
    ))
    shares = {row["z"]: row["share"] for row in result["levels"]}
    assert shares[100] == 120 / 125
    assert round(shares[90], 4) == round(5 / 125, 4)


def test_a_truncated_event_loses_its_tail_not_the_whole_census():
    """Parallel arrays can arrive short — a half-written line, an encoder that
    gave up. zip-to-shortest keeps every level the event did describe."""
    result = build_depths(frame(
        ev(100, "level_activity", {"samples": 12, "z": [100, 90, 80],
                                   "present": [10, 5], "working": [1],
                                   "outside": []})))
    assert {row["z"] for row in result["levels"]} == {100, 90}
    assert result["levels"][0]["working"] == 1


def test_the_surface_is_the_busiest_open_air_level_not_the_highest():
    """One dwarf climbing a hill puts a single open-air sighting on a level
    nobody works. Taking the maximum would measure the whole fort's depth
    from the top of that hill, shifting every label by the height of the
    hill — and every number would still look reasonable."""
    result = build_depths(frame(activity(
        z=[120, 112, 100], present=[1, 400, 300],
        outside=[1, 400, 0])))
    assert result["surface_z"] == 112
    depths = {row["z"]: row["depth"] for row in result["levels"]}
    assert depths[112] == 0
    assert depths[100] == 12
    assert depths[120] == -8


def test_no_open_sky_means_no_depth_is_claimed():
    """DF has no surface field and DFHack no call for one. Until a citizen is
    seen under open sky there is no baseline, and inventing one (z_count, the
    highest level seen) would be a guess wearing a measurement's clothes."""
    result = build_depths(frame(activity(z=[100, 90], present=[5, 5])))
    assert result["surface_z"] is None
    assert all(row["depth"] is None for row in result["levels"])


def test_recent_is_scoped_to_the_newest_year_alone():
    result = build_depths(frame(
        activity(tick=100, year=117, z=[112], present=[100]),
        activity(tick=900, year=118, z=[90], present=[50]),
    ))
    assert result["recent_year"] == 118
    assert result["recent_sightings"] == 50
    recent = {row["z"]: row["recent_share"] for row in result["levels"]}
    assert recent[90] == 1.0
    assert recent[112] == 0.0


def test_levels_are_ranked_by_presence():
    result = build_depths(frame(activity(
        z=[110, 100, 90], present=[1, 50, 10])))
    assert [row["z"] for row in result["levels"]] == [100, 90, 110]


# --------------------------------------------------------------- the overview

def test_population_prefers_whichever_source_is_newer():
    """`population_change` fires only on change, so its newest row can be a
    season old; `citizen_census` fires daily. They cannot disagree at equal
    age — both count `dfhack.units.getCitizens()` — so the tie-break is
    purely recency."""
    result = build_overview(frame(
        ev(100, "population_change", {"population": 40}, year=117),
        census(tick=900, stress=[0] * 60, population=61),
    ))
    assert result["population"] == 61
    assert result["population_as_of"]["tick"] == 900

    older_census = build_overview(frame(
        census(tick=100, stress=[0] * 12, population=12),
        ev(900, "population_change", {"population": 55}),
    ))
    assert older_census["population"] == 55


def test_peak_and_low_come_from_the_whole_history():
    result = build_overview(frame(
        ev(100, "population_change", {"population": 17}, year=114),
        ev(200, "population_change", {"population": 71}, year=116),
        ev(300, "population_change", {"population": 60}, year=118),
    ))
    assert (result["peak"], result["peak_year"]) == (71, 116)
    assert (result["low"], result["low_year"]) == (17, 114)


def test_the_newest_survey_wins_and_shares_are_derived():
    """Terrain does not change, so two surveys are two answers to one
    question and the later one was taken by the later build of the Lua.
    Merging them would preserve a fixed bug forever."""
    result = build_terrain(frame(
        terrain(tick=100, regions=[{"biome_type": "Ocean", "samples": 9}]),
        terrain(tick=900),
    ))
    assert result["regions"][0]["biome_type"] == "Temperate Freshwater Marsh"
    assert result["regions"][0]["share"] == 1.0
    assert result["z_count"] == 138


# ------------------------------------------------------------- what it reads

def render_overview(*rows, cemetery=None, museum=None):
    events = frame(*rows)
    return "\n".join(fort_state.render_overview(
        build_overview(events), cemetery or {}, museum or {}))


def test_the_ground_reads_as_a_place():
    text = render_overview(terrain())
    assert "A temperate freshwater marsh (100%)." in text
    assert ("The region is The Bogs of Whispering — Ustuthkiwed in the tongue "
            "of the fort.") in text
    assert "Untamed Wilds · savagery 71 · evil 44" in text
    # A 0-100 worldgen slider, NOT a temperature in Urists — see the comment
    # above `ground_lines`. The first real survey returned 49, which read as
    # "-5528 °C on average" under a biome DF calls Temperate.
    assert "temperature 16" in text
    assert "°C" not in text
    assert "The map is 192 × 192 tiles and 138 levels deep." in text


def test_a_survey_with_no_caption_prints_no_prose():
    """A biome with no readable caption must not become a sentence. The enum
    key reads as `MARSH_TEMPERATE_FRESHWATER`, and prose that reads as an
    enum name is the defect phase 9 shipped three times — so the key goes on
    the data line, where a token looks like a token."""
    text = render_overview(terrain(regions=[
        {"biome": "MARSH_TEMPERATE_FRESHWATER", "samples": 4, "savagery": 10,
         "evilness": 10}]))
    assert "MARSH_TEMPERATE_FRESHWATER" in text
    assert "A marsh_temperate_freshwater" not in text.lower()
    assert "biome MARSH_TEMPERATE_FRESHWATER" in text


def test_the_threshold_flies_over_the_lead_regions_country():
    """The Codex's first screen draws the fort's own kind of land. Its evil
    and savagery use the same thirds as the Surroundings label, so a region
    the Overview calls Untamed Wilds is never drawn as a calm one."""
    land = fort_state.land(build_terrain(pd.DataFrame([terrain()])))
    assert land == {"biome": "temperate freshwater marsh", "evil": "mid",
                    "savage": "high", "vegetation": 66}


def test_the_threshold_names_no_biome_it_cannot_read():
    """No survey, or a survey whose caption never resolved: no biome at all,
    rather than an enum key on the first screen or a guessed forest."""
    assert fort_state.land({}) is None
    uncaptioned = build_terrain(pd.DataFrame([terrain(regions=[
        {"biome": "MARSH_TEMPERATE_FRESHWATER", "samples": 4}])]))
    assert fort_state.land(uncaptioned) is None


def test_the_estate_prints_the_other_sections_numbers_and_their_dates():
    """Recomputed nowhere: two summaries of one collection that can disagree
    are worse than no summary. And the dates differ in reality — on the first
    real fort the slab sweep last succeeded in autumn and the artifact sweep
    in winter of the same year."""
    text = render_overview(
        census(stress=[0]),
        cemetery={"graves": [{}] * 57, "fort_race": "dwarf", "race_deaths": 81,
                  "remembered": 39, "unjoined": 18,
                  "as_of": {"year": 118, "season": "autumn", "tick": 5}},
        museum={"pieces": [{}] * 30, "made_here": 12,
                "as_of": {"year": 118, "season": "winter", "tick": 9}})
    assert "30 works of art have been seen in this fort; 12 it was seen to make." in text
    assert "81 dwarves have died here; 39 are named in stone." in text
    assert "57 memorial slabs stand, 18 of them for a figure no logged death matches." in text
    assert "counted winter 118" in text
    assert "counted autumn 118" in text


def test_an_empty_fort_says_what_is_missing_and_how_to_fill_it():
    """Every absence here is "no sweep has run yet", which is the state of
    every fort on the day this ships. A blank panel would read as breakage."""
    text = render_overview(ev(100, "session_started", {"fort_name": "Boatmurdered"}))
    assert "No survey of this fort's terrain is in the log." in text
    assert "This log records no population count." in text


def test_the_depths_names_what_the_columns_mean():
    text = "\n".join(fort_state.render_depths(build_depths(frame(
        activity(tick=100, year=117, z=[112, 108], present=[300, 200],
                 working=[90, 140], outside=[300, 0]),
        activity(tick=900, year=118, z=[112, 108], present=[100, 400],
                 working=[30, 280], outside=[100, 0]),
    ))))
    # Accumulated, so a single "as of" would describe a history as a moment.
    assert "Census taken" not in text
    assert "Sightings from year 117 to 118." in text
    assert "1,000 sightings of a citizen on a level, over 24 passes." in text
    assert "in 118" in text          # the recent column is named, not numbered
    assert "112  surface" in text
    assert "108  4 down" in text
    assert "Busiest: level 108, 4 levels below the surface." in text


def test_the_depths_declines_a_recent_column_it_cannot_support():
    """Twelve passes a day makes 240 sightings about twenty days of one
    dwarf. Below that the column is noise wearing the shape of a
    measurement."""
    text = "\n".join(fort_state.render_depths(build_depths(frame(
        activity(tick=100, year=117, z=[112], present=[500], outside=[500]),
        activity(tick=900, year=118, z=[112], present=[3], outside=[3]),
    ))))
    assert "in 118" not in text


def test_the_depths_is_empty_before_any_sitting_has_sampled():
    text = "\n".join(fort_state.render_depths(build_depths(frame(
        ev(100, "session_started", {})))))
    assert "No citizen has been seen on any level yet." in text


# ------------------------------------------------- elevation, not raw map z

def test_levels_convert_to_the_elevation_df_shows():
    """`unit.pos.z` is a raw map block index; DF's UI shows
    `z + region_z - 100`, the 100 being DF v50's reported-elevation offset
    (DFHack plugins/prospector.cpp:654-655, corroborated by
    plugins/aquifer.cpp:178-184).

    This is the bug the first playtest found, and it is the worst kind: the
    data was right, the arithmetic was absent, and the section reported the
    fort's busiest level as 142 while the player's own screen called it 13.
    Nothing raised, every total was correct, and the reader's only possible
    conclusion was that their fort was missing from the table.
    """
    result = build_depths(frame(
        terrain(region_z=-29),
        activity(z=[142, 23], present=[2286, 176], outside=[51, 0]),
    ))
    assert result["elevation_offset"] == -129
    elevations = {row["z"]: row["elevation"] for row in result["levels"]}
    assert elevations[142] == 13      # the player's own number
    assert elevations[23] == -106


def test_a_log_without_region_z_claims_no_elevation():
    """None, never 0. A zero offset is a specific claim — that the map corner
    sits at world elevation 100 — and it is wrong for most embarks. Guessing
    it would reintroduce exactly the defect this fixes, minus the evidence."""
    result = build_depths(frame(activity(z=[142], present=[10])))
    assert result["elevation_offset"] is None
    assert result["levels"][0]["elevation"] is None


def test_the_open_air_range_ignores_one_dwarf_up_a_hill():
    """A single open-air sighting on a level nobody works would otherwise
    stretch the range by the height of the hill."""
    result = build_depths(frame(
        terrain(region_z=-29),
        activity(z=[170, 142, 139, 100], present=[9, 2286, 116, 300],
                 outside=[1, 51, 112, 0]),
    ))
    # The most-open level holds 112, so anything under 11 is noise: the peak's
    # single sighting is dropped and the range covers the two real surface
    # levels, 139 and 142, which at this offset are elevations 10 and 13.
    assert (result["open_air_low"], result["open_air_high"]) == (10, 13)


def test_the_depths_prints_elevations_and_drops_the_derived_surface():
    text = "\n".join(fort_state.render_depths(build_depths(frame(
        terrain(region_z=-29),
        activity(z=[142, 139, 23], present=[2286, 116, 176],
                 working=[900, 52, 158], outside=[51, 112, 0]),
    ))))
    assert "elevation" in text
    assert "    13" in text and "  -106" in text
    # The derived surface is gone from the display: it was chosen by where
    # dwarves walked outdoors, so it could move between sittings and silently
    # renumber every row. DF's own numbers carry the depth already.
    assert "surface" not in text
    assert "down" not in text
    assert "Busiest: elevation 13." in text
    assert "Open sky was seen at elevation 10 up to 13." in text


def test_raw_indices_are_labelled_as_raw_indices():
    """The fallback for logs already on disk. If it cannot name the elevation
    it must not let a raw index pass for one — the reader has no way to tell."""
    text = "\n".join(fort_state.render_depths(build_depths(frame(
        activity(z=[142, 23], present=[2286, 176], outside=[51, 0])))))
    assert "raw map indices, NOT the elevations the game shows" in text
    assert "142" in text



def test_one_biome_in_two_world_regions_is_said_once():
    """"A temperate conifer forest (70%), edged with temperate conifer forest (30%).\""""
    from bard import fort_state
    wood = {"biome_type": "Temperate Conifer Forest"}
    assert fort_state._biome_phrase([{**wood, "share": .7}, {**wood, "share": .3}]) == (
        "A temperate conifer forest (100%).")
