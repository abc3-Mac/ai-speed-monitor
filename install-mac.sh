#!/bin/sh
# Install on one Mac: the monitor (LaunchAgent, http://127.0.0.1:8099) and the desktop panel (starts at login).
# Needs python3 and the Xcode command line tools (swiftc). Edit ~/aimon/config.json afterwards. Undo: ./uninstall-mac.sh
set -e; cd "$(dirname "$0")"; SRC=$(pwd); PY=$(command -v python3); A="$HOME/aimon"; L="$HOME/Library/LaunchAgents"
mkdir -p "$A" "$L"; cp aimon.py index.html "$A/"
[ -e "$A/config.json" ] || cp config.example.json "$A/config.json"
cat > "$L/io.github.abc3-mac.aimon.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>io.github.abc3-mac.aimon</string>
<key>ProgramArguments</key><array><string>$PY</string><string>$A/aimon.py</string><string>serve</string></array>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
<key>StandardErrorPath</key><string>$A/serve.err</string>
</dict></plist>
P
sh panel/build.sh
cat > "$L/io.github.abc3-mac.aipanel.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>io.github.abc3-mac.aipanel</string>
<key>ProgramArguments</key><array><string>/usr/bin/open</string><string>-g</string><string>$HOME/Applications/AI Panel.app</string></array>
<key>RunAtLoad</key><true/>
</dict></plist>
P
U=$(id -u)
launchctl bootout gui/$U/io.github.abc3-mac.aimon 2>/dev/null || true
launchctl bootstrap gui/$U "$L/io.github.abc3-mac.aimon.plist"
open -g "$HOME/Applications/AI Panel.app"
echo "Installed. Page: http://127.0.0.1:8099   Settings: $A/config.json (then: launchctl kickstart -k gui/$U/io.github.abc3-mac.aimon)"
