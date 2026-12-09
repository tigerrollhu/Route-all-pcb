"""FX-KTPL: the PC's KiCad config template against its line in R/design/JUDGE_PACKS.md (AUDIT_MERGED M54 b; final
JUDGE_MERGED 3.2), against expected.json, written before the template. Light: no KiCad, no pcbr.

  venv python -B -I tools/fixtures/ktpl/run_fx.py [--root <judge repo>] [--work DIR]
--root: the judge repo whose design/JUDGE_PACKS.md, box/kcfg.py and box/kcfg_templates are read (default: the one this
file sits in). The job copies of the last case go to a new work dir.
"""
import hashlib
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = []


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def parse_tables(text):
    """Every markdown table -> {its first header cell, lower case: [{header cell, lower case: cell}]} (valid.py's way)."""
    out, cols = {}, None
    for ln in text.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            cols = None
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if cols is None:
            cols = [c.lower() for c in cells]
            out.setdefault(cols[0], [])
            continue
        if set(s) <= set("|-: "):
            continue
        out[cols[0]].append(dict(zip(cols, cells)))
    return out


def cell(row, key):
    return (row.get(key) or "").strip().strip("`").strip()


def box_cases(kcfg, root, rows, X, work):
    """The box row (added 11-17 01:2x): the first-start folder as written; the box's language is the environment's."""
    XB = X["box"]
    C = XB["cases"]
    bx = [r for r in rows if cell(r, "platform") == XB["platform"]]
    case("box: register row", len(bx) == 1, C["JUDGE_PACKS.md's 'template' table has one row for the box"])
    row = bx[0] if len(bx) == 1 else {}
    rel = cell(row, "path").replace("\\", "/")
    tpl = os.path.normpath(os.path.join(root, rel)) if rel else ""
    ok_dir = bool(rel) and not os.path.isabs(rel) and ".." not in rel.split("/") and rel.startswith("box/kcfg_templates/") \
        and os.path.isdir(tpl)
    names = sorted(x.split(" ", 1)[0] for x in kcfg.listing_lines(tpl)) if ok_dir else []
    case("box: path and files", ok_dir and names == X["files"],
         C["the box row's path is a folder of the judge repo under box/kcfg_templates, whose files are the first-start files"])
    lst = kcfg.listing(tpl) if ok_dir else {}
    case("box: listing", bool(lst) and lst.get("listing_sha256") == cell(row, "listing sha256")
         and str(lst.get("files")) == cell(row, "files"), C["kcfg.listing of the box folder = the box row's listing sha256 and file count"])
    case("box: row names", cell(row, "kicad") == X["kicad"] and cell(row, "language") == XB["language"]
         and ok_dir and kcfg.template_language(tpl) is None,
         C["the box row names KiCad 9.0.8 and the language Default, and kcfg.template_language of the box folder is None"])
    case("box: libs_outside", ok_dir and kcfg.libs_outside(tpl) == [], C["kcfg.libs_outside of the box folder is empty"])
    got = False
    if ok_dir:
        h = {}
        for n in ("kicad.json", "kicad_common.json"):
            p = os.path.join(tpl, "kicad", "9.0", n)
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    h[n] = sha_bytes(f.read())
        got = h.get("kicad.json") == cell(row, "first-start kicad.json sha256") and \
            h.get("kicad_common.json") == cell(row, "first-start kicad_common.json sha256")
    case("box: first start as written", got,
         C["the box folder's kicad.json and kicad_common.json have the box row's first-start sha256s (nothing changed)"])
    got = False
    if ok_dir and lst:
        try:
            je = kcfg.job_env(os.path.join(work, "job_box"), tpl, want=cell(row, "listing sha256"), is_win=False)
            got = all(je["kcfg"][s]["listing_sha256"] == cell(row, "listing sha256") and "kicad_language" not in je["kcfg"][s]
                      for s in ("board", "judge"))
        except Exception as ex:  # noqa: BLE001
            print("note: box job_env: %r" % (ex,))
        try:
            kcfg.job_env(os.path.join(work, "job_box_win"), tpl, want=cell(row, "listing sha256"), is_win=True)
            got = False
        except kcfg.TemplateNamesNoLanguage:
            got = got and not os.path.exists(os.path.join(work, "job_box_win", "board"))
        except Exception as ex:  # noqa: BLE001
            print("note: box job_env on Windows: %r" % (ex,))
            got = False
    case("box: job_env", got,
         C["kcfg.job_env(new job dir, box folder, want = the box row's listing sha256, Linux): two copies with the box row's "
           "listing sha256 and no kicad_language; the same folder on Windows is refused (TemplateNamesNoLanguage)"])


