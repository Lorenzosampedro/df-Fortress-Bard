"""The words for who a dwarf was: their kin, their dream, what changed them.

`analysis/people.py` has the facts. Whatever DF names and this file has no
words for is left out, never printed as DF's own `STRESS_VULNERABILITY`; the
tables cover every trait and value DF has, and the memories that matter.
"""

from analysis.seasons import quarter
from bard import notes, phrasing

# Changes on one page. More is the log again.
MOST_CHANGES = 3

# What happened, from the captions in DF's unit_thought_type
# (df-structures, df.personality.xml).
_HAPPENED = {
    "SawDeadBody": "saw a dead body",
    # BODY_OF_RELATION_ROTTED: somebody of theirs, left unburied.
    "Decay": "endured the decay of somebody close",
    "Trauma": "lived through death and injury",
    "WitnessDeath": "saw somebody die",
    "UnexpectedDeath": "lost somebody unexpectedly",
    "Death": "learned of a death",
    "Kill": "killed somebody",
    "Conflict": "was in a fight",
    "MajorInjuries": "was gravely hurt",
    "MinorInjuries": "was hurt",
    "Attacked": "was attacked",
    "AttackedByDead": "was attacked by the dead",
    "SparringAccident": "killed somebody by accident while sparring",
    "GhostHaunt": "was haunted by the dead",
    "GhostNightmare": "was tormented in nightmares by the dead",
    "LoveSeparated": "was parted from a loved one",
    "LoveReunited": "was reunited with a loved one",
    "NewRomance": "fell in love",
    "BreakUp": "was left alone after a romance",
    "Divorce": "was divorced",
    "BecomeParent": "became a parent",
    "GaveBirth": "gave birth",
    "SpouseGaveBirth": "became a parent",
    "Miscarriage": "miscarried",
    "SpouseMiscarriage": "their spouse miscarried",
    "MadeFriend": "made a friend",
    "FormedGrudge": "formed a grudge",
    "Argument": "got into an argument",
    "LostPet": "lost a pet",
    "EatPet": "had to eat a pet to survive",
    "Jailed": "was jailed",
    "JailReleased": "was let out of jail",
    "GotBeaten": "was beaten as a punishment",
    "GotHammered": "was beaten with a hammer",
    "GaveBeating": "beat somebody as a punishment",
    "GaveHammering": "beat somebody with a hammer",
    "ImproperPunishment": "saw a criminal go without proper punishment",
    "DelayedPunishment": "saw a criminal's punishment delayed",
    "Expelled": "was expelled",
    "RelativeExpelled": "saw somebody close expelled",
    "Evicted": "was evicted",
    "MadeArtifact": "made an artifact",
    "MakeMasterwork": "made a masterwork",
    "MasterSkill": "mastered a skill",
    "ArtDefacement": "had their art defaced",
    "Elected": "was elected",
    "BecomeNoble": "entered the nobility",
    "Rescued": "was rescued",
    "RescuedOther": "rescued somebody",
    "Cavein": "was caught in a cave-in",
    "Starving": "starved",
    "Dehydrated": "nearly died of thirst",
    "Prayer": "communed with a god",
}

