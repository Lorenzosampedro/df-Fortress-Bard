# fort_views.py
# What a whole fort's timeline says about it: who its units are, its graves,
# its works, its ground, its spirits and its depths. Each build_* here takes
# the timeline ingest.load_timeline or load_fort returns, and gives plain dicts.
#
# Reading the logs is ingest.py's, and neither imports the other
# (tests/test_seams.py).

from . import kin, schema


def records_of(events, *event_types):
    """The timeline's rows as dicts, narrowed to the event types asked for.

    Every census and index below wants a handful of event types out of the
    ~28 a log holds, but `DataFrame.to_dict("records")` costs time
    proportional to the WHOLE frame -- it boxes every cell of every row
    through pandas' `maybe_box_native`. On a real 88,000-event fort (78% of
    it combat chatter) that was ~0.5s per call, and eight builders each paid
    it in full to reach between 3 and 300 rows: `build_depths` converted
    88,284 rows to find 35 `level_activity` events, and one open of the app
    did that ten times over.

    Filtering the frame first yields the same rows in the same order for
    ~500x less work. Order is preserved because the timeline is already
    sorted by `absolute_tick` and boolean masking is stable.

    Callers must name every type they read. Narrowing to too few is a
    silent wrong answer rather than an error, so the type list belongs
    right next to the loop that tests `event_type`, not in a shared table.
    """
    if events is None or getattr(events, "empty", True):
        return []
    return events[events["event_type"].isin(event_types)].to_dict("records")


def build_report_attribution(events):
    """`report_id` -> {"unit_ids": [...], "category": str} for combat reports.

    Combat reports carry no unit id of their own -- only DF's prose, whose
    names are job titles that get reassigned and shared (one real siege had
    1,031 strikes crediting a "Spearmaster" after the only dwarf holding
    that title died). The Lua script periodically dumps each unit's own
    record of which reports it appeared in; this inverts that back into the
    join the reports are missing.

    `category` is the other half, and arguably the more useful one:
    DF emits identical COMBAT_STRIKE_DETAILS text for a siege and for
    weapon drill, and which per-unit log the report was filed under
    ("Combat"/"Sparring"/"Hunting") is the only thing that distinguishes
    them. See README, `report_attribution`.

    Returns an empty dict for logs written before attribution existed, so
    callers get "unknown" rather than a crash -- every caller has to cope
    with partial coverage anyway, since attribution only starts when the
    logger does.
    """
    attribution = {}
    if events is None or len(events) == 0:
        return attribution

    rows = events[events["event_type"] == "report_attribution"]
    for payload in rows["payload"]:
        if not isinstance(payload, dict):
            continue
        unit_id = payload.get("unit_id")
        category = payload.get("category")
        for report_id in payload.get("report_ids") or []:
            entry = attribution.get(report_id)
            if entry is None:
                entry = {"unit_ids": [], "category": category}
                attribution[report_id] = entry
            if unit_id is not None and unit_id not in entry["unit_ids"]:
                entry["unit_ids"].append(unit_id)
    for entry in attribution.values():
        entry["unit_ids"].sort()
    return attribution


def build_artifact_scene_reads(events):
    """`(item_id, improvement)` -> the tick that scene was FIRST read.

    Built from the whole fort, like `build_report_attribution` and
    `build_unit_names`, and for a related reason: the fact this answers spans
    sessions and cannot be seen inside one.

    The logger clears its captured-scene set on every world load -- item ids
    are per-world, so carrying it across a load would mark another fort's
    artifacts as already read. The cost is that every sitting re-sweeps from
    scratch and re-emits every scene whose art_image chunk it can still
    reach. That is correct for a log (an append-only record of what was
    observed, when) and wrong for an account: without this index the Bard
    printed the fort's whole back catalogue of engravings, and would have
    reprinted the same block at the top of every session from then on.

    Ticks, not row identity, because `records_of` builds fresh dicts on
    every call and the same row is not the same object twice.
    Unresolved rows are ignored outright -- a placeholder written at creation
    time must not be mistaken for the reading.
    """
    first = {}
    for row in records_of(events, "artifact_image"):
        payload = row.get("payload")
        if not isinstance(payload, dict) or not payload.get("resolved"):
            continue
        key = (payload.get("item_id"), payload.get("improvement"))
        tick = row.get("absolute_tick")
        if key not in first or tick < first[key]:
            first[key] = tick
    return first


def build_artifact_commemoration_reads(events):
    """`(item_id, improvement)` -> the tick a scene's COMMEMORATION first
    resolved, for scenes whose depiction had already been read earlier.

    The companion to `build_artifact_scene_reads`, and it exists because a
    scene can be read twice with the second reading knowing strictly more.
    Phase 15 taught the sweep to resolve the linked history event, so a
    scene first read under an older logger gets its depiction in one sitting
    and *what it commemorates* in a later one — eight of them on the first
    fort to run both.

    Which leaves the account with a question the museum does not have. The
    museum is a state view and simply shows the best reading (see
    `_better_reading`). The account is a chronological record of what each
    sitting learned, so rewriting an old session's entry would quietly
    change notes the player has already read. Instead the later sitting gets
    its own line: *the engraving was read then, and understood now.*

    Deliberately EXCLUDES scenes whose commemoration arrived in the same
    sitting that first read them — those render inline in the normal path,
    and announcing them twice would be the back-catalogue bug in miniature.
    """
    first, first_enriched = {}, {}
    for row in records_of(events, "artifact_image"):
        payload = row.get("payload")
        if not isinstance(payload, dict) or not payload.get("resolved"):
            continue
        key = (payload.get("item_id"), payload.get("improvement"))
        tick = row.get("absolute_tick")
        if key not in first or tick < first[key]:
            first[key] = tick
        if _is_enriched(payload) and (key not in first_enriched
                                      or tick < first_enriched[key]):
            first_enriched[key] = tick
    return {key: tick for key, tick in first_enriched.items()
            if first.get(key) != tick}


