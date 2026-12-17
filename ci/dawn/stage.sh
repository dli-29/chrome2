#!/bin/bash
# stage.sh   (one job of the staged build of QtWebEngineCore with WebGPU: use_dawn=true)
# Everything lives in $ROOT (a fixed path outside the checkout: ninja rebuilds all if a path or an mtime changes).
# The workflow unpacks the newest saved $ROOT before this script and packs it after. Each run:
#   1. first run only: the $SRC_VERSION source, the Qt $VERSION of the published engine (Homebrew's bottles by digest), a venv
#   2. patches (ci/dawn/patches), configure (first run), the outer targets that the inner ninja needs
#   3. the risky objects first (Dawn's Metal backend, the GPU service, Blink's WebGPU), then the whole library
#   4. when no step is left (at the start of a job, or in a job with 150 minutes to spare): link, install to
#      $ROOT/out, pack the frameworks to $ROOT/dawn-engine-core.tar.gz
# Output "status": running (more to do, the next job goes on) | done | failed (the state is saved too) | empty
# (nothing worth a save: the setup failed, or the saved state came back dirty and must not replace a good one).
# T0 = the job's start (epoch seconds). The first run stops ninja after 100 minutes of the job, to prove on
# the real tree that the next job goes on where this one stopped; later runs get 285 of the job's 350 minutes.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ROOT=${ROOT:-/Users/runner/work/dawn}
SRC=$ROOT/src; BUILD=$ROOT/build; QT=$ROOT/sdk; OUT=$ROOT/out; LOGS=$ROOT/logs
ENGINE=$ROOT/engine/chrome2-engine; INNER=$BUILD/src/core/Release/arm64
VERSION=6.11.2
SRC_VERSION=6.11.3
TARGETS="QtWebEngineCore convert_dict"
RISKY='^obj/(third_party/dawn/src/dawn/(native|platform)|gpu/command_buffer/service|gpu/ipc/service|third_party/blink/renderer/modules/webgpu)/.*\.o$'
mkdir -p "$ROOT" "$LOGS"
export PATH="$ROOT/venv/bin:$PATH" NINJA="$ROOT/venv/bin/ninja"

state=""
trap 'echo "status=$state" >> "$GITHUB_OUTPUT"' EXIT
group() { echo "::group::$1"; }
fetch() { curl -fsSL --retry 3 -o "$2" "$1"; echo "$3  $2" | shasum -a 256 -c; }
remaining() {
  local last
  last=$("$NINJA" -C "$INNER" -n "$@" | tail -1)
  case $last in
    *"no work to do"*) echo 0 ;;
    *"Regenerating ninja files"*) echo "the ninja files are out of date: no count" >&2; return 1 ;;
    "["*) echo "$last" | sed -E 's|^\[[0-9]+/([0-9]+)\].*|\1|' ;;
    *) echo "unexpected ninja answer: $last" >&2; return 1 ;;
  esac
}
build() {
  local name=$1 result; shift
  result=$(NODEJS_EXECUTABLE="$(command -v node)" bash "$here/run_ninja.sh" "$INNER" "$deadline" "$LOGS/ninja-$stamp-$name.log" "$@")
  echo "ninja ($name): $result"; tail -3 "$LOGS/ninja-$stamp-$name.log"
  if [ "$result" = failed ]; then
    { echo '### Build errors'; echo '```'; grep -A 40 '^FAILED:' "$LOGS/ninja-$stamp-$name.log" | head -400; echo '```'; } >> "$GITHUB_STEP_SUMMARY"
    grep -A 40 '^FAILED:' "$LOGS/ninja-$stamp-$name.log" | head -400
    tail -5 "$LOGS/ninja-$stamp-$name.log"
    count
    exit 1
  fi
  [ "$result" = done ]
}
count() {
  local n
  n=$(remaining $TARGETS) || exit 1
  echo "$n" > "$ROOT/REMAINING"
  echo "ninja steps left: $n"
}
link() {
  group "Link and install"
  cmake --build "$BUILD"
  cmake --install "$BUILD"
  echo "::endgroup::"
  local core="$OUT/lib/QtWebEngineCore.framework/Versions/A/QtWebEngineCore"
  otool -L "$core"; otool -l "$core" | grep -A 3 -E 'LC_BUILD_VERSION|LC_RPATH' | grep -E 'minos|path' || true
  strings -a "$core" | grep -c lazy_clear_resource_on_first_use
  (cd "$OUT" && find . -type f | sort) > "$LOGS/installed-files.txt"; wc -l "$LOGS/installed-files.txt"
  tar -czf "$ROOT/dawn-engine-core.tar.gz" -C "$OUT" .
  state=done
}

