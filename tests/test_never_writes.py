"""The Bard never writes to the log directory. Enforced, not intended.

This is the promise that makes live-follow safe to leave running while you
play: the app polls a directory DFHack is appending to every ten seconds,
and the reason that cannot corrupt a fort is that nothing in `bard/` or
`analysis/` opens a log for anything but reading. Python's `open()` on
Windows uses shared-read semantics, so reading alongside DFHack is fine;
one stray write mode is what would turn "read-only companion app" into
"thing that ate my save".

Modelled on `test_lua_modules.py`, and for the same reason: it is a design
rule that a future edit could break while looking perfectly innocent in
review, so it is checked by the suite rather than written in a comment
nobody re-reads. `analysis/` is included because the Bard imports it and
`--text` runs it; the guarantee is about the packages, not about one file.

The allowlist is per FUNCTION rather than per file, and the test asserts it
holds nothing stale (see the last test). That matters: an allowlist that
survives the disappearance of the thing it excused quietly becomes a
blanket exemption for whatever is written there next.
"""

import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ("bard", "analysis")

# Anything here in a mode string means the handle can change the file. "+"
# included: "r+" is a read mode that writes.
WRITE_MODE_CHARS = set("wax+")

# Methods whose name alone settles it. Deliberately excludes `write`,
# `rename` and `replace`, which are all ambiguous in this codebase --
# `DataFrame.rename` and `str.replace` are both used and neither touches a
# file. Ambiguity is handled by the module-qualified set below instead;
# a check that cries wolf gets silenced, which is worse than a narrower one.
MUTATING_METHODS = frozenset({
    "write_text", "write_bytes", "writelines", "unlink", "rmdir", "touch",
    "mkdir", "truncate", "to_csv", "to_json", "to_parquet", "to_pickle",
    "to_feather", "to_excel",
})

# The ambiguous names, disambiguated by what they are called on.
MUTATING_MODULE_CALLS = frozenset({
    ("os", "remove"), ("os", "rename"), ("os", "replace"), ("os", "unlink"),
    ("os", "makedirs"), ("os", "mkdir"), ("os", "rmdir"), ("os", "truncate"),
    ("os", "write"), ("shutil", "rmtree"), ("shutil", "move"),
    ("shutil", "copy"), ("shutil", "copy2"), ("shutil", "copyfile"),
    ("shutil", "copytree"), ("shutil", "copyfileobj"),
})

# The only places in either package that are allowed to write, by
# (path relative to the repo, function name). `action_save` writes the
# curated notes and the prompt into `logs/bard/` -- a different directory
# from the one DFHack owns, and only when the player presses `s`.
# `write_codex` writes one .html there when they press `o`, and refuses
# any other kind of file, so it cannot be pointed at a log.
ALLOWED = frozenset({
    ("bard/app.py", "action_save"),
    ("bard/codex.py", "write_codex"),
})


def _dotted(node):
    """`os.path` for an attribute chain, or None if it isn't a plain name."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def _mode_of(call, position):
    """The `mode` argument of an open() call: (given, value).

    `position` differs between the spellings and getting it wrong is
    silent: builtin `open(file, mode)` puts it second, while the bound
    `path.open(mode)` puts it first, so reading args[1] for both misses
    every `path.open("wb")` in the tree. Found by the discrimination test
    below, which is the entire argument for having one.
    """
    if len(call.args) > position:
        arg = call.args[position]
    else:
        arg = next((kw.value for kw in call.keywords if kw.arg == "mode"), None)
    if arg is None:
        return False, None
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return True, arg.value
    return True, None  # computed at runtime -- unprovable, so not allowed


def _write_reason(call):
    """Why this call could change a file on disk, or None if it can't."""
    func = call.func
    name = None
    if isinstance(func, ast.Name):
        name = func.id
    elif isinstance(func, ast.Attribute):
        name = func.attr

    if name == "open":
        # `gzip.open(file, mode)` is a function like the builtin, not a method
        # of the thing being opened.
        takes_path = (isinstance(func, ast.Name)
                      or _dotted(func.value) == "gzip")
        given, mode = _mode_of(call, 1 if takes_path else 0)
        if not given:
            return None  # defaults to "r"
        if mode is None:
            return "open() with a mode this check cannot read"
        if set(mode) & WRITE_MODE_CHARS:
            return f"open(..., {mode!r})"
        return None

    if isinstance(func, ast.Attribute):
        if name in MUTATING_METHODS:
            return f".{name}()"
        root = _dotted(func.value)
        if root and (root, name) in MUTATING_MODULE_CALLS:
            return f"{root}.{name}()"
    return None


