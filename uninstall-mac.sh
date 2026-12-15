#!/bin/sh
# Remove the monitor and the panel. Keeps ~/aimon (config and the counted history); delete it by hand if wanted.
U=$(id -u); L="$HOME/Library/LaunchAgents"
launchctl bootout gui/$U/io.github.abc3-mac.aimon 2>/dev/null
pkill -x AIPanel 2>/dev/null
rm -f "$L/io.github.abc3-mac.aimon.plist" "$L/io.github.abc3-mac.aipanel.plist"
rm -rf "$HOME/Applications/AI Panel.app"
echo "Removed. ~/aimon was kept."
