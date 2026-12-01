"""Design-time representation of nonvisual OVCL components.

No runtime services or dialog execution are implemented here.
"""

from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPen,
    QPalette,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget


class NonVisualControl(QWidget):

    DESIGN_ONLY = True
    NONVISUAL = True

    DEFAULT_WIDTH = 112
    DEFAULT_HEIGHT = 66

    def __init__(
        self,
        parent=None,
        *,
        kind,
        icon_path,
        instance_name=None,
    ):
        super().__init__(parent)

        if not isinstance(kind, str) or not kind:
            raise ValueError("Invalid component kind")

        self.kind = kind
        self.instance_name = instance_name or kind

        self.icon_path = Path(icon_path)

        if not self.icon_path.is_file():
            raise ValueError(
                f"Missing component icon: {self.icon_path}"
            )

        self.renderer = QSvgRenderer(
            str(self.icon_path), self
        )

        if not self.renderer.isValid():
            raise ValueError(
                f"Invalid SVG: {self.icon_path}"
            )

        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            True,
        )

        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.setAccessibleName(self.instance_name)

        self.setToolTip(
            f"{self.instance_name} — {self.kind}"
        )

        self.resize(self.sizeHint())

    def sizeHint(self):
        return QSize(
            self.DEFAULT_WIDTH,
            self.DEFAULT_HEIGHT,
        )

    def minimumSizeHint(self):
        return QSize(48, 42)

    def set_instance_name(self, name):

        if not isinstance(name, str) or not name:
            raise ValueError("Invalid instance name")

        self.instance_name = name
        self.setAccessibleName(name)

        self.setToolTip(
            f"{name} — {self.kind}"
        )

        self.update()

    def paintEvent(self, event):

        painter = QPainter(self)

        try:
            painter.setRenderHint(
                QPainter.RenderHint.Antialiasing,
                True,
            )

            width = self.width()
            height = self.height()

            icon_size = max(
                0,
                min(34, width - 8, height - 24),
            )

            icon_x = (width - icon_size) / 2
            icon_y = 4

            frame = QRectF(
                icon_x - 3,
                icon_y - 2,
                icon_size + 6,
                icon_size + 4,
            )

            painter.setPen(
                QPen(QColor("#91A4BC"), 1)
            )

            painter.setBrush(
                QColor("#E6EDF6")
            )

            painter.drawRoundedRect(frame, 5, 5)

            if icon_size > 0:

                self.renderer.render(
                    painter,
                    QRectF(
                        icon_x,
                        icon_y,
                        icon_size,
                        icon_size,
                    ),
                )

            font = QFont(self.font())
            font.setPointSize(9)

            painter.setFont(font)

            painter.setPen(
                self.palette().color(
                    QPalette.ColorRole.WindowText
                )
            )

            text_rect = QRectF(
                2,
                icon_y + icon_size + 5,
                max(0, width - 4),
                max(
                    0,
                    height - icon_size - icon_y - 7,
                ),
            )

            label = painter.fontMetrics().elidedText(
                self.instance_name,
                Qt.TextElideMode.ElideRight,
                max(0, width - 4),
            )

            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignHCenter
                | Qt.AlignmentFlag.AlignTop,
                label,
            )

        finally:
            painter.end()


DIALOG_KINDS = (
    "OpenDialog",
    "SaveDialog",
    "ColorDialog",
    "FontDialog",
    "PrintDialog",
    "MessageDialog",
)

SYSTEM_NONVISUAL_KINDS = ('Timer', 'FileStream', 'Directory', 'MemoryStream', 'Storage')
NONVISUAL_KINDS = DIALOG_KINDS + SYSTEM_NONVISUAL_KINDS


NONVISUAL_SIZES = {
    kind: (
        NonVisualControl.DEFAULT_WIDTH,
        NonVisualControl.DEFAULT_HEIGHT,
    )
    for kind in NONVISUAL_KINDS
}


def make_nonvisual_constructor(kind):

    if kind not in NONVISUAL_KINDS:
        raise ValueError(
            f"Unsupported nonvisual kind: {kind}"
        )

    def constructor(parent):

        icon = (
            Path(__file__).resolve().parents[1]
            / "resources"
            / "icons"
            / "ovcl"
            / (kind + ".svg")
        )

        return NonVisualControl(
            parent,
            kind=kind,
            icon_path=icon,
            instance_name=getattr(
                parent, "name", kind
            ),
        )

    return constructor


NONVISUAL_CONSTRUCTORS = {
    kind: make_nonvisual_constructor(kind)
    for kind in NONVISUAL_KINDS
}
