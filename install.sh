#!/usr/bin/env bash
set -e

INSTALL_DIR="${HOME}/.local/share/mps-tray"
CONFIG_DIR="${HOME}/.config/mps-tray"
BIN_DIR="${HOME}/.local/bin"
AUTOSTART_DIR="${HOME}/.config/autostart"
APPS_DIR="${HOME}/.local/share/applications"
ROFI_THEME_DIR="${HOME}/.config/rofi/themes"
ROFI_CONFIG_DIR="${HOME}/.config/rofi"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Installing mps-tray..."

# Create dirs
mkdir -p "$INSTALL_DIR" "$CONFIG_DIR/plugins" "$BIN_DIR" "$AUTOSTART_DIR" "$APPS_DIR" "$ROFI_THEME_DIR" "$ROFI_CONFIG_DIR"

# Copy source
rsync -a --exclude='__pycache__' --exclude='*.pyc' "$SCRIPT_DIR/tray_hub/" "$INSTALL_DIR/tray_hub/"
cp "$SCRIPT_DIR/main.py" "$SCRIPT_DIR/requirements.txt" "$INSTALL_DIR/"

# Create config
if [[ ! -f "$CONFIG_DIR/config.json" ]]; then
    cat > "$CONFIG_DIR/config.json" << 'EOF'
{
    "plugins_dir": "~/.config/mps-tray/plugins"
}
EOF
    echo "==> Created $CONFIG_DIR/config.json"
fi

# Install example plugin if none exist yet
if [[ ! -f "$CONFIG_DIR/plugins/example_status.py" ]]; then
    cp "$SCRIPT_DIR/user_plugins/example_status.py" "$CONFIG_DIR/plugins/"
    echo "==> Installed example plugin to $CONFIG_DIR/plugins/"
fi

# Detect python3 that has PyQt6 installed
PYTHON3="$(python3 -c 'import PyQt6; import sys; print(sys.executable)' 2>/dev/null)"
if [ -z "$PYTHON3" ]; then
    echo "WARNING: PyQt6 not found in current python3."
    PYTHON3="python3"
fi
echo "==> Using python3: $PYTHON3"

# Create launcher script (command-line tool)
launch_script="$BIN_DIR/mps-tray"
cat > "$launch_script" << EOF
#!/usr/bin/env bash
cd "\$HOME/.local/share/mps-tray"
exec $PYTHON3 main.py "\$@"
EOF
chmod +x "$launch_script"

# Create rofi launcher (environment fix + custom theme)
cat > "$BIN_DIR/rofi-boot-launcher.bash" << ROFISCRIPT
#!/usr/bin/env bash
export HOME="${HOME:-$(getent passwd "$(id -un)" 2>/dev/null | cut -d: -f6)}"
[ -z "$HOME" ] && export HOME="/home/$(id -un)"
export USER="${USER:-$(id -un)}"
export XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
_DEFAULT_DIRS="/usr/local/share:/usr/share"
if [[ ":${XDG_DATA_DIRS:-}:" != *":$HOME/.local/share:"* ]]; then
    export XDG_DATA_DIRS="${XDG_DATA_HOME}:${XDG_DATA_DIRS:-$_DEFAULT_DIRS}"
fi
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
THEME_FOLDER="$HOME/.config/rofi/themes"
THEME_NAME=rofi-boot-launcher.rasi
tmux="tmux:$HOME/.local/bin/rofi-boot-tmux.bash"
exec rofi \
    -modi "drun,run,window,$tmux,filebrowser,ssh,keys" \
    -show drun \
    -show-icons \
    -drun-display-format "{name}" \
    -window-format "{w} · {c} · {t}" \
    -display-drun "Apps" \
    -display-run "Run" \
    -display-filebrowser "Files" \
    -display-window "Windows" \
    -display-ssh "ssh" \
    -display-keys "Keys" \
    -theme "$THEME_FOLDER/$THEME_NAME"
ROFISCRIPT
chmod +x "$BIN_DIR/rofi-boot-launcher.bash"

# Create rofi config (modi settings only — theme handles styling)
cat > "$ROFI_CONFIG_DIR/config.rasi" << 'EOF'
configuration {
    show-icons:                 true;
    drun-display-format:        "{name}";
    window-format:              "{w} · {c} · {t}";
}
EOF

