#!/usr/bin/env bash
# box/box.sh: on-box helper (owner: G). Plain-word arguments only, so the PowerShell -> ssh call
# needs no quotes, pipes or regex. Lives at $BOX/box.sh (uploaded by sync.ps1).
#
#   box.sh install | install-status
#   box.sh unpack-code <code_TAG.tar.xz>       -> $BOX/code/TAG, then a detached build of pcbr
#   box.sh build-status [TAG]                  -> bin/TAG/pcbr (+ .sha256); code/current, bin/current
#   box.sh unpack-data <data_HASH.tar.xz> | unpack-data-all   -> $PCBR_DATA
#   box.sh has <inbox file> | partsums <name> | join <name> <sha256> | sha <path> | place-jar
#   box.sh start <set> <queue> <workers> <threads> [run_set.py options]
#   box.sh status <set> | stop <set> | tables <set>
#   box.sh fr-start <set> <steps> <jobs> | fr-status <set>
#   box.sh drc-equiv <name> [list.json] | drc-status <name>   (drc_equiv.py run, results in runs/box/<name>)
#   box.sh use <tag>                           code/current, bin/current -> a built tag
#   box.sh escape-start <set> <tag> <variant> <jobs> <boards dir under $PCBR_DATA> | escape-status <set>
#   box.sh kdrc-start <set> <dirs> <runs> | kdrc-status <set>      (run_kdrc.py: judge DRCs of given boards)
#   box.sh judge-start <name> <request dir> <tag> <jobs> | judge-status <name>   (run_judge.py: judge_hard per board)
#   box.sh pair-start <set> <tag> <boards> <jobs> <time limit> <variant>... | pair-status <set>  (B's pair_m5.py)
#   box.sh prep-pw <work dir> <workers> [steps] | prep-status <work dir>   (PCBWorld's prep chain)
#   box.sh pack <set> rows                     rows, tables, census + small per-board json (default of sync pull)
#   box.sh pack <set> nopkl                    full minus *.pkl
#   box.sh pack <set> [light|full]             -> $BOX/outbox/<set>.tar.xz, prints "sha256 bytes path"
#   box.sh check | selftest
# Long steps (install, build, sets, Freerouting) run detached (setsid nohup, stdin /dev/null) and
# end by writing a marker file "rc=<n> t=<utc>"; callers poll the marker, never the process.
set -uo pipefail
BOX=${PCBR_BOX:-/root/pcbr}
[ -f "$BOX/env.sh" ] && . "$BOX/env.sh"
PCBR_DATA=${PCBR_DATA:-$BOX/data}
VPY=$BOX/venv/bin/python
cmd=${1:-help}
shift || true
die() { echo "box.sh: $*" >&2; exit 1; }
kpriv() {  # one KiCad start on a fresh private copy of the pinned box template (harness/kicad_env.py run --;
  # JM 3.4 bullet 5, J's line 25, 11-17): every KiCad start of this script goes through it
  # The venv's python runs the helper, not the box's /usr/bin/python3, which is KiCad's Python: that one refuses a
  # start by the pack without kicad_step's mark (harness/kicad_guard.py; JUDGE_MERGED 2.1, coordinator 11-17 12:5x).
  local c py; c=$(readlink -f "$BOX/code/current" 2>/dev/null)
  [ -n "$c" ] && [ -f "$c/harness/kicad_env.py" ] || { echo "kpriv: no code/current/harness/kicad_env.py: KiCad not started (JM 3.4)" >&2; return 78; }
  py=$VPY; [ -x "$py" ] || py=python3
  PCBR_DATA=${PCBR_DATA:-$BOX/data} "$py" -B "$c/harness/kicad_env.py" run -- "$@"
}

marked() {  # helper script: run a command, then write its marker atomically
  [ -f "$BOX/run_marked.sh" ] && return
  cat > "$BOX/run_marked.sh" <<'EOF'
#!/usr/bin/env bash
m=$1; shift
"$@"; rc=$?
echo "rc=$rc t=$(date -u +%FT%TZ)" > "$m.tmp" && mv -f "$m.tmp" "$m"
exit $rc
EOF
}

