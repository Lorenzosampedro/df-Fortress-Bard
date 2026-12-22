"""The logger, run: DFHack's own Lua, a fake Dwarf Fortress (tests/luahost.py).

Before this, nothing executed `fortress-logger.lua` until the game did, and a
mistake cost an afternoon's log. Skipped where DFHack is not installed.
"""

import json

import pytest

from analysis.ingest import list_log_sources, load_timeline
from luahost import SCRIPTS, needs_lua, play, run

pytestmark = needs_lua


@pytest.mark.parametrize("path", sorted(SCRIPTS.rglob("*.lua")),
                         ids=lambda path: path.stem)
def test_the_script_parses(path):
    run(path.read_text(encoding="utf-8"), path.name, execute=False)


def sittings(directory):
    """Each log's lines, in the order the sittings began."""
    logs = [[json.loads(line) for line in path.read_text("utf-8").splitlines()]
            for path in directory.glob("session_*.jsonl")]
    return sorted(logs, key=lambda log: log[0]["payload"]["session_id"][8:]) \
        if len(logs) < 2 else _by_parent(logs)


def _by_parent(logs):
    ordered, parent = [], None
    while len(ordered) < len(logs):
        for log in logs:
            if log not in ordered and log[0]["payload"].get("parent_session") == parent:
                ordered.append(log)
                parent = log[0]["payload"]["session_id"]
                break
        else:
            return ordered + [log for log in logs if log not in ordered]
    return ordered


def told(log, kind):
    return [e["payload"] for e in log if e["event_type"] == kind]


URIST = 'urist = dwarf(1, "Urist Bo")\nkol = dwarf(2, "Kol Ax")\n'


# -- starting and stopping ----------------------------------------------------

def test_a_load_opens_one_log_and_quitting_closes_it(tmp_path):
    """The init file re-runs the script right after the event it also hears."""
    play(tmp_path, URIST + "load_game() pass(100) quit_game()")
    (log,) = sittings(tmp_path)
    kinds = [e["event_type"] for e in log]
    assert kinds.count("session_started") == kinds.count("session_ended") == 1
    assert log[0]["payload"]["fort_name"] == "Axe"


def test_it_starts_by_itself_and_again_for_the_next_load(tmp_path):
    """No init line: the script runs once and must hear every load, and its
    timers, which die with the world, must come back."""
    play(tmp_path, URIST + """
        logger()
        load_game(nil, false) pass(1200) save = save_game() quit_game()
        load_game(save, false) pass(1200) quit_game()""")
    logs = sittings(tmp_path)
    assert [len(told(log, "citizen_census")) for log in logs] == [1, 1]


def test_an_adventurer_is_not_a_fort(tmp_path):
    play(tmp_path, URIST + 'world.mode = "adventure" load_game() pass(1200)')
    assert sittings(tmp_path) == []


def test_running_it_again_closes_the_sitting_it_replaces(tmp_path):
    play(tmp_path, URIST + "load_game() pass(50) logger() pass(1200) quit_game()")
    first, second = sittings(tmp_path)
    assert first[-1]["event_type"] == second[-1]["event_type"] == "session_ended"
    assert len(told(first, "citizen_census")) == 0
    assert len(told(second, "citizen_census")) == 1


# -- the save says where it came from -----------------------------------------

def test_a_save_names_the_sitting_that_made_it(tmp_path):
    """Quit without saving: the next sitting goes on from the last SAVE."""
    play(tmp_path, URIST + """
        load_game() pass(1200) one = save_game() quit_game()
        load_game(one) pass(1200) quit_game()
        load_game(one) pass(1200) quit_game()""")
    heads = {log[0]["payload"]["session_id"]: log[0]["payload"]
             for log in sittings(tmp_path)}
    (root,) = [h for h in heads.values() if "parent_session" not in h]
    children = [h for h in heads.values() if "parent_session" in h]
    assert [h["parent_session"] for h in children] == [root["session_id"]] * 2
    assert len({h["fort_uid"] for h in heads.values()}) == 1


def test_what_was_never_saved_is_not_told(tmp_path):
    """The whole way: played in Lua, read by the Bard's own loader."""
    play(tmp_path, URIST + """
        clock_now = 100 os.time = function() clock_now = clock_now + 1 return clock_now end
        load_game() pass(1200) save = save_game() pass(1200) die(urist) quit_game()
        table.insert(rawget(world.active, "items"), urist)
        load_game(save) pass(2400) die(kol) save_game() quit_game()""")
    (source,) = list_log_sources(tmp_path)
    assert len(source["files"]) == 2
    timeline = load_timeline(source)
    dead = timeline[timeline["event_type"] == "unit_death"]["payload"]
    assert [p["name"] for p in dead] == ["Kol Ax, Weaver"]


def test_a_save_that_cannot_be_signed_is_still_logged(tmp_path):
    play(tmp_path, URIST + "cannot_sign = true load_game() pass(1200) quit_game()")
    (log,) = sittings(tmp_path)
    assert log[0]["payload"]["record_kept"] is False
    assert told(log, "citizen_census")


# -- one broken field costs one capture ---------------------------------------

