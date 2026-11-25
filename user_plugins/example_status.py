"""Example plugin: a simple view with a green/red status label."""
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QLabel
from PyQt6.QtCore import Qt

from tray_hub.plugins.base import BasePlugin


class ExampleStatusPlugin(BasePlugin):
    name = "Status Monitor"
    description = "Shows a simple status panel."

    def create_view(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(20, 20, 20, 20)

        title = QLabel(f"<h1>{self.name}</h1>")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        info = QLabel("This is an example plugin.<br>Drop new <code>.py</code> files into <code>~/.config/mps-trayhub/plugins/</code> to add more views.")
        info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        info.setWordWrap(True)
        layout.addWidget(info)

        status = QLabel("<h2 style='color:#2ecc71'>System OK</h2>")
        status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(status)

        layout.addStretch()
        return widget
