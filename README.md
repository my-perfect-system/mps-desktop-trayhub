# mps-tray

A modular, pluggable system-tray application for Debian/Linux.

## Features

- **System tray icon** with a solid green status indicator
- **Context menu** listing all plugins + Dashboard + Quit
- **Plugin system**: drop a new `.py` file into `~/.config/mps-tray/plugins/` and restart
- **Dashboard window**: sidebar + stacked views for each plugin
- **Tray toggle**: click the tray icon to open/close the dashboard

## Install

```bash
# 1. Clone / unpack the source code
# 2. Install dependencies
sudo apt update
sudo apt install python3-pyqt6  # or: pip install -r requirements.txt
pip install -r requirements.txt

# 3. Install permanently
./install.sh
```

The installer copies the app to `~/.local/share/mps-tray/`, creates `~/.config/mps-tray/config.json`, puts the example plugin in `~/.config/mps-tray/plugins/`, and sets up autostart.

After installation, the command `mps-tray` is available system-wide (via `~/.local/bin`), and a desktop launcher appears in your app menu under *System Tools*.

## Quick Start

### Test headless (no display needed)
```bash
mps-tray --test
```

### Run the tray app
```bash
mps-tray
```

## Create a Plugin

Copy `~/.config/mps-tray/plugins/example_status.py` and implement your own class:

```python
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel
from tray_hub.plugins.base import BasePlugin

class MyPlugin(BasePlugin):
    name = "My Tool"
    description = "Does something cool"

    def create_view(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.addWidget(QLabel("Hello from my plugin!"))
        return w
```

Save as `~/.config/mps-tray/plugins/my_tool.py`, restart mps-tray, and it appears in the tray menu automatically.

## Configuration

Config is stored in `~/.config/mps-tray/config.json`:

```json
{
    "plugins_dir": "~/.config/mps-tray/plugins"
}
```

You can point `plugins_dir` anywhere you like.

## Uninstall

```bash
rm -rf ~/.local/share/mps-tray ~/.config/mps-tray ~/.local/bin/mps-tray \
       ~/.config/autostart/mps-tray.desktop ~/.local/share/applications/mps-tray.desktop
```

## Development

To run from the source directory without installing:

```bash
./run.sh
```
