"""Discovers and loads plugins from built-in and user directories."""
import importlib.util
import inspect
import os
import sys
import traceback
from pathlib import Path
from typing import List, Dict, Type

from tray_hub.plugins.base import BasePlugin


class PluginManager:
    def __init__(self, user_plugin_dir: str = "user_plugins"):
        self.user_plugin_dir = Path(user_plugin_dir).resolve()
        self.loaded_plugins: List[Type[BasePlugin]] = []
        self.instances: Dict[str, BasePlugin] = {}

    def discover(self) -> List[Type[BasePlugin]]:
        """Scan for plugin classes in the user_plugins folder."""
        self.loaded_plugins = []

        # ensure user plugin dir exists
        self.user_plugin_dir.mkdir(parents=True, exist_ok=True)

        # look for .py files
        for py_file in sorted(self.user_plugin_dir.glob("*.py")):
            # skip __init__ and base
            if py_file.name.startswith("__"):
                continue
            mod = self._load_module(py_file)
            if mod is None:
                continue
            for _name, obj in inspect.getmembers(mod, inspect.isclass):
                if issubclass(obj, BasePlugin) and obj is not BasePlugin and not getattr(obj, "_internal", False):
                    self.loaded_plugins.append(obj)

        return self.loaded_plugins

    def instantiate(self) -> Dict[str, BasePlugin]:
        self.instances = {}
        for cls in self.loaded_plugins:
            try:
                inst = cls()
                self.instances[inst.name] = inst
            except Exception:
                traceback.print_exc()
        return self.instances

    def _load_module(self, path: Path):
        spec = importlib.util.spec_from_file_location(path.stem, path)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        # add user_plugins to sys.path so plugins can import common helpers if needed
        plugin_dir = str(self.user_plugin_dir)
        if plugin_dir not in sys.path:
            sys.path.insert(0, plugin_dir)
        try:
            spec.loader.exec_module(mod)
        except Exception:
            traceback.print_exc()
            return None
        return mod
