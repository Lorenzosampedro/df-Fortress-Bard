"""English-language helpers shared by everything that writes prose.

These used to live in `curate.py`, under a "Small shared helpers" heading,
and they were shared in the most literal sense: `fort_state.py` and
`app.py` both reached past the underscore and imported them by their
private names. Three modules deep in one module's privates is a seam
asking to be drawn, so it is drawn here.

The rule for what belongs in this file: it must be about **English**, not
about Dwarf Fortress events. `article("olm man")` needs to know how
English spells indefinite articles; it does not need to know that an olm
man killed anybody. Anything that knows what an event *means* -- which
payload key holds the killer, when a death is worth narrating -- stays in
`curate.py` with the other formatters.

That line matters because of the bug this module exists to prevent.
`curate` and `fort_state` had each grown their own `_article`, and they
disagreed: curate's knew that "unicorn" opens on a consonant sound and
takes "a", fort_state's returned "an unicorn". Both were correct against
their own tests. Neither test could see the other. Per CLAUDE.md that is
the exact failure mode unit tests are blind to -- two functions that are
each right and disagree with each other -- so there is now one of each.
"""

import re
import textwrap


def in_year(year):
    """"in 114", but "in year 9": below 100 a bare number does not read as one."""
    return "in " + year_of(year)


def year_of(year):
    return f"year {year}" if 0 <= int(year) < 100 else str(year)


def race_label(payload, prefix="race_"):
    """Readable species name, falling back to the raw id.

    race_name is logged by the Lua script, but only since phase 5 -- rows
    logged before that carry the integer id alone and can't be resolved
    after the fact (the raws live in the game process, not the log).
    """
    name = payload.get(prefix + "name")
    if name:
        return str(name)
    raw_id = payload.get(prefix.rstrip("_"))
    return f"creature #{raw_id}" if raw_id not in (None, -1) else None


def who(payload):
    return payload.get("name") or race_label(payload) or "someone"


def is_named_individual(payload):
    """Does this unit have a personal name, or just a species label?

    DF writes a named unit as `Åleamena "Vigorsprings", Rodent Woman
    Spearman` -- personal name, optional nickname in quotes, then the
    species after a comma. An anonymous one is the bare species-and-
    profession label: `Rodent Man Spearman`, `Ibex (tame)`. So the comma or
    the quote is the marker; a species label carries neither.

    Deliberately not "does the name contain the race name": the race name
    is the species token, and DF's gendered castes don't match it -- a
    "Rodent Woman Spearman" is race "rodent man".
    """
    name = payload.get("name")
    if not name:
        return False
    return "," in str(name) or '"' in str(name)


def pluralize(word):
    """Rule-based plural, used only when the real one isn't available.

    DF's raws carry the true plural (`name_plural`: "rodent men",
    "ibexes"), which ingest backfills as race_name_plural when a
    dump-creature-raws file exists. This covers logs without one. The
    "-man" case is first because it's the single most common shape in a
    fort's casualty list.
    """
    if " of " in word:  # "phantom of ash", a generated demon
        head, rest = word.split(" of ", 1)
        return f"{pluralize(head)} of {rest}"
    if word.endswith("man"):
        return word[:-3] + "men"
    # dwarf -> dwarves, elf -> elves. Both show up constantly in a fort.
    if word.endswith("f"):
        return word[:-1] + "ves"
    if word.endswith("fe"):
        return word[:-2] + "ves"
    if word.endswith(("s", "x", "z", "ch", "sh")):
        return word + "es"
    if word.endswith("y") and not word.endswith(("ay", "ey", "iy", "oy", "uy")):
        return word[:-1] + "ies"
    return word + "s"


def race_plural(payload, prefix="race_"):
    """The species name in plural form, preferring DF's own wording.

    Takes the same prefix as race_label, so it works for the killer's
    species as well as the victim's.
    """
    plural = payload.get(prefix + "name_plural")
    if plural and str(plural) != "nan":
        return str(plural)
    singular = race_label(payload, prefix=prefix)
    return pluralize(singular) if singular else "creatures"


# "uni-" and "eu-" words open on a consonant sound despite a vowel letter,
# and DF has real creatures in both shapes (a unicorn, a one-humped camel).
# Short on purpose -- this is a spelling nicety, not a pronunciation engine.
_CONSONANT_SOUND_PREFIXES = ("uni", "use", "eu", "ewe", "one")


