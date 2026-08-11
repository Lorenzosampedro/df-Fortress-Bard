"""Every Lua block keyword has its `end`.

**There is no Lua interpreter on this machine** (CLAUDE.md), so nothing parses
`fortress-logger.lua` until DFHack loads it — and a syntax error there is not
a degraded feature, it is **zero capture for the whole session**. That is the
one genuinely bad outcome in this project: a lost afternoon of play cannot be
regenerated, and the failure shows up as a line in the DFHack console that a
player who was busy playing did not see.

This does not parse Lua and cannot replace running it. It counts block
keywords after stripping comments and strings, which catches exactly the error
class a large hand-edited file actually suffers: a missing or extra `end` after
an edit deep inside a nested function. That was worth automating the moment the
file passed 2,000 lines and gained a second timer.

It is deliberately in `tests/` rather than in a script nobody remembers to
run: the `Stop` hook runs the suite before a turn can end, so "the Lua still
closes its blocks" becomes a fact rather than a claim — the same reasoning
that put the hook there.
"""

import re
from pathlib import Path

import pytest

LUA_FILES = sorted((Path(__file__).resolve().parent.parent / "dfhack_script")
                   .rglob("*.lua"))

# `for`/`while` are counted under their own keyword, so the `do` that follows
# them must not be counted twice. A bare `do ... end` block is its own.
OPENERS = ("function", "if", "while", "for")


def strip_lua(src):
    """Comments and string literals gone, in the order Lua itself sees them.

    Long comments first: `--[[ ... ]]` contains `[[ ... ]]`, so stripping long
    strings first would eat the comment's opener and leave its body as code.
    """
    src = re.sub(r"--\[(=*)\[.*?\]\1\]", " ", src, flags=re.S)
    src = re.sub(r"\[(=*)\[.*?\]\1\]", '""', src, flags=re.S)
    src = re.sub(r"--[^\n]*", " ", src)
    src = re.sub(r"'(?:\\.|[^'\\\n])*'", '""', src)
    src = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', src)
    return src


def unclosed_blocks(src):
    """Blocks still open at end of file, innermost last, as (keyword, line)."""
    stack, line = [], 1
    for match in re.finditer(r"\n|[A-Za-z_]\w*", strip_lua(src)):
        token = match.group()
        if token == "\n":
            line += 1
        elif token in OPENERS or token == "repeat":
            stack.append((token, line))
        elif token == "do":
            if not (stack and stack[-1][0] in ("for", "while")):
                stack.append((token, line))
        elif token == "end":
            if not stack:
                return [("extra 'end'", line)]
            stack.pop()
        elif token == "until":
            if stack and stack[-1][0] == "repeat":
                stack.pop()
    return stack


@pytest.mark.parametrize("path", LUA_FILES, ids=lambda p: p.name)
def test_lua_blocks_are_balanced(path):
    open_blocks = unclosed_blocks(path.read_text(encoding="utf-8"))
    assert not open_blocks, (
        f"{path.name} has {len(open_blocks)} unclosed block(s): "
        + ", ".join(f"{kind} at line {line}" for kind, line in open_blocks[-5:])
    )


def test_the_check_can_actually_fail():
    """The discrimination test this repo keeps relearning the need for: an
    instrument that can only ever report "fine" agrees with every hypothesis.
    Both directions, because a stray `end` and a missing one are different
    edits and only one of them leaves the stack non-empty."""
    assert unclosed_blocks("function f() if x then return 1 end")
    assert unclosed_blocks("function f() return 1 end end")
    assert not unclosed_blocks("function f() if x then return 1 end end")


def test_strings_and_comments_cannot_open_a_block():
    """The commentary in these files is dense and full of prose like "the
    function ends" — counting keywords inside it would make the check fire on
    documentation."""
    assert not unclosed_blocks("-- if this counted, the function would fail\n")
    assert not unclosed_blocks("local s = 'if for while function'\n")
    assert not unclosed_blocks("--[[ if for\n while function ]]\n")
