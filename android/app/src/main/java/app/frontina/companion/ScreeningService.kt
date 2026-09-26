package app.frontina.companion

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.telecom.Call
import android.telecom.CallScreeningService
import java.util.UUID

class ScreeningService : CallScreeningService() {
    override fun onScreenCall(callDetails: Call.Details) {
        if (callDetails.callDirection != Call.Details.DIRECTION_INCOMING) return
        val prefs = getSharedPreferences("frontina", Context.MODE_PRIVATE)
        val phone = callDetails.handle?.schemeSpecificPart ?: ""
        val greeting = prefs.getString("greeting", "") ?: ""
        val connectionHealthy = System.currentTimeMillis() - prefs.getLong("last_sync", 0) < 60_000
        val reject = prefs.getBoolean("reject_calls", false) && prefs.getBoolean("capture", false) &&
            prefs.getBoolean("live_enabled", false) && connectionHealthy && greeting.isNotBlank() &&
            phone.matches(Regex("\\+?[0-9]{7,15}")) &&
            checkSelfPermission(Manifest.permission.SEND_SMS) == PackageManager.PERMISSION_GRANTED
        // Respond immediately; no network, model inference or database access on the screening path.
        respondToCall(callDetails, CallResponse.Builder().setDisallowCall(reject).setRejectCall(reject).build())
        if (reject) {
            LocalStore(this).use { store ->
                if (store.claimGreeting(phone)) SmsTransport.send(this, "greeting:" + UUID.randomUUID(), phone, greeting)
            }
        }
    }
}
