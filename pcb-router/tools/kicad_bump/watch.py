"""New KiCad releases that are not in the registry yet (harness/kicad_versions.py).

    python tools/kicad_bump/watch.py [--min-major 10] [--queue <file>]

Reads the release tags of gitlab.com/kicad/code/kicad (public API, no login, no data of ours sent), keeps X.Y.Z tags
(no rc, no 10.99 development tags) with major >= --min-major, and prints the ones the registry has no entry for, oldest
first. With --queue each new version is appended once to that file as a line `<version>`; the box's job queue runs
box/kicad_build_version.sh then tools/kicad_bump/bump.py for it in an arm-free gap. Nothing is built or started here.
"""
import argparse
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "harness"))
import kicad_versions  # noqa: E402

API = "https://gitlab.com/api/v4/projects/kicad%2Fcode%2Fkicad/repository/tags?per_page=100&page={page}"
REL = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def release_tags(pages=3):
    out = []
    for page in range(1, pages + 1):
        req = urllib.request.Request(API.format(page=page), headers={"User-Agent": "kicad-release-check"})
        with urllib.request.urlopen(req, timeout=30) as r:
            tags = json.load(r)
        if not tags:
            break
        out += [t["name"] for t in tags]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-major", type=int, default=10)
    ap.add_argument("--queue")
    a = ap.parse_args(argv)
    reg = kicad_versions.load()
    rel = []
    for t in release_tags():
        m = REL.match(t)
        if m and int(m.group(1)) >= a.min_major and int(m.group(2)) < 99:
            rel.append(t)
    # one install per major.minor is enough: a stable branch keeps its board format, and pick() sends every board of
    # that format to it. So only the newest patch of each major.minor counts, unless that minor already has an entry.
    newest = {}
    for t in rel:
        mm = tuple(t.split(".")[:2])
        if mm not in newest or kicad_versions._vkey(t) > kicad_versions._vkey(newest[mm]):
            newest[mm] = t
    have_mm = {tuple(v.split(".")[:2]) for v, e in reg.items() if e.get("status") in kicad_versions.OK_STATUSES}
    new = sorted((t for mm, t in newest.items() if mm not in have_mm), key=kicad_versions._vkey)
    if a.queue and new:
        have = set()
        if os.path.exists(a.queue):
            with open(a.queue, encoding="utf-8") as f:
                have = {ln.strip() for ln in f if ln.strip()}
        with open(a.queue, "a", encoding="utf-8") as f:
            for v in new:
                if v not in have:
                    f.write(v + "\n")
    print(json.dumps({"releases": sorted(rel, key=kicad_versions._vkey), "new": new}))


if __name__ == "__main__":
    main()
