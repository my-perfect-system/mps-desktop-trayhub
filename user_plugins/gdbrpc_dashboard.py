"""gdbrpc dashboard plugin for mps-trayhub.

Shows live GDB view panes in a grid. Each pane renders one gdbrpc view
(with optional params); panes refresh on every pushed update.

- Reuses the gdbrpc client (Session) from the venv recorded in
  ~/.config/gdbrpc/.env (GDBRPC_SITE_PACKAGES), same as the GDB shim.
- The session runs in its own thread and auto-reconnects; updates are
  marshalled into the Qt event loop via signals (never touched from the
  session thread).
- Layouts: panes + grid width are saved/loaded as JSON files in
  ~/.config/gdbrpc/layouts/.
- One pane per view name (the server keys registrations per connection
  and view name; a duplicate add replaces the pane).
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import QEvent, QMimeData, QObject, QPoint, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor, QDrag, QFont, QTextCharFormat, QTextCursor, QTextFormat,
)
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QMdiArea,
    QMdiSubWindow,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QRadioButton,
)

from tray_hub.plugins.base import BasePlugin

CONFIG_DIR = Path("~/.config/gdbrpc").expanduser()
LAYOUTS_DIR = CONFIG_DIR / "layouts"
DEFAULT_PORT = 8944

# pane arrangement modes (radio buttons in the toolbar; more can be
# added here — see _relayout)
MODES = ("columns", "rows", "grid", "free", "slots")
MODE_N_LABEL = {
    "columns": "columns:", "rows": "rows:",
    "grid": "N:", "free": "N:", "slots": "N:",
}
MODE_TOOLTIPS = {
    "columns": "fill across, up to N columns, then next row",
    "rows": "fill down, up to N rows, then next column",
    "grid": "row-major into an N x N grid (place with row:/col:)",
    "free": "independent subwindows: every pane is freely movable "
            "and resizable on its own",
    "slots": "N x N drop-target slots: drag a pane by its title into "
             "any cell (occupied cells swap); Add pane uses row:/col:",
}

MIME_VIEW = "application/x-gdbrpc-view"


def _read_env() -> dict:
    values = {}
    env_file = CONFIG_DIR / ".env"
    if env_file.is_file():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = os.path.expanduser(value.strip())
    return values


def _load_session_module():
    """Import gdbrpc.session from the configured venv site-packages."""
    env = _read_env()
    site = env.get("GDBRPC_SITE_PACKAGES", "")
    if site and os.path.isdir(site):
        # addsitedir (not plain sys.path.insert): also processes .pth
        # files, which editable installs rely on (same as the GDB shim)
        import site as _site
        if site not in sys.path:
            _site.addsitedir(site)
    from gdbrpc import session
    return session


def _port() -> int:
    if os.environ.get("GDBRPC_PORT"):
        return int(os.environ["GDBRPC_PORT"])
    try:
        return int(_read_env().get("GDBRPC_PORT", DEFAULT_PORT))
    except ValueError:
        return DEFAULT_PORT


class _Bridge(QObject):
    """Marshals session callbacks (reader thread) into the Qt loop."""

    update = pyqtSignal(str, str, str, object)   # view, trigger, text, payload
    error = pyqtSignal(str, str, str)            # view, trigger, error text
    status = pyqtSignal(str)


BRIDGE = _Bridge()


def _env_color(key, default):
    """Read a color from .env (hex or #rrggbb); fall back to default."""
    value = _read_env().get(key)
    if not value:
        return default
    value = value.strip()
    if not value.startswith("#"):
        value = "#" + value
    QColor_ = QColor(value)
    if not QColor_.isValid():
        return default
    return value


LINE_MARKER_COLOR = _env_color(
    "GDBRPC_LINE_MARKER_COLOR", "#e8c262"
)
DIFF_COLOR = _env_color("GDBRPC_DIFF_COLOR", "#e67e22")


class DragLabel(QLabel):
    """Pane title — the drag handle of a pane.

    - slots/grid modes: starts an item drag (drop into a slot)
    - free mode: moves the whole frameless subwindow (no Qt title bar;
      the pane keeps only this header)
    """

    def __init__(self, view: str, parent=None):
        super().__init__(view, parent)
        self.view = view
        self.pane = None          # set by Pane.__init__
        self._press = None
        self._moving = None       # free-mode subwindow move state

    def _subwindow(self):
        if self.pane is None:
            return None
        sub = self.pane.parentWidget()
        return sub if isinstance(sub, QMdiSubWindow) else None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            sub = self._subwindow()
            if sub is not None:
                # free mode: start a window move (frameless: this header
                # IS the title bar)
                self._moving = (
                    sub, e.globalPosition().toPoint() - QPoint(sub.x(), sub.y())
                )
                e.accept()
                return
            self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def _snap_target(self, sub, x, y):
        """Snap a free-mode move target to the MDI borders and the
        neighbouring subwindows' edges (if the dashboard toggle is on)."""
        dash = getattr(self.pane, "dashboard", None) if self.pane else None
        if dash is None or not getattr(dash, "snap_enabled", False):
            return x, y
        mdi = sub.mdiArea()
        if mdi is None:
            return x, y
        THRESHOLD = 12
        vw = mdi.viewport().width()
        vh = mdi.viewport().height()
        xs = [0, vw - sub.width()]
        ys = [0, vh - sub.height()]
        for other in mdi.subWindowList():
            if other is sub:
                continue
            xs += [other.x() - sub.width(), other.x() + other.width()]
            ys += [other.y() - sub.height(), other.y() + other.height()]
        for cand in xs:
            if abs(x - cand) <= THRESHOLD:
                x = cand
                break
        for cand in ys:
            if abs(y - cand) <= THRESHOLD:
                y = cand
                break
        return x, y

    def mouseMoveEvent(self, e):
        if self._moving is not None:
            sub, offset = self._moving
            target = e.globalPosition().toPoint() - offset
            x, y = self._snap_target(sub, target.x(), target.y())
            sub.move(x, y)
            e.accept()
            return
        if self._press is not None and (
            (e.position().toPoint() - self._press).manhattanLength() > 12
        ):
            mime = QMimeData()
            mime.setText(self.view)
            mime.setData(MIME_VIEW, self.view.encode())
            drag = QDrag(self)
            drag.setMimeData(mime)
            if self.pane is not None:
                self.pane.set_dragging(True)   # visual feedback: grabbed
            drag.exec(Qt.DropAction.MoveAction)
            if self.pane is not None:
                self.pane.set_dragging(False)  # dropped or aborted
            self._press = None
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._moving = None
        # swallow the release (press may have started a drag): otherwise
        # it would propagate to the pane and pick a target after dropping
        e.accept()


SLOT_STYLE = "QFrame#slot { border: 1px dashed #888; }"
SLOT_HOVER_STYLE = "QFrame#slot { border: 3px solid #4a9eff; }"
SLOT_TARGET_STYLE = "QFrame#slot { border: 2px solid #2ecc71; }"
PANE_DRAG_STYLE = "QFrame#pane { border: 2px solid #e67e22; background: #403520; }"
PANE_TARGET_STYLE = "QFrame#pane { border: 2px solid #2ecc71; }"


class Slot(QFrame):
    """One grid cell in slots mode: a drop target holding one pane.

    Drag feedback: the slot under the cursor (the drop target) draws a
    colored border while a drag hovers over it; the source pane shows
    a grabbing tint while its drag is active (see DragLabel / Pane).
    A plain click emits target_picked with (row, col) — the dashboard
    moves the Add-pane target there (row:/col: fields).
    """

    target_picked = pyqtSignal(int, int)

    def __init__(self, row, col, on_drop, parent=None):
        super().__init__(parent)
        self.row = row
        self.col = col
        self.on_drop = on_drop
        self.view = None
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("slot")
        self._hover = False
        self._target = False
        self._refresh_style()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._hint = QLabel(f"drop at {row},{col}")
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setStyleSheet("color: #888; border: none;")
        self._layout.addWidget(self._hint)

    def set_hover(self, active):
        self._hover = active
        self._refresh_style()

    def set_target(self, active):
        """This slot is the current row:/col: target for Add pane."""
        self._target = active
        self._refresh_style()

    def _refresh_style(self):
        if self._hover:
            style = SLOT_HOVER_STYLE
        elif self._target:
            style = SLOT_TARGET_STYLE
        else:
            style = SLOT_STYLE
        self.setStyleSheet(style)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.target_picked.emit(self.row, self.col)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        e.accept()  # avoid propagation; children handle their own clicks

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME_VIEW):
            self.set_hover(True)          # this would be the drop target
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(MIME_VIEW):
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self.set_hover(False)

    def dropEvent(self, e):
        self.set_hover(False)
        view = bytes(e.mimeData().data(MIME_VIEW)).decode()
        self.on_drop(self, view)
        e.acceptProposedAction()

    def set_pane(self, pane):
        self.clear_pane()
        if pane is not None:
            self.view = pane.view
            self._layout.addWidget(pane)  # reparents into the slot

    def clear_pane(self):
        # detach the child pane WITHOUT deleting it (mode switches reuse)
        i = self._layout.count() - 1
        while i >= 0:
            w = self._layout.itemAt(i).widget()
            if w is not None and w is not self._hint:
                w.setParent(None)
            i -= 1
        self.view = None


