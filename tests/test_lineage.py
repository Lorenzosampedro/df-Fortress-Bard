"""Which sittings are the fort's history, and logs that have been compressed.

Both fail without a sound: a dead dwarf told as dead who was never saved dead,
or a sitting that vanished from the fort because its name grew a `.gz`.
"""

import gzip
import json
import os

import pytest

from analysis import check_dfhack, verify_playtest
from analysis.ingest import list_log_sources, load_timeline
from analysis.logfiles import find_named, log_stem, session_files
from tools import compress_logs

DAY = 1200


def write(directory, name, start, deaths=(), saved=(), uid="f1", sid=None,
          parent=None, wall=0, fort="Axe", entity=1, end=None):
    """One sitting: starts at `start`, people die, saves happen."""
    head = {"fort_name": fort, "world_name": "W", "fort_entity_id": entity,
            "group_name": "G"}
    if sid:
        head.update(fort_uid=uid, session_id=sid, wall_time=wall,
                    logger_version=18)
        if parent:
            head["parent_session"] = parent
    rows = [(start, "session_started", head)]
    rows += [(tick, "unit_death", {"unit_id": i, "name": who, "is_citizen": True,
                                   "race_name": "dwarf"})
             for i, (tick, who) in enumerate(deaths, 100 + wall * 50)]
    rows += [(tick, "world_saved", {"save_folder": "r"}) for tick in saved]
    rows.append((end or max(r[0] for r in rows) + 2 * DAY, "session_ended", {}))
    path = directory / f"session_{name}.jsonl"
    path.write_text("".join(json.dumps(
        {"tick": tick, "year": 100, "season": "spring", "event_type": kind,
         "payload": payload}) + "\n" for tick, kind, payload in
        sorted(rows, key=lambda row: row[0])), "utf-8")
    os.utime(path, (1e9 + wall, 1e9 + wall))
    return path


def dead(directory):
    (source,) = list_log_sources(directory)
    timeline = load_timeline(source)
    return [p["name"] for p in
            timeline[timeline["event_type"] == "unit_death"]["payload"]]


# -- the line ------------------------------------------------------------------

def test_a_parent_is_cut_where_its_child_begins(tmp_path):
    write(tmp_path, "a", 0, [(500, "Saved"), (5000, "Unsaved")], [1000], sid="a")
    write(tmp_path, "b", 1000, [(6000, "Later")], sid="b", parent="a", wall=1)
    assert dead(tmp_path) == ["Saved", "Later"]


def test_the_branch_nobody_went_on_from_is_not_history(tmp_path):
    """b was even saved, but the fort went on from a."""
    write(tmp_path, "a", 0, [(500, "Root")], [1000], sid="a")
    write(tmp_path, "b", 1000, [(2000, "Other")], [2500], sid="b", parent="a", wall=1)
    write(tmp_path, "c", 1000, [(2000, "Ours")], [2500], sid="c", parent="a", wall=2)
    assert dead(tmp_path) == ["Root", "Ours"]


def test_looking_into_an_old_save_does_not_rewrite_the_fort(tmp_path):
    write(tmp_path, "a", 0, [(500, "Root")], [1000], sid="a")
    write(tmp_path, "b", 1000, [(9000, "Ours")], [9500], sid="b", parent="a", wall=1)
    write(tmp_path, "c", 1000, sid="c", parent="a", wall=2, end=1100)
    assert dead(tmp_path) == ["Root", "Ours"]


def test_a_missing_parent_costs_nothing_before_it(tmp_path):
    """Its file was deleted, so whether `a` is an ancestor cannot be known.
    Unknown is not abandoned."""
    write(tmp_path, "a", 0, [(500, "Early")], [1000], sid="a")
    write(tmp_path, "c", 9000, [(9500, "Late")], sid="c", parent="gone", wall=2)
    assert dead(tmp_path) == ["Early", "Late"]


