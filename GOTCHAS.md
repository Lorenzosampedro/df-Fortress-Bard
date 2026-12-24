# Gotchas

Non-obvious behavior discovered while building this project — things that
would otherwise get silently rediscovered (or missed) later. Newest first.
Check here before writing new DFHack calls or touching the ingestion
pipeline; add an entry here immediately whenever a new one turns up.

- **A `report_id` is not unique per fort, only per playthrough.** Load an older
  save and DF deals the same ids out again to different announcements. Across
  the Dangledmines files 259 ids repeat and all 259 carry different text, so
  `_drop_repeat_events` was dropping 277 real events as repeats. It compares
  the text too now, and `_separate_report_ids` gives each file's reports their
  own numbers, or `report_attribution` credits one save's blows to the
  fighters of another (1,313 of them here). Fixed in phase 36a.

- **`unit_id` is dealt out again after a reload too.** 10758 was a troglodyte
  in one save and a cook in the next, so an id alone does not say a creature
  died twice, or that a "dead" one is alive. Compare the race as well.

- **A fortress entity id does not tell two copies of one world apart.** Embark
  from two copies of a save and both forts can get the same id under the same
  world name. Grouping on world and id alone then merges them, and the reload
  detector marks one of them abandoned. Python goes by the fort's name as well
  (phase 36a). Same name, same id and same world name still cannot be told
  apart; that needs the record in the save that phase 36b proposes.

- **At `SC_WORLD_LOADED` the fort has no name yet.** `fortress_site` is not
  readable until the map is loaded, so a log opened there is named for the
  world. `SC_MAP_LOADED` is the later event (Core.cpp:1569-1571).

- **`dfhack.timeout` in ticks dies with the world.** Every timer but `'frames'`
  is cancelled on unload and cannot be queued while no world is loaded (Lua
  API.rst:3621). A loop started once at script load does not come back; ours
  does only because `onMapLoad.init` runs the script again.

- **A killer can die before its victim.** DF logs a death when it happens, and
  a wound can take days to kill, so the one who dealt it may already be dead: a
  real olm woman died 57 ticks before the mechanic she had killed. Looking for
  a killer's death only *after* its last kill reports it as never seen to die.
  `analysis/losses.py` allows 28 days.

- **A unit id is not one creature for the life of a log.** DF deals ids out
  again after a reload, so on the Dangledmines fort 10758 is first a baby
  troglodyte that dies and then a dwarven cook who arrives as a citizen. A set
  of "ids that were ever citizens" therefore counted the troglodyte among the
  fort's dead (83 instead of 82). Nothing raises. Key on the id *and*
  `race_name`, as `analysis/chronicle.py` does; `citizen_census.unit_ids`
  gives ids alone, so there the death has to rule itself out.

- **Arrivals of a nameless creature must not be added up across groups.** Within one
  group they are different creatures: each has its own id, birth date and tile. Weeks
  later the same kind can come again under new ids, and nothing logged says whether
  those are the first ones back. `analysis/beasts.py` keeps the groups apart. A
  matching birth date proves nothing either way: a litter shares one.

- **FIXED 2026-09-24 — a nested `TabbedContent` can silently revert an
  explicit sub-tab selection, tab and focus together.** Open "State of the
  fort" and select The Cemetery quickly enough and (pre-fix) the app snapped
  back to Overview. Not phase 20's doing: measured at **2 failures in 15
  runs on pre-phase-20 code**, and it is what
  `test_the_arrow_keys_still_reach_the_pane_that_was_opened` has always been
  racing.
  - **The original hypothesis here was wrong** — it blamed the nested
    `Tabs` widget's own lazy default-activation-on-mount. Instrumenting
    every relevant reactive watcher (`TabbedContent._watch_active`,
    `Tabs._on_mount`, `Tabs.watch_active`, `TabbedContent._on_tab_pane_focused`)
    and forcing a repro found the real source: `_focus_pane`'s own
    `#overview-scroll.focus()` call — made while Overview was genuinely on
    screen, entirely correctly — makes the focused widget's `TabPane` post a
    `TabPane.Focused` message (`TabPane._on_descendant_focus`). That message
    is *queued*, not delivered synchronously, so it can still be in flight
    several pump cycles later; when it finally arrives, `TabbedContent`'s
    built-in `_on_tab_pane_focused` unconditionally sets `.active` back to
    the pane it names — even after the app has since switched to Cemetery.
    Waiting for `#state-tabs.active` to read as set is **not** a sufficient
    precondition against this — it reads as set while the activation's
    message is still in flight. Waiting for the default focus to land is
    better and still not fully sufficient (3 failures in 25) for the same
    reason: it doesn't wait for the focus-echo message the earlier focus()
    call itself queued.
  - Phase 20 tripled the rate to 5-in-15 by adding another deferred callback
    during load (`_fill_sessions`), which widened the window.
  - **The fix:** `SettledTabbedContent` in `bard/app.py` overrides
    `_on_tab_pane_focused` for the two nested strips (`#state-tabs`,
    `#chart-tabs`) to drop the message outright, since
    `on_tabbed_content_tab_activated` / `_focus_pane` already own the
    active-tab ↔ focused-widget relationship end to end, with their own
    staleness guard (`_pane_is_showing`) — Textual's auto-sync has nothing
    left to do that isn't already done correctly.
  - **`event.stop()` alone does not disable a built-in handler.** Textual
    dispatches an `_on_*` handler once per class in the MRO that defines
    one (`MessagePump._get_dispatch_methods`), most-derived first — a
    same-named method in a subclass does *not* shadow the base class's
    version the way plain attribute lookup would; both run. Two things are
    needed: `event.prevent_default()` to stop the dispatch loop from also
    calling the base class's version (it checks `message._no_default_action`
    before each further class), *and* `event.stop()` to stop the message
    bubbling past this widget to an ancestor — without `stop()`, the
    message reached the outer `#panes` TabbedContent, whose own handler
    tried to activate "tab-overview" (not one of *its* tab ids) and Textual
    raised. Both failure modes were reproduced with the instrumented harness
    before landing the version that uses both. Confirmed by rerunning the
    instrumented scenario 60/60 clean (vs. the ~1-in-8 to 1-in-15 baseline)
    and the real test 10/10 uninstrumented.

- **Textual's `remove_children()` is DEFERRED, so removing a widget and
  mounting its replacement in the same call leaves both in the tree — and
  `query_one` finds the one on its way out.** Its message pump has already
  stopped, so anything drawn into it posts messages nobody will ever read,
  and the **whole screen stops repainting**. Not an exception, not a wrong
  chart: an app that looks alive and is not. `pilot.pause()` in a test hangs
  for its full 30-second timeout, which is the only reason this surfaced.
  - `_build_charts` had done exactly this since charts existed, and got away
    with it because every rebuild was preceded by `_paint_waiting`, which
    had already swapped each `ChartPanel` for a placeholder one refresh
    earlier. Phase 20's live refresh skips that paint while the reader is
    pinned, which turned a latent bug into a reachable one on a 10-second
    timer.
  - Only the chart with a **picker** wedged, because it is the only one the
    rebuild draws into after mounting (`_apply_picker` → `show_only`). The
    other three zombie panels sat there harmlessly; the fourth took the
    screen down.
  - The fix is a refresh between the two halves — `remove_children()` for
    every pane, then `call_after_refresh(_mount_charts)`. Passing the new
    panel object around instead fixes the *lookup* and leaves the zombie,
    which still hangs the screen. Both were tried; only the first works.

