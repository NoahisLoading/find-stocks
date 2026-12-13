#!/usr/bin/env bash
# Baut die native macOS-App find-stocks (AppKit + WKWebView).
#   bash mac/build.sh            -> mac/build/FindStocks.app
#   bash mac/build.sh --install  -> zusätzlich nach ~/Applications/FindStocks.app kopieren
# Den Hintergrunddienst (Docker-Container find_stocks) startet `bash run.sh` (README, Mac-App mit Docker).
set -euo pipefail

MAC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$MAC_DIR/.." && pwd)"
APP="$MAC_DIR/build/FindStocks.app"
ICON_SRC="$PROJECT_DIR/find_stocks/web/static/icon-512.png"
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' "$PROJECT_DIR/pyproject.toml" | head -1)"

if [[ "$(uname -s)" != Darwin ]]; then
    echo "Diese App kann nur auf macOS erstellt werden." >&2
    exit 1
fi
if [[ $# -gt 1 || ( $# -eq 1 && "$1" != --install ) ]]; then
    echo "Verwendung: bash mac/build.sh [--install]" >&2
    exit 2
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
TMP="$(mktemp -d -t find-stocks-app)"
trap 'rm -rf "$TMP"' EXIT

xcrun swiftc -swift-version 5 -O -framework Cocoa -framework WebKit \
    -target "$(uname -m)-apple-macosx12.0" \
    "$MAC_DIR/FindStocks.swift" -o "$APP/Contents/MacOS/FindStocks"

# Dock-Icon aus dem Web-Icon
ICONSET="$TMP/AppIcon.iconset"
mkdir -p "$ICONSET"
for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$ICON_SRC" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
    double=$((size * 2))
    if [[ $double -le 512 ]]; then
        sips -z "$double" "$double" "$ICON_SRC" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
    fi
done
cp "$ICON_SRC" "$ICONSET/icon_512x512@2x.png"  # 512 px als Notlösung für 1024
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDisplayName</key><string>find-stocks</string>
    <key>CFBundleName</key><string>find-stocks</string>
    <key>CFBundleExecutable</key><string>FindStocks</string>
    <key>CFBundleIdentifier</key><string>de.noahwollmann.find-stocks</string>
    <key>CFBundleIconFile</key><string>AppIcon</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>${VERSION:-0.1.0}</string>
    <key>CFBundleVersion</key><string>${VERSION:-0.1.0}</string>
    <key>LSMinimumSystemVersion</key><string>12.0</string>
    <key>LSApplicationCategoryType</key><string>public.app-category.finance</string>
    <key>NSHighResolutionCapable</key><true/>
    <key>NSAppTransportSecurity</key>
    <dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict>
</plist>
PLIST

printf '%s\n' "$PROJECT_DIR" > "$APP/Contents/Resources/project-path.txt"
plutil -lint "$APP/Contents/Info.plist" >/dev/null
codesign --force --sign - "$APP"
codesign --verify --strict "$APP"

if [[ "${1:-}" == --install ]]; then
    INSTALL_DIR="$HOME/Applications"
    mkdir -p "$INSTALL_DIR"
    rm -rf "$INSTALL_DIR/FindStocks.app"
    ditto "$APP" "$INSTALL_DIR/FindStocks.app"
    echo "Installiert: $INSTALL_DIR/FindStocks.app"
else
    echo "Erstellt: $APP"
fi
