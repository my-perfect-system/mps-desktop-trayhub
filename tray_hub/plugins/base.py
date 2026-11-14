"""Base plugin interface."""
from abc import ABC, abstractmethod
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QWidget


class BasePlugin(ABC):
    """All user plugins must inherit from this class."""

    name: str = "Unnamed Plugin"
    description: str = ""
    icon: Optional[str] = None  # path to icon or None
    has_window: bool = True  # if False, clicking opens no window

    @abstractmethod
    def create_view(self) -> "QWidget":
        """Return a QWidget to be shown in the dashboard or a standalone dialog."""
        ...

    def on_tray_click(self) -> None:
        """Called when the user clicks the tray icon directly (not the menu). Override if needed."""
        pass
