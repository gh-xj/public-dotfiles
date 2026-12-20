#!/bin/zsh
set -eu
umask 077

repo=${0:A:h:h}
base=${VOICEINK_QWEN_HOME:-"$HOME/.local/share/voiceink-qwen"}
voiceink_app=${VOICEINK_APP:-/Applications/VoiceInk.app}
service="$voiceink_app/Contents/XPCServices/VoiceInkRefineXPC.xpc"
[[ -d "$service" ]] || { print -u2 "VoiceInk RefineXPC is missing at $service"; exit 1; }
service=${service:A}

mkdir -p "$base"
base=${base:A}
if [[ $(/usr/bin/stat -f '%u:%Lp' "$base") != "$(id -u):700" ]]; then
  print -u2 "Helper directory must belong to this user and have mode 0700: $base"
  exit 1
fi
stage=$(mktemp -d "$base/.install.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT

xcrun swiftc -O -parse-as-library "$repo/scripts/voiceink-qwen-daemon.swift" -o "$stage/QwenDaemon"
cat > "$stage/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "https://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleIdentifier</key>
  <string>local.voiceink-qwen.daemon</string>
  <key>CFBundleExecutable</key>
  <string>QwenDaemon</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleVersion</key>
  <string>1</string>
</dict>
</plist>
PLIST
plutil -lint -s "$stage/Info.plist"
ln -s "$service" "$stage/VoiceInkRefineXPC.xpc"
install -m 600 "$repo/config/voiceink-qwen/prompt.txt" "$stage/prompt.txt"
install -m 700 "$repo/scripts/voiceink-qwen-cli.py" "$stage/voiceink-qwen-cli"

contents="$base/bin/QwenDaemon.app/Contents"
mkdir -p "$contents/MacOS" "$contents/XPCServices" "$base/models"
/bin/mv -fh "$stage/VoiceInkRefineXPC.xpc" "$contents/XPCServices/VoiceInkRefineXPC.xpc"
mv -f "$stage/Info.plist" "$contents/Info.plist"
mv -f "$stage/QwenDaemon" "$contents/MacOS/QwenDaemon"
mv -f "$stage/prompt.txt" "$base/prompt.txt"
mv -f "$stage/voiceink-qwen-cli" "$base/bin/voiceink-qwen-cli"

print -r -- "Installed $base/bin/voiceink-qwen-cli"
print -r -- "Model location: $base/models/qwen3.5-9b-4bit"
