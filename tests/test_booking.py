from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from frontina.booking import BookingError, BookingService
from frontina.storage import Store


def profile(industry="internet_cafe"):
    return {"name": "Test Business", "industry": industry, "timezone": "Europe/Skopje",
            "hours": {str(i): ["09:00", "18:00"] for i in range(5)},
            "greeting": "Hi, this is our virtual receptionist. Please text to book.",
            "handoff": "Please contact our staffed reception desk."}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "test.sqlite3")
        self.booking = BookingService(self.store, clock=lambda: datetime(2029, 1, 1, tzinfo=timezone.utc))
        self.booking.save_profile(profile())


class BookingTests(Fixture):
    def reserve(self, start="2030-01-07T10:00", **kwargs):
        return self.booking.reserve(1, start, "Test Customer", "+38970123456", **kwargs)

    def test_capacity_and_adjacent_slots(self):
        self.reserve(quantity=2)
        with self.assertRaises(BookingError):
            self.reserve("2030-01-07T10:30")
        self.assertEqual(self.reserve("2030-01-07T11:00")["status"], "confirmed")

    def test_cancellation_releases_capacity(self):
        first = self.reserve(quantity=2)
        self.booking.set_status(first["id"], "cancelled")
        self.reserve(quantity=2)
        with self.assertRaises(BookingError):
            self.booking.set_status(first["id"], "confirmed")

    def test_concurrent_reservations_cannot_double_book(self):
        def attempt(_):
            try:
                self.reserve(quantity=2)
                return True
            except BookingError:
                return False
        with ThreadPoolExecutor(max_workers=5) as pool:
            self.assertEqual(sum(pool.map(attempt, range(5))), 1)

    def test_idempotent_booking_request(self):
        first = self.reserve(quantity=2, request_id="same-request")
        second = self.reserve(quantity=2, request_id="same-request")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.booking.list_bookings()), 1)

    def test_closed_hours_past_and_invalid_quantity(self):
        for start in ("2028-01-01T10:00", "2030-01-06T10:00", "2030-01-07T08:59", "2030-01-07T17:30"):
            with self.subTest(start=start), self.assertRaises(BookingError):
                self.reserve(start)
        for quantity in (0, -1, 101, True, 1.5):
            with self.subTest(quantity=quantity), self.assertRaises(BookingError):
                self.reserve(quantity=quantity)

    def test_timezone_offsets_represent_same_slot(self):
        self.reserve("2030-01-07T10:00+01:00", quantity=2)
        with self.assertRaises(BookingError):
            self.reserve("2030-01-07T09:00+00:00")

    def test_daylight_saving_ambiguity_requires_offset(self):
        data = profile()
        data["hours"] = {str(i): ["00:00", "23:59"] for i in range(7)}
        self.booking.save_profile(data)
        for start in ("2030-03-31T02:30", "2030-10-27T02:30"):
            with self.subTest(start=start), self.assertRaisesRegex(BookingError, "daylight saving"):
                self.reserve(start)

    def test_profile_update_does_not_duplicate_catalog(self):
        self.booking.save_profile(profile())
        self.assertEqual(len(self.booking.resources()), 2)
        self.assertEqual(len(self.booking.services()), 1)
        with self.assertRaises(BookingError):
            self.booking.save_profile(profile("dental_clinic"))

    def test_invalid_profile_rolls_back(self):
        data = profile()
        data["hours"] = {"0": ["18:00", "09:00"]}
        with self.assertRaises(BookingError):
            self.booking.save_profile(data)
        self.assertEqual(self.store.get("business")["hours"]["0"], ["09:00", "18:00"])

    def test_catalog_requirements(self):
        with self.assertRaises(BookingError):
            self.booking.add_service("Bad", 30, {"unknown": 1})
        with self.assertRaises(BookingError):
            self.booking.add_service("Bad", 30, {"computer": -1})
        self.booking.add_resource("Computer 3", "computer")
        self.reserve(quantity=3)

    def test_database_survives_reopen(self):
        first = self.reserve()
        reopened = BookingService(Store(self.store.path))
        self.assertEqual(reopened.list_bookings()[0]["id"], first["id"])


class DentalTests(unittest.TestCase):
    def test_pending_reservation_allocates_dentist_and_chair(self):
        with tempfile.TemporaryDirectory() as temp:
            service = BookingService(Store(Path(temp) / "dental.sqlite3"),
                                     clock=lambda: datetime(2029, 1, 1, tzinfo=timezone.utc))
            service.save_profile(profile("dental_clinic"))
            service.add_resource("Dentist 2", "dentist")
            result = service.reserve(1, "2030-01-07T10:00", "Test Patient", "+38970123456")
            self.assertEqual(result["status"], "pending")
            # Second dentist cannot book the same chair, even while first appointment is pending.
            with self.assertRaisesRegex(BookingError, "chair"):
                service.reserve(1, "2030-01-07T10:00", "Other Patient", "+38970123457")
            service.set_status(result["id"], "confirmed")
            self.assertEqual(service.list_bookings()[0]["status"], "confirmed")
            with self.assertRaises(BookingError):
                service.reserve(1, "2030-01-07T11:00", "Group", "+38970123457", quantity=2)
