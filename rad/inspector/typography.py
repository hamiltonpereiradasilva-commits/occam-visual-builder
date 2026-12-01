from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QTableWidget,
    QHeaderView,
    QLineEdit,
    QComboBox,
    QAbstractSpinBox,
    QPushButton,
)


def adjust_table(table):

    if not isinstance(table, QTableWidget):
        return

    metrics = QFontMetrics(table.font())

    row_height = max(
        28,
        metrics.height() + 12
    )

    header = table.verticalHeader()

    header.setSectionResizeMode(
        QHeaderView.ResizeMode.Fixed
    )

    header.setMinimumSectionSize(row_height)
    header.setDefaultSectionSize(row_height)

    for row in range(table.rowCount()):

        required_height = row_height

        for column in range(table.columnCount()):

            editor = table.cellWidget(
                row, column
            )

            if editor is None:
                continue

            editor.ensurePolished()

            fm = QFontMetrics(editor.font())

            editor_height = max(
                24,
                fm.height() + 8,
                editor.sizeHint().height()
            )

            editor.setMinimumHeight(
                editor_height
            )

            if isinstance(
                editor,
                (
                    QLineEdit,
                    QComboBox,
                    QAbstractSpinBox,
                    QPushButton,
                )
            ):

                editor.setContentsMargins(
                    0, 0, 0, 0
                )

            required_height = max(
                required_height,
                editor_height + 4
            )

        table.setRowHeight(
            row,
            required_height
        )

    table.viewport().update()


def adjust_inspector(window):

    tables = []

    for name in (
        "properties",
        "events",
        "event_table",
    ):

        table = getattr(
            window, name, None
        )

        if (
            isinstance(table, QTableWidget)
            and table not in tables
        ):

            tables.append(table)

    for table in tables:
        adjust_table(table)


def install_typography(Window):

    if Window.__dict__.get(
        "_ovcl_typography_installed", False
    ):
        return

    original_init = Window.__init__

    original_inspect = Window.inspect_component

    def init(self, *args, **kwargs):

        original_init(
            self, *args, **kwargs
        )

        adjust_inspector(self)

    def inspect(self, *args, **kwargs):

        result = original_inspect(
            self, *args, **kwargs
        )

        adjust_inspector(self)

        return result

    Window.__init__ = init

    Window.inspect_component = inspect

    Window._ovcl_typography_installed = True
