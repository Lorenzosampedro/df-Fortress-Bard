# Setup

Installing the Lua scripts into a DFHack install and running them in-game.
Once you have logs, carry on to [Loading logs into pandas](analysis.md) and
[The Bard](bard.md).

[← Back to the README](../README.md)


## 1. Configure and install the Lua scripts into DFHack

First, open `dfhack_script/fortress_logger_common.lua` and edit the
`LOG_DIR` constant near the top to the **absolute path** of this repo's
`logs/raw` folder on your machine. The scripts run inside DFHack's own
process, whose working directory is the DF install — not this repo — so
this path can't be resolved automatically and must be set once per
machine. (Both `fortress-logger.lua` and `gui/bard.lua` read `LOG_DIR`
from this one shared file — you only need to set it here, not per script.)

This repo's `dfhack_script/` folder has several files
(`fortress-logger.lua`, `fortress_logger_common.lua`, the five subsystem
modules `fortress_logger_art.lua` / `fortress_logger_terrain.lua` /
`fortress_logger_census.lua` / `fortress_logger_lives.lua` /
`fortress_logger_ground.lua`, `dump-creature-raws.lua`, and `gui/bard.lua`
/ `gui/bard-note.lua` in a subfolder), so it needs to be made available to
DFHack as a whole folder, not symlinked file-by-file. The modules are
loaded by `reqscript`, which searches DFHack's script paths by name — so a
partial install where `fortress-logger.lua` is visible but the modules are
not fails at load with "Could not find script", and captures nothing.

**Before you pick: a DFHack command's name is its file path.** DFHack joins
the command you type onto each of its script directories in turn — *"if
`teleport` is run, these folders are searched in order for `teleport.lua`"*
([Core: Custom script paths](https://docs.dfhack.org/en/stable/docs/Core.html)).
That is exactly why this repo's `gui/bard.lua` is run as `gui/bard`, and it
is also why **where** you install the folder decides what you have to type.
Option A is recommended precisely because it is the only one that keeps the
command names short.

**Option A — register the folder as a script path (recommended):** add a
line to your DFHack install's `dfhack-config/script-paths.txt`:

```
+C:/path/to/df-Fortress-Bard/dfhack_script
```

The leading `+` searches this path before DFHack's built-in ones. Because
`dfhack_script/` itself becomes a search root, the commands are
`fortress-logger`, `gui/bard` and `gui/bard-note` — the names used
throughout these docs. Changes in this repo take effect immediately with no
copying. Requires a DFHack restart after editing this file, since it's only
read at startup.

**Option B — symlink the whole folder into `hack/scripts/`:**

Windows (run as Administrator, from this repo's root):

```powershell
New-Item -ItemType SymbolicLink `
  -Path "C:\path\to\Dwarf Fortress\hack\scripts\df-fortress-logger" `
  -Target "$PWD\dfhack_script"
```

macOS/Linux:

```bash
ln -s "$(pwd)/dfhack_script" \
  "/path/to/Dwarf Fortress/hack/scripts/df-fortress-logger"
```

**Option C — copy:** copy the entire `dfhack_script/` folder (keeping
`gui/` nested inside it) into your DFHack install's `hack/scripts/` folder,
renaming it to `df-fortress-logger` to match Option B. You'll need to
re-copy the whole folder after making any changes.

> **Options B and C change every command name.** The search root is
> `hack/scripts/`, not the folder you put inside it, so the folder name
> becomes a prefix:
>
> | Option A | Options B and C |
> |---|---|
> | `fortress-logger` | `df-fortress-logger/fortress-logger` |
> | `gui/bard` | `df-fortress-logger/gui/bard` |
> | `gui/bard-note` | `df-fortress-logger/gui/bard-note` |
> | `dump-creature-raws` | `df-fortress-logger/dump-creature-raws` |
>
> Use the prefixed names everywhere below, **including in
> `onMapLoad.init`** — that one matters most, because a wrong name there
> fails at world load with nothing but a console line to say so, and the
> result is a session that logs nothing at all.
>
> Do not try to dodge this by copying the files loose into `hack/scripts/`
> so the short names work. That mixes them into DFHack's own script folder,
> where a DFHack update can overwrite or remove them.

## 2. Run it in-game

`fortress-logger` isn't a step you run alongside the Bard — it's the
entire point of the project (every event type this repo captures goes
through it). If it isn't running, nothing gets logged for that session at
all, silently. So the recommended setup auto-starts it rather than
relying on remembering to type a command every time:

1. Add this single line to your DFHack install's
   `dfhack-config/init/onMapLoad.init`:

   ```
   fortress-logger
   ```

   (Requires a DFHack restart to take effect, same as `script-paths.txt`.)
2. Launch Dwarf Fortress with DFHack, load or start a fort, and play —
   each load writes its own
   `logs/raw/session_<fort>_<id>_<date>-<time>_<code>.jsonl`, no command
   needed. Only forts are logged, not adventurers or legends.

If you'd rather not auto-start it, you can instead run `fortress-logger`
manually from the DFHack console each time you load a fort — just know
that if you forget, that session's events won't be captured at all.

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

Whenever you want a recap of the current session (Phase 5, "The Bard" —
see [plan.md](../plan.md)), run in the DFHack console:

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

That writes `logs/raw/creature_raws_<world>.json` next to the session
logs. `ingest.py` picks it up automatically and fills in any missing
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
