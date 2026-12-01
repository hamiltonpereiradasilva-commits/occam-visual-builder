from dataclasses import dataclass
import copy
import re


@dataclass(frozen=True)
class PropertySpec:

    name: str
    group: str
    kind: str
    default: object
    choices: tuple = ()
    minimum: int = 0
    maximum: int = 0
    scope: str = "DESIGN"


def P(name, group, kind, default,
      choices=(), minimum=0, maximum=0,
      scope="DESIGN"):

    return PropertySpec(
        name, group, kind, default,
        choices, minimum, maximum, scope
    )


PROPERTIES = (

    P("Name", "Identification",
      "identifier", "Form1"),

    P("Caption", "Identification",
      "string", "Form1"),

    P("Tag", "Identification",
      "integer", 0,
      minimum=-2147483648,
      maximum=2147483647),

    P("Hint", "Identification",
      "string", ""),

    P("ShowHint", "Identification",
      "boolean", False),

    P("Left", "Geometry",
      "integer", 0,
      minimum=-32768, maximum=32767,
      scope="RUNTIME"),

    P("Top", "Geometry",
      "integer", 0,
      minimum=-32768, maximum=32767,
      scope="RUNTIME"),

    P("Width", "Geometry",
      "integer", 560,
      minimum=160, maximum=4096),

    P("Height", "Geometry",
      "integer", 380,
      minimum=120, maximum=4096),

    P("MinWidth", "Geometry",
      "integer", 160,
      minimum=160, maximum=4096),

    P("MinHeight", "Geometry",
      "integer", 120,
      minimum=120, maximum=4096),

    P("MaxWidth", "Geometry",
      "integer", 4096,
      minimum=160, maximum=4096),

    P("MaxHeight", "Geometry",
      "integer", 4096,
      minimum=120, maximum=4096),

    P("Position", "Geometry",
      "enum", "ScreenCenter",
      ("Designed", "ScreenCenter",
       "DesktopCenter", "Default"),
      scope="RUNTIME"),

    P("Color", "Appearance",
      "color", "#F9FBFF"),

    P("BorderStyle", "Appearance",
      "enum", "Sizeable",
      ("Sizeable", "Single", "Dialog", "None")),

    P("Icon", "Appearance",
      "file", "", scope="RUNTIME"),

    P("Opacity", "Appearance",
      "integer", 100,
      minimum=10, maximum=100,
      scope="RUNTIME"),

    P("DoubleBuffered", "Appearance",
      "boolean", True, scope="RUNTIME"),

    P("Font.Name", "Font",
      "font", "Helvetica Neue"),

    P("Font.Size", "Font",
      "integer", 12,
      minimum=6, maximum=72),

    P("Font.Color", "Font",
      "color", "#202020"),

    P("Font.Bold", "Font",
      "boolean", False),

    P("Font.Italic", "Font",
      "boolean", False),

    P("Font.Underline", "Font",
      "boolean", False),

    P("Font.StrikeOut", "Font",
      "boolean", False),

    P("Enabled", "Behavior",
      "boolean", True, scope="RUNTIME"),

    P("Visible", "Behavior",
      "boolean", True, scope="RUNTIME"),

    P("Resizable", "Behavior",
      "boolean", True),

    P("AutoScroll", "Behavior",
      "boolean", True, scope="RUNTIME"),

    P("KeyPreview", "Behavior",
      "boolean", False, scope="RUNTIME"),

    P("WindowState", "Behavior",
      "enum", "Normal",
      ("Normal", "Minimized", "Maximized"),
      scope="RUNTIME"),

    P("FormStyle", "Behavior",
      "enum", "Normal",
      ("Normal", "StayOnTop", "Modal",
       "MDIForm", "MDIChild"),
      scope="RUNTIME"),

    P("BorderIcons.SystemMenu", "BorderIcons",
      "boolean", True, scope="RUNTIME"),

    P("BorderIcons.Minimize", "BorderIcons",
      "boolean", True, scope="RUNTIME"),

    P("BorderIcons.Maximize", "BorderIcons",
      "boolean", True, scope="RUNTIME"),

    P("BorderIcons.Close", "BorderIcons",
      "boolean", True, scope="RUNTIME"),

    P("ShowGrid", "Designer",
      "boolean", True),

    P("SnapToGrid", "Designer",
      "boolean", False, scope="PENDING"),

    P("GridSize", "Designer",
      "integer", 8,
      minimum=4, maximum=64),

    P("Locked", "Designer",
      "boolean", False, scope="PENDING"),
)


EVENTS = (
    "OnCreate",
    "OnDestroy",
    "OnShow",
    "OnHide",
    "OnClose",
    "OnCloseQuery",
    "OnActivate",
    "OnDeactivate",
    "OnResize",
    "OnPaint",
    "OnClick",
    "OnDblClick",
    "OnMouseDown",
    "OnMouseMove",
    "OnMouseUp",
    "OnKeyDown",
    "OnKeyPress",
    "OnKeyUp",
)

REGISTRY = {p.name: p for p in PROPERTIES}


def defaults():

    return {
        p.name: copy.deepcopy(p.default)
        for p in PROPERTIES
        if p.name not in ("Width", "Height")
    }


def event_defaults():

    return {name: "" for name in EVENTS}


def validate_value(name, value):

    p = REGISTRY[name]

    if p.kind == "boolean":

        if type(value) is not bool:
            raise ValueError(name + ": boolean expected")

    elif p.kind == "integer":

        if (
            type(value) is not int
            or not p.minimum <= value <= p.maximum
        ):
            raise ValueError(name + ": invalid integer")

    elif p.kind == "enum":

        if value not in p.choices:
            raise ValueError(name + ": invalid option")

    else:

        if not isinstance(value, str):
            raise ValueError(name + ": string expected")

        if p.kind == "identifier":

            if not re.fullmatch(
                r"[A-Za-z_][A-Za-z0-9_]*", value
            ):
                raise ValueError("Invalid identifier")

        if p.kind == "color":

            if not re.fullmatch(
                r"#[0-9A-Fa-f]{6}", value
            ):
                raise ValueError("Invalid color")

    return value


def validate_properties(values):

    if not isinstance(values, dict):
        raise ValueError("Invalid form properties")

    result = defaults()

    for name, value in values.items():

        if name not in result:
            raise ValueError(
                "Unknown form property: " + name
            )

        result[name] = validate_value(name, value)

    if result["MinWidth"] > result["MaxWidth"]:
        raise ValueError("Invalid width limits")

    if result["MinHeight"] > result["MaxHeight"]:
        raise ValueError("Invalid height limits")

    return result


def validate_events(values):

    if not isinstance(values, dict):
        raise ValueError("Invalid form events")

    result = event_defaults()

    for name, value in values.items():

        if name not in result:
            raise ValueError("Unknown event: " + name)

        if not isinstance(value, str):
            raise ValueError("Invalid event binding")

        if value and not re.fullmatch(
            r"[A-Za-z][A-Za-z0-9.]*", value
        ):
            raise ValueError("Invalid OCCAM procedure name")

        result[name] = value

    return result
