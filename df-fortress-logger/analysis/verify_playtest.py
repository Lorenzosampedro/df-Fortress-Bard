"""Check a freshly-played session log against what each phase claimed.

    python -m analysis.verify_playtest            # newest log in logs/raw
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

import glob
import json
import os
import sys

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"

# Mirrors ingest._decode_log_line. Duplicated on purpose: this script has to
# work even if the ingestion pipeline is the thing that's broken.
def _decode(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp437")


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
    with open(path, "rb") as handle:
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
                "phase15": version >= 15,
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
            "phase15": False,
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
    """The one genuinely in doubt: flags2.slaughter is BUTCHERABLE, 'marked
    FOR slaughter'. DF may clear it once the animal is actually killed, in
    which case butchery detection has to move to was_killed."""
    animals = [p for p in of_type(rows, "unit_death") if p.get("is_animal")]
    if not animals:
        return SKIP, "no animal died — butcher something to test this"
    stale = _stale(ctx["phase9"], "phase 9's slaughter flag")
    if stale:
        return stale
    marked = [p for p in animals if p.get("marked_for_slaughter")]
    if marked:
        return PASS, f"{len(marked)}/{len(animals)} animal deaths still marked at death"
    return FAIL, (f"{len(animals)} animal deaths, none marked_for_slaughter — "
                  "if any were butchered, the flag is cleared before death and "
                  "classify_death must use was_killed instead")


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
]


def newest_log(directory="logs/raw"):
    found = glob.glob(os.path.join(directory, "*.jsonl"))
    return max(found, key=os.path.getmtime) if found else None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    positional = [a for a in argv if not a.startswith("-")]
    path = positional[0] if positional else newest_log()
    if not path or not os.path.exists(path):
        print("No session log found. Play a fort with the DFHack script "
              "running, or pass a path.", file=sys.stderr)
        return 2

    whole_file = "--whole-file" in argv
    rows, clean_utf8, scope = load(path, whole_file=whole_file)
    ctx = dict(vintage(rows), clean_utf8=clean_utf8)
    # A few claims are about the fort rather than about the sitting -- the
    # cemetery join is one, since slabs re-emit every sitting but the deaths
    # they commemorate are spread over the fort's whole history. Those checks
    # read `all_rows`; everything else stays scoped to the last session, which
    # is what makes "does the code that just ran work" answerable at all.
    ctx["all_rows"] = rows if whole_file else load(path, whole_file=True)[0]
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
