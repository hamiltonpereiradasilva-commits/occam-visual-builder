from rad.components.additional import ADDITIONAL_SIZES
from rad.components.factory import ComponentFactory
import sys
from pathlib import Path

from PySide6.QtCore import (
    Qt, QRect, QPoint, QSize, Signal
)
from PySide6.QtGui import (
    QColor, QPainter, QPen, QIcon,
    QAction, QFont
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget,
    QFrame, QLabel, QPushButton, QToolButton,
    QToolBar, QTabWidget, QVBoxLayout,
    QHBoxLayout, QDockWidget, QTreeWidget,
    QTreeWidgetItem, QTableWidget,
    QTableWidgetItem, QHeaderView,
    QComboBox, QLineEdit, QTextEdit,
    QPlainTextEdit, QListWidget,
    QCheckBox, QRadioButton, QGroupBox,
    QProgressBar, QScrollArea, QSplitter,
    QButtonGroup, QAbstractItemView
)

RAD = Path(__file__).resolve().parents[1]
ICONS = RAD / "resources/icons"

def icon(name):
    filename = name + ".svg"
    path = ICONS / filename
    if not path.is_file():
        path = ICONS / "ovcl" / filename
    return QIcon(str(path)) if path.is_file() else QIcon()

STANDARD = [
    "Select", "Form", "Button", "Label",
    "Edit", "Memo", "ListBox", "ComboBox",
    "CheckBox", "RadioButton", "Panel",
    "GroupBox", "Image", "ProgressBar", "Timer"
]

DEFAULTS = {
    "Button": (120, 32),
    "Label": (150, 24),
    "Edit": (180, 30),
    "Memo": (180, 90),
    "ListBox": (180, 100),
    "ComboBox": (150, 30),
    "CheckBox": (150, 28),
    "RadioButton": (150, 28),
    "Panel": (180, 100),
    "GroupBox": (180, 100),
    "Image": (120, 90),
    "ProgressBar": (180, 24),
    "TrackBar": (180, 36),
}

from rad.components.transputer_visual import (
    TRANSPUTER_SIZES,
)

DEFAULTS.update(TRANSPUTER_SIZES)

DEFAULTS.update(ADDITIONAL_SIZES)

from rad.components.nonvisual import NONVISUAL_SIZES

DEFAULTS.update(NONVISUAL_SIZES)

DEFAULTS.update({'Timer': (112, 66), 'FileStream': (112, 66), 'Directory': (112, 66), 'MemoryStream': (112, 66), 'Storage': (112, 66)})
DEFAULTS.update({"Console": (260, 150)})


