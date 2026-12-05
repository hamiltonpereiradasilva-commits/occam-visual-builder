from weakref import WeakKeyDictionary

from rad.inspector.component_delegate import ComponentPropertyDelegate
from rad.components import additional_properties as additional
import sys
import tempfile
import re
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QSignalBlocker
from PySide6.QtGui import (
    QAction, QIcon, QColor, QKeySequence, QPalette
)
from PySide6.QtWidgets import (
    QApplication, QToolBar, QTableWidgetItem,
    QFileDialog, QColorDialog, QFontDialog,
    QMessageBox, QMenu, QStyle, QLineEdit
)

from rad.components.registry import REGISTRY
from rad.ui import main_window as base
from rad.designer.advanced import (
    AdvancedCanvas, COMPONENT_BOOLEAN_PROPERTIES, FormRollbackError
)
from shiboken6 import isValid
from rad.designer.form_resize import FormResizeController

# Extend the approved workspace without rewriting it.
base.FormCanvas = AdvancedCanvas


class AdvancedWindow(base.MainWindow):

    def __init__(self):
        self.ready = False
        self.form_path = None
        self.actions = {}

        super().__init__()

        self.setWindowTitle(
            "Visual OCCAM Builder 6.0 — RAD Designer"
        )

        self.canvas.removed.connect(
            self.remove_tree_item
        )

        self.canvas.undo_stack.clear()
        self.canvas.redo_stack.clear()

        self.canvas.history_changed.connect(
            self.update_actions
        )

        self.create_edit_tools()
        self.create_form_menu()

        self.canvas.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )

        self.canvas.customContextMenuRequested.connect(
            self.context_menu
        )

        self.form_resize = FormResizeController(self)

        self.ready = True
        self.inspect_component(self.current_item)
        self.update_actions()

        self.component_property_delegate = (
            ComponentPropertyDelegate(
                self, self.properties
            )
        )

        self.properties.setItemDelegate(
            self.component_property_delegate
        )

        self.properties.setItemDelegateForColumn(
            1, self.component_property_delegate
        )

    def create_edit_tools(self):
        toolbar = QToolBar("Designer Tools", self)
        toolbar.setMovable(False)
        toolbar.setIconSize(QSize(24, 24))

        toolbar.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        )

        self.addToolBarBreak(
            Qt.ToolBarArea.TopToolBarArea
        )
        self.addToolBar(toolbar)

        tools = [
            ("Undo", "Desfazer", "Undo",
             self.canvas.undo, "Ctrl+Z"),

            ("Redo", "Refazer", "Redo",
             self.canvas.redo, "Ctrl+Shift+Z"),

            ("Copy", "Copiar", "Copy",
             self.canvas.copy_selected, "Ctrl+C"),

            ("Paste", "Colar", "Paste",
             self.canvas.paste, "Ctrl+V"),

            ("Duplicate", "Duplicar", "Copy",
             self.canvas.duplicate, "Ctrl+D"),

            ("Delete", "Excluir", "Delete",
             self.canvas.delete_selected, "Delete"),
        ]

        for name, label, icon, callback, shortcut in tools:
            self.add_designer_action(
                toolbar, name, label,
                icon, callback, shortcut
            )

        toolbar.addSeparator()

        for mode, label in [
            ("left", "Esquerda"),
            ("center", "Centro"),
            ("right", "Direita"),
            ("top", "Topo"),
            ("middle", "Meio"),
            ("bottom", "Base"),
        ]:
            self.add_designer_action(
                toolbar,
                mode,
                label,
                mode,
                lambda m=mode: self.canvas.align(m)
            )

        toolbar.addSeparator()

        self.add_designer_action(
            toolbar, "Color", "Cor", "Color",
            self.choose_color
        )

        self.add_designer_action(
            toolbar, "Font", "Fonte", "Font",
            self.choose_font
        )

        self.add_designer_action(
            toolbar, "SelectAll", "Selecionar", "Select",
            self.canvas.select_all, "Ctrl+A"
        )

        self.workspace.currentChanged.connect(
            lambda _: self.update_actions()
        )

    def add_designer_action(
        self, toolbar, name, label,
        icon_name, callback, shortcut=None
    ):
        action = QAction(
            base.icon(icon_name), label, self
        )

        action.triggered.connect(
            lambda checked=False: self.perform(callback)
        )

        if shortcut:
            action.setShortcut(QKeySequence(shortcut))

        toolbar.addAction(action)
        self.actions[name] = action

    def perform(self, callback):
        callback()
        self.update_actions()

    def update_actions(self):
        if not self.actions:
            return

        active = self.workspace.currentIndex() == 0
        n = len(self.canvas.selection)

        for name, action in self.actions.items():
            enabled = active

            if name == "Undo":
                enabled &= bool(self.canvas.undo_stack)

            elif name == "Redo":
                enabled &= bool(self.canvas.redo_stack)

            elif name == "Paste":
                enabled &= bool(
                    self.canvas.clipboard_data
                )

            elif name in [
                "left", "center", "right",
                "top", "middle", "bottom"
            ]:
                enabled &= n >= 2

            elif name != "SelectAll":
                enabled &= n > 0

            action.setEnabled(bool(enabled))

    def create_form_menu(self):
        menu = self.menuBar().addMenu("Form")

        for title, callback in [
            ("Novo formulário", self.new_form),
            ("Abrir formulário", self.open_form),
            ("Salvar formulário", self.save_form),
            ("Salvar formulário como...", self.save_as),
        ]:
            action = menu.addAction(title)
            action.triggered.connect(callback)

    def confirm_replace(self):
        answer = QMessageBox.question(
            self,
            "Form Designer",
            "Substituir o formulário atual?\n"
            "Salve antes se desejar preservá-lo."
        )

        return answer == QMessageBox.StandardButton.Yes

    def new_form(self):

        if not self.confirm_replace():
            return

        from rad.components.form_properties import (
            defaults, event_defaults
        )

        if hasattr(self.canvas, "form_properties"):

            properties = defaults()

            data = {
                "format": "OVCL-FORM",
                "version": 1,
                "name": properties["Name"],
                "size": [560, 380],
                "components": [],
                "form_properties": properties,
                "form_events": event_defaults(),
            }

        else:

            data = {
                "format": "OVCL-FORM",
                "version": 1,
                "name": "Form1",
                "size": [560, 380],
                "components": [],
            }

        self.canvas.restore(data)

        self.canvas.undo_stack.clear()
        self.canvas.redo_stack.clear()

        self.form_path = None

        self.canvas.history_changed.emit()
        self.canvas.select(None)

        self.workspace.setCurrentIndex(0)

        self.statusBar().showMessage(
            "Novo formulário"
        )

    def open_form(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Abrir formulário",
            str(Path.home()),
            "OVCL Forms (*.ovcl.json)"
        )

        if not path:
            return

        if not self.confirm_replace():
            return

        inspector_state = self._capture_open_view()

        try:
            self.canvas.load_form(path)
        except Exception as exc:
            if not isinstance(exc, FormRollbackError):
                self._restore_open_view(inspector_state)
            QMessageBox.critical(self, "Erro", str(exc))
            return

        self.form_path = Path(path)
        self.canvas.undo_stack.clear()
        self.canvas.redo_stack.clear()
        self.canvas.history_changed.emit()
        self.workspace.setCurrentIndex(0)
        self.statusBar().showMessage("Formulário carregado: " + path)

    def _capture_open_view(self):
        node = self.tree.currentItem()
        component_name = next(
            (item.name for item, current in self.tree_items.items() if current is node),
            None,
        )
        if component_name is not None:
            node = None

        focus = QApplication.focusWidget()
        tables = []
        for table in (self.properties, self.events):
            row, column = table.currentRow(), table.currentColumn()
            editor = table.cellWidget(row, 1) if row >= 0 else None
            line = getattr(editor, "lineEdit", lambda: editor)()
            edit = None
            if isinstance(line, QLineEdit) and line is focus:
                edit = (
                    line.text(), line.isModified(), line.cursorPosition(),
                    line.selectionStart(), len(line.selectedText()),
                )
            tables.append((
                table, row, column, table.verticalScrollBar().value(),
                table.horizontalScrollBar().value(), edit,
            ))

        return node, component_name, tables, self.statusBar().currentMessage()

    def _restore_open_view(self, state):
        node, component_name, tables, status = state
        if component_name is not None:
            node = next(
                (current for item, current in self.tree_items.items()
                 if item.name == component_name),
                None,
            )
        if self.tree.currentItem() is not node:
            self.tree.setCurrentItem(node)

        for table, row, column, vertical, horizontal, edit in tables:
            if (table.currentRow(), table.currentColumn()) != (row, column):
                table.setCurrentCell(row, column)

            if edit is not None:
                editor = table.cellWidget(row, 1)
                line = getattr(editor, "lineEdit", lambda: editor)()
                if isinstance(line, QLineEdit):
                    contents, modified, cursor, start, length = edit
                    with QSignalBlocker(line):
                        if line.text() != contents:
                            line.setText(contents)
                        line.setModified(modified)
                        line.setCursorPosition(cursor)
                        if start >= 0:
                            line.setSelection(start, length)
                        line.setFocus()

            table.verticalScrollBar().setValue(vertical)
            table.horizontalScrollBar().setValue(horizontal)

        if self.statusBar().currentMessage() != status:
            self.statusBar().showMessage(status)

    def save_as(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Salvar formulário",
            str(
                (
                    self.form_path.parent
                    if self.form_path is not None
                    else Path.home()
                )
                / (
                    self.canvas.snapshot()["name"]
                    + ".ovcl.json"
                )
            ),
            "OVCL Forms (*.ovcl.json)"
        )

        if not path:
            return

        if not path.endswith(".ovcl.json"):
            path += ".ovcl.json"

        self.write_form(Path(path))

    def save_form(self):
        if self.form_path is None:
            self.save_as()
        else:
            self.write_form(self.form_path)

    def write_form(self, path):
        try:
            self.canvas.save_form(path)
            self.form_path = path

            self.statusBar().showMessage(
                "Formulário salvo: " + str(path)
            )

        except Exception as exc:
            QMessageBox.critical(
                self, "Erro", str(exc)
            )

    def remove_tree_item(self, item):
        node = self.tree_items.pop(item, None)

        if node is not None:
            parent = node.parent()

            if parent is not None:
                parent.removeChild(node)

    def component_changed(self, item):
        node = self.tree_items.get(item)

        if node is not None:
            node.setText(0, item.name)

        super().component_changed(item)

    def inspect_component(self, item):

        changed_selection = item is not self.current_item
        if changed_selection and self.current_item is not None:
            focused = QApplication.focusWidget()
            if isinstance(focused, QLineEdit) and self.events.isAncestorOf(focused):
                focused.clearFocus()

        if item is not None and not changed_selection:
            self._refresh_component_events(item)

        if (
            item is not None
            and not changed_selection
            and self._refresh_component_values(item)
        ):
            if self.ready:
                self.update_actions()
            return

        if item is None:
            super().inspect_component(item)

            self.properties.blockSignals(True)

            try:

                values = [
                    ("Name", "Form1"),
                    ("Width", str(self.canvas.width())),
                    ("Height", str(self.canvas.height())),
                ]

                self.properties.setRowCount(len(values))

                for row, (key, value) in enumerate(values):

                    k = QTableWidgetItem(key)

                    k.setFlags(
                        k.flags()
                        & ~Qt.ItemFlag.ItemIsEditable
                    )

                    v = QTableWidgetItem(value)

                    if key == "Name":

                        v.setFlags(
                            v.flags()
                            & ~Qt.ItemFlag.ItemIsEditable
                        )

                    self.properties.setItem(row, 0, k)
                    self.properties.setItem(row, 1, v)

            finally:

                self.properties.blockSignals(False)

        if item is not None:
            self.current_item = item
            self.properties.blockSignals(True)
            self.properties.clearContents()

            values = self._component_property_values(item)
            self.properties.setRowCount(len(values))
            for row, (key, value) in enumerate(values.items()):

                k = QTableWidgetItem(key)

                k.setFlags(
                    k.flags()
                    & ~Qt.ItemFlag.ItemIsEditable
                )

                self.properties.setItem(row, 0, k)

                self.properties.setItem(
                    row, 1,
                    QTableWidgetItem(str(value))
                )

                if key in ("Color", "FontColor"):

                    from PySide6.QtWidgets import (
                        QWidget, QHBoxLayout,
                        QPushButton
                    )

                    editor = QWidget()
                    layout = QHBoxLayout(editor)

                    layout.setContentsMargins(2, 1, 2, 1)
                    layout.setSpacing(3)

                    color_button = QPushButton(
                        value.upper() if value else "Auto"
                    )

                    color_button.setMinimumHeight(24)

                    color_button.setToolTip(
                        (
                            "Selecionar a cor de fundo"
                            if key == "Color"
                            else "Selecionar a cor das letras"
                        )
                    )

                    if value:

                        foreground = QColor(value)

                        brightness = (
                            foreground.red() * 299
                            + foreground.green() * 587
                            + foreground.blue() * 114
                        ) / 1000

                        contrast = (
                            "#000000"
                            if brightness > 145
                            else "#FFFFFF"
                        )

                        color_button.setStyleSheet(
                            f"background-color: {value};"
                            f"color: {contrast};"
                            "border: 1px solid #AAB8C7;"
                            "border-radius: 3px;"
                        )

                    reset_button = QPushButton("×")
                    reset_button.setFixedWidth(24)

                    reset_button.setToolTip(
                        "Restaurar a cor padrão do tema"
                    )

                    color_button.clicked.connect(
                        lambda checked=False, obj=item, prop=key:
                            self.choose_component_property_color(
                                obj, prop
                            )
                    )

                    reset_button.clicked.connect(
                        lambda checked=False, obj=item, prop=key:
                            self.set_component_property_color(
                                obj, prop, ""
                            )
                    )

                    layout.addWidget(color_button, 1)
                    layout.addWidget(reset_button)

                    self.properties.setCellWidget(
                        row, 1, editor
                    )

                    self.properties.setRowHeight(
                        row,
                        max(
                            30,
                            self.properties.rowHeight(row)
                        )
                    )

            self.properties.blockSignals(False)

            self._refresh_component_values(item)

            if changed_selection:
                self._populate_component_events(item)
                if item in self.tree_items:
                    self.tree.setCurrentItem(self.tree_items[item])

        if self.ready:
            self.update_actions()

    def _populate_component_events(self, item):
        table = self.events

        with QSignalBlocker(table):
            table.clearContents()
            names = REGISTRY[item.kind].events
            table.setRowCount(len(names))

            for row, name in enumerate(names):
                key = QTableWidgetItem(name)
                key.setFlags(key.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table.setItem(row, 0, key)

                editor = QLineEdit(item.events[name])
                editor.setPlaceholderText("(Unbound)")
                editor.editingFinished.connect(
                    lambda obj=item, event=name, field=editor:
                        self._edit_component_event(obj, event, field)
                )
                table.setCellWidget(row, 1, editor)

    def _refresh_component_events(self, item):
        for row, name in enumerate(REGISTRY[item.kind].events):
            editor = self.events.cellWidget(row, 1)
            value = item.events[name]
            if (
                editor.text() != value
                and not (editor.hasFocus() and editor.isModified())
            ):
                with QSignalBlocker(editor):
                    editor.setText(value)

    def _edit_component_event(self, item, name, editor):
        if not self.is_current_component(item):
            return

        try:
            self.canvas.set_component_event(item, name, editor.text())
        except ValueError as exc:
            self.statusBar().showMessage(str(exc))
            with QSignalBlocker(editor):
                editor.setText(item.events[name])

        editor.setModified(False)

    def _component_property_values(self, item):
        return {
            "Name": item.name,
            "Caption": item.caption,
            "Left": item.x(),
            "Top": item.y(),
            "Width": item.width(),
            "Height": item.height(),
            **item.properties,
            **item.effective_font(),
        }

    def _refresh_component_values(self, item):

        from PySide6.QtWidgets import QPushButton

        if not isValid(item):
            return False

        table = self.properties
        values = self._component_property_values(item)

        rows = {}

        for row in range(table.rowCount()):

            key = table.item(row, 0)

            if key is None:
                return False

            rows[key.text()] = row

        if (
            set(rows) != set(values)
            or table.rowCount() != len(values)
        ):
            return False

        for key, row in rows.items():

            if table.item(row, 1) is None:
                return False

            if key in ("Color", "FontColor"):

                editor = table.cellWidget(row, 1)

                if editor is None:
                    return False

                if len(editor.findChildren(QPushButton)) != 2:
                    return False

        blocker = QSignalBlocker(table)

        try:

            for key, value in values.items():

                row = rows[key]
                cell = table.item(row, 1)

                if cell.text() != str(value):
                    cell.setText(str(value))

                if key not in ("Color", "FontColor"):
                    continue

                editor = table.cellWidget(row, 1)

                button = editor.findChildren(QPushButton)[0]

                value = value.upper() if value else ""

                if button.text() != (value or "Auto"):
                    button.setText(value or "Auto")

                style = ""

                if value:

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

                    style = (
                        f"background-color: {value};"
                        f"color: {contrast};"
                        "border: 1px solid #AAB8C7;"
                        "border-radius: 3px;"
                    )

                if button.styleSheet() != style:
                    button.setStyleSheet(style)

            self.object_name.setText(
                f"{item.name} : T{item.kind}"
            )

            self.description.setText(
                "Propriedades de " + item.name
                + ". Arraste para mover. "
                + "Use os marcadores para redimensionar."
            )

            if item in self.tree_items:

                node = self.tree_items[item]

                if node.text(0) != item.name:
                    node.setText(0, item.name)

        finally:
            del blocker

        return True

    def property_edited(self, row, column):

        if column != 1:
            return

        item = self.current_item
        if item is not None and not self.is_current_component(item):
            return

        # Locked protects component geometry, not appearance.
        if item is not None and self.canvas.layout_locked():

            key_cell = self.properties.item(row, 0)

            if key_cell is not None:

                key = key_cell.text()

                if key in (
                    "Left", "Top", "Width", "Height"
                ):

                    from PySide6.QtCore import QSignalBlocker

                    item = self.current_item

                    values = {
                        "Left": item.x(),
                        "Top": item.y(),
                        "Width": item.width(),
                        "Height": item.height(),
                    }

                    blocker = QSignalBlocker(
                        self.properties
                    )

                    try:

                        cell = self.properties.item(row, 1)

                        if cell is not None:
                            cell.setText(str(values[key]))

                    finally:
                        del blocker

                    self.statusBar().showMessage(
                        "Layout bloqueado: "
                        "desative Locked para alterar a geometria.",
                        3000
                    )

                    return

        if item is None:

            key = self.properties.item(row, 0).text()
            value = self.properties.item(row, 1).text()

            if key in ("Width", "Height"):

                try:

                    width = self.canvas.width()
                    height = self.canvas.height()

                    if key == "Width":
                        width = int(value)
                    else:
                        height = int(value)

                    self.canvas.resize_form(width, height)

                except ValueError:

                    self.statusBar().showMessage(
                        "Dimensão inválida"
                    )

                self.inspect_component(None)

            return

        key = self.properties.item(row, 0).text()
        value = self.properties.item(row, 1).text()

        before = self.canvas.snapshot()

        try:
            if key in item.properties:
                if key in COMPONENT_BOOLEAN_PROPERTIES:
                    if value.lower() not in [
                        "true", "false"
                    ]:
                        raise ValueError(
                            "Use True ou False"
                        )

                    value = value.lower() == "true"

                elif additional.property_type(item.kind, key):
                    value = additional.parse_property(
                        item.kind, key, value
                    )

                elif item.kind == "TrackBar" and key in (
                    "Minimum", "Maximum", "Position", "Frequency"
                ):
                    value = int(value)

                elif key == "FontSize":
                    value = int(value)

                    if not 6 <= value <= 72:
                        raise ValueError(
                            "Fonte: intervalo 6–72"
                        )

                elif key in ("Color", "FontColor"):
                    if value and not re.fullmatch(
                        r"#[0-9a-fA-F]{6}", value
                    ):
                        raise ValueError(
                            "Use #RRGGBB"
                        )

                item.update_properties({key: value})

            elif key == "Name":
                if not re.fullmatch(
                    r"[A-Za-z_][A-Za-z0-9_]*",
                    value
                ):
                    raise ValueError("Nome inválido")

                if any(
                    obj is not item
                    and obj.name == value
                    for obj in self.canvas.items
                ):
                    raise ValueError("Nome duplicado")

                item.name = value

            elif key == "Caption":
                item.caption = value
                item.apply_caption()

            elif key == "Left":
                item.move(
                    max(0, min(
                        int(value),
                        self.canvas.width()-item.width()
                    )),
                    item.y()
                )

            elif key == "Top":
                item.move(
                    item.x(),
                    max(0, min(
                        int(value),
                        self.canvas.height()-item.height()
                    ))
                )

            elif key == "Width":
                item.resize(
                    max(40, min(
                        int(value),
                        self.canvas.width()-item.x()
                    )),
                    item.height()
                )

            elif key == "Height":
                item.resize(
                    item.width(),
                    max(24, min(
                        int(value),
                        self.canvas.height()-item.y()
                    ))
                )

        except ValueError as exc:
            self.statusBar().showMessage(str(exc))

        self.component_changed(item)
        self.canvas.commit(before)

    def is_current_component(self, item):
        return (
            item is not None
            and isValid(item)
            and item is self.current_item
            and item in self.canvas.items
        )

    def set_component_property_color(self, item, key, value):
        if key not in ("Color", "FontColor"):
            raise ValueError("Invalid color property")

        if not self.is_current_component(item):
            return

        if not isinstance(value, str) or (
            value and not re.fullmatch(r"#[0-9a-fA-F]{6}", value)
        ):
            raise ValueError("Use #RRGGBB")

        before = self.canvas.snapshot()
        item.update_properties({key: value.upper()})
        self.canvas.commit(before)
        self.inspect_component(item)

    def choose_component_property_color(self, item, key):
        if not self.is_current_component(item):
            return

        if key == "FontColor":
            value = item.effective_font()[key]
            role = {
                "Button": QPalette.ColorRole.ButtonText,
                "Edit": QPalette.ColorRole.Text,
                "Memo": QPalette.ColorRole.Text,
                "ListBox": QPalette.ColorRole.Text,
            }.get(item.kind, QPalette.ColorRole.WindowText)
            title = "FontColor — Cor das letras"
        elif key == "Color":
            value = item.properties[key]
            role = (
                QPalette.ColorRole.Button
                if item.kind == "Button"
                else QPalette.ColorRole.Window
            )
            title = "Color — Cor de fundo"
        else:
            raise ValueError("Invalid color property")

        initial = (
            QColor(value)
            if value
            else item.control.palette().color(role)
        )

        color = QColorDialog.getColor(initial, self, title)
        if color.isValid():
            self.set_component_property_color(item, key, color.name())

    def set_component_background_color(self, item, value):
        self.set_component_property_color(item, "Color", value)

    def set_component_font_color(self, item, value):
        self.set_component_property_color(item, "FontColor", value)

    def choose_component_font_color(self, item):
        self.choose_component_property_color(item, "FontColor")

    def choose_color(self):
        item = self.current_item

        if not self.is_current_component(item):
            return

        color = QColorDialog.getColor(
            QColor(
                item.properties["Color"] or "#ffffff"
            ),
            self
        )

        if not color.isValid() or not self.is_current_component(item):
            return

        before = self.canvas.snapshot()

        for obj in self.canvas.selection:
            obj.update_properties({"Color": color.name()})

        self.canvas.commit(before)
        self.inspect_component(item)

    def choose_font(self):
        item = self.current_item
        if not self.is_current_component(item):
            return

        accepted, font = QFontDialog.getFont(item.control.font(), self)
        if not accepted or not self.is_current_component(item):
            return

        changes = {
            "FontName": font.family(),
            "FontSize": max(6, min(72, font.pointSize())),
            "FontBold": font.bold(),
            "FontItalic": font.italic(),
            "FontUnderline": font.underline(),
            "FontStrikeOut": font.strikeOut(),
        }

        before = self.canvas.snapshot()
        for obj in self.canvas.selection:
            obj.update_properties(changes)

        self.canvas.commit(before)
        self.inspect_component(item)

    def context_menu(self, pos):
        menu = QMenu(self)

        for key in [
            "Undo", "Redo", "Copy",
            "Paste", "Duplicate", "Delete"
        ]:
            menu.addAction(self.actions[key])

        alignment = menu.addMenu("Alinhamento")

        for key in [
            "left", "center", "right",
            "top", "middle", "bottom"
        ]:
            alignment.addAction(self.actions[key])

        menu.addAction(self.actions["Color"])
        menu.addAction(self.actions["Font"])

        menu.exec(
            self.canvas.mapToGlobal(pos)
        )


    def tree_selected(self, node, column):

        if node is self.form_node:

            self.canvas.select(None)
            self.workspace.setCurrentIndex(0)
            return

        super().tree_selected(node, column)



def self_test(window):
    canvas = window.canvas

    initial = canvas.snapshot()
    canvas.validate(initial)

    assert len(canvas.items) == 7
    print("INITIAL_FORM=PASS")

    a = canvas.add_component(
        "Button", 380, 30
    )

    b = canvas.add_component(
        "Label", 380, 90
    )

    canvas.select(a)
    canvas.select(b, additive=True)

    assert len(canvas.selection) == 2
    print("MULTIPLE_SELECTION=PASS")

    canvas.align("left")

    assert a.x() == b.x()
    print("ALIGNMENT=PASS")

    canvas.copy_selected()
    canvas.paste()

    assert len(canvas.items) == 11

    names = [obj.name for obj in canvas.items]
    assert len(names) == len(set(names))
    print("COPY_PASTE_UNIQUE_NAMES=PASS")

    canvas.delete_selected()
    assert len(canvas.items) == 9
    print("DELETE_SELECTION=PASS")

    canvas.undo()
    assert len(canvas.items) == 11
    print("UNDO=PASS")

    canvas.redo()
    assert len(canvas.items) == 9
    print("REDO=PASS")

    item = canvas.items[-1]
    canvas.select(item)

    item.update_properties({
        "Color": "#cceeff",
        "FontSize": 16,
        "FontBold": True,
    })

    assert item.control.font().pointSize() == 16
    assert item.control.font().bold()
    print("FONT_PROPERTIES=PASS")

    assert "#cceeff" in item.control.styleSheet()
    print("COLOR_PROPERTY=PASS")

    item.properties["Enabled"] = False
    item.apply_properties()
    assert not item.control.isEnabled()
    print("ENABLED_PROPERTY=PASS")

    item.properties["Visible"] = False
    item.apply_properties()
    assert item.control.isHidden()

    item.properties["Visible"] = True
    item.apply_properties()
    print("VISIBLE_PROPERTY=PASS")

    expected = canvas.snapshot()

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "Form1.ovcl.json"

        canvas.save_form(path)
        canvas.clear_items()

        assert not canvas.items

        canvas.load_form(path)
        assert canvas.snapshot() == expected

        print("FORM_ROUNDTRIP=PASS")

    invalid = canvas.snapshot()
    invalid["components"][0]["geometry"][0] = -1

    before = canvas.snapshot()

    try:
        canvas.restore(invalid)
        raise AssertionError(
            "Invalid geometry accepted"
        )
    except ValueError:
        pass

    assert canvas.snapshot() == before
    print("INVALID_FORM_REJECTION=PASS")

    canvas.restore(initial)
    assert canvas.snapshot() == initial

    assert len(window.tree_items) == 7
    print("PROJECT_TREE_SYNC=PASS")

    assert window.isVisible()
    print("ADVANCED_WORKSPACE=PASS")

    print("R6_0_DE_SMOKE_TEST=PASS")


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Visual OCCAM Builder")

    app.setStyleSheet(
        (
            base.RAD
            / "resources/themes/aqua.qss"
        ).read_text()
    )

    window = AdvancedWindow()
    window.show()

    if "--self-test" in sys.argv:
        app.processEvents()
        self_test(window)
        window.close()
        return 0

    return app.exec()




# Transputer readonly presentation.
# Configuration and persistence remain unchanged.

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import QTableWidgetItem

from rad.components.topology import NODE_KINDS, TOPOLOGY_READONLY
from rad.components.transputer_properties import (
    TRANSPUTER_READONLY,
)


def _linkusb_update_telemetry(
    self, item, status=None, bytes_sent=None, bytes_received=None
):
    if getattr(item, "kind", None) != "LinkUSB":
        raise ValueError("LinkUSB telemetry requires a LinkUSB component")
    if status is not None and (not isinstance(status, str) or not status.strip()):
        raise ValueError("LinkUSB status must be a non-empty string")
    for counter in (bytes_sent, bytes_received):
        if counter is not None and (type(counter) is not int or counter < 0):
            raise ValueError("LinkUSB counters must be non-negative integers")

    readings = getattr(self, "_linkusb_telemetry", None)
    if readings is None:
        readings = self._linkusb_telemetry = WeakKeyDictionary()
    if status is None and bytes_sent is None and bytes_received is None:
        readings.pop(item, None)
    else:
        readings[item] = {
            "Status": status if status is not None else "UNBOUND",
            "BytesSent": bytes_sent,
            "BytesReceived": bytes_received,
        }

    if getattr(self, "current_item", None) is item:
        table = self.properties
        values = _transputer_readonly_values(item, self)
        with QSignalBlocker(table):
            for row in range(table.rowCount()):
                label = table.item(row, 0)
                cell = table.item(row, 1)
                if label is None or cell is None:
                    continue
                key = label.text()
                if key in ("Status", "BytesSent", "BytesReceived"):
                    cell.setText(values[key])


AdvancedWindow.update_linkusb_telemetry = _linkusb_update_telemetry


def _transputer_readonly_values(item, window=None):
    kind = getattr(item, "kind", "")
    overrides = {}
    if kind == "LinkUSB":
        overrides = getattr(window, "_linkusb_telemetry", {}).get(item, {})
    elif kind == "TransputerNetwork" and window is not None:
        overrides = {"NodeCount": sum(node.kind in NODE_KINDS for node in window.canvas.items)}
    readonly = TOPOLOGY_READONLY.get(kind, TRANSPUTER_READONLY.get(kind, ()))

    return {
        key: "—" if value is None else str(value)
        for key, datatype, default in readonly
        for value in (overrides.get(key, default),)
    }


_transputer_original_values = (
    AdvancedWindow._component_property_values
)


def _transputer_component_values(self, item):

    values = dict(
        _transputer_original_values(self, item)
    )

    readonly = _transputer_readonly_values(item, self)

    assert not set(values) & set(readonly)

    values.update(readonly)

    return values


def _transputer_protect_readonly(self):

    item = getattr(self, "current_item", None)

    values = _transputer_readonly_values(item, self)

    if not values:
        return

    table = self.properties

    blocker = QSignalBlocker(table)

    try:

        found = set()

        for row in range(table.rowCount()):

            name = table.item(row, 0)

            if name is None:
                continue

            key = name.text()

            if key not in values:
                continue

            cell = table.item(row, 1)

            assert cell is not None

            if cell.text() != values[key]:
                cell.setText(values[key])

            for field in (name, cell):

                field.setFlags(
                    field.flags()
                    & ~Qt.ItemFlag.ItemIsEditable
                )

                field.setToolTip(
                    "Read-only Transputer contract"
                )

            found.add(key)

        assert found == set(values), (
            "READONLY_ROWS_MISSING",
            found,
            set(values),
        )

    finally:

        del blocker


_transputer_original_commit = (
    AdvancedWindow.property_edited
)


def _transputer_guard_commit(self, *args, **kwargs):

    values = _transputer_readonly_values(
        getattr(self, "current_item", None)
    )

    if values and args:

        first = args[0]

        if isinstance(first, QTableWidgetItem):

            row = first.row()

        elif type(first) is int:

            row = first

        else:

            row = -1

        if 0 <= row < self.properties.rowCount():

            name = self.properties.item(row, 0)

            if name is not None:

                key = name.text()

                if key in values:

                    _transputer_protect_readonly(self)

                    return

    return _transputer_original_commit(
        self, *args, **kwargs
    )


AdvancedWindow._component_property_values = (
    _transputer_component_values
)

AdvancedWindow.property_edited = (
    _transputer_guard_commit
)


_transputer_original_builder = (
    AdvancedWindow.inspect_component
)


def _transputer_build_readonly(self, *args, **kwargs):

    result = _transputer_original_builder(
        self, *args, **kwargs
    )

    _transputer_protect_readonly(self)

    return result


AdvancedWindow.inspect_component = (
    _transputer_build_readonly
)


import json as _linkusb_json
import os as _linkusb_os
from PySide6.QtCore import QTimer as _LinkUSBTimer


def _poll_linkusb_runtime_file(self):
    item = getattr(self, "current_item", None)
    if item is None or getattr(item, "kind", None) != "LinkUSB":
        return
    path = _linkusb_os.environ.get("T425_LINKUSB_TELEMETRY_FILE")
    if not path:
        path = "/tmp/occam-linkusb-telemetry-%d.json" % _linkusb_os.getuid()
    try:
        with open(path, encoding="utf-8") as source:
            reading = _linkusb_json.load(source)
        if reading.get("status") != "CONNECTED":
            self.update_linkusb_telemetry(item)
        else:
            self.update_linkusb_telemetry(
                item, reading["status"],
                int(reading["bytes_sent"]), int(reading["bytes_received"])
            )
    except (OSError, ValueError, KeyError, TypeError):
        self.update_linkusb_telemetry(item)


_linkusb_original_init = AdvancedWindow.__init__


def _linkusb_init_with_polling(self, *args, **kwargs):
    _linkusb_original_init(self, *args, **kwargs)
    self._linkusb_runtime_timer = _LinkUSBTimer(self)
    self._linkusb_runtime_timer.setInterval(250)
    self._linkusb_runtime_timer.timeout.connect(
        lambda: _poll_linkusb_runtime_file(self)
    )
    self._linkusb_runtime_timer.start()


AdvancedWindow.__init__ = _linkusb_init_with_polling


if __name__ == "__main__":
    sys.exit(main())