def test_old_logs_join_and_end_where_the_signed_ones_begin(tmp_path):
    write(tmp_path, "old", 0, [(500, "Before"), (9000, "NotThisSave")])
    write(tmp_path, "new", 3000, [(4000, "Now")], sid="a", wall=1)
    assert dead(tmp_path) == ["Before", "Now"]


def test_two_forts_alike_in_everything_but_the_uid_stay_apart(tmp_path):
    write(tmp_path, "a", 0, [(500, "One")], [900], uid="f1", sid="a")
    write(tmp_path, "b", 0, [(500, "Two")], [900], uid="f2", sid="b", wall=1)
    assert len(list_log_sources(tmp_path)) == 2


def test_a_uid_that_never_reached_a_save_is_no_fort(tmp_path):
    """Quit without saving the first time: the next load signs it afresh."""
    write(tmp_path, "a", 0, [(500, "Unsaved")], uid="f1", sid="a")
    write(tmp_path, "b", 0, [(700, "Kept")], [900], uid="f2", sid="b", wall=1)
    assert len(list_log_sources(tmp_path)) == 1
    assert dead(tmp_path) == ["Kept"]


# -- compressed logs -----------------------------------------------------------

def pack(path):
    target = path.with_name(path.name + ".gz")
    with gzip.open(target, "wb") as handle:
        handle.write(path.read_bytes())
    path.unlink()
    return target


def test_a_compressed_log_reads_the_same(tmp_path):
    write(tmp_path, "a", 0, [(500, "Saved")], [1000], sid="a")
    write(tmp_path, "b", 1000, [(6000, "Later")], sid="b", parent="a", wall=1)
    before = dead(tmp_path)
    packed = pack(tmp_path / "session_a.jsonl")
    assert dead(tmp_path) == before == ["Saved", "Later"]
    assert log_stem(packed) == "session_a"
    assert find_named(tmp_path, "session_a.jsonl") == packed


def test_a_log_and_its_own_copy_are_one_sitting(tmp_path):
    path = write(tmp_path, "a", 0)
    (tmp_path / "session_a.jsonl.gz").write_bytes(b"half written")
    assert session_files(tmp_path) == [path]


def test_compressing_leaves_the_log_in_use_alone(tmp_path):
    old = write(tmp_path, "a", 0)
    write(tmp_path, "b", 0, wall=1)
    whole, stamp = old.read_bytes(), old.stat().st_mtime
    assert compress_logs.finished(tmp_path) == [old]
    assert compress_logs.finished(tmp_path, now=1e9 + 60) == []
    packed = compress_logs.compress(old)
    assert gzip.decompress(packed.read_bytes()) == whole
    assert packed.stat().st_mtime == pytest.approx(stamp)
    assert not old.exists()


def test_compressing_only_talks_until_told(tmp_path, capsys):
    write(tmp_path, "a", 0)
    write(tmp_path, "b", 0, wall=1)
    compress_logs.main([str(tmp_path)])
    assert "Nothing was changed" in capsys.readouterr().out
    assert len(list(tmp_path.glob("*.jsonl"))) == 2


def test_a_copy_that_differs_keeps_the_original(tmp_path, monkeypatch):
    path = write(tmp_path, "a", 0)
    digests = iter([b"one", b"two"])
    monkeypatch.setattr(compress_logs, "_digest", lambda _handle: next(digests))
    with pytest.raises(OSError):
        compress_logs.compress(path)
    assert [p.name for p in tmp_path.iterdir()] == [path.name]


# -- the version checker -------------------------------------------------------

def checkout(root, fields, page):
    (root / "library" / "xml").mkdir(parents=True)
    (root / "docs" / "dev").mkdir(parents=True)
    (root / "library" / "xml" / "df.x.xml").write_text(
        "".join(f"<int32_t name='{f}'/>" for f in fields), "utf-8")
    (root / "docs" / "dev" / "Lua API.rst").write_text(page, "utf-8")
    return root