class EdgeGrip(QWidget):
    """Resize grip for one edge/corner of a free-mode pane (frameless
    subwindows have no Qt resize borders — these grips replace them).

    With the dashboard's Snap toggle enabled, the moving edges snap to
    the MDI borders and to the edges of neighbouring panes (same rule
    as moving).
    """

    GW, GH, C = 6, 6, 14          # edge strip / corner sizes
    MINW, MINH = 120, 80
    THRESHOLD = 12
    CURSORS = {
        "left": Qt.CursorShape.SizeHorCursor,
        "right": Qt.CursorShape.SizeHorCursor,
        "top": Qt.CursorShape.SizeVerCursor,
        "bottom": Qt.CursorShape.SizeVerCursor,
        "topleft": Qt.CursorShape.SizeFDiagCursor,
        "bottomright": Qt.CursorShape.SizeFDiagCursor,
        "topright": Qt.CursorShape.SizeBDiagCursor,
        "bottomleft": Qt.CursorShape.SizeBDiagCursor,
    }
    NAMES = ("left", "right", "top", "bottom",
             "topleft", "topright", "bottomleft", "bottomright")

    def __init__(self, pane, name, parent=None):
        super().__init__(parent if parent is not None else pane)
        self.pane = pane
        self.name = name
        self.setCursor(self.CURSORS[name])
        self.setToolTip("drag to resize" +
                        ("" if name in ("left", "right", "top", "bottom")
                         else " (corner)"))
        self._state = None

    def _sub(self):
        sub = self.pane.parentWidget()
        return sub if isinstance(sub, QMdiSubWindow) else None

    def _candidates(self, sub):
        """(xs, ys): absolute coordinates worth snapping to — MDI
        borders plus the edges of neighbouring panes. None if snapping
        is off."""
        dash = getattr(self.pane, "dashboard", None)
        if dash is None or not getattr(dash, "snap_enabled", False):
            return None
        mdi = sub.mdiArea()
        if mdi is None:
            return None
        vw, vh = mdi.viewport().width(), mdi.viewport().height()
        xs, ys = [0, vw], [0, vh]
        for other in mdi.subWindowList():
            if other is sub:
                continue
            xs += [other.x(), other.x() + other.width()]
            ys += [other.y(), other.y() + other.height()]
        return xs, ys

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._sub() is not None:
            self._state = (e.globalPosition().toPoint(),
                            self._sub().geometry())
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._state is None:
            super().mouseMoveEvent(e)
            return
        sub = self._sub()
        if sub is None:
            return
        press, geo = self._state
        d = e.globalPosition().toPoint() - press
        x, y = geo.x(), geo.y()
        w, h = geo.width(), geo.height()
        parts = {p for p in ("left", "right", "top", "bottom")
                 if p in self.name}
        if "left" in parts:
            x += d.x()
            w -= d.x()
        if "right" in parts:
            w += d.x()
        if "top" in parts:
            y += d.y()
            h -= d.y()
        if "bottom" in parts:
            h += d.y()
        # snap the moving edges (borders + neighbours), like moving
        cand = self._candidates(sub)
        if cand:
            xs, ys = cand
            if "left" in parts:
                for c in xs:
                    if abs(x - c) <= self.THRESHOLD:
                        x = c
                        break
            if "right" in parts:
                right = x + w
                for c in xs:
                    if abs(right - c) <= self.THRESHOLD:
                        right = c
                        break
                w = right - x
            if "top" in parts:
                for c in ys:
                    if abs(y - c) <= self.THRESHOLD:
                        y = c
                        break
            if "bottom" in parts:
                bottom = y + h
                for c in ys:
                    if abs(bottom - c) <= self.THRESHOLD:
                        bottom = c
                        break
                h = bottom - y
        # minimum sizes keep the opposite edge fixed
        if w < self.MINW:
            if "left" in parts:
                x -= self.MINW - w
            w = self.MINW
        if h < self.MINH:
            if "top" in parts:
                y -= self.MINH - h
            h = self.MINH
        sub.setGeometry(x, y, w, h)
        e.accept()

    def mouseReleaseEvent(self, e):
        self._state = None
        e.accept()


DIFF_VIEWS = {"registers", "stack", "breakpoints", "threads", "vmmap",
              "heap-tcache", "heap-fastbins", "heap-bins", "heap-arena"}


