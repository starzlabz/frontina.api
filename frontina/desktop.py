"""Portable Tk desktop UI. All inference runs outside the UI thread."""
from datetime import datetime
import json
import queue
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
            "Business": "Your details, opening hours, and customer-facing information",
            "Reservations": "Review requests and manage your local calendar",
            "Services & resources": "Configure bookable services and the resources they need",
            "Conversation preview": "Try a customer conversation before enabling live replies",
            "Messages": "Review conversation history and delivery queues",
            "Settings": "Connect your local model and Android companion",
        }
        for title in ("Business", "Reservations", "Services & resources", "Conversation preview", "Messages", "Settings"):
            page_container = ttk.Frame(page_host)
            page_container.grid(row=0, column=0, sticky="nsew")
            canvas = tk.Canvas(page_container, bg="#f3f6f5", highlightthickness=0, yscrollincrement=20)
            scrollbar = ttk.Scrollbar(page_container, orient="vertical", command=canvas.yview)
            canvas.configure(yscrollcommand=scrollbar.set)
            canvas.pack(side="left", fill="both", expand=True)
            scrollbar.pack(side="right", fill="y")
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
        self.build_business()
        self.build_reservations()
        self.build_catalog()
        self.build_preview()
        self.build_messages()
        self.build_settings()
        for title, frame in self.pages.items():
            self.bind_page_scroll(frame, self.page_canvases[title])
        self.select_page("Business")
        self.refresh()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.drain_results)
        root.after(3000, self.poll_status)

    def select_page(self, title):
        self.page_containers[title].tkraise()
        self.page_title.configure(text=title)
        self.page_description.configure(text=self.page_descriptions[title])
        for key, button in self.page_nav.items():
            selected = key == title
            button.configure(bg="#24615b" if selected else "#183235",
                             fg="#ffffff" if selected else "#dce8e5")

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
        profile = self.store.get("business", {})
        self.profile_vars = {}
        ttk.Label(page, text="Business profile", style="SectionTitle.TLabel").pack(anchor="w", pady=(0, 2))
        ttk.Label(page, text="Basic details appear in your receptionist setup and customer messages.").pack(anchor="w", pady=(0, 8))
        fields = ttk.Frame(page)
        fields.pack(fill="x")
        fields.columnconfigure(0, weight=1, uniform="business-fields")
        fields.columnconfigure(1, weight=1, uniform="business-fields")
        profile_fields = (
            ("name", "Business name", "", 0, 0, 1, None),
            ("industry", "Business type", "internet_cafe", 0, 1, 1, ["internet_cafe", "dental_clinic"]),
            ("timezone", "Timezone", "Europe/Skopje", 1, 0, 1, None),
            ("address", "Address", "", 1, 1, 1, None),
            ("contact", "Staff contact", "", 2, 0, 1, None),
            ("language", "Preferred language", "English", 2, 1, 1, None),
            ("greeting", "Call-to-SMS greeting", "Hi! I'm your virtual receptionist. You can request a reservation by SMS. What service and time would you like?", 3, 0, 2, None),
            ("handoff", "Staff handoff message", "Please contact our staff for help. Add a staffed contact number here.", 4, 0, 2, None),
        )
        for key, label, fallback, row, column, span, choices in profile_fields:
            self.profile_vars[key] = self.field(fields, label, profile.get(key, fallback), row=row,
                                                choices=choices, stacked=True, column=column, columnspan=span)

        ttk.Separator(page).pack(fill="x", pady=(14, 10))
        ttk.Label(page, text="Opening hours", style="SectionTitle.TLabel").pack(anchor="w")
        ttk.Label(page, text="Leave both times blank for a closed day. Overnight hours are not supported.").pack(anchor="w", pady=(2, 8))
        hours_frame = ttk.Frame(page)
        hours_frame.pack(fill="x")
        for column_index in range(4):
            hours_frame.columnconfigure(column_index, weight=1, uniform="hours-days")
        self.hours = {}
        for i, name in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
            column = ttk.Frame(hours_frame)
            column.grid(row=i // 4, column=i % 4, sticky="ew", padx=(0, 12), pady=(0, 6))
            ttk.Label(column, text=name, style="FieldLabel.TLabel").pack(anchor="w", pady=(0, 3))
            default = profile.get("hours", {}).get(str(i), ["09:00", "18:00"] if i < 5 else ["", ""])
            self.hours[str(i)] = (tk.StringVar(value=default[0]), tk.StringVar(value=default[1]))
            times = ttk.Frame(column)
            times.pack(fill="x")
            for var in self.hours[str(i)]:
                ttk.Entry(times, textvariable=var, width=7, justify="center").pack(side="left", fill="x", expand=True,
                                                                                    padx=(0, 4))

        ttk.Separator(page).pack(fill="x", pady=(10, 10))
        ttk.Label(page, text="Approved business information", style="SectionTitle.TLabel").pack(anchor="w")
        ttk.Label(page, text="Add prices, policies, and FAQs the receptionist is allowed to share.").pack(anchor="w", pady=(2, 6))
        self.facts = tk.Text(page, height=5, wrap="word", font=("Segoe UI", 10),
                             bg="#ffffff", fg="#26383a", relief="flat", padx=10, pady=8,
                             insertbackground="#16766b")
        self.facts.insert("1.0", profile.get("facts", ""))
        self.facts.pack(fill="x")
        ttk.Button(page, text="Save business", style="Primary.TButton",
                   command=lambda: self.guarded(self.save_business)).pack(anchor="e", pady=8)

    def save_business(self):
        profile = {key: value.get().strip() for key, value in self.profile_vars.items()}
        profile["hours"] = {}
        for day, (opening, closing) in self.hours.items():
            if opening.get().strip() or closing.get().strip():
                profile["hours"][day] = [opening.get().strip(), closing.get().strip()]
        profile["facts"] = self.facts.get("1.0", "end").strip()
        if not profile["greeting"] or len(profile["greeting"]) > 480:
            raise BookingError("Write an introductory SMS of 1–480 characters.")
        self.booking.save_profile(profile)
        self.status.set("Business saved. Review the generated services and resources before taking reservations.")
        self.refresh()

    def tree(self, parent, columns, height=12):
        container = ttk.Frame(parent)
        container.pack(fill="both", expand=True, pady=6)
        tree = ttk.Treeview(container, columns=columns, show="headings", height=height)
        for column in columns:
            tree.heading(column, text=column.replace("_", " ").title())
            tree.column(column, width=120, minwidth=60)
        scroll = ttk.Scrollbar(container, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return tree

    def build_reservations(self):
        page = self.pages["Reservations"]
        ttk.Label(page, text="Pending requests hold capacity until staff approve or cancel them.").pack(anchor="w")
        bar = ttk.Frame(page)
        bar.pack(fill="x", pady=8)
        for label, action in (("New reservation", self.new_reservation), ("Approve selected", lambda: self.change_status("confirmed")),
                              ("Cancel selected", lambda: self.change_status("cancelled")), ("Refresh", self.refresh)):
            ttk.Button(bar, text=label, style="Primary.TButton" if label == "New reservation" else "TButton",
                       command=lambda a=action: self.guarded(a)).pack(side="left", padx=(0, 8))
        self.booking_tree = self.tree(page, ("start", "service", "customer", "phone", "quantity", "resources", "status"))
        ttk.Label(page, text="Staff changes update the local calendar. Customer notifications for manual changes are not automated yet.",
                  wraplength=900).pack(anchor="w", pady=8)

    def dialog(self, title):
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry("630x400")
        window.transient(self.root)
        window.grab_set()
        frame = ttk.Frame(window, padding=20)
        frame.pack(fill="both", expand=True)
        return window, frame

    def new_reservation(self):
        services = self.booking.services()
        if not services:
            raise BookingError("Set up your business and services first.")
        window, form = self.dialog("New reservation")
        options = {"%s · %s minutes" % (s["name"], s["duration"]): s["id"] for s in services}
        service = self.field(form, "Service", next(iter(options)), choices=list(options))
        start = self.field(form, "Local date and time", "", choices=None)
        ttk.Label(form, text="Format: YYYY-MM-DDTHH:MM · business timezone").pack(anchor="e")
        customer = self.field(form, "Customer name")
        phone = self.field(form, "Phone number")
        quantity = self.field(form, "Quantity", "1")

        def save():
            result = self.booking.reserve(options[service.get()], start.get(), customer.get(), phone.get(), int(quantity.get()))
            self.status.set("Reservation %s: %s." % (result["id"][:8], result["status"]))
            self.refresh()
            window.destroy()
        ttk.Button(form, text="Create reservation", command=lambda: self.guarded(save)).pack(anchor="e", pady=16)

    def change_status(self, status):
        selected = self.booking_tree.selection()
        if not selected:
            raise BookingError("Select a reservation first.")
        if status == "cancelled" and not messagebox.askyesno("Cancel reservation", "Cancel this reservation and release its resources?", parent=self.root):
            return
        self.booking.set_status(selected[0], status)
        self.refresh()
        self.status.set("Reservation updated locally. Inform the customer of the change.")

    def build_catalog(self):
        page = self.pages["Services & resources"]
        bar = ttk.Frame(page)
        bar.pack(fill="x")
        ttk.Button(bar, text="Add resource", command=self.new_resource).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="Add service", command=self.new_service).pack(side="left")
        self.service_tree = self.tree(page, ("name", "duration", "requirements", "approval_required"), height=5)
        self.resource_tree = self.tree(page, ("name", "kind"), height=5)
        ttk.Label(page, text="Resources of the same kind are interchangeable in this first version. Staff-specific shifts and skills come later.",
                  wraplength=900).pack(anchor="w")

    def new_resource(self):
        window, form = self.dialog("Add resource")
        name = self.field(form, "Name", "")
        kind = self.field(form, "Kind", "computer")

        def save():
            self.booking.add_resource(name.get(), kind.get())
            self.refresh()
            window.destroy()
        ttk.Button(form, text="Add resource", command=lambda: self.guarded(save)).pack(anchor="e", pady=16)

    def new_service(self):
        window, form = self.dialog("Add service")
        name = self.field(form, "Name")
        duration = self.field(form, "Duration in minutes", "30")
        kinds = sorted({r["kind"] for r in self.booking.resources()})
        ttk.Label(form, text="Resources required per reservation (0 = unused)").pack(anchor="w", pady=8)
        requirements = {kind: self.field(form, kind.title(), "0") for kind in kinds}
        approval = tk.BooleanVar(value=self.store.get("business", {}).get("industry") == "dental_clinic")
        ttk.Checkbutton(form, text="Require staff approval", variable=approval).pack(anchor="w", pady=8)

        def save():
            counts = {kind: int(var.get()) for kind, var in requirements.items()}
            self.booking.add_service(name.get(), int(duration.get()), {k: v for k, v in counts.items() if v != 0}, approval.get())
            self.refresh()
            window.destroy()
        ttk.Button(form, text="Add service", command=lambda: self.guarded(save)).pack(anchor="e", pady=8)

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
            self.refresh_messages()
        self.background(lambda: self.receptionist.respond(phone, body), done)

    def update_preview_wait(self):
        if self.preview_started is None:
            return
        elapsed = int(time.monotonic() - self.preview_started)
        self.preview_feedback.set("Waiting for the local AI… %s seconds. %s" % (
            elapsed, "The first reply may take longer while the model loads." if elapsed < 60
            else "Still waiting; a request can take up to three minutes on a slower computer."))
        self.preview_after = self.root.after(1000, self.update_preview_wait)

    def build_messages(self):
        page = self.pages["Messages"]
        ttk.Button(page, text="Refresh messages and queue", command=self.refresh_messages).pack(anchor="e")
        self.message_tree = self.tree(page, ("channel", "phone", "role", "body"), height=8)
        self.message_tree.column("body", width=520)
        ttk.Label(page, text="Phone queue · failures and uncertain sends require staff review").pack(anchor="w")
        self.queue_tree = self.tree(page, ("direction", "phone", "status", "detail"), height=5)
        self.queue_tree.column("detail", width=450)

    def build_settings(self):
        page = self.pages["Settings"]
        self.model = self.field(page, "Installed Ollama model", self.store.get("model", ""))
        ttk.Label(page, text="Ollama runs at 127.0.0.1:11434. Choose a downloaded local model with structured-output support.", wraplength=900).pack(anchor="w", pady=8)
        bar = ttk.Frame(page)
        bar.pack(fill="x")
        ttk.Button(bar, text="List installed models", command=self.check_models).pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="Save model", command=lambda: self.store.set("model", self.model.get().strip())).pack(side="left")
        ttk.Separator(page).pack(fill="x", pady=20)
        ttk.Label(page, text="Android USB connection · one dedicated business phone per installation").pack(anchor="w")
        self.token = self.field(page, "Pairing token", self.store.get("bridge_token"), secret=True)
        ttk.Button(page, text="Copy pairing token", command=self.copy_token).pack(anchor="e", pady=5)
        ttk.Label(page, text="After connecting and authorizing USB debugging, run:\nadb reverse tcp:8766 tcp:8766\nPaste the token into the Android companion, then start its connection.",
                  wraplength=900).pack(anchor="w", pady=8)
        self.bridge_button = ttk.Button(page, text="Start local phone bridge", command=lambda: self.guarded(self.start_bridge))
        self.bridge_button.pack(anchor="w", pady=8)
        # Explicit opt-in each desktop session; persisted queued messages remain inspectable.
        self.store.set("live_enabled", False)
        self.live = tk.BooleanVar(value=False)
        ttk.Checkbutton(page, text="Enable live SMS replies and booking requests", variable=self.live,
                        command=self.toggle_live).pack(anchor="w", pady=8)
        ttk.Label(page, text="Call rejection also needs the separate switch and Android permissions on the phone.\n"
                            "Data is stored locally without database encryption. This development build is not ready for real patient data.",
                  wraplength=900).pack(anchor="w", pady=8)
        ttk.Label(page, text="Database: " + str(self.store.path), wraplength=900).pack(anchor="w", pady=8)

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
            self.refresh_messages()
        self.root.after(3000, self.poll_status)

    def refresh(self):
        profile = self.store.get("business", {})
        zone = ZoneInfo(profile.get("timezone", "UTC"))
        self.booking_tree.delete(*self.booking_tree.get_children())
        for row in self.booking.list_bookings():
            self.booking_tree.insert("", "end", iid=row["id"], values=(
                datetime.fromtimestamp(row["start"], zone).strftime("%Y-%m-%d %H:%M"),
                *[row[k] for k in ("service", "customer", "phone", "quantity", "resources", "status")]))
        for tree, rows, columns in (
            (self.service_tree, self.booking.services(), ("name", "duration", "requirements", "approval_required")),
            (self.resource_tree, self.booking.resources(), ("name", "kind")),
        ):
            tree.delete(*tree.get_children())
            for row in rows:
                tree.insert("", "end", values=[row[c] for c in columns])
        self.refresh_messages()

    def refresh_messages(self):
        self.message_tree.delete(*self.message_tree.get_children())
        for row in self.store.rows("SELECT * FROM messages ORDER BY id DESC LIMIT 100"):
            self.message_tree.insert("", "end", values=[row[k] for k in ("channel", "phone", "role", "body")])
        self.queue_tree.delete(*self.queue_tree.get_children())
        for row in self.store.rows("SELECT * FROM events ORDER BY created DESC LIMIT 50"):
            payload = json.loads(row["payload"])
            self.queue_tree.insert("", "end", values=("Incoming", payload["phone"], row["status"], row["error"] or payload["body"]))
        for row in self.store.rows("SELECT * FROM outbox ORDER BY created DESC LIMIT 50"):
            self.queue_tree.insert("", "end", values=("Outgoing", row["phone"], row["status"], row["detail"] or row["body"]))

    def close(self):
        self.store.set("live_enabled", False)
        if self.bridge:
            self.bridge.stop()
        self.root.destroy()


def run(store):
    root = tk.Tk()
    Desktop(root, store)
    root.mainloop()
