package app.frontina.companion

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.IBinder
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class BridgeService : Service() {
    private val executor = Executors.newSingleThreadScheduledExecutor()
    private val prefs by lazy { getSharedPreferences("frontina", Context.MODE_PRIVATE) }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("bridge", "Desktop connection", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val notification = Notification.Builder(this, "bridge")
            .setContentTitle("Frontina companion is running")
            .setContentText("Open to inspect the connection or stop call handling.")
            .setSmallIcon(android.R.drawable.sym_action_chat).setContentIntent(open).setOngoing(true).build()
        startForeground(1, notification)
        executor.scheduleWithFixedDelay({ sync() }, 0, 3, TimeUnit.SECONDS)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_NOT_STICKY

    private fun request(path: String, payload: JSONObject? = null): JSONObject {
        val connection = URL("http://127.0.0.1:8766$path").openConnection() as HttpURLConnection
        connection.connectTimeout = 5000
        connection.readTimeout = 5000
        connection.instanceFollowRedirects = false
        connection.setRequestProperty("Authorization", "Bearer " + prefs.getString("token", ""))
        try {
            if (payload != null) {
                connection.requestMethod = "POST"
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json")
                connection.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
            }
            check(connection.responseCode == 200) { "Desktop returned ${connection.responseCode}" }
            return connection.inputStream.bufferedReader().use { JSONObject(it.readText()) }
        } finally { connection.disconnect() }
    }

    private fun sync() {
        if (!prefs.getBoolean("capture", false)) return
        try {
            val config = request("/v1/config")
            prefs.edit().putString("greeting", config.getString("greeting"))
                .putBoolean("live_enabled", config.getBoolean("live_enabled"))
                .putLong("last_sync", System.currentTimeMillis()).putString("connection", "Connected to " + config.getString("business_name")).apply()
            LocalStore(this).use { store ->
                for (event in store.events()) {
                    request("/v1/events", event)
                    store.removeEvent(event.getString("id"))
                }
                val outgoing = request("/v1/outbox").getJSONArray("messages")
                for (index in 0 until outgoing.length()) {
                    if (!prefs.getBoolean("capture", false)) break
                    val message = outgoing.getJSONObject(index)
                    if (message.getLong("expires") < System.currentTimeMillis() / 1000) continue
                    val id = message.getString("id")
                    SmsTransport.send(this, id, message.getString("phone"), message.getString("body"))
                    store.status(id)?.let {
                        request("/v1/receipts", it)
                        store.acknowledgeReceipt(it)
                    }
                }
                // Repeating receipts is safe and preserves later multipart delivery updates.
                for (receipt in store.receipts()) {
                    request("/v1/receipts", receipt)
                    store.acknowledgeReceipt(receipt)
                }
            }
        } catch (error: Exception) {
            prefs.edit().putString("connection", "Disconnected: check USB, desktop bridge and pairing token.")
                .putBoolean("live_enabled", false).apply()
        }
    }

    override fun onDestroy() {
        prefs.edit().putBoolean("live_enabled", false).putLong("last_sync", 0).apply()
        executor.shutdownNow()
        super.onDestroy()
    }
}