class Pane(QFrame):
    """One gdbrpc view rendered as a monospace screen."""

    def __init__(self, view: str, params: dict, on_remove, parent=None):
        super().__init__(parent)
        self.view = view
        self.params = params
        self.setObjectName("pane")
        self.grid_index = None      # position in Dashboard.panes ordering
        self.dashboard = None       # set by Dashboard._add_pane
        self._dragging = False
        self._target = False
        self._prev_text = None     # previous update (diff bolding)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        # free-mode resize grips (all edges + corners; positioned on
        # every resize; visible only when the pane lives in a frameless
        # subwindow)
        self.grips = {name: EdgeGrip(self, name)
                      for name in EdgeGrip.NAMES}
        for g in self.grips.values():
            g.hide()

        head = QHBoxLayout()
        title = DragLabel(view)
        title.pane = self
        bold = QFont()
        bold.setBold(True)
        title.setFont(bold)
        # labels expand vertically by default; keep the header compact
        title.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        head.addWidget(title)
        head.addStretch()
        remove = QPushButton("Remove")
        remove.setToolTip(f"Unregister the '{view}' view")
        remove.clicked.connect(lambda: on_remove(self))
        self.remove_btn = remove
        head.addWidget(remove)
        layout.addLayout(head)

        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        font = QFont("Monospace")
        font.setStyleHint(QFont.StyleHint.TypeWriter)
        self.text.setFont(font)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.text)
        # clicks land on the CHILD widgets (text area, title, hint label),
        # which consume them before the pane itself sees a release —
        # so pick-to-target via event filters on every child except the
        # Remove button (its click must stay a click)
        for child in (self.text, title):
            child.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if (ev.type() == QEvent.Type.MouseButtonRelease
                and ev.button() == Qt.MouseButton.LeftButton
                and obj is not self.remove_btn
                and not self._dragging):
            # plain click anywhere on the pane -> pick as Add-pane target
            picked = getattr(self, "target_picked", None)
            if picked is not None and self.grid_index is not None:
                picked(self.grid_index)
        return super().eventFilter(obj, ev)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        C, GW, GH = EdgeGrip.C, EdgeGrip.GW, EdgeGrip.GH
        w, h = self.width(), self.height()
        self.grips["left"].setGeometry(0, C, GW, h - 2 * C)
        self.grips["right"].setGeometry(w - GW, C, GW, h - 2 * C)
        self.grips["top"].setGeometry(C, 0, w - 2 * C, GH)
        self.grips["bottom"].setGeometry(C, h - GH, w - 2 * C, GH)
        self.grips["topleft"].setGeometry(0, 0, C, C)
        self.grips["topright"].setGeometry(w - C, 0, C, C)
        self.grips["bottomleft"].setGeometry(0, h - C, C, C)
        self.grips["bottomright"].setGeometry(w - C, h - C, C, C)

    def set_text(self, text: str):
        if self.view in DIFF_VIEWS:
            # registers/stack/breakpoints/threads: diff against the
            # previous update; changed content renders bold
            self._set_text_diff(text)
            self._prev_text = text
        else:
            self.text.setPlainText(text)
            self._prev_text = text

    def _set_text_diff(self, text: str):
        """Render text with the content that CHANGED since the previous
        update in bold (character-level diff per line — e.g. only the
        new register value is bold, not the whole line). The first
        update renders plain (nothing to compare against)."""
        import difflib
        doc = self.text.document()
        doc.clear()
        cursor = QTextCursor(doc)
        bold = QTextCharFormat()
        bold.setFontWeight(QFont.Weight.Bold)
        bold.setForeground(QColor(DIFF_COLOR))
        plain = QTextCharFormat()
        new_lines = text.split("\n")
        old_lines = (self._prev_text or text).split("\n")
        for i, line in enumerate(new_lines):
            if i:
                cursor.insertBlock()
            old = old_lines[i] if i < len(old_lines) else None
            if old is None:
                cursor.insertText(line, bold)   # entirely new line
                continue
            if old == line:
                cursor.insertText(line, plain)
                continue
            sm = difflib.SequenceMatcher(None, old, line, autojunk=False)
            for tag, _i1, _i2, j1, j2 in sm.get_opcodes():
                fmt = bold if tag != "equal" else plain
                cursor.insertText(line[j1:j2], fmt)

    def highlight_line(self, line):
        """Highlight a source line (e.g. code view's current line):
        full-width background bar + cursor on that line. None clears."""
        if not line or not isinstance(line, int):
            self.text.setExtraSelections([])
            self._highlight_line = None
            return
        self._highlight_line = line
        doc = self.text.document()
        block = doc.findBlockByNumber(line - 1)
        if not block.isValid():
            self.text.setExtraSelections([])
            return
        cursor = QTextCursor(block)
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(LINE_MARKER_COLOR))
        fmt.setProperty(QTextFormat.Property.FullWidthSelection, True)
        sel = QTextEdit.ExtraSelection()
        sel.format = fmt
        sel.cursor = cursor
        self.text.setTextCursor(cursor)
        self.text.setExtraSelections([sel])

    def set_error(self, text: str):
        self.text.setPlainText(f"!!! {text}")

    def set_grid_index(self, index):
        """Position in the pane ordering — updated by the dashboard on
        every relayout; a plain click on the pane body picks it as the
        Add-pane target (row:/col: fields follow from the index)."""
        self.grid_index = index

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not self._dragging:
            # click (not drag) on empty pane space -> pick as target
            e.accept()
            picked = getattr(self, "target_picked", None)
            if picked is not None and self.grid_index is not None:
                picked(self.grid_index)
            return
        super().mouseReleaseEvent(e)

    def set_dragging(self, active: bool):
        """Visual feedback while this pane is being dragged: colored
        border + tinted background (see DragLabel.mouseMoveEvent)."""
        self._dragging = active
        self._refresh_style()

    def set_target(self, active: bool):
        """This pane is the current Add-pane target (row:/col: insert
        position in columns/rows/grid modes)."""
        self._target = active
        self._refresh_style()

    def _refresh_style(self):
        if self._dragging:
            self.setStyleSheet(PANE_DRAG_STYLE)
        elif self._target:
            self.setStyleSheet(PANE_TARGET_STYLE)
        else:
            self.setStyleSheet("")


def _vsep():
    """Small vertical separator for the top control row."""
    f = QFrame()
    f.setFrameShape(QFrame.Shape.VLine)
    f.setFixedHeight(22)
    return f