stamp=$(date +%Y%m%d-%H%M%S)
if [ -e "$ROOT/REMAINING" ]; then minutes=285; else minutes=100; fi
deadline=$((T0 + minutes * 60))
df -h / | tail -1

if [ ! -e "$ROOT/.fetched" ]; then
  group "Source"
  mkdir -p "$ROOT/dl" "$SRC"
  fetch "https://download.qt.io/official_releases/qt/6.11/$SRC_VERSION/submodules/qtwebengine-everywhere-src-$SRC_VERSION.tar.xz" \
    "$ROOT/dl/src.tar.xz" 4f4701b4976d90571e67557f2c12cbfee8c64ecc8295430236921cae2f9f43ca
  tar -xJf "$ROOT/dl/src.tar.xz" -C "$SRC" --strip-components=1
  if grep -q kWebGPUService "$SRC/src/core/web_engine_context.cpp"; then
    echo "::error::this source turns the WebGPU service off at run time"; exit 1
  fi
  echo "::endgroup::"

  group "Qt $VERSION (the bottles of the published engine) and the engine's own libraries"
  mkdir -p "$ROOT/engine" "$QT/Cellar/qt/$VERSION"
  fetch "https://github.com/dli-29/chrome2/releases/download/engine-qt$VERSION-arm64/chrome2-engine-arm64-$VERSION-b6.tar.gz" \
    "$ROOT/dl/engine.tar.gz" e7a34d476a45a0ec55733ce9133336221568d0f1926028590dfc02d561a8f399
  tar -xzf "$ROOT/dl/engine.tar.gz" -C "$ROOT/engine"
  test -f "$ENGINE/lib/libicuuc.78.dylib"
  while read -r name sha; do
    curl -fsSL --retry 3 -H 'Authorization: Bearer QQ==' -o "$ROOT/dl/$name.tar.gz" "https://ghcr.io/v2/homebrew/core/$name/blobs/sha256:$sha"
    echo "$sha  $ROOT/dl/$name.tar.gz" | shasum -a 256 -c
    tar -xzf "$ROOT/dl/$name.tar.gz" -C "$QT/Cellar/qt/$VERSION" --strip-components=2
  done <<'EOF'
qtbase 915107dff86161df385ff082f795e8fdb81c66e8b91d0dc4cee268b9988d0121
qtdeclarative 1fe4b9a56a769fafe8baa95d9ad022c68594fcc2f1026d5c7ee079c319d3c35c
qtsvg 0933d3315651fb72c797d77d5b7b5292b653a96dfdb101fde57471c0b53a0c7c
qtpositioning 2945271934446644a7d5d34c10f84725eb605422656cea43cc3c3da513185313
qtwebchannel d4c73037c6147cbe7cf9e7743b22f06f0a04a01823e69685daaeb6b94d95f983
EOF
  for d in bin include lib share; do ln -s "Cellar/qt/$VERSION/$d" "$QT/$d"; done
  chmod -R u+w "$QT"
  grep -rIl '@@HOMEBREW_' "$QT/Cellar" | tr '\n' '\0' | xargs -0 sed -i '' -E \
    "s|@@HOMEBREW_CELLAR@@/[^/]+/[^/ \"]+|$QT|g; s|@@HOMEBREW_PREFIX@@/opt/[^/]+|$QT|g; s|@@HOMEBREW_PREFIX@@|$QT|g"
  /usr/bin/python3 "$here/relocate_qt.py" "$QT" "$ENGINE/lib" | tee "$LOGS/relocate.log"
  if [ "$(grep -c '^UNRESOLVED' "$LOGS/relocate.log")" != 3 ]; then echo "::warning::relocate_qt.py: 3 unresolved names were expected"; fi
  if grep -rIl '@@HOMEBREW_' "$QT/Cellar" | head -5 | grep .; then echo "::error::Homebrew placeholders are left"; exit 1; fi
  rm -rf "$ROOT/dl"
  echo "::endgroup::"

  group "Tools"
  python3 -m venv "$ROOT/venv"
  "$ROOT/venv/bin/pip" install --quiet html5lib==1.1 cmake==4.5.1 ninja==1.13.2
  "$ROOT/venv/bin/python3" -c 'import html5lib, sys; print(sys.version)'
  for tool in moc rcc uic; do "$QT/share/qt/libexec/$tool" -v; done
  "$QT/bin/qtpaths6" --install-prefix || echo "::warning::qtpaths6 does not run"
  xcrun metal --version
  cmake --version | head -1; "$NINJA" --version; node --version
  echo "::endgroup::"
  touch "$ROOT/.fetched"
fi