detach() {  # detach <logname> <marker> <command...>
  local name=$1 marker=$2; shift 2
  marked
  mkdir -p "$BOX/logs" "$(dirname "$marker")"
  rm -f "$marker"
  setsid nohup bash "$BOX/run_marked.sh" "$marker" "$@" > "$BOX/logs/$name.log" 2>&1 < /dev/null &
  local pid=$!
  sleep 1
  if kill -0 "$pid" 2>/dev/null || [ -f "$marker" ]; then
    echo "started $name pid $pid log $BOX/logs/$name.log marker $marker"
  else
    die "$name did not start (log $BOX/logs/$name.log)"
  fi
}

marker_status() {  # marker_status <marker> <log>
  if [ -f "$1" ]; then echo "DONE $(cat "$1")"; tail -n 3 "$2" 2>/dev/null
  elif [ -f "$2" ]; then echo "RUNNING-or-DIED (no marker yet); last log line: $(tail -n 1 "$2")"
  else echo "NOT STARTED"; fi
}

resolve_queue() {
  local q=$1
  for c in "$q" "$BOX/code/current/baseline/$q" "$BOX/code/current/baseline/$q.json" \
           "$BOX/code/current/box/$q" "$BOX/code/current/box/$q.json"; do
    [ -f "$c" ] && { readlink -f "$c"; return; }
  done
  die "no queue $q"
}

