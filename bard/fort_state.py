"""State of the fort — what the fortress IS, rather than what happened to it.

The liner notes (`curate.py`) narrate a session: a slice of time, in order.
The charts (`charts.py`) count the whole fort's history. Neither answers
"what does this place look like right now", because the logger is
event-driven by design — it captures *change* well and *current state* not at
all. This module is the third view, built from census events the Lua script
sweeps rather than from things that happened.

It began with exactly one section — the cemetery — deliberately, because a
container designed in the abstract is a guess and a container with one real
occupant in it has already been told something by the occupant. The museum
is the second, and what it says about the shape is that sections do not
stack into one long page: they sit side by side as sub-tabs, and **each
carries its own census date**, because the slab sweep and the artifact
sweep are separate sweeps that succeed at different moments.

Presentation only. Everything here reads the structures `ingest` builds and
composes text — no joining, no classifying, so the wording stays revisable
against logs already on disk. The artifact formatters are `curate`'s own,
called rather than reimplemented, so the museum and the liner notes can
never disagree about how one object reads.
"""

from bard import bestiary as bestiary_module
from bard import crests, notes, phrasing
from bard.curate import (
    format_artifact_scene, format_commemoration, format_unit_death,
    improvement_clauses,
)


# A slab may be engraved and erected for someone the log never saw die: a
# dwarf lost before the logger existed, or under a build too old to record a
# historical figure id. That is a fact about the fort's memory being older
# than ours, not a failure to look up.
NO_DEATH_NOTE = "not in this log"


# DF's own line separator inside a slab's engraved text. Measured, not
# guessed: across 57 real memorial slabs there is **not one newline** and
# every stone uses " / " between its lines, 1 to 6 of them per stone. A real
# one, at 178 characters:
#
#   In memory of Tulon Kûbukinash / Born 95 / Struck down by the dwarf Zan
#   Perplextombs with a bronze pick in the year 100 / Slayer of Geshud
#   Relicecru / Lover of The Steel of Saffron
#
# The first draft split on newlines alone, so every epitaph rendered as a
# single 379-character line. Newlines are still handled, because nothing
# says DF cannot use them and the cost of allowing both is one call.
_DF_SLAB_SEPARATOR = " / "


def engraving_lines(description):
    """DF's engraved text, as the lines the stone is cut in.

    **Verbatim** apart from whitespace and DF's own separator.
    `phrasing.tidy_df_text` exists for `getName` output, which arrives glued
    from clauses and padded with stray full stops; this is a stored string DF
    wrote as prose, so the same treatment would damage it — the same call the
    project already makes for announcement `text`.

    Empty is still handled: `description` was an open question until this
    phase ran, and 57 of 57 stones turned out to carry text. A stone that
    says nothing still renders as a grave, on its name and its ledger line.
    """
    if description is None:
        return []
    text = str(description)
    if not text.strip() or text == "nan":
        return []
    lines = []
    for raw in text.splitlines():
        for part in raw.split(_DF_SLAB_SEPARATOR):
            part = " ".join(part.split())
            if part:
                lines.append(part)
    return lines


def _quoted(lines, indent="    "):
    """One inscription, however many lines DF wrote it on.

    Marks open on the first line and close on the last, with the middle
    indented to hang under them — a stone bearing three sentences is ONE
    inscription. Quoting each line separately, which the first draft did,
    rendered a three-line memorial as three unrelated utterances:

        ❝ In memory of Aban Gusilolon, Clothier. ❞
        ❝ She was killed by a goblin lasher. ❞
        ❝ May she rest. ❞

    Only visible by rendering it. No assertion about `engraving_lines`
    would have caught it, because that function was right.
    """
    if not lines:
        return []
    if len(lines) == 1:
        return [f"{indent}❝ {lines[0]} ❞"]
    body = [f"{indent}  {line}" for line in lines[1:-1]]
    return [f"{indent}❝ {lines[0]}"] + body + [f"{indent}  {lines[-1]} ❞"]


def ledger_line(death, season=None, stone_speaks=False):
    """What the log knows that the stone does not say.

    Kept in a different register from the engraving on purpose — lowercase,
    dot-separated, obviously data. The stone is the fort's voice; this is the
    ledger's, and the two must never look like they are competing to say the
    same thing.

    **How much it says depends on how much the stone said**, and that rule
    comes from reading real epitaphs rather than from the spec. DF's own text
    turned out to be far richer than assumed — it already names the cause,
    the killer, the weapon and the year:

        Struck down by the dwarf Zan Perplextombs with a bronze pick in the
        year 100

    Restating that underneath as "struck down, slain by a dwarf · autumn 100"
    is not a second register, it is an echo, and a worse-worded one. So where
    the stone speaks, the ledger adds only the two things it genuinely can:
    the **season** (DF's epitaph gives the year alone) and the fact that this
    death is in our record at all — which is what the join buys, and is
    otherwise invisible.

    Where the stone is silent, the full death sentence comes back, reusing
    `curate`'s formatter so a grave and the liner notes can never disagree
    about how someone died.
    """
    if not isinstance(death, dict):
        return NO_DEATH_NOTE

    if death.get("before_log"):
        return "died before this log began"

    year = death.get("death_year")
    dated = None
    if year not in (None, "") and str(year) != "nan":
        # Season comes off the death's ENVELOPE, not its payload -- there is
        # no death season in the payload, and "winter 425" reads as a date
        # where a bare "year 425" reads as a database field.
        dated = f"{season} {int(year)}" if season else f"year {int(year)}"

    if stone_speaks:
        return f"in this log: {dated}" if dated else "in this log"

    # format_unit_death produces a full sentence about the unit; the grave has
    # already named them one line above, so only the predicate is wanted.
    sentence = format_unit_death(death).rstrip(".")
    who = phrasing.who(death)
    if sentence.startswith(who):
        sentence = sentence[len(who):].strip()
    parts = [p for p in (sentence, dated) if p]
    return " · ".join(parts) or "in this log"


