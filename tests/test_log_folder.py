"""The logger and the Bard agree on where the logs are.

Each works it out for itself, in its own language, and a disagreement is
silent: the fort is logged and the Bard says there is nothing there.
"""

import json
import re

import pytest

from analysis.logfiles import log_folder
from bard import __main__ as command
from bard import app as app_module
from luahost import REPO, needs_lua, play


@needs_lua
@pytest.mark.parametrize("name, beside", [
    (None, False),
    ("session_Axe_1.jsonl", True),
    ("session_Axe_1.jsonl.gz", True),
    # What a fresh clone of the repo has there, and what a scan leaves.
    ("fort_groups.json", False),
    ("ground_Axe_1.jsonl", False),
    ("session_Axe_1.jsonl.part", False),
])
def test_both_halves_find_the_same_folder(tmp_path, monkeypatch, name, beside):
    raw, home = tmp_path / "repo" / "logs" / "raw", tmp_path / "Dorin"
    raw.mkdir(parents=True)
    if name:
        (raw / name).write_text("{}\n")
    for variable in ("USERPROFILE", "HOME"):
        monkeypatch.setenv(variable, str(home))
    ours = log_folder(raw)
    assert ours == (raw if beside else home / "Fortress-Bard" / "logs")

    # The backslashes are what Windows really says.
    said = play(tmp_path, f"""
        dfhack.findScript = function(name)
            return [[{(tmp_path / "repo" / "dfhack_script").as_posix()}/]] .. name .. ".lua" end
        dfhack.filesystem.listdir = function(path)
            return path == [[{raw.as_posix()}]] and {{{f'"{name}"' if name else ""}}} or {{}} end
        os.getenv = function(key) return key == "USERPROFILE" and [[{home}]] or nil end
        dfhack.println(reqscript("fortress_logger_common").default_log_dir())""")
    assert said.splitlines()[-1] == ours.as_posix()


@needs_lua
@pytest.mark.parametrize("users, home", [
    (["Dórin", "Public"], "Dórin"),
    (["José (work)", "Jose (work)"], "José (work)"),
    (["Łukasz", "Public"], "Łukasz"),  # Windows may say "?ukasz"
    # Two it could be: left as Windows said it, never a guess.
    (["Dórin", "Dúrin"], None),
])
def test_an_accent_in_the_players_name_is_spelled_as_the_disk_does(
        tmp_path, users, home):
    """Found in the game: nothing at all was logged for such a player."""
    said_by_windows = (home or users[0]).encode("cp1252", "replace")
    raw = "".join(f"\\{byte}" if byte > 127 else chr(byte) for byte in said_by_windows)
    listed = ", ".join(f'"{name}"' for name in users)
    said = play(tmp_path, f"""
        dfhack.filesystem.listdir = function(path)
            return path == "C:/Users/" and {{{listed}}} or {{}} end
        os.getenv = function(key)
            return key == "USERPROFILE" and "C:\\\\Users\\\\{raw}" or nil end
        dfhack.println(reqscript("fortress_logger_common").default_log_dir())""")
    path = said.splitlines()[-1]
    if home:
        assert path == f"C:/Users/{home}/Fortress-Bard/logs"
    else:
        assert not any(name in path for name in users)


@needs_lua
@pytest.mark.parametrize("fails", ["return false", 'error("No mapping")'])
def test_a_folder_that_cannot_be_made_is_said_and_the_game_goes_on(tmp_path, fails):
    said = play(tmp_path, """dwarf(1, "Urist Bo")
        dfhack.filesystem.mkdir_recursive = function() FAILS end
        load_game() pass(2400) quit_game()""".replace("FAILS", fails))
    assert "cannot make the folder" in said and "set LOG_DIR" in said
    assert not list(tmp_path.glob("session_*"))


def test_nobody_s_own_folder_is_written_in_the_scripts():
    for path in [*(REPO / "dfhack_script").rglob("*.lua"),
                 *(REPO / "dfhack_init").iterdir()]:
        assert not re.search(r"[A-Z]:/Users/", path.read_text("utf-8")), path.name


def test_the_init_file_is_one_dfhack_reads_and_runs_the_logger():
    (path,) = (REPO / "dfhack_init").iterdir()
    assert re.fullmatch(r"onMapLoad.*\.init", path.name)
    lines = [line for line in path.read_text("utf-8").splitlines()
             if not line.startswith("#")]
    assert lines == ["fortress-logger"]
    assert (REPO / "dfhack_script" / "fortress-logger.lua").is_file()


# -- opening them -------------------------------------------------------------

def refused(capsys, *args):
    with pytest.raises(SystemExit) as stopped:
        command.main(list(args))
    assert stopped.value.code == 2
    return " ".join(capsys.readouterr().err.split())


def test_with_nothing_logged_it_says_where_it_looked_and_offers_the_demo(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(app_module, "DEFAULT_LOG_DIR", tmp_path / "none")
    said = refused(capsys, "--notes")
    assert f"no fort logged yet in {tmp_path / 'none'}." in said
    assert said.endswith("python -m bard --demo")


def test_a_folder_can_be_opened(tmp_path, capsys):
    (tmp_path / "session_Axe.jsonl").write_text(json.dumps({
        "tick": 5, "year": 100, "season": "spring", "event_type": "unit_death",
        "payload": {"unit_id": 1, "name": "Urist", "race": 1,
                    "race_name": "dwarf", "cause": "STRUCK"}}) + "\n")
    assert command.main([str(tmp_path), "--notes"]) == 0
    assert "Urist" in capsys.readouterr().out


def test_the_demo_takes_no_log(capsys):
    assert "leave out the log" in refused(capsys, "x.jsonl", "--demo")
