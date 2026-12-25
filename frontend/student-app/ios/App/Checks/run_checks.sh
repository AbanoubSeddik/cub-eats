#!/bin/sh
# Checks for the iOS Swift sources that run without an Xcode build:
#  1. swiftc -parse on every Swift file (syntax);
#  2. if the iOS Simulator SDK is installed (Xcode.app): type-check the
#     widget extension (incl. the ActivityKit Live Activity UI) and the app
#     sources against it — the app sources against a Capacitor API stub
#     (Checks/CapacitorTypecheckStub.swift), since the Capacitor SPM
#     package is only fetched by an Xcode build;
#  3. type-check the widget against the macOS SDK (Live Activity stubbed);
#  4. build + run Checks/main.swift against Shared/ (JSON contract with the
#     backend, App Group store, deep-link allowlist);
#  5. project.pbxproj consistency (Checks/validate_pbxproj.py) + plutil.
set -eu
cd "$(dirname "$0")/.."
PY="${PYTHON:-/tmp/cub-int-venv/bin/python}"
for f in Shared/*.swift App/*.swift CUBEatsWidget/*.swift; do swiftc -parse "$f"; done
echo "parse: ok"

SDK=/Applications/Xcode.app/Contents/Developer/Platforms/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk
if [ -d "$SDK" ]; then
  swiftc -typecheck -parse-as-library -warnings-as-errors -sdk "$SDK" -target arm64-apple-ios16.2-simulator -swift-version 5 \
    Shared/*.swift CUBEatsWidget/*.swift
  echo "typecheck widget extension (iOS 16.2 simulator SDK): ok"
  stub="${TMPDIR:-/tmp}/cubeats-capacitor-stub"
  mkdir -p "$stub"
  swiftc -emit-module -parse-as-library -module-name Capacitor -sdk "$SDK" -target arm64-apple-ios15.0-simulator \
    -swift-version 5 -o "$stub/Capacitor.swiftmodule" Checks/CapacitorTypecheckStub.swift
  swiftc -typecheck -parse-as-library -warnings-as-errors -sdk "$SDK" -target arm64-apple-ios15.0-simulator -swift-version 5 \
    -I "$stub" Shared/*.swift App/LiveActivityPlugin.swift App/CUBBridgeViewController.swift App/SceneDelegate.swift Checks/MainViewControllerStub.swift
  echo "typecheck app sources (iOS 15 simulator SDK, Capacitor stub): ok"
else
  echo "iOS SDK not installed — skipped iOS type-checks"
fi

swiftc -typecheck -parse-as-library -target arm64-apple-macos14 Shared/*.swift CUBEatsWidget/CUBEatsWidgetBundle.swift CUBEatsWidget/OrderWidget.swift Checks/WidgetStub.swift
echo "typecheck widget (macOS SDK): ok"
out="${TMPDIR:-/tmp}/cubeats-swift-checks"
swiftc -o "$out" Shared/*.swift Checks/main.swift
"$out"

plutil -lint App.xcodeproj/project.pbxproj App/Info.plist App/App.entitlements CUBEatsWidget/Info.plist CUBEatsWidget/CUBEatsWidget.entitlements
"$PY" -I Checks/validate_pbxproj.py
