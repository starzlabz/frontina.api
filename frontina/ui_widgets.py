"""Small Qt UI components shared by Frontina's desktop pages."""
from datetime import datetime, timezone
import re

from PySide6.QtCore import QAbstractTableModel, QDate, QModelIndex, QRect, QRectF, QSize, Qt, QSortFilterProxyModel
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QCalendarWidget, QComboBox, QDateEdit, QFrame, QGridLayout, QHeaderView,
    QLabel, QLayout, QPushButton, QScrollArea, QSizePolicy, QStyledItemDelegate,
    QStyle, QStyleOptionViewItem, QTableView, QVBoxLayout, QWidget,
)

from .booking import BookingError


def label(text, role=None, wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(wrap)
    if role:
        widget.setProperty("role", role)
    return widget


def button(text, action, role=None):
    widget = QPushButton(text)
    if role:
        widget.setProperty("role", role)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
    widget.clicked.connect(lambda _checked=False: action())
    return widget


class FlowLayout(QLayout):
    """Wrap controls using their current styled size hints, including font changes."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(10)

    def addItem(self, item):
        self._items.append(item)
        self.invalidate()

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            item = self._items.pop(index)
            self.invalidate()
            return item
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), False)

    def minimumSize(self):
        size = QSize(0, 0)
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(),
                            margins.top() + margins.bottom())

    def sizeHint(self):
        return self.minimumSize()

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, True)

    def _arrange(self, rect, apply):
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(),
                             -margins.right(), -margins.bottom())
        x, y, row_height = area.x(), area.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            size = item.sizeHint().expandedTo(item.minimumSize())
            if row_height and x + size.width() > area.x() + area.width():
                x = area.x()
                y += row_height + self.spacing()
                row_height = 0
            if apply:
                item.setGeometry(QRect(x, y, size.width(), size.height()))
            x += size.width() + self.spacing()
            row_height = max(row_height, size.height())
        return y + row_height - rect.y() + margins.bottom()


def card(title=None, description=None):
    widget = QFrame()
    widget.setProperty("role", "card")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(14)
    if title:
        layout.addWidget(label(title, "section"))
    if description:
        layout.addWidget(label(description, "muted", wrap=True))
    return widget, layout


def scrollable(widget):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


def field(title, control):
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(7)
    caption = label(title, "muted")
    caption.setBuddy(control)
    control.setAccessibleName(title)
    layout.addWidget(caption)
    layout.addWidget(control)
    return widget


class RecordsModel(QAbstractTableModel):
    """Display values are prepared once per refresh, never during repaint."""
    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.columns = columns
        self.rows = []

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return str(row.get(self.columns[index.column()][0], ""))
        if role == Qt.ItemDataRole.UserRole:
            return row["id"]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.columns[section][1]
        return None


class PhoneFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.query = ""
        self.digits = ""

    def search(self, value):
        self.query = value.strip()
        self.digits = re.sub(r"\D", "", self.query)
        self.invalidate()

    def filterAcceptsRow(self, source_row, source_parent):
        if not self.query:
            return True
        return bool(self.digits) and self.digits in self.sourceModel().rows[source_row]["phone_digits"]


class StatusDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        # Qt draws the cell selection; only the small status chip is custom.
        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        status = cell.text
        cell.text = ""
        option.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, option.widget)
        fill, ink = {"confirmed": ("#e5f3eb", "#237354"),
                     "pending": ("#fff3d9", "#8b641c"),
                     "cancelled": ("#f0f2f1", "#76807b")}.get(status, ("#f0f2f1", "#56665d"))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text = status.capitalize()
        width = option.fontMetrics.horizontalAdvance(text) + 20
        rect = QRectF(option.rect.x() + 9, option.rect.center().y() - 12, width, 24)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(QColor(ink))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class RecordsTable(QTableView):
    def __init__(self, model, extended=False):
        super().__init__()
        self.setObjectName("recordsTable")
        self.setModel(model)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(48)
        self.horizontalHeader().setMinimumSectionSize(50)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.horizontalHeader().setStretchLastSection(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if extended
                              else QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setWordWrap(False)
        self.setMinimumHeight(180)
        self.empty = label("", "muted", wrap=True)
        self.empty.setParent(self.viewport())
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.empty.hide()

    def show_empty(self, text):
        self.empty.setText(text)
        self.empty.setVisible(self.model().rowCount() == 0)
        self.empty.setGeometry(self.viewport().rect().adjusted(20, 20, -20, -20))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty.setGeometry(self.viewport().rect().adjusted(20, 20, -20, -20))

    def selected_ids(self):
        return [index.data(Qt.ItemDataRole.UserRole) for index in self.selectionModel().selectedRows()]


def local_time_candidates(date_value, time_value, zone):
    try:
        local = datetime.fromisoformat(date_value.strip() + "T" + time_value.strip())
    except ValueError:
        return None
    if local.second or local.microsecond or local.tzinfo:
        return None
    candidates = []
    for fold in (0, 1):
        aware = local.replace(tzinfo=zone, fold=fold)
        round_trip = aware.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
        if round_trip == local and all(aware.utcoffset() != item.utcoffset() for item in candidates):
            candidates.append(aware)
    return candidates


class ReservationTime(QWidget):
    """Keep explicit choices for ambiguous daylight-saving times."""
    def __init__(self, zone, start=None, end=None):
        super().__init__()
        self.zone = zone
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(12)
        self.date = QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.calendarWidget().setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.date.setDisplayFormat("yyyy-MM-dd")
        today = datetime.now(zone).date()
        self.date.setDate(QDate(start.year, start.month, start.day) if start else QDate(today.year, today.month, today.day))
        layout.addWidget(field("Date", self.date), 0, 0)
        self.times, self.occurrences, self.occurrence_fields = {}, {}, {}
        for column, (key, title, value) in enumerate((("start", "Start time", start), ("end", "End time", end)), 1):
            combo = QComboBox()
            combo.setEditable(True)
            combo.addItems(["%02d:%02d" % (hour, minute) for hour in range(24) for minute in (0, 15, 30, 45)])
            combo.setCurrentText(value.strftime("%H:%M") if value else "")
            combo.lineEdit().setPlaceholderText("HH:MM")
            self.times[key] = combo
            layout.addWidget(field(title, combo), 0, column)
            occurrence = QComboBox()
            self.occurrences[key] = occurrence
            area = field(title + " occurs twice", occurrence)
            self.occurrence_fields[key] = area
            layout.addWidget(area, column, 0, 1, 3)
            combo.currentTextChanged.connect(self.refresh)
        self.issue = label("", "error", wrap=True)
        layout.addWidget(self.issue, 3, 0, 1, 3)
        self.date.dateChanged.connect(self.refresh)
        self.refresh()

    def refresh(self, *_):
        issues = []
        for key, combo in self.times.items():
            candidates = local_time_candidates(self.date.date().toString("yyyy-MM-dd"), combo.currentText(), self.zone)
            selector = self.occurrences[key]
            previous = selector.currentData()
            selector.clear()
            ambiguous = candidates is not None and len(candidates) > 1
            self.occurrence_fields[key].setVisible(ambiguous)
            if ambiguous:
                selector.addItem("Choose an occurrence…", None)
                for i, aware in enumerate(candidates):
                    offset = aware.strftime("%z")
                    selector.addItem("%s occurrence (UTC%s:%s)" % ("First" if i == 0 else "Second", offset[:3], offset[3:]), aware.isoformat(timespec="minutes"))
                selected = selector.findData(previous)
                selector.setCurrentIndex(max(0, selected))
            elif candidates == []:
                issues.append("%s time does not exist because the clocks move forward." % key.capitalize())
        self.issue.setText(" ".join(issues))
        self.issue.setVisible(bool(issues))

    def resolved(self, key):
        candidates = local_time_candidates(self.date.date().toString("yyyy-MM-dd"), self.times[key].currentText(), self.zone)
        if candidates is None:
            raise BookingError("Enter a valid date and time (HH:MM).")
        if not candidates:
            raise BookingError("That local time does not exist because the clocks move forward. Choose another time.")
        if len(candidates) == 1:
            return candidates[0].isoformat(timespec="minutes")
        selected = self.occurrences[key].currentData()
        if not selected:
            raise BookingError("Choose the first or second occurrence for the repeated local time.")
        return selected