def grave_kin(grave):
    """"Child of Vabôk Batôkåblel Nekik.", or "" when no tie is known."""
    said = notes.reader_words(notes.kin_line(grave.get("kin")))
    return said[:1].upper() + said[1:] + "." if said else ""


def render_cemetery(cemetery):
    """The cemetery section, as lines.

    Three registers per grave, which never compete:
        who        ours, always present, always correct
        the stone  DF's voice, verbatim
        the ledger what the log knows, and the stone cannot
    """
    graves = cemetery.get("graves") or []
    lines = _section_heading("The Cemetery", cemetery.get("as_of"))
    if not graves:
        lines += [
            "",
            "  No memorial slab has been seen standing in this fort.",
            "  Engrave one at a craftsdwarf's workshop and build it; the",
            "  next daily sweep will find it.",
        ]
        dead, race = cemetery.get("race_deaths"), cemetery.get("fort_race")
        if race and dead:
            lines += ["", f"  {dead} {race if dead == 1 else phrasing.pluralize(race)} "
                          f"{'has' if dead == 1 else 'have'} died here, and "
                          "none has a stone."]
        return lines

    lines.append("")
    lines.append(f"  {phrasing.count(len(graves), 'slab')} stand.")

    # The fort's conscience in one line, and the reason `hist_figure_id` had
    # to land first. It undercounts on a fresh install — slabs engraved
    # before the logger existed are invisible until a sweep sees them — and
    # self-corrects after one sitting, since the sweep walks every standing
    # slab rather than only new ones.
    race = cemetery.get("fort_race")
    if race and cemetery.get("race_deaths"):
        remembered = cemetery.get("remembered", 0)
        lines.append(
            f"  {cemetery['race_deaths']} {phrasing.pluralize(race)} have died "
            f"here; {remembered} {'is' if remembered == 1 else 'are'} named "
            "in stone."
        )

    # Stones for someone the log never saw die. Printed because otherwise
    # the two counts above don't add up to the number of slabs standing, and
    # an unexplained discrepancy reads as a bug in the panel.
    if cemetery.get("unjoined"):
        count = cemetery["unjoined"]
        lines.append(
            f"  {count} {'stone names' if count == 1 else 'stones name'} a "
            "figure this fort never recorded dying."
        )

    if cemetery.get("doubled"):
        count = cemetery["doubled"]
        lines.append(f"  {count} {'is' if count == 1 else 'are'} a second stone "
                     "for somebody already named.")

    for grave in graves:
        engraving = engraving_lines(grave.get("description"))
        lines.append("")
        lines.append(f"  ⚰ {grave_name(grave)}")
        lines += _quoted(engraving)
        lines.append("    " + ledger_line(grave.get("death"),
                                           grave.get("death_season"),
                                           stone_speaks=bool(engraving)))
        if grave_kin(grave):
            lines.append("    " + grave_kin(grave))

    return lines


# How wide a bar gets. Deliberately short: these sit inside a TUI pane
# alongside numbers, and a bar long enough to need the whole line stops being
# a glance and becomes a chart, which is what the Data tab is for.
_BAR_WIDTH = 18

# Filled and empty cells. Two characters rather than one so a small share is
# still visibly a small share of something, instead of a stub floating in
# whitespace with nothing to measure it against.
_BAR_FULL, _BAR_EMPTY = "█", "░"


def _bar(share, width=_BAR_WIDTH):
    """A share of the whole, as a bar of `width` cells.

    Rounds up rather than down for anything non-zero: a level that saw one
    dwarf all year should show one cell, not an empty row that reads as no
    data. The number beside it is what carries the precision.
    """
    if share is None:
        return ""
    filled = int(round(share * width))
    if share > 0 and filled == 0:
        filled = 1
    filled = min(filled, width)
    return _BAR_FULL * filled + _BAR_EMPTY * (width - filled)


def _percent(share):
    """A share as a whole-number percent, or blank.

    Whole numbers on purpose. A tenth of a percent of a fort's presence is
    below the resolution of twelve samples a day, so printing it would be
    precision the measurement does not have.
    """
    return "" if share is None else f"{round(share * 100):d}%"


def _section_heading(title, as_of, verb="Census taken"):
    """A section's rule, and the date its census was taken.

    Dated per SECTION rather than per page, which the museum is what forced:
    the slab sweep and the artifact sweep are separate sweeps that succeed at
    different moments, so one shared "as of" would be right for at most one
    of them. A state panel that hides when it was taken quietly ages into a
    lie, and a panel that dates itself from someone else's sweep is worse —
    it ages into a lie while looking careful.

    `verb` exists because not every section counts a changing thing. Terrain
    is *surveyed*, once, and does not move; the Depths has no "as of" at all,
    because it accumulates, and says over what span instead. "Census taken"
    over either is a small lie about what kind of number is being shown, and
    small lies of that kind survive review.
    """
    lines = [f"── {title} " + "─" * max(4, 64 - len(title))]
    if as_of and as_of.get("season") and as_of.get("year") is not None:
        lines.append(f"  {verb} {as_of['season']} {as_of['year']}.")
    return lines


