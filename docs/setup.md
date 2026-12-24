# Setup

Installing the Lua scripts into a DFHack install and running them in-game.
Once you have logs, carry on to [Loading logs into pandas](analysis.md) and
[The Bard](bard.md).

[← Back to the README](../README.md)


## 1. Copy the logger into DFHack

Nothing to edit. In your Dwarf Fortress folder there is a `dfhack-config` folder
(DFHack makes it the first time it runs). Copy, from this repo:

| Copy | Into |
|---|---|
| everything inside `dfhack_script/`, its `gui` folder too | `dfhack-config/scripts/` |
| `dfhack_init/onMapLoad.fortress-bard.init` | `dfhack-config/init/` |

DFHack looks in both places by itself
([Core](https://docs.dfhack.org/en/stable/docs/Core.html), *Script paths* and
*Init files*). The second file starts the logger whenever a map loads.

To update, copy them again. To remove the logger, delete them; the logs stay.

## 2. Play

Load or start a fort. The DFHack console says where the log is going:

```
fortress-logger: logging to C:/Users/Urist/Fortress-Bard/logs/session_Dangledmines_425_20261223-160000_3b005f3e.jsonl
```

Each load writes its own file. Only forts are logged, not adventurers or legends.

### Where the logs go

`Fortress-Bard/logs` in your home folder, made when needed. The Bard looks there
too, and saves its notes and Engravings beside it, in `Fortress-Bard/bard`.

If a `logs/raw` folder beside `dfhack_script/` already holds session logs, both
use that one instead.

To keep them anywhere else, set `LOG_DIR` in `fortress_logger_common.lua` and
open that folder with `python -m bard D:/my/logs`. Under Proton the game's home
folder is not yours, so give the Bard the folder the console names. If the
console says `cannot make the folder`, set `LOG_DIR` too.

### If you want to change the scripts

Register the repo instead of copying, and your edits run at the next load. In
`dfhack-config/script-paths.txt`:

```
+C:/path/to/df-Fortress-Bard/dfhack_script
```

DFHack reads that file only when it starts. Do not also copy the scripts: you
would not know which ones ran. The init file is still needed.

Do not put the folder in `hack/scripts/`. A DFHack update can remove it, and the
commands would take the folder's name (`df-fortress-logger/gui/bard`).

### Did it start?

The console says `all N captures work`, or names the ones an update broke.
Everything else is still logged.

### Before you update DFHack

```
python -m analysis.check_dfhack OLD NEW
```

takes two checkouts of the DFHack source (with submodules) and prints every
name the scripts use that the new one has lost.

### When the logs get big

```
python tools/compress_logs.py
```

lists the finished logs; `--do-it` replaces each with a `.gz` about a
sixteenth the size, after reading the copy back. Every command here opens
either kind. It leaves the newest log, and any written in the last hour, alone.

## 3. Ask the Bard for a recap (optional)

Whenever you want a recap of the current session, run in the DFHack console:

```
gui/bard
```

This shows an in-game confirmation dialog; accepting it logs one more
`bard_requested` event into the current session's log — nothing more
happens on the DFHack side (DFHack's Lua can't run the Python analysis
itself, see [GOTCHAS](../GOTCHAS.md)), so the actual recap is produced later, from
Python, whenever you get to it. You can also bind `gui/bard` to a hotkey
via DFHack's built-in `gui/hotkeys` menu instead of typing the command
each time.

## 3b. Dump the creature raws (only for old logs)

Every event carries `race` as an integer, and `fortress-logger.lua`
resolves it to a readable `race_name` as it logs. If you have logs from
before that landed, they only have the bare id, and charts show
`creature #637` instead of `rodent woman`.

The id can't be resolved after the fact from the log alone: it's an index
into the creature raws *that world* loaded, so it means different things
under different mod sets. With the world loaded, run once in the DFHack
console:

```
dump-creature-raws
```

That writes `creature_raws_<world>.json` next to the session logs. `ingest.py` picks it up automatically and fills in any missing
`race_name`. Re-run it if you change your mods. Names the Lua script
logged at the time always take precedence over the dump, since the raws
could have shifted in between.

## 3c. Write your own notes (optional, but the best thing in the log)

Whenever something happens that the game won't record — a hall finished, a
decision made, a plan that went wrong — run in the DFHack console:

```
gui/bard-note
```

A text box appears; type one line and press Enter. It's logged as a
`player_note` at the current in-game moment, and shows up in the Bard's
account marked `✎`, in chronological order with everything else. Escape
cancels, and an empty box logs nothing.

Worth binding to a hotkey via `gui/hotkeys` — the whole value depends on
it being fast enough to use in the moment, without breaking play to type a
command.

The input is a single line (DFHack's `showInputPrompt` is built on a
one-line edit field). That's deliberate rather than a limitation to work
around: a note is a headline, and the Bard's job is to expand headlines
into prose. If you want paragraphs, write several notes.