def test_a_name_the_update_took_is_reported(tmp_path):
    scripts = tmp_path / "s"
    scripts.mkdir()
    (scripts / "x.lua").write_text(
        "a = unit.blood dfhack.units.gone(unit.mood) -- unit.comment", "utf-8")
    old = checkout(tmp_path / "o", ["blood", "mood", "comment"], "dfhack.units.gone(u)")
    new = checkout(tmp_path / "n", ["mood"], "dfhack.units.other(u)")
    assert check_dfhack.lost(old, new, scripts) == ["blood", "dfhack.units.gone"]
    assert check_dfhack.lost(old, old, scripts) == []


# -- the playtest checks -------------------------------------------------------

def rows(*events):
    return [{"event_type": kind, "payload": payload, "tick": 0, "year": 1}
            for kind, payload in events]


def verdict(check, *events, version=18):
    built = rows(*events)
    return check(built, {"logger18": version >= 18, "all_rows": built})[0]


def test_a_check_fails_only_on_evidence():
    v, start = verify_playtest, ("session_started", {"session_id": "b", "record_kept": True})
    child = ("session_started", {"session_id": "b", "record_kept": True,
                                 "parent_session": "a"})
    check = ("logger_check", {"working": ["x"], "untested": [], "broken": []})
    death = ("unit_death", {"hist_figure_id": 5, "z": 3})
    census = [("citizen_census", {})] * 7

    assert verdict(v.check_captures_work, start, check) == v.PASS
    assert verdict(v.check_captures_work, start, check,
                   ("capture_failed", {"capture": "x", "error": "e"})) == v.FAIL
    assert verdict(v.check_captures_work, start) == v.FAIL
    assert verdict(v.check_captures_work, start, version=17) == v.SKIP

    assert verdict(v.check_save_is_signed, start) == v.SKIP
    assert verdict(v.check_save_is_signed, child) == v.PASS
    assert verdict(v.check_save_is_signed,
                   ("session_started", {"record_kept": False})) == v.FAIL

    assert verdict(v.check_the_parent_is_here, child) == v.SKIP
    assert verdict(v.check_the_parent_is_here, child,
                   ("session_started", {"session_id": "a"})) == v.PASS

    assert verdict(v.check_deaths_have_places) == v.SKIP
    assert verdict(v.check_deaths_have_places, death) == v.PASS
    assert verdict(v.check_deaths_have_places, ("unit_death", {})) == v.FAIL

    assert verdict(v.check_weapons, death) == v.SKIP
    assert verdict(v.check_weapons, ("unit_death", {"weapon": {"name": "axe"}})) == v.PASS

    assert verdict(v.check_death_records, death) == v.SKIP
    assert verdict(v.check_death_records, death,
                   ("death_record", {"victim_hf": 5})) == v.PASS
    # Another death at the site while nobody watched proves nothing here.
    assert verdict(v.check_death_records, ("death_record", {"victim_hf": 5})) == v.SKIP
    assert verdict(v.check_death_records, ("death_record", {"victim_hf": 5}),
                   ("unit_death", {"hist_figure_id": 6, "was_citizen": True})) == v.FAIL

    assert verdict(v.check_lives, census[0]) == v.SKIP
    assert verdict(v.check_lives, *census) == v.FAIL
    assert verdict(v.check_lives, ("citizen_life", {"dreams": [1]})) == v.PASS

    assert verdict(v.check_wealth) == v.SKIP
    assert verdict(v.check_wealth, ("fort_wealth", {"total": 0})) == v.SKIP
    assert verdict(v.check_wealth, ("fort_wealth", {"total": 9})) == v.PASS


def test_the_playtest_reads_the_whole_fort(tmp_path):
    write(tmp_path, "a", 0, [(500, "One")], sid="a")
    newest = write(tmp_path, "b", 1000, sid="b", parent="a", wall=1)
    write(tmp_path, "c", 0, [(500, "Else")], uid="f2", sid="c")
    pack(tmp_path / "session_a.jsonl")
    started = [r["payload"]["session_id"] for r in
               verify_playtest.fort_rows(str(newest))
               if r["event_type"] == "session_started"]
    assert started == ["a", "b"]