def build_cemetery(events):
    """The fort's erected memorial slabs, each joined to the death it names.

    Whole-fort, like the indexes around it, and for a stronger reason than
    theirs: a cemetery is a statement about the fort's *current* state, and
    the events that establish it are spread across every sitting that ever
    swept. A session slice would show whichever graves that afternoon
    happened to be the first to see.

    The logger clears its seen-set on world load, so every sitting re-emits
    every standing slab. Unlike `artifact_image` that needs no first-read
    index, because the cemetery is a state view rather than a session
    narrative -- nothing narrates these chronologically, so re-emission is
    not noise. It is what makes the census *dated*: the newest row per
    building is the last time that slab was observed standing, and a slab
    that was deconstructed simply stops appearing.

    Returns a dict:
        graves      list, oldest death first -- the fort's history in stone
        as_of       {"year", "season", "tick"} of the newest sweep, or None
        fort_race   the race the fort is made of, derived not assumed
        race_deaths how many of that race have died here
        remembered  how many of those have a stone
        unjoined    stones naming a figure no logged death matches

    Two join keys are tried in order. `hist_figure_id` on `unit_death` is
    the real one, but it only exists from `logger_version 12`, so every death
    before that is unjoinable by it -- and cannot be backfilled. `unit_id`
    is the bridge: a historical figure carries the unit it belongs to, every
    death ever logged has a `unit_id`, and the slab resolves that side in
    Lua while the game is running. Whether it survives for a long-dead
    figure is exactly what the first playtest will say.
    """
    empty = {"graves": [], "as_of": None, "fort_race": None,
             "race_deaths": 0, "remembered": 0, "doubled": 0, "unjoined": 0}
    if events is None or getattr(events, "empty", True):
        return empty

    # Slabs are the cemetery itself; deaths supply what each one commemorates
    # and arrivals supply the fort's race. Nothing else here is read.
    rows = records_of(events, "memorial_slab", "unit_death", "unit_arrival",
                       "citizen_life", "citizen_census")

    # Newest row per building: the most recent sighting of that slab.
    latest = {}
    for row in rows:
        if row.get("event_type") != "memorial_slab":
            continue
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue
        key = payload.get("building_id")
        current = latest.get(key)
        if current is None or row.get("absolute_tick") >= current.get("absolute_tick"):
            latest[key] = row

    deaths_by_hf, deaths_by_unit = {}, {}
    fort_races, race_deaths, dead_citizens = {}, {}, {}
    for row in rows:
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue
        if row.get("event_type") == "unit_death":
            # The envelope's season travels with the payload: `death_year` is
            # DF's own incident year but there is no death *season* in the
            # payload, and "winter 425" reads as a date where "year 425"
            # reads as a field. The envelope has always known it.
            record = {"payload": payload, "season": row.get("season"),
                      "year": row.get("year")}
            if schema._present(payload.get("hist_figure_id")):
                deaths_by_hf.setdefault(payload["hist_figure_id"], record)
            if schema._present(payload.get("unit_id")):
                deaths_by_unit.setdefault(payload["unit_id"], record)
            race = payload.get("race_name")
            if race and not payload.get("before_log"):
                race_deaths[race] = race_deaths.get(race, 0) + 1
                if payload.get("was_citizen") is True:
                    dead_citizens[race] = dead_citizens.get(race, 0) + 1
        elif row.get("event_type") == "unit_arrival" and payload.get("is_citizen"):
            # What race this fort is MADE of, read off the data rather than
            # hardcoded to "dwarf" -- and read off arrivals specifically,
            # because `is_citizen` is False on every death ever logged (a
            # dead unit is no longer a member of the fort; see GOTCHAS).
            race = payload.get("race_name")
            if race:
                fort_races[race] = fort_races.get(race, 0) + 1

    # Founders have no arrival, so before the first migrants a dead citizen is
    # all there is to say whose fort this is.
    fort_races = fort_races or dead_citizens
    fort_race = max(fort_races, key=fort_races.get) if fort_races else None

    family = kin.build_kin([row for row in rows if row["event_type"] in kin.READS])
    graves, unjoined, remembered, doubled = [], 0, set(), 0
    for row in latest.values():
        payload = row["payload"]
        record = None
        if schema._present(payload.get("topic_hf_id")):
            record = deaths_by_hf.get(payload["topic_hf_id"])
        if record is None and schema._present(payload.get("topic_unit_id")):
            record = deaths_by_unit.get(payload["topic_unit_id"])
        if record is None or record["payload"].get("before_log"):
            unjoined += 1
        elif fort_race and record["payload"].get("race_name") == fort_race:
            # Counted per RACE, not per join: the sentence this feeds says
            # "N dwarves have died here; M are named in stone", and a stone
            # for a named forgotten beast or a beloved cat is a real grave
            # that does not belong in M. Counting all joins there would make
            # the two halves of one sentence measure different populations.
            # Per dwarf, not per stone: one real fort engraved two for the same
            # medical dwarf, and counted that death as remembered twice.
            whose = record["payload"].get("unit_id") or id(record)
            doubled += whose in remembered
            remembered.add(whose)
        graves.append({
            "building_id": payload.get("building_id"),
            "name": payload.get("topic_name"),
            "race_name": payload.get("topic_race_name"),
            "died_year": payload.get("topic_died_year"),
            "born_year": payload.get("topic_born_year"),
            "description": payload.get("description"),
            # Who they were to others the log has met; see analysis/kin.py.
            "kin": kin.of(family, payload.get("topic_hf_id")),
            "death": record["payload"] if record else None,
            # Only of a death logged in the year it happened: a late report's
            # season is when the body was found.
            "death_season": (record["season"] if record and record["payload"].get(
                "death_year") in (None, record["year"]) else None),
            "seen_year": row.get("year"),
            "seen_season": row.get("season"),
        })

    # Oldest death first: a cemetery walked as the fort's own history. A
    # grave with no year sorts last rather than to year zero -- unknown is
    # not ancient.
    graves.sort(key=lambda g: (g["died_year"] is None,
                               g["died_year"] or 0,
                               str(g["name"] or "")))

    newest = max(latest.values(), key=lambda r: r.get("absolute_tick"), default=None)
    return {
        "graves": graves,
        "as_of": newest and {"year": newest.get("year"),
                             "season": newest.get("season"),
                             "tick": newest.get("absolute_tick")},
        "fort_race": fort_race,
        "race_deaths": race_deaths.get(fort_race, 0) if fort_race else 0,
        "remembered": len(remembered),
        "doubled": doubled,
        "unjoined": unjoined,
    }