def render_museum(museum):
    """The museum section, as lines.

    Four registers per piece, which never compete — the same discipline as a
    grave, one register wider because an object has a body as well as a voice:

        the name    ours, from DF's own readable description
        the object  DF's facts (material, decorations), our sentence
        the scene   DF's own art prose, its voice
        the ledger  what the log knows, and the object cannot say

    The object register is missing on most pieces and that is not a gap to
    apologise for: material and decorations come from `artifact_creation`,
    which only fires for what the fort was seen to make. An acquired piece
    genuinely has nothing to show but its engraving, and the absence is
    itself the signal that it came from elsewhere.
    """
    pieces = museum.get("pieces") or []
    lines = _section_heading("The Museum", museum.get("as_of"))
    if not pieces:
        lines += [
            "",
            "  No artifact has been seen in this fort.",
            "  They arrive with a strange mood, in trade, or on a migrant's",
            "  back; the next daily sweep will read whatever is here.",
        ]
        return lines

    lines.append("")
    # "have been seen", not "are held". The sweep suppresses re-emission
    # within a session, so unlike a slab an artifact that was stolen or
    # traded away goes on appearing -- see fort_views.build_museum. The header
    # is where that limit gets stated, in the sentence a reader starts on.
    lines.append(f"  {phrasing.count(len(pieces), 'work')} "
                 f"{'has' if len(pieces) == 1 else 'have'} been seen in this "
                 "fort.")
    made = museum.get("made_here", 0)
    if made:
        # One sentence per line, never hand-wrapped. The TUI wraps to the
        # pane and a hand-broken line gets wrapped a second time, which
        # produced "or made here / before the / logger ran." on a real
        # screen -- pre-wrapping fights the layout instead of helping it.
        lines.append(f"  {made} the fort was seen to make; "
                     f"{museum.get('acquired', 0)} arrived some other way.")
        lines.append("  Those came with a migrant, out of a caravan, or were "
                     "made here before the logger ran.")
    unread = museum.get("unread", 0)
    if unread:
        lines.append(
            f"  {unread} {'carries' if unread == 1 else 'carry'} an engraving "
            "no sweep has managed to read."
        )

    for work in pieces:
        lines.append("")
        lines.append(f"  ✦ {work_name(work)}")
        body = object_line(work)
        if body:
            lines.append(f"    {body}")
        lines += scene_block(work, museum.get("remembered_hfs") or frozenset())
        ledger = work_ledger(work)
        if ledger:
            lines.append(f"    {ledger}")

    return lines


def scene_block(work, remembered_hfs):
    """One work's engravings: the depiction, what it commemorates, and
    whether the fort also buried the figure it commemorates.

    Three lines where the liner notes use one, because a plaque has room and
    a paragraph does not. `curate._fmt_artifact_image` still composes the
    single-line form for the account; this calls its two halves separately.

    Does NOT call `_scene_lines`, and that is the one place this file
    duplicates rather than reuses. It needs the payload that produced each
    line in order to hang the cemetery cross-reference off it, and
    `_scene_lines` returns finished strings with the payloads discarded. The
    dedup rule is copied deliberately and must stay identical: two ART_IMAGE
    improvements can be different images depicting the same subject, and
    printed twice they read as a bug rather than as two engravings.

    Re-indented to 4, because curate's lines carry the 3-space inset that
    hangs them under an artifact's line in the liner notes. Left alone, the
    scene sat one column left of the object and the ledger around it, which
    reads as a broken list rather than as registers of one plaque.
    """
    lines, seen = [], []
    for payload in work.get("scenes") or []:
        depiction = format_artifact_scene(payload)
        if not depiction or depiction in seen:
            continue
        seen.append(depiction)
        lines.append(" " + depiction)

        # Indented one step DEEPER than the depiction, so it reads as
        # belonging to the scene above it rather than to the work. Only
        # visible on a piece with several engravings, which is why the
        # agreed sample -- a single-scene death -- could not show it:
        #
        #     It bears the dwarves — The dwarves are traveling.
        #     It commemorates the founding of Boatmurdered in the year 100.
        #     It bears the forgotten beast.        <- reads as one flat list,
        #     It bears the guineafowls.               commemoration floating
        #
        # Inline (the liner notes' layout) has no such ambiguity, which is
        # exactly why splitting the line needed a second look.
        commemoration = format_commemoration(payload)
        if commemoration:
            lines.append(f"      {commemoration}")

        # The join the whole of phase 15 exists for. Only ever on ids: the
        # depicted element string and the slab's name for one figure are
        # close enough to tempt a match and different enough to burn you --
        # "Geshud Relicecru" against "Geshud Zanegutal \"Relicecru\"".
        subject = payload.get("event_subject_hf")
        if subject is not None and subject in remembered_hfs:
            lines.append("      a slab in this fort's cemetery names the "
                         "same figure")
    return lines


def work_name(work):
    """What to call the object.

    DF's own `getReadableDescription`, which for an artifact returns its name
    and nothing else (see GOTCHAS) — "Eshomumer, Silentblush (Shield)". Both
    streams carry it, so an id only surfaces for a piece logged before the
    sweep wrote names, where there is nothing to recover it from: the object
    is in the game, not in the log.
    """
    name = work.get("name")
    if name and str(name) != "nan":
        return str(name)
    item_id = work.get("item_id")
    return f"artifact #{item_id}" if item_id is not None else "an artifact"


