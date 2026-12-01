from copy import deepcopy

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from rad.ui.ovcl_window import OVCLWindow
from rad.components.registry import REGISTRY

app = QApplication.instance() or QApplication([])

window = OVCLWindow()
window.show()
app.processEvents()

canvas = window.canvas
table = window.properties

empty = deepcopy(canvas.snapshot())
empty["components"] = []

expected = {
    key: "—" if default is None else str(default)
    for key, datatype, default
    in REGISTRY["LinkUSB"].properties
    if datatype == "readonly"
}

assert expected == {
    "PhysicalLinks": "2",
    "LogicVoltage": "3.3",
    "Protocol": "INMOS",
    "Status": "UNBOUND",
    "BytesSent": "—",
    "BytesReceived": "—",
}


def insert(kind):

    canvas.restore(deepcopy(empty))

    canvas.undo_stack.clear()
    canvas.redo_stack.clear()

    window.activate_component(kind)

    QTest.mouseClick(
        canvas,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(40, 40),
    )

    app.processEvents()

    assert len(canvas.items) == 1

    return canvas.items[0]


def rows():

    result = {}

    for row in range(table.rowCount()):

        name = table.item(row, 0)

        if name is None:
            continue

        key = name.text()

        assert key not in result, (
            "DUPLICATE_PROPERTY", key
        )

        result[key] = row

    return result


def verify(item):

    mapping = rows()
    cells = {}

    for key, value in expected.items():

        assert key in mapping, (
            "READONLY_MISSING", key
        )

        row = mapping[key]
        cell = table.item(row, 1)

        assert cell is not None

        assert cell.text() == value, (
            key, cell.text(), value
        )

        for column in (0, 1):

            assert not (
                table.item(row, column).flags()
                & Qt.ItemFlag.ItemIsEditable
            ), (key, column)

        assert key not in item.properties

        cells[key] = cell

    return cells


print("=== READONLY DISPLAY ===")

item = insert("LinkUSB")

cells = verify(item)

print("READONLY_DISPLAY=6/6")
print("READONLY_EDIT_FLAGS=12/12")
print("READONLY_NOT_PERSISTED=6/6")

print("=== READONLY MUTATION REJECTION ===")

before = deepcopy(canvas.snapshot())
undo_before = len(canvas.undo_stack)

for key, cell in cells.items():

    cell.setText("INVALID_OVERRIDE")

    app.processEvents()

    assert cell.text() == expected[key], (
        key, cell.text()
    )

    assert canvas.snapshot() == before

    assert len(canvas.undo_stack) == undo_before

    assert table.item(rows()[key], 1) is cell

    print(key, "MUTATION_REJECTED=PASS")

print("READONLY_MUTATION_REJECTION=6/6")

print("=== EDITABLE PROPERTY COMMIT ===")

serial = table.item(rows()["USBSerial"], 1)

serial.setText("TEST-LINKUSB-01")

app.processEvents()

assert item.properties["USBSerial"] == "TEST-LINKUSB-01"

assert table.item(rows()["USBSerial"], 1) is serial

after_cells = verify(item)

for key, cell in cells.items():

    assert after_cells[key] is cell, (
        "READONLY_CELL_RECREATED", key
    )

print("EDITABLE_PROPERTY_COMMIT=PASS")
print("READONLY_CELL_IDENTITY=6/6")

snapshot = deepcopy(canvas.snapshot())

canvas.validate(snapshot)

for key in expected:

    assert key not in snapshot["components"][0]["properties"]

canvas.restore(deepcopy(snapshot))

assert canvas.snapshot() == snapshot


app.processEvents()

restored = canvas.items[0]

assert restored.kind == "LinkUSB"

assert restored.properties["USBSerial"] == "TEST-LINKUSB-01"

assert canvas.snapshot() == snapshot

print("RESTORED_MODEL=PASS")

current = window.current_item

print(
    "RESTORE_INSPECTOR_SELECTION",
    getattr(current, "kind", "FORM_OR_NONE")
)

print(
    "RESTORE_SELECTION_IDENTITY",
    current is restored
)