def test_a_moved_field_costs_its_own_capture_only(tmp_path):
    console = play(tmp_path, URIST + """
        rawset(urist, "body", struct{blood_max = 1})
        load_game() die(urist) die(kol) pass(1200) quit_game()""")
    (log,) = sittings(tmp_path)
    first, second = told(log, "unit_death")
    assert first["name"] == "Urist Bo, Weaver" and "autopsy" not in first
    assert second["autopsy"]["blood_count"] == 10
    assert [p["capture"] for p in told(log, "capture_failed")
            if p["capture"] != "terrain"] == ["autopsy"]
    assert told(log, "logger_check")[0]["broken"] == ["autopsy"]
    assert "OFF until fixed: autopsy" in console
    assert told(log, "citizen_census"), "the daily timer died with it"


def test_what_could_not_be_tried_is_not_called_working(tmp_path):
    play(tmp_path, URIST + "load_game() quit_game()")
    check = told(sittings(tmp_path)[0], "logger_check")[0]
    assert "artifact" in check["untested"] and "artifact" not in check["working"]
    assert check["broken"] == []


# -- lives --------------------------------------------------------------------

FAMILY = URIST + """
hf = df.historical_figure.find(9001)
link(hf, "SPOUSE", 9002)
feels(hf, 9002, 80)
feels(hf, 9003, 20)
soul = urist.status.current_soul.personality
push(soul.dreams, struct{type = 1, flags = struct{accomplished = false}})
push(soul.memories.longterm, memory("GRIEF", "WitnessDeath", 99))
"""


def lives_of(directory, unit_id=1):
    return [p for p in told(sittings(directory)[0], "citizen_life")
            if p["unit_id"] == unit_id]


def test_a_life_is_told_whole_and_only_once(tmp_path):
    play(tmp_path, FAMILY + "load_game() pass(1200 * 21) quit_game()")
    (life,) = lives_of(tmp_path)
    assert [(f["type"], f["name"]) for f in life["family"]] == [("SPOUSE", "Kol Ax")]
    # Somebody known by sight is not a bond.
    assert [(b["hf"], b["love"]) for b in life["bonds"]] == [(9002, 80)]
    assert life["dreams"] == [{"type": "CRAFT_A_MASTERWORK", "accomplished": False}]
    # The unused slot beside it is not a memory.
    assert [(m["emotion"], m["thought"], m["year"]) for m in life["memories"]] == [
        ("GRIEF", "WitnessDeath", 99)]


def test_only_what_changed_is_told_again(tmp_path):
    play(tmp_path, FAMILY + """
        load_game() pass(1200 * 7)
        rawget(hf.info.relationships.hf_visual, "items")[1].core.love = 83
        pass(1200 * 7)
        rawget(soul.dreams, "items")[1].flags.accomplished = true
        pass(1200 * 7) quit_game()""")
    first, second = lives_of(tmp_path)
    assert set(second) == {"unit_id", "hist_figure_id", "name", "dreams"}
    assert second["dreams"][0]["accomplished"] is True


def test_the_dying_are_told_before_their_turn_comes(tmp_path):
    play(tmp_path, FAMILY + "load_game() die(urist) quit_game()")
    assert lives_of(tmp_path)[0]["family"]


# -- how they died, what they left --------------------------------------------

def test_the_weapon_and_the_slayer(tmp_path):
    play(tmp_path, URIST + """
        load_game()
        hit = urist.last_hit
        hit.item, hit.item_type, hit.mattype = 3, 1, 0
        urist.relationship_ids[4] = 77
        local function died(site)
            push(world.history, struct{getType = function() return 3 end,
                site = site, victim_hf = 9001, slayer_hf = 9002, slayer_race = 0,
                death_cause = 1, weapon = hit, year = 100, seconds = 5})
        end
        died(1) died(8)
        die(urist) pass(2400) quit_game()""")
    (log,) = sittings(tmp_path)
    (death,) = told(log, "unit_death")
    assert (death["x"], death["y"], death["z"]) == (1, 20, 30)
    # DF has struck them off the roll by now; the logger remembers.
    assert death["is_citizen"] is False and death["was_citizen"] is True
    assert death["last_attacker_unit_id"] == 77
    assert death["weapon"] == {"type": "WEAPON", "item_id": 3,
                               "name": "iron spear", "material": "iron"}
    # One died at another site: the world goes on without us.
    (record,) = told(log, "death_record")
    assert record["slayer_name"] == "Kol Ax" and record["cause"] == "STRUCK_DOWN"


def test_bare_hands_are_no_weapon(tmp_path):
    play(tmp_path, URIST + "load_game() die(urist) quit_game()")
    (death,) = told(sittings(tmp_path)[0], "unit_death")
    assert "weapon" not in death and "last_attacker_unit_id" not in death


def test_only_new_books_by_our_own_are_told(tmp_path):
    play(tmp_path, URIST + """
        figure(1, "A Stranger")
        local function wrote(id, author)
            push(world.writings, struct{id = id, title = "Ode", type = 1, author = author})
        end
        wrote(1, 9002) load_game() wrote(2, 1) wrote(3, 9002)
        pass(2400) quit_game()""")
    (log,) = sittings(tmp_path)
    assert [(p["written_content_id"], p["author_name"], p["form"])
            for p in told(log, "writing")] == [(3, "Kol Ax, Weaver", "Poem")]