# The commemoration vocabulary phase 15 added. Presence of any one of these
# marks a reading as enriched -- a strictly better version of the same scene.
_COMMEMORATION_FIELDS = (
    "event_subject_hf", "event_subject_name", "event_actor_hf",
    "event_actor_name", "event_object_name", "event_site_name",
    "event_entity_name", "event_slayer_race", "event_link_type",
)


def _is_enriched(payload):
    return any(schema._present(payload.get(field))
               for field in _COMMEMORATION_FIELDS)


def _better_reading(candidate, incumbent):
    """Is `candidate` a better reading of the same scene than `incumbent`?

    Quality first, recency never, age last. A reading that resolved the
    history event dominates one that did not, because it is the same
    engraving described with strictly more of what DF knows about it. Among
    two equally rich readings the earliest wins, preserving the old rule and
    keeping the choice deterministic rather than dependent on sweep order.

    Deliberately NOT "newest wins". A later sitting is not better informed by
    virtue of being later -- it is better informed when it resolved more, and
    that is what gets tested.
    """
    candidate_rich = _is_enriched(candidate["payload"])
    incumbent_rich = _is_enriched(incumbent["payload"])
    if candidate_rich != incumbent_rich:
        return candidate_rich
    return candidate["absolute_tick"] < incumbent["absolute_tick"]


