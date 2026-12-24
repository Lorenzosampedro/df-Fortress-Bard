"""The prompt that turns the liner notes into a song, in somebody else's AI.

This is the cheap workaround for mode (c) (an AI-generated dwarven song),
and it ships first on purpose: it gets the player the same result without
this project holding an API key or absorbing any per-call cost. The player
pastes it into whatever LLM they already pay for. See IMPLEMENTED.md, phase B.

Deliberately plain text with nothing left to fill in -- anything requiring
setup defeats the point.

A guideline is given only when the account holds what it is about. An AI told
how to treat the overseer's own words, in an account with none, goes looking
for them.
"""

import re
import textwrap

from bard import notes

ONE_SEASON = """\
You are a dwarven bard performing in the great hall of {fort}. Below is a \
factual account of one season there, {when}, taken from the fortress records.

Compose a song about it. Guidance:"""

WHOLE_FORT = """\
You are a dwarven bard performing in the great hall of {fort}. Below is a \
factual account of its history, {when}, season by season, taken from the \
fortress records.

Compose one song about all of it. Guidance:"""

CHOOSE = ("Do not go season by season. Choose the few events and the few dwarves "
          "the fortress would remember, and let the quiet years pass in a line.")
FAITHFUL = ("Stay faithful to the events. Do not invent deaths, artifacts or "
            "victories that are not in the record. You may invent detail, mood and "
            "imagery around what is there.")
UNKNOWN = ("Where the account says the log does not know something, leave it "
           "unknown. An unexplained death can be sung as one.")
VALUES = ("Dwarves value craftsmanship, stone, industry, ancestry and grim "
          "endurance. Death is treated as fact rather than tragedy; a well-made "
          "object is worth as much praise as a battle won.")
RARE = "Give weight to what is rare."
BACKGROUND = (' What follows "Also this season" is background: use what serves the '
              "song and leave the rest.")
LIFE = ("A dwarf's name with dated lines under it is that dwarf's whole life here, "
        "from before this season and after it. Sing this season; the rest is who "
        "they were and what became of them.")
LIVES = ("A dwarf's name with dated lines under it is that dwarf's whole life "
         "here. It stands under one season and is not repeated.")
SCENE = ("If an artifact bears an engraved scene, work that image into the song: "
         "those engravings are the fortress's own mythology.")
BY_HAND = ("Lines marked ✎ were written by the fortress's own overseer, by hand, "
           "at the moment they happened. Treat them as the song's spine.")
FORM = ("Any length and form you like, but favour something that sounds spoken "
        "aloud over something that reads as a poem on a page.")

# A line of somebody's life, as `notes.render` writes one.
_DATED = re.compile(r"^\s+(spring|summer|autumn|winter) \d+ ", re.M)


def _place(fort):
    """The fort's own name: a label can go on to name its world."""
    return fort.split(" — ")[0]


def season_name(season):
    return f"{season['season']} {season['year']}"


def build_prompt(account, fort, when, whole=False):
    """The full prompt, ready to paste into an LLM.

    `account` is what is on screen, for one season; `when` says which.
    """
    account = textwrap.dedent(account).strip()
    guidance = [
        CHOOSE if whole else None,
        FAITHFUL,
        UNKNOWN,
        VALUES,
        RARE + (BACKGROUND if "Also this season: " in account else ""),
        (LIVES if whole else LIFE) if _DATED.search(account) else None,
        SCENE if "✦ The engraving on " in account else None,
        BY_HAND if "✎" in account else None,
        FORM,
    ]
    opening = (WHOLE_FORT if whole else ONE_SEASON).format(
        fort=_place(fort), when=when)
    return "\n".join([opening, "", *(f"- {line}" for line in guidance if line),
                      "", "Here is the account:", "", "---", account, "---", ""])


def season_prompt(season, fort):
    """One season's liner notes, as a prompt."""
    return build_prompt(notes.render(season), fort, season_name(season))


def fort_prompt(seasons, fort):
    """Every season's liner notes, as one prompt."""
    seasons = list(seasons)
    first, last = season_name(seasons[0]), season_name(seasons[-1])
    return build_prompt("\n\n\n".join(notes.render(season) for season in seasons),
                        fort, first if first == last else f"{first} to {last}",
                        whole=True)
