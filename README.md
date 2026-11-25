# mps-desktop-trayhub

mps-trayhub — a modular, pluggable system-tray application (PyQt6): tray icon
with a status heartbeat, a dashboard window with per-plugin views, and
drop-in plugins from `~/.config/mps-trayhub/plugins/`.

## Install

| Method | Description |
|---|---|
| Default | `bootstrap.sh` clones to the system-wide mps repo dir and runs `install.sh` (PyQt6 + per-user deploy) |
| Ansible | the `odem.desktop.trayhub` role of [odem-desktop](https://github.com/my-perfect-system-ansible/odem-desktop) clones this repo, installs PyQt6 system-wide, and runs `install.sh` per user |
| Standalone | clone the repo, then run `./install.sh` inside it |

### Install (Default)

```bash
curl -fsSL https://raw.githubusercontent.com/my-perfect-system/mps-desktop-trayhub/main/bootstrap.sh | bash
```

All methods install PyQt6 best-effort via `install-{debian,fedora}.sh`
(`MPS_TRAYHUB_ENABLE_PACKAGES=0` to skip), copy the app to
`~/.local/share/mps-trayhub/`, seed `~/.config/mps-trayhub/` (config.json +
example plugin), install the `mps-trayhub` command into `~/.local/bin`, wire
the rofi launcher/config/theme (`MPS_TRAYHUB_ENABLE_ROFI=0` to skip), and set
up autostart + app-menu desktop entries. One clone per host
(`${MPS_REPO_DIR:-/srv/repo/github/my-perfect-system/mps}`), shared by all
users.

## Usage

Test headless (no display needed):

```bash
mps-trayhub --test
```

Run the tray app:

```bash
mps-trayhub
```

## Create a Plugin

Copy `~/.config/mps-trayhub/plugins/example_status.py` and implement your own class:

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

Save as `~/.config/mps-trayhub/plugins/my_tool.py`, restart mps-trayhub, and
it appears in the tray menu automatically.

## Configuration

Config is stored in `~/.config/mps-trayhub/config.json`:

```json
{
    "plugins_dir": "~/.config/mps-trayhub/plugins"
}
```

You can point `plugins_dir` anywhere you like.

## Uninstall

```bash
rm -rf ~/.local/share/mps-trayhub ~/.config/mps-trayhub ~/.local/bin/mps-trayhub \
       ~/.config/autostart/mps-trayhub.desktop ~/.local/share/applications/mps-trayhub.desktop
```

## Layout

| Path | Content |
|---|---|
| `main.py` | entry point (app + `--test` mode) |
| `tray_hub/` | application package (tray icon, dashboard, plugin manager, config) |
| `user_plugins/` | plugin seed sources → `~/.config/mps-trayhub/plugins/` |
| `requirements.txt` | Python dependencies (PyQt6) |
| `install.sh` | per-user installer (app + config + launcher + rofi + desktop entries) |
| `bootstrap.sh` | `curl \| bash` entry point (clone/update + `install.sh`) |
| `install-debian.sh` / `install-fedora.sh` | distro package prerequisites (`python3-pyqt6`) |
| `debug-rofi.sh`, `check-rofi-env.desktop`, `rofi-boot-launcher-fixed.bash` | rofi launch debugging helpers |

## Development

To run from the source directory without installing:

```bash
./run.sh
```