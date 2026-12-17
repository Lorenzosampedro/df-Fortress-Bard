# ingest.py
# Loads session JSONL logs into pandas dataframes. Logic added in phase 3.
#
# This file owns FILE I/O and DATAFRAME SHAPING: finding session files,
# reading/parsing their lines (via schema.py), and building both the raw
# per-event-type tables and the derived views phase 3 exists for (a deaths
# table ready for lifelines survival analysis, an arrivals table with a
# first-pass classification).

import json
import re
from pathlib import Path

import pandas as pd

from . import schema

# Fortress mode is a fixed 403,200 ticks/year. `tick` alone resets every
# year, so comparing durations across a year boundary needs this. See
# GOTCHAS.md.
TICKS_PER_YEAR = 403200


def _find_session_files(path):
    """The session files a load should read.

    Accepts a single file, a directory (every session log in it), or an
    explicit list. The list form is what makes a fort loadable as one
    timeline when its history is spread across several files -- see
    list_log_sources, which produces exactly that list.
    """
    if isinstance(path, (list, tuple, set)):
        return sorted(Path(p) for p in path)
    path = Path(path)
    if path.is_dir():
        return sorted(path.glob("session_*.jsonl"))
    return [path]


def _dump_search_root(path):
    """Where to look for creature-raws dumps, for any accepted path form."""
    if isinstance(path, (list, tuple, set)):
        files = sorted(Path(p) for p in path)
        return files[0] if len(files) == 1 else (files[0].parent if files else Path("."))
    return Path(path)


def _fort_key(identity, session_file):
    """The value that decides which fort a session file belongs to.

    Prefers the fortress entity id, which is stable across saves and unique
    within a world. Falls back through the names, and finally to the file
    itself: logs written before fort identity was recorded carry an empty
    `session_started` payload and genuinely cannot be attributed to a fort,
    so each stays its own source rather than being guessed into a group.
    """
    world = identity.get("world_name")
    if identity.get("fort_entity_id") is not None:
        return f"fort:{world}/{identity['fort_entity_id']}"
    if identity.get("fort_name"):
        return f"fort:{world}/{identity['fort_name']}"
    if world:
        return f"world:{world}"
    return f"file:{Path(session_file).stem}"


def _decode_log_line(raw):
    """One log line's bytes as text, whichever encoding wrote it.

    Logs written before the Lua script converted names (see
    `payload_to_utf8` in fortress_logger_common.lua) hold DF's raw CP437
    bytes, so the file is *almost* UTF-8 -- valid JSON structure with a
    stray 0x93 inside a name. Reading those with `errors="replace"`, which
    is what this used to do, silently destroyed the name: the real dwarf
    `Nish Likottôsed` reached the Bard as `Nish Likott?sed`, unrecoverably.

    UTF-8 is tried first so newer logs decode as themselves, with CP437 as
    the fallback. CP437 maps all 256 byte values, so it cannot fail -- a
    line always decodes to something rather than losing the file.

    Imperfect in one direction that can't be resolved: CP437 bytes that
    happen to form a valid UTF-8 sequence decode as the UTF-8 reading.
    Nothing in the bytes distinguishes the two, and in practice DF's
    accented characters are single high bytes that fail UTF-8 cleanly.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp437")


_ENVELOPE_YEAR = re.compile(r'"year": ?(\d+)')


def _scan_session_file(session_file):
    """(identity, event_count, years) for one log, without parsing every line.

    `years` is the (first, last) in-game year any line carries, or None. It
    is read here because a fort's span used to be typed by hand into a label
    ("years 113-116") and went on saying so while the log reached 119.

    A real log runs to tens of thousands of lines and this is called for
    every file just to build a menu, so only the `session_started` lines are
    actually decoded -- the rest are counted. The substring test is a cheap
    prefilter, not the decision: the JSON parse still confirms the type.
    """
    identity = {}
    count = 0
    years = None
    try:
        with open(session_file, "rb") as handle:
            for raw_line in handle:
                line = _decode_log_line(raw_line)
                if not line.strip():
                    continue
                count += 1
                # The last match, because a payload may carry a "year" of its
                # own and the envelope's is written after it.
                found = _ENVELOPE_YEAR.findall(line)
                if found:
                    year = int(found[-1])
                    years = ((year, year) if years is None
                             else (min(years[0], year), max(years[1], year)))
                if '"session_started"' not in line:
                    continue
                try:
                    envelope = json.loads(line)
                except ValueError:
                    continue
                if envelope.get("event_type") != "session_started":
                    continue
                payload = envelope.get("payload")
                if isinstance(payload, dict):
                    # Last one wins: if a fort were somehow renamed mid-file,
                    # the most recent identity is the current truth.
                    identity.update({k: v for k, v in payload.items() if v not in (None, "")})
    except OSError:
        return {}, 0, None
    return identity, count, years


def _widest(a, b):
    """The span covering both of two (first, last) pairs, either maybe None."""
    if a is None or b is None:
        return a or b
    return min(a[0], b[0]), max(a[1], b[1])


def describe_source(source):
    """A source's label with the years its log actually covers."""
    years = source.get("years")
    if not years:
        return source["label"]
    first, last = years
    span = f"year {first}" if first == last else f"years {first}-{last}"
    return f"{source['label']} ({span})"


FORT_GROUPS_FILE = "fort_groups.json"


