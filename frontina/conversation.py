from datetime import datetime
import json
import threading
import time
import uuid
from zoneinfo import ZoneInfo

from .booking import BookingError, phone_number


class Receptionist:
    def __init__(self, store, booking, client_factory):
        self.store, self.booking, self.client_factory = store, booking, client_factory
        # One local inference at a time keeps ordering predictable on small computers.
        self.lock = threading.Lock()

    def history(self, channel, phone):
        rows = self.store.rows("""SELECT role, body FROM (
            SELECT id, role, body FROM messages WHERE channel=? AND phone=? ORDER BY id DESC LIMIT 30
            ) ORDER BY id""", (channel, phone))
        return [{"role": r["role"], "content": r["body"]} for r in rows]

    def respond(self, phone, body, channel="preview"):
        phone = phone_number(phone)
        if channel not in ("preview", "sms") or not isinstance(body, str) or not body.strip() or len(body) > 4000:
            raise BookingError("Enter a message of 1–4000 characters.")
        profile = self.store.get("business")
        if not profile:
            raise BookingError("Complete business setup first.")
        with self.lock:
            history = self.history(channel, phone)
            history.append({"role": "user", "content": body})
            now = int(time.time())
            pending = self.store.rows("SELECT * FROM proposals WHERE channel=? AND phone=?", (channel, phone))
            proposal = pending[0] if pending and pending[0]["expires"] > now else None
            normalized = body.strip().lower().rstrip(".! ")
            if normalized == "confirm" and not proposal:
                reply = "There is no current proposal to confirm. Please send the service and appointment time again."
            elif proposal and normalized == "confirm":
                data = json.loads(proposal["payload"])
                try:
                    if channel == "preview":
                        self.booking.availability(data.get("service_id"), data["start"], data["quantity"],
                                                 data.get("resource_kind"), data.get("end"))
                        reply = "Preview complete: this would submit the reservation. No real booking or SMS was created."
                    else:
                        result = self.booking.reserve(phone=phone, source="sms", **data)
                        reply = ("Your request is awaiting staff approval. It is not confirmed yet. Reference: "
                                 if result["status"] == "pending" else "Your reservation is confirmed. Reference: ") + result["id"][:8]
                except BookingError as exc:
                    reply = str(exc)
                with self.store.connect(write=True) as db:
                    db.execute("DELETE FROM proposals WHERE channel=? AND phone=?", (channel, phone))
            else:
                # Any new message invalidates the old proposal, including corrections.
                with self.store.connect(write=True) as db:
                    db.execute("DELETE FROM proposals WHERE channel=? AND phone=?", (channel, phone))
                context = {"business": profile, "services": self.booking.services(),
                           "resource_kinds": sorted({r["kind"] for r in self.booking.resources()}),
                           "current_time": datetime.now(ZoneInfo(profile["timezone"])).isoformat()}
                plan = self.client_factory().plan(context, history)
                if plan["intent"] == "handoff":
                    reply = profile.get("handoff") or "Please contact the business directly for staff assistance."
                elif plan["intent"] == "booking" and all(plan.get(k) is not None for k in ("start", "customer", "quantity")) and (plan.get("resource_kind") and plan.get("end") or plan.get("service_id")):
                    try:
                        available = self.booking.availability(plan.get("service_id"), plan["start"], plan["quantity"],
                                                              plan.get("resource_kind"), plan.get("end"))
                        if not plan["customer"].strip() or len(plan["customer"]) > 200:
                            raise BookingError("Please provide your name.")
                        data = {k: plan.get(k) for k in ("service_id", "start", "customer", "quantity", "resource_kind", "end")}
                        data["request_id"] = str(uuid.uuid4())
                        zone = ZoneInfo(profile["timezone"])
                        begin = datetime.fromtimestamp(available["start"], zone).strftime("%Y-%m-%d %H:%M")
                        end = datetime.fromtimestamp(available["end"], zone).strftime("%H:%M")
                        reply = ("%s: %s–%s (%s), quantity %s, for %s. Reply CONFIRM to %s. "
                                 "Availability will be checked again." % (
                                     available["service"], begin, end, profile["timezone"], plan["quantity"], plan["customer"],
                                     "request staff approval" if available["approval_required"] else "book"))
                        with self.store.connect(write=True) as db:
                            db.execute("INSERT INTO proposals VALUES (?, ?, ?, ?)",
                                       (channel, phone, json.dumps(data), now + 600))
                    except BookingError as exc:
                        reply = str(exc)
                else:
                    reply = plan["reply"].strip() or "Please tell me which service and date you would like."
            with self.store.connect(write=True) as db:
                db.executemany("INSERT INTO messages(channel, phone, role, body, created) VALUES (?, ?, ?, ?, ?)",
                               [(channel, phone, "user", body, now), (channel, phone, "assistant", reply, now)])
            return reply
