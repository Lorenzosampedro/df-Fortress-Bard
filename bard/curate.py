"""Mode (a) -- the curated event log ("liner notes").

Turns a session's raw event timeline into readable, chronological prose.
Curated, not a dump: a real session is ~75% combat spam, and a wall of
"the militia commander hacks the wrestler in the left upper leg" is not a
story. The rules for what survives are documented in IMPLEMENTED.md (phase 5).

Two things keep this extensible rather than a fixed list, per IMPLEMENTED.md's
"built to grow" principle:

1. FORMATTERS -- one function per event type, looked up by name (same
   pattern as schema.EVENT_PARSERS). Adding an event type to the story is
   adding one entry here. Anything unregistered is simply not narrated.
2. Aggregators -- pre-passes that collapse high-volume event types into
   summaries before formatting (migrant waves, battles, population).
   These exist because some events are only interesting in bulk.

A useful thing to know when reading the formatters: DF already writes
prose for report-based events -- `payload["text"]` is the exact sentence
the game showed the player. Where that exists it's used verbatim; there's
no improving on the game's own voice. Only events built from struct
fields (deaths, arrivals, artifacts, population) need composing here.
"""

import bisect
import re

from analysis import schema
from analysis.fort_views import (
    build_report_attribution,
    build_unit_names,
)
from analysis.ingest import (
    BRANCH_ABANDONED,
    TICKS_PER_YEAR,
    classify_arrival,
)
from bard import phrasing

# Prefixes entries from a playthrough that a later reload discarded, so a
# history the world does not remember can never be mistaken for the one it
# does. Joins ⚔ (combat), ⚑ (sparring) and ◆ (population) as a line marker.
UNREMEMBERED_MARKER = "✧"

# Fortress mode runs 1200 ticks per day (403,200 ticks / 336 days).
TICKS_PER_DAY = 1200

# Migrants in one wave don't arrive on the same tick -- real logs show a
# wave trickling in over several hundred ticks (~100 apart). Anything
# within a day of the previous arrival is treated as the same wave.
WAVE_WINDOW_TICKS = TICKS_PER_DAY

# A death is attributed to the last blow struck within this many ticks
# before it. A proxy, not ground truth: combat reports and death events
# aren't linked by unit id, so this correlates them by time alone.
#
# Read it as "the last blow before the death", NOT "any blow near a death".
# The difference is the whole ballgame during a siege: in a real 351-death
# fort the median gap between deaths mid-fight is ~92 ticks, shorter than
# this window, so "any blow near a death" matched 3300 of 3834 strikes and
# quoted essentially the entire log.
KILLING_BLOW_WINDOW_TICKS = 100

# Even one-blow-per-death is too many to quote when a siege kills hundreds,
# so each battle contributes at most this many quoted blows, chosen by how
# decisive the wound sounds. A bound, not a filter: the count in the battle
# summary still accounts for every blow struck.
MAX_QUOTED_BLOWS_PER_BATTLE = 3

# How many combatant pairings the battle roster names before summarising
# the remainder as "and N other pairings".
MAX_COMBATANT_PAIRS = 6

# Combat separated by more than a day is a separate fight.
BATTLE_GAP_TICKS = TICKS_PER_DAY

# Deaths further apart than this belong to different events, and shouldn't
# be summed into one line. Matched to BATTLE_GAP_TICKS because the runs
# worth collapsing are almost always one siege's worth of casualties.
DEATH_RUN_GAP_TICKS = TICKS_PER_DAY

SEASON_ORDER = {"spring": 0, "summer": 1, "autumn": 2, "winter": 3}

COMBAT_EVENTS = ("combat_strike", "combat_grab_tear", "ambush")

# Used only to scope which events belong to a session, never narrated.
SCOPING_EVENTS = ("session_started", "session_ended", "bard_requested")

# Bookkeeping rather than story: the unit_id -> report_ids mapping the Lua
# script snapshots so combat reports can be joined to the units in them.
# Skipped explicitly rather than by falling through FORMATTERS, so it reads
# as a decision instead of an oversight -- and excluded from the event count
# in summarize(), since "1,400 events happened" shouldn't count bookkeeping.
#
# The censuses belong here for the same reason and one extra: they describe
# what the fort IS rather than what happened in it, so they are not story at
# any scale, and they fire on a timer -- two a day for citizen_census and
# level_activity together. Counted, a six-year fort would report ~4,400 extra
# "events" that are the logger looking at itself. `memorial_slab` was already
# being counted that way (it was skipped for lack of a formatter, which is a
# different thing from being excluded on purpose) and is corrected here.
DATA_EVENTS = ("report_attribution", "memorial_slab", "fort_terrain",
               "citizen_census", "level_activity",
               # Logger 18. The logger on itself, then the fort's state again.
               "logger_check", "capture_failed", "citizen_life",
               "death_record", "fort_wealth",
               # One a game may see in a year, and a story when it comes; it
               # waits here until a real one shows what DF calls a title.
               "writing")

# Stress warnings recur for the same unhappy dwarf, so they're collapsed
# into runs rather than printed one per warning. A week, because stress
# builds over a season and a per-day window would split one bad winter into
# a dozen lines.
STRESS_RUN_GAP_TICKS = TICKS_PER_DAY * 7

# The same death, told twice.
#
# Since phase 7 the logger captures DF's own death ANNOUNCEMENTS as well as
# the `unit_death` events from eventful.onUnitDeath. They describe the same
# deaths, so narrating both would print every casualty twice. `unit_death`
# wins: it carries unit_id, cause, killer and race as struct fields, which
# is what _aggregate_deaths groups on and what the survival analysis keys
# on -- the announcement is only the prose version of a fact already held.
#
# The gap this leaves is a death DF announces but onUnitDeath misses. None
# has been observed, and a death arriving only as prose would be unusable
# for the survival table anyway.
DUPLICATE_EVENTS = ("citizen_death", "pet_death")

# Real events, captured on purpose, deliberately not narrated.
#
# Phase 7 made the logger record all 357 announcement categories instead of
# 33, which means the choice of what belongs in a story now lives here.
# Everything below was seen in a real fort's census and rejected with a
# reason -- listed explicitly, because "not in FORMATTERS" is exactly the
# silent omission that hid 324 categories for four phases.
NOISE_EVENTS = (
    # 961 of 10,000 reports in one fort. "Urist cancels Store Item: item
    # inaccessible" is a fact about pathing, not about the fortress.
    "cancel_job",
    # Routine production and mining chatter.
    "quota_filled",
    "struck_mineral",
    "nothing_to_catch_in_water",
    "construction_suspended",
    "linkage_suspended",
    # render() already groups the account under season headings, so a
    # "it is now summer" line would restate its own heading.
    "season_spring", "season_summer", "season_autumn", "season_winter",
    "current_weather",
    "weather_becomes_clear", "weather_becomes_rain", "weather_becomes_snow",
)

# Blow-by-blow mechanics -- 87% of a fort's reports. Not narrated
# individually, and deliberately NOT added to COMBAT_EVENTS either: the
# battle summary counts "blows struck", and folding dodges and parries into
# that count would change what every existing battle line claims. Feeding
# them to the combat aggregator to enrich rosters and attribution coverage
# is worth doing on its own evidence, separately from this phase.
COMBAT_DETAIL_EVENTS = (
    "combat_block", "combat_dodge", "combat_parry", "combat_jump_dodge_strike",
    "combat_start_charge", "combat_surprise_charge", "combat_charge_collision",
    "combat_charge_attacker_bounce_back", "combat_charge_attacker_tumbles",
    "combat_charge_defender_knocked_over", "combat_charge_defender_tumbles",
    "combat_charge_tangle_together", "combat_charge_tangle_tumble",
    "combat_wrestle_catch_attack", "combat_wrestle_lock",
    "combat_wrestle_release_grip", "combat_wrestle_release_latch",
    "combat_wrestle_release_lock", "combat_wrestle_throw",
    "combat_event_enraged", "combat_event_winded", "combat_event_latch_general",
    "stand_up", "not_stunned", "mat_breath", "break_grip", "fall_over",
    "unit_projectile_slam", "item_attachment", "lose_emotion", "exhaustion",
    "caught_in_flames",
)


class Entry:
    """One line of the finished account."""

    __slots__ = ("absolute_tick", "year", "season", "text", "kind")

    def __init__(self, absolute_tick, year, season, text, kind):
        self.absolute_tick = absolute_tick
        self.year = year
        self.season = season
        self.text = text
        self.kind = kind


# ------------------------------------------------------------------
# Formatters -- one per event type. Return a string, or None to skip.
# ------------------------------------------------------------------

def _fmt_report_text(payload):
    """For event types DF already wrote a sentence for."""
    text = payload.get("text")
    return text.strip() if text else None


# DF's causes as verb phrases, so the sentence reads as English rather than
# as an enum. "Sodel drowned" / "Tosid was crushed by a cavein", not "died
# of DROWN" / "died of cavein" -- which is what a bare lowercased enum name
# produced.
#
# Taken from DFHack's own DEATH_TYPES table in gui/unit-info-viewer.lua,
# which is the canonical phrasing its UI shows, rather than invented here.
# Entries that table renders as "experienced death by X" are dropped: those
# are placeholders for causes nobody has written prose for, and falling
# through to the generic "died of x" below reads better than repeating
# DFHack's stopgap. The handful of enum values its table doesn't reach at all
# (LEAPT_FROM_HEIGHT, DROWN_SELF, EXECUTION_GENERIC) fall through the same way.
CAUSE_PHRASES = {
    "OLD_AGE": "died of old age",
    "HUNGER": "starved to death",
    "THIRST": "died of dehydration",
    "SHOT": "was shot and killed",
    "BLEED": "bled to death",
    "DROWN": "drowned",
    "SUFFOCATE": "suffocated",
    "STRUCK_DOWN": "was struck down",
    "SCUTTLE": "was scuttled",
    "COLLISION": "didn't survive a collision",
    "MAGMA": "took a magma bath",
    "MAGMA_MIST": "took a magma shower",
    "DRAGONFIRE": "was incinerated by dragon fire",
    "FIRE": "was killed by fire",
    "CAVEIN": "was crushed by a cave-in",
    "DRAWBRIDGE": "was smashed by a drawbridge",
    "FALLING_ROCKS": "was killed by falling rocks",
    "MURDER": "was murdered",
    "TRAP": "was killed by a trap",
    "VANISH": "vanished",
    "HEAT": "suffered heat stroke",
    "COLD": "died of hypothermia",
    "ENCASE_ICE": "was preserved in ice",
    "BEHEAD": "became headless",
    "CRUCIFY": "was crucified",
    "LEAVE_OUT_IN_AIR": "choked on air",
    "MELT": "melted",
    "INFECTION": "succumbed to infection",
    "SCARE": "was scared to death",
    "DRAIN_BLOOD": "was drained of blood",
    "VEHICLE": "became roadkill",
    "FALLING_OBJECT": "was killed by a falling object",
    "MEMORIALIZE": "was put to rest with a memorial",
}


