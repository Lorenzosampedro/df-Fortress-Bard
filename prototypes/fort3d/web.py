"""PROTOTYPE -- write the 3D fort as one self-contained HTML file.

    python prototypes/fort3d/web.py        -> logs/bard/fort3d.html

No server, no network, no library: the data is inlined, so the file opens
offline and can be sent to someone as it is.
"""

import json
from pathlib import Path

from space import build_space

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "logs" / "bard" / "fort3d.html"


def main():
    # "</" escaped because a name containing "</script>" would end the block.
    data = json.dumps(build_space(HERE.parents[1] / "logs" / "raw"),
                      ensure_ascii=False).replace("</", "<\\/")
    page = (HERE / "template.html").read_text(encoding="utf-8")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page.replace("/*DATA*/null", data), encoding="utf-8")
    print(f"{OUT}  ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
