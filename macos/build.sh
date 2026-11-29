#!/bin/zsh
set -euo pipefail
repo="${0:A:h:h}"
app="${1:-$repo/build/AI Connectivity Lab.app}"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>org.connectkit.gemini-antigravity</string>
<key>CFBundleName</key><string>AI Connectivity Lab</string>
<key>CFBundleDisplayName</key><string>AI Connectivity Lab</string>
<key>LSApplicationCategoryType</key><string>public.app-category.developer-tools</string>
<key>CFBundleExecutable</key><string>Connect</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.4.0</string>
<key>CFBundleVersion</key><string>4</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
sdk="${SDKROOT:-$(/usr/bin/xcode-select -p)/SDKs/MacOSX.sdk}"
if [[ ! -d "$sdk" ]]; then sdk="$(/usr/bin/xcrun --sdk macosx --show-sdk-path)"; fi
/usr/bin/swiftc -sdk "$sdk" -O -swift-version 5 -parse-as-library -target "$(uname -m)-apple-macosx13.0" "$repo/macos/Connect.swift" "$repo/macos/CustomChecks.swift" -o "$app/Contents/MacOS/Connect"
resources="$app/Contents/Resources"
cp "$repo/probes.py" "$resources/"
mkdir -p "$resources/ai_connectivity_lab"
cp "$repo/ai_connectivity_lab/"*.py "$resources/ai_connectivity_lab/"
/usr/bin/codesign --force --sign - "$app"
/usr/bin/codesign --verify --deep --strict "$app"
"$app/Contents/MacOS/Connect" --self-test
