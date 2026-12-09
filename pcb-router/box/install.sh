#!/usr/bin/env bash
# box/install.sh: set up an Ubuntu 22.04 / 24.04 container (run as root) for the pcbr benchmark sets.
# Idempotent: every step checks what is already there. Owner: G.
#
#   bash install.sh            (box.sh install runs it detached, marker $BOX/install/install.done)
#
# Pins, matching the Windows PC:
#   KiCad 9.0.8 exactly (kicad-cli + the pcbnew module of the system python3). Route 1: the KiCad
#     PPA ppa:kicad/kicad-9.0-releases with `apt-get install kicad=<9.0.8 version>` and apt-mark hold.
#     Route 2 (9.0.8 no longer the PPA's current version): the same PPA's published 9.0.8 .deb,
#     looked up through the Launchpad API (getPublishedBinaries) and installed with apt.
#     Route 3 (the PPA deleted the superseded 9.0.8 files, as on 2026-11-14): the upstream 9.0.8
#     tag built from source with the PPA package's Build-Depends, installed to /usr/local.
#     Anything else (no exact 9.0.8) stops the script: DRC differs between versions.
#   Rust 1.99.0 (cargo 1.99.0 on the PC), rustup minimal profile, CARGO_HOME/RUSTUP_HOME under $BOX.
#   Python venv with the PC venv's `pip freeze` (Python 3.12.10 there): system python3.12 on
#     24.04; on 22.04, or with PCBR_PY_FETCH=uv, CPython 3.12.10 through uv (PyPI) is used.
#   Java for Freerouting 2.5.0: openjdk-25-jre-headless if apt has it (PC: Temurin 25.0.4), else 21.
#     The jar is not downloaded: sync.ps1 copies the PC's file to $PCBR_DATA/dl/freerouting/.
#   KiCad libraries are NOT installed (--no-install-recommends): the PC has no global fp-lib-table
#     either, so library-dependent DRC checks see the same state.
# Everything user-level lives under $BOX (default /root/pcbr): env.sh, venv, rustup, cargo, pip
# cache, XDG config/cache (KiCad's settings), TMPDIR. cleanup.sh deletes $BOX.
set -uo pipefail
BOX=${PCBR_BOX:-/root/pcbr}
KICAD_VER=9.0.8
RUST_VER=1.99.0
PY_VER=3.12.10
JAR_SHA=f6f51bb02245e8e717f9359bd260cc9c5c0b1bc0acc8b7cb2cd5b8ffeb5de3c7
PPA=kicad/kicad-9.0-releases
# the PC's KiCad: language "Default" on a zh-CN Windows -> Chinese DRC descriptions (pipeline.py parses
# net names out of them); kicad_env() sets LC_ALL / LANG to this for every KiCad process
KICAD_LANG=${PCBR_KICAD_LANG-zh_CN.UTF-8}
FAIL=()
note() { echo "[install $(date -u +%H:%M:%S)] $*"; }
fail() { echo "[install] FAIL: $*"; FAIL+=("$*"); }
# JM 3.4 bullet 5 (J's lines 25 and 29; coordinator 11-17 01:58, 02:4x): every KiCad start of this script goes through
# kpriv, on a fresh private copy of the pinned box template. The template comes with the judge code package
# (code/current/box/kcfg_templates/box_first_908); harness/kicad_env.py run -- checks its listing hash and makes the
# copy. pinned_gate runs before the first KiCad start: with no code package, or no pinned template in it, the script
# starts no KiCad and stops. Never root's ~/.config/kicad or env.sh's shared XDG config.
kpriv() {
  # The venv's python runs the helper, not the box's /usr/bin/python3, which is KiCad's Python: that one refuses a
  # start by the pack without kicad_step's mark (harness/kicad_guard.py; JUDGE_MERGED 2.1, coordinator 11-17 12:5x).
  # Before the venv exists (a first install) python3, which has no guard yet then, runs it.
  local c py; c=$(readlink -f "$BOX/code/current" 2>/dev/null)
  [ -n "$c" ] && [ -f "$c/harness/kicad_env.py" ] || { echo "kpriv: no code/current/harness/kicad_env.py: KiCad not started (JM 3.4)" >&2; return 78; }
  py=$BOX/venv/bin/python; [ -x "$py" ] || py=python3
  PCBR_DATA=${PCBR_DATA:-$BOX/data} "$py" -B "$c/harness/kicad_env.py" run -- "$@"
}
pyj() {  # python for the script's own json reading: the venv's, else (a first install, no guard yet) python3
  if [ -x "$BOX/venv/bin/python" ]; then "$BOX/venv/bin/python" "$@"; else python3 "$@"; fi
}
pinned_gate() {
  # no KiCad start: kicad_env.py run -- true makes the private copy (the template's hash checked) and runs `true`
  kpriv true && return 0
  echo "[install] no pinned template, KiCad not started"
  exit 78
}

