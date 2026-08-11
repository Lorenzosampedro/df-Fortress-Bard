"""State of the fort — what the fortress IS, rather than what happened to it.

The liner notes (`curate.py`) narrate a session: a slice of time, in order.
The charts (`charts.py`) count the whole fort's history. Neither answers
"what does this place look like right now", because the logger is
event-driven by design — it captures *change* well and *current state* not at
all. This module is the third view, built from census events the Lua script
sweeps rather than from things that happened.

It has exactly one section so far: the cemetery. That is deliberate. A
container designed in the abstract is a guess; a container with one real
occupant in it has already been told something by the occupant.

Presentation only. Everything here reads the structures `ingest` builds and
composes text — no joining, no classifying, so the wording stays revisable
against logs already on disk.
"""

from bard.curate import _fmt_unit_death, _pluralize, _who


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
    lines = ["── The Cemetery " + "─" * 50]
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


def render(cemetery, label):
    """The whole State of the fort view as text.

    One section today. New sections append here rather than nesting, and
    each is expected to carry its own "as of" date: a census is only ever a
    statement about the moment it was taken, and a panel that hides that
    quietly ages into a lie.
    """
    heading = f"State of the fort — {label}"
    lines = [heading, "═" * len(heading)]

    as_of = cemetery.get("as_of")
    scope = "Fort-wide, every session in this log."
    if as_of and as_of.get("season") and as_of.get("year") is not None:
        scope += f"  Census taken {as_of['season']} {as_of['year']}."
    lines += [scope, ""]

    lines += render_cemetery(cemetery)
    return "\n".join(lines)
