# Samsung A25 / Android 16 acceptance test

Record Android build, One UI version, carrier, SIM slot, desktop OS, Python/Tk
version, model name and APK build. Use test numbers and synthetic appointments.
A passing build or emulator cannot prove cellular behavior.

## Call-to-SMS

1. Build/install, grant permissions, pair and connect USB.
2. Leave interception off: calls should ring normally.
3. Enable desktop live mode and phone interception. Call with a visible number not
   in contacts. Record rejection and greeting arrival separately, elapsed time, and
   any carrier voicemail redirection.
4. Repeat within 15 minutes: reject the call without a duplicate greeting.
5. Test saved contacts before/after granting contacts permission. Test hidden caller
   ID separately; no SMS reply is expected.
6. Lock the screen and repeat after 30 minutes idle. Repeat in a longer powered
   soak test and record service termination.
7. Disconnect USB: calls should be allowed after failed sync or freshness timeout.
   Reconnect, restore ADB mapping and verify recovery.
8. Disable live mode and stop the phone connection: calls should ring.
9. Reboot: verify that calls are not intercepted before manually restarting setup.

## Conversations and reservations

1. Send a booking request. Verify one incoming event and one reply.
2. Supply missing details, review the full proposal, then reply `CONFIRM`.
3. Verify booking and allocations. Clinic appointments should be pending with a
   dentist/chair held. Approve manually and notify the test customer yourself.
4. Fill the last available slot between proposal and confirmation. Verify an
   unavailable response and no overlapping booking.
5. Re-forward the same event ID: no duplicate reply or booking.
6. Confirm a Conversation preview proposal: no real booking or SMS.
7. Disconnect during transport, reconnect and inspect duplicate/uncertain outcomes.
8. Stop Ollama, send an SMS and verify the event is visible as needing review.
9. Test multipart messages and available carrier delivery reports. Submission must
   not be treated as delivery.
10. Test no signal, unavailable default SIM and insufficient SMS balance where
    practical. These must not be reported as successful delivery.

## Release gate

List no phone as supported until physical tests pass for that model/carrier.
Repeat on inexpensive candidates. Commercial or clinical use also needs privacy
controls, calendar integration where needed, human handoff, model evaluation,
installation/update handling and distribution review.
