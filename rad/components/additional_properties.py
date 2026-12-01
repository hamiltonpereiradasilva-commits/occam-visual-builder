import json
import math
import re

from datetime import date, time


SCHEMA = {
    "Gauge": (
        ("Minimum", "integer", 0),
        ("Maximum", "integer", 100),
        ("Value", "integer", 50),
    ),

    "Chart": (
        ("Series", "string", "[]"),
        ("ShowLegend", "boolean", True),
    ),

    "StringGrid": (
        ("RowCount", "integer", 4),
        ("ColCount", "integer", 4),
    ),

    "TreeView": (
        ("Items", "string", '["Item 1","Item 2"]'),
        ("ShowRoot", "boolean", True),
    ),

    "ListView": (
        ("Items", "string", '["Item 1","Item 2","Item 3"]'),
    ),

    "PageControl": (
        ("Pages", "string", '["Page1","Page2"]'),
        ("ActivePage", "integer", 0),
    ),

    "ScrollBox": (
        ("HorizontalScroll", "boolean", True),
        ("VerticalScroll", "boolean", True),
    ),

    "Calendar": (
        ("SelectedDate", "string", "2026-01-01"),
        ("GridVisible", "boolean", True),
    ),

    "Clock": (
        ("Time", "string", "10:10:30"),
        ("ShowSeconds", "boolean", True),
    ),

    "LED": (
        ("Active", "boolean", False),
        ("ActiveColor", "color", "#22C55E"),
        ("InactiveColor", "color", "#64748B"),
    ),
}


ADDITIONAL_EVENTS = {
    "Gauge": ("OnChange",),
    "Chart": ("OnClick",),
    "StringGrid": ("OnSelectCell", "OnChange"),
    "TreeView": ("OnChange", "OnExpand", "OnCollapse"),
    "ListView": ("OnSelectItem", "OnDblClick"),
    "PageControl": ("OnChange",),
    "ScrollBox": ("OnScroll",),
    "Calendar": ("OnChange",),
    "Clock": ("OnTimer",),
    "LED": ("OnClick",),
}


def defaults(kind):
    return {
        name: value
        for name, _, value in SCHEMA.get(kind, ())
    }


def property_type(kind, key):
    return next(
        (
            value_type
            for name, value_type, _ in SCHEMA.get(kind, ())
            if name == key
        ),
        None
    )


def parse_property(kind, key, value):

    value_type = property_type(kind, key)

    if value_type == "integer":
        if type(value) is bool:
            raise ValueError("Integer required")
        return int(value)

    if value_type == "boolean":

        if type(value) is bool:
            return value

        normalized = str(value).strip().lower()

        if normalized not in ("true", "false"):
            raise ValueError("Boolean required")

        return normalized == "true"

    if value_type == "color":
        return str(value).strip().upper()

    if value_type == "string":
        return str(value)

    raise ValueError(f"Unknown property: {kind}.{key}")


def string_list(value):

    result = json.loads(value)

    if not isinstance(result, list):
        raise ValueError("JSON list required")

    if len(result) > 256:
        raise ValueError("Too many items")

    if any(
        not isinstance(x, str) or len(x) > 512
        for x in result
    ):
        raise ValueError("Invalid list item")

    return result


def numeric_list(value):

    result = json.loads(value)

    if not isinstance(result, list):
        raise ValueError("JSON list required")

    if len(result) > 4096:
        raise ValueError("Too many samples")

    for x in result:

        if type(x) not in (int, float):
            raise ValueError("Numeric sample required")

        if not math.isfinite(x) or abs(x) > 1e12:
            raise ValueError("Invalid numeric sample")

    return result


def validate(kind, properties):
    if kind in TRANSPUTER_SCHEMA or kind in TOPOLOGY_SCHEMA:
        return validate_transputer(kind, properties)

    if kind in SYSTEM_SCHEMA:
        return validate_system(kind, properties)
    if kind in DIALOG_SCHEMA:
        return validate_dialog(kind, properties)
    p = defaults(kind)

    for key in p:
        if key in properties:
            p[key] = properties[key]

    for key, value_type, _ in SCHEMA.get(kind, ()):

        value = p[key]

        if value_type == "integer":

            if type(value) is not int:
                raise ValueError(f"{key}: integer required")

            if not -2147483648 <= value <= 2147483647:
                raise ValueError(f"{key}: integer overflow")

        elif value_type == "boolean":

            if type(value) is not bool:
                raise ValueError(f"{key}: boolean required")

        elif value_type == "color":

            if not isinstance(value, str):
                raise ValueError(f"{key}: invalid color")

            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
                raise ValueError(f"{key}: invalid color")

        elif value_type == "string":

            if not isinstance(value, str):
                raise ValueError(f"{key}: string required")

            if len(value) > 65536:
                raise ValueError(f"{key}: string too long")

    if kind == "Gauge":

        if not p["Minimum"] <= p["Value"] <= p["Maximum"]:
            raise ValueError("Gauge value outside range")

    elif kind == "Chart":
        numeric_list(p["Series"])

    elif kind == "StringGrid":

        if not 1 <= p["RowCount"] <= 256:
            raise ValueError("Invalid RowCount")

        if not 1 <= p["ColCount"] <= 128:
            raise ValueError("Invalid ColCount")

    elif kind in ("TreeView", "ListView"):
        string_list(p["Items"])

    elif kind == "PageControl":

        pages = string_list(p["Pages"])

        if not pages:
            raise ValueError("At least one page required")

        if len(set(pages)) != len(pages):
            raise ValueError("Duplicate page names")

        if any(not page.strip() for page in pages):
            raise ValueError("Empty page name")

        if not 0 <= p["ActivePage"] < len(pages):
            raise ValueError("Invalid ActivePage")

    elif kind == "Calendar":

        value = date.fromisoformat(p["SelectedDate"])

        if value.isoformat() != p["SelectedDate"]:
            raise ValueError("Use YYYY-MM-DD")

    elif kind == "Clock":

        if not re.fullmatch(
            r"\d{2}:\d{2}:\d{2}", p["Time"]
        ):
            raise ValueError("Use HH:MM:SS")

        time.fromisoformat(p["Time"])

    return p


