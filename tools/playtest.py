"""Playtest the logger in the real game, without you and without your saves.

    python tools/playtest.py                 # the fort you saved last
    python tools/playtest.py --save region4  # another one
    python tools/playtest.py --installed     # set up as docs/setup.md says

Copies Dwarf Fortress (about 1.4 GB, once) and one save into a folder of its
own, starts that copy, and plays: a day, a save, a dwarf who dies unsaved, the
game killed, the save loaded again, eight days, another death. Then it says
what the log got right. About six minutes; a game window opens meanwhile.

`--installed` copies the scripts into the game's own folders, as a player would,
instead of registering this repo, and gives the game a home folder with an accent
in its name. The logger has to find where to write by itself.

Your install, your saves and `logs/raw` are only ever read. DFHack itself is
used from where Steam put it.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from analysis import verify_playtest  # noqa: E402
from analysis.ingest import list_log_sources, load_timeline  # noqa: E402

STEAM = Path("C:/Program Files (x86)/Steam/steamapps/common")
PORT = "5123"  # not DFHack's usual 5000: a game you have open is left alone
DAY = 1200
INIT = REPO / "dfhack_init" / "onMapLoad.fortress-bard.init"


def redirect(common, log_dir):
    """The text of fortress_logger_common.lua, writing to `log_dir`.

    Refuses rather than guesses: a copy still pointing at logs/raw would put
    an invented history among the real ones.
    """
    text, count = re.subn(r"(?m)^LOG_DIR = .*$",
                          lambda _m: f"LOG_DIR = '{Path(log_dir).as_posix()}'",
                          common)
    if count != 1:
        raise SystemExit("LOG_DIR is not where it was; not starting")
    return text


def newest_save(saves):
    """The save last written to, `current` being the game's own scratch."""
    found = [path for path in Path(saves).iterdir()
             if path.is_dir() and path.name != "current" and any(path.iterdir())]
    return max(found, key=lambda path: path.stat().st_mtime).name


def build(work, game, save, installed=False):
    """The throwaway game. The big part is kept between runs."""
    copy = work / "game"
    if not (copy / "ready").exists():
        print("Copying the game...", flush=True)
        shutil.rmtree(copy, ignore_errors=True)
        copy.mkdir(parents=True)
        for item in game.iterdir():
            if item.name in ("data", "prefs", "mods", "dfhack-config"):
                shutil.copytree(item, copy / item.name)
            elif item.suffix in (".exe", ".dll", ".ini"):
                shutil.copy2(item, copy / item.name)
        # Without this the game asks Steam to start the installed one instead.
        (copy / "steam_appid.txt").write_text("975370")
        # Saves go beside the game, not into AppData.
        (copy / "prefs" / "portable.txt").touch()
        (copy / "ready").touch()
    for name in ("save", "logs", "scripts"):
        shutil.rmtree(work / name if name != "save" else copy / name,
                      ignore_errors=True)
    shutil.copytree(game / "save" / save, copy / "save" / "playtest")
    (work / "logs").mkdir()

    config = copy / "dfhack-config"
    # Whatever an earlier run left there.
    shutil.rmtree(config / "scripts", ignore_errors=True)
    (config / "init" / INIT.name).unlink(missing_ok=True)
    scripts = config / "scripts" if installed else work / "scripts"
    shutil.copytree(REPO / "dfhack_script", scripts)
    shutil.copy2(REPO / "tools" / "playtest.lua", scripts)
    if installed:
        shutil.copy2(INIT, config / "init")
    else:
        common = scripts / "fortress_logger_common.lua"
        common.write_text(redirect(common.read_text("utf-8"), work / "logs"), "utf-8")
    (config / "script-paths.txt").write_text(
        "" if installed else f"+{scripts.as_posix()}\n", "utf-8")
    (config / "init" / "onMapLoad.init").write_text(
        "" if installed else "fortress-logger\n")

    init = copy / "prefs" / "init.txt"
    text = init.read_text("latin-1")
    for key, value in {"SOUND": "NO", "WINDOWED": "YES", "FPS_CAP": "1000",
                       "G_FPS_CAP": "20"}.items():
        text = re.sub(rf"\[{key}:[^\]]*\]", f"[{key}:{value}]", text)
    init.write_text(text, "latin-1")
    return copy


