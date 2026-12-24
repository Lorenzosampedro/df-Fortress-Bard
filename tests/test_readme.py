"""The README is the one page every stranger reads, and nothing else runs it.

It quotes the demo fort, so a change to how the notes are told makes it false.
Then copy the season again from `python -m bard --demo --notes`.
"""

import os
import re
import subprocess
import sys

import pytest

from bard import __main__ as command
from luahost import REPO

README = (REPO / "README.md").read_text("utf-8")
PAGES = [REPO / "README.md", *sorted((REPO / "docs").glob("*.md"))]


def blocks(language):
    # Every block is matched, or the text between two would pass for one.
    return [body for kind, body in re.findall(r"^```(\w*)\n(.*?)^```$", README, re.S | re.M)
            if kind == language]


def test_the_season_it_quotes_is_the_one_the_demo_prints(capsys):
    (quoted,) = blocks("")
    assert command.main(["--demo", "--notes"]) == 0
    assert "Summer 114" in quoted and quoted in capsys.readouterr().out


def test_every_option_it_names_exists(capsys):
    used = {option for block in blocks("bash") for line in block.splitlines()
            if line.startswith("python -m bard")
            for option in re.findall(r"--[a-z-]+", line.split("#")[0])}
    with pytest.raises(SystemExit):
        command.main(["--help"])
    offered = set(re.findall(r"--[a-z-]+", capsys.readouterr().out))
    assert {"--demo", "--engraving"} <= used <= offered


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_every_link_and_picture_is_there(page):
    text = page.read_text("utf-8")
    links = re.findall(r"\]\((?!https?:|#)([^)\s#]+)", text)
    assert links
    assert [link for link in links if not (page.parent / link).exists()] == []


def test_help_can_be_piped_on_windows():
    """`python -m bard --help | more` gives Python the old Windows encoding."""
    asked = subprocess.run([sys.executable, "-m", "bard", "--help"], cwd=REPO,
                           env={**os.environ, "PYTHONIOENCODING": "cp1252"},
                           capture_output=True)
    assert asked.returncode == 0, asked.stderr.decode(errors="replace")[-300:]
    assert "✧" in asked.stdout.decode("utf-8")