# Damage flags in descending severity, with the word for each. Ordered, not
# a plain dict: a part carrying both `bone_loss` and `muscle_loss` is
# "shattered", and picking whichever flag happened to be listed first would
# report a mangled arm as a bruised one. Ranking lives here rather than in
# the Lua so it can be re-argued against logs already on disk.
#
# `skin_damage` and bare `muscle_damage` are deliberately absent: they are
# bruising, every sparring session produces them, and including them would
# have every soldier reading as mortally wounded.
#
# `missing` is absent for a stronger reason: it carries no information at
# all. Measured on the Dangledmines log, it is set on EVERY part of EVERY
# body -- 89 of 89 on each dwarf, 50 of 50 on each olm man, 43 of 43 on each
# llama, 4,692 flags across 78 deaths with not one exception. Whatever
# `body_part_status.missing` means on a corpse, it does not mean "severed",
# and ranked first it made a butchered llama and a dwarf hacked apart by an
# olm man render the identical sentence. Dropping it takes the fort's 78
# damaged deaths from one phrasing to 37; `bone_loss` alone ranges 0-76
# parts and varies *within* a species, which is what a signal looks like.
_INJURY_SEVERITY = (
    ("bone_loss", "shattered"),
    ("spilled_guts", "torn open"),
    ("organ_loss", "destroyed"),
    ("bone_damage", "fractured"),
    ("motor_nerve_severed", "crippled"),
    ("sensory_nerve_severed", "deadened"),
    ("organ_damage", "damaged"),
    ("muscle_loss", "mangled"),
)

# Two is enough to carry the image. A creature crushed by a cave-in has
# damage on nearly every part, and listing eighteen of them is an inventory
# rather than a sentence.
MAX_INJURIES_NAMED = 2

# DF causes that mean "something killed this", as opposed to naming a
# circumstance. The distinction decides whether the body's damage is allowed
# into the sentence.
#
# The injury clause used to be gated on there being NO recorded cause at
# all, on the reasoning that appending "the head shattered" to "drowned"
# describes an unrelated old injury as though it were the cause. That
# reasoning is right for a circumstance and wrong for a killing: BLEED and
# STRUCK_DOWN are DF saying somebody did this, not DF saying what the body
# looked like. Measured on Dangledmines, the old gate suppressed the clause
# on 62 of 78 damaged deaths and let it through on 16 -- all of them
# butchered llamas carrying no flag but `missing`. So the clause rendered on
# nothing, which is why phase 10's sample output was never contradicted by
# real output: there wasn't any.
#
# Everything absent from this set stays silent on purpose. DROWN, CAVEIN,
# OLD_AGE, HUNGER, FIRE, COLD and the rest name a circumstance, and
# body_part_status is cumulative -- a veteran drowns carrying every wound he
# ever survived.
_VIOLENT_CAUSES = frozenset({
    "STRUCK_DOWN", "BLEED", "SHOT", "MURDER", "TRAP",
})


# The floor a body has to clear before the account describes it at all.
#
# Ranking always yields *something* -- the worst flag present, however mild
# -- which produced real lines like "Domas Athelmuzish, Peasant bled to
# death, slain by a olm man — the fourth finger, right hand fractured and
# the first toe, right foot fractured". Every word of that is true, and it
# implies a fractured finger is what the dwarf died showing. Two of the 56
# rendering deaths read that way; both are dropped by requiring catastrophic
# tissue loss somewhere on the body before the clause is written at all.
#
# The floor gates the CLAUSE, not the phrases in it. Once a body clears it,
# a lesser second injury is still worth naming: "the upper spine destroyed
# and the right upper arm fractured" reads as a real account of a corpse.
_SEVERE_FLAGS = frozenset({"bone_loss", "spilled_guts", "organ_loss"})

# Above this share of the body, naming parts stops being a description.
#
# Three dwarves died with `bone_loss` on 76 of their 89 parts and rendered
# identically as "the right and left upper arms shattered and the right and
# left lower arms shattered" -- two arms standing in for a body broken
# almost everywhere. At that point any two parts are an arbitrary sample,
# and the sentence badly understates what the corpse showed.
#
# 0.6 is not tuned to a target. The 54 real deaths that clear _SEVERE_FLAGS
# fall into two clumps with an empty band between them: twelve sit at
# 0.82-1.00 of the body, and the next one down is 0.46. Anything in that gap
# gives the same split, so the threshold is reading a real shape in the data
# rather than being fitted to it -- and "more than half the body" is a line
# that can be stated in words, which is the test of whether it is arbitrary.
PERVASIVE_DAMAGE_FRACTION = 0.6

# Body-part plurals the general _pluralize gets wrong. DF's body plans use
# very few irregulars; these are the ones that reach a merged phrase.
_IRREGULAR_PART_PLURALS = {"foot": "feet", "tooth": "teeth"}

_SIDES = ("right", "left")


def _split_side(part):
    """(side, word position, the rest of the name) for a part that names a
    side, or None. "right upper arm" -> ("right", 0, ("upper", "arm"))."""
    words = str(part).split()
    for position, word in enumerate(words):
        if word in _SIDES:
            return word, position, tuple(words[:position] + words[position + 1:])
    return None


def _both_sides(part, position):
    """"right upper arm" -> "right and left upper arms"."""
    words = str(part).split()
    words[position] = "right and left"
    last = words[-1]
    words[-1] = _IRREGULAR_PART_PLURALS.get(last, phrasing.pluralize(last))
    return " ".join(words)


def _merge_symmetric(ranked):
    """Collapse a left/right pair carrying the same injury into one phrase.

    DF's body plans are symmetric and a blow that shatters one arm usually
    shatters its twin, so the two-injury cap kept spending both slots on one
    limb: "the right upper arm shattered and the left upper arm shattered"
    was 9 of 78 real deaths, plus the eyes, the lower arms and the front
    legs. Merging first means the cap names four parts instead of two.

    Only merges parts that differ by NOTHING but the side word, so "the
    fifth toe, right front foot" and "the fourth toe, left rear foot" stay
    two separate injuries -- they are.
    """
    out = []
    slots = {}
    for rank, word, part in ranked:
        split = _split_side(part)
        if split is None:
            out.append((rank, word, part))
            continue
        side, position, rest = split
        key = (rank, word, position, rest)
        if key in slots:
            index, seen = slots[key]
            if side not in seen:
                seen.add(side)
                out[index] = (rank, word, _both_sides(part, position))
            continue
        slots[key] = (len(out), {side})
        out.append((rank, word, part))
    return out


def _injury_phrases(damaged_parts):
    """"the head shattered", worst first, at most MAX_INJURIES_NAMED.

    Empty unless the body cleared _SEVERE_FLAGS somewhere -- see there.
    """
    ranked = []
    # Every part of the body appears in damaged_parts, because `missing` is
    # set on all of them -- so body_parts is the creature's whole part count
    # and severe_parts/body_parts is the share of the body destroyed. If a
    # DF update ever stops setting `missing` universally the denominator
    # quietly becomes "parts with any damage", which would make the fraction
    # mean something else; verify_playtest.py's discrimination check on
    # `missing` is what would notice.
    body_parts = 0
    severe_parts = 0
    severe_words = {}
    for entry in damaged_parts or []:
        if not isinstance(entry, dict):
            continue
        part = entry.get("part")
        flags = entry.get("flags") or []
        if not part or not isinstance(flags, (list, tuple)):
            continue

        body_parts += 1
        for rank, (flag, word) in enumerate(_INJURY_SEVERITY):
            if flag not in flags:
                continue
            ranked.append((rank, word, str(part)))
            # Every _SEVERE_FLAGS member outranks every other flag, so a
            # part carrying one always breaks here on it -- which means
            # `word` is exactly what the part list would have called this
            # part, and the summary below can be built from the same words.
            if flag in _SEVERE_FLAGS:
                severe_parts += 1
                severe_words[word] = severe_words.get(word, 0) + 1
            break

    if not severe_parts:
        return []

    # Broken almost everywhere: naming two parts would be an arbitrary
    # sample of a body that no longer has undamaged parts to choose from.
    #
    # Both conditions, and the second is not belt-and-braces. The fraction
    # relies on damaged_parts holding the WHOLE body, which is true only
    # because `missing` is set on every part -- an accident of DF's
    # behaviour, and the opposite of what the field name suggests (phase
    # 10's own spec sketched a payload listing two damaged parts and
    # nothing else). If that ever changed, a creature with two shattered
    # arms would be 2/2 of its listed parts and read "most of the body
    # shattered". Requiring more severe parts than the account could have
    # named anyway makes the summary impossible to reach by that route,
    # and says the same thing in plain words: if they would all fit in the
    # sentence, put them in the sentence.
    if (severe_parts > MAX_INJURIES_NAMED
            and severe_parts / body_parts > PERVASIVE_DAMAGE_FRACTION):
        worst = max(severe_words.items(), key=lambda item: item[1])[0]
        return [f"most of the body {worst}"]

    merged = _merge_symmetric(ranked)
    merged.sort(key=lambda item: item[0])
    return [f"the {part} {word}"
            for _rank, word, part in merged[:MAX_INJURIES_NAMED]]


