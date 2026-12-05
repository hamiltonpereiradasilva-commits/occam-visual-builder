import argparse
from pathlib import Path
import sys

from project.files import atomic_bytes
from project.model import ROOT
from rad.components.factory import ComponentFactory
from rad.components.topology import generate_host_pgm, topology_summary, virtual_topology_manifest

from PySide6.QtCore import QPoint, Qt, QSize
from PySide6.QtGui import QIcon, QAction
from PySide6.QtWidgets import (
    QApplication, QWidget, QHBoxLayout,
    QVBoxLayout, QScrollArea, QToolButton,
    QDialog, QLabel, QTableWidget,
    QTableWidgetItem, QDialogButtonBox, QFileDialog, QMessageBox,
)

from rad.ui import main_window as base
from rad.ui.compact_window import CompactWindow
from rad.ui.advanced_window import self_test
from rad.ui.occam_execution import OccamExecution

from rad.components.registry import (
    CATEGORIES, REGISTRY
)



from rad.designer.advanced import AdvancedCanvas
from rad.designer.form_model import install_form_model
from rad.inspector.form_inspector import install_form_inspector

install_form_model(AdvancedCanvas)
install_form_inspector(CompactWindow)

class OVCLWindow(CompactWindow):

    def __init__(self):
        app = QApplication.instance()
        if sys.platform == "darwin" and app.platformName() == "offscreen":
            font = app.font()
            if font.family() == "Sans Serif":
                font.setFamily("Helvetica Neue")
                app.setFont(font)
        super().__init__()

        self.catalog_buttons = {}
        self.catalog_mode = False

        self.setWindowTitle(
            "Visual OCCAM Builder 6.0 — OVCL RAD"
        )

        self.install_catalog()
        self.occam_execution = OccamExecution(self)

    def closeEvent(self, event):
        if self.occam_execution.can_close():
            super().closeEvent(event)
        else:
            event.ignore()

    def install_catalog(self):

        palette = self.component_palette

        self.original_pages = [
            (palette.tabText(i), palette.widget(i))
            for i in range(palette.count())
        ]

        self.original_buttons = {}

        for _, page in self.original_pages:

            for button in page.findChildren(QToolButton):

                name = button.text().replace("&", "").strip()

                if name:
                    self.original_buttons[name] = button

        # Preserve every original page and button.
        # Extended categories use independent pages.
        self.extended_pages = []

        for category, names in CATEGORIES.items():

            scroll = QScrollArea()

            scroll.setWidgetResizable(True)
            scroll.setFrameShape(
                QScrollArea.Shape.NoFrame
            )

            scroll.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )

            scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )

            panel = QWidget()
            layout = QHBoxLayout(panel)

            layout.setContentsMargins(2, 0, 2, 0)
            layout.setSpacing(2)

            for name in names:

                button = QToolButton(panel)

                original = self.original_buttons.get(name)

                if original is not None:
                    button.setIcon(original.icon())
                else:
                    button.setIcon(
                        QIcon(str(
                            base.RAD
                            / "resources/icons/ovcl"
                            / f"{name}.svg"
                        ))
                    )

                button.setText(name)
                button.setIconSize(QSize(18, 18))

                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonTextBesideIcon
                )

                button.setToolTip(
                    REGISTRY[name].description
                    + (
                        "\nExisting designer component"
                        if ComponentFactory.is_bound(name) or name == "Form"
                        else "\nRevisar nós, links e configuração da rede"
                        if name == "NetworkDesigner"
                        else "\nCatalog specification — backend pending"
                    )
                )

                button.clicked.connect(
                    lambda checked=False, n=name:
                    self.activate_component(n)
                )

                layout.addWidget(button)

                self.catalog_buttons[name] = button

            layout.addStretch(1)
            scroll.setWidget(panel)

            self.extended_pages.append(
                (category, scroll)
            )

        menu = self.menuBar().addMenu("OVCL")

        self.catalog_action = QAction(
            "Extended Component Library", self
        )

        self.catalog_action.setCheckable(True)

        self.catalog_action.toggled.connect(
            self.switch_catalog
        )

        menu.addAction(self.catalog_action)
        menu.addAction("Verificar topologia Transputer", self.show_topology)
        menu.addAction("Exportar ligações da VM T425…", self.export_virtual_topology)

        self.topology_action = menu.addAction(
            "Aplicar PGM da topologia ao projeto", self.apply_topology_configuration
        )
        self.topology_action.setEnabled(False)
        self.generate_pgm_action = menu.addAction(
            "Gerar PGM da topologia", self.generate_topology_configuration
        )
        self.generate_pgm_action.setEnabled(False)

        self.catalog_action.setChecked(True)

    def switch_catalog(self, extended):

        palette = self.component_palette

        while palette.count():
            palette.removeTab(0)

        pages = (
            self.extended_pages
            if extended
            else self.original_pages
        )

        for name, page in pages:
            palette.addTab(page, name)

        self.fit_component_palette()
        self.catalog_mode = extended

        self.statusBar().showMessage(
            "OVCL Extended Library"
            if extended
            else "Original Component Palette"
        )

    def activate_component(self, name):
        if name == "Form":
            self.canvas.tool = "Select"
            self.canvas.select(None)
            return

        if name == "NetworkDesigner":
            self.canvas.tool = "Select"
            self.show_topology()
            return

        if ComponentFactory.is_bound(name):
            self.workspace.setCurrentIndex(0)
            self.choose_tool(name)
            return

        self.canvas.tool = "Select"
        self.statusBar().showMessage(
            f"{name}: factory de projeto ainda nao vinculada",
            5000
        )


    @staticmethod
    def host_pgm(components, project):
        template = (ROOT / "examples/hello/hello.pgm").read_text(encoding="utf-8")
        return generate_host_pgm(components, template, project.module, project.entry_procedure)

    def generate_topology_configuration(self):
        session = self.occam_execution
        if session.controller is None or session.busy:
            return
        project = session.controller.project
        components = [self.canvas.item_data(item) for item in self.canvas.items]
        try:
            content = self.host_pgm(components, project)
            network = next(item for item in components if item["kind"] == "TransputerNetwork")
            name = network["properties"]["ConfigurationFile"].strip()
            if not name:
                raise ValueError("Informe o novo caminho .pgm em ConfigurationFile.")
            configuration = project.write_generated_configuration(name, content)
            session.select_configuration(configuration)
        except (OSError, ValueError, RuntimeError) as error:
            session.report_error(error)

    def apply_topology_configuration(self):
        components = [self.canvas.item_data(item) for item in self.canvas.items]
        try:
            _, problems = topology_summary(components)
            if problems:
                raise ValueError("\n".join(problems))
            networks = [item for item in components if item["kind"] == "TransputerNetwork"]
            if len(networks) != 1:
                raise ValueError("O formulário precisa conter uma TransputerNetwork.")
            configuration = networks[0]["properties"]["ConfigurationFile"].strip()
            if not configuration:
                raise ValueError("Preencha ConfigurationFile com o caminho do PGM no projeto.")
            self.occam_execution.select_configuration(configuration)
        except (OSError, ValueError, RuntimeError) as error:
            self.occam_execution.report_error(error)

    def show_topology(self):
        components = [self.canvas.item_data(item) for item in self.canvas.items]
        lines, problems = topology_summary(components)
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Topologia Transputer")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText("\n".join(lines) or "Nenhum nó ou link neste formulário.")
        if problems:
            dialog.setIcon(QMessageBox.Icon.Warning)
            dialog.setInformativeText("\n".join(problems))
        elif lines:
            dialog.setInformativeText("Referências e portas sem conflitos.")
        dialog.exec()

    def export_virtual_topology(self):
        try:
            manifest = virtual_topology_manifest(self.canvas.snapshot()["components"])
        except ValueError as error:
            QMessageBox.warning(self, "Topologia virtual", str(error))
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar ligações da VM T425", str(Path.home() / "Downloads" / "rede.t425vm"),
            "Topologia T425 (*.t425vm)",
        )
        if path:
            try:
                atomic_bytes(Path(path), manifest.encode("ascii"))
            except OSError as error:
                QMessageBox.warning(self, "Topologia virtual", str(error))
                return
            self.statusBar().showMessage(f"Topologia virtual exportada: {path}")

    def show_component_spec(self, name):

        spec = REGISTRY[name]

        dialog = QDialog(self)
        dialog.setWindowTitle(f"OVCL — {name}")
        dialog.resize(500, 430)

        layout = QVBoxLayout(dialog)

        title = QLabel(
            f"{name} — {spec.category}"
        )

        layout.addWidget(title)

        info = QLabel(
            spec.description
            + "\nType: " + spec.kind
            + "\nBackend: not integrated"
        )

        layout.addWidget(info)

        table = QTableWidget(
            len(spec.properties), 3
        )

        table.setHorizontalHeaderLabels(
            ["Property", "Type", "Default"]
        )

        for row, prop in enumerate(spec.properties):

            for column, value in enumerate(prop):

                cell = QTableWidgetItem(
                    "N/A" if value is None else str(value)
                )

                cell.setFlags(
                    cell.flags()
                    & ~Qt.ItemFlag.ItemIsEditable
                )

                table.setItem(row, column, cell)

        table.horizontalHeader().setStretchLastSection(
            True
        )

        layout.addWidget(table)

        events = QLabel(
            "Events: "
            + (", ".join(spec.events) or "Not specified")
        )

        events.setWordWrap(True)
        layout.addWidget(events)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close
        )

        buttons.rejected.connect(dialog.reject)

        layout.addWidget(buttons)

        dialog.exec()