if current is restored:

    # If the restored component is already selected,
    # missing readonly rows constitute a real failure.
    verify(restored)

    print("RESTORE_SELECTED_INSPECTOR=PASS")

else:

    # Restore need not automatically select a child.
    # Select the reconstructed item through the GUI.

    print("RESTORE_CHILD_SELECTION_REQUIRED=YES")

    assert not set(expected) & set(rows()), (
        "STALE_READONLY_AFTER_RESTORE"
    )

    # Exercise the actual Form Designer selection path.
    # Do not invoke inspect_component directly.

    assert restored.isVisible()
    assert restored.isEnabled()

    print(
        "RESTORED_GEOMETRY",
        restored.geometry().getRect()
    )

    print(
        "RESTORED_CONTROL",
        type(restored.control).__name__
    )

    print(
        "SELECTION_BEFORE_CLICK",
        getattr(window.current_item, "kind", "FORM_OR_NONE")
    )

    QTest.mouseClick(
        restored,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        restored.rect().center(),
    )

    app.processEvents()

    print(
        "SELECTION_AFTER_CLICK",
        getattr(window.current_item, "kind", "FORM_OR_NONE")
    )

    print(
        "DESIGNER_SELECTION_IDENTITY",
        window.current_item is restored
    )


    assert window.current_item is restored, (
        "RESTORED_COMPONENT_SELECTION_FAILED"
    )

    print("RESTORED_COMPONENT_SELECTION=PASS")

    verify(restored)

assert canvas.snapshot() == snapshot

print("RESTORE_SELECTION_MODEL_UNCHANGED=PASS")
print("RESTORE_INSPECTOR_RECONCILIATION=PASS")


print("READONLY_MODEL_ROUNDTRIP=PASS")

print("=== SELECTION TRANSITIONS ===")

kinds = (
    "Memory",
    "Process",
    "TransputerTimer",
    "Channel",
    "LinkMonitor",
    "CoreDebugger",
    "Button",
    "Timer",
)

for kind in kinds:

    selected = insert(kind)

    assert window.current_item is selected

    mapping = rows()

    # Determine the contract of the newly selected
    # component independently of the previous selection.

    contract = {
        key: (datatype, default)
        for key, datatype, default
        in REGISTRY[kind].properties
    }

    overlap = set(expected) & set(mapping)

    legitimate = set(expected) & set(contract)

    print(
        kind,
        "ACTUAL_OVERLAP", sorted(overlap),
        "EXPECTED_OVERLAP", sorted(legitimate)
    )

    assert overlap == legitimate, (
        "STALE_READONLY_ROWS",
        kind,
        overlap,
        legitimate,
    )

    for key in legitimate:

        datatype, default = contract[key]

        cell = table.item(mapping[key], 1)

        assert cell is not None

        if datatype == "readonly":

            value = "—" if default is None else str(default)

            assert cell.text() == value

            assert not (
                cell.flags()
                & Qt.ItemFlag.ItemIsEditable
            )

        else:

            assert key in selected.properties

            assert cell.text() == str(
                selected.properties[key]
            )

            assert (
                cell.flags()
                & Qt.ItemFlag.ItemIsEditable
            ), ("EDITABLE_PROPERTY_LOCKED", kind, key)

        print(kind, key, "OWN_CONTRACT=PASS")

    if kind == "Channel":

        assert legitimate == {"Protocol"}

        protocol = table.item(mapping["Protocol"], 1)

        assert protocol.text() == "BYTE"

        assert selected.properties["Protocol"] == "BYTE"

        print("CHANNEL_PROTOCOL_EDITABLE=PASS")

    print(kind, "NO_STALE_READONLY_ROWS=PASS")

    item = insert("LinkUSB")

    verify(item)

    print(kind, "SELECTION_TRANSITION=PASS")

print("SELECTION_TRANSITIONS=8/8")
print("UNBOUND_COUNTER_DISPLAY=PASS")
print("READONLY_INSPECTOR_TEST=PASS")

window.hide()
app.processEvents()
