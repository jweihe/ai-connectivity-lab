#!/bin/zsh
set -euo pipefail

repo="${0:A:h:h}"
app="${1:-$repo/build/AI Connectivity Lab.app}"
app="${app:A}"
contents="$app/Contents"
plist="$contents/Info.plist"

version=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$plist")
arch=$(/usr/bin/lipo -archs "$contents/MacOS/Connect")
arch="${arch// /-}"
image="${2:-$repo/build/AIConnectivityLab-$version-macos-$arch.dmg}"
image="${image:A}"
/usr/bin/codesign --verify --deep --strict "$app"

staging=$(/usr/bin/mktemp -d)
mountpoint="$staging/volume"
mounted=false
cleanup() {
    if $mounted; then
        /usr/bin/hdiutil detach "$mountpoint" -quiet || return
    fi
    /bin/rm -r -- "$staging"
}
trap cleanup EXIT
/bin/mkdir "$mountpoint"

app_kib=$(/usr/bin/du -sk "$app" | /usr/bin/cut -f1)
image_kib=$((app_kib + app_kib / 8 + 16384))
/usr/bin/hdiutil create -quiet -size "${image_kib}k" -fs HFS+ \
    -volname 'AI Connectivity Lab' "$staging/writable.dmg"
/usr/bin/hdiutil attach -quiet -nobrowse -noautoopen -mountpoint "$mountpoint" "$staging/writable.dmg"
mounted=true
/usr/bin/ditto --norsrc --noqtn --noacl "$app" "$mountpoint/AI Connectivity Lab.app"
/bin/ln -s /Applications "$mountpoint/Applications"
/usr/bin/codesign --verify --deep --strict "$mountpoint/AI Connectivity Lab.app"
/usr/bin/hdiutil detach -quiet "$mountpoint"
mounted=false

/usr/bin/hdiutil convert -quiet "$staging/writable.dmg" -format UDZO -o "$staging/release.dmg"
/usr/bin/hdiutil verify -quiet "$staging/release.dmg"
/bin/mv "$staging/release.dmg" "$image"
print -r -- "$image"