from rad.inspector.typography import install_typography

install_typography(OVCLWindow)



def assert_palette_icons_fit(palette):
    selected = palette.currentIndex()
    for index in range(palette.count()):
        palette.setCurrentIndex(index)
        QApplication.processEvents()
        page = palette.currentWidget()
        if not isinstance(page, QScrollArea):
            continue
        viewport = page.viewport()
        for button in page.widget().findChildren(QToolButton):
            top = button.mapTo(viewport, QPoint()).y()
            assert top >= 0 and top + button.height() <= viewport.height(), (
                palette.tabText(index), button.text()
            )
    palette.setCurrentIndex(selected)


def test_ovcl(window):

    assert len(REGISTRY) == 71
    assert len(CATEGORIES) == 8

    assert len(window.catalog_buttons) == 71

    palette = window.component_palette

    assert palette.count() == 8
    assert palette.minimumHeight() == palette.maximumHeight()
    assert_palette_icons_fit(palette)

    for index, category in enumerate(CATEGORIES):

        assert palette.tabText(index) == category

    for name, button in window.catalog_buttons.items():

        assert not button.icon().isNull(), name
        assert button.iconSize() == QSize(18, 18)

    for name, spec in REGISTRY.items():

        keys = [p[0] for p in spec.properties]

        assert len(keys) == len(set(keys)), name
        assert spec.backend == "UNBOUND"

    linkusb = {
        p[0]: p[2]
        for p in REGISTRY["LinkUSB"].properties
    }

    assert linkusb["PhysicalLinks"] == 2
    assert linkusb["LogicVoltage"] == 3.3
    assert linkusb["Protocol"] == "INMOS"
    assert linkusb["Status"] == "UNBOUND"

    for name in ("T425", "T805", "T800"):

        props = {
            p[0]: p[2]
            for p in REGISTRY[name].properties
        }

        assert props["LinkCount"] == 4

    print("OVCL_REGISTRY=71/71 PASS")
    print("OVCL_CATEGORIES=8/8 PASS")
    print("OVCL_PALETTE_ICONS=71/71 PASS")
    print("OVCL_PROPERTY_SCHEMA=PASS")
    print("LINKUSB_DESIGN_CONTRACT=PASS")
    print("TRANSPUTER_NODE_SCHEMA=PASS")
    print("COMPACT_PALETTE_HEIGHT=PASS")

    window.catalog_action.setChecked(False)

    assert palette.count() == len(
        window.original_pages
    )

    assert_palette_icons_fit(palette)
    print("ORIGINAL_PALETTE_RESTORE=PASS")

    self_test(window)

    window.catalog_action.setChecked(True)

    assert palette.count() == 8

    print("EXTENDED_PALETTE_RESTORE=PASS")
    print("OVCL_SELF_TEST=PASS")


