import copy

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QFont
from PySide6.QtWidgets import (
    QLabel, QWidget, QHBoxLayout, QSizePolicy
)

from rad.components.form_properties import (
    defaults,
    event_defaults,
    validate_properties,
    validate_events,
    validate_value,
)



def update_titlebar(title, properties):

    if not hasattr(title, "_ovcl_caption"):

        title.setText("")

        title.setObjectName("OVCLFormTitleBar")

        layout = QHBoxLayout(title)

        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(0)

        left = QWidget(title)
        left.setObjectName("OVCLWindowControls")
        left.setFixedWidth(54)

        left.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )

        controls = QHBoxLayout(left)

        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(5)

        indicators = []

        for name, color in (
            ("Close", "#FF6059"),
            ("Minimize", "#FFBD2E"),
            ("Maximize", "#28C840"),
        ):

            indicator = QWidget(left)

            indicator.setObjectName(
                "OVCLWindow" + name
            )

            indicator.setFixedSize(11, 11)

            indicator.setStyleSheet(
                f"background-color: {color};"
                "border: none;"
                "border-radius: 5px;"
            )

            controls.addWidget(
                indicator,
                0,
                Qt.AlignmentFlag.AlignVCenter
            )

            indicators.append(indicator)

        controls.addStretch()

        caption = QLabel(title)

        caption.setObjectName("OVCLFormCaption")

        caption.setTextFormat(
            Qt.TextFormat.PlainText
        )

        caption.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        caption.setMinimumWidth(0)

        caption.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred
        )

        caption.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )

        right = QWidget(title)
        right.setFixedWidth(54)

        right.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )

        layout.addWidget(left)
        layout.addWidget(caption, 1)
        layout.addWidget(right)

        title._ovcl_caption = caption
        title._ovcl_indicators = indicators

    p = properties

    caption = title._ovcl_caption

    caption.setText(p["Caption"])

    font = QFont(
        p["Font.Name"],
        p["Font.Size"]
    )

    font.setBold(p["Font.Bold"])
    font.setItalic(p["Font.Italic"])
    font.setUnderline(p["Font.Underline"])
    font.setStrikeOut(p["Font.StrikeOut"])

    caption.setFont(font)

    family = p["Font.Name"].replace(
        '"', ''
    ).replace(chr(92), '').replace(
        chr(10), ''
    ).replace(chr(13), '')

    caption.setStyleSheet(
        "background: transparent;"
        "border: none;"
        f"color: {p['Font.Color']};"
        f'font-family: "{family}";'
        f"font-size: {p['Font.Size']}pt;"
        f"font-weight: "
        f"{'bold' if p['Font.Bold'] else 'normal'};"
        f"font-style: "
        f"{'italic' if p['Font.Italic'] else 'normal'};"
    )

    title.setVisible(
        p["BorderStyle"] != "None"
    )

    for indicator, name in zip(
        title._ovcl_indicators,
        ("Close", "Minimize", "Maximize")
    ):

        indicator.setVisible(
            p["BorderIcons.SystemMenu"]
            and p["BorderIcons." + name]
            and (p["BorderStyle"] != "Dialog" or name == "Close")
        )

    title.updateGeometry()
    title.update()


def update_form_frame(frame, style):
    if not hasattr(frame, "_ovcl_frame_style"):
        frame._ovcl_frame_style = frame.styleSheet()
        frame._ovcl_frame_margins = frame.layout().contentsMargins()

    overrides = {
        "Sizeable": "",
        "Single": "border-radius: 0;",
        "Dialog": "border-radius: 6px; border-color: #7186a2;",
        "None": "border: none; border-radius: 0;",
    }
    stylesheet = frame._ovcl_frame_style
    if overrides[style]:
        stylesheet += "QFrame#formShell {" + overrides[style] + "}"

    if frame.styleSheet() != stylesheet:
        frame.setStyleSheet(stylesheet)

    layout = frame.layout()
    if style == "None":
        layout.setContentsMargins(0, 0, 0, 0)
    else:
        layout.setContentsMargins(frame._ovcl_frame_margins)


