from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QTableWidgetItem,
    QComboBox,
    QSpinBox,
    QLineEdit,
    QPushButton,
    QColorDialog,
    QFileDialog,
    QFontComboBox,
)

from rad.components.form_properties import (
    PROPERTIES, EVENTS
)


def install_form_inspector(Window):

    if getattr(Window, "_ovcl_form_inspector", False):
        return

    original_inspect = Window.inspect_component

    def inspect_component(self, item):

        if (
            item is None
            and self.current_item is None
            and refresh_form(self)
        ):
            return

        original_inspect(self, item)

        if item is not None:
            return

        canvas = self.canvas

        if not hasattr(canvas, "form_properties"):
            return

        self.object_name.setText(
            canvas.form_properties["Name"]
        )

        table = self.properties

        table.blockSignals(True)

        try:

            table.clearContents()

            table.setRowCount(
                len(PROPERTIES)
            )

            for row, spec in enumerate(PROPERTIES):

                key = QTableWidgetItem(spec.name)

                key.setFlags(
                    key.flags()
                    & ~Qt.ItemFlag.ItemIsEditable
                )

                key.setToolTip(
                    f"{spec.group} | {spec.scope}"
                )

                table.setItem(row, 0, key)

                if spec.name == "Width":
                    value = canvas.width()

                elif spec.name == "Height":
                    value = canvas.height()

                else:
                    value = canvas.form_properties[
                        spec.name
                    ]

                editor = create_editor(
                    self, spec, value
                )

                editor.setObjectName(
                    "FormProperty_" + spec.name
                )

                editor.setToolTip(
                    f"{spec.name} — {spec.scope}"
                )

                table.setCellWidget(
                    row, 1, editor
                )

        finally:

            table.blockSignals(False)

        populate_events(self)

    def model_value(self, name):

        if name == "Width":
            return self.canvas.width()

        if name == "Height":
            return self.canvas.height()

        return self.canvas.form_properties[name]

    def refresh_form(self, force=False):

        from shiboken6 import isValid

        if not hasattr(self.canvas, "form_properties"):
            return False

        table = self.properties
        events = getattr(self, "events", None)

        if events is None:
            events = getattr(self, "event_table", None)

        if table.rowCount() != len(PROPERTIES):
            return False

        if events is None or events.rowCount() != len(EVENTS):
            return False

        fields = []

        for row, spec in enumerate(PROPERTIES):

            key = table.item(row, 0)
            editor = table.cellWidget(row, 1)

            if (
                key is None
                or key.text() != spec.name
                or editor is None
                or not isValid(editor)
                or editor.objectName()
                    != "FormProperty_" + spec.name
            ):
                return False

            fields.append(
                (spec, editor, model_value(self, spec.name))
            )

        event_fields = []

        for row, name in enumerate(EVENTS):

            key = events.item(row, 0)
            editor = events.cellWidget(row, 1)

            if (
                key is None
                or key.text() != name
                or not isinstance(editor, QLineEdit)
                or not isValid(editor)
            ):
                return False

            event_fields.append(
                (editor, self.canvas.form_events[name])
            )

        self.object_name.setText(
            self.canvas.form_properties["Name"]
        )

        for spec, editor, value in fields:

            blocker = QSignalBlocker(editor)

            try:

                if spec.kind == "font":

                    if editor.currentFont().family() != value:
                        editor.setCurrentFont(QFont(value))

                elif spec.kind in ("boolean", "enum"):

                    if editor.currentText() != str(value):
                        editor.setCurrentText(str(value))

                elif spec.kind == "integer":

                    if (
                        not force
                        and editor.lineEdit().hasFocus()
                        and editor.lineEdit().isModified()
                    ):
                        continue

                    if editor.value() != value:
                        editor.setValue(value)

                elif spec.kind == "color":

                    color = QColor(value)

                    brightness = (
                        color.red() * 299
                        + color.green() * 587
                        + color.blue() * 114
                    ) / 1000

                    contrast = (
                        "#000000"
                        if brightness > 145
                        else "#FFFFFF"
                    )

                    editor.setText(value)

                    editor.setStyleSheet(
                        f"background-color: {value};"
                        f"color: {contrast};"
                    )

                elif spec.kind == "file":

                    editor.setText(value or "(None)")

                elif isinstance(editor, QLineEdit):

                    if (
                        not force
                        and editor.hasFocus()
                        and editor.isModified()
                    ):
                        continue

                    if editor.text() != str(value):
                        editor.setText(str(value))

            finally:
                del blocker

        for editor, value in event_fields:

            if (
                not force
                and editor.hasFocus()
                and editor.isModified()
            ):
                continue

            blocker = QSignalBlocker(editor)

            try:

                if editor.text() != value:
                    editor.setText(value)

            finally:
                del blocker

        return True

    def apply_property(self, name, value):

        if self.current_item is not None:
            return

        if model_value(self, name) == value:
            return

        try:

            self.canvas.set_form_property(
                name, value
            )

            self.statusBar().showMessage(
                f"{name} = {value}"
            )

        except (ValueError, TypeError) as exc:

            self.statusBar().showMessage(
                str(exc)
            )

        if self.current_item is None:
            refresh_form(self, force=True)

    def create_editor(self, spec, value):

        name = spec.name

        def apply(value):

            from shiboken6 import isValid

            if (
                not isValid(editor)
                or self.current_item is not None
            ):
                return

            table = self.properties

            for row in range(table.rowCount()):

                key = table.item(row, 0)

                if key is not None and key.text() == name:

                    if table.cellWidget(row, 1) is editor:
                        apply_property(self, name, value)

                    return

        if spec.kind == "boolean":

            editor = QComboBox()

            editor.addItems(["False", "True"])

            editor.setCurrentText(
                str(value)
            )

            editor.activated.connect(
                lambda index: apply(index == 1)
            )

        elif spec.kind == "enum":

            editor = QComboBox()

            editor.addItems(
                list(spec.choices)
            )

            editor.setCurrentText(value)

            editor.activated.connect(
                lambda index: apply(
                    editor.itemText(index)
                )
            )

        elif spec.kind == "integer":

            editor = QSpinBox()

            editor.setRange(
                spec.minimum,
                spec.maximum
            )

            editor.setValue(value)

            editor.setKeyboardTracking(False)

            editor.editingFinished.connect(
                lambda: apply(editor.value())
            )

        elif spec.kind == "color":

            editor = QPushButton(value)

            editor.setStyleSheet(
                f"background-color: {value};"
                "color: #202020;"
            )

            def choose_color():

                color = QColorDialog.getColor(
                    QColor(model_value(self, name)),
                    self,
                    spec.name
                )

                if color.isValid():
                    apply(color.name().upper())

            editor.clicked.connect(choose_color)

        elif spec.kind == "font":

            editor = QFontComboBox()

            from PySide6.QtGui import QFont

            editor.setCurrentFont(QFont(value))

            editor.activated.connect(
                lambda _: apply(
                    editor.currentFont().family()
                )
            )

        elif spec.kind == "file":

            editor = QPushButton(
                value or "(None)"
            )

            def choose_file():

                path, _ = QFileDialog.getOpenFileName(
                    self,
                    "Select form icon",
                    "",
                    "Images (*.png *.ico *.svg *.icns)"
                )

                if path:
                    apply(path)

            editor.clicked.connect(choose_file)

        else:

            editor = QLineEdit(value)

            editor.editingFinished.connect(
                lambda: apply(editor.text())
            )

        return editor

    def populate_events(self):

        table = getattr(self, "events", None)

        if table is None:

            table = getattr(
                self, "event_table", None
            )

        if table is None:
            return

        if not hasattr(table, "setRowCount"):
            return

        table.blockSignals(True)

        try:

            table.clearContents()

            table.setRowCount(len(EVENTS))

            for row, name in enumerate(EVENTS):

                key = QTableWidgetItem(name)

                key.setFlags(
                    key.flags()
                    & ~Qt.ItemFlag.ItemIsEditable
                )

                table.setItem(row, 0, key)

                editor = QLineEdit(
                    self.canvas.form_events[name]
                )

                editor.setPlaceholderText(
                    "(Unbound)"
                )

                def bind(
                    event_name=name,
                    field=editor
                ):

                    try:

                        self.canvas.set_form_event(
                            event_name,
                            field.text()
                        )

                    except ValueError as exc:

                        self.statusBar().showMessage(
                            str(exc)
                        )

                editor.editingFinished.connect(bind)

                table.setCellWidget(
                    row, 1, editor
                )

        finally:

            table.blockSignals(False)

    Window.inspect_component = inspect_component

    Window._ovcl_form_inspector = True