def object_line(work):
    """Material and decorations, as the sentence `curate` already builds.

    Reuses `curate.improvement_clauses` outright rather than re-deriving it, which
    is what keeps a crown from reading one way in the liner notes and another
    on its own plaque. DF stores these as facts and generates the prose into
    a UI buffer no hook can read, so the sentence is composed here — see
    curate's note above `_IMPROVEMENT_CLAUSES`.
    """
    material = work.get("material")
    clauses = improvement_clauses(work.get("improvements"))
    if material and clauses:
        return f"Made of {material}, {phrasing.join(clauses)}."
    if material:
        return f"Made of {material}."
    if clauses:
        return f"It is {phrasing.join(clauses)}."
    return None


def work_ledger(work):
    """What the log knows that the object does not say.

    Lowercase and dot-separated, the same register the cemetery's ledger
    uses and for the same reason: the object is the fort's voice, this is the
    record's, and the two must not look like they are competing.

    Says as little as it can get away with. "This fort never logged its
    making" is true of 23 of 29 real pieces, and printed on each of them it
    stops being information and becomes a drone — the header already said how
    many arrived some other way, and the *absence* of the object line says
    which ones. So an acquired piece gets its engraving's date alone.
    """
    if work.get("made_here"):
        parts = [f"made here · {work.get('made_season')} {work.get('made_year')}"
                 if work.get("made_season")
                 else f"made here · year {work.get('made_year')}"]
        if work.get("maker"):
            parts.append(f"by {work['maker']}")
        if work.get("no_engraving"):
            # A fact about the object, not about our reading of it: this
            # piece carries no ART_IMAGE improvement at all. Only sayable
            # because a creation row lists every improvement.
            parts.append("bears no engraved scene")
        return " · ".join(parts)

    if work.get("unread"):
        return "its engraving has not been read yet"
    if work.get("engraved_year") is not None:
        return f"engraved in year {work['engraved_year']}"
    return None


# ---------------------------------------------------------------------------
# The Overview
# ---------------------------------------------------------------------------

# DF's own words for a region's surroundings, as the 3x3 grid the embark
# screen shows: savagery across, evilness down.
#
# **The BANDS are documented and the NAMES are not.** df.region.xml:289 and
# :292 give the numeric cuts verbatim -- evilness "0-32=Good, 33-65=Neutral,
# 66-100=Evil" and savagery "0-32=Calm, 33-65=Neutral, 66-100=Savage" -- but
# the nine combined labels come from the DF wiki's Surroundings page, not from
# df-structures or DFHack. So the raw savagery and evilness numbers are always
# printed beside the label: if a band is ever wrong, it is wrong next to the
# evidence rather than instead of it.
_SURROUNDINGS = {
    ("good", "calm"): "Serene",
    ("good", "neutral"): "Mirthful",
    ("good", "savage"): "Joyous Wilds",
    ("neutral", "calm"): "Calm",
    ("neutral", "neutral"): "Wilderness",
    ("neutral", "savage"): "Untamed Wilds",
    ("evil", "calm"): "Sinister",
    ("evil", "neutral"): "Haunted",
    ("evil", "savage"): "Terrifying",
}


def _band(value):
    """Which third of 0-100 a worldgen field sits in."""
    if value is None or str(value) == "nan":
        return None
    value = int(value)
    if value <= 32:
        return "low"
    return "mid" if value <= 65 else "high"


def land(terrain):
    """What kind of country the Codex's threshold flies over, or None.

    The lead region only, and only what changes how the land is drawn: its
    biome in DF's words, the thirds its evilness and savagery fall in (the
    same cuts as the Surroundings label), and its vegetation. None when the
    log holds no survey, or the survey never resolved a biome caption: the
    threshold then shows bare hills and names no biome rather than guess one.
    """
    regions = (terrain or {}).get("regions") or []
    lead = regions[0] if regions else {}
    if not lead.get("biome_type"):
        return None
    vegetation = lead.get("vegetation")
    return {
        "biome": str(lead["biome_type"]).lower(),
        "evil": _band(lead.get("evilness")),
        "savage": _band(lead.get("savagery")),
        "vegetation": (None if vegetation is None or str(vegetation) == "nan"
                       else int(vegetation)),
    }


def _surroundings(region):
    """DF's name for how dangerous this place is, or None."""
    evil = {"low": "good", "mid": "neutral", "high": "evil"}.get(
        _band(region.get("evilness")))
    savage = {"low": "calm", "mid": "neutral", "high": "savage"}.get(
        _band(region.get("savagery")))
    if evil is None or savage is None:
        return None
    return _SURROUNDINGS.get((evil, savage))


# `region_map_entry.temperature` is a 0-100 WORLDGEN PARAMETER, not a
# temperature in Urists — and the field's own df-structures comment says
# otherwise, which is how this shipped wrong and then got printed.
#
# That comment ("Urists. 10000 Urists=0 Celsius...") describes what a Urist is,
# correctly, and Urists are what DF uses for tile and item temperatures. It is
# not what this field holds. The decisive evidence sits one line ABOVE the
# block (df.region.xml:284): *"bay12: actually an int16 array indexed by
# worldgen_range_type"* — and that enum (df.d_basics.xml:4718) runs ELEVATION,
# RAINFALL, VEGETATION, **TEMPERATURE**, EVIL, DRAINAGE, VOLCANISM, SAVAGERY.
# These fields are the worldgen sliders, all on one scale.
#
# Measured, which is what settled it: the first real survey returned
# `temperature: 49`, sitting among rainfall 69, vegetation 69, drainage 58,
# salinity 66, savagery 17. Converted as Urists that rendered
# **"-5528 °C on average"**, printed under a biome DF itself calls *Temperate*,
# in a fort whose dwarves were outdoors gathering plants.
#
# The lesson is narrower than "check your sources": the citation was real and
# the field's own comment was the trap. A unit conversion has no failure mode
# short of reading the number it produces — no test would have caught this,
# because a test would have asserted the same wrong arithmetic.
#
# So temperature prints as what it is, a slider among sliders. DF's own
# temperature WORD is already in the biome caption ("Temperate Conifer
# Forest"), which is the readable form and costs no inference.


