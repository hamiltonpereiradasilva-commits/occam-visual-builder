from os import environ as _occam_mouse_environ
from PySide6.QtCore import (
    Qt, QObject, QEvent, QTimer
)

from PySide6.QtWidgets import (
    QApplication, QWidget, QScrollArea
)


class FormResizeHandle(QWidget):

    CURSORS = {
        "NW": Qt.CursorShape.SizeFDiagCursor,
        "SE": Qt.CursorShape.SizeFDiagCursor,
        "NE": Qt.CursorShape.SizeBDiagCursor,
        "SW": Qt.CursorShape.SizeBDiagCursor,
        "N": Qt.CursorShape.SizeVerCursor,
        "S": Qt.CursorShape.SizeVerCursor,
        "W": Qt.CursorShape.SizeHorCursor,
        "E": Qt.CursorShape.SizeHorCursor,
    }

    def __init__(self, controller, direction):

        super().__init__(controller.canvas)

        self.controller = controller
        self.direction = direction

        self.setObjectName(
            "FormResizeHandle_" + direction
        )

        self.setFixedSize(12, 12)

        self.setMouseTracking(True)

        self.setCursor(self.CURSORS[direction])

        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            False
        )

        self.setStyleSheet(
            "background-color: white;"
            "border: 2px solid #3488d8;"
        )

        self.setToolTip(
            "Redimensionar Form1: " + direction
        )


