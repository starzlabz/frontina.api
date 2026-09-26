import json
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import Mock

from frontina.bridge import Bridge
from frontina.ollama import OllamaError
from tests.test_booking import Fixture


class BridgeTests(Fixture):
    def setUp(self):
        super().setUp()
        self.agent = Mock()
        self.agent.respond.return_value = "Hello from the virtual receptionist."
        self.bridge = Bridge(self.store, self.agent, port=0)
        self.event = {"id": "test-event", "type": "sms_received", "phone": "+38970123456", "body": "Hello"}

    def test_duplicate_incoming_events_produce_one_reply(self):
        self.store.set("live_enabled", True)
        for _ in range(2):
            self.bridge.handle("POST", "/v1/events", dict(self.event))
        self.assertTrue(self.bridge.process_one())
        self.assertFalse(self.bridge.process_one())
        self.agent.respond.assert_called_once()
        self.assertEqual(len(self.store.rows("SELECT * FROM outbox")), 1)

    def test_live_mode_is_required(self):
        self.bridge.handle("POST", "/v1/events", dict(self.event))
        self.assertFalse(self.bridge.process_one())
        self.assertEqual(self.bridge.handle("GET", "/v1/outbox", None)[1]["messages"], [])

    def test_failure_requires_review_and_is_not_replayed(self):
        self.store.set("live_enabled", True)
        self.agent.respond.side_effect = OllamaError("Unavailable")
        self.bridge.handle("POST", "/v1/events", dict(self.event))
        self.bridge.process_one()
        self.assertEqual(self.store.rows("SELECT status FROM events")[0]["status"], "needs_review")
        self.assertFalse(self.bridge.process_one())
        self.assertFalse(self.store.rows("SELECT * FROM outbox"))

    def test_old_phone_events_are_not_processed(self):
        self.store.set("live_enabled", True)
        self.event["received_at"] = int(time.time()) - 7200
        self.bridge.handle("POST", "/v1/events", self.event)
        self.bridge.process_one()
        self.agent.respond.assert_not_called()
        self.assertEqual(self.store.rows("SELECT status FROM events")[0]["status"], "needs_review")

    def test_receipts_do_not_regress_and_uncertain_sends_not_offered(self):
        self.store.set("live_enabled", True)
        self.bridge.handle("POST", "/v1/events", dict(self.event))
        self.bridge.process_one()
        self.assertEqual(len(self.bridge.handle("GET", "/v1/outbox", None)[1]["messages"]), 1)
        for status in ("submitted", "delivered", "sent"):
            self.bridge.handle("POST", "/v1/receipts", {"id": self.event["id"], "status": status})
        self.assertEqual(self.store.rows("SELECT status FROM outbox")[0]["status"], "delivered")
        self.assertFalse(self.bridge.handle("GET", "/v1/outbox", None)[1]["messages"])

    def test_expired_outgoing_not_offered(self):
        self.store.set("live_enabled", True)
        self.bridge.handle("POST", "/v1/events", dict(self.event))
        self.bridge.process_one()
        with self.store.connect(write=True) as db:
            db.execute("UPDATE outbox SET expires=0")
        self.assertFalse(self.bridge.handle("GET", "/v1/outbox", None)[1]["messages"])

    def test_http_authentication_validation_and_loopback_binding(self):
        self.bridge.start()
        self.addCleanup(self.bridge.stop)
        base = "http://127.0.0.1:%s" % self.bridge.port
        with self.assertRaises(HTTPError) as error:
            urlopen(base + "/v1/config", timeout=3)
        self.assertEqual(error.exception.code, 401)
        headers = {"Authorization": "Bearer " + self.store.get("bridge_token"), "Content-Type": "application/json"}
        with urlopen(Request(base + "/v1/config", headers=headers), timeout=3) as response:
            self.assertEqual(json.load(response)["business_name"], "Test Business")
        for payload, code in ((self.event, 200), ({"id": "bad"}, 400)):
            request = Request(base + "/v1/events", data=json.dumps(payload).encode(), headers=headers)
            if code == 200:
                with urlopen(request, timeout=3) as response:
                    self.assertTrue(json.load(response)["accepted"])
            else:
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=3)
                self.assertEqual(error.exception.code, code)

    def test_crashed_event_is_flagged_at_startup(self):
        self.bridge.handle("POST", "/v1/events", dict(self.event))
        with self.store.connect(write=True) as db:
            db.execute("UPDATE events SET status='processing'")
        self.bridge.start()
        self.addCleanup(self.bridge.stop)
        self.assertEqual(self.store.rows("SELECT status FROM events")[0]["status"], "needs_review")
