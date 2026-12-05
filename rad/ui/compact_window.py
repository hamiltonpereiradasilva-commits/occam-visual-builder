import sys

from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QToolBar,
    QToolButton,
    QTabWidget,
    QProgressBar,
    QScrollArea,
)

from rad.ui import main_window as base
from rad.ui.advanced_window import (
    AdvancedWindow,
    self_test,
)


class CompactWindow(AdvancedWindow):

    def __init__(self):
        super().__init__()

        self.setWindowTitle(
            "Visual OCCAM Builder 6.0 — RAD Designer"
        )

        self.apply_compact_layout()

        QTimer.singleShot(
            0, self.adjust_docks
        )

    def apply_compact_layout(self):

        for toolbar in self.findChildren(QToolBar):

            if toolbar.windowTitle() == "Main Toolbar":
                toolbar.setIconSize(QSize(20, 20))

            elif toolbar.windowTitle() == "Designer Tools":
                toolbar.setIconSize(QSize(18, 18))

            toolbar.setContentsMargins(0, 0, 0, 0)

            toolbar.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )

        central = self.centralWidget()
        layout = central.layout()

        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(3)

        palette = layout.itemAt(0).widget()

        assert isinstance(palette, QTabWidget)

        self.component_palette = palette

        palette.setStyleSheet("""
            QTabBar::tab {
                padding: 3px 7px;
                margin: 1px;
                font-size: 10px;
            }

            QToolButton {
                padding: 2px;
                margin: 0px;
                font-size: 10px;
            }
        """)

        for button in palette.findChildren(QToolButton):
            button.setIconSize(QSize(18, 18))

            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )

        self.fit_component_palette()

        self.workspace.setDocumentMode(True)

        for dock in (
            self.inspector_dock,
            self.project_dock
        ):
            panel = dock.widget()

            if panel.layout() is not None:
                panel.layout().setContentsMargins(
                    3, 3, 3, 3
                )

                panel.layout().setSpacing(3)

        self.description.setMinimumHeight(38)

        self.properties.verticalHeader().setDefaultSectionSize(
            20
        )

        self.events.verticalHeader().setDefaultSectionSize(
            20
        )

        self.tree.setIndentation(15)

        self.console.document().setDocumentMargin(4)

        for progress in self.statusBar().findChildren(
            QProgressBar
        ):
            progress.setFixedSize(180, 12)

        self.statusBar().setSizeGripEnabled(False)

        # The output panel remains available through View.
        self.view_menu.addAction(
            self.output_dock.toggleViewAction()
        )

        # Keep all existing form coordinates unchanged.
        self.workspace.setMinimumHeight(250)

    def fit_component_palette(self):
        palette = self.component_palette
        pages = [palette.widget(index) for index in range(palette.count())]
        for page in pages:
            page.ensurePolished()
            if isinstance(page, QScrollArea):
                page.widget().ensurePolished()

        # Keep room for horizontal scrolling without taking space from the icon row.
        pane_chrome = palette.sizeHint().height() - max(page.sizeHint().height() for page in pages)
        row_height = max(
            page.widget().minimumSizeHint().height()
            + page.horizontalScrollBar().sizeHint().height()
            + 2 * page.frameWidth()
            if isinstance(page, QScrollArea) else page.minimumSizeHint().height()
            for page in pages
        )
        palette.setFixedHeight(max(62, pane_chrome + row_height))

    def adjust_docks(self):

        self.resizeDocks(
            [
                self.inspector_dock,
                self.project_dock
            ],
            [215, 215],
            Qt.Orientation.Horizontal
        )

        self.resizeDocks(
            [self.output_dock],
            [95],
            Qt.Orientation.Vertical
        )


def main():

    app = QApplication(sys.argv)

    app.setStyle("Fusion")
    app.setApplicationName(
        "Visual OCCAM Builder"
    )

    themes = base.RAD / "resources/themes"

    original = (
        themes / "aqua.qss"
    ).read_text()

    compact = (
        themes / "compact.qss"
    ).read_text()

    app.setStyleSheet(
        original + "\n" + compact
    )

    window = CompactWindow()

    window.show()
    app.processEvents()

    if "--self-test" in sys.argv:

        assert window.isVisible()

        for toolbar in window.findChildren(QToolBar):

            print(
                "TOOLBAR_GEOMETRY",
                toolbar.windowTitle(),
                toolbar.width(),
                toolbar.height(),
                "ICON_SIZE",
                toolbar.iconSize().width()
            )

            if toolbar.windowTitle() == "Main Toolbar":
                assert toolbar.iconSize() == QSize(20, 20)

            elif toolbar.windowTitle() == "Designer Tools":
                assert toolbar.iconSize() == QSize(18, 18)

        assert window.component_palette.minimumHeight() == window.component_palette.maximumHeight()

        print("PALETTE_COMPACT=PASS")

        for button in (
            window.component_palette.findChildren(
                QToolButton
            )
        ):
            if button.isCheckable():
                assert button.iconSize() == QSize(18, 18)

        print("PALETTE_ICONS=PASS")

        print(
            "WORKSPACE_SIZE",
            window.workspace.width(),
            window.workspace.height()
        )

        print(
            "OUTPUT_PANEL_HEIGHT",
            window.output_dock.height()
        )

        print(
            "STATUS_BAR_HEIGHT",
            window.statusBar().height()
        )

        assert window.canvas.size() == QSize(560, 380)

        print("FORM_GEOMETRY_PRESERVED=PASS")

        before = window.workspace.height()

        window.output_dock.hide()
        app.processEvents()

        after = window.workspace.height()

        assert after > before

        print("OUTPUT_PANEL_HIDE=PASS")
        print("WORKSPACE_HEIGHT_GAIN =", after-before)

        window.output_dock.show()
        app.processEvents()

        print("OUTPUT_PANEL_RESTORE=PASS")

        print("COMPACT_LAYOUT_TEST=PASS")

        self_test(window)

        window.close()

        return 0

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
