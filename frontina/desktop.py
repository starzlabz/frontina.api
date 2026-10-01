"""Qt desktop receptionist. Booking and messaging remain in the existing services."""
from datetime import datetime, timezone
import re
import sqlite3
import threading
import time
from zoneinfo import ZoneInfo

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
    QSizePolicy, QSpinBox, QStackedWidget, QTabWidget,
    QVBoxLayout, QWidget,
)

from .booking import BookingError, BookingService
from .bridge import Bridge
from .conversation import Receptionist
from .ollama import OllamaClient
from .theme import apply_theme
from .ui_widgets import (
    PhoneFilter, RecordsModel, RecordsTable, ReservationTime, StatusDelegate,
    button, card, field, label, scrollable,
)


class WorkerResults(QObject):
    ready = Signal(object, object, object)


class Desktop(QMainWindow):
    PAGE_DESCRIPTIONS = {
        "Dashboard": "A clear view of your day and your reservations.",
        "Business": "Your business details, opening hours, and customer messages.",
        "Reservations": "Review requests and manage your local calendar.",
        "Devices": "Manage the computers and consoles customers can reserve.",
        "Settings": "Connect your local AI model and Android companion.",
    }

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.booking = BookingService(store)
        self.receptionist = Receptionist(store, self.booking, lambda: OllamaClient(store.get("model", "")))
        self.bridge = None
        self._closed = False
        self.business_loading = True
        self.results = WorkerResults(self)
        self.results.ready.connect(self.finish_background, Qt.ConnectionType.QueuedConnection)
        self.setWindowTitle("Frontina — Local receptionist")
        self.resize(1240, 820)
        self.setMinimumSize(980, 680)
        shell = QWidget()
        self.setCentralWidget(shell)
        shell_layout = QHBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(0)
        brand_panel = QFrame()
        brand_panel.setObjectName("sidebarBrand")
        brand_layout = QVBoxLayout(brand_panel)
        brand_layout.setContentsMargins(28, 30, 24, 26)
        brand_layout.setSpacing(6)
        brand_layout.addWidget(label("Frontina", "brand"))
        brand_layout.addWidget(label("Your local receptionist", "muted"))
        sidebar_layout.addWidget(brand_panel)
        navigation = QWidget()
        navigation_layout = QVBoxLayout(navigation)
        navigation_layout.setContentsMargins(16, 24, 16, 20)
        navigation_layout.setSpacing(6)
        section_heading = QHBoxLayout()
        section_heading.setContentsMargins(14, 0, 14, 2)
        section_heading.setSpacing(12)
        section_heading.addWidget(label("Workspace", "sidebarCaption"))
        section_rule = QFrame()
        section_rule.setObjectName("sidebarSectionRule")
        section_rule.setFixedHeight(1)
        section_heading.addWidget(section_rule, 1)
        navigation_layout.addLayout(section_heading)
        self.page_nav = {}
        for title in self.PAGE_DESCRIPTIONS:
            nav = button(title, lambda name=title: self.select_page(name), "nav")
            nav.setCheckable(True)
            navigation_layout.addWidget(nav)
            self.page_nav[title] = nav
        navigation_layout.addStretch()
        sidebar_layout.addWidget(navigation, 1)
        footer = QFrame()
        footer.setObjectName("sidebarFooter")
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(28, 18, 20, 24)
        footer_layout.setSpacing(6)
        footer_layout.addWidget(label("LOCAL WORKSPACE", "sidebarCaption"))
        footer_layout.addWidget(label("Stored on this computer", "muted"))
        sidebar_layout.addWidget(footer)
        # Let Qt measure the longest label including styled padding. Do not
        # squeeze navigation into a fixed width that clips at other font scales.
        sidebar.ensurePolished()
        sidebar.setMinimumWidth(228)
        sidebar.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        shell_layout.addWidget(sidebar)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(30, 28, 30, 20)
        content_layout.setSpacing(22)
        self.page_title = label("", "title")
        self.page_description = label("", "muted", wrap=True)
        heading = QVBoxLayout()
        heading.setSpacing(7)
        heading.addWidget(self.page_title)
        heading.addWidget(self.page_description)
        content_layout.addLayout(heading)
        self.stack = QStackedWidget()
        content_layout.addWidget(self.stack, 1)
        shell_layout.addWidget(content, 1)
        self.pages = {}
        self.build_dashboard()
        self.build_business()
        self.build_reservations()
        self.build_catalog()
        self.build_settings()
        self.statusBar().setSizeGripEnabled(True)
        self.statusBar().showMessage("Set up your business to begin. Live SMS is disabled by default.")
        self.statusBar().addPermanentWidget(label("Development preview", "muted"))
        self.select_page("Dashboard")
        self.refresh()
        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self.poll_status)
        self.status_timer.start(3000)

    def page(self, title, scroll=False):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        page = scrollable(widget) if scroll else widget
        self.pages[title] = page
        self.stack.addWidget(page)
        return layout

    def select_page(self, title):
        current = self.page_title.text()
        if title != current and not self.confirm_business_navigation():
            self.page_nav[title].setChecked(False)
            if current in self.page_nav:
                self.page_nav[current].setChecked(True)
            return
        self.stack.setCurrentWidget(self.pages[title])
        self.page_title.setText(title)
        self.page_description.setText(self.PAGE_DESCRIPTIONS[title])
        for key, nav in self.page_nav.items():
            nav.setChecked(key == title)

    def guarded(self, action, parent=None):
        try:
            action()
            return True
        except (ValueError, sqlite3.Error, RuntimeError) as exc:
            QMessageBox.warning(parent or self, "Frontina", str(exc))
            return False

    def background(self, work, done):
        def run():
            try:
                result, error = work(), None
            except Exception as exc:
                result, error = None, exc
            if not self._closed:
                try:
                    self.results.ready.emit(done, result, error)
                except RuntimeError:
                    pass  # The window was deleted while the worker finished.
        threading.Thread(target=run, daemon=True).start()

    @Slot(object, object, object)
    def finish_background(self, done, result, error):
        if not self._closed:
            done(result, error)

    def build_dashboard(self):
        layout = self.page("Dashboard")
        layout.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(label("RESERVATION OVERVIEW", "eyebrow"))
        top.addStretch()
        top.addWidget(button("New reservation", lambda: self.guarded(self.new_reservation), "primary"))
        layout.addLayout(top)
        grid = QGridLayout()
        grid.setSpacing(14)
        self.dashboard_values = {}
        for index, (key, title) in enumerate((
                ("total", "All reservations"), ("upcoming", "Upcoming booked"),
                ("pending", "Pending approval"), ("completed", "Completed"),
                ("cancelled", "Cancelled"), ("today", "Booked today"))):
            tile, tile_layout = card()
            tile_layout.setContentsMargins(18, 12, 18, 12)
            tile_layout.setSpacing(4)
            tile_layout.addWidget(label(title, "muted"))
            value = label("0", "metric")
            tile_layout.addWidget(value)
            self.dashboard_values[key] = value
            grid.addWidget(tile, index // 3, index % 3)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        layout.addLayout(grid)
        self.dashboard_sources = label("", "muted", wrap=True)
        layout.addWidget(self.dashboard_sources)
        heading = QHBoxLayout()
        heading.addWidget(label("Recent reservations", "section"))
        heading.addStretch()
        heading.addWidget(button("View all", lambda: self.select_page("Reservations")))
        layout.addLayout(heading)
        self.dashboard_model = RecordsModel((("start", "Start"), ("customer", "Customer"),
                                             ("phone", "Phone"), ("service", "Service"), ("status", "Status")), self)
        self.dashboard_table = RecordsTable(self.dashboard_model)
        self.dashboard_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.dashboard_table.verticalHeader().setDefaultSectionSize(36)
        self.dashboard_table.setItemDelegateForColumn(4, StatusDelegate(self.dashboard_table))
        # Five recent rows fit even at the minimum window height. Longer
        # history lives on Reservations, so this overview needs no scrolling.
        self.dashboard_table.setMinimumHeight(230)
        self.dashboard_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.dashboard_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.dashboard_table, 1)

    def build_business(self):
        layout = self.page("Business")
        bar = QHBoxLayout()
        self.business_save_state = label("All changes saved", "muted")
        bar.addWidget(self.business_save_state)
        bar.addStretch()
        bar.addWidget(button("Save changes", lambda: self.guarded(self.save_business), "primary"))
        layout.addLayout(bar)
        self.business_tabs = QTabWidget()
        layout.addWidget(self.business_tabs, 1)
        profile_widget = QWidget()
        profile_layout = QVBoxLayout(profile_widget)
        profile_layout.setContentsMargins(0, 18, 0, 0)
        details, details_layout = card("Business details", "Staff contact is optional. Use an IANA timezone, such as Europe/Skopje.")
        grid = QGridLayout()
        grid.setSpacing(18)
        self.profile_fields = {}
        for key, title, row, column in (("name", "Business name", 0, 0), ("address", "Address", 0, 1),
                                       ("timezone", "Timezone", 1, 0), ("contact", "Staff contact number", 1, 1),
                                       ("language", "Preferred language", 2, 0)):
            edit = QLineEdit()
            self.profile_fields[key] = edit
            grid.addWidget(field(title, edit), row, column)
            edit.textChanged.connect(self.business_changed)
        self.industry = QComboBox()
        self.industry.addItem("Internet cafe", "internet_cafe")
        self.industry.addItem("Dental clinic", "dental_clinic")
        self.industry.currentIndexChanged.connect(self.business_changed)
        grid.addWidget(field("Business type", self.industry), 2, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        details_layout.addLayout(grid)
        profile_layout.addWidget(details)
        profile_layout.addStretch()
        self.business_tabs.addTab(scrollable(profile_widget), "Profile")

        hours_widget = QWidget()
        hours_layout = QVBoxLayout(hours_widget)
        hours_layout.setContentsMargins(0, 18, 0, 0)
        hours_card, hour_layout = card("Opening hours", "Choose when customers can book, in your business’s local time.")
        actions = QHBoxLayout()
        actions.addWidget(button("Copy Monday to weekdays", lambda: self.copy_monday_hours(5)))
        actions.addWidget(button("Apply Monday to every day", lambda: self.copy_monday_hours(7)))
        actions.addStretch()
        hour_layout.addLayout(actions)
        hour_grid = QGridLayout()
        hour_grid.setSpacing(10)
        hour_grid.addWidget(label("DAY", "eyebrow"), 0, 0)
        hour_grid.addWidget(label("OPENS", "eyebrow"), 0, 1)
        hour_grid.addWidget(label("CLOSES", "eyebrow"), 0, 2)
        self.hours = {}
        for i, title in enumerate("Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()):
            enabled = QCheckBox(title)
            opening, closing = QLineEdit(), QLineEdit()
            opening.setPlaceholderText("09:00")
            closing.setPlaceholderText("18:00")
            opening.setAccessibleName(title + " opening time")
            closing.setAccessibleName(title + " closing time")
            self.hours[str(i)] = (enabled, opening, closing)
            hour_grid.addWidget(enabled, i + 1, 0)
            hour_grid.addWidget(opening, i + 1, 1)
            hour_grid.addWidget(closing, i + 1, 2)
            enabled.toggled.connect(lambda checked, a=opening, b=closing: (a.setEnabled(checked), b.setEnabled(checked)))
            enabled.toggled.connect(self.business_changed)
            opening.textChanged.connect(self.business_changed)
            closing.textChanged.connect(self.business_changed)
        hour_layout.addLayout(hour_grid)
        hours_layout.addWidget(hours_card)
        hours_layout.addStretch()
        self.business_tabs.addTab(scrollable(hours_widget), "Opening hours")

        messages_widget = QWidget()
        messages_layout = QVBoxLayout(messages_widget)
        messages_layout.setContentsMargins(0, 18, 0, 0)
        messages_layout.setSpacing(16)
        self.message_texts, self.message_counts, self.message_previews = {}, {}, {}
        for key, title in (("greeting", "Call-to-SMS greeting"), ("handoff", "Staff handoff message")):
            section, section_layout = card(title)
            edit = QPlainTextEdit()
            edit.setAccessibleName(title)
            edit.setMinimumHeight(100)
            edit.setMaximumHeight(140)
            self.message_texts[key] = edit
            section_layout.addWidget(edit)
            count = label("", "muted")
            self.message_counts[key] = count
            section_layout.addWidget(count)
            preview = label("", "muted", wrap=True)
            self.message_previews[key] = preview
            section_layout.addWidget(preview)
            edit.textChanged.connect(lambda name=key: self.update_business_message(name))
            edit.textChanged.connect(self.business_changed)
            messages_layout.addWidget(section)
        facts_card, facts_layout = card("Approved business information", "Prices, policies, and FAQs the receptionist may share with customers.")
        self.facts = QPlainTextEdit()
        self.facts.setAccessibleName("Approved business information")
        self.facts.setMinimumHeight(140)
        self.facts.textChanged.connect(self.business_changed)
        facts_layout.addWidget(self.facts)
        messages_layout.addWidget(facts_card)
        self.business_tabs.addTab(scrollable(messages_widget), "Customer messages")
        self.set_business_form(self.store.get("business", {}))

    def business_values(self):
        values = {key: edit.text().strip() for key, edit in self.profile_fields.items()}
        values["industry"] = self.industry.currentData()
        values["hours"] = {day: [opening.text().strip(), closing.text().strip()]
                           for day, (enabled, opening, closing) in self.hours.items() if enabled.isChecked()}
        values.update({key: edit.toPlainText().strip() for key, edit in self.message_texts.items()})
        values["facts"] = self.facts.toPlainText().strip()
        return values

    def set_business_form(self, profile):
        defaults = {
            "name": "", "industry": "internet_cafe", "timezone": "Europe/Skopje", "address": "",
            "contact": "", "language": "English",
            "greeting": "Hi! I'm your virtual receptionist. You can request a reservation by SMS. What service and time would you like?",
            "handoff": "Please contact our staff for help. Add a staffed contact number here.", "facts": "",
        }
        defaults.update(profile)
        self.business_loading = True
        for key, edit in self.profile_fields.items():
            edit.setText(defaults[key])
        self.industry.setCurrentIndex(self.industry.findData(defaults["industry"]))
        self.industry.setEnabled(not bool(profile))
        for day, (enabled, opening, closing) in self.hours.items():
            interval = defaults.get("hours", {}).get(day)
            is_open = bool(interval) or ("hours" not in profile and int(day) < 5)
            enabled.setChecked(is_open)
            opening.setText(interval[0] if interval else "09:00" if int(day) < 5 else "")
            closing.setText(interval[1] if interval else "18:00" if int(day) < 5 else "")
            opening.setEnabled(is_open)
            closing.setEnabled(is_open)
        for key, edit in self.message_texts.items():
            edit.setPlainText(defaults[key])
            self.update_business_message(key)
        self.facts.setPlainText(defaults["facts"])
        self.business_loading = False
        self.business_baseline = self.business_values()
        self.business_save_state.setText("All changes saved")

    def business_changed(self, *_):
        if not self.business_loading:
            self.business_save_state.setText("Unsaved changes" if self.business_values() != self.business_baseline else "All changes saved")

    def update_business_message(self, key):
        value = self.message_texts[key].toPlainText().strip()
        limit = " / 480" if key == "greeting" else ""
        self.message_counts[key].setText("%s characters%s" % (len(value), limit))
        self.message_previews[key].setText("Preview: " + (value or "(empty)"))

    def copy_monday_hours(self, count):
        enabled, opening, closing = self.hours["0"]
        for day in map(str, range(1, count)):
            target, target_open, target_close = self.hours[day]
            target.setChecked(enabled.isChecked())
            target_open.setText(opening.text())
            target_close.setText(closing.text())

    def save_business(self):
        profile = self.business_values()
        for key, title in (("greeting", "The greeting"), ("handoff", "The handoff message")):
            if not profile[key]:
                raise BookingError(title + " cannot be empty.")
        if len(profile["greeting"]) > 480:
            raise BookingError("The call-to-SMS greeting must be 480 characters or fewer.")
        for day, (opening, closing) in profile["hours"].items():
            title = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()[int(day)]
            try:
                start = datetime.strptime(opening, "%H:%M").time()
                end = datetime.strptime(closing, "%H:%M").time()
            except ValueError as exc:
                raise BookingError("Enter opening and closing times as HH:MM for %s." % title) from exc
            if start >= end:
                raise BookingError("Closing time must be later than opening time on %s." % title)
        self.booking.save_profile(profile)
        self.set_business_form(profile)
        self.refresh()
        self.statusBar().showMessage("Business profile saved.")

    def confirm_business_navigation(self):
        if not hasattr(self, "business_baseline") or self.business_values() == self.business_baseline:
            return True
        answer = QMessageBox.question(self, "Unsaved business changes", "Save your business changes before leaving this page?",
                                      QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                                      QMessageBox.StandardButton.Save)
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        if answer == QMessageBox.StandardButton.Save:
            return self.guarded(self.save_business)
        self.set_business_form(self.store.get("business", {}))
        return True

    def build_reservations(self):
        layout = self.page("Reservations")
        bar = QHBoxLayout()
        self.reservation_search = QLineEdit()
        self.reservation_search.setPlaceholderText("Search by phone number…")
        self.reservation_search.setAccessibleName("Search reservations by phone number")
        self.reservation_search.setClearButtonEnabled(True)
        bar.addWidget(self.reservation_search, 1)
        bar.addWidget(button("Refresh", self.refresh))
        bar.addWidget(button("New reservation", lambda: self.guarded(self.new_reservation), "primary"))
        layout.addLayout(bar)
        # Two columns leave room for longer labels at Windows font scales.
        actions = QGridLayout()
        for index, (title, action, role) in enumerate((
                ("Approve selected", lambda: self.change_status("confirmed"), None),
                ("Cancel selected", lambda: self.change_status("cancelled"), None),
                ("Reschedule selected", self.reschedule_selected, None),
                ("Delete selected", self.delete_selected, "danger"))):
            actions.addWidget(button(title, lambda a=action: self.guarded(a), role),
                              index // 2, index % 2)
        layout.addLayout(actions)
        meta = QHBoxLayout()
        meta.addWidget(label("Pending requests hold capacity until approved or cancelled.", "muted", wrap=True), 1)
        self.reservation_count = label("", "muted")
        meta.addWidget(self.reservation_count)
        layout.addLayout(meta)
        self.booking_model = RecordsModel((("start", "Start"), ("end", "End"), ("service", "Service"),
                                          ("customer", "Customer"), ("phone", "Phone"), ("quantity", "Qty"),
                                          ("resources", "Devices"), ("status", "Status")), self)
        self.phone_filter = PhoneFilter(self)
        self.phone_filter.setSourceModel(self.booking_model)
        self.booking_table = RecordsTable(self.phone_filter, extended=True)
        for column, width in enumerate((135, 135, 120, 120, 132, 50, 120, 112)):
            self.booking_table.setColumnWidth(column, width)
        self.booking_table.setItemDelegateForColumn(7, StatusDelegate(self.booking_table))
        layout.addWidget(self.booking_table, 1)
        layout.addWidget(label("Staff changes update the local calendar. Customer notifications for manual changes are not automated yet.", "muted", wrap=True))
        self.reservation_search.textChanged.connect(self.filter_reservations)

    def filter_reservations(self, value):
        self.phone_filter.search(value)
        self.update_reservation_count()

    def update_reservation_count(self):
        visible, total = self.phone_filter.rowCount(), self.booking_model.rowCount()
        searching = bool(self.reservation_search.text().strip())
        self.reservation_count.setText("%s matches · %s total" % (visible, total) if searching else "%s reservations" % total)
        self.booking_table.show_empty("No matching reservations\nTry another phone number or clear the search." if searching
                                      else "No reservations yet\nUse New reservation to add your first booking.")

    def dialog(self, title):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setModal(True)
        dialog.resize(660, 480)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(18)
        layout.addWidget(label(title, "section"))
        self.dialog_window = dialog
        return dialog, layout

    def dialog_actions(self, dialog, layout, title, save):
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("Cancel", dialog.reject))
        def commit():
            if self.guarded(save, dialog):
                dialog.accept()
        primary = button(title, commit, "primary")
        primary.setDefault(True)
        actions.addWidget(primary)
        layout.addLayout(actions)
        dialog.open()

    def new_reservation(self):
        kinds = sorted({row["kind"] for row in self.booking.resources()})
        if not kinds:
            raise BookingError("Add bookable resources first.")
        dialog, layout = self.dialog("New reservation")
        controls = QHBoxLayout()
        kind = QComboBox()
        for value in kinds:
            kind.addItem(self.kind_label(value), value)
        quantity = QSpinBox()
        quantity.setRange(1, 100)
        controls.addWidget(field("Device type", kind), 2)
        controls.addWidget(field("Quantity", quantity), 1)
        layout.addLayout(controls)
        zone_name = self.store.get("business", {}).get("timezone", "UTC")
        layout.addWidget(label("Time · " + zone_name, "muted"))
        timing = ReservationTime(ZoneInfo(zone_name))
        layout.addWidget(timing)
        customer, phone = QLineEdit(), QLineEdit()
        customer_row = QHBoxLayout()
        customer_row.addWidget(field("Customer name", customer))
        customer_row.addWidget(field("Phone number", phone))
        layout.addLayout(customer_row)
        layout.addStretch()
        def save():
            result = self.booking.reserve(start=timing.resolved("start"), end=timing.resolved("end"),
                                          resource_kind=kind.currentData(), quantity=quantity.value(),
                                          customer=customer.text(), phone=phone.text())
            self.refresh()
            self.statusBar().showMessage("Reservation %s: %s." % (result["id"][:8], result["status"]))
        self.dialog_actions(dialog, layout, "Create reservation", save)
        customer.setFocus()

    def selected_booking(self):
        ids = self.booking_table.selected_ids()
        if len(ids) != 1:
            raise BookingError("Select one reservation to reschedule.")
        row = next((row for row in self.booking.list_bookings() if row["id"] == ids[0]), None)
        if row is None:
            raise BookingError("This reservation no longer exists.")
        return row

    def reschedule_selected(self):
        row = self.selected_booking()
        if row["status"] == "cancelled":
            raise BookingError("Cancelled reservations cannot be rescheduled.")
        zone = ZoneInfo(self.store.get("business", {}).get("timezone", "UTC"))
        dialog, layout = self.dialog("Reschedule reservation")
        layout.addWidget(label("New time · " + str(zone), "muted"))
        timing = ReservationTime(zone, datetime.fromtimestamp(row["start"], zone), datetime.fromtimestamp(row["end"], zone))
        layout.addWidget(timing)
        layout.addStretch()
        def save():
            self.booking.reschedule_booking(row["id"], timing.resolved("start"), timing.resolved("end"))
            self.refresh()
            self.statusBar().showMessage("Reservation rescheduled. Inform the customer of the new time.")
        self.dialog_actions(dialog, layout, "Save new time", save)

    def change_status(self, status):
        ids = self.booking_table.selected_ids()
        if not ids:
            raise BookingError("Select a reservation first.")
        if status == "cancelled" and QMessageBox.question(self, "Cancel reservations", "Cancel %s selected reservation(s) and release their devices?" % len(ids)) != QMessageBox.StandardButton.Yes:
            return
        self.booking.set_status_many(ids, status)
        self.refresh()
        self.statusBar().showMessage("%s reservation(s) updated. Inform affected customers of any change." % len(ids))

    def delete_selected(self):
        ids = self.booking_table.selected_ids()
        if not ids:
            raise BookingError("Select at least one reservation.")
        if QMessageBox.question(self, "Delete reservation", "Permanently delete %s selected reservation(s)?" % len(ids),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.booking.delete_bookings(ids)
        self.refresh()
        self.statusBar().showMessage("%s reservation(s) deleted." % len(ids))

    def build_catalog(self):
        layout = self.page("Devices")
        bar = QHBoxLayout()
        bar.addWidget(button("Add device", lambda: self.guarded(self.new_resource), "primary"))
        bar.addWidget(button("Remove selected", lambda: self.guarded(self.remove_selected_resource), "danger"))
        bar.addStretch()
        layout.addLayout(bar)
        self.resource_model = RecordsModel((("name", "Name"), ("kind", "Device type")), self)
        self.resource_table = RecordsTable(self.resource_model)
        self.resource_table.setColumnWidth(0, 350)
        layout.addWidget(self.resource_table, 1)
        layout.addWidget(label("Devices with the same type can be assigned to the same kind of reservation.", "muted", wrap=True))

    @staticmethod
    def kind_label(kind):
        if kind == "ps5":
            return "PS5"
        if kind.startswith("computer_") and kind.endswith("hz"):
            return "Computer · %s Hz" % kind[len("computer_"):-2]
        if kind == "computer":
            return "Computer · refresh rate not set"
        return kind.replace("_", " ").title()

    def new_resource(self):
        dialog, layout = self.dialog("Add device")
        name = QLineEdit()
        layout.addWidget(field("Name", name))
        kind = QComboBox()
        kind.addItems(("Computer", "PS5"))
        layout.addWidget(field("Device", kind))
        rate = QSpinBox()
        rate.setRange(1, 10000)
        rate.setValue(500)
        rate.setSuffix(" Hz")
        layout.addWidget(field("Refresh rate", rate))
        kind.currentTextChanged.connect(lambda value: rate.setEnabled(value == "Computer"))
        layout.addStretch()
        def save():
            self.booking.add_resource(name.text(), "computer_%dhz" % rate.value() if kind.currentText() == "Computer" else "ps5")
            self.refresh()
        self.dialog_actions(dialog, layout, "Add device", save)
        name.setFocus()

    def remove_selected_resource(self):
        ids = self.resource_table.selected_ids()
        if not ids:
            raise BookingError("Select a device first.")
        name = next(row["name"] for row in self.resource_model.rows if row["id"] == ids[0])
        if QMessageBox.question(self, "Remove device", "Remove %s from your inventory?" % name) != QMessageBox.StandardButton.Yes:
            return
        self.booking.remove_resource(ids[0])
        self.refresh()

    def build_settings(self):
        layout = self.page("Settings", scroll=True)
        model_card, model_layout = card("Local AI model", "Ollama runs at 127.0.0.1:11434. Use a downloaded model with structured-output support.")
        self.model = QLineEdit(self.store.get("model", ""))
        model_layout.addWidget(field("Installed Ollama model", self.model))
        actions = QHBoxLayout()
        self.models_button = button("List installed models", self.check_models)
        actions.addWidget(self.models_button)
        actions.addWidget(button("Save model", self.save_model, "primary"))
        actions.addStretch()
        model_layout.addLayout(actions)
        layout.addWidget(model_card)
        phone_card, phone_layout = card("Android companion", "Connect one dedicated business phone to this installation over USB.")
        self.token = QLineEdit(self.store.get("bridge_token"))
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setReadOnly(True)
        token_row = QHBoxLayout()
        token_row.addWidget(field("Pairing token", self.token), 1)
        token_row.addWidget(button("Copy token", self.copy_token), 0, Qt.AlignmentFlag.AlignBottom)
        phone_layout.addLayout(token_row)
        phone_layout.addWidget(label("After connecting and authorizing USB debugging, run:\nadb reverse tcp:8766 tcp:8766\nPaste the token into the Android companion, then start its connection.", "muted", wrap=True))
        self.bridge_button = button("Start local phone bridge", lambda: self.guarded(self.start_bridge))
        phone_layout.addWidget(self.bridge_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.store.set("live_enabled", False)
        self.live = QCheckBox("Enable live SMS replies and booking requests")
        self.live.toggled.connect(self.toggle_live)
        phone_layout.addWidget(self.live)
        phone_layout.addWidget(label("Call rejection also needs the separate switch and Android permissions on the phone.\nData is stored locally without database encryption. This development build is not ready for real patient data.", "muted", wrap=True))
        layout.addWidget(phone_card)
        layout.addWidget(label("Database: " + str(self.store.path), "muted", wrap=True))
        layout.addStretch()

    def save_model(self):
        self.store.set("model", self.model.text().strip())
        self.statusBar().showMessage("Local model saved.")

    def copy_token(self):
        QApplication.clipboard().setText(self.store.get("bridge_token"))
        self.statusBar().showMessage("Pairing token copied. Paste it only into your dedicated business phone.")

    def toggle_live(self, enabled):
        if enabled and (not self.bridge or not self.store.get("business") or not self.store.get("model")):
            self.live.setChecked(False)
            QMessageBox.warning(self, "Setup required", "Save a business and model, then start the phone bridge.")
            return
        self.store.set("live_enabled", enabled)
        self.poll_status()

    def check_models(self):
        self.models_button.setEnabled(False)
        def done(models, error):
            self.models_button.setEnabled(True)
            if error:
                QMessageBox.warning(self, "Ollama", str(error))
            else:
                QMessageBox.information(self, "Installed local models", "\n".join(models) or "No models installed yet.")
        self.background(lambda: OllamaClient(timeout=5).models(), done)

    def start_bridge(self):
        if self.bridge:
            return
        bridge = Bridge(self.store, self.receptionist)
        try:
            bridge.start()
        except OSError as exc:
            raise RuntimeError("Cannot start the bridge on port 8766. Is another Frontina instance running?") from exc
        self.bridge = bridge
        self.bridge_button.setEnabled(False)
        self.bridge_button.setText("Bridge running on port 8766")
        self.poll_status()

    def poll_status(self):
        if self.bridge:
            connected = time.time() - self.bridge.last_seen < 15
            self.statusBar().showMessage("Phone: %s · Live replies: %s%s" % (
                "connected" if connected else "not connected", "enabled" if self.live.isChecked() else "disabled",
                " · " + self.bridge.last_error if self.bridge.last_error else ""))

    def refresh(self):
        zone = ZoneInfo(self.store.get("business", {}).get("timezone", "UTC"))
        rows = self.booking.list_bookings()
        now = int(datetime.now(timezone.utc).timestamp())
        today = datetime.now(zone).date()
        confirmed = [row for row in rows if row["status"] == "confirmed"]
        metrics = {
            "total": len(rows), "upcoming": sum(row["end"] > now for row in confirmed),
            "pending": sum(row["status"] == "pending" for row in rows),
            "completed": sum(row["end"] <= now for row in confirmed),
            "cancelled": sum(row["status"] == "cancelled" for row in rows),
            "today": sum(datetime.fromtimestamp(row["start"], zone).date() == today for row in confirmed),
        }
        for key, value in metrics.items():
            self.dashboard_values[key].setText(str(value))
        sources = {key: sum(row.get("source", "unknown") == key for row in rows) for key in ("manual", "sms", "unknown")}
        self.dashboard_sources.setText("Booking source    Manual %s   ·   SMS %s   ·   Older records %s" % (sources["manual"], sources["sms"], sources["unknown"]))
        display_rows = [dict(row, start=datetime.fromtimestamp(row["start"], zone).strftime("%Y-%m-%d %H:%M"),
                             end=datetime.fromtimestamp(row["end"], zone).strftime("%Y-%m-%d %H:%M"),
                             phone_digits=re.sub(r"\D", "", row["phone"])) for row in rows]
        self.dashboard_model.replace(display_rows[:5])
        self.dashboard_table.show_empty("No reservations yet\nCreate your first reservation to see it here.")
        self.booking_model.replace(display_rows)
        self.update_reservation_count()
        self.resource_model.replace([dict(row, kind=self.kind_label(row["kind"])) for row in self.booking.resources()])
        self.resource_table.show_empty("No devices yet\nAdd a device to make it available for reservations.")

    def closeEvent(self, event):
        if not self.confirm_business_navigation():
            event.ignore()
            return
        self._closed = True
        self.store.set("live_enabled", False)
        self.status_timer.stop()
        if self.bridge:
            self.bridge.stop()
        event.accept()


def run(store):
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("Frontina")
    apply_theme(app)
    window = Desktop(store)
    window.show()
    app.exec()
