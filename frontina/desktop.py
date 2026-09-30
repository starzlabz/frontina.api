"""Portable Tk desktop UI. All inference runs outside the UI thread."""
import calendar
from datetime import datetime, timezone
import queue
import re
import sqlite3
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from zoneinfo import ZoneInfo

from .booking import BookingError, BookingService
from .bridge import Bridge
from .conversation import Receptionist
from .ollama import OllamaClient, OllamaError


class Desktop:
    def __init__(self, root, store):
        self.root, self.store = root, store
        self.booking = BookingService(store)
        self.receptionist = Receptionist(store, self.booking, lambda: OllamaClient(store.get("model", "")))
        self.bridge = None
        self.results = queue.Queue()
        root.title("Frontina — Local receptionist")
        root.geometry("1180x800")
        root.minsize(980, 680)
        root.configure(background="#f3f6f5")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background="#f3f6f5")
        style.configure("TLabel", background="#f3f6f5", foreground="#26383a", font=("Segoe UI", 10))
        style.configure("Title.TLabel", background="#ffffff", foreground="#183235", font=("Segoe UI", 20, "bold"))
        style.configure("PageTitle.TLabel", background="#f3f6f5", foreground="#183235", font=("Segoe UI", 17, "bold"))
        style.configure("PageDescription.TLabel", background="#f3f6f5", foreground="#647575", font=("Segoe UI", 10))
        style.configure("SectionTitle.TLabel", background="#f3f6f5", foreground="#26383a", font=("Segoe UI", 11, "bold"))
        style.configure("FieldLabel.TLabel", background="#f3f6f5", foreground="#526562", font=("Segoe UI", 9, "bold"))
        style.configure("Dialog.TFrame", background="#ffffff")
        style.configure("FormHeading.TLabel", background="#ffffff", foreground="#183235", font=("Segoe UI", 16, "bold"))
        style.configure("FormSection.TLabelframe", background="#ffffff", bordercolor="#d7e1de", relief="solid", borderwidth=1)
        style.configure("FormSection.TLabelframe.Label", background="#ffffff", foreground="#183235", font=("Segoe UI", 10, "bold"))
        style.configure("FormField.TLabel", background="#ffffff", foreground="#526562", font=("Segoe UI", 9, "bold"))
        style.configure("FormInput.TEntry", padding=(8, 7))
        style.configure("FormInput.TCombobox", padding=(8, 7))
        style.configure("Search.TEntry", padding=(10, 7), fieldbackground="#ffffff",
                        bordercolor="#bdcbc7", lightcolor="#bdcbc7", darkcolor="#bdcbc7")
        style.map("Search.TEntry", bordercolor=[("focus", "#16766b")],
                  lightcolor=[("focus", "#16766b")], darkcolor=[("focus", "#16766b")])
        style.configure("SearchClear.TButton", background="#f3f6f5", foreground="#425756",
                        padding=(10, 6), font=("Segoe UI", 9))
        style.map("SearchClear.TButton", background=[("active", "#e2eae7")])
        style.configure("SearchMeta.TLabel", background="#f3f6f5", foreground="#647575",
                        font=("Segoe UI", 9))
        style.configure("Metric.TFrame", background="#ffffff", relief="solid", borderwidth=1)
        style.configure("MetricLabel.TLabel", background="#ffffff", foreground="#647575",
                        font=("Segoe UI", 9, "bold"))
        style.configure("MetricValue.TLabel", background="#ffffff", foreground="#183235",
                        font=("Segoe UI", 22, "bold"))
        style.configure("DashboardSection.TLabel", background="#f3f6f5", foreground="#183235",
                        font=("Segoe UI", 12, "bold"))
        style.configure("FormPrimary.TButton", background="#16766b", foreground="#ffffff",
                        padding=(18, 10), font=("Segoe UI", 10, "bold"))
        style.map("FormPrimary.TButton", background=[("active", "#105e55")])
        style.configure("Header.TFrame", background="#ffffff")
        style.configure("HeaderMeta.TLabel", background="#ffffff", foreground="#647575", font=("Segoe UI", 10))
        style.configure("TButton", padding=(11, 8), font=("Segoe UI", 10))
        style.configure("Primary.TButton", background="#16766b", foreground="#ffffff", padding=(12, 8), font=("Segoe UI", 10, "bold"))
        style.map("Primary.TButton", background=[("active", "#105e55"), ("disabled", "#a8b8b5")])
        style.configure("Treeview", rowheight=32, font=("Segoe UI", 10), background="#ffffff", fieldbackground="#ffffff", foreground="#26383a")
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"), background="#e9efed", foreground="#425756", padding=(8, 8))
        style.map("Treeview", background=[("selected", "#d9eeea")], foreground=[("selected", "#183235")])
        header = ttk.Frame(root, padding=(22, 14), style="Header.TFrame")
        header.pack(fill="x")
        ttk.Label(header, text="Frontina", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="Local receptionist · Development preview", style="HeaderMeta.TLabel").pack(side="right")
        workspace = tk.Frame(root, bg="#f3f6f5")
        workspace.pack(fill="both", expand=True, padx=16, pady=(8, 12))
        sidebar = tk.Frame(workspace, bg="#183235", width=208)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Label(sidebar, text="WORKSPACE", bg="#183235", fg="#9bb4af",
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=18, pady=(20, 10))
        content = tk.Frame(workspace, bg="#f3f6f5")
        content.pack(side="left", fill="both", expand=True)
        page_header = ttk.Frame(content, padding=(22, 14, 22, 8))
        page_header.pack(fill="x")
        self.page_title = ttk.Label(page_header, style="PageTitle.TLabel")
        self.page_title.pack(anchor="w")
        self.page_description = ttk.Label(page_header, style="PageDescription.TLabel")
        self.page_description.pack(anchor="w", pady=(3, 0))
        page_host = tk.Frame(content, bg="#f3f6f5")
        page_host.pack(fill="both", expand=True)
        page_host.rowconfigure(0, weight=1)
        page_host.columnconfigure(0, weight=1)
        self.pages = {}
        self.page_containers = {}
        self.page_canvases = {}
        self.page_nav = {}
        self.page_descriptions = {
            "Dashboard": "Reservation activity at a glance",
            "Business": "Set your profile, opening hours, and customer messages",
            "Reservations": "Review requests and manage your local calendar",
            "Devices": "Add and identify the computers and consoles customers can reserve",
            "Conversation preview": "Try a customer conversation before enabling live replies",
            "Settings": "Connect your local model and Android companion",
        }
        for title in ("Dashboard", "Business", "Reservations", "Devices", "Conversation preview", "Settings"):
            page_container = ttk.Frame(page_host)
            page_container.grid(row=0, column=0, sticky="nsew")
            canvas = tk.Canvas(page_container, bg="#f3f6f5", highlightthickness=0, yscrollincrement=20)
            if title not in ("Dashboard", "Reservations", "Devices", "Settings"):
                scrollbar = ttk.Scrollbar(page_container, orient="vertical", command=canvas.yview)
                canvas.configure(yscrollcommand=scrollbar.set)
                scrollbar.pack(side="right", fill="y")
            canvas.pack(side="left", fill="both", expand=True)
            frame = ttk.Frame(canvas, padding=22)
            window_id = canvas.create_window((0, 0), window=frame, anchor="nw")
            frame.bind("<Configure>", lambda _event, c=canvas: c.configure(scrollregion=c.bbox("all")))
            canvas.bind("<Configure>", lambda event, c=canvas, item=window_id:
                        c.itemconfigure(item, width=event.width))
            self.pages[title] = frame
            self.page_containers[title] = page_container
            self.page_canvases[title] = canvas
            button = tk.Button(sidebar, text=title, anchor="w", relief="flat", bd=0,
                               bg="#183235", fg="#dce8e5", activebackground="#29474a",
                               activeforeground="#ffffff", font=("Segoe UI", 10), padx=16,
                               pady=11, cursor="hand2", command=lambda key=title: self.select_page(key))
            button.pack(fill="x", padx=8, pady=2)
            self.page_nav[title] = button
        self.status = tk.StringVar(value="Set up your business to begin. Live SMS is disabled by default.")
        ttk.Label(root, textvariable=self.status, padding=12).pack(fill="x")
        self.build_dashboard()
        self.build_business()
        self.build_reservations()
        self.build_catalog()
        self.build_preview()
        self.build_settings()
        for title, frame in self.pages.items():
            if title not in ("Dashboard", "Reservations", "Devices", "Settings"):
                self.bind_page_scroll(frame, self.page_canvases[title])
        self.select_page("Dashboard")
        self.refresh()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.drain_results)
        root.after(3000, self.poll_status)

    def select_page(self, title):
        if title != "Business" and not self.confirm_business_navigation():
            return
        self.page_containers[title].tkraise()
        self.page_title.configure(text=title)
        self.page_description.configure(text=self.page_descriptions[title])
        for key, button in self.page_nav.items():
            selected = key == title
            button.configure(bg="#24615b" if selected else "#183235",
                             fg="#ffffff" if selected else "#dce8e5")

    def confirm_business_navigation(self):
        if not hasattr(self, "business_baseline") or self._business_values() == self.business_baseline:
            return True
        answer = messagebox.askyesnocancel(
            "Unsaved business changes", "Save your business changes before leaving this page?", parent=self.root)
        if answer is None:
            return False
        if answer:
            try:
                self.save_business()
            except (BookingError, ValueError, sqlite3.Error, RuntimeError) as exc:
                messagebox.showerror("Cannot save business", str(exc), parent=self.root)
                return False
        else:
            self._set_business_form(self.store.get("business", {}))
        return True

    def bind_page_scroll(self, widget, canvas):
        widget.bind("<MouseWheel>", lambda event, target=canvas:
                    target.yview_scroll(int(-event.delta / 120), "units"), add="+")
        for child in widget.winfo_children():
            self.bind_page_scroll(child, canvas)

    def field(self, parent, label, value="", row=None, choices=None, secret=False,
              stacked=False, column=0, columnspan=1):
        line = ttk.Frame(parent)
        if row is None:
            line.pack(fill="x", pady=4)
        else:
            line.grid(row=row, column=column, columnspan=columnspan, sticky="ew", padx=(0, 16), pady=5)
        ttk.Label(line, text=label, style="FieldLabel.TLabel" if stacked else "TLabel",
                  width=None if stacked else 23).pack(anchor="w", pady=(0, 4) if stacked else 0,
                                                       side=None if stacked else "left")
        var = tk.StringVar(value=str(value))
        widget = (ttk.Combobox(line, textvariable=var, values=choices, state="readonly") if choices is not None
                  else ttk.Entry(line, textvariable=var, show="*" if secret else ""))
        widget.pack(fill="x", expand=True, side=None if stacked else "left")
        return var

    def build_dashboard(self):
        page = self.pages["Dashboard"]
        grid = ttk.Frame(page)
        grid.pack(fill="x", pady=(0, 12))
        metrics = (
            ("total", "All reservations"), ("upcoming", "Upcoming booked"),
            ("pending", "Pending approval"), ("completed", "Completed"),
            ("cancelled", "Cancelled"), ("today", "Booked today"),
        )
        self.dashboard_values = {}
        for column in range(3):
            grid.columnconfigure(column, weight=1, uniform="dashboard-metrics")
        for index, (key, title) in enumerate(metrics):
            tile = ttk.Frame(grid, padding=(14, 10), style="Metric.TFrame")
            tile.grid(row=index // 3, column=index % 3, sticky="nsew", padx=(0, 12), pady=(0, 12))
            ttk.Label(tile, text=title, style="MetricLabel.TLabel").pack(anchor="w")
            value = tk.StringVar(value="0")
            ttk.Label(tile, textvariable=value, style="MetricValue.TLabel").pack(anchor="w", pady=(6, 0))
            self.dashboard_values[key] = value

        source_line = ttk.Frame(page)
        source_line.pack(fill="x", pady=(0, 10))
        ttk.Label(source_line, text="Booking source", style="SectionTitle.TLabel").pack(side="left", padx=(0, 16))
        self.dashboard_sources = tk.StringVar(value="Manual 0   ·   SMS 0   ·   Older records 0")
        ttk.Label(source_line, textvariable=self.dashboard_sources).pack(side="left")

        ttk.Label(page, text="Recent reservations", style="DashboardSection.TLabel").pack(anchor="w", pady=(0, 4))
        self.dashboard_tree = self.tree(page, ("start", "customer", "phone", "service", "status"),
                                        height=5, show_scrollbar=False)

    def refresh_dashboard(self, rows, zone):
        now = int(datetime.now(timezone.utc).timestamp())
        today = datetime.now(zone).date()
        confirmed = [row for row in rows if row["status"] == "confirmed"]
        metrics = {
            "total": len(rows),
            "upcoming": sum(row["end"] > now for row in confirmed),
            "pending": sum(row["status"] == "pending" for row in rows),
            "completed": sum(row["end"] <= now for row in confirmed),
            "cancelled": sum(row["status"] == "cancelled" for row in rows),
            "today": sum(datetime.fromtimestamp(row["start"], zone).date() == today
                         and row["status"] == "confirmed" for row in rows),
        }
        for key, value in metrics.items():
            self.dashboard_values[key].set(str(value))
        sources = {name: sum(row.get("source", "unknown") == name for row in rows)
                   for name in ("manual", "sms", "unknown")}
        self.dashboard_sources.set("Manual %s   ·   SMS %s   ·   Older records %s" %
                                   (sources["manual"], sources["sms"], sources["unknown"]))
        self.dashboard_tree.delete(*self.dashboard_tree.get_children())
        for row in rows[:5]:
            self.dashboard_tree.insert("", "end", iid=row["id"], values=(
                datetime.fromtimestamp(row["start"], zone).strftime("%Y-%m-%d %H:%M"),
                row["customer"], row["phone"], row["service"], row["status"]))

    def guarded(self, action):
        try:
            action()
        except (ValueError, sqlite3.Error, RuntimeError) as exc:
            messagebox.showerror("Frontina", str(exc), parent=self.root)

    def background(self, work, done):
        def run():
            try:
                self.results.put((done, work(), None))
            except Exception as exc:
                self.results.put((done, None, exc))
        threading.Thread(target=run, daemon=True).start()

    def drain_results(self):
        while True:
            try:
                done, result, error = self.results.get_nowait()
            except queue.Empty:
                break
            done(result, error)
        self.root.after(100, self.drain_results)

    def build_business(self):
        page = self.pages["Business"]
        self.profile_vars = {}
        self.industry_values = {"Internet cafe": "internet_cafe", "Dental clinic": "dental_clinic"}
        self.industry_var = tk.StringVar()
        save_bar = ttk.Frame(page)
        save_bar.pack(fill="x", pady=(0, 10))
        self.business_save_state = tk.StringVar(value="All changes saved")
        ttk.Label(save_bar, textvariable=self.business_save_state, style="SearchMeta.TLabel").pack(side="left")
        ttk.Button(save_bar, text="Save changes", style="Primary.TButton",
                   command=lambda: self.guarded(self.save_business)).pack(side="right")

        tabs = ttk.Notebook(page)
        tabs.pack(fill="both", expand=True)
        profile_tab = ttk.Frame(tabs, padding=14)
        hours_tab = ttk.Frame(tabs, padding=14)
        messages_tab = ttk.Frame(tabs, padding=14)
        tabs.add(profile_tab, text="Profile")
        tabs.add(hours_tab, text="Opening hours")
        tabs.add(messages_tab, text="Customer messages")

        details = ttk.LabelFrame(profile_tab, text="Business details", padding=12)
        details.pack(fill="x")
        for column in (0, 1):
            details.columnconfigure(column, weight=1, uniform="business-fields")
        for key, label, fallback, row, column in (
                ("name", "Business name", "", 0, 0),
                ("timezone", "Timezone", "Europe/Skopje", 1, 0),
                ("address", "Address", "", 0, 1),
                ("contact", "Staff contact number", "", 1, 1),
                ("language", "Preferred language", "English", 2, 0)):
            self.profile_vars[key] = self.field(details, label, "", row=row, stacked=True,
                                                column=column)
        industry_line = ttk.Frame(details)
        industry_line.grid(row=2, column=1, sticky="ew", padx=(0, 16), pady=5)
        ttk.Label(industry_line, text="Business type", style="FieldLabel.TLabel").pack(anchor="w", pady=(0, 4))
        ttk.Combobox(industry_line, textvariable=self.industry_var,
                     values=tuple(self.industry_values), state="readonly").pack(fill="x")
        ttk.Label(details, text="Use an IANA timezone, for example Europe/Skopje. Staff contact is optional.",
                  style="SearchMeta.TLabel").grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))

        ttk.Label(hours_tab, text="Choose which days customers can book and set the local opening times.",
                  style="SearchMeta.TLabel").pack(anchor="w", pady=(0, 10))
        hours_actions = ttk.Frame(hours_tab)
        hours_actions.pack(fill="x", pady=(0, 8))
        ttk.Button(hours_actions, text="Copy Monday to weekdays",
                   command=self.copy_monday_hours).pack(side="left", padx=(0, 8))
        ttk.Button(hours_actions, text="Apply Monday to every day",
                   command=self.apply_monday_hours).pack(side="left")
        hours_frame = ttk.Frame(hours_tab)
        hours_frame.pack(fill="x")
        for column_index in range(4):
            hours_frame.columnconfigure(column_index, weight=1, uniform="hours-days")
        self.hours, self.hours_open, self.hour_entries = {}, {}, {}
        for i, name in enumerate(("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")):
            cell = ttk.LabelFrame(hours_frame, text=name, padding=8)
            cell.grid(row=i // 4, column=i % 4, sticky="nsew", padx=(0, 8), pady=(0, 8))
            is_open = tk.BooleanVar(value=False)
            self.hours_open[str(i)] = is_open
            ttk.Checkbutton(cell, text="Open", variable=is_open,
                            command=lambda day=str(i): self.toggle_hours_day(day)).pack(anchor="w")
            default = ["09:00", "18:00"] if i < 5 else ["", ""]
            self.hours[str(i)] = (tk.StringVar(value=default[0]), tk.StringVar(value=default[1]))
            entries = []
            for label, variable in zip(("Opens", "Closes"), self.hours[str(i)]):
                row = ttk.Frame(cell)
                row.pack(fill="x", pady=(4, 0))
                ttk.Label(row, text=label, width=7).pack(side="left")
                entry = ttk.Entry(row, textvariable=variable, width=7, justify="center")
                entry.pack(side="left", fill="x", expand=True)
                entries.append(entry)
            self.hour_entries[str(i)] = entries

        messages = ttk.LabelFrame(messages_tab, text="Customer messages", padding=12)
        messages.pack(fill="x", pady=(0, 10))
        ttk.Label(messages, text="Shown to customers when they contact your business.",
                  style="SearchMeta.TLabel").pack(anchor="w", pady=(0, 8))
        self.message_texts, self.message_counts, self.message_previews = {}, {}, {}
        message_fields = (
            ("greeting", "Call-to-SMS greeting", "Hi! I'm your virtual receptionist. You can request a reservation by SMS. What service and time would you like?"),
            ("handoff", "Staff handoff message", "Please contact our staff for help. Add a staffed contact number here."),
        )
        for key, label, fallback in message_fields:
            ttk.Label(messages, text=label, style="FieldLabel.TLabel").pack(anchor="w", pady=(6, 3))
            text = tk.Text(messages, height=3, wrap="word", font=("Segoe UI", 10),
                           bg="#ffffff", fg="#26383a", relief="solid", bd=1, padx=8, pady=6,
                           insertbackground="#16766b")
            text.pack(fill="x")
            self.message_texts[key] = text
            self.message_counts[key] = tk.StringVar()
            ttk.Label(messages, textvariable=self.message_counts[key], style="SearchMeta.TLabel").pack(anchor="e")
            preview = ttk.Label(messages, text="", wraplength=850)
            preview.pack(anchor="w", fill="x", pady=(0, 4))
            self.message_previews[key] = preview
            text.bind("<<Modified>>", lambda _event, name=key: self.business_text_changed(name), add="+")

        facts_section = ttk.LabelFrame(messages_tab, text="Approved business information", padding=12)
        facts_section.pack(fill="x")
        ttk.Label(facts_section, text="Add prices, policies, and FAQs the receptionist may share; for example, “PC session: 1 hour - 5 EUR”.",
                  style="SearchMeta.TLabel", wraplength=850).pack(anchor="w", pady=(0, 6))
        self.facts = tk.Text(facts_section, height=5, wrap="word", font=("Segoe UI", 10),
                             bg="#ffffff", fg="#26383a", relief="solid", bd=1, padx=8, pady=6,
                             insertbackground="#16766b")
        self.facts.pack(fill="x")
        self.facts.bind("<<Modified>>", lambda _event: self.business_text_changed(), add="+")

        self.business_loading = False
        for variable in self.profile_vars.values():
            variable.trace_add("write", self.business_changed)
        self.industry_var.trace_add("write", self.business_changed)
        for day, variables in self.hours.items():
            self.hours_open[day].trace_add("write", self.business_changed)
            for variable in variables:
                variable.trace_add("write", self.business_changed)
        self._set_business_form(self.store.get("business", {}))

    def _business_values(self):
        values = {key: variable.get().strip() for key, variable in self.profile_vars.items()}
        values["industry"] = self.industry_values.get(self.industry_var.get(), "")
        values["hours"] = {
            day: [opening.get().strip(), closing.get().strip()]
            for day, (opening, closing) in self.hours.items() if self.hours_open[day].get()
        }
        values["greeting"] = self.message_texts["greeting"].get("1.0", "end-1c").strip()
        values["handoff"] = self.message_texts["handoff"].get("1.0", "end-1c").strip()
        values["facts"] = self.facts.get("1.0", "end-1c").strip()
        return values

    def _set_business_form(self, profile):
        defaults = {
            "name": "", "industry": "internet_cafe", "timezone": "Europe/Skopje", "address": "",
            "contact": "", "language": "English",
            "greeting": "Hi! I'm your virtual receptionist. You can request a reservation by SMS. What service and time would you like?",
            "handoff": "Please contact our staff for help. Add a staffed contact number here.", "facts": "",
        }
        defaults.update(profile)
        self.business_loading = True
        for key, variable in self.profile_vars.items():
            variable.set(defaults[key])
        self.industry_var.set(next((label for label, value in self.industry_values.items()
                                    if value == defaults["industry"]), "Internet cafe"))
        for day, (opening, closing) in self.hours.items():
            interval = defaults.get("hours", {}).get(day)
            if interval:
                opening.set(interval[0])
                closing.set(interval[1])
                self.hours_open[day].set(True)
            else:
                opening.set("09:00" if int(day) < 5 else "")
                closing.set("18:00" if int(day) < 5 else "")
                self.hours_open[day].set("hours" not in profile and int(day) < 5)
            self.toggle_hours_day(day)
        for key in ("greeting", "handoff"):
            self.message_texts[key].delete("1.0", "end")
            self.message_texts[key].insert("1.0", defaults[key])
            self.message_texts[key].edit_modified(False)
            self.update_business_message(key)
        self.facts.delete("1.0", "end")
        self.facts.insert("1.0", defaults["facts"])
        self.facts.edit_modified(False)
        self.business_loading = False
        self.business_baseline = self._business_values()
        self.business_save_state.set("All changes saved")

    def business_changed(self, *_args):
        if not getattr(self, "business_loading", True):
            self.business_save_state.set("Unsaved changes" if self._business_values() != self.business_baseline
                                         else "All changes saved")

    def business_text_changed(self, key=None):
        widget = self.facts if key is None else self.message_texts[key]
        widget.edit_modified(False)
        if key is not None:
            self.update_business_message(key)
        self.business_changed()

    def update_business_message(self, key):
        value = self.message_texts[key].get("1.0", "end-1c").strip()
        limit = " / 480" if key == "greeting" else ""
        self.message_counts[key].set("%s characters%s" % (len(value), limit))
        self.message_previews[key].configure(text="Preview: %s" % (value or "(empty)"))

    def toggle_hours_day(self, day):
        state = "normal" if self.hours_open[day].get() else "disabled"
        for entry in self.hour_entries[day]:
            entry.configure(state=state)

    def copy_monday_hours(self):
        for day in map(str, range(5)):
            if day != "0":
                self._copy_hours("0", day)
        self.business_changed()

    def apply_monday_hours(self):
        for day in map(str, range(7)):
            if day != "0":
                self._copy_hours("0", day)
        self.business_changed()

    def _copy_hours(self, source, target):
        opening, closing = self.hours[source]
        target_opening, target_closing = self.hours[target]
        target_opening.set(opening.get())
        target_closing.set(closing.get())
        self.hours_open[target].set(self.hours_open[source].get())
        self.toggle_hours_day(target)

    def save_business(self):
        profile = self._business_values()
        for key in ("greeting", "handoff"):
            if not profile[key]:
                raise BookingError("%s cannot be empty." % ("The greeting" if key == "greeting" else "The handoff message"))
        if len(profile["greeting"]) > 480:
            raise BookingError("The call-to-SMS greeting must be 480 characters or fewer.")
        for day, (opening, closing) in self.hours.items():
            if not self.hours_open[day].get():
                continue
            try:
                start = datetime.strptime(opening.get().strip(), "%H:%M").time()
                end = datetime.strptime(closing.get().strip(), "%H:%M").time()
            except ValueError as exc:
                raise BookingError("Enter opening and closing times as HH:MM for %s." %
                                   ("Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()[int(day)])) from exc
            if start >= end:
                raise BookingError("Closing time must be later than opening time on %s." %
                                   ("Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()[int(day)]))
        self.booking.save_profile(profile)
        self.status.set("Business profile saved.")
        self._set_business_form(profile)
        self.refresh()

    def tree(self, parent, columns, height=12, selectmode="browse", show_scrollbar=True):
        container = ttk.Frame(parent)
        container.pack(fill="both", expand=True, pady=6)
        tree = ttk.Treeview(container, columns=columns, show="headings", height=height, selectmode=selectmode)
        for column in columns:
            tree.heading(column, text=column.replace("_", " ").title())
            tree.column(column, width=120, minwidth=60)
        tree.pack(side="left", fill="both", expand=True)
        if show_scrollbar:
            scroll = ttk.Scrollbar(container, orient="vertical", command=tree.yview)
            tree.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
        return tree

    def build_reservations(self):
        page = self.pages["Reservations"]
        ttk.Label(page, text="Pending requests hold capacity until staff approve or cancel them.").pack(anchor="w")
        bar = ttk.Frame(page)
        bar.pack(fill="x", pady=8)
        for label, action in (("New reservation", self.new_reservation), ("Approve selected", lambda: self.change_status("confirmed")),
                              ("Cancel selected", lambda: self.change_status("cancelled")),
                              ("Reschedule selected", self.reschedule_selected),
                              ("Delete selected", self.delete_selected), ("Refresh", self.refresh)):
            ttk.Button(bar, text=label, style="Primary.TButton" if label == "New reservation" else "TButton",
                       command=lambda a=action: self.guarded(a)).pack(side="left", padx=(0, 8))
        search_bar = ttk.Frame(page)
        search_bar.pack(fill="x", pady=(2, 8))
        search_controls = ttk.Frame(search_bar)
        search_controls.pack(side="left")
        ttk.Label(search_controls, text="Phone", style="FieldLabel.TLabel").pack(side="left", padx=(0, 8))
        self.reservation_search = tk.StringVar()
        search_entry = ttk.Entry(search_controls, textvariable=self.reservation_search, width=34,
                                 style="Search.TEntry")
        search_entry.pack(side="left")
        ttk.Button(search_controls, text="Clear", style="SearchClear.TButton",
                   command=lambda: self.reservation_search.set("")).pack(side="left", padx=(6, 0))
        self.reservation_count = ttk.Label(search_bar, text="", style="SearchMeta.TLabel")
        self.reservation_count.pack(side="right")
        self.reservation_search.trace_add("write", lambda *_: self.refresh_bookings())
        self.booking_tree = self.tree(page, ("start", "end", "service", "customer", "phone", "quantity", "resources", "status"),
                                      height=10, selectmode="extended")
        self.booking_tree.bind("<MouseWheel>", self.scroll_booking_list, add="+")
        ttk.Label(page, text="Staff changes update the local calendar. Customer notifications for manual changes are not automated yet.",
                  wraplength=900).pack(anchor="w", pady=8)

    def scroll_booking_list(self, event):
        steps = int(-event.delta / 120)
        if steps == 0:
            steps = -1 if event.delta > 0 else 1
        self.booking_tree.yview_scroll(steps, "units")
        return "break"

    def scroll_device_list(self, event):
        steps = int(-event.delta / 120)
        if steps == 0:
            steps = -1 if event.delta > 0 else 1
        self.resource_tree.yview_scroll(steps, "units")
        return "break"

    def dialog(self, title, geometry="630x400"):
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry(geometry)
        window.configure(background="#ffffff")
        window.transient(self.root)
        window.grab_set()
        frame = ttk.Frame(window, padding=(28, 24), style="Dialog.TFrame")
        frame.pack(fill="both", expand=True)
        return window, frame

    def dialog_field(self, parent, label, value="", row=0, column=0, choices=None, on_change=None):
        cell = ttk.Frame(parent, style="Dialog.TFrame")
        cell.grid(row=row, column=column, sticky="ew", padx=(0, 14), pady=(0, 12))
        ttk.Label(cell, text=label, style="FormField.TLabel").pack(anchor="w", pady=(0, 5))
        variable = tk.StringVar(value=str(value))
        if choices is None:
            control = ttk.Entry(cell, textvariable=variable, style="FormInput.TEntry")
        else:
            control = ttk.Combobox(cell, textvariable=variable, values=choices,
                                   style="FormInput.TCombobox")
        control.pack(fill="x", expand=True)
        if on_change:
            control.bind("<<ComboboxSelected>>", on_change)
            control.bind("<KeyRelease>", on_change)
            control.bind("<FocusOut>", on_change)
        return variable

    def dialog_date_field(self, parent, label, value="", row=0, column=0, on_change=None):
        cell = ttk.Frame(parent, style="Dialog.TFrame")
        cell.grid(row=row, column=column, sticky="ew", padx=(0, 14), pady=(0, 12))
        ttk.Label(cell, text=label, style="FormField.TLabel").pack(anchor="w", pady=(0, 5))
        line = ttk.Frame(cell, style="Dialog.TFrame")
        line.pack(fill="x")
        variable = tk.StringVar(value=value)
        entry = ttk.Entry(line, textvariable=variable, style="FormInput.TEntry", state="readonly")
        entry.pack(side="left", fill="x", expand=True)
        ttk.Button(line, text="Choose date", command=lambda: self.open_calendar(variable, on_change)).pack(
            side="left", padx=(8, 0))
        return variable

    def open_calendar(self, variable, on_change=None):
        profile = self.store.get("business", {})
        zone = ZoneInfo(profile.get("timezone", "UTC"))
        today = datetime.now(zone).date()
        try:
            initial = datetime.strptime(variable.get(), "%Y-%m-%d").date()
        except ValueError:
            initial = today
        view = [initial.year, initial.month]

        popup = tk.Toplevel(self.root)
        popup.title("Choose date")
        popup.resizable(False, False)
        popup.transient(self.root)
        popup.grab_set()
        content = ttk.Frame(popup, padding=16, style="Dialog.TFrame")
        content.pack(fill="both", expand=True)
        header = ttk.Frame(content, style="Dialog.TFrame")
        header.pack(fill="x", pady=(0, 10))
        caption = tk.StringVar()
        ttk.Button(header, text="Previous", command=lambda: shift_month(-1)).pack(side="left")
        ttk.Label(header, textvariable=caption, style="SectionTitle.TLabel").pack(side="left", expand=True, padx=12)
        ttk.Button(header, text="Next", command=lambda: shift_month(1)).pack(side="right")
        weekdays = ttk.Frame(content, style="Dialog.TFrame")
        weekdays.pack(fill="x")
        for column, weekday in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
            ttk.Label(weekdays, text=weekday, style="FormField.TLabel", anchor="center").grid(
                row=0, column=column, sticky="ew", padx=2, pady=(0, 5))
            weekdays.columnconfigure(column, weight=1, uniform="calendar-days")
        days = ttk.Frame(content, style="Dialog.TFrame")
        days.pack(fill="x")
        for column in range(7):
            days.columnconfigure(column, weight=1, uniform="calendar-days")

        def choose(day):
            variable.set(day.strftime("%Y-%m-%d"))
            if on_change:
                on_change()
            popup.destroy()

        def render_month():
            caption.set("%s %s" % (calendar.month_name[view[1]], view[0]))
            for child in days.winfo_children():
                child.destroy()
            for row, week in enumerate(calendar.monthcalendar(*view)):
                for column, day in enumerate(week):
                    if day:
                        selected = (view[0], view[1], day) == (initial.year, initial.month, initial.day)
                        button = ttk.Button(days, text=str(day), width=4,
                                            style="FormPrimary.TButton" if selected else "TButton",
                                            command=lambda number=day: choose(datetime(view[0], view[1], number).date()))
                        button.grid(row=row, column=column, sticky="ew", padx=2, pady=2)

        def shift_month(delta):
            view[1] += delta
            if view[1] < 1:
                view[1], view[0] = 12, view[0] - 1
            elif view[1] > 12:
                view[1], view[0] = 1, view[0] + 1
            render_month()

        render_month()
        ttk.Button(content, text="Today", command=lambda: choose(today)).pack(anchor="e", pady=(10, 0))

    @staticmethod
    def local_time_candidates(date_value, time_value, zone):
        try:
            local = datetime.fromisoformat(date_value.strip() + "T" + time_value.strip())
        except ValueError:
            return None
        if local.second or local.microsecond:
            return None
        candidates = []
        for fold in (0, 1):
            aware = local.replace(tzinfo=zone, fold=fold)
            round_trip = aware.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
            if round_trip == local and all(aware.utcoffset() != item.utcoffset() for item in candidates):
                candidates.append(aware)
        return candidates

    def dst_occurrence_controls(self, parent, date_var, start_var, end_var, zone):
        area = ttk.Frame(parent, style="Dialog.TFrame")
        area.grid(row=1, column=0, columnspan=3, sticky="ew", padx=(0, 14), pady=(0, 4))
        current = {}
        selectors = {}

        def offset_label(aware):
            minutes = int(aware.utcoffset().total_seconds() // 60)
            sign = "+" if minutes >= 0 else "-"
            hours, minutes = divmod(abs(minutes), 60)
            return "%s%02d:%02d" % (sign, hours, minutes)

        def refresh(_event=None):
            previous = {key: variable.get() for key, variable in selectors.items()}
            for child in area.winfo_children():
                child.destroy()
            selectors.clear()
            issues = []
            for key, title, time_var in (("start", "Start time", start_var), ("end", "End time", end_var)):
                candidates = self.local_time_candidates(date_var.get(), time_var.get(), zone)
                current[key] = candidates
                if candidates == []:
                    issues.append("%s does not exist because the clocks move forward." % title)
                elif candidates and len(candidates) > 1:
                    line = ttk.Frame(area, style="Dialog.TFrame")
                    line.pack(fill="x", pady=(2, 6))
                    ttk.Label(line, text="%s occurs twice" % title, style="FormField.TLabel", width=24).pack(side="left")
                    variable = tk.StringVar(value=previous.get(key, ""))
                    options = ["First occurrence (UTC%s)" % offset_label(candidates[0]),
                               "Second occurrence (UTC%s)" % offset_label(candidates[1])]
                    if variable.get() not in options:
                        variable.set("")
                    ttk.Combobox(line, textvariable=variable, values=options, state="readonly",
                                 style="FormInput.TCombobox").pack(side="left", fill="x", expand=True)
                    selectors[key] = variable
            if issues:
                ttk.Label(area, text=" ".join(issues), style="FormField.TLabel", foreground="#a43d36",
                          wraplength=580).pack(anchor="w", pady=(2, 6))
            elif selectors:
                ttk.Label(area, text="Choose which occurrence you mean.", style="FormField.TLabel",
                          wraplength=580).pack(anchor="w", pady=(2, 6))

        def resolved(slot):
            candidates = current.get(slot)
            if candidates is None:
                raise BookingError("Enter a valid date and time.")
            if not candidates:
                raise BookingError("That local time does not exist because the clocks move forward. Choose another time.")
            if len(candidates) == 1:
                return candidates[0].isoformat(timespec="minutes")
            variable = selectors.get(slot)
            if not variable or not variable.get():
                raise BookingError("Choose the first or second occurrence for the repeated local time.")
            index = 0 if variable.get().startswith("First") else 1
            return candidates[index].isoformat(timespec="minutes")

        return refresh, resolved

    @staticmethod
    def form_section(parent, title):
        section = ttk.LabelFrame(parent, text=title, padding=(16, 12), style="FormSection.TLabelframe")
        section.pack(fill="x", pady=(0, 14))
        return section

    @staticmethod
    def time_choices():
        return ["%02d:%02d" % (hour, minute)
                for hour in range(24) for minute in (0, 15, 30, 45)]

    def new_reservation(self):
        kinds = sorted({r["kind"] for r in self.booking.resources()})
        if not kinds:
            raise BookingError("Add bookable resources first.")
        window, form = self.dialog("New reservation", "720x590")
        ttk.Label(form, text="New reservation", style="FormHeading.TLabel").pack(anchor="w", pady=(0, 18))
        kind_options = {self.kind_label(kind): kind for kind in kinds}
        device_section = self.form_section(form, "Device")
        for column in (0, 1):
            device_section.columnconfigure(column, weight=1, uniform="reservation-device")
        selected_kind = self.dialog_field(device_section, "Device type", next(iter(kind_options)),
                                          choices=list(kind_options))
        quantity = self.dialog_field(device_section, "Quantity", "1", column=1)

        business_timezone = self.store.get("business", {}).get("timezone", "local time")
        time_section = self.form_section(form, "Time · %s" % business_timezone)
        time_section.columnconfigure(0, weight=2, uniform="reservation-time")
        for column in (1, 2):
            time_section.columnconfigure(column, weight=1, uniform="reservation-time")
        occurrence_refresh = None

        def update_occurrences(_event=None):
            if occurrence_refresh:
                occurrence_refresh()

        date = self.dialog_date_field(time_section, "Date", "", column=0, on_change=update_occurrences)
        start_time = self.dialog_field(time_section, "Start time", "", column=1,
                                       choices=self.time_choices(), on_change=update_occurrences)
        end_time = self.dialog_field(time_section, "End time", "", column=2,
                                     choices=self.time_choices(), on_change=update_occurrences)
        zone = ZoneInfo(business_timezone)
        occurrence_refresh, resolve_time = self.dst_occurrence_controls(
            time_section, date, start_time, end_time, zone)

        customer_section = self.form_section(form, "Customer")
        for column in (0, 1):
            customer_section.columnconfigure(column, weight=1, uniform="reservation-customer")
        customer = self.dialog_field(customer_section, "Name", "", column=0)
        phone = self.dialog_field(customer_section, "Phone number", "", column=1)

        def save():
            result = self.booking.reserve(start=resolve_time("start"), end=resolve_time("end"),
                                          resource_kind=kind_options[selected_kind.get()], customer=customer.get(),
                                          phone=phone.get(), quantity=int(quantity.get()))
            self.status.set("Reservation %s: %s." % (result["id"][:8], result["status"]))
            self.refresh()
            window.destroy()
        ttk.Button(form, text="Create reservation", style="FormPrimary.TButton",
                   command=lambda: self.guarded(save)).pack(anchor="e", pady=(2, 0))

    def change_status(self, status):
        selected = self.booking_tree.selection()
        if not selected:
            raise BookingError("Select a reservation first.")
        if status == "cancelled" and not messagebox.askyesno(
                "Cancel reservations", "Cancel %s selected reservation(s) and release their devices?" % len(selected),
                parent=self.root):
            return
        self.booking.set_status_many(selected, status)
        self.refresh()
        self.status.set("%s reservation(s) updated. Inform affected customers of any change." % len(selected))

    def selected_booking(self):
        selected = self.booking_tree.selection()
        if not selected:
            raise BookingError("Select a reservation first.")
        if len(selected) > 1:
            raise BookingError("Select one reservation to reschedule.")
        booking_id = selected[0]
        row = next((booking for booking in self.booking.list_bookings() if booking["id"] == booking_id), None)
        if not row:
            raise BookingError("This reservation no longer exists.")
        return row

    def reschedule_selected(self):
        row = self.selected_booking()
        if row["status"] == "cancelled":
            raise BookingError("Cancelled reservations cannot be rescheduled.")
        zone = ZoneInfo(self.store.get("business", {}).get("timezone", "UTC"))
        window, form = self.dialog("Reschedule reservation", "720x390")
        ttk.Label(form, text="Reschedule reservation", style="FormHeading.TLabel").pack(anchor="w", pady=(0, 18))
        business_timezone = self.store.get("business", {}).get("timezone", "local time")
        time_section = self.form_section(form, "New time · %s" % business_timezone)
        time_section.columnconfigure(0, weight=2, uniform="reschedule-time")
        for column in (1, 2):
            time_section.columnconfigure(column, weight=1, uniform="reschedule-time")
        date_value = datetime.fromtimestamp(row["start"], zone).strftime("%Y-%m-%d")
        start_value = datetime.fromtimestamp(row["start"], zone).strftime("%H:%M")
        end_value = datetime.fromtimestamp(row["end"], zone).strftime("%H:%M")
        occurrence_refresh = None

        def update_occurrences(_event=None):
            if occurrence_refresh:
                occurrence_refresh()

        date = self.dialog_date_field(time_section, "Date", date_value, column=0, on_change=update_occurrences)
        start_time = self.dialog_field(time_section, "Start time", start_value, column=1,
                                       choices=self.time_choices(), on_change=update_occurrences)
        end_time = self.dialog_field(time_section, "End time", end_value, column=2,
                                     choices=self.time_choices(), on_change=update_occurrences)
        occurrence_refresh, resolve_time = self.dst_occurrence_controls(
            time_section, date, start_time, end_time, zone)
        occurrence_refresh()

        def save():
            self.booking.reschedule_booking(row["id"], resolve_time("start"), resolve_time("end"))
            self.refresh()
            self.status.set("Reservation rescheduled. Inform the customer of the new time.")
            window.destroy()
        ttk.Button(form, text="Save new time", style="FormPrimary.TButton",
                   command=lambda: self.guarded(save)).pack(anchor="e", pady=(4, 0))

    def delete_selected(self):
        selected = self.booking_tree.selection()
        if not selected:
            raise BookingError("Select at least one reservation.")
        if not messagebox.askyesno("Delete reservation",
                                   "Permanently delete %s selected reservation(s)?" % len(selected),
                                   parent=self.root):
            return
        self.booking.delete_bookings(selected)
        self.refresh()
        self.status.set("%s reservation(s) deleted." % len(selected))

    def build_catalog(self):
        page = self.pages["Devices"]
        bar = ttk.Frame(page)
        bar.pack(fill="x")
        ttk.Button(bar, text="Add device", command=self.new_resource).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="Remove selected", command=lambda: self.guarded(self.remove_selected_resource)).pack(side="left")
        self.resource_tree = self.tree(page, ("name", "kind"), height=12)
        self.resource_tree.bind("<MouseWheel>", self.scroll_device_list, add="+")
        self.resource_tree.heading("kind", text="Device type")
        ttk.Label(page, text="Devices with the same type can be assigned to the same kind of reservation.",
                  wraplength=900).pack(anchor="w")

    def remove_selected_resource(self):
        selected = self.resource_tree.selection()
        if not selected:
            raise BookingError("Select a device first.")
        name = self.resource_tree.item(selected[0], "values")[0]
        if not messagebox.askyesno("Remove device", "Remove %s from your inventory?" % name, parent=self.root):
            return
        self.booking.remove_resource(int(selected[0]))
        self.refresh()

    def new_resource(self):
        window, form = self.dialog("Add device")
        name = self.field(form, "Name", "")
        type_line = ttk.Frame(form)
        type_line.pack(fill="x", pady=4)
        ttk.Label(type_line, text="Device", width=23).pack(side="left")
        device_type = tk.StringVar(value="Computer")
        type_picker = ttk.Combobox(type_line, textvariable=device_type, values=("Computer", "PS5"), state="readonly")
        type_picker.pack(side="left", fill="x", expand=True)
        rate_line = ttk.Frame(form)
        rate_line.pack(fill="x", pady=4)
        ttk.Label(rate_line, text="Refresh rate (Hz)", width=23).pack(side="left")
        rate = tk.StringVar(value="500")
        rate_picker = ttk.Entry(rate_line, textvariable=rate)
        rate_picker.pack(side="left", fill="x", expand=True)

        def update_rate_state(_event=None):
            rate_picker.configure(state="normal" if device_type.get() == "Computer" else "disabled")
        type_picker.bind("<<ComboboxSelected>>", update_rate_state)
        update_rate_state()

        def save():
            if device_type.get() == "Computer":
                try:
                    refresh_rate = int(rate.get())
                except ValueError as exc:
                    raise BookingError("Enter the computer monitor refresh rate in Hz.") from exc
                if refresh_rate < 1:
                    raise BookingError("Refresh rate must be a positive number of Hz.")
                kind = "computer_%dhz" % refresh_rate
            else:
                kind = "ps5"
            self.booking.add_resource(name.get(), kind)
            self.refresh()
            window.destroy()
        ttk.Button(form, text="Add device", command=lambda: self.guarded(save)).pack(anchor="e", pady=16)

    @staticmethod
    def kind_label(kind):
        if kind == "ps5":
            return "PS5"
        if kind.startswith("computer_") and kind.endswith("hz"):
            return "Computer · %s Hz" % kind[len("computer_"):-2]
        if kind == "computer":
            return "Computer · refresh rate not set"
        return kind.replace("_", " ").title()

    def build_preview(self):
        page = self.pages["Conversation preview"]
        ttk.Label(page, text="Try the receptionist locally. Preview conversations never send SMS or create reservations.", wraplength=900).pack(anchor="w", pady=6)
        self.preview_phone = self.field(page, "Test customer number", "+38970000000")
        self.transcript = tk.Text(page, wrap="word", state="disabled", font=("Segoe UI", 10), height=16,
                                  bg="#ffffff", fg="#26383a", relief="flat", padx=12, pady=10)
        self.transcript.pack(fill="both", expand=True, pady=10)
        self.preview_text = self.field(page, "Customer message")
        self.preview_button = ttk.Button(page, text="Send in preview", command=self.send_preview)
        self.preview_button.pack(anchor="e", pady=8)
        self.preview_started = None
        self.preview_after = None
        self.preview_feedback = tk.StringVar(value="Ready to try a message.")
        ttk.Label(page, textvariable=self.preview_feedback).pack(anchor="w")
        self.preview_progress = ttk.Progressbar(page, mode="indeterminate")
        self.preview_progress.pack(fill="x", pady=(4, 0))

    def append_preview(self, role, body):
        self.transcript.configure(state="normal")
        self.transcript.insert("end", "%s\n%s\n\n" % (role, body))
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def send_preview(self):
        if self.preview_started is not None:
            return
        body, phone = self.preview_text.get().strip(), self.preview_phone.get().strip()
        if not body:
            return
        self.preview_button.configure(state="disabled", text="Preparing reply…")
        self.preview_started = time.monotonic()
        self.preview_progress.start(80)
        self.update_preview_wait()
        self.preview_text.set("")
        self.append_preview("Customer", body)

        def done(reply, error):
            elapsed = int(time.monotonic() - self.preview_started)
            self.preview_started = None
            if self.preview_after is not None:
                self.root.after_cancel(self.preview_after)
                self.preview_after = None
            self.preview_progress.stop()
            self.preview_button.configure(state="normal", text="Send in preview")
            self.preview_feedback.set("Could not complete the reply. See the message above." if error else "Reply received in %s seconds." % elapsed)
            self.append_preview("Frontina" if not error else "Could not respond", str(error) if error else reply)
        self.background(lambda: self.receptionist.respond(phone, body), done)

    def update_preview_wait(self):
        if self.preview_started is None:
            return
        elapsed = int(time.monotonic() - self.preview_started)
        self.preview_feedback.set("Waiting for the local AI… %s seconds. %s" % (
            elapsed, "The first reply may take longer while the model loads." if elapsed < 60
            else "Still waiting; a request can take up to three minutes on a slower computer."))
        self.preview_after = self.root.after(1000, self.update_preview_wait)

    def build_settings(self):
        page = self.pages["Settings"]
        self.model = self.field(page, "Installed Ollama model", self.store.get("model", ""))
        ttk.Label(page, text="Ollama runs at 127.0.0.1:11434. Choose a downloaded local model with structured-output support.", wraplength=900).pack(anchor="w", pady=4)
        bar = ttk.Frame(page)
        bar.pack(fill="x")
        ttk.Button(bar, text="List installed models", command=self.check_models).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="Save model", command=lambda: self.store.set("model", self.model.get().strip())).pack(side="left")
        ttk.Separator(page).pack(fill="x", pady=12)
        ttk.Label(page, text="Android USB connection · one dedicated business phone per installation").pack(anchor="w")
        self.token = self.field(page, "Pairing token", self.store.get("bridge_token"), secret=True)
        ttk.Button(page, text="Copy pairing token", command=self.copy_token).pack(anchor="e", pady=3)
        ttk.Label(page, text="After connecting and authorizing USB debugging, run:\nadb reverse tcp:8766 tcp:8766\nPaste the token into the Android companion, then start its connection.",
                  wraplength=900).pack(anchor="w", pady=4)
        self.bridge_button = ttk.Button(page, text="Start local phone bridge", command=lambda: self.guarded(self.start_bridge))
        self.bridge_button.pack(anchor="w", pady=4)
        # Explicit opt-in each desktop session; persisted queued messages remain inspectable.
        self.store.set("live_enabled", False)
        self.live = tk.BooleanVar(value=False)
        ttk.Checkbutton(page, text="Enable live SMS replies and booking requests", variable=self.live,
                        command=self.toggle_live).pack(anchor="w", pady=4)
        ttk.Label(page, text="Call rejection also needs the separate switch and Android permissions on the phone.\n"
                            "Data is stored locally without database encryption. This development build is not ready for real patient data.",
                  wraplength=900).pack(anchor="w", pady=4)
        ttk.Label(page, text="Database: " + str(self.store.path), wraplength=900).pack(anchor="w", pady=4)

    def copy_token(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.store.get("bridge_token"))
        self.status.set("Pairing token copied. Paste it only into your dedicated business phone.")

    def toggle_live(self):
        if self.live.get() and (not self.bridge or not self.store.get("business") or not self.store.get("model")):
            self.live.set(False)
            messagebox.showerror("Setup required", "Save a business and model, then start the phone bridge.", parent=self.root)
        self.store.set("live_enabled", self.live.get())

    def check_models(self):
        def done(models, error):
            if error:
                messagebox.showerror("Ollama", str(error), parent=self.root)
            else:
                messagebox.showinfo("Installed local models", "\n".join(models) or "No models installed yet.", parent=self.root)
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
        self.bridge_button.configure(state="disabled", text="Bridge running on port 8766")

    def poll_status(self):
        if self.bridge:
            connected = time.time() - self.bridge.last_seen < 15
            self.status.set("Phone: %s · Live replies: %s%s" % (
                "connected" if connected else "not connected", "enabled" if self.live.get() else "disabled",
                " · " + self.bridge.last_error if self.bridge.last_error else ""))
        self.root.after(3000, self.poll_status)

    def refresh(self):
        profile = self.store.get("business", {})
        zone = ZoneInfo(profile.get("timezone", "UTC"))
        rows = self.booking.list_bookings()
        self.refresh_dashboard(rows, zone)
        self.refresh_bookings(zone, rows)
        self.resource_tree.delete(*self.resource_tree.get_children())
        for row in self.booking.resources():
            self.resource_tree.insert("", "end", iid=str(row["id"]),
                                      values=(row["name"], self.kind_label(row["kind"])))

    def refresh_bookings(self, zone=None, rows=None):
        if zone is None:
            profile = self.store.get("business", {})
            zone = ZoneInfo(profile.get("timezone", "UTC"))
        self.booking_tree.delete(*self.booking_tree.get_children())
        rows = rows if rows is not None else self.booking.list_bookings()
        raw_query = self.reservation_search.get().strip()
        query = re.sub(r"\D", "", raw_query)
        visible = ([row for row in rows if query in re.sub(r"\D", "", row["phone"])]
                   if query else rows if not raw_query else [])
        for row in visible:
            self.booking_tree.insert("", "end", iid=row["id"], values=(
                datetime.fromtimestamp(row["start"], zone).strftime("%Y-%m-%d %H:%M"),
                datetime.fromtimestamp(row["end"], zone).strftime("%Y-%m-%d %H:%M"),
                *[row[k] for k in ("service", "customer", "phone", "quantity", "resources", "status")]))
        self.booking_tree.yview_moveto(0)
        count_text = ("%s matches · %s total" % (len(visible), len(rows))
                      if raw_query else "%s reservations" % len(rows))
        self.reservation_count.configure(text=count_text)

    def close(self):
        if not self.confirm_business_navigation():
            return
        self.store.set("live_enabled", False)
        if self.bridge:
            self.bridge.stop()
        self.root.destroy()


def run(store):
    root = tk.Tk()
    Desktop(root, store)
    root.mainloop()
