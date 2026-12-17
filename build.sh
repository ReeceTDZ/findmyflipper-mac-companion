#!/bin/bash
set -euo pipefail

root="$(cd "$(dirname "$0")" && pwd)"
destination="${1:-$root/dist}"
mkdir -p "$destination"
destination="$(cd "$destination" && pwd)"
if [[ -e "$destination/FindMyFlipper.app" ]]; then
    printf 'Choose a destination without an existing FindMyFlipper.app.\n' >&2
    exit 1
fi

staging="$(mktemp -d "${TMPDIR:-/tmp}/findmyflipper-build.XXXXXX")"
trap 'rm -rf "$staging"' EXIT
mkdir -p "$staging/source"
cp -R "$root/Package.swift" "$root/Sources" "$root/Tests" "$staging/source/"
cd "$staging/source"
swift build -c release -Xswiftc -gnone -Xswiftc -file-prefix-map -Xswiftc "$staging=."
built="$(swift build -c release --show-bin-path)"

app="$staging/FindMyFlipper.app"
resources="$app/Contents/Resources"
backend="$resources/Backend"
mkdir -p "$backend" "$app/Contents/MacOS"
cp "$built/FindMyFlipperMac" "$app/Contents/MacOS/"
ditto "$built/FindMyFlipperMac_FindMyFlipperMac.bundle" "$resources/FindMyFlipperMac_FindMyFlipperMac.bundle"
cp "$root/packaging/Info.plist" "$app/Contents/"
cp "$root/LICENSE" "$root/THIRD_PARTY_NOTICES.md" "$resources/"
clang -mmacosx-version-min=14.0 -framework Foundation "$root/Backend/native/apple_device.m" -o "$backend/native-apple-auth"
rsync -a --exclude '__pycache__/' --exclude '*.pyc' "$root/Backend/findmy_gateway/" "$backend/findmy_gateway/"

art="$staging/source/Sources/FindMyFlipperMac/Resources/Assets.xcassets/FlipperZero.imageset/flipper-zero.png"
cp "$art" "$resources/flipper-zero.png"
icons="$staging/App.iconset"
mkdir "$icons"
for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$art" --out "$icons/icon_${size}x${size}.png" >/dev/null
    sips -z "$((size * 2))" "$((size * 2))" "$art" --out "$icons/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$icons" -o "$resources/FindMyFlipper.icns"

export UV_PYTHON_INSTALL_DIR="$staging/python-install"
export UV_CACHE_DIR="$staging/uv-cache"
uv python install 3.12.14 --no-bin
python_path="$(uv python find --managed-python 3.12.14)"
python_root="$(cd "$(dirname "$python_path")/.." && pwd)"
ditto "$python_root" "$backend/runtime"
sed '/^pytest/d' "$root/Backend/requirements.txt" > "$staging/runtime-requirements.txt"
uv pip install --python "$backend/runtime/bin/python3" --target "$backend/runtime/lib/python3.12/site-packages" -r "$staging/runtime-requirements.txt"
find "$backend" -name '*.pyc' -type f -delete
find "$backend" -name '__pycache__' -type d -empty -delete

xattr -cr "$app"
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict "$app"
ditto "$app" "$destination/FindMyFlipper.app"
codesign --verify --deep --strict "$destination/FindMyFlipper.app"
printf 'Built %s\n' "$destination/FindMyFlipper.app"
