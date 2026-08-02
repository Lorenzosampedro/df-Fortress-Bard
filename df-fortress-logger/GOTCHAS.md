# Gotchas

Non-obvious behavior discovered while building this project — things that
would otherwise get silently rediscovered (or missed) later. Newest first.
Check here before writing new DFHack calls or touching the ingestion
pipeline; add an entry here immediately whenever a new one turns up.

- **`dfhack.onStateChange` listeners don't fire retroactively.** If a
  fort is already loaded when `fortress-logger` is (re)run manually from
  the DFHack console, `SC_WORLD_LOADED` already happened before the
  handler was attached and won't fire again — `log_file` stays `nil`
  forever unless the script also checks `dfhack.isWorldLoaded()` at load
  time and starts a session log immediately if true. Bit us in phase 2:
  the script loaded cleanly but silently logged nothing until this fix.
- **`dfhack.world.ReadCurrentTick()` resets every year** — it's ticks
  since the start of the current game year, not an absolute counter.
  Computing a duration (e.g. arrival→death for survival analysis) across
  a year boundary requires combining it with `year`
  (`absolute_tick = year * 403200 + tick`; fortress mode is a fixed
  403,200 ticks/year).
- **`json.encode()` defaults to pretty-printed, multi-line output**
  (`library/lua/json.lua` sets `pretty = true` by default) — must pass
  `{pretty = false}` explicitly or JSONL output breaks (one JSON value
  spanning multiple lines instead of one line per event).
- **DFHack's own docs pages are incomplete/stale**, and large doc pages
  (`docs/dev/Lua API.rst` is ~7800 lines) get truncated or summarized
  inaccurately by `WebFetch`. `onUnitNewActive` isn't documented on the
  eventful plugin's docs page at all, despite being a real, working
  event — only found by reading `plugins/eventful.cpp` source directly
  and cross-checking real usage in the `DFHack/scripts` repo. When
  researching DFHack API facts: curl raw source files into the
  scratchpad and grep/read them directly rather than relying on
  `WebFetch` summaries of the docs site.
- **`gh` in this environment needs `GITHUB_TOKEN` unset first** — an
  invalid token in the environment silently overrides a working keyring
  login and every `gh` call 401s until `unset GITHUB_TOKEN` is run first
  in that shell.
- **DFHack's Lua item bindings mix real fields and virtual methods with no
  visual cue for which is which** — `item.flags` is a real field (dot
  access), but `quality`/`creator` are NOT fields on the base `df.item`
  class; they only exist as raw fields on some item *subclasses*
  (`item_weaponst`, etc). The safe, always-available accessors are the
  virtual methods declared on the base `item` class in `df.item.xml`:
  `item:getType()`, `item:getSubtype()`, `item:getMaker()` (returns a
  **historical figure** id, not a unit id — `get_creator_hfid`), and
  `item:getQuality()`. Colon (`:`) call, not dot access. Bit us writing
  `artifact_creation`: an early draft used `item.creator`/`item.quality`
  as plain fields, neither of which exists that way on the base class.
- **`dfhack.items.getSubtypeDef` takes `(item_type, subtype)` ints, not an
  item object** — `Lua API.rst` line ~2134. Passing an `item` directly
  (as in an early `artifact_creation` draft) is a signature mismatch. It
  also returns a raw-definition table, not a plain name/string, so
  resolving a subtype to something readable needs an extra step either
  way — simplest is to just log the raw `item:getSubtype()` int and
  resolve it in Python.
- **`df.report` (behind `onReport`) has no direct pointer to the
  unit/item involved** — only `speaker_id` (conversation speaker) and
  `activity_id`/`activity_event_id`. Unlike `unit_death` or
  `artifact_creation`, report-based events (moods, combat, tantrums,
  nobility, trade — phase 4) can't be enriched with a live unit/item
  lookup at logging time; getting "which dwarf had this mood" means
  either parsing `report.text` (fragile) or correlating against other
  logged events by tick/position downstream in Python. Deliberately left
  unsolved at the Lua layer, see `plan.md` phase 4/5.
- **`coord` fields default to `-30000`** (`x`/`y`/`z` on `df.report.pos`,
  `df.dfhack.xml` line 606-609) as DF's "unset/invalid" sentinel — a
  report with no real location logs this rather than `nil`. Don't treat
  `-30000` as a real map coordinate downstream.
- **DF unit names can contain non-UTF-8 bytes** — real session data has
  names like `` `Sarveen Hamm' Gamil\x8cton "Trusthalls"`` where byte
  `0x8c` isn't valid UTF-8 (likely a leftover CP437-era special character
  from DF's internal string handling). The JSON itself is otherwise valid;
  only the `name` string's bytes are affected. Bit us in phase 3:
  `open(file, encoding='utf-8')` raised `UnicodeDecodeError` and refused
  to read the whole file over one bad byte in one row. Fixed by opening
  with `errors='replace'` in `ingest.py` (swaps just the bad byte for
  U+FFFD) — acceptable since nothing analytical depends on `name` being
  byte-perfect, only on `unit_id`/`race`/`cause`/etc.
