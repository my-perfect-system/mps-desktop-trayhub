#!/usr/bin/env bash
# Debug script to figure out why your custom rofi doesn't launch mps-trayhub

echo "=== mps-trayhub desktop file ==="
cat ~/.local/share/applications/mps-trayhub.desktop
echo ""
echo "=== Desktop file permissions ==="
ls -la ~/.local/share/applications/mps-trayhub.desktop
echo ""
echo "=== Is python3 in PATH? ==="
which python3 || echo "python3 NOT FOUND"
echo ""
echo "=== Does main.py exist? ==="
ls -la ~/.local/share/mps-trayhub/main.py || echo "main.py NOT FOUND"
echo ""
echo "=== Is mps-trayhub in rofi's drun list? ==="
# rofi dumps its drun entries when run with -dump | head
# This is a trick: rofi can list drun entries via a script mode
rofi -modi drun -show drun -drun-display-format "{name}" \
    -theme-str 'window { height: 0px; width: 0px; }' 2>/dev/null &
PID=$!
sleep 0.5
kill $PID 2>/dev/null

echo ""
echo "=== Test: launch mps-trayhub via gtk-launch ==="
gtk-launch mps-trayhub 2>&1
sleep 1
pgrep -af "main.py" && echo "Running!" || echo "NOT running"
pkill -f "python3.*main.py" 2>/dev/null || true

echo ""
echo "=== Environment when launched from your custom script ==="
THEME_FOLDER=/usr/share/rofi/themes
THEME_NAME=rofi-boot-launcher.rasi
tmux="tmux:~/.local/bin/rofi-boot-tmux.bash"
# Capture env right before rofi starts
env | grep -E "^(PATH|XDG_DATA_HOME|XDG_DATA_DIRS|HOME)="