def build_museum(events):
    """Every artifact this fort has been seen to hold, one row per object.

    The cemetery's sibling, and built for the same reason: the fort's estate
    has two halves, who it lost and what it made. Whole-fort for the same
    reason too -- a collection is a statement about the fort's current state
    and the sweeps that establish it are spread across every sitting.

    **Two streams, and they cover different populations.** `artifact_creation`
    fires from `onItemCreated`, so it sees only what was made while the logger
    ran -- 6 objects on the first real fort -- but sees it in full: material,
    every decoration, the maker, the exact season. `artifact_image` comes from
    the daily sweep over `world.artifacts.all`, which reaches the other ~23
    that arrived by trade, on a migrant's back, or were made here before the
    logger existed -- but carries only the engraved scene and the object's
    name. Neither is a superset of the other, so a piece is whatever the union
    of the two knows about it.

    Returns a dict:
        pieces      list, oldest first -- the collection as a walk through time
        as_of       {"year", "season", "tick"} of the newest work or sweep
        made_here   how many the fort was actually seen to make
        acquired    how many arrived some other way
        unread      how many have an engraving no sweep has managed to read

    **Deliberately NOT a claim about what is here now.** A slab census gets
    "still standing" for free, because the logger re-emits every standing slab
    on every sweep and a deconstructed one simply stops appearing. Artifacts
    do not work that way: `artifact_image_seen` suppresses re-emission within a
    session, so an artifact stolen, traded away or melted goes on appearing
    exactly as before. What this builds is what the log has *seen*, and the
    rendering says so in those words.
    """
    empty = {"pieces": [], "as_of": None, "made_here": 0, "acquired": 0,
             "unread": 0, "remembered_hfs": frozenset()}
    if events is None or getattr(events, "empty", True):
        return empty

    # The two artifact streams are the collection; deaths and slabs are read
    # only to name a dead maker and to link a scene back to a grave.
    rows = records_of(events, "artifact_creation", "artifact_image",
                       "unit_death", "memorial_slab")

    # hf -> name, from the two streams that carry both. Only the dead are in
    # here (a death names its historical figure; a slab names its topic), so
    # this resolves a maker only when the maker has since died -- which is
    # rare, and exactly the piece worth naming when it happens. Missing is
    # the normal case and renders as no maker rather than as an id.
    hf_names = {}
    # Every historical figure with a slab standing in this fort. The museum's
    # link to the cemetery: an engraving that commemorates a death whose
    # subject is in here is depicting someone the fort also buried.
    #
    # Joined on ids, never on the depicted names. The art image's `elements`
    # already read "Geshud Relicecru" and the slab already reads "Geshud
    # Zanegutal \"Relicecru\"" -- close enough to tempt a string match and
    # different enough to prove why not. `event_subject_hf` against
    # `topic_hf_id` is exact or it does not fire.
    remembered_hfs = set()
    for row in rows:
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue
        if row.get("event_type") == "unit_death":
            if schema._present(payload.get("hist_figure_id")) and payload.get("name"):
                hf_names.setdefault(payload["hist_figure_id"], payload["name"])
        elif row.get("event_type") == "memorial_slab":
            if schema._present(payload.get("topic_hf_id")):
                remembered_hfs.add(payload["topic_hf_id"])
                if payload.get("topic_name"):
                    hf_names.setdefault(payload["topic_hf_id"],
                                        payload["topic_name"])

    pieces, newest = {}, None

    def piece(item_id):
        return pieces.setdefault(item_id, {
            "item_id": item_id, "name": None, "item_type": None,
            "material": None, "improvements": None, "made_here": False,
            "made_year": None, "made_season": None, "maker": None,
            "_scenes": {}, "_image_years": [], "_unresolved": 0,
            "_made_tick": None,
        })

    for row in rows:
        event_type = row.get("event_type")
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue

        if event_type == "artifact_creation":
            entry = piece(payload.get("item_id"))
            entry["name"] = payload.get("description") or entry["name"]
            entry["item_type"] = payload.get("item_type")
            entry["material"] = payload.get("material")
            entry["improvements"] = payload.get("improvements")
            entry["made_here"] = True
            entry["made_year"] = row.get("year")
            entry["made_season"] = row.get("season")
            entry["_made_tick"] = row.get("absolute_tick")
            entry["maker"] = hf_names.get(payload.get("creator_hf_id"))

        elif event_type == "artifact_image":
            entry = piece(payload.get("item_id"))
            # The creation row's `description` is the better name (it is the
            # one the account uses), so the sweep's only fills a gap.
            if not entry["name"] and payload.get("name"):
                entry["name"] = payload["name"]
            if payload.get("resolved"):
                # **Richest reading per improvement wins, then earliest.**
                #
                # Earliest-wins alone was right for as long as every re-read
                # of a scene produced identical data -- every sitting
                # re-sweeps from scratch, so one scene is read again in every
                # session it survives into, and picking the first was
                # arbitrary but harmless.
                #
                # Phase 15 broke that assumption and the first playtest
                # proved it: scene (133739, 2) had been read seven times, and
                # only the seventh -- the first sitting under the new logger
                # -- carried the commemoration. Earliest-wins kept a
                # phase-14 reading, so the museum still said "a death in the
                # year 114" while the log held "the death of Urist Lòrònul
                # \"Toolmirror\", Dwarven Child". Every verify check passed
                # and the whole feature was invisible where it mattered.
                #
                # A museum is a STATE view: it should show the best the fort
                # currently knows, not the first thing it happened to learn.
                # Earliest survives only as the tie-break between equally
                # rich readings.
                key = payload.get("improvement")
                current = entry["_scenes"].get(key)
                if current is None or _better_reading(row, current):
                    entry["_scenes"][key] = row
                if payload.get("image_year") is not None:
                    entry["_image_years"].append(payload["image_year"])
            else:
                entry["_unresolved"] += 1
        else:
            continue
        # A new work dates the collection as much as a sweep does.
        if newest is None or row["absolute_tick"] > newest["absolute_tick"]:
            newest = row

    collection = []
    for entry in pieces.values():
        scenes = entry.pop("_scenes")
        entry["scenes"] = [scenes[key]["payload"] for key in
                           sorted(scenes, key=lambda k: (k is None, k))]
        image_years = entry.pop("_image_years")
        entry["engraved_year"] = min(image_years) if image_years else None

        # Whether a piece HAS an engraving is only decidable from a creation
        # row, which lists every improvement. Absent one, "no engraving" is
        # indistinguishable from "not swept yet" and neither is claimed.
        improvements = entry["improvements"]
        entry["no_engraving"] = bool(
            entry["made_here"] and improvements is not None
            and not any(isinstance(i, dict) and i.get("type") == "ART_IMAGE"
                        for i in improvements))

        # Unresolved rows are only evidence of an UNREAD engraving when
        # nothing on the object ever resolved. Phase-10 rows carry no
        # `improvement` key at all (a -1 image id was misreported as
        # `lookup_raised` back then), so they cannot be matched against the
        # resolved rows that later superseded them -- and on the first real
        # fort two such rows sit on an artifact whose scenes all read fine.
        entry["unread"] = bool(entry.pop("_unresolved") and not entry["scenes"])

        # Dated by the fort's own record where it has one, and by the
        # engraving otherwise. Both are years DF supplied; neither is derived.
        entry["year"] = entry["made_year"] if entry["made_here"] \
            else entry["engraved_year"]
        collection.append(entry)

    # Oldest first, one walk through the collection -- the cemetery's rule.
    # Undated sorts last rather than to year zero: unknown is not ancient.
    #
    # Within a year, made-here pieces sort by the tick they were made, so a
    # spring crown precedes a summer chain. Both are dated only to the year
    # otherwise, and an acquired piece has no intra-year information at all,
    # so it sorts ahead of the fort's own work of that year rather than
    # claiming a position between two pieces whose order we do know.
    collection.sort(key=lambda p: (p["year"] is None, p["year"] or 0,
                                   p["_made_tick"] or 0,
                                   str(p["name"] or "")))
    for entry in collection:
        del entry["_made_tick"]

    made_here = sum(1 for p in collection if p["made_here"])
    return {
        "pieces": collection,
        "as_of": None if newest is None else {
            "year": newest.get("year"), "season": newest.get("season"),
            "tick": newest.get("absolute_tick")},
        "made_here": made_here,
        "acquired": len(collection) - made_here,
        "unread": sum(1 for p in collection if p["unread"]),
        "remembered_hfs": frozenset(remembered_hfs),
    }