def _load_fort_groups(directory):
    """Hand-written groupings for logs that can't identify themselves.

    Logs written before sessions recorded their fort identity have an empty
    `session_started` payload, so nothing in them says which fort they
    belong to and no amount of inference is safe -- guessing wrong splices
    two forts into one timeline. This file is how a human states the answer.

    Shape: {"groups": [{"label": str, "files": [names...]}]}. Paths are
    relative to the log directory. Unknown files are ignored rather than
    erroring, so deleting a log doesn't break the manifest.

    Only needed for legacy logs. Anything the current script writes carries
    its own identity and groups without help.
    """
    manifest = Path(directory) / FORT_GROUPS_FILE
    if not manifest.is_file():
        return []
    try:
        with open(manifest, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return []

    groups = []
    for index, group in enumerate(payload.get("groups") or []):
        files = [Path(directory) / name for name in group.get("files") or []]
        files = [f for f in files if f.is_file()]
        if files:
            groups.append({
                "label": group.get("label") or f"group {index + 1}",
                "files": files,
            })
    return groups


def list_log_sources(path):
    """Session logs grouped by the fort they belong to, newest activity first.

    One fort used to spread across many files, because the log was named for
    the save folder and DF changes that on every save-as and autosave -- in
    a real case six files for one fort, which splits the timeline, computes
    "fort-wide" stats on a fragment, and breaks the report_attribution join
    outright (the attribution and the report it describes landing in
    different files). Sessions now record their fort identity, so the files
    can be reassembled regardless of what they're called.

    Each source is a dict of `key`, `label`, `files`, `events`, `modified`.
    `files` is a list, and every loader here already accepts one -- so a
    grouped fort loads as a single timeline.
    """
    path = Path(path)
    session_files = sorted(path.glob("session_*.jsonl")) if path.is_dir() else [path]

    # A manifest overrides identity-based grouping, because it's the only
    # thing that can speak for logs that carry no identity at all.
    manual_groups = _load_fort_groups(path if path.is_dir() else path.parent)
    claimed = {f for group in manual_groups for f in group["files"]}

    sources = {}
    for index, group in enumerate(manual_groups):
        events = 0
        modified = 0.0
        identity = {}
        years = None
        for session_file in group["files"]:
            file_identity, count, file_years = _scan_session_file(session_file)
            years = _widest(years, file_years)
            events += count
            modified = max(modified, session_file.stat().st_mtime)
            identity = {**file_identity, **identity}
        if events:
            key = f"manual:{index}"
            sources[key] = {
                "key": key,
                "identity": identity,
                "files": list(group["files"]),
                "events": events,
                "modified": modified,
                "years": years,
                "label": group["label"],
            }

    for session_file in session_files:
        if session_file in claimed:
            continue
        identity, count, years = _scan_session_file(session_file)
        if count == 0:
            continue  # empty or unreadable; nothing to offer
        key = _fort_key(identity, session_file)
        source = sources.get(key)
        if source is None:
            source = {
                "key": key,
                "identity": identity,
                "files": [],
                "events": 0,
                "modified": 0.0,
                "years": None,
            }
            sources[key] = source
        source["files"].append(session_file)
        source["events"] += count
        source["years"] = _widest(source["years"], years)
        source["modified"] = max(source["modified"], session_file.stat().st_mtime)
        # A group's identity is the union of what its files knew.
        source["identity"] = {**identity, **source["identity"]}

    for source in sources.values():
        # A manifest label is a human's answer; never overwrite it.
        source.setdefault("label", None)
        if not source["label"]:
            source["label"] = _fort_label(source)

    return sorted(sources.values(), key=lambda s: -s["modified"])


def _fort_label(source):
    """What to call this source in a menu.

    Named for the fort where the log says so, and for the file otherwise --
    never invented. A legacy log genuinely doesn't know its fort, and
    labelling it with a guess would make six fragments look like six forts.
    """
    identity = source["identity"]
    fort = identity.get("fort_name")
    world = identity.get("world_name")
    if fort and world:
        return f"{fort} — {world}"
    if fort:
        return str(fort)
    if world:
        return str(world)

    stems = [f.stem[len("session_"):] if f.stem.startswith("session_") else f.stem
             for f in source["files"]]
    return ", ".join(stems)


def load_creature_names(path, form="name"):
    """Race id -> readable name, from `dump-creature-raws` output.

    `form` picks which of the raws' three NAME strings to return: "name"
    (singular), "name_plural", or "name_adjective". Plurals matter because
    English can't be guessed reliably -- DF's raws say "rodent men" and
    "ibexes", which no naive rule produces.

    `race` in a log line is an index into the world's loaded creature raws,
    so the same id means different creatures in different worlds/mod sets
    and no static table can be shipped. `dfhack_script/dump-creature-raws.lua`
    dumps the mapping for one world; this reads it back.

    Files are matched by world: session_<world>.jsonl pairs with
    creature_raws_<world>.json, so two forts with different mods can't
    resolve each other's ids. Given a directory, every dump in it is
    merged. Returns {} when there's nothing to read -- an absent dump is
    the normal case, not an error, since logs written by the current Lua
    script already carry `race_name` inline.
    """
    path = _dump_search_root(path)
    if path.is_dir():
        dumps = sorted(path.glob("creature_raws_*.json"))
    else:
        dumps = [path.parent / f"creature_raws_{path.stem[len('session_'):]}.json"]
        if not path.stem.startswith("session_") or not dumps[0].exists():
            # Fall back to any dump sitting beside the log. A single-fort
            # logs/raw is the common case and shouldn't need exact naming.
            dumps = sorted(path.parent.glob("creature_raws_*.json"))

    names = {}
    for dump in dumps:
        if not dump.exists():
            continue
        try:
            # Same CP437 handling as the session logs (_decode_log_line).
            # Vanilla creature names are pure ASCII so this changes nothing
            # today, but a mod with an accented creature name would land
            # here, and race_name is displayed in the Bard.
            with open(dump, "rb") as f:
                payload = json.loads(_decode_log_line(f.read()))
        except (OSError, ValueError):
            continue  # a corrupt dump shouldn't break loading the logs
        creatures = payload.get("creatures")
        # Lua can't distinguish an empty list from an empty map, so an
        # empty dump encodes as [] rather than {}. See GOTCHAS.md.
        if not isinstance(creatures, dict):
            continue
        for race_id, entry in creatures.items():
            # A bare string entry only ever carries the singular, so any
            # other form is simply unavailable from that shape of dump.
            if isinstance(entry, dict):
                name = entry.get(form)
            else:
                name = entry if form == "name" else None
            if name:
                try:
                    names[int(race_id)] = name
                except (TypeError, ValueError):
                    continue
    return names


def _backfill_race_names(df, creature_names, creature_plurals=None):
    """Fill in `race_name`/`race_name_plural` from a raws dump.

    Logs written before race_name was added to fortress-logger.lua have the
    integer `race` but no name, which is what turns a chart into a wall of
    "creature #637". Only fills gaps -- a name the Lua script logged at the
    time is always more trustworthy than one resolved from a dump taken
    later, since the raws could have changed in between.

    `race_name_plural` is dump-only: the Lua script never logs it, so it is
    absent unless dump-creature-raws has been run. Callers must cope with
    that (bard/curate.py falls back to a rule-based plural).
    """
    if df.empty or "race" not in df:
        return df

    df = df.copy()
    for column, mapping in (("race_name", creature_names),
                            ("race_name_plural", creature_plurals)):
        if not mapping:
            continue
        resolved = df["race"].map(mapping)
        if column == "race_name_plural" and creature_names:
            # An id resolved by another world's dump is another creature; see
            # _backfill_payload_names.
            resolved = resolved.where(
                df["race"].map(creature_names) == df["race_name"])
        if column in df:
            df[column] = df[column].fillna(resolved)
        else:
            df[column] = resolved
    return df


def _drop_repeat_events(envelopes):
    """Drop re-reports: each unit dies once, each announcement happens once.

    A unit can be reported dead more than once. DFHack's
    manageUnitDeathEvent (EventManager.cpp:756) only fires when a unit
    leaves the `livingUnits` set it maintains *per DFHack process*: at load
    it walks every unit, and a corpse still on the map counts as active, so
    it gets re-added as living and fires a second death when it is finally
    removed. Quitting and reloading is enough to produce this -- no
    save-scumming required, though replaying a reloaded save does it too.

    Measured on real logs: 7 units in one fort's single log file, plus 11
    more once its other logs were included. region2, played in fewer
    sittings, had none -- which is why this went unnoticed.

    It matters because `duration` (arrival -> death) is what the survival
    analysis fits, and a death re-reported a year late silently stretches
    that unit's lifetime. The first report is the real one: the unit was
    already dead for every later one.

    Deliberately done here, on the envelopes, so both load paths
    (load_timeline for narrative, load_sessions for analysis) get the same
    history -- a dwarf who dies twice in the account is just as wrong as one
    who dies twice in the survival table.
    """
    seen_units = set()
    seen_reports = set()
    kept = []
    for envelope in envelopes:
        payload = envelope.get("payload")
        payload = payload if isinstance(payload, dict) else {}

        # Keyed by branch as well as id, so de-duplication happens WITHIN a
        # playthrough rather than across two of them. Without this, a death
        # logged in an abandoned branch would be kept simply for coming
        # first in game time, and the real death from the branch that
        # survived would be dropped as its duplicate -- filtering to
        # canonical history would then lose the death entirely.
        branch = envelope.get("_branch", BRANCH_KEPT)

        if envelope.get("event_type") == "unit_death":
            unit_id = payload.get("unit_id")
            if unit_id is not None:
                if (branch, unit_id) in seen_units:
                    continue
                seen_units.add((branch, unit_id))

        # Report-based events carry DF's own announcement id, which is
        # unique per world -- so the same report_id twice is the same
        # announcement recorded twice, never two things that happened.
        #
        # This turns up once a fort's logs are read together: files written
        # under different save names overlap in time and re-record the same
        # announcements. Measured on one stitched fort: 274 report ids
        # appearing 2-3 times, 292 extra rows. Small, but it inflates the
        # per-battle blow counts, which are the numbers the account leans on
        # once individual strikes stop being quoted.
        report_id = payload.get("report_id")
        if report_id is not None:
            if (branch, report_id) in seen_reports:
                continue
            seen_reports.add((branch, report_id))

        kept.append(envelope)
    return kept


BRANCH_KEPT = "kept"
BRANCH_ABANDONED = "abandoned"


def _envelope_tick(envelope):
    return envelope.get("year", 0) * TICKS_PER_YEAR + envelope.get("tick", 0)


def _tag_branches(envelopes):
    """Mark events that a later reload of an earlier save threw away.

    Dwarf Fortress's real history is a TREE, not a line. Every save is a
    node; playing forward makes a branch; loading an older save re-branches
    from that node and abandons everything played after it. The log, being
    append-only, flattens that tree into a line -- so without this, a fort
    that was reloaded contains two versions of the same period and the
    narrative tells both as if they both happened.

    This is not hypothetical. The real Region4 logs contain five reloads,
    two of which rewound more than a month of fort history.

    The signal is that game time runs backwards. Within one continuous
    play DF's tick only increases, so a session that STARTS earlier than
    the highest tick already logged can only mean the world was reloaded to
    an earlier point. That evidence exists solely in file order, which is
    why this runs before the sort in _read_envelopes -- sorting by game
    time interleaves the two branches into one plausible-looking history
    and destroys the only thing that distinguished them.

    Two deliberate limits:

    - `session_started` is the only trigger. A rewind requires a world
      load, which always writes that marker, and requiring it keeps this
      conservative: a false positive silently deletes real history from the
      account, while a false negative merely leaves things as they already
      are. Events logged before session markers existed are never tagged
      abandoned.
    - Per file only. Within one file, append order IS process order --
      that is certain. Across files it is not recoverable from the contents
      (only from filesystem timestamps, which is exactly the kind of silent
      inference this project has decided not to make). Cross-file overlap
      is handled instead by de-duplicating on report_id/unit_id.

    Once a rewind to tick T is seen, EVERY earlier-logged event at tick >= T
    is abandoned, including the part that was never replayed -- the branch
    was cut at T, so nothing after T on it survives.

    Mutates the envelopes in place, adding `_branch`.
    """
    for envelope in envelopes:
        envelope["_branch"] = BRANCH_KEPT

    highest = None
    for index, envelope in enumerate(envelopes):
        tick = _envelope_tick(envelope)
        if (envelope.get("event_type") == "session_started"
                and highest is not None and tick < highest):
            for earlier in envelopes[:index]:
                if _envelope_tick(earlier) >= tick:
                    earlier["_branch"] = BRANCH_ABANDONED
        highest = tick if highest is None else max(highest, tick)


def _tag_saved(envelopes):
    """Mark which events were still unsaved when play stopped.

    Reloading an older save is detectable after the fact, because game time
    runs backwards (see _tag_branches). Quitting WITHOUT saving is not: the
    log just stops, exactly as it would after a clean save. The only way to
    tell them apart is a positive record of saves, which is what the Lua
    script's `world_saved` events are.

    The rule is simply file order: everything logged up to and including the
    last observed save was written to disk, everything after it was not.
    Events after the final save are `saved=False` -- provisional. They are
    NOT abandoned: while a game is running they are just the current
    session's play, not yet saved and perfectly real. They only turn out to
    be fiction if the player quits without saving and the fort is later
    reloaded from an earlier point, at which point _tag_branches marks them
    abandoned on its own.

    Logs from before `world_saved` existed contain no save markers at all,
    and get `saved=None` (unknown) rather than False -- otherwise every
    historic log would read as entirely unsaved, which is a claim the data
    does not support.

    Mutates the envelopes in place, adding `_saved`.
    """
    last_save = None
    for index, envelope in enumerate(envelopes):
        if envelope.get("event_type") == "world_saved":
            last_save = index

    for index, envelope in enumerate(envelopes):
        if last_save is None:
            envelope["_saved"] = None
        else:
            envelope["_saved"] = index <= last_save


def _read_envelopes(session_files, include_abandoned=False):
    envelopes = []
    for file_path in session_files:
        source = Path(file_path).name
        from_this_file = []
        # Opened as bytes so CP437-era names survive: see _decode_log_line.
        # This used to be errors="replace", which kept the file readable but
        # replaced the accented character in every affected dwarf's name
        # with U+FFFD before anything downstream ever saw it.
        with open(file_path, "rb") as f:
            for raw_line in f:
                envelope = schema.parse_line(_decode_log_line(raw_line))
                if envelope is not None:
                    # Provenance. Once several files load as one fort, "which
                    # file did this come from" stops being answerable, and it
                    # is the first question every duplicate/gap investigation
                    # needs -- it separates save-overlap duplicates from
                    # DFHack's re-reported deaths, which look identical
                    # otherwise.
                    envelope["_source_file"] = source
                    from_this_file.append(envelope)
        # Both run before the sort, while file order still means process
        # order -- which is the only thing either of them can read.
        _tag_branches(from_this_file)
        _tag_saved(from_this_file)
        envelopes.extend(from_this_file)

    # Sort before de-duplicating: "the first death wins" has to mean first in
    # GAME time, not first in file order. Once several files are read as one
    # fort they arrive in filename order, which is unrelated to chronology.
    envelopes.sort(key=lambda e: (e.get("year", 0), e.get("tick", 0)))
    envelopes = _drop_repeat_events(envelopes)
    if include_abandoned:
        return envelopes
    return [e for e in envelopes if e.get("_branch") != BRANCH_ABANDONED]


def _build_event_dataframes(envelopes):
    """One dataframe per event_type, using schema.py's parser registry."""
    rows_by_type = {}
    for envelope in envelopes:
        event_type = envelope["event_type"]
        # Never None -- an event type schema.py has no special parser for
        # still gets flattened and still reaches a dataframe. Skipping them
        # here (what this used to do) was a second silent whitelist behind
        # the Lua one. See schema.parser_for and plan.md phase 7.
        row = schema.parser_for(event_type)(envelope)
        # Carried alongside the parsed payload rather than through the
        # parsers, so every event type gets provenance without each schema
        # parser having to know about it. The analysis path needs this as
        # much as the narrative one -- a survival curve fitted over an
        # abandoned branch is wrong in a way nothing else would reveal.
        row["source_file"] = envelope.get("_source_file")
        row["branch"] = envelope.get("_branch", BRANCH_KEPT)
        row["saved"] = envelope.get("_saved")
        rows_by_type.setdefault(event_type, []).append(row)

    return {
        event_type: pd.DataFrame(rows)
        for event_type, rows in rows_by_type.items()
    }


def _add_absolute_tick(df):
    df = df.copy()
    if df.empty:
        # An event type can be absent from a log entirely -- a session with
        # deaths but no logged arrivals is ordinary, not an error. Such a
        # frame has no `year`/`tick` columns at all, so compute nothing and
        # just declare the column, keeping the shape valid for callers.
        df["absolute_tick"] = pd.Series(dtype="int64")
        return df
    df["absolute_tick"] = df["year"] * TICKS_PER_YEAR + df["tick"]
    return df


def classify_arrival(row):
    """Label one arrival (migrant/born_in_fort/visitor/merchant/diplomat).

    Public because the Bard's curation layer classifies arrivals too, and
    two independent definitions of "migrant" would inevitably drift apart.
    Takes a dict-like with the unit_arrival payload fields plus `year`.

    Order matters. The visitor/merchant/diplomat flags are all false for
    wildlife AND for livestock, so testing those first would file a
    vulture as a migrant -- which is exactly what real logged data did
    before is_animal/is_citizen were added to the Lua script.
    """
    if row.get("is_animal"):
        return "animal"
    # civ_id -1 means the unit belongs to no civilization at all: wild
    # creatures that wandered onto the map. Confirmed against real logged
    # arrivals (vultures, cave crocodiles and giant cave spiders all -1,
    # while dwarves and tame camels shared the fort's civ_id of 255).
    if row.get("civ_id") == -1:
        return "wildlife"
    if row.get("is_visitor"):
        return "visitor"
    if row.get("is_merchant"):
        return "merchant"
    if row.get("is_diplomat"):
        return "diplomat"
    if row.get("birth_year") == row.get("year"):
        return "born_in_fort"
    # is_citizen is absent in logs written before it was added, so a
    # missing value falls through to "migrant" (the old behaviour) rather
    # than being treated as False, which would misfile every historic
    # migrant as "other".
    if row.get("is_citizen") is False:
        return "other"
    return "migrant"


def _build_arrivals(unit_arrival_df):
    arrivals = _add_absolute_tick(unit_arrival_df)
    if arrivals.empty:
        arrivals["arrival_type"] = pd.Series(dtype="object")
        return arrivals
    arrivals["arrival_type"] = arrivals.apply(classify_arrival, axis=1)
    return arrivals


def _build_deaths(unit_death_df, arrivals_df):
    deaths = _add_absolute_tick(unit_death_df)
    if deaths.empty:
        deaths["duration"] = pd.Series(dtype="int64")
        return deaths

    # A unit could in principle have more than one arrival row logged
    # (e.g. re-triggered onUnitNewActive); keep the first one so the merge
    # below can't fan a single death out into duplicate rows.
    if arrivals_df.empty or "unit_id" not in arrivals_df:
        # No arrivals logged at all: every death is unmatched, which the
        # left join below already handles as a null duration. Build the
        # lookup explicitly so the column selection can't KeyError.
        arrival_lookup = pd.DataFrame(columns=["unit_id", "arrival_absolute_tick"])
    else:
        arrival_lookup = (
            arrivals_df[["unit_id", "absolute_tick"]]
            .drop_duplicates(subset="unit_id", keep="first")
            .rename(columns={"absolute_tick": "arrival_absolute_tick"})
        )

    # Left join: keep every death, even ones with no matching arrival
    # (embark-starting dwarves, or arrivals logged before this script ran).
    # duration stays null for those rather than dropping the row --
    # lifelines handles censored/missing data, it shouldn't be discarded.
    deaths = deaths.merge(arrival_lookup, on="unit_id", how="left")
    deaths["duration"] = deaths["absolute_tick"] - deaths["arrival_absolute_tick"]
    return deaths


# Payload fields that hold a bare race id, and the prefix their resolved
# names use. Both the unit that died and whatever killed it need resolving.
RACE_ID_PREFIXES = ("race", "killer_race")


def _backfill_payload_names(payload, creature_names, creature_plurals):
    """Resolve race ids inside one event's payload dict, in place.

    The dataframe backfill can't reach these: load_timeline keeps `payload`
    as a dict on purpose (see its docstring), so the narrative path in
    bard/curate.py reads raw payload fields rather than columns. Without
    this, liner notes say "creature #637" on logs the charts render fine.
    """
    for prefix in RACE_ID_PREFIXES:
        race_id = payload.get(prefix)
        if race_id in (None, -1):
            continue
        if not payload.get(prefix + "_name") and creature_names:
            name = creature_names.get(race_id)
            if name:
                payload[prefix + "_name"] = name
        if not payload.get(prefix + "_name_plural") and creature_plurals:
            plural = creature_plurals.get(race_id)
            # A lone dump is used for any log beside it, and generated
            # creatures (demons, night trolls) get different ids in every
            # world: one fort's scorching fiends came out as "8 green
            # brutes". The dump's singular has to agree before its plural
            # is worth anything.
            singular = (creature_names or {}).get(race_id)
            if plural and singular in (None, payload.get(prefix + "_name")):
                payload[prefix + "_name_plural"] = plural
    return payload


def load_timeline(path, include_abandoned=False):
    """Every event in chronological order, as one dataframe.

    The per-event-type dataframes load_sessions() returns are the right
    shape for analysis (one table per thing you're measuring), but the
    wrong shape for narrative: telling the story of a fort means walking
    events of MIXED types in the order they happened. This is that view.

    `payload` is deliberately kept as a dict column rather than exploded
    into columns. Payload fields are heterogeneous across ~28 event types,
    so flattening them into one table gives a very wide, mostly-empty
    frame; narrative code wants each event's own fields intact anyway.

    Columns: absolute_tick, year, season, tick, event_type, payload,
    source_file, branch.

    `source_file` is which log the event was read from, which stops being
    obvious the moment several files load as one fort. `branch` is "kept"
    or "abandoned" -- see _tag_branches. Abandoned events are events a
    later reload threw away, so they are EXCLUDED by default: they did not
    happen in the history this fort actually has, and narrating them is the
    bug this exists to fix. Pass include_abandoned=True to get them back
    (they are still in the log files either way -- nothing is ever
    deleted), which is what a "history the world does not remember" view
    would want.
    """
    envelopes = _read_envelopes(_find_session_files(path),
                                include_abandoned=include_abandoned)
    return _timeline_from(envelopes, load_creature_names(path),
                          load_creature_names(path, form="name_plural"))


def _timeline_from(envelopes, creature_names, creature_plurals):
    """load_timeline's second half: envelopes -> the timeline frame.

    Split out so `load_fort` can build both views from one parse. Note this
    MUTATES each envelope's payload (see _backfill_payload_names), which is
    why load_fort builds the per-type frames before calling it.
    """
    rows = [
        {
            "tick": e["tick"],
            "year": e["year"],
            "season": e["season"],
            "event_type": e["event_type"],
            # Empty Lua tables serialize as [] rather than {} (Lua can't
            # tell an empty list from an empty map), so normalize here --
            # payload consumers should always get a dict.
            "payload": _backfill_payload_names(
                e["payload"] if isinstance(e["payload"], dict) else {},
                creature_names, creature_plurals,
            ),
            "source_file": e.get("_source_file"),
            "branch": e.get("_branch", BRANCH_KEPT),
            "saved": e.get("_saved"),
        }
        for e in envelopes
    ]
    timeline = pd.DataFrame(rows, columns=["tick", "year", "season", "event_type",
                                           "payload", "source_file", "branch",
                                           "saved"])
    if timeline.empty:
        timeline["absolute_tick"] = []
        return timeline

    timeline = _add_absolute_tick(timeline)
    # Stable sort: events logged at the same tick keep their file order,
    # which is the order the game actually fired them.
    return timeline.sort_values("absolute_tick", kind="stable").reset_index(drop=True)


def _records_of(events, *event_types):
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

    Ticks, not row identity, because `_records_of` builds fresh dicts on
    every call and the same row is not the same object twice.
    Unresolved rows are ignored outright -- a placeholder written at creation
    time must not be mistaken for the reading.
    """
    first = {}
    for row in _records_of(events, "artifact_image"):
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
    for row in _records_of(events, "artifact_image"):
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
             "race_deaths": 0, "remembered": 0, "unjoined": 0}
    if events is None or getattr(events, "empty", True):
        return empty

    # Slabs are the cemetery itself; deaths supply what each one commemorates
    # and arrivals supply the fort's race. Nothing else here is read.
    rows = _records_of(events, "memorial_slab", "unit_death", "unit_arrival")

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
    if not latest:
        return empty

    deaths_by_hf, deaths_by_unit = {}, {}
    fort_races, race_deaths = {}, {}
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
            if race:
                race_deaths[race] = race_deaths.get(race, 0) + 1
        elif row.get("event_type") == "unit_arrival" and payload.get("is_citizen"):
            # What race this fort is MADE of, read off the data rather than
            # hardcoded to "dwarf" -- and read off arrivals specifically,
            # because `is_citizen` is False on every death ever logged (a
            # dead unit is no longer a member of the fort; see GOTCHAS).
            race = payload.get("race_name")
            if race:
                fort_races[race] = fort_races.get(race, 0) + 1

    fort_race = max(fort_races, key=fort_races.get) if fort_races else None

    graves, unjoined, remembered = [], 0, 0
    for row in latest.values():
        payload = row["payload"]
        record = None
        if schema._present(payload.get("topic_hf_id")):
            record = deaths_by_hf.get(payload["topic_hf_id"])
        if record is None and schema._present(payload.get("topic_unit_id")):
            record = deaths_by_unit.get(payload["topic_unit_id"])
        if record is None:
            unjoined += 1
        elif fort_race and record["payload"].get("race_name") == fort_race:
            # Counted per RACE, not per join: the sentence this feeds says
            # "N dwarves have died here; M are named in stone", and a stone
            # for a named forgotten beast or a beloved cat is a real grave
            # that does not belong in M. Counting all joins there would make
            # the two halves of one sentence measure different populations.
            remembered += 1
        graves.append({
            "building_id": payload.get("building_id"),
            "name": payload.get("topic_name"),
            "race_name": payload.get("topic_race_name"),
            "died_year": payload.get("topic_died_year"),
            "born_year": payload.get("topic_born_year"),
            "description": payload.get("description"),
            "death": record["payload"] if record else None,
            "death_season": record["season"] if record else None,
            "seen_year": row.get("year"),
            "seen_season": row.get("season"),
        })

    # Oldest death first: a cemetery walked as the fort's own history. A
    # grave with no year sorts last rather than to year zero -- unknown is
    # not ancient.
    graves.sort(key=lambda g: (g["died_year"] is None,
                               g["died_year"] or 0,
                               str(g["name"] or "")))

    newest = max(latest.values(), key=lambda r: r.get("absolute_tick"))
    return {
        "graves": graves,
        "as_of": {"year": newest.get("year"), "season": newest.get("season"),
                  "tick": newest.get("absolute_tick")},
        "fort_race": fort_race,
        "race_deaths": race_deaths.get(fort_race, 0) if fort_race else 0,
        "remembered": remembered,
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
        as_of       {"year", "season", "tick"} of the newest sweep, or None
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
    rows = _records_of(events, "artifact_creation", "artifact_image",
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

    newest = _newest_of(_records_of(events, "fort_terrain"), "fort_terrain")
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
_STRESS_NAMES = ("Miserable", "Unhappy", "Displeased", "Content", "Pleased",
                 "Happy", "Ecstatic")

# The category DF calls Content, and the axis the summary line is drawn
# around. Named rather than written as 3 in four places.
_CONTENT_CATEGORY = 3


def _stress_category(stress, cutoffs):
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

    newest = _newest_of(_records_of(events, "citizen_census"), "citizen_census")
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
    categories = [_stress_category(int(stress), cutoffs) for stress in stresses
                  if stress is not None and str(stress) != "nan"]

    counts = {level: 0 for level in range(len(cutoffs))}
    for level in categories:
        counts[level] = counts.get(level, 0) + 1

    # Names only where the scale is the one they describe. A DFHack that
    # changed its cutoffs would still bin correctly above and would render as
    # "level 4" here rather than confidently mislabelling it.
    named = len(cutoffs) == len(_STRESS_NAMES)

    def name_of(level):
        return _STRESS_NAMES[level] if named else f"level {level}"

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
    records = _records_of(events, "level_activity", "fort_terrain")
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

    rows = _records_of(events, "session_started", "citizen_census",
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


def split_sessions(timeline):
    """Split a timeline into play sessions, using the session_started /
    session_ended markers the Lua script writes.

    One fort's log file accumulates across many separate sittings (it's
    opened in append mode, keyed only by the save name), so "sing of this
    session" needs boundaries. Returns a list of dicts, oldest first:
    {label, start_tick, end_tick, events (a timeline slice), complete}.

    Three real cases this has to survive, all present in the actual logs:
    - Events logged BEFORE the first session_started, because the markers
      were added to the script partway through an existing fort. Those are
      returned as a leading "unmarked early history" entry rather than
      being silently dropped.
    - A session_started with no matching session_ended, because the game
      is still running (or crashed). That session runs to the end of the
      file and is flagged complete=False.
    - Events logged AFTER the last marker of either kind, because play
      continued past a session_ended (the logger stays hooked when a world
      unload fires without a matching reload, so the next fort-mode events
      land outside any marked session). These get a trailing "unmarked
      later history" entry, mirroring the leading one. This is not a corner
      case: in a real 367-event log it was 318 of them, silently discarded,
      which emptied the Bard's account of everything but the first sitting.

    Every event ends up in exactly one entry -- nothing is dropped.
    """
    if timeline.empty:
        return []

    starts = timeline.index[timeline["event_type"] == "session_started"].tolist()
    ends = timeline.index[timeline["event_type"] == "session_ended"].tolist()

    sessions = []

    def _make(slice_df, label_prefix, complete, number=None):
        if slice_df.empty:
            return None
        first, last = slice_df.iloc[0], slice_df.iloc[-1]
        began = f"{first['season']} {first['year']}"
        ended = f"{last['season']} {last['year']}"
        span = began if began == ended else f"{began} → {ended}"
        return {
            "label": f"{label_prefix}: {span}",
            "span": span,
            # None for a stretch no marker claims; see the docstring.
            "number": number,
            "start_tick": int(first["absolute_tick"]),
            "end_tick": int(last["absolute_tick"]),
            "events": slice_df.reset_index(drop=True),
            "complete": complete,
        }

    if not starts:
        # No markers at all -- the whole file is one unmarked stretch.
        entry = _make(timeline, "Unmarked history", False)
        return [entry] if entry else []

    early = _make(timeline.iloc[: starts[0]], "Unmarked early history", False)
    if early:
        sessions.append(early)

    covered_until = starts[0]

    for n, start in enumerate(starts):
        # This session ends at the first session_ended after its start,
        # or at the next session_started, or at the end of the file.
        following_end = next((i for i in ends if i > start), None)
        next_start = starts[n + 1] if n + 1 < len(starts) else None

        stop = len(timeline)
        complete = False
        if following_end is not None and (next_start is None or following_end < next_start):
            stop = following_end + 1  # inclusive of the marker itself
            complete = True
        elif next_start is not None:
            stop = next_start

        # Events sitting BETWEEN the previous session's end marker and this
        # session's start. Easy to assume cannot exist -- a fort is not
        # being played between sessions -- but once a fort's several log
        # files are read as one timeline and sorted by game time, the
        # markers from different files interleave, and one file's events
        # land inside another file's gap. Measured on the real Region4
        # fort: 1,034 events, 5% of its history, previously dropped here
        # without a trace. `source_file` is what makes them explicable.
        if start > covered_until:
            gap = _make(timeline.iloc[covered_until:start],
                        "Unmarked history", False)
            if gap:
                sessions.append(gap)

        entry = _make(timeline.iloc[start:stop], f"Session {n + 1}", complete,
                      number=n + 1)
        if entry:
            sessions.append(entry)
        covered_until = max(covered_until, stop)

    # Anything past the final marker. Ends the file, so it can't be known
    # to be finished -- flagged incomplete, same as a session whose end
    # marker never arrived.
    trailing = _make(timeline.iloc[covered_until:], "Unmarked later history", False)
    if trailing:
        sessions.append(trailing)

    return sessions


def _home_civilization(arrivals_df):
    """The civ_id the fort's own migrants carry, or None."""
    if "civ_id" not in arrivals_df or "arrival_type" not in arrivals_df:
        return None
    civs = arrivals_df.loc[arrivals_df["arrival_type"] == "migrant", "civ_id"].dropna()
    return civs.mode().iloc[0] if len(civs) else None


