"""System tray application with green status indicator."""
import sys
from pathlib import Path

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QAction
from PyQt6.QtWidgets import QSystemTrayIcon, QMenu, QApplication

from tray_hub.config import load_config
from tray_hub.plugin_manager import PluginManager
from tray_hub.dashboard import Dashboard

_INSTALL_DIR = Path(__file__).resolve().parent.parent


class TrayApp:
    def __init__(self):
        self.app = QApplication(sys.argv)
        self.app.setQuitOnLastWindowClosed(False)

        config = load_config()
        if config is not None:
            plugins_dir = config["plugins_dir"]
        else:
            plugins_dir = str(_INSTALL_DIR / "user_plugins")

        self.plugin_manager = PluginManager(user_plugin_dir=plugins_dir)
        self.plugin_manager.discover()
        self.plugin_manager.instantiate()

        self.dashboard: Dashboard | None = None
        self.tray: QSystemTrayIcon | None = None
        self.status_ok = True

        self._build_tray()
        self._start_heartbeat()

    def _build_tray(self):
        self.tray = QSystemTrayIcon()
        self.tray.setIcon(self._make_status_icon(self.status_ok))
        self.tray.setToolTip("mps-trayhub - Running")
        self.tray.activated.connect(self._on_tray_activated)

        menu = QMenu()

        # Plugin entries
        if self.plugin_manager.instances:
            for name in sorted(self.plugin_manager.instances):
                action = QAction(name, menu)
                action.triggered.connect(lambda checked, n=name: self._show_plugin(n))
                menu.addAction(action)
            menu.addSeparator()

        dash_action = QAction("Open Dashboard", menu)
        dash_action.triggered.connect(self._show_dashboard)
        menu.addAction(dash_action)

        menu.addSeparator()

        quit_action = QAction("Quit", menu)
        quit_action.triggered.connect(self._quit)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.show()

    def _make_status_icon(self, ok: bool, size: int = 64) -> QIcon:
        """Draw a simple colored circle: green."""
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor("#2ecc71" if ok else "#e74c3c")
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(4, 4, size - 8, size - 8)
        # small inner dot for 3D effect
        painter.setBrush(QColor("#ffffff"))
        painter.setOpacity(0.3)
        painter.drawEllipse(size // 4, size // 4, size // 5, size // 5)
        painter.end()
        return QIcon(pixmap)

    def _start_heartbeat(self):
        self._hb_timer = QTimer()
        self._hb_timer.timeout.connect(self._heartbeat)
        self._hb_timer.start(2000)

    def _heartbeat(self):
        # Always green (ready for real health-check logic later)
        self.status_ok = True
        if self.tray:
            self.tray.setIcon(self._make_status_icon(self.status_ok))
            self.tray.setToolTip("mps-trayhub - OK")

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.dashboard is not None and self.dashboard.isVisible():
                self.dashboard.close()
            else:
                self._show_dashboard()

    def _show_dashboard(self):
        if self.dashboard is None or not self.dashboard.isVisible():
            self.dashboard = Dashboard(self.plugin_manager.instances)
            self.dashboard.closed.connect(self._on_dashboard_closed)
            self.dashboard.show()
        self.dashboard.raise_()
        self.dashboard.activateWindow()

    def _show_plugin(self, name: str):
        inst = self.plugin_manager.instances.get(name)
        if inst is None:
            return
        if hasattr(inst, "on_tray_click"):
            try:
                inst.on_tray_click()
            except Exception:
                import traceback
                traceback.print_exc()
        self._show_dashboard()
        if self.dashboard:
            names = list(self.plugin_manager.instances.keys())
            if name in names:
                self.dashboard.sidebar.setCurrentRow(names.index(name))

    def _on_dashboard_closed(self):
        self.dashboard = None

    def _quit(self):
        self.app.quit()

    def run(self):
        return sys.exit(self.app.exec())
