"""The fort a stranger sees first: whole, in one piece, and nobody's secrets."""

import gzip
import re

from analysis.ground import newest_ground, scans
from analysis.ingest import list_log_sources, load_timeline
from bard import __main__ as command
from bard.app import DEMO_DIR, find_default_log


def test_it_is_one_fort_with_its_own_rock():
    (fort,) = list_log_sources(DEMO_DIR)
    assert (fort["label"], fort["years"]) == ("Dangledmines", (113, 119))
    assert len(fort["files"]) == len(list(DEMO_DIR.glob("session_*")))
    ground = newest_ground(scans(load_timeline(fort), fort["files"]))
    assert ground["tiles"].shape == (186, 192, 192)
    assert (ground["year"], ground["tick"]) == (119, 16444)


def test_the_command_opens_it_whatever_the_dates_of_its_files(capsys):
    """A clone gives every file the same date, or any."""
    assert find_default_log(DEMO_DIR).parent == DEMO_DIR
    assert command.main(["--demo", "--prompt", "--season", "autumn 113"]) == 0
    assert "Dangledmines" in capsys.readouterr().out


def test_it_says_nothing_about_whose_computer_it_was():
    private = re.compile(rb"[A-Z]:[\\/]|(?i:lenovo|lorenz|sampedro|/home/|@\w+\.\w)|wall_time")
    for path in DEMO_DIR.iterdir():
        data = path.read_bytes()
        if path.suffix == ".gz":
            # The header can carry the original's name and date.
            assert data[3] == 0 and data[4:8] == bytes(4), path.name
            data = gzip.decompress(data)
        found = private.search(data)
        assert not found, (path.name, found)
