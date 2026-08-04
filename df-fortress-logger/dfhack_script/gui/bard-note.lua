-- gui/bard-note.lua
-- The player's own voice in the log. Type `gui/bard-note` in the DFHack
-- console (or bind it to a hotkey via `gui/hotkeys`), write a line about
-- what just happened, and it lands in the session log as one more event.
--
-- Why this exists: every other event type in this project is an
-- OBSERVATION -- the game reporting what happened, captured by
-- fortress-logger.lua's hooks. This is the only one that's an ASSERTION:
-- the player saying what mattered. "The Grand Hall is finished" is not
-- derivable from any DF struct, and a fort's real story is full of things
-- like it.
--
-- Two consequences, both deliberate:
--   * A note can't be reconstructed if lost, unlike a death (still in the
--     fort's records) or a migrant wave (re-derivable). So it's written
--     and flushed immediately, not buffered.
--   * The Bard never aggregates or filters notes (see bard/curate.py).
--     Every other event type earns its place by rule; a note arrives
--     pre-curated by the only judge that matters.
--
-- Sources:
--   library/lua/gui/dialogs.lua:294 -- showInputPrompt(title, text,
--     tcolor, input, on_input, on_cancel, min_width). on_input(text) fires
--     with the typed string on SELECT; on_cancel fires on LEAVESCREEN
--     (dialogs.lua:276-291). Built on a single widgets.EditField with
--     `frame = {l=0, r=0, h=1}` (:258-269), so this is ONE LINE of text --
--     there's no multi-line variant of this dialog. gui.widgets.TextArea
--     exists for that but needs a custom screen class, which isn't worth
--     it for a headline.
--
-- Structurally this is gui/bard.lua with a different dialog: same
-- reqscript, same current_log_path check, same open-append-write-close.
-- See that file for why the Bard writes through the shared log path
-- rather than recomputing one.

local dialogs = require('gui.dialogs')
local common = reqscript('fortress_logger_common')

if not common.current_log_path then
    dfhack.printerr('gui/bard-note: no active session log -- load a fort first.')
    return
end

local function write_note(text)
    -- Trim, then skip blanks: hitting Enter on an empty box is a cancel by
    -- another name, and an empty note would show up as a blank line in the
    -- account with no way to tell what was meant.
    text = text and text:match('^%s*(.-)%s*$') or ''
    if text == '' then
        dfhack.println('gui/bard-note: nothing written, no note logged.')
        return
    end

    -- Opened, written and closed here rather than held open like
    -- fortress-logger.lua does -- this script writes a single event per
    -- invocation, and a note is the one event that must not be sitting in
    -- a buffer when the game crashes.
    local file = io.open(common.current_log_path, 'a')
    if not file then
        dfhack.printerr('gui/bard-note: could not open log file at ' .. common.current_log_path)
        return
    end

    file:write(common.encode_event('player_note', {text = text}) .. '\n')
    file:flush()
    file:close()

    dfhack.println('gui/bard-note: noted -- "' .. text .. '"')
end

dialogs.showInputPrompt(
    'The Bard',
    'What happened here that is worth remembering?',
    COLOR_LIGHTGREEN,
    '',
    write_note
)
