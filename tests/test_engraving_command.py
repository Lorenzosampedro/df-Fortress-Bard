"""An Engraving somebody can find: `--engraving`, and the box in the app.

The promise worth a test is that there is one Engraving. The command gathers
the fort in one go and the app gathers it in stages, so the two could drift
apart while each still wrote a page that looked right.
"""

import asyncio
import json
import webbrowser

import pytest

from bard import __main__ as command
from bard import app as app_module
from bard.app import BardApp, EngravingBox
from tests.test_app_loading import settle
from tests.test_app_switching import write_fort


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """A fort, a place for its page, and a browser that only takes notes."""
    opened = []
    monkeypatch.setattr(app_module, "OUTPUT_DIR", tmp_path / "out")
    monkeypatch.setattr(BardApp, "open_url",
                        lambda self, url, **_kw: opened.append(url))
    monkeypatch.setattr(webbrowser, "open_new_tab", lambda url: opened.append(url) or True)
    return write_fort(tmp_path, "Alpha", 1, deaths=3), tmp_path, opened


def _in_app(log, size, do):
    async def drive():
        app = BardApp(log)
        async with app.run_test(size=size) as pilot:
            await settle(app, pilot)
            return await do(app, pilot)
    return asyncio.run(drive())


async def _click_the_box(app, pilot):
    assert await pilot.click(EngravingBox), "something is drawn over the box"
    for _ in range(400):
        await pilot.pause(0.02)
        if not app._codex_writing:
            return


def test_the_command_and_a_click_on_the_box_write_the_same_page(desk, capsys):
    log, tmp_path, opened = desk
    _in_app(log, (80, 24), _click_the_box)
    (page,) = (tmp_path / "out").iterdir()
    from_app = page.read_bytes()
    page.unlink()

    assert command.main([str(log), "--engraving"]) == 0
    assert page.read_bytes() == from_app
    assert opened == [page.resolve().as_uri()] * 2
    said = capsys.readouterr().out.splitlines()
    assert said[0].startswith("Reading Alpha") and said[0].endswith("…")
    assert said[1].startswith("The Engraving of Alpha") and "1 season" in said[1]
    assert said[2:] == [f"Saved to {page.resolve()}", "Opening it in your browser."]


def test_out_saves_there_and_opens_nothing(desk, capsys):
    log, tmp_path, opened = desk
    there = tmp_path / "share" / "alpha.html"
    assert command.main([str(log), "--engraving", "--out", str(there)]) == 0
    assert there.is_file() and not opened and not (tmp_path / "out").exists()
    assert "browser" not in capsys.readouterr().out


def test_no_browser_is_said(desk, monkeypatch, capsys):
    monkeypatch.setattr(webbrowser, "open_new_tab", lambda _url: False)
    assert command.main([str(desk[0]), "--engraving"]) == 0
    assert capsys.readouterr().out.endswith("Open that file in your browser.\n")


@pytest.mark.parametrize("args, said", [
    (["--engraving", "--out", "alpha.txt"], "a name ending in .html, not alpha.txt"),
    (["--out", "alpha.html"], "--out only goes with --engraving"),
])
def test_a_mistyped_command_says_what_is_wrong(desk, capsys, args, said):
    with pytest.raises(SystemExit) as stopped:
        command.main([str(desk[0]), *args])
    assert stopped.value.code == 2 and said in capsys.readouterr().err


def test_an_empty_log_writes_no_page(desk, capsys):
    _log, tmp_path, opened = desk
    empty = tmp_path / "elsewhere" / "session_Empty.jsonl"
    empty.parent.mkdir()
    empty.write_text("", encoding="utf-8")
    assert command.main([str(empty), "--engraving"]) == 1
    assert "No events found in" in capsys.readouterr().err
    assert not opened and not (tmp_path / "out").exists()


def test_a_log_that_is_not_there_is_not_called_a_page_that_failed(desk, capsys):
    assert command.main([str(desk[1] / "nosuch.jsonl"), "--engraving"]) == 1
    assert "Could not read nosuch" in capsys.readouterr().err


def test_the_count_leaves_out_what_the_fort_has_none_of():
    from bard import codex
    data = {"notes": [1, 2], "graves": [], "works": [1], "beasts": []}
    assert codex.holds(data) == "2 seasons, 1 work"


@pytest.mark.parametrize("size", [(80, 24), (120, 36)])
def test_the_box_is_whole_and_the_latest_season_still_shows(tmp_path, size):
    """The box takes its rows from the list, which opens at its last season."""
    log = tmp_path / "session_Long.jsonl"
    with open(log, "w", encoding="utf-8") as handle:
        for n in range(40):
            handle.write(json.dumps({
                "tick": (n % 4) * 100800 + 50, "year": 100 + n // 4,
                "season": ("spring", "summer", "autumn", "winter")[n % 4],
                "event_type": "unit_death",
                "payload": {"unit_id": n, "name": f"Urist {n}", "race": 1,
                            "race_name": "dwarf", "cause": "STRUCK"}}) + "\n")

    async def look(app, pilot):
        for _ in range(4):
            await pilot.pause()
        rows = ["".join(part.text for part in strip)
                for strip in app.screen._compositor.render_strips()]
        return "\n".join(row[:20] for row in rows), rows[-1]

    left, footer = _in_app(log, size, look)
    for line in ("The Engraving", "this fort as", "a web page", "winter 109"):
        assert line in left, f"{line!r} is not on screen:\n{left}"
    assert footer.split()[:2] == ["o", "Engraving"] and "Quit" in footer