class FormResizeController(QObject):

    def __init__(self, window):

        super().__init__(window)

        self.window = window
        self.canvas = window.canvas
        self.frame = self.canvas.parentWidget()

        self.active = False
        self.direction = None
        self.origin = None
        self.initial_size = None
        self.before = None
        self.moves = 0

        self.scroll = None

        parent = self.frame

        while parent is not None:

            if isinstance(parent, QScrollArea):
                self.scroll = parent
                break

            parent = parent.parentWidget()

        self.handles = {
            direction: FormResizeHandle(self, direction)
            for direction in (
                "NW", "N", "NE", "W",
                "E", "SW", "S", "SE"
            )
        }

        self.canvas.setMouseTracking(True)

        self.canvas.form_resized.connect(
            self.geometry_changed
        )

        self.canvas.selected.connect(
            self.selection_changed
        )

        QApplication.instance().installEventFilter(self)

        self.selection_changed(window.current_item)

        QTimer.singleShot(0, self.position_handles)

        if _occam_mouse_environ.get("OCCAM_DEBUG_MOUSE") == "1":
            print("CENTRAL_MOUSE_FILTER=INSTALLED", flush=True)

    def belongs_to_form(self, widget):

        if not isinstance(widget, QWidget):
            return False

        return (
            widget is self.frame
            or self.frame.isAncestorOf(widget)
        )

    def direction_at(self, global_pos):

        p = self.canvas.mapFromGlobal(global_pos)

        x, y = p.x(), p.y()

        w = self.canvas.width()
        h = self.canvas.height()

        margin = 12

        if not (
            0 <= x < w
            and 0 <= y < h
        ):
            return None

        vertical = ""

        if y < margin:
            vertical = "N"
        elif y >= h - margin:
            vertical = "S"

        horizontal = ""

        if x < margin:
            horizontal = "W"
        elif x >= w - margin:
            horizontal = "E"

        return vertical + horizontal or None

    def anchor_form(self):

        host = self.frame.parentWidget()

        if host is not None:

            layout = host.layout()

            if layout is not None:

                layout.setAlignment(
                    self.frame,
                    Qt.AlignmentFlag.AlignLeft
                    | Qt.AlignmentFlag.AlignTop
                )

                layout.invalidate()
                layout.activate()

    def begin(self, direction, position):

        if not self.canvas.graphical_resize_allowed():
            return False

        self.anchor_form()

        self.canvas.select(None)

        self.direction = direction
        self.origin = position

        self.initial_size = (
            self.canvas.width(),
            self.canvas.height()
        )

        self.before = self.canvas.snapshot()

        self.moves = 0
        self.active = True

        self.canvas.grabMouse()

        if _occam_mouse_environ.get("OCCAM_DEBUG_MOUSE") == "1":
            print(
                "NATIVE_MOUSE_PRESS",
                direction,
                self.initial_size,
                flush=True
            )

    def move(self, position):

        delta = position - self.origin

        width, height = self.initial_size

        if "E" in self.direction:
            width += delta.x()

        if "W" in self.direction:
            width -= delta.x()

        if "S" in self.direction:
            height += delta.y()

        if "N" in self.direction:
            height -= delta.y()

        self.canvas.resize_form(
            width, height, record=False, graphical=True
        )

        self.moves += 1

        if _occam_mouse_environ.get("OCCAM_DEBUG_MOUSE") == "1":
            print(
                "NATIVE_MOUSE_MOVE",
                self.direction,
                self.canvas.width(),
                self.canvas.height(),
                flush=True
            )

    def finish(self, position):

        self.move(position)

        before = self.before

        self.active = False

        self.canvas.releaseMouse()

        self.canvas.commit(before)

        if _occam_mouse_environ.get("OCCAM_DEBUG_MOUSE") == "1":
            print(
                "NATIVE_MOUSE_RELEASE",
                "MOVES=", self.moves,
                "SIZE=", self.canvas.width(),
                self.canvas.height(),
                flush=True
            )

        self.before = None
        self.origin = None
        self.direction = None

    def eventFilter(self, watched, event):

        from shiboken6 import isValid
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()

        if app is None or QApplication.closingDown():
            return False

        if not isValid(self):
            return False

        window = getattr(self, 'window', None)

        if window is None or not isValid(window):
            return False

        if watched is None or not isValid(watched):
            return False

        kind = event.type()

        if not self.window.isVisible():
            return False

        if self.active:

            if kind == QEvent.Type.MouseMove:

                self.move(
                    event.globalPosition().toPoint()
                )

                event.accept()
                return True

            if (
                kind == QEvent.Type.MouseButtonRelease
                and event.button()
                == Qt.MouseButton.LeftButton
            ):

                self.finish(
                    event.globalPosition().toPoint()
                )

                event.accept()
                return True

        if not self.belongs_to_form(watched):
            return False

        if kind == QEvent.Type.MouseButtonPress:

            if event.button() != Qt.MouseButton.LeftButton:
                return False

            position = event.globalPosition().toPoint()

            direction = None

            if isinstance(watched, FormResizeHandle):

                direction = watched.direction

            elif watched is self.canvas:

                if self.window.current_item is None:

                    direction = self.direction_at(
                        position
                    )

            if (
                direction
                and self.canvas.graphical_resize_allowed()
            ):

                self.begin(direction, position)

                event.accept()
                return True

            if (
                watched is self.frame
                or watched.parentWidget() is self.frame
                and watched is not self.canvas
            ):

                self.canvas.select(None)

                self.position_handles()

        if (
            kind == QEvent.Type.MouseMove
            and watched is self.canvas
        ):

            direction = self.direction_at(
                event.globalPosition().toPoint()
            )

            if (
                direction
                and self.window.current_item is None
                and self.canvas.graphical_resize_allowed()
            ):

                self.canvas.setCursor(
                    FormResizeHandle.CURSORS[direction]
                )

            else:

                self.canvas.unsetCursor()

        return False

    def position_handles(self):

        w = self.canvas.width()
        h = self.canvas.height()

        positions = {
            "NW": (0, 0),
            "N": (w//2-6, 0),
            "NE": (w-12, 0),
            "W": (0, h//2-6),
            "E": (w-12, h//2-6),
            "SW": (0, h-12),
            "S": (w//2-6, h-12),
            "SE": (w-12, h-12),
        }

        for direction, handle in self.handles.items():

            handle.move(*positions[direction])
            handle.raise_()

    def selection_changed(self, item):

        self.position_handles()

        for handle in self.handles.values():

            handle.setVisible(item is None)
            handle.raise_()

    def geometry_changed(self, width, height):

        self.position_handles()

        if self.window.current_item is None:

            self.window.inspect_component(None)

        self.window.statusBar().showMessage(
            f"Form1 — {width} × {height}"
        )



# R4.2-R4: external form selection markers.

_original_handle_init = FormResizeHandle.__init__
_original_controller_init = FormResizeController.__init__


def _outer_handle_init(self, controller, direction):

    _original_handle_init(
        self, controller, direction
    )

    # Keep the existing mouse interaction area.
    # Draw a smaller square inside it.

    self.setParent(controller.frame)

    self.setFixedSize(12, 12)

    self.setStyleSheet(
        "background: transparent;"
        "border: none;"
    )

    self.setAttribute(
        Qt.WidgetAttribute.WA_TransparentForMouseEvents,
        False
    )


def _outer_handle_paint(self, event):

    from PySide6.QtGui import (
        QPainter, QColor, QPen
    )

    painter = QPainter(self)

    painter.setPen(
        QPen(QColor("#FFFFFF"), 1)
    )

    painter.setBrush(
        QColor("#3488D8")
    )

    painter.drawRect(2, 2, 7, 7)

    painter.end()


def _outer_position_handles(self):

    from shiboken6 import isValid

    if not isValid(self.frame):
        return

    width = self.frame.width()
    height = self.frame.height()

    positions = {
        "NW": (0, 0),
        "N": (width // 2 - 6, 0),
        "NE": (width - 12, 0),

        "W": (0, height // 2 - 6),
        "E": (width - 12, height // 2 - 6),

        "SW": (0, height - 12),
        "S": (width // 2 - 6, height - 12),
        "SE": (width - 12, height - 12),
    }

    selected = (
        self.window.current_item is None
    )

    for direction, handle in self.handles.items():

        if not isValid(handle):
            continue

        x, y = positions[direction]

        handle.move(
            max(0, x),
            max(0, y)
        )

        handle.setVisible(selected)

        if selected:
            handle.raise_()

        handle.update()


def _outer_controller_init(self, window):

    _original_controller_init(self, window)

    self.position_handles()

    QTimer.singleShot(
        0, self.position_handles
    )


FormResizeHandle.__init__ = _outer_handle_init
FormResizeHandle.paintEvent = _outer_handle_paint

FormResizeController.__init__ = _outer_controller_init
FormResizeController.position_handles = _outer_position_handles

FormResizeController._ovcl_outer_handles = True




# R4.2-R5: marker visibility follows pointer focus.

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid


_focus_previous_init = FormResizeController.__init__
_focus_previous_filter = FormResizeController.eventFilter
_focus_previous_position = FormResizeController.position_handles
_focus_previous_selection = FormResizeController.selection_changed


def _marker_visibility_policy(
    selected,
    pointer_inside,
    dragging,
    window_active
):

    return bool(
        window_active
        and selected
        and (pointer_inside or dragging)
    )


def _marker_refresh(self):

    if not isValid(self):
        return

    window = getattr(self, "window", None)
    frame = getattr(self, "frame", None)

    if window is None or not isValid(window):
        return

    if frame is None or not isValid(frame):
        return

    app = QApplication.instance()

    if app is None or QApplication.closingDown():
        return

    point = frame.mapFromGlobal(QCursor.pos())

    inside = frame.rect().contains(point)

    selected = window.current_item is None

    dragging = bool(getattr(self, "active", False))

    active_window = (
        window.isVisible()
        and window.isActiveWindow()
    )

    visible = (
        self.canvas.graphical_resize_allowed()
        and _marker_visibility_policy(
            selected,
            inside,
            dragging,
            active_window
        )
    )

    for handle in self.handles.values():

        if not isValid(handle):
            continue

        handle.setVisible(visible)

        if visible:
            handle.raise_()


def _marker_schedule_refresh(self):

    timer = getattr(self, "_marker_timer", None)

    if timer is not None and isValid(timer):
        timer.start(0)


def _marker_init(self, window):

    _focus_previous_init(self, window)

    self._marker_timer = QTimer(self)

    self._marker_timer.setSingleShot(True)

    self._marker_timer.timeout.connect(
        self._marker_refresh
    )

    self._marker_refresh()


def _marker_position(self):

    _focus_previous_position(self)

    self._marker_refresh()


def _marker_selection(self, *args, **kwargs):

    result = _focus_previous_selection(
        self, *args, **kwargs
    )

    self._marker_refresh()

    return result


def _marker_event_filter(self, watched, event):

    if not isValid(self):
        return False

    app = QApplication.instance()

    if app is None or QApplication.closingDown():
        return False

    window = getattr(self, "window", None)

    if window is None or not isValid(window):
        return False

    if watched is None or not isValid(watched):
        return False

    kind = event.type()

    result = _focus_previous_filter(
        self, watched, event
    )

    if kind in (
        QEvent.Type.Enter,
        QEvent.Type.Leave,
        QEvent.Type.MouseMove,
        QEvent.Type.MouseButtonPress,
        QEvent.Type.MouseButtonRelease,
        QEvent.Type.WindowActivate,
        QEvent.Type.WindowDeactivate,
        QEvent.Type.Show,
        QEvent.Type.Hide,
        QEvent.Type.FocusIn,
        QEvent.Type.FocusOut,
    ):

        self._marker_schedule_refresh()

    return result


FormResizeController.__init__ = _marker_init

FormResizeController.eventFilter = _marker_event_filter

FormResizeController.position_handles = _marker_position

FormResizeController.selection_changed = _marker_selection

FormResizeController._marker_refresh = _marker_refresh

FormResizeController._marker_schedule_refresh = (
    _marker_schedule_refresh
)

FormResizeController._ovcl_marker_focus_policy = True

