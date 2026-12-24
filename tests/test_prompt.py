"""The prompt is made of the liner notes, wherever it is asked for.

The command line used to wrap the event list while the app wrapped the notes,
so the same fort gave an AI two different stories.
"""

import asyncio

import pytest

from bard import __main__ as command
from bard import app as app_module
from bard import prompt
from bard.app import BardApp
from tests.test_app_loading import settle
from tests.test_live_follow import _append_events
from tests.test_app_switching import write_fort

NOTES = "  Spring 5 — a quiet season\n\n  Nobody died.\n"
LIFE = "\n  Urist, miner\n    spring 5     threw a tantrum\n"


@pytest.fixture
def log(tmp_path):
    """Spring 100 to spring 101, with nothing logged in the three between."""
    path = write_fort(tmp_path, "Alpha", 1, deaths=3)
    _append_events(path, [500, 501])
    return path


def _printed(capsys, *args):
    assert command.main([str(arg) for arg in args]) == 0
    return capsys.readouterr().out


def test_the_app_and_the_command_line_give_the_same_prompts(
        log, tmp_path, monkeypatch, capsys):
    out = tmp_path / "out"
    monkeypatch.setattr(app_module, "OUTPUT_DIR", out)

    async def drive():
        app, copied = BardApp(log), []
        app.copy_to_clipboard = copied.append
        async with app.run_test(size=(80, 24)) as pilot:
            await settle(app, pilot)
            await pilot.press("p")
            await pilot.press("P")
            await pilot.press("s")
            await pilot.pause()
            return copied, [n.message for n in app._notifications]

    (season, fort), said = asyncio.run(drive())
    assert _printed(capsys, log, "--prompt") == season
    assert _printed(capsys, log, "--text", "--prompt") == season
    assert _printed(capsys, log, "--prompt", "--whole-fort") == fort
    assert season != fort and "spring 101" in season
    assert said[0].startswith("Copied the prompt for spring 101.") and "P copies" in said[0]
    assert "all of Alpha" in said[1] and "5 seasons" in said[1]
    saved = {path.name.split("_", 1)[1]: path.read_text(encoding="utf-8")
             for path in out.iterdir()}
    assert saved["whole-fort_bard_prompt.txt"] == fort
    assert saved["101-1-spring_bard_prompt.txt"] == season
    assert set(saved) == {"whole-fort_bard_prompt.txt", "101-1-spring_bard_prompt.txt",
                          "101-1-spring_liner_notes.txt"}


def test_a_season_is_chosen_by_name(log, capsys):
    first = _printed(capsys, log, "--prompt", "--season", " Spring  100")
    assert "one season there, spring 100," in first
    assert "Spring 101" not in first


@pytest.mark.parametrize("args, said", [
    (["--prompt", "--season", "winter 99"],
     "which runs from spring 100 to spring 101"),
    (["--season", "spring 100"], "only go with --prompt"),
    (["--whole-fort"], "only go with --prompt"),
    (["--prompt", "--session", "0"], "choose with --season"),
    (["--prompt", "--whole-fort", "--season", "spring 100"], "not allowed with"),
])
def test_a_mistyped_command_says_what_is_wrong(log, capsys, args, said):
    with pytest.raises(SystemExit) as stopped:
        command.main([str(log), *args])
    assert stopped.value.code == 2 and said in capsys.readouterr().err


def test_plain_text_is_still_every_event_and_no_prompt(log, capsys):
    told = _printed(capsys, log, "--text")
    assert told.startswith("The Bard sings of Session") and "You are" not in told


def test_a_guideline_is_only_given_for_what_the_account_holds():
    plain = prompt.build_prompt(NOTES, "Alpha", "spring 5")
    for line, more in ((prompt.LIFE, LIFE), (prompt.BY_HAND, "  ✎ “We dug.”\n"),
                       (prompt.BACKGROUND, "  Also this season: An animal died.\n"),
                       (prompt.SCENE, "  ✦ The engraving on Ax was read.\n")):
        assert line not in plain
        assert line in prompt.build_prompt(NOTES + more, "Alpha", "spring 5")


def test_the_whole_fort_is_told_apart_from_one_season():
    whole = prompt.build_prompt(NOTES + LIFE, "Alpha", "spring 5 to summer 9", whole=True)
    assert "history, spring 5 to summer 9, season by season" in whole
    assert prompt.CHOOSE in whole and prompt.LIVES in whole and prompt.LIFE not in whole


def test_the_hall_is_the_forts_and_not_the_worlds():
    said = prompt.build_prompt(NOTES, "Alpha — The Legendary Realm", "spring 5")
    assert "the great hall of Alpha. Below" in said
    assert "---\nSpring 5 — a quiet season\n\nNobody died.\n---\n" in said
