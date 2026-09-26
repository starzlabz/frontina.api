import json
from unittest.mock import Mock

from frontina.conversation import Receptionist
from frontina.ollama import OllamaClient, OllamaError
from tests.test_booking import Fixture


def booking_plan(**changes):
    result = {"intent": "booking", "reply": "", "service_id": 1,
              "start": "2030-01-07T10:00", "customer": "Test Customer", "quantity": 1}
    result.update(changes)
    return result


class ConversationTests(Fixture):
    def setUp(self):
        super().setUp()
        self.client = Mock()
        self.client.plan.return_value = booking_plan()
        self.agent = Receptionist(self.store, self.booking, lambda: self.client)
        self.phone = "+38970123456"

    def test_booking_requires_explicit_confirmation(self):
        reply = self.agent.respond(self.phone, "Book a computer for Test Customer Monday at 10", "sms")
        self.assertIn("CONFIRM", reply)
        self.assertFalse(self.booking.list_bookings())
        self.assertIn("confirmed", self.agent.respond(self.phone, "CONFIRM", "sms"))
        self.assertEqual(len(self.booking.list_bookings()), 1)
        self.agent.respond(self.phone, "CONFIRM", "sms")
        self.assertEqual(len(self.booking.list_bookings()), 1)

    def test_preview_never_creates_real_booking(self):
        self.agent.respond(self.phone, "A computer Monday at 10")
        self.assertIn("No real booking", self.agent.respond(self.phone, "CONFIRM"))
        self.assertFalse(self.booking.list_bookings())

    def test_preview_cannot_confirm_live_proposal(self):
        self.agent.respond(self.phone, "A computer Monday at 10", "sms")
        self.agent.respond(self.phone, "CONFIRM", "preview")
        self.assertFalse(self.booking.list_bookings())

    def test_capacity_rechecked_at_confirmation(self):
        self.agent.respond(self.phone, "A computer Monday at 10", "sms")
        self.booking.reserve(1, "2030-01-07T10:00", "Other", "+38970111111", quantity=2)
        self.assertIn("Not enough", self.agent.respond(self.phone, "CONFIRM", "sms"))
        self.assertEqual(len(self.booking.list_bookings()), 1)

    def test_expired_proposal_does_not_book(self):
        self.agent.respond(self.phone, "A computer Monday at 10", "sms")
        with self.store.connect(write=True) as db:
            db.execute("UPDATE proposals SET expires=0")
        self.assertIn("no current proposal", self.agent.respond(self.phone, "CONFIRM", "sms"))
        self.assertFalse(self.booking.list_bookings())

    def test_correction_invalidates_previous_proposal(self):
        self.agent.respond(self.phone, "A computer Monday at 10", "sms")
        self.client.plan.return_value = booking_plan(start=None, reply="Which day?")
        self.agent.respond(self.phone, "Actually another day", "sms")
        self.agent.respond(self.phone, "CONFIRM", "sms")
        self.assertFalse(self.booking.list_bookings())

    def test_handoff_uses_business_approved_text(self):
        self.client.plan.return_value = booking_plan(intent="handoff", reply="Invented advice")
        self.assertEqual(self.agent.respond(self.phone, "Need help"), "Please contact our staffed reception desk.")

    def test_missing_ollama_fails_without_booking(self):
        self.client.plan.side_effect = OllamaError("Unavailable")
        with self.assertRaises(OllamaError):
            self.agent.respond(self.phone, "Hello")
        self.assertFalse(self.booking.list_bookings())

    def test_invalid_model_output_rejected(self):
        client = OllamaClient("test")
        for content in ("not json", json.dumps({"intent": "booking"}), json.dumps(booking_plan(quantity=True))):
            client._request = Mock(return_value={"message": {"content": content}})
            with self.subTest(content=content), self.assertRaises(OllamaError):
                client.plan({}, [])