def _biome_phrase(regions):
    """The embark in one clause — "a temperate freshwater marsh, edged with
    taiga forest".

    Built from the CAPTION only. Where a survey carries no caption the phrase
    is declined outright rather than falling back to the enum key: the key
    reads as `SWAMP_TEMPERATE_FRESHWATER`, and prose that reads as an enum
    name is the exact defect phase 9 shipped three times. The key still gets
    printed, on the data line below, where a token that looks like a token is
    honest.

    Only regions holding at least a twentieth of the embark are named. A
    4x4 embark can clip the corner of a fifth region across two sample
    points, and listing that alongside the marsh the fort is dug into would
    make the sentence a list rather than a description.

    Each share rides inside the clause rather than on a line of its own.
    The first draft ended the block with "2 world regions lie under the
    embark; 70% of it is this one", which needed the reader to hold the
    previous sentence in mind to learn which "one" — a fact separated from
    the thing it is about.
    """
    # Two world regions can hold one biome, and are then one thing to say.
    shares = {}
    for region in regions:
        if region.get("biome_type"):
            shares.setdefault(region["biome_type"], []).append(region.get("share") or 0)
    named = [{"biome_type": biome, "share": sum(parts)} for biome, parts in shares.items()]
    named.sort(key=lambda region: -region["share"])
    if not named:
        return None

    def clause(region):
        text = str(region["biome_type"]).lower()
        share = _percent(region.get("share"))
        return f"{text} ({share})" if share else text

    lead = clause(named[0])
    phrase = f"{phrasing.article(lead).capitalize()} {lead}"
    edges = [clause(r) for r in named[1:] if (r.get("share") or 0) >= 0.05]
    if edges:
        phrase += f", edged with {phrasing.join(edges)}"
    return phrase + "."


def ground_lines(terrain):
    """The Ground: what the fort is dug into."""
    lines = _section_heading("The Ground", terrain.get("as_of"), "Surveyed")
    regions = terrain.get("regions") or []
    if not regions:
        lines += [
            "",
            "  No survey of this fort's terrain is in the log.",
            "  It is taken once per sitting, on the first daily sweep; a log",
            "  written before the survey existed carries none.",
        ]
        return lines

    lines.append("")
    phrase = _biome_phrase(regions)
    if phrase:
        lines.append(f"  {phrase}")

    lead = regions[0]
    english = lead.get("region_english")
    native = lead.get("region_name")
    if english and native and english != native:
        lines.append(f"  The region is {english} — {native} in the tongue "
                     "of the fort.")
    elif english or native:
        lines.append(f"  The region is {english or native}.")

    # The ledger register again: dot-separated, obviously data. Split across
    # two lines -- danger first, then climate -- because one line of seven
    # facts ran past 100 characters and the TUI wrapped it at whatever column
    # the pane happened to be, which reads as a broken line rather than as
    # two registers. Splitting on meaning survives any pane width.
    #
    # `Untamed Wilds` keeps DF's capitalisation even though the rest of the
    # ledger is lowercase: it is the game's own proper noun for the place, and
    # lowercased at the head of a line it read as a typo.
    danger, climate = [], []
    surroundings = _surroundings(lead)
    if surroundings:
        danger.append(surroundings)
    for label, key in (("savagery", "savagery"), ("evil", "evilness")):
        value = lead.get(key)
        if value is not None and str(value) != "nan":
            danger.append(f"{label} {int(value)}")
    for label, key in (("rainfall", "rainfall"), ("drainage", "drainage"),
                       ("vegetation", "vegetation"),
                       ("temperature", "temperature")):
        value = lead.get(key)
        if value is not None and str(value) != "nan":
            climate.append(f"{label} {int(value)}")
    if not phrase and lead.get("biome"):
        # The enum key, printed here rather than in prose. See _biome_phrase.
        danger.append(f"biome {lead['biome']}")
    if danger:
        lines.append("  " + " · ".join(danger))
    if climate:
        lines.append("  " + " · ".join(climate))

    x, y, z = (terrain.get("x_count"), terrain.get("y_count"),
               terrain.get("z_count"))
    if x and y and z:
        lines.append(f"  The map is {x} × {y} tiles and {z} levels deep.")
    return lines