def _fmt_unit_death(payload):
    token = schema.classify_death(payload)

    # Butchery reads as a different kind of sentence -- nobody "died of
    # butchery", and a slaughtered llama is a fort decision rather than a
    # misfortune. DF records no incident, no killer and no announcement for
    # it, so without this it landed in the account as a bare "Llama (tame)
    # died." alongside the goblin ambush victims.
    if token == "butchered":
        return f"{phrasing.who(payload)} was slaughtered."

    # Inferred from the body, not named by DF -- but stated plainly, because
    # counters2.stored_fat's own df-structures comment ("hunger leads to
    # death only when 0") makes it as solid as a recorded cause. Without
    # this the chart said "starvation" while the account beside it said only
    # "Kadol Rimtar, Peasant died." -- exactly the drift the shared
    # classifier exists to prevent.
    if token == "starvation":
        return f"{phrasing.who(payload)} starved to death."

    # _present, not plain truthiness: a NaN cause off a dataframe row is
    # truthy and stringifies to "nan", which reads out as "died of nan".
    raw_cause = payload.get("cause") if schema._present(payload.get("cause")) else None
    phrase = CAUSE_PHRASES.get(str(raw_cause).upper()) if raw_cause else None
    if phrase:
        line = f"{phrasing.who(payload)} {phrase}"
    else:
        line = f"{phrasing.who(payload)} died"
        cause = phrasing.readable_cause(raw_cause)
        if cause:
            line += f" of {cause}"
    killer = phrasing.race_label(payload, prefix="killer_race_")
    if killer:
        line += f", slain by {phrasing.article(killer)} {killer}"

    # What the body showed -- said only where DF named a killing rather than
    # a circumstance. See _VIOLENT_CAUSES for why that is the line, and why
    # "no cause at all" belongs on the same side of it: an unexplained death
    # is exactly the one the body has to speak for.
    violent = raw_cause is None or str(raw_cause).upper() in _VIOLENT_CAUSES
    autopsy = payload.get("autopsy")
    if isinstance(autopsy, dict) and violent:
        injuries = _injury_phrases(autopsy.get("damaged_parts"))
        if injuries:
            line += f" — {phrasing.join(injuries)}"
    return line + "."


# One clause per decoration, keyed by the improvement_type enum name the
# Lua script logs. This is the half of the job DF does inside its own item
# sheet -- it turns the same structured facts into "This object menaces with
# spikes of steel". The prose is generated on demand into a UI buffer and
# can't be read from an event hook (see fortress-logger.lua's note on
# improvements_of), so the facts come across structured and the sentence is
# composed here. That also means the phrasing below can be rewritten any
# time without replaying a fort -- the log holds the facts, not the wording.
#
# Participial form ("encircled", not "it is encircled") so several chain
# cleanly off one "Made of steel, ...".
# ART_IMAGE is deliberately absent: the engraved scene is far richer than a
# clause and gets its own artifact_image event and formatter.
_IMPROVEMENT_CLAUSES = {
    "BANDS": "encircled with bands of {material}",
    "SPIKES": "menacing with spikes of {material}",
    "COVERED": "encrusted with {material}",
    "RINGS_HANGING": "hung with rings of {material}",
    "THREAD": "threaded with {material}",
    "CLOTH": "covered in {material}",
    "SEWN_IMAGE": "sewn with an image in {material}",
    "ILLUSTRATION": "illustrated in {material}",
    "INSTRUMENT_PIECE": "fitted with pieces of {material}",
    "COLORATION": "colored with {material}",
    "WRITING": "inscribed with writing",
    "PAGES": "bound with pages",
    "IMAGE_SET": "set with images",
}


def _improvement_clauses(improvements):
    """Decoration clauses, in the order DF stored them, without repeats.

    DF routinely records several improvements of the same type and material
    on one item (three separate bands of the same cloth). Listing each would
    read as a stutter -- "encircled with bands of pig tail cloth, encircled
    with bands of pig tail cloth" -- so identical clauses collapse to one.
    Same type in DIFFERENT materials stays separate: that's a real detail.
    """
    clauses = []
    for improvement in improvements or []:
        if not isinstance(improvement, dict):
            continue
        template = _IMPROVEMENT_CLAUSES.get(improvement.get("type"))
        if template is None:
            # ITEMSPECIFIC names the part it added (a handle, rollers); every
            # other unmapped type is either ART_IMAGE or something a future
            # DF version introduced, and is better skipped than guessed at.
            if improvement.get("type") != "ITEMSPECIFIC":
                continue
            part = str(improvement.get("specific_type") or "part").lower()
            template = f"fitted with a {part.replace('_', ' ')}"
            if improvement.get("material"):
                template += " of {material}"
        material = improvement.get("material")
        if "{material}" in template and not material:
            continue  # a clause naming a material it doesn't have says nothing
        clause = template.format(material=material)
        if clause not in clauses:
            clauses.append(clause)
    return clauses


def _fmt_artifact_creation(payload):
    description = payload.get("description")
    if not description:
        description = f"an artifact ({payload.get('item_type', 'unknown')})"
    line = f"⚒ {description} was completed"
    quality = payload.get("quality")
    if quality is not None:
        line += f" (quality {quality})"
    line += "."

    # The material and decorations, which used to be missing entirely:
    # getReadableDescription short-circuits to the artifact's NAME and never
    # reaches the decorated item description, so every artifact logged before
    # phase 8 has a name and nothing else. Old rows simply have neither key
    # and fall through to the bare line above.
    material = payload.get("material")
    clauses = _improvement_clauses(payload.get("improvements"))
    if material and clauses:
        line += f" Made of {material}, {phrasing.join(clauses)}."
    elif material:
        line += f" Made of {material}."
    elif clauses:
        line += f" It is {phrasing.join(clauses)}."

    # Prose DF wrote and stored rather than generating on demand -- statues,
    # figurines and slabs carry it as a plain string field. A slab's is its
    # engraved memorial, which is the whole point of the object.
    art_description = payload.get("art_description")
    if art_description:
        art_description = str(art_description).strip().rstrip(".")
        if art_description:
            line += f" {art_description[0].upper()}{art_description[1:]}."
    return line


# history_event_type names an art image can commemorate, as prose. Only the
# ones that plausibly show up on an engraving -- an unmapped type prints
# nothing rather than a lowercased enum name (see _fmt_artifact_image).
_HISTORY_EVENT_PHRASES = {
    "HIST_FIGURE_DIED": "a death",
    "HIST_FIGURE_WOUNDED": "a wounding",
    "HIST_FIGURE_ABDUCTED": "an abduction",
    "HIST_FIGURE_NEW_PET": "the taming of a beast",
    "HIST_FIGURE_REACH_SUMMIT": "an ascent",
    "CREATURE_DEVOURED": "a devouring",
    "CREATED_SITE": "the founding of a settlement",
    "ENTITY_CREATED": "the founding of a civilization",
    "WAR_ATTACKED_SITE": "an attack on a settlement",
    "WAR_DESTROYED_SITE": "the destruction of a settlement",
    "ITEM_STOLEN": "a theft",
    "PERFORMANCE": "a performance",
    # Added with phase 15, and they improve OLD logs too: these three types
    # account for 6 of the 10 event-carrying scenes on the real fort and had
    # no entry here, so every one of them rendered as the bare "an event of
    # the year 110". They are the unnamed fallbacks now -- a log written by
    # a phase-15 logger names the artifact and the maker instead.
    "ARTIFACT_CREATED": "the making of an artifact",
    "MASTERPIECE_CREATED_ITEM": "the making of a masterwork",
    "ADD_HF_ENTITY_LINK": "a figure joining a civilization",
}


# A period followed by whitespace and a lowercase word, inside one of DF's
def _commemoration_phrase(payload):
    """What the engraving commemorates, named wherever the log can name it.

    **This is not primarily about naming people, and measuring it is what
    showed that.** The art image's own `elements` already carry the names --
    the death below renders `['Geshud Relicecru', 'Tulon Lancedorgans']`
    without any of these fields. What the history event adds is the thing an
    unordered cast list cannot express: *who did what to whom*.

    Which is a real reversal for this module. `_fmt_artifact_image` joins
    elements and properties with an em-dash precisely BECAUSE properties
    relate elements by index and this project refuses to guess which acts on
    which. `event_subject_hf`/`event_actor_hf` is the first thing that lets
    it stop guessing -- for the one event type that states the roles.

    Falls through to `_HISTORY_EVENT_PHRASES` whenever a name is missing, so
    the 334 `artifact_image` rows written before phase 15 -- which carry no
    commemoration fields and never can -- render exactly as they did.
    """
    event_type = str(payload.get("event_type") or "").upper()
    subject = phrasing.named(payload.get("event_subject_name"))
    actor = phrasing.named(payload.get("event_actor_name"))
    obj = phrasing.named(payload.get("event_object_name"))
    site = phrasing.named(payload.get("event_site_name"))
    entity = phrasing.named(payload.get("event_entity_name"))

    if event_type == "HIST_FIGURE_DIED" and subject:
        phrase = f"the death of {subject}"
        if actor:
            return f"{phrase} at the hands of {actor}"
        # A killer who is no historical figure -- a wild beast, an unnamed
        # goblin -- has no name to give but still has a race. Saying "at the
        # hands of a giant cave spider" is the same degradation the death
        # formatter already makes for `killer_race_name`.
        slayer_race = phrasing.named(payload.get("event_slayer_race"))
        if slayer_race:
            return (f"{phrase} at the hands of "
                    f"{phrasing.article(slayer_race)} {slayer_race}")
        return phrase
    if event_type == "CREATED_SITE" and site:
        return f"the founding of {site}"
    if event_type == "ARTIFACT_CREATED" and obj:
        return f"the making of {obj}" + (f" by {subject}" if subject else "")
    if event_type == "MASTERPIECE_CREATED_ITEM" and subject:
        return f"a masterwork by {subject}"
    if event_type == "ADD_HF_ENTITY_LINK" and subject and entity:
        return f"{subject} joining {entity}"

    return _HISTORY_EVENT_PHRASES.get(event_type)


def _fmt_commemoration(payload):
    """The "It commemorates ..." sentence, or None.

    Split out from `_fmt_artifact_image` so the Museum can give it its own
    line while the liner notes keep it inline -- one place builds the
    sentence, two places choose how to lay it out. Composing it twice is how
    a classifier and a formatter come to disagree.
    """
    year = payload.get("event_year")
    dated = year not in (None, -1) and str(year) != "nan"
    phrase = _commemoration_phrase(payload)
    if phrase:
        line = f"It commemorates {phrase}"
        if dated:
            line += f" in the year {year}"
        return line + "."
    if dated:
        # The type is in the JSONL for anyone who wants it; a raw enum name
        # lowercased reads as "it commemorates hist figure died", which is
        # worse than saying less. Wording is a presentation choice, and the
        # facts aren't lost by choosing not to print this one.
        return f"It commemorates an event of the year {year}."
    return None