# facet -> (what a fall reads as, what a rise reads as).
_FACETS = {
    "LOVE_PROPENSITY": ("fell in love far less easily", "fell in love far more easily"),
    "HATE_PROPENSITY": ("came to hate far less easily", "came to hate far more easily"),
    "ENVY_PROPENSITY": ("grew far less envious", "grew far more envious"),
    "CHEER_PROPENSITY": ("was far harder to cheer", "grew far more cheerful"),
    "DEPRESSION_PROPENSITY": ("gloom troubled them far less",
                              "gloom troubled them far more"),
    "ANGER_PROPENSITY": ("grew far slower to anger", "grew far quicker to anger"),
    "ANXIETY_PROPENSITY": ("grew far less anxious", "grew far more anxious"),
    "LUST_PROPENSITY": ("desire troubled them far less", "desire troubled them far more"),
    "STRESS_VULNERABILITY": ("grew far harder to shake", "grew far easier to shake"),
    "GREED": ("grew far less greedy", "grew far greedier"),
    "IMMODERATION": ("grew far more temperate", "gave in to cravings far more"),
    "VIOLENT": ("avoided a fight far more", "grew far fonder of a brawl"),
    "PERSEVERANCE": ("gave up far sooner", "grew far more stubborn"),
    "WASTEFULNESS": ("grew far tighter with things", "grew far more wasteful"),
    "DISCORD": ("wanted harmony far more", "grew far fonder of discord"),
    "FRIENDLINESS": ("grew far more quarrelsome", "grew far friendlier"),
    "POLITENESS": ("grew far ruder", "grew far more polite"),
    "DISDAIN_ADVICE": ("leaned on advice far more", "had far less time for advice"),
    "BRAVERY": ("grew far more fearful", "grew far braver"),
    "CONFIDENCE": ("grew far less sure of themselves", "grew far surer of themselves"),
    "VANITY": ("grew far less vain", "grew far vainer"),
    "AMBITION": ("grew far less ambitious", "grew far more ambitious"),
    "GRATITUDE": ("grew far less grateful", "grew far more grateful"),
    "IMMODESTY": ("came to live far more plainly", "came to live far more showily"),
    "HUMOR": ("found far less to laugh at", "found far more to laugh at"),
    "VENGEFUL": ("let a wrong go far more easily", "grew far more vengeful"),
    "PRIDE": ("thought far less of themselves", "grew far prouder"),
    "CRUELTY": ("grew far more merciful", "grew far crueler"),
    "SINGLEMINDED": ("grew far more scattered", "grew far more single-minded"),
    "HOPEFUL": ("lost much of their hope", "grew far more hopeful"),
    "CURIOUS": ("grew far less curious", "grew far more curious"),
    "BASHFUL": ("grew far less bashful", "grew far more bashful"),
    "PRIVACY": ("shared far more of themselves", "kept far more to themselves"),
    "PERFECTIONIST": ("cared far less for detail", "grew far more exacting"),
    "CLOSEMINDED": ("grew far easier to persuade", "grew far harder to persuade"),
    "TOLERANT": ("grew far less tolerant", "grew far more tolerant"),
    "EMOTIONALLY_OBSESSIVE": ("grew attached far less easily",
                              "grew attached far more deeply"),
    "SWAYED_BY_EMOTIONS": ("was swayed far less by others' feelings",
                           "was swayed far more by others' feelings"),
    "ALTRUISM": ("cared for others far less", "cared for others far more"),
    "DUTIFULNESS": ("felt far less bound by duty", "felt far more bound by duty"),
    "THOUGHTLESSNESS": ("thought far longer before acting", "acted far more on impulse"),
    "ORDERLINESS": ("grew far untidier", "grew far tidier"),
    "TRUST": ("trusted others far less", "trusted others far more"),
    "GREGARIOUSNESS": ("sought far less company", "sought far more company"),
    "ASSERTIVENESS": ("grew far more timid", "grew far more forceful"),
    "ACTIVITY_LEVEL": ("took life far more slowly", "grew far more restless"),
    "EXCITEMENT_SEEKING": ("lost much of their taste for excitement",
                           "craved excitement far more"),
    "IMAGINATION": ("kept far closer to facts", "grew far more fanciful"),
    "ABSTRACT_INCLINED": ("had far less time for ideas", "was drawn far more to ideas"),
    "ART_INCLINED": ("cared far less for art", "was drawn far more to art"),
}

# value -> what it is that they came to value, or to scorn.
_VALUES = {
    "LAW": "the law", "LOYALTY": "loyalty", "FAMILY": "family",
    "FRIENDSHIP": "friendship", "POWER": "power", "TRUTH": "truth",
    "CUNNING": "cunning", "ELOQUENCE": "eloquence", "FAIRNESS": "fairness",
    "DECORUM": "decorum", "TRADITION": "tradition", "ARTWORK": "art",
    "COOPERATION": "cooperation", "INDEPENDENCE": "independence",
    "STOICISM": "stoicism", "INTROSPECTION": "introspection",
    "SELF_CONTROL": "self-control", "TRANQUILITY": "tranquility", "HARMONY": "harmony",
    "MERRIMENT": "merriment", "CRAFTSMANSHIP": "craftsmanship",
    "MARTIAL_PROWESS": "skill at arms", "SKILL": "skill", "HARD_WORK": "hard work",
    "SACRIFICE": "sacrifice", "COMPETITION": "competition",
    "PERSEVERANCE": "perseverance", "LEISURE_TIME": "leisure",
    "COMMERCE": "trade", "ROMANCE": "romance", "NATURE": "nature", "PEACE": "peace",
    "KNOWLEDGE": "knowledge",
}
# A value runs from -50 to 50; within this of 0 is no opinion either way.
_INDIFFERENT = 10

