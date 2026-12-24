"""The fort's own rock, read back from the scans beside the logs.

`fortress_logger_ground.lua` writes one file per sitting; docs/events.md says
what is in it. A file is a state and not a history, so the only question is
which one is true: a map taken in play that was never saved shows halls the
fort does not have. The timeline already leaves such play out, so a map counts
when the event that announced it is in the timeline and was written at the very
moment the file says it was taken.
"""

import json
import re
from pathlib import Path

import numpy as np

from .fort_views import records_of
from .logfiles import find_named, open_log

BLOCK = 16
UNSEEN, NO_BLOCK = -1, -2
_TILE = re.compile(r"(\d+)(?:([wm])([1-7]))?")


def scans(timeline, files):
    """[(path, year, tick)] of every map the fort's history holds, newest first."""
    folders = list(dict.fromkeys(Path(file).parent for file in files))
    found = []
    for row in reversed(records_of(timeline, "ground_scanned")):
        payload = row.get("payload")
        name = payload.get("file") if isinstance(payload, dict) else None
        if not isinstance(name, str):
            continue
        for folder in folders:
            path = find_named(folder, Path(name).name)
            if path:
                found.append((path, row["year"], row["tick"]))
                break
    return found


def newest_ground(found):
    """The first map in `found` that is whole and is the one announced, or None.

    A sitting scans again each season into the same file, so the file may be
    younger than the event in hand. Then it shows play that was not saved.
    """
    for path, year, tick in found:
        try:
            ground = read_ground(path)
        except (OSError, EOFError, ValueError, KeyError, TypeError, IndexError):
            continue
        if (ground["year"], ground["tick"]) == (year, tick):
            return ground
    return None


def read_ground(path):
    """One map file. Raises ValueError if it is cut short or of another kind.

    `tiles` is [level, y, x] of tiletypes, with UNSEEN and NO_BLOCK for the
    rest; `water` and `magma` the same shape, 0 to 7 deep.
    """
    # Whole and at once: Windows will not let the logger replace a file while
    # somebody has it open.
    with open_log(path) as handle:
        lines = handle.read().decode("utf-8").splitlines()
    first, *levels, last = [json.loads(line) for line in lines]
    if first.get("ground") != 1:
        raise ValueError(f"not a map this reader knows: {path}")
    wide, long, high = first["x"], first["y"], first["z"]
    # A file cut short has one level too few: its last is taken for the end.
    if [level["z"] for level in levels] != list(range(high)):
        raise ValueError(f"levels are missing: {path}")

    known = {"?": (UNSEEN, 0, 0), "-": (NO_BLOCK, 0, 0)}
    layers = np.stack([_level(level["runs"], wide, long, known)
                       for level in levels])
    return {
        "tiles": layers[..., 0], "water": layers[..., 1], "magma": layers[..., 2],
        "region_z": first["region_z"], "year": last["year"], "tick": last["tick"],
        "kinds": {int(tile): kind for tile, kind in last["kinds"].items()},
        "buildings": last["buildings"],
        "stones": {z: (name, (red, green, blue))
                   for z, name, red, green, blue in last["stones"]},
    }


def _level(runs, wide, long, known):
    """[y, x, (tiletype, water, magma)] of one level's runs.

    `known` remembers what each code means, from one level to the next.
    """
    codes, counts = [], []
    for run in runs.split():
        code, _, count = run.partition("*")
        if code not in known:
            found = _TILE.fullmatch(code)
            if not found:
                raise ValueError(f"no such tile: {code!r}")
            tile, liquid, depth = found.groups()
            known[code] = (int(tile), int(depth or 0) * (liquid == "w"),
                           int(depth or 0) * (liquid == "m"))
        codes.append(known[code])
        counts.append(int(count or 1))
    flat = np.repeat(np.array(codes, np.int16), counts, axis=0)
    # Raises ValueError when the tiles do not fill the level.
    blocks = flat.reshape(long // BLOCK, wide // BLOCK, BLOCK, BLOCK, 3)
    return blocks.transpose(0, 2, 1, 3, 4).reshape(long, wide, 3)