def install_form_model(Canvas):

    if getattr(Canvas, "_ovcl_form_model", False):
        return

    original_init = Canvas.__init__
    original_snapshot = Canvas.snapshot
    original_validate = Canvas.validate
    original_restore_contents = Canvas._restore_contents
    original_resize = Canvas.resize_form

    def init(self, *args, **kwargs):

        self.form_properties = defaults()
        self.form_events = event_defaults()

        super_result = original_init(
            self, *args, **kwargs
        )

        return super_result

    def snapshot(self):

        data = original_snapshot(self)

        data["name"] = self.form_properties["Name"]

        data["form_properties"] = copy.deepcopy(
            self.form_properties
        )

        data["form_events"] = copy.deepcopy(
            self.form_events
        )

        return data

    def validated_form_properties(data):

        raw = data.get("form_properties", {})

        if not isinstance(raw, dict):
            raise ValueError("Invalid form properties")

        raw = copy.deepcopy(raw)

        if "Name" not in raw:
            raw["Name"] = data["name"]

        values = validate_properties(raw)

        if values["Name"] != data["name"]:
            raise ValueError("Inconsistent form identity")

        return values

    def validate(self, data):

        original_validate(self, data)

        values = validated_form_properties(data)

        validate_events(
            data.get("form_events", {})
        )

        width, height = data["size"]

        if not (
            values["MinWidth"]
            <= width <= values["MaxWidth"]
            and values["MinHeight"]
            <= height <= values["MaxHeight"]
        ):
            raise ValueError(
                "Form size outside property limits"
            )

    def restore_contents(self, data):

        values = validated_form_properties(data)

        events = validate_events(
            data.get("form_events", {})
        )

        self.form_properties = values
        self.form_events = events

        original_restore_contents(self, data)

        self.apply_form_properties()

    def resize_form(
        self, width, height,
        record=True, graphical=False
    ):

        if self.layout_locked():
            return self.width(), self.height()

        if graphical and not self.graphical_resize_allowed():
            return self.width(), self.height()

        p = self.form_properties

        if type(width) is not int:
            raise ValueError("Invalid width")

        if type(height) is not int:
            raise ValueError("Invalid height")

        width = max(
            p["MinWidth"],
            min(width, p["MaxWidth"])
        )

        height = max(
            p["MinHeight"],
            min(height, p["MaxHeight"])
        )

        return original_resize(
            self, width, height, record
        )

    def apply_form_properties(self, changed_property=None):

        p = self.form_properties

        window = self.window()

        if getattr(window, "canvas", None) is self:

            name = p["Name"]

            node = getattr(window, "form_node", None)

            if node is not None:
                node.setText(0, name)

            workspace = getattr(window, "workspace", None)

            if workspace is not None and workspace.count():
                workspace.setTabText(0, name)

            label = getattr(window, "object_name", None)

            if (
                label is not None
                and getattr(window, "current_item", None) is None
            ):
                label.setText(name)

        frame = self.parentWidget()

        if frame is not None and frame.layout() is not None:

            labels = frame.findChildren(
                QLabel,
                options=Qt.FindChildOption.FindDirectChildrenOnly
            )

            title = next(
                (
                    label for label in labels
                    if label.height() <= 50
                ),
                None
            )

            if title is not None:

                update_titlebar(title, p)

                if changed_property in (None, "BorderStyle"):
                    update_form_frame(frame, p["BorderStyle"])
                    self.sync_form_frame()

        if changed_property is None or changed_property.startswith("Font."):
            for item in self.items:
                if item.properties["ParentFont"]:
                    item.apply_properties()
                    item.changed.emit(item)

        self.setToolTip(
            p["Hint"] if p["ShowHint"] else ""
        )

        self.update()

    def set_form_property(self, name, value):

        validate_value(name, value)

        if self.layout_locked() and name in (
            "Left", "Top", "Width", "Height",
            "MinWidth", "MinHeight",
            "MaxWidth", "MaxHeight"
        ):

            raise ValueError(
                "Form layout is locked"
            )

        before = self.snapshot()

        if name == "Width":

            self.resize_form(value, self.height())
            return

        if name == "Height":

            self.resize_form(self.width(), value)
            return

        candidate = copy.deepcopy(
            self.form_properties
        )

        candidate[name] = value

        candidate = validate_properties(candidate)

        test = self.snapshot()

        test["form_properties"] = candidate

        if name == "Name":
            test["name"] = value

        self.validate(test)

        self.form_properties = candidate

        self.apply_form_properties(name)

        self.commit(before)

        self.form_resized.emit(
            self.width(), self.height()
        )

    def set_form_event(self, name, procedure):

        before = self.snapshot()

        values = copy.deepcopy(self.form_events)

        values[name] = procedure

        self.form_events = validate_events(values)

        self.commit(before)

    def paint_event(self, event):

        p = self.form_properties

        painter = QPainter(self)

        painter.fillRect(
            self.rect(),
            QColor(p["Color"])
        )

        if p["ShowGrid"]:

            painter.setPen(QColor("#AAB8C7"))

            step = p["GridSize"]

            for x in range(0, self.width(), step):

                for y in range(0, self.height(), step):

                    painter.drawPoint(x, y)

        painter.end()

    Canvas.__init__ = init
    Canvas.snapshot = snapshot
    Canvas.validate = validate
    Canvas._restore_contents = restore_contents
    Canvas.resize_form = resize_form

    Canvas.apply_form_properties = apply_form_properties
    Canvas.set_form_property = set_form_property
    Canvas.set_form_event = set_form_event

    Canvas.paintEvent = paint_event

    Canvas._ovcl_form_model = True
