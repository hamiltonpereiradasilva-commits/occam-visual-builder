"""Exercise topology through the extended palette, Inspector and form storage."""
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from rad.components.topology import topology_summary
from rad.ui.ovcl_window import OVCLWindow


def main():
    app = QApplication.instance() or QApplication([])
    window = OVCLWindow()
    window.show()
    app.processEvents()
    canvas = window.canvas

    empty = canvas.snapshot()
    empty["components"] = []
    canvas.restore(empty)

    def place(kind, x, y):
        window.catalog_buttons[kind].click()
        assert canvas.tool == kind
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(x, y))
        item = canvas.items[-1]
        assert item.kind == kind
        return item

    def rows():
        return {
            window.properties.item(row, 0).text(): window.properties.item(row, 1)
            for row in range(window.properties.rowCount())
        }

    def edit(item, **values):
        canvas.select(item)
        for key, value in values.items():
            rows()[key].setText(str(value))

    def overview():
        return topology_summary(canvas.snapshot()["components"])

    first = place("T425", 25, 30)
    second = place("T805", 175, 30)
    third = place("T800", 325, 30)
    link = place("Link", 25, 125)
    network = place("TransputerNetwork", 175, 125)
    switch = place("C004Switch", 325, 125)

    assert [item.properties["NodeID"] for item in (first, second, third)] == [
        "Node0", "Node1", "Node2",
    ]
    assert rows()["PortCount"].text() == "32"
    edit(switch, DeviceID="switch1")
    edit(network, BootNode="Node0")
    assert rows()["NodeCount"].text() == "3"
    assert not rows()["NodeCount"].flags() & Qt.ItemFlag.ItemIsEditable
    assert "NodeCount" not in network.properties
    edit(link, SourceNode="Node0", SourceLink=1, DestinationNode="Node1", DestinationLink=2)
    edit(link, SourceLink=4)
    assert link.properties["SourceLink"] == 1
    edit(second, NodeID="Node0")
    assert second.properties["NodeID"] == "Node1"
    edit(first, NodeID="Host")
    assert link.properties["SourceNode"] == network.properties["BootNode"] == "Host"
    assert not overview()[1], overview()

    def close_overview():
        dialog = app.activeModalWidget()
        assert isinstance(dialog, QMessageBox)
        assert "Host:1 ↔ Node1:2" in dialog.text()
        dialog.accept()

    QTimer.singleShot(0, close_overview)
    window.catalog_buttons["NetworkDesigner"].click()
    assert canvas.tool == "Select"

    canvas.undo()
    assert canvas.items[3].properties["SourceNode"] == "Node0"
    canvas.redo()
    first, second, _, link = canvas.items[:4]
    assert link.properties["SourceNode"] == "Host"

    canvas.select(first)
    canvas.select(second, additive=True)
    canvas.select(link, additive=True)
    canvas.duplicate()
    pasted_first, pasted_second, pasted_link = canvas.items[-3:]
    assert pasted_first.properties["NodeID"] != first.properties["NodeID"]
    assert pasted_link.properties["SourceNode"] == pasted_first.properties["NodeID"]
    assert pasted_link.properties["DestinationNode"] == pasted_second.properties["NodeID"]
    assert not overview()[1], overview()

    edit(pasted_link, SourceNode="Host", SourceLink=1)
    assert any("já pertence" in problem for problem in overview()[1])
    edit(pasted_link, SourceNode="Unknown")
    assert any("nó inexistente" in problem for problem in overview()[1])

    edit(canvas.items[4], NetworkMode="PHYSICAL")
    assert any("Rede física" in line for line in overview()[0])
    saved = canvas.snapshot()
    with TemporaryDirectory() as folder:
        path = Path(folder) / "topology.ovcl.json"
        canvas.save_form(path)
        canvas.restore(empty)
        canvas.load_form(path)
    assert canvas.snapshot() == saved

    window.close()
    print("OVCL_TOPOLOGY_DESIGNER=PASS")


if __name__ == "__main__":
    main()
