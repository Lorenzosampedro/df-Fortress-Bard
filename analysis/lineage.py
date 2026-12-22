"""Which sittings make up the fort's one true history.

Dwarf Fortress's history is a tree: every save is a node, and loading an older
one starts another branch. Until logger version 18 the tree had to be guessed
at from dates. Now each save carries the id of the sitting that made it, and
each sitting names its parent, so the line can simply be read: from the sitting
played last, back through its parents. Everything off that line happened in a
save the fort did not go on from.

A parent is cut at the moment its child began. Game time only runs forward in
one sitting, so whatever a parent logged later than that was never saved.
"""

TICKS_PER_YEAR = 403200

# A save opened and closed again is not the fort's new history. A sitting has
# to have been played for a day before it can outrank the ones before it.
PLAYED_TICKS = 1200


def tick_of(envelope):
    return envelope.get("year", 0) * TICKS_PER_YEAR + envelope.get("tick", 0)


def header_of(envelopes):
    """The sitting's own `session_started` payload if it is signed, else None."""
    for envelope in envelopes:
        if envelope.get("event_type") == "session_started":
            payload = envelope.get("payload")
            if isinstance(payload, dict) and payload.get("session_id"):
                return payload
            return None
    return None


def abandoned(sittings):
    """The envelopes of one fort that its history does not contain.

    `sittings` is a list of envelope lists, one per file, in file order.
    Unsigned files are older than the signature. The first signed sitting was
    loaded from a save, and a save cannot hold events from after itself, so
    what those files say happened later is another save's story. Which of two
    unsigned files is right about the time before stays unknown here.
    """
    signed, unsigned = {}, []
    for envelopes in sittings:
        header = header_of(envelopes)
        if header:
            signed[header["session_id"]] = (header, envelopes)
        else:
            unsigned.append(envelopes)
    if not signed:
        return []

    line = _line_to(_tip(signed), signed)
    lost = []
    until = None
    for session_id in line:
        _header, envelopes = signed[session_id]
        if until is not None:
            lost += [e for e in envelopes if tick_of(e) > until]
        until = tick_of(envelopes[0])

    # Off the line, only what came before its first sitting can still be true:
    # from old logs, or from sittings beyond a parent whose file is gone.
    for envelopes in unsigned + [sitting for session_id, (_header, sitting)
                                 in signed.items() if session_id not in line]:
        lost += [e for e in envelopes if tick_of(e) > until]
    return lost


def _line_to(tip, signed):
    """[tip, its parent, ...] as far back as there are files."""
    line = [tip]
    while True:
        parent = signed[line[-1]][0].get("parent_session")
        if parent not in signed or parent in line:
            return line
        line.append(parent)


def _tip(signed):
    """The sitting the fort's history ends on: the last one really played, or
    a newer one that goes on from it."""
    newest_first = sorted(signed, reverse=True, key=lambda session_id: (
        signed[session_id][0].get("wall_time") or 0,
        tick_of(signed[session_id][1][0])))
    played = next((s for s in newest_first
                   if tick_of(signed[s][1][-1]) - tick_of(signed[s][1][0])
                   >= PLAYED_TICKS), newest_first[0])
    for session_id in newest_first:
        if played in _line_to(session_id, signed):
            return session_id
    return played