def living_lines(overview):
    """The Living: how many, and how they are."""
    spirits = overview.get("spirits") or {}
    lines = _section_heading("The Living", spirits.get("as_of")
                             or overview.get("population_as_of"))
    population = overview.get("population")
    if population is None:
        lines += [
            "",
            "  This log records no population count.",
        ]
        return lines

    lines.append("")
    sentence = f"  {phrasing.count(population, 'citizen')}"
    peak, low = overview.get("peak"), overview.get("low")
    if peak is not None and population >= peak:
        sentence += ", the most this fort has held"
    elif peak is not None and peak > population:
        sentence += f", down from {peak}"
        if overview.get("peak_year") is not None:
            sentence += f" {phrasing.in_year(overview['peak_year'])}"
    lines.append(sentence + ".")
    if low is not None and peak is not None and low != peak:
        lines.append(f"  It has been as few as {low}"
                     + (f", {phrasing.in_year(overview['low_year'])}."
                        if overview.get("low_year") is not None else "."))

    categories = spirits.get("categories") or []
    if not categories:
        lines += [
            "",
            "  No census of their spirits is in the log. It is taken once per",
            "  in-game day, so one sitting with the current logger fills it.",
        ]
        return lines

    lines.append("")
    widest = max((row["count"] for row in categories), default=0)
    for row in categories:
        # Scaled to the largest band rather than to the population: a fort
        # where everyone is Content would otherwise draw one full bar and six
        # empty ones, which is true and shows nothing. The counts are the
        # absolute reading; the bars are for the shape.
        share = (row["count"] / widest) if widest else 0
        bar = _bar(share, 22) if row["count"] else ""
        lines.append(f"  {row['name']:<11}{row['count']:>3}  {bar}".rstrip())

    median = spirits.get("median")
    counted = spirits.get("counted") or 0
    if median and counted:
        above, below = spirits.get("above", 0), spirits.get("below", 0)
        lines.append("")
        lines.append(f"  {median['name']} in the middle — {above} of "
                     f"{counted} above Content, {below} below it.")
    if spirits.get("soulless"):
        # Reported rather than binned. DFHack's own getStressCategory would
        # have called these Content (Units.cpp:2119-2123); saying so would be
        # inventing a mood for a dwarf DF has no mind for.
        count = spirits["soulless"]
        lines.append(f"  {count} {'has' if count == 1 else 'have'} no soul to "
                     "read; not counted above.")
    return lines


def estate_lines(cemetery, museum):
    """The Estate: what the fort has made and whom it has lost.

    Every number here is the cemetery's or the museum's own, recomputed
    nowhere. Two summaries of one collection that can disagree is worse than
    no summary, and each section's census date travels with its own numbers --
    on the real fort the slab sweep last succeeded in autumn and the artifact
    sweep in winter of the same year.
    """
    lines = _section_heading("The Estate", None)
    body = False

    pieces = (museum or {}).get("pieces") or []
    if pieces:
        body = True
        lines.append("")
        made = (museum or {}).get("made_here") or 0
        lines.append(f"  {phrasing.count(len(pieces), 'work')} of art "
                     f"{'has' if len(pieces) == 1 else 'have'} been seen in "
                     f"this fort; {made} it was seen to make.")
        lines.append("    · " + _counted_on(museum.get("as_of")))

    graves = (cemetery or {}).get("graves") or []
    race = (cemetery or {}).get("fort_race")
    if graves or (cemetery or {}).get("race_deaths"):
        body = True
        lines.append("")
        if race and cemetery.get("race_deaths"):
            remembered = cemetery.get("remembered", 0)
            lines.append(f"  {cemetery['race_deaths']} "
                         f"{phrasing.pluralize(race)} have died here; {remembered} "
                         f"{'is' if remembered == 1 else 'are'} named in stone.")
        if graves:
            sentence = f"  {phrasing.count(len(graves), 'memorial slab')} stand"
            if cemetery.get("unjoined"):
                sentence += (f", {cemetery['unjoined']} of them for a figure "
                             "no logged death matches")
            lines.append(sentence + ".")
            lines.append("    · " + _counted_on(cemetery.get("as_of")))

    if not body:
        lines += ["", "  Nothing has been swept yet — no artifacts, no slabs."]
    return lines


def _counted_on(as_of):
    if as_of and as_of.get("season") and as_of.get("year") is not None:
        return f"counted {as_of['season']} {as_of['year']}"
    return "date of counting unknown"


def render_overview(overview, cemetery=None, museum=None):
    """The Overview section, as lines.

    The only section that answers "how is my fort" in one screen, which is
    why it leads the tab — and the only one assembled from several censuses,
    which is why the dates sit on the blocks rather than on the page. Three
    of its four blocks are dated by their own sweep and the fourth (The Fort)
    is dated by nothing, because a fort's name and its years are not
    observations.
    """
    identity = overview.get("identity") or {}
    lines = _section_heading("The Fort", None)
    lines.append("")
    name = identity.get("fort_name")
    world = identity.get("world_name")
    if name and world:
        lines.append(f"  {name}, in the world of {world}.")
    elif name or world:
        lines.append(f"  {name or world}.")
    else:
        lines.append("  This log does not name its fort.")
    group = identity.get("group_name")
    if group and group != name:
        # The site and the group have different names and only one is the name
        # the player knows -- see fort_identity in the Lua. Worth printing
        # because the group's name is the one DF's own legends screens use.
        lines.append(f"  Its people are {group}.")
    first, last = overview.get("first_year"), overview.get("last_year")
    if first is not None and last is not None:
        span = last - first + 1
        lines.append(f"  Years {first} to {last} in this log, {span} of them."
                     if span > 1 else f"  Year {first} in this log.")

    lines.append("")
    lines += ground_lines(overview.get("terrain") or {})
    lines.append("")
    lines += living_lines(overview)
    lines.append("")
    lines += estate_lines(cemetery, museum)
    return lines


# ---------------------------------------------------------------------------
# The Depths
# ---------------------------------------------------------------------------

# How many levels get their own row. Above this the tail is collapsed into one
# line: a fort touches every level it has ever dug through, and a table with
# forty rows of 0% buries the six that matter.
_DEPTH_ROWS = 8

# Don't draw a "last year" column on less data than this. Twelve passes a day
# means 240 is about twenty days of one dwarf, below which the column is
# noise wearing the same shape as a measurement.
_RECENT_MINIMUM = 240