class StatusView(QFrame):
    """Connection status view: colored dot + state text + host:port.

    Lives in the top control row, fed by the session status callbacks:
    green = connected, yellow = connecting/waiting, red = connection
    lost (retrying). The dot color is authoritative; the text may
    briefly show transient command results (status_label alias).
    """

    COLORS = {
        "connected": "#2ecc71",
        "connecting": "#f1c40f",
        "waiting": "#f1c40f",
        "lost": "#e74c3c",
        "disconnected": "#888888",
    }
    LABELS = {
        "connected": "connected",
        "connecting": "connecting…",
        "waiting": "waiting…",
        "lost": "lost — retrying",
        "disconnected": "disconnected",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        h = QHBoxLayout(self)
        h.setContentsMargins(6, 2, 6, 2)
        h.setSpacing(4)
        self.dot = QLabel()
        self.dot.setFixedSize(10, 10)
        self.dot.setToolTip("connection state (color)")
        h.addWidget(self.dot)
        self.text = QLabel("connecting…")
        self.text.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        h.addWidget(self.text)
        self.endpoint = QLabel("")
        self.endpoint.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        h.addWidget(self.endpoint)
        self.set_state("connecting")

    def set_state(self, state, endpoint=""):
        """state: connected | connecting | waiting | lost"""
        self.dot.setStyleSheet(
            f"background: {self.COLORS.get(state, '#888')};"
            "border-radius: 5px;"
        )
        self.text.setText(self.LABELS.get(state, state))
        if endpoint:
            self.endpoint.setText(str(endpoint))


class Dashboard(QWidget):
    def __init__(self):
        super().__init__()
        self._session_mod = _load_session_module()
        self.panes = {}                     # view name -> Pane
        self.slot_assign = {}               # view name -> (row, col) slots mode
        self.snap_enabled = True            # free mode: snap to borders/neighbours
        self.session = None                 # created per Connect (see _connect)
        self._session_thread = None
        # connect the bridge signals BEFORE any session thread runs:
        # the thread may emit its first "connected" status immediately,
        # and that status triggers the initial view-list refresh
        BRIDGE.status.connect(self._status_slot)
        BRIDGE.update.connect(self._update_slot)
        BRIDGE.error.connect(self._error_slot)
        self._build_ui()
        self._connect()   # initial auto-connect with the field defaults

    # -- connection control -------------------------------------------

    def _connect(self):
        """(Re)connect to the host:port from the fields. Stops any running
        session first, then creates a fresh Session — panes are
        re-registered on the new connection (server registrations die
        with the old one)."""
        if getattr(self, "session", None) is not None:
            self.session.stop()
            self.session = None
        host = self.host_edit.text().strip() or "127.0.0.1"
        try:
            port = int(self.port_edit.text().strip())
        except ValueError:
            self.status_view.set_state("connecting")
            self.status_view.text.setText(
                f"invalid port: {self.port_edit.text()!r}"
            )
            return
        self.session = self._session_mod.Session(
            port,
            host=host,
            on_update=self._on_update,
            on_error=self._on_error,
            on_status=self._on_status,
        )
        self._session_thread = threading.Thread(
            target=self.session.run, daemon=True, name="gdbrpc-session"
        )
        self._session_thread.start()
        # re-register the current panes on the new session (its
        # registrations list is empty — the panes carry the params)
        for pane in self.panes.values():
            self.session.register(pane.view, dict(pane.params))

    def _disconnect(self):
        """Stop the session — no retry (Connect restarts it)."""
        if getattr(self, "session", None) is not None:
            self.session.stop()
            self.session = None
        self.status_view.set_state("disconnected")

    # -- session callbacks (reader thread! emit only) -----------------

    def _on_update(self, view, trigger, data):
        text = self._session_mod.render_text(data)
        payload = data if isinstance(data, dict) else None
        BRIDGE.update.emit(str(view), str(trigger), str(text), payload)

    def _on_error(self, view, trigger, error, tb):
        BRIDGE.error.emit(str(view), str(trigger), str(error))

    def _on_status(self, text):
        BRIDGE.status.emit(str(text))

    # -- qt slots (gui thread) ------------------------------------------

    def _update_slot(self, view, trigger, text, payload):
        pane = self.panes.get(view)
        if pane is not None:
            pane.set_text(text)
            line = payload.get("line") if payload else None
            pane.highlight_line(line)

    def _error_slot(self, view, trigger, error):
        pane = self.panes.get(view)
        if pane is not None:
            pane.set_error(f"{view} [{trigger}]: {error}")

    def _status_slot(self, text):
        # top-row status view: green = connected, yellow = connecting/
        # waiting, red = connection lost (auto-retry running)
        if "connected to" in text:
            self.status_view.set_state(
                "connected", text.split("connected to")[-1].strip()
            )
        elif "connection lost" in text:
            self.status_view.set_state("lost")
        elif "retrying" in text:
            self.status_view.set_state("waiting")
        else:
            self.status_view.set_state("connecting")
        if "connected" in text:
            self._refresh_views()

    # -- ui ----------------------------------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        # ---- top row: three panels side by side, one common height:
        # connection status | layout controls (stacked) | debug controls
        # (stacked). The row gives all three frames the same height.
        top_row = QHBoxLayout()
        top_row.setSpacing(4)

        # -- connection status panel --
        status_panel = QFrame()
        status_panel.setFrameShape(QFrame.Shape.StyledPanel)
        sp = QVBoxLayout(status_panel)
        sp.setContentsMargins(4, 4, 4, 4)
        sp.setSpacing(4)
        self.status_view = StatusView()
        self.status_label = self.status_view.text   # compat alias
        sp.addWidget(self.status_view)
        # host / port + connect / disconnect
        conn_row = QHBoxLayout()
        host_label = QLabel("host:")
        host_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        conn_row.addWidget(host_label)
        self.host_edit = QLineEdit("127.0.0.1")
        self.host_edit.setToolTip("server host (gdb usually runs on "
                                  "localhost — edit for remote boxes)")
        self.host_edit.setFixedWidth(90)
        conn_row.addWidget(self.host_edit)
        port_label = QLabel("port:")
        port_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        conn_row.addWidget(port_label)
        self.port_edit = QLineEdit(str(_port()))
        self.port_edit.setToolTip("RPC server port (GDBRPC_PORT in .env "
                                   "is the default here)")
        self.port_edit.setFixedWidth(60)
        conn_row.addWidget(self.port_edit)
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setToolTip("Connect to host:port (Enter in the "
                                      "fields works too); re-registers "
                                      "all current panes")
        self.connect_btn.setFixedHeight(26)
        self.connect_btn.clicked.connect(self._connect)
        conn_row.addWidget(self.connect_btn)
        self.disconnect_btn = QPushButton("Disconnect")
        self.disconnect_btn.setToolTip("Stop the session (no retry). "
                                       "Re-connect manually anytime.")
        self.disconnect_btn.setFixedHeight(26)
        self.disconnect_btn.clicked.connect(self._disconnect)
        conn_row.addWidget(self.disconnect_btn)
        sp.addLayout(conn_row)
        sp.addStretch()
        top_row.addWidget(status_panel)

        # -- layout controls panel: controls underneath each other --
        layout_panel = QFrame()
        layout_panel.setFrameShape(QFrame.Shape.StyledPanel)
        lp = QVBoxLayout(layout_panel)
        lp.setContentsMargins(8, 4, 8, 4)
        lp.setSpacing(4)

        # mode row: arrangement mode radios
        mode_row = QHBoxLayout()
        mode_label = QLabel("Mode:")
        mode_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        mode_row.addWidget(mode_label)
        self.mode = "columns"
        self.mode_buttons = {}
        self.mode_group = QButtonGroup(self)  # exclusive
        for m in MODES:
            rb = QRadioButton(m)
            rb.setToolTip(MODE_TOOLTIPS.get(m, ""))
            self.mode_group.addButton(rb)
            self.mode_buttons[m] = rb
            rb.toggled.connect(
                lambda on, m=m: self._set_mode(m) if on else None
            )
            mode_row.addWidget(rb)
        mode_row.addStretch()
        self.mode_buttons["columns"].setChecked(True)
        lp.addLayout(mode_row)

        # N / row / col row: placement fields
        n_row = QHBoxLayout()
        self.n_label = QLabel("columns:")
        self.n_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        n_row.addWidget(self.n_label)
        self.cols_spin = QSpinBox()
        self.cols_spin.setToolTip(
            "columns mode: number of columns /\n"
            "rows mode: number of rows /\n"
            "grid mode: rows AND columns of the grid /\n"
            "slots mode: N x N slots /\n"
            "free mode: number of Tile columns")
        self.cols_spin.setRange(1, 8)
        self.cols_spin.setValue(3)
        self.cols_spin.valueChanged.connect(lambda _: self._relayout())
        n_row.addWidget(self.cols_spin)
        self.row_label = QLabel("row:")
        self.row_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        n_row.addWidget(self.row_label)
        self.row_spin = QSpinBox()
        self.row_spin.setToolTip(
            "grid mode: insert position / slots mode: target cell\n"
            "for Add pane")
        self.row_spin.setRange(0, 63)
        self.row_spin.setValue(0)
        n_row.addWidget(self.row_spin)
        self.col_label = QLabel("col:")
        self.col_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        n_row.addWidget(self.col_label)
        self.col_spin = QSpinBox()
        self.col_spin.setToolTip(
            "grid mode: insert position / slots mode: target cell\n"
            "for Add pane")
        self.col_spin.setRange(0, 63)
        self.col_spin.setValue(0)
        n_row.addWidget(self.col_spin)
        # highlight the (row, col) target slot
        self.row_spin.valueChanged.connect(self._target_highlight)
        self.col_spin.valueChanged.connect(self._target_highlight)
        n_row.addStretch()
        lp.addLayout(n_row)

        # view picker + params + Add + Refresh
        add_row = QHBoxLayout()
        view_label = QLabel("View:")
        view_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        add_row.addWidget(view_label)
        self.view_combo = QComboBox()
        self.view_combo.setMinimumWidth(160)
        add_row.addWidget(self.view_combo)
        self.params_edit = QLineEdit()
        self.params_edit.setPlaceholderText(
            'params JSON, e.g. {"filter":"rip,rsp"}')
        add_row.addWidget(self.params_edit, 1)
        add_btn = QPushButton("Add pane")
        add_btn.setToolTip(
            "Register the selected view (with the params from the text\n"
            "field) and add a pane for it — at the row:/col: target\n"
            "in grid/slots modes")
        add_btn.setFixedHeight(26)
        add_btn.clicked.connect(self._add_pane)
        add_row.addWidget(add_btn)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setToolTip("Reload the list of available views\n"
                               "from the server")
        refresh_btn.setFixedHeight(26)
        refresh_btn.clicked.connect(self._refresh_views)
        add_row.addWidget(refresh_btn)
        rmall_btn = QPushButton("Remove all")
        rmall_btn.setToolTip("Unregister every pane and clear the pane area "
                             "(server-side registrations drop too)")
        rmall_btn.setFixedHeight(26)
        rmall_btn.clicked.connect(self._remove_all_panes)
        add_row.addWidget(rmall_btn)
        lp.addLayout(add_row)

        # layout save/load + tile
        layout_row = QHBoxLayout()
        layout_label = QLabel("Layout:")
        layout_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        layout_row.addWidget(layout_label)
        self.layout_combo = QComboBox()
        self.layout_combo.setMinimumWidth(140)
        self.layout_combo.setToolTip("Saved layouts from "
                                     "~/.config/gdbrpc/layouts/")
        layout_row.addWidget(self.layout_combo)
        save_btn = QPushButton("Save")
        save_btn.setToolTip("Save the current arrangement (panes, mode,\n"
                            "sizes/positions) under the picked name")
        save_btn.setFixedHeight(26)
        save_btn.clicked.connect(self._save_layout)
        layout_row.addWidget(save_btn)
        load_btn = QPushButton("Load")
        load_btn.setToolTip("Replace the current panes with the selected\n"
                            "saved layout")
        load_btn.setFixedHeight(26)
        load_btn.clicked.connect(self._load_layout)
        layout_row.addWidget(load_btn)
        tile_btn = QPushButton("Tile")
        tile_btn.setToolTip(
            "Re-distribute pane sizes evenly.\n"
            "free: auto-arrange subwindows / slots: equal rows+columns /\n"
            "columns/rows/grid: equal splitter shares")
        tile_btn.setFixedHeight(26)
        tile_btn.clicked.connect(self._tile)
        layout_row.addWidget(tile_btn)
        self.snap_btn = QPushButton("Snap")
        self.snap_btn.setToolTip(
            "free mode: snap panes to the MDI borders and to the\n"
            "edges of neighbouring panes while dragging (toggle)")
        self.snap_btn.setCheckable(True)
        self.snap_btn.setChecked(True)
        self.snap_btn.setFixedHeight(26)
        self.snap_btn.toggled.connect(self._set_snap)
        layout_row.addWidget(self.snap_btn)
        layout_row.addStretch()
        lp.addLayout(layout_row)
        top_row.addWidget(layout_panel, 1)   # takes the extra width

        # -- debug controls panel: buttons underneath each other --
        debug_panel = QFrame()
        debug_panel.setFrameShape(QFrame.Shape.StyledPanel)
        dp = QVBoxLayout(debug_panel)
        dp.setContentsMargins(8, 4, 8, 4)
        dp.setSpacing(4)
        dbg_label = QLabel("Debug:")
        dbg_label.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        dp.addWidget(dbg_label)
        for cmd in ("continue", "step", "next"):
            btn = QPushButton(cmd)
            btn.setToolTip(f"Run the '{cmd}' command via RPC "
                           "(non-blocking; panes refresh on the\n"
                           "next stop — requires the dbg plugin)")
            btn.setFixedHeight(26)
            btn.clicked.connect(
                lambda _=False, c=cmd: self._run_command(c))
            dp.addWidget(btn)
        dp.addStretch()
        top_row.addWidget(debug_panel)

        layout.addLayout(top_row)

        self.grid_container = QWidget()
        self.grid = QGridLayout(self.grid_container)
        self.grid.setContentsMargins(0, 0, 0, 0)
        # stretch=1: the pane grid takes all remaining vertical space
        layout.addWidget(self.grid_container, 1)
        self._refresh_layout_combo()

    # -- panes -----------------------------------------------------------

    def _set_mode(self, mode):
        if mode not in MODES or mode == self.mode:
            return
        self.mode = mode
        self.n_label.setText(MODE_N_LABEL.get(mode, "N:"))
        # row:/col: placement is the Add-pane target in every grid-ish
        # mode (insert position in columns/rows/grid, cell in slots);
        # only free mode has no grid, so nothing to target there
        gridish = mode != "free"
        for w in (self.row_spin, self.col_spin):
            w.setEnabled(gridish)
        for w in (self.row_label, self.col_label):
            w.setEnabled(gridish)
        # N applies to all modes: column/row/grid count — and in free
        # mode it is the Tile column count (row:/col: have no grid there)
        self.cols_spin.setEnabled(True)
        if mode == "slots":
            # entering slots mode with unassigned panes: fill them
            # row-major into the free cells (instead of dumping them all
            # onto the shelf)
            n = max(1, self.cols_spin.value())
            cells = [(r, c) for r in range(n) for c in range(n)]
            taken = set(self.slot_assign.values())
            free = [cell for cell in cells if cell not in taken]
            for view in list(self.panes):
                if self.slot_assign.get(view) is None and free:
                    self.slot_assign[view] = free.pop(0)
        self._relayout()
        # after a rebuild the row:/col: fields may point elsewhere:
        # re-derive the target from the (kept) field values
        self._target_highlight()

    def _set_snap(self, on):
        """Toggle free-mode snapping to borders/neighbours."""
        self.snap_enabled = bool(on)

    def _tile(self):
        """Re-distribute pane sizes evenly.

        - free: OUR OWN tiling — row-major into N columns (the N field),
          deterministic (Qt's tileSubWindows() ignores it and produces
          arbitrary one-row/one-column arrangements)
        - slots: equal row heights + column widths across the slot grid
        - columns/rows/grid: equal splitter shares
        """
        if getattr(self, "mdi", None) is not None:
            subs = self.mdi.subWindowList()
            count = len(subs)
            if not count:
                return
            n = max(1, self.cols_spin.value())
            cols = min(n, count)
            rows = (count + cols - 1) // cols
            vw = self.mdi.viewport().width()
            vh = self.mdi.viewport().height()
            cw = vw // cols
            rh = vh // rows
            for i, sub in enumerate(subs):
                sub.setGeometry((i % cols) * cw, (i // cols) * rh,
                                 cw, rh)
            return
        gs = getattr(self, "slots_splitter", None)
        if gs is not None and gs.count():
            for i in range(gs.count()):
                row = gs.widget(i)
                if row.count() > 1:
                    row.setSizes([1] * row.count())
            gs.setSizes([1] * gs.count())
            return
        outer = getattr(self, "splitter", None)
        if outer is not None and outer.count():
            for i in range(outer.count()):
                inner = outer.widget(i)
                if inner.count() > 1:
                    inner.setSizes([1] * inner.count())
            outer.setSizes([1] * outer.count())

    def _add_pane(self, view=None, params=None):
        if view is None:
            view = self.view_combo.currentText().strip()
        if not view:
            # combo empty — maybe the initial refresh was missed or the
            # server just started: pull the view list once more before
            # giving up
            self._refresh_views()
            view = self.view_combo.currentText().strip()
        if not view:
            self.status_label.setText(
                "no views: server unreachable or no plugins loaded "
                "(restart gdb with GDBRPC_AUTOLOAD=1)"
            )
            QMessageBox.information(
                self, "gdbrpc",
                "No views available.\n\n"
                "Either no gdb with the gdbrpc server is running, or no "
                "plugins are loaded server-side.\n\n"
                "Check the status line at the top of this view, and make "
                "sure gdb was (re)started — plugins load at gdb startup "
                "(GDBRPC_AUTOLOAD=1).",
            )
            return
        if params is None:
            raw = self.params_edit.text().strip()
            params = {}
            if raw:
                try:
                    params = json.loads(raw)
                except Exception as e:
                    QMessageBox.warning(self, "gdbrpc",
                                        f"invalid params JSON: {e}")
                    return
                if not isinstance(params, dict):
                    QMessageBox.warning(self, "gdbrpc",
                                        "params must be a JSON object")
                    return
        # slots mode: reject the add BEFORE creating anything when the
        # grid is full and the target cell is occupied — silently
        # overwriting a pane (grid full => nothing added) is never right
        if getattr(self, "mode", "columns") == "slots":
            r0 = self.row_spin.value()
            c0 = self.col_spin.value()
            n0 = max(1, self.cols_spin.value())
            if r0 < n0 and c0 < n0:
                occupied = any(
                    p == (r0, c0) and v != view
                    for v, p in self.slot_assign.items()
                )
                if occupied and self._next_free_cell() is None:
                    QMessageBox.warning(
                        self, "gdbrpc",
                        f"The {n0} x {n0} slots grid is full — adding "
                        "would silently overwrite the pane in the "
                        f"target cell ({r0},{c0}).\n\n"
                        "Increase N, remove a pane, or drop a title onto "
                        "the cell you want replaced.\n"
                        "(Nothing was added.)",
                    )
                    return
        old = self.panes.pop(view, None)
        if old is not None:
            self._remove_pane(old)
        pane = Pane(view, params, on_remove=self._remove_pane)
        pane.dashboard = self
        # grid-ish modes: insert at the (row, col) target position
        index = None
        mode_now = getattr(self, "mode", "columns")
        if mode_now in ("grid", "columns"):
            r = self.row_spin.value()
            c = self.col_spin.value()
            n = max(1, self.cols_spin.value())
            index = min(r * n + c, len(self.panes))
        elif mode_now == "rows":
            r = self.row_spin.value()
            c = self.col_spin.value()
            n = max(1, self.cols_spin.value())
            index = min(c * n + r, len(self.panes))
        if index is None:
            self.panes[view] = pane
        else:
            items = list(self.panes.items())
            items.insert(index, (view, pane))
            self.panes = dict(items)
        # slots mode: add pane directly into the (row, col) slot
        if getattr(self, "mode", "columns") == "slots":
            r = self.row_spin.value()
            c = self.col_spin.value()
            n = max(1, self.cols_spin.value())
            if r < n and c < n:
                # occupied target slot: OVERWRITE — the occupant pane is
                # removed (unregistered), not moved to the shelf
                occupant = next(
                    (v for v, p in self.slot_assign.items()
                     if p == (r, c) and v != view),
                    None,
                )
                if occupant is not None and occupant in self.panes:
                    self._remove_pane(self.panes[occupant])
                self.slot_assign[view] = (r, c)
            # else: stays on the shelf until dragged into a slot
            # advance row:/col: to the next free cell so the next Add
            # fills the grid instead of overwriting this pane
            nxt = self._next_free_cell()
            if nxt is not None:
                self.row_spin.setValue(nxt[0])
                self.col_spin.setValue(nxt[1])
        elif mode_now in ("columns", "grid", "rows"):
            # grid-ish splitter modes: the pane was inserted at the
            # (row, col) target index — advance the fields so the next
            # Add appends naturally instead of inserting at 0 again
            n = max(1, self.cols_spin.value())
            r0, c0 = self.row_spin.value(), self.col_spin.value()
            idx = (r0 * n + c0) if mode_now != "rows" else (c0 * n + r0)
            idx += 1
            r1, c1 = (idx // n, idx % n) if mode_now != "rows" \
                else (idx % n, idx // n)
            self.row_spin.setValue(r1)
            self.col_spin.setValue(c1)
        self._relayout()
        if getattr(self, "session", None) is not None:
            # disconnected: no session — _connect re-registers all panes
            self.session.register(view, params)

    def _next_free_cell(self):
        """slots mode: first unassigned cell (row-major) or None."""
        n = max(1, self.cols_spin.value())
        taken = set(self.slot_assign.values())
        for r in range(n):
            for c in range(n):
                if (r, c) not in taken:
                    return (r, c)
        return None

    def _remove_all_panes(self):
        """Unregister every pane (client widgets + server-side view
        registrations) and clear the pane area."""
        for pane in list(self.panes.values()):
            self._remove_pane(pane)

    def _remove_pane(self, pane):
        view = pane.view
        if view in self.panes:
            del self.panes[view]
        self.slot_assign.pop(view, None)
        pane.setParent(None)   # detach in any mode (slot, splitter, mdi)
        pane.deleteLater()
        self._relayout()
        try:
            self.session.request("views.unregister", {"name": view})
        except Exception:
            pass  # not connected / not registered: fine

    def _relayout(self):
        """(Re)build the pane area. Mode (radio buttons, saved in layouts):

        - columns: N columns; panes fill across, then down (row-major):
          an outer HORIZONTAL splitter of vertical column splitters.
        - rows: N rows; panes fill DOWN first, then to the next column
          (column-major): an outer VERTICAL splitter of horizontal row
          splitters.
        - grid: N x N cells filled row-major (extra panes wrap into
          further rows): outer VERTICAL splitter of N-wide row splitters.
        """
        # capture the current pane sizes BEFORE tearing anything down:
        # every rebuild (_relayout runs on Add/Remove/N change) must keep
        # the user's slot/pane sizes — unrelated panes must NOT resize
        captured = self._capture_sizes()
        # tear down the previous pane-area widget (splitter or mdi)
        old = getattr(self, "splitter", None)
        if old is not None:
            self.grid.removeWidget(old)
            old.deleteLater()
            self.splitter = None
        old = getattr(self, "mdi", None)
        if old is not None:
            self.grid.removeWidget(old)
            old.deleteLater()
            self.mdi = None
        # stale slots state would confuse _layout_state/_apply_layout_state
        self.slots_map = None
        self.slots_splitter = None
        self.shelf_layout = None
        mode = getattr(self, "mode", "columns")
        n = max(1, self.cols_spin.value())
        # slots mode builds its grid even with zero panes (you should
        # see the slots and the Add-pane target on a fresh dashboard)
        if mode == "slots":
            self._build_slots_grid(n)
            self._restore_sizes(captured)
            return

        panes = list(self.panes.values())

        if panes and mode == "free":
            # independent subwindows: every pane freely movable and
            # resizable on its own — no splitter coupling at all.
            # Frameless subwindows: no Qt title bar — panes keep only
            # their own header row (title + Remove), dragged via the
            # DragLabel just like in slots mode.
            mdi = QMdiArea()
            self.mdi = mdi
            for pane in panes:
                sub = QMdiSubWindow()
                sub.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
                sub.setWindowFlags(
                    Qt.WindowType.Window
                    | Qt.WindowType.CustomizeWindowHint
                    | Qt.WindowType.FramelessWindowHint
                )
                sub.setWidget(pane)
                sub.setWindowTitle(pane.view)
                mdi.addSubWindow(sub)
            self.grid.addWidget(mdi)
            # keep the user's positions; new panes get tiled defaults
            self._restore_sizes(captured)

        elif panes and mode == "rows":
            count = min(n, len(panes))
            outer = QSplitter(Qt.Orientation.Vertical)
            for r in range(count):
                inner = QSplitter(Qt.Orientation.Horizontal)
                inner.setChildrenCollapsible(False)
                for pane in panes[r::count]:
                    inner.addWidget(pane)
                outer.addWidget(inner)
            outer.setChildrenCollapsible(False)
            self.splitter = outer
            self.grid.addWidget(outer)
            self._restore_sizes(captured)

        elif panes and mode == "grid":
            outer = QSplitter(Qt.Orientation.Vertical)
            for chunk in [panes[i:i + n] for i in range(0, len(panes), n)]:
                inner = QSplitter(Qt.Orientation.Horizontal)
                inner.setChildrenCollapsible(False)
                for pane in chunk:
                    inner.addWidget(pane)
                outer.addWidget(inner)
            outer.setChildrenCollapsible(False)
            self.splitter = outer
            self.grid.addWidget(outer)
            self._restore_sizes(captured)

        elif panes:  # columns
            count = min(n, len(panes))
            outer = QSplitter(Qt.Orientation.Horizontal)
            for c in range(count):
                inner = QSplitter(Qt.Orientation.Vertical)
                inner.setChildrenCollapsible(False)
                for pane in panes[c::count]:
                    inner.addWidget(pane)
                outer.addWidget(inner)
            outer.setChildrenCollapsible(False)
            self.splitter = outer
            self.grid.addWidget(outer)
            self._restore_sizes(captured)

        self._target_highlight()
        self._update_grips()

    def _capture_sizes(self):
        """Snapshot of the current pane-area sizes, restorable after a
        rebuild (see _relayout/_restore_sizes)."""
        if getattr(self, "mdi", None) is not None:
            geo = {}
            for view, pane in self.panes.items():
                sub = pane.parent()
                if isinstance(sub, QMdiSubWindow):
                    g = sub.geometry()
                    geo[view] = [g.x(), g.y(), g.width(), g.height()]
            return {"kind": "free", "geo": geo}
        gs = getattr(self, "slots_splitter", None)
        if gs is not None and gs.count():
            return {
                "kind": "slots",
                "grid": gs.sizes(),
                "rows": [gs.widget(i).sizes() for i in range(gs.count())],
                "area": (self.splitter.sizes()
                         if self.splitter is not None else []),
            }
        outer = getattr(self, "splitter", None)
        if outer is not None and outer.count():
            return {
                "kind": "splitter",
                "outer": outer.sizes(),
                "inner": [outer.widget(i).sizes()
                          for i in range(outer.count())],
            }
        return {}

    def _restore_sizes(self, captured):
        """Apply a _capture_sizes snapshot to the (freshly built) pane
        area. Sizes are only applied where the structure matches — new
        rows/columns/panes keep their default share."""
        if not captured:
            return
        kind = captured.get("kind")
        if kind == "free":
            for view, rect in captured.get("geo", {}).items():
                pane = self.panes.get(view)
                if pane is None:
                    continue
                sub = pane.parent()
                if isinstance(sub, QMdiSubWindow) and len(rect) == 4:
                    sub.setGeometry(*rect)
            return
        if kind == "slots":
            gs = getattr(self, "slots_splitter", None)
            if gs is None:
                return
            grid_sizes = captured.get("grid") or []
            if len(grid_sizes) == gs.count():
                gs.setSizes(grid_sizes)
            for i, sizes in enumerate(captured.get("rows") or []):
                if i < gs.count() and len(sizes) == gs.widget(i).count():
                    gs.widget(i).setSizes(sizes)
            area = captured.get("area") or []
            if (self.splitter is not None
                    and len(area) == self.splitter.count()):
                self.splitter.setSizes(area)
            return
        if kind == "splitter":
            outer = getattr(self, "splitter", None)
            if outer is None:
                return
            outer_sizes = captured.get("outer") or []
            if len(outer_sizes) == outer.count():
                outer.setSizes(outer_sizes)
            for i, sizes in enumerate(captured.get("inner") or []):
                if i >= outer.count():
                    break
                inner = outer.widget(i)
                # children are splitters in the matching mode — but the
                # structure may differ across mode switches (e.g. the
                # shelf widget in slots mode): only apply where it fits
                if isinstance(inner, QSplitter) and len(sizes) == inner.count():
                    inner.setSizes(sizes)

    def _layout_state(self):
        """Current pane-area sizes (saved with layouts so pane sizes
        survive save/load). Splitter modes: outer + inner splitter sizes.
        Free mode: subwindow geometry per pane. Slots mode: the slot
        assignments (shelf panes are implicit)."""
        state = {}
        if getattr(self, "mdi", None) is not None:
            geo = {}
            for view, pane in self.panes.items():
                sub = pane.parent()
                if isinstance(sub, QMdiSubWindow):
                    g = sub.geometry()
                    geo[view] = [g.x(), g.y(), g.width(), g.height()]
            state["free_geometry"] = geo
            return state
        if getattr(self, "slots_map", None) is not None:
            state["slots"] = {
                view: [r, c]
                for view, (r, c) in self.slot_assign.items()
                if view in self.panes
                and (r, c) in self.slots_map
            }
            assigned = set(state["slots"])
            state["shelf"] = [
                view for view in self.panes if view not in assigned
            ]
            # resizable slots: remember row heights (+ grid vs shelf share)
            gs = getattr(self, "slots_splitter", None)
            if gs is not None:
                state["slots_row_sizes"] = [
                    gs.widget(i).sizes() for i in range(gs.count())
                ]
                state["slots_area_size"] = (
                    self.splitter.sizes()
                    if self.splitter is not None else []
                )
            return state
        outer = getattr(self, "splitter", None)
        if outer is None:
            return state
        state["outer_sizes"] = outer.sizes()
        state["inner_sizes"] = [
            outer.widget(i).sizes() for i in range(outer.count())
        ]
        return state

    def _apply_layout_state(self, state):
        if getattr(self, "slots_map", None) is not None and "slots" in state:
            # slots mode: restore the assignments (order follows panes list;
            # the shelf gets everything unassigned)
            self.slot_assign = {
                view: (rc[0], rc[1])
                for view, rc in state["slots"].items()
            }
            for view in self.panes:
                self.slot_assign.setdefault(view, None)
            self.slot_assign = {
                v: p for v, p in self.slot_assign.items() if p is not None
            }
            self._place_slots()
            # restore saved slot sizes: row heights + column widths
            gs = getattr(self, "slots_splitter", None)
            if gs is not None:
                row_sizes = state.get("slots_row_sizes") or []
                for i, sizes in enumerate(row_sizes):
                    if i < gs.count() and sizes:
                        gs.widget(i).setSizes(sizes)
                area = state.get("slots_area_size") or []
                if area and self.splitter is not None:
                    self.splitter.setSizes(area)
            return
        if getattr(self, "mdi", None) is not None:
            geo = state.get("free_geometry") or {}
            for view, rect in geo.items():
                pane = self.panes.get(view)
                if pane is None:
                    continue
                sub = pane.parent()
                if isinstance(sub, QMdiSubWindow) and len(rect) == 4:
                    sub.setGeometry(*rect)
            # the first application can be undone by the pending teardown
            # (deleteLater) of the previous pane area activating the mdi
            # layout — re-apply once the event loop settled
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(
                0, lambda: self._apply_free_geometry(geo)
            )
            return
        outer = getattr(self, "splitter", None)
        if outer is None:
            return
        # "col_sizes"/"row_sizes" are the pre-mode-era key names
        outer_sizes = (state.get("outer_sizes")
                       or state.get("col_sizes") or [])
        inner_sizes = (state.get("inner_sizes")
                       or state.get("row_sizes") or [])
        if outer_sizes:
            outer.setSizes(outer_sizes)
        for i, sizes in enumerate(inner_sizes):
            if i < outer.count() and sizes:
                outer.widget(i).setSizes(sizes)

    def _build_slots_grid(self, n):
        """slots mode: N x N drop-target slots + a shelf for unplaced
        panes; panes are dragged by their title (DragLabel) into cells.
        The slots sit in a splitter grid (rows of horizontal splitters
        inside a vertical one): every slot is resizable in BOTH
        directions via the adjacent splitter handles. Built even with
        zero panes — you should see the slots and the Add-pane target."""
        self.slots_map = {}
        for r in range(n):
            for c in range(n):
                slot = Slot(r, c, on_drop=self._drop_on_slot)
                slot.target_picked.connect(self._pick_slot_target)
                self.slots_map[(r, c)] = slot
        grid_split = QSplitter(Qt.Orientation.Vertical)
        grid_split.setChildrenCollapsible(False)
        for r in range(n):
            inner = QSplitter(Qt.Orientation.Horizontal)
            inner.setChildrenCollapsible(False)
            for c in range(n):
                inner.addWidget(self.slots_map[(r, c)])
            grid_split.addWidget(inner)
        self.slots_splitter = grid_split
        shelf = QWidget()
        self.shelf_layout = QHBoxLayout(shelf)
        self.shelf_layout.setContentsMargins(0, 0, 0, 0)
        shelf.setToolTip("unplaced panes: drag a title into a slot")
        outer = QSplitter(Qt.Orientation.Vertical)
        outer.addWidget(grid_split)
        outer.addWidget(shelf)
        outer.setChildrenCollapsible(False)
        self.splitter = outer
        self.grid.addWidget(outer)
        self._place_slots()
        self._target_highlight()

    def _update_grips(self):
        """Show the resize grips only on free-mode panes (frameless
        subwindows have no Qt resize borders — the grips replace
        them) and keep them on top of the pane content."""
        for pane in self.panes.values():
            free = isinstance(pane.parentWidget(), QMdiSubWindow)
            for g in pane.grips.values():
                g.setVisible(free)
                if free:
                    g.raise_()

    def _target_highlight(self, *_):
        """Highlight the (row, col) target — where Add pane will place:

        - slots: the slot cell at (r, c)
        - columns/grid: the pane at row-major index r*N+c (the new pane
          is inserted at that position)
        - rows: the pane at column-major index c*N+r
        - free: nothing (no grid — free placement)
        """
        mode = getattr(self, "mode", "columns")
        if mode == "free":
            return
        r = self.row_spin.value()
        c = self.col_spin.value()
        n = max(1, self.cols_spin.value())
        if mode == "slots":
            if not self.slots_map:
                return
            for cell, slot in self.slots_map.items():
                slot.set_target(cell == (r, c))
            # panes: keep grid indices + pick wiring alive so a body
            # click can pick the pane's cell as target
            for view, pane in self.panes.items():
                cell = self.slot_assign.get(view)
                pane.set_grid_index(
                    cell[0] * n + cell[1] if cell else None
                )
                pane.target_picked = self._pick_pane_target
                pane.set_target(False)
            return
        index = r * n + c if mode != "rows" else c * n + r
        for i, pane in enumerate(self.panes.values()):
            pane.set_grid_index(i)
            pane.target_picked = self._pick_pane_target
            pane.set_target(i == index)

    def _pick_pane_target(self, index):
        """Click on a pane body: move the Add-pane target there — derive
        (row, col) from the pane's grid index and set the fields."""
        mode = getattr(self, "mode", "columns")
        if mode == "free":
            return
        n = max(1, self.cols_spin.value())
        if mode == "rows":
            r, c = index % n, index // n
        else:  # columns / grid: row-major
            r, c = index // n, index % n
        self.row_spin.setValue(r)
        self.col_spin.setValue(c)

    def _pick_slot_target(self, r, c):
        """Click on a slot: move the Add-pane target there."""
        self.row_spin.setValue(r)
        self.col_spin.setValue(c)

    def _place_slots(self):
        """slots mode: fill the slots from self.slot_assign, all other
        panes onto the shelf."""
        slots_map = getattr(self, "slots_map", None)
        if slots_map is None:
            return
        for slot in slots_map.values():
            slot.clear_pane()
        shelf = getattr(self, "shelf_layout", None)
        if shelf is not None:
            i = shelf.count() - 1
            while i >= 0:
                w = shelf.itemAt(i).widget()
                if w is not None:
                    w.setParent(None)
                i -= 1
        assigned = set()
        for view, (r, c) in self.slot_assign.items():
            if view in self.panes and (r, c) in slots_map:
                slots_map[(r, c)].set_pane(self.panes[view])
                assigned.add(view)
        for view, pane in self.panes.items():
            if view not in assigned and shelf is not None:
                shelf.addWidget(pane)

    def _drop_on_slot(self, slot, view):
        """slots mode: drop of a pane title onto a slot.

        - slot-to-slot: swap (non-destructive rearrangement)
        - shelf-to-slot: overwrite — an occupant is removed
          (unregistered), not parked on the shelf
        """
        if view not in self.panes:
            return
        target = (slot.row, slot.col)
        source = self.slot_assign.get(view)  # None if from the shelf
        # find the current occupant of the target slot (if any)
        occupant = next(
            (v for v, p in self.slot_assign.items() if p == target
             and v != view),
            None,
        )
        if source is not None and occupant is not None:
            self.slot_assign[occupant] = source   # swap
        elif occupant is not None:
            # shelf drop onto an occupied cell: OVERWRITE the occupant
            if occupant in self.panes:
                self._remove_pane(self.panes[occupant])
        self.slot_assign[view] = target
        self._place_slots()

    def _apply_free_geometry(self, geo):
        """Re-apply free-mode subwindow geometries (deferred pass)."""
        for view, rect in geo.items():
            pane = self.panes.get(view)
            if pane is None:
                continue
            sub = pane.parent()
            if isinstance(sub, QMdiSubWindow) and len(rect) == 4:
                sub.setGeometry(*rect)

    # -- rpc helpers (gui thread) -----------------------------------------

    def _refresh_views(self):
        """Refresh the view combo. If no plugins are loaded server-side,
        offer to load them all (plugins are lazy — a fresh gdb session has
        none loaded, and the dashboard is useless without views)."""
        try:
            views = self.session.request("views.list")
        except Exception:
            self.view_combo.clear()
            return
        if not views:
            answer = QMessageBox.question(
                self, "gdbrpc",
                "No views available: no plugins are loaded on the server "
                "(plugins load lazily per gdb session).\n\n"
                "Load ALL discovered plugins now?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.view_combo.clear()
                return
            try:
                self.session.request("plugins.load_all")
                views = self.session.request("views.list")
            except Exception as e:
                QMessageBox.warning(self, "gdbrpc", f"load_all failed: {e}")
                views = []
        current = self.view_combo.currentText()
        self.view_combo.clear()
        for v in sorted(views, key=lambda x: x["name"]):
            self.view_combo.addItem(v["name"])
        if current in [self.view_combo.itemText(i)
                       for i in range(self.view_combo.count())]:
            self.view_combo.setCurrentText(current)

    def _run_command(self, cmd):
        try:
            result = self.session.request(
                "commands.execute", {"name": cmd}
            )
            self.status_label.setText(f"{cmd}: ok {json.dumps(result)}")
        except Exception as e:
            self.status_label.setText(f"{cmd} failed: {e}")

    # -- layouts -------------------------------------------------------------

    def _refresh_layout_combo(self):
        self.layout_combo.clear()
        LAYOUTS_DIR.mkdir(parents=True, exist_ok=True)
        for f in sorted(LAYOUTS_DIR.glob("*.json")):
            self.layout_combo.addItem(f.stem)

    def _save_layout(self):
        name, ok = QInputDialog.getText(
            self, "Save layout", "Layout name:"
        )
        name = (name or "").strip()
        if not ok or not name:
            return
        data = {
            "mode": self.mode,
            "cols": self.cols_spin.value(),
            "snap": self.snap_enabled,
            "panes": [
                {"view": p.view, "params": p.params}
                for p in self.panes.values()
            ],
        }
        data.update(self._layout_state())
        LAYOUTS_DIR.mkdir(parents=True, exist_ok=True)
        (LAYOUTS_DIR / f"{name}.json").write_text(json.dumps(data, indent=2))
        self._refresh_layout_combo()
        self.layout_combo.setCurrentText(name)

    def _load_layout(self):
        name = self.layout_combo.currentText()
        if not name:
            return
        path = LAYOUTS_DIR / f"{name}.json"
        try:
            data = json.loads(path.read_text())
        except Exception as e:
            QMessageBox.warning(self, "gdbrpc", f"cannot read layout: {e}")
            return
        mode = data.get("mode", "columns")
        if mode in self.mode_buttons:
            self.mode_buttons[mode].setChecked(True)  # fires _set_mode
        self.cols_spin.setValue(int(data.get("cols", 3)))
        self.snap_btn.setChecked(bool(data.get("snap", True)))
        for pane in list(self.panes.values()):
            self._remove_pane(pane)
        for p in data.get("panes", []):
            self._add_pane(p["view"], p.get("params", {}))
        # apply saved splitter sizes AFTER the panes are added
        self._apply_layout_state(data)


class GdbrpcDashboardPlugin(BasePlugin):
    name = "gdbrpc"
    description = "Live GDB view dashboard (via the gdbrpc RPC server)"

    def create_view(self) -> QWidget:
        return Dashboard()


PLUGIN_CLASS = GdbrpcDashboardPlugin