[ "$(id -u)" = 0 ] || { echo "run as root"; exit 2; }
[ "$(uname -m)" = x86_64 ] || { echo "x86_64 only (got $(uname -m))"; exit 2; }
. /etc/os-release
case "${VERSION_ID:-}" in 22.04|24.04) ;; *) echo "Ubuntu 22.04 or 24.04 expected (got ${PRETTY_NAME:-?})"; exit 2 ;; esac
CODENAME=${VERSION_CODENAME:-}

mkdir -p "$BOX"/{install,logs,inbox,outbox,code,bin,build,dl,tmp,cache/pip,xdg/config,xdg/cache,xdg/data,xdg/state,data/dl/freerouting}
[ -f "$BOX/.pcbr_box" ] || echo "pcbr benchmark box root, created $(date -u +%FT%TZ) by install.sh; cleanup.sh deletes this tree" > "$BOX/.pcbr_box"

# ---------------------------------------------------------------- env.sh (sourced by box.sh)
cat > "$BOX/env.sh" <<EOF
# written by install.sh; everything of ours lives under \$PCBR_BOX
export PCBR_BOX=$BOX
export PCBR_DATA=$BOX/data
export CARGO_HOME=$BOX/cargo
export RUSTUP_HOME=$BOX/rustup
export PATH=$BOX/cargo/bin:\$PATH
export PIP_CACHE_DIR=$BOX/cache/pip
export XDG_CONFIG_HOME=$BOX/xdg/config
export XDG_CACHE_HOME=$BOX/xdg/cache
export XDG_DATA_HOME=$BOX/xdg/data
export XDG_STATE_HOME=$BOX/xdg/state
export TMPDIR=$BOX/tmp
export LANG=C.UTF-8
export LC_ALL=C.UTF-8
export OPENBLAS_NUM_THREADS=1
export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export PCBR_VENV=$BOX/venv
export PCB_KICAD_LANG=$KICAD_LANG
ulimit -n "\$(ulimit -Hn)" 2>/dev/null || true
EOF
. "$BOX/env.sh"

# ---------------------------------------------------------------- apt base
export DEBIAN_FRONTEND=noninteractive
APT_STAMP=$BOX/install/apt_base.ok
if [ ! -f "$APT_STAMP" ]; then
  note "apt base packages"
  apt-get update -q || fail "apt-get update"
  apt-get install -y -q --no-install-recommends ca-certificates curl gnupg software-properties-common \
      xz-utils tar git python3 python3-venv python3-pip build-essential procps psmisc util-linux file \
      && touch "$APT_STAMP" || fail "apt base packages"
fi

# ---------------------------------------------------------------- KiCad 9.0.8
kicad_ok() {
  command -v kicad-cli >/dev/null 2>&1 || return 1
  local v; v=$(kpriv kicad-cli version 2>/dev/null | head -1)
  [[ "$v" =~ ^9\.0\.8([^0-9]|$) ]] || return 1
  kpriv timeout 120 /usr/bin/python3 -c 'import pcbnew,sys; v=pcbnew.Version(); print(v); sys.exit(0 if v.startswith("9.0.8") else 1)' >/dev/null 2>&1 || return 1
  if [ "$(command -v kicad-cli)" = /usr/local/bin/kicad-cli ] && [ -n "$KICAD_LANG" ]; then
    [ -f "/usr/local/share/kicad/internat/${KICAD_LANG%%.*}/kicad.mo" ] || return 1  # route 3 built without i18n
  fi
}
ncpu() { env -u OMP_NUM_THREADS -u OMP_THREAD_LIMIT nproc; }  # nproc obeys OMP_NUM_THREADS=1 of env.sh