case "$cmd" in
  install)
    [ -f "$BOX/install.sh" ] || die "no $BOX/install.sh (sync.ps1 uploads it)"
    detach install "$BOX/install/install.done" bash "$BOX/install.sh" ;;
  install-status)
    marker_status "$BOX/install/install.done" "$BOX/logs/install.log"
    [ -f "$BOX/install/summary.txt" ] && cat "$BOX/install/summary.txt" ;;
  unpack-code)
    a=$BOX/inbox/$(basename "$1"); [ -f "$a" ] || die "no $a"
    tag=$(basename "$a" .tar.xz); tag=${tag#code_}
    d=$BOX/code/$tag
    rm -rf "$d.tmp"; mkdir -p "$d.tmp"
    tar -xJf "$a" -C "$d.tmp" --no-same-owner || die "untar $a"
    [ -f "$d.tmp/PACKAGE.json" ] || die "no PACKAGE.json in $a"
    rm -rf "$d"; mv "$d.tmp" "$d"
    echo "unpacked $d"
    detach "build_$tag" "$d/BUILD.done" bash "$BOX/box.sh" build "$tag" ;;
  build)  # internal (detached by unpack-code): cargo build of code/TAG, frozen binary in bin/TAG
    tag=$1; d=$BOX/code/$tag
    cd "$d/router/rs" || exit 1
    cargo --version
    cargo build --release -j "$(env -u OMP_NUM_THREADS -u OMP_THREAD_LIMIT nproc)" --offline --target-dir "$BOX/build/$tag" || exit 1
    mkdir -p "$BOX/bin/$tag"
    cp -f "$BOX/build/$tag/release/pcbr" "$BOX/bin/$tag/pcbr"
    (cd "$BOX/bin/$tag" && sha256sum pcbr > pcbr.sha256)
    ln -sfn "$d" "$BOX/code/current"
    ln -sfn "$BOX/bin/$tag" "$BOX/bin/current"
    cat "$BOX/bin/$tag/pcbr.sha256"
    "$VPY" "$d/box/test_plat.py" || exit 2
    echo "build ok $tag" ;;
  build-status)
    tag=${1:-current}
    [ "$tag" = current ] && tag=$(basename "$(readlink -f "$BOX/code/current" 2>/dev/null || echo none)")
    marker_status "$BOX/code/$tag/BUILD.done" "$BOX/logs/build_$tag.log" ;;
  unpack-data)
    a=$BOX/inbox/$(basename "$1"); [ -f "$a" ] || die "no $a"
    mkdir -p "$PCBR_DATA"
    tar -xJf "$a" -C "$PCBR_DATA" --no-same-owner || die "untar $a"
    touch "$a.unpacked"
    echo "unpacked $(tar -tJf "$a" | wc -l) files into $PCBR_DATA" ;;
  has)
    f=$BOX/inbox/$(basename "$1")
    if [ -f "$f" ]; then echo "yes $(sha256sum "$f" | cut -d' ' -f1) $([ -f "$f.unpacked" ] && echo unpacked)"; else echo "no"; fi ;;
  partsums)
    shopt -s nullglob
    for p in "$BOX/inbox/$(basename "$1")".part[0-9][0-9][0-9]; do echo "$(basename "$p") $(stat -c %s "$p") $(sha256sum "$p" | cut -d' ' -f1)"; done ;;
  join)
    n=$(basename "$1"); want=$2
    shopt -s nullglob
    parts=("$BOX/inbox/$n".part[0-9][0-9][0-9])
    [ ${#parts[@]} -gt 0 ] || die "no parts of $n"
    cat "${parts[@]}" > "$BOX/inbox/$n.tmp"
    got=$(sha256sum "$BOX/inbox/$n.tmp" | cut -d' ' -f1)
    [ "$got" = "$want" ] || { rm -f "$BOX/inbox/$n.tmp"; die "sha256 mismatch for $n: $got"; }
    mv -f "$BOX/inbox/$n.tmp" "$BOX/inbox/$n"; rm -f "${parts[@]}"
    echo "joined $n $got" ;;
  sha)
    sha256sum "$1" ;;
  place-jar)  # inbox/freerouting-2.5.0.jar -> $PCBR_DATA/dl/freerouting/ (sha256 = the PC's file)
    j=$BOX/inbox/freerouting-2.5.0.jar; [ -f "$j" ] || die "no $j"
    [ "$(sha256sum "$j" | cut -d' ' -f1)" = f6f51bb02245e8e717f9359bd260cc9c5c0b1bc0acc8b7cb2cd5b8ffeb5de3c7 ] || die "jar sha256 differs from the PC's"
    mkdir -p "$PCBR_DATA/dl/freerouting" && cp -f "$j" "$PCBR_DATA/dl/freerouting/" && echo "jar placed in $PCBR_DATA/dl/freerouting/" ;;
  unpack-data-all)
    shopt -s nullglob
    n=0
    for a in "$BOX"/inbox/data_*.tar.xz; do
      [ -f "$a.unpacked" ] && continue
      mkdir -p "$PCBR_DATA"
      tar -xJf "$a" -C "$PCBR_DATA" --no-same-owner || die "untar $a"
      touch "$a.unpacked"; n=$((n+1)); echo "unpacked $(basename "$a")"
    done
    echo "data archives unpacked now: $n" ;;
  start)
    set_name=$1 q=$(resolve_queue "$2") workers=$3 threads=$4; shift 4
    [ -n "$q" ] || exit 1
    code=$(readlink -f "$BOX/code/current") || die "no code/current (unpack-code first)"
    pcbr=$(readlink -f "$BOX/bin/current/pcbr") || die "no bin/current/pcbr (build first)"
    "$VPY" "$code/box/run_set.py" start "$q" --set "$set_name" --pcbr "$pcbr" --workers "$workers" --threads "$threads" "$@" ;;
  start-exe)  # start-exe <set> <queue> <workers> <threads> <exe tag> [options]: code/current's python, another tag's pcbr
    set_name=$1 q=$(resolve_queue "$2") workers=$3 threads=$4 et=$5; shift 5
    [ -n "$q" ] || exit 1
    code=$(readlink -f "$BOX/code/current") || die "no code/current (unpack-code first)"
    pcbr=$BOX/bin/$et/pcbr; [ -x "$pcbr" ] || die "tag $et is not built"
    "$VPY" "$code/box/run_set.py" start "$q" --set "$set_name" --pcbr "$pcbr" --workers "$workers" --threads "$threads" "$@" ;;
  status|stop|tables)
    code=$(readlink -f "$BOX/code/current") || die "no code/current"
    "$VPY" "$code/box/run_set.py" "$cmd" --set "$1" ;;
  fr-start)
    set_name=$1 steps=$2 jobs=$3
    code=$(readlink -f "$BOX/code/current") || die "no code/current"
    out=$PCBR_DATA/runs/box/$set_name
    mkdir -p "$out"
    detach "fr_$set_name" "$out/FR_DONE" "$VPY" "$code/tools/run_queue.py" --steps "$steps" --jobs "$jobs" \
      --rows-dir "$out" --runs-root "$PCBR_DATA/runs" ;;
  use)  # use <tag>: code/current and bin/current -> that built tag
    t=$1; [ -x "$BOX/bin/$t/pcbr" ] && [ -d "$BOX/code/$t" ] || die "tag $t is not built"
    ln -sfn "$BOX/code/$t" "$BOX/code/current" && ln -sfn "$BOX/bin/$t" "$BOX/bin/current" && echo "current = $t" ;;
  escape-start)  # escape-start <set> <tag> <variant> <jobs> <boards dir under PCBR_DATA>: E's M4a set
    set_name=$1 t=$2 variant=$3 jobs=$4 brel=$5
    code=$BOX/code/$t; pcbr=$BOX/bin/$t/pcbr
    [ -x "$pcbr" ] || die "tag $t is not built"; [ -d "$PCBR_DATA/$brel" ] || die "no $PCBR_DATA/$brel"
    out=$PCBR_DATA/runs/box/$set_name
    mkdir -p "$out"
    detach "esc_$set_name" "$out/ESC_DONE" "$VPY" "$code/box/run_escape.py" --code "$code" --pcbr "$pcbr" \
      --boards "$PCBR_DATA/$brel" --out "$out" --variant "$variant" --jobs "$jobs" ;;
  escape-status)
    out=$PCBR_DATA/runs/box/$1
    marker_status "$out/ESC_DONE" "$BOX/logs/esc_$1.log"
    "$VPY" -c 'import json,sys; s=json.load(open(sys.argv[1])); print("done %d/%d, running %s" % (s["done"], s["total"], ", ".join("%s %.0fs" % (r["board"][:3], r["s"]) for r in s["running"])))' "$out/status.json" 2>/dev/null
    [ -f "$out/escape_runs.jsonl" ] && tail -n 3 "$out/escape_runs.jsonl" ;;
  prep-pw)  # prep-pw <work dir under PCBR_DATA> <workers> [steps]: PCBWorld's prep chain on all PCBench boards
    wrel=$1 workers=${2:-32} steps=${3:-0,1,2,3}
    code=$(readlink -f "$BOX/code/current") || die "no code/current"
    pw=$PCBR_DATA/src/pcbworld/PCBWorld-main; pcbs=$PCBR_DATA/src/pcbench/PCBench-main/PCBs
    [ -d "$pw" ] && [ -d "$pcbs" ] || die "no $pw or $pcbs (push them first)"
    mkdir -p "$PCBR_DATA/$wrel"
    detach "prep_$(basename "$wrel")" "$PCBR_DATA/$wrel/PREP_DONE" "$VPY" "$code/box/prep_pw.py" --pw "$pw" --pcbs "$pcbs" \
      --work "$PCBR_DATA/$wrel" --workers "$workers" --steps "$steps" ;;
  prep-status)
    w=$PCBR_DATA/$1
    marker_status "$w/PREP_DONE" "$BOX/logs/prep_$(basename "$1").log"
    [ -f "$w/prep_steps.jsonl" ] && cat "$w/prep_steps.jsonl"
    for d in v9 newdrc exacad_sorted; do [ -d "$w/$d" ] && echo "$d: $(ls "$w/$d" | wc -l) entries"; done ;;
  kdrc-start)  # kdrc-start <set> <dirs under PCBR_DATA> <runs>: long judge DRCs (run_kdrc.py), detached
    set_name=$1 drel=$2 runs=${3:-2}
    code=$(readlink -f "$BOX/code/current") || die "no code/current"
    [ -d "$PCBR_DATA/$drel" ] || die "no $PCBR_DATA/$drel"
    out=$PCBR_DATA/runs/box/$set_name
    mkdir -p "$out"
    detach "kdrc_$set_name" "$out/KDRC_DONE" "$VPY" "$code/box/run_kdrc.py" --dirs "$PCBR_DATA/$drel" --out "$out" --runs "$runs" ;;
  judge-start)  # judge-start <name> <request dir under PCBR_DATA> <tag> <jobs>: run_judge.py all (M6's option a), detached
    name=$1 rrel=$2 t=$3 jobs=${4:-16}
    code=$BOX/code/$t; pcbr=$BOX/bin/$t/pcbr
    [ -x "$pcbr" ] || die "tag $t is not built"; [ -f "$PCBR_DATA/$rrel/boards.json" ] || die "no $PCBR_DATA/$rrel/boards.json"
    out=$PCBR_DATA/runs/box/$name; mkdir -p "$out"
    detach "judge_$name" "$out/JUDGE_MARK" "$VPY" "$code/box/run_judge.py" all --req "$PCBR_DATA/$rrel" --out "$out" \
      --pcbr "$pcbr" --jobs "$jobs" ;;
  judge-status)
    out=$PCBR_DATA/runs/box/$1
    marker_status "$out/JUDGE_MARK" "$BOX/logs/judge_$1.log"
    [ -f "$out/runs.jsonl" ] && cut -c1-220 "$out/runs.jsonl"
    ps -eo etime,args | grep '[r]un_judge.py one' | grep "$out" | awk '{print $1, $NF}' ;;
  pair-start)  # pair-start <set> <tag> <boards> <jobs> <time_limit> <variant>...: B's pair_m5.py --no-judge, detached
    set_name=$1 t=$2 boards=$3 jobs=$4 tl=$5; shift 5
    code=$BOX/code/$t; pcbr=$BOX/bin/$t/pcbr
    [ -x "$pcbr" ] || die "tag $t is not built"
    out=$PCBR_DATA/runs/box/$set_name; mkdir -p "$out"
    vargs=(); for v in "$@"; do vargs+=(--variant "$v"); done
    detach "pair_$set_name" "$out/PAIR_MARK" env -C "$code" "$VPY" "$code/router/py/pair_m5.py" --set "$out" --boards "$boards" \
      --jobs "$jobs" "${vargs[@]}" --exe "$pcbr" --no-judge --time-limit "$tl" ;;
  pair-status)
    out=$PCBR_DATA/runs/box/$1
    marker_status "$out/PAIR_MARK" "$BOX/logs/pair_$1.log"
    echo "pcbr pair running: $(pgrep -fc "$out/" 2>/dev/null)" ;;
  kdrc-status)
    out=$PCBR_DATA/runs/box/$1
    marker_status "$out/KDRC_DONE" "$BOX/logs/kdrc_$1.log"
    [ -f "$out/kdrc_runs.jsonl" ] && cat "$out/kdrc_runs.jsonl"
    ps -eo etime,pcpu,args | grep '[k]icad-cli pcb drc' | grep "$out" | cut -c1-160 ;;
  drc-equiv)  # drc-equiv <name> [list.json]: drc_equiv.py run (judge DRC + refill on human boards), detached
    name=$1; code=$(readlink -f "$BOX/code/current") || die "no code/current"
    lst=${2:-$code/box/q_drc.json}; [ -f "$lst" ] || lst=$code/box/$2
    out=$PCBR_DATA/runs/box/$name
    mkdir -p "$out"
    detach "drc_$name" "$out/DRC_DONE" "$VPY" "$code/box/drc_equiv.py" run "$lst" "$out" ;;
  drc-status)
    out=$PCBR_DATA/runs/box/$1
    marker_status "$out/DRC_DONE" "$BOX/logs/drc_$1.log"
    grep '^{' "$BOX/logs/drc_$1.log" 2>/dev/null ;;
  fr-status)
    out=$PCBR_DATA/runs/box/$1
    marker_status "$out/FR_DONE" "$BOX/logs/fr_$1.log"
    for f in "$out"/fr_*_rows.jsonl; do [ -f "$f" ] && echo "$(basename "$f"): $(wc -l < "$f") rows"; done ;;
  pack)
    set_name=$1 mode=${2:-light}
    src=$PCBR_DATA/runs/box
    [ -d "$src/$set_name" ] || die "no set $set_name"
    mkdir -p "$BOX/outbox"
    out=$BOX/outbox/$set_name.tar.xz
    list=$BOX/tmp/pack_$set_name.list
    if [ "$mode" = full ]; then
      (cd "$src" && find "$set_name" -type f -print0) > "$list"
    elif [ "$mode" = nopkl ]; then
      (cd "$src" && find "$set_name" -type f ! -name '*.pkl' -print0) > "$list"
    elif [ "$mode" = rows ]; then  # rows, tables, census + small per-board json only (PC disk is short)
      (cd "$src" && { find "$set_name" -maxdepth 1 -type f -print0
        find "$set_name/boards" -maxdepth 2 -type f -size -200k \( -name row.json -o -name pipeline.json \
          -o -name stages.json -o -name lock_wait.json -o -name human_stats.json -o -name bare_stats.json \
          -o -name out_stats.json \) -print0 2>/dev/null; }) > "$list"
    else
      (cd "$src" && { find "$set_name" -maxdepth 1 -type f -print0
        find "$set_name/boards" -type f \( -name row.json -o -name pipeline.json -o -name stages.json \
          -o -name bench.log -o -name lock_wait.json -o -name human_stats.json -o -name bare_stats.json \
          -o -name '*.routes' -o -name board.pcbr -o -name out_stats.json -o -name plan.json \
          -o -name ingest_report.json -o -path '*/drc/drc.json' -o -path '*/ref/ref_stats.json' \) -print0 2>/dev/null; }) > "$list"
    fi
    tar -cJf "$out.tmp" -C "$src" --null -T "$list" || die "tar"
    mv -f "$out.tmp" "$out"
    echo "$(sha256sum "$out" | cut -d' ' -f1) $(stat -c %s "$out") $out" ;;
  check)
    echo "kicad-cli $(kpriv kicad-cli version 2>&1 | head -1); pcbnew $(kpriv timeout 60 /usr/bin/python3 -c 'import pcbnew; print(pcbnew.Version())' 2>&1 | tail -1)"
    echo "$(cargo --version 2>&1); venv $("$VPY" --version 2>&1); $(java -version 2>&1 | head -1)"
    echo "nproc $(env -u OMP_NUM_THREADS -u OMP_THREAD_LIMIT nproc); mem $(awk '/MemAvailable/ {printf "%.1f GB avail", $2/1048576}' /proc/meminfo); pids $(cat /sys/fs/cgroup/pids.current 2>/dev/null)/$(cat /sys/fs/cgroup/pids.max 2>/dev/null); disk $(df -h "$BOX" | awk 'NR==2 {print $4}') free"
    echo "code/current -> $(readlink -f "$BOX/code/current" 2>/dev/null || echo none); bin/current -> $(readlink -f "$BOX/bin/current" 2>/dev/null || echo none)"
    echo "drivers:"; pgrep -af '[r]un_set.py run' || echo "  none" ;;
  selftest)
    code=$(readlink -f "$BOX/code/current") || die "no code/current"
    "$VPY" "$code/box/test_plat.py" ;;
  *)
    sed -n '2,16p' "$0" ;;
esac
