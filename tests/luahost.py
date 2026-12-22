"""Run the logger's Lua in the interpreter DFHack itself uses.

There is no `lua` command on this machine, but DFHack ships `lua53.dll`, and a
DLL can be called from Python. So the scripts are parsed and executed here by
the very library that will run them in the game, against `fake_df.lua`, a small
stand-in for Dwarf Fortress.

What this proves: the scripts parse, their control flow works, files open and
close when they should, one broken field costs one capture. What it cannot
prove: that the game's structs hold what the fake says they do. That is still
VERIFY.md's job.

Its functions are exported under C++ names, because DFHack builds Lua as C++.
"""

import ctypes
import os
from pathlib import Path

import pytest

HACK = Path(os.environ.get(
    "DFHACK_HACK",
    "C:/Program Files (x86)/Steam/steamapps/common/DFHack/hack"))
REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "dfhack_script"
FAKE = Path(__file__).resolve().parent / "fixtures" / "fake_df.lua"

_NAMES = {
    "newstate": "?luaL_newstate@@YAPEAUlua_State@@XZ",
    "openlibs": "?luaL_openlibs@@YAXPEAUlua_State@@@Z",
    "load": "?luaL_loadbufferx@@YAHPEAUlua_State@@PEBD_K11@Z",
    "pcall": "?lua_pcallk@@YAHPEAUlua_State@@HHH_JP6AH0H1@Z@Z",
    "tostring": "?luaL_tolstring@@YAPEBDPEAUlua_State@@HPEA_K@Z",
    "close": "?lua_close@@YAXPEAUlua_State@@@Z",
}


def _library():
    try:
        dll = ctypes.CDLL(str(HACK / "lua53.dll"))
        found = {short: getattr(dll, name) for short, name in _NAMES.items()}
    except (OSError, AttributeError):
        return None
    pointer, text, size = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t
    found["newstate"].restype = pointer
    found["openlibs"].argtypes = found["close"].argtypes = [pointer]
    found["openlibs"].restype = found["close"].restype = None
    found["load"].argtypes = [pointer, text, size, text, text]
    found["pcall"].argtypes = [pointer, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_ssize_t, pointer]
    found["tostring"].argtypes = [pointer, ctypes.c_int, pointer]
    found["tostring"].restype = text
    return found


LUA = _library()
needs_lua = pytest.mark.skipif(
    LUA is None, reason="DFHack's lua53.dll is not installed here")


class LuaError(Exception):
    pass


def run(source, name="chunk", execute=True):
    """Load `source` and run it in a fresh interpreter; its result as text."""
    source = source.encode("utf-8")
    state = LUA["newstate"]()
    try:
        LUA["openlibs"](state)
        failed = LUA["load"](state, source, len(source),
                             f"@{name}".encode(), None)
        if not failed and execute:
            failed = LUA["pcall"](state, 0, 1, 0, 0, None)
        result = LUA["tostring"](state, -1, None).decode("utf-8", "replace")
    finally:
        LUA["close"](state)
    if failed:
        raise LuaError(result)
    return result


def play(log_dir, scenario):
    """Run `scenario` (Lua) with the fake game set up; the console's text."""
    settings = "\n".join(
        f"{key} = [==[{Path(value).as_posix()}]==]" for key, value in {
            "HACK_DIR": HACK, "SCRIPT_DIR": SCRIPTS, "LOGS": log_dir}.items())
    # `return` needs its own chunk, so the fake hands the console back.
    return run(f"{settings}\ndofile([==[{FAKE.as_posix()}]==])\n"
               f"{scenario}\nreturn table.concat(console, '\\n')", "scenario")
