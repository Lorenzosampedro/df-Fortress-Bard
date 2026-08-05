"""Combat aggregation: the compaction has to hold under a siege.

The bug these cover fails quietly rather than loudly. Combat curation looked
correct on a small log (region2: a handful of skirmishes) and was completely
inert on a real one (region4: 3,834 strike reports, 351 deaths), because the
old rule -- quote a blow if any death follows within KILLING_BLOW_WINDOW_TICKS
-- has no upper bound. Deaths mid-siege come ~92 ticks apart, the window is
100, so every blow qualified: 3,300 of 3,834 strikes were quoted verbatim and
the summary lines meant to replace them were buried in the wall of text.

Nothing crashed and no output looked malformed. It just stopped curating.
So these tests assert the *bound*, not the formatting.
"""

import pandas as pd
import pytest

from bard import curate


def combat(texts, start_tick=1000, spacing=10, report_start=500):
    """A battle timeline. `texts` is a list of report strings, laid out as
    consecutive report ids the way DF writes them."""
    return [
        {
            "absolute_tick": start_tick + i * spacing,
            "year": 113,
            "season": "autumn",
            "event_type": "combat_strike",
            "payload": {
                "report_id": report_start + i,
                "report_type": "COMBAT_STRIKE_DETAILS",
                "text": text,
            },
        }
        for i, text in enumerate(texts)
    ]


def strike(actor="champion", target="olm man spearman"):
    return (f"The {actor} stabs the {target} in the upper body "
            f"with his (steel spear), tearing the muscle!")


def frame(rows):
    return pd.DataFrame(rows)


# ------------------------------------------------------------------
# The bound -- what actually broke
# ------------------------------------------------------------------

def quoted(entries):
    """Combat entries that are a quoted blow, not a summary or roster."""
    return [e.text for e in entries
            if e.kind == "combat" and not e.text.startswith(("⚔", "   Blows"))]


def test_dense_deaths_do_not_quote_the_whole_battle():
    """The regression. Deaths closer together than the killing-blow window
    used to make every single blow qualify as a killing blow."""
    blows = combat([strike() for _ in range(200)], spacing=10)
    # A death every 90 ticks -- tighter than KILLING_BLOW_WINDOW_TICKS (100),
    # which is what a real siege looks like.
    deaths = list(range(1000, 3000, 90))

    entries = curate._aggregate_combat(blows, deaths)

    assert len(quoted(entries)) <= curate.MAX_QUOTED_BLOWS_PER_BATTLE


def test_the_count_still_accounts_for_every_blow():
    """The bound only holds if nothing is silently dropped -- a summary that
    under-counts would 'pass' the test above for the wrong reason."""
    blows = combat([strike() for _ in range(200)], spacing=10)
    entries = curate._aggregate_combat(blows, list(range(1000, 3000, 90)))

    summaries = [e.text for e in entries if e.text.startswith("⚔")]
    assert summaries == ["⚔ Fighting broke out — 200 blows struck."]


def test_a_lone_killing_blow_is_still_quoted():
    """The bound must not become a blanket refusal to quote anything -- one
    decisive moment in a small fight is exactly what should survive."""
    blows = combat([strike() for _ in range(5)], spacing=10)
    entries = curate._aggregate_combat(blows, [1045])

    assert len(quoted(entries)) == 1


def test_no_deaths_means_no_quoted_blows():
    blows = combat([strike() for _ in range(5)], spacing=10)
    entries = curate._aggregate_combat(blows, [])

    assert quoted(entries) == []


def test_the_last_blow_before_the_death_is_the_one_quoted():
    """Not merely 'a blow near the death' -- the specific one that preceded
    it. This is the difference the whole fix turns on."""
    blows = combat([strike(target=f"victim {i}") for i in range(5)], spacing=10)
    # Ticks are 1000,1010,1020,1030,1040. A death at 1032 follows blow #3.
    entries = curate._aggregate_combat(blows, [1032])

    assert quoted(entries) == [strike(target="victim 3")]


def test_a_blow_too_long_before_a_death_is_not_credited():
    blows = combat([strike()], spacing=10)
    entries = curate._aggregate_combat(
        blows, [1000 + curate.KILLING_BLOW_WINDOW_TICKS + 1])

    assert quoted(entries) == []


