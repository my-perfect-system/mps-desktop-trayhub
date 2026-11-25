"""Main dashboard window showing all plugin views."""
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QScrollArea, QFrame, QSizePolicy,
    QStackedWidget, QListWidget, QListWidgetItem
)
from PyQt6.QtCore import Qt, pyqtSignal


class Dashboard(QMainWindow):
    """A sidebar + stacked widget dashboard that hosts plugin views."""

    closed = pyqtSignal()

    def __init__(self, plugin_instances, parent=None):
        super().__init__(parent)
        self.setWindowTitle("mps-trayhub Dashboard")
        self.resize(900, 600)
        self.plugin_instances = plugin_instances

        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Sidebar
        self.sidebar = QListWidget()
        self.sidebar.setFixedWidth(220)
        self.sidebar.setStyleSheet("""
            QListWidget {
                background: #2b2b2b;
                color: #eee;
                border: none;
                font-size: 14px;
            }
            QListWidget::item {
                padding: 10px;
            }
            QListWidget::item:selected {
                background: #4a9eff;
                color: #fff;
            }
            QListWidget::item:hover {
                background: #3a3a3a;
            }
        """)
        self.sidebar.currentRowChanged.connect(self._on_sidebar_changed)
        layout.addWidget(self.sidebar)

        # Content area
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        # Populate plugins
        self._views = {}
        for name, inst in self.plugin_instances.items():
            item = QListWidgetItem(name)
            self.sidebar.addItem(item)
            view = inst.create_view()
            self._views[name] = view
            self.stack.addWidget(view)

        if self.sidebar.count() > 0:
            self.sidebar.setCurrentRow(0)

    def _on_sidebar_changed(self, index: int):
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)

    def closeEvent(self, event):
        self.closed.emit()
        event.accept()
