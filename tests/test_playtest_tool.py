"""The two ways tools/playtest.py could hurt, checked without the game.

An invented fort written among the real logs, or a script that no longer
parses found out six minutes in. The rest of it is its own test.
"""

import re

import pytest

from luahost import REPO, needs_lua, run
from tools import playtest


def test_the_copy_never_logs_to_the_real_folder(tmp_path):
    source = (REPO / "dfhack_script" / "fortress_logger_common.lua").read_text("utf-8")
    copied = playtest.redirect(source, tmp_path)
    assert re.findall("(?m)^LOG_DIR = .*$", copied) == [
        f"LOG_DIR = '{tmp_path.as_posix()}'"]


def test_it_refuses_when_it_cannot_redirect(tmp_path):
    with pytest.raises(SystemExit):
        playtest.redirect("log_folder = 'C:/x/logs/raw'", tmp_path)


@needs_lua
def test_its_lua_parses():
    run((REPO / "tools" / "playtest.lua").read_text("utf-8"), "playtest",
        execute=False)
