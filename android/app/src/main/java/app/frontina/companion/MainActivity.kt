package app.frontina.companion

import android.Manifest
import android.app.Activity
import android.app.role.RoleManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.text.InputType
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast

class MainActivity : Activity() {
    private val prefs by lazy { getSharedPreferences("frontina", Context.MODE_PRIVATE) }
    private val handler = Handler(Looper.getMainLooper())
    private lateinit var status: TextView
    private val refresh = object : Runnable {
        override fun run() {
            val role = getSystemService(RoleManager::class.java).isRoleHeld(RoleManager.ROLE_CALL_SCREENING)
            val sms = checkSelfPermission(Manifest.permission.SEND_SMS) == PackageManager.PERMISSION_GRANTED
            status.text = "${prefs.getString("connection", "Not connected")}\nCall-screening role: $role\nSMS permission: $sms\nDesktop live replies: ${prefs.getBoolean("live_enabled", false)}"
            handler.postDelayed(this, 2000)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val content = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(36, 60, 36, 36) }
        setContentView(ScrollView(this).apply { addView(content) })
        content.setOnApplyWindowInsetsListener { view, insets ->
            val bars = if (Build.VERSION.SDK_INT >= 30) insets.getInsets(android.view.WindowInsets.Type.systemBars()) else null
            if (bars != null) view.setPadding(36 + bars.left, 24 + bars.top, 36 + bars.right, 24 + bars.bottom)
            insets
        }
        fun text(value: String, size: Float = 16f) = TextView(this).apply { text = value; textSize = size; setPadding(0, 14, 0, 14); content.addView(this) }
        fun button(label: String, action: () -> Unit) { content.addView(Button(this).apply { text = label; setOnClickListener { action() } }) }
        text("Frontina Companion", 26f)
        text("Development prototype · use a dedicated test SIM. This phone sends messages through its mobile plan.")
        status = text("")
        text("Pairing token from desktop Settings")
        val token = EditText(this).apply {
            setSingleLine(true)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            setText(prefs.getString("token", ""))
        }
        content.addView(token)
        button("1. Grant SMS and notification permissions") {
            val permissions = mutableListOf(Manifest.permission.SEND_SMS, Manifest.permission.RECEIVE_SMS)
            if (Build.VERSION.SDK_INT >= 33) permissions.add(Manifest.permission.POST_NOTIFICATIONS)
            requestPermissions(permissions.toTypedArray(), 1)
        }
        button("2. Choose Frontina for call screening") {
            val roles = getSystemService(RoleManager::class.java)
            if (roles.isRoleAvailable(RoleManager.ROLE_CALL_SCREENING)) startActivityForResult(roles.createRequestRoleIntent(RoleManager.ROLE_CALL_SCREENING), 2)
        }
        button("Optional: also screen calls from contacts") { requestPermissions(arrayOf(Manifest.permission.READ_CONTACTS), 3) }
        val reject = Switch(this).apply {
            text = "Reject calls and send introductory SMS"
            isChecked = prefs.getBoolean("reject_calls", false)
            setOnCheckedChangeListener { _, checked -> prefs.edit().putBoolean("reject_calls", checked).apply() }
        }
        content.addView(reject)
        button("3. Save token and start connection") {
            if (token.text.toString().trim().length < 20) {
                Toast.makeText(this, "Paste the desktop pairing token first.", Toast.LENGTH_LONG).show()
            } else if (checkSelfPermission(Manifest.permission.SEND_SMS) != PackageManager.PERMISSION_GRANTED ||
                checkSelfPermission(Manifest.permission.RECEIVE_SMS) != PackageManager.PERMISSION_GRANTED) {
                Toast.makeText(this, "Grant SMS permissions before starting.", Toast.LENGTH_LONG).show()
            } else {
                prefs.edit().putString("token", token.text.toString().trim()).putBoolean("capture", true).commit()
                startForegroundService(Intent(this, BridgeService::class.java))
            }
        }
        button("Stop connection and call rejection") {
            prefs.edit().putBoolean("capture", false).putBoolean("reject_calls", false).putBoolean("live_enabled", false)
                .putString("connection", "Stopped").commit()
            reject.isChecked = false
            stopService(Intent(this, BridgeService::class.java))
        }
        button("Open app settings") { startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, android.net.Uri.parse("package:$packageName"))) }
        text("USB setup on computer:\nadb reverse tcp:8766 tcp:8766\n\nChoose the default SMS SIM in Android settings. On Samsung, keep Frontina out of Sleeping and Deep sleeping apps.\n\nCall rejection needs the switch, permissions, desktop live mode and a recent connection. If disconnected, calls are allowed. Restart the connection manually after a phone reboot.\n\nThe introductory SMS has a 15-minute cooldown per number. Hidden caller IDs cannot receive a reply.")
    }

    override fun onResume() { super.onResume(); handler.post(refresh) }
    override fun onPause() { handler.removeCallbacks(refresh); super.onPause() }
}