def _fmt_artifact_image(payload):
    """The engraved scene an artifact carries -- often the richest lore in
    the whole log, which is why it's logged as its own event rather than
    folded into artifact_creation."""
    elements = [t for t in (phrasing.tidy_df_text(e) for e in
                            (payload.get("elements") or []) if e) if t]
    properties = [t for t in (phrasing.tidy_df_text(p) for p in
                              (payload.get("properties") or []) if p) if t]
    if not elements and not properties:
        return None

    # Properties are DF's verbs, and they relate elements BY INDEX -- which
    # subject acts on which object is information we deliberately don't
    # resolve (see fortress-logger.lua). So they're attached to the scene
    # with a dash rather than asserted as a clause: "a dwarf and a forgotten
    # beast — slaying" claims only what we actually know.
    #
    # The previous version joined them with ". ", which produced the
    # sentence fragment "It bears a dwarf and a forgotten beast. slaying."
    # Caught by the account snapshot on its first run -- every part was
    # individually right and the composition wasn't.
    if elements:
        line = f"   It bears {phrasing.join(elements)}"
        if properties:
            line += f" — {phrasing.join(properties)}"
    else:
        line = f"   It depicts {phrasing.join(properties)}"
    line = line.rstrip(".") + "."

    commemoration = _fmt_commemoration(payload)
    return f"{line} {commemoration}" if commemoration else line


def _fmt_artifact_scene(payload):
    """The depiction alone, without the commemoration sentence.

    What the Museum renders, because it gives the commemoration its own
    line. `_fmt_artifact_image` is this plus that sentence, and remains the
    liner notes' single call.
    """
    full = _fmt_artifact_image(payload)
    if full is None:
        return None
    commemoration = _fmt_commemoration(payload)
    if commemoration and full.endswith(commemoration):
        return full[: -len(commemoration)].rstrip()
    return full


def _artifact_label(payload):
    """What to call an artifact whose creation line isn't in this session.

    `name` is on the image payload precisely for this: the scene may be read
    a season after the artifact was made, and the `artifact_creation` event
    holding the description can be in a different session's slice. Logs
    written before phase 11 have no name, and there is nothing to recover it
    from -- the item is in the game, not in the log.
    """
    name = payload.get("name")
    if name and str(name) != "nan":
        return str(name)
    item_id = payload.get("item_id")
    return f"artifact #{item_id}" if item_id is not None else "an artifact"


def _scene_lines(rows):
    """Rendered scene lines for one artifact, without repeats.

    Two ART_IMAGE improvements on one item can be genuinely different images
    -- different `image_subid` -- that happen to depict the same subject. A
    real braies carried "Medtob Thinaxes" twice and a real crossbow carried
    "Entrancedblown" twice, and printed as-is they read as a rendering bug
    rather than as two engravings. Same call `_improvement_clauses` makes for
    "encircled with bands of pig tail cloth" three times over: the log keeps
    both, the sentence says it once.
    """
    lines = []
    for row in rows:
        text = _fmt_artifact_image(row["payload"])
        if text and text not in lines:
            lines.append(text)
    return lines


def _index_artifact_scenes(rows, first_read=None):
    """{item_id: [rows]}, one per improvement, best version of each.

    Two dedup rules meet here. **Resolved beats unresolved** for the same
    `(item_id, improvement)`: the creation handler writes a record for every
    ART_IMAGE improvement whatever the outcome -- almost always
    `no_image_id`, since DF assigns the ids after creation -- and the daily
    sweep writes the real one later. And **first resolved wins** among
    several, because the fort's sittings each re-sweep from scratch, so one
    scene can be read again in every session it survives into.

    Note this is a THIRD rule alongside the loaders' two (first-wins for
    DFHack's re-reported deaths, last-wins for reloaded branches), which is
    why it lives next to the rendering that needs it rather than in schema.
    """
    best = {}
    for row in rows:
        payload = row["payload"]
        if not isinstance(payload, dict):
            continue
        key = (payload.get("item_id"), payload.get("improvement"))
        # Whole-fort filter: this session only tells the scenes it was the
        # first to read. Applied to resolved rows only, so an unresolved
        # placeholder can never shadow the reading that eventually lands.
        if (first_read is not None and payload.get("resolved")
                and first_read.get(key) != row["absolute_tick"]):
            continue
        current = best.get(key)
        if current is None or (payload.get("resolved")
                               and not current["payload"].get("resolved")):
            best[key] = row

    by_item = {}
    for (item_id, improvement), row in best.items():
        by_item.setdefault(item_id, []).append((improvement, row))
    return {item_id: [row for _improvement, row in sorted(
                pairs, key=lambda pair: (pair[0] is None, pair[0]))]
            for item_id, pairs in by_item.items()}


def _aggregate_artifacts(creation_rows, image_rows, first_read=None):
    """Artifacts, with their engraved scenes attached to their own line.

    The scene does NOT go where it was read. A deferred capture is
    timestamped whenever DF happened to have the art_image chunk loaded,
    which can be a season after the artifact was made -- so narrating it
    chronologically would date the artifact wrongly, quietly, in the way
    branch detection exists to prevent. Scene entries are emitted at the
    artifact's own tick and immediately after it; `entries.sort` is stable,
    so they stay under the line they describe (the same mechanism that keeps
    a battle's roster under its summary).

    An artifact created in an earlier session has no line here to attach to,
    and its scene still deserves telling -- roughly a hundred of one fort's
    artifacts predate the logger or arrived by trade, so `onItemCreated`
    never saw them and only the sweep will ever read them. Those get their
    own entry, stated as the reading it is rather than as a discovery.

    `first_read` should be built from the WHOLE fort (see
    fort_views.build_artifact_scene_reads) and is what keeps that from becoming
    a treadmill: the Lua clears its captured-scene set on every world load,
    so each sitting re-sweeps from scratch and re-emits every scene it can
    still read. Session-local, this printed the fort's entire back catalogue
    of engravings -- 21 blocks on the first real run -- and would have
    printed the same 21 at the top of every session ever after. With the
    index, a scene appears in the session that first read it and nowhere
    else. Omitting it falls back to session-local, which is right for a
    notebook holding one session and wrong for an account of a fort.
    """
    scenes = _index_artifact_scenes(image_rows, first_read)
    entries = []
    attached = set()

    for row in creation_rows:
        payload = row["payload"]
        entries.append(Entry(row["absolute_tick"], row["year"], row["season"],
                             _fmt_artifact_creation(payload),
                             "artifact_creation"))
        item_id = payload.get("item_id")
        attached.add(item_id)
        for text in _scene_lines(scenes.get(item_id, [])):
            entries.append(Entry(row["absolute_tick"], row["year"],
                                 row["season"], text, "artifact_image"))

    for item_id, rows in scenes.items():
        if item_id in attached:
            continue
        readable = _scene_lines(rows)
        if not readable:
            continue  # nothing resolved yet -- say nothing, not "no engraving"
        # The heading is dated and named from the first row that actually
        # rendered, not from rows[0] -- an unresolved placeholder sorts
        # first by improvement and carries no name in an old log.
        first = next(row for row in rows if _fmt_artifact_image(row["payload"]))
        entries.append(Entry(
            first["absolute_tick"], first["year"], first["season"],
            f"✦ The engraving on {_artifact_label(first['payload'])} was read.",
            "artifact_image"))
        for text in readable:
            # All at the heading's tick, not their own: two scenes off one
            # artifact can be read days apart, and the block has to stay
            # under its heading rather than scattering through the season.
            entries.append(Entry(first["absolute_tick"], first["year"],
                                 first["season"], text, "artifact_image"))

    return entries


def _aggregate_later_commemorations(image_rows, later_reads):
    """Engravings this sitting did not read, but did finally *understand*.

    A scene can be read twice with the second reading knowing strictly more:
    phase 15 taught the sweep to resolve the history event an art image
    links, so a scene first read under an older logger gets its depiction in
    one sitting and what it commemorates in a later one.

    The account gets a new line in the sitting that *learned* it rather than
    a rewrite of the older sitting's entry. Two reasons. Rewriting silently
    changes notes the player has already read, and "we read this months ago
    and only now know what it means" is itself a thing that happened to the
    fort — which is the only kind of thing this file is supposed to report.
    The museum makes the opposite choice for the opposite reason: it is a
    state view and shows the best reading outright (`_better_reading`).

    The depiction is NOT reprinted. It was told in the session that read it,
    and repeating it here would be the back-catalogue bug phase 11 fixed.
    Only the newly-resolved sentence is new information.
    """
    if not later_reads:
        return []

    by_item = {}
    for row in image_rows:
        payload = row["payload"]
        if not isinstance(payload, dict) or not payload.get("resolved"):
            continue
        key = (payload.get("item_id"), payload.get("improvement"))
        if later_reads.get(key) != row["absolute_tick"]:
            continue
        text = _fmt_commemoration(payload)
        if text:
            by_item.setdefault(payload.get("item_id"), []).append((row, text))

    entries = []
    for rows in by_item.values():
        # One heading per ARTIFACT, not per scene: a coat carrying five
        # engravings had two of them resolve on the same day, and a heading
        # each read as two unrelated discoveries about the same object.
        first, _ = rows[0]
        entries.append(Entry(
            first["absolute_tick"], first["year"], first["season"],
            "✦ More was read of the engraving on "
            f"{_artifact_label(first['payload'])}.",
            "artifact_image"))
        seen = []
        for _row, text in rows:
            if text in seen:
                continue
            seen.append(text)
            # At the heading's tick, and carrying the same 3-space inset the
            # other scene lines use, so the block hangs together.
            entries.append(Entry(first["absolute_tick"], first["year"],
                                 first["season"], f"   {text}",
                                 "artifact_image"))
    return entries


def _fmt_invasion(payload):
    line = "⚔ An invading force arrived"
    size = payload.get("size")
    if size:
        line += f" ({size} strong)"
    if payload.get("is_siege"):
        line += " and laid siege to the fortress"
    return line + "."


def _fmt_player_note(payload):
    """The player's own line, verbatim.

    Not punctuated, capitalised or otherwise tidied. Every other composed
    line in this file is assembled from struct fields and has to be made
    readable; this one arrived readable, written by a person who was there.
    Same reasoning that uses DF's announcement text verbatim rather than
    rephrasing it -- there's no improving on the author's voice.
    """
    text = payload.get("text")
    if not text or not str(text).strip():
        return None
    return f"✎ {str(text).strip()}"


