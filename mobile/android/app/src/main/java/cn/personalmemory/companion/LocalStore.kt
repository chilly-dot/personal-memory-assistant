package cn.personalmemory.companion

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONObject

data class LocalTodo(val id: String, val server: JSONObject?, val revision: Long, val operation: JSONObject?, val conflict: JSONObject?) {
    val visible: JSONObject? get() = Protocol.display(server, operation)
}

// App-private SQLite is the durable cache AND outbox. Cursor commits with a page,
// acknowledgements with outbox removal. A killed process can safely retry an op.
class LocalStore(context: Context) : SQLiteOpenHelper(context, "todos.sqlite3", null, 1) {
    private val appContext=context.applicationContext
    @Synchronized fun checkBinding(endpoint:String,account:String) {
        readableDatabase.rawQuery("SELECT value FROM meta WHERE key='binding'",null).use { c ->
            if(c.moveToFirst()){val old=JSONObject(c.getString(0));check(old.getString("endpoint")==endpoint&&old.getString("account")==account){"本地待办属于另一个服务或账号，未同步修改已保留"}}
        }
    }
    fun checkWorkspaceBinding(endpoint:String,account:String) {
        WorkspaceStore(appContext).use{it.checkBinding(endpoint,account)}
    }
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE todos(id TEXT PRIMARY KEY, revision INTEGER NOT NULL, body TEXT)")
        db.execSQL("CREATE TABLE outbox(id TEXT PRIMARY KEY, item TEXT UNIQUE NOT NULL, body TEXT NOT NULL, conflict TEXT)")
        db.execSQL("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    }
    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) { error("数据版本不兼容，请勿卸载以免丢失离线修改") }
    @Synchronized private fun <T> tx(block: (SQLiteDatabase) -> T): T {
        val db = writableDatabase; db.beginTransaction()
        return try { val result = block(db); db.setTransactionSuccessful(); result } finally { db.endTransaction() }
    }
    @Synchronized fun rows(): List<LocalTodo> {
        val db = readableDatabase
        val ops = linkedMapOf<String, Pair<JSONObject, JSONObject?>>()
        db.rawQuery("SELECT item,body,conflict FROM outbox ORDER BY rowid", null).use { c ->
            while(c.moveToNext()) ops[c.getString(0)] = JSONObject(c.getString(1)) to if(c.isNull(2)) null else JSONObject(c.getString(2))
        }
        val result = mutableListOf<LocalTodo>()
        db.rawQuery("SELECT id,revision,body FROM todos ORDER BY rowid DESC", null).use { c ->
            while(c.moveToNext()) {
                val id = c.getString(0); val op = ops.remove(id)
                result.add(LocalTodo(id, if(c.isNull(2)) null else JSONObject(c.getString(2)), c.getLong(1), op?.first, op?.second))
            }
        }
        ops.forEach { (id, op) -> result.add(0, LocalTodo(id, null, 0, op.first, op.second)) }
        return result
    }
    @Synchronized fun queue(operation: JSONObject) = tx { db ->
        db.rawQuery("SELECT 1 FROM outbox WHERE item=?", arrayOf(operation.getString("item_id"))).use { c ->
            check(!c.moveToFirst()) { "这条待办已有未同步修改，请同步或处理冲突后再编辑" }
        }
        val values = ContentValues().apply { put("id",operation.getString("operation_id")); put("item",operation.getString("item_id")); put("body",operation.toString()) }
        db.insertOrThrow("outbox", null, values)
    }
    @Synchronized fun queued(): List<JSONObject> = readableDatabase.rawQuery("SELECT body FROM outbox WHERE conflict IS NULL ORDER BY rowid", null).use { c ->
        buildList { while(c.moveToNext()) add(JSONObject(c.getString(0))) }
    }
    @Synchronized fun cursor(): Long = readableDatabase.rawQuery("SELECT value FROM meta WHERE key='cursor'", null).use { c -> if(c.moveToFirst()) c.getString(0).toLong() else 0L }
    @Synchronized fun bind(endpoint: String, device: String, account: String) = tx { db ->
        val binding = JSONObject().put("endpoint",endpoint).put("device",device).put("account",account).toString()
        val old = db.rawQuery("SELECT value FROM meta WHERE key='binding'",null).use { c -> if(c.moveToFirst())c.getString(0) else null }
        val prior=old?.let{JSONObject(it)}
        check(prior==null||(prior.getString("endpoint")==endpoint&&prior.getString("account")==account)) { "本地资料绑定的服务或账号不同，已停止同步，离线资料仍保留" }
        db.execSQL("INSERT OR REPLACE INTO meta VALUES ('binding',?)",arrayOf(binding))
    }
    private fun upsert(db: SQLiteDatabase, item: JSONObject) {
        val id = item.getString("id"); val revision = item.getLong("revision")
        val existing = db.rawQuery("SELECT revision FROM todos WHERE id=?", arrayOf(id)).use { c -> if(c.moveToFirst()) c.getLong(0) else -1L }
        if (revision < existing) return
        val values = ContentValues().apply { put("id",id); put("revision",revision); if(item.isNull("todo")) putNull("body") else put("body",item.getJSONObject("todo").toString()) }
        db.insertWithOnConflict("todos", null, values, SQLiteDatabase.CONFLICT_REPLACE)
    }
    @Synchronized fun page(page: JSONObject) = tx { db ->
        val changes = page.getJSONArray("changes")
        for(i in 0 until changes.length()) upsert(db, changes.getJSONObject(i))
        db.execSQL("INSERT OR REPLACE INTO meta VALUES ('cursor',?)", arrayOf(page.getLong("cursor").toString()))
    }
    @Synchronized fun acknowledged(operation: JSONObject, response: JSONObject) = tx { db ->
        upsert(db, response.getJSONObject("item"))
        db.delete("outbox", "id=?", arrayOf(operation.getString("operation_id")))
    }
    @Synchronized fun conflict(operation: JSONObject, response: JSONObject) = tx { db ->
        if(response.has("conflict")) upsert(db, response.getJSONObject("conflict"))
        val values = ContentValues().apply { put("conflict", response.toString()) }
        db.update("outbox", values, "id=?", arrayOf(operation.getString("operation_id")))
    }
    @Synchronized fun discard(row: LocalTodo) = tx { db -> check(db.delete("outbox", "item=? AND id=? AND conflict IS NOT NULL", arrayOf(row.id,row.operation!!.getString("operation_id")))==1) { "本机修改已变化，请刷新" } }
    @Synchronized fun resolve(row: LocalTodo, selected:JSONObject?=null) = tx { db ->
        check(row.conflict?.has("conflict") == true) { "请在电脑处理该记录，或保留电脑版本" }
        val current = row.conflict.getJSONObject("conflict")
        val old = row.operation!!
        val deleted = current.isNull("todo")
        check(!deleted || old.getString("action") in setOf("create", "update")) { "电脑端已删除，可保留删除结果" }
        val operation = if(deleted) {
            val visible = row.visible ?: error("无法恢复内容")
            val fields = JSONObject().put("title", visible.getString("title")).put("notes",visible.optString("notes", ""))
            if(!visible.isNull("due_at")) fields.put("due_at", visible.getString("due_at"))
            Protocol.operation(Protocol.id(),0,"create",fields)
        } else Protocol.operation(row.id, current.getLong("revision"), if(old.getString("action")=="create") "update" else old.getString("action"), selected ?: old.getJSONObject("values"))
        check(db.delete("outbox", "item=? AND id=? AND conflict IS NOT NULL", arrayOf(row.id,row.operation!!.getString("operation_id")))==1) { "本机修改已变化，请刷新" }
        val values = ContentValues().apply { put("id",operation.getString("operation_id")); put("item",operation.getString("item_id")); put("body",operation.toString()) }
        db.insertOrThrow("outbox", null, values)
    }
    @Synchronized fun clear() = tx { db -> db.delete("outbox",null,null); db.delete("todos",null,null); db.delete("meta",null,null) }
}