# goal_type (df.d_basics.xml), as what one dreams of.
_DREAMS = {
    "STAY_ALIVE": "staying alive",
    "MAINTAIN_ENTITY_STATUS": "keeping their station",
    "START_A_FAMILY": "raising a family",
    "RULE_THE_WORLD": "ruling the world",
    "CREATE_A_GREAT_WORK_OF_ART": "creating a great work of art",
    "CRAFT_A_MASTERWORK": "crafting a masterwork",
    "BRING_PEACE_TO_THE_WORLD": "bringing peace to the world",
    "BECOME_A_LEGENDARY_WARRIOR": "becoming a legendary warrior",
    "MASTER_A_SKILL": "mastering a skill",
    "FALL_IN_LOVE": "falling in love",
    "SEE_THE_GREAT_NATURAL_SITES": "seeing the great natural places",
    "IMMORTALITY": "living forever",
    "MAKE_A_GREAT_DISCOVERY": "making a great discovery",
    "ATTAIN_RANK_IN_SOCIETY": "rising in society",
    "BATHE_WORLD_IN_CHAOS": "bathing the world in chaos",
}


def _effect(change):
    """"came to scorn power", or None for what has no words."""
    if change["kind"] == "facet":
        words = _FACETS.get(change["trait"])
        return words and words[change["after"] > change["before"]]
    what, after = _VALUES.get(change["trait"]), change["after"]
    if not what:
        return None
    if abs(after) <= _INDIFFERENT:
        return f"stopped caring much for {what} either way"
    if after > 0:
        return (f"came to value {what}" if after > change["before"]
                else f"valued {what} far less")
    return (f"came to scorn {what}" if after < change["before"]
            else f"scorned {what} far less")


def changes(person):
    """[(year, what happened, what it did)], oldest first: the largest few
    that there are words for, and one for each trait."""
    told, traits = [], set()
    for change in person["changes"]:
        happened, effect = _HAPPENED.get(change["thought"]), _effect(change)
        if happened and effect and change["trait"] not in traits:
            traits.add(change["trait"])
            told.append((change["tick"], str(change["year"]), happened, effect))
    return [line[1:] for line in sorted(told[:MOST_CHANGES])]


def _end(kin):
    """", killed in autumn 113", ", who died in 100", or ""."""
    if kin["died"] is not None and not kin["buried"]:
        how = "killed" if kin["killed"] else "who died"
        return f", {how} in {notes.dated(quarter(kin['died']))}"
    return f", who died {phrasing.in_year(kin['buried'])}" if kin["buried"] else ""


def family(ties):
    """Who they had, in sentences: "Widowed of Tun Erallål. Parent of ..."."""
    by = {}
    for kin in sorted(ties, key=lambda kin: kin["died"] or 0):
        tie = "lost" if kin["tie"] == "spouse" and kin["gone"] else kin["tie"]
        by.setdefault(tie, []).append(
            notes.titled(kin["name"]) + (_end(kin) if tie == "child" else ""))
    said = []
    for tie, words in (("spouse", "Married to"), ("lost", "Widowed of"),
                       ("parent", "Child of"), ("child", "Parent of"),
                       ("sibling", "Sibling of"), ("friend", "Friend of")):
        names = by.get(tie, [])
        if len(names) > notes.MOST_KIN:
            more = len(names) - notes.MOST_KIN + 1
            names = names[:notes.MOST_KIN - 1] + [f"{notes.number(more)} more"]
        # A name with an aside of its own needs more than a comma after it.
        aside = any(", " in name for name in names)
        if names:
            said.append(f"{words} " + ("; ".join(names[:-1]) + "; and " + names[-1]
                                       if aside and len(names) > 1
                                       else phrasing.join(names)) + ".")
    return " ".join(said)


def dreams(person):
    """"Dreamed of mastering a skill, and did."; a dream still open is only
    a dream, never one that failed."""
    said = []
    for dream in person["dreams"]:
        of = _DREAMS.get(dream["type"])
        # DF can hold this dream open for somebody with children. The page has
        # just named them, so it does not repeat DF's no.
        if not of or dream["type"] == "START_A_FAMILY" and person["parent"] \
                and not dream["done"]:
            continue
        if dream["done"]:
            by = f", by {notes.dated(quarter(dream['since']))}" if dream["since"] else ""
            said.append(f"Dreamed of {of}, and did{by}.")
        else:
            said.append(f"{'Dreams' if person['died'] is None else 'Dreamed'} of {of}.")
    return " ".join(said)


def about(person):
    """{family, dream, changed}: what stands above the dated lines of a page."""
    return {"family": notes.reader_words(family(person["kin"])),
            "dream": dreams(person), "changed": changes(person)}


def worth_a_page(person):
    """Family in the fort, or a change there are words for. A dream or a
    friend alone is not: nearly every dwarf has both."""
    return (any(kin["tie"] != "friend" for kin in person["kin"])
            or bool(changes(person)))


def titles(person):
    """(name, role) as a page heads them."""
    name = person["name"]
    return notes.reader_name(name), notes.post(name)