# ------------------------------------------------------------------
# Continuation folding -- one blow, however many lines DF split it into
# ------------------------------------------------------------------

CONTINUATIONS = [
    "An artery has been opened by the attack!",
    "A tendon in the right floating ribs has been torn!",
    "Many nerves have been severed!",
    "The force bends the right upper leg, tearing apart the muscle!",
    "The ligament has been torn!",
]


@pytest.mark.parametrize("text", CONTINUATIONS)
def test_continuation_lines_are_recognised(text):
    assert curate._is_continuation({"text": text}) is True


@pytest.mark.parametrize("text", [
    strike(),
    "The olm woman spearman punches the farmer in the head with her left hand!",
])
def test_real_blows_are_not_continuations(text):
    assert curate._is_continuation({"text": text}) is False


def test_a_blow_and_its_continuations_count_once():
    """DF writes one strike as several consecutive reports. Counting the
    lines instead of the blows inflates every battle -- a real log was 32%
    continuation lines."""
    rows = combat([strike()] + CONTINUATIONS)
    entries = curate._aggregate_combat(rows, [])

    assert [e.text for e in entries if e.text.startswith("⚔")] == [
        "⚔ Fighting broke out — 1 blow struck."
    ]


def test_an_orphan_continuation_is_dropped():
    """A continuation whose parent wasn't a logged category has no subject --
    'An artery has been opened!' about whom? It can't be counted as a blow."""
    rows = combat(["An artery has been opened by the attack!"])
    entries = curate._aggregate_combat(rows, [])

    assert entries == []


def test_continuations_chain_to_the_original_blow():
    """The line after a continuation continues the same blow, not the
    continuation -- so folding has to chain rather than look back exactly one."""
    rows = combat([strike(), CONTINUATIONS[0], CONTINUATIONS[1], CONTINUATIONS[2]])
    entries = curate._aggregate_combat(rows, [])

    assert [e.text for e in entries if e.text.startswith("⚔")] == [
        "⚔ Fighting broke out — 1 blow struck."
    ]


# ------------------------------------------------------------------
# The combatant roster -- the compaction that carries the story
# ------------------------------------------------------------------

def test_a_pair_is_read_from_a_blow():
    assert curate._combatant_pair(strike("champion", "olm man spearman")) == (
        "champion", "olm man spearman")


def test_direction_does_not_split_a_pairing():
    """A fight is between two creatures; who swung is not two fights."""
    assert (curate._combatant_pair(strike("champion", "olm man spearman"))
            == curate._combatant_pair(strike("olm man spearman", "champion")))


@pytest.mark.parametrize("text", [
    "The force bends the right upper leg, tearing apart the muscle!",
    "The stray kitten's left front leg takes the full force of the blow!",
])
def test_non_combatant_lines_yield_no_pair(text):
    """Body parts and physics follow-through parse like a blow but name no
    combatant -- crediting 'force' with 173 attacks would be nonsense."""
    assert curate._combatant_pair(text) is None


def test_the_roster_tallies_pairings():
    rows = combat(
        [strike("champion", "olm man spearman")] * 3
        + [strike("olm man spearman", "champion")] * 2
        + [strike("bookkeeper", "olm woman spearman")]
    )
    entries = curate._aggregate_combat(rows, [])
    roster = next(e.text for e in entries if e.text.startswith("   Blows"))

    assert "champion vs olm man spearman (5)" in roster
    assert "bookkeeper vs olm woman spearman (1)" in roster


def test_the_roster_caps_the_pairings_it_names():
    rows = combat([strike("champion", f"foe {i}")
                   for i in range(curate.MAX_COMBATANT_PAIRS + 4)])
    entries = curate._aggregate_combat(rows, [])
    roster = next(e.text for e in entries if e.text.startswith("   Blows"))

    assert roster.count(" vs ") == curate.MAX_COMBATANT_PAIRS
    assert "and 4 other pairings" in roster


def test_a_battle_with_no_readable_pairs_still_gets_a_summary():
    """The roster is a bonus; losing it must not cost the fight its line."""
    rows = combat(["Something inscrutable happened to somebody."])
    entries = curate._aggregate_combat(rows, [])

    assert any(e.text.startswith("⚔") for e in entries)


