from PySide6.QtCore import (
    Qt, QRectF, QPointF, QDate, QTime,
    QStringListModel
)

from PySide6.QtGui import (
    QColor, QPainter, QPen, QPolygonF
)

from PySide6.QtWidgets import (
    QWidget, QDial, QTableWidget,
    QTreeWidget, QTreeWidgetItem,
    QListView, QTabWidget, QScrollArea,
    QCalendarWidget
)


class Gauge(QDial):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 100)
        self.setValue(50)
        self.setNotchesVisible(True)


class Chart(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.title = "Chart"
        self.series = []
        self.show_legend = True

    def paintEvent(self, event):
        p = QPainter(self)

        p.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )

        p.fillRect(self.rect(), QColor("#FFFFFF"))

        w = self.width()
        h = self.height()

        p.setPen(QColor("#34465B"))

        p.drawText(
            QRectF(0, 0, w, 24),
            Qt.AlignmentFlag.AlignCenter,
            self.title
        )

        left = 30
        right = max(left + 1, w - 12)
        top = 30
        bottom = max(top + 1, h - 24)

        p.setPen(QPen(QColor("#DCE4EE"), 1))

        for i in range(5):
            y = top + (bottom-top)*i/4

            p.drawLine(
                QPointF(left, y),
                QPointF(right, y)
            )

        p.setPen(QPen(QColor("#8193A9"), 1))

        p.drawLine(left, top, left, bottom)
        p.drawLine(left, bottom, right, bottom)

        if len(self.series) >= 2:
            lo = min(0, min(self.series))
            hi = max(1, max(self.series))

            points = []

            for i, value in enumerate(self.series):
                x = left + (
                    (right-left)*i/(len(self.series)-1)
                )

                y = bottom - (
                    (bottom-top)*(value-lo)/(hi-lo)
                )

                points.append(QPointF(x, y))

            p.setPen(QPen(QColor("#3988DA"), 2))
            p.drawPolyline(QPolygonF(points))

        elif not self.series:
            p.setPen(QColor("#8193A9"))

            p.drawText(
                QRectF(left, top, right-left, bottom-top),
                Qt.AlignmentFlag.AlignCenter,
                "No data"
            )

        if self.show_legend:
            p.setPen(QColor("#3988DA"))
            p.drawText(left, h-5, "Series")

        p.end()


class StringGrid(QTableWidget):

    def __init__(self, parent=None):
        super().__init__(4, 4, parent)

        self.setHorizontalHeaderLabels(
            ["A", "B", "C", "D"]
        )


class TreeView(QTreeWidget):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setHeaderHidden(True)

        root = QTreeWidgetItem(["Root"])

        self.addTopLevelItem(root)
        root.addChild(QTreeWidgetItem(["Item 1"]))
        root.addChild(QTreeWidgetItem(["Item 2"]))

        self.expandAll()


class ListView(QListView):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.list_model = QStringListModel(
            ["Item 1", "Item 2", "Item 3"],
            self
        )

        self.setModel(self.list_model)


class PageControl(QTabWidget):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.addTab(QWidget(), "Page1")
        self.addTab(QWidget(), "Page2")


class ScrollBox(QScrollArea):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.content = QWidget()
        self.content.setMinimumSize(240, 160)

        self.setWidget(self.content)
        self.setWidgetResizable(True)

        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )


class Calendar(QCalendarWidget):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setGridVisible(True)
        self.setSelectedDate(QDate(2026, 1, 1))


class Clock(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.display_time = QTime(10, 10, 30)
        self.show_seconds = True

    def paintEvent(self, event):
        p = QPainter(self)

        p.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )

        side = min(self.width(), self.height())

        p.translate(
            self.width()/2,
            self.height()/2
        )

        p.scale(side/120, side/120)

        p.setPen(QPen(QColor("#A4B9D0"), 2))
        p.setBrush(QColor("#F9FBFF"))

        p.drawEllipse(QRectF(-56, -56, 112, 112))

        for i in range(12):
            p.save()
            p.rotate(i*30)
            p.setPen(QPen(QColor("#526A84"), 2))
            p.drawLine(0, -46, 0, -52)
            p.restore()

        t = self.display_time

        hands = [
            (
                (t.hour() % 12)*30 + t.minute()/2,
                28, 4, "#34465B"
            ),
            (
                t.minute()*6,
                40, 3, "#34465B"
            ),
        ]

        if self.show_seconds:
            hands.append(
                (t.second()*6, 44, 1, "#E05252")
            )

        for angle, length, width, color in hands:
            p.save()
            p.rotate(angle)
            p.setPen(QPen(QColor(color), width))
            p.drawLine(0, 0, 0, -length)
            p.restore()

        p.setBrush(QColor("#34465B"))
        p.drawEllipse(QRectF(-3, -3, 6, 6))

        p.end()


class LED(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.active = False
        self.active_color = "#22C55E"
        self.inactive_color = "#64748B"

    def paintEvent(self, event):
        p = QPainter(self)

        p.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )

        size = max(
            1,
            min(self.width(), self.height())-6
        )

        x = (self.width()-size)/2
        y = (self.height()-size)/2

        color = QColor(
            self.active_color
            if self.active
            else self.inactive_color
        )

        p.setPen(QPen(color.darker(140), 2))
        p.setBrush(color)

        p.drawEllipse(QRectF(x, y, size, size))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 100))

        p.drawEllipse(
            QRectF(
                x+size*0.20,
                y+size*0.15,
                size*0.30,
                size*0.20
            )
        )

        p.end()


ADDITIONAL_CONSTRUCTORS = {
    "Gauge": Gauge,
    "Chart": Chart,
    "StringGrid": StringGrid,
    "TreeView": TreeView,
    "ListView": ListView,
    "PageControl": PageControl,
    "ScrollBox": ScrollBox,
    "Calendar": Calendar,
    "Clock": Clock,
    "LED": LED,
}


ADDITIONAL_SIZES = {
    "Gauge": (100, 100),
    "Chart": (240, 160),
    "StringGrid": (240, 150),
    "TreeView": (180, 140),
    "ListView": (180, 120),
    "PageControl": (240, 150),
    "ScrollBox": (200, 130),
    "Calendar": (280, 190),
    "Clock": (100, 100),
    "LED": (40, 40),
}
