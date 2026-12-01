"""System visual components.

Design-time representation only.
No subprocess, terminal emulation or runtime binding.
"""

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QPlainTextEdit


class ConsoleControl(QPlainTextEdit):

    DESIGN_ONLY = True
    NONVISUAL = False

    def __init__(self, parent=None):

        super().__init__(parent)

        self.setReadOnly(True)

        self.setFont(
            QFontDatabase.systemFont(
                QFontDatabase.SystemFont.FixedFont
            )
        )

        self.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.NoWrap
        )

        self.setPlaceholderText("Console")

        self.setAccessibleName("Console")

        self.setStyleSheet(
            "QPlainTextEdit {"
            "background-color: #17212B;"
            "color: #E2E8F0;"
            "border: 1px solid #64748B;"
            "}"
        )


SYSTEM_VISUAL_CONSTRUCTORS = {
    "Console": ConsoleControl,
}

SYSTEM_VISUAL_SIZES = {
    "Console": (260, 150),
}
