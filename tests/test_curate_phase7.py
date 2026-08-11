"""Phase 7b: narrating the categories the Lua used to throw away.

Capture (7a) put ~324 new announcement categories into the data. This suite
covers the three ways that goes wrong quietly:

1. The new events reach the data but never reach the account -- the
   original complaint ("ghosts never get mentioned") reappearing one layer
   further along.
2. Deaths get told twice, because DF's own death announcements now arrive
   alongside the `unit_death` events from `eventful.onUnitDeath`.
3. Job-cancel spam and blow-by-blow mechanics -- 97% of a real fort's
   reports -- drown the story they were supposed to enrich.

None of those raise. Each just produces an account that reads slightly
wrong, which is the failure mode this whole phase exists to fix.
"""

import json

import pytest

from analysis import ingest
from bard import curate


def report(report_type, text, tick=1000, year=250, report_id=1):
    return {"tick": tick, "year": year, "season": "autumn",
            "event_type": "report",
            "payload": {"report_type": report_type, "text": text,
                        "report_id": report_id}}


def death(unit_id, name, tick=1000, year=250, race_name="dwarf"):
    return {"tick": tick, "year": year, "season": "autumn",
            "event_type": "unit_death",
            "payload": {"unit_id": unit_id, "name": name, "race": 1,
                        "race_name": race_name, "cause": "struck by a ghost",
                        "is_citizen": True}}


def curate_lines(records, tmp_path):
    log = tmp_path / "session_t.jsonl"
    log.write_text("\n".join(
        [json.dumps({"tick": 1, "year": 250, "season": "spring",
                     "event_type": "session_started",
                     "payload": {"world_name": "W", "fort_name": "T",
                                 "fort_entity_id": 1}})]
        + [json.dumps(r) for r in records]), encoding="utf-8")
    timeline = ingest.load_timeline([log])
    return [e.text for e in curate.curate(timeline)]


# ------------------------------------------------------------------
# The events that were missing now reach the account
# ------------------------------------------------------------------

@pytest.mark.parametrize("report_type,text,expected_fragment", [
    ("GHOST_ATTACK", "The ghost of Urist has attacked Litast!", "ghost"),
    ("BUILDING_TOPPLED_BY_GHOST", "A ghost has toppled a table!", "toppled"),
    ("MOOD_BUILDING_CLAIMED", "Kadol has claimed a Craftsdwarf's Workshop!", "claimed"),
    ("MASTERPIECE_CRAFTED", "Kadol has created a masterful bracelet!", "masterful"),
    ("CITIZEN_TANTRUM", "Urist has gone into a tantrum!", "tantrum"),
    ("POSSESSED_TANTRUM", "Urist is possessed and throws a tantrum!", "possessed"),
    ("CITIZEN_LOST_TO_STRESS", "Urist has been lost to stress.", "lost to stress"),
    ("CAVE_COLLAPSE", "A section of the cavern has collapsed!", "collapsed"),
    ("NEW_MANDATE", "The mayor has mandated the construction of items.", "mandate"),
    ("FEATURE_DISCOVERY", "You have discovered an eerie cavern!", "cavern"),
    ("MARRIAGE", "Urist and Litast have married.", "married"),
])
def test_previously_dropped_events_are_narrated(report_type, text,
                                                expected_fragment, tmp_path):
    lines = curate_lines([report(report_type, text)], tmp_path)
    assert any(expected_fragment.lower() in line.lower() for line in lines), (
        f"{report_type} captured but still missing from the account: {lines}")


# ------------------------------------------------------------------
# The double-count
# ------------------------------------------------------------------

def test_death_is_told_once_not_twice(tmp_path):
    """DF's death announcement and the unit_death event are one death."""
    lines = curate_lines([
        death(42, "Urist McMiner"),
        report("CITIZEN_DEATH", "Urist McMiner has died.", report_id=9),
    ], tmp_path)
    mentions = [l for l in lines if "urist mcminer" in l.lower()]
    assert len(mentions) == 1, f"death narrated {len(mentions)}x: {mentions}"


