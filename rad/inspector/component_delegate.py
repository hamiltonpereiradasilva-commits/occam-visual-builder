from PySide6.QtCore import (
    Qt, QDate, QTime, QRegularExpression
)

from PySide6.QtGui import QRegularExpressionValidator

from PySide6.QtWidgets import (
    QStyledItemDelegate,
    QComboBox,
    QSpinBox,
    QLineEdit,
    QDateEdit,
    QTimeEdit,
)

from rad.components import additional_properties as ap


class ComponentPropertyDelegate(QStyledItemDelegate):

    def __init__(self, window, table):
        super().__init__(table)

        self.window = window
        self.table = table

    def context(self, index):

        item = getattr(
            self.window, "current_item", None
        )

        if item is None or index.column() != 1:
            return None, None, None

        cell = self.table.item(index.row(), 0)

        if cell is None:
            return None, None, None

        key = cell.text()

        if key not in item.properties:
            return None, None, None

        kind = item.kind

        value_type = ap.property_type(kind, key)

        if kind == "TrackBar":

            if key == "Orientation":
                value_type = "orientation"

            elif key in (
                "Minimum", "Maximum",
                "Position", "Frequency"
            ):
                value_type = "integer"

        if key == "SelectedDate":
            value_type = "date"

        elif key == "Time":
            value_type = "time"

        return item, key, value_type

    def _create_original_editor(self, parent, option, index):

        item, key, value_type = self.context(index)

        if value_type is None:
            return super().createEditor(
                parent, option, index
            )

        if value_type == "boolean":

            editor = QComboBox(parent)
            editor.addItems(["False", "True"])

        elif value_type == "orientation":

            editor = QComboBox(parent)

            editor.addItems(
                ["Horizontal", "Vertical"]
            )

        elif value_type == "integer":

            editor = QSpinBox(parent)

            low = -2147483648
            high = 2147483647

            if key == "RowCount":
                low, high = 1, 256

            elif key == "ColCount":
                low, high = 1, 128

            elif key == "Frequency":
                low = 1

            elif key == "ActivePage":

                pages = ap.string_list(
                    item.properties["Pages"]
                )

                low, high = 0, len(pages)-1

            editor.setRange(low, high)
            editor.setKeyboardTracking(False)

        elif value_type == "date":

            editor = QDateEdit(parent)

            editor.setDisplayFormat("yyyy-MM-dd")

            editor.setDateRange(
                QDate(1, 1, 1),
                QDate(9999, 12, 31)
            )

            editor.setCalendarPopup(True)

        elif value_type == "time":

            editor = QTimeEdit(parent)
            editor.setDisplayFormat("HH:mm:ss")

        else:

            editor = QLineEdit(parent)

            if value_type == "color":

                editor.setValidator(
                    QRegularExpressionValidator(
                        QRegularExpression(
                            r"#[0-9A-Fa-f]{6}"
                        ),
                        editor
                    )
                )

        editor.setObjectName(
            "ComponentProperty_" + key
        )

        editor._ovcl_item = item
        editor._ovcl_key = key
        editor._ovcl_type = value_type

        return editor


    def createEditor(self, parent, option, index):

        from PySide6.QtWidgets import QComboBox

        editor = self._create_original_editor(
            parent, option, index
        )

        item = getattr(editor, "_ovcl_item", None)
        key = getattr(editor, "_ovcl_key", None)

        if (
            item is not None
            and item.kind == "FileStream"
            and key == "Mode"
        ):

            combo = QComboBox(parent)

            combo.addItems([
                "Read",
                "Write",
                "ReadWrite",
                "Append",
            ])

            combo._ovcl_item = item
            combo._ovcl_key = key
            combo._ovcl_type = getattr(
                editor, "_ovcl_type", "string"
            )

            combo._system_mode_editor = True

            editor.deleteLater()

            return combo

        return editor

    def setEditorData(self, editor, index):


        if getattr(editor, "_system_mode_editor", False):

            from PySide6.QtCore import Qt

            value = str(index.data(
                Qt.ItemDataRole.EditRole
            ))

            position = editor.findText(value)

            if position >= 0:
                editor.setCurrentIndex(position)

            return

        if not hasattr(editor, "_ovcl_type"):
            return super().setEditorData(
                editor, index
            )

        item = editor._ovcl_item
        key = editor._ovcl_key
        value = item.properties[key]

        if isinstance(editor, QComboBox):

            editor.setCurrentText(str(value))

        elif isinstance(editor, QSpinBox):

            editor.setValue(value)

        elif isinstance(editor, QDateEdit):

            editor.setDate(
                QDate.fromString(
                    value, "yyyy-MM-dd"
                )
            )

        elif isinstance(editor, QTimeEdit):

            editor.setTime(
                QTime.fromString(
                    value, "HH:mm:ss"
                )
            )

        else:
            editor.setText(str(value))

    def _set_original_model_data(self, editor, model, index):

        if not hasattr(editor, "_ovcl_type"):
            return super().setModelData(
                editor, model, index
            )

        item, key, _ = self.context(index)

        if item is not editor._ovcl_item:
            return

        if key != editor._ovcl_key:
            return

        if isinstance(editor, QComboBox):

            value = editor.currentText()

        elif isinstance(editor, QSpinBox):

            editor.interpretText()
            value = str(editor.value())

        elif isinstance(editor, QDateEdit):

            value = editor.date().toString(
                "yyyy-MM-dd"
            )

        elif isinstance(editor, QTimeEdit):

            value = editor.time().toString(
                "HH:mm:ss"
            )

        else:

            if not editor.hasAcceptableInput():
                return

            value = editor.text()

        # The existing property_edited slot remains
        # responsible for validation, model mutation,
        # graphical update and history.

        if str(item.properties[key]) != value:

            model.setData(
                index,
                value,
                Qt.ItemDataRole.EditRole
            )


    def setModelData(self, editor, model, index):

        if getattr(editor, "_system_mode_editor", False):

            from PySide6.QtWidgets import QLineEdit

            proxy = QLineEdit()

            proxy.setText(editor.currentText())

            proxy._ovcl_item = editor._ovcl_item
            proxy._ovcl_key = editor._ovcl_key
            proxy._ovcl_type = editor._ovcl_type

            self._set_original_model_data(
                proxy, model, index
            )

            proxy.deleteLater()

            return

        self._set_original_model_data(
            editor, model, index
        )

    def updateEditorGeometry(
        self, editor, option, index
    ):
        editor.setGeometry(option.rect)


