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

    def _prepare(self, db, service_id, start, quantity):
        if type(quantity) is not int or not 1 <= quantity <= 100:
            raise BookingError("Quantity must be between 1 and 100.")
        business = db.execute("SELECT value FROM settings WHERE key='business'").fetchone()
        if not business:
            raise BookingError("Complete business setup first.")
        profile = json.loads(business[0])
        service = db.execute("SELECT * FROM services WHERE id=?", (service_id,)).fetchone()
        if not service:
            raise BookingError("Select an existing service.")
        if profile["industry"] == "dental_clinic" and quantity != 1:
            raise BookingError("Please make one appointment per patient.")
        start_stamp, end_stamp = self._window(profile, start, service["duration"])
        allocated = []
        for kind, count in json.loads(service["requirements"]).items():
            available = db.execute("""SELECT id, name FROM resources r WHERE kind=? AND NOT EXISTS (
                SELECT 1 FROM allocations a JOIN bookings b ON b.id=a.booking_id
                WHERE a.resource_id=r.id AND b.status IN ('confirmed', 'pending')
                AND b.start < ? AND b.end > ?) ORDER BY r.id LIMIT ?""",
                                   (kind, end_stamp, start_stamp, count * quantity)).fetchall()
            if len(available) < count * quantity:
                raise BookingError("Not enough available %s resources at that time. Please choose another time." % kind)
            allocated.extend(available)
        return dict(service), start_stamp, end_stamp, allocated

    def availability(self, service_id, start, quantity=1):
        with self.store.connect() as db:
            service, begin, end, allocated = self._prepare(db, service_id, start, quantity)
            return {"service": service["name"], "start": begin, "end": end,
                    "resources": [r["name"] for r in allocated], "approval_required": bool(service["approval_required"])}

    def reserve(self, service_id, start, customer, phone, quantity=1, request_id=None):
        if not isinstance(customer, str) or not customer.strip() or len(customer) > 200:
            raise BookingError("Customer name is required (maximum 200 characters).")
        phone = phone_number(phone)
        request_id = request_id or str(uuid.uuid4())
        # Lock before checking capacity: two connections cannot take the same resource.
        with self.store.connect(write=True) as db:
            existing = db.execute("SELECT * FROM bookings WHERE request_id=?", (request_id,)).fetchone()
            if existing:
                return dict(existing)
            service, begin, end, allocated = self._prepare(db, service_id, start, quantity)
            booking_id = str(uuid.uuid4())
            status = "pending" if service["approval_required"] else "confirmed"
            db.execute("INSERT INTO bookings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (booking_id, request_id, service_id, customer.strip(), phone, begin, end, quantity, status))
            db.executemany("INSERT INTO allocations VALUES (?, ?)", [(booking_id, r["id"]) for r in allocated])
            return dict(db.execute("SELECT * FROM bookings WHERE id=?", (booking_id,)).fetchone())

    def set_status(self, booking_id, status):
        if status not in ("confirmed", "cancelled"):
            raise BookingError("Invalid booking status.")
        with self.store.connect(write=True) as db:
            row = db.execute("SELECT status FROM bookings WHERE id=?", (booking_id,)).fetchone()
            if not row or row[0] == "cancelled":
                raise BookingError("This reservation is missing or already cancelled.")
            db.execute("UPDATE bookings SET status=? WHERE id=?", (status, booking_id))

    def list_bookings(self):
        return self.store.rows("""SELECT b.*, s.name AS service,
            (SELECT group_concat(r.name, ', ') FROM allocations a JOIN resources r ON r.id=a.resource_id
             WHERE a.booking_id=b.id) AS resources
            FROM bookings b JOIN services s ON s.id=b.service_id ORDER BY b.start DESC""")