def _fmt_arrival_single(payload):
    """A single notable (non-migrant) arrival."""
    kind = payload.get("_arrival_type")
    who = phrasing.who(payload)
    labels = {
        "visitor": f"{who} came visiting.",
        "merchant": f"{who} arrived with a caravan.",
        "diplomat": f"{who} arrived on diplomatic business.",
        "born_in_fort": f"{who} was born in the fortress.",
    }
    return labels.get(kind)


FORMATTERS = {
    # Composed from struct fields. unit_death is absent on purpose: like
    # unit_arrival it goes through an aggregator (_aggregate_deaths), which
    # calls _fmt_unit_death itself for the deaths that stay individual.
    #
    # artifact_creation and artifact_image are absent for the same reason,
    # since phase 11: a scene has to be printed under the artifact it is on
    # rather than at the moment it was read, and only an aggregator can see
    # both event types at once. _aggregate_artifacts calls both formatters.
    "invasion": _fmt_invasion,

    # Written by the player, not the game. Goes through the per-event path
    # rather than an aggregator on purpose -- notes are never collapsed,
    # counted or dropped, because the player already decided this one
    # mattered enough to stop playing and type it.
    "player_note": _fmt_player_note,

    # DF already wrote the sentence -- use its own voice.
    "strange_mood": _fmt_report_text,
    "artifact_begun": _fmt_report_text,
    "made_artifact": _fmt_report_text,
    "named_artifact": _fmt_report_text,
    "megabeast_arrival": _fmt_report_text,
    "werebeast_arrival": _fmt_report_text,
    "beast_ambush": _fmt_report_text,
    "tantrum": _fmt_report_text,
    "noble_arrival": _fmt_report_text,
    "noble_position_change": _fmt_report_text,
    "election_results": _fmt_report_text,
    "birth_citizen": _fmt_report_text,
    "masterpiece_construction": _fmt_report_text,
    "caravan_arrival": _fmt_report_text,
    "diplomat_arrival": _fmt_report_text,
    "trade_diplomat_arrival": _fmt_report_text,

    # ---- Added in phase 7b ----
    # These categories were being dropped by the Lua whitelist, so no fort
    # has ever had them in its account. Counts in brackets are from the
    # census of one live fort's 10,000-report window (IMPLEMENTED.md phase 7).

    # Ghosts [12 + 2]. The fort is haunted and the log never said so.
    "ghost_attack": _fmt_report_text,
    "building_toppled_by_ghost": _fmt_report_text,

    # The mood arc's missing first act [4]. STRANGE_MOOD says a dwarf was
    # taken; this is the moment the player watches them seize a workshop.
    "mood_building_claimed": _fmt_report_text,

    # Masterworks [5]. Only MASTERPIECE_CONSTRUCTION was kept before, so
    # every masterwork craft, engraving, dye and meal went unrecorded.
    "masterpiece_crafted": _fmt_report_text,
    "masterpiece_engraving": _fmt_report_text,
    "dyed_masterpiece": _fmt_report_text,
    "cooked_masterpiece": _fmt_report_text,
    "magma_defaces_engraving": _fmt_report_text,

    # The tantrum spiral's end states [1 + 4 + 1]. Only BERSERK_CITIZEN was
    # kept, and it didn't fire once in the census -- so "tantrums" as a
    # tracked event type had been capturing nothing while the real spiral
    # played out. The stress warnings that lead here go through
    # _aggregate_stress instead, being far more numerous.
    "citizen_tantrum": _fmt_report_text,
    "possessed_tantrum": _fmt_report_text,
    "citizen_lost_to_stress": _fmt_report_text,
    "citizen_missing": _fmt_report_text,

    # Disasters [2].
    "cave_collapse": _fmt_report_text,
    "building_destroyed_or_toppled": _fmt_report_text,
    "undead_attack": _fmt_report_text,

    # Discoveries -- the moments a fort remembers digging into.
    "feature_discovery": _fmt_report_text,
    "struck_economic_mineral": _fmt_report_text,

    # Nobility and law [7 + 5].
    "new_mandate": _fmt_report_text,
    "new_work_mandate": _fmt_report_text,
    "mandate_ends": _fmt_report_text,
    "demand_forgotten": _fmt_report_text,
    "new_guild": _fmt_report_text,

    # Migrant waves as DF announces them. unit_arrival still drives the
    # counted wave line; this is the fort being told it's growing, which is
    # a different beat, including the seasons nobody came.
    "migrant_arrival": _fmt_report_text,
    "migrant_arrival_named": _fmt_report_text,
    "d_migrant_arrival": _fmt_report_text,
    "d_migrants_arrival": _fmt_report_text,
    "d_migrant_arrival_discouraged": _fmt_report_text,
    "d_no_migrant_arrival": _fmt_report_text,

    # The trade arc beyond the caravan's arrival [1 + 1 + 2 + 2 + 2].
    "liaison_arrival": _fmt_report_text,
    "merchants_embarked": _fmt_report_text,
    "merchants_unloading": _fmt_report_text,
    "merchants_leaving_soon": _fmt_report_text,
    "merchant_wagons_bypassed": _fmt_report_text,

    # Diplomacy with the outside world [1 + 1].
    "agreement_warning": _fmt_report_text,
    "agreement_satisfied": _fmt_report_text,
    "agreement_abandoned": _fmt_report_text,
    "petition_ignored": _fmt_report_text,

    # Lives, rather than deaths [25 + 2].
    "somebody_grows_up": _fmt_report_text,
    "marriage": _fmt_report_text,
    "no_marriage_celebration": _fmt_report_text,
}


# ------------------------------------------------------------------
# Aggregators -- collapse high-volume events into summaries
# ------------------------------------------------------------------

def _aggregate_arrivals(rows, has_birth_events):
    """Migrant waves become one line with a count; notable arrivals stay
    individual; the rest are dropped.

    Waves are grouped by a chained tick window rather than an exact tick
    match: real logs show one wave arriving over several hundred ticks, so
    exact-tick grouping reports six waves of one dwarf.
    """
    entries = []
    migrants = []

    for row in rows:
        payload = dict(row["payload"], year=row["year"])
        kind = classify_arrival(payload)

        if kind == "migrant":
            migrants.append(row)
            continue
        # born_in_fort duplicates the BIRTH_CITIZEN announcement, which is
        # better written; prefer DF's own wording when it's available.
        if kind == "born_in_fort" and has_birth_events:
            continue
        payload["_arrival_type"] = kind
        text = _fmt_arrival_single(payload)
        if text:
            entries.append(Entry(row["absolute_tick"], row["year"], row["season"], text, "arrival"))

    for wave in _chain_group(migrants, WAVE_WINDOW_TICKS):
        first = wave[0]
        count = len(wave)
        text = (
            f"➤ A migrant wave arrived: {count} new "
            f"{'dwarf' if count == 1 else 'dwarves'} joined the fortress."
        )
        entries.append(Entry(first["absolute_tick"], first["year"], first["season"], text, "migration"))

    return entries


# A continuation names no actor -- it describes what the previous blow did.
# "The force bends the right upper leg...", "An artery has been opened by
# the attack!", "Many nerves have been severed!"
_CONTINUATION_TEXT = re.compile(
    r"^(?:The force\b"
    r"|(?:An?|The|Many)\b.*\b(?:has|have) been\b)"
)

# "The champion stabs the olm woman spearman in the upper body with her
# -silver spear-, tearing the muscle!" -> ("champion", "olm woman spearman").
# The actor stops at the verb, the target at whatever follows the pair.
# Possessives are excluded on both sides ("The stray kitten's left front
# leg takes the full force of the blow") -- those are body parts being
# described, not a combatant acting.
_BLOW_PAIR = re.compile(
    r"^The (?P<actor>[^',]+?) \w+ the (?P<target>[^',]+?)"
    # " by the " is the grapple form -- "grabs the olm woman spearman by the
    # second finger". Without it the body part gets glued onto the target
    # and one combatant becomes several ("planter by the second finger").
    r"(?= in the | by the | with | and |[,!.])"
)

# DF's own escalation vocabulary. Used only to rank which blows are worth
# quoting when a battle produces more killing blows than there's room for.
_DECISIVE_WOUNDS = (
    "explodes into gore",
    "is torn apart",
    "mostly cut away",
    "severed",
    "shatter",
    "collaps",
    "ripped away",
)


def _is_continuation(payload):
    """Does this report continue the previous blow rather than land a new one?

    DF splits one strike across several report lines: the blow itself, then
    its follow-through and the wounds it opened. Only the first is a blow;
    the rest are that blow's consequences and say nothing standing alone --
    a bare "An artery has been opened by the attack!" has no subject.

    DF marks these with `report.flags.continuation` (df.announcement.xml:32,
    "When split into multiple lines, set on all but the first"), which is
    exactly what DFHack's own manageUnitAttackEvent skips on
    (EventManager.cpp:1146). fortress-logger.lua doesn't capture that flag
    yet, so this recognises the same lines by their shape instead. Swap it
    for the flag once it's logged -- this is an approximation of a fact the
    game already knows.
    """
    return bool(_CONTINUATION_TEXT.match(str(payload.get("text", "")).strip()))


def _fold_continuations(rows):
    """Collapse each blow and its continuation lines into a single blow.

    Consecutive report ids are what ties them together: DF writes a blow and
    its continuations as consecutive reports, so a continuation belongs to
    whatever sits at `report_id - 1`. Chained, because the line after a
    continuation continues the same original blow.

    An orphan -- a continuation whose parent was an announcement category
    this project doesn't log -- is dropped rather than counted, since
    without its blow there's nothing for it to describe.
    """
    blows = []
    by_report_id = {}

    for row in sorted(rows, key=lambda r: (r["payload"].get("report_id") or 0)):
        payload = row["payload"]
        report_id = payload.get("report_id")

        if _is_continuation(payload):
            parent = by_report_id.get(report_id - 1) if report_id is not None else None
            if parent is not None and report_id is not None:
                by_report_id[report_id] = parent
            continue

        blow = {
            "row": row,
            "absolute_tick": row["absolute_tick"],
            "text": _fmt_report_text(payload),
        }
        blows.append(blow)
        if report_id is not None:
            by_report_id[report_id] = blow

    blows.sort(key=lambda b: b["absolute_tick"])
    return blows