def _calls(node, owner):
    """Every call in `node`, paired with the function that contains it."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield from _calls(child, child.name)
            continue
        if isinstance(child, ast.Call):
            yield owner, child
        yield from _calls(child, owner)


def writes_in(source, label):
    """Every filesystem write in one module, as (function, reason) pairs.

    Split out from the test so the discrimination test below can run it over
    a string, which is the only way to watch this check go red without
    committing a file that eats logs.
    """
    return [(owner, _write_reason(call))
            for owner, call in _calls(ast.parse(source), "<module>")
            if _write_reason(call)]


def _modules():
    for package in PACKAGES:
        for path in sorted((REPO_ROOT / package).glob("*.py")):
            yield path.relative_to(REPO_ROOT).as_posix(), path


@pytest.mark.parametrize("relative,path", list(_modules()),
                         ids=[rel for rel, _ in _modules()])
def test_nothing_in_the_app_writes_to_disk(relative, path):
    """The invariant. One failure here is a fort's log at risk."""
    offenders = [f"{owner}: {reason}"
                 for owner, reason in writes_in(path.read_text(encoding="utf-8"),
                                                relative)
                 if (relative, owner) not in ALLOWED]
    assert not offenders, (
        f"{relative} can write to disk: " + "; ".join(offenders)
        + ". The Bard reads logs a running DFHack is appending to, so the "
        "packages hold no write path at all except action_save (which writes "
        "to logs/bard). Add to ALLOWED only with a reason that survives "
        "'could this ever be pointed at logs/raw?'")


def test_the_allowlist_holds_nothing_stale():
    """An exemption for a write that no longer exists is a blank cheque for
    whatever gets written in that function next."""
    for relative, owner in sorted(ALLOWED):
        source = (REPO_ROOT / relative).read_text(encoding="utf-8")
        found = [name for name, _reason in writes_in(source, relative)]
        assert owner in found, (
            f"{relative}:{owner} is allowed to write but no longer does — "
            "drop it from ALLOWED rather than leaving the exemption open")


def test_neither_package_reaches_for_the_tools():
    """tools/compress_logs.py replaces logs on purpose, when the player types
    its name. Imported from the app it would be a write path after all."""
    for relative, path in _modules():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = ([alias.name for alias in node.names]
                     if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom)
                     else [])
            assert not any(name.split(".")[0] == "tools" for name in names), relative


# The discrimination tests. A check that has only ever passed is not
# evidence (CLAUDE.md), and this one can't be broken on purpose in the tree
# without committing something that could damage a log, so it is broken
# against strings instead.

@pytest.mark.parametrize("line", [
    'open(LOG_DIR / "session.jsonl", "a")',
    'open(path, "w", encoding="utf-8")',
    'open(path, mode)',
    'path.open("wb")',
    'gzip.open(path, "wb")',
    'gzip.open(path, mode)',
    'Path(target).write_text(body)',
    'path.unlink()',
    'os.remove(path)',
    'os.replace(tmp, path)',
    'shutil.rmtree(directory)',
    'frame.to_csv(out)',
])
def test_the_check_catches_a_write(line):
    assert writes_in(f"def go():\n    {line}\n", "x.py"), (
        f"{line!r} went unnoticed")


@pytest.mark.parametrize("line", [
    'open(session_file, "rb")',
    'open(manifest, "r", encoding="utf-8")',
    'open(path)',
    'gzip.open(path, "rb")',
    'frame.rename(columns={"a": "b"})',
    'text.replace("a", "b")',
    'listing.clear()',
    'container.remove_children()',
])
def test_the_check_leaves_reads_alone(line):
    """The other half of discrimination: a check that flags everything is
    the same as no check, because it gets turned off."""
    assert not writes_in(f"def go():\n    {line}\n", "x.py"), (
        f"{line!r} was wrongly flagged as a write")
