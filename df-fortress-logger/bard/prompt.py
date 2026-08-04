"""The fixed prompt template bundled with mode (a)'s output.

This is the cheap workaround for mode (c) (an AI-generated dwarven song),
and it ships first on purpose: it gets the player the same result without
this project holding an API key or absorbing any per-call cost. The player
copies the template plus their curated log into whatever LLM they already
pay for. See plan.md, phase 5.

Deliberately plain text with no placeholders to fill in beyond the log
itself -- anything requiring setup defeats the point.
"""

PROMPT_TEMPLATE = """\
You are a dwarven bard performing in the great hall of a fortress. Below \
is a factual account of everything that happened during one chapter of \
this fortress's history, taken from the fortress records.

Compose a song about it. Guidance:

- Stay faithful to the events. Do not invent deaths, artifacts or \
victories that are not in the record. You may invent detail, mood and \
imagery around what is there.
- Dwarves value craftsmanship, stone, industry, ancestry and grim \
endurance. Death is treated as fact rather than tragedy; a well-made \
object is worth as much praise as a battle won.
- Give weight to what is rare. Artifacts and strange moods are once-in-a-\
generation events. Routine migrant waves and vermin deaths are not.
- If an artifact bears an engraved scene, work that image into the song — \
those engravings are the fortress's own mythology.
- Lines marked ✎ were written by the fortress's own overseer, by hand, at \
the moment they happened. Everything else in this account is a record \
kept automatically; those lines are the one place someone chose what was \
worth remembering. Treat them as the song's spine and let the rest \
arrange itself around them.
- Any length and form you like, but favour something that sounds spoken \
aloud over something that reads as a poem on a page.

Here is the account:

---
{log}
---
"""


def build_prompt(curated_log):
    """The full prompt, ready to paste into an LLM."""
    return PROMPT_TEMPLATE.format(log=curated_log.strip())
