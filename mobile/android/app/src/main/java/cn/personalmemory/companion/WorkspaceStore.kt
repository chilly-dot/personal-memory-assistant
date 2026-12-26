package cn.personalmemory.companion

import android.content.Context
import android.content.ContentValues
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONObject

/** Durable records and outbox; a failed/partial snapshot never clears the last good cache. */
class WorkspaceStore(context: Context): SQLiteOpenHelper(context,"workspace.sqlite3",null,1) {
    @Synchronized fun checkBinding(endpoint:String,account:String) {
        readableDatabase.rawQuery("SELECT value FROM meta WHERE key='binding'",null).use{c->
            if(c.moveToFirst()){val old=JSONObject(c.getString(0));check(old.getString("endpoint")==endpoint&&old.getString("account")==account){"本地资料属于另一个服务或账号，未同步修改已保留"}}
        }
    }
    override fun onCreate(db:SQLiteDatabase) {
        db.execSQL("CREATE TABLE records(kind TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(kind,id))")
        db.execSQL("CREATE TABLE outbox(id TEXT PRIMARY KEY,kind TEXT NOT NULL,item TEXT NOT NULL,body TEXT NOT NULL,conflict TEXT,UNIQUE(kind,item))")
        db.execSQL("CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    }
    override fun onUpgrade(db:SQLiteDatabase,old:Int,new:Int) { error("请更新应用，不要卸载以免丢失离线内容") }
    @Synchronized private fun <T> tx(block:(SQLiteDatabase)->T):T {
        val db=writableDatabase;db.beginTransaction()
        return try {val result=block(db);db.setTransactionSuccessful();result} finally {db.endTransaction()}
    }
    @Synchronized fun bind(c:JSONObject) = tx { db ->
        val value=JSONObject().put("endpoint",c.getString("endpoint")).put("account",c.getString("account_id")).put("device",c.getString("device_id")).toString()
        db.rawQuery("SELECT value FROM meta WHERE key='binding'",null).use { r ->
            if(r.moveToFirst()){val prior=JSONObject(r.getString(0));check(prior.getString("endpoint")==c.getString("endpoint")&&prior.getString("account")==c.getString("account_id")){"账号或服务发生变化；已保留本机内容，请先核对连接"}}
        }
        db.execSQL("INSERT OR REPLACE INTO meta VALUES ('binding',?)",arrayOf(value))
    }
    @Synchronized fun records(kind:String):List<JSONObject> = readableDatabase.rawQuery("SELECT body FROM records WHERE kind=? ORDER BY rowid DESC",arrayOf(kind)).use { c -> buildList {while(c.moveToNext())add(JSONObject(c.getString(0)))} }
    @Synchronized fun queue(op:JSONObject) = tx { db ->
        check(!paused(op.getString("kind"))){"饮食插件已停用，请先启用并同步"}
        require(op.toString().length<=40000){"记录过长"}
        db.rawQuery("SELECT count(*) FROM outbox",null).use{r->r.moveToFirst();check(r.getInt(0)<5000){"离线队列已满，请先同步或处理冲突"}}
        val v=ContentValues().apply {put("id",op.getString("operation_id"));put("kind",op.getString("kind"));put("item",op.getString("item_id"));put("body",op.toString())}
        check(db.insertWithOnConflict("outbox",null,v,SQLiteDatabase.CONFLICT_IGNORE)!=-1L){"此项已有待同步修改，请先同步或处理冲突"}
    }
    @Synchronized fun pending():List<JSONObject> = readableDatabase.rawQuery("SELECT body,conflict FROM outbox ORDER BY rowid",null).use { c -> buildList {while(c.moveToNext())add(JSONObject().put("operation",JSONObject(c.getString(0))).put("conflict",if(c.isNull(1))JSONObject.NULL else JSONObject(c.getString(1))))} }
    @Synchronized fun conflict(id:String,response:JSONObject) = tx { db ->
        db.execSQL("UPDATE outbox SET conflict=? WHERE id=?",arrayOf(response.toString(),id))
    }
    @Synchronized fun acknowledged(op:JSONObject,response:JSONObject) = tx { db ->
        val item=response.getJSONObject("item");val kind=op.getString("kind");val id=item.getString("id")
        val current=db.rawQuery("SELECT body FROM records WHERE kind=? AND id=?",arrayOf(kind,id)).use{c->if(c.moveToFirst())JSONObject(c.getString(0)) else null}
        // An old replay receipt must never overwrite a newer downloaded version.
        if(current==null||current.getString("version")==op.optString("version")||current.getString("version")==item.getString("version")) {
            if(item.isNull("record"))db.delete("records","kind=? AND id=?",arrayOf(kind,id))
            else db.execSQL("INSERT OR REPLACE INTO records VALUES (?,?,?)",arrayOf(kind,id,item.toString()))
        }
        db.delete("meta","key=?",arrayOf("snapshot:$kind"))
        db.delete("outbox","id=?",arrayOf(op.getString("operation_id")))
    }
    @Synchronized fun acknowledge(id:String) = tx { db -> db.delete("outbox","id=?",arrayOf(id)) }
    @Synchronized fun discard(id:String) = acknowledge(id)
    @Synchronized fun resolve(id:String,op:JSONObject) = tx { db ->
        db.rawQuery("SELECT kind,item FROM outbox WHERE id=? AND conflict IS NOT NULL",arrayOf(id)).use{r->
            check(r.moveToFirst()&&r.getString(0)==op.getString("kind")&&r.getString(1)==op.getString("item_id")){"原冲突已变化，请刷新后重试"}
        }
        db.delete("outbox","id=?",arrayOf(id))
        db.execSQL("INSERT INTO outbox(id,kind,item,body) VALUES (?,?,?,?)",arrayOf(op.getString("operation_id"),op.getString("kind"),op.getString("item_id"),op.toString()))
    }
    @Synchronized fun known(kind:String):String? = readableDatabase.rawQuery("SELECT value FROM meta WHERE key=?",arrayOf("snapshot:$kind")).use { if(it.moveToFirst()) it.getString(0) else null }
    fun paused(kind:String) = known(kind) == "paused"
    @Synchronized fun snapshot(kind:String,rows:List<JSONObject>,stamp:String) = tx { db ->
        db.execSQL("INSERT OR REPLACE INTO meta VALUES (?,?)",arrayOf("snapshot:$kind",stamp))
        db.delete("records","kind=?",arrayOf(kind))
        for(row in rows)db.execSQL("INSERT INTO records VALUES (?,?,?)",arrayOf(kind,row.getString("id"),row.toString()))
    }
    @Synchronized internal fun commitPull(kind:String,pages:WorkspacePages,sent:List<String>) = tx { db ->
        if(!pages.unchanged) applyPages(kind,pages)
        for(id in sent)db.delete("outbox","id=? AND kind=?",arrayOf(id,kind))
    }
    private fun applyPages(kind:String,pages:WorkspacePages) {
        if (!pages.delta) {
            snapshot(kind,pages.rows,pages.stamp)
            return
        }
        tx { db ->
            check(known(kind)==pages.known) { "本机资料已变化，请重新同步" }
            for (row in pages.rows) {
                val id=row.getString("id")
                if(row.isNull("record")) db.delete("records","kind=? AND id=?",arrayOf(kind,id))
                else db.execSQL("INSERT OR REPLACE INTO records VALUES (?,?,?)",arrayOf(kind,id,row.toString()))
            }
            val actual=db.rawQuery("SELECT count(*) FROM records WHERE kind=?",arrayOf(kind)).use{it.moveToFirst();it.getInt(0)}
            check(actual==pages.total) { "增量记录不完整，上次缓存已保留" }
            db.execSQL("INSERT OR REPLACE INTO meta VALUES (?,?)",arrayOf("snapshot:$kind",pages.stamp))
        }
    }
    @Synchronized fun clear() = tx { db ->db.delete("records",null,null);db.delete("outbox",null,null);db.delete("meta",null,null) }
}

class WorkspaceSync(private val context:Context,private val cancelled:()->Boolean={false}) {
    companion object { val lock=Any() }
    fun run(verified:JSONObject?=null):String = synchronized(lock) {
        val credential=Credentials(context).load()?:return@synchronized "请先配对"
        val api=Api(credential.getString("endpoint"),credential.getString("token"))
        val status=verified ?: api.call("status")
        check(status.getString("device_id")==credential.getString("device_id")){"设备身份不匹配"}
        check(status.getString("state")=="approved"){"请先在服务端核对并批准设备"}
        val account=status.getString("account_id")
        check(credential.optString("account_id").isEmpty()||credential.getString("account_id")==account){"账号发生变化，停止同步"}
        LocalStore(context).use{it.checkBinding(credential.getString("endpoint"),account)}
        WorkspaceStore(context).use{it.checkBinding(credential.getString("endpoint"),account)}
        credential.put("account_id",account);Credentials(context).save(credential)
        val scopes=status.getJSONArray("scopes")
        if(!(0 until scopes.length()).any{scopes.getString(it)=="workspace:sync"})return@synchronized "当前仅授权待办，请使用资料同步配对码重新配对"
        WorkspaceStore(context).use { store ->
            store.bind(credential)
            val enabled = WorkspaceProtocol.kinds(status).toMutableSet()
            val negotiated = status.optInt("snapshot_protocol") == 1
            val delta = status.optInt("delta_protocol") == 1
            var received = 0
            // Keep the complete cache and its token intact until the next pull
            // commits. An interrupted push is replayed with the same receipt ID.
            val sent=mutableMapOf<String,MutableList<String>>()
            fun pauseDiet() {
                enabled.removeAll(WorkspaceProtocol.optional)
                for (kind in WorkspaceProtocol.optional) store.snapshot(kind,emptyList(),"paused")
            }
            if (!enabled.containsAll(WorkspaceProtocol.optional)) pauseDiet()
            for(row in store.pending()) {
                check(!cancelled()){"同步已暂停，离线修改已保留"}
                if(!row.isNull("conflict"))continue
                val op=row.getJSONObject("operation")
                val kind=op.getString("kind")
                if(kind !in enabled) continue
                try {
                    val response=api.call("workspace/operations",op)
                    check(response.getBoolean("ok") && response.getString("operation_id")==op.getString("operation_id"))
                    if(delta) sent.getOrPut(kind){mutableListOf()}.add(op.getString("operation_id"))
                    else store.acknowledged(op,response)
                }
                catch(e:Api.Failure) {if(e.status==403 && kind in WorkspaceProtocol.optional) pauseDiet()
                    else if(e.status in listOf(400,409,413,422))store.conflict(op.getString("operation_id"),e.response) else throw e}
            }
            for(kind in enabled.toList()) {
                if(kind !in enabled) continue
                val pages = WorkspacePages(store.known(kind),negotiated,delta)
                try {
                    do {
                        check(!cancelled()){"同步已暂停，上次完整缓存已保留"}
                        val page=api.call("workspace/records?kind=$kind"+pages.query())
                        val more=pages.accept(page)
                    } while(more)
                    check(!cancelled()){"同步已暂停"}
                    val ids=sent[kind].orEmpty()
                    if(!pages.unchanged || ids.isNotEmpty()) store.commitPull(kind,pages,ids)
                    received += pages.rows.size
                } catch(e:Api.Failure) {
                    if(e.status==403 && kind in WorkspaceProtocol.optional) pauseDiet()
                    else if(e.status==409) error("资料正在更新，上次完整缓存已保留，请重新同步")
                    else throw e
                }
            }
            Reminders.schedule(context)
            val pending=store.pending()
            val conflicts=pending.count{!it.isNull("conflict")}
            if(status.optBoolean("sync_report")) {
                api.call("progress",JSONObject().put("scope","workspace").put("pending",pending.size).put("conflicts",conflicts))
            }
            "已接收 $received 条 · ${pending.size} 项待处理 · $conflicts 项冲突"
        }
    }
}