- **A DFHack command's name is its file path relative to a script *root*, so
  where you install this folder changes what the player has to type.** DFHack
  joins the typed command onto each script directory in turn — *"if `teleport`
  is run, these folders are searched in order for `teleport.lua`"*
  ([Core: Custom script paths](https://docs.dfhack.org/en/stable/docs/Core.html)).
  Registering `dfhack_script/` in `script-paths.txt` makes *it* a root, so the
  command is `fortress-logger`. Symlinking or copying it to
  `hack/scripts/df-fortress-logger/` leaves the root at `hack/scripts/`, so
  the same script becomes `df-fortress-logger/fortress-logger`. The repo's own
  `gui/bard` is the proof of the rule: it is only `gui/bard` because
  `gui/bard.lua` sits one level under a root.
  - **The failure is quiet and total.** The name that matters most is the one
    in `dfhack-config/init/onMapLoad.init`. A wrong name there means the
    logger never starts — not degraded capture but **zero** capture for the
    session, announced by a single console line the player has no reason to
    be looking at.
  - **The README's setup Options B and C documented the short names**, which
    would have been wrong for anyone who followed them. It went unnoticed
    because this project's author uses Option A. Fixed in `docs/setup.md`
    on 2026-08-11 with an explicit A-vs-B/C command table. Reasoned from the
    documented search rule and from `gui/bard` demonstrably working —
    **not** tested, since nobody has installed this via B or C.
  - The tempting workaround — copying the `.lua` files loose into
    `hack/scripts/` so the short names work — is worse: a DFHack update can
    overwrite or delete them.

- **`unit.pos.z` is a raw map index, NOT the elevation DF's UI shows.** The
  conversion is `elevation = z + world.map.region_z - 100`, where the 100 is
  DF v50's reported-elevation offset. Both halves are cited in DFHack's own
  source, in the two plugins that report elevations to players:
  ```cpp
  // plugins/prospector.cpp:654-655
  // the '- 100' is because DF v50 and later have a 100 offset in reported elevation
  int global_z = world->map.region_z + z - 100;
  // plugins/aquifer.cpp:178-184
  int elev_off = world->map.region_z - 100;
  out.print("z-level {} (elevation {}) has ...", z, z+elev_off, ...);
  ```
  - **Measured: the offset was -129 on the first real fort.** The Depths
    section reported the busiest level as **142** where the player's own screen
    called it **13**. Every total was correct, nothing raised, and the only
    conclusion available to the reader was *"my fort is missing from this
    table"* — they went looking for elevation 13 among numbers that ran 23 to
    170. A whole-table constant offset is close to invisible: the shape, the
    ranking and the percentages all look right.
  - **`region_z` must therefore be logged**, not derived. Nothing else in a
    JSONL can recover it, so the fix was one field on `fort_terrain` — and a
    log written before it cannot be converted at all, which is why the Depths
    now says outright when its numbers are raw indices rather than elevations.
  - Generalise: **when a value is shown to the player by the game, log
    whatever is needed to render it in the game's own units.** A coordinate
    that is internally correct and externally unrecognisable fails silently,
    and no assertion about the pipeline can catch it — only a player looking
    at their own fort can.
- **`region_map_entry.temperature` is a 0-100 worldgen slider, and the
  field's own df-structures comment says it is in Urists.** The comment
  ("Urists. 10000 Urists=0 Celsius. Urist steps equals Fahrenheit steps") is a
  true statement about what a Urist is — Urists are what DF uses for tile and
  item temperatures — and it is not what this field holds. The decisive line is
  one *above* the block (`df.region.xml:284`): *"bay12: actually an int16 array
  indexed by worldgen_range_type"*, and that enum
  (`df.d_basics.xml:4718`) runs ELEVATION, RAINFALL, VEGETATION,
  **TEMPERATURE**, EVIL, DRAINAGE, VOLCANISM, SAVAGERY. Same scale as its
  neighbours.
  - **Caught by reading one line of output, not by any test.** The first real
    survey returned `temperature: 49` beside rainfall 69, vegetation 69,
    drainage 58, salinity 66. Converted as Urists it rendered
    **"-5528 °C on average"** — printed under a biome DF itself calls
    *Temperate*, in a fort whose dwarves were outdoors gathering plants. A unit
    test would have asserted the same wrong arithmetic; a chart would have
    plotted it.
  - Generalise: **a citation is not a verification.** When a field sits in a
    run of identically-scaled siblings, the sibling scale outranks the
    field's own comment, and the only real check on a unit conversion is
    reading the number it produces.
- **Lua exposes `dfhack.maps.getTileFlags`, NOT `getTileDesignation`** — the
  C++ header has both (`Maps.h:342`) and only the first is bound
  (`LuaApi.cpp`'s `dfhack_maps_funcs` lists `getTileFlags` and no designation
  entry). `getTileDesignation` is the obvious name, it is in the module you
  are reading, and it fails at runtime. `getTileFlags(x,y,z)` returns
  *designation, occupancy* — two values, so taking only the first is correct.
- **`dfhack.units.getStressCutoffs()` returns a 0-BASED table**, because
  `LuaApi.cpp:2407` inserts with `TableInsert(L, i, ...)` counting from 0.
  Combined with the json.lua rule below (numeric keys encode as a JSON array),
  logging it as returned would shift every cutoff by one on the way into
  Python — and a shifted stress scale misfiles every dwarf by one band while
  raising nothing anywhere. Re-index into a dense 1-based array before
  encoding. The general form: **any DFHack call that hands back a table may
  hand back a 0-based one**, and 0-based plus json.lua is silent corruption.
- **`dfhack.units.getStressCategory(unit)` returns the MIDDLE category for a
  unit with no soul** (`Units.cpp:2119-2123` returns `stress_cutoffs.size()/2`
  when `current_soul` is null). So the convenience function cannot distinguish
  "genuinely content" from "has no mind to read", and a census built on it
  reports soulless units as Content. Log raw
  `unit.status.current_soul.personality.stress` with the cutoffs beside it and
  bin in Python, where absence stays absence. Same family as the
  `isCitizen`-at-death gotcha below: **a function that must return something
  will return something.**
- **`Lua::PushPosXY`/`PushPosXYZ` push nil for an invalid coord, not zeros**
  (`LuaTools.cpp:191-219`), and `coord`/`coord2d` default-construct to
  -30000 (`df.dfhack.xml:578-580,606-609`), which is invalid. So
  `getTileBiomeRgn` returning nil is unambiguous — there is no confusing it
  with the world's real (0,0) corner. Worth knowing before writing a sentinel
  check that cannot fire.
- **`region_map_entry.region_id` is an INDEX into
  `$global.world.world_data.regions`, not a findable id.** `world_region`
  declares no key-field (`df.region.xml:328`), so `df.world_region.find()` is
  not the accessor; the vector position is. It carries its own `index` field,
  which is what makes the assumption checkable rather than assumed — verify
  `regions[id].index == id` and fall back to a linear search.
- **`analysis/verify_playtest.py` was silently truncating its own report on
  Windows.** The phase-12 check's PASS detail contains a `→`, cp1252 cannot
  encode it, and `print` raised UnicodeEncodeError partway down the list — so
  **every check after phase 10 never printed**, and the traceback landed
  above the report in the scrollback where it read as unrelated noise. The
  tool whose entire job is "did this actually run" was itself not running,
  and looked fine. Fixed with the same `sys.stdout.reconfigure` call
  `bard/__main__` already had. Generalise: **a reporting tool needs its
  output path hardened before its checks**, because a report that stops
  halfway is indistinguishable from a report that passed.
- **A memorial slab's engraved text separates its lines with `" / "`, never
  a newline — and it is a whole biography, not a label.** Measured across 57
  real erected slabs on the first fort ever swept: **zero newlines**, 1 to 6
  `" / "` separators per stone, up to 379 characters. A real one:
  ```
  In memory of Tulon Kûbukinash / Born 95 / Struck down by the dwarf Zan
  Perplextombs with a bronze pick in the year 100 / Slayer of Geshud
  Relicecru / Lover of The Steel of Saffron
  ```
  Splitting on newlines alone — the obvious guess, and what shipped first —
  renders that as one 379-character line. The shape is stable:
  `In memory of NAME / Born YEAR / <how they died> in the year YEAR /
  <roles and deeds> / <preferences and relationships>`.
  - **It is richer than anything this project can compose**, and that
    changes what belongs beside it. DF already names the cause, the killer,
    the killer's *weapon* and the year, plus artifacts created and family
    ("Creator of Spurncackled", "Loving father"). The cemetery's own ledger
    line was written to state cause and date; against real epitaphs that was
    a worse-worded echo of the line directly above it. It now adds only what
    the stone cannot: the **season** (DF gives the year alone) and the fact
    that the death is in the log at all. Same principle as `payload["text"]`
    for announcements — where the game has already written it well, quote it
    and get out of the way.
  - **Nothing had ever read one.** `art_description_of` reads this exact
    field but only from `onItemCreated` behind `item.flags.artifact`, and
    ordinary memorial slabs are not artifacts, so that path had never once
    fired on a real tombstone. There is no DFHack script that touches slabs
    either. The format above is therefore measured, not documented anywhere.
  - **The `historical_figure.unit_id` bridge works.** 39 of 57 graves joined
    a logged death, all but 4 of them through `unit_id` rather than
    `hist_figure_id` — and **39 of 39 joins cross-check by name**, the
    stone's `topic_name` matching the death's own `name`. So graves for
    dwarves who died long before `hist_figure_id` was ever logged still
    join, which was an open question rather than an expectation.
- **`dfhack.units.isCitizen()` is `False` at `onUnitDeath` — for every unit,
  including the fort's own dwarves.** Measured across the whole Dangledmines
  log: **624 of 624 deaths carry `is_citizen: false`**, among them all 81
  dwarf deaths, while `unit_arrival` records `true` for 79 units in the same
  fort. The function asks whether a unit is a living member of the fort
  (`Units::isOwnGroup` plus sanity and exclusion flags), and by the time
  `manageUnitDeathEvent` fires it no longer is. So `unit_death.is_citizen` is
  a constant, and the README's claim that it "separates a dwarf died from a
  vulture died" was only ever true of `is_animal`, which is a caste-flags
  test and does vary (157 of 624).
  - It shipped a check that could not fail. The phase-12 verifier keyed its
    FAIL arm on "citizens died carrying no `hist_figure_id`" — an arm no data
    can ever reach. Same shape as the art_image residency census and the
    `missing` flag, one file away from the discrimination check written to
    catch exactly this, and about an hour after writing it.
  - **The discriminator that works on a corpse is a personal name.** DF names
    historical figures and leaves wildlife as bare species labels, and the
    real split is clean: 3 of 3 named individuals carried a `hist_figure_id`
    and 6 of 6 anonymous creatures did not. One-directional only — two tame
    rabbits logged as `Bunny (tame)` carried ids as well, so *named implies
    histfig* while *anonymous implies nothing*.
  - Generalise: a flag describing **membership** (citizen, resident, active)
    is a statement about a living unit and may be cleared before a death
    handler sees it, while a flag describing **kind** (`is_animal`, caste
    flags, race) survives. Before joining or filtering deaths on a flag,
    count its values across real deaths — a boolean that is never true is
    indistinguishable from one nobody wrote.
- **A change that alters no payload cannot bump `LOGGER_VERSION`, so nothing
  can tell you which build is running — and a threshold-gated console print
  then makes silence unfalsifiable.** The artifact sweep was instrumented to
  complain only when it exceeded 20 ms. A long session produced no console
  lines, which looked like a pass and was not evidence: the timing had been
  added *after* the last reload, `LOGGER_VERSION` legitimately stayed at 11
  (no payload changed), and so "the sweep is fast" and "the instrumented
  build never executed" were indistinguishable. Same shape as the art_image
  residency census that returned empty every time and got written up as
  proof of absence — **an instrument that can only ever return "nothing"
  agrees with any hypothesis of absence.** The fix is a guaranteed positive
  reading: the first sweep of every session now prints unconditionally, with
  its timing and what it did, so seeing that line is what makes a later
  silence mean something. Generalise it: when a change is invisible to the
  version stamp, give it a liveness signal of its own, or you have built a
  check that cannot fail.
- **DF's rendered art text arrives already punctuated, padded, and glued —
  and no hand-written fixture will ever show you that.** `getName` on an
  art_image element or property returns display-ready text with a trailing
  full stop and trailing spaces, and where DF joined two clauses it left the
  first clause's full stop in front of a lowercase word. Real strings from
  the first session that ever resolved a scene:
  ```
  "The dwarves are laboring.  "
  "Geshud Relicecru is making a plaintive gesture.   and Tulon Lancedorgans
   is striking a menacing pose.  "
  ```
  Composed into a sentence, those produced `"...are laboring.  . It
  commemorates..."` and a full stop mid-clause. Note `rstrip(".")` does
  **not** fix the first one — the last character is a space, so there is no
  period to strip. `curate._tidy_df_text` collapses whitespace runs, drops a
  period that precedes a lowercase word, and strips the ends.
  - Applies to **art element/property text only**. DF's announcement prose
    (`payload["text"]`) is a finished sentence used verbatim, and the same
    treatment would damage it.
  - The wider lesson is the one CLAUDE.md already states and this proved
    again: 330 tests passed on fixtures written by hand, which were clean.
    The game's are not. One render of the real log showed it immediately.
- **Two ART_IMAGE improvements on one item can be different images of the
  same subject.** A real braies carried "Medtob Thinaxes" on improvements 2
  and 4 with *different* `image_subid`s (283 and 284), and a crossbow
  carried "Entrancedblown" twice the same way. So they are genuinely two
  engravings, not a double-read — but rendered they are the same words, and
  printing both reads as a bug. Collapse on the rendered text, the way
  `_improvement_clauses` already does for repeated decorations.
- **The artifact-scene sweep re-emits everything on every sitting, and that
  is correct for the log and wrong for the account.** `artifact_image_seen`
  is cleared on world load — it has to be, since item ids are per-world and
  carrying it across would mark another fort's artifacts as already read —
  so each sitting re-sweeps and re-writes every scene whose chunk it can
  still reach. On the first real run that was 44 scenes across 22 artifacts,
  and the Bard printed the fort's entire back catalogue of engravings: 21
  `✦ The engraving on … was read.` blocks, which would then have reappeared
  at the top of every session forever. Fixed with a whole-fort index
  (`fort_views.build_artifact_scene_reads`), the same shape as
  `build_report_attribution` and `build_unit_names` and for the same reason:
  the question spans sessions and cannot be answered inside one. Key it on
  ticks rather than row identity — `to_dict("records")` builds fresh dicts
  each call, so the same row is not the same object twice.
- **"First reading wins" quietly becomes wrong the moment readings can
  differ in quality — and every check will still pass.** The artifact sweep
  re-reads a scene on every sitting it survives into (one real scene had
  been read **seven** times), so consumers dedup by keeping the first. That
  was harmless while re-reads were identical. Phase 15 made a later reading
  strictly *richer* than an earlier one, and `build_museum` went on printing
  the phase-14 version: the museum said "a death in the year 114" while the
  log already held "the death of Urist Lòrònul \"Toolmirror\", Dwarven
  Child". **Nothing caught it.** All three phase-15 `verify_playtest` checks
  passed, because they grade the log and the log was correct. 403 unit tests
  passed, because they render one payload and the payload was correct. Only
  the composed view was wrong, and only reading it showed that. The rule is
  now richest-first, earliest as tie-break (`ingest._better_reading`).
  Anywhere else that dedups repeated observations needs the same question
  asked: *can two observations of this thing differ in quality?*
- **An art image's `elements` already name the people its history event is
  about — so resolving the event is not worth doing "to get the names".**
  The obvious pitch for phase 15 was that resolving the linked
  `history_event` would let the line name the participants. Measured on the
  real fort, that pitch is wrong: the death on *The Rhythm of Respect*
  renders `['Geshud Relicecru', 'Tulon Lancedorgans']` from `elements`
  alone, with no event resolution at all. Across all ten event-carrying
  scenes the elements already carry the cast — victim and slayer, creator
  and artifact, figure and civ. What the event genuinely adds is narrower:
  **the roles** (an element list is unordered and cannot say who killed
  whom), **the ids** (elements are display strings; the cemetery join needs
  `event_subject_hf` against `topic_hf_id`), and **the site name** for
  `CREATED_SITE`, whose three real scenes read `['the dwarves']` and nothing
  else. Worth recording because the wrong version of this idea is the
  intuitive one and will be re-proposed otherwise.
- **`history_event` has no generic "describe this event" call, and this has
  been checked twice.** It is a polymorphic base class whose subtypes each
  carry their own fields; nothing in the DFHack Lua API renders one as
  prose. Confirmed against the 53.15-r2 reference in August 2026, and
  previously noted in `fortress-logger.lua`. Per-subtype field extraction is
  the only route, which is why phase 15 maps five subtypes onto one shared
  vocabulary rather than waiting for a general answer that does not exist.
- **`history_event_masterpiece_created_itemst` declares almost nothing —
  `maker`, `maker_entity` and `site` live on its PARENT.** The child
  (`df.history_event.xml:1316`) declares only the item fields; the figure
  who made the masterwork is on `history_event_masterpiece_createdst`
  (:1302). DFHack flattens inheritance so `event.maker` works, but anyone
  checking the xml for the child alone will conclude the field is missing.
  Several masterpiece subtypes share that parent the same way.
- **Old `artifact_image` rows carry no `improvement` key at all, so you
  cannot key anything on it and expect full coverage.** Before phase 11 the
  payload was per-item rather than per-scene, and a `-1` image id was
  reported as `lookup_raised` (phase 10) rather than `no_image_id` — so a
  phase-10 unresolved row is `{item_id, image_id: -1, image_subid: -1,
  resolved: false, unresolved_reason: "lookup_raised"}` and nothing more.
  Two of them sit on Dangledmines' item 141193, an artifact whose scenes all
  read fine. The trap is that `payload.get("improvement")` returns `None`,
  which is a perfectly valid dict key, so an index built on it silently gets
  a `None` bucket that can never be matched against the resolved rows which
  later superseded those placeholders. `build_museum` therefore treats
  unresolved rows as evidence of an unread engraving *only when nothing on
  the object ever resolved* — coarser, and true for every vintage. Any new
  consumer of `artifact_image` has to make the same choice, since these rows
  cannot be backfilled: the ids they were missing are in the game, not the
  log.
- **An artifact created in an abandoned branch still appears in the museum,
  and that is correct.** Item 141193 has an `artifact_creation` event that
  `load_timeline` filters out as a discarded playthrough, while the daily
  sweep read the same object's engraving in the kept branch. So the fort has
  the artifact but was never seen making it, and it renders as an acquired
  piece dated by its engraving rather than as one of the fort's own works.
  This is why `build_museum` is a union of two streams rather than a lookup
  keyed on creation: expect artifact counts from the two streams to disagree
  on any fort that has been reloaded, and do not "fix" it.
- **`body_part_status.missing` is set on EVERY part of EVERY corpse — it is
  not "this part was severed".** Measured on the Dangledmines log: 4,692
  `missing` flags across 78 deaths carrying `damaged_parts`, exactly one per
  body part, no exceptions — 89 of 89 on each dwarf, 50 of 50 on each olm
  man, 43 of 43 on each llama. Whatever DF means by it on a dead unit (the
  most likely reading is that the body is no longer a functioning whole), it
  carries no information about how the creature died. Ranked first in
  `curate._INJURY_SEVERITY`, as phase 10 shipped it, it collapsed all 78
  deaths to one clause: a butchered llama and a dwarf hacked apart by an olm
  man both read *"the upper body missing and the lower body missing"*.
  Dropping it takes the same 78 deaths from **1 phrasing to 37**.
  - The other flags on the same vector *are* informative and do vary within
    a species — `bone_loss` runs 0–76 parts on dwarves alone — so the vector
    is worth reading; only this one flag is a constant.
  - **Nothing failed, which is the point.** 278 tests passed, the verifier
    reported PASS, and the field was present, readable and resolving to real
    part names on 25 of 25 deaths. A presence check cannot see that a signal
    is constant. See `analysis/verify_playtest.py`'s discrimination check,
    added for exactly this.
  - Second-order: the injury clause was gated on DF having named **no**
    cause, so it never rendered at all and nobody saw the uniform output.
    Two defects, each hiding the other — the same shape as the `-1` ids
    feeding `df.art_image.find` below.
  - **DF's body plans are symmetric, so "name the worst N parts" spends
    every slot twice.** A blow that shatters one arm almost always shatters
    its twin, and the parts carry identical flags — so the two-injury cap
    produced "the right upper arm shattered and the left upper arm
    shattered" on 9 of 78 deaths, plus the eyes, the lower arms and the
    front legs. Anything ranking body parts needs to merge left/right pairs
    *before* capping, or half the budget goes on saying one thing twice.
    Merge only on parts that differ by nothing but the side word: "fifth
    toe, right front foot" and "fourth toe, left rear foot" are two real
    injuries. Watch the plural — "right and left front foots" is what a
    general `+s` rule gives you, and only real output shows it.
- **Sniffing for a field cannot tell "the code is broken" from "the code
  did not exist yet" — stamp a version instead.** Got this wrong three
  times in a row on the same tool: first grading whole files that predated a
  change, then grading across sittings inside one appended file, then
  gating on key presence. Key-sniffing works right up until a phase adds a
  field that can *legitimately* be absent — `damaged_parts` is nil when
  nothing was damaged — at which point "field missing" silently starts
  meaning two different things. `session_started` now carries
  `logger_version`, bumped whenever a change alters what a payload
  contains, and readers gate on that. One structural answer instead of one
  heuristic per field.
- **One log file is not one session, so "does this log contain X" is the
  wrong question to ask of it.** `start_new_session_log` opens the file in
  APPEND mode keyed to the fort, so a single `.jsonl` accumulates every
  sitting that fort has ever had — and therefore **every version of the
  script that ever wrote to it**. Anything checking whether a change works
  has to scope to the last `session_started` marker; scanning the file
  answers "has this fort ever seen a bug", which is a different question.
  Cost of getting it wrong: the first real playtest of the phase-8 encoding
  fix reported `payload_to_utf8 is not running` — a flat FAIL on code that
  was working perfectly. All 251 offending lines were from sittings before
  the fix; the 54 lines of the current session were clean. Note this is the
  *second* form of the same mistake: `verify_playtest.py` already detected
  whole-file vintage and still got it wrong one level down. When a store is
  append-only and long-lived, ask "which writer produced these bytes",
  never just "what is in the file".
- **`bool(float("nan"))` is `True`, so a missing pandas field reads as
  present.** Any function called both on a raw payload dict (missing key →
  absent/`None`) and on a dataframe row (missing key → `NaN`) needs a
  NaN-aware check, because `if row.get("killer_unit_id"):` is true for a
  killer that was never recorded. It cost `classify_death` 91 of 550 real
  deaths, filed as death-by-wounds on the strength of a killer id that was
  `NaN` — the chart read 529 wound deaths where only 489 rows have a killer.
  Nothing raised and the number stayed plausible. `schema._present()` is the
  named helper; use it rather than remembering at each call site. Watch for
  the string form too: a `NaN` that reaches `str()` becomes the label
  `"nan"`, which will happily appear as a bar on a chart.
- **`unit.counters.death_cause == -1` is DF's NORMAL value, not missing
  data.** DF assigns a cause code only for *special* deaths — drowning,
  collision, cave-in, old age, thirst. **Death from weapon wounds is the
  default and gets no code at all.** 586 of 614 real logged deaths are -1,
  and DFHack's own `deathcause.lua` renders -1 as literally `"died"`,
  treating it as an expected outcome:
  ```lua
  if cause == -1 then return "died" else return DEATH_TYPES[cause]:trim() end
  ```
  Logging -1 as the string `"unknown"` therefore claims ignorance where DF
  said "nothing special happened", and buries the fact that 489 of those
  same deaths know exactly who did the killing. Log `nil` and let the
  analysis layer decide.
  - Two more sources for the same question, neither of which we read at
    first: `incident.death_cause` (`df.incident.xml:138`) is a **second
    copy** on the incident record that was already being fetched for
    `event_year`/`criminal`; and `history_event_hist_figure_diedst`
    (`df.history_event.xml:742`) carries `death_cause`, `slayer_hf` **and a
    `weapon` compound** with the actual item — which is what `deathcause.lua`
    prefers whenever the unit is a historical figure. The catch is coverage:
    history events exist only for histfigs, and the deaths that need
    explaining most are animals (337 olm men in one fort). `unit.body.wounds`
    works on anything with a body.
  - **Butchery leaves almost no trace.** DF creates no death incident for
    it, and there is no slaughter or butchery entry in the whole 357-value
    `announcement_type` enum (checked — only `PET_DEATH` exists). The
    fallback signal is `unit.flags2.slaughter`, whose original name is
    `BUTCHERABLE`, "marked for slaughter" — *marked*, not *butchered*, so an
    animal marked for the butcher and then eaten by a goblin still has it
    set. Treat it as a hint that loses to any evidence of an actual killing.
  - **`death_type` has a `SLAUGHTER` value, near the END of the enum.**
    Missed on the first pass by reading only as far as `COLLISION` — the
    same stop-reading-early mistake already recorded above for
    `announcement_type`. **These enums are long and the interesting values
    are not at the front:** past the executions sit `INFECTION`, `SCARE`,
    `DRAIN_BLOOD`, `SLAUGHTER`, `VEHICLE`, `FALLING_OBJECT`,
    `LEAPT_FROM_HEIGHT`, `DROWN_SELF`. Read to the closing tag. Where DF
    names a cause that a heuristic elsewhere also infers, both must produce
    the same token, or one real-world category splits across two buckets
    depending on whether DF felt like labelling it.
  - **DFHack has canonical prose for every cause**, in
    `gui/unit-info-viewer.lua`'s `DEATH_TYPES` table — verb phrases like
    "was struck down", "didn't survive a collision", "was crushed by
    cavein". Reuse it rather than lowercasing the enum name, which produces
    "died of cavein". Entries it renders as "experienced death by X" are
    placeholders, not phrasing worth copying.
- **`getReadableDescription()` returns an artifact's NAME and nothing
  else — the one case where you most want the rest.** Its helper
  `get_base_desc` (DFHack `library/modules/Items.cpp:751-758`) tries three
  things in order: book title, artifact name, then
  `Items::getDescription(item, 0, true)`. The artifact branch `return`s, so
  the third line is unreachable for any artifact:
  ```cpp
  if (auto artifact = get_artifact(item); artifact && artifact->name.has_name)
      return translateName(...) + ", " + translateName(...) + " (" + type + ")";
  return Items::getDescription(item, 0, true);   // not reached
  ```
  The docs say only "a string generally fit to usefully describe the item
  to the player", which is true and gives no hint of the branch. Six real
  artifacts were logged as `"Dolil Tokthat, The Locks of Scorning (Crown)"`
  — no material, no quality markers, no decorations — and nothing looked
  broken, because a name *is* a description. Log **both**:
  `getReadableDescription()` for the name the player knows it by, and
  `getDescription(item, 0, true)` for the decorated form.
- **The flavour prose ("menaces with spikes of steel") is generated into a
  UI buffer on demand and cannot be read from an event hook.** DF composes
  it into `main_interface.view_sheets` only when the player opens the item
  sheet; before that the field is empty. DFHack's own `markdown.lua` gets
  it by writing `df.global.gps.mouse_x/mouse_y` and firing
  `gui.simulateInput(screen, '_MOUSE_L')` three times to walk the tabs —
  a screen-scraper, with hardcoded offsets its own comment admits may
  "change with DF updates/patches". That is unusable from a hook: the
  synthetic clicks land on whatever the player is actually looking at.
  **The facts behind the prose are plain fields, though**, so capture those
  and compose the sentence in Python: `item_constructed.improvements`
  (`df.item.xml:1462`) — one improvement ≈ one clause (`BANDS` → "encircled
  with bands of X", `SPIKES` → "menaces with spikes of X"). Statues, slabs
  and figurines are easier still: they each carry a plain `description`
  string field (`df.item.xml:1539/1546/1612`) that DF already wrote.
- **Reading a field a DF class doesn't declare RAISES — it does not return
  nil — so `if item.improvements then` is not a guard.** For a
  non-`item_constructed` item that line *is* the crash it was meant to
  prevent. Guard by class instead: `df.item_constructed:is_instance(item)`.
  - The failure mode is worse than a crash, because writes that already
    happened stay written. An error partway through a handler aborts the
    rest silently: `artifact_creation` was written first and landed fine,
    the `artifact_image` write below it never ran, and the log showed a
    plausible artifact with no engraved scene. **6 `artifact_creation`
    events, 0 `artifact_image`.** When one event type is mysteriously
    absent while a related one is present, suspect a raise in the shared
    handler, not a missing hook. Order writes so the cheap, certain ones
    don't mask a failure in what follows — or wrap the risky part in
    `pcall`.
  - The specific wrong field: `itemimprovement_art_imagest` nests its ids
    one level deeper than it looks. `df.item.xml:258-265` declares
    `<compound name='image'>` holding `id` and `subid`, and the base
    `itemimprovement` class declares no `id` at all — so it is
    `imp.image.id` / `imp.image.subid`, never `imp.id`. The stray "not a
    compound" note in the XML refers to DF's own memory layout, not to how
    df-structures exposes it.
- **A fort has two names, and the obvious one is the wrong one.**
  `plotinfo.main.fortress_entity` (`original-name='your_site_civ'`) is the
  **group of dwarves**; `plotinfo.main.fortress_site` (`original-name=
  'your_site'`, `df.plotinfo.xml:1074`) is the **fortress itself** — the
  name given at embark, and the only one the player would recognise. They
  sit on adjacent lines in the same compound, both have a `language_name
  name`, and both render fine through `translateName`, so nothing about the
  wrong one looks wrong. A real fort logged as "The Boat of Grooving" is
  called **Dangledmines** by its player. `fort_name` now comes from the
  site, with the entity's name kept as `group_name`.
  - Consequence worth noting: this renames future log files, which would
    normally re-fragment the fort. It doesn't, because grouping keys on
    `fort_entity_id` — and for the legacy files, because the manifest lists
    the not-yet-existing filename in advance. A manifest entry for a
    missing file is ignored, never an error, which makes naming a future
    file the cheap way to survive a rename.
- **`split_sessions` silently dropped every event that fell BETWEEN one
  session's end marker and the next session's start.** It covered events
  before the first marker ("unmarked early history") and after the last
  ("unmarked later history"), but nothing filled the gaps in the middle —
  and the invariant test passed the whole time, because none of its eleven
  arrangements had that shape. It looks impossible: a fort is not being
  played between sessions. But once a fort's several log files are read as
  one timeline and sorted by game time, the markers from different files
  interleave, and one file's events land inside another file's gap.
  Measured on the real Region4 fort: **1,034 events, 5% of its history**,
  absent from the account with no error and no gap in the narrative to
  notice. Found only because two known-abandoned deaths failed to appear
  in output that should have contained them — the conservation check
  (`sum(len(session)) == len(timeline)`) is the thing worth re-running on
  real data whenever the loaders change, since a fixture that never had
  the shape can't fail.
- **A fort's history is a TREE of saves, and the log flattens it into a
  line.** Every save is a node; playing forward makes a branch; loading an
  older save abandons everything played after it. The log is append-only,
  so a reloaded fort contains two versions of the same period and the
  account narrates both. Measured on the real Region4 logs: **five
  reloads**, two of them rewinding more than a month of fort history, and
  **146 events** that a later reload threw away. Among them, Aban
  Gusilolon "Coppergear", Clothier died in a branch that no longer exists
  — the Bard was mourning a dwarf who is alive.
  - **The signal is game time running backwards, and it lives only in file
    order.** Within one continuous play DF's tick only increases, so a
    `session_started` at a tick below the highest already logged can only
    mean a reload. `_read_envelopes` sorts everything by game time, which
    interleaves the branches into one plausible-looking history and
    destroys the evidence — so `_tag_branches` has to run *before* the
    sort. Sorting was added for a good reason (de-duplication needs "first
    in game time"); it just also erased the only thing distinguishing a
    replay from real history.
  - **It flips the de-duplication rule, so both rules have to coexist.**
    For a replayed branch the LAST version is the real one (it's the branch
    you kept playing). For DFHack's re-reported deaths the FIRST is
    (the unit was already dead). A real troglodyte died at tick 289381 in
    an abandoned branch and 344335 in the surviving one, and de-duplicating
    on `unit_id` alone kept the abandoned time — shortening that unit's
    lifetime by 46 in-game days in exactly the column `lifelines` fits.
    The seen-sets are therefore keyed by `(branch, id)`, and branches are
    resolved *before* de-duplication.
  - **Detection is per file, and conservative on purpose.** Within a file
    append order is process order; across files it is recoverable only from
    filesystem timestamps, which is the silent inference this project
    refuses to make. Only `session_started` triggers a rewind, because a
    false positive deletes real history from the account while a false
    negative just leaves things as they were.
  - **Quitting without saving is NOT detectable from the log alone** — a
    trailing abandoned branch looks identical to a normal ending. Now
    handled by `world_saved` events, with two API traps worth knowing:
    - **`SC_BEGIN_UNLOAD` exists in C++ but is not exposed to Lua.**
      `CoreDefs.h:24-33` defines nine codes; `library/lua/dfhack.lua:83-92`
      publishes only `0,1,2,3,4,5,7,8`, deliberately skipping `6`. So there
      is no "about to unload" hook — the last chance to observe a save is
      `SC_WORLD_UNLOADED`, which works only because DF writes the save
      *before* unloading.
    - **`dfhack.getSavePath()` returns nil once no save is loaded**, which
      is exactly the moment the final save needs checking. The path has to
      be cached while the world is up. It is still re-read every poll
      rather than cached permanently, because a save-as writes a different
      folder entirely and leaves the old one's mtime untouched — a changed
      *path* is itself the save signal there.
    - A directory's own mtime doesn't necessarily change when a file inside
      it is rewritten in place, so the check takes the newest mtime across
      the folder AND its immediate entries.
- **`fortress_entity` is NOT a top-level `plotinfo` field — it lives in
  `plotinfo.main` — and reading it wrong killed the whole logger.**
  `df.plotinfo.xml:1073` declares it inside `<compound name='main'>`
  (opened at `:898`), at 12-space indent, while genuine top-level fields
  like `civ_id`/`group_id` sit at 8. `df.global.plotinfo.fortress_entity`
  therefore raises `Cannot read field plotinfost.fortress_entity: not
  found`. Citing a df-structures **line number** is not enough — the
  nesting has to be read too, because the field name is identical either
  way. Two lessons beyond the typo:
  - **A crash in metadata took down capture.** The error propagated
    `fort_identity` → `start_new_session_log` → the script body, so
    `fortress-logger` refused to start and logged *nothing* for ~a day of
    play. Identity is metadata *about* a log; the log is the part that
    can't be regenerated. Every structure lookup in `fort_identity` now
    goes through a `pcall` helper so a moved field costs a label, not the
    data.
  - **It failed silently at the level that mattered.** The console error
    only appears if you run `fortress-logger` by hand and look. The
    detectable signal was in the data: all 38 `session_started` payloads
    across all seven logs were empty, and no `session_<fort>_<id>.jsonl`
    file had ever been created. When a capture-side feature lands, check
    that a log with the new field actually exists before believing it
    works — `pytest` cannot reach the Lua half.
  - Backstop: `plotinfo.group_id` (`df.plotinfo.xml:895`, original-name
    `yoursitecivid`) *is* top-level and holds the id of that same entity
    ("entity pointed to by group_id"), so the fort still regroups even if
    the nested pointer is unreadable.
- **The same unit can be reported dead more than once, and it silently
  corrupts survival analysis.** `manageUnitDeathEvent`
  (`EventManager.cpp:756`) only fires when a unit leaves the `livingUnits`
  set DFHack keeps **per process**. At load it walks every unit, and a
  corpse still on the map counts as *active*, so it gets re-added as living
  and fires a second death when it is finally removed. Quitting and
  reloading is enough — no save-scumming needed, though replaying a
  reloaded save produces it too. Measured: **7 units in one fort's single
  log file**, 11 more once its other logs were included, gaps of 179k–738k
  ticks (0.4–1.8 in-game years) between the two reports. A shorter-played
  fort (region2) had none, which is why it went unnoticed. This matters
  because `duration` (arrival → death) is what `lifelines` fits, and a death
  re-reported a year late stretches that unit's lifetime by exactly that
  much. `analysis/ingest.py::_drop_repeat_deaths` keeps each unit's FIRST
  death — the unit was already dead for every later report — and does it on
  the envelopes so the narrative and the analysis get the same history.
- **`json.encode` writes fractional numbers using the machine's LOCALE
  decimal separator, producing invalid JSON.** On a Spanish-locale Windows
  box, `37.815` came out as `37,815`, and Python's `json.loads` rejects the
  whole file. Caught in `probe-report-units.lua`'s bench output; the
  session logs are unaffected **only because every value they currently
  write is an integer or a string**, which is luck rather than design. Any
  future payload field holding a real number (a duration in seconds, a
  ratio, a coordinate mid-tile) would silently corrupt the JSONL on
  affected machines, and the log can't be regenerated. Keep Lua-side values
  integral and do the division in Python.
- **Combat reports include military SPARRING, and nothing in the report
  itself says so.** `COMBAT_STRIKE_DETAILS` is emitted for training bouts
  exactly as it is for a siege — a probe run over 1,045 combat reports in
  a fort with no siege found **100% of them were sparring**. The only
  distinguishing fact is which per-unit log the report was filed under:
  `unit.reports.log[Combat]` vs `[Sparring]` vs `[Hunting]`
  (`df.unit.xml:2162-2167`). DFHack's own `manageUnitAttackEvent` skips
  Sparring for this reason (`EventManager.cpp:1090`). Until the logger
  records the category, `bard/curate.py` cannot tell a battle from weapon
  drill, and battle summaries mix the two.
- **An `index-enum` array is indexed by the enum's raw value, with no
  offset — and negative enum items are not slots.** `unit.reports.log` is
  a `static-array` with `index-enum='unit_report_type'`, an enum whose
  first item is `NONE = -1`. It's tempting to assume DFHack shifts the
  indices so `NONE` occupies slot 0. It does not:
  `lookup_container_field` handles numbers "directly" and
  `check_container_index` rejects `idx < 0`
  (`library/LuaTypes.cpp:879-923`). Because an explicit `value='-1'` makes
  the *next* enum item 0, `Combat` is index 0 — so
  `log[df.unit_report_type.Combat]` is correct, but an off-by-one "fix"
  would silently read `Sparring` (training bouts) and quietly attribute
  sparring matches as combat. Always index these with the enum constant,
  never a hand-counted integer. (DFHack's own C++ does the same:
  `Gui.cpp:1939`.)
- **One combat "blow" is several report lines, and only the first has a
  subject.** DF splits a strike across consecutive reports: the blow, then
  its follow-through (`The force bends the right upper leg...`) and the
  wounds it opened (`An artery has been opened by the attack!`). In a real
  log that's **~32% of all combat reports** (1,586 of 5,013 in region4, a
  ratio that held steady as the session grew) — so counting report lines
  over-counts blows by half again, and any line taken in
  isolation may have no actor in it at all. DF marks these with
  `report.flags.continuation` (`df.announcement.xml:32`, "When split into
  multiple lines, set on all but the first"), and DFHack's own
  `manageUnitAttackEvent` skips exactly on that flag
  (`EventManager.cpp:1146`). **`fortress-logger.lua` does not log the flag
  yet**, so `bard/curate.py` re-derives it from text shape plus contiguous
  `report_id` — worth replacing with the flag when it's captured, since
  it's an approximation of something the game already knows.
- **Time-correlating two event streams breaks silently when one gets
  dense.** Combat curation paired a strike with a death by asking of each
  strike "did a death follow within 100 ticks?". Fine on a small log. In a
  real siege the median gap between deaths is ~92 ticks — *shorter than
  the window* — so every strike matched and 3,300 of 3,834 were quoted
  verbatim. Nothing errored; the curation just quietly stopped curating.
  Correlate from the scarcer stream to the denser one (per death, find the
  last preceding blow — at most one candidate each) and cap the result,
  rather than the other way round.
- **`eventful.onUnitAttack` does NOT pass the report id to Lua.** The C++
  `UnitAttackData` struct has a `report_id` field and fills it in, but
  `ev_mng_unitAttack` forwards only `(attacker, defender, wound)`
  (`plugins/eventful.cpp:211`, `DEFINE_LUA_EVENT_NH_3` at :106). So
  `onUnitAttack` is the only way to get real attacker/defender **unit
  ids** for a strike — `df.report` has no unit pointer (see below) — but
  there is **no way to join it back to that strike's text** except by
  tick. Also note it only fires for strikes resolvable to exactly two
  units (`EventManager.cpp:1175`), so it sees fewer events than `onReport`
  does, not more.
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
  unsolved at the Lua layer, see `IMPLEMENTED.md` phase 4/5.
- **`coord` fields default to `-30000`** (`x`/`y`/`z` on `df.report.pos`,
  `df.dfhack.xml` line 606-609) as DF's "unset/invalid" sentinel — a
  report with no real location logs this rather than `nil`. Don't treat
  `-30000` as a real map coordinate downstream.
- **DFHack's embedded Lua has no `os.execute`/`io.popen`** — confirmed
  live via the in-game `:lua` console (`print(os.execute)` and
  `print(io.popen)` both returned `nil`), not just an absence of
  precedent in the source. This rules out having a Lua script shell out
  to run the Python analysis pipeline directly. Design consequence (see
  `IMPLEMENTED.md` Phase 5): a DFHack-side trigger can only *record* that the
  player wants something (as a normal logged event), never run Python
  itself — the Python side has to be run separately, by the player, on
  its own schedule.
- **`require()` is for `hack/lua/` library modules; sibling *scripts*
  need `reqscript()` instead** — confirmed via `docs/dev/Lua API.rst`
  "Importing scripts" (~line 7553) and a real example
  (`DFHack/scripts/remove-stress.lua`). A script meant to be imported by
  another script (like `fortress_logger_common.lua`) needs a literal
  `--@module = true` line (no leading whitespace) and must guard any
  side-effecting code behind `if not dfhack_flags.module then ... end` —
  otherwise the importing script's own invocation re-triggers those side
  effects. Also: DFHack scripts that show a GUI (`showYesNoPrompt`, etc.)
  live in a `gui/` subfolder and are invoked as `gui/name` — matches
  every real precedent found in `DFHack/scripts`.
- **A `reqscript()` handle held at file scope can go stale, and the module
  state you share through it is what breaks.** `reqscript` does *not*
  return a stable singleton. Read the implementation:
  `library/lua/dfhack.lua:1036` — `dfhack.script_environment` caches
  environments in `internal.scripts` keyed on `dfhack.findScript(name)`,
  the *resolved path*, and re-runs the script whenever
  `scripts[path]:needs_update()` is true. `Script:needs_update()`
  (`dfhack.lua:960`) is `(not self.env) or self.mtime ~=
  dfhack.filesystem.mtime(self.path)` — a **plain mtime comparison**. So
  editing a module file mid-session makes the next `reqscript` build a
  **brand-new environment table**, while any handle captured earlier still
  points at the old one. The docs say the same thing as a warning: "Avoid
  caching the table returned by `reqscript()` beyond storing it in a local
  variable... this may lead to unintended behavior if the location of the
  script changes (e.g., **if a save is loaded or unloaded**, or if a script
  path is added in some other way)."

  Why this project is exposed rather than merely theoretically at risk:
  `fortress-logger.lua:18` captures `local common =
  reqscript('fortress_logger_common')` at file scope, in a script that
  deliberately runs across world load/unload; and `common.current_log_path`
  is **mutable state shared between two scripts** — `fortress-logger.lua`
  writes it, `gui/bard.lua` reads it. If the two ever resolve different env
  tables, the Bard writes its event to a stale path or to none, and it
  fails *silently*: there is no error, just an event that lands somewhere
  nobody reads. Nothing has been observed in play, so this is a hazard,
  not a diagnosis — but it is the reason the Lua split has to reduce the
  number of cross-module mutable channels rather than multiply them. A
  module that only exposes *functions* is safe under a reload; one that
  exposes *state* is the one to be careful with.
- **The phase-4 `announcement_type` scan was incomplete — 121 of 357 real
  categories, not the whole enum.** The original research pass grepped a
  fixed line window in `df.g_src.basics.xml` that happened to stop partway
  through the enum, with no indication at the time that it was cut short
  (no error, just... fewer results than actually exist). This wasn't
  caught by design review, only by playing the game and noticing a real
  mayor election never got logged — `FORT_POSITION_SUCCESSION` and
  `ELECTION_RESULTS` (both `alert_type='NOBLE'`) were sitting past line
  400, along with ~230 other categories never reviewed at all (marriages,
  more tantrum-spectrum states, crime/rumor events, military promotions,
  and more). When grepping a large enum/struct definition, confirm the
  match count against the enum's actual size (or grep for the closing
  `</enum-type>` tag) rather than trusting an arbitrary line-range dump
  looks complete just because it stopped producing output.
  *(Phase 7 removed the whitelist entirely rather than continuing to patch
  categories into it — the incompleteness was never going to be fixable by
  scanning harder. The grep lesson still stands.)*
- **A community script that "looks like" precedent may never have
  actually run.** `Tachytaenius/df-hacking-modding/megabeast-source-ritual.lua`
  appeared to demonstrate the exact `art_image_chunk`/`art_image`
  traversal needed for `artifact_image` — but its relevant code path sits
  behind a top-level `qerror("TODO: Properly load art image")` that fires
  immediately on every invocation, meaning the traversal logic below it
  was never actually exercised by its own author. It got one real detail
  wrong as a result (see next entry). When citing a real script as
  precedent, check whether its relevant lines are actually reachable at
  runtime, not just present in the file — a script existing on GitHub is
  not the same as a script having ever successfully run.
- **`art_image_chunk.images[i]` is a one-field wrapper, not the image
  itself.** Its type is `art_image_chunk_memberst`
  (`df.art_image.xml`), which has exactly one field: `.art_image` (a
  pointer to the real `art_image`). The unverified script above treated
  `chunk.images[i]` as if it directly had `art_image`'s fields
  (`.subid`, `.elements`, etc.) — wrong per the struct definition.
  Correct access: `chunk.images[i].art_image`.
- **DF text is CP437, not UTF-8 — and `errors='replace'` silently destroys
  every accented name.** Real session data holds names like
  `Nish Likott\x93sed`, where `0x93` is CP437's `ô`. The JSON structure is
  valid; only the string values carry high bytes. This bit us twice.
  First in phase 3, where `open(file, encoding='utf-8')` raised
  `UnicodeDecodeError` and refused to read a whole file over one byte —
  "fixed" with `errors='replace'`, on the reasoning that nothing analytical
  depends on `name`. That was wrong: `name` is displayed, and the Bard
  showed `D�shmab K�t�kgusil` for what is really `Dôshmab Kätükgusil`.
  Worse, the loss happens at *decode*, so nothing downstream can recover
  it — U+FFFD is not reversible.
  Fixed properly on both sides. Write: `fortress_logger_common.lua`'s
  `payload_to_utf8` converts every payload string via **`dfhack.df2utf`**
  (`library/LuaApi.cpp:1368,1393` — the name is `df2utf`, NOT `df2utf8`)
  so new logs are plain UTF-8. Read: `ingest._decode_log_line` tries UTF-8
  and falls back to CP437, which recovers the names already sitting in old
  logs — 788 units on one fort, all previously mangled. CP437 maps all 256
  byte values so the fallback cannot fail. The one unresolvable case is
  CP437 bytes that happen to form a valid UTF-8 sequence; nothing in the
  bytes distinguishes them, but DF's accented characters are single high
  bytes that fail UTF-8 cleanly.
  General lesson: `errors='replace'` is a way to keep *reading* a file, not
  a way to keep its *contents*. Reach for it only where the bytes genuinely
  don't matter, and check whether the field is ever displayed before
  deciding that.
- **Empty Lua tables serialize as `[]`, not `{}`.** `write_event('session_started', {})`
  produces `"payload": []` in the JSONL, because Lua cannot distinguish an
  empty list from an empty map and the JSON encoder guesses "list". Python
  code that assumes `payload` is always a dict will silently get a list for
  exactly those events. `ingest.load_timeline` normalizes non-dict payloads
  to `{}`; anything else reading payloads directly needs the same guard.
- **Arrival flags don't identify migrants — they're all false for wildlife
  and livestock too.** `is_visitor`/`is_merchant`/`is_diplomat` are false
  for a wandering vulture and for a tame camel just as they are for a real
  migrant, so the obvious "not a visitor, not a merchant → migrant"
  classification files cave crocodiles as new citizens. Confirmed in real
  logged data. `civ_id == -1` separates wild creatures cleanly, but tame
  animals share the fort's own `civ_id`, so it isn't enough on its own.
  The real discriminators are `dfhack.units.isCitizen(unit)` and
  `dfhack.units.isAnimal(unit)` (`Lua API.rst` lines 1505 and 1656) — both
  now logged on `unit_arrival`/`unit_death`. `isAnimal` is the one that
  separates dwarves from livestock; it tests the caste flags
  CAN_LEARN/CAN_SPEAK/PET (`Units.cpp:560`).
- **Migrant waves do not share a tick.** The first-cut plan was to group
  arrivals by an exact `(year, tick)` match. Real data shows a single wave
  trickling in roughly 100 ticks apart across ~550 ticks, so exact grouping
  reports six waves of one dwarf. The Bard chains arrivals into a wave
  while each is within one in-game day (1200 ticks) of the previous one.
- **A deaths table alone cannot answer "how long do dwarves live".**
  Fitting survival curves to `dfs["deaths"]` measures how long the *dead*
  lived, which is a much grimmer and quite different question. Units still
  alive when the log ends are censored observations, not missing data, and
  Kaplan-Meier needs them present. `ingest.build_survival_table()` builds
  the real population at risk: everyone whose arrival was logged, matched
  to a death if one exists and censored at the last observed tick if not.
  On real data this is the difference between 1 usable row and 28.
- **Windows consoles can't print the curated log.** stdout defaults to
  cp1252, which has no mapping for the U+FFFD that `ingest.py` substitutes
  for DF's non-UTF-8 name bytes (see the entry above), so `python -m bard
  --text` died with `UnicodeEncodeError` partway through. Fixed by
  `sys.stdout.reconfigure(encoding='utf-8', errors='replace')` in
  `bard/__main__.py`. Only affects text output — the TUI handles its own
  encoding.
- **`pip install -r requirements.txt` can fail on a system-wide Python.**
  Installing jupyter writes into `C:\PythonNNN\etc\jupyter\...`, which
  needs admin rights; the whole install then rolls back, including the
  packages that would have succeeded. `pip install --user -r
  requirements.txt` works without elevation.
- **`dialogs.showInputPrompt` is single-line, and there's no multi-line
  variant of it.** `InputBox:init` builds one `widgets.EditField` with
  `frame = {l=0, r=0, h=1}` (`library/lua/gui/dialogs.lua:258-269`), so
  `gui/bard-note` captures a headline, not a paragraph. `gui.widgets.TextArea`
  (`library/lua/gui/widgets/text_area.lua`) does multi-line but is a widget,
  not a one-call dialog — it needs a custom screen class. Note that
  `gui.script.showInputPrompt` is a *different*, coroutine-based function
  with a different signature; don't mix the two up.
- **Player-typed text can't break the JSONL one-line invariant.** DFHack's
  JSON encoder escapes `"`, `\`, `/`, null and all control characters
  `\001-\031` (`library/lua/json/internal.lua:1371-1379`), so quotes,
  backslashes and even a stray newline become escapes rather than a broken
  line. Verified end to end with braces, tabs, emoji and 300-char input.
- **`split_sessions` silently dropped everything after the last marker.**
  It had a rescue path for events logged *before* the first
  `session_started` ("unmarked early history") but none for events logged
  *after* the final `session_ended` — and play does continue past one, since
  the logger stays hooked when a world unload fires without a matching
  reload. In a real 367-event log this discarded **318 events (87%)**,
  including 37 deaths and 257 combat reports, which made the Bard's
  account look nearly empty and `--text` print "nothing to sing of". Fixed
  with a trailing "unmarked later history" entry mirroring the leading
  one. Invariant to preserve: every event lands in exactly one entry.
- **Backfilling a dataframe column does NOT reach the narrative path.**
  `load_sessions` returns per-type dataframes (so a `race_name` column fix
  works there), but `load_timeline` deliberately keeps `payload` as a dict
  — see its docstring — and `bard/curate.py` reads those raw payload
  fields. A fix applied only to the dataframes left liner notes saying
  "creature #637" while the charts rendered fine. `_backfill_payload_names`
  handles the dict side, for `race` *and* `killer_race`.
- **DF creature plurals can't be guessed.** The raws say "rodent men" and
  "ibexes"; `+s` gives "rodent mans". `dump-creature-raws` captures
  `name_plural`, reachable via `load_creature_names(path,
  form="name_plural")`. `bard/curate._pluralize` is a fallback for logs
  with no dump, and gets `-man` → `-men` right because that's the most
  common shape in a casualty list.
- **A plural from another world's dump names another creature.** A dump is
  used for every log beside it, and hand-written raws keep their ids between
  worlds closely enough that this looks harmless. Generated creatures do
  not: id 1047 is a *scorching fiend* in Dangledmines and a *green brute* in
  region2, and the Bard said "8 green brutes" of a fort that never met one.
  The backfill now takes a plural only when the dump's singular matches the
  `race_name` the log carries.
- **A named unit is identified by punctuation, not by its race name.**
  DF writes named units as `Åleamena "Vigorsprings", Rodent Woman
  Spearman` — personal name, optional quoted nickname, species after a
  comma; anonymous ones are a bare `Ibex (tame)`. The tempting test ("does
  `name` contain `race_name`?") fails on gendered castes: a *Rodent Woman*
  Spearman has race *rodent man*, so the substring never matches. Group
  casualties by `race`, not by the name string, for the same reason.
- **A `race` id is meaningless without the world that produced it.**
  `race` is an index into `df.global.world.raws.creatures.all`, a vector
  built from whatever raws that world loaded — so id 637 is a different
  creature under a different mod set, and no static table can be shipped
  with the repo. An id in an old log is genuinely unresolvable from the
  log alone. `fortress-logger.lua` resolves names inline at log time now
  (`race_name`), but logs written before that landed need
  `dump-creature-raws` run against the same world to produce
  `logs/raw/creature_raws_<world>.json`, which `ingest.load_creature_names()`
  reads back. Backfill only fills gaps — a name logged at the time always
  wins over one resolved from a dump taken later, since the raws could
  have changed in between.
- **An event type missing from a log entirely used to crash `load_sessions()`.**
  A session with deaths but no logged arrivals is ordinary (logging
  started mid-fort), but the resulting empty dataframe has no `year`/`tick`
  columns at all, so `_add_absolute_tick` raised `KeyError('year')` and
  took the whole load down. Empty frames now short-circuit and just
  declare the derived column. Worth remembering for any new derived view:
  `pd.DataFrame()` has no columns, not empty columns.
- **A `plotext` chart can never overflow, so there is nothing to scroll.**
  `PlotextPlot.render()` calls `plotsize(self.size.width, ...)` and
  plotext's `_set_size` just stores the number — it applies no minimum of
  its own. A chart in a narrow pane therefore silently squeezes to fit
  instead of running off the edge, so "let me scroll sideways to read the
  bars" is not a thing you can enable by itself. `bard/app.py`'s
  `chart_width()` claims a floor per chart (wider when there are more
  bars) via `styles.min_width`; only then does horizontal scrolling have
  any content to move.
- **`VerticalScroll` is `overflow-x: hidden`, not just "vertical by
  default".** Setting a child wider than the container does nothing inside
  one — the overflow is clipped and unreachable. `ScrollableContainer`
  (`overflow: auto auto`) is the one that scrolls both ways.
- **`plotext` drops a title that doesn't fit; it does not wrap or
  truncate.** A long title just renders as a blank line, which reads as a
  glitch rather than as "too narrow". This is why chart notes are rendered
  as a Textual caption widget under the plot instead of being appended to
  `plt.title()`.
- **Textual widgets default to `width: 100%` of their container, not to
  "whatever space is left".** In `bard/app.py` the `TabbedContent` sat
  beside a 38-column `ListView` inside a `Horizontal` and took 100% of the
  *Horizontal's* width, so its right-hand 38 columns rendered off the edge
  of the screen at every terminal size, quietly clipping every chart.
  Siblings that should share a row need an explicit `width: 1fr`.
- **DF keeps only the last 10,000 reports, then discards the oldest.** An
  in-game census of `df.global.world.status.reports` on a live fort
  returned *exactly* 10,000 entries — a round number that is the cap, not
  a coincidence. So the report vector is a rolling window, not the fort's
  history: the JSONL is the only durable record, and anything the logger
  did not capture as it happened cannot be recovered afterwards. Two
  consequences. There is no backfill — a category added to the logger
  starts producing data from that moment, never retroactively. And a
  census taken this way undercounts anything old; it answers "what is DF
  holding right now", not "what has this fort ever emitted".
- **`onReport` fires for reports DF never displays, and DFHack does no
  filtering of its own.** `manageReportEvent` (DFHack
  `library/modules/EventManager.cpp`) walks every new entry in
  `world.status.reports` and calls every handler, consulting no
  announcement settings. DF keeps recorded and displayed reports in two
  *separate* vectors — `announcement_handlerst` (df.announcement.xml:179-181)
  has `reports` (original-name `global`) alongside `announcements`
  (original-name `display`) — and it is the global one EventManager reads.
  The `d_init.announcements.flags` bitfield is presentational
  (`PAUSE`/`RECENTER`/`A_DISPLAY`/`D_DISPLAY`/`DO_MEGA`/`ALERT`), so those
  settings should not gate capture. **Still unverified:** whether DF
  appends to `status.reports` at all for a category with its flags off.
  Every category checked on a real install was `D_DISPLAY=true`, so there
  was nothing disabled to test against — this only matters for someone who
  has customised their announcement settings.
  Two of the flags are NOT presentational: `UNIT_COMBAT_REPORT` and
  `UNIT_COMBAT_REPORT_ALL_ACTIVE` govern whether a report is filed into the
  unit's own `unit.reports.log[...]` — which is exactly what
  `report_attribution` reads. Those can affect attribution coverage
  independently of whether the report itself is logged.
- **A filter deleted in one layer can survive in the next, and the fix
  then looks like it did nothing.** Phase 7 removed the Lua's 33-of-357
  announcement whitelist, but `schema.EVENT_PARSERS` was a *second*
  whitelist: its comment said "anything missing from this dict is silently
  dropped by ingest.py's `_build_event_dataframes`". Fixing only the Lua
  would have put ghosts into the JSONL and then dropped them on the way
  into pandas — same missing ghosts, one layer further along, and the
  obvious conclusion would have been that the Lua fix didn't work.
  `schema.parser_for()` now falls back to `_flatten` so nothing is dropped
  for lack of an entry. When removing a filter, follow the data all the way
  to where it is consumed and check for others; a pipeline of registries
  tends to grow one whitelist per stage. `bard/curate.py`'s `FORMATTERS` is
  the third and is *deliberately* still a whitelist — narration is a
  curation choice — which is why `NOISE_EVENTS`/`COMBAT_DETAIL_EVENTS` list
  the rejected categories explicitly rather than letting them fall through
  unlisted.
- **An artifact's `ART_IMAGE` improvement holds `-1` for its image ids at
  `onItemCreated`, and real ids a little later.** The item exists, the
  improvement exists, and `imp.image.id`/`imp.image.subid` are both DF's
  `-1` sentinel at the moment the creation event fires. Measured directly:
  bracelet 141193 logged `image_id: -1` from the hook, and
  `probe-artifact-image` reading the *same* `improvement[0]` afterwards got
  `image.id=3, image.subid=173`. So the engraved scene is not capturable at
  creation time at all — not a traversal bug, a lifecycle one. Anything that
  wants the scene has to re-read the item later (the once-per-in-game-day
  snapshot loop is the obvious place) or sweep `world.artifacts.all` as a
  census. A handful of artifacts still read `-1` long afterwards, so a
  sentinel is a legitimate answer and not only a timing artifact.
- **`df.art_image.find(id, subid)` does not work; the ids are a chunk id
  and a member index, not two arguments.** Phase 10 replaced the
  hand-rolled `df.art_image_chunk.find(id).images[subid].art_image`
  traversal with a single two-argument `find`, on the reasoning that one
  call whose correctness is df-structures' problem beats three assumptions
  of ours. It raised on **every one of ~40 valid id pairs** across a
  133-artifact fort — not one success. The giveaway is in the data: across
  all those artifacts `image.id` only ever took the values 0, 1, 2, 3 while
  `subid` ran up to 499. That is one chunk per few hundred images, which is
  exactly what the fields' own `original-name` attributes say
  (`art_image_chunk_id`, `art_image_chunk_member`). **A field named `id`
  next to a field named `subid` is not necessarily a composite key into one
  finder** — check `original-name` before assuming a generated accessor
  exists to take both. Delegating to df-structures is usually right; it was
  wrong here, and the pre-existing hand-rolled traversal was correct.
  **Measured head-to-head on one fort:** `df.art_image.find(id, subid)`
  resolved **0 of 54**; `df.art_image_chunk.find(id).images[subid]
  .art_image` resolved **39 of 54**.
- **`art_image_chunk` residency is transient, and a single sample will tell
  you a tidy lie.** `df.art_image_chunk.find(id)` returning nil is the
  normal state, not an error. The evidence took three tries to read right,
  and the wrong readings are worth keeping because each was plausible:
  - **Sample 1 (39 of 54 resolved).** Failures fell *entirely* on chunks 0
    and 1 while every chunk 2 and 3 lookup succeeded — a clean story about
    old chunks living on disk and recent ones being resident. Written up as
    a finding. It was one moment mistaken for a rule.
  - **Sample 2 (0 of 54), minutes later, byte-identical lookup code.** Now
    chunks 2 and 3 failed too.
  - **The control: a save predating all probing also gives 0 of 54.** So
    nothing the probe did caused this.

  What separates sample 1 is *what had just happened in the game*: it
  followed `strangemood --force` completing and DF announcing new artifacts
  — i.e. DF had just had to touch those images. So residency tracks **when
  DF last needed the chunk**, not how old it is.

  **Confirmed by direct intervention.** Probe immediately before a forced
  mood: `chunks resident now: NONE`, 0 of 54 images resolved. Probe
  immediately after: `chunks resident now: 0, 3`, and *exactly* the 16
  images living in chunks 0 and 3 resolved while every other chunk still
  reported not-found. Running a mood loads chunks; nothing else did.

  Consequences: record `chunk_not_loaded` as a legitimate outcome, not a
  fault; never design a "read it later" path without proving the chunk is
  there at that later moment; prefer **retrying until a chunk happens to be
  resident** over guessing a delay, since DF reloads chunks on its own
  whenever it does artifact work; and measure residency by calling
  `df.art_image_chunk.find()` across a range of ids rather than by reading a
  container (`world.art_image_chunks` exists but `#` raises on it, and
  `world.world_data.art_image_chunks` does not resolve at all).
- **Suspect your own instrument, but confirm before you convict it.** Two
  wrong turns in one investigation, in opposite directions. First,
  `df.global.world.art_image_chunks` was read as a residency census and came
  back empty every time — which *looked* like confirmation that chunks were
  freed. It could not have been: `find()` had already resolved 39 images on
  that same fort. The field is not the container `find()` uses; `#` even
  raises on it. **A measurement that can only ever return "nothing" agrees
  with any hypothesis of absence, so it confirms none of them** — check an
  instrument can produce a *positive* reading before trusting a negative.
  Second, and opposite: a malformed `element:getName(buf, image, true,
  false)` call in the probe (passing an `art_image*` where a boolean
  belongs — only *properties* take the image) was blamed for the 39 → 0
  drop, on the reasoning that undefined behaviour in a vmethod beats
  spontaneous change in DF. Reasonable, and wrong: the pre-probe save
  settled it. Self-suspicion is the right reflex and still needs a control
  before it becomes a conclusion. The argument-order bug was real; it just
  wasn't guilty of this.
- **A probe that doesn't mirror the real call can invent its own failure.**
  Round 2 of `probe-artifact-image` reported `getName raised` on every
  scene, which looked like a third bug behind the other two. It wasn't: the
  probe passed the art image as `getName`'s second argument for *elements*,
  where only *properties* take it — elements take
  `(str, definite, full_desc, do_markup)`. The logger had it right the whole
  time. A diagnostic that re-spells the call it is diagnosing tests the
  spelling, not the code; copy the real helper in verbatim.
- **Editing the Lua does nothing until the script runs again, and the
  symptom is a verifier that looks broken rather than a build that looks
  stale.** DFHack keeps the executed chunk's closures registered; the file
  on disk is irrelevant until something re-executes it. Registering the
  folder via `script-paths.txt` makes changes available *without copying*,
  which is easy to misread as making them *live*. The observed failure was
  a real one: an artifact was created after the phase-10 edits, and
  `verify_playtest` still reported `this log predates phase 10` — correctly,
  because the running build was pre-phase-10 and the artifact was captured
  by it. A full DF restart is not needed; re-running `fortress-logger` from
  the console is enough, and the script is written to survive it — named-key
  handler assignments replace rather than stack, the snapshot generation
  counter retires the previous timer loop, and `report_log_seen` is cleared
  then re-baselined (first sight of a unit records log lengths and emits
  nothing) so a reload doesn't replay fights that already happened. The
  `dfhack.isWorldLoaded()` block at the bottom is what makes a mid-session
  reload write a fresh `session_started`, which is also what re-stamps
  `logger_version` — without it the verifier would keep grading the old
  vintage forever. **What no reload can do is backfill:** `artifact_image`
  and `artifact_creation` fire off `ITEM_CREATED`, so an artifact created
  under the old build is unrecoverable. Reload *before* going to make the
  thing happen, not after.

- **`DataFrame.to_dict("records")` costs the whole frame, however few rows
  you wanted.** pandas boxes every cell of every row through
  `maybe_box_native`; there is no lazy path and no early exit. On a real
  88,000-event fort that is ~0.5s a call, and every census in `ingest.py`
  used to call it and *then* filter to one event type — `build_depths`
  converted all 88,284 rows to reach 35 `level_activity` events. A log is
  overwhelmingly combat chatter (78% on the first big fort), so the rows any
  one builder wants are a rounding error. Filter the frame first
  (`_records_of`) and the same work costs ~500x less. Nothing about this is
  visible in a profile you don't take: every test passed, every number was
  right, and opening the app took thirteen seconds.
- **`load_timeline` mutates the payload dicts it hands you, and the per-type
  frames alias the same objects.** `_backfill_payload_names` fills race names
  in place — it has to, because `load_timeline` deliberately keeps `payload`
  as a dict column so `curate.py` can read raw fields. Separately,
  `schema._flatten` builds each per-type row by copying that payload's top
  level. So anything that parses once and builds both views (`load_fort`)
  has an ordering dependency: build the per-type frames **first**, or they
  get pre-backfilled payloads. It converges today only because both backfills
  read the same creature table and are idempotent. A non-idempotent payload
  mutation would make the analysis frames depend on which view was built
  first, and nothing would raise. `tests/test_load_fort.py` pins both orders.

**Silence is not survival.** Nothing in the log records a unit *leaving*, so
"no death logged" means "alive" only for units that came to stay. Merchants,
wild animals that wander off and, least obviously, **ghosts** all have arrivals
and no death: a ghost's rising fires the same arrival hook as a migrant, with a
name like "Ghostly Miner". On Dangledmines that made 28 of 106 "dwarves"
immortal. `build_survival_table` marks who counts in `resident`.

**plotext shares out rows fractionally, so horizontal bars drift off their
labels.** N bars in a pane that is not a multiple of N rows overlap, and a bar
can land on its neighbour's label: "cat" (43) was drawn as long as "dwarf"
(82). Nothing raises. `bar_rows` in `bard/app.py` draws them as text instead.

## Textual: messages still arrive after the screen is gone

On quit, `App._shutdown` sets `is_running` to False and removes the widgets,
but messages already queued are still handled. A `ListView.Highlighted` from
the last repaint then reached `_show_session`, whose pane no longer existed,
and `NoMatches` came out of an event handler: about one quit in four when the
app closed right as a load finished. Check `self.is_running` in a handler that
paints. Do not catch `NoMatches` for it, or a pane that is really missing goes
quiet too.


## The Codex's `paint()` sees the inside of anything below its frame

`paint()` is orthographic: every ray starts on a plane at z = 70 and runs
toward -z. A ray whose start is already inside a solid hits it at distance
zero, so a floor that runs under the whole scene fills the bottom of the view
with the floor's own surface, seen from inside. The gate's first frame showed
half a screen of it. Keep the bottom of the view just above any floor (the
gate sets `tall`, the height `paint` centres on, so the view opens 1.5 units
above the ground), or give the solid nothing below the frame. The march also
gives up below y = -1, which is why the gate is built 30 units up.

A second lesson from the same scene: in characters a pale figure reads only
against a dark ground. The keepers were invisible against rock textured with
`%#@` until each stood in a dark niche and the rock used the sparse `GRIT`.


## DF ships its creature generator as readable Lua

The nouns a forgotten beast, titan or demon can be made of are not in the raws
or in df-structures. They are in the game install, under
`data/vanilla/vanilla_procedural/scripts/generators/creatures/rcp.lua`, with
the body template each is built on (`body_base`, `pcg_layering_base`). That is
where to look when a new DF version describes a beast `bard/bodies.py` cannot
place; `tests/fixtures/creature_names.json` is the copy of the names it is
tested against.

## A `function` inside a block of the Codex page is still global

`codex.html` is one classic (non-module) script. A function *declaration*
inside `{ ... }` is hoisted to the whole script under the legacy web rules,
so the threshold's own `function loop` replaced the Map's `loop`: the last
line, `requestAnimationFrame(loop)`, started the threshold's instead, which
returns at once once you are inside. The Map then never drew, and nothing
reached the console. Give block-local helpers names no other part of the
page uses, or write them as `const name = () => ...`.
`tests/test_codex.py::test_no_two_parts_of_the_page_declare_the_same_function`
fails on any repeat.

## A death can be logged years after it happened

`unit_death` fires when DFHack notices, which for a missing dwarf can be years
on. Dangledmines logged two in 114 whose `death_year` said 112 and 113. The
event's own year is when it was *found*. Compare `death_year` before telling a
death as this season's, count none whose year is before the log's first
(`_tag_earlier_deaths` in `analysis/ingest.py` marks them), and allow the first weeks of spring, where a winter
death reported on time also carries the year before (`analysis/seasons.py`).

## DF does not capitalise accented initials

Names come as "îton Uzolmeb" beside "Kol Ax". `str.capitalize` on the
whole name would flatten the surname; raise the first letter only, at display
time, because joins between events compare the name as logged
(`bard/notes.py`, `_spelled`).

## `onMapLoad.init` runs after your own load handler, in the same update

DFHack calls the Lua `onStateChange` handlers first and the init files right
after (`library/Core.cpp`, `onStateChange` then `handleLoadAndUnloadScripts`).
A script that is both in `onMapLoad.init` and listening for `SC_MAP_LOADED`
starts twice per load. `fortress-logger.lua` waits one frame in the handler
and gives way if the script has been run again meanwhile.

## What DFHack keeps in a save is written when the game saves

`dfhack.persistent.saveSiteData` changes memory only. It reaches the disk in
the same update a manual save, autosave or quit-save is asked for
(`library/Core.cpp:1536`). So quitting without saving loses it, which is what
the logger relies on to know what was never saved.

## DFHack's `lua53.dll` can be used from Python

`hack/lua53.dll` is built as C++, so its functions have mangled names
(`?luaL_newstate@@YAPEAUlua_State@@XZ`) and a plain `ctypes` lookup finds
nothing. With the mangled names it works: see `tests/luahost.py`.

## Game time only runs forward within one sitting

Loading another save always reloads the map, so dates inside one file can be
compared, and dates across files cannot, unless `parent_session` links them.

## The game can be driven from outside, and lists saves that are not its own

`dfhack-run` sends commands to a running game (`DFHACK_PORT` picks which), and
the title screen can be clicked by script. But even a portable copy of DF lists
the saves in `%APPDATA%/Bay 12 Games` too, whatever `APPDATA` is set to.
`savegame_header[i].full_path` tells them apart: `tools/playtest.lua` drops
the others from the list before it clicks. A copy also needs
`steam_appid.txt`, or it may start the installed game instead.

## A name out of the world's history carries an old job

`getReadableName(historical_figure)` ends in the profession the history last
noted, "Peasant" for a working stonecutter. Drop what follows the last comma.

- **`schema._present(0)` is False.** It answers "is there something here", for
  names and flags. For a number where 0 is a reading, such as a personality value
  or love, test `is None`: a third of DF's value changes start at exactly 0.

- **The Engraving's `Sheet` clips text at column 0 without a word.** An axis label
  wider than its margin loses its first digits: "1,500,000" was drawn as
  "500,000". Size the margin from the labels.

- **A test gate that times out passes everything.** The `Stop` hook ran the suite
  in one go under a 180 s limit; the suite grew past it, and the hook let every turn
  end with a note nobody read. It now runs five pytests at once from a queue. If
  "exceeded 180s; not blocking" ever shows again, nothing is being checked.
- **Under the hook, tests run beside four others, so a test may not race a clock.**
  Hold the thing being observed on an event, as `held_reader` does in
  `tests/test_app_loading.py`; a 0.6 s sleep lost that race.
- **A stuck worker thread outlives the test that gave up on it.** `settle()` raises,
  then `asyncio.run` waits for the thread, so the failure is never reported and the
  hook runs out of time, which blocks nothing. The hook now has pytest end any test
  past 100 s (`faulthandler_exit_on_timeout`, pytest 9).
- **The first load in a process imports `lifelines`, about 5 s of CPU.** Inside a timed
  wait it took up to 63 s on a full machine. `tests/test_app_loading.py` imports it first.
- **The game's own wealth figures are guesses until the broker can appraise.** They
  appear when pointing at the fort's name. At appraisal 1 every line read "2000 ?";
  at 20, all nine equalled `plotinfo.tasks.wealth`. Seen in the running game.
- **A fort's residents are not all its citizens.** Livestock belongs to it, so the
  commonest race among `resident` rows was "llama" in a fort the logger joined late.
  Ask `is_citizen` on arrivals.
- **To read a DF tooltip from Lua, set the pointer and draw in the same call**:
  `gps.mouse_*`, then `vs:logic()`, `vs:render(0)`, then `dfhack.screen.readTile`.
  A pointer set and left is put back before the next frame. Tried in a copy only.

## Inside the game, paths are UTF-8, but `os.getenv` is not

For a player called Dórin, `os.getenv('USERPROFILE')` gives the one byte `F3`
(Windows' old encoding), and `dfhack.filesystem.*`, `io.open` and `os.rename` all
want UTF-8: the first **raise** (`No mapping for the Unicode character`), the
others fail. `dfhack.filesystem.listdir` answers in UTF-8, so the logger finds the
real spelling in the folder above (`as_on_disk`). Tried in 53.17-r1, 2026-12-23.
`tools/playtest.py --installed` plays with such a name.

## Measuring text on a canvas changes that canvas

`fit()` set `ctx.font = '100px …'` on the very sheet it was sizing, then returned
early when the size had not changed. The flames are redrawn in whatever font the
sheet was left in, so widening the window alone drew them 100 px tall. **Measure
on a canvas of its own.** Only a resize that keeps the height shows it.

## WebGL on Windows: a shader that links can still fail at the first draw

Found in phase 44's prototype. `vec3(0, -sign(d.y), 0)` is legal GLSL ES 3.00,
but Chrome turns GLSL into Direct3D's HLSL, where a constructor mixing whole
numbers and floats came out as `error X3067: ambiguous function call`. Linking
reported success; the context was lost seconds later, on whichever draw needed
a recompile, and the canvas went white. **Write every constant in a float
constructor as a float** (`0.`, not `0`). To read the real error, take the HLSL
from `WEBGL_debug_shaders` and give it to `d3dcompiler_47.dll` through `ctypes`.

## Reading every tile of a map stops the game

`getBlock` over a whole 192 x 192 x 186 embark, reading `tiletype` and
`designation` per tile, took 25 s in one call, with the game frozen (53.17-r1,
measured on a copy of `region4`). Anything that scans the map has to be spread
out. 77% of those tiles were `hidden`: leave them out of anything a player reads.

## `dfhack.getTickCount()` moves in steps of about 16 ms on Windows

A 4 ms budget measured with it was spent four times over: the map scan took
15.6 ms a frame. `os.clock()` is fine enough (4.0 ms a frame after the change).
Use `getTickCount` for a sweep of 50 ms, never for a slice of one frame.

## A zone is a building, and covers everything in it

`world.buildings.all` lists zones as `Civzone`. Drawn like the rest they paint
over the beds, doors and floor inside them: 3,900 tiles on Dangledmines, and
nothing looks wrong until it is compared. `bard/rock.py` leaves them out.

## `tile-material.lua` can create map blocks

`GetLayerMat` calls `ensureTileBlock` (`hack/lua/tile-material.lua:76`), which
makes a block where the game had none. The logger only reads, so
`fortress_logger_ground.lua` looks the layer up itself.

## A new fort can be founded by script, and there is a saved one

`gui.simulateInput` with `gps.mouse_*` set clicks through the title screen and the
embark (done 2026-12-22, 53.17-r1). The embark square follows the *real* mouse, not
the simulated one, so the place chosen is not exact. That fort, Shimmerworks, is
kept in `Documents/Fortress-Bard-QA` with its log and what is true of it.
`tools/playtest.py --save` takes a full path, so it plays that save as it is.

DFHack can crash in its own `Console::init` as the game starts (seen once, on the
second launch of a playtest). No script has loaded by then. Run it again before
suspecting the logger; the stack is in the copy's `crashlogs/`.