# ------------------------------------------------------------------
# Battle separation
# ------------------------------------------------------------------

def test_fights_a_day_apart_are_separate_battles():
    rows = (combat([strike()] * 3, start_tick=1000, report_start=500)
            + combat([strike()] * 3,
                     start_tick=1000 + curate.BATTLE_GAP_TICKS * 3,
                     report_start=900))
    entries = curate._aggregate_combat(rows, [])

    assert len([e for e in entries if e.text.startswith("⚔")]) == 2


def test_each_battle_gets_its_own_quota_of_quotes():
    """The cap is per battle, not per session -- a later fight shouldn't be
    silenced because an earlier one used up the budget."""
    rows = (combat([strike()] * 5, start_tick=1000, report_start=500)
            + combat([strike()] * 5,
                     start_tick=1000 + curate.BATTLE_GAP_TICKS * 3,
                     report_start=900))
    deaths = [1045, 1000 + curate.BATTLE_GAP_TICKS * 3 + 45]
    entries = curate._aggregate_combat(rows, deaths)

    assert len(quoted(entries)) == 2


# ------------------------------------------------------------------
# End to end, through curate()
# ------------------------------------------------------------------

def siege(strikes):
    """A one-battle session: `strikes` blows, with deaths falling closer
    together than KILLING_BLOW_WINDOW_TICKS throughout."""
    rows = combat([strike() for _ in range(strikes)], spacing=10)
    last_tick = 1000 + strikes * 10
    rows += [
        {"absolute_tick": tick, "year": 113, "season": "autumn",
         "event_type": "unit_death",
         "payload": {"name": "Olm Man Spearman", "race": 700,
                     "race_name": "olm man", "race_name_plural": "olm men"}}
        for tick in range(1000, last_tick, 90)
    ]
    return frame(rows)


def test_combat_output_does_not_grow_with_the_size_of_the_fight():
    """The user-visible symptom, stated as the property that failed: a fight
    ten times bigger used to produce ten times more account.

    Asserting a ratio instead ("combat is under half the entries") wouldn't
    catch this -- a session that is *only* a siege is legitimately mostly
    combat. What's wrong is the account growing without bound.
    """
    small = [e for e in curate.curate(siege(20)) if e.kind == "combat"]
    large = [e for e in curate.curate(siege(2000)) if e.kind == "combat"]

    assert len(large) == len(small)


def test_a_siege_leaves_room_for_everything_else():
    """The other half of the symptom: non-combat events were buried."""
    rows = siege(2000).to_dict("records")
    rows.append(
        {"absolute_tick": 1500, "year": 113, "season": "autumn",
         "event_type": "named_artifact",
         "payload": {"text": "A silver spear has been named Tatekanir!"}})
    entries = curate.curate(frame(rows))

    assert sum(1 for e in entries if e.kind == "combat") <= 5
    assert any(e.kind == "named_artifact" for e in entries)


# ------------------------------------------------------------------
# report_attribution -- data, not story
# ------------------------------------------------------------------

def attribution(unit_id=1234, category="Combat", report_ids=(500, 501)):
    return {
        "absolute_tick": 1200, "year": 113, "season": "autumn",
        "event_type": "report_attribution",
        "payload": {"unit_id": unit_id, "category": category,
                    "report_ids": list(report_ids)},
    }


def test_attribution_events_are_never_narrated():
    """They carry the unit_id -> report_ids join, not something that
    happened in the fort. A reader should never see one."""
    rows = combat([strike()] * 3) + [attribution()]
    entries = curate.curate(frame(rows))

    assert all(e.kind != "report_attribution" for e in entries)
    assert not any("1234" in e.text for e in entries)


def test_attribution_events_do_not_inflate_the_event_count():
    """A fort that sparred a lot would otherwise report thousands of
    'events' that are really bookkeeping."""
    rows = combat([strike()] * 3)
    plain = curate.summarize(frame(rows))["events"]
    padded = curate.summarize(frame(rows + [attribution()] * 20))["events"]

    assert padded == plain


def test_attribution_is_skipped_deliberately_not_by_omission():
    """If someone adds a formatter for it later, this test should fail and
    make them think about it rather than it silently starting to narrate."""
    assert "report_attribution" in curate.DATA_EVENTS
    assert "report_attribution" not in curate.FORMATTERS
