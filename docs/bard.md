# The Bard

A standalone `textual` terminal app that reads the logs and tells you what
happened. It never talks to the running game.

[← Back to the README](../README.md)


```bash
python -m bard                    # the fort you logged last
python -m bard --demo             # a finished fort that comes with the Bard
python -m bard D:/my/logs         # a folder of logs, or one log file
python -m bard --notes            # print the liner notes of every season
python -m bard --prompt           # print a prompt for any AI: a song of the latest season
python -m bard --prompt --season "autumn 113"   # ...of that one
python -m bard --prompt --whole-fort            # ...of every season
python -m bard --text             # print every event of the latest sitting
python -m bard --text --unremembered   # include discarded playthroughs
python -m bard --fort             # print the State of the fort view
                                  #   (overview, depths, cemetery, bestiary, museum)
python -m bard --engraving        # write the whole fort as a web page, and open it
python -m bard --engraving --out fort.html   # ...save it there, open nothing
```

A terminal app (built with `textual`) that reads the logs and tells you
what happened. It never talks to the running game — DFHack's Lua can't
launch a process and there's no reverse bridge, so the JSONL file is the
only channel between the two halves of this project. Run it during or
after a session, whenever you like.

Where the logs are looked for is in [Setup](setup.md#where-the-logs-go).

`--demo` goes with every option here, such as `--demo --engraving`. The fort is
Dangledmines, seven years of a real game. Its logs are as they were written. Its
rock was scanned later, from a copy of its last save, so the 3D view shows the
fort some three weeks before the log ends. Families and wealth are missing: the
logger did not record them yet.

## Following a fort while you play

The Bard keeps up on its own. Leave it open on a second monitor: every ten
seconds it checks whether the log has grown, and if it has, it re-reads the
fort and re-renders every view. This is **on by default**; `f` turns it off
and on.

It cannot touch your game. The app only ever opens a log for *reading* —
`tests/test_never_writes.py` enforces that across the whole of `bard/` and
`analysis/`, so it is a property of the build rather than a promise — and a
check over an unchanged fort is a handful of `stat()` calls, about 3 ms on
the 27 MB / 91,820-event fort this was measured against. A fort you have
finished playing costs nothing to keep watching.

A row above the footer says what it is doing:

```
● LIVE  following the latest season · 92,140 events · updated 3s ago
◐ LIVE  reading 118 new events…
⏸ paused · 118 new events · F to resume
⏸ paused · Boatmurdered is now being written · F F to follow it
● LIVE  Boatmurdered is now being written — switching…
■ the fort was put away · 92,140 events
○ IDLE  nothing written since 16 Aug · 96,958 events
○ live off · F to follow
```

`IDLE` means five minutes without a new line. A crash or a hard quit leaves
no end marker, so silence is the only sign that nobody is playing. It is
still following: the next line DF writes turns it back to `LIVE`.

**It pauses the moment you go anywhere.** A refresh rebuilds the screen —
it re-selects the latest season and re-draws every chart — so it is only
allowed while you are *pinned to the live edge*: latest season selected,
no series unticked. Select an older season or untick a race and the
refresh stops, counts what arrives, and waits. `f` resumes, and so does
ticking every series back on. Nothing is lost meanwhile; the count in the
bar is how much is waiting.

**It follows whatever DF is writing.** Start a different fort and the Bard
moves to it — but only if you were pinned when it noticed. If you were
paused, or had picked this fort by hand with `l`, the swap becomes an offer
instead: the bar names the new fort and `f` accepts it. Resuming never
teleports you. It re-reads the fort *you* were reading, and the press after
that is the one that moves you.

**Ten seconds is deliberate, not a limit.** The account is retrospective by
construction: a battle line groups strikes within an in-game day of each
other, so a fight cannot settle until about twelve wall-seconds of quiet.
Polling faster would show a line rewriting itself — "one blow"
becoming "5 blows struck" — which is flicker rather than freshness.

Because DFHack flushes after every event, the last line in the file is
often half-written when the Bard reads it. It is skipped, and picked up
whole on the next pass. The warning that would normally print is suppressed
on live reads only, since writing to stderr through a running terminal app
corrupts the screen; `--text` still warns, because there no next pass is
coming.

Press `l` to switch which fort you're reading. A fort's log is not
necessarily one file: the logger used to name each log after the *save
folder*, which DF changes on every save-as and every autosave, so a single
fort could end up spread across six files — and the app, opening whichever
file was newest, would show a 600-event autosave fragment instead of the
fort's 18,000-event history. Sessions now record their fort identity, so
those files regroup automatically. Logs written before that can't be
attributed and stay listed separately; the picker shows event counts so a
fragment looks like one, and the app says so on startup if the log it
opened appears to be part of a much larger one.

For legacy logs, `logs/raw/fort_groups.json` states the answer by hand —
`{"groups": [{"label": ..., "files": [...]}]}`, paths relative to the log
directory. Nothing infers this: guessing wrong splices two forts into one
timeline, which is worse than leaving them apart. The years
beside a fort's name are read from its log, so they never belong in the
label. A missing or corrupt
manifest is ignored rather than fatal, and files it doesn't mention are
still listed on their own, unless they are signed by the same fort.
Two forts that share one file are listed as two.

## Crests

Each view opens with a small ASCII emblem set to the *left* of its
heading — a scroll for the liner notes, and a fort, a mineshaft, a graveyard
and a gem on a plinth for the first four State of the fort sub-tabs:

```
       /\                                          ═════╤════════
    __/  \__       State of the fort — …           ▓▓░░░│░░░░▓▓▓▓    …
   /▓▓╔══╗▓▓\      ═════════════════════           ▓▓▓▓░└──┬░░░░▓
  /▓▓▓║╬╬║▓▓▓\     Fort-wide, every session…       ░░▓▓▓▓▓▓│▓▓░░▓
 /▓░░░╨──╨░░░▓\                                    ▓≈≈≈≈≈≈≈┴≈≈≈▓▓
```

Beside the heading rather than above it, which is what makes them
affordable: a banner across the page would cost seven rows *plus* the
heading on each of five views, and the sub-tabs would spend a third of the
terminal on the same picture four times. Beside, the whole block is five
rows including the heading. A different drawing per sub-tab is the fastest
signal of which one you're looking at — faster than reading the section
rule.

The drawings are **fixed, and say nothing about your fort**. Every other
number the app prints is earned from a census sweep and dated to it, and a
drawing that varied with the data would be read the same way: a shaft drawn
three levels down would become a claim about depth that nothing measured.
Ornament that is obviously ornament makes no claim and can't go stale. The
Depths section draws the real elevations a few rows below, where the
numbers are.

They live in `bard/crests.py`, and are drawn only from glyphs the app
already prints, so any terminal that renders the mood bars renders these.
Nothing in them is East-Asian wide — one such glyph shifts every row below
it by a column and the drawing falls apart, so `tests/test_crests.py` pins
the widths and the alignment.

**They wrap their own headings**, which is the part that took two attempts.
A heading longer than the pane gets wrapped by Textual, and Textual starts
the continuation at column 0 — where rows 4 and 5 of the drawing are, so a
long fort name printed the second half of itself through the middle of the
scroll. `crests.beside` therefore takes the pane width and wraps to it
itself, putting continuations in the heading's own column, so the block
degrades by getting taller rather than by being overwritten. Below about 72
columns there is no width at which both fit, and the **drawing is dropped**
rather than the heading squeezed into slivers — ornament yields to the part
that carries meaning.

The first fix for this caused the bug it was meant to prevent, which is
worth knowing before touching it: it clamped the wrap width *up* to 48, so a
54-column pane was handed a 67-column block. A measured width is now used
as given, and 48 is only the fallback for `--fort`, whose output goes to a
file or a pipe where nobody is laying it out. `tests/test_crest_layout.py`
runs the real app at six terminal widths and fails on either mistake.

The liner-notes scroll is composed in `app.py` at display time, **not** in
`curate.render`. That function's output is what `c` copies, what `s`
writes, what the bard prompt wraps and what the committed snapshot pins —
a scroll in there would be five rows of box-drawing noise at the top of an
LLM's context. What you copy stays the clean account.

## Opening a big fort

The app appears immediately and fills in as it reads, rather than waiting
until everything is ready. On a real 8-file, 24.8 MB fort (88,284 events)
the window is up in about 0.2s, the **Liner notes** — the tab you land on —
are readable at ~2.7s, and the charts finish at ~4.9s. Before this it was
13 seconds of blank terminal, with no way to tell a slow load from a hang.

Each pane says what it is still waiting for, so the wait is legible:

```
  Dangledmines (years 113-119)

  Reading 8 log files · 24.8 MB
```

then, once the read lands and the seasons list fills in on the left:

```
  ✓ 88,284 events · 23 seasons
  Writing up the latest season…
```

The charts come last on purpose — they cost the most (mostly importing
`lifelines`) and they sit on a tab you haven't opened yet. Switching forts
with `l`, or toggling `u`, reloads the same way, and starting a new load
cancels one still in flight rather than letting the two race to paint.

That event count is the whole log, while the list shows only the seasons
worth reading: seasons holding nothing but start/end markers (a side effect
of reloading the Lua script during development) are hidden, but
their events still count toward the fort-wide **Data** and **State of the
fort** tabs.

**State of the fort** is the third tab, and the first view that describes
what the fortress *is* rather than what happened to it. The logger is
event-driven by design, so it captures change well and current state not at
all; this tab is fed by census sweeps instead — the Lua walks the world once
per in-game day and records what it finds standing.

It holds six sections, each its own **sub-tab**, because they answer
different questions and are dated by different sweeps — one shared "as of"
line would have been right for at most one of them.

**Overview.** The fort in one screen: its name and world, the ground it stands
on (biome, region, surroundings, the map's size), its population against its
own peak and low, its citizens' spirits as DF's seven bands with an average,
and the headline counts from the two collections below.

```
── The Ground ──────────────────────────────────────────────────────
  Surveyed spring 117.

  A temperate freshwater marsh (70%), edged with taiga forest (30%).
  The region is The Bogs of Whispering — Ustuthkiwed in the tongue of the fort.
  Untamed Wilds · savagery 71 · evil 44
  rainfall 78 · drainage 21 · vegetation 66 · 9 °C on average
  The map is 192 × 192 tiles and 138 levels deep.

── The Living ──────────────────────────────────────────────────────
  Census taken winter 118.

  61 citizens, the most this fort has held.
  It has been as few as 17, in 114.

  Ecstatic     4  █████░░░░░░░░░░░░░░░░░
  Happy       10  ████████████░░░░░░░░░░
  Pleased     19  ██████████████████████
  Content     19  ██████████████████████
  Displeased   5  ██████░░░░░░░░░░░░░░░░
  Unhappy      2  ██░░░░░░░░░░░░░░░░░░░░
  Miserable    1  █░░░░░░░░░░░░░░░░░░░░░

  Pleased in the middle — 33 of 60 above Content, 8 below it.
```

The average is a **median category, never a mean of raw stress**: stress runs
from below −100,000 to above +50,000 and the bands are cut at uneven
thresholds, so one broken dwarf drags a mean anywhere he likes while reading
as precision. Every number in the Estate block is the Cemetery's or the
Museum's own, recomputed nowhere — two summaries of one collection that can
disagree is worse than no summary.

**The Depths.** Which levels of the fort see the most activity, and whether
that has moved. The only section built from accumulated sightings rather than
from the newest sweep, because "where does this fort happen" is a question
about elapsed time.

```
── The Depths ──────────────────────────────────────────────────────
  Sightings from year 118.

  3,600 sightings of a citizen on a level, over 60 passes.
  Presence, not work done — a level can hold a quarter of the fort and none of its labour.

   elevation                      share  at work
  ──────────────────────────────────────────────
         13  ██████████████████   64%      39%
         10  █░░░░░░░░░░░░░░░░░    3%      45%
          3  █░░░░░░░░░░░░░░░░░    4%      71%
       -105  ██░░░░░░░░░░░░░░░░    6%      84%
       -106  █░░░░░░░░░░░░░░░░░    5%      90%
   133 quieter levels hold 13% between them.

  Busiest: elevation 13.
  Deepest anyone was seen: elevation -106.
  Open sky was seen at elevation 10 up to 13.
```

Real numbers, from the first playtest. `at work` sits beside the share rather
than folded into it: any single "activity" score would be a weighting nobody
chose, and the two columns disagree in the way worth seeing — elevation 13
holds 64% of the fort's presence at 39% at work (bedrooms and halls), while
−105 and −106 hold 11% between them at 84–90% (the deep workshops).

**Levels are named by DF's own elevation**, not by the raw map index the log
stores — see `level_activity` above for why that distinction cost a bug.
Nothing derives a "surface" any more: elevations carry depth by themselves,
and a derived surface would be chosen by where dwarves happened to walk
outdoors, able to move between sittings and renumber every row. What replaced
it is a fact rather than a datum, the last line above.

**The Cemetery.** Every erected memorial slab, oldest death first, each with
DF's own engraved text and a line saying what the log knows about that
death. The line worth watching is *"81 dwarves have died here; 39 are named
in stone"*. That join is the entire reason `hist_figure_id` is logged on
`unit_death`: a slab records a historical figure, a death records a unit,
and without a shared key a grave and its death can never be the same event.
On the first fort swept it joined **39 of 57 graves**, all 39 cross-checking
by name — mostly through the `historical_figure.unit_id` bridge, since those
dwarves died long before `hist_figure_id` was ever logged.

Under a stone, the closest ties the log knows: "Child of Vabôk Batôkåblel
Nekik, the militia commander." They come from the lives logger 18 writes, so a
fort never played with it shows none. The liner notes tell the same ties.

**The Bestiary.** The creatures of renown, deadliest to the fort first:

```
  ◆ Thomo Atacxubkib Sedme "Hateevils the Murky", Forgotten Beast
    An enormous dimetrodon with external ribs. It has two short tails and it squirms and fidgets. Beware its webs!
    Came in summer 114, 399 years old.
    Killed 18 dwarves, 2 cats and 1 dog.
    12 memorial slabs name its rampage.
    Slain in summer 114 by Asmel Truepaddled the Primitive Cave of Distance, a champion.
    The fallen: Monom Vesselcrypts, Tosid Oraclelancers, …
```

Four ways in: the game announced it, or it is of a race there is never a
crowd of (forgotten beasts, titans, giants, dragons); it has a name and killed
three or more of the fort; only the memorial slabs remember its rampage; or it
has no name but a generated body ("a towering weevil composed of ash"), in
which case the whole kind gets one entry. Boars and nameless goblins never get
in, however many they kill. Named foes with one or two kills are counted in
the last line rather than dropped in silence.

A horror with no name of its own is told by the group it came in: "5 boiling phantoms,
together in summer 9", or "Scorching fiends: 3, then 5, all in autumn 113". Groups are
never added up, because the log cannot say whether a later one is the first come back.

A creature whose death was never logged is not called alive, only *never seen
to die*. Your own `bard-note` lines are quoted on a creature's entry when they
can mean only that one.

**How a statue gets its shape.** There is no model per creature. `bard/bodies.py`
reads the species and the description and picks one of 16 standard bodies, the
same sort of template DF builds its own beasts on, then hangs parts on it:

```
merperson                    merfolk
giant toad                   quadruped
olm man                      humanoid, with a lizard's head
elephant                     quadruped + trunk, tusks
Thomo, forgotten beast       low quadruped + sail, ribs, two short tails, webs
purple demon                 quadruped + long neck, mandibles, purple feathers
forgotten beast, no words    shroud
```

| Bodies | Parts |
|---|---|
| blob, snake, worm, insect, spider, scorpion, crab, dinosaur, humanoid, ape, quadruped (bulky, low), finned, bird, fish, merfolk | horns, antlers, tusks, trunk, ears, beak, mandibles, antennae, proboscis, long neck, extra heads, hood, humps, sail, plates, spines, ribs, shell (round, broad, spiral), wings (skin, feather, insect), tails, tentacles, sting, webs, fumes |

Every creature in the game was run through it: all 967 hand-written ones and
the 235 animals its generator picks from. Several animals share a body, so a
wolf and a bear differ only in colour. A creature that neither its name nor its
description can place stands under a shroud, never in a body picked at random.
To teach it one (from a mod, say), add the word to a line of `_NOUNS`.

**The Museum.** Every artifact the log has seen, oldest first, each with its
material and decorations, its engraved scenes in DF's own words, and a line
saying whether the fort was watched making it. Built from two streams that
cover different populations and neither of which is a superset of the other:
`artifact_creation` fires from `onItemCreated`, so it sees only what was made
while the logger ran — but sees it completely, down to every decoration and
the exact season. The daily `artifact_image` sweep reaches everything else the
fort holds, the pieces that arrived by trade, on a migrant's back, or were
made before the logger existed — but knows only the engraving. A work is
whatever the union of the two knows. On the first fort: **29 works, 6 the
fort was seen to make**, and the oldest engraved in year 102, well before the
embark.

**An engraving read in one sitting can be *understood* in a later one**, and
the two views handle that differently on purpose. The Museum shows the best
reading it has, because it answers "what does the fort hold now". The liner
notes instead gain a new entry in the sitting that resolved it, because they
answer "what did this sitting learn" — and rewriting an old session's notes
would silently change something already read:

```
✦ More was read of the engraving on Irid Rirnöl, The Rhythm of Respect (Otel).
   It commemorates the death of Geshud Zanegutal "Relicecru", Peasant at the
   hands of Tulon Kûbukinash "Lancedorgans", Dwarven Child in the year 100.
```

The depiction is not reprinted — it was told in the session that read it.

**The two sections are joined** (phase 15). When an engraving commemorates a
death, the Museum checks whether that historical figure also has a slab
standing in the Cemetery, and says so under the scene:

```
✦ Irid Rirnöl, The Rhythm of Respect (Otel)
    It bears Geshud Relicecru and Tulon Lancedorgans — Geshud Relicecru is
    making a plaintive gesture and Tulon Lancedorgans is striking a menacing pose.
      It commemorates the death of Geshud Zanegutal "Relicecru" at the hands
      of Tulon Lancedorgans in the year 100.
      a slab in this fort's cemetery names the same figure
    engraved in year 109
```

Joined on `event_subject_hf` against `topic_hf_id` — **never on the names**.
The depicted element reads "Geshud Relicecru" and the slab reads `Geshud
Zanegutal "Relicecru"`: close enough to tempt a string match and different
enough to prove why not.

**The Map.** The fort in three dimensions, in braille, turned with the arrow
keys: where its dwarves and their enemies died, where strange creatures were
met, where the graves stand, and the levels that hold its daily life.

```
Dangledmines lives at elevation 13, dies at -106 and buries its dead at 14.
                        (the map)
1 ─ life   2 x· deaths   3 ◆ beasts   4 ∩ graves   5 ⠿ blows
489 of 664 deaths placed, 423 by the nearest blow. Life seen in 118-119.
arrows turn · + - zoom · [ ] levels · space spin · 0 reset · o engraving
```

`m` on the Chronicle opens the Map on a few seasons only, and the caption says
which.

`x` is a dwarf's death and `·` anyone else's. `[` and `]` step through twelve
levels at a time, starting where the deaths or the living are.

Since logger 18 a death says where it happened. An older one is placed by
evidence: the victim's own last blow, else the last blow within 100 ticks
naming its kind. A death with none of these is **counted and not drawn**, so an
old log leans toward violent ends. Daily life is logged by level only, so it is drawn as whole
floors and never as paths.

One claim the Museum deliberately refuses to make is *"currently held"*. A slab
census gets "still standing" for free, because every sweep re-emits every
standing slab and a deconstructed one simply stops appearing. Artifacts do
not work that way — `artifact_image_seen` suppresses re-emission within a
session, so an artifact stolen, traded away or melted goes on appearing
exactly as before. The header says "have been seen in this fort", and means
it literally.

Press `u` for **unremembered history**. Loading an older save throws away
everything played after it, but the append-only log keeps both versions —
so by default the account tells only the history the fort actually has.
Turn this on and the discarded playthroughs come back, every line prefixed
`✧`, curated separately so a fort that fell can never be blended into the
one that survived. On the real Region4 logs that surfaces ten lines,
including a clothier killed by an olm man in a timeline that no longer
exists.

- **Liner notes** — one page for each season you pick from the sidebar: what
  the season was about, told as one story, then the lives that run through it,
  then the rest in up to three short paragraphs: the beasts, what was made and
  who came, and the troubled and the dead who walk.

  ```
  Oddom Tangathzuglar, planter
    winter 116   slipped into depression
    summer 117   “I've been injured badly. I will not lose hope.”
                 bled to death, killed by the olm man Bumaludiz
                 Worrypresent the Dreamy
    winter 118   came back as a ghost, and possessed Aban Gusilolon
    spring 119   possessed Id Mersethathel
  ```

  A life is told once, in the season that mattered most to it. The notes claim
  the order things happened in and never why. Two dwarves with the same name
  get no life, because DF's announcements do not say which one they mean.

  So that a long fort can be read start to finish, the rest is six sentences at
  most, and what matters least goes first. Drills and mandates are told only by a
  season with nothing else, and animal deaths from ten up. A dwarf's death is
  never what goes. A creature has its whole name once a page, and a dwarf's
  earned title is left to the heading of their life. `d` has everything.

  Press `d` for **every event of the season**, and again to go back. This is
  the full log: combat collapses into a blow count, a roster of who fought
  whom and at most three quoted blows (see "Reading a battle" below), migrant
  waves become one line, anonymous casualties one line per species, and DF's
  own announcements are used word for word.

  `c` copies the page on screen, `p` copies it wrapped in a ready-made "dwarven
  bard" prompt for whatever AI you already use, and `P` (shift) copies a prompt
  for the whole fort, every season's notes in one. `s` saves all three to
  `Fortress-Bard/bard/` in your home folder (`logs/bard/` if your logs are in
  `logs/raw/`), named for the fort and the season
  (`Dangledmines_117-2-summer_liner_notes.txt`). Copies keep one line per fact.
  `--prompt` prints the same prompts. To copy one on Windows use `p` or `P`: piping
  it to `clip` spoils the accents in dwarven names. A prompt explains only what its account holds, such as the
  overseer's own `✎` lines. The Bard never talks to an AI itself.
- **Data** — opens on **the Chronicle** (below), then survival curves per race and cause/victim breakdowns, drawn
  inside the terminal with `plotext`. Always fort-wide across every session
  in the log (survival statistics fitted to a single sitting are too thin
  to mean anything), which the UI labels explicitly. One sub-tab per chart
  — **Chronicle · Nemesis · Moods · Survival · Causes · Victims · Population · Seasons ·
  Artifacts · Wealth** —
  so each gets the whole pane, rather than seven charts sharing one long
  scroll. The tabs are built from the `CHARTS` registry in `bard/charts.py`,
  so a new chart arrives as a new tab with no UI change. Each chart claims
  a minimum size rather than squashing to the pane, so `←`/`→` pan and
  `↑`/`↓` scroll when one is bigger than the terminal. Switching tabs moves
  the keyboard focus with you — arrows pick seasons on the Liner notes tab
  and drive the chart on the Data tab.

  In the Engraving the Data chapter opens on **the Reckoning**: the fort told in
  scenes as you scroll. Every death in the log is one particle, and the same
  particles become each finding in turn: how many died, the crises and the
  worst of them, the head count, how, who, when, the level they died on, the
  creatures of renown, what became of the killers, who lasted, and what the
  fort made. A gold thread runs down into each. Scenes the log cannot carry
  are left out. The charts follow below it. Built in `bard/reckoning.py`.

  Over each chart, in gold, is what it found: "Seven deaths in ten were from
  wounds: 464 of 664." The sentence is a ratio a person would say, then the
  exact count behind it, and it is the same in the Engraving. In the Engraving the
  sentence surfaces out of the glyphs the way the threshold's words do, bars
  grow with their counts climbing, lines ink left to right, and the season
  chosen in the Chronicle is a gold thread through Population and Artifacts.

  The **Wealth** tab appears once the log holds 7 days of it, which takes logger
  18. It draws the total and the seven parts it is made of. Untick the total and
  the scale fits the parts; `t` switches between the whole fort and each dwarf's
  share. Its days count from the first reading, not from the log's start.

  The **Survival** tab has a race picker down its left side, which doubles
  as the chart's legend: a coloured dot, the race, and how many tracked
  units it has, biggest first. `space` ticks one, `a` ticks all, `n` clears
  them. Every race starts ticked — a chart that opens pre-filtered hides
  part of the fort behind a caption. The curves cover only those who came
  to **stay**: migrants, the fort-born and its own animals. The log never
  sees a merchant, a ghost or a wild animal leave, so each would count as
  alive to the end. The caption says how many were left out. Colours belong to the *race*, not to its position, so hiding
  dwarf never repaints crundle; past eight curves they repeat, and the
  caption under the chart says so.

  The two long-label breakdowns (**Causes**, **Victims**) are drawn as
  horizontal bars, a row each with the count at its end: "forgotten beast"
  reads beside its bar, where a vertical
  chart had to buy `12 + labels × (widest + 2)` columns to fit it
  underneath. **Seasons** stays vertical — four short labels whose calendar
  order is the whole point of the chart.

  That focus move happens one frame *after* the tab opens, because a tab's
  content is not mounted while the activation is being handled and focusing
  a widget that does not exist yet took the whole app down. The deferral
  needs a guard of its own: focusing a widget inside an inactive tab makes
  Textual switch *to* that tab, so a focus still pending for a tab you have
  already left would drag the view back to it. A pending focus is dropped
  unless its pane is still the one on screen.

## Reading a battle

A siege writes thousands of strike reports; the account gives each fight
three things instead:

```
⚔ Fighting broke out — 1016 blows struck.
   Blows traded — olm woman spearman vs stray kitten (137), Spearmaster vs
   olm woman spearman (129), champion vs olm woman spearman (108), and 39
   other pairings.
The champion stabs the olm woman spearman in the lower body with his
(steel spear) and it is mostly cut away from the rest of the torso!
```

The roster is the part worth reading. Reports carry no unit ids (see
[Gotchas](../GOTCHAS.md)), so combatants are read from DF's own wording and pairings are
unordered — "A struck B" and "B struck A" are one fight, not two. It's
also where the story usually is: a fort's 3,834 strike reports are only 67
pairings, and lines like *militia commander vs Spearmaster (186)* are a
mutiny that no single quoted strike would tell you about.

Two knobs in `bard/curate.py`, if a fight reads too thin or too noisy:
`MAX_QUOTED_BLOWS_PER_BATTLE` and `MAX_COMBATANT_PAIRS`.

## The Chronicle: what happened to this fort, and when

The first tab of Data. One column is a season: the bar is how many lived
there, `lost` how many of the fort's own died, and a number marks a **crisis**.
It works on any log the logger ever wrote, whatever the fort's race, age or
size, and needs nothing new in the Lua.

```
       60                         ▃  ▆  █  █  █  █  █  █  █  ▅  ▇  ▇  █  █  █
       40    ▁     ▇  ▂  ▂  ▂  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █
       20    █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █  █
             113   114         115         116         117         118 ►
  lost      38  2  2 21  6  1  1  ·  ·  1  1  ·  ·  1  ·  6  1  ·  ·  ·  ·
  crises     ①        ②  ③                                ④
                      ▲
  summer 114: 21 dwarves lost, 24 left at the end of it.
  ② Thomo Hateevils the Murky, 20 dead. Enter opens it.
```

| Key | Does |
|---|---|
| `←` `→`, `Home` `End` | move through time |
| `[` `]` | previous or next crisis |
| `Enter`, `Esc` | open the crisis you are on, close it |
| `g` | go to that season in the liner notes |
| `m` | show only those seasons on the Map; `0` there brings the rest back |
| `y` | a column to a year instead of a season |

In the Engraving the same chart is the first of the Data chapter: choose a bar or
a crisis, or use the same arrow and bracket keys. A fort too long for the page
is drawn a year to a column, or several.

**What a crisis is.** Three or more of the fort's own dead, each within 20 days
of the one before. It is worked out from the log, so old forts have theirs too.
It takes the name of whoever did at least half of it. Opened, it is told in
order: what arrived in the 30 days before, the first and last to die, who was
killing and what became of them, the tantrums and breakdowns of the season
after, anything you wrote with `bard-note`, and the crises either side.

**Whose dead.** Anyone the log ever recorded as a citizen, and the rest of the
fort's race less its traders, envoys and visitors.

**What it will not say.** That one thing caused another: it gives the order and
the days between. Nor a head count nobody took: a dim bar carries the last one
over, and a log with none has no bars.

## Nemesis: who killed them, and did the fort get them back

The second tab of Data. First every kind of killer with its share of the dead,
then the killers one by one: those with a name of their own, and any nameless
one with three kills or more.

```
  82 dwarves lost. Of 42 known killers, 39 are since dead.

▸ olm men              52  █████████████████████  41 killers, 38 since dead
  a forgotten beast    18  ███████                1 killer, since dead
  no killer recorded   12  █████

  Thomo Hateevils the Murky, Forgotten Beast            18  slain by a dwarf 5 days after its last kill
  Bumaludiz Worrypresent the Dreamy, Olm Man Spearman    5  slain by a dwarf within a day
```

| Key | Does |
|---|---|
| `↑` `↓`, `Home` `End` | choose a killer |
| `Enter`, `Esc` | list everybody it killed, close the list |
| `t` | mark its kills on the Chronicle; `Esc` there clears the mark |
| `g` | go to its worst season in the liner notes |
| `m` | show the seasons it killed in on the Map |
| `b` | open its page in the Bestiary, when it has one |

In the Engraving, choose a line to open it in place, with the same four links.

**What it will not say.** That a killer is alive: with no death in the log it
was "not seen to die". The deaths nobody was blamed for keep a row, so the rest
never look like the whole story. A killer can die before its victim does, since
a wound can take days.

## Moods: who is getting better, and who is breaking

How many were in each of the game's seven moods at the first daily count and at
the last, then everybody by name: the furthest moved first, then the rest from the
most miserable up. The totals can stand still while a quarter of the fort trades
places, which is why the names are there.

`↑` `↓` choose, `enter` shows that dwarf's line among everybody's with what the log
holds of them (tantrums, stress, strange moods, the deaths of family and friends),
and `g` opens the notes of the last season counted. In the Engraving, point at a
line or choose a name.

It never says why a mood changed. It needs a week of the daily count, and family
deaths need logger 18.

## The Engraving: the fort as a web page

*(Called the Codex until phase 34b. The code still says `codex`:
`bard/codex.py`, `bard/codex.html`.)*

Press `o` on any tab, click the box under the seasons, or run
`python -m bard --engraving` without opening the app: all three write the same
page. The Bard writes everything it knows about the fort on
screen into one page, `<fort>_engraving.html` in that same folder, and opens it in your
browser. It needs no server and no network, so it can be kept or sent to
somebody. It is a snapshot: write it again for a newer one, which replaces it.

The demo fort's is [on the web](https://lorenzosampedro.github.io/df-Fortress-Bard/).
`.github/workflows/pages.yml` makes it again and publishes it to GitHub Pages on
every push to `master` that touches the code or the demo fort.

**The threshold.** Opened without a chapter in the address, the page first
flies over the fort's own kind of country at night: pines for a conifer
forest, bare hills for grassland, dunes for desert, a red moon over an evil
region. Over it are the fort's name, its world, its years and its biome. The
words are drawn in the same character grid as the land. Two lights burn on a
far ridge. Click, or press any key, and the bard turns toward them, the land
gives way to the fort's gate between two carved dwarves, its name cut in the
lintel, and the camera goes through the door into the world, or into the
chapter the address names. It shows on every load, a reload too. Any key or
click on the way skips to the end. The land is the region's kind of
country, not the fort's terrain: the log holds no height map.

**The world.** Through the door is the Overview's mountain, cut open, whole
and full screen. A light rests on one *station* at a time: the gate, then each
hall from the top down (where they lie, where they live, where they died,
where the beasts are), then all of it. Scroll, ↑ ↓, the stations on the right,
or a click on a hall moves the light, the elevation counts beside it, and a
card says what is there. The mountain itself never moves or grows: up close its
letters stop reading as rock. **Step inside** opens the
chapter that hall belongs to: the Map framed on its levels, the Cemetery,
the Bestiary, or the Data chapter's scenes. Enter takes that step; Esc or
*Read it as pages* leaves for the chapters, and **The fort, travelled** at
the top of the menu (or `w`) comes back. The stations are the halls the
mountain already draws, so every fort has its own route; a fort whose log
says nowhere gets the gate and the whole.

**The world of a scanned fort** (logger 19 and later) is its own rock instead,
true to scale: the whole fort as it stands, then each
hall with everything above it lifted off. A letter is always a thing (`Θ` a bed,
`╫` a door, `$` the depot), light and colour do the shading, and deaths, graves
and creatures lie over it, each with its own switch. On the whole fort they are
seen faintly through the rock. The stations stand on a ruler of the real depth; what shares a hall's place, its worst crisis or the works, is told
on that hall's card. Hover says what a tile is.

**Open the floors** (`x`, ↓, or a click on the rock) parts the whole fort at the top of
every hall. The pieces slide out below one another like a stair, each with its name
beside it. Point at one, or use ↑ ↓ or the wheel, and it comes out toward you with its
card; click it, or press Enter, and the others leave and the view goes down into it,
where everything below works. Esc goes back up a step: the floors, then the whole fort,
then out. The pieces are the whole block, nothing left out, but mostly undug ones are
drawn thinner than they are, and their card says so. Inside, all is to scale. A long
stair's piece is sawn through its steps. A fort with one hall opens in two; with none
it stays whole.

Under the switches, a slider shows everything up to a season, and **Play** runs
through them; *All seasons* brings the rest back. Other deaths, blows struck and
training have switches too, off at first. Only what happened follows the slider: the
rock is always as it stood on the day of the scan. This is also where the other
chapters lead: *Find it in the fort* lifts the levels off a grave or a creature and
frames it, *Show it in the fort* keeps to those seasons and goes to the hall where
most died. So a scanned fort has no Map in its menu, unless the browser cannot draw
the rock.

Moving about is Blender's:

| Hand | Does |
|---|---|
| middle drag, or left drag | turn |
| shift + either, or right drag; shift + wheel | pan |
| wheel, or ctrl + drag | zoom toward the pointer |
| `1` `3` `7` | saw the fort from the front, from the side, or lift the roof off, at the middle of the view |
| `4` `6` `8` `2`, `+` `-`, ← → | turn, zoom, turn; shift + an arrow pans |
| `.` or `0`, Home | back to the hall, the whole fort |
| `x`; Esc | open the floors, or close them; a step back up |
| ↑ ↓; `[` `]`, alt + wheel, the ruler | the next hall; one level |
| double-click | go to that tile |
| the ball in the corner | drag turns, a letter saws from that side; the two buttons under it pan and zoom |
| one finger; two | turn; pan and zoom |

Halls of a scanned fort are named for what is there, on the Overview too: a
graveyard if it lies under the sky and not in rock, a cavern town, the magma's
edge. Deaths on the landings of one long stair (10 levels or more) are one hall,
seen from the side with the stair sawn open. Where people live, the beds,
workshops, furnaces and statues are counted, as of the day of the scan.

The torchlight is imagined, laid around buildings, and rock never explored stays
dark. A browser with no WebGL 2, a map of more than 48 million tiles or 255
levels, or a fort never scanned gets the drawn mountain above.

Seven chapters, or six for a scanned fort, each on the key lit in its name:

| Chapter | Holds |
|---|---|
| Overview | The fort as a mountain cut open, the ground, the living, the estate, and the dwarves lost each season; choosing a season opens its notes |
| Liner notes | A page for each season and each dwarf worth one: their family, their dream, what changed them and what befell them, with every name a link; every event of a season one click away, and a search across all of them |
| Map | The fort in three dimensions, with its levels as a shaft beside it and a season slider; only for a fort never scanned |
| Data | The Chronicle, Nemesis, Moods, and the seven charts |
| Cemetery | Every slab as a stone you can turn, its epitaph carved on the face |
| Bestiary | Every creature of renown as a statue built from the words of its description, a skull at its foot for each dwarf it killed |
| Museum | Every artifact on a plinth you can turn, with its scenes below |

**What the mountain says.** Each hall is one of the (at most six) places where
most of it happened, from the top down: living halls with a torch for every
tenth of the daily life seen, crypts with stones, killing grounds with skulls, lairs with
eyes in the dark. It takes three deaths to make a killing ground; one or two are "the
scene of a death". The line under it says how many graves, deaths or
creatures each one stands for. Choose a hall to go there, in the rock or on the Map; drag to
turn the mountain. The rock between halls is folded, so depth is not to scale.

**What the stones say.** A broken stone is a death in a named beast's rampage,
a pointed one any other killing, an uncut one somebody who went missing, a
round one the rest. A stepped foot marks an officeholder, and moss thickens
with the years since the death.

**What the plinths say.** Candles burn for a work the fort was seen to make.
There is one spike at the foot for each the work menaces with, and one gold
stud for each other decoration. Rust, mould and moss creep in with the years.

**What is invented.** The rock, the peak, the gate and the furniture of the
halls are. DF has one slab, and the log names the kind of thing an
artifact is but not how it looks, so the outlines are the Bard's. The log
seldom knows an artifact's material; where it does not, the colour is a guess
from the kind of thing. A shroud stands for a kind of thing whose name the Bard
does not know.
