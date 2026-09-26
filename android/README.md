# Android companion prototype

Native Kotlin app; minimum Android 10 / API 29, target Android 16 / API 36.
First physical test target: Samsung Galaxy A25, Android 16. This is source code,
not a claim of tested device support.

## Build

Requires JDK 17, Gradle 8.11.1, SDK platform 36 and build-tools 35.0.0.
Android Gradle Plugin 8.10.1 supports this toolchain. No Gradle wrapper is checked
in yet; use an installed Gradle 8.11.1 or generate a wrapper with it.

Open this `android` directory in Android Studio, choose JDK 17 and Gradle 8.11.1,
and install the requested SDK components. Alternatively, from the repository root:

```sh
gradle -p android assembleDebug lintDebug
```

Output: `android/app/build/outputs/apk/debug/app-debug.apk`.
The CI workflow also builds this artifact when run on GitHub.

## Pair the test phone

1. Use a dedicated test SIM and synthetic customer data. Install through Android
   Studio or `adb install -r android/app/build/outputs/apk/debug/app-debug.apk`.
2. Connect the A25 with a USB data cable, enable USB debugging and authorize the
   computer. Check that `adb devices` lists the phone as `device`.
3. Complete desktop Business setup. Set the greeting and a staffed contact route.
   Select an installed local Ollama model.
4. In desktop Settings, start the bridge and copy its pairing token.
5. Run `adb reverse tcp:8766 tcp:8766`. Repeat after reconnecting/rebooting if the
   mapping disappears. No public port or internet tunnel is needed.
6. Open Frontina Companion. Paste the token, grant SMS/notification permissions,
   and choose Frontina for call screening. Contacts permission is optional;
   Android requires it to screen saved contacts as well as unknown callers.
7. Set the default SMS SIM in Android settings. Independent business lines on both
   SIM slots are not supported in this prototype.
8. Start the phone connection. Both screens should show a connection.
9. On Samsung, exclude Frontina from Sleeping/Deep sleeping apps and configure
   applicable battery settings. Keep the phone powered during testing.
10. Enable desktop live mode and phone call rejection. Call from another phone with
    a visible number.

The companion is not a default SMS inbox. Android's normal messaging app remains.
SMS permissions may be restricted by Android/installer policy, especially for
sideloaded builds. If permission is refused or unavailable, inspect the installation
and permission state; do not assume compatibility. Call rejection alone does not
prove SMS works. Google Play distribution needs separate permission-policy review.

## Behavior

- Rejection defaults off. Starting the bridge does not enable it.
- Screening requires a usable number, saved greeting, SMS permission, active capture,
  desktop live mode and a sync within 60 seconds.
- The screening response precedes database/modem work. Rejection and SMS sending
  are separate operations: rejection can succeed while SMS fails.
- Greeting cooldown: 15 minutes per caller, including failed attempts.
- Incoming multipart SMS is joined and persisted until the desktop accepts it.
- Outgoing SMS is claimed before sending. Repeated commands return stored status.
  Uncertain, failed or partially sent messages are not retried blindly.
- Multipart delivery is reported only after successful reports for every part.
  Carrier reports may be unavailable; `sent` is not `delivered`.
- The `remoteMessaging` foreground service has an ongoing notification. Restart
  the connection manually after reboot.
- Disconnecting allows calls on the next failed sync or after the freshness timeout.
  Stop disables capture/rejection. Submitted SMS cannot be recalled.
- Changing to another desktop database requires clearing app data and pairing again;
  inspect any unsent/uncertain messages first.

## Verification still needed

The initial development machine lacked the Android SDK/JDK. Compilation, lint,
permissions, background longevity and physical call/SMS behavior remain unverified.
Follow [the acceptance test](../docs/a25-test-plan.md) before classifying the A25
or a cheaper model as supported.
