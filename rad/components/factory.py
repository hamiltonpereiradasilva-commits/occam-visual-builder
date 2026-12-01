from rad.components.additional import ADDITIONAL_CONSTRUCTORS
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QPushButton, QLabel, QLineEdit, QTextEdit,
    QListWidget, QComboBox, QCheckBox,
    QRadioButton, QFrame, QGroupBox,
    QProgressBar, QSlider,
)

from rad.components.registry import REGISTRY


class ComponentFactory:

    constructors = {
        "Button": QPushButton,
        "Label": QLabel,
        "Edit": QLineEdit,
        "Memo": QTextEdit,
        "ListBox": QListWidget,
        "ComboBox": QComboBox,
        "CheckBox": QCheckBox,
        "RadioButton": QRadioButton,
        "Panel": QFrame,
        "GroupBox": QGroupBox,
        "Image": QLabel,
        "ProgressBar": QProgressBar,
        "TrackBar": QSlider,
    }
    constructors.update(ADDITIONAL_CONSTRUCTORS)

    @classmethod
    def is_bound(cls, kind):
        return kind in REGISTRY and kind in cls.constructors

    @classmethod
    def create(cls, kind, parent):
        if not cls.is_bound(kind):
            raise ValueError(f"Factory not bound: {kind}")

        control = cls.constructors[kind](parent)

        if kind == "TrackBar":
            control.setOrientation(Qt.Orientation.Horizontal)
            control.setRange(0, 100)
            control.setValue(50)
            control.setTickInterval(10)
            control.setTickPosition(
                QSlider.TickPosition.TicksBelow
            )

        return control


TRACKBAR_DEFAULTS = {
    name: default
    for name, kind, default in REGISTRY["TrackBar"].properties
    if name in (
        "Minimum", "Maximum", "Position",
        "Orientation", "Frequency",
    )
}


def validate_trackbar(properties):
    p = dict(TRACKBAR_DEFAULTS)
    p.update(properties)

    for key in (
        "Minimum", "Maximum", "Position", "Frequency"
    ):
        if type(p[key]) is not int:
            raise ValueError(f"{key}: integer required")

        if not -2147483648 <= p[key] <= 2147483647:
            raise ValueError(f"{key}: outside Qt integer range")

    if p["Minimum"] > p["Maximum"]:
        raise ValueError("Minimum > Maximum")

    if not p["Minimum"] <= p["Position"] <= p["Maximum"]:
        raise ValueError("Position outside range")

    if p["Frequency"] <= 0:
        raise ValueError("Frequency must be positive")

    if p["Orientation"] not in ("Horizontal", "Vertical"):
        raise ValueError("Invalid Orientation")

    return p


def apply_trackbar(control, properties):
    p = validate_trackbar(properties)

    control.setOrientation(
        Qt.Orientation.Horizontal
        if p["Orientation"] == "Horizontal"
        else Qt.Orientation.Vertical
    )

    control.setRange(p["Minimum"], p["Maximum"])
    control.setValue(p["Position"])
    control.setTickInterval(p["Frequency"])


from rad.components.nonvisual import NONVISUAL_CONSTRUCTORS

ComponentFactory.constructors.update(
    NONVISUAL_CONSTRUCTORS
)


from rad.components.system_visual import (
    SYSTEM_VISUAL_CONSTRUCTORS,
)

ComponentFactory.constructors.update(
    SYSTEM_VISUAL_CONSTRUCTORS
)


# Transputer design-time components.
# Topology configuration uses the same Designer lifecycle.

from rad.components.transputer_visual import (
    TRANSPUTER_CONSTRUCTORS,
)

ComponentFactory.constructors.update(
    TRANSPUTER_CONSTRUCTORS
)