def _blow_category(blow, attribution):
    """"Combat"/"Sparring"/"Hunting", or None when it can't be known.

    None is not the same as "not sparring": logs written before attribution
    existed have no category at all, and even in a current log a report is
    only categorised once the snapshot that covers it has run. Callers must
    treat None as "assume it's a real fight" -- silently reclassifying
    unknown blows as drill would erase battles from old logs.
    """
    entry = attribution.get(blow["row"]["payload"].get("report_id"))
    return entry["category"] if entry else None


# "The flying ({-silver bolt-}) strikes the blacksmith": DF writes an item's quality
# and whose it is around its name.
_SHOT = re.compile(r"^The flying (?P<item>.+?) \w+ the (?P<target>[^',]+?)"
                   r"(?= in the | by the | with | and |[,!.])")


def _shot(text):
    """(who was hit, by what) for a blow nobody's hand struck, or None."""
    match = _SHOT.match(str(text or "").strip())
    return match and (match.group("target").strip(),
                      match.group("item").strip("(){}[]<>-+*≡☼«»‼ "))


def _attributed_pair(blow, attribution, unit_names):
    """The pairing a blow is between, from real unit ids rather than prose.

    This is the point of the whole attribution mechanism. Grouping by the
    words DF wrote merges every dwarf who ever held a job title into one
    combatant; grouping by unit id doesn't.

    Labelling still falls back to prose, because ids alone are unreadable
    and roughly half the units in a real fort's combat have no logged name
    (veterans predate the logger, so they have no unit_arrival event). The
    pair is unordered, so a blow's two text labels can be attached to its
    two unit ids without knowing which is which -- which is exactly enough
    to render a readable line while keeping the accurate grouping.
    """
    entry = attribution.get(blow["row"]["payload"].get("report_id"))
    if not entry or len(entry["unit_ids"]) != 2:
        return None

    labels = []
    for unit_id in entry["unit_ids"]:
        name = unit_names.get(unit_id)
        labels.append(str(name) if name else None)

    if all(labels):
        return tuple(sorted(labels)), tuple(entry["unit_ids"])

    # A missile is not one of the two, so its line cannot name the other.
    if _shot(blow["text"]):
        return None

    # No name for at least one side -- borrow the blow's own wording. It
    # describes this exact pair, just without saying which label is which.
    text_pair = _combatant_pair(blow["text"])
    if text_pair:
        return text_pair, tuple(entry["unit_ids"])
    return tuple(f"unit #{u}" for u in entry["unit_ids"]), tuple(entry["unit_ids"])


def _combatant_pair(text):
    """The two creatures a blow is between, or None if it can't be read.

    Unordered: "A strikes B" and "B strikes A" are the same pairing, and a
    roster of who fought whom is more useful than a tally of who swung
    first. Returned alphabetically so both directions land on one key.
    """
    match = _BLOW_PAIR.match(str(text or "").strip())
    if not match:
        return None
    actor = match.group("actor").strip()
    target = match.group("target").strip()
    # "The force bends the right upper leg" parses cleanly but is a physics
    # follow-through, not a combatant.
    if (not actor or not target or actor == "force" or actor == target
            or _shot(text)):
        return None
    return tuple(sorted((actor, target)))


def _killing_blows(blows, death_ticks):
    """The last blow struck before each death, as a set of blow indices.

    One candidate per death, not per blow. Correlating the other way round
    -- asking of each blow "did a death follow soon after" -- degenerates
    the moment deaths come faster than the window is wide, which is exactly
    what a siege does.
    """
    ticks = [blow["absolute_tick"] for blow in blows]
    chosen = set()
    for death in sorted(death_ticks):
        # Rightmost blow at or before the death.
        index = bisect.bisect_right(ticks, death) - 1
        if index >= 0 and death - ticks[index] <= KILLING_BLOW_WINDOW_TICKS:
            chosen.add(index)
    return chosen


# The words DF varies between two otherwise-identical blows. Stripping them
# leaves the sentence's shape, which is what "the same moment twice" means
# here -- same attacker, same weapon, same body part, different adjective.
_BLOW_VARIABLE_WORDS = re.compile(
    r"\b(shatter|fractur|tear|bruis|batter|mangl|rip|sever|puncture|"
    r"gash|slash|smash|crush|split|dent)\w*\b", re.IGNORECASE)


def _blow_shape(text):
    """A blow's sentence with its interchangeable verbs removed."""
    stripped = _BLOW_VARIABLE_WORDS.sub("", str(text or "").lower())
    return " ".join(stripped.split())


def _decisiveness(text):
    """How final a blow sounds, by DF's own wording. Ranking only."""
    lowered = str(text or "").lower()
    return sum(1 for marker in _DECISIVE_WOUNDS if marker in lowered)


def _plural(label):
    """Crude English plural for a combatant label ("Troglodyte" -> ...s).

    Only ever applied to the short species/profession labels DF puts in
    combat text, never to a dwarf's full name -- those don't get counted,
    since two distinct ids with an identical *personal* name would be a
    different problem entirely.
    """
    label = str(label)
    # DF names a lot of creatures "<something> man" -- olm man, rodent man,
    # lizard man -- and "olm man spearmans" reads as a bug even though it
    # is only a plural. Cheap special case, high hit rate in this game.
    if label.endswith("man"):
        return label[:-3] + "men"
    if label.endswith(("s", "x", "z", "ch", "sh")):
        return label + "es"
    if label.endswith("y") and label[-2:-1] not in "aeiou":
        return label[:-1] + "ies"
    return label + "s"


def _fmt_combatant_roster(blows, attribution=None, unit_names=None):
    """Who fought whom, as a line under the battle summary.

    This is the compaction that matters. A real siege's 3,834 strike
    reports are 67 pairings -- and the pairings are the story the wall of
    text was hiding ("the militia commander fought the Spearmaster 186
    times" is a mutiny; no single quoted strike says so).

    Grouped by unit id where attribution is available, falling back to the
    prose pairing where it isn't. The difference is not cosmetic: prose
    groups by job title, so two dwarves who held "Spearmaster" at different
    times become one combatant with their blow counts added together.
    """
    attribution = attribution or {}
    unit_names = unit_names or {}

    # key -> [labels, count]. The key is the unit-id pair where we have one,
    # so two dwarves who shared a job title stay two combatants; labels are
    # carried alongside purely for display.
    tally = {}
    for blow in blows:
        attributed = _attributed_pair(blow, attribution, unit_names)
        if attributed:
            labels, key = attributed[0], ("units", attributed[1])
        else:
            labels = _shot(blow["text"]) or _combatant_pair(blow["text"])
            if not labels:
                continue
            key = ("shot" if _shot(blow["text"]) else "text", labels)
        entry = tally.get(key)
        if entry is None:
            tally[key] = [labels, 1]
        else:
            entry[1] += 1

    if not tally:
        return None

    ranked = sorted(tally.items(), key=lambda item: (-item[1][1], item[1][0]))
    shown = ranked[:MAX_COMBATANT_PAIRS]

    # Two distinct unit pairs can carry identical labels -- which is the
    # whole problem restated, so say so rather than printing the same line
    # twice with different numbers.
    label_counts = {}
    for _, (labels, _count) in ranked:
        label_counts[labels] = label_counts.get(labels, 0) + 1

    # Where several distinct unit pairs share one label, say how many
    # rather than printing the pair twice with raw ids after it. The ids
    # were doing real work -- they are the phase 6 point, that two fighters
    # can share a job title -- but `[#10264/#10849]` in player-facing prose
    # is a debugging aid wearing a sentence's clothes. Counting the side
    # that actually varies keeps the fact and loses the hex-dump feel:
    # "Fish Cleaner vs 2 Troglodytes (11)" says one dwarf fought two.
    merged = []
    seen_labels = set()
    for key, (labels, count) in shown:
        if key[0] == "shot":
            target, item = labels
            thing = _plural(item) if count > 1 else f"{phrasing.article(item)} {item}"
            merged.append(((f"{target} hit by {thing}", None), count, None, None))
            continue
        if label_counts.get(labels, 0) <= 1 or key[0] != "units":
            merged.append((labels, count, None, None))
            continue
        same = [(k, c) for k, (l, c) in ranked if l == labels and k[0] == "units"]
        attackers = {k[1][0] for k, _ in same}
        defenders = {k[1][1] for k, _ in same}

        # ONLY safe to merge when one side is literally the same creature.
        # If both sides vary these are disjoint pairs -- two different
        # Spearmasters fighting two different olm men -- and merging them
        # re-creates the exact bug phase 6 exists to fix: a real siege
        # credited 1,031 strikes to a "Spearmaster" after the only dwarf
        # with that title had died. Then the ids are the only thing that can
        # tell them apart, so they stay.
        if len(attackers) > 1 and len(defenders) > 1:
            merged.append((labels, count, None, key[1]))
            continue

        if labels in seen_labels:
            continue
        seen_labels.add(labels)
        total = sum(c for _, c in same)
        side = "defender" if len(defenders) > 1 else "attacker"
        varied = max(len(defenders), len(attackers))
        merged.append((labels, total, (side, varied), None))

    parts = []
    for labels, count, variation, ids in merged:
        a, b = labels
        if variation:
            side, varied = variation
            if side == "defender":
                b = f"{varied} {_plural(b)}"
            else:
                a = f"{varied} {_plural(a)}"
        text = f"{a} vs {b} ({count})" if b else f"{a} ({count})"
        if ids:
            text += f" [#{ids[0]}/#{ids[1]}]"
        parts.append(text)

    line = "   Blows traded — " + ", ".join(parts)
    remaining = len(ranked) - len(shown)
    if remaining:
        line += f", and {remaining} other pairing{'' if remaining == 1 else 's'}"
    return line + "."


