"""Everything a fort's views are made from, read out of its timeline.

The app gathers this in stages, painting between them, and `--engraving`
gathers it in one go. Both call the same functions, so the page written from
the command line is the page the app writes.

Nothing is kept here: each function takes a timeline and returns new tables.
"""

from analysis.beasts import build_bestiary
from analysis.chronicle import build_chronicle
from analysis.ground import scans
from analysis.fort_views import (
    build_artifact_commemoration_reads,
    build_artifact_scene_reads,
    build_cemetery,
    build_depths,
    build_museum,
    build_overview,
    build_report_attribution,
    build_unit_names,
)
from analysis.ingest import (
    build_survival_table,
    load_fort,
)
from analysis.moods import build_moods
from analysis.nemesis import build_nemesis
from analysis.people import build_people
from analysis.places import build_places
from analysis.seasons import build_seasons, season_slices

# Events that mean "the logger was running", not "something happened in the
# fort". A session containing only these is a stub.
EMPTY_SESSION_EVENTS = frozenset({
    "session_started", "session_ended", "world_saved", "bard_requested",
    "report_attribution",
})


def pages(timeline):
    """The seasons worth a page, or all of them if none is."""
    return season_slices(timeline, EMPTY_SESSION_EVENTS) or season_slices(timeline)


def indexes(timeline):
    """What the account needs before it can name anybody.

    Built from the whole fort, not per session. report_id and unit_id are
    world-global, but a snapshot covering a fight routinely lands in a
    different session than the fight, and a unit's name is only recorded in
    the session it arrived or died in -- so a per-session index silently
    drops most of the joins the log already contains. See curate.curate().

    The artifact reads are whole-fort for a related reason: every sitting
    re-reads the scenes it can still reach, so per session the account would
    reprint the fort's whole back catalogue of engravings. `later_reads`
    covers scenes whose commemoration resolved in a LATER sitting than the
    one that read them -- the account reports those where they were learned.
    """
    return {
        "attribution": build_report_attribution(timeline),
        "unit_names": build_unit_names(timeline),
        "first_read": build_artifact_scene_reads(timeline),
        "later_reads": build_artifact_commemoration_reads(timeline),
        "seasons": {season["q"]: season for season in build_seasons(timeline)},
    }


def census(timeline, source, attribution):
    """What the fort IS, and the histories told across all of it."""
    depths = build_depths(timeline)
    return {
        "cemetery": build_cemetery(timeline),
        "museum": build_museum(timeline),
        "bestiary": build_bestiary(timeline),
        "overview": build_overview(timeline),
        "depths": depths,
        "places": build_places(timeline, attribution, depths),
        "chronicle": build_chronicle(timeline),
        "nemesis": build_nemesis(timeline),
        "people": build_people(timeline),
        "moods": build_moods(timeline),
        "scans": scans(timeline, source["files"]),
    }


def for_engraving(source, unremembered=False):
    """`codex.build_codex`'s arguments for a whole fort, or None if its log
    holds no events."""
    fort = load_fort(source, include_abandoned=unremembered)
    timeline, dataframes = fort["timeline"], fort["dataframes"]
    if not len(timeline):
        return None
    index = indexes(timeline)
    seasons = index.pop("seasons")
    state = census(timeline, source, index["attribution"])
    del state["depths"]  # the page draws its halls from `places`
    return {"source": source, "pages": pages(timeline), "seasons": seasons,
            "events": len(timeline), "dataframes": dataframes,
            "survival": build_survival_table(dataframes.get("arrivals"),
                                             dataframes.get("deaths")),
            "indexes": index, **state}