# Transputer design-time editor specialization.

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import QComboBox, QLineEdit

from rad.components.topology import BOOT_MODES
from rad.components.transputer_properties import (
    TRANSPUTER_SCHEMA,
)

_transputer_original_create = (
    ComponentPropertyDelegate.createEditor
)

_transputer_original_set_data = (
    ComponentPropertyDelegate.setEditorData
)

_transputer_original_commit = (
    ComponentPropertyDelegate.setModelData
)


def _transputer_create_editor(self, parent, option, index):

    editor = _transputer_original_create(
        self, parent, option, index
    )

    if editor is None:
        return None

    item = getattr(editor, "_ovcl_item", None)
    key = getattr(editor, "_ovcl_key", None)

    if item is None:
        return editor

    schema = {
        name: datatype
        for name, datatype, default
        in TRANSPUTER_SCHEMA.get(item.kind, ())
    }

    datatype = schema.get(key)

    if datatype == "hex32":

        assert isinstance(editor, QLineEdit)

        editor.setMaxLength(10)

        validator = QRegularExpressionValidator(
            QRegularExpression(
                r"0[xX][0-9A-Fa-f]{1,8}"
            ),
            editor,
        )

        editor.setValidator(validator)

        editor.setToolTip(
            "32-bit hexadecimal: 0x00000000–0xFFFFFFFF"
        )

        editor._transputer_hex32 = True

        return editor

    choices = {"Priority": ("LOW", "HIGH"), "BootMode": BOOT_MODES}
    if datatype == "enum" and key in choices:

        combo = QComboBox(parent)

        combo.addItems(choices[key])

        for attr in (
            "_ovcl_item",
            "_ovcl_key",
            "_ovcl_type",
        ):
            setattr(combo, attr, getattr(editor, attr))

        combo._transputer_enum = True

        editor.deleteLater()

        return combo

    return editor


def _transputer_set_editor_data(self, editor, index):

    if getattr(editor, "_transputer_enum", False):

        from PySide6.QtCore import Qt

        value = str(
            index.data(Qt.ItemDataRole.EditRole)
        )

        position = editor.findText(value)

        assert position >= 0, value

        editor.setCurrentIndex(position)

        return

    return _transputer_original_set_data(
        self, editor, index
    )


def _transputer_commit_editor(
    self, editor, model, index
):

    if getattr(editor, "_transputer_enum", False):

        proxy = QLineEdit()

        proxy.setText(editor.currentText())

        for attr in (
            "_ovcl_item",
            "_ovcl_key",
            "_ovcl_type",
        ):
            setattr(proxy, attr, getattr(editor, attr))

        try:

            return _transputer_original_commit(
                self, proxy, model, index
            )

        finally:

            proxy.deleteLater()

    if getattr(editor, "_transputer_hex32", False):

        if not editor.hasAcceptableInput():
            return

    return _transputer_original_commit(
        self, editor, model, index
    )


ComponentPropertyDelegate.createEditor = (
    _transputer_create_editor
)

ComponentPropertyDelegate.setEditorData = (
    _transputer_set_editor_data
)

ComponentPropertyDelegate.setModelData = (
    _transputer_commit_editor
)
