"""What kind of place a hall is, read off the scanned map.

The log says how many died on a level; only the rock says that the level is a
landing on a stair. Every answer here is about the tiles where something
happened, never about the level as a whole: a cavern and a bedroom share many.
"""

import collections

import numpy as np

from bard import phrasing, rock

LONG_STAIR = 10  # levels, before a stair is a place of its own
BESIDE = 2       # tiles from the stair and still on it
_MAGMA_NEAR, _CAVERN_NEAR = 3, 12
_ROOFLESS = [rock.AIR, rock.TRUNK, rock.LEAVES]
_GROWTH = [rock.GRASS, rock.DARK_GRASS, rock.SHRUB, rock.MUSHROOM]
_COUNTED = (("Bed", "bed"), ("Workshop", "workshop"), ("Furnace", "furnace"),
            ("Statue", "statue"))


class Sites:
    """The scanned map, asked about places. Coordinates are the log's own."""

    def __init__(self, ground):
        self.looks, _ = rock.classes(ground)
        self.buildings = [b for b in ground["buildings"] if b[0] != "Civzone"]
        covers = ~np.isin(self.looks, _ROOFLESS)
        # How much stands over a tile that is not sky or a tree.
        over = np.cumsum(covers[::-1], axis=0)[::-1] - covers
        self.roofed = over > 0
        self.growth = np.isin(self.looks, _GROWTH) & self.roofed

    def _around(self, table, at, reach, levels=0):
        x, y, z = at
        return table[max(0, z - levels):z + levels + 1,
                     max(0, y - reach):y + reach + 1,
                     max(0, x - reach):x + reach + 1]

    def under_the_sky(self, at):
        x, y, z = at
        return not self.roofed[z, y, x]

    def by_magma(self, at):
        return bool((self._around(self.looks, at, _MAGMA_NEAR)
                     == rock.MAGMA).any())

    def in_a_cavern(self, at):
        return bool(self._around(self.growth, at, _CAVERN_NEAR, 1).any())

    def stair(self, at):
        """(x, y, bottom, top) of the longest stair at a tile or beside it."""
        x0, y0, z = at
        high, long, wide = self.looks.shape
        best = None
        for y in range(max(0, y0 - BESIDE), min(long, y0 + BESIDE + 1)):
            for x in range(max(0, x0 - BESIDE), min(wide, x0 + BESIDE + 1)):
                steps = self.looks[:, y, x] == rock.STAIRS
                if not steps[z]:
                    continue
                low = top = z
                while low and steps[low - 1]:
                    low -= 1
                while top + 1 < high and steps[top + 1]:
                    top += 1
                if best is None or top - low > best[3] - best[2]:
                    best = (x, y, low, top)
        return best if best and best[3] - best[2] + 1 >= LONG_STAIR else None

    def built_on(self, low, high):
        """Where the buildings of these levels stand, a tile for each."""
        return [((x1 + x2) // 2, (y1 + y2) // 2, z)
                for _, x1, y1, x2, y2, z in self.buildings if low <= z <= high]

    def slept_on(self, z):
        return any(b[0] == "Bed" and b[5] == z for b in self.buildings)

    def counted(self, low, high):
        """"53 beds, 27 workshops", or nothing."""
        found = collections.Counter(b[0] for b in self.buildings
                                    if low <= b[5] <= high)
        return ", ".join(phrasing.count(found[kind], word)
                         for kind, word in _COUNTED if found[kind])


def on_a_stair(sites, spots):
    """The stair half or more of these places are on, or None."""
    held = [stair for stair in map(sites.stair, spots) if stair]
    if not held or 2 * len(held) < len(spots):
        return None
    return max(held, key=lambda stair: stair[3] - stair[2])


def same_stair(one, other):
    """Two shafts side by side that share levels are one staircase."""
    return (abs(one[0] - other[0]) <= 2 * BESIDE
            and abs(one[1] - other[1]) <= 2 * BESIDE
            and one[2] <= other[3] and other[2] <= one[3])


def name(sites, kind, spots):
    """What to call a hall where these things happened, or None if the map
    has nothing to add to the name it has.

    The answer true of the most places wins, and it has to hold for half.
    """
    under, cavern = sites.under_the_sky, sites.in_a_cavern
    tests = {
        "grave": [("graveyard", under)],
        "life": [("surface town", under), ("cavern town", cavern)],
        "death": [("magma's edge", sites.by_magma), ("open field", under),
                  ("cavern floor", cavern)],
        "beast": [("wilds", under), ("cavern wilds", cavern)],
    }[kind]
    true_of = {called: sum(map(test, spots)) for called, test in tests}
    called = max(true_of, key=true_of.get)
    return called if true_of[called] * 2 >= len(spots) > 0 else None
