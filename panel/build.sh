#!/bin/sh
# Build AI Panel.app into ~/Applications (ad-hoc signed; runs only on this Mac).
set -e; cd "$(dirname "$0")"
APP="${APP:-$HOME/Applications/AI Panel.app}"; mkdir -p "$APP/Contents/MacOS"
swiftc -O -swift-version 5 AIPanel.swift -o "$APP/Contents/MacOS/AIPanel"
cat > "$APP/Contents/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>io.github.abc3-mac.aipanel</string>
<key>CFBundleName</key><string>AI Panel</string>
<key>CFBundleExecutable</key><string>AIPanel</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>LSUIElement</key><true/>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
P
codesign --force --sign - "$APP" && echo "built $APP"
