"""Headless Qt regression checks for layout and preserved receptionist workflows."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Give headless runs the same logical font DPI across operating systems.
# Explicit overrides remain available for separate DPI checks.
os.environ.setdefault("QT_FONT_DPI", "96")

from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from PySide6.QtCore import QDate, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QComboBox, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QSpinBox, QStyle, QStyleOptionButton, QStyleOptionViewItem, QTableView,
)

from frontina.booking import BookingError
from frontina.desktop import Desktop
from frontina.storage import Store
from frontina.theme import apply_theme
from frontina.ui_widgets import ReservationTime, local_time_candidates


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / "ui.sqlite3")
        self.window = Desktop(self.store)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Discard):
            self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.temp.cleanup()

    def setup_business(self):
        self.window.profile_fields["name"].setText("Test Business")
        self.window.save_business()

    def click(self, parent, text):
        target = next(control for control in parent.findChildren(QPushButton) if control.text() == text)
        QTest.mouseClick(target, Qt.MouseButton.LeftButton)
        self.app.processEvents()

    def edit(self, parent, name, value):
        control = next(control for control in parent.findChildren(QLineEdit) if control.accessibleName() == name)
        control.setText(value)

    def assert_buttons_fit(self, parent):
        for control in parent.findChildren(QPushButton):
            if not control.isVisible():
                continue
            option = QStyleOptionButton()
            control.initStyleOption(option)
            content = control.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, control)
            self.assertGreaterEqual(content.width(), control.fontMetrics().horizontalAdvance(control.text()), control.text())
            self.assertGreaterEqual(content.height(), control.fontMetrics().height(), control.text())
            self.assertGreaterEqual(control.width(), control.minimumSizeHint().width(), control.text())

    def test_pages_and_tabs_fit_at_minimum_and_normal_sizes(self):
        for width, height in ((1240, 820), (980, 680)):
            self.window.resize(width, height)
            self.app.processEvents()
            self.assertEqual(self.window.width(), width)
            self.assertEqual(self.window.height(), height)
            for title, page in self.window.pages.items():
                self.window.select_page(title)
                self.app.processEvents()
                self.assertIs(self.window.stack.currentWidget(), page)
                self.assertEqual(sum(p.isVisible() for p in self.window.pages.values()), 1)
                self.assert_buttons_fit(self.window)
                if title == "Business":
                    for tab in range(3):
                        self.window.business_tabs.setCurrentIndex(tab)
                        self.app.processEvents()
                        self.assert_buttons_fit(self.window)

    def test_reservation_actions_fit_with_larger_button_text(self):
        page = self.window.pages["Reservations"]
        actions = [control for control in page.findChildren(QPushButton)
                   if control.text().endswith("selected")]
        self.assertEqual(len(actions), 4)
        for control in actions:
            control.setStyleSheet("font-size: 26px;")
        self.window.resize(980, 680)
        self.window.select_page("Reservations")
        self.app.processEvents()
        self.assertEqual(self.window.width(), 980)
        self.assert_buttons_fit(page)
        for control in actions:
            origin = control.mapTo(page, QPoint(0, 0))
            self.assertTrue(page.rect().contains(origin))
            self.assertTrue(page.rect().contains(origin + control.rect().bottomRight()))

    def test_reservation_actions_wrap_when_two_columns_cannot_fit(self):
        page = self.window.pages["Reservations"]
        actions = [control for control in page.findChildren(QPushButton)
                   if control.text().endswith("selected")]
        self.window.resize(980, 680)
        self.window.select_page("Reservations")
        self.app.processEvents()
        # Measure on this platform so two actions cannot fit side by side,
        # while each individual action still fits at the minimum window width.
        for control in actions:
            control.setStyleSheet("font-size: 26px;")
            control.ensurePolished()
            text_width = control.fontMetrics().horizontalAdvance(control.text())
            pixels = round(26 * page.width() * 0.65 / text_width)
            control.setStyleSheet("font-size: %spx;" % pixels)
        for width in (980, 1240, 980):
            with self.subTest(width=width):
                self.window.resize(width, 680)
                self.app.processEvents()
                self.assertEqual(self.window.width(), width)
                self.assert_buttons_fit(page)
                previous_bottom = -1
                for control in actions:
                    origin = control.mapTo(page, QPoint(0, 0))
                    bottom = origin + control.rect().bottomRight()
                    self.assertTrue(page.rect().contains(origin))
                    self.assertTrue(page.rect().contains(bottom))
                    self.assertGreater(origin.y(), previous_bottom)
                    previous_bottom = bottom.y()
        # Font changes must also release the space occupied by wrapped rows.
        for control in actions:
            control.setStyleSheet("font-size: 13px;")
        self.app.processEvents()
        self.assert_buttons_fit(page)
        self.assertEqual(actions[0].y(), actions[1].y())

    def test_dashboard_fits_five_rows_without_scrollbars(self):
        self.setup_business()
        for hour in range(10, 15):
            self.window.booking.reserve(1, "2030-01-07T%02d:00" % hour,
                                        "Test Customer", "+38970123456")
        self.window.refresh()
        self.assertNotIsInstance(self.window.pages["Dashboard"], QScrollArea)
        for width, height in ((980, 680), (1240, 820)):
            self.window.resize(width, height)
            self.window.select_page("Dashboard")
            self.app.processEvents()
            self.assertEqual(self.window.size().width(), width)
            self.assertEqual(self.window.size().height(), height)
            table = self.window.dashboard_table
            self.assertEqual(table.model().rowCount(), 5)
            self.assertFalse(table.verticalScrollBar().isVisible())
            self.assertFalse(table.horizontalScrollBar().isVisible())
            for row in range(5):
                for column in range(5):
                    self.assertTrue(table.viewport().rect().contains(
                        table.visualRect(table.model().index(row, column))))
            for metric in self.window.dashboard_values.values():
                origin = metric.mapTo(self.window, QPoint(0, 0))
                self.assertTrue(self.window.rect().contains(origin))
                self.assertTrue(self.window.rect().contains(origin + metric.rect().bottomRight()))

    def test_calendar_popup_fits_day_labels_and_selects_date(self):
        self.setup_business()
        self.window.new_reservation()
        self.app.processEvents()
        timing = self.window.dialog_window.findChild(ReservationTime)
        timing.date.setDate(QDate(2026, 10, 1))
        QTest.mouseClick(timing.date, Qt.MouseButton.LeftButton,
                         pos=QPoint(timing.date.width() - 12, timing.date.height() // 2))
        self.app.processEvents()
        calendar = timing.date.calendarWidget()
        self.assertTrue(calendar.isVisible())
        view = calendar.findChild(QTableView)
        last_day = None
        for row in range(view.model().rowCount()):
            for column in range(view.model().columnCount()):
                index = view.model().index(row, column)
                rect = view.visualRect(index)
                option = QStyleOptionViewItem()
                option.initFrom(view)
                option.rect = rect
                hint = view.itemDelegate().sizeHint(option, index)
                self.assertGreaterEqual(rect.width(), hint.width(), str(index.data()))
                self.assertGreaterEqual(rect.height(), hint.height(), str(index.data()))
                if str(index.data()) == "31":
                    last_day = rect.center()
        self.assertIsNotNone(last_day)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=last_day)
        self.app.processEvents()
        self.assertEqual(timing.date.date(), QDate(2026, 10, 31))
        self.window.dialog_window.reject()

    def test_unsaved_changes_cancel_discard_save_and_invalid_save(self):
        self.window.select_page("Business")
        self.window.profile_fields["name"].setText("Edited")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            self.window.select_page("Settings")
        self.assertEqual(self.window.page_title.text(), "Business")
        self.assertTrue(self.window.page_nav["Business"].isChecked())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Save):
            self.window.select_page("Settings")
        self.assertEqual(self.store.get("business")["name"], "Edited")
        self.window.select_page("Business")
        self.window.profile_fields["name"].setText("")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Save), patch.object(QMessageBox, "warning"):
            self.window.select_page("Devices")
        self.assertEqual(self.window.page_title.text(), "Business")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Discard):
            self.window.select_page("Devices")
        self.assertEqual(self.window.profile_fields["name"].text(), "Edited")

    def test_business_hours_and_message_validation(self):
        self.window.hours["0"][1].setText("10:30")
        self.window.copy_monday_hours(7)
        self.assertTrue(all(day[0].isChecked() and day[1].text() == "10:30" for day in self.window.hours.values()))
        self.window.profile_fields["name"].setText("Hours Test")
        self.window.message_texts["greeting"].setPlainText("x" * 481)
        with self.assertRaisesRegex(BookingError, "480"):
            self.window.save_business()
        self.window.message_texts["greeting"].setPlainText("Welcome!")
        self.window.hours["1"][2].setText("09:00")
        with self.assertRaisesRegex(BookingError, "Tuesday"):
            self.window.save_business()
        self.window.hours["1"][2].setText("18:00")
        self.window.save_business()
        self.assertEqual(len(self.store.get("business")["hours"]), 7)

    def test_reservation_dialog_reschedule_cancel_delete(self):
        self.setup_business()
        self.window.select_page("Reservations")
        self.window.new_reservation()
        self.app.processEvents()
        dialog = self.window.dialog_window
        self.assert_buttons_fit(dialog)
        timing = dialog.findChild(ReservationTime)
        timing.date.setDate(QDate(2030, 1, 7))
        timing.times["start"].setCurrentText("10:00")
        timing.times["end"].setCurrentText("11:00")
        self.edit(dialog, "Customer name", "Test Customer")
        self.edit(dialog, "Phone number", "+38970123456")
        self.click(dialog, "Create reservation")
        rows = self.window.booking.list_bookings()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["customer"], "Test Customer")
        self.window.booking_table.selectRow(0)
        self.window.reschedule_selected()
        self.app.processEvents()
        dialog = self.window.dialog_window
        self.assert_buttons_fit(dialog)
        timing = dialog.findChild(ReservationTime)
        timing.times["start"].setCurrentText("12:00")
        timing.times["end"].setCurrentText("13:00")
        self.click(dialog, "Save new time")
        updated = self.window.booking.list_bookings()[0]
        self.assertNotEqual(updated["start"], rows[0]["start"])
        self.window.booking_table.selectRow(0)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            self.window.change_status("cancelled")
        self.assertEqual(self.window.booking.list_bookings()[0]["status"], "confirmed")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.change_status("cancelled")
        self.assertEqual(self.window.booking.list_bookings()[0]["status"], "cancelled")
        self.window.booking_table.selectRow(0)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.delete_selected()
        self.assertEqual(self.window.booking.list_bookings(), [])

    def test_phone_filter_uses_cached_rows_and_retains_booking_identity(self):
        self.setup_business()
        first = self.window.booking.reserve(1, "2030-01-07T10:00", "One", "+38970123456")
        self.window.booking.reserve(1, "2030-01-07T12:00", "Two", "+38975999888")
        self.window.refresh()
        with patch.object(self.window.booking, "list_bookings", side_effect=AssertionError("Search must not query SQLite")):
            self.window.reservation_search.setText("(70) 123-456")
            self.assertEqual(self.window.phone_filter.rowCount(), 1)
            self.window.booking_table.selectRow(0)
            self.assertEqual(self.window.booking_table.selected_ids(), [first["id"]])
            self.window.reservation_search.setText("letters")
            self.assertEqual(self.window.phone_filter.rowCount(), 0)
            self.window.reservation_search.clear()
            self.assertEqual(self.window.phone_filter.rowCount(), 2)

    def test_device_dialog_add_and_remove(self):
        self.setup_business()
        self.window.select_page("Devices")
        self.window.new_resource()
        self.app.processEvents()
        dialog = self.window.dialog_window
        self.assert_buttons_fit(dialog)
        self.edit(dialog, "Name", "Console 1")
        dialog.findChild(QComboBox).setCurrentText("PS5")
        self.assertFalse(dialog.findChild(QSpinBox).isEnabled())
        self.click(dialog, "Add device")
        rows = self.window.resource_model.rows
        index = next(i for i, row in enumerate(rows) if row["name"] == "Console 1")
        self.window.resource_table.selectRow(index)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            self.window.remove_selected_resource()
        self.assertEqual(len(self.window.booking.resources()), 2)

    def test_model_discovery_keeps_navigation_responsive(self):
        self.window.select_page("Settings")
        gate = threading.Event()
        def models(_client):
            gate.wait(2)
            return ["test-model"]
        with patch("frontina.desktop.OllamaClient.models", models), patch.object(QMessageBox, "information") as result:
            self.window.check_models()
            self.assertFalse(self.window.models_button.isEnabled())
            self.window.select_page("Devices")
            self.assertEqual(self.window.page_title.text(), "Devices")
            gate.set()
            deadline = time.monotonic() + 3
            while not self.window.models_button.isEnabled() and time.monotonic() < deadline:
                QTest.qWait(10)
            self.assertTrue(self.window.models_button.isEnabled())
            result.assert_called_once_with(self.window, "Installed local models", "test-model")
        self.assertNotIn("Conversation preview", self.window.pages)
        self.assertNotIn("Conversation preview", self.window.page_nav)
        self.assertFalse(self.store.get("live_enabled"))

    def test_live_sms_opt_in_and_close(self):
        with patch.object(QMessageBox, "warning"):
            self.window.live.setChecked(True)
        self.assertFalse(self.window.live.isChecked())
        self.assertFalse(self.store.get("live_enabled"))
        self.store.set("live_enabled", True)
        self.window.close()
        self.assertFalse(self.store.get("live_enabled"))

    def test_dst_gap_and_repeated_time_require_explicit_choice(self):
        zone = ZoneInfo("Europe/Skopje")
        self.assertEqual(local_time_candidates("2030-03-31", "02:30", zone), [])
        timing = ReservationTime(zone)
        timing.date.setDate(QDate(2030, 10, 27))
        timing.times["start"].setCurrentText("02:30")
        with self.assertRaisesRegex(BookingError, "first or second"):
            timing.resolved("start")
        timing.occurrences["start"].setCurrentIndex(1)
        self.assertTrue(timing.resolved("start").endswith("+02:00"))
        timing.occurrences["start"].setCurrentIndex(2)
        self.assertTrue(timing.resolved("start").endswith("+01:00"))
        timing.date.setDate(QDate(2030, 3, 31))
        with self.assertRaisesRegex(BookingError, "does not exist"):
            timing.resolved("start")
        timing.deleteLater()


if __name__ == "__main__":
    unittest.main()