def _newest_of(rows, event_type):
    """The most recent row of one event type, by absolute tick.

    Shared by the censuses below, all of which want "the latest sweep" and
    none of which wants a history. Uses `>=` so that among rows landing on
    the same tick the last one read wins, matching build_cemetery's rule --
    two sweeps in one tick means the script was reloaded mid-tick, and the
    second is the one that ran.
    """
    newest = None
    for row in rows:
        if row.get("event_type") != event_type:
            continue
        if not isinstance(row.get("payload"), dict):
            continue
        if newest is None or row.get("absolute_tick") >= newest.get("absolute_tick"):
            newest = row
    return newest


def _as_of(row):
    if row is None:
        return None
    return {"year": row.get("year"), "season": row.get("season"),
            "tick": row.get("absolute_tick")}


def build_terrain(events):
    """The ground the fort stands on: its map, and the world regions under it.

    Newest survey wins outright, with no merging across sittings. Unlike the
    cemetery -- where each sweep sees a different subset of a growing
    collection -- terrain does not change, so two surveys of the same map are
    two answers to the same question and the later one was taken by the later
    build of the Lua. Merging them would preserve a bug forever.

    Returns a dict:
        as_of        {"year", "season", "tick"} of the survey, or None
        x_count/y_count/z_count  the map's own dimensions
        regions      biggest share first, each with a `share` fraction added
        tiles_sampled  how many grid points resolved to a region

    `regions` carries whatever the Lua wrote; nothing here renames or
    reinterprets it, so a field added to the survey needs no change in this
    function.
    """
    empty = {"as_of": None, "x_count": None, "y_count": None,
             "z_count": None, "regions": [], "tiles_sampled": 0}
    if events is None or getattr(events, "empty", True):
        return empty

    newest = _newest_of(records_of(events, "fort_terrain"), "fort_terrain")
    if newest is None:
        return empty

    payload = newest["payload"]
    regions = [dict(region) for region in (payload.get("regions") or [])
               if isinstance(region, dict)]
    total = sum(region.get("samples") or 0 for region in regions)
    for region in regions:
        # Share of the embark, so the display can say "mostly marsh, edged
        # with taiga" from the data rather than from the region count. Guarded
        # against a zero total: a survey that resolved no samples still has
        # regions if it was written at all, and 0/0 should read as unknown
        # rather than raise inside a panel.
        region["share"] = ((region.get("samples") or 0) / total) if total else None
    regions.sort(key=lambda r: -(r.get("samples") or 0))

    return {
        "as_of": _as_of(newest),
        "x_count": payload.get("x_count"),
        "y_count": payload.get("y_count"),
        "z_count": payload.get("z_count"),
        "region_x": payload.get("region_x"),
        "region_y": payload.get("region_y"),
        "region_z": payload.get("region_z"),
        "elevation_offset": _elevation_offset(payload),
        "regions": regions,
        "tiles_sampled": payload.get("tiles_sampled") or total,
    }


# DF v50 reports elevations with a 100 offset. Source: DFHack's own
# plugins/prospector.cpp:654-655, whose comment says exactly that --
# "the '- 100' is because DF v50 and later have a 100 offset in reported
# elevation"; int global_z = world->map.region_z + z - 100. Corroborated by
# plugins/aquifer.cpp:178-184, which computes `elev_off = region_z - 100` and
# prints "z-level {} (elevation {})".
_DF_ELEVATION_OFFSET = 100


def _elevation_offset(payload):
    """What to add to a raw map z to get the elevation DF's UI shows.

    None when the log predates `region_z`, which is the honest answer rather
    than 0: a zero offset is a specific claim (that the map's corner sits at
    world elevation 100) and it is wrong for most embarks. The first real
    playtest had an offset of **-129** — the fort's busiest level was
    reported as z 142 while the player's own screen called it 13.
    """
    region_z = payload.get("region_z")
    if region_z is None or str(region_z) == "nan":
        return None
    return int(region_z) - _DF_ELEVATION_OFFSET


# DFHack's stress cutoffs, as a last resort when a census carries none of its
# own. Source: library/modules/Units.cpp:2117 at the pinned 53.15-r2. Only
# reached for a census whose `getStressCutoffs` call failed, which no real log
# is expected to contain -- but binning with the wrong scale would misreport
# every dwarf's mood, so silence is not an option and neither is guessing.
_STRESS_CUTOFFS = (50000, 25000, 10000, -10000, -25000, -50000, -100000)

