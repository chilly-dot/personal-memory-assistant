package cn.personalmemory.companion

import android.app.Activity
import android.app.AlertDialog
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.graphics.Color
import android.graphics.Typeface
import android.view.View
import android.view.WindowInsets
import android.widget.*
import org.json.JSONObject
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private lateinit var local: LocalStore
    private lateinit var vault: Credentials
    private lateinit var content: LinearLayout
    private lateinit var list: LinearLayout
    private lateinit var status: TextView
    private lateinit var syncButton: Button
    private var credential: JSONObject? = null
    private val worker = Executors.newSingleThreadExecutor()
    private val handler = Handler(Looper.getMainLooper())
    private var working = false
    private var resumed = false
    private var closing = false
    private var notice = "离线修改保存在本机；打开页面期间每30秒尝试同步，也可手动同步。"
    private val tick = object : Runnable { override fun run() { if(resumed) { if(credential != null) sync(); handler.postDelayed(this,30000) } } }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        local = LocalStore(this); vault = Credentials(this)
        try { credential = vault.load() } catch (_: Exception) { notice = "本机凭据无法解密，已保留离线资料。请使用清除连接后重新配对。" }
        val scroll = ScrollView(this)
        content = LinearLayout(this).apply { orientation=LinearLayout.VERTICAL; setPadding(dp(20),dp(12),dp(20),dp(24)); setBackgroundColor(Color.rgb(255,252,246)) }
        scroll.addView(content); setContentView(scroll)
        scroll.setOnApplyWindowInsetsListener { view, insets ->
            if(android.os.Build.VERSION.SDK_INT >= 30) {
                val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                view.setPadding(bars.left,bars.top,bars.right,bars.bottom)
            } else { @Suppress("DEPRECATION") view.setPadding(insets.systemWindowInsetLeft,insets.systemWindowInsetTop,insets.systemWindowInsetRight,insets.systemWindowInsetBottom) }
            insets
        }
        render()
    }
    private fun dp(value: Int): Int = (value*resources.displayMetrics.density).toInt()
    private fun label(value: String, size: Float=16f, bold: Boolean=false): TextView = TextView(this).apply {
        text=value; textSize=size; setTextColor(Color.rgb(36,42,36)); setPadding(0,dp(9),0,dp(9)); if(bold) setTypeface(null,Typeface.BOLD)
    }
    private fun button(value: String, parent: LinearLayout=content, action: () -> Unit): Button = Button(this).also {
        it.text=value; it.isAllCaps=false; it.minHeight=dp(48); it.setOnClickListener { action() }; parent.addView(it)
    }
    private fun field(hint: String, value: String="", multiline: Boolean=false): EditText = EditText(this).apply {
        this.hint=hint; setText(value); textSize=16f; minHeight=dp(48)
        inputType = if(multiline) android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE else android.text.InputType.TYPE_CLASS_TEXT
        isSingleLine = !multiline; setPadding(dp(8),dp(8),dp(8),dp(8))
    }
    private fun render() {
        if(isFinishing || isDestroyed) return
        content.removeAllViews(); content.addView(label("个人记忆 · 设备互联",24f,true))
        status=label(notice); status.accessibilityLiveRegion=View.ACCESSIBILITY_LIVE_REGION_POLITE; content.addView(status)
        val linked = credential
        if(linked == null) {
            content.addView(label("连接你的协调服务",20f,true))
            content.addView(label("在电脑端「设置 → 设备互联」生成配对码。正式连接必须使用受信任的 HTTPS 地址。"))
            val endpoint=field("HTTPS 服务地址，例如 https://memory.example.com",getSharedPreferences("repair",MODE_PRIVATE).getString("endpoint","").orEmpty())
            endpoint.inputType=android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_URI
            val name=field("设备名称",android.os.Build.MODEL.take(64)); val code=field("32位一次性配对码")
            code.inputType=android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            content.addView(endpoint);content.addView(name);content.addView(code)
            button("打开完整云端工作台（先登录云端账号）") {
                try {startActivity(android.content.Intent(this,CloudActivity::class.java).putExtra("endpoint",Protocol.endpoint(endpoint.text.toString(),BuildConfig.DEBUG)))}
                catch(_:Exception){status.text="请填写有效的HTTPS服务地址"}
            }
            button("申请配对") {
                try {
                    check(local.rows().isEmpty()||getSharedPreferences("repair",MODE_PRIVATE).getBoolean("enabled",false)) { "本机有离线资料，请选择保留资料重新配对，或明确清除本机副本" }
                    val address=Protocol.endpoint(endpoint.text.toString(),BuildConfig.DEBUG)
                    require(Regex("[a-fA-F0-9]{32}").matches(code.text.toString().trim())) { "请填写电脑生成的32位配对码" }
                    require(name.text.toString().trim().isNotEmpty()) { "请填写设备名称" }
                    val payload=JSONObject().put("code",code.text.toString().trim()).put("name",name.text.toString().trim())
                    runWork {
                        val response=Api(address).call("claim",payload).put("endpoint",address)
                        vault.save(response); credential=response
                        "申请已提交。请在电脑端输入核对码 ${response.getString("verification")} 并批准，然后点击同步。"
                    }
                } catch(error:Exception) { status.text=error.message ?: "配对资料无效" }
            }
            if(local.rows().isNotEmpty()) content.addView(label("本机仍有离线资料。不要用另一账号配对；先清除连接和离线资料，或恢复原设备凭据。"))
        } else {
            content.addView(label("服务：${linked.getString("endpoint")}"))
            content.addView(label("配对核对码：${linked.getString("verification")}",18f,true))
            syncButton=button("立即同步") { sync() }; syncButton.isEnabled=!working
            button("新增待办（可离线）") { if(!working) edit(null) }
            button("完整云端工作台 · 与PC共享资料") {startActivity(android.content.Intent(this,CloudActivity::class.java))}
        }
        button("离线记忆、饮食与打卡提醒") {startActivity(android.content.Intent(this,WorkspaceActivity::class.java))}
        button("重新配对（保留本机记录）") {repair()}
        button("清除连接与本机副本") { disconnect() }
        list=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL }; content.addView(list)
        refreshRows()
    }
    private fun refreshRows() {
        list.removeAllViews()
        val rows=local.rows()
        if(rows.isEmpty()) list.addView(label("还没有待办。批准配对后点击同步，或先在手机添加。"))
        val unresolved=rows.count{it.conflict!=null}
        if(unresolved>0)list.addView(label("待核对 $unresolved 项 · 冲突已置顶",18f,true))
        for(row in rows.sortedBy{it.conflict==null}) {
            val visible=row.visible
            if(visible == null && row.operation == null) continue
            val card=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL; setPadding(dp(12),dp(12),dp(12),dp(12)); setBackgroundColor(Color.WHITE) }
            val params=LinearLayout.LayoutParams(-1,-2);params.setMargins(0,dp(12),0,0);list.addView(card,params)
            card.addView(label(visible?.optString("title") ?: row.server?.optString("title") ?: "待删除记录",19f,true))
            card.addView(label(when { row.conflict!=null -> "存在冲突 · 双方内容已保留"; row.operation!=null -> "未同步 · 保存在本机"; else -> "已同步 · ${if(visible?.optString("status")=="completed") "已完成" else "未完成"}" }))
            if(visible!=null) {
                val due=visible.optString("due_at", "").takeUnless { it=="null" }.orEmpty()
                if(due.isNotEmpty())card.addView(label("截止：$due（北京时间）"))
                if(visible.optString("notes").isNotBlank())card.addView(label(visible.optString("notes")))
            }
            if(row.conflict!=null) button("查看并处理冲突",card) { if(!working) conflict(row) }
            else if(row.operation==null && credential!=null) {
                button("编辑",card) { if(!working) edit(row) }
                if(visible?.optString("status")!="completed")button("标记完成",card) { enqueue(Protocol.operation(row.id,row.revision,"complete")) }
                button("删除",card) { AlertDialog.Builder(this).setTitle("删除这条待办？").setMessage("联网同步后会同步删除到电脑。离线时先保留删除操作。").setNegativeButton("取消",null).setPositiveButton("删除") { _,_ -> enqueue(Protocol.operation(row.id,row.revision,"delete")) }.show() }
            }
        }
    }
    private fun edit(row: LocalTodo?) {
        val form=LinearLayout(this).apply { orientation=LinearLayout.VERTICAL; setPadding(dp(20),dp(8),dp(20),dp(8)) }
        val title=field("待办标题",row?.visible?.optString("title").orEmpty())
        val notes=field("补充说明",row?.visible?.optString("notes").orEmpty(),true)
        val due=field("截止：YYYY-MM-DD 或 YYYY-MM-DDTHH:MM（北京时间）",row?.visible?.optString("due_at","")?.takeUnless { it=="null" }.orEmpty())
        form.addView(title);form.addView(notes);form.addView(due)
        val dialog=AlertDialog.Builder(this).setTitle(if(row==null)"新增待办" else "编辑待办").setView(form).setNegativeButton("取消",null).setPositiveButton("保存到本机",null).create()
        dialog.setOnShowListener { dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            try {
                check(!working) { "正在同步，请稍后保存" }
                val text=title.text.toString().trim();require(text.isNotEmpty()&&text.length<=180) { "标题需为1～180个字符" }
                require(notes.text.length<=2000) { "说明最多2000个字符" }
                val date=due.text.toString().trim()
                if(date.isNotEmpty()) {
                    if(date.length==10) java.time.LocalDate.parse(date) else java.time.LocalDateTime.parse(date)
                }
                val values=JSONObject().put("title",text).put("notes",notes.text.toString()).put("due_at",if(date.isEmpty())JSONObject.NULL else date)
                local.queue(Protocol.operation(row?.id ?: Protocol.id(), row?.revision ?: 0, if(row==null)"create" else "update",values))
                dialog.dismiss(); notice="修改已保存在本机，等待同步。";render()
            } catch(error:Exception) { title.error=error.message ?: "日期格式无效" }
        } }
        dialog.show()
    }
    private fun enqueue(operation: JSONObject) {
        if(working)return
        try { local.queue(operation);notice="操作已保存在本机，等待同步。";render() } catch(error:Exception){status.text=error.message}
    }
    private fun conflict(row:LocalTodo) {
        val response=row.conflict!!
        val server=if(response.has("conflict"))response.getJSONObject("conflict").optJSONObject("todo") else row.server
        val message="手机内容：\n${row.visible?.optString("title") ?: "删除记录"}\n${row.visible?.optString("notes").orEmpty()}\n\n电脑当前内容：\n${server?.optString("title") ?: "已删除"}\n${server?.optString("notes").orEmpty()}\n\n${response.optString("detail", "请确认保留哪一份。选择手机修改后仍会再次检查电脑版本。") }"
        val op=row.operation!!
        val review=if(server!=null && response.has("conflict") && op.getString("action") in listOf("create","update"))
            ConflictReview(this,op.getJSONObject("values"),server) else null
        val dialog=AlertDialog.Builder(this).setTitle("处理同步冲突").apply{if(review!=null)setView(review.view) else setMessage(message)}
            .setNegativeButton("稍后处理",null)
            .setNeutralButton("保留共享端") {_,_->runCatching{local.discard(row)};render()}
        if(response.has("conflict"))dialog.setPositiveButton(if(review!=null)"保存选择" else "提交手机修改") {_,_->
            try {local.resolve(row,review?.values());notice="已创建新的同步操作，点击同步提交。";render()}catch(error:Exception){status.text=error.message}
        }
        dialog.show()
    }
    private fun disconnect() {
        if(working) {status.text="正在同步，请稍后清除。";return}
        val count=local.rows().count {it.operation!=null}+WorkspaceStore(this).use{it.pending().size}
        AlertDialog.Builder(this).setTitle("清除连接与本机副本？")
            .setMessage("将清除本机设备凭据和所有缓存，其中有 $count 项未同步操作。此操作无法撤销；不会删除电脑上的记录。设备授权还需到电脑端撤销。")
            .setNegativeButton("取消",null).setPositiveButton("确认清除") {_,_->
                runWork {synchronized(WorkspaceSync.lock) {
                    getSharedPreferences("capture",MODE_PRIVATE).edit().putBoolean("enabled",false).putStringSet("packages",emptySet()).commit()
                    BackgroundSync.cancel(this);vault.clear();local.clear();WorkspaceStore(this).use{it.clear()};credential=null;Reminders.schedule(this)
                    getSharedPreferences("repair",MODE_PRIVATE).edit().clear().commit()
                    android.webkit.CookieManager.getInstance().removeAllCookies(null)
                    "连接和本机副本已清除。"
                }}
            }.show()
    }
    private fun repair() {
        if(working)return
        AlertDialog.Builder(this).setTitle("保留记录并重新配对？")
            .setMessage("本机记录与未同步修改将保留，只能重新连接同一HTTPS服务的原账号。请在云端生成新配对码并批准；旧设备授权可在云端设置中撤销。")
            .setNegativeButton("取消",null).setPositiveButton("保留资料重新配对"){_,_->runWork {
                synchronized(WorkspaceSync.lock) {
                    val old=credential?.optString("endpoint").orEmpty()
                    getSharedPreferences("repair",MODE_PRIVATE).edit().putBoolean("enabled",true).putString("endpoint",old).commit()
                    getSharedPreferences("capture",MODE_PRIVATE).edit().putBoolean("enabled",false).commit()
                    BackgroundSync.cancel(this);vault.clear();credential=null
                    "本机资料已保留，请使用原服务和原账号重新配对。"
                }
            }}.show()
    }
    private fun sync() {
        val linked=credential ?:return
        runWork { synchronized(WorkspaceSync.lock) {
            val sync=Sync(local,linked)
            val result=sync.run()
            vault.save(linked)
            BackgroundSync.schedule(this)
            val workspace=sync.workspaceStatus
            if(workspace==null) result else {
                val shared=WorkspaceSync(this).run(workspace)
                Reminders.catchUp(this)
                "待办 · $result\n资料 · $shared"
            }
        } }
    }
    private fun runWork(action:()->String) {
        if(working||closing)return
        working=true;status.text="连接中…离线资料已保存在本机。"
        if(::syncButton.isInitialized)syncButton.isEnabled=false
        worker.execute {
            val result=try { action() } catch(error:Exception) {
                when(error) {
                    is Api.Failure -> if(error.status==401)"授权已失效，请到电脑重新配对；本机未同步修改已保留。" else error.message ?: "服务请求失败"
                    is javax.net.ssl.SSLException -> "证书验证失败，请使用受信任的 HTTPS 地址；没有发送到其他地址。"
                    else -> "暂未连接：${error.message ?: "请检查网络"}。离线修改已保留，稍后可重试。"
                }
            }
            handler.post {working=false;notice=result;if(!closing)render()}
        }
    }
    override fun onResume() {super.onResume();runCatching{Reminders.schedule(this);BackgroundSync.schedule(this)};resumed=true;handler.postDelayed(tick,1000)}
    override fun onPause() {resumed=false;handler.removeCallbacks(tick);super.onPause()}
    override fun onDestroy() {closing=true;worker.execute {local.close()};worker.shutdown();super.onDestroy()}
}
