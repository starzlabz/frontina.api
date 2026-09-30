from datetime import datetime, time, timezone
import json
import re
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class BookingError(ValueError):
    pass


TEMPLATES = {
    "internet_cafe": {
        "resources": [("Computer 1", "computer"), ("Computer 2", "computer")],
        "services": [("Computer session", 60, {"computer": 1}, False)],
    },
    "dental_clinic": {
        "resources": [("Dentist 1", "dentist"), ("Chair 1", "chair")],
        "services": [("Consultation", 30, {"dentist": 1, "chair": 1}, True),
                     ("Cleaning", 45, {"dentist": 1, "chair": 1}, True)],
    },
}


def phone_number(value):
    value = re.sub(r"[\s().-]", "", str(value))
    if not re.fullmatch(r"\+?[0-9]{7,15}", value):
        raise BookingError("Enter a phone number with 7–15 digits; country code recommended.")
    return value


def validate_profile(profile):
    profile = dict(profile)
    if not str(profile.get("name", "")).strip():
        raise BookingError("Business name is required.")
    if profile.get("industry") not in TEMPLATES:
        raise BookingError("Choose an available business template.")
    try:
        ZoneInfo(profile["timezone"])
    except (KeyError, ZoneInfoNotFoundError, ValueError):
        raise BookingError("Use an IANA timezone such as Europe/Skopje. On Windows install tzdata.")
    hours = profile.get("hours", {})
    if not isinstance(hours, dict) or not hours:
        raise BookingError("Set opening hours for at least one weekday.")
    for day, interval in hours.items():
        if day not in [str(i) for i in range(7)] or not isinstance(interval, list) or len(interval) != 2:
            raise BookingError("Opening hours must map weekday numbers 0–6 to [open, close].")
        try:
            opening, closing = [time.fromisoformat(value) for value in interval]
        except (TypeError, ValueError):
            raise BookingError("Opening hours must use HH:MM.")
        if opening.tzinfo or closing.tzinfo or opening >= closing:
            raise BookingError("Each opening period must end later on the same day.")
    profile["name"] = profile["name"].strip()
    return profile


