# Frontina

A local desktop receptionist for reservation-based businesses, built with Python,
SQLite, a local Ollama model, and an Android SIM companion. Initial templates cover
internet cafés and dental clinics. This is a development prototype, not a finished
commercial or clinical product.

## Implemented

- PySide6 (Qt) desktop interface for Windows and macOS, with smooth rendered controls,
  automatically sized buttons, and searchable tables; no cloud backend or online registration.
- Business setup with timezone, weekly hours, contact information, approved FAQs,
  introductory SMS and staff handoff message.
- Configurable services, durations, resource requirements and staff approval.
- SQLite reservations with transaction-protected resource allocation, cancellation,
  approval, and idempotent booking requests. Pending requests hold capacity.
- Café template: computers. Dental template: dentist **and** chair; staff approval
  enabled by default. Resources of the same kind are interchangeable in this version.
- Local Ollama integration with structured responses and explicit `CONFIRM` before
  a live booking is created. Availability is checked again at confirmation.
- Authenticated, loopback-only Android bridge with persistent queues, event
  deduplication, expiration and SMS status tracking.
- Native Kotlin Android prototype for call screening, SIM SMS, greeting cooldowns,
  incoming-message buffering, and USB communication through ADB.

## Run the desktop

Use a current Python from [python.org](https://www.python.org/downloads/), preferably
Python 3.12 or newer. Installing the project also installs PySide6 and Windows
timezone data. Tcl/Tk is no longer required. If upgrading an existing checkout,
rerun the editable install below before launching.

macOS:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m frontina --check
.venv/bin/python -m frontina
```

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
.venv\Scripts\python.exe -m frontina --check
.venv\Scripts\python.exe -m frontina
```

For an isolated test business, pass `--db /path/to/test.sqlite3`. Default data lives
in `~/Library/Application Support/Frontina` on macOS or `%LOCALAPPDATA%\Frontina`
on Windows. Each business uses a separate database. Industry cannot change after setup.

1. Save your business in **Business**. Review starter resources and services.
2. Add bookable devices in **Devices** as needed.
3. Use **Reservations** to create, approve or cancel reservations without AI.
4. Install and run [Ollama](https://ollama.com/) separately. Download a local model
   suitable for your computer with structured-output support. No model is downloaded
   or selected automatically.
5. In **Settings**, list installed models, enter a model name, and save it.
6. When ready for device testing, follow [Android setup](android/README.md).

Live mode is off on each desktop launch. Starting the bridge alone does not enable
real replies.

Local replies can take longer on CPU-only computers, especially while loading a
model. Local model requests can wait up to three minutes for a response.
For Qwen3 models, Frontina disables additional thinking and limits response length
to reduce latency. Connection failures, slow responses and missing models have
different error messages. A timeout does not mean you need to reinstall Ollama.

## Design

```text
Android phone + SIM
  ├─ CallScreeningService → reject eligible call → fixed introductory SMS
  ├─ SMS receiver → persistent phone queue
  └─ Foreground messaging service ↔ USB / ADB reverse ↔ Python bridge
                                                        ├─ SQLite queues/history
                                                        ├─ Ollama planner
                                                        └─ booking engine
```

The AI has no SQL access. Python validates proposed service, quantity, time, hours,
and resource capacity. A proposal lasts ten minutes without reserving capacity.
`CONFIRM` checks availability inside a SQLite write transaction. Clinic services
initially produce pending requests for staff review.

The phone uses a cached greeting and makes its call decision without waiting for
Python or Ollama. This prototype intercepts calls only while desktop live mode,
the phone's rejection switch, and a recent bridge connection are all active. On a
connection failure it allows calls. There can be a short stale-state window until
the next check. Introductory SMS is limited to one attempt per caller every 15 minutes.
Hidden caller IDs cannot be texted.

Incoming SMS has a stable event ID; repeated forwarding does not rerun the conversation.
Outgoing messages are durably claimed on the phone before a modem send. There is no
exactly-once delivery guarantee across a modem call and a database write: uncertain
sends require human review, preferring a possible missed reply over duplicate SMS.
Events interrupted during processing are marked for review on restart.

See the [bridge protocol](docs/bridge-protocol.md) and
[A25 acceptance test](docs/a25-test-plan.md).

## Checks

```sh
python -B -m unittest discover -s tests -v
```

Tests use temporary databases, fake model responses, and an authenticated loopback
HTTP server. They do not send real SMS or contact Ollama. They cover concurrent
bookings, multi-resource appointments, hours, daylight-saving ambiguity, confirmation,
preview isolation, deduplication, expiration, authentication and crash recovery.
HTTP tests need permission to bind a temporary local port. Desktop regression tests
use Qt’s offscreen platform with temporary data; they check control sizing, form
workflows, unsaved changes, phone search, daylight-saving choices, and background model discovery.

GitHub Actions is configured to run Python tests on Windows, macOS and Linux and
build/lint the Android debug APK. These remote checks have not yet run.

## Current boundaries

- No verified Android hardware compatibility yet. The first target is Samsung A25
  on Android 16. Android 10 is a source-level minimum, not a compatibility claim.
- No prebuilt APK or committed Gradle wrapper yet. Android source requires the SDK/JDK.
- Python and headless Qt desktop tests run locally. Desktop appearance still needs
  checks on each target OS/display scale; Android compilation and physical calls/SMS
  need the Android toolchain and phone.
- No Ollama model has been evaluated for customer conversations. Dental prompts
  request administrative-only answers; this is not a validated medical-content safeguard.
  Use synthetic test data.
- Staff-specific schedules/skills, holidays, buffers, flexible café session lengths,
  existing clinic calendars, reminders, automated rescheduling/cancellation, catalog
  editing/deactivation and installation packages are future work.
- Staff approval/cancellation changes the local calendar only; staff must notify the
  customer. Handoff gives configured contact instructions, without notifying an employee.
- Changing settings does not reschedule existing bookings. Overnight hours are unsupported.
- One dedicated phone per database. Multiple phones or unrelated personal SMS are out of scope.
- Customer messages and details are **not encrypted at rest**. Backups, access controls,
  retention/deletion, licensing and clinical privacy requirements need implementation
  before production use. Ordinary SMS is not an encrypted patient portal.
- Permissions, manufacturer background behavior, SIM settings and carrier conditions
  determine call/SMS behavior. Instant delivery is not guaranteed.

## Reference APIs

- [Android call screening](https://developer.android.com/reference/android/telecom/CallScreeningService)
- [Android SMS](https://developer.android.com/reference/android/telephony/SmsManager)
- [Foreground services](https://developer.android.com/develop/background-work/services/fgs/service-types)
- [Ollama chat and structured outputs](https://docs.ollama.com/api/chat)