# Copy rofi theme (styling only, no configuration block)
cat > "$ROFI_THEME_DIR/rofi-boot-launcher.rasi" << 'EOF'
/* --- Common --- */
* {
    font:                "JetBrains Mono Nerd Font 9";
    fg:                  #263078ff;
    bg:                  #ffffffff;
    txt-col-std:         #364098ff;
    txt-col-alt:         #ffffffff;
    txt-col-urg:         #ff0000ff;
    bg-lst:              #fefefe30;
    bg-qry-std:          #364098e0;
    bg-btn-std:          #364098e0;
    bg-btn-alt:          #5660f8ff;
    bg-elem-raw:         #802020ff;
    bg-elem-std:         #202060c0;
    bg-elem-sel:         #e25f3eff;
    bg-elem-urg:         #934a1cff;
}
/* --- window --- */
window {
    enabled:                     true;
    transparency:                "real";
    margin:                      0px;
    padding:                     0px;
    spacing:                     0px;
    background-color:            transparent;
    location:                    center;
    anchor:                      center;
    fullscreen:                  false;
    width:                       40%;
    height:                      0px;
    x-offset:                    0px;
    y-offset:                    0px;
    border-radius:               10px;
    cursor:                      "default";
}
/* --- mainibox,listbox --- */
mainbox {
    enabled:                     true;
    padding:                     10px;
    spacing:                     0px;
    orientation:                 vertical;
    background-color:            transparent;
    children:                    [ "inputbar", "listbox", "mode-switcher" ];
}
listbox {
    spacing:                     0px;
    padding:                     5px;
    border-radius:               10px;
    background-color:            @bg-lst;
    orientation:                 vertical;
    children:                    [ "listview" ];
}
/* --- inputbar --- */
inputbar {
    enabled:                     true;
    spacing:                     0px;
    padding:                     10px 0px 20px;
    text-color:                  @txt-col-alt;
    background-color:            transparent;
    orientation:                 horizontal;
    children:                    [ "entry" ];
}
entry {
    enabled:                     true;
    expand:                      true;
    padding:                     5px 10px;
    border-radius:               10px;
    placeholder:                 "Search";
    placeholder-color:           @txt-col-alt;
    text-color:                  @txt-col-alt;
    background-color:            @bg-qry-std;
    vertical-align:              0.5;
    horizontal-align:            0.5;
    cursor:                      text;
}
/* --- buttons --- */
mode-switcher{
    enabled:                     true;
    padding:                     15px 0px 0px;
    spacing:                     0px 10px 0px;
    background-color:            transparent;
    text-color:                  @fg;
}
button {
    padding:                     0px 0px 0px;
    spacing:                     0px 0px 0px;
    border-radius:               5px;
    text-color:                  @txt-col-alt;
    background-color:            @bg-btn-std;
    cursor:                      pointer;
}
button.selected {
    text-color:                  @txt-col-alt;
    background-color:            @bg-btn-alt;
    border-radius:               20px;
}
/* --- listitem --- */
listview {
    enabled:                     true;
    spacing:                     5px;
    padding:                     5px;
    columns:                     2;
    lines:                       10;
    cycle:                       true;
    dynamic:                     false;
    scrollbar:                   false;
    layout:                      vertical;
    reverse:                     false;
    fixed-height:                false;
    fixed-columns:               false;
    background-color:            transparent;
    text-color:                  @fg;
    cursor:                      "default";
}
/* --- elements --- */
element {
    enabled:                     true;
    spacing:                     5px;
    padding:                     5px;
    border-radius:               5px;
    cursor:                      pointer;
}
element.normal.normal,
element.normal.active,
element.normal.urgent {
    text-color:                  @txt-col-alt;
    background-color:            @bg-elem-std;
}
element.selected.normal,
element.selected.active,
element.selected.urgent {
    text-color:                  @txt-col-alt;
    background-color:            @bg-elem-sel;
}
element.alternate.normal,
element.alternate.active,
element.alternate.urgent {
    text-color:                  @txt-col-alt;
    background-color:            @bg-elem-std;
}
/* --- icon,text --- */
element-icon {
    size:                        16px;
    text-color:                  inherit;
    background-color:            inherit;
}
element-text {
    text-color:                  inherit;
    background-color:            @bg-elem-std;
    border-radius:               5px;
    vertical-align:              0.5;
    horizontal-align:            0.5;
}
element-text.selected {
    text-color:                  @txt-col-alt;
    background-color:            @bg-elem-raw;
    border-radius:               20px;
    vertical-align:              0.5;
    horizontal-align:            0.5;
}
EOF

# Helper: write a desktop file
write_desktop() {
    local path="$1"
    local exec_line="$2"
    local hidden="$3"
    local nodisplay="$4"
    local autostart="$5"

    cat > "$path" << EOF
[Desktop Entry]
Type=Application
Name=mps-tray
GenericName=Tray Hub
Comment=Modular system tray hub for custom tools
Exec=${exec_line}
Path=${INSTALL_DIR}
Icon=utilities-terminal
Terminal=false
StartupNotify=false
Hidden=${hidden}
NoDisplay=${nodisplay}
X-GNOME-Autostart-enabled=${autostart}
Categories=System;Utility;
EOF
}

# Autostart entry (hidden in app menu)
write_desktop "$AUTOSTART_DIR/mps-tray.desktop" \
    "$PYTHON3 ${INSTALL_DIR}/main.py" \
    "false" "true" "true"

# Application menu entry (visible in app menu + rofi)
write_desktop "$APPS_DIR/mps-tray.desktop" \
    "$PYTHON3 ${INSTALL_DIR}/main.py" \
    "false" "false" "false"

# Update desktop database
if command -v update-desktop-database &>/dev/null; then
    update-desktop-database "$APPS_DIR" 2>/dev/null || true
fi

# Clear rofi cache
rm -f "${HOME}/.cache/rofi-"*.druncache 2>/dev/null || true

echo "==> Installation complete."
echo ""
echo "  Install dir : $INSTALL_DIR"
echo "  Config file : $CONFIG_DIR/config.json"
echo "  Plugins dir : $CONFIG_DIR/plugins"
echo "  Launcher    : $launch_script"
echo "  Rofi script : $BIN_DIR/rofi-boot-launcher.bash"
echo "  Autostart   : $AUTOSTART_DIR/mps-tray.desktop"
echo "  App menu    : $APPS_DIR/mps-tray.desktop"
echo ""
echo "Run it now with: mps-tray"
echo "Or logout/login to autostart."