class BookingService:
    def __init__(self, store, clock=None):
        self.store = store
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def save_profile(self, profile):
        profile = validate_profile(profile)
        with self.store.connect(write=True) as db:
            existing = db.execute("SELECT value FROM settings WHERE key='business'").fetchone()
            if existing and json.loads(existing[0])["industry"] != profile["industry"]:
                raise BookingError("Industry cannot change after setup. Use a separate database for another business.")
            db.execute("INSERT INTO settings VALUES ('business', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (json.dumps(profile),))
            if not existing:
                template = TEMPLATES[profile["industry"]]
                db.executemany("INSERT INTO resources(name, kind) VALUES (?, ?)", template["resources"])
                db.executemany("INSERT INTO services(name, duration, requirements, approval_required) VALUES (?, ?, ?, ?)",
                               [(n, d, json.dumps(r), int(a)) for n, d, r, a in template["services"]])

    def add_resource(self, name, kind):
        if not self.store.get("business"):
            raise BookingError("Complete business setup first.")
        if not name.strip() or not re.fullmatch(r"[a-z][a-z0-9_]*", kind):
            raise BookingError("Provide a resource name and a lowercase kind such as dentist or computer.")
        with self.store.connect(write=True) as db:
            db.execute("INSERT INTO resources(name, kind) VALUES (?, ?)", (name.strip(), kind))

    def remove_resource(self, resource_id):
        with self.store.connect(write=True) as db:
            resource = db.execute("SELECT name FROM resources WHERE id=?", (resource_id,)).fetchone()
            if not resource:
                raise BookingError("Select an existing device.")
            active = db.execute("""SELECT 1 FROM allocations a JOIN bookings b ON b.id=a.booking_id
                WHERE a.resource_id=? AND b.status IN ('confirmed', 'pending') AND b.end>? LIMIT 1""",
                                (resource_id, int(self.clock().timestamp()))).fetchone()
            if active:
                raise BookingError("This device has a pending or upcoming reservation. Cancel or move that reservation first.")
            db.execute("DELETE FROM allocations WHERE resource_id=?", (resource_id,))
            db.execute("DELETE FROM resources WHERE id=?", (resource_id,))

    def add_service(self, name, duration, requirements, approval_required=False):
        if not self.store.get("business"):
            raise BookingError("Complete business setup first.")
        if not name.strip() or type(duration) is not int or not 5 <= duration <= 720:
            raise BookingError("Provide a service name and duration between 5 and 720 minutes.")
        if not isinstance(requirements, dict) or not requirements:
            raise BookingError('Resource requirements must be an object, e.g. {"computer": 1}.')
        kinds = {r["kind"] for r in self.resources()}
        if any(k not in kinds or type(v) is not int or not 1 <= v <= 100 for k, v in requirements.items()):
            raise BookingError("Requirements must use existing resource kinds and positive integer counts.")
        with self.store.connect(write=True) as db:
            db.execute("INSERT INTO services(name, duration, requirements, approval_required) VALUES (?, ?, ?, ?)",
                       (name.strip(), duration, json.dumps(requirements), int(approval_required)))

    def services(self):
        return self.store.rows("SELECT * FROM services ORDER BY id")

    def resources(self):
        return self.store.rows("SELECT * FROM resources ORDER BY id")

    def _window(self, profile, start, duration):
        try:
            parsed = datetime.fromisoformat(start)
        except (TypeError, ValueError):
            raise BookingError("Use a start time such as 2026-10-01T14:00.")
        zone = ZoneInfo(profile["timezone"])
        if parsed.tzinfo is None:
            first = parsed.replace(tzinfo=zone, fold=0)
            second = parsed.replace(tzinfo=zone, fold=1)
            if first.utcoffset() != second.utcoffset():
                raise BookingError("This time is ambiguous or skipped by daylight saving. Include its UTC offset.")
            parsed = first
        local = parsed.astimezone(zone)
        if local.second or local.microsecond:
            raise BookingError("Reservations must start on a whole minute.")
        start_stamp = int(local.timestamp())
        end_stamp = start_stamp + duration * 60
        end_local = datetime.fromtimestamp(end_stamp, zone)
        if start_stamp <= int(self.clock().timestamp()):
            raise BookingError("Choose a future appointment time.")
        hours = profile["hours"].get(str(local.weekday()))
        if not hours or local.date() != end_local.date():
            raise BookingError("The business is closed during that time.")
        if local.time() < time.fromisoformat(hours[0]) or end_local.time() > time.fromisoformat(hours[1]):
            raise BookingError("The reservation must fit within opening hours.")
        return start_stamp, end_stamp

    def _prepare(self, db, service_id, start, quantity, resource_kind=None, end=None, exclude_booking_id=None):
        if type(quantity) is not int or quantity < 1:
            raise BookingError("Quantity must be a positive whole number.")
        business = db.execute("SELECT value FROM settings WHERE key='business'").fetchone()
        if not business:
            raise BookingError("Complete business setup first.")
        profile = json.loads(business[0])
        service = None
        if resource_kind:
            if resource_kind not in {r[0] for r in db.execute("SELECT DISTINCT kind FROM resources").fetchall()}:
                raise BookingError("Choose an available device type.")
            service = db.execute("SELECT * FROM services WHERE requirements=? ORDER BY id LIMIT 1",
                                 (json.dumps({resource_kind: 1}),)).fetchone()
            if not service:
                cursor = db.execute("INSERT INTO services(name, duration, requirements, approval_required) VALUES (?, 60, ?, 0)",
                                    (resource_kind.replace("_", " ").title(), json.dumps({resource_kind: 1})))
                service = db.execute("SELECT * FROM services WHERE id=?", (cursor.lastrowid,)).fetchone()
        else:
            service = db.execute("SELECT * FROM services WHERE id=?", (service_id,)).fetchone()
        if not service:
            raise BookingError("Select an existing service.")
        if profile["industry"] == "dental_clinic" and quantity != 1:
            raise BookingError("Please make one appointment per patient.")
        if end is None:
            start_stamp, end_stamp = self._window(profile, start, service["duration"])
        else:
            start_stamp, _ = self._window(profile, start, 1)
            try:
                end_parsed = datetime.fromisoformat(end)
            except (TypeError, ValueError):
                raise BookingError("Use an end time such as 2030-01-07T14:00.")
            zone = ZoneInfo(profile["timezone"])
            if end_parsed.tzinfo is None:
                first = end_parsed.replace(tzinfo=zone, fold=0)
                second = end_parsed.replace(tzinfo=zone, fold=1)
                if first.utcoffset() != second.utcoffset():
                    raise BookingError("This end time is ambiguous or skipped by daylight saving. Include its UTC offset.")
                end_parsed = first
            end_local = end_parsed.astimezone(zone)
            end_stamp = int(end_local.timestamp())
            start_local = datetime.fromtimestamp(start_stamp, zone)
            hours = profile["hours"].get(str(start_local.weekday()))
            if end_stamp <= start_stamp:
                raise BookingError("End time must be after start time.")
            if not hours or start_local.date() != end_local.date():
                raise BookingError("The business is closed during that time.")
            if end_local.time() > time.fromisoformat(hours[1]):
                raise BookingError("The reservation must fit within opening hours.")
        allocated = []
        for kind, count in json.loads(service["requirements"]).items():
            available = db.execute("""SELECT id, name FROM resources r WHERE kind=? AND NOT EXISTS (
                SELECT 1 FROM allocations a JOIN bookings b ON b.id=a.booking_id
                WHERE a.resource_id=r.id AND b.status IN ('confirmed', 'pending')
                AND b.start < ? AND b.end > ? AND (? IS NULL OR b.id != ?))
                ORDER BY r.id LIMIT ?""",
                                   (kind, end_stamp, start_stamp, exclude_booking_id, exclude_booking_id,
                                    count * quantity)).fetchall()
            if len(available) < count * quantity:
                raise BookingError("Not enough available %s resources at that time. Please choose another time." % kind)
            allocated.extend(available)
        return dict(service), start_stamp, end_stamp, allocated

    def availability(self, service_id=None, start=None, quantity=1, resource_kind=None, end=None):
        with self.store.connect() as db:
            service, begin, finish, allocated = self._prepare(db, service_id, start, quantity, resource_kind, end)
            return {"service": service["name"], "start": begin, "end": finish,
                    "resources": [r["name"] for r in allocated], "approval_required": bool(service["approval_required"])}

    def reserve(self, service_id=None, start=None, customer="", phone="", quantity=1, request_id=None,
                resource_kind=None, end=None, source="manual"):
        if not isinstance(customer, str) or not customer.strip() or len(customer) > 200:
            raise BookingError("Customer name is required (maximum 200 characters).")
        if source not in ("manual", "sms"):
            raise BookingError("Reservation source must be manual or SMS.")
        phone = phone_number(phone)
        request_id = request_id or str(uuid.uuid4())
        # Lock before checking capacity: two connections cannot take the same resource.
        with self.store.connect(write=True) as db:
            existing = db.execute("SELECT * FROM bookings WHERE request_id=?", (request_id,)).fetchone()
            if existing:
                return dict(existing)
            service, begin, finish, allocated = self._prepare(db, service_id, start, quantity, resource_kind, end)
            booking_id = str(uuid.uuid4())
            status = "pending" if service["approval_required"] else "confirmed"
            db.execute("""INSERT INTO bookings
                (id, request_id, service_id, customer, phone, start, end, quantity, status, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       (booking_id, request_id, service["id"], customer.strip(), phone, begin, finish,
                        quantity, status, source))
            db.executemany("INSERT INTO allocations VALUES (?, ?)", [(booking_id, r["id"]) for r in allocated])
            return dict(db.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone())

    def set_status(self, booking_id, status):
        self.set_status_many([booking_id], status)

    def set_status_many(self, booking_ids, status):
        if status not in ("confirmed", "cancelled"):
            raise BookingError("Invalid booking status.")
        booking_ids = list(dict.fromkeys(booking_ids))
        if not booking_ids:
            raise BookingError("Select at least one reservation.")
        with self.store.connect(write=True) as db:
            for booking_id in booking_ids:
                row = db.execute("SELECT status FROM bookings WHERE id=?", (booking_id,)).fetchone()
                if not row or row[0] == "cancelled":
                    raise BookingError("A selected reservation is missing or already cancelled.")
            db.executemany("UPDATE bookings SET status=? WHERE id=?",
                           [(status, booking_id) for booking_id in booking_ids])

    def reschedule_booking(self, booking_id, start, end):
        with self.store.connect(write=True) as db:
            booking = db.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone()
            if not booking or booking["status"] == "cancelled":
                raise BookingError("Select an active reservation to reschedule.")
            service, begin, finish, allocated = self._prepare(
                db, booking["service_id"], start, booking["quantity"], end=end,
                exclude_booking_id=booking_id)
            db.execute("UPDATE bookings SET start=?, end=? WHERE id=?", (begin, finish, booking_id))
            db.execute("DELETE FROM allocations WHERE booking_id=?", (booking_id,))
            db.executemany("INSERT INTO allocations VALUES (?, ?)",
                           [(booking_id, resource["id"]) for resource in allocated])

    def delete_booking(self, booking_id):
        self.delete_bookings([booking_id])

    def delete_bookings(self, booking_ids):
        booking_ids = list(dict.fromkeys(booking_ids))
        if not booking_ids:
            raise BookingError("Select at least one reservation.")
        with self.store.connect(write=True) as db:
            for booking_id in booking_ids:
                booking = db.execute("SELECT id FROM bookings WHERE id=?", (booking_id,)).fetchone()
                if not booking:
                    raise BookingError("A selected reservation no longer exists.")
            db.executemany("DELETE FROM allocations WHERE booking_id=?", [(booking_id,) for booking_id in booking_ids])
            db.executemany("DELETE FROM bookings WHERE id=?", [(booking_id,) for booking_id in booking_ids])

    def list_bookings(self):
        return self.store.rows("""SELECT b.*, s.name AS service,
            (SELECT group_concat(r.name, ', ') FROM allocations a JOIN resources r ON r.id=a.resource_id
             WHERE a.booking_id=b.id) AS resources
            FROM bookings b JOIN services s ON s.id=b.service_id ORDER BY b.start DESC""")
