#!/bin/bash
# Makes the Mac download: dist/MixClip-<version>-mac.dmg, which opens to MixClip and an Applications folder to drag it to.
#
#   packaging/build-mac.sh            on a Mac with an Apple chip; needs the internet the first time
#
# Like build.py on Windows: Python itself, the packages in requirements.txt (without the test and build tools), FFmpeg,
# the three models, the screen, the engine and the licences, all inside MixClip.app. Downloads are kept in
# packaging/cache and checked against the checksums here. It stops if anything from this computer's user folder would go
# out with it, or if the finished app can't load its parts.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"; CACHE="$ROOT/packaging/cache/mac"; BUILD="$ROOT/packaging/build/mac"; APP="$BUILD/disk/MixClip.app"
IN="$APP/Contents/Resources"; VERSION="$(sed -n 's/^#define Version "\(.*\)"/\1/p' packaging/MixClip.iss)"
DMG="$ROOT/dist/MixClip-$VERSION-mac.dmg"
[ "$(uname -s)-$(uname -m)" = "Darwin-arm64" ] || { echo "Stopped: this needs a Mac with an Apple chip (PyTorch has no current version for Intel Macs)."; exit 1; }
[ -n "$VERSION" ] || { echo "Stopped: no version in packaging/MixClip.iss."; exit 1; }

PYTHON_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz"
PYTHON_SHA=608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255
FF="https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1"
FFMPEG_SHA=1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1
FFPROBE_SHA=6ef2df5f575042923a28537ab37adf936f28bf3e7b85de23a1447ed447ec1dbd
GPL_URL="https://raw.githubusercontent.com/FFmpeg/FFmpeg/n9.1/COPYING.GPLv3"
GPL_SHA=8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903
SKIP='^(pip|setuptools|pytest|iniconfig|pluggy|Pygments|hf-xet|av)=='   # as build.py: PyAV's FFmpeg is GPL, and MixClip never uses it

get() {   # get <file> <url> <sha256>
  local to="$CACHE/$1"
  if ! echo "$3  $to" | shasum -a 256 -c --status 2>/dev/null; then
    curl -fL --progress-bar -o "$to.part" "$2"
    echo "$3  $to.part" | shasum -a 256 -c --status || { rm -f "$to.part"; echo "Stopped: $1 isn't the file this was made with."; exit 1; }
    mv "$to.part" "$to"
  fi
}

echo "Downloads..."
mkdir -p "$CACHE/pip" "$ROOT/dist"
get python.tar.gz "$PYTHON_URL" $PYTHON_SHA
get ffmpeg.zip "$FF/ffmpeg.zip" $FFMPEG_SHA
get ffprobe.zip "$FF/ffprobe.zip" $FFPROBE_SHA
get COPYING.GPLv3 "$GPL_URL" $GPL_SHA

echo "Python..."
rm -rf "$BUILD"                                       # only ever this script's own output
mkdir -p "$APP/Contents/MacOS" "$IN/bin" "$IN/tools" "$IN/licenses/ffmpeg"
tar xzf "$CACHE/python.tar.gz" -C "$IN"
PY="$IN/python/bin/python3.12"; LIB="$IN/python/lib/python3.12"; SITE="$LIB/site-packages"
unset PYTHONPATH PYTHONHOME; export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1

echo "Packages..."
grep -Ev "$SKIP" requirements.txt > "$BUILD/packages.txt"
"$PY" -m pip install --quiet --disable-pip-version-check --no-deps --only-binary :all: --no-binary proxy_tools --no-compile \
  --cache-dir "$CACHE/pip" -r "$BUILD/packages.txt"   # proxy_tools comes as source only
"$PY" -m pip uninstall --quiet --yes --disable-pip-version-check setuptools 2>/dev/null || true

echo "The app, FFmpeg and the models..."
cp -R engine ui "$IN/"
cp tools/launch.pyw "$IN/tools/"
"$PY" tools/get_models.py
cp -R models "$IN/"
for t in ffmpeg ffprobe; do unzip -qo "$CACHE/$t.zip" $t -d "$IN/bin"; done

