# Local phone bridge v1

Python listens only on `127.0.0.1:8766`. Android reaches it through
`adb reverse tcp:8766 tcp:8766`. All requests require
`Authorization: Bearer <pairing-token>`. Tokens are created per SQLite database and
shown in desktop Settings. Do not expose this development server to a LAN or the
internet. POST bodies are JSON limited to 32 KiB.

## GET /v1/config

Returns `business_name`, `greeting`, and `live_enabled`. The phone caches these.
A recent successful sync is required before intercepting calls.

## POST /v1/events

```json
{
  "id": "stable-phone-event-id",
  "type": "sms_received",
  "phone": "+38970123456",
  "body": "Can I book tomorrow?",
  "received_at": 1915000000
}
```

Send the actual receipt time in Unix seconds; the example timestamp is illustrative.
Future times beyond five minutes are rejected. Enable automatic phone date/time.
Repeated IDs are accepted without processing again. A successful response means
durably queued, not answered. Events older than an hour are held for staff review.

Live processing is opt-in and serial. Failure sets `needs_review`. Interrupted
processing also sets `needs_review` on restart; booking side effects may already
have happened, so the event is not automatically replayed.

## GET /v1/outbox

Returns `{"messages": [...]}` with at most ten messages. Each includes `id`,
`phone`, `body`, `created` and `expires`. Offered messages may reappear until receipt.
The phone must persistently deduplicate before submitting SMS. Messages expire after
ten minutes. Disabled live mode returns an empty list.

## POST /v1/receipts

```json
{"id": "stable-phone-event-id", "status": "sent", "detail": ""}
```

Statuses: `submitted`, `sent`, `delivered`, `failed`, `unknown`. Submission means
handed to the SMS API. Multipart messages need all parts to reach a claimed status.
Late lower-priority receipts do not regress final delivery. Unknown IDs return 404.

Uncertain sends are withheld from automatic offers. Staff must inspect both ends
before deciding to resend. Modem API calls cannot guarantee exactly-once delivery.

## Errors

- `400`: invalid payload
- `401`: missing/incorrect token
- `404`: unknown endpoint or outgoing message
- `500`: internal failure; phone retains the item and retries transport later

Only one dedicated phone is supported. A local process running as the same OS user
can read the token/database; this prototype does not isolate that account.
