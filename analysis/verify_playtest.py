"""Check a freshly-played session log against what each phase claimed.

    python -m analysis.verify_playtest            # newest log there is
    python -m analysis.verify_playtest <path>     # a specific log

Three phases of Lua changes have shipped without ever executing: phase 7's
announcement capture, phase 8's artifact improvements and CP437 conversion,
phase 9's autopsy. Their checks were scattered through prose in
IMPLEMENTED.md, which meant "verify this next time you play" was a note
nobody could act on without re-reading three phase write-ups.

This is that list, as code. It is deliberately a *reader* of the log rather
than anything clever: the log is the artifact those phases were supposed to
change, so reading one tells you whether they did.

The three-state result matters more than it looks. A check that can't run
because the fort never produced an artifact is NOT a pass, and pretending
otherwise is how "verified" quietly comes to mean "didn't crash":

    PASS   the claim held on real data
    FAIL   the claim is contradicted -- this is a bug
    SKIP   the fort never exercised it; play more, or play differently

Exit code is non-zero only for FAIL. SKIP is honest, not broken.
"""

import json
import os
import sys

from analysis.logfiles import find_named, log_folder, open_log, session_files

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"

# Mirrors ingest._decode_log_line. Duplicated on purpose: this script has to
# work even if the ingestion pipeline is the thing that's broken.
def _decode(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp437")


def fort_rows(path):
    """Every row of the fort `path` belongs to.

    Since logger 18 each sitting has a file of its own, so a claim about the
    fort needs its siblings: the files whose first line carries the same
    fort_uid. Older logs hold the whole fort in one file.
    """
    def uid_of(name):
        try:
            with open_log(name) as handle:
                first = json.loads(_decode(handle.readline()))
            return (first.get("payload") or {}).get("fort_uid")
        except (OSError, EOFError, ValueError, AttributeError):
            return None

    uid = uid_of(path)
    if not uid:
        return load(path, whole_file=True)[0]
    rows = []
    for name in _logs_in(os.path.dirname(path) or "."):
        if uid_of(name) == uid:
            rows += load(name, whole_file=True)[0]
    return rows


def load(path, whole_file=False):
    """Rows for the LAST session in the file, plus whether it was clean UTF-8.

    Scoped to the last session on purpose. `start_new_session_log` opens the
    log in APPEND mode keyed to the fort, so one file accumulates every
    sitting that fort has ever had -- and therefore every version of the
    script that ever wrote to it. Grading the whole file answers "has this
    fort ever seen a bug", which is not the question; the question is
    whether the code that just ran works.

    This was not hypothetical. The first real playtest reported
    "log contains non-UTF-8 bytes -- payload_to_utf8 is not running", a
    flat FAIL on a fix that was working perfectly: all 251 offending lines
    were in sittings from before the fix, and the 54 lines of the current
    session were clean. Same mistake as grading an old log, one level down.

    Returns (rows, clean_utf8, scope) where scope describes what was read.
    """
    raw_lines, rows_all = [], []
    with open_log(path) as handle:
        for raw in handle:
            raw = raw.strip()
            if not raw:
                continue
            raw_lines.append(raw)
            try:
                rows_all.append(json.loads(_decode(raw)))
            except ValueError:
                rows_all.append({})  # keep indexes aligned with raw_lines

    start = 0
    if not whole_file:
        for index, row in enumerate(rows_all):
            if row.get("event_type") == "session_started":
                start = index

    rows = [r for r in rows_all[start:] if r]
    clean_utf8 = True
    for raw in raw_lines[start:]:
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            clean_utf8 = False
            break

    if whole_file:
        scope = f"whole file, {len(rows)} events"
    elif start:
        scope = (f"last session only: {len(rows)} of {len(rows_all)} events "
                 f"(the file appends every sitting this fort has had)")
    else:
        scope = f"{len(rows)} events (single session in this file)"
    return rows, clean_utf8, scope


def of_type(rows, event_type):
    return [r.get("payload") or {} for r in rows if r.get("event_type") == event_type]


def reports(rows):
    out = []
    for r in rows:
        payload = r.get("payload") or {}
        if r.get("event_type") == "report" or payload.get("report_type"):
            out.append(payload)
    return out


# ------------------------------------------------------------------
# Log vintage. Without this the whole script cries wolf.
#
# Run against a log written before phase 9, every autopsy check "fails" --
# correctly observing the field is absent, and completely uselessly, because
# the log predates the code. A tool that reports four FAILs on a log that was
# never going to have those fields teaches you to ignore its output, which is
# worse than not having it.
#
# Vintage is detected from KEY PRESENCE, not value. `marked_for_slaughter` is
# a boolean off unit.flags2 and is emitted on every death regardless of value,
# so the key exists in any post-phase-9 log and in none before it. Same for
# `decorated_description`, which getDescription always returns a string for.
# Fields that can be nil (`material`, `improvements`) are useless as markers,
# since Lua drops nil keys from the JSON entirely.
# ------------------------------------------------------------------

def vintage(rows):
    """Which phases wrote this log: True / False / None for 'can't tell'."""
    # Since phase 10 the script stamps `logger_version` into session_started,
    # which settles this outright. The key-sniffing below is the fallback for
    # older sittings -- and the reason the stamp exists: it worked until a
    # phase added a field that can legitimately be absent (`damaged_parts` is
    # nil when nothing was damaged), at which point "field missing" stopped
    # meaning "old log" and started also meaning "nothing to report".
    version = None
    for payload in of_type(rows, "session_started"):
        if isinstance(payload, dict) and payload.get("logger_version"):
            version = payload["logger_version"]
    if version:
        return {"phase8": version >= 8, "phase9": version >= 9,
                "phase10": version >= 10, "phase11": version >= 11,
                "phase12": version >= 12, "phase13": version >= 13,
                "phase15": version >= 15, "phase16": version >= 16,
                "phase17": version >= 17, "logger18": version >= 18,
                "logger19": version >= 19,
                "version": version}

    deaths = of_type(rows, "unit_death")
    artifacts = of_type(rows, "artifact_creation")

    phase9 = None
    if deaths:
        phase9 = any("marked_for_slaughter" in p for p in deaths)

    phase8 = None
    if artifacts:
        phase8 = any("decorated_description" in p for p in artifacts)
    # Phases 8 and 9 shipped together, so a death-based verdict is evidence
    # about both -- and deaths are far more common than artifacts.
    if phase8 is None:
        phase8 = phase9

    # Pre-stamp logs are by definition older than phase 10.
    return {"phase8": phase8, "phase9": phase9, "phase10": False,
            "phase11": False, "phase12": False, "phase13": False,
            "phase15": False, "phase16": False, "phase17": False,
            "logger18": False, "logger19": False,
            "version": None}


def _stale(phase_ok, phase_name):
    """SKIP text for a log written before the code being checked."""
    if phase_ok is False:
        return (SKIP, f"this log predates {phase_name} — play a session with "
                      "the current script to test it")
    return None


# ------------------------------------------------------------------
# Checks. Each returns (status, detail).
# ------------------------------------------------------------------

def check_script_ran(rows, ctx):
    if of_type(rows, "session_started"):
        return PASS, f"{len(rows)} events captured"
    return FAIL, "no session_started — the Lua never started; check the DFHack console"


def check_utf8(rows, ctx):
    """Phase 8 write side: dfhack.df2utf in encode_event."""
    if not ctx["clean_utf8"]:
        stale = _stale(ctx["phase8"], "phase 8's CP437 fix")
        if stale:
            return stale
        return FAIL, "log contains non-UTF-8 bytes — payload_to_utf8 is not running"
    accented = [
        p.get("name") for p in of_type(rows, "unit_death") + of_type(rows, "unit_arrival")
        if isinstance(p.get("name"), str) and not p["name"].isascii()
    ]
    if not accented:
        return SKIP, "file is valid UTF-8, but no accented names appeared to prove conversion"
    return PASS, f"valid UTF-8; {len(accented)} accented names e.g. {accented[0]!r}"


def check_reports(rows, ctx):
    """Phase 7: the 33-of-357 whitelist removal."""
    found = reports(rows)
    if not found:
        return SKIP, "no reports at all"
    kinds = {p.get("report_type") for p in found}
    non_combat = {k for k in kinds if k and not str(k).startswith("COMBAT_")}
    if not non_combat:
        return SKIP, f"{len(found)} reports but all combat — no mood/ghost/stress yet"
    return PASS, f"{len(kinds)} report types, {len(non_combat)} non-combat"


def check_artifact_fields(rows, ctx):
    """Phase 8: improvements/material, which getReadableDescription hid."""
    made = of_type(rows, "artifact_creation")
    if not made:
        return SKIP, "no artifact was created this session"
    stale = _stale(ctx["phase8"], "phase 8's artifact fields")
    if stale:
        return stale
    enriched = [p for p in made if p.get("improvements") or p.get("material")]
    if not enriched:
        return FAIL, f"{len(made)} artifacts, none carrying improvements/material"
    sample = enriched[0]
    return PASS, (f"{len(enriched)}/{len(made)} enriched; "
                  f"material={sample.get('material')!r}, "
                  f"{len(sample.get('improvements') or [])} improvements")


def check_artifact_image(rows, ctx):
    """Phase 8's headline fix: this event had NEVER fired (imp.id raised)."""
    made = of_type(rows, "artifact_creation")
    images = of_type(rows, "artifact_image")
    # Since phase 11 the daily sweep reads scenes off artifacts that already
    # existed, so images can arrive in a session that created none. Skipping
    # on "no artifact was created" would have gone quiet on real data.
    if not made and not images:
        return SKIP, "no artifact was created and no scene was read"

    decorated = [p for p in made if any(
        (i or {}).get("type") == "ART_IMAGE" for i in (p.get("improvements") or []))]

    if not images:
        if decorated:
            # Before phase 10 the handler wrote nothing unless the whole
            # resolution chain succeeded, so silence here is the known old
            # bug rather than a new finding.
            stale = _stale(ctx.get("phase10"), "phase 10's always-write fix")
            if stale:
                return stale
            return FAIL, (f"{len(decorated)} artifacts have an ART_IMAGE improvement "
                          "but no artifact_image event at all — the handler is not "
                          "reaching write_event")
        return SKIP, f"{len(made)} artifacts, none with an engraved scene — inconclusive"

    # The event now fires whenever the improvement exists, carrying why it
    # could not be read. An unresolved event is a worse outcome than a
    # resolved one but a far better one than silence: it names the failing
    # step instead of leaving "no engraving" and "couldn't read the
    # engraving" indistinguishable.
    resolved = [p for p in images if p.get("resolved")]
    if resolved:
        sample = resolved[0].get("elements") or []
        return PASS, (f"{len(resolved)}/{len(images)} resolved "
                      f"(was silently 0 for the whole project); e.g. {sample}")

    reasons = sorted({str(p.get("unresolved_reason")) for p in images})
    return FAIL, (f"{len(images)} artifact_image events, none resolved — "
                  f"reason(s): {', '.join(reasons)}")


def check_sentinel_ids_are_named_as_such(rows, ctx):
    """Phase 11: a `-1` id is DF saying "no image", not the lookup failing.

    Phase 10 logged both as `lookup_raised`, which read as an accessor bug
    and was really an absent input -- and that mislabel hid the real
    accessor bug underneath it for a whole phase. Same distinction phase 9
    drew for `death_cause == -1`: a sentinel is a fact.
    """
    images = of_type(rows, "artifact_image")
    if not images:
        return SKIP, "no artifact_image events this session"
    stale = _stale(ctx.get("phase11"), "phase 11's sentinel reason")
    if stale:
        return stale

    sentinels = [p for p in images if p.get("image_id") == -1
                 or p.get("image_subid") == -1]
    if not sentinels:
        return SKIP, f"{len(images)} scenes, none with a -1 id yet"
    mislabelled = [p for p in sentinels
                   if p.get("unresolved_reason") != "no_image_id"]
    if mislabelled:
        return FAIL, (
            f"{len(mislabelled)}/{len(sentinels)} improvements with a -1 id "
            f"are labelled {mislabelled[0].get('unresolved_reason')!r} rather "
            "than 'no_image_id' — that blames the lookup for a missing input"
        )
    return PASS, f"{len(sentinels)}/{len(images)} -1 ids recorded as no_image_id"


def check_scene_retry(rows, ctx):
    """Phase 11's whole reason for existing: does the deferred read work?

    Two conditions decay in opposite directions and a read has to land where
    both hold -- the improvement's ids are `-1` at creation and fill in
    shortly after, while the art_image chunk is resident at creation and
    decays within a day unless DF touches it again. Neither is observable
    from the log on its own; a `captured: "deferred"` event that RESOLVED is
    the proof that the overlap was hit in practice.

    A SKIP here is the interesting outcome to watch: it means the sweep ran
    and never once caught a chunk resident, which would mean residency is so
    brief that only a mood in the same tick window hits it -- and the whole
    approach needs rethinking rather than tuning.
    """
    images = of_type(rows, "artifact_image")
    if not images:
        return SKIP, "no artifact_image events — no artifact has a scene yet"
    stale = _stale(ctx.get("phase11"), "phase 11's scene retry")
    if stale:
        return stale

    resolved = [p for p in images if p.get("resolved")]
    deferred = [p for p in resolved if p.get("captured") == "deferred"]
    if not resolved:
        reasons = sorted({str(p.get("unresolved_reason")) for p in images})
        return FAIL, (
            f"{len(images)} scenes, none resolved — reason(s): "
            f"{', '.join(reasons)}. If they are all 'chunk_not_loaded', the "
            "sweep is working and DF simply never had a chunk open; force a "
            "strange mood, which was measured to load them"
        )
    if not deferred:
        return SKIP, (
            f"{len(resolved)} scenes resolved but all at creation time — the "
            "retry has not been the thing that worked yet, so it is unproven"
        )

    # Several improvements on one artifact is the other half of the fix: the
    # old handler broke on the first one and dropped the rest.
    per_item = {}
    for payload in resolved:
        per_item.setdefault(payload.get("item_id"), set()).add(
            payload.get("improvement"))
    most = max(per_item.values(), key=len)
    sample = (deferred[0].get("elements") or ["(no elements)"])[0]
    return PASS, (f"{len(deferred)}/{len(resolved)} scenes came from the "
                  f"retry, across {len(per_item)} artifacts (best: "
                  f"{len(most)} improvements on one); e.g. {sample!r}")


def check_autopsy_present(rows, ctx):
    """Phase 9: the autopsy block itself."""
    deaths = of_type(rows, "unit_death")
    if not deaths:
        return SKIP, "nothing died this session"
    stale = _stale(ctx["phase9"], "phase 9's autopsy")
    if stale:
        return stale
    with_autopsy = [p for p in deaths if isinstance(p.get("autopsy"), dict)]
    if not with_autopsy:
        return FAIL, f"{len(deaths)} deaths, none carrying an autopsy"
    return PASS, f"{len(with_autopsy)}/{len(deaths)} deaths carry an autopsy"


def check_wounds_and_body_part(rows, ctx):
    """The riskiest unverified bit: body_part resolves through
    body_plan.body_parts[].name_singular[0] -- a four-step chain."""
    deaths = [p for p in of_type(rows, "unit_death")
              if isinstance(p.get("autopsy"), dict)]
    autopsies = [p["autopsy"] for p in deaths]
    wounded = [a for a in autopsies if a.get("wound_count")]

    stale = _stale(ctx.get("phase10"), "phase 10's body-damage capture")
    if stale and deaths:
        return stale

    # Phase 10: damaged_parts replaces wounds, which are freed before this
    # hook runs. wound_count stays as a canary and is expected to be 0.
    damaged = [a for a in autopsies if a.get("damaged_parts")]
    violent = [p for p in deaths
               if p.get("killer_unit_id")
               or p.get("cause") in ("STRUCK_DOWN", "SHOT", "BLEED", "MURDER")]

    if damaged:
        parts = [d["part"] for a in damaged for d in a["damaged_parts"]
                 if isinstance(d, dict) and isinstance(d.get("part"), str)]
        if not parts:
            return FAIL, (f"{len(damaged)} deaths carry damaged_parts but none "
                          "name a readable body part — the body_plan lookup is "
                          "returning ids or nil")
        # DF marks every part of every corpse, wounded or not.
        damaged = [a for a in damaged if any(
            set(d.get("flags") or ()) - set(KNOWN_CONSTANT_FLAGS)
            for d in a["damaged_parts"] if isinstance(d, dict))]
        if not damaged:
            return SKIP, (f"{len(deaths)} death(s) and no wound on any: only what "
                          "every corpse carries — fight something")
        return PASS, (f"{len(damaged)}/{len(deaths)} deaths show body damage, "
                      f"parts resolve by name e.g. {parts[0]!r}")

    if not wounded:
        # A death that was obviously violent but shows no damage at all is
        # not "not exercised" -- it is the claim failing. An earlier version
        # returned SKIP either way, which meant it could never fail and
        # would have said "fight something" forever while a real bug sat
        # underneath. A check that cannot fail is not a check.
        if violent:
            return FAIL, (
                f"{len(violent)} violent deaths and no damaged_parts on any of "
                "them — body_part_status does not survive death either, so "
                "route A is dead and onUnitAttack (route B) is the only option"
            )
        return SKIP, f"{len(deaths)} deaths, none violent — fight something"
    parts = [(a.get("last_wound") or {}).get("body_part") for a in wounded]
    named = [p for p in parts if isinstance(p, str) and p]
    if not named:
        return FAIL, f"{len(wounded)} wounded deaths, none with a readable body_part"
    return PASS, f"{len(named)}/{len(wounded)} name a body part, e.g. {named[0]!r}"


# "~100%". Not 1.0: one animal dying with a single part left undamaged
# should not decide whether a flag counts as constant. The failure this
# guards against is 89-of-89 on every body, not 88-of-89 on one.
NEAR_ALL = 0.98

# Flags already measured to be constant on every corpse, with the evidence.
# Listed rather than silently tolerated, and PRINTED on every run: an
# allow-list that hides its contents is how this project lost 324
# announcement categories for four phases.
#
# An entry here is a claim that the constancy is DF's behaviour and is
# understood -- not that it is acceptable for the account to narrate it.
KNOWN_CONSTANT_FLAGS = {
    # Set on every part of every corpse: 4,692 flags across 78 deaths on the
    # Dangledmines fort, one per body part, no exceptions. Whatever DF means
    # by it on a dead unit, it is not "this part was severed". See GOTCHAS.
    "missing": "on every part of every corpse — DF marks the whole body",
}


def _damage_census(rows):
    """Per damage flag: how many bodies carried it, and how much of each.

    Returns ({flag: {"bodies": n, "coverage": [share per body]}}, n_bodies)
    over the deaths that carry a damaged_parts block at all. `coverage` is
    the share of that creature's parts carrying the flag -- which is the
    number that matters, since part counts are a species constant (dwarf 89,
    olm man 50, llama 43) and a raw flag total says more about which animals
    died than about what happened to them.
    """
    census = {}
    bodies = 0
    for payload in of_type(rows, "unit_death"):
        autopsy = payload.get("autopsy")
        if not isinstance(autopsy, dict):
            continue
        parts = [p for p in (autopsy.get("damaged_parts") or [])
                 if isinstance(p, dict)]
        if not parts:
            continue
        bodies += 1
        counts = {}
        for part in parts:
            for flag in part.get("flags") or []:
                counts[flag] = counts.get(flag, 0) + 1
        for flag, count in counts.items():
            entry = census.setdefault(flag, {"bodies": 0, "coverage": []})
            entry["bodies"] += 1
            entry["coverage"].append(count / len(parts))
    return census, bodies


# Fewer deaths than this cannot show that a flag never varies.
FEW_BODIES = 10


def check_damage_discriminates(rows, ctx):
    """Does damaged_parts SEPARATE anything, or is it the same on every body?

    This is the check phase 10 needed and did not have. Its neighbour above
    asks whether the field is present and whether a part resolves to a
    readable word; both were true, both went green, and the data underneath
    was `missing` on 89 of 89 parts of every dwarf and 43 of 43 of every
    llama -- a butchered animal and a dwarf run through with a spear
    described in identical words. A presence check cannot see that, and
    "verified" quietly came to mean "the field exists".

    So this one asks the question a signal has to answer: does any flag vary
    between one death and the next? A flag on ~100% of parts in ~100% of
    deaths is a property of being dead, not of how you died.
    """
    census, bodies = _damage_census(rows)
    if not bodies:
        return SKIP, "no death carried damaged_parts — fight something"

    stale = _stale(ctx.get("phase10"), "phase 10's body-damage capture")
    if stale:
        return stale

    constant, varying = {}, {}
    for flag, entry in census.items():
        coverage = entry["coverage"]
        mean = sum(coverage) / len(coverage)
        if entry["bodies"] / bodies >= NEAR_ALL and mean >= NEAR_ALL:
            constant[flag] = entry["bodies"]
        else:
            varying[flag] = (entry["bodies"], min(coverage), max(coverage))

    unexplained = sorted(f for f in constant if f not in KNOWN_CONSTANT_FLAGS)
    if unexplained:
        flag = unexplained[0]
        return FAIL, (
            f"{flag!r} is set on ~every part of ~every body "
            f"({constant[flag]}/{bodies} deaths) — it cannot separate a "
            "butchered llama from a spear death, so nothing may rank or "
            "narrate it. If this is DF's behaviour rather than a capture "
            "bug, add it to KNOWN_CONSTANT_FLAGS with the measurement"
        )

    if not varying and bodies < FEW_BODIES:
        return SKIP, (f"only {bodies} death(s), none with a wound to compare — "
                      "fight something")
    if not varying:
        return FAIL, (
            f"{len(constant)} damage flag(s) across {bodies} deaths and not "
            "one of them varies — damaged_parts is describing being dead, "
            "not how these creatures died"
        )

    best = max(varying, key=lambda f: varying[f][2] - varying[f][1])
    seen, low, high = varying[best]
    known = ", ".join(f"{f!r} ({KNOWN_CONSTANT_FLAGS[f]})"
                      for f in sorted(constant)) or "none"
    return PASS, (f"{len(varying)} of {len(census)} flags vary; widest is "
                  f"{best!r} on {seen}/{bodies} deaths, {low:.0%}-{high:.0%} "
                  f"of the body. Constant: {known}")


def _has_personal_name(payload):
    """Did DF give this unit a name, or only a species label?

    Duplicated from `curate._is_named_individual` rather than imported:
    `analysis/` must not depend on `bard/` (the dependency runs one way), and
    this file deliberately re-implements what it needs so it still works when
    the pipeline is the broken thing.

    DF writes a named unit as `Åleamena "Vigorsprings", Rodent Woman
    Spearman` and an anonymous one as a bare `Ibex (tame)`, so the comma or
    the quote is the marker.
    """
    name = payload.get("name")
    if not name:
        return False
    return "," in str(name) or '"' in str(name)


def check_hist_figure_id(rows, ctx):
    """Phase 12: the id a memorial slab is engraved with.

    A slab records a *historical figure* -- `item_slabst.topic` is a
    historical_figure ref -- while `unit_death` records a unit id. With no
    shared key, a tombstone can never be joined to the death it commemorates.

    This check is the one that has to be watched, because the failure is
    silent and unrecoverable. Resolving a unit to its histfig needs the
    running game, so a death logged without this field is unjoinable forever;
    no later pass over the log can rescue it, the way `dump-creature-raws`
    could rescue a bare `race` id. The fort kills dwarves continuously, so
    every session played with this broken is graves that never link.

    The failure arm keys on units DF gave a PERSONAL NAME, not on
    `is_citizen`. That is a correction, and worth recording: the first
    version of this check asked whether citizens died carrying no id, and
    **`is_citizen` is `False` on every death this project has ever logged** --
    624 of 624, including all 81 dwarves (see GOTCHAS). `dfhack.units
    .isCitizen()` describes a living member of the fort, and by `onUnitDeath`
    the unit is not one. So that arm could never fire: a check that cannot
    fail is not a check, which is the lesson this file's discrimination check
    exists to enforce and this shipped in violation of an hour later.

    A personal name is the discriminator that does work. DF names historical
    figures and leaves wildlife as bare species labels, and the real data
    splits cleanly on it: in the first session logged with this field, 3 of 3
    named individuals carried an id and 6 of 6 anonymous creatures did not.
    The claim is one-directional on purpose -- named implies histfig, while
    anonymous proves nothing, since two tame rabbits carried ids too.

    Anonymous animals are also exactly why the sentinel must not be written:
    a `-1` join key would match every one of them to every other.
    """
    deaths = of_type(rows, "unit_death")
    if not deaths:
        return SKIP, "nothing died this session"
    stale = _stale(ctx.get("phase12"), "phase 12's hist_figure_id")
    if stale:
        return stale

    def hf(payload):
        value = payload.get("hist_figure_id")
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    sentinels = [p for p in deaths if hf(p) == -1]
    if sentinels:
        return FAIL, (
            f"{len(sentinels)}/{len(deaths)} deaths wrote hist_figure_id as -1 "
            "rather than omitting it — DF's 'no historical figure' sentinel is "
            "being logged as a join key, and it would match every anonymous "
            "animal to every other one"
        )

    identified = [p for p in deaths if (hf(p) or -1) >= 0]
    named = [p for p in deaths if _has_personal_name(p)]
    named_with_id = [p for p in named if (hf(p) or -1) >= 0]

    if named and not named_with_id:
        return FAIL, (
            f"{len(named)} deaths of units with a personal name and not one "
            "carries a hist_figure_id — DF names historical figures, so the "
            "field is not being read. Those graves can never be joined to "
            f"their deaths, and it cannot be backfilled. e.g. "
            f"{named[0].get('name')!r}"
        )
    if not identified:
        return SKIP, (
            f"{len(deaths)} deaths, all of them anonymous wildlife — nothing "
            "that died was a historical figure, so this is untested. A dwarf "
            "or a named beast has to die"
        )

    sample = identified[0]
    return PASS, (f"{len(identified)}/{len(deaths)} deaths carry a "
                  f"hist_figure_id ({len(named_with_id)}/{len(named)} of the "
                  f"units DF gave a personal name); e.g. "
                  f"{sample.get('name')!r} → hf {hf(sample)}")


def check_memorial_slabs(rows, ctx):
    """Phase 13: does the cemetery sweep find erected memorial slabs?

    Two ways to get nothing, and they mean opposite things. A fort with no
    slabs built yet is a SKIP -- go engrave one. A fort with slabs that come
    back as shop signs or with no topic is a FAIL, because the filter is the
    only thing standing between a cemetery and a list of `Bone Carver Shop`
    signage: `slab_engraving_type` is mostly shop signs by count.
    """
    slabs = of_type(rows, "memorial_slab")
    if not slabs:
        stale = _stale(ctx.get("phase13"), "phase 13's cemetery sweep")
        if stale:
            return stale
        return SKIP, ("no memorial slab seen standing — engrave one at a "
                      "craftsdwarf's workshop and BUILD it (an engraved slab "
                      "in a stockpile is not a grave)")

    leaked = [p for p in slabs if p.get("engraving_type") != "Memorial"]
    if leaked:
        return FAIL, (
            f"{len(leaked)}/{len(slabs)} captured slabs are not Memorial "
            f"(e.g. {leaked[0].get('engraving_type')!r}) — the engraving_type "
            "filter leaked, and the cemetery will fill with shop signs"
        )
    topicless = [p for p in slabs if not isinstance(p.get("topic_hf_id"), int)]
    if topicless:
        return FAIL, (
            f"{len(topicless)}/{len(slabs)} memorial slabs carry no "
            "topic_hf_id — the stone names nobody, so no grave can ever be "
            "joined to a death"
        )
    named = [p for p in slabs if p.get("topic_name")]
    return PASS, (f"{len(slabs)} memorial slabs, {len(named)} naming a "
                  f"historical figure; e.g. {slabs[0].get('topic_name')!r}")


def check_engraving_has_text(rows, ctx):
    """Phase 13's genuine unknown: does `item_slabst.description` hold text?

    **Nothing in this project has ever seen one of these strings.**
    `art_description_of` reads that exact field, but only from
    `onItemCreated` behind `item.flags.artifact`, and ordinary memorial slabs
    are not artifacts -- so that path has never once fired on a real
    tombstone. There is no DFHack script that reads or writes it either.

    A FAIL here is not a bug in the traversal; it is the finding that the
    reading experience has no source and the cemetery needs a different one
    (composing a line from the histfig's name, race and death year, which
    are already on the payload). That is why this is its own check rather
    than folded into the one above: "the slab was captured" and "the slab
    says something" are different claims, and phase 10 is the standing
    lesson in what happens when a presence check stands in for a content
    one.
    """
    slabs = of_type(rows, "memorial_slab")
    if not slabs:
        return SKIP, "no memorial slab seen standing this session"
    with_text = [p for p in slabs if str(p.get("description") or "").strip()]
    if not with_text:
        return FAIL, (
            f"{len(slabs)} memorial slabs and not one carries a description "
            "— item_slabst.description is empty on erected slabs, so the "
            "engraved text is not the source for a tombstone and the "
            "cemetery must compose its lines from topic_name/died_year"
        )
    sample = str(with_text[0]["description"]).replace("\n", " ⏎ ")
    lines = max(len(str(p["description"]).splitlines()) for p in with_text)
    return PASS, (f"{len(with_text)}/{len(slabs)} stones carry text "
                  f"(longest is {lines} line(s)): {sample[:110]!r}")


def check_grave_joins_a_death(rows, ctx):
    """Phase 13's payoff, and the whole reason phase 12 shipped separately.

    Deliberately graded over the WHOLE FILE rather than the last session.
    Slabs re-emit every sitting but deaths do not, so a session-scoped join
    would report SKIP in nearly every real session -- the fort's dead are
    spread over its whole history. `hist_figure_id` and `unit_id` are
    world-global, so any death in the file is a legitimate candidate; this
    is not the vintage mistake, which was reading old sittings to grade new
    code. Here the old sittings ARE the population being joined to.

    **This number is a floor, not a ceiling.** One file is not one fort: a
    fort's history is routinely spread over several logs, and this tool
    grades the one it was pointed at. First real run reported 4 + 6 joins
    where `python -m bard --fort`, reading the fort's whole set of files,
    found 39 of 57. Believe the Bard for the count; believe this for whether
    the mechanism works at all.
    """
    slabs = of_type(rows, "memorial_slab")
    if not slabs:
        return SKIP, "no memorial slab seen standing this session"

    everything = ctx.get("all_rows") or rows
    by_hf, by_unit = set(), set()
    for payload in of_type(everything, "unit_death"):
        if isinstance(payload.get("hist_figure_id"), int):
            by_hf.add(payload["hist_figure_id"])
        if isinstance(payload.get("unit_id"), int):
            by_unit.add(payload["unit_id"])

    strong = [p for p in slabs if p.get("topic_hf_id") in by_hf]
    bridged = [p for p in slabs
               if p not in strong and p.get("topic_unit_id") in by_unit]
    if not strong and not bridged:
        return SKIP, (
            f"{len(slabs)} graves, none matching any of the "
            f"{len(by_hf)} deaths that carry a histfig id — these stones "
            "commemorate dwarves who died before the logger recorded one. "
            "Expected until someone dies AND is memorialised under "
            "logger_version 12+"
        )
    return PASS, (f"{len(strong)}/{len(slabs)} graves join their death on "
                  f"hist_figure_id, {len(bridged)} more via the "
                  f"historical_figure.unit_id bridge")


def check_commemoration_resolved(rows, ctx):
    """Phase 15 — did the commemoration vocabulary get written at all?

    The whole phase is unverifiable from here: nothing on this machine runs
    Lua, so `pytest` passing says only that Python renders the shape it was
    told to expect. This check is the other half of that contract.

    Graded on scenes that CARRY an event, not on all scenes — 47 of 57 on
    the real fort link no event and correctly get nothing. Reporting those
    as failures would bury the signal under expected silence.

    A SKIP is the honest common outcome: the fort must contain an artifact
    whose engraving commemorates something, and whose art_image chunk the
    sweep could reach.
    """
    stale = _stale(ctx.get("phase15"), "phase 15")
    if stale:
        return stale

    images = [p for p in of_type(rows, "artifact_image") if p.get("resolved")]
    if not images:
        return SKIP, "no scene resolved this session"

    with_event = [p for p in images if p.get("event_type")]
    if not with_event:
        return SKIP, (f"{len(images)} scenes read, none commemorating an "
                      "event — nothing for the resolvers to act on")

    named = [p for p in with_event
             if p.get("event_subject_name") or p.get("event_site_name")
             or p.get("event_object_name") or p.get("event_entity_name")]
    if not named:
        return FAIL, (
            f"{len(with_event)} scenes commemorate an event and NONE carries "
            "a resolved name. Either commemoration_into never ran, or every "
            "subtype present is unmapped. Check the console for "
            "'commemoration resolve failed' — a raise there is quiet in the "
            f"payload by design. Types seen: "
            f"{sorted({p['event_type'] for p in with_event})}"
        )

    kinds = sorted({p["event_type"] for p in named})
    return PASS, (f"{len(named)}/{len(with_event)} commemorations resolved a "
                  f"name; types: {', '.join(kinds)}")


def check_commemoration_joins_a_grave(rows, ctx):
    """Phase 15's payoff: an engraving commemorating someone the fort buried.

    Whole-file like `check_grave_joins_a_death`, and for the same reason —
    slabs re-emit every sitting, engravings are read once, and the two can
    easily land in different sessions. `event_subject_hf` and `topic_hf_id`
    are both world-global so any pairing in the file is legitimate.

    This is the check most likely to SKIP for a long time, and that is not a
    failure: it needs a fort that both memorialised a dwarf in stone AND
    holds an artifact whose engraving commemorates that same dwarf's death.
    Rare — and precisely why it is worth printing when it happens.
    """
    stale = _stale(ctx.get("phase15"), "phase 15")
    if stale:
        return stale

    everything = ctx.get("all_rows") or rows
    slab_hfs = {p["topic_hf_id"] for p in of_type(everything, "memorial_slab")
                if isinstance(p.get("topic_hf_id"), int)}
    if not slab_hfs:
        return SKIP, "no memorial slab seen standing in this log"

    subjects = [p for p in of_type(everything, "artifact_image")
                if isinstance(p.get("event_subject_hf"), int)]
    if not subjects:
        return SKIP, (f"{len(slab_hfs)} graves, but no engraving has recorded "
                      "the figure it commemorates yet")

    joined = [p for p in subjects if p["event_subject_hf"] in slab_hfs]
    if not joined:
        return SKIP, (
            f"{len(subjects)} engravings name the figure they commemorate and "
            f"{len(slab_hfs)} graves stand, but none is the same figure — "
            "expected until an artifact commemorates a dwarf this fort buried"
        )
    example = joined[0].get("event_subject_name") or joined[0]["event_subject_hf"]
    return PASS, (f"{len(joined)} engraving(s) commemorate a figure with a "
                  f"slab in this fort, e.g. {example!r}")


def check_commemoration_is_additive(rows, ctx):
    """The guarantee that old rows keep rendering: phase 15 must not have
    displaced `event_type`/`event_year`.

    Cheap, and it guards the one regression that would be invisible in the
    Bard — a scene whose commemoration vanished would simply print one
    sentence less, which reads as "this engraving commemorates nothing"
    rather than as a bug.
    """
    images = [p for p in of_type(rows, "artifact_image") if p.get("resolved")]
    if not images:
        return SKIP, "no scene resolved this session"

    # A row carrying any vocabulary field must also carry the two base
    # fields, since the vocabulary is only ever written inside the branch
    # that wrote them.
    enriched = [p for p in images if p.get("event_subject_name")
                or p.get("event_site_name") or p.get("event_object_name")]
    if not enriched:
        return SKIP, f"{len(images)} scenes, none enriched — nothing to check"

    broken = [p for p in enriched
              if not p.get("event_type") or p.get("event_year") is None]
    if broken:
        return FAIL, (f"{len(broken)}/{len(enriched)} enriched scenes lost "
                      "event_type or event_year — the additive guarantee "
                      "broke and every pre-phase-15 renderer is now wrong")
    return PASS, (f"{len(enriched)} enriched scenes all kept event_type and "
                  "event_year")


def check_slaughter_flag(rows, ctx):
    """flags2.slaughter is BUTCHERABLE — "marked FOR slaughter". The doubt was
    whether DF clears it once the animal is actually killed, in which case
    butchery detection would have to move to was_killed.

    **Only fort livestock can answer that**, and the first version of this
    check did not make the distinction: it asked "did an animal die unmarked"
    and called that a FAIL. A wild boar shot by a hunter is an animal that
    died unmarked, and it says nothing at all about the flag — it was never
    set, because a wild animal is not livestock waiting on a butcher.

    That is not hypothetical either. It reported FAIL on a real session whose
    only casualty was one wild boar, on a build where the flag was working
    perfectly. Measured across the same fort's whole 127-death history:

        fort livestock (civ_id != -1)   39    marked at death   29
        wildlife       (civ_id == -1)   70    marked at death    0

    The 0-of-70 is the control, and it is what makes wildlife useless as
    evidence rather than merely weak: a wild animal is never marked, so
    counting one as an unmarked butchery candidate can only ever manufacture
    a failure. The 29 settle the original question — **the flag does survive
    to the moment of death**, so classify_death stays on it.

    So the honest shape is: any marked death proves it; only a *deliberately
    killed* animal belonging to the fort can disprove it; everything else is
    a SKIP, because the fort never ran the experiment.
    """
    animals = [p for p in of_type(rows, "unit_death") if p.get("is_animal")]
    if not animals:
        return SKIP, "no animal died — butcher something to test this"
    stale = _stale(ctx["phase9"], "phase 9's slaughter flag")
    if stale:
        return stale

    marked = [p for p in animals if p.get("marked_for_slaughter")]
    if marked:
        return PASS, (f"{len(marked)}/{len(animals)} animal deaths still "
                      "marked at death — the flag survives butchery")

    # Livestock the fort killed on purpose: the only deaths that could show
    # the flag being cleared. civ_id is -1 for wildlife (df.unit.xml
    # civ_id, DF's "no civilization" sentinel), so an owned animal is one
    # the fort could have marked in the first place.
    candidates = [p for p in animals
                  if p.get("civ_id") not in (-1, None) and p.get("was_killed")
                  # DF sets was_killed on the starved too. Butchery is a death
                  # with no cause and no killer: 29 of 29 on the real fort.
                  and p.get("cause") in (None, "SLAUGHTER")
                  and not p.get("killer_race_name")]
    if not candidates:
        return SKIP, (f"{len(animals)} animal deaths, none of them fort "
                      "livestock killed on purpose — only wildlife/strays "
                      "died, which can never carry the flag. Butcher a "
                      "domestic animal to test this")
    return FAIL, (f"{len(candidates)} fort livestock killed on purpose, none "
                  "marked_for_slaughter — the flag is cleared before death "
                  "and classify_death must use was_killed instead")


def check_cause_source(rows, ctx):
    """Does the incident.death_cause fallback ever actually fire? Unknown
    when it was added; this is the measurement."""
    deaths = of_type(rows, "unit_death")
    if not deaths:
        return SKIP, "nothing died this session"
    sources = [p.get("cause_source") for p in deaths if p.get("cause_source")]
    if not sources:
        return SKIP, f"{len(deaths)} deaths, none with any recorded cause (normal — DF rarely names one)"
    from collections import Counter
    counts = Counter(sources)
    if "incident" in counts:
        return PASS, f"fallback fires: {dict(counts)}"
    return SKIP, f"only unit_counter so far: {dict(counts)} — fallback unproven, not disproven"


# ------------------------------------------------------------------
# Phase 16 -- the three censuses. All of this Lua has never executed, which is
# what these four checks are for. Each is written so that the failure mode it
# guards against cannot masquerade as an empty fort: a census that never ran
# and a census that ran and found nothing must not report the same thing.
# ------------------------------------------------------------------

def check_terrain_survey(rows, ctx):
    """One survey per session, with a READABLE biome, not an enum key.

    The caption comes from `df.biome_type.attrs[id].caption`, and that `attrs`
    table is the one call in this phase with no precedent in this project -- if
    it is wrong, `biome_type` is absent while `biome` (the enum key) is
    present, and the Overview silently declines to write its sentence. That
    degradation is deliberate, and it is invisible in the output, so it has to
    be visible here.
    """
    stale = _stale(ctx.get("phase16"), "phase 16's terrain survey")
    if stale:
        return stale
    surveys = of_type(rows, "fort_terrain")
    if not surveys:
        return FAIL, ("no fort_terrain -- the survey runs on the first daily "
                      "sweep, so a session over one in-game day should have "
                      "exactly one")
    regions = [r for s in surveys for r in (s.get("regions") or [])]
    if not regions:
        return FAIL, (f"{len(surveys)} surveys, none naming a region -- "
                      "getTileBiomeRgn resolved nothing at any sampled z")
    captioned = [r for r in regions if r.get("biome_type")]
    named = [r for r in regions
             if r.get("region_english") or r.get("region_name")]
    if not captioned:
        return FAIL, (f"{len(regions)} regions, none with a caption -- "
                      "df.biome_type.attrs[id].caption is not resolving, so "
                      "the Overview cannot name the biome")
    detail = (f"{len(surveys)} survey(s), {len(regions)} region(s), "
              f"{len(captioned)} captioned e.g. {captioned[0]['biome_type']!r}")
    if not named:
        return SKIP, (detail + " -- but no region NAME resolved; the "
                      "world_region index lookup may be wrong")
    return PASS, (detail
                  + f", {len(named)} named e.g. {named[0].get('region_english')!r}")


def check_citizen_census(rows, ctx):
    """Stress is logged raw, on DFHack's own scale, and agrees with the count.

    Two things count `dfhack.units.getCitizens()` -- this census and
    `population_change` -- so a disagreement means one of them is reading
    something else.

    The cutoffs are checked for SEVEN descending numbers starting at 50000,
    because `getStressCutoffs` returns a 0-BASED table and json.lua encodes
    numeric keys as an array (GOTCHAS): a six-element or shifted array is that
    gotcha's signature, and it would misfile every dwarf by one band while
    raising nothing anywhere.
    """
    stale = _stale(ctx.get("phase16"), "phase 16's citizen census")
    if stale:
        return stale
    censuses = of_type(rows, "citizen_census")
    if not censuses:
        return FAIL, ("no citizen_census -- it rides the daily sweep, so a "
                      "session over one in-game day should have one per day")
    newest = censuses[-1]
    cutoffs = newest.get("stress_cutoffs")
    if not isinstance(cutoffs, list) or len(cutoffs) != 7:
        return FAIL, (f"stress_cutoffs is {cutoffs!r} -- expected 7 descending "
                      "ints; a short array means the 0-based table shifted on "
                      "the way through json.lua")
    if cutoffs != sorted(cutoffs, reverse=True) or cutoffs[0] != 50000:
        return FAIL, f"stress_cutoffs is {cutoffs!r} -- not DFHack's own scale"
    stress = newest.get("stress") or []
    population = newest.get("population")
    soulless = newest.get("soulless") or 0
    if population is None:
        return FAIL, "citizen_census carries no population"
    if len(stress) + soulless != population:
        return FAIL, (f"{len(stress)} stress values + {soulless} soulless != "
                      f"population {population} -- the arrays and the count "
                      "disagree about who is a citizen")
    pops = [p.get("population") for p in of_type(rows, "population_change")
            if p.get("population") is not None]
    if pops and abs(pops[-1] - population) > 5:
        return FAIL, (f"census says {population} citizens, population_change "
                      f"last said {pops[-1]} -- two readings of getCitizens "
                      "should not diverge like that")
    if not stress:
        return SKIP, (f"{len(censuses)} censuses, but no citizen had a soul "
                      "to read")
    return PASS, (f"{len(censuses)} censuses, {population} citizens, stress "
                  f"{min(stress)}..{max(stress)}")


def check_level_activity(rows, ctx):
    """The sampler fired more than once a day, and something found the sky.

    `samples` is the whole point. If it is 1, the new 100-tick timer never ran
    and the daily sweep is sampling alone -- which still produces a
    plausible-looking table, biased to whatever time of day that sweep falls
    on, with nothing in the output to show it.

    `outside` is the other half: without one open-air sighting there is no
    surface, so every depth label in the section is absent.
    """
    stale = _stale(ctx.get("phase16"), "phase 16's level sampling")
    if stale:
        return stale
    flushes = of_type(rows, "level_activity")
    if not flushes:
        return FAIL, ("no level_activity -- the sampler flushes every 12 "
                      "passes (about one in-game day) and again at session end")
    full = [f for f in flushes if (f.get("samples") or 0) >= 12]
    if not full:
        best = max((f.get("samples") or 0) for f in flushes)
        return FAIL, (f"{len(flushes)} flushes, none with 12 passes (best "
                      f"{best}) -- the 100-tick timer is not running, so this "
                      "is a once-a-day sample biased to one time of day")
    outside = sum(sum(f.get("outside") or []) for f in flushes)
    levels = {z for f in flushes for z in (f.get("z") or [])}
    if not outside:
        return SKIP, (f"{len(flushes)} flushes over {len(levels)} levels, but "
                      "nobody was seen under open sky -- no depth can be "
                      "labelled; send a dwarf outdoors and re-run")
    return PASS, (f"{len(flushes)} flushes, {len(levels)} levels, {outside} "
                  "open-air sightings")


def check_level_sampling_is_cheap(rows, ctx):
    """The cost of the one thing here that runs twelve times an in-game day.

    IMPLEMENTED.md predicted "under 2 ms per pass", and a prediction is not a number.
    The Lua writes `sample_ms` per flush precisely so this can be graded
    rather than assumed -- the same lesson as the artifact sweep's
    unconditional first-sweep print (GOTCHAS: an instrument that can only ever
    report "nothing" agrees with every hypothesis of absence).
    """
    stale = _stale(ctx.get("phase16"), "phase 16's level sampling")
    if stale:
        return stale
    flushes = [f for f in of_type(rows, "level_activity")
               if f.get("sample_ms") is not None]
    if not flushes:
        return SKIP, "no level_activity carrying sample_ms"
    passes = sum(f.get("samples") or 0 for f in flushes)
    if not passes:
        return SKIP, "level_activity present but no passes counted"
    per_pass = sum(f["sample_ms"] for f in flushes) / passes
    if per_pass > 2:
        return FAIL, (f"{per_pass:.2f} ms per pass, twelve times an in-game "
                      "day, against a ~10 ms frame budget -- cut the rate or "
                      "stop calling getCitizens once per pass")
    return PASS, f"{per_pass:.2f} ms per pass over {passes} passes"


def check_elevation_offset(rows, ctx):
    """The survey carries `region_z`, so levels can be named as DF names them.

    The bug this exists for: `unit.pos.z` is a raw map index and DF's UI shows
    `z + region_z - 100` (DFHack prospector.cpp:654-655, aquifer.cpp:178-184).
    Without `region_z` in the log the offset is unrecoverable, and the Depths
    reported this fort's busiest level as 142 while the player's screen called
    it 13 -- a whole-table constant offset, with every total correct and
    nothing raised.

    Graded rather than trusted because the failure is invisible in the output:
    a raw index and an elevation are both just numbers, and only someone
    looking at their own fort can tell which they are being shown.
    """
    stale = _stale(ctx.get("phase17"), "phase 17's elevation offset")
    if stale:
        return stale
    surveys = of_type(rows, "fort_terrain")
    if not surveys:
        return SKIP, "no fort_terrain yet -- see the terrain check above"
    with_z = [s for s in surveys if s.get("region_z") is not None]
    if not with_z:
        return FAIL, ("fort_terrain carries no region_z, so every level in the "
                      "Depths is a raw map index the player has never seen")
    offset = int(with_z[-1]["region_z"]) - 100
    return PASS, (f"region_z {with_z[-1]['region_z']}, so elevation = z "
                  f"{offset:+d} (raw z 142 would read as {142 + offset})")


def check_module_split(rows, ctx):
    """Every module the phase-18 split created still reported in.

    The split moved the art, terrain and census code out of
    fortress-logger.lua into three reqscript modules. The failure it can
    cause is specific and quiet: a module loads fine, but one function was
    left `local`, so indexing it yields nil and the call raises **only when
    that code path runs**. The script keeps going, the session keeps
    logging, and exactly one subsystem goes silent.

    The per-subsystem checks above would each catch that -- except when they
    SKIP, which they do whenever the fort never exercised the feature. A
    refactor verified by a suite of SKIPs is not verified at all.

    This check exists because three of the four moved subsystems fire on
    TIMERS rather than on player action:

        fort_terrain     once per session, on the first daily sweep
        citizen_census   once per in-game day
        level_activity   every 12 sampling passes, and at session end

    None of those depend on what the player did, so for a session of any
    real length their absence is unambiguous -- a FAIL, never a SKIP. That
    is what makes this a real check on the refactor rather than a restatement
    of the phase-16 ones.

    The art module is the exception and is handled honestly: artifact_image
    only fires if the fort actually has a decorated artifact, so it is only
    held against the split when the same session proves artifacts exist.
    """
    stale = _stale(ctx.get("phase16"), "the phase-18 module split")
    if stale:
        return stale

    timed = {
        "terrain": ("fort_terrain", of_type(rows, "fort_terrain")),
        "census": ("citizen_census", of_type(rows, "citizen_census")),
        "census (levels)": ("level_activity", of_type(rows, "level_activity")),
    }
    silent = [f"{mod} -> no {event}" for mod, (event, found) in timed.items()
              if not found]
    if silent:
        return FAIL, ("a module went silent after the split: "
                      + "; ".join(silent)
                      + " -- these fire on timers, so the events are missing, "
                      "not merely unexercised. Check the DFHack console for "
                      "'attempt to call a nil value'")

    # Art: only judged when the fort proves it had something to say.
    made = of_type(rows, "artifact_creation")
    images = of_type(rows, "artifact_image")
    decorated = [a for a in made if a.get("improvements")]
    if images:
        art = f"art -> {len(images)} artifact_image"
    elif decorated:
        return FAIL, (f"{len(decorated)} decorated artifacts but no "
                      "artifact_image at all -- the art module's sweep is "
                      "not producing, which is what a nil export looks like")
    else:
        art = "art -> untested (no decorated artifact this session)"

    counts = ", ".join(f"{event} x{len(found)}"
                       for event, found in timed.values())
    return PASS, f"all timed modules reported ({counts}); {art}"


# ------------------------------------------------------------------
# Logger 18: phases 36b, 39 and 40.
# ------------------------------------------------------------------

def _too_old(ctx):
    return _stale(ctx.get("logger18"), "logger 18")


def check_captures_work(rows, ctx):
    """The logger's own check, and anything that broke later."""
    stale = _too_old(ctx)
    if stale:
        return stale
    failed = of_type(rows, "capture_failed")
    if failed:
        return FAIL, "; ".join(f"{p.get('capture')}: {p.get('error')}"
                               for p in failed)
    checked = of_type(rows, "logger_check")
    if not checked:
        return FAIL, "no logger_check: the script stopped while starting up"
    untested = checked[-1].get("untested") or []
    if untested:
        return PASS, (f"{len(checked[-1]['working'])} work; nothing to try "
                      + ", ".join(untested) + " on at load")
    return PASS, f"all {len(checked[-1]['working'])} work"


def check_save_is_signed(rows, ctx):
    stale = _too_old(ctx)
    if stale:
        return stale
    started = of_type(rows, "session_started")[-1]
    if not started.get("record_kept"):
        return FAIL, "DFHack would not keep the record in the save"
    if started.get("parent_session"):
        return PASS, f"goes on from sitting {started['parent_session']}"
    return SKIP, ("first signed sitting of this save: save, quit, load it again "
                  "and re-run this")


def check_the_parent_is_here(rows, ctx):
    """The record followed the save, and names a sitting we hold."""
    stale = _too_old(ctx)
    if stale:
        return stale
    started = of_type(ctx["all_rows"], "session_started")
    here = {p.get("session_id") for p in started}
    parents = [p["parent_session"] for p in started if p.get("parent_session")]
    if not parents:
        return SKIP, "no sitting goes on from another yet: load the save again"
    missing = [p for p in parents if p not in here]
    if missing:
        return SKIP, (f"{len(missing)} parent(s) not among this fort's logs: "
                      "moved or deleted files, or a save from another machine")
    return PASS, f"all {len(parents)} parents found"


def check_deaths_have_places(rows, ctx):
    stale = _too_old(ctx)
    if stale:
        return stale
    deaths = of_type(rows, "unit_death")
    if not deaths:
        return SKIP, "nothing died"
    placed = [p for p in deaths if p.get("z") is not None]
    if not placed:
        return FAIL, (f"none of {len(deaths)} deaths has a place: getPosition "
                      "does not answer inside onUnitDeath")
    return PASS, f"{len(placed)} of {len(deaths)} deaths have a place"


def check_weapons(rows, ctx):
    stale = _too_old(ctx)
    if stale:
        return stale
    armed = [p["weapon"] for p in of_type(rows, "unit_death")
             + of_type(rows, "death_record") if isinstance(p.get("weapon"), dict)]
    if not armed:
        return SKIP, "no death by a weapon: have a soldier kill something"
    names = sorted({w.get("name") or w.get("type") or "?" for w in armed})
    return PASS, f"{len(armed)}, among them " + ", ".join(names[:4])


def check_death_records(rows, ctx):
    stale = _too_old(ctx)
    if stale:
        return stale
    records = of_type(rows, "death_record")
    if not records:
        return SKIP, "the world filed no death here: a citizen has to die"
    figures = {p.get("hist_figure_id") for p in of_type(rows, "unit_death")}
    joined = [p for p in records if p.get("victim_hf") in figures]
    if not joined:
        # Somebody else's death at the site is no evidence against. Records
        # coming in while none of our own dead is among them is.
        if any(p.get("was_citizen") for p in of_type(rows, "unit_death")):
            return FAIL, (f"{len(records)} records and dead citizens, but no "
                          "record is of a death in this log")
        return SKIP, f"{len(records)} records, none of a death in this log"
    named = [p for p in joined if p.get("slayer_name")]
    return PASS, f"{len(joined)} joined to a death, {len(named)} name the slayer"


def check_lives(rows, ctx):
    stale = _too_old(ctx)
    if stale:
        return stale
    days = len(of_type(rows, "citizen_census"))
    lives = of_type(rows, "citizen_life")
    if not lives:
        if days >= 7:
            return FAIL, f"{days} days and not one citizen_life"
        return SKIP, "everyone is read once a week: play seven days"
    parts = {part: sum(1 for p in lives if p.get(part))
             for part in ("family", "bonds", "dreams", "memories")}
    found = ", ".join(f"{part} x{n}" for part, n in parts.items())
    if days >= 7 and not all(parts.values()):
        return SKIP, (f"{found}: a zero may be true of a young fort; look at "
                      "one dwarf's own page in the game and compare")
    return PASS, found


def check_wealth(rows, ctx):
    stale = _too_old(ctx)
    if stale:
        return stale
    totals = [p.get("total") for p in of_type(rows, "fort_wealth")]
    if not totals:
        return SKIP, "no day has passed"
    if not any(totals):
        return SKIP, "total is 0: DF has not counted yet, or this is not it"
    return PASS, (f"{totals[-1]:,} at the last count: compare with the wealth "
                  "on the game's own screen")


def check_ground(rows, ctx):
    """The map file says what the event says it says, and holds up no frame.

    No event is not a failure: a sitting can end before the scan does.
    """
    stale = _stale(ctx.get("logger19"), "logger 19")
    if stale:
        return stale
    scans = of_type(rows, "ground_scanned")
    if not scans:
        return SKIP, "no scan finished: stay in the fort for half a minute"
    scan = scans[-1]
    path = find_named(os.path.dirname(ctx["path"]), scan["file"])
    if not path:
        return SKIP, f"{scan['file']} is not beside the log any more"
    with open_log(path) as handle:
        first, *levels, last = [json.loads(line) for line in handle]
    if not last.get("done"):
        return FAIL, "the map has no last line, and was renamed all the same"
    event = [r for r in rows if r.get("event_type") == "ground_scanned"][-1]
    if (last.get("year"), last.get("tick")) != (event["year"], event["tick"]):
        return FAIL, "the map and its event disagree about when it was taken"
    tiles = seen = 0
    for level in levels:
        for run in level["runs"].split():
            code, _, count = run.partition("*")
            count = int(count or 1)
            tiles += count
            seen += count if code[0].isdigit() else 0
    whole = first["x"] * first["y"] * first["z"]
    if not tiles == whole == scan["tiles"]:
        return FAIL, f"{tiles} tiles in the file, {whole} on the map"
    if seen != scan["seen"]:
        return FAIL, f"{seen} explored in the file, {scan['seen']} when read"
    if not seen:
        return FAIL, "not one explored tile, in a fort that is being played"
    if scan["busy_ms"] / scan["frames"] > 10:
        return FAIL, (f"{scan['busy_ms'] / scan['frames']:.0f} ms a frame: "
                      "the player can feel that")
    return PASS, (f"{seen} of {tiles} tiles explored, "
                  f"{len(last['buildings'])} buildings; "
                  f"{scan['busy_ms'] / scan['frames']:.1f} ms a frame, "
                  f"at worst {scan['slowest_ms']}")


CHECKS = [
    ("Lua script ran at all",            check_script_ran),
    ("Phase 8 — UTF-8 on write",         check_utf8),
    ("Phase 7 — announcements captured", check_reports),
    ("Phase 8 — artifact improvements",  check_artifact_fields),
    ("Phase 8 — artifact_image fires",   check_artifact_image),
    ("Phase 11 — -1 id is no_image_id",  check_sentinel_ids_are_named_as_such),
    ("Phase 11 — deferred scene retry",  check_scene_retry),
    ("Phase 9 — autopsy present",        check_autopsy_present),
    ("Phase 9 — wounds + body part",     check_wounds_and_body_part),
    ("Phase 10 — damage discriminates",  check_damage_discriminates),
    ("Phase 12 — death carries a histfig", check_hist_figure_id),
    ("Phase 13 — memorial slabs found",   check_memorial_slabs),
    ("Phase 13 — the engraving has text", check_engraving_has_text),
    ("Phase 13 — a grave joins a death",  check_grave_joins_a_death),
    ("Phase 15 — commemoration resolved", check_commemoration_resolved),
    ("Phase 15 — engraving joins a grave", check_commemoration_joins_a_grave),
    ("Phase 15 — enrichment is additive", check_commemoration_is_additive),
    ("Phase 9 — slaughter mark at death", check_slaughter_flag),
    ("Phase 9 — incident cause fallback", check_cause_source),
    ("Phase 16 — terrain surveyed",       check_terrain_survey),
    ("Phase 16 — citizens censused",      check_citizen_census),
    ("Phase 16 — levels sampled 12x/day", check_level_activity),
    ("Phase 16 — sampling is cheap",      check_level_sampling_is_cheap),
    ("Phase 17 — levels carry elevations", check_elevation_offset),
    ("Phase 18 — split modules reported", check_module_split),
    ("Logger 18 — every capture works",   check_captures_work),
    ("Logger 18 — the save is signed",    check_save_is_signed),
    ("Logger 18 — parents are found",     check_the_parent_is_here),
    ("Logger 18 — deaths have places",    check_deaths_have_places),
    ("Logger 18 — weapons are named",     check_weapons),
    ("Logger 18 — the world's records",   check_death_records),
    ("Logger 18 — lives",                 check_lives),
    ("Logger 18 — wealth",                check_wealth),
    ("Logger 19 — the map is whole",      check_ground),
]


def _logs_in(directory):
    return [str(path) for path in session_files(directory)]


def newest_log(directory=None):
    found = _logs_in(directory or log_folder())
    return max(found, key=os.path.getmtime) if found else None


def _force_utf8_stdout():
    """Windows consoles default to cp1252, which cannot encode the arrows and
    accented DF names these details are full of.

    Found the hard way: the phase-12 check's PASS detail contains `→`, so on a
    real Windows console this script **raised UnicodeEncodeError partway down
    its own report** — every check after phase 10 simply never printed, and
    the traceback landed above the report in the scrollback where it read as
    unrelated noise. A verifier that silently stops halfway is worse than no
    verifier: the checks it never reached look like checks that passed.

    Same call and same reasoning as `bard/__main__._force_utf8_stdout`, which
    exists because ingest substitutes U+FFFD for DF's non-UTF-8 name bytes.
    """
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass  # not a real stream (piped/captured) -- nothing to reconfigure


def main(argv=None):
    _force_utf8_stdout()
    argv = list(sys.argv[1:] if argv is None else argv)
    positional = [a for a in argv if not a.startswith("-")]
    path = positional[0] if positional else newest_log()
    if not path or not os.path.exists(path):
        print("No session log found. Play a fort with the DFHack script "
              "running, or pass a path.", file=sys.stderr)
        return 2

    whole_file = "--whole-file" in argv
    rows, clean_utf8, scope = load(path, whole_file=whole_file)
    ctx = dict(vintage(rows), clean_utf8=clean_utf8, path=path)
    # A few claims are about the fort rather than about the sitting -- the
    # cemetery join is one, since slabs re-emit every sitting but the deaths
    # they commemorate are spread over the fort's whole history. Those checks
    # read `all_rows`; everything else stays scoped to the last session, which
    # is what makes "does the code that just ran work" answerable at all.
    ctx["all_rows"] = rows if whole_file else fort_rows(path)
    if ctx.get("version"):
        era = f"logger_version {ctx['version']}"
    elif ctx["phase9"] is True:
        era = "written by the current script (pre-version-stamp)"
    elif ctx["phase9"] is False:
        era = "PRE-phase-9 — an old log, most checks can't apply"
    else:
        era = "vintage unknown (no deaths to date it by)"
    print(f"Reading {path}\n"
          f"  scope:   {scope}\n"
          f"  vintage: {era}\n")

    width = max(len(name) for name, _ in CHECKS)
    tally = {PASS: 0, FAIL: 0, SKIP: 0}
    for name, check in CHECKS:
        try:
            status, detail = check(rows, ctx)
        except Exception as exc:  # a broken check must not hide the others
            status, detail = FAIL, f"check itself raised: {exc!r}"
        tally[status] += 1
        print(f"  [{status}] {name.ljust(width)}  {detail}")

    print(f"\n{tally[PASS]} passed, {tally[FAIL]} failed, {tally[SKIP]} not exercised.")
    if tally[FAIL]:
        print("\nFAIL means a phase's claim is contradicted by real data. "
              "See VERIFY.md for what each check is protecting.")
    elif tally[SKIP]:
        print("\nNothing is broken, but the SKIPped checks are still unproven. "
              "VERIFY.md says what to do in-game to exercise them.")
    return 1 if tally[FAIL] else 0


if __name__ == "__main__":
    sys.exit(main())
