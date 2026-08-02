"""The Bard -- a standalone terminal app that reads a fortress's session
logs and tells you what happened.

Layering, deliberately one-directional: `bard` depends on `analysis`, never
the reverse. `analysis` owns loading and shaping data and stays
presentation-agnostic (same reasoning as the Lua script staying "dumb" and
pushing interpretation to Python -- each layer does one job). `bard` owns
selection, phrasing and display.

- curate.py  -- mode (a), the curated event log ("liner notes")
- prompt.py  -- the fixed LLM prompt template bundled with mode (a)
- charts.py  -- mode (b), the data view
- app.py     -- the textual UI tying them together
"""
