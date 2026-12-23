"""The map of the fort, from the logger's file to the Engraving.

What can go wrong quietly: rock from play that was never saved, unexplored rock
given away, tiles laid out in the wrong order, and a broken file that takes the
whole page down with it.
"""

import base64
import gzip
import json
import os
import re
import zlib
from pathlib import Path

import numpy as np
import pytest

from analysis.ground import NO_BLOCK, newest_ground, read_ground, scans
from analysis.ingest import list_log_sources, load_fort
from bard import rock
from tests.test_lineage import write
from tools import compress_logs

KINDS = {"1": ["FLOOR", "STONE", "SMOOTH"], "2": ["WALL", "STONE", "NORMAL"],
         "3": ["EMPTY", "AIR", "NONE"]}


def write_map(directory, name, tick, runs=("?*512", "2*512"), done=True,
              buildings=(), year=100):
    """Two blocks side by side, two levels, unless told otherwise."""
    lines = [{"ground": 1, "x": 32, "y": 16, "z": len(runs), "region_z": -29}]
    lines += [{"z": z, "runs": level} for z, level in enumerate(runs)]
    if done:
        lines.append({"done": True, "year": year, "tick": tick, "kinds": KINDS,
                      "buildings": list(buildings),
                      "stones": [[1, "gabbro", 128, 0, 255]]})
    path = directory / f"ground_{name}.jsonl"
    path.write_text("\n".join(map(json.dumps, lines)), "utf-8")
    return path


def announce(directory, name, *ticks):
    """Add a ground_scanned event to a sitting, at each tick."""
    path = directory / f"session_{name}.jsonl"
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    rows += [{"tick": tick, "year": 100, "season": "spring",
              "event_type": "ground_scanned",
              "payload": {"file": f"ground_{name}.jsonl"}} for tick in ticks]
    rows.sort(key=lambda row: row["tick"])
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), "utf-8")


def true_map(directory):
    (source,) = list_log_sources(directory)
    return newest_ground(scans(load_fort(source)["timeline"], source["files"]))


# -- reading --------------------------------------------------------------------

def test_every_tile_lands_where_the_game_had_it(tmp_path):
    # Block by block, x before y: tile 17 is the second row of the first block,
    # tile 256 the first of the second block.
    path = write_map(tmp_path, "a", 5, ["1*17 2m7 1*238 2w3 -*255"])
    ground = read_ground(path)
    assert ground["tiles"].shape == (1, 16, 32)
    assert ground["tiles"][0, 1, 1] == 2 and ground["magma"][0, 1, 1] == 7
    assert ground["tiles"][0, 0, 16] == 2 and ground["water"][0, 0, 16] == 3
    assert ground["tiles"][0, 0, 17] == NO_BLOCK
    assert (ground["magma"] > 0).sum() == (ground["water"] > 0).sum() == 1
    assert ground["stones"] == {1: ("gabbro", (128, 0, 255))}


@pytest.mark.parametrize("broken", [
    {"runs": ["1*511"]}, {"runs": ["1*513"]}, {"runs": ["x*512"]}, {"done": False}])
def test_a_file_that_is_not_whole_is_refused(tmp_path, broken):
    with pytest.raises(ValueError):
        read_ground(write_map(tmp_path, "a", 5, **broken))


# -- which map ------------------------------------------------------------------

def test_the_newest_map_is_the_forts(tmp_path):
    write(tmp_path, "a", 0, sid="a", saved=[1000])
    write(tmp_path, "b", 1000, sid="b", parent="a", wall=1)
    for name, tick in (("a", 10), ("b", 1010)):
        announce(tmp_path, name, tick)
        write_map(tmp_path, name, tick)
    assert true_map(tmp_path)["tick"] == 1010


def test_a_map_of_play_that_was_never_saved_is_not_shown(tmp_path):
    """The first sitting went on to 5000 and scanned again, into the same file.
    The next one starts from the save at 1000, so that map never happened."""
    write(tmp_path, "a", 0, sid="a", saved=[1000], end=6000)
    announce(tmp_path, "a", 10, 5000)
    write_map(tmp_path, "a", 5000)
    write(tmp_path, "b", 1000, sid="b", parent="a", wall=1)
    assert true_map(tmp_path) is None