# Route 3: the upstream 9.0.8 tag (gitlab.com/kicad/code/kicad), built like the PPA package (its
# Build-Depends from the PPA's .dsc; docs, translations and QA off) and installed to /usr/local, so
# kicad-cli is on PATH and pcbnew in the system python3 as with the .deb. The cmake install manifest
# is kept in $BOX/install/kicad_install_manifest.txt.
build_kicad_source() {
  local src=$BOX/build/kicad-src bld=$BOX/build/kicad-build tgz=$BOX/dl/kicad/kicad-$KICAD_VER.tar.gz
  apt-get install -y -q --no-install-recommends cmake ninja-build pkg-config build-essential swig python3-dev gettext \
      python3-wxgtk4.0 libwxgtk3.2-dev libwxgtk-webview3.2-dev libgtk-3-dev libcairo2-dev libglu1-mesa-dev \
      libgl1-mesa-dev mesa-common-dev libglew-dev libglm-dev libx11-dev libbz2-dev libssl-dev libzstd-dev zlib1g-dev \
      libcurl4-openssl-dev libgit2-dev libsecret-1-dev libboost-all-dev libngspice0-dev ngspice-dev \
      libocct-modeling-algorithms-dev libocct-modeling-data-dev libocct-data-exchange-dev libocct-visualization-dev \
      libocct-foundation-dev libocct-ocaf-dev unixodbc-dev libnng-dev libprotobuf-dev protobuf-compiler \
      shared-mime-info libfontconfig-dev libharfbuzz-dev libfreetype-dev || { echo "build deps"; return 1; }
  mkdir -p "$BOX/dl/kicad"
  [ -s "$tgz" ] || curl -fsSL "https://gitlab.com/kicad/code/kicad/-/archive/$KICAD_VER/kicad-$KICAD_VER.tar.gz" -o "$tgz" \
    || { rm -f "$tgz"; echo "download"; return 1; }
  if [ ! -f "$src/.pcbr_extracted" ]; then  # extracted once: fresh mtimes would make ninja rebuild everything
    rm -rf "$src" "$bld" && mkdir -p "$src" && tar -xzf "$tgz" -C "$src" --strip-components=1 && touch "$src/.pcbr_extracted" || return 1
  fi
  grep -qs "\"$KICAD_VER\"" "$src/cmake/KiCadVersion.cmake" "$src/CMakeModules/KiCadVersion.cmake" \
    || { echo "tag tarball is not $KICAD_VER"; return 1; }
  # translations ON: the PC's KiCad writes its DRC descriptions in its UI language (zh_CN), and
  # pipeline.py reads net names out of them (_drc_nets); kicad_env() gives KiCad LC_ALL=$PCB_KICAD_LANG
  cmake -S "$src" -B "$bld" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG" \
      -DCMAKE_C_FLAGS_RELEASE="-O2 -DNDEBUG" -DCMAKE_INSTALL_PREFIX=/usr/local -DKICAD_SCRIPTING_WXPYTHON=ON \
      -DKICAD_BUILD_I18N=ON -DKICAD_BUILD_QA_TESTS=OFF -DKICAD_SPICE_QA=OFF -DKICAD_INSTALL_DEMOS=OFF \
      -DKICAD_USE_CMAKE_FINDPROTOBUF=ON \
      > "$BOX/install/kicad_cmake.txt" 2>&1 || { tail -n 40 "$BOX/install/kicad_cmake.txt"; return 1; }
  note "KiCad $KICAD_VER: ninja -j $(ncpu) (about 15-30 min)"
  ninja -C "$bld" -j "$(ncpu)" > "$BOX/install/kicad_ninja.txt" 2>&1 || { tail -n 60 "$BOX/install/kicad_ninja.txt"; return 1; }
  ninja -C "$bld" install > "$BOX/install/kicad_ninja_install.txt" 2>&1 || { tail -n 30 "$BOX/install/kicad_ninja_install.txt"; return 1; }
  cp -f "$bld/install_manifest.txt" "$BOX/install/kicad_install_manifest.txt"
  ldconfig
  if ! kpriv /usr/bin/python3 -c 'import pcbnew' >/dev/null 2>&1; then
    # pcbnew.py outside sys.path (Debian's posix_local scheme): a .pth in /usr/local's dist-packages
    local pd sp
    pd=$(dirname "$(grep -m1 '/pcbnew\.py$' "$BOX/install/kicad_install_manifest.txt")")
    sp=$(kpriv /usr/bin/python3 -c 'import sys; print([p for p in sys.path if p.startswith("/usr/local/lib/python3") and p.endswith("dist-packages")][0])')
    [ -n "$pd" ] && [ -n "$sp" ] && mkdir -p "$sp" && echo "$pd" > "$sp/zz_kicad_pcbr.pth" && echo "$sp/zz_kicad_pcbr.pth" >> "$BOX/install/kicad_install_manifest.txt"
  fi
  { echo "route=source build of the upstream tag $KICAD_VER (gitlab.com/kicad/code/kicad), cmake Release -O2, prefix /usr/local"
    sha256sum "$tgz"; echo "install manifest: $BOX/install/kicad_install_manifest.txt ($(wc -l < "$BOX/install/kicad_install_manifest.txt") files)"; } \
    > "$BOX/install/kicad_route.txt"
  return 0
}

