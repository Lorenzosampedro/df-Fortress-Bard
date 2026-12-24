# Running the tests

[← Back to the README](../README.md)


```bash
pytest
```

From the repo root. `tests/conftest.py` puts the root on `sys.path`, so
nothing needs installing beyond `pip install .[test]`.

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

- **`tests/test_lua_runs.py`** — the logger, really run: DFHack's own
  `lua53.dll` called from Python (`tests/luahost.py`), against a small fake
  Dwarf Fortress that raises on unknown fields as the real one does. Loads,
  saves, quits and reloads forts and reads the files it leaves. It cannot
  prove the real game holds what the fake says; that is `VERIFY.md`. Skipped
  where DFHack is not installed (`DFHACK_HACK` points elsewhere).
- **`tools/playtest.py`** — not a test in the suite but the real game, played
  by script in a throwaway copy on a copy of a save, then graded. Run it when
  the Lua changes or DFHack updates; six minutes and 1.4 GB of disk.
  `--installed` sets the copy up as `docs/setup.md` tells a player to, with an
  accent in their name.
- **`tests/test_log_folder.py`** — the logger and the Bard work out the same log
  folder, each in its own language.
- **`tests/test_demo.py`** — the bundled fort is one fort, has its rock, and says
  nothing about whose computer it came from.
- **`tests/test_seams.py`** — `ingest.py` and `fort_views.py` do not import each other.
- **`tests/test_readme.py`** — the README quotes what the demo really prints, names
  options that exist, and every link and picture in it and in `docs/` is there.
- **`tests/test_lineage.py`** — which sittings are the fort's history, logs
  that have been compressed, and the playtest checks themselves.

- **`tests/test_lua_blocks.py`** — every Lua block keyword has its `end`.
  `tests/test_lua_runs.py` parses the scripts properly, but only where DFHack
  is installed. Anywhere else this is what stands guard, and a syntax error is
  not a degraded feature: it is **zero capture for the whole session**. This
  does not parse Lua and cannot replace running it; it catches the one error
  class a 2,400-line hand-edited file actually suffers, a missing or stray
  `end` after an edit deep inside a nested function.

- **`tests/test_chart_tabs.py`** — the Data tab, where "wrong" and
  "plausible" look identical. A chart mounted in the wrong sub-tab is still
  a real chart under a believable heading; a survival curve whose colour
  moved because you unticked a *different* race is still a survival curve,
  and it silently invalidates the comparison you just made. `ChartPanel`
  therefore records what it actually drew — `drawn`, a list of series key
  and colour, since plotext keeps no readable record of its own — and the
  checks read that rather than the picture. Two more are layout arithmetic
  that was wrong in a real terminal while every unit test stayed green: a
  caption laid out three rows below its own pane, and the race picker
  clipping the unit count off the end of every line.

Both of the first two suites were checked by breaking the code they cover and
confirming they fail: 6 failures without the trailing-history fix, 7 with the
naive name heuristic. The chart suite was checked the same way, one break at
a time — colour by rank, one race ticked at open, alphabetical order, bars
back to vertical, no extra rows, days from worldgen, charts as a list, a lone
line in a categorical hue, a narrower picker, a taller tab strip — and all
ten went red. A regression test that has never failed hasn't been
tested itself — which is why the Lua check includes a test that it *can*
fail, in both directions.
