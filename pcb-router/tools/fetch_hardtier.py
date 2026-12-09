"""Download the hard-tier shortlist (only .kicad_pcb + .kicad_pro + .kicad_dru per board).

Reads the table in hardtier/CANDIDATES.md for repo + path, and hardtier/scan.jsonl for branch
and sibling .kicad_pro/.kicad_dru names. Writes into C:\\Users\\notin\\pcb-route-data\\boards\\hardtier\\<slug>\\.
Run with the pcb-route venv python. Uses curl.exe; skips files that already exist with the right size.
"""
import json
import os
import re
import subprocess
import sys
import urllib.parse

CAND = r"D:\fuether\pcb-route\hardtier\CANDIDATES.md"
SCAN = r"D:\fuether\pcb-route\hardtier\scan.jsonl"
OUT = r"C:\Users\notin\pcb-route-data\boards\hardtier"
MANIFEST = r"D:\fuether\pcb-route\hardtier\manifest.json"
SHORTLIST = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22,
             37, 38, 39, 27, 24, 25, 40, 41, 42, 23, 31, 32, 43]
CAP_BYTES = 3 * 1024 ** 3


def table_rows():
    rows = {}
    for line in open(CAND, encoding="utf-8"):
        m = re.match(r"^\| (\d+) \| ([^|]+) \| `([^`]+)` / `([^`]+)` \|", line)
        if m:
            rows[int(m.group(1))] = {"n": int(m.group(1)), "board": m.group(2).strip(),
                                     "repo": m.group(3), "path": m.group(4)}
    return rows


def scan_index():
    idx = {}
    for line in open(SCAN, encoding="utf-8"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        idx.setdefault(r.get("repo"), []).append(r)
    return idx


def slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()[:60]


def fetch(url, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    p = subprocess.run(["curl.exe", "-sSL", "--fail", "--retry", "3", "-o", dst, url],
                       capture_output=True, text=True)
    return p.returncode == 0 and os.path.exists(dst)


def main():
    rows = table_rows()
    idx = scan_index()
    manifest = []
    total = 0
    for n in SHORTLIST:
        r = rows[n]
        if r["repo"].startswith("KiCad/"):
            r["source"] = "bundled with KiCad 9.0.8 (share/kicad/demos/vme-wren)"
            manifest.append(r)
            continue
        recs = idx.get(r["repo"], [])
        branch = recs[0]["branch"] if recs else "main"
        sizes = {}
        pros, drus = [], []
        for rec in recs:
            for pf in rec.get("pcb_files", []):
                sizes[pf[0]] = pf[1]
            pros += rec.get("pro_files", [])
            drus += rec.get("dru_files", [])
        stem = r["path"][:-len(".kicad_pcb")]
        files = [r["path"]]
        for cand in (stem + ".kicad_pro", stem + ".kicad_dru"):
            if cand in pros or cand in drus:
                files.append(cand)
        d = os.path.join(OUT, "%02d_%s" % (n, slug(r["board"])))
        got = []
        for f in files:
            url = "https://raw.githubusercontent.com/%s/%s/%s" % (
                r["repo"], branch, urllib.parse.quote(f))
            dst = os.path.join(d, os.path.basename(f))
            if not os.path.exists(dst):
                if total > CAP_BYTES:
                    print("CAP reached, stop", flush=True)
                    sys.exit(2)
                ok = fetch(url, dst)
            else:
                ok = True
            if ok:
                total += os.path.getsize(dst)
                got.append(os.path.basename(f))
            print(n, r["repo"], f, "ok" if ok else "FAIL", flush=True)
        r.update({"branch": branch, "dir": d, "files": got})
        manifest.append(r)
    json.dump(manifest, open(MANIFEST, "w", encoding="utf-8"), indent=1)
    print("total MB", round(total / 2 ** 20, 1))


if __name__ == "__main__":
    main()