def _belongs_to_fort(record, home_civ):
    """Whether an arrival came to STAY, so its silence means it is alive.

    Survival reads "no death logged" as "still here", which is only true of
    the fort's own. Nothing logs a departure, so a merchant, a wild crab that
    wandered off, or a *ghost* -- a dwarf already dead, whose rising fires
    the arrival hook -- would each be counted as surviving to the end of the
    log. On a real fort that was 28 of 106 "dwarves".

    A field the log does not carry is not evidence against anyone: an animal
    is left out for a civ that is known to be somebody else's, never for one
    that is missing.
    """
    kind = record.get("arrival_type") or classify_arrival(record)
    if kind in ("migrant", "born_in_fort"):
        return ", Ghostly " not in str(record.get("name") or "")
    if kind != "animal" or record.get("is_merchant") == True:  # noqa: E712
        return False  # a caravan's pack animals leave with the caravan
    civ = record.get("civ_id")
    if civ is None or pd.isna(civ):
        return True
    return civ != -1 and (home_civ is None or civ == home_civ)


def build_survival_table(arrivals_df, deaths_df, observed_until_tick=None):
    """One row per unit, shaped for lifelines: duration + observed.

    Kaplan-Meier needs BOTH units that died and units that are still alive
    -- a survivor isn't missing data, it's a censored observation ("lived
    at least this long"). The deaths dataframe alone can't express that:
    it only contains units that died, so fitting on it would answer "how
    long did the dead live", not "how long do dwarves live", and would
    badly understate survival.

    So the population at risk here is everyone we watched ARRIVE (the only
    units whose clock start we know). Each is matched to a death if one
    was logged; if not, they're censored at the last tick observed.

    Deaths with no matching arrival are excluded -- with no arrival tick
    there's no duration to measure. They're still valid for cause-of-death
    counts, just not for survival. In practice this drops most invaders and
    wildlife, which is arguably the right population to exclude anyway.

    Columns: unit_id, name, race, race_name, arrival_tick, duration,
    observed (1 = died, 0 = no death seen by the end of observation), and
    `resident`. Filter on `resident` before fitting anything: for the rest,
    observed == 0 means "left or died, unseen", not "alive" (see
    _belongs_to_fort).
    """
    columns = [
        "unit_id", "name", "race", "race_name",
        "arrival_tick", "duration", "observed", "resident",
    ]
    if arrivals_df.empty:
        return pd.DataFrame(columns=columns)

    if observed_until_tick is None:
        candidates = [arrivals_df["absolute_tick"].max()]
        if not deaths_df.empty:
            candidates.append(deaths_df["absolute_tick"].max())
        observed_until_tick = max(candidates)

    death_lookup = {}
    if not deaths_df.empty:
        for unit_id, tick in zip(deaths_df["unit_id"], deaths_df["absolute_tick"]):
            # Keep the earliest death per unit; a duplicate death row for
            # one unit would otherwise pick an arbitrary one.
            if unit_id not in death_lookup or tick < death_lookup[unit_id]:
                death_lookup[unit_id] = tick

    home_civ = _home_civilization(arrivals_df)
    rows = []
    seen = set()
    for record in arrivals_df.to_dict("records"):
        unit_id = record.get("unit_id")
        if unit_id in seen:
            continue  # one row per unit, even if onUnitNewActive re-fired
        seen.add(unit_id)

        arrival_tick = record["absolute_tick"]
        death_tick = death_lookup.get(unit_id)
        end_tick = death_tick if death_tick is not None else observed_until_tick

        rows.append({
            "unit_id": unit_id,
            "name": record.get("name"),
            "race": record.get("race"),
            "race_name": record.get("race_name"),
            "arrival_tick": arrival_tick,
            "duration": end_tick - arrival_tick,
            "observed": 1 if death_tick is not None else 0,
            "resident": _belongs_to_fort(record, home_civ),
        })

    table = pd.DataFrame(rows, columns=columns)
    # lifelines rejects negative durations. A negative one means the clocks
    # disagree (e.g. a death logged before its own arrival, possible when a
    # log spans a script restart), which is bad data rather than a censored
    # observation -- drop rather than clamp, so it can't silently distort a curve.
    return table[table["duration"] >= 0].reset_index(drop=True)


