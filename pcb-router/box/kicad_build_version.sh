#!/bin/bash
# Build one KiCad release beside the judge's 9.0.8, for harness/kicad_versions.py (user 12-08).
#   bash box/kicad_build_version.sh 10.0.6
# Same build as install.sh route 3 (the upstream tag from gitlab.com/kicad/code/kicad, i18n on, QA off), but installed to
# /opt/kicad/<ver>, so /usr/local's 9.0.8 (the judge) is untouched. Writes /opt/kicad/<ver>/bin/kpython: the system
# python3 with this version's pcbnew first on its path (PCB_KICAD_PY for this version).
# Run only while no arm runs (compiling beside a scored run with wall-clock limits is not allowed); it starts no KiCad
# program (no config dirs are made); tools/kicad_bump/bump.py does the KiCad starts, through kicad_env.py run --.
set -euo pipefail
VER=${1:?usage: kicad_build_version.sh <version>}
[[ "$VER" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "not a release version: $VER"; exit 2; }
BOX=${BOX:-/root/pcbr}
PREFIX=/opt/kicad/$VER
SRC=$BOX/build/kicad-src-$VER
BLD=$BOX/build/kicad-build-$VER
TGZ=$BOX/dl/kicad/kicad-$VER.tar.gz
LOG=$BOX/install/kicad_$VER
mkdir -p "$BOX/dl/kicad" "$LOG" "$BOX/build"
if [ -x "$PREFIX/bin/kicad-cli" ] && [ -x "$PREFIX/bin/kpython" ]; then echo "already built: $PREFIX"; exit 0; fi
ncpu() { env -u OMP_NUM_THREADS -u OMP_THREAD_LIMIT nproc; }

# build deps: install.sh route 3's list (they are already there on a box that built 9.0.8), plus what KiCad 10 added
# (12-08 box run: SPNAV, Poppler; cmake stops without them)
apt-get install -y -q --no-install-recommends cmake ninja-build pkg-config build-essential swig python3-dev gettext \
    python3-wxgtk4.0 libwxgtk3.2-dev libwxgtk-webview3.2-dev libgtk-3-dev libcairo2-dev libglu1-mesa-dev \
    libgl1-mesa-dev mesa-common-dev libglew-dev libglm-dev libx11-dev libbz2-dev libssl-dev libzstd-dev zlib1g-dev \
    libcurl4-openssl-dev libgit2-dev libsecret-1-dev libboost-all-dev libngspice0-dev ngspice-dev \
    libocct-modeling-algorithms-dev libocct-modeling-data-dev libocct-data-exchange-dev libocct-visualization-dev \
    libocct-foundation-dev libocct-ocaf-dev unixodbc-dev libnng-dev libprotobuf-dev protobuf-compiler \
    shared-mime-info libfontconfig-dev libharfbuzz-dev libfreetype-dev \
    libspnav-dev libpoppler-dev libpoppler-cpp-dev libpoppler-glib-dev > "$LOG/apt.txt" 2>&1 \
  || { tail -n 30 "$LOG/apt.txt"; exit 1; }

[ -s "$TGZ" ] || curl -fsSL "https://gitlab.com/kicad/code/kicad/-/archive/$VER/kicad-$VER.tar.gz" -o "$TGZ.part"
[ -s "$TGZ" ] || mv "$TGZ.part" "$TGZ"
if [ ! -f "$SRC/.pcbr_extracted" ]; then
  [ -d "$SRC" ] && mv "$SRC" "$SRC.old.$(date +%s)"
  mkdir -p "$SRC" && tar -xzf "$TGZ" -C "$SRC" --strip-components=1 && touch "$SRC/.pcbr_extracted"
fi
grep -qs "\"$VER\"" "$SRC/cmake/KiCadVersion.cmake" "$SRC/CMakeModules/KiCadVersion.cmake" \
  || { echo "tag tarball is not $VER"; exit 1; }
cmake -S "$SRC" -B "$BLD" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG" \
    -DCMAKE_C_FLAGS_RELEASE="-O2 -DNDEBUG" -DCMAKE_INSTALL_PREFIX="$PREFIX" -DCMAKE_INSTALL_RPATH="$PREFIX/lib" \
    -DKICAD_SCRIPTING_WXPYTHON=ON -DKICAD_BUILD_I18N=ON -DKICAD_BUILD_QA_TESTS=OFF -DKICAD_SPICE_QA=OFF \
    -DKICAD_INSTALL_DEMOS=OFF -DKICAD_USE_CMAKE_FINDPROTOBUF=ON > "$LOG/cmake.txt" 2>&1 \
  || { tail -n 40 "$LOG/cmake.txt"; exit 1; }
nice -n 10 ninja -C "$BLD" -j "$(ncpu)" > "$LOG/ninja.txt" 2>&1 || { tail -n 60 "$LOG/ninja.txt"; exit 1; }
ninja -C "$BLD" install > "$LOG/ninja_install.txt" 2>&1 || { tail -n 30 "$LOG/ninja_install.txt"; exit 1; }
cp -f "$BLD/install_manifest.txt" "$LOG/install_manifest.txt"

PCBNEW_DIR=$(dirname "$(grep -m1 '/pcbnew\.py$' "$LOG/install_manifest.txt")")
[ -n "$PCBNEW_DIR" ] || { echo "no pcbnew.py in the install manifest (a KiCad without SWIG pcbnew: KiCad 11+)"; exit 3; }
cat > "$PREFIX/bin/kpython" <<EOF
#!/bin/sh
# KiCad $VER's pcbnew on the system python3 (box/kicad_build_version.sh)
PYTHONPATH="$PCBNEW_DIR\${PYTHONPATH:+:\$PYTHONPATH}"
LD_LIBRARY_PATH="$PREFIX/lib\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}"
export PYTHONPATH LD_LIBRARY_PATH
exec /usr/bin/python3 "\$@"
EOF
chmod +x "$PREFIX/bin/kpython"
{ echo "version=$VER prefix=$PREFIX pcbnew=$PCBNEW_DIR"; sha256sum "$TGZ"; } > "$LOG/route.txt"
echo "built: $PREFIX (py $PREFIX/bin/kpython, cli $PREFIX/bin/kicad-cli)"
