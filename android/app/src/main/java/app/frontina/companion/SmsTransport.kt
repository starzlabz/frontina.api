package app.frontina.companion

import android.Manifest
import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Telephony
import android.telephony.SmsManager
import android.telephony.SmsMessage
import org.json.JSONObject
import java.security.MessageDigest

object SmsTransport {
    @Suppress("DEPRECATION")
    fun send(context: Context, id: String, phone: String, body: String) {
        LocalStore(context).use { store ->
            if (store.status(id) != null) return
            val manager = SmsManager.getDefault() // Configure the default SMS SIM in Android settings.
            val parts = manager.divideMessage(body)
            if (!store.claimSend(id, parts.size)) return
            try {
                check(context.checkSelfPermission(Manifest.permission.SEND_SMS) == PackageManager.PERMISSION_GRANTED) { "SMS permission missing" }
                fun callbacks(kind: String) = ArrayList(parts.indices.map { index ->
                    val intent = Intent(context, SmsResultReceiver::class.java)
                        .setData(Uri.parse("frontina://sms/$id/$kind/$index"))
                        .putExtra("id", id).putExtra("part", index).putExtra("kind", kind)
                    // Delivery reports need the system to attach the status-report PDU.
                    val mutability = if (kind == "delivered") {
                        if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
                    } else PendingIntent.FLAG_IMMUTABLE
                    PendingIntent.getBroadcast(context, 0, intent, PendingIntent.FLAG_UPDATE_CURRENT or mutability)
                })
                // Set submitted before the call: callbacks can race with this method returning.
                store.update(id, "submitted")
                manager.sendMultipartTextMessage(phone, null, parts, callbacks("sent"), callbacks("delivered"))
            } catch (error: Exception) {
                store.update(id, "failed", error.javaClass.simpleName + ": check permissions, SIM and mobile service.")
            }
        }
    }
}

class SmsResultReceiver : BroadcastReceiver() {
    @Suppress("DEPRECATION")
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getStringExtra("id") ?: return
        val kind = intent.getStringExtra("kind") ?: return
        val ok = if (kind == "delivered") {
            val pdu = intent.getByteArrayExtra("pdu") ?: return
            val format = intent.getStringExtra("format")
            val report = if (format == null) SmsMessage.createFromPdu(pdu) else SmsMessage.createFromPdu(pdu, format)
            val reportStatus = report?.status ?: return
            // GSM TP-Status 0 means received. Temporary reports do not prove delivery.
            if (reportStatus != 0 && reportStatus < 64) return
            reportStatus == 0
        } else resultCode == Activity.RESULT_OK
        LocalStore(context).use { it.result(id, intent.getIntExtra("part", 0), kind, ok) }
    }
}

class IncomingSmsReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
        val prefs = context.getSharedPreferences("frontina", Context.MODE_PRIVATE)
        if (!prefs.getBoolean("capture", false)) return
        val messages = Telephony.Sms.Intents.getMessagesFromIntent(intent)
        if (messages.isEmpty()) return
        val phone = messages.first().originatingAddress ?: return
        if (!phone.matches(Regex("\\+?[0-9]{7,15}"))) return
        val body = messages.joinToString("") { it.messageBody ?: "" }
        if (body.isBlank() || body.length > 4000) return
        val stamp = messages.first().timestampMillis
        val bytes = MessageDigest.getInstance("SHA-256").digest("$phone|$stamp|$body".toByteArray())
        val id = bytes.joinToString("") { "%02x".format(it.toInt() and 0xff) }
        val event = JSONObject().put("id", id).put("type", "sms_received").put("phone", phone)
            .put("body", body).put("received_at", System.currentTimeMillis() / 1000)
        LocalStore(context).use { it.enqueue(event) }
    }
}