def load_sessions(path, include_abandoned=False):
    """Load one session .jsonl file, or a directory of session_*.jsonl
    files, into a dict of dataframes.

    Every frame carries `source_file` and `branch` columns. Events from
    playthroughs a later reload abandoned are excluded by default -- see
    load_timeline for why, and note it matters more here: `duration` feeds
    the survival analysis, and a dwarf who died only in a branch that was
    thrown away is not a death this fort ever had.

    Returns a dict with:
    - one entry per raw event type present (e.g. "unit_arrival", "unit_death")
    - "arrivals": unit_arrival rows plus absolute_tick and a first-pass
      arrival_type classification (migrant/born_in_fort/visitor/merchant/diplomat)
    - "deaths": unit_death rows plus absolute_tick and duration (ticks from
      arrival to death; null if no matching arrival was found)

    If a `creature_raws_<world>.json` dump sits alongside the logs (written
    by the `dump-creature-raws` DFHack command), any row missing `race_name`
    has it filled in from there -- see load_creature_names().
    """
    session_files = _find_session_files(path)
    envelopes = _read_envelopes(session_files, include_abandoned=include_abandoned)
    return _dataframes_from(envelopes, load_creature_names(path),
                            load_creature_names(path, form="name_plural"))


def _dataframes_from(envelopes, creature_names, creature_plurals):
    """load_sessions' second half: envelopes -> the per-event-type frames.

    Split out for the same reason as `_timeline_from`, and it is the half
    `load_fort` must run FIRST: `schema._flatten` copies each payload's top
    level into its row, so running it before the timeline's in-place name
    backfill keeps these frames byte-identical to a standalone
    `load_sessions` call.
    """
    dataframes = _build_event_dataframes(envelopes)

    for event_type, frame in dataframes.items():
        dataframes[event_type] = _backfill_race_names(
            frame, creature_names, creature_plurals
        )

    empty = pd.DataFrame()
    arrivals = _build_arrivals(dataframes.get("unit_arrival", empty))
    deaths = _build_deaths(dataframes.get("unit_death", empty), arrivals)

    dataframes["arrivals"] = arrivals
    dataframes["deaths"] = deaths
    return dataframes


def load_fort(path, include_abandoned=False):
    """Both views of one fort, reading the log files exactly once.

    `load_timeline` (narrative) and `load_sessions` (analysis) each decode,
    tag, sort and de-duplicate the whole log for themselves. Opening a fort
    in the Bard needs both, so it paid that bill twice per open -- about a
    second each on a real 19 MB fort, and again on every fort switch and
    every press of `u`. Nothing about the two results differs by caller;
    only the parse was duplicated.

    Returns `{"timeline": DataFrame, "dataframes": {...}}`, each exactly what
    the standalone loader returns. Both standalone loaders stay -- notebooks,
    tests and `--text` want one view and shouldn't pay to build the other.

    Order is load-bearing: the per-type frames are built before the timeline
    because the timeline's name backfill mutates the payload dicts in place.
    See `_dataframes_from`.
    """
    envelopes = _read_envelopes(_find_session_files(path),
                                include_abandoned=include_abandoned)
    creature_names = load_creature_names(path)
    creature_plurals = load_creature_names(path, form="name_plural")
    dataframes = _dataframes_from(envelopes, creature_names, creature_plurals)
    timeline = _timeline_from(envelopes, creature_names, creature_plurals)
    return {"timeline": timeline, "dataframes": dataframes}
