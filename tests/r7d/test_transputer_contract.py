from copy import deepcopy

from PySide6.QtWidgets import QApplication

from rad.components.registry import REGISTRY
from rad.components.transputer_properties import (
    TRANSPUTER_EVENTS, TRANSPUTER_READONLY, TRANSPUTER_SCHEMA,
)
from rad.ui.ovcl_window import OVCLWindow


app = QApplication.instance() or QApplication([])
window = OVCLWindow()
canvas = window.canvas
empty_model = deepcopy(canvas.snapshot())
empty_model["components"] = []

assert len(REGISTRY) == 71
covered = tuple(TRANSPUTER_SCHEMA)
assert len(covered) == 7
assert sum(len(TRANSPUTER_SCHEMA[kind]) for kind in covered) == 20
assert sum(len(TRANSPUTER_EVENTS[kind]) for kind in covered) == 6

for kind in covered:
    spec = REGISTRY[kind]
    assert all(name in {p[0] for p in spec.properties}
               for name, _, _ in TRANSPUTER_SCHEMA[kind])
    assert all(name in spec.events for name in TRANSPUTER_EVENTS[kind])

    canvas.restore(deepcopy(empty_model))
    item = canvas.add_component(kind, 24, 32)
    for name, _, default in TRANSPUTER_SCHEMA[kind]:
        assert item.properties[name] == default
    legacy = canvas.snapshot()
    legacy["components"][0].pop("events", None)
    for name, _, _ in TRANSPUTER_SCHEMA[kind]:
        legacy["components"][0]["properties"].pop(name, None)
    canvas.restore(deepcopy(legacy))
    restored = canvas.items[0]
    assert set(restored.events) == set(TRANSPUTER_EVENTS[kind])
    for name, _, default in TRANSPUTER_SCHEMA[kind]:
        assert restored.properties[name] == default

linkusb = {name: (datatype, default)
           for name, datatype, default in REGISTRY["LinkUSB"].properties}
channel = {name: (datatype, default)
           for name, datatype, default in REGISTRY["Channel"].properties}
assert linkusb["Protocol"] == ("readonly", "INMOS")
assert channel["Protocol"] == ("string", "BYTE")

print("OVCL_REGISTRY=71/71 PASS")
print("TRANSPUTER_SCHEMAS=7/7 PASS")
print("TRANSPUTER_EDITABLE_PROPERTIES=20/20 PASS")
print("TRANSPUTER_EVENTS=6/6 PASS")
print("LEGACY_DEFAULTS_AND_EVENT_PERSISTENCE=7/7 PASS")
print("PROTOCOL_COLLISION_CONTRACT=PASS")
window.close()
app.processEvents()