def _aggregate_combat(rows, death_ticks, attribution=None, unit_names=None):
    """A battle becomes a count, a roster of who fought whom, and a few
    quoted blows -- never the raw strike log. Training is separated out.

    Four things happen here, in order:

    1. Continuation lines are folded back into the blow they describe, so a
       blow is counted once rather than once per line DF split it across.
    2. Blows are split into training and real fighting. DF emits identical
       text for both, so this can only be done with `attribution`; without
       it every blow is treated as a real fight (see _blow_category).
    3. Every fighting blow is tallied into a per-battle roster of pairs.
    4. At most MAX_QUOTED_BLOWS_PER_BATTLE blows are quoted verbatim: the
       ones that immediately preceded a death, ranked by how decisive the
       wound sounds.

    The bound in (4) is the point. The previous rule quoted any blow within
    KILLING_BLOW_WINDOW_TICKS of a death, which is unbounded in a siege --
    on a real 351-death log it quoted 3,300 of 3,834 strikes and buried
    every other event in the account.

    (2) matters more than it looks. A fort with a military spars constantly,
    and a probe over 1,045 real combat reports in a siege-free stretch found
    100% of them were training -- all of it previously narrated as battle.
    Training deliberately gets no roster and no quoted blows: it's the same
    few soldiers every time, and nobody dies, so a "killing blow" near one
    is a coincidence rather than a cause.
    """
    attribution = attribution or {}
    unit_names = unit_names or {}
    entries = []

    for battle in _chain_group(rows, BATTLE_GAP_TICKS):
        blows = _fold_continuations(battle)
        if not blows:
            continue

        sparring = [b for b in blows if _blow_category(b, attribution) == "Sparring"]
        fighting = [b for b in blows if _blow_category(b, attribution) != "Sparring"]

        if sparring:
            first = sparring[0]["row"]
            total = len(sparring)
            entries.append(Entry(
                first["absolute_tick"], first["year"], first["season"],
                f"⚑ The militia drilled — {total} "
                f"{'blow' if total == 1 else 'blows'} traded in training.",
                "combat",
            ))

        if not fighting:
            continue

        first = fighting[0]["row"]
        total = len(fighting)

        # One blow that killed nobody is a scuffle, not a battle. Only when
        # both parties can be named; otherwise the plain count is all we know.
        if total == 1 and not _killing_blows(fighting, death_ticks):
            attributed = _attributed_pair(fighting[0], attribution, unit_names)
            pair = (attributed[0] if attributed
                    else _combatant_pair(fighting[0]["text"]))
            if pair:
                entries.append(Entry(
                    first["absolute_tick"], first["year"], first["season"],
                    f"⚔ A scuffle — {pair[0]} and {pair[1]}, one blow.",
                    "combat",
                ))
                continue

        # Placed at the battle's first blow, so it introduces the fight
        # rather than trailing it. Counts every blow, quoted ones included.
        # A fight nobody filed and nobody died near is not called one: in
        # old logs those are nearly all soldiers hitting each other.
        unfiled = (all(_blow_category(b, attribution) is None for b in fighting)
                   and not _killing_blows(fighting, death_ticks))
        entries.append(Entry(
            first["absolute_tick"], first["year"], first["season"],
            f"⚔ Blows were traded — {total}, and the log does not say "
            "whether in training." if unfiled else
            f"⚔ Fighting broke out — {total} "
            f"{'blow' if total == 1 else 'blows'} struck.",
            "combat",
        ))

        roster = _fmt_combatant_roster(fighting, attribution, unit_names)
        if roster:
            entries.append(Entry(
                first["absolute_tick"], first["year"], first["season"],
                roster, "combat",
            ))

        candidates = sorted(
            _killing_blows(fighting, death_ticks),
            key=lambda i: (-_decisiveness(fighting[i]["text"]), i),
        )

        # Near-identical blows are one moment, not two. DF generates its
        # combat prose from a template, so two spear thrusts through two
        # skulls differ only in the verb it happened to pick -- "shattering
        # the skull" against "fracturing the skull". Quoting both reads as
        # a stutter and was the duplication complaint that started this.
        # Compared on the shape of the sentence with the variable words
        # stripped, rather than on the sentence itself.
        quoted, shapes = [], set()
        for index in sorted(candidates):
            blow = fighting[index]
            if not blow["text"]:
                continue
            shape = _blow_shape(blow["text"])
            if shape in shapes:
                continue
            shapes.add(shape)
            quoted.append(index)
            if len(quoted) >= MAX_QUOTED_BLOWS_PER_BATTLE:
                break

        for index in quoted:
            blow = fighting[index]
            # Indented and marked, so it reads as the decisive moment of the
            # deaths above rather than as a stray line repeating them.
            entries.append(Entry(
                blow["absolute_tick"], blow["row"]["year"],
                blow["row"]["season"], f"   ↳ {blow['text']}", "combat",
            ))

    return entries


def _shared_value(group, extract):
    """The one value every row in a group shares, or None if they differ.

    A summary line may only claim what holds for the whole group, so
    anything mixed stays unsaid rather than inheriting whichever value
    happened to come first.
    """
    values = {extract(row["payload"]) for row in group}
    return values.pop() if len(values) == 1 else None


def _shared_cause(group):
    """The one cause every death in a group shares, or None.

    Unrecorded causes read as None via _readable_cause, so a group where
    nobody's cause was logged collapses to {None} and correctly reports
    nothing -- and a group that's part recorded, part not is mixed, which
    it genuinely is.
    """
    return _shared_value(group, lambda p: phrasing.readable_cause(p.get("cause")))


# Causes that mean "somebody killed this", so naming the killer already
# says it. Everything else (drowning, a cave-in, old age) still earns its
# clause even when a killer is somehow also recorded.
_CAUSES_IMPLIED_BY_A_KILLER = {"struck down", "shot", "bleed", "murder"}


def _shared_killer(group, unit_names=None):
    """How to describe the killer a whole group shares, or None.

    Names the killer when the log can: `_race_label` gives the species, but
    if every death in the group credits the same `killer_unit_id` and that
    id is in the whole-fort name index, the account can say *which* dwarf.
    "slain by a dwarf" one line under a roster reading "Mistêm Belmûthkat,
    Fish Cleaner vs 2 Troglodytes" was the account being vaguer than the
    data it had already printed.

    Distinguishes one killer from several of the same species, which the
    log can actually answer: fortress-logger.lua only sets killer_race
    inside the branch that already set killer_unit_id (a df.incident's
    `criminal`), so a known killer race guarantees a known killer id. Same
    id throughout means literally one creature did all of it -- worth
    saying, since "a forgotten beast killed three of them" is a different
    story from "three of them fell to forgotten beasts".
    """
    race = _shared_value(group, lambda p: phrasing.race_label(p, prefix="killer_race_"))
    if not race:
        return None
    killer_id = _shared_value(group, lambda p: p.get("killer_unit_id"))
    if killer_id is not None:
        name = (unit_names or {}).get(killer_id)
        return name if name else f"{phrasing.article(race)} {race}"
    return phrasing.race_plural(group[0]["payload"], prefix="killer_race_")


def _aggregate_deaths(rows, unit_names=None):
    """Anonymous casualties collapse into per-species counts; named units
    keep their own line.

    A siege prints "Rodent Man Spearman died." seven times in a row, which
    reads as noise rather than as a battle's cost. Named dwarves are the
    opposite -- each one is a character the fort knew, and the whole point
    of the account is that their deaths land individually.

    Grouped by race rather than by the name string, because DF's gendered
    castes ("Rodent Woman Spearman" / "Rodent Man Spearman") are one
    species and splitting them would report two smaller massacres.
    """
    entries = []

    for cluster in _chain_group(rows, DEATH_RUN_GAP_TICKS):
        anonymous = {}

        for row in cluster:
            payload = row["payload"]
            if phrasing.is_named_individual(payload):
                entries.append(Entry(
                    row["absolute_tick"], row["year"], row["season"],
                    _fmt_unit_death(payload), "death",
                ))
            else:
                anonymous.setdefault(payload.get("race"), []).append(row)

        for group in anonymous.values():
            first = group[0]
            count = len(group)
            if count == 1:
                # One anonymous death is still a sentence, not a tally --
                # keep the cause and killer the single formatter adds.
                text = _fmt_unit_death(first["payload"])
            elif all(schema.classify_death(r["payload"]) == "butchered"
                     for r in group):
                # A run of slaughtered livestock is the most common death
                # cluster in a settled fort, and "16 llamas died" reads as a
                # catastrophe rather than a butchery order being filled.
                text = f"{count} {phrasing.race_plural(first['payload'])} were slaughtered."
            else:
                # Mirrors _fmt_unit_death's shape ("X died of Y, slain by
                # a Z"), but only claims the parts the whole group agrees on.
                text = f"{count} {phrasing.race_plural(first['payload'])} died"
                killer = _shared_killer(group, unit_names)
                cause = _shared_cause(group)
                # "died of struck down, slain by a dwarf" says the same
                # thing twice: being struck down IS being slain by someone.
                # With a killer named, the combat causes add nothing.
                if cause and not (killer and cause in _CAUSES_IMPLIED_BY_A_KILLER):
                    # The same words one death gets: "died of trap" was what
                    # DF's enum said, not what anybody would.
                    how = CAUSE_PHRASES.get(
                        _shared_value(group, lambda p: p.get("cause")))
                    text = (f"{count} {phrasing.race_plural(first['payload'])} "
                            + re.sub(r"^was ", "were ", how) if how
                            else text + f" of {cause}")
                if killer:
                    text += f", slain by {killer}"
                text += "."
            entries.append(Entry(
                first["absolute_tick"], first["year"], first["season"],
                text, "death",
            ))

    return entries


def _aggregate_stress(rows):
    """Stress warnings collapse into runs; one on its own keeps DF's words.

    The same miserable dwarf is warned about repeatedly, so a fort having a
    bad winter emits the same sentence over and over -- 21 in the census
    window, and that fort was doing fine. Printed one per warning, a real
    crisis would bury everything else in the account.

    A run says how many warnings, not how many dwarves: report payloads
    carry no unit_id (only combat reports get attribution), so the distinct
    citizens behind them can't be counted without parsing names out of
    prose, which is the kind of guess this project keeps having to undo.

    A single warning is still a sentence rather than a tally, matching
    _aggregate_deaths -- one unhappy dwarf is a character, not a statistic.
    """
    entries = []

    for run in _chain_group(rows, STRESS_RUN_GAP_TICKS):
        first = run[0]
        count = len(run)
        if count == 1:
            text = _fmt_report_text(first["payload"])
        else:
            text = (f"⚠ Unhappiness spread through the fortress — "
                    f"{count} stress warnings.")
        if text:
            entries.append(Entry(
                first["absolute_tick"], first["year"], first["season"],
                text, "stress",
            ))

    return entries


