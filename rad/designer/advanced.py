from rad.components import additional_properties as additional
from rad.components.factory import (
    TRACKBAR_DEFAULTS, validate_trackbar,
    apply_trackbar,
)
import copy
import errno
import json
import logging
import math
import os
import re
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QRect, Signal, QSize
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QApplication

from rad.components.form_properties import (
    EVENTS as FORM_EVENTS,
    validate_events,
)
from rad.components.registry import REGISTRY
from rad.components.topology import NODE_KINDS, NODE_REFERENCES, next_node_id
from rad.ui import main_window as base


FONT_PROPERTIES = {
    "FontName": "Font.Name",
    "FontSize": "Font.Size",
    "FontColor": "Font.Color",
    "FontBold": "Font.Bold",
    "FontItalic": "Font.Italic",
    "FontUnderline": "Font.Underline",
    "FontStrikeOut": "Font.StrikeOut",
}

LEGACY_FONT_FLAGS = {
    "ParentFont": False,
    "FontItalic": False,
    "FontUnderline": False,
    "FontStrikeOut": False,
}
COMPONENT_BOOLEAN_PROPERTIES = (
    "Enabled", "Visible", "FontBold", *LEGACY_FONT_FLAGS
)
LEGACY_COMPONENT_DEFAULTS = {**LEGACY_FONT_FLAGS, "FontColor": ""}
COMPONENT_PROPERTIES = {
    *COMPONENT_BOOLEAN_PROPERTIES, *FONT_PROPERTIES, "Color",
}
REQUIRED_COMPONENT_PROPERTIES = COMPONENT_PROPERTIES - LEGACY_COMPONENT_DEFAULTS.keys()


class SaveDurabilityError(OSError):
    """The destination was replaced, but directory sync failed."""


class FormRollbackError(RuntimeError):
    """The previous document could not be reconstructed after an Open failure."""


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Chave JSON duplicada: {key!r}")
        # The JSON decoder also accepts escaped, unpaired UTF-16 surrogates.
        try:
            key.encode("utf-8")
            if isinstance(value, str):
                value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("Texto JSON inválido para UTF-8") from exc
        result[key] = value
    return result


def reject_nonfinite_json(value):
    raise ValueError(f"Número JSON não finito: {value}")


def parse_json_float(value):
    number = float(value)
    if not math.isfinite(number):
        reject_nonfinite_json(value)
    return number


def sync_directory(path):
    if not hasattr(os, "O_DIRECTORY"):
        return

    unsupported = {errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP}
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError as exc:
        if exc.errno not in unsupported:
            raise


def component_event_defaults(kind):
    return dict.fromkeys(REGISTRY[kind].events, "")


def validate_component_events(kind, values):
    if not isinstance(kind, str) or kind not in base.DEFAULTS:
        raise ValueError("Tipo desconhecido")

    if not isinstance(values, dict):
        raise ValueError("Associações de eventos inválidas")

    result = component_event_defaults(kind)

    for name, procedure in values.items():
        if name not in result:
            raise ValueError(f"Evento desconhecido: {name!r}")

        # Use a known form event to apply the shared OCCAM identifier rules.
        validate_events({FORM_EVENTS[0]: procedure})
        result[name] = procedure

    return result


