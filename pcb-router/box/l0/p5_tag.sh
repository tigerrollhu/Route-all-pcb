#!/bin/bash
# p5_tag.sh: P5's code tag (judge results/P5/box_spec.md v2, a30c480; coordinator 11-15 "router p5-on-l0 = f8a1aa4
# (fd79fd0 + six files) ... baseline L0's own arms", "do not run P5 on a master tag against L0"). The tag is L0's own
# tag tree fd79fd0-202611142309 (router fd79fd0; judge 7c86795 with L0's dirty evaluate.py / fab_floor.py; box/ with
# L0's run_set.py) with the six router/py files of f8a1aa4 copied over it, and L0's pcbr exe as a byte copy (spec: "exe:
# L0's build of fd79fd0"; the six files are python only). So a P5 row differs from an L0 NEW row only in those six files
# and the run's switches; the judge (harness/, tools/, the run_set driver) is L0's, not the judge repo's current
# working tree (fab_floor v6 there). Checks, written to $D/COMPOSITE.txt:
#   - the f8a1aa4 archive's router tree against L0's: exactly the six files differ (diff -rq, __pycache__ left out);
#   - the new tag tree against L0's: the six files and PACKAGE.json, nothing else;
#   - code_parts hashes (run_set.py's code_info algorithm) of harness / tools / constraints equal L0 NEW's rows';
#   - pcbr sha256 = L0's (ccbec9d4...);
#   - test_generators.py and test_score.py on the tag (nice 19, 600 s each).
# Nothing is deleted; the archive is unpacked into $B/stage/p5_f8a1aa4 (new) (G)
B=/root/pcbr; L0=fd79fd0-202611142309; A=$B/inbox/code_f8a1aa4-202611150747.tar.xz; T=f8a1aa4-L0-202611150747
D=$B/code/$T; S=$B/stage/p5_f8a1aa4; PY=$B/venv/bin/python
SIX="gen_readout.py pipeline.py score.py score_replay.py test_generators.py test_score.py"
[ -e $D ] && { echo "exists $D"; exit 1; }
[ -e $S ] && { echo "exists $S"; exit 1; }
[ "$(sha256sum $A | cut -c1-64)" = 0eecb12d0128def31e5bd3e45451c014c82d763fdd25a3ae275bebca7f6b12b3 ] || { echo "archive sha256 differs"; exit 1; }
mkdir -p $S && tar -xJf $A -C $S --no-same-owner || { echo "untar failed"; exit 1; }
{ echo "P5 tag $T made $(date -u +%FT%TZ) by p5_tag.sh from L0's tag $L0 + router/py/{$SIX} of $A"
  echo "== f8a1aa4 archive router tree against L0's (diff -rq, no __pycache__ / .pyc): expect exactly the six files"
  diff -rq -x __pycache__ -x '*.pyc' $B/code/$L0/router $S/router; echo "diff rc=$?"; } > $S/COMPOSITE_pre.txt
n=$(grep -c '^Files \|^Only in' $S/COMPOSITE_pre.txt)
for f in $SIX; do grep -q "py/$f\|: $f$" $S/COMPOSITE_pre.txt || { echo "$f not in the router diff"; cat $S/COMPOSITE_pre.txt; exit 1; }; done
[ "$n" = 6 ] || { echo "router diff lists $n entries, not 6"; cat $S/COMPOSITE_pre.txt; exit 1; }
mkdir -p $D.tmp
(cd $B/code/$L0 && tar -cf - --exclude=__pycache__ --exclude='*.pyc' --exclude=BUILD.done .) | (cd $D.tmp && tar -xf -) || { echo "copy failed"; exit 1; }
for f in $SIX; do cp -p $S/router/py/$f $D.tmp/router/py/$f || exit 1; done
$PY - $B/code/$L0/PACKAGE.json $S/PACKAGE.json $D.tmp $T "$SIX" <<'EOF' || { echo "PACKAGE.json failed"; exit 1; }
import hashlib, json, os, sys, time
l0p, newp, d, tag, six = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5].split()
p = json.load(open(l0p)); q = json.load(open(newp))
files = dict(p["files"])
for f in six:
    n = "router/py/" + f
    files[n] = hashlib.sha256(open(os.path.join(d, n), "rb").read()).hexdigest()
    assert files[n] == q["files"][n], n
out = dict(p)
out.update({"tag": tag, "commit": q["commit"], "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": files,
            "composite": {"base_tag": p["tag"], "base_commit": p["commit"], "base_judge_git": p.get("judge_git"),
                          "base_judge_dirty_files": p.get("judge_dirty_files"), "router_py_from": q["commit"],
                          "router_py_files": six, "from_archive_tag": q["tag"], "pcbr": "byte copy of bin/%s/pcbr" % p["tag"],
                          "why": "P5 box_spec v2 (judge a30c480): fd79fd0 + six files, L0's exe, L0's judge; G 11-15"}})
json.dump(out, open(os.path.join(d, "PACKAGE.json"), "w"), indent=1)
print("PACKAGE.json: tag %s commit %s, %d files (L0 %d)" % (tag, q["commit"], len(files), len(p["files"])))
EOF
mv $D.tmp $D
mkdir -p $B/bin/$T && cp -p $B/bin/$L0/pcbr $B/bin/$T/pcbr && (cd $B/bin/$T && sha256sum pcbr > pcbr.sha256)
{ cat $S/COMPOSITE_pre.txt
  echo "== new tag tree against L0's (expect the six router/py files and PACKAGE.json)"
  diff -rq -x __pycache__ -x '*.pyc' -x BUILD.done $B/code/$L0 $D; echo "diff rc=$?"
  echo "== pcbr: $(cut -c1-64 $B/bin/$T/pcbr.sha256) (L0 $(cut -c1-64 $B/bin/$L0/pcbr.sha256))"
  echo "== code_parts (run_set.py code_info) of the new tag; L0 NEW rows: harness cdb4cedf3cc4, tools 701004cd7e41, constraints f52d7ca38603, router/py 1ce5c5173f13"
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
cmp -s $B/bin/$T/pcbr $B/bin/$L0/pcbr || { echo "pcbr copy differs" >> $D/COMPOSITE.txt; exit 1; }
for t in test_generators.py test_score.py; do
  (cd $D/router/py && timeout 600 nice -n 19 env OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 $PY $t > $S/$t.log 2>&1)
  rc=$?; { echo "== $t rc=$rc (log $S/$t.log)"; tail -n 5 $S/$t.log; } >> $D/COMPOSITE.txt
done
echo "rc=0 t=$(date -u +%FT%TZ) no build: bin/$T/pcbr is a byte copy of bin/$L0/pcbr (p5_tag.sh)" > $D/BUILD.done
cat $D/COMPOSITE.txt