# the pinned box template from the code package, before the first KiCad start (J's line 29)
pinned_gate
if kicad_ok; then
  note "KiCad already 9.0.8"
else
  note "KiCad: adding ppa:$PPA"
  if ! grep -rqs "kicad-9.0-releases" /etc/apt/sources.list.d/; then
    add-apt-repository -y "ppa:$PPA" || fail "add-apt-repository ppa:$PPA"
  fi
  apt-get update -q || true
  VER=$(apt-cache madison kicad 2>/dev/null | awk -F'|' '{gsub(/ /,"",$2); print $2}' \
        | grep -E '^([0-9]+:)?9\.0\.8([-~+]|$)' | head -1)
  if [ -n "$VER" ]; then
    note "KiCad route 1: apt kicad=$VER (PPA)"
    apt-get install -y -q --no-install-recommends --allow-downgrades "kicad=$VER" \
      && echo "route=ppa:$PPA apt kicad=$VER" > "$BOX/install/kicad_route.txt" || fail "apt install kicad=$VER"
  else
    note "KiCad route 2: 9.0.8 is not the PPA's current version; looking up the published 9.0.8 .deb (Launchpad API)"
    mkdir -p "$BOX/dl/kicad"
    API="https://api.launchpad.net/1.0/~kicad/+archive/ubuntu/kicad-9.0-releases"
    DAS="https://api.launchpad.net/1.0/ubuntu/$CODENAME/amd64"
    curl -fsSL "$API?ws.op=getPublishedBinaries&binary_name=kicad&exact_match=true&distro_arch_series=$DAS&ws.size=300" \
         -o "$BOX/dl/kicad/published.json" || fail "Launchpad getPublishedBinaries"
    SELF=$(pyj - "$BOX/dl/kicad/published.json" <<'PY'
import json, re, sys
d = json.load(open(sys.argv[1]))
for e in d.get("entries", []):
    v = e.get("binary_package_version", "")
    if re.match(r"^([0-9]+:)?9\.0\.8([-~+]|$)", v):
        print(e["self_link"], v)
        break
PY
)
    DEB=""
    if [ -n "$SELF" ]; then
      # binaryFileUrls is a devel-API operation; superseded binaries lose their files once removed
      LINK=${SELF%% *}; V=${SELF##* }
      URLS=$(curl -fsSL "${LINK/\/1.0\//\/devel\/}?ws.op=binaryFileUrls" | pyj -c 'import json,sys; [print(u) for u in json.load(sys.stdin)]' 2>/dev/null)
      for u in $URLS; do
        case "$u" in *.deb) f="$BOX/dl/kicad/$(basename "$u")"; [ -s "$f" ] || curl -fsSL "$u" -o "$f" && DEB="$DEB $f";; esac
      done
    fi
    if [ -n "$DEB" ]; then
      note "installing $DEB"
      apt-get install -y -q --no-install-recommends --allow-downgrades $DEB \
        && { echo "route=launchpad published binary kicad $V ($LINK)"; sha256sum $DEB; } > "$BOX/install/kicad_route.txt" \
        || fail "apt install $DEB (missing same-version dependencies? see the log)"
      apt-mark hold kicad >/dev/null 2>&1 || true
    else
      note "KiCad route 3: no 9.0.8 .deb left in ppa:$PPA (superseded binaries are deleted); building the upstream 9.0.8 tag"
      build_kicad_source || fail "KiCad $KICAD_VER source build (see the log)"
    fi
  fi
  kicad_ok || fail "KiCad after install is not exactly $KICAD_VER: $(kpriv kicad-cli version 2>&1 | head -1)"