# Index -> DF's own word for it, 0 most stressed. Source:
# docs/plugins/spectate.rst:185-217 and plugins/lua/spectate.lua:65-71, which
# is DFHack's rendering of the same 0-6 getStressCategory scale this bins to.
# Applied ONLY when a census has exactly seven cutoffs, i.e. when its scale is
# the one these names describe.
STRESS_NAMES = ("Miserable", "Unhappy", "Displeased", "Content", "Pleased",
                 "Happy", "Ecstatic")

# The category DF calls Content, and the axis the summary line is drawn
# around. Named rather than written as 3 in four places.
_CONTENT_CATEGORY = 3


def stress_category(stress, cutoffs):
    """Which category a raw stress value falls in — 0 most stressed.

    A direct transcription of `Units::getStressCategoryRaw`
    (library/modules/Units.cpp:2126-2133): walk the cutoffs from the last to
    the first and keep the lowest index the value clears, defaulting to the
    last category when it clears none. Transcribed rather than called because
    `getStressCategory` returns the MIDDLE category for a unit with no soul,
    which would make a soulless dwarf indistinguishable from a content one --
    so the Lua logs raw stress and the binning happens here.
    """
    category = len(cutoffs) - 1
    for index in range(len(cutoffs) - 1, -1, -1):
        if stress >= cutoffs[index]:
            category = index
    return category


