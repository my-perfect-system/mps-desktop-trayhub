"""Config loader for mps-trayhub."""
import json
import os
from pathlib import Path

CONFIG_DIR = Path.home() / ".config" / "mps-trayhub"
CONFIG_FILE = CONFIG_DIR / "config.json"

DEFAULT_CONFIG = {
    "plugins_dir": str(CONFIG_DIR / "plugins")
}


def load_config():
    """Load config from ~/.config/mps-trayhub/config.json with defaults.
    Returns None if the config file does not exist, allowing the caller
    to fall back to a development path."""
    if not CONFIG_FILE.exists():
        return None

    config = {}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            config = json.load(f)
    except (json.JSONDecodeError, OSError):
        pass

    merged = DEFAULT_CONFIG.copy()
    merged.update(config)
    merged["plugins_dir"] = os.path.expanduser(merged["plugins_dir"])
    return merged