group "Patches"
bash "$here/apply_patches.sh" "$SRC" "$here/patches" "$ROOT/orig"
patches=$(cat "$here"/patches/*.patch | shasum -a 256 | cut -d' ' -f1)
echo "::endgroup::"

if [ ! -e "$ROOT/.configured" ]; then
  group "Configure"
  NINJAFLAGS=-j3 cmake -G Ninja -S "$SRC" -B "$BUILD" \
    -DCMAKE_PREFIX_PATH="$QT" -DCMAKE_INSTALL_PREFIX="$QT" -DCMAKE_STAGING_PREFIX="$OUT" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_FIND_FRAMEWORK=FIRST -DBUILD_TESTING=OFF \
    -DCMAKE_OSX_DEPLOYMENT_TARGET=14.0 -DQT_NO_APPLE_SDK_AND_XCODE_CHECK=ON \
    -DPython3_EXECUTABLE="$ROOT/venv/bin/python3" -DNinja_EXECUTABLE="$NINJA" \
    -DFEATURE_qtwebengine_build=ON -DFEATURE_qtpdf_build=OFF -DFEATURE_webenginedriver=OFF \
    -DFEATURE_qtwebengine_widgets_build=OFF -DFEATURE_qtwebengine_quick_build=OFF \
    -DFEATURE_webengine_proprietary_codecs=ON -DFEATURE_webengine_kerberos=ON \
    -DFEATURE_webengine_native_spellchecker=ON -DFEATURE_webengine_printing_and_pdf=ON \
    -DFEATURE_webengine_geolocation=ON -DFEATURE_webengine_webchannel=ON \
    -DQT_GENERATE_SBOM=OFF 2>&1 | tee "$LOGS/configure.log"
  if grep -E "won't be built|will not be built" "$LOGS/configure.log"; then echo "::error::configure left a part out"; exit 1; fi
  echo "::endgroup::"
  touch "$ROOT/.configured"
fi

group "The outer targets that the inner ninja needs (gn, gn gen, synced headers)"
cmake --build "$BUILD" --target run_core_NinjaReady WebEngineCore_sync_headers
args=$(find "$BUILD/src/core" -name args.gn | head -1)
grep -E '^ *(use_dawn|skia_use_dawn|skia_use_metal)' "$args"
grep -q '^ *use_dawn=true' "$args"
find "$BUILD" -name 'qtwebenginecore-config*.h' -print0 | xargs -0 grep -h '^#define QT_FEATURE_' \
  | grep -v webenginedriver | LC_ALL=C sort -u > "$LOGS/features.txt"
diff "$here/features.txt" "$LOGS/features.txt"
"$NINJA" -C "$INNER" build.ninja
echo "::endgroup::"

if [ ! -e "$ROOT/.sdk-mtimes" ]; then
  n=$(find "$BUILD" -name '*.gch' | wc -l | tr -d ' ')
  echo "Xcode's headers have one fixed mtime from now on: $n precompiled headers of the old mtimes go, and what uses them"
  find "$BUILD" -name '*.gch' -delete
  rm -f "$ROOT/REMAINING"; touch "$ROOT/.sdk-mtimes"
fi
left=$(remaining $TARGETS)
echo "ninja steps left: $left (the job before left: $(cat "$ROOT/REMAINING" 2>/dev/null || echo none))"
if [ -e "$ROOT/REMAINING" ] && [ "$(cat "$ROOT/PATCHES" 2>/dev/null)" = "$patches" ] \
   && [ "$left" -gt $(( $(cat "$ROOT/REMAINING") + 300 )) ]; then
  echo "::error::the saved state came back dirty: ninja wants to do more than was left"
  "$NINJA" -C "$INNER" -n -d explain $TARGETS 2>&1 | grep 'ninja explain' | head -40
  exit 1
fi
echo "$patches" > "$ROOT/PATCHES"
state=failed

if [ "$left" = 0 ]; then
  echo 0 > "$ROOT/REMAINING"
  link
  exit 0
fi

risky=$("$NINJA" -C "$INNER" -t inputs QtWebEngineCore | grep -E "$RISKY" || true)
echo "risky objects: $(echo "$risky" | grep -c . || true)"
if [ -n "$risky" ]; then build risky $risky || true; fi
if [ "$(date +%s)" -lt "$deadline" ]; then build all $TARGETS || true; fi
count
du -sh "$SRC" "$BUILD" "$QT" 2>/dev/null || true; df -h / | tail -1
state=running
if [ "$(cat "$ROOT/REMAINING")" = 0 ] && [ "$(date +%s)" -lt $((T0 + 200 * 60)) ]; then state=failed; link; fi
