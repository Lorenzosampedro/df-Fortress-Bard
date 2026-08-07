"""DF writes names in CP437, and reading them as UTF-8 destroyed them.

The bug was silent and total: `errors="replace"` kept every file readable
while swapping the accented character in each affected dwarf's name for
U+FFFD before anything downstream saw it. `Nish Likottôsed` reached the
Bard as `Nish Likott<?>sed` and there was no way back -- the loss happened
at decode, so no amount of downstream care could recover it.

Two log formats have to work now:
  pre-fix   raw CP437 bytes inside otherwise-valid JSON
  post-fix  UTF-8, because fortress_logger_common.lua converts via
            dfhack.df2utf before writing

Names taken from real session data in logs/raw.
"""

import json

import pytest

from analysis import ingest


REAL_NAMES = [
    (b"Nish Likott\x93sed", "Nish Likottôsed"),
    (b"Litast Ishend\x8cshmab", "Litast Ishendîshmab"),
    (b"Rush\xa0nener", "Rushánener"),
    (b"Vab\x93k Bat\x93k\x86blel Nekik", "Vabôk Batôkåblel Nekik"),
    (b"Solon M\x96thkatzatam", "Solon Mûthkatzatam"),
]


@pytest.mark.parametrize("raw,expected", REAL_NAMES)
def test_cp437_names_survive_decoding(raw, expected):
    line = b'{"tick":1,"year":250,"season":"autumn","event_type":"unit_death",' \
           b'"payload":{"unit_id":1,"name":"' + raw + b'"}}'
    assert json.loads(ingest._decode_log_line(line))["payload"]["name"] == expected


def test_utf8_lines_decode_as_themselves():
    """Logs written after the Lua fix are real UTF-8 and must not be
    re-read as CP437, which would turn ô into Ã´."""
    line = '{"name":"Nish Likottôsed"}'.encode("utf-8")
    assert json.loads(ingest._decode_log_line(line))["name"] == "Nish Likottôsed"


def test_no_replacement_characters_reach_the_reader():
    """U+FFFD is the fingerprint of the old lossy path."""
    line = b'{"payload":{"name":"Avuz K\x8drared\x89m"}}'
    assert "�" not in ingest._decode_log_line(line)


def test_a_fort_loads_with_its_names_intact(tmp_path):
    """End to end, through the real loader rather than the helper alone."""
    log = tmp_path / "session_names.jsonl"
    with open(log, "wb") as handle:
        handle.write(
            b'{"tick":1,"year":250,"season":"spring","event_type":"session_started",'
            b'"payload":{"world_name":"W","fort_name":"N","fort_entity_id":1}}\n'
            b'{"tick":2,"year":250,"season":"spring","event_type":"unit_death",'
            b'"payload":{"unit_id":1,"name":"Litast Ishend\x8cshmab","race":1,'
            b'"race_name":"dwarf","cause":"struck"}}\n'
        )

    frames = ingest.load_sessions(log)
    name = frames["unit_death"].iloc[0]["name"]
    assert name == "Litast Ishendîshmab"
    assert "�" not in name