fi
# KiCad's UI language = the PC's (its DRC descriptions are parsed): the locale must exist for wx
if [ -n "$KICAD_LANG" ]; then
  if ! locale -a 2>/dev/null | grep -qix "${KICAD_LANG%%.*}.utf8"; then
    note "locale $KICAD_LANG"
    apt-get install -y -q --no-install-recommends locales && locale-gen "$KICAD_LANG" || fail "locale-gen $KICAD_LANG"
  fi
  MO=""
  for m in "/usr/local/share/kicad/internat/${KICAD_LANG%%.*}/kicad.mo" "/usr/share/kicad/internat/${KICAD_LANG%%.*}/kicad.mo" \
           "/usr/share/locale/${KICAD_LANG%%.*}/LC_MESSAGES/kicad.mo"; do [ -f "$m" ] && MO=$m; done
  [ -n "$MO" ] || fail "no KiCad ${KICAD_LANG%%.*} translation installed"
fi
# a first KiCad start and the headless pcbnew check, each on a private config (kpriv; env.sh's shared XDG config
# is not warmed or used any more: JM 3.4 bullet 5, J's line 25)
if command -v kicad-cli >/dev/null 2>&1; then
  kpriv timeout 120 kicad-cli version > "$BOX/install/kicad_version.txt" 2>&1 || true
  kpriv timeout 180 /usr/bin/python3 - > "$BOX/install/pcbnew_smoke.txt" 2>&1 <<'PY' || fail "headless pcbnew smoke test (see $BOX/install/pcbnew_smoke.txt)"
import os, sys, tempfile
os.environ.pop("DISPLAY", None)
import pcbnew
b = pcbnew.NewBoard(os.path.join(tempfile.mkdtemp(), "smoke.kicad_pcb"))
t = pcbnew.PCB_TRACK(b)
t.SetStart(pcbnew.VECTOR2I(0, 0)); t.SetEnd(pcbnew.VECTOR2I(1000000, 0)); t.SetWidth(200000)
b.Add(t)
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
p = os.path.join(tempfile.mkdtemp(), "smoke.kicad_pcb")
pcbnew.SaveBoard(p, b)
print("pcbnew", pcbnew.Version(), "python", sys.version.split()[0], "saved", os.path.getsize(p), "bytes")
PY
fi

# ---------------------------------------------------------------- Rust 1.99.0
if "$CARGO_HOME/bin/cargo" --version 2>/dev/null | grep -q "^cargo $RUST_VER "; then
  note "Rust already $RUST_VER"
else
  note "Rust $RUST_VER (rustup, minimal profile)"
  curl --proto '=https' --tlsv1.2 -fsSL https://sh.rustup.rs -o "$BOX/dl/rustup-init.sh" || fail "download rustup-init"
  sh "$BOX/dl/rustup-init.sh" -y --no-modify-path --profile minimal --default-toolchain "$RUST_VER" || fail "rustup-init"
  "$CARGO_HOME/bin/rustup" default "$RUST_VER" >/dev/null 2>&1 || true
  "$CARGO_HOME/bin/cargo" --version 2>/dev/null | grep -q "^cargo $RUST_VER " || fail "cargo is not $RUST_VER"
fi

# ---------------------------------------------------------------- Python venv (PC venv pins)
cat > "$BOX/install/requirements.txt" <<'EOF'
contourpy==1.4.0
cycler==0.12.1
fonttools==4.68.0
kiwisolver==1.5.1
matplotlib==3.11.2
networkx==3.7
numpy==2.5.4
packaging==26.3
pillow==13.0.0
pyparsing==3.3.3
python-dateutil==4.0.0
scipy==1.18.1
shapely==2.2.0
tzdata==2026.6
EOF
PYBIN=""
if [ "${PCBR_PY_FETCH:-}" != uv ] && command -v python3.12 >/dev/null 2>&1; then
  PYBIN=$(command -v python3.12)
