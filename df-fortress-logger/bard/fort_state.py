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

from bard.curate import (
    _fmt_artifact_scene, _fmt_commemoration, _fmt_unit_death,
    _improvement_clauses, _join, _pluralize, _who,
)


# A slab may be engraved and erected for someone the log never saw die: a
# dwarf lost before the logger existed, or under a build too old to record a
# historical figure id. That is a fact about the fort's memory being older
# than ours, not a failure to look up.
NO_DEATH_NOTE = ("no death in this log — the stone remembers someone the "
                 "logger never saw die")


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


def _engraving_lines(description):
    """DF's engraved text, as the lines the stone is cut in.

    **Verbatim** apart from whitespace and DF's own separator.
    `curate._tidy_df_text` exists for `getName` output, which arrives glued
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

    Only visible by rendering it. No assertion about `_engraving_lines`
    would have caught it, because that function was right.
    """
    if not lines:
        return []
    if len(lines) == 1:
        return [f"{indent}❝ {lines[0]} ❞"]
    body = [f"{indent}  {line}" for line in lines[1:-1]]
    return [f"{indent}❝ {lines[0]}"] + body + [f"{indent}  {lines[-1]} ❞"]


def _ledger_line(death, season=None, stone_speaks=False):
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

    year = death.get("death_year")
    dated = None
    if year not in (None, "") and str(year) != "nan":
        # Season comes off the death's ENVELOPE, not its payload -- there is
        # no death season in the payload, and "winter 425" reads as a date
        # where a bare "year 425" reads as a database field.
        dated = f"{season} {int(year)}" if season else f"year {int(year)}"

    if stone_speaks:
        return f"in this log: {dated}" if dated else "in this log"

    # _fmt_unit_death produces a full sentence about the unit; the grave has
    # already named them one line above, so only the predicate is wanted.
    sentence = _fmt_unit_death(death).rstrip(".")
    who = _who(death)
    if sentence.startswith(who):
        sentence = sentence[len(who):].strip()
    parts = [p for p in (sentence, dated) if p]
    return " · ".join(parts) or "in this log"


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
        return lines

    lines.append("")
    lines.append(f"  {_count(len(graves), 'slab')} stand.")

    # The fort's conscience in one line, and the reason `hist_figure_id` had
    # to land first. It undercounts on a fresh install — slabs engraved
    # before the logger existed are invisible until a sweep sees them — and
    # self-corrects after one sitting, since the sweep walks every standing
    # slab rather than only new ones.
    race = cemetery.get("fort_race")
    if race and cemetery.get("race_deaths"):
        remembered = cemetery.get("remembered", 0)
        lines.append(
            f"  {cemetery['race_deaths']} {_plural_race(race)} have died "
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

    for grave in graves:
        engraving = _engraving_lines(grave.get("description"))
        lines.append("")
        lines.append(f"  ⚰ {_grave_name(grave)}")
        lines += _quoted(engraving)
        lines.append("    " + _ledger_line(grave.get("death"),
                                           grave.get("death_season"),
                                           stone_speaks=bool(engraving)))

    return lines


def _section_heading(title, as_of):
    """A section's rule, and the date its census was taken.

    Dated per SECTION rather than per page, which the museum is what forced:
    the slab sweep and the artifact sweep are separate sweeps that succeed at
    different moments, so one shared "as of" would be right for at most one
    of them. A state panel that hides when it was taken quietly ages into a
    lie, and a panel that dates itself from someone else's sweep is worse —
    it ages into a lie while looking careful.
    """
    lines = [f"── {title} " + "─" * max(4, 64 - len(title))]
    if as_of and as_of.get("season") and as_of.get("year") is not None:
        lines.append(f"  Census taken {as_of['season']} {as_of['year']}.")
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
    # traded away goes on appearing -- see ingest.build_museum. The header
    # is where that limit gets stated, in the sentence a reader starts on.
    lines.append(f"  {_count(len(pieces), 'work')} "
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
        lines.append(f"  ✦ {_work_name(work)}")
        body = _object_line(work)
        if body:
            lines.append(f"    {body}")
        lines += _scene_block(work, museum.get("remembered_hfs") or frozenset())
        ledger = _ledger(work)
        if ledger:
            lines.append(f"    {ledger}")

    return lines


def _scene_block(work, remembered_hfs):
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
        depiction = _fmt_artifact_scene(payload)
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
        commemoration = _fmt_commemoration(payload)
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


def _work_name(work):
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


def _object_line(work):
    """Material and decorations, as the sentence `curate` already builds.

    Reuses `_improvement_clauses` outright rather than re-deriving it, which
    is what keeps a crown from reading one way in the liner notes and another
    on its own plaque. DF stores these as facts and generates the prose into
    a UI buffer no hook can read, so the sentence is composed here — see
    curate's note above `_IMPROVEMENT_CLAUSES`.
    """
    material = work.get("material")
    clauses = _improvement_clauses(work.get("improvements"))
    if material and clauses:
        return f"Made of {material}, {_join(clauses)}."
    if material:
        return f"Made of {material}."
    if clauses:
        return f"It is {_join(clauses)}."
    return None


def _ledger(work):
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


def _grave_name(grave):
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


def _plural_race(race):
    """DF's creature plurals can't be guessed ("rodent men", "ibexes"), so
    this is `curate`'s fallback rule rather than a `+s`. It gets the fort's
    own race right, which is the only one this line ever uses: dwarf →
    dwarves."""
    return _pluralize(str(race))


def _count(number, noun):
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def render_page(section_lines, label):
    """One section under the view's own heading — what a sub-tab shows.

    The heading repeats on every sub-tab on purpose. A section is reachable
    on its own (`--fort` prints them, the TUI shows one at a time, either can
    be copied out), and a page of graves that does not say which fort or over
    what span is a page that means nothing once it leaves the screen.

    The census date is NOT here: it belongs to the sweep that produced the
    section, not to the view. See `_section_heading`.
    """
    heading = f"State of the fort — {label}"
    return "\n".join([heading, "═" * len(heading),
                      "Fort-wide, every session in this log.", ""]
                     + list(section_lines))


def render_cemetery_page(cemetery, label):
    return render_page(render_cemetery(cemetery), label)


def render_museum_page(museum, label):
    return render_page(render_museum(museum), label)


def render(cemetery, label, museum=None):
    """The whole State of the fort view as text — every section, in order.

    What `--fort` prints, and what the TUI splits across sub-tabs. `museum`
    is optional so a caller holding only a cemetery still renders, which is
    the shape every call site had before the museum existed.
    """
    sections = list(render_cemetery(cemetery))
    if museum is not None:
        sections += [""] + list(render_museum(museum))
    return render_page(sections, label)