def main(argv):
    root = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
    work = None
    if "--root" in argv:
        root = os.path.abspath(argv[argv.index("--root") + 1])
    if "--work" in argv:
        work = os.path.abspath(argv[argv.index("--work") + 1])
        os.makedirs(work)
    else:
        work = tempfile.mkdtemp(prefix="fx_ktpl_")
    with open(os.path.join(HERE, "expected.json"), encoding="utf-8") as f:
        X = json.load(f)
    C = X["cases"]
    kcfg = load("kcfg_fx", os.path.join(root, "box", "kcfg.py"))
    packs = os.path.join(root, "design", "JUDGE_PACKS.md")
    try:
        with open(packs, encoding="utf-8") as f:
            rows = parse_tables(f.read()).get("template") or []
    except OSError as ex:
        print("note: %s: %r" % (packs, ex))
        rows = []
    pc = [r for r in rows if cell(r, "platform") == X["platform"]]
    case("register row", len(pc) == 1, C["JUDGE_PACKS.md has a 'template' table with one row for the PC"])
    row = pc[0] if len(pc) == 1 else {}
    rel = cell(row, "path").replace("\\", "/")
    tpl = os.path.normpath(os.path.join(root, rel)) if rel else ""
    inside = bool(rel) and not os.path.isabs(rel) and ".." not in rel.split("/") and rel.startswith("box/kcfg_templates/")
    case("path", inside and os.path.isdir(tpl), C["the row's path is a folder of the judge repo under box/kcfg_templates"])
    ok_dir = inside and os.path.isdir(tpl)
    names = sorted(x.split(" ", 1)[0] for x in kcfg.listing_lines(tpl)) if ok_dir else []
    case("files", names == X["files"],
         C["the folder's files are the first-start files, kicad/9.0/kicad.json and kicad/9.0/kicad_common.json"])
    lst = kcfg.listing(tpl) if ok_dir else {}
    case("listing", bool(lst) and lst.get("listing_sha256") == cell(row, "listing sha256")
         and str(lst.get("files")) == cell(row, "files"), C["kcfg.listing of the folder = the row's listing sha256 and file count"])
    lang = cell(row, "language")
    case("row names", cell(row, "kicad") == X["kicad"] and lang == X["language"],
         C["the row names KiCad 9.0.8 and the language 简体中文"])
    case("template_language", ok_dir and bool(lang) and kcfg.template_language(tpl) == lang,
         C["kcfg.template_language of the folder = the row's language"])
    case("libs_outside", ok_dir and kcfg.libs_outside(tpl) == [], C["kcfg.libs_outside of the folder is empty"])
    kj = os.path.join(tpl, "kicad", "9.0", "kicad.json")
    kc = os.path.join(tpl, "kicad", "9.0", "kicad_common.json")
    got = False
    if ok_dir and os.path.isfile(kj):
        with open(kj, "rb") as f:
            got = sha_bytes(f.read()) == cell(row, "first-start kicad.json sha256")
    case("kicad.json first start", got, C["kicad.json's sha256 = the row's first-start kicad.json sha256"])
    got = False
    if ok_dir and os.path.isfile(kc) and lang:
        with open(kc, "rb") as f:
            b = f.read()
        new = ('"language": "%s"' % lang).encode("utf-8")
        got = b.count(new) == 1 and sha_bytes(b.replace(new, b'"language": "Default"')) == \
            cell(row, "first-start kicad_common.json sha256")
    case("kicad_common.json first start + language", got,
         C["kicad_common.json holds \"language\": \"<the row's language>\" once, and with it put back to \"language\": "
           "\"Default\" its sha256 = the row's first-start kicad_common.json sha256 (the language set, nothing else added)"])
    ga = os.path.join(root, "box", "kcfg_templates", ".gitattributes")
    got = False
    if os.path.isfile(ga):
        with open(ga, encoding="utf-8") as f:
            got = any(ln.split() == ["*", "-text"] for ln in f.read().splitlines())
    case(".gitattributes", got, C["box/kcfg_templates/.gitattributes stores the templates byte for byte (* -text)"])
    got = False
    if ok_dir and lst:
        try:
            je = kcfg.job_env(os.path.join(work, "job"), tpl, want=cell(row, "listing sha256"), is_win=True)
            got = all(je["kcfg"][s]["listing_sha256"] == cell(row, "listing sha256")
                      and je["kcfg"][s].get("kicad_language") == lang for s in ("board", "judge"))
        except Exception as ex:  # noqa: BLE001
            print("note: job_env: %r" % (ex,))
    case("job_env", got, C["kcfg.job_env(new job dir, folder, want = the row's listing sha256, Windows): two copies, each "
                           "with the row's listing sha256 and kicad_language = the row's language"])
    box_cases(kcfg, root, rows, X, work)
    bad = [x for x in RESULTS if not x[1]]
    for name, ok, g, w in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (g, w)))
    print("FX-KTPL %s: %d cases, %d failed (root %s, work %s)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad),
                                                                  root, work))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-KTPL FAIL: %r" % (ex,))
        sys.exit(1)
