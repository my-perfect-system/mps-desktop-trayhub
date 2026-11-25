#!/usr/bin/env python3
"""Entry point for mps-trayhub."""
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from tray_hub.config import load_config
from tray_hub.plugin_manager import PluginManager
from tray_hub.tray_app import TrayApp


def _get_plugins_dir():
    config = load_config()
    if config is not None:
        return config["plugins_dir"]
    # Development fallback: local user_plugins/ next to main.py
    return str(_HERE / "user_plugins")


def main():
    if "--test" in sys.argv:
        plugins_dir = _get_plugins_dir()
        pm = PluginManager(user_plugin_dir=plugins_dir)
        classes = pm.discover()
        pm.instantiate()
        print(f"[TEST] Discovered {len(classes)} plugin(s): {[c.name for c in classes]}")
        print(f"[TEST] Instantiated {len(pm.instances)} plugin(s): {list(pm.instances.keys())}")
        print("[TEST] All systems ready to run.")
        return 0

    app = TrayApp()
    return app.run()


if __name__ == "__main__":
    sys.exit(main())
