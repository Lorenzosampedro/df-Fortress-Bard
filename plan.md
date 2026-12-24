# Plan

**Live work only.** Everything already shipped moved to `IMPLEMENTED.md` —
read that when reworking an existing feature, not before starting new work.

See CLAUDE.md for the working-style rules (spec-first, phase-stop, DFHack
API citation) governing how these get built.

## How a phase starts — the output spec

Before any code, a phase gets a block like this, agreed first. It is the
acceptance criterion, not documentation.

```
### Phase N — <name>

**Question it answers:** one sentence.

**What the log will hold** (a real JSONL line, not a field list):
{"tick": ..., "event_type": "...", "payload": {...}}

**What the reader will see** (the actual rendered lines):
  Urist Ducimlolor, Miner died, slain by a goblin — the head severed.
  3 llamas were slaughtered.

**What the charts will show** (actual bar labels and rough shape):
  445 killed by wounds / 84 no cause recorded / 11 struck down

**Refuses to say:** the claims we deliberately won't make, and why.
  e.g. no "bled out" from a blood threshold — DF has its own BLEED cause.

**Unverifiable until playtest:** what can only be checked in-game.
```

Writing the reader-facing lines is the part that pays. Phase 9's three
post-ship defects were all visible in one paragraph of sample output and
invisible to 278 passing unit tests.

## Waiting for Lorenzo

- [ ] **A.** Click the Engraving box in the app: the browser opens.
- [ ] **B.** Paste a `p` and a `P` prompt into an AI, and read what comes back.
- [ ] **C.** Read `python -m bard --notes` through, and press `d` in the app.
- [ ] **D.** `python -m bard --demo --engraving`, then "The fort, travelled". Restart
      the game, load a fort, and the console names `logs/raw`. Read `docs/setup.md` as
      a newcomer.
- [ ] **E.** Read the README as a stranger. After the push, look at it on GitHub and
      try its `git clone` lines somewhere else.
- [ ] **F.** Read this page.
- [ ] **G.** Open the floors on the demo fort's Engraving (`x`). Are the split and the
      drawers the right speed?

## Never tried in the game

- **A save made by hand, and a save-as.** `world_saved` is in the logs nine times,
  every one an autosave.
- **Live follow's crash on a click in the sittings list.** Once, 2026-08-16, never
  since. `VERIFY.md`, phase 20, has all that is known.

## Ideas, none of them promised

- **Daily life by 16x16 block** (rest of phase 22): real movement maps. Needs Lua and
  a playtest.
- **More in the 3D view.** Left from phase 35: the museum and the worst crisis as stations, and a line from the Chronicle on a
  hall's card.
- **Books.** Logged since logger 18, and none written yet. The words are agreed when
  there is a real one.
- **More for State of the fort:** rooms and their quality, food, the standing
  military, nobles and their mandates, coffins.
- **A family tree chapter.** Most parents never lived in the fort, so it would be
  mostly stubs.
- **Ruff and a CI run,** once the repository is public.