def test_pet_death_announcement_does_not_duplicate(tmp_path):
    lines = curate_lines([
        death(7, None, race_name="cat"),
        report("PET_DEATH", "Your cat has died.", report_id=9),
    ], tmp_path)
    assert not any("your cat has died" in l.lower() for l in lines)


# ------------------------------------------------------------------
# Noise stays out
# ------------------------------------------------------------------

def test_job_cancel_spam_is_not_narrated(tmp_path):
    """961 of one fort's 10,000 reports. Pathing, not story."""
    lines = curate_lines([
        report("CANCEL_JOB", f"Urist cancels Store Item: Item inaccessible.",
               tick=1000 + i, report_id=i)
        for i in range(50)
    ], tmp_path)
    assert not any("cancels" in l.lower() for l in lines)


def test_combat_mechanics_are_not_narrated_individually(tmp_path):
    lines = curate_lines([
        report("COMBAT_DODGE", "The goblin jumps away!", tick=1000 + i, report_id=i)
        for i in range(30)
    ], tmp_path)
    assert not any("jumps away" in l.lower() for l in lines)


def test_season_announcements_do_not_restate_their_own_heading(tmp_path):
    """render() already prints a season heading over every group."""
    lines = curate_lines([report("SEASON_WINTER", "Winter has come.")], tmp_path)
    assert not any("winter has come" in l.lower() for l in lines)


# ------------------------------------------------------------------
# Stress aggregation
# ------------------------------------------------------------------

def test_single_stress_warning_keeps_dfs_own_sentence(tmp_path):
    lines = curate_lines([
        report("STRESSED_CITIZEN", "Urist McDwarf is stressed out."),
    ], tmp_path)
    assert any("stressed out" in l.lower() for l in lines)


def test_stress_run_collapses_into_one_line(tmp_path):
    """A bad winter must not bury the rest of the account."""
    lines = curate_lines([
        report("STRESSED_CITIZEN", "Urist McDwarf is stressed out.",
               tick=1000 + i * 50, report_id=i)
        for i in range(40)
    ], tmp_path)
    stress_lines = [l for l in lines if "stress" in l.lower()]
    assert len(stress_lines) == 1, f"expected one summary, got: {stress_lines}"
    assert "40" in stress_lines[0]


def test_distant_stress_runs_stay_separate(tmp_path):
    """Two bad patches a year apart are two events, not one."""
    early = [report("STRESSED_CITIZEN", "Urist is stressed out.",
                    tick=1000 + i, year=250, report_id=i) for i in range(5)]
    late = [report("STRESSED_CITIZEN", "Litast is stressed out.",
                   tick=1000 + i, year=252, report_id=100 + i) for i in range(5)]
    lines = curate_lines(early + late, tmp_path)
    assert len([l for l in lines if "stress" in l.lower()]) == 2


# ------------------------------------------------------------------
# The headline counts
# ------------------------------------------------------------------

def test_summarize_does_not_count_noise_as_events(tmp_path):
    """"9,800 events happened" is true and useless when 9,500 are cancels."""
    log = tmp_path / "session_s.jsonl"
    log.write_text("\n".join(
        [json.dumps({"tick": 1, "year": 250, "season": "spring",
                     "event_type": "session_started",
                     "payload": {"world_name": "W", "fort_name": "T",
                                 "fort_entity_id": 1}})]
        + [json.dumps(report("CANCEL_JOB", "Urist cancels Store Item.",
                             tick=1000 + i, report_id=i)) for i in range(100)]
        + [json.dumps(report("GHOST_ATTACK", "A ghost attacks!", report_id=999))]
    ), encoding="utf-8")
    timeline = ingest.load_timeline([log])
    stats = curate.summarize(timeline)
    assert stats["events"] < 10, (
        f"job-cancel spam inflated the headline count: {stats['events']}")
