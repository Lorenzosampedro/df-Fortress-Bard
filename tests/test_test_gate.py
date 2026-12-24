"""The Stop hook: it runs every test, and only a pass is a pass.

The gate once timed out on every turn and let everything through, saying so
where nobody looked. Each case here runs the real hook on a tiny suite.
"""

import importlib.util
import io
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "run_tests.py"
GOOD, BAD = "def test_a():\n    pass\n", "def test_b():\n    assert 'left' == 'right'\n"
SLOW = "import time\ndef test_c():\n    time.sleep(60)\n"

# What a load whose reader never returns looks like: the test has already
# failed, and Python is waiting for the thread.
STUCK = """import asyncio, threading
def test_d():
    async def load():
        asyncio.get_running_loop().run_in_executor(None, threading.Event().wait)
        raise AssertionError("the fort never finished loading")
    asyncio.run(load())
"""


@pytest.fixture
def gate(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("run_tests", HOOK)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    monkeypatch.setattr(hook, "state_path", lambda _session: str(tmp_path / "blocks"))
    (tmp_path / "tests").mkdir()

    def run(**files):
        for name, body in files.items():
            (tmp_path / "tests" / f"test_{name}.py").write_text(body, encoding="utf-8")
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"cwd": str(tmp_path)})))
        return hook.main()
    run.hook = hook
    return run


def test_every_test_file_is_in_exactly_one_part(gate):
    parts = gate.hook.parts_of(ROOT)
    dealt = [Path(name) for part in parts for name in part]
    assert sorted(dealt) == sorted((ROOT / "tests").rglob("test_*.py"))
    assert all(parts)
    # The slow ones alone, or one worker is left with several at the end.
    assert [str(ROOT / "tests" / "test_nemesis.py")] in parts


def test_a_real_failure_blocks_and_a_real_pass_does_not(gate, capsys):
    assert gate(one=GOOD, two=BAD) == 2
    assert "'left' == 'right'" in capsys.readouterr().err
    assert gate(two=GOOD) == 0


def test_it_blocks_twice_and_then_steps_aside(gate, monkeypatch, capsys):
    def then(code):
        monkeypatch.setattr(gate.hook, "run_suite", lambda _cwd: [(0, ""), (code, "x")])
        return gate()
    assert [then(1), then(1), then(1)] == [2, 2, 1]
    assert "handing this to the human" in capsys.readouterr().err
    assert [then(0), then(1)] == [0, 2]  # a pass starts the count again


def test_running_out_of_time_never_hides_a_failure(gate, monkeypatch, capsys):
    late, failed, passed = (None, ""), (1, "it broke"), (0, "")
    monkeypatch.setattr(gate.hook, "run_suite", lambda _cwd: [passed, late])
    assert gate() == 1
    assert "exceeded" in capsys.readouterr().err
    monkeypatch.setattr(gate.hook, "run_suite", lambda _cwd: [late, failed])
    assert gate() == 2
    assert "it broke" in capsys.readouterr().err


def test_a_stuck_thread_blocks_rather_than_running_out_the_clock(
        gate, monkeypatch, capsys):
    monkeypatch.setattr(gate.hook, "STUCK_SECONDS", 3)
    monkeypatch.setattr(gate.hook, "TIMEOUT_SECONDS", 40)
    assert gate(stuck=STUCK) == 2
    said = capsys.readouterr().err
    assert "Timeout" in said and "test_stuck.py" in said


def test_a_part_that_never_ends_is_stopped(gate, tmp_path, monkeypatch):
    monkeypatch.setattr(gate.hook, "TIMEOUT_SECONDS", 1)
    (tmp_path / "tests" / "test_slow.py").write_text(SLOW, encoding="utf-8")
    assert gate.hook.run_suite(str(tmp_path)) == [(None, "")]
