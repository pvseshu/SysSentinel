#!/bin/bash
# Builds dist/SysSentinel-<chip>.dmg on a Mac (no Python needed to run the app inside it): bash build_mac.sh
set -euo pipefail
cd "$(dirname "$0")"
[ "$(uname)" = Darwin ] || { echo "This script runs on a Mac. On Windows use build.ps1."; exit 1; }

if [ ! -x venv/bin/python ]; then
    # The python3 that comes with Apple's tools is too old, so look for a newer one first.
    for py in python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
        command -v "$py" >/dev/null && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null && break
        py=""
    done
    [ -n "$py" ] || { echo "Python 3.10 or newer is needed to build. Get it from https://www.python.org/downloads/ and run this again."; exit 1; }
    "$py" -m venv venv
fi
venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements-dev.txt

rm -rf build/icon.iconset
venv/bin/python tools/make_icon.py build/icon.iconset
iconutil -c icns build/icon.iconset -o build/icon.icns

skip=()
for module in QtNetwork QtQml QtQuick QtOpenGL QtOpenGLWidgets QtTest QtSql QtXml QtDBus QtPrintSupport QtDesigner QtHelp QtUiTools; do
    skip+=(--exclude-module "PySide6.$module")
done
for module in tkinter unittest pydoc setuptools pip; do skip+=(--exclude-module "$module"); done
venv/bin/python -m PyInstaller --noconfirm --clean --windowed --name SysSentinel --icon "$PWD/build/icon.icns" \
    --osx-bundle-identifier io.github.pvseshu.syssentinel --add-data "$PWD/assets:assets" --add-data "$PWD/LICENSE:." --add-data "$PWD/THIRD-PARTY.md:." --specpath build --log-level WARN "${skip[@]}" app.py

version=$(venv/bin/python -c 'from monitor.about import VERSION; print(VERSION)')
plist=dist/SysSentinel.app/Contents/Info.plist
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $version" "$plist"
/usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $version" "$plist" 2>/dev/null || /usr/libexec/PlistBuddy -c "Set :CFBundleVersion $version" "$plist"
for folder in Desktop:NSDesktopFolder Documents:NSDocumentsFolder Downloads:NSDownloadsFolder "Photos library:NSPhotoLibrary" "removable drives:NSRemovableVolumes"; do
    /usr/libexec/PlistBuddy -c "Add :${folder#*:}UsageDescription string The disk space scan reads the names and sizes of files in your ${folder%%:*}. It never opens, changes or sends them." "$plist"
done
codesign --force --deep --sign - dist/SysSentinel.app       # the change above ends the first signature, and Apple chips insist on one

dmg="dist/SysSentinel-$(uname -m).dmg"
rm -rf build/dmg "$dmg"
mkdir build/dmg
cp -R dist/SysSentinel.app build/dmg/
ln -s /Applications build/dmg/Applications
hdiutil create -quiet -volname SysSentinel -srcfolder build/dmg -format UDZO "$dmg"
echo "$PWD/$dmg  $(du -h "$dmg" | cut -f1)"
