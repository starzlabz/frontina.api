"""Authenticated loopback bridge. Reach from Android with adb reverse tcp:8766 tcp:8766."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import threading
import time

from .booking import BookingError, phone_number
from .ollama import OllamaError


class Bridge:
    def __init__(self, store, receptionist, port=8766):
        self.store, self.receptionist, self.port = store, receptionist, port
        self.server = None
        self.stop_event = threading.Event()
        self.last_seen = 0
        self.last_error = ""

    def start(self):
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass  # Do not write phone numbers, messages, or tokens to HTTP logs.

            def do_GET(self):
                self.dispatch("GET")

            def do_POST(self):
                self.dispatch("POST")

            def dispatch(self, method):
                try:
                    expected = "Bearer " + bridge.store.get("bridge_token")
                    if not hmac.compare_digest(self.headers.get("Authorization", ""), expected):
                        self.send_json(401, {"error": "Unauthorized"})
                        return
                    bridge.last_seen = time.time()
                    payload = None
                    if method == "POST":
                        length = int(self.headers.get("Content-Length", "0"))
                        if length < 1 or length > 32768:
                            raise ValueError("Invalid request size")
                        payload = json.loads(self.rfile.read(length))
                        if not isinstance(payload, dict):
                            raise ValueError("Expected a JSON object")
                    code, data = bridge.handle(method, self.path, payload)
                    self.send_json(code, data)
                except (ValueError, KeyError, TypeError) as exc:
                    self.send_json(400, {"error": str(exc)})
                except Exception:
                    bridge.last_error = "A bridge request failed. Check the desktop queue."
                    self.send_json(500, {"error": "Internal bridge error"})

            def setup(self):
                super().setup()
                self.connection.settimeout(10)

            def send_json(self, code, data):
                encoded = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.port = self.server.server_address[1]
        with self.store.connect(write=True) as db:
            # A crash during inference/booking may have had an effect. Never replay it blindly.
            db.execute("UPDATE events SET status='needs_review', error='Desktop stopped while processing' WHERE status='processing'")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        threading.Thread(target=self._work, daemon=True).start()

    def stop(self):
        self.stop_event.set()
        if self.server:
            self.server.shutdown()
            self.server.server_close()

    def handle(self, method, path, data):
        if method == "GET" and path == "/v1/config":
            profile = self.store.get("business", {})
            return 200, {"business_name": profile.get("name", ""),
                         "greeting": profile.get("greeting", ""),
                         "live_enabled": bool(self.store.get("live_enabled", False))}
        if method == "POST" and path == "/v1/events":
            if not isinstance(data.get("id"), str) or not 1 <= len(data["id"]) <= 120:
                raise ValueError("A stable event ID is required")
            if data.get("type") != "sms_received":
                raise ValueError("Unsupported event type")
            data["phone"] = phone_number(data.get("phone", ""))
            if not isinstance(data.get("body"), str) or not 1 <= len(data["body"]) <= 4000:
                raise ValueError("SMS body must be 1–4000 characters")
            now = int(time.time())
            received_at = data.get("received_at", now)
            if type(received_at) is not int or received_at < 0 or received_at > now + 300:
                raise ValueError("Invalid received_at timestamp; check the phone clock")
            with self.store.connect(write=True) as db:
                db.execute("INSERT OR IGNORE INTO events(id, payload, created) VALUES (?, ?, ?)",
                           (data["id"], json.dumps(data), min(received_at, now)))
            return 200, {"accepted": True}
        if method == "GET" and path == "/v1/outbox":
            if not self.store.get("live_enabled", False):
                return 200, {"messages": []}
            now = int(time.time())
            with self.store.connect(write=True) as db:
                db.execute("UPDATE outbox SET status='expired' WHERE status IN ('queued', 'offered') AND expires < ?", (now,))
                rows = [dict(r) for r in db.execute("SELECT * FROM outbox WHERE status IN ('queued', 'offered') ORDER BY created LIMIT 10")]
                db.executemany("UPDATE outbox SET status='offered' WHERE id=?", [(r["id"],) for r in rows])
            return 200, {"messages": rows}
        if method == "POST" and path == "/v1/receipts":
            if data.get("status") not in ("submitted", "sent", "delivered", "failed", "unknown"):
                raise ValueError("Invalid SMS status")
            if not isinstance(data.get("id"), str) or not isinstance(data.get("detail", ""), str):
                raise ValueError("Invalid receipt")
            with self.store.connect(write=True) as db:
                row = db.execute("SELECT status FROM outbox WHERE id=?", (data["id"],)).fetchone()
                if not row:
                    return 404, {"error": "Unknown message"}
                rank = {"queued": 0, "offered": 0, "submitted": 1, "unknown": 1, "sent": 2,
                        "failed": 3, "delivered": 4, "expired": 0}
                if rank[data["status"]] >= rank[row[0]]:
                    db.execute("UPDATE outbox SET status=?, detail=? WHERE id=?",
                               (data["status"], data.get("detail", "")[:300], data["id"]))
            return 200, {"accepted": True}
        return 404, {"error": "Not found"}

    def process_one(self):
        if not self.store.get("live_enabled", False):
            return False
        with self.store.connect(write=True) as db:
            row = db.execute("SELECT * FROM events WHERE status='queued' ORDER BY created, rowid LIMIT 1").fetchone()
            if not row:
                return False
            db.execute("UPDATE events SET status='processing' WHERE id=?", (row["id"],))
        payload = json.loads(row["payload"])
        try:
            if int(time.time()) - row["created"] > 3600:
                raise BookingError("Incoming message is over an hour old; staff review required.")
            reply = self.receptionist.respond(payload["phone"], payload["body"], channel="sms")
            now = int(time.time())
            with self.store.connect(write=True) as db:
                db.execute("INSERT OR IGNORE INTO outbox(id, phone, body, created, expires) VALUES (?, ?, ?, ?, ?)",
                           (row["id"], payload["phone"], reply, now, now + 600))
                db.execute("UPDATE events SET status='done' WHERE id=?", (row["id"],))
        except Exception as exc:
            error = str(exc) if isinstance(exc, (BookingError, OllamaError)) else "Processing failed; staff review required."
            with self.store.connect(write=True) as db:
                db.execute("UPDATE events SET status='needs_review', error=? WHERE id=?", (error, row["id"]))
        return True

    def _work(self):
        while not self.stop_event.is_set():
            try:
                if not self.process_one():
                    self.stop_event.wait(1)
            except Exception:
                self.last_error = "Queue processing failed; check database access."
                self.stop_event.wait(5)