def test_a_broken_map_gives_way_to_an_older_one(tmp_path):
    write(tmp_path, "a", 0, sid="a", saved=[1000])
    write(tmp_path, "b", 1000, sid="b", parent="a", wall=1)
    announce(tmp_path, "a", 10)
    announce(tmp_path, "b", 1010)
    write_map(tmp_path, "a", 10)
    write_map(tmp_path, "b", 1010, done=False)
    assert true_map(tmp_path)["tick"] == 10


def test_a_map_is_compressed_with_its_log_and_read_the_same(tmp_path):
    write(tmp_path, "a", 0, sid="a", saved=[1000])
    write(tmp_path, "b", 1000, sid="b", parent="a", wall=1)
    announce(tmp_path, "a", 10)
    old, new = write_map(tmp_path, "a", 10), write_map(tmp_path, "b", 1010)
    for path in tmp_path.iterdir():  # writing has made them all look new
        os.utime(path, (1e9 + ("_b" in path.name),) * 2)
    over = compress_logs.finished(tmp_path)
    assert old in over and new not in over
    for path in over:
        compress_logs.compress(path)
    assert gzip.open(tmp_path / "ground_a.jsonl.gz").read()
    assert true_map(tmp_path)["tick"] == 10


# -- what the page gets ---------------------------------------------------------

def _looks(page):
    wide, long, high = page["size"]
    return np.frombuffer(zlib.decompress(base64.b64decode(page["tiles"])),
                         np.uint8).reshape(high, long, wide)


def test_the_page_gets_things_and_never_what_is_unexplored(tmp_path):
    page = rock.page(read_ground(write_map(
        tmp_path, "a", 5, ["1*3 ?*2 3 2 1w4 1m2 2m7 1*502"], buildings=[
            ["Civzone", 0, 0, 9, 9, 0], ["Bed", 2, 0, 6, 0, 0]])))
    bed = rock.BUILDING + page["buildings"].index("Bed")
    # The bed is laid over floor, unexplored rock, open air and a wall. A zone
    # is not a thing, and magma inside a wall does not show.
    assert _looks(page)[0, 0, :10].tolist() == [
        rock.SMOOTH, rock.SMOOTH, bed, rock.HIDDEN, rock.HIDDEN, rock.AIR, bed,
        rock.WATER, rock.MAGMA, rock.STONE]
    assert page["buildings"] == ["Bed"]


def test_a_level_nobody_saw_has_no_stone(tmp_path):
    page = rock.page(read_ground(write_map(tmp_path, "a", 5)))
    assert page["strata"] == [None, ["gabbro", "#8000ff"]]
    assert rock.page(None) is None


def test_the_page_can_draw_and_name_every_kind_of_tile():
    """A class the page has no look for is drawn black and called "something"."""
    page = (Path(__file__).parent.parent / "bard/codex.html").read_text("utf8")
    sent = {value for name, value in vars(rock).items()
            if name.isupper() and isinstance(value, int)} - {
                rock.AIR, rock.BUILDING, rock.UNSEEN}
    for table in ("LOOKS", "TILE"):
        body = re.search(rf"const {table} = \{{(.*?)\}};", page)[1]
        known = {int(key) for key in re.findall(r"(?<![\w.#'])(\d+):", body)}
        assert sent == known, table


def test_moving_about_the_rock_takes_no_chapter_letter():
    """The letters leave for a chapter from anywhere; a view on one would never open."""
    page = (Path(__file__).parent.parent / "bard/codex.html").read_text("utf8")
    chapters = re.search(r"const CHAPTERS = (.*?);", page)[1]
    letters = set(re.findall(r"'(\w)'\]", chapters)) | {"w"}
    handler = page[page.index("function key(e)"):page.index("build(); const things")]
    used = set(re.findall(r"[{ ,]'?([^\s'{,])'?:(?:\(\) =>|told)", handler))
    assert len(letters) == 8 and "[" in used and "7" in used
    assert not letters & used