class DesignItem(QWidget):
    selected = Signal(object)
    changed = Signal(object)


    @property
    def name(self):
        return self._design_name

    @name.setter
    def name(self, value):
        self._design_name = value

        control = getattr(self, "control", None)

        if (
            control is not None
            and getattr(control, "NONVISUAL", False)
        ):
            control.set_instance_name(value)

    def __init__(self, designer, kind, name, x, y):
        super().__init__(designer)
        self.designer = designer
        self.kind = kind
        self.name = name
        self.caption = name
        self.active = False
        self.drag_origin = None
        self.original_geometry = None
        self.resizing = False
        self.setMouseTracking(True)

        self.control = ComponentFactory.create(kind, self)
        self.control.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        self.control.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        if kind == "Button":
            self.control.setObjectName("primary")
        elif kind == "Panel":
            self.control.setStyleSheet(
                "background:#dce5f0;"
                "border:1px solid #9bafc8;"
                "border-radius:5px;"
            )
        elif kind == "Image":
            self.control.setAlignment(
                Qt.AlignmentFlag.AlignCenter
            )
            self.control.setPixmap(
                icon("Image").pixmap(48, 48)
            )
        elif kind == "ProgressBar":
            self.control.setValue(0)

        w, h = DEFAULTS[kind]
        self.setGeometry(x, y, w, h)
        self.apply_caption()
        self.show()

    def apply_caption(self):

        # Nonvisual controls expose instance identity,
        # not the caption API of ordinary Qt widgets.
        from rad.components.nonvisual import NonVisualControl

        if isinstance(self.control, NonVisualControl):
            self.control.set_instance_name(self.name)
            return

        if self.kind == "Console":
            self.control.setAccessibleName(self.caption)
            self.control.setPlaceholderText(self.caption)
            return
        if self.kind in NONVISUAL_SIZES:
            self.control.set_instance_name(self.name)
            return
        if self.kind in ADDITIONAL_SIZES:
            control = self.control

            if self.kind == "Chart":
                control.title = self.caption
                control.update()

            else:
                control.setAccessibleName(self.caption)

            return

        c = self.control
        if self.kind == "GroupBox":
            c.setTitle(self.caption)
        elif self.kind == "ComboBox":
            c.clear()
            c.addItem(self.caption)
        elif self.kind == "ListBox":
            c.clear()
            c.addItem(self.caption)
        elif self.kind == "Memo":
            c.setPlainText(self.caption)
        elif self.kind not in (
            "Image", "Panel", "ProgressBar", "TrackBar"
        ):
            c.setText(self.caption)
        self.update()

    def resizeEvent(self, event):
        self.control.setGeometry(
            self.rect().adjusted(5, 5, -5, -5)
        )
        super().resizeEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.active:
            return
        p = QPainter(self)
        p.setPen(QPen(QColor("#2589ed"), 1))
        p.drawRect(self.rect().adjusted(1, 1, -2, -2))
        p.setBrush(QColor("#2589ed"))

        w, h = self.width(), self.height()
        for x, y in [
            (0, 0), (w//2-2, 0), (w-5, 0),
            (0, h//2-2), (w-5, h//2-2),
            (0, h-5), (w//2-2, h-5), (w-5, h-5)
        ]:
            p.drawRect(x, y, 4, 4)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.selected.emit(self)
        self.drag_origin = event.globalPosition().toPoint()
        self.original_geometry = self.geometry()
        pos = event.position().toPoint()
        self.resizing = (
            pos.x() >= self.width()-10
            and pos.y() >= self.height()-10
        )
        self.raise_()

    def mouseMoveEvent(self, event):
        if self.drag_origin is None:
            return
        delta = (
            event.globalPosition().toPoint()
            - self.drag_origin
        )
        g = self.original_geometry

        if self.resizing:
            self.resize(
                max(40, g.width()+delta.x()),
                max(24, g.height()+delta.y())
            )
        else:
            self.move(
                max(0, g.x()+delta.x()),
                max(0, g.y()+delta.y())
            )
        self.changed.emit(self)

    def mouseReleaseEvent(self, event):
        self.drag_origin = None
        self.resizing = False
        self.changed.emit(self)


class FormCanvas(QWidget):
    selected = Signal(object)
    added = Signal(object)
    changed = Signal(object)

    def __init__(self):
        super().__init__()
        self.setFixedSize(560, 380)
        self.tool = "Select"
        self.items = []
        self.counters = {}

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#f4f7fc"))
        p.setPen(QColor("#bacadd"))

        for x in range(8, self.width(), 10):
            for y in range(8, self.height(), 10):
                p.drawPoint(x, y)

    def add_component(self, kind, x, y):
        if kind not in DEFAULTS:
            return None

        n = self.counters.get(kind, 0)+1
        self.counters[kind] = n

        item = DesignItem(
            self, kind, f"{kind}{n}", x, y
        )
        self.items.append(item)
        item.selected.connect(self.select)
        item.changed.connect(self.changed.emit)
        self.added.emit(item)
        self.select(item)
        return item

    def select(self, item):
        for obj in self.items:
            obj.active = obj is item
            obj.update()
        self.selected.emit(item)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return

        if self.tool in DEFAULTS:
            pos = event.position().toPoint()
            self.add_component(
                self.tool, pos.x(), pos.y()
            )
        else:
            self.select(None)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(
            "Visual OCCAM Builder 6.0 — RAD Designer"
        )
        self.resize(1450, 900)
        self.setMinimumSize(1000, 650)
        self.current_item = None
        self.tree_items = {}

        self.create_menu()
        self.create_toolbar()
        self.create_workspace()
        self.create_inspector()
        self.create_project_manager()
        self.create_output()
        self.create_status()

        self.canvas.selected.connect(
            self.inspect_component
        )
        self.canvas.added.connect(
            self.register_component
        )
        self.canvas.changed.connect(
            self.component_changed
        )

        self.resizeDocks(
            [self.inspector_dock, self.project_dock],
            [245, 245],
            Qt.Orientation.Horizontal
        )

        self.populate_demo()

    def create_menu(self):
        self.main_menus = {}
        for title in [
            "File", "Edit", "View", "Project",
            "Run", "Component", "Tools", "Help"
        ]:
            menu = self.menuBar().addMenu(title)
            self.main_menus[title] = menu
            if title == "File":
                action = menu.addAction("Exit")
                action.triggered.connect(self.close)
            elif title == "View":
                self.view_menu = menu
            else:
                a = menu.addAction(
                    "Integração em desenvolvimento"
                )
                a.setEnabled(False)

    def create_toolbar(self):
        toolbar = QToolBar("Main Toolbar")
        toolbar.setMovable(False)
        toolbar.setIconSize(QSize(28, 28))
        toolbar.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        )
        self.addToolBar(toolbar)

        self.main_actions = {}
        for name in [
            "New", "Open", "Save",
            "Build", "Run", "Stop", "Options"
        ]:
            action = QAction(icon(name), name, self)
            action.setEnabled(False)
            action.setToolTip(
                name + " — integração pendente"
            )
            toolbar.addAction(action)
            self.main_actions[name] = action

            if name in ("Save", "Stop"):
                toolbar.addSeparator()

        spacer = QWidget()
        from PySide6.QtWidgets import QSizePolicy
        spacer.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred
        )
        toolbar.addWidget(spacer)

        target = self.target_selector = QComboBox()
        target.addItem(
            icon("Transputer"),
            "T425-SIM (Transputer)"
        )
        target.setMinimumWidth(220)
        toolbar.addWidget(target)

    def create_workspace(self):
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)

        palette = QTabWidget()
        palette.setMaximumHeight(116)
        self.palette_group = QButtonGroup(self)
        self.palette_group.setExclusive(True)

        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(4, 2, 4, 2)
        row.setSpacing(2)

        for name in STANDARD:
            button = QToolButton()
            button.setIcon(icon(name))
            button.setIconSize(QSize(30, 30))
            button.setText(name)
            button.setToolTip(name)
            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextUnderIcon
            )
            button.setCheckable(True)
            button.setEnabled(
                name == "Select" or name in DEFAULTS
            )
            button.clicked.connect(
                lambda checked=False, n=name:
                    self.choose_tool(n)
            )
            self.palette_group.addButton(button)
            row.addWidget(button)

            if name == "Select":
                self.select_button = button
                button.setChecked(True)

        row.addStretch()

        scroll = QScrollArea()
        scroll.setWidget(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        palette.addTab(scroll, "Standard")

        for category in [
            "Additional", "Dialogs", "System",
            "Transputer", "Data Access",
            "Interprocess"
        ]:
            p = QWidget()
            l = QHBoxLayout(p)
            label = QLabel(
                category + " — biblioteca planejada"
            )
            l.addWidget(label)
            l.addStretch()
            palette.addTab(p, category)

        layout.addWidget(palette)

        self.workspace = QTabWidget()
        layout.addWidget(self.workspace, 1)

        area = QScrollArea()
        area.setWidgetResizable(True)
        host = QWidget()
        host.setStyleSheet(
            "background:#d7e2ef;"
        )

        host_layout = QVBoxLayout(host)
        host_layout.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )

        form = QFrame()
        form.setFixedSize(562, 415)
        form.setStyleSheet(
            "QFrame#formShell {"
            "background:#f4f7fc;"
            "border:1px solid #9aafc8;"
            "border-radius:12px;}"
        )
        form.setObjectName("formShell")

        form_layout = QVBoxLayout(form)
        form_layout.setContentsMargins(1, 1, 1, 1)
        form_layout.setSpacing(0)

        title = QLabel(
            "🔴 🟡 🟢     Form1 — Aplicação OCCAM"
        )
        title.setFixedHeight(33)
        title.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )
        title.setStyleSheet(
            "background:qlineargradient("
            "x1:0,y1:0,x2:0,y2:1,"
            "stop:0 #ffffff,stop:1 #ccd9ea);"
            "border-top-left-radius:11px;"
            "border-top-right-radius:11px;"
            "font-weight:bold;"
        )
        form_layout.addWidget(title)

        self.canvas = FormCanvas()
        form_layout.addWidget(self.canvas)

        host_layout.addWidget(form)
        area.setWidget(host)

        self.workspace.addTab(
            area, icon("Form"), "Form1"
        )

        self.editor = QPlainTextEdit()
        self.editor.setFont(
            QFont("Menlo", 12)
        )
        self.editor.setPlainText(
            "-- Editor OCCAM\n"
            "-- Integração com projeto pendente\n"
        )
        self.workspace.addTab(
            self.editor, icon("New"), "main.occ"
        )

        self.setCentralWidget(central)

        switch = QAction("Form / Code", self)
        switch.setShortcut("F12")
        switch.triggered.connect(
            lambda: self.workspace.setCurrentIndex(
                1-self.workspace.currentIndex()
            )
        )
        self.addAction(switch)
        self.view_menu.addAction(switch)

    def create_inspector(self):
        self.inspector_dock = QDockWidget(
            "Object Inspector", self
        )
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(5, 5, 5, 5)

        self.object_name = QLabel("Form1")
        self.object_name.setStyleSheet(
            "background:white;"
            "border:1px solid #b5c5d9;"
            "border-radius:6px;"
            "padding:8px;font-weight:bold;"
        )
        layout.addWidget(self.object_name)

        tabs = QTabWidget()

        self.properties = QTableWidget(0, 2)
        self.properties.setHorizontalHeaderLabels(
            ["Property", "Value"]
        )
        self.properties.verticalHeader().hide()
        self.properties.setAlternatingRowColors(True)
        self.properties.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.properties.cellChanged.connect(
            self.property_edited
        )
        tabs.addTab(self.properties, "Properties")

        self.events = QTableWidget(0, 2)
        self.events.setHorizontalHeaderLabels(
            ["Event", "Handler"]
        )
        self.events.verticalHeader().hide()
        self.events.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.events.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        tabs.addTab(self.events, "Events")

        layout.addWidget(tabs, 1)

        self.description = QLabel(
            "Selecione um componente para editar "
            "suas propriedades."
        )
        self.description.setWordWrap(True)
        self.description.setMinimumHeight(70)
        layout.addWidget(self.description)

        self.inspector_dock.setWidget(panel)
        self.addDockWidget(
            Qt.DockWidgetArea.LeftDockWidgetArea,
            self.inspector_dock
        )
        self.view_menu.addAction(
            self.inspector_dock.toggleViewAction()
        )

    def create_project_manager(self):
        self.project_dock = QDockWidget(
            "Project Manager", self
        )
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAlternatingRowColors(True)

        root = QTreeWidgetItem(
            self.tree, ["RAD Preview"]
        )
        self.project_node = root
        root.setIcon(0, icon("Open"))

        self.form_node = QTreeWidgetItem(
            root, ["Form1"]
        )
        self.form_node.setIcon(0, icon("Form"))

        self.source_node = QTreeWidgetItem(root, ["main.occ"])
        self.source_node.setIcon(0, icon("New"))

        self.tree.expandAll()
        self.tree.itemClicked.connect(
            self.tree_selected
        )

        self.project_dock.setWidget(self.tree)
        self.addDockWidget(
            Qt.DockWidgetArea.RightDockWidgetArea,
            self.project_dock
        )
        self.view_menu.addAction(
            self.project_dock.toggleViewAction()
        )

    def create_output(self):
        self.output_dock = QDockWidget(
            "Build / Output", self
        )
        tabs = QTabWidget()

        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setFont(QFont("Menlo", 11))
        self.console.setPlainText(
            "[RAD] Workspace initialized.\n"
            "[RAD] Design-time mode.\n"
            "[RAD] INMOS Controller not connected yet.\n"
            "[RAD] No compilation or execution simulated."
        )
        tabs.addTab(self.console, "Messages")

        diagnostics = QPlainTextEdit()
        diagnostics.setReadOnly(True)
        tabs.addTab(diagnostics, "Diagnostics")

        self.output_dock.setWidget(tabs)
        self.addDockWidget(
            Qt.DockWidgetArea.BottomDockWidgetArea,
            self.output_dock
        )
        self.resizeDocks(
            [self.output_dock], [140],
            Qt.Orientation.Vertical
        )

    def create_status(self):
        self.statusBar().showMessage(
            "Design Time — Ready"
        )

        progress = QProgressBar()
        progress.setFixedWidth(220)
        progress.setValue(0)
        self.statusBar().addPermanentWidget(progress)
        self.statusBar().addPermanentWidget(
            QLabel("T425-SIM")
        )

    def choose_tool(self, name):
        self.canvas.tool = name
        self.statusBar().showMessage(
            "Componente selecionado: " + name
        )

    def register_component(self, item):
        node = QTreeWidgetItem(
            self.form_node, [item.name]
        )
        node.setIcon(0, icon(item.kind))
        self.tree_items[item] = node
        self.tree.expandAll()

    def tree_selected(self, node, column):
        for item, tree_node in self.tree_items.items():
            if node is tree_node:
                self.canvas.select(item)
                break

    def inspect_component(self, item):
        self.current_item = item

        self.properties.blockSignals(True)
        self.properties.setRowCount(0)
        self.events.setRowCount(0)

        if item is None:
            self.object_name.setText("Form1")
            self.properties.blockSignals(False)
            return

        self.object_name.setText(
            f"{item.name} : T{item.kind}"
        )

        fields = [
            ("Name", item.name),
            ("Caption", item.caption),
            ("Left", str(item.x())),
            ("Top", str(item.y())),
            ("Width", str(item.width())),
            ("Height", str(item.height())),
        ]

        for name, value in fields:
            row = self.properties.rowCount()
            self.properties.insertRow(row)

            key = QTableWidgetItem(name)
            key.setFlags(
                key.flags()
                & ~Qt.ItemFlag.ItemIsEditable
            )

            self.properties.setItem(row, 0, key)
            self.properties.setItem(
                row, 1, QTableWidgetItem(value)
            )

        self.properties.blockSignals(False)

        event_names = {
            "Button": ["OnClick"],
            "Edit": ["OnChange"],
            "Memo": ["OnChange"],
            "ListBox": ["OnSelect"],
            "ComboBox": ["OnChange"],
            "CheckBox": ["OnClick"],
            "RadioButton": ["OnClick"],
        }

        for event in event_names.get(item.kind, []):
            row = self.events.rowCount()
            self.events.insertRow(row)
            self.events.setItem(
                row, 0, QTableWidgetItem(event)
            )
            self.events.setItem(
                row, 1,
                QTableWidgetItem("Not bound")
            )

        self.description.setText(
            "Propriedades de " + item.name
            + ". Arraste para mover. "
            "Use o canto inferior direito "
            "para redimensionar."
        )

        if item in self.tree_items:
            self.tree.setCurrentItem(
                self.tree_items[item]
            )

    def component_changed(self, item):
        if item is self.current_item:
            self.inspect_component(item)

    def property_edited(self, row, column):
        item = self.current_item
        if item is None or column != 1:
            return

        key = self.properties.item(row, 0).text()
        value = self.properties.item(row, 1).text()

        try:
            if key == "Name":
                if not value.isidentifier():
                    raise ValueError("Nome inválido")
                if any(
                    obj is not item and obj.name == value
                    for obj in self.canvas.items
                ):
                    raise ValueError("Nome duplicado")

                item.name = value
                self.tree_items[item].setText(0, value)

            elif key == "Caption":
                item.caption = value
                item.apply_caption()

            elif key == "Left":
                item.move(max(0, int(value)), item.y())

            elif key == "Top":
                item.move(item.x(), max(0, int(value)))

            elif key == "Width":
                item.resize(
                    max(40, int(value)), item.height()
                )

            elif key == "Height":
                item.resize(
                    item.width(), max(24, int(value))
                )

        except ValueError as exc:
            self.statusBar().showMessage(str(exc))

        self.inspect_component(item)

    def populate_demo(self):
        examples = [
            ("Label", 30, 20, "Dados de entrada", 200, 30),
            ("Edit", 30, 55, "Processo 1", 330, 34),
            ("CheckBox", 30, 95, "Execução paralela", 220, 32),
            ("ListBox", 30, 140, "Resultados", 330, 100),
            ("ProgressBar", 30, 250, "", 330, 28),
            ("Button", 30, 300, "Executar", 150, 40),
            ("Button", 205, 300, "Fechar", 150, 40),
        ]

        for kind, x, y, caption, w, h in examples:
            item = self.canvas.add_component(
                kind, x, y
            )
            item.caption = caption
            item.resize(w, h)
            item.apply_caption()

        self.canvas.select(
            self.canvas.items[-2]
        )


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Visual OCCAM Builder")
    app.setStyleSheet(
        (RAD / "resources/themes/aqua.qss").read_text()
    )

    window = MainWindow()
    window.show()

    if "--self-test" in sys.argv:
        app.processEvents()

        assert window.isVisible()
        assert len(window.canvas.items) == 7
        print("WORKSPACE_VISIBILITY=PASS")

        item = window.canvas.add_component(
            "Button", 380, 50
        )
        assert item is not None
        assert window.current_item is item
        assert item in window.tree_items
        print("COMPONENT_INSERTION=PASS")

        window.properties.item(1, 1).setText(
            "Teste RAD"
        )
        assert item.caption == "Teste RAD"
        assert item.control.text() == "Teste RAD"
        print("CAPTION_EDIT=PASS")

        window.properties.item(2, 1).setText("390")
        assert item.x() == 390
        print("POSITION_EDIT=PASS")

        window.properties.item(4, 1).setText("140")
        assert item.width() == 140
        print("SIZE_EDIT=PASS")

        assert window.properties.rowCount() == 6
        print("OBJECT_INSPECTOR=PASS")

        assert window.workspace.count() == 2
        print("FORM_CODE_TABS=PASS")

        for name in STANDARD:
            assert not icon(name).isNull(), name
        print("SVG_ICON_LOADING=PASS")

        window.close()
        print("RAD_SMOKE_TEST=PASS")
        return 0

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
