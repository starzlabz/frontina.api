package app.frontina.companion

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONObject

class LocalStore(context: Context) : SQLiteOpenHelper(context, "companion.db", null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE events (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        db.execSQL("CREATE TABLE outgoing (id TEXT PRIMARY KEY, status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', total INTEGER NOT NULL, dirty INTEGER NOT NULL DEFAULT 1)")
        db.execSQL("CREATE TABLE parts (id TEXT, part INTEGER, kind TEXT, ok INTEGER, PRIMARY KEY(id, part, kind))")
        db.execSQL("CREATE TABLE cooldowns (phone TEXT PRIMARY KEY, stamp INTEGER NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = Unit

    fun enqueue(event: JSONObject) {
        val values = ContentValues().apply {
            put("id", event.getString("id")); put("payload", event.toString())
        }
        writableDatabase.insertWithOnConflict("events", null, values, SQLiteDatabase.CONFLICT_IGNORE)
    }

    fun events(): List<JSONObject> = readableDatabase.rawQuery("SELECT payload FROM events ORDER BY rowid LIMIT 20", null).use { cursor ->
        buildList { while (cursor.moveToNext()) add(JSONObject(cursor.getString(0))) }
    }

    fun removeEvent(id: String) { writableDatabase.delete("events", "id=?", arrayOf(id)) }

    fun claimGreeting(phone: String): Boolean {
        val db = writableDatabase
        db.beginTransaction()
        try {
            val now = System.currentTimeMillis()
            val last = db.rawQuery("SELECT stamp FROM cooldowns WHERE phone=?", arrayOf(phone)).use { if (it.moveToFirst()) it.getLong(0) else 0 }
            if (now - last < 15 * 60 * 1000) return false
            db.execSQL("INSERT OR REPLACE INTO cooldowns VALUES (?, ?)", arrayOf(phone, now))
            db.setTransactionSuccessful()
            return true
        } finally { db.endTransaction() }
    }

    fun claimSend(id: String, total: Int): Boolean {
        // Claim durably before touching the modem. An uncertain attempt is never sent again automatically.
        val values = ContentValues().apply { put("id", id); put("status", "unknown"); put("total", total) }
        return writableDatabase.insertWithOnConflict("outgoing", null, values, SQLiteDatabase.CONFLICT_IGNORE) != -1L
    }

    fun status(id: String): JSONObject? = readableDatabase.rawQuery("SELECT status, detail FROM outgoing WHERE id=?", arrayOf(id)).use {
        if (!it.moveToFirst()) null else JSONObject().put("id", id).put("status", it.getString(0)).put("detail", it.getString(1))
    }

    fun update(id: String, status: String, detail: String = "") {
        writableDatabase.execSQL("UPDATE outgoing SET status=?, detail=?, dirty=1 WHERE id=?", arrayOf(status, detail, id))
    }

    fun result(id: String, part: Int, kind: String, ok: Boolean) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            db.execSQL("INSERT OR REPLACE INTO parts VALUES (?, ?, ?, ?)", arrayOf(id, part, kind, if (ok) 1 else 0))
            val total = db.rawQuery("SELECT total FROM outgoing WHERE id=?", arrayOf(id)).use { if (it.moveToFirst()) it.getInt(0) else 0 }
            val failures = db.rawQuery("SELECT count(*) FROM parts WHERE id=? AND ok=0", arrayOf(id)).use { it.moveToFirst(); it.getInt(0) }
            val successes = db.rawQuery("SELECT count(*) FROM parts WHERE id=? AND kind=? AND ok=1", arrayOf(id, kind)).use { it.moveToFirst(); it.getInt(0) }
            val previous = status(id)?.getString("status")
            when {
                failures > 0 -> update(id, "failed", "One or more SMS parts failed; inspect the phone before retrying.")
                total > 0 && successes == total && kind == "delivered" -> update(id, "delivered")
                total > 0 && successes == total && previous != "delivered" -> update(id, "sent")
            }
            db.setTransactionSuccessful()
        } finally { db.endTransaction() }
    }

    fun acknowledgeReceipt(receipt: JSONObject) {
        writableDatabase.execSQL("UPDATE outgoing SET dirty=0 WHERE id=? AND status=? AND detail=?",
            arrayOf(receipt.getString("id"), receipt.getString("status"), receipt.getString("detail")))
    }

    fun receipts(): List<JSONObject> = readableDatabase.rawQuery("SELECT id, status, detail FROM outgoing WHERE dirty=1 AND id NOT LIKE 'greeting:%' ORDER BY rowid LIMIT 20", null).use { cursor ->
        buildList {
            while (cursor.moveToNext()) add(JSONObject().put("id", cursor.getString(0)).put("status", cursor.getString(1)).put("detail", cursor.getString(2)))
        }
    }
}
