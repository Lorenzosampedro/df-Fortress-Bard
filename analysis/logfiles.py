"""Finding and opening session logs, compressed or not.

A log is `session_<name>.jsonl` while it is written and may become
`session_<name>.jsonl.gz` once its sitting is over (tools/compress_logs.py).
Everything that lists or opens one comes through here, so nothing else has to
know there are two spellings.
"""

import gzip
from pathlib import Path

SUFFIXES = (".jsonl", ".jsonl.gz")
BESIDE = Path(__file__).resolve().parent.parent / "logs" / "raw"


def log_folder(beside=BESIDE):
    """Where the logger puts its logs, by the logger's own rule: beside the
    code if some are there already, else in the player's home folder.

    `default_log_dir` in dfhack_script/fortress_logger_common.lua is the other
    half: change both.
    """
    if session_files(beside):
        return Path(beside)
    return Path.home() / "Fortress-Bard" / "logs"


def session_files(directory):
    """Every session log in `directory`, by name, each sitting once.

    A plain file wins over its compressed twin: both exist only while one is
    being compressed, and the plain one is the original.
    """
    directory = Path(directory)
    plain = sorted(directory.glob("session_*.jsonl"))
    have = {path.name for path in plain}
    packed = [path for path in directory.glob("session_*.jsonl.gz")
              if path.name[:-len(".gz")] not in have]
    return sorted([*plain, *packed], key=lambda path: (log_stem(path), path.name))


def open_log(path):
    """The log's bytes, line by line."""
    path = Path(path)
    if path.suffix == ".gz":
        return gzip.open(path, "rb")
    return open(path, "rb")


def log_stem(path):
    """The file's name without either suffix."""
    name = Path(path).name
    for suffix in reversed(SUFFIXES):
        if name.endswith(suffix):
            return name[:-len(suffix)]
    return Path(path).stem


def find_named(directory, name):
    """The log called `name`, even if it has been compressed since. Or None."""
    path = Path(directory) / name
    for candidate in (path, path.with_name(path.name + ".gz")):
        if candidate.is_file():
            return candidate
    return None