def _aggregate_population(rows):
    """One population line per season, not one per change.

    Population is checked on every arrival and death, so a busy season can
    produce dozens of changes. The story only needs where it landed.
    """
    by_season = {}
    for row in rows:
        by_season[(row["year"], row["season"])] = row  # last one wins

    entries = []
    for row in by_season.values():
        count = row["payload"].get("population")
        if count is None:
            continue
        entries.append(Entry(
            row["absolute_tick"], row["year"], row["season"],
            f"◆ The fortress numbers {count} "
            f"{'dwarf' if count == 1 else 'dwarves'}.",
            "population",
        ))
    return entries


def _chain_group(rows, window):
    """Group time-ordered rows into runs, breaking whenever the gap to the
    previous row exceeds `window`. Chained, not fixed-bucket, so a run
    that drifts past the window length isn't split arbitrarily."""
    groups = []
    current = []
    previous_tick = None

    for row in sorted(rows, key=lambda r: r["absolute_tick"]):
        tick = row["absolute_tick"]
        if previous_tick is not None and tick - previous_tick > window:
            groups.append(current)
            current = []
        current.append(row)
        previous_tick = tick

    if current:
        groups.append(current)
    return groups


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

def curate(events, attribution=None, unit_names=None, first_read=None,
           later_reads=None):
    """Turn a session's timeline dataframe into ordered Entry objects.

    `attribution` and `unit_names` should be built from the WHOLE fort, not
    from `events`, and callers that can do so should pass them.

    Why it matters: both are keyed by ids that are global to the world --
    `report_id` and `unit_id` -- while `events` is one session's slice. The
    Lua script snapshots attribution on a timer, so the snapshot covering a
    fight routinely lands in a different session than the fight itself, and
    a unit's name is only ever recorded in the session it arrived or died
    in. Indexing per session therefore drops joins that the log plainly
    contains. Measured on a real fort: 792 strikes joinable per session
    versus 2,541 from the whole timeline -- 69% of the available joins lost,
    silently, with no error and a perfectly plausible-looking account.

    Falling back to building them from `events` keeps this usable standalone
    (a notebook with one session in hand), at that reduced coverage.

    If `events` contains any `branch == "abandoned"` rows -- playthroughs a
    later reload threw away, which the loaders only include when explicitly
    asked -- the two histories are curated SEPARATELY and the abandoned ones
    marked. Curating them together would silently blend a fort that fell
    with the one that survived, which is precisely the bug branch detection
    exists to fix; the point of showing them at all is that they are
    distinguishable.
    """
    if events is None or events.empty:
        return []

    if "branch" in events.columns:
        lost = events[events["branch"] == BRANCH_ABANDONED]
        if not lost.empty:
            entries = _curate_events(
                events[events["branch"] != BRANCH_ABANDONED],
                attribution, unit_names, first_read, later_reads)
            for entry in _curate_events(lost, attribution, unit_names,
                                        first_read, later_reads):
                entry.text = f"{UNREMEMBERED_MARKER} {entry.text}"
                entries.append(entry)
            entries.sort(key=lambda e: e.absolute_tick)
            return entries

    return _curate_events(events, attribution, unit_names, first_read,
                          later_reads)


def _curate_events(events, attribution=None, unit_names=None,
                   first_read=None, later_reads=None):
    """curate() for one history -- see there. Split out so that a timeline
    holding both a kept and an abandoned branch can run this once per
    branch without recursing forever."""
    if events is None or events.empty:
        return []

    rows = events.to_dict("records")
    by_type = {}
    for row in rows:
        by_type.setdefault(row["event_type"], []).append(row)

    entries = []

    # Aggregated types first -- they consume whole groups of events.
    has_birth_events = bool(by_type.get("birth_citizen"))
    entries += _aggregate_arrivals(by_type.get("unit_arrival", []), has_birth_events)

    death_rows = by_type.get("unit_death", [])
    entries += _aggregate_deaths(death_rows, unit_names)

    combat_rows = [r for t in COMBAT_EVENTS for r in by_type.get(t, [])]
    death_ticks = [r["absolute_tick"] for r in death_rows]
    # Both are empty for logs written before attribution existed, which the
    # combat aggregator handles as "assume every blow is a real fight".
    if attribution is None:
        attribution = build_report_attribution(events)
    if unit_names is None:
        unit_names = build_unit_names(events)
    entries += _aggregate_combat(combat_rows, death_ticks, attribution, unit_names)

    entries += _aggregate_population(by_type.get("population_change", []))
    entries += _aggregate_stress(by_type.get("stressed_citizen", []))
    entries += _aggregate_later_commemorations(
        by_type.get("artifact_image", []), later_reads)
    entries += _aggregate_artifacts(by_type.get("artifact_creation", []),
                                    by_type.get("artifact_image", []),
                                    first_read)

    # Everything else, one entry per event, via the formatter registry.
    handled = (set(COMBAT_EVENTS)
               | {"unit_arrival", "unit_death", "population_change",
                  "stressed_citizen", "artifact_creation", "artifact_image"}
               | set(SCOPING_EVENTS)
               | set(DATA_EVENTS)
               | set(DUPLICATE_EVENTS)
               | set(NOISE_EVENTS)
               | set(COMBAT_DETAIL_EVENTS))
    for event_type, type_rows in by_type.items():
        if event_type in handled:
            continue
        formatter = FORMATTERS.get(event_type)
        if formatter is None:
            continue  # not part of the story (yet) -- see FORMATTERS
        for row in type_rows:
            text = formatter(row["payload"])
            if text:
                entries.append(Entry(
                    row["absolute_tick"], row["year"], row["season"], text, event_type,
                ))

    entries.sort(key=lambda e: e.absolute_tick)
    return entries


def summarize(events):
    """Headline counts for the session, shown above the account itself."""
    if events is None or events.empty:
        return {}
    counts = events["event_type"].value_counts().to_dict()
    # Bookkeeping isn't something that happened in the fort, and since phase
    # 7 the log also carries the categories nobody narrates -- job-cancel
    # spam and blow-by-blow mechanics were 97% of one fort's reports. Left
    # in, "9,800 events happened" would be true and tell the reader nothing.
    # Combat still gets its own honest count in `combat_reports` below.
    uncounted = (set(DATA_EVENTS) | set(NOISE_EVENTS)
                 | set(DUPLICATE_EVENTS) | set(COMBAT_DETAIL_EVENTS))
    return {
        "events": int(len(events) - sum(counts.get(t, 0) for t in uncounted)),
        "deaths": int(counts.get("unit_death", 0)),
        "arrivals": int(counts.get("unit_arrival", 0)),
        "artifacts": int(counts.get("artifact_creation", 0)),
        "combat_reports": int(sum(counts.get(t, 0) for t in COMBAT_EVENTS)),
        "notes": int(counts.get("player_note", 0)),
    }


def render(entries, title=None):
    """Render entries as plain text, grouped under season/year headings.

    Plain text on purpose: this is the thing the player copies out, either
    to read or to paste into an LLM of their choosing (see prompt.py).
    """
    if not entries:
        return "The Bard has nothing to sing of — no events in this range."

    lines = []
    if title:
        lines += [title, "=" * len(title)]

    current = None
    for entry in entries:
        key = (entry.year, entry.season)
        if key != current:
            current = key
            if lines:
                lines.append("")
            lines.append(f"── {str(entry.season).capitalize()}, Year {entry.year} ──")
        lines.append(f"  {entry.text}")

    return "\n".join(lines).strip() + "\n"


# What a reader would filter an account by. Anything not named is "hall":
# elections, mandates, trade, discoveries, whatever DF adds next.
FAMILIES = {
    "battle": ("combat", "invasion", "megabeast_arrival", "werebeast_arrival",
               "beast_ambush", "undead_attack", "ghost_attack",
               "building_destroyed_or_toppled", "building_toppled_by_ghost"),
    "death": ("death", "citizen_missing"),
    "work": ("artifact_image", "artifact_creation", "made_artifact",
             "named_artifact", "artifact_begun", "masterpiece_crafted",
             "masterpiece_construction", "masterpiece_engraving",
             "dyed_masterpiece", "cooked_masterpiece"),
    "mood": ("stress", "tantrum", "citizen_tantrum", "strange_mood",
             "possessed_tantrum", "citizen_lost_to_stress",
             "mood_building_claimed"),
    "people": ("arrival", "migration", "population", "birth_citizen",
               "somebody_grows_up", "d_migrants_arrival",
               "d_no_migrant_arrival"),
}
_FAMILY_OF = {kind: name for name, kinds in FAMILIES.items() for kind in kinds}


def family(kind):
    return _FAMILY_OF.get(kind, "hall")


# The sitting's counts, in the order a reader wants them: how much happened,
# then what kind. Singular forms, because the plural is derived and the
# singular is not -- "1 artifacts" was what this looked like when the nouns
# were hardcoded plural.
_TALLY_FIELDS = (
    ("events", "event"),
    ("deaths", "death"),
    ("arrivals", "arrival"),
    ("artifacts", "artifact"),
    ("combat_reports", "combat report"),
)


def tally(summary):
    """A sitting's counts as one line, each noun agreeing with its number.

    Zeroes are kept: "0 deaths" is a fact about the sitting and reads as
    one. Notes are the exception and appear only when there are some -- a
    "0 notes" would read as a nag to write some rather than as a count.
    """
    parts = [
        f"{summary.get(key, 0)} "
        f"{noun if summary.get(key, 0) == 1 else phrasing.pluralize(noun)}"
        for key, noun in _TALLY_FIELDS
    ]
    if summary.get("notes"):
        count = summary["notes"]
        parts.append(f"{count} {'note' if count == 1 else 'notes'}")
    return "  ·  ".join(parts)


# ------------------------------------------------------------------
# The formatters other views are meant to reuse
# ------------------------------------------------------------------
#
# `fort_state`'s museum and cemetery render the same artifacts and the same
# deaths the liner notes do, and they call these rather than reimplementing
# them so the two views can never word one object differently. That is a
# deliberate dependency (see fort_state's module docstring), but until now
# it was expressed by importing `_fmt_unit_death` and friends *through* the
# underscore, which says the opposite: "private, don't".
#
# Aliases rather than renames, because inside this module those four sit in
# a row of thirty-odd sibling `_fmt_*` functions registered in FORMATTERS.
# Renaming exactly the four with an outside caller would make them look
# special to a reader of this file, when the thing that is special about
# them is external. This block is the export list; the row stays uniform.
format_artifact_scene = _fmt_artifact_scene
format_commemoration = _fmt_commemoration
format_unit_death = _fmt_unit_death
improvement_clauses = _improvement_clauses