def hang(text, width):
    """`text` with long lines wrapped under their own indentation.

    For the screen only. A terminal wraps to column 0, which puts the second
    half of "    Blows traded ..." further left than the line it belongs to.
    What the player copies or saves stays one line per fact. Bars and rules
    are left alone: reflowing a table destroys it.
    """
    if not width or width < 24:
        return text
    out = []
    for line in text.split("\n"):
        if len(line) <= width or any(mark in line for mark in "█░▓═"):
            out.append(line)
            continue
        indent = " " * (len(line) - len(line.lstrip()) + 2)
        out += textwrap.wrap(line, width, subsequent_indent=indent,
                             break_on_hyphens=False) or [line]
    return "\n".join(out)


def article(word):
    """"a" or "an", for a noun we're about to put something in front of.

    Every death in the account used to read "slain by a olm man", because
    the article was a literal. It only became loud once the injury clause
    started rendering and put the phrase mid-sentence rather than at the end.

    `fort_state` used to carry a one-line version of this for biome names
    ("A untamed wilds"), which meant the fort's terrain and the fort's dead
    were spelled by two different rules. This is now the only one.
    """
    lowered = str(word or "").strip().lower()
    if not lowered:
        return "a"
    if lowered.startswith(_CONSONANT_SOUND_PREFIXES):
        return "a"
    return "an" if lowered[0] in "aeiou" else "a"


def readable_cause(cause):
    if not cause or cause == "unknown":
        return None
    return str(cause).replace("_", " ").lower()


def join(items):
    """Comma-join with a trailing 'and', for lists inside a sentence."""
    items = [i for i in items if i]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def count(number, noun):
    """"1 grave" / "4 graves" -- the plural rule that only needs an -s.

    Separate from `pluralize` on purpose: this one is applied to nouns
    this project writes itself, where the plural is known to be regular.
    `pluralize` is for creature names coming out of DF's raws, which are
    not.
    """
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


# DF's own rendered art strings arrive already punctuated and padded, and
# this is the seam where it glued two clauses together -- a full stop
# followed by a lowercase word. Not a sentence boundary; it only shows up
# in real game text, never in a hand-written fixture.
_DF_CLAUSE_SEAM = re.compile(r"\.\s+(?=[a-z])")


def tidy_df_text(text):
    """One rendered element or property, with DF's own formatting cleaned up.

    DF hands these over already punctuated and padded, which nothing in the
    hand-written test fixtures could have shown. Two real examples from the
    first session that ever resolved a scene:

        "The dwarves are laboring.  "
        "Geshud Relicecru is making a plaintive gesture.   and Tulon
         Lancedorgans is striking a menacing pose.  "

    Composed straight into a sentence, the first produced "...laboring.  .
    It commemorates..." and the second kept a full stop in front of a
    lowercase "and". So: collapse whitespace runs, drop the clause seam, and
    leave the outer punctuation to the caller that knows the sentence shape.

    Applied ONLY to art element/property text. DF's announcement prose
    (`payload["text"]`) is a finished sentence and is used verbatim -- there
    is no improving on the game's own voice, and this would damage it.
    """
    tidied = " ".join(str(text).split())
    tidied = _DF_CLAUSE_SEAM.sub(" ", tidied)
    return tidied.strip(" .")


def named(value):
    """A payload string that is actually a string.

    Missing keys give None, but a payload read back through pandas can give
    the float NaN, whose truthiness is True -- the bug that once misfiled 91
    of 550 deaths with nothing raised (GOTCHAS). Every optional payload
    field goes through here.
    """
    if value is None:
        return None
    text = str(value).strip()
    return text if text and text != "nan" else None


def days(days):
    """A stretch of days in the unit a reader would use: "6 months"."""
    if days < 56:
        return f"{days} day{'' if days == 1 else 's'}"
    if days < 336:
        return f"{round(days / 28)} months"
    years = round(days / 336)
    return f"{years} year{'' if years == 1 else 's'}"


def sentence(text):
    """`text` with its first letter raised and a full stop."""
    return text[:1].upper() + text[1:] + "."


def slug(text):
    """`text` as part of a file name: letters and digits, dashes between."""
    return re.sub(r"[^\w]+", "-", str(text)).strip("-_") or "fort"
