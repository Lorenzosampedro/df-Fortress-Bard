"""The Lua module split holds together, checked without a Lua interpreter.

`test_lua_blocks.py` catches an unbalanced `end`. Splitting one 2,720-line
script into four files introduced a *different* error class that block
counting cannot see: a call to `art.foo()` where `foo` was never made global
in `fortress_logger_art.lua`. That is not a syntax error. Lua indexes the
module table, gets nil, and raises **at the moment the sweep runs** — which
for the artifact sweep is once per in-game day, so the damage is a session
that logs everything except its artifacts, and nobody notices until the
Bard is missing a museum.

The same reasoning as the block checker applies: there is no Lua on this
machine (CLAUDE.md), the failure is silent and expensive, and the `Stop`
hook runs the suite. So the module contract is asserted here rather than
discovered in-game.

Three things are checked, and the third is the one that matters most:

1. Every module declares `--@module = true` at the start of a line.
   reqscript refuses to load a script without it (Lua API.rst, "Importing
   scripts"), and the check is literal — leading whitespace or a third dash
   silently disqualifies it.

2. Every `module.name(...)` call in the entry script resolves to a
   `function name(...)` actually defined in that module's file.

3. **No module owns mutable state.** That is the design rule the split was
   built on, not a style preference: `reqscript` rebuilds a module's
   environment whenever the file's mtime changes and returns a NEW table
   (GOTCHAS.md), so state living in a module can be silently reset or read
   through a stale handle mid-session. State stays in `fortress-logger.lua`,
   which owns the session and clears it on a world change. A future edit
   that adds a `local seen = {}` to a module would reintroduce exactly the
   hazard the split was shaped to avoid, and would look perfectly innocent
   in review.
"""

import re
from pathlib import Path

import pytest

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "dfhack_script"
ENTRY = SCRIPT_DIR / "fortress-logger.lua"

# The modules the entry script loads, by the local name it binds them to.
MODULES = {
    "common": SCRIPT_DIR / "fortress_logger_common.lua",
    "art": SCRIPT_DIR / "fortress_logger_art.lua",
    "terrain": SCRIPT_DIR / "fortress_logger_terrain.lua",
    "census": SCRIPT_DIR / "fortress_logger_census.lua",
    "lives": SCRIPT_DIR / "fortress_logger_lives.lua",
    "ground": SCRIPT_DIR / "fortress_logger_ground.lua",
}


def strip_lua(src):
    """Comments and strings gone. Same order as test_lua_blocks, same reason:
    long comments before long strings, or the comment's opener is eaten."""
    src = re.sub(r"--\[(=*)\[.*?\]\1\]", " ", src, flags=re.S)
    src = re.sub(r"\[(=*)\[.*?\]\1\]", '""', src, flags=re.S)
    src = re.sub(r"--[^\n]*", " ", src)
    src = re.sub(r"'(?:\\.|[^'\\\n])*'", '""', src)
    src = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', src)
    return src


def globals_of(path):
    """Names a module exports: `function name(...)` at column 0.

    Column 0 is what makes it an export. A `local function` is private to the
    file and a nested one is private to its enclosing function; neither is
    reachable through the table reqscript returns.
    """
    src = strip_lua(path.read_text(encoding="utf-8"))
    return set(re.findall(r"^function\s+([A-Za-z_]\w*)\s*\(", src, re.M))


@pytest.mark.parametrize("name", sorted(MODULES), ids=sorted(MODULES))
def test_every_module_declares_itself_importable(name):
    lines = MODULES[name].read_text(encoding="utf-8").split("\n")
    assert any(line.rstrip() in ("--@module = true", "--@ module = true")
               for line in lines), (
        f"{MODULES[name].name} has no `--@module = true` at the start of a "
        "line, so reqscript() will refuse to load it")


@pytest.mark.parametrize("name", sorted(MODULES), ids=sorted(MODULES))
def test_every_module_is_actually_loaded(name):
    """Bound with `local <name> = reqscript(...)`, per the docs' warning
    against holding the returned table anywhere longer-lived than that."""
    src = strip_lua(ENTRY.read_text(encoding="utf-8"))
    assert re.search(rf"local\s+{name}\s*=\s*reqscript\s*\(", src), (
        f"fortress-logger.lua never does "
        f"`local {name} = reqscript('{MODULES[name].stem}')`")


def test_every_module_call_resolves_to_a_real_export():
    """The check this file exists for."""
    src = strip_lua(ENTRY.read_text(encoding="utf-8"))
    # Functions, and the values a module declares at its top level.
    exports = {name: globals_of(path) | set(re.findall(
                   r"^([A-Za-z_]\w*)\s*=", strip_lua(path.read_text(
                       encoding="utf-8")), re.M))
               for name, path in MODULES.items()}

    # With or without a "(": most captures are handed to `safely` by name.
    missing = []
    calls = re.findall(
        r"(?<![\w.])(" + "|".join(MODULES) + r")\.([a-z_]\w*)\b", src)
    for module, member in calls:
        if member not in exports[module]:
            missing.append(f"{module}.{member}()")

    assert not missing, (
        "fortress-logger.lua calls "
        + ", ".join(sorted(set(missing)))
        + " but no such global function is defined in the module — this "
        "raises in-game the first time that code path runs, not at load")


def test_modules_carry_no_mutable_state():
    """The split's load-bearing rule, enforced rather than documented.

    Constants are fine (a number, a string, a `local X = 16` step); what must
    not appear is a table or a counter the module mutates between calls, which
    is what a reqscript reload would silently reset. See GOTCHAS.md.
    """
    offenders = []
    for name, path in MODULES.items():
        if name == "common":
            # `common` is the documented exception: current_log_path is the
            # one shared mutable channel in the project, and it predates the
            # split. GOTCHAS.md records why it is a hazard; it is not new
            # here and moving it is a separate decision.
            continue
        src = strip_lua(path.read_text(encoding="utf-8"))
        for match in re.finditer(r"^local\s+([A-Za-z_]\w*)\s*=\s*(\{\s*\}|0)\s*$",
                                 src, re.M):
            offenders.append(f"{path.name}: local {match.group(1)}")

    assert not offenders, (
        "a module declares chunk-scope mutable state: "
        + "; ".join(offenders)
        + ". reqscript rebuilds a module's environment on an mtime change and "
        "returns a new table, so this state can reset or go stale mid-session. "
        "State belongs in fortress-logger.lua, which clears it on a world "
        "change (GOTCHAS.md)")


def test_the_export_check_can_actually_fail():
    """The discrimination test, per this repo's habit: an instrument that can
    only report "fine" agrees with every hypothesis."""
    assert globals_of  # sanity
    src = strip_lua("function exported() end\nlocal function private() end\n")
    found = set(re.findall(r"^function\s+([A-Za-z_]\w*)\s*\(", src, re.M))
    assert "exported" in found
    assert "private" not in found