echo "Licences..."
cp THIRD_PARTY_NOTICES.md packaging/licenses/* "$IN/licenses/"
cp LICENSE "$IN/licenses/MixClip-LICENSE.txt"
cp "$CACHE/COPYING.GPLv3" "$IN/licenses/ffmpeg/LICENSE"
{ "$IN/bin/ffmpeg" -hide_banner -version; echo; echo "From $FF, unchanged. Source: https://github.com/FFmpeg/FFmpeg, tag n9.1"; } > "$IN/licenses/ffmpeg/README.txt"
{ echo "The Python packages inside MixClip, each with its licence. The licence texts are in"
  echo "python/lib/python3.12/site-packages/<package>.dist-info."; echo
  for m in "$SITE"/*.dist-info/METADATA; do
    awk '/^$/{exit} /^Name: /{n=$2} /^Version: /{v=$2} /^License-Expression: /{sub(/^[^:]*: /,"");e=$0} /^License: /{sub(/^[^:]*: /,"");l=$0}
         /^Classifier: License ::/{sub(/.* :: /,"");c=c (c?", ":"") $0} END{print n " " v ": " (e?e:c?c:l?l:"see its licence file")}' "$m"
  done | sort -f; } > "$IN/licenses/PACKAGES.txt"

echo "Leaving out what it doesn't need..."
rm -rf "$IN/python/include" "$IN/python/share" "$LIB"/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,turtle.py} "$LIB"/config-3.12-* \
  "$SITE"/torch/{include,test,share} "$SITE"/pip "$SITE"/pip-*.dist-info "$IN"/python/lib/{tcl*,tk*,itcl*,thread*,libtcl*,libtk*,pkgconfig}
find "$SITE" -type d -name tests -not -path "$SITE/numpy/*" -prune -exec rm -rf {} +
find "$IN" \( -name __pycache__ -o -name .DS_Store -o -name '*.part' \) -prune -exec rm -rf {} +
mv "$PY" "$APP/Contents/MacOS/python"                 # beside the app's own program, so the window and the Dock say MixClip
rm -rf "$IN/python/bin"

ICONS="$BUILD/MixClip.iconset"; mkdir -p "$ICONS"
for s in 16 32 128 256; do sips -z $s $s ui/icon.png --out "$ICONS/icon_${s}x${s}.png" >/dev/null; done
for s in 16 128; do sips -z $((s * 2)) $((s * 2)) ui/icon.png --out "$ICONS/icon_${s}x${s}@2x.png" >/dev/null; done
iconutil -c icns "$ICONS" -o "$IN/MixClip.icns"

cat > "$APP/Contents/MacOS/MixClip" <<'L'
#!/bin/bash
# Runs MixClip's window on the Python inside the app, and nothing from any other Python on this Mac. Nothing is ever
# written inside the app: that would break its seal, and macOS would refuse to open it.
HERE="$(cd "$(dirname "$0")" && pwd)"; IN="$HERE/../Resources"; IN="$(cd "$IN" && pwd)"
unset PYTHONPATH PYTHONSTARTUP
export PYTHONHOME="$IN/python" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 NUMBA_CACHE_DIR="$HOME/Library/Caches/MixClip"
exec "$HERE/python" -X utf8 "$IN/tools/launch.pyw" "$@"
L
chmod +x "$APP/Contents/MacOS/MixClip"

echo "Compiling..."
run() { env -i HOME="$BUILD/home" TMPDIR="${TMPDIR:-/tmp}" PATH=/usr/bin:/bin PYTHONHOME="$IN/python" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 NUMBA_CACHE_DIR="$BUILD/home/numba" "$@"; }
mkdir -p "$BUILD/home"
run "$APP/Contents/MacOS/python" -m compileall -q -j 0 -s "$APP/Contents/Resources" --invalidation-mode unchecked-hash "$LIB" "$IN/engine" >/dev/null || true   # a few packages carry files for other Pythons

# the oldest macOS that every program and library inside will run on
MINOS="$(find "$APP" -type f \( -name '*.so' -o -name '*.dylib' -o -perm +111 \) -print0 | xargs -0 -n 50 otool -l 2>/dev/null \
  | awk '/LC_BUILD_VERSION/{b=1} /LC_VERSION_MIN_MACOSX/{o=1} b&&$1=="minos"{print $2;b=0} o&&$1=="version"{print $2;o=0}' | sort -t. -k1,1n -k2,2n | tail -1)"
cat > "$APP/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>MixClip</string>
<key>CFBundleDisplayName</key><string>MixClip</string>
<key>CFBundleIdentifier</key><string>io.github.gonzo-bit.mixclip</string>
<key>CFBundleExecutable</key><string>MixClip</string>
<key>CFBundleIconFile</key><string>MixClip</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$VERSION</string>
<key>CFBundleVersion</key><string>$VERSION</string>
<key>LSApplicationCategoryType</key><string>public.app-category.video</string>
<key>LSMinimumSystemVersion</key><string>$MINOS</string>
<key>LSArchitecturePriority</key><array><string>arm64</string></array>
<key>NSHighResolutionCapable</key><true/>
<key>NSMicrophoneUsageDescription</key><string>MixClip records your voice when you add a voiceover to a clip.</string>
<key>NSDesktopFolderUsageDescription</key><string>MixClip reads the videos you add, and keeps a set's files beside its video.</string>
<key>NSDocumentsFolderUsageDescription</key><string>MixClip reads the videos you add, and keeps a set's files beside its video.</string>
<key>NSDownloadsFolderUsageDescription</key><string>MixClip reads the videos you add, and keeps a set's files beside its video.</string>
<key>NSRemovableVolumesUsageDescription</key><string>MixClip reads the videos you add, and keeps a set's files beside its video.</string>
</dict></plist>
P

echo "Checking for anything personal..."
if grep -rlIF "/Users/$(id -un)/" "$APP" | head -20 | grep .; then echo "Stopped: this computer's user folder is named in the files above."; exit 1; fi
if grep -rlF "/Users/$(id -un)/" --include='*.pyc' "$APP" | head -20 | grep .; then echo "Stopped: this computer's user folder is named in the files above."; exit 1; fi

echo "Getting a test set ready with the finished app..."   # a minute of kicks with a break in it: beats, people, moments, the screen
mkdir -p "$BUILD/home/Library/Application Support/MixClip"
echo '{"songs": {"auto": false}}' > "$BUILD/home/Library/Application Support/MixClip/settings.json"
"$IN/bin/ffmpeg" -nostdin -v error -y -f lavfi -i testsrc=s=320x180:r=30:d=60 \
  -f lavfi -i "aevalsrc='if(between(t,22.5,37.5),0.05,0.8)*sin(2*PI*55*t)*exp(-12*mod(t,0.46875))+0.02*random(0)':s=48000:d=60" \
  -c:v libx264 -preset ultrafast -c:a aac "$BUILD/home/test.mp4"
run PYTHONPATH="$IN/engine" "$APP/Contents/MacOS/python" -X utf8 -m mixclip add "$BUILD/home/test.mp4" > "$BUILD/test.log" 2>&1 \
  && ! grep -qE "Note:|failed" "$BUILD/test.log" || { tail -30 "$BUILD/test.log"; echo "Stopped: the finished app can't get a set ready."; exit 1; }
sed -n 's/^/  /p' "$BUILD/home/test.mixclip/moments.txt"

echo "Sealing and packing..."
codesign --force --sign - "$APP"                      # a seal, not a name: see the README for what macOS says about that
codesign --verify --deep --strict "$APP"
ln -s /Applications "$BUILD/disk/Applications"
rm -f "$DMG"
hdiutil create -quiet -volname MixClip -srcfolder "$BUILD/disk" -fs HFS+ -format ULFO "$DMG"
echo "Ready: $DMG ($(du -h "$DMG" | cut -f1 | tr -d ' '); the app is $(du -sh "$APP" | cut -f1 | tr -d ' '), for macOS $MINOS or newer)"