elif [ "${PCBR_PY_FETCH:-}" = uv ] || [ "${VERSION_ID}" = 22.04 ]; then
  note "CPython $PY_VER through uv (PyPI)"
  [ -x "$BOX/uvboot/bin/uv" ] || { python3 -m venv "$BOX/uvboot" && "$BOX/uvboot/bin/pip" install -q uv; } || fail "uv bootstrap"
  UV_PYTHON_INSTALL_DIR=$BOX/pythons "$BOX/uvboot/bin/uv" python install "$PY_VER" || fail "uv python install $PY_VER"
  PYBIN=$(UV_PYTHON_INSTALL_DIR=$BOX/pythons "$BOX/uvboot/bin/uv" python find "$PY_VER" 2>/dev/null)
fi
if [ -z "$PYBIN" ]; then
  fail "no Python 3.12 (Ubuntu 24.04 has it; on 22.04 the script fetches $PY_VER through uv)"
else
  if [ ! -x "$BOX/venv/bin/python" ] || ! "$BOX/venv/bin/python" -c 'import sys; sys.exit(0 if sys.version_info[:2]==(3,12) else 1)'; then
    rm -rf "$BOX/venv"
    "$PYBIN" -m venv "$BOX/venv" || fail "venv"
  fi
  if ! cmp -s <("$BOX/venv/bin/python" -m pip freeze 2>/dev/null | sort) <(sort "$BOX/install/requirements.txt"); then
    note "pip install (exact pins, wheels only, no extra deps)"
    "$BOX/venv/bin/python" -m pip install -q --no-deps --only-binary=:all: -r "$BOX/install/requirements.txt" || fail "pip install"
  fi
  "$BOX/venv/bin/python" -m pip check > "$BOX/install/pip_check.txt" 2>&1 || fail "pip check (see $BOX/install/pip_check.txt)"
  diff <("$BOX/venv/bin/python" -m pip freeze | sort) <(sort "$BOX/install/requirements.txt") > "$BOX/install/pip_diff.txt" \
    || fail "venv freeze differs from the PC's (see $BOX/install/pip_diff.txt)"
fi

# ---------------------------------------------------------------- KiCad launch guard (JUDGE_MERGED 2.1)
# "A KiCad launch in the pack that does not go through kicad_step.run raises a named error before any KiCad process
# starts" (coordinator 11-17 12:5x on J's line 34): harness/kicad_guard.py goes into the venv's site-packages (an
# audit hook in every venv process, also scripts that never import kicad_env) and into the site-packages of KiCad's
# own Python, /usr/bin/python3 (its start check: a start by the pack without kicad_step's mark exits 77, named).
c=$(readlink -f "$BOX/code/current" 2>/dev/null)
if [ -n "$c" ] && [ -f "$c/harness/kicad_guard.py" ] && [ -x "$BOX/venv/bin/python" ]; then
  "$BOX/venv/bin/python" "$c/harness/kicad_guard.py" install > "$BOX/install/kicad_guard_venv.json" || fail "kicad_guard install (venv)"
  ksp=$(kpriv /usr/bin/python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])' 2>/dev/null | tail -n 1)
  if [ -n "$ksp" ]; then
    "$BOX/venv/bin/python" "$c/harness/kicad_guard.py" install --kicad-python --site "$ksp" > "$BOX/install/kicad_guard_kpy.json" \
      || fail "kicad_guard install (KiCad's Python, $ksp)"
    "$BOX/venv/bin/python" "$c/harness/kicad_guard.py" check --site "$ksp" >> "$BOX/install/kicad_guard_kpy.json" || fail "kicad_guard check ($ksp)"
  else
    fail "kicad_guard: KiCad's Python site-packages not found"
  fi
  "$BOX/venv/bin/python" "$c/harness/kicad_guard.py" check >> "$BOX/install/kicad_guard_venv.json" || fail "kicad_guard check (venv)"
else
  fail "kicad_guard not installed (no code/current/harness/kicad_guard.py or no venv)"