class AdvancedItem(base.DesignItem):

    def __init__(self, *args):
        super().__init__(*args)

        self.events = component_event_defaults(self.kind)
        self.properties = {
            "Enabled": True,
            "Visible": True,
            "Color": "",
            "FontName": self.control.font().family(),
            "FontSize": max(
                8, self.control.font().pointSize()
            ),
            "FontColor": "",
            "FontBold": False,
            **LEGACY_FONT_FLAGS,
            "ParentFont": True,
        }

        if self.kind == "TrackBar":
            self.properties.update(TRACKBAR_DEFAULTS)

        self.properties.update(
            additional.defaults(self.kind)
        )

        self.handle = ""
        self.group_origin = {}
        self.before_edit = None

    def handle_at(self, pos):
        x, y = pos.x(), pos.y()
        w, h = self.width(), self.height()

        left = x <= 9
        right = x >= w-10
        top = y <= 9
        bottom = y >= h-10

        if top and left:
            return "NW"
        if top and right:
            return "NE"
        if bottom and left:
            return "SW"
        if bottom and right:
            return "SE"

        if top and abs(x-w//2) <= 10:
            return "N"
        if bottom and abs(x-w//2) <= 10:
            return "S"
        if left and abs(y-h//2) <= 10:
            return "W"
        if right and abs(y-h//2) <= 10:
            return "E"

        return ""

    def effective_font(self):
        form = getattr(self.designer, "form_properties", None)

        if self.properties["ParentFont"] and form is not None:
            return {
                key: form[form_key]
                for key, form_key in FONT_PROPERTIES.items()
            }

        return {key: self.properties[key] for key in FONT_PROPERTIES}

    def update_properties(self, changes):
        if self.kind in additional.SCHEMA:
            candidate = dict(self.properties)
            candidate.update(changes)
            additional.validate(self.kind, candidate)

        if self.kind == "TrackBar":
            candidate = dict(self.properties)
            candidate.update(changes)
            validate_trackbar(candidate)
        old_node_id = None
        if self.kind in NODE_KINDS and "NodeID" in changes:
            new_node_id = changes["NodeID"]
            if new_node_id != self.properties["NodeID"]:
                if new_node_id in self.designer.node_ids():
                    raise ValueError(f"NodeID duplicado: {new_node_id}")
                if sum(
                    item.kind in NODE_KINDS and item.properties["NodeID"] == self.properties["NodeID"]
                    for item in self.designer.items
                ) == 1:
                    old_node_id = self.properties["NodeID"]

        if self.properties["ParentFont"] and FONT_PROPERTIES.keys() & changes.keys():
            self.properties.update(self.effective_font())
            self.properties["ParentFont"] = False

        self.properties.update(changes)
        self.apply_properties()
        if old_node_id is not None:
            for item in self.designer.items:
                for field in NODE_REFERENCES.get(item.kind, ()):
                    if item.properties[field] == old_node_id:
                        item.properties[field] = new_node_id
                        item.changed.emit(item)

    def apply_properties(self):
        p = self.properties

        if self.kind == "TrackBar":
            apply_trackbar(self.control, p)

        if self.kind in additional.SCHEMA:
            additional.apply(
                self.kind, self.control, p
            )

        effective = self.effective_font()
        family = effective["FontName"]
        size = effective["FontSize"]
        bold = effective["FontBold"]
        italic = effective["FontItalic"]
        underline = effective["FontUnderline"]
        strike_out = effective["FontStrikeOut"]

        font = QFont(family, size)
        font.setBold(bold)
        font.setItalic(italic)
        font.setUnderline(underline)
        font.setStrikeOut(strike_out)

        self.control.setEnabled(p["Enabled"])
        self.control.setVisible(p["Visible"])

        original_style = self.designer.original_styles.get(
            self.kind, ""
        )

        # Component properties take precedence over
        # the application-wide visual theme.
        safe_family = (
            family.replace(chr(92), "")
                  .replace(chr(34), "")
                  .replace(chr(10), "")
                  .replace(chr(13), "")
        )

        decorations = []
        if underline:
            decorations.append("underline")
        if strike_out:
            decorations.append("line-through")
        decoration = " ".join(decorations) or "none"

        local_style = (
            (original_style.rstrip().rstrip(";") + ";" if original_style else "")
            + 'font-family: "' + safe_family + '";'
            + f"font-size: {size}pt;"
            + f"font-weight: {'bold' if bold else 'normal'};"
            + f"font-style: {'italic' if italic else 'normal'};"
            + f"text-decoration: {decoration};"
        )

        if p["Color"]:
            local_style += (
                "background-color:" + p["Color"] + ";"
            )

        foreground = effective["FontColor"]

        if foreground:
            local_style += (
                "color: " + foreground + ";"
            )

        self.control.setStyleSheet(local_style)
        self.control.setFont(font)
        self.control.ensurePolished()
        self.control.update()

        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return

        canvas = self.designer

        shift = bool(
            event.modifiers()
            & Qt.KeyboardModifier.ShiftModifier
        )

        if shift:
            canvas.select(self, additive=True)

            if self not in canvas.selection:
                return
        elif self not in canvas.selection:
            canvas.select(self)

        if canvas.layout_locked():

            self.before_edit = None
            self.drag_origin = None
            self.group_origin = {}
            self.handle = ""

            event.accept()
            return

        self.before_edit = canvas.snapshot()

        self.drag_origin = (
            event.globalPosition().toPoint()
        )

        self.original_geometry = self.geometry()

        self.handle = self.handle_at(
            event.position().toPoint()
        )

        self.group_origin = {
            item: item.geometry()
            for item in canvas.selection
        }

        self.raise_()

    def mouseMoveEvent(self, event):

        if self.designer.layout_locked():

            self.unsetCursor()
            event.accept()
            return

        if self.drag_origin is None:
            cursors = {
                "NW": Qt.CursorShape.SizeFDiagCursor,
                "SE": Qt.CursorShape.SizeFDiagCursor,
                "NE": Qt.CursorShape.SizeBDiagCursor,
                "SW": Qt.CursorShape.SizeBDiagCursor,
                "N": Qt.CursorShape.SizeVerCursor,
                "S": Qt.CursorShape.SizeVerCursor,
                "E": Qt.CursorShape.SizeHorCursor,
                "W": Qt.CursorShape.SizeHorCursor,
            }

            handle = self.handle_at(
                event.position().toPoint()
            )

            self.setCursor(
                cursors.get(
                    handle,
                    Qt.CursorShape.SizeAllCursor
                )
            )
            return

        delta = (
            event.globalPosition().toPoint()
            - self.drag_origin
        )

        dx, dy = delta.x(), delta.y()
        canvas = self.designer

        if self.handle:
            g = self.original_geometry

            x1, y1 = g.x(), g.y()
            x2 = x1 + g.width()
            y2 = y1 + g.height()

            if "W" in self.handle:
                x1 = canvas.snap_coordinate(x1+dx, 0, x2-40)

            if "E" in self.handle:
                x2 = canvas.snap_coordinate(
                    x2+dx, x1+40, canvas.width()
                )

            if "N" in self.handle:
                y1 = canvas.snap_coordinate(y1+dy, 0, y2-24)

            if "S" in self.handle:
                y2 = canvas.snap_coordinate(
                    y2+dy, y1+24, canvas.height()
                )

            self.setGeometry(
                x1, y1, x2-x1, y2-y1
            )

        else:
            geometries = list(
                self.group_origin.values()
            )

            if not geometries:
                return

            left = min(g.x() for g in geometries)
            top = min(g.y() for g in geometries)

            right = max(
                g.x()+g.width()
                for g in geometries
            )

            bottom = max(
                g.y()+g.height()
                for g in geometries
            )

            dx = canvas.snap_coordinate(
                left + dx,
                0,
                canvas.width() - (right-left)
            ) - left

            dy = canvas.snap_coordinate(
                top + dy,
                0,
                canvas.height() - (bottom-top)
            ) - top

            for item, g in self.group_origin.items():
                item.move(
                    g.x()+dx, g.y()+dy
                )

        self.changed.emit(self)

    def mouseReleaseEvent(self, event):
        if self.before_edit is not None:
            self.designer.commit(
                self.before_edit
            )

        self.before_edit = None
        self.drag_origin = None
        self.group_origin = {}
        self.handle = ""

        self.changed.emit(self)


class AdvancedCanvas(base.FormCanvas):

    removed = Signal(object)
    history_changed = Signal()
    form_resized = Signal(int, int)

    MIN_FORM_WIDTH = 160
    MIN_FORM_HEIGHT = 120
    MAX_FORM_SIZE = 4096

    def __init__(self):
        super().__init__()

        self.selection = []
        self.undo_stack = []
        self.redo_stack = []
        self.clipboard_data = []
        self.original_styles = {}
        self.restoring = False
        self._rebuilding = False

    def layout_locked(self):

        return bool(
            getattr(self, "form_properties", {})
            .get("Locked", False)
        ) and not self.restoring

    def graphical_resize_allowed(self):

        p = getattr(self, "form_properties", {})

        return (
            not p.get("Locked", False)
            and p.get("Resizable", True)
            and p.get("BorderStyle", "Sizeable") == "Sizeable"
        )

    def snap_coordinate(self, value, lower, upper):

        p = getattr(self, "form_properties", {})

        if lower > upper:
            return lower

        if (
            p.get("SnapToGrid", False)
            and not self.restoring
        ):

            step = p.get("GridSize", 8)

            first = -((-lower) // step) * step
            last = (upper // step) * step

            if first <= last:

                value = (
                    (value + step // 2) // step
                ) * step

                return max(first, min(value, last))

        return max(lower, min(value, upper))

    def minimum_form_size(self):

        width = self.MIN_FORM_WIDTH
        height = self.MIN_FORM_HEIGHT

        for item in self.items:

            width = max(
                width, item.x() + item.width()
            )

            height = max(
                height, item.y() + item.height()
            )

        return width, height

    def apply_form_size(self, width, height):
        self.setFixedSize(width, height)
        self.sync_form_frame()
        if not self._rebuilding:
            self.form_resized.emit(width, height)

    def sync_form_frame(self):
        from PySide6.QtWidgets import QScrollArea

        frame = self.parentWidget()

        if frame is not None and frame.layout() is not None:
            layout = frame.layout()
            layout.invalidate()

            # The layout minimum includes the fixed canvas, visible
            # title bar and current margins.
            frame.setFixedSize(layout.minimumSize())
            layout.activate()
            frame.updateGeometry()

            parent = frame.parentWidget()

            while parent is not None:

                if isinstance(parent, QScrollArea):

                    parent.setWidgetResizable(True)

                    host = parent.widget()

                    if host is not None:

                        host_layout = host.layout()

                        if host_layout is not None:

                            host_layout.invalidate()

                            hint = host_layout.minimumSize()

                            host.setMinimumSize(
                                max(
                                    frame.width(),
                                    hint.width()
                                ),
                                max(
                                    frame.height(),
                                    hint.height()
                                )
                            )

                            host_layout.activate()

                        host.updateGeometry()

                    parent.viewport().update()
                    break

                parent.updateGeometry()
                parent = parent.parentWidget()

        self.updateGeometry()
        self.update()

    def resize_form(self, width, height, record=True):

        if self.layout_locked():
            return self.width(), self.height()

        if type(width) is not int or type(height) is not int:
            raise ValueError("Dimensões devem ser inteiras")

        minimum_w, minimum_h = self.minimum_form_size()

        width = max(
            minimum_w,
            min(width, self.MAX_FORM_SIZE)
        )

        height = max(
            minimum_h,
            min(height, self.MAX_FORM_SIZE)
        )

        before = self.snapshot()

        self.apply_form_size(width, height)

        if record:
            self.commit(before)

        return width, height

    def unique_name(self, kind):
        names = {item.name for item in self.items}
        n = self.counters.get(kind, 0)

        while True:
            n += 1
            name = f"{kind}{n}"

            if name not in names:
                self.counters[kind] = n
                return name

    def node_ids(self):
        return {item.properties["NodeID"] for item in self.items if item.kind in NODE_KINDS}

    def add_component(self, kind, x, y):

        if self.layout_locked():
            return None

        if kind not in base.DEFAULTS:
            return None

        before = None if self.restoring else self.snapshot()

        name = self.unique_name(kind)

        item = AdvancedItem(
            self, kind, name, x, y
        )

        if kind in NODE_KINDS:
            used = self.node_ids()
            used.update(
                obj.properties[field]
                for obj in self.items
                if obj.kind == "Link"
                for field in NODE_REFERENCES["Link"]
            )
            item.properties["NodeID"] = next_node_id(used)

        self.original_styles.setdefault(
            kind, item.control.styleSheet()
        )

        item.move(
            self.snap_coordinate(
                x, 0, self.width()-item.width()
            ),
            self.snap_coordinate(
                y, 0, self.height()-item.height()
            )
        )

        item.apply_properties()
        self.items.append(item)
        item.selected.connect(self.select)
        item.changed.connect(self.changed.emit)

        self.added.emit(item)
        if not self._rebuilding:
            self.select(item)

        if before is not None:
            self.commit(before)

        return item

    def select(self, item, additive=False):
        if item is None:
            self.selection = []

        elif additive:
            if item in self.selection:
                self.selection.remove(item)
            else:
                self.selection.append(item)

        else:
            self.selection = [item]

        for obj in self.items:
            obj.active = obj in self.selection
            obj.update()

        primary = (
            self.selection[-1]
            if self.selection else None
        )

        if not self._rebuilding:
            self.selected.emit(primary)

    def select_all(self):
        self.selection = list(self.items)

        for item in self.items:
            item.active = True
            item.update()

        self.selected.emit(
            self.selection[-1]
            if self.selection else None
        )

    def item_data(self, item):
        return {
            "kind": item.kind,
            "name": item.name,
            "caption": item.caption,
            "geometry": [
                item.x(), item.y(),
                item.width(), item.height()
            ],
            "properties": copy.deepcopy(
                item.properties
            ),
            "events": copy.deepcopy(item.events),
        }

    def set_component_event(self, item, name, procedure):
        if item not in self.items:
            raise ValueError("Componente fora do formulário")

        if not isinstance(name, str):
            raise ValueError("Nome de evento inválido")

        validate_component_events(item.kind, {name: procedure})

        if item.events[name] == procedure:
            return

        before = self.snapshot()
        item.events[name] = procedure
        self.commit(before)
        item.changed.emit(item)

    def snapshot(self):
        return {
            "format": "OVCL-FORM",
            "version": 1,
            "name": "Form1",
            "size": [
                self.width(), self.height()
            ],
            "components": [
                self.item_data(item)
                for item in self.items
            ]
        }

    def commit(self, before):
        if self.restoring:
            return

        if before != self.snapshot():
            self.undo_stack.append(
                copy.deepcopy(before)
            )

            self.undo_stack = self.undo_stack[-100:]
            self.redo_stack.clear()
            self.history_changed.emit()

    def clear_items(self):
        self.select(None)

        for item in list(self.items):
            self.removed.emit(item)
            item.hide()
            item.deleteLater()

        self.items.clear()

    def create_from_data(self, data, rename=False):
        kind = data["kind"]
        events = validate_component_events(kind, data.get("events", {}))
        x, y, w, h = data["geometry"]

        item = self.add_component(kind, x, y)

        if not rename:
            item.name = data["name"]

        item.caption = data["caption"]
        item.setGeometry(x, y, w, h)
        item.events = events

        item.properties.update(LEGACY_COMPONENT_DEFAULTS)
        item.properties.update(data["properties"])

        item.apply_caption()
        item.apply_properties()
        item.changed.emit(item)

        return item

    def validate(self, data):
        if not isinstance(data, dict):
            raise ValueError("Formato inválido")

        if data.keys() - {
            "format", "version", "name", "size", "components",
            "form_properties", "form_events",
        }:
            raise ValueError("Campos de formulário desconhecidos")

        version = data.get("version")
        if (
            data.get("format") != "OVCL-FORM"
            or type(version) is not int
            or version != 1
        ):
            raise ValueError(
                "Versão de formulário incompatível"
            )

        form_name = data.get("name")

        if not isinstance(form_name, str) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*", form_name
        ):
            raise ValueError("Nome de formulário inválido")

        size = data.get("size")

        if (
            not isinstance(size, list)
            or len(size) != 2
            or any(type(v) is not int for v in size)
        ):
            raise ValueError("Dimensão inválida")

        form_width, form_height = size

        if not (
            self.MIN_FORM_WIDTH
            <= form_width <= self.MAX_FORM_SIZE
            and self.MIN_FORM_HEIGHT
            <= form_height <= self.MAX_FORM_SIZE
        ):
            raise ValueError("Dimensão fora dos limites")

        names = set()

        components = data.get("components")

        if not isinstance(components, list):
            raise ValueError("Componentes inválidos")

        if len(components) > 1000:
            raise ValueError("Limite de componentes")

        required_fields = {"kind", "name", "caption", "geometry", "properties"}
        allowed_fields = required_fields | {"events"}
        for obj in components:
            if (
                not isinstance(obj, dict)
                or not required_fields <= obj.keys() <= allowed_fields
            ):
                raise ValueError("Estrutura de componente inválida")

            validate_component_events(obj["kind"], obj.get("events", {}))

            name = obj["name"]

            if not isinstance(name, str) or not re.fullmatch(
                r"[A-Za-z_][A-Za-z0-9_]*", name
            ):
                raise ValueError("Nome inválido")

            if name in names:
                raise ValueError("Nome duplicado")

            names.add(name)

            if not isinstance(obj["caption"], str):
                raise ValueError("Caption inválido")

            geometry = obj["geometry"]

            if (
                not isinstance(geometry, list)
                or len(geometry) != 4
                or any(
                    type(v) is not int
                    for v in geometry
                )
            ):
                raise ValueError("Geometria inválida")

            x, y, w, h = geometry

            if (
                x < 0 or y < 0
                or w < 40 or h < 24
                or x+w > form_width
                or y+h > form_height
            ):
                raise ValueError(
                    "Componente fora do formulário"
                )

            p = obj["properties"]

            allowed_properties = (
                COMPONENT_PROPERTIES
                | additional.defaults(obj["kind"]).keys()
            )

            required_properties = REQUIRED_COMPONENT_PROPERTIES

            if obj["kind"] == "TrackBar":
                allowed_properties = (
                    COMPONENT_PROPERTIES | TRACKBAR_DEFAULTS.keys()
                )
                required_properties = (
                    REQUIRED_COMPONENT_PROPERTIES
                    | TRACKBAR_DEFAULTS.keys()
                )

            if (
                not isinstance(p, dict)
                or not required_properties <= p.keys() <= allowed_properties
            ):
                raise ValueError("Propriedades de componente inválidas")

            if obj["kind"] == "TrackBar":
                validate_trackbar(p)

            if obj["kind"] in additional.SCHEMA:
                additional.validate(obj["kind"], p)

            for key in COMPONENT_BOOLEAN_PROPERTIES:
                if type(p.get(key, LEGACY_COMPONENT_DEFAULTS.get(key))) is not bool:
                    raise ValueError(
                        "Propriedade booleana inválida"
                    )

            if (
                type(p["FontSize"]) is not int
                or not 6 <= p["FontSize"] <= 72
            ):
                raise ValueError("Fonte inválida")

            if not isinstance(p["FontName"], str):
                raise ValueError("Fonte inválida")

            foreground = p.get("FontColor", "")

            if not isinstance(foreground, str):
                raise ValueError("Cor da fonte inválida")

            if foreground and not re.fullmatch(
                r"#[0-9a-fA-F]{6}", foreground
            ):
                raise ValueError("Cor da fonte inválida")

            if not isinstance(p["Color"], str):
                raise ValueError("Cor inválida")

            if p["Color"] and not re.fullmatch(
                r"#[0-9a-fA-F]{6}", p["Color"]
            ):
                raise ValueError("Cor inválida")

        return True

    def _restore_contents(self, data):
        self.clear_items()
        self.counters.clear()
        self.apply_form_size(*data["size"])

        for obj in data["components"]:
            self.create_from_data(obj)

    def _reconstruct(self, data):
        previous_restoring = self.restoring
        existing_children = set(self.children())
        self.restoring = self._rebuilding = True

        try:
            self._restore_contents(data)
        except Exception:
            # A constructor can fail after Qt has attached the widget.
            for child in self.children():
                if (
                    isinstance(child, base.DesignItem)
                    and child not in existing_children
                    and child not in self.items
                ):
                    child.hide()
                    child.deleteLater()
            raise
        finally:
            self._rebuilding = False
            self.restoring = previous_restoring

    def _publish_restored_form(self):
        self.selected.emit(self.selection[-1] if self.selection else None)
        self.form_resized.emit(self.width(), self.height())

    def restore(self, data):
        self.validate(data)
        self._reconstruct(data)
        self._publish_restored_form()

    def undo(self):
        if not self.undo_stack:
            return

        previous = self.undo_stack.pop()
        self.redo_stack.append(self.snapshot())
        self.restore(previous)
        self.history_changed.emit()

    def redo(self):
        if not self.redo_stack:
            return

        next_state = self.redo_stack.pop()
        self.undo_stack.append(self.snapshot())
        self.restore(next_state)
        self.history_changed.emit()

    def delete_selected(self):
        if self.layout_locked():
            return

        before = self.snapshot()
        selected = list(self.selection)

        self.select(None)

        for item in selected:
            self.removed.emit(item)
            self.items.remove(item)
            item.hide()
            item.deleteLater()

        self.commit(before)

    def copy_selected(self):
        self.clipboard_data = [
            self.item_data(item)
            for item in self.selection
        ]

    def paste(self):

        if self.layout_locked():
            return

        if not self.clipboard_data:
            return

        # Preserve the complete clipboard geometry.

        objects = copy.deepcopy(self.clipboard_data)

        for obj in objects:
            validate_component_events(obj["kind"], obj.get("events", {}))

        geometries = [
            obj["geometry"] for obj in objects
        ]

        left = min(g[0] for g in geometries)
        top = min(g[1] for g in geometries)

        right = max(
            g[0] + g[2] for g in geometries
        )

        bottom = max(
            g[1] + g[3] for g in geometries
        )

        group_width = right - left
        group_height = bottom - top

        if (
            group_width > self.width()
            or group_height > self.height()
        ):
            return

        # Snap the group anchor before entering restore mode.

        target_left = self.snap_coordinate(
            left + 15,
            0,
            self.width() - group_width
        )

        target_top = self.snap_coordinate(
            top + 15,
            0,
            self.height() - group_height
        )

        used_nodes = self.node_ids()
        copied_nodes = {
            obj["properties"]["NodeID"] for obj in objects if obj["kind"] in NODE_KINDS
        }
        used_nodes.update(copied_nodes)
        node_ids = {}
        for obj in objects:
            if obj["kind"] in NODE_KINDS:
                properties = obj["properties"]
                old_id = properties["NodeID"]
                new_id = next_node_id(used_nodes)
                used_nodes.add(new_id)
                properties["NodeID"] = new_id
                node_ids.setdefault(old_id, new_id)

        for obj in objects:
            for field in NODE_REFERENCES.get(obj["kind"], ()):
                properties = obj["properties"]
                properties[field] = node_ids.get(properties[field], properties[field])

        dx = target_left - left
        dy = target_top - top

        for obj in objects:

            x, y, w, h = obj["geometry"]

            obj["geometry"] = [
                x + dx,
                y + dy,
                w,
                h
            ]

        before = self.snapshot()
        created = []

        previous_restoring = self.restoring
        self.restoring = True

        try:

            for obj in objects:

                created.append(
                    self.create_from_data(
                        obj, rename=True
                    )
                )

        finally:

            self.restoring = previous_restoring

        self.select(None)

        for item in created:
            self.select(item, additive=True)

        self.commit(before)


    def duplicate(self):
        if self.layout_locked():
            return

        self.copy_selected()
        self.paste()

    def align(self, mode):
        if self.layout_locked():
            return

        if len(self.selection) < 2:
            return

        before = self.snapshot()

        anchor = self.selection[0].geometry()

        for item in self.selection[1:]:
            x, y = item.x(), item.y()

            if mode == "left":
                x = anchor.x()

            elif mode == "center":
                x = (
                    anchor.x()
                    + (anchor.width()-item.width())//2
                )

            elif mode == "right":
                x = (
                    anchor.x()+anchor.width()
                    - item.width()
                )

            elif mode == "top":
                y = anchor.y()

            elif mode == "middle":
                y = (
                    anchor.y()
                    + (anchor.height()-item.height())//2
                )

            elif mode == "bottom":
                y = (
                    anchor.y()+anchor.height()
                    - item.height()
                )

            item.move(
                max(0, min(
                    x, self.width()-item.width()
                )),
                max(0, min(
                    y, self.height()-item.height()
                ))
            )

        self.commit(before)
        self.selected.emit(self.selection[-1])

    def save_form(self, path):
        path = Path(path)
        data = self.snapshot()
        self.validate(data)

        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=path.parent,
                prefix=".ovcl-", suffix=".tmp", delete=False,
            ) as stream:
                temporary = Path(stream.name)
                json.dump(data, stream, indent=2, ensure_ascii=False,
                          allow_nan=False, sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())

            os.replace(temporary, path)
        except Exception:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            raise

        try:
            sync_directory(path.parent)
        except OSError as exc:
            raise SaveDurabilityError(
                f"O arquivo foi substituído em {path}. "
                f"Falha ao sincronizar a pasta: {exc}"
            ) from exc

    def load_form(self, path):
        data = json.loads(
            Path(path).read_text(encoding="utf-8"),
            object_pairs_hook=unique_json_object,
            parse_constant=reject_nonfinite_json,
            parse_float=parse_json_float,
        )

        self.validate(data)
        before = self.snapshot()
        selection = [item.name for item in self.selection]
        undo, redo = copy.deepcopy((self.undo_stack, self.redo_stack))
        counters = self.counters.copy()
        clipboard = copy.deepcopy(self.clipboard_data)
        styles = self.original_styles.copy()

        try:
            self._reconstruct(data)
        except Exception as load_error:
            try:
                try:
                    self._reconstruct(before)
                    items = {item.name: item for item in self.items}
                    self.selection = [items[name] for name in selection]
                    for item in self.selection:
                        item.active = True
                        item.update()
                finally:
                    self.undo_stack[:] = undo
                    self.redo_stack[:] = redo
                    self.counters.clear()
                    self.counters.update(counters)
                    self.clipboard_data[:] = clipboard
                    self.original_styles.clear()
                    self.original_styles.update(styles)
            except Exception as rollback_error:
                message = (
                    f"Falha crítica ao recuperar o formulário anterior: {rollback_error}. "
                    f"Falha na abertura: {load_error}"
                )
                logging.getLogger(__name__).critical(message, exc_info=True)
                self._publish_restored_form()
                raise FormRollbackError(message) from rollback_error

            self._publish_restored_form()
            raise

        self._publish_restored_form()
        self.commit(before)