def _depth_label(depth):
    """A level's position relative to the surface, for the table column.

    None when the surface is unknown, which is a real state rather than a
    formatting problem: nothing in DF marks the surface, so until a citizen
    has been seen under open sky there is no baseline to measure from.
    """
    if depth is None:
        return ""
    if depth == 0:
        return "surface"
    if depth > 0:
        return f"{depth} down"
    return f"{-depth} up"


# Wide enough for the widest label plus a space. `_DEPTH_LABEL` was 8, which is
# exactly the width of "115 down" on a 186-level map, so the bar butted
# straight against the label — `24  115 down█░░░` — and read as a broken row.
# A column sized to its widest known value has no gutter left.
_DEPTH_LABEL = 9


def _depth_phrase(depth):
    """The same fact in prose rather than in a column.

    Separate from `_depth_label` because a table column and a sentence want
    opposite things. "Busiest: level 108, 4 down." was the column form pasted
    into prose and it reads as clipped notes; a sentence has room to say what
    the number counts.
    """
    if depth is None:
        return None
    if depth == 0:
        return "at the surface"
    unit = "level" if abs(depth) == 1 else "levels"
    return (f"{depth} {unit} below the surface" if depth > 0
            else f"{-depth} {unit} above the surface")


def render_depths(depths):
    """The Depths section, as lines.

    The one state section built from accumulated sightings rather than from
    the newest sweep, because "where does this fort happen" is a question
    about elapsed time.

    **Levels are named by DF's own elevation wherever the log allows it.** The
    first playtest reported this fort's busiest level as 142 while the player's
    screen called it 13 — correct data under a number nobody has ever seen,
    which reads as "my fort is missing from this table". `unit.pos.z` is a raw
    map block index; DF displays `z + region_z - 100`, and `region_z` is now on
    the terrain survey. A log written before that falls back to raw indices and
    **says so**, because silently printing a number that disagrees with the
    game is the failure this section just had.

    `at work` is printed beside the share rather than folded into it. Any
    single "activity" number would be a weighting nobody chose, and the two
    columns disagree in the way that is worth seeing — a level can hold a
    quarter of the fort's presence and almost none of its work, which is what
    a dormitory looks like from here.
    """
    levels = depths.get("levels") or []
    # No "as of", deliberately. Every other section here is a snapshot, so a
    # single date is exactly what it means; this one accumulates every
    # sighting the log holds, and stamping it "Census taken winter 118" would
    # describe a whole fort's history as a moment.
    lines = _section_heading("The Depths", None)
    first, last = depths.get("first_year"), depths.get("last_year")
    if levels and first is not None and last is not None:
        lines.append(f"  Sightings from year {first} to {last}."
                     if first != last else f"  Sightings from year {first}.")
    if not levels:
        lines += [
            "",
            "  No citizen has been seen on any level yet.",
            "  Their positions are sampled twelve times an in-game day and",
            "  written once a day; a log written before that existed, or a",
            "  sitting shorter than a day, carries none.",
        ]
        return lines

    dated = depths.get("elevation_offset") is not None

    lines.append("")
    lines.append(f"  {depths.get('sightings', 0):,} sightings of a citizen on "
                 f"a level, over {depths.get('samples', 0):,} passes.")
    lines.append("  Presence, not work done — a level can hold a quarter of "
                 "the fort and none of its labour.")
    if not dated:
        # The one case where the numbers cannot be trusted against the game.
        # Stated in the body rather than in a footnote: a reader who takes a
        # raw index for an elevation has been misled by us, not by DF.
        lines.append("  Levels are raw map indices, NOT the elevations the "
                     "game shows — this log")
        lines.append("  predates the survey field that converts them. One "
                     "more sitting fixes it.")

    # Two layouts, because the two modes carry different amounts. An elevation
    # stands alone ("13", "-106"); a raw index needs its depth beside it to
    # mean anything at all, which is the only reason that column still exists.
    heading = "elevation" if dated else "level"
    width = 11 if dated else _DEPTH_LABEL + 6
    header = f"   {heading:<{width}}{'':<{_BAR_WIDTH}}  share  at work"
    recent = (depths.get("recent_sightings") or 0) >= _RECENT_MINIMUM
    recent = recent and depths.get("recent_year") != depths.get("first_year")
    if recent:
        # Named, not just numbered: a bare "118" above a percent column reads
        # as a quantity rather than as the year it is scoped to.
        header += f"  {phrasing.in_year(depths['recent_year'])}"
    lines.append("")
    lines.append(header)
    lines.append("  " + "─" * (len(header) - 2))

    shown = levels[:_DEPTH_ROWS]
    # Scaled to the BUSIEST level rather than to the whole fort, the same rule
    # the Spirits histogram uses and for the same reason. On the first real
    # fort one level held 64% of all presence, so every other row drew a single
    # cell — `█░░░░░░░░░░░░░░░░░` seven times over, true and showing nothing.
    # The share column beside it carries the absolute reading.
    widest = max((level.get("share") or 0 for level in shown), default=0)
    # Ranked to choose, ordered by level to read. The ranking is already
    # visible in the bars, and a fort read top-to-bottom is a fort you can
    # picture; a table sorted by share alone scrambles the place itself.
    for level in sorted(shown, key=lambda r: -r["z"]):
        if dated:
            # Elevation alone. Depth below a derived surface is not printed
            # here because DF's numbers already carry it — 13 against -106
            # needs no annotation — and because that surface was chosen by
            # where dwarves happened to walk outdoors, so it could move
            # between sittings and renumber every row.
            label = f"{level['elevation']:>9}  "
        else:
            label = (f"{level['z']:>4}  "
                     f"{_depth_label(level.get('depth')):<{_DEPTH_LABEL}}")
        relative = ((level.get("share") or 0) / widest) if widest else 0
        row = (f"  {label}{_bar(relative)}"
               f"{_percent(level.get('share')):>6}"
               f"{_percent(level.get('working_share')):>9}")
        if recent:
            row += f"{_percent(level.get('recent_share')):>9}"
        lines.append(row.rstrip())

    tail = levels[_DEPTH_ROWS:]
    if tail:
        share = sum(level.get("share") or 0 for level in tail)
        lines.append(f"   {len(tail)} quieter levels hold "
                     f"{_percent(share)} between them.")

    lines.append("")
    busiest = levels[0]
    lines.append(f"  Busiest: {_where(busiest, dated)}.")
    deepest = min(levels, key=lambda r: r["z"])
    if deepest["z"] != busiest["z"]:
        lines.append(f"  Deepest anyone was seen: {_where(deepest, dated)}.")
    low, high = depths.get("open_air_low"), depths.get("open_air_high")
    if dated and low is not None:
        # Replaces "surface" as the spatial cue, and is a fact rather than a
        # datum: these are the elevations someone was actually seen standing
        # under open sky at. Levels holding under 1% of the open-air sightings
        # are excluded upstream, so one dwarf up a hill does not widen it.
        lines.append(f"  Open sky was seen at elevation {low}"
                     + (f" up to {high}." if high != low else "."))
    return lines


