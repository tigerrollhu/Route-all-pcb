"""Last touch on a cleaned board file: schematic file names and the plot folder still spelled the project. Both are notes for people;
no check and no score reads them. Text only, so everything else stays byte for byte. Running it twice changes nothing."""
import json
import re
from pathlib import Path

SHEET = re.compile(r'^(\s*\(sheetfile )"((?:[^"\\]|\\.)*)"\)$')
PLOT = re.compile(r'^(\s*\(outputdirectory )"((?:[^"\\]|\\.)*)"\)$')


def neutral_project(p: Path) -> int:
    """Sections of the project file that belong to the schematic and the libraries, not to the board."""
    j = json.loads(p.read_text(encoding="utf-8"))
    empty = dict(schematic={}, sheets=[], libraries=dict(pinned_footprint_libs=[], pinned_symbol_libs=[]))
    changed = [key for key, v in empty.items() if key in j and j[key] != v]
    if changed:
        j.update({key: empty[key] for key in changed})
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(j, ensure_ascii=False, indent=2) + "\n")
    return len(changed)


def neutral(p: Path) -> int:
    names, changed = {}, 0
    tmp = p.with_suffix(".part")
    with open(p, encoding="utf-8", newline="") as f, open(tmp, "w", encoding="utf-8", newline="") as to:
        for line in f:
            body = line.rstrip("\r\n")
            end = line[len(body):]
            m = SHEET.match(body)
            if m:
                new = f'{m[1]}"{names.setdefault(m[2], f"sheet{len(names) + 1}.kicad_sch")}")'
            else:
                m = PLOT.match(body)
                new = f'{m[1]}"")' if m else body
            changed += new != body
            to.write(new + end)
    tmp.replace(p)
    return changed