fi

# ---------------------------------------------------------------- Java + Freerouting jar
if ! command -v java >/dev/null 2>&1; then
  if apt-cache show openjdk-25-jre-headless >/dev/null 2>&1; then JPKG=openjdk-25-jre-headless; else JPKG=openjdk-21-jre-headless; fi
  note "Java: $JPKG"
  apt-get install -y -q --no-install-recommends "$JPKG" || fail "apt install $JPKG"
fi
JAR=$PCBR_DATA/dl/freerouting/freerouting-2.5.0.jar
if [ -f "$JAR" ]; then
  [ "$(sha256sum "$JAR" | cut -d' ' -f1)" = "$JAR_SHA" ] && JARST="ok (sha256 = PC's)" || { JARST="SHA MISMATCH"; fail "freerouting jar sha256"; }
else
  JARST="missing (sync.ps1 -Action push -Jar copies the PC's jar; needed only for the Freerouting queue)"
fi

# ---------------------------------------------------------------- limits and summary
PIDS_MAX=$(cat /sys/fs/cgroup/pids.max 2>/dev/null || cat /sys/fs/cgroup/pids/pids.max 2>/dev/null || echo "?")
PIDS_CUR=$(cat /sys/fs/cgroup/pids.current 2>/dev/null || cat /sys/fs/cgroup/pids/pids.current 2>/dev/null || echo "?")
MEM_MAX=$(cat /sys/fs/cgroup/memory.max 2>/dev/null || cat /sys/fs/cgroup/memory/memory.limit_in_bytes 2>/dev/null || echo "?")
CPU_MAX=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo "?")
{
  echo "pcbr box install summary $(date -u +%FT%TZ)"
  echo "host        $(hostname)  $PRETTY_NAME  kernel $(uname -r)"
  echo "cpu         $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2- | sed 's/^ //')  nproc $(ncpu)  cgroup cpu.max $CPU_MAX"
  echo "memory      $(awk '/MemTotal/ {printf "%.1f GB", $2/1048576}' /proc/meminfo) total, cgroup memory.max $MEM_MAX"
  echo "pids        pids.max $PIDS_MAX  pids.current $PIDS_CUR  ulimit -u $(ulimit -u)  ulimit -n $(ulimit -n) (hard $(ulimit -Hn))"
  echo "disk        $(df -h "$BOX" | awk 'NR==2 {print $4 " free of " $2 " on " $6}')   /dev/shm $(df -h /dev/shm 2>/dev/null | awk 'NR==2 {print $2}')"
  echo "kicad       $(kpriv kicad-cli version 2>&1 | head -1)  pcbnew $(kpriv timeout 60 /usr/bin/python3 -c 'import pcbnew; print(pcbnew.Version())' 2>/dev/null)  ($(cat "$BOX/install/kicad_route.txt" 2>/dev/null | head -1 || echo 'route: preinstalled'))"
  echo "kicad lang  ${KICAD_LANG:-system} (locale $(locale -a 2>/dev/null | grep -ix "${KICAD_LANG%%.*}.utf8" || echo missing))"
  echo "kicad py    $(kpriv /usr/bin/python3 --version 2>&1)  fp-lib-table: $([ -f "$XDG_CONFIG_HOME/kicad/9.0/fp-lib-table" ] && echo present || echo none)"
  echo "rust        $("$CARGO_HOME/bin/cargo" --version 2>&1)  $("$CARGO_HOME/bin/rustc" --version 2>&1)"
  echo "venv        $("$BOX/venv/bin/python" --version 2>&1)  pins: $([ -s "$BOX/install/pip_diff.txt" ] && echo DIFF || echo identical to the PC)"
  echo "java        $(java -version 2>&1 | head -1)"
  echo "freerouting $JARST"
  if [ ${#FAIL[@]} -eq 0 ]; then echo "RESULT ok"; else printf 'RESULT FAIL: %s\n' "${FAIL[@]}"; fi
} | tee "$BOX/install/summary.txt"
if [ ${#FAIL[@]} -eq 0 ]; then
  date -u +%FT%TZ > "$BOX/install/install.ok"
  exit 0
fi
rm -f "$BOX/install/install.ok"
exit 1
