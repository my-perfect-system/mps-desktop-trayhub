#!/usr/bin/env bash

# Ensure HOME is set (critical for rofi drun to find ~/.local/share/applications)
export HOME="${HOME:-$(getent passwd "$(whoami)" | cut -d: -f6)}"
export XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
export PATH="$HOME/.local/bin:$PATH"

THEME_FOLDER=/usr/share/rofi/themes
THEME_NAME=rofi-boot-launcher.rasi
tmux="tmux:~/.local/bin/rofi-boot-tmux.bash"
rofi -modi drun,run,window,"$tmux",filebrowser,ssh,keys -show drun \
    -theme "$THEME_FOLDER/$THEME_NAME"
