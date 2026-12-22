"""Did a DFHack update take away a name the logger reads?

    python -m analysis.check_dfhack OLD NEW

OLD and NEW are two checkouts of the DFHack source, submodules included: the
version the scripts are known to work on, and the one being considered. Prints
every df-structures name and every documented `dfhack.*` call the scripts use
that OLD has and NEW has not.

It compares names. A field that kept its name and changed its meaning passes,
so this says "broken for certain", never "safe". The logger's own check at
load, and VERIFY.md, are what say it works.
"""

import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "dfhack_script"


def names_used(scripts=SCRIPTS):
    """(every `.name` in the scripts, every `dfhack.x.y` they call)."""
    fields, calls = set(), set()
    for path in Path(scripts).rglob("*.lua"):
        if path.name.startswith("probe-"):
            continue
        code = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
        fields |= set(re.findall(r"\.([A-Za-z_]\w*)", code))
        calls |= set(re.findall(r"\bdfhack\.(?:[a-z]\w*\.)?\w+", code))
    return fields, calls


def names_in(checkout):
    """(every name df-structures declares, the text of the Lua API page)."""
    checkout = Path(checkout)
    declared = set()
    for path in (checkout / "library" / "xml").glob("*.xml"):
        declared |= set(re.findall(r"""(?:name|type-name)=['"](\w+)['"]""",
                                   path.read_text(encoding="utf-8")))
    page = checkout / "docs" / "dev" / "Lua API.rst"
    if not declared or not page.is_file():
        raise SystemExit(f"{checkout} is not a DFHack checkout with submodules")
    return declared, page.read_text(encoding="utf-8")


def lost(old, new, scripts=SCRIPTS):
    """The names the scripts use that OLD had and NEW has not, sorted."""
    fields, calls = names_used(scripts)
    old_names, old_page = names_in(old)
    new_names, new_page = names_in(new)

    def documented(call, page):
        return re.search(re.escape(call) + r"\b", page) is not None

    return sorted((fields & old_names) - new_names) + sorted(
        call for call in calls
        if documented(call, old_page) and not documented(call, new_page))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__)
        return 2
    gone = lost(*argv)
    fields, _calls = names_used()
    print(f"{len(fields & names_in(argv[0])[0])} game names in use.")
    print("Gone in the new version: " + ", ".join(gone) if gone
          else "All of them are still there.")
    return 1 if gone else 0


if __name__ == "__main__":
    sys.exit(main())
