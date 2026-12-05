"""Transputer design-time representations.

The LinkMonitor can display final counters supplied by the execution controller.
"""

from pathlib import Path

from PySide6.QtCore import Qt, QSize, Signal

from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QVBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QAbstractItemView,
)

from rad.components.nonvisual import NonVisualControl
from rad.components.topology import TOPOLOGY_SCHEMA


TRANSPUTER_NONVISUAL_KINDS = (
    "Memory",
    "Process",
    "TransputerTimer",
    "Channel",
    "LinkUSB",
    *TOPOLOGY_SCHEMA,
)


class LinkUSBControl(NonVisualControl):
    link_event = Signal(dict)


def make_constructor(kind):

    if kind not in TRANSPUTER_NONVISUAL_KINDS:
        raise ValueError(kind)

    def constructor(parent):

        icon = (
            Path(__file__).resolve().parents[1]
            / "resources"
            / "icons"
            / "ovcl"
            / (kind + ".svg")
        )

        control_class = LinkUSBControl if kind == "LinkUSB" else NonVisualControl
        return control_class(
            parent,
            kind=kind,
            icon_path=icon,
            instance_name=getattr(
                parent, "name", kind
            ),
        )

    return constructor


class TelemetryPanel(QWidget):

    DESIGN_ONLY = True
    NONVISUAL = False
    RUNTIME_BOUND = False

    def __init__(
        self,
        parent=None,
        *,
        title,
        fields,
    ):

        super().__init__(parent)

        self._fields = tuple(fields)

        self.setFocusPolicy(
            Qt.FocusPolicy.NoFocus
        )

        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            True,
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(3)

        self.title_label = QLabel(title, self)

        self.title_label.setStyleSheet(
            "font-weight: bold;"
        )

        self.status_label = QLabel(
            "UNBOUND", self
        )

        self.status_label.setStyleSheet(
            "color: #64748b;"
        )

        self.table = QTableWidget(
            len(self._fields), 2, self
        )

        self.table.setHorizontalHeaderLabels(
            ["Field", "Value"]
        )

        self.table.verticalHeader().hide()

        self.table.verticalHeader().setDefaultSectionSize(
            19
        )

        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )

        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )

        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection
        )

        self.table.setFocusPolicy(
            Qt.FocusPolicy.NoFocus
        )

        self.table.setAlternatingRowColors(True)

        for row, field in enumerate(self._fields):

            key = QTableWidgetItem(field)
            value = QTableWidgetItem("—")

            key.setFlags(
                Qt.ItemFlag.ItemIsEnabled
            )

            value.setFlags(
                Qt.ItemFlag.ItemIsEnabled
            )

            self.table.setItem(row, 0, key)
            self.table.setItem(row, 1, value)

        layout.addWidget(self.title_label)
        layout.addWidget(self.status_label)
        layout.addWidget(self.table, 1)

        self.setAccessibleName(title)

    @property
    def backend_status(self):
        return "UNBOUND"

    def setText(self, caption):

        self.title_label.setText(str(caption))
        self.setAccessibleName(str(caption))

    def text(self):
        return self.title_label.text()

    def telemetry(self):

        return {
            field: None
            for field in self._fields
        }

    def sizeHint(self):
        return QSize(220, 200)

    def minimumSizeHint(self):
        return QSize(100, 75)


class LinkMonitorControl(TelemetryPanel):

    def __init__(self, parent=None):

        super().__init__(
            parent,
            title="LinkMonitor",
            fields=(
                "TXCount",
                "RXCount",
                "ACKCount",
            ),
        )
        self.set_run_statistics(None)

    def set_run_statistics(self, statistics, scope="Totais da execução"):
        statistics = statistics or {}
        values = {
            field: value if type(value) is int and value >= 0 else None
            for field, value in (("TXCount", statistics.get("tx")),
                                 ("RXCount", statistics.get("rx")),
                                 ("ACKCount", statistics.get("ack")))
        }
        self._status = "UNBOUND"
        if any(value is not None for value in values.values()):
            self._status = scope
        self._telemetry = values
        self.status_label.setText(self._status)
        for row, value in enumerate(values.values()):
            self.table.item(row, 1).setText("—" if value is None else str(value))

    @property
    def backend_status(self):
        return self._status

    def telemetry(self):
        return dict(self._telemetry)

    def sizeHint(self):
        return QSize(220, 155)


class CoreDebuggerControl(TelemetryPanel):

    def __init__(self, parent=None):

        super().__init__(
            parent,
            title="CoreDebugger",
            fields=(
                "IPtr",
                "Wdesc",
                "Areg",
                "Breg",
                "Creg",
                "MPC",
                "MIR",
            ),
        )
        self.set_registers(None, None)

    def set_registers(self, node, registers, *, debugging=False):
        self._telemetry = {key: (registers or {}).get(key) for key in self._fields}
        state = "Depuração" if debugging else "Estado final"
        self.status_label.setText(f"{state} · {node}" if registers else "UNBOUND")
        for row, value in enumerate(self._telemetry.values()):
            item = self.table.item(row, 1)
            item.setText(value if value is not None else "—")
            item.setToolTip(value or "")

    @property
    def backend_status(self):
        return self.status_label.text()

    def telemetry(self):
        return dict(self._telemetry)

    def sizeHint(self):
        return QSize(240, 235)


TRANSPUTER_CONSTRUCTORS = {
    kind: make_constructor(kind)
    for kind in TRANSPUTER_NONVISUAL_KINDS
}

TRANSPUTER_CONSTRUCTORS.update({
    "LinkMonitor": LinkMonitorControl,
    "CoreDebugger": CoreDebuggerControl,
})


TRANSPUTER_SIZES = {
    kind: (
        NonVisualControl.DEFAULT_WIDTH,
        NonVisualControl.DEFAULT_HEIGHT,
    )
    for kind in TRANSPUTER_NONVISUAL_KINDS
}

TRANSPUTER_SIZES.update({
    "LinkMonitor": (220, 155),
    "CoreDebugger": (240, 235),
})
