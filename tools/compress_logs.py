"""Compress the logs of sittings that are over.

    python tools/compress_logs.py            # says what it would do
    python tools/compress_logs.py --do-it    # does it

Two thirds of a log is sparring, line after line of the same words, so gzip
takes it to about a sixteenth. Every reader in this project opens either kind.

Never touches the newest log, nor one written to in the last hour: DFHack may
still hold it open. The original goes only after the compressed copy has been
read back and found identical, byte for byte.

It lives outside `analysis/` and `bard/` because those hold no way to write to
a log at all (tests/test_never_writes.py), and this does nothing else.
"""

import argparse
import gzip
import hashlib
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis.logfiles import log_stem  # noqa: E402

LOG_DIR = Path(__file__).resolve().parent.parent / "logs" / "raw"
QUIET_SECONDS = 3600


def finished(directory, now=None):
    """The plain logs nobody is writing to any more, and the maps beside them."""
    now = time.time() if now is None else now
    logs = sorted(Path(directory).glob("session_*.jsonl"),
                  key=lambda path: path.stat().st_mtime)
    over = [path for path in logs[:-1]
            if now - path.stat().st_mtime > QUIET_SECONDS]
    # Every sitting that is over, its log compressed already or not.
    playing = log_stem(logs[-1]) if logs else ""
    maps = [path for path in sorted(Path(directory).glob("ground_*.jsonl"))
            if path.stem.replace("ground_", "session_", 1) != playing
            and now - path.stat().st_mtime > QUIET_SECONDS]
    return over + maps


def _digest(handle):
    digest = hashlib.sha256()
    for block in iter(lambda: handle.read(1 << 20), b""):
        digest.update(block)
    return digest.digest()


def compress(path):
    """Replace `path` with `path.gz`. Returns the new path."""
    path = Path(path)
    target = path.with_name(path.name + ".gz")
    if target.exists():
        raise FileExistsError(f"{target} is already there; look at both first")
    partial = target.with_name(target.name + ".part")
    stat = path.stat()
    with open(path, "rb") as plain, gzip.open(partial, "wb") as packed:
        shutil.copyfileobj(plain, packed)
    with open(path, "rb") as plain, gzip.open(partial, "rb") as packed:
        same = _digest(plain) == _digest(packed)
    if not same or path.stat().st_size != stat.st_size:
        partial.unlink()
        raise OSError(f"{path.name} changed or did not survive; left as it was")
    # The date says which fort was played last, so the copy keeps it.
    os.utime(partial, (stat.st_atime, stat.st_mtime))
    os.replace(partial, target)
    path.unlink()
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("directory", nargs="?", default=LOG_DIR, type=Path)
    parser.add_argument("--do-it", action="store_true",
                        help="really replace the files")
    args = parser.parse_args(argv)
    logs = finished(args.directory)
    if not logs:
        print("No finished log to compress.")
    for path in logs:
        size = path.stat().st_size / 1e6
        if args.do_it:
            packed = compress(path)
            print(f"{path.name}: {size:.1f} MB -> "
                  f"{packed.stat().st_size / 1e6:.1f} MB")
        else:
            print(f"{path.name}: {size:.1f} MB, would be compressed")
    if logs and not args.do_it:
        print("\nNothing was changed. Add --do-it to compress them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
