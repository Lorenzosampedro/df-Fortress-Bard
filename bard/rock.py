"""The fort's own rock, packed for the Engraving: one byte a tile.

The game has some 700 tiletypes and the page draws about twenty things, so a
tile becomes what it looks like. Unexplored rock is its own class and wins over
everything, whatever the file might say about it.
"""

import base64
import zlib

import numpy as np

from analysis.ground import UNSEEN
from analysis.seasons import SEASONS, quarter

AIR, HIDDEN, STONE, ORE, LAVA_STONE, SOIL, BUILT = range(7)
FLOOR, SMOOTH, EARTH, GRASS, DARK_GRASS = range(10, 15)
RAMP, STAIRS, BOULDER = 20, 21, 22
GREEN_RAMP = 24
TRUNK, LEAVES, SHRUB, MUSHROOM = range(30, 34)
WATER, MAGMA = 40, 41
BUILDING = 50  # and up: the place in `buildings`

_WALLS = {"SOIL": SOIL, "MINERAL": ORE, "LAVA_STONE": LAVA_STONE,
          "CONSTRUCTION": BUILT}
_FLOORS = {"SOIL": EARTH, "GRASS_LIGHT": GRASS, "GRASS_DARK": DARK_GRASS,
           "GRASS_DRY": EARTH, "GRASS_DEAD": EARTH, "CONSTRUCTION": SMOOTH}
_EMPTY = ("EMPTY", "RAMP_TOP", "NONE")


def looks_like(shape, material, special):
    """What a tiletype is drawn as, from the three names DF gives it."""
    if shape in _EMPTY:
        return AIR
    if material in ("TREE", "ROOT"):
        return TRUNK if shape in ("WALL", "TRUNK_BRANCH", "RAMP") else LEAVES
    if material == "MUSHROOM":
        return MUSHROOM
    if shape == "WALL":
        return _WALLS.get(material, STONE)
    if shape == "FORTIFICATION":
        return BUILT
    if shape == "BOULDER":
        return BOULDER
    if shape == "BROOK_TOP":
        return WATER
    if shape in ("FLOOR", "PEBBLES", "BROOK_BED"):
        return SMOOTH if special == "SMOOTH" else _FLOORS.get(material, FLOOR)
    if shape == "RAMP":
        return (GREEN_RAMP if material == "SOIL" or material.startswith("GRASS")
                else RAMP)
    if shape.startswith("STAIR"):
        return STAIRS
    if shape in ("SHRUB", "SAPLING"):
        return SHRUB
    return AIR


def classes(ground):
    """([level, y, x] of class bytes, the kinds of building in their order)."""
    tiles = ground["tiles"]
    table = np.zeros(max([int(tiles.max()), *ground["kinds"]], default=0) + 1,
                     np.uint8)
    for tile, kind in ground["kinds"].items():
        table[tile] = looks_like(*kind)
    looks = np.where(tiles < 0, AIR, table[np.maximum(tiles, 0)])

    solid = np.isin(looks, [STONE, ORE, LAVA_STONE, SOIL, BUILT])
    looks[(ground["water"] > 0) & ~solid] = WATER
    looks[(ground["magma"] > 0) & ~solid] = MAGMA

    # A zone is a line on the ground, laid over the beds and doors inside it.
    things = [b for b in ground["buildings"] if b[0] != "Civzone"]
    kinds = sorted({thing[0] for thing in things})
    for kind, x1, y1, x2, y2, z in things:
        # A bridge or a stockpile covers open air too, and air stays open.
        under = looks[z, y1:y2 + 1, x1:x2 + 1]
        under[under != AIR] = BUILDING + kinds.index(kind)
    looks[tiles == UNSEEN] = HIDDEN
    return looks.astype(np.uint8), kinds


def page(ground):
    """What the page gets, or None for a fort nobody has scanned."""
    if ground is None:
        return None
    looks, kinds = classes(ground)
    high, long, wide = looks.shape
    return {
        "size": [wide, long, high],
        "scanned": f"{SEASONS[quarter(ground['tick']) % 4]} {ground['year']}",
        # The page inflates this itself: x fastest, then y, then the level.
        "tiles": base64.b64encode(zlib.compress(looks.tobytes(), 9)).decode(),
        "buildings": kinds,
        "strata": [None if z not in ground["stones"] else
                   [ground["stones"][z][0], "#%02x%02x%02x" % ground["stones"][z][1]]
                   for z in range(high)],
    }