def _where(level, dated):
    """One level, named the way the reader's game names it."""
    if dated:
        return f"elevation {level['elevation']}"
    where = _depth_phrase(level.get("depth"))
    return f"level {level['z']}" + (f", {where}" if where else "")


def grave_name(grave):
    """Who the stone is for.

    Resolved in Lua at capture time, because an id is meaningless without
    the world that produced it and Python only ever sees the JSONL. A grave
    whose death never joins still reads correctly because of this — the join
    buys the link to the survival table, not the readable line.
    """
    name = grave.get("name")
    if name and str(name) != "nan":
        return str(name)
    race = grave.get("race_name")
    if race and str(race) != "nan":
        return f"an unnamed {race}"
    return "someone the stone no longer names"


def render_page(section_lines, label, crest="fort", width=None):
    """One section under the view's own heading — what a sub-tab shows.

    The heading repeats on every sub-tab on purpose. A section is reachable
    on its own (`--fort` prints them, the TUI shows one at a time, either can
    be copied out), and a page of graves that does not say which fort or over
    what span is a page that means nothing once it leaves the screen.

    `crest` is the emblem set beside the heading, and differs per sub-tab —
    the repeated heading is what makes a section portable, but four
    identical pictures are what would make the sub-tabs feel like one page
    that failed to change. The drawing is the fastest signal of which of the
    four you are looking at, faster than reading the section rule. Pass None
    for the heading alone. See crests.py.

    `width` is the columns the pane has. It only affects the heading block,
    which is the one part of this page whose length is not under our control
    -- a fort with a long name pushes the title past the pane, and a title
    the terminal wraps lands its second half on top of the drawing. The
    section bodies below are already written to the 67 columns the rules
    use. None means "assume that 67", which is right for `--fort`, whose
    output goes to a file or a pipe and is not being laid out by anyone.

    The census date is NOT here: it belongs to the sweep that produced the
    section, not to the view. See `_section_heading`.
    """
    heading = f"State of the fort — {label}"
    head = crests.beside(crest, [heading, "═" * len(heading),
                                 "Fort-wide, every session in this log."],
                         width=width)
    return "\n".join(head + [""] + list(section_lines))


def render_cemetery_page(cemetery, label, width=None):
    return render_page(render_cemetery(cemetery), label, crest="cemetery",
                       width=width)


def render_museum_page(museum, label, width=None):
    return render_page(render_museum(museum), label, crest="museum",
                       width=width)


def render_bestiary(bestiary):
    """The Bestiary section. Undated like the Depths: it accumulates."""
    return _section_heading("The Bestiary", None) + [""] + (
        bestiary_module.render(bestiary))


def render_bestiary_page(bestiary, label, width=None):
    return render_page(render_bestiary(bestiary), label, crest="bestiary",
                       width=width)


def render_overview_page(overview, label, cemetery=None, museum=None,
                         width=None):
    return render_page(render_overview(overview, cemetery, museum), label,
                       crest="fort", width=width)


def render_depths_page(depths, label, width=None):
    return render_page(render_depths(depths), label, crest="depths",
                       width=width)


def render(cemetery, label, museum=None, overview=None, depths=None,
           bestiary=None):
    """The whole State of the fort view as text — every section, in order.

    What `--fort` prints, and what the TUI splits across sub-tabs. Every
    section after the first is optional so a caller holding only a cemetery
    still renders, which is the shape every call site had before the museum
    existed — and the shape `tests/` still uses for the cemetery's own cases.

    Order follows the tab: the Overview first, because it is the only section
    that summarises the others, then the Depths, then the two collections it
    points at.
    """
    sections = []
    if overview is not None:
        sections += list(render_overview(overview, cemetery, museum))
    if depths is not None:
        sections += ([""] if sections else []) + list(render_depths(depths))
    if sections:
        sections.append("")
    sections += list(render_cemetery(cemetery))
    if bestiary is not None:
        sections += [""] + list(render_bestiary(bestiary))
    if museum is not None:
        sections += [""] + list(render_museum(museum))
    return render_page(sections, label)
