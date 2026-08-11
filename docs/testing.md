# Running the tests

[← Back to the README](../README.md)


```bash
pytest
```

From the repo root. `tests/conftest.py` puts the root on `sys.path`, so
nothing needs installing beyond `requirements.txt`.

The suite covers the two places where a bug is invisible rather than loud:

- **`tests/test_split_sessions.py`** — the coverage invariant, *every event
  lands in exactly one session*, across every marker arrangement a real log
  has taken. This is the property a missing-tail bug violates while still
  looking like a working function; stating the contract as conservation
  ("account for everything") rather than as a cutting rule ("split on
  markers") is what makes it checkable at all.
- **`tests/test_curate_names.py`** — how the Bard tells a named unit from
  an anonymous one, using real name strings out of a session log rather
  than invented ones, since the heuristic reads DF's own formatting. Also
  pins *why* the obvious alternative (does the name contain the race name?)
  is wrong: DF's gendered castes don't match the species token, so a Rodent
  Woman Spearman — race `rodent man` — would be misread as a named
  individual, and that's the most common unit in the log.

- **`tests/test_lua_blocks.py`** — every Lua block keyword has its `end`.
  There is no Lua interpreter on this machine, so nothing parses
  `fortress-logger.lua` until DFHack loads it, and a syntax error there is
  not a degraded feature: it is **zero capture for the whole session**. This
  does not parse Lua and cannot replace running it; it catches the one error
  class a 2,400-line hand-edited file actually suffers, a missing or stray
  `end` after an edit deep inside a nested function.

Both of the first two suites were checked by breaking the code they cover and
confirming they fail: 6 failures without the trailing-history fix, 7 with the
naive name heuristic. A regression test that has never failed hasn't been
tested itself — which is why the Lua check includes a test that it *can*
fail, in both directions.
