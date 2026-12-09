#!/bin/bash
# t2_tag.sh: LEAKWL T2's code tag (coordinator 11-15): P5's tag tree f8a1aa4-L0-202611150747 (L0's tree fd79fd0 + the
# six f8a1aa4 router/py files, L0's judge and run_set driver) with router/py/score.py from router e4262d1 (on top of
# ff8b429 own() / valid() and d027fa0 PCBR_F_BAND2; e4262d1 adds PCBR_F_TAU0; score.py at f8a1aa4 = at ff8b429's parent
# 06c9de8, so the change is exactly those three commits) and e4262d1's test_score.py (tests only; the pipeline never
# imports it), and P5's pcbr as a byte copy (= L0's, ccbec9d4...). Input /root/pcbr/inbox/t2_e4262d1.tar (git archive
# of e4262d1 py/score.py py/test_score.py, from the PC's router repo), checked by git blob id. Checks in
# $D/COMPOSITE.txt: the new tree against P5's = score.py, test_score.py and PACKAGE.json; code_parts; pcbr = P5's;
# test_score.py on the tag (nice 19). Nothing is deleted; the archive is unpacked into $B/stage/t2_e4262d1 (new) (G)
# r2 (11-15 18:5xZ): the first archive (t2_e4262d1.tar, 4fa09239...) came from `git archive` with core.autocrlf on the
# PC, so its files had CRLF and failed the blob check (stage/t2_e4262d1 kept as it is); the r2 archive is made with
# core.autocrlf=false core.eol=lf (blob ids checked on the PC too) and unpacks into stage/t2_e4262d1_r2.
B=/root/pcbr; P5=f8a1aa4-L0-202611150747; A=$B/inbox/t2_e4262d1_r2.tar; T=${1:?tag name}
D=$B/code/$T; S=$B/stage/t2_e4262d1_r2; PY=$B/venv/bin/python
[ -e $D ] && { echo "exists $D"; exit 1; }; [ -e $S ] && { echo "exists $S"; exit 1; }
[ "$(sha256sum $A | cut -c1-64)" = 3aba8254775e331e9006a09c106dde903c145492e740592da470f7175a370aeb ] || { echo "archive sha256 differs"; exit 1; }
grep -q 'rc=0' $B/code/$P5/BUILD.done || { echo "P5 tag not built"; exit 1; }
mkdir -p $S && tar -xf $A -C $S --no-same-owner || { echo "untar failed"; exit 1; }
$PY - $S/py/score.py 8f5dc529851fb41f2553981a08a0a798fd76efdf $S/py/test_score.py 3ad625ab07b08e632d1774a4da1c6ff9c8c9c2b2 <<'EOF' || exit 1
import hashlib, sys
a = sys.argv[1:]
for p, want in zip(a[0::2], a[1::2]):
    b = open(p, "rb").read()
    got = hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()
    print(p, "git blob", got, "ok" if got == want else "DIFFERS from " + want)
    if got != want:
        sys.exit(1)
EOF
mkdir -p $D.tmp
(cd $B/code/$P5 && tar -cf - --exclude=__pycache__ --exclude='*.pyc' --exclude=BUILD.done --exclude=COMPOSITE.txt .) | (cd $D.tmp && tar -xf -) || { echo "copy failed"; exit 1; }
cp -p $S/py/score.py $D.tmp/router/py/score.py && cp -p $S/py/test_score.py $D.tmp/router/py/test_score.py || exit 1
$PY - $B/code/$P5/PACKAGE.json $D.tmp $T <<'EOF' || { echo "PACKAGE.json failed"; exit 1; }
import hashlib, json, os, sys, time
p5p, d, tag = sys.argv[1], sys.argv[2], sys.argv[3]
p = json.load(open(p5p))
files = dict(p["files"])
for n in ("router/py/score.py", "router/py/test_score.py"):
    files[n] = hashlib.sha256(open(os.path.join(d, n), "rb").read()).hexdigest()
out = dict(p)
out.update({"tag": tag, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": files,
            "composite_t2": {"base_tag": p["tag"], "base_commit": p["commit"], "score_py_from": "e4262d16be145d45f75714f57c561ad943bb0db9",
                             "files": ["router/py/score.py", "router/py/test_score.py"],
                             "score_py_blob": "8f5dc529851fb41f2553981a08a0a798fd76efdf",
                             "pcbr": "byte copy of bin/%s/pcbr" % p["tag"],
                             "why": "LEAKWL T2 (coordinator 11-15): P5's tree + score.py at e4262d1 (ff8b429, d027fa0, e4262d1); G"}})
json.dump(out, open(os.path.join(d, "PACKAGE.json"), "w"), indent=1)
print("PACKAGE.json: tag %s, base %s, %d files" % (tag, p["tag"], len(files)))
EOF
mv $D.tmp $D
mkdir -p $B/bin/$T && cp -p $B/bin/$P5/pcbr $B/bin/$T/pcbr && (cd $B/bin/$T && sha256sum pcbr > pcbr.sha256)
{ echo "T2 tag $T made $(date -u +%FT%TZ) by t2_tag.sh from P5's tag $P5 + router/py/{score.py,test_score.py} of e4262d1"
  echo "== new tag tree against P5's (expect router/py/score.py, router/py/test_score.py, PACKAGE.json)"
  diff -rq -x __pycache__ -x '*.pyc' -x BUILD.done -x COMPOSITE.txt $B/code/$P5 $D; echo "diff rc=$?"
  echo "== pcbr: $(cut -c1-64 $B/bin/$T/pcbr.sha256) (P5 $(cut -c1-64 $B/bin/$P5/pcbr.sha256))"
  echo "== code_parts (run_set.py code_info) of the new tag"
  $PY - $D <<'EOF'
import hashlib, os, sys
for part in (("router", "py"), ("harness",), ("tools",), ("constraints",)):
    d = os.path.join(sys.argv[1], *part); h = hashlib.sha256()
    for n in sorted(os.listdir(d)):
        p = os.path.join(d, n)
        if os.path.isfile(p) and not n.endswith(".pyc"):
            h.update(n.encode("utf-8") + b"\0"); h.update(open(p, "rb").read()); h.update(b"\0")
    print("/".join(part), h.hexdigest()[:12])
EOF
} > $D/COMPOSITE.txt 2>&1
cmp -s $B/bin/$T/pcbr $B/bin/$P5/pcbr || { echo "pcbr copy differs" >> $D/COMPOSITE.txt; exit 1; }
(cd $D/router/py && timeout 600 nice -n 19 env OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 $PY test_score.py > $S/test_score.log 2>&1)
rc=$?; { echo "== test_score.py rc=$rc (log $S/test_score.log)"; tail -n 5 $S/test_score.log; } >> $D/COMPOSITE.txt
[ $rc = 0 ] || { cat $D/COMPOSITE.txt; exit 1; }
echo "rc=0 t=$(date -u +%FT%TZ) no build: bin/$T/pcbr is a byte copy of bin/$P5/pcbr (t2_tag.sh)" > $D/BUILD.done
cat $D/COMPOSITE.txt
