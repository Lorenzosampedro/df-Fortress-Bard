# Fortress Bard

**Your Dwarf Fortress game, remembered.** A small script writes down what happens
in your fort while you play. The Bard turns it into something to read, and into one
web page you can walk through.

![Dangledmines opened into seven floors, like a stair: the forest on top, the living halls pulled out and lit, the caverns at the foot](docs/images/fort.png)

*Dangledmines, seven years of a real game, in its own rock, opened into its floors.
Point at one to pull it out, click to go inside. Each red X is where dwarves died.*

**[Walk through Dangledmines in your browser](https://lorenzosampedro.github.io/df-Fortress-Bard/)**,
nothing to install.

## Try it on your computer, without the game

You need Python 3.10 or newer.

```bash
git clone https://github.com/Lorenzosampedro/df-Fortress-Bard
cd df-Fortress-Bard
pip install .
python -m bard --demo --engraving    # that fort as a web page, in your browser
python -m bard --demo                # the same fort in the terminal
```

## What you get

**The story, season by season.** Who came, who died and by whose hand, who came
back as a ghost:

```
  Summer 114                                                     21 dead

  The forgotten beast Thomo Hateevils the Murky came, an enormous
  dimetrodon with external ribs. It killed 18 of the 21 dwarves who
  died. Monom Eralmomuz, a cook, was the first to die, and Rith
  Izegeshtân, a dwarven child, the last. Thomo was killed by Asmel
  Giantbane, the champion. The fort had numbered 37; 17 were left.

  Rakust Sitalthob Urthazdudgoth Emäth, spearmaster
    autumn 113   named a silver spear Tatekanir
                 killed 59 olm men
    winter 113   killed six olm men
    spring 114   killed an olm man
    summer 114   was killed by the forgotten beast Thomo Hateevils the
                 Murky
    winter 116   came back as a ghost, and was put to rest
```

**The Engraving.** The whole fort as one web page, in one file that works offline
and can be sent to a friend. Open the rock floor by floor, go down into the halls, and
meet the fort's dead, its beasts and its works of art.

| | |
|---|---|
| ![The living halls seen from above, bedroom by bedroom](docs/images/halls.png) | ![The Bestiary: a forgotten beast as a statue, on a heap of skulls](docs/images/bestiary.png) |
| Inside one floor: the living halls, elevation 13 | Thomo, who killed 18 dwarves |

**The terminal app.** The same story beside charts of who survives and who is close
to breaking. It follows your fort while you play.

**A prompt for an AI,** if you want a song of it. The Bard only writes the prompt:
nothing leaves your computer.

## Log your own fort

You need Dwarf Fortress with [DFHack](https://docs.dfhack.org/). In your Dwarf
Fortress folder:

1. Copy everything inside `dfhack_script/` into `dfhack-config/scripts/`.
2. Copy `dfhack_init/onMapLoad.fortress-bard.init` into `dfhack-config/init/`.
3. Load a fort and play.

Then, during the game or years later:

```bash
python -m bard                  # your fort, in the terminal
python -m bard --engraving      # your fort, as a web page
python -m bard --notes          # the story, printed
python -m bard --prompt         # the latest season, as a prompt for any AI
```

The logger only reads the game, apart from a small mark in your save that says which
log it belongs to. It cannot tell what happened before you installed it. It draws
your fort's real rock once a map scan is done, about a minute into play.

Tested on Windows with DFHack 53.17-r1. Linux, Mac and Proton are untested.
[More on setup](docs/setup.md), such as where the logs go and how to write notes of
your own while you play.

## Read more

| | |
|---|---|
| [Setup](docs/setup.md) | Installing, where the logs go, your own notes |
| [The Bard](docs/bard.md) | Every view, key and option |
| [What is logged](docs/events.md) | Every event and field |
| [Your own analysis](docs/analysis.md) | The logs as pandas tables, ready for survival analysis |
| [Tests](docs/testing.md) and [status](docs/status.md) | For anybody who wants to change it |

`dfhack_script/` is the logger (Lua), `analysis/` reads the logs, and `bard/` tells
them. The working notes are in [`plan.md`](plan.md), [`GOTCHAS.md`](GOTCHAS.md),
[`VERIFY.md`](VERIFY.md) and [`IMPLEMENTED.md`](IMPLEMENTED.md).

## License

[MIT](LICENSE).