def build_spirits(events):
    """How the fort's citizens are, from the newest census of their stress.

    Newest wins, like the terrain and for a simpler reason: this is a
    snapshot of a population that changes daily, so an older census is not a
    different subset, it is a stale answer.

    Returns a dict:
        as_of       {"year", "season", "tick"} of the census, or None
        population  every citizen DF counted
        counted     how many of them had a soul to read stress from
        soulless    the rest, reported rather than binned
        categories  seven rows, Ecstatic first, each {level, name, count}
        median      {"level", "name"} -- the middle citizen, not a mean
        above/at/below  citizens better than, at, and worse than Content
        cutoffs     the scale this was binned with

    **The average is a median category, never a mean of raw stress.** Stress
    runs from below -100,000 to above +50,000 and the categories are cut at
    uneven thresholds, so one broken dwarf drags a mean anywhere he likes
    while reading as precision. The median names the citizen in the middle.
    """
    empty = {"as_of": None, "population": None, "counted": 0, "soulless": 0,
             "categories": [], "median": None, "above": 0, "at": 0,
             "below": 0, "cutoffs": None}
    if events is None or getattr(events, "empty", True):
        return empty

    newest = _newest_of(records_of(events, "citizen_census"), "citizen_census")
    if newest is None:
        return empty

    payload = newest["payload"]
    cutoffs = payload.get("stress_cutoffs")
    if not isinstance(cutoffs, (list, tuple)) or not cutoffs:
        cutoffs = _STRESS_CUTOFFS
    cutoffs = [int(cut) for cut in cutoffs]

    stresses = payload.get("stress")
    if not isinstance(stresses, (list, tuple)):
        stresses = []
    categories = [stress_category(int(stress), cutoffs) for stress in stresses
                  if stress is not None and str(stress) != "nan"]

    counts = {level: 0 for level in range(len(cutoffs))}
    for level in categories:
        counts[level] = counts.get(level, 0) + 1

    # Names only where the scale is the one they describe. A DFHack that
    # changed its cutoffs would still bin correctly above and would render as
    # "level 4" here rather than confidently mislabelling it.
    named = len(cutoffs) == len(STRESS_NAMES)

    def name_of(level):
        return STRESS_NAMES[level] if named else f"level {level}"

    rows = [{"level": level, "name": name_of(level), "count": counts[level]}
            for level in sorted(counts, reverse=True)]

    median = None
    if categories:
        ordered = sorted(categories)
        middle = ordered[len(ordered) // 2]
        median = {"level": middle, "name": name_of(middle)}

    return {
        "as_of": _as_of(newest),
        "population": payload.get("population"),
        "counted": len(categories),
        "soulless": payload.get("soulless") or 0,
        "categories": rows,
        "median": median,
        "above": sum(1 for c in categories if c > _CONTENT_CATEGORY),
        "at": sum(1 for c in categories if c == _CONTENT_CATEGORY),
        "below": sum(1 for c in categories if c < _CONTENT_CATEGORY),
        "cutoffs": cutoffs,
    }


def build_depths(events):
    """Where the fort spends its days, level by level.

    The one census here that ACCUMULATES rather than taking the newest. Every
    other state view answers "what is standing now", where a later sweep
    supersedes an earlier one. This answers "where does the fort happen",
    which is a question about elapsed time, so every sighting a log holds
    counts and the totals grow with the fort's life.

    Which is why nothing here divides by a fixed number of samples. A flush
    is usually twelve passes but a session-end flush writes whatever it had,
    so `present` is summed and shares are taken against the total -- an
    average over an assumed divisor would quietly overstate every level in
    the last partial day of every sitting.

    Returns a dict:
        as_of       the newest flush, {"year", "season", "tick"}
        first/last_year  the span these sightings cover
        samples     total sampling passes across the log
        sightings   total citizen-sightings (the denominator for `share`)
        levels      one row per z, most-visited first:
                      z, present, working, outside, share, working_share,
                      recent_present, recent_share, depth
        surface_z   the level the fort's open-air traffic is on, or None
        recent_year the year `recent_*` covers
        recent_sightings  its total, so a display can decline to show a
                    column built on two days of data

    `depth` is levels below `surface_z`, and is None for every level when no
    citizen has ever been seen under open sky. There is no surface field in
    DF and no DFHack call for one -- it is derived from the `outside` tile bit
    or it is not claimed.
    """
    empty = {"as_of": None, "first_year": None, "last_year": None,
             "samples": 0, "sightings": 0, "levels": [], "surface_z": None,
             "recent_year": None, "recent_sightings": 0,
             "elevation_offset": None, "open_air_low": None,
             "open_air_high": None}
    if events is None or getattr(events, "empty", True):
        return empty

    # `fort_terrain` comes along because the elevation offset is read from
    # the survey a few lines down, not passed in.
    records = records_of(events, "level_activity", "fort_terrain")
    rows = [row for row in records
            if row.get("event_type") == "level_activity"
            and isinstance(row.get("payload"), dict)]
    if not rows:
        return empty

    # The offset comes from the terrain survey, which is the only event that
    # records where the map sits in the world. Read here rather than passed in
    # so every caller gets elevations without having to know they need to.
    survey = _newest_of(records, "fort_terrain")
    offset = _elevation_offset(survey["payload"]) if survey is not None else None

    years = [row.get("year") for row in rows if row.get("year") is not None]
    recent_year = max(years) if years else None

    totals, samples, newest = {}, 0, None
    for row in rows:
        payload = row["payload"]
        samples += payload.get("samples") or 0
        if newest is None or row.get("absolute_tick") >= newest.get("absolute_tick"):
            newest = row
        levels = payload.get("z")
        if not isinstance(levels, (list, tuple)):
            continue
        # Parallel arrays, so a short one is a truncated event rather than a
        # reason to raise. zip stops at the shortest, which loses the tail of
        # one flush instead of the whole census.
        present = payload.get("present") or []
        working = payload.get("working") or []
        outside = payload.get("outside") or []
        is_recent = recent_year is not None and row.get("year") == recent_year
        for index, level in enumerate(levels):
            if index >= len(present):
                break
            entry = totals.setdefault(int(level), {
                "z": int(level), "present": 0, "working": 0, "outside": 0,
                "recent_present": 0})
            entry["present"] += int(present[index])
            if index < len(working):
                entry["working"] += int(working[index])
            if index < len(outside):
                entry["outside"] += int(outside[index])
            if is_recent:
                entry["recent_present"] += int(present[index])

    if not totals:
        return dict(empty, as_of=_as_of(newest), samples=samples)

    sightings = sum(entry["present"] for entry in totals.values())
    recent_sightings = sum(entry["recent_present"] for entry in totals.values())

    # The surface is the level with the MOST open-air sightings, not the
    # highest one with any. A dwarf who climbs a hill once puts a sighting on
    # a level nobody works, and taking the maximum would then measure every
    # depth from the top of that hill. The mode measures from where the
    # fort's traffic actually meets the sky.
    outdoor = [entry for entry in totals.values() if entry["outside"] > 0]
    surface_z = max(outdoor, key=lambda e: e["outside"])["z"] if outdoor else None

    levels = []
    for entry in totals.values():
        row = dict(entry)
        # The number the player's own screen shows, or None where the log
        # cannot say. NEVER the raw z as a stand-in: a fort panel whose level
        # numbers silently disagree with the game is worse than one that
        # admits it does not know, because the reader has no way to tell.
        row["elevation"] = None if offset is None else entry["z"] + offset
        row["share"] = entry["present"] / sightings if sightings else None
        row["working_share"] = (entry["working"] / entry["present"]
                                if entry["present"] else None)
        row["recent_share"] = (entry["recent_present"] / recent_sightings
                               if recent_sightings else None)
        row["depth"] = None if surface_z is None else surface_z - entry["z"]
        levels.append(row)

    # Most-visited first: the question this answers is "which levels see the
    # most activity", so the ranking is the answer and the display should not
    # have to re-derive it. Ties break by depth, deepest last, so the order is
    # deterministic across runs rather than dependent on dict insertion.
    levels.sort(key=lambda r: (-r["present"], -r["z"]))

    # Where anyone has stood under open sky, as an elevation range. Replaces
    # depth-below-a-derived-surface as the section's spatial cue once real
    # elevations are available: DF's own numbers carry the depth information
    # already (13 against -106 needs no annotation), and the derived surface
    # was chosen by dwarf behaviour and could therefore MOVE between sittings,
    # silently renumbering every row.
    #
    # A level counts as open air when it holds at least a tenth of what the
    # most-open level holds — the same RELATIVE rule the display's bars use,
    # rather than a share of the total. Measured against a 1%-of-total rule
    # first, which let a mountain peak through (8 sightings, one dwarf
    # climbing) and reported "open sky at elevation 9 up to 41" for a fort
    # whose sky access really spans 10 to 13.
    busiest_outside = max((e["outside"] for e in totals.values()), default=0)
    open_air = [entry for entry in totals.values()
                if entry["outside"] > 0
                and entry["outside"] >= 0.1 * busiest_outside]
    open_elevations = [e["z"] + offset for e in open_air] if offset is not None else []

    return {
        "as_of": _as_of(newest),
        "first_year": min(years) if years else None,
        "last_year": recent_year,
        "samples": samples,
        "sightings": sightings,
        "levels": levels,
        "elevation_offset": offset,
        "open_air_low": min(open_elevations) if open_elevations else None,
        "open_air_high": max(open_elevations) if open_elevations else None,
        "surface_z": surface_z,
        "recent_year": recent_year,
        "recent_sightings": recent_sightings,
    }


def build_overview(events):
    """The fort at a glance: who it is, where it stands, and how it is.

    A container rather than a fourth census -- it holds `build_terrain` and
    `build_spirits` plus the two facts that need no sweep at all: the fort's
    identity, and its population history, which `population_change` has been
    recording since phase 2.

    The Estate half of the Overview is NOT here. Those numbers belong to the
    cemetery and the museum, which already compute them and already carry
    their own census dates; recomputing them here would create a second
    source that can disagree with the section it summarises.

    Population deliberately reads BOTH sources. `population_change` fires
    only on change, so after a quiet winter its newest row can be a season
    old, while `citizen_census` fires daily. Whichever is newer wins; they
    cannot disagree at equal age because both count
    `dfhack.units.getCitizens()`.
    """
    # Built inside the guard, not above it. As a module-level `empty` local
    # it called build_terrain and build_spirits eagerly -- and since both are
    # called again in the return below, every non-empty fort paid for two
    # full censuses it then discarded. That was ~2 of this function's 2.6
    # seconds on a real fort.
    if events is None or getattr(events, "empty", True):
        return {"identity": {}, "first_year": None, "last_year": None,
                "population": None, "population_as_of": None, "peak": None,
                "peak_year": None, "low": None, "low_year": None,
                "terrain": build_terrain(events),
                "spirits": build_spirits(events)}

    rows = records_of(events, "session_started", "citizen_census",
                       "population_change")
    started = _newest_of(rows, "session_started")
    census = _newest_of(rows, "citizen_census")

    # From the column rather than from `rows`: the fort's span is every event
    # it ever logged, not just the three types read above. `.tolist()` on one
    # int column is vectorized and costs nothing next to boxing 88,000 rows.
    years = [year for year in events["year"].tolist() if year is not None]

    population, population_as_of = None, None
    peak = peak_year = low = low_year = None
    for row in rows:
        if row.get("event_type") != "population_change":
            continue
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue
        count = payload.get("population")
        if count is None or str(count) == "nan":
            continue
        count = int(count)
        if peak is None or count > peak:
            peak, peak_year = count, row.get("year")
        if low is None or count < low:
            low, low_year = count, row.get("year")
        if (population_as_of is None
                or row.get("absolute_tick") >= population_as_of["tick"]):
            population, population_as_of = count, _as_of(row)

    if census is not None:
        counted = census["payload"].get("population")
        newer = (population_as_of is None
                 or census.get("absolute_tick") >= population_as_of["tick"])
        if counted is not None and str(counted) != "nan" and newer:
            population, population_as_of = int(counted), _as_of(census)

    return {
        "identity": dict(started["payload"]) if started is not None else {},
        "first_year": min(years) if years else None,
        "last_year": max(years) if years else None,
        "population": population,
        "population_as_of": population_as_of,
        "peak": peak,
        "peak_year": peak_year,
        "low": low,
        "low_year": low_year,
        "terrain": build_terrain(events),
        "spirits": build_spirits(events),
    }


def build_unit_names(events):
    """`unit_id` -> readable name, from whatever events carry both.

    Three event types record a name next to an id, and they are not equally
    trustworthy.

    `unit_arrival` and `unit_death` fire once per unit at a definite moment,
    so the name they carry is unambiguous. But they only cover units that
    arrived or died while the logger was running: a soldier already in the
    fort when logging started has neither, and those are exactly the
    veterans who turn up in combat. Measured on a real fort, this left 4 of
    the 11 units in combat attribution unnameable -- the entire military.

    `report_attribution` closes that gap, because it fires for precisely the
    units doing the fighting regardless of when they joined. It is the
    weaker source though: it repeats, and `getReadableName` embeds the
    unit's CURRENT profession, so a dwarf promoted mid-fort appears under
    several different names.

    Hence: arrival/death wins wherever it exists, and among competing
    `report_attribution` names the LATEST is kept. That is deliberately the
    opposite of the "keep the first" rule `_drop_repeat_events` uses -- a
    changed profession is a new fact about the unit, not the same fact
    recorded twice, so there is nothing to de-duplicate.

    Callers should still keep a fallback: a unit can fight without ever
    being named, and coverage on logs written before the `name` field
    existed is unchanged.
    """
    names = {}
    if events is None or len(events) == 0:
        return names

    # Weakest source first so the stronger one overwrites it. Within each
    # pass the timeline is already in game order, so "last write wins"
    # means the most recent name.
    for event_types in (["report_attribution"], ["unit_arrival", "unit_death"]):
        rows = events[events["event_type"].isin(event_types)]
        for payload in rows["payload"]:
            if not isinstance(payload, dict):
                continue
            unit_id = payload.get("unit_id")
            name = payload.get("name")
            if unit_id is not None and name:
                names[unit_id] = str(name)
    return names