def main():

    parser = argparse.ArgumentParser(description="Visual OCCAM Builder 6.0 — OVCL RAD")
    parser.add_argument("--self-test", action="store_true")
    launch = parser.add_mutually_exclusive_group()
    launch.add_argument("--project", type=Path, metavar="FILE")
    launch.add_argument("--linkusb-dual-project", type=Path, metavar="FILE")
    options = parser.parse_args()
    app = QApplication([sys.argv[0]])

    app.setStyle("Fusion")
    app.setApplicationName("Visual OCCAM Builder")

    themes = base.RAD / "resources/themes"

    app.setStyleSheet(
        (themes / "aqua.qss").read_text()
        + "\n"
        + (themes / "compact.qss").read_text()
    )

    window = OVCLWindow()
    window.show()

    startup_file = options.project or options.linkusb_dual_project
    if startup_file is not None:
        execution = window.occam_execution
        try:
            opened = execution.open_input(startup_file)
        except (OSError, RuntimeError, ValueError, KeyError, AttributeError, TypeError) as error:
            execution.report_error(error)
        else:
            if opened and options.linkusb_dual_project is not None:
                window.target_selector.setCurrentIndex(execution.dual_target)

    if options.self_test:

        app.processEvents()

        test_ovcl(window)

        window.close()
        return 0

    return app.exec()




# R4.2-R3: initialize titlebar before user interaction.

_ovcl_original_init = OVCLWindow.__init__
_ovcl_original_new_form = OVCLWindow.new_form


def _ovcl_initialize_titlebar(window):

    canvas = window.canvas

    canvas.apply_form_properties()

    frame = canvas.parentWidget()

    if frame is not None:

        layout = frame.layout()

        if layout is not None:

            layout.invalidate()
            layout.activate()

    canvas.updateGeometry()
    canvas.update()

    window._ovcl_titlebar_initialized = True


def _ovcl_init_with_titlebar(self, *args, **kwargs):

    _ovcl_original_init(
        self, *args, **kwargs
    )

    _ovcl_initialize_titlebar(self)


def _ovcl_new_form_with_titlebar(self, *args, **kwargs):

    result = _ovcl_original_new_form(
        self, *args, **kwargs
    )

    _ovcl_initialize_titlebar(self)

    return result


OVCLWindow.__init__ = _ovcl_init_with_titlebar
OVCLWindow.new_form = _ovcl_new_form_with_titlebar

if __name__ == "__main__":
    sys.exit(main())