def apply(kind, control, properties):

    # Qt belongs to the representation layer.
    # Schema and validation remain usable without Qt.

    if kind in TRANSPUTER_SCHEMA or kind in TOPOLOGY_SCHEMA:
        return
    if kind in SYSTEM_SCHEMA:
        return apply_system(kind, control, properties)
    if kind in DIALOG_SCHEMA:
        return
    from PySide6.QtCore import Qt, QDate, QTime
    from PySide6.QtWidgets import QWidget, QTreeWidgetItem

    p = validate(kind, properties)

    if kind == "Gauge":

        control.setRange(
            p["Minimum"], p["Maximum"]
        )

        control.setValue(p["Value"])

    elif kind == "Chart":

        control.series = numeric_list(p["Series"])
        control.show_legend = p["ShowLegend"]
        control.update()

    elif kind == "StringGrid":

        control.setRowCount(p["RowCount"])
        control.setColumnCount(p["ColCount"])

    elif kind == "TreeView":

        items = string_list(p["Items"])

        control.clear()

        if p["ShowRoot"]:

            root = QTreeWidgetItem(["Root"])
            control.addTopLevelItem(root)

            for text in items:
                root.addChild(QTreeWidgetItem([text]))

        else:

            for text in items:
                control.addTopLevelItem(
                    QTreeWidgetItem([text])
                )

        control.expandAll()

    elif kind == "ListView":

        control.list_model.setStringList(
            string_list(p["Items"])
        )

    elif kind == "PageControl":

        pages = string_list(p["Pages"])

        current = [
            control.tabText(i)
            for i in range(control.count())
        ]

        if current != pages:

            while control.count():

                page = control.widget(0)

                control.removeTab(0)
                page.deleteLater()

            for name in pages:
                control.addTab(QWidget(), name)

        control.setCurrentIndex(p["ActivePage"])

    elif kind == "ScrollBox":

        for key, setter in (
            (
                "HorizontalScroll",
                control.setHorizontalScrollBarPolicy
            ),
            (
                "VerticalScroll",
                control.setVerticalScrollBarPolicy
            ),
        ):

            setter(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
                if p[key]
                else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )

    elif kind == "Calendar":

        control.setSelectedDate(
            QDate.fromString(
                p["SelectedDate"], "yyyy-MM-dd"
            )
        )

        control.setGridVisible(p["GridVisible"])

    elif kind == "Clock":

        control.display_time = QTime.fromString(
            p["Time"], "HH:mm:ss"
        )

        control.show_seconds = p["ShowSeconds"]
        control.update()

    elif kind == "LED":

        control.active = p["Active"]
        control.active_color = p["ActiveColor"]
        control.inactive_color = p["InactiveColor"]
        control.update()


# Declarative nonvisual dialog schema.
from rad.components.dialog_properties import (
    DIALOG_SCHEMA,
    DIALOG_EVENTS,
    validate as validate_dialog,
)

_DIALOG_TYPE_TOKENS = {'integer': 'integer', 'string': 'string', 'boolean': 'boolean', 'color': 'color'}

SCHEMA.update({
    kind: tuple(
        (key, _DIALOG_TYPE_TOKENS[datatype], default)
        for key, datatype, default in entries
    )
    for kind, entries in DIALOG_SCHEMA.items()
})

ADDITIONAL_EVENTS.update(DIALOG_EVENTS)


# Declarative System component configuration.

from rad.components.system_properties import (
    SCHEMA as SYSTEM_SCHEMA,
    EVENTS as SYSTEM_EVENTS,
    validate as validate_system,
    apply as apply_system,
)

SCHEMA.update(SYSTEM_SCHEMA)
ADDITIONAL_EVENTS.update(SYSTEM_EVENTS)


# Transputer configuration: no runtime binding.

from rad.components.topology import TOPOLOGY_SCHEMA
from rad.components.transputer_properties import (
    TRANSPUTER_SCHEMA,
    TRANSPUTER_READONLY,
    TRANSPUTER_EVENTS,
    validate as validate_transputer,
)

SCHEMA.update({
    kind: tuple(
        (
            key,
            "string"
            if datatype in ("identifier", "hex32", "enum")
            else datatype,
            default,
        )
        for key, datatype, default in entries
    )
    for kind, entries in {**TRANSPUTER_SCHEMA, **TOPOLOGY_SCHEMA}.items()
})

ADDITIONAL_EVENTS.update(TRANSPUTER_EVENTS)