class Game:
    """One run of the copy, driven through DFHack's own remote console."""

    def __init__(self, copy, hack, home=None):
        self.root = copy
        self.env = {**os.environ, **({"USERPROFILE": str(home)} if home else {}),
                    "DFHACK_PORT": PORT,
                    "DFHACK_DISABLE_CONSOLE": "1"}
        self.remote = hack / "dfhack-run.exe"
        self.process = subprocess.Popen(
            [copy / "Dwarf Fortress.exe"], cwd=copy, env=self.env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        # Killed, not quit: a crash is the harder case for the log.
        self.process.kill()
        self.process.wait()

    def do(self, *words):
        return subprocess.run([self.remote, "playtest", *map(str, words)],
                              env=self.env, capture_output=True, text=True,
                              errors="replace", timeout=60).stdout

    def state(self):
        found = re.search(r"STATE (\S*) (-?\d+)", self.do("state"))
        return (found[1], int(found[2])) if found else ("", -1)

    def wait(self, what, ready, seconds):
        until = time.time() + seconds
        while time.time() < until:
            if self.process.poll() is not None:
                raise SystemExit(f"The game closed while {what}")
            if ready(*self.state()):
                return
            time.sleep(1.5)
        raise SystemExit(f"Gave up {what} after {seconds} s; "
                         f"see {self.root / 'stderr.log'}")

    def load(self, save):
        self.wait("starting", lambda screen, _t: screen == "title", 90)
        self.do("load", save, (self.root / "save").as_posix() + "/")
        self.wait(f"loading {save}",
                  lambda screen, _t: screen == "dwarfmode", 90)

    def play(self, days):
        target = self.state()[1] + int(days * DAY)
        self.do("play", int(days * DAY))
        self.wait(f"playing {days} days", lambda _s, tick: tick >= target,
                  60 + 90 * days)

    def kill(self):
        return int(re.search(r"KILLED (\d+)", self.do("kill"))[1])

    def save(self):
        before = {p.name for p in (self.root / "save").iterdir()}
        self.do("save")
        for _ in range(40):
            time.sleep(1)
            new = [p.name for p in (self.root / "save").iterdir()
                   if p.name not in before and not p.name.endswith("_tmp")]
            if new:
                time.sleep(2)
                return new[0]
        raise SystemExit("The game did not save")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--save", help="folder under the game's save/")
    parser.add_argument("--days", type=float, default=8,
                        help="after the reload; 7 is a full round of lives")
    parser.add_argument("--installed", action="store_true",
                        help="copy the scripts in, as a player would")
    parser.add_argument("--steam", type=Path, default=STEAM)
    parser.add_argument("--work", type=Path,
                        default=Path(tempfile.gettempdir()) / "bard-playtest")
    args = parser.parse_args(argv)
    game, hack = args.steam / "Dwarf Fortress", args.steam / "DFHack" / "hack"
    save = args.save or newest_save(game / "save")
    print(f"Playing a copy of '{save}' in {args.work}", flush=True)
    copy = build(args.work, game, save, args.installed)
    home, logs = None, args.work / "logs"
    if args.installed:
        home = args.work / "Dórin"
        shutil.rmtree(home, ignore_errors=True)
        home.mkdir()
        logs = home / "Fortress-Bard" / "logs"

    with Game(copy, hack, home) as run:
        run.load("playtest")
        run.play(1.1)
        saved = run.save()
        undone = run.kill()
        run.play(1.1)
    print(f"Saved, played on, killed the game. Loading '{saved}'...", flush=True)
    with Game(copy, hack, home) as run:
        run.load(saved)
        kept = run.kill()
        run.play(args.days)

    print(f"The log is in {logs}")
    timeline = load_timeline(list_log_sources(logs)[0])
    told = timeline[timeline["event_type"] == "unit_death"]
    dead = [payload["unit_id"] for payload in told["payload"]]
    # It may well be the same dwarf both times, so they are counted.
    raw = sum('"unit_id":%d' % undone in line and '"unit_death"' in line
              for log in logs.glob("*.jsonl")
              for line in log.read_text("utf-8").splitlines())
    honest = dead.count(undone) == raw - 1 and kept in dead
    code = verify_playtest.main([verify_playtest.newest_log(str(logs))])
    print("\n  [%s] A death that was never saved is not told"
          % ("PASS" if honest else "FAIL"))
    return code or (0 if honest else 1)


if __name__ == "__main__":
    sys.exit(main())
