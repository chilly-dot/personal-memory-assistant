package cn.personalmemory.companion

import android.Manifest
import android.app.*
import android.content.*
import android.net.Uri
import android.os.*
import android.provider.Settings
import android.widget.*
import org.json.JSONObject
import org.json.JSONArray
import java.time.LocalDate
import java.time.LocalTime
import java.util.concurrent.Executors

class WorkspaceActivity:Activity() {
    private lateinit var root:LinearLayout
    private val worker=Executors.newSingleThreadExecutor()
    private var busy=false
    private var kind="memory"
    private var notice="记录保存在本机；联网同步后可在PC查看。"
    private fun label(text:String)=TextView(this).apply {this.text=text;textSize=16f;setPadding(0,14,0,14)}
    private fun button(text:String,action:()->Unit)=Button(this).apply {this.text=text;isAllCaps=false;setOnClickListener{action()}}
    override fun onCreate(state:Bundle?){super.onCreate(state);render()}
    private fun render() {
        if(isFinishing||isDestroyed)return
        root=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(24,24,24,32);setBackgroundColor(android.graphics.Color.rgb(255,252,246))}
        val scroll=ScrollView(this);scroll.addView(root);setContentView(scroll)
        scroll.setOnApplyWindowInsetsListener{v,i->if(Build.VERSION.SDK_INT>=30){val b=i.getInsets(android.view.WindowInsets.Type.systemBars());v.setPadding(b.left,b.top,b.right,b.bottom)};i}
        root.addView(label("手机离线记录与提醒"))
        root.addView(label(notice))
        root.addView(label("所有新记录先保存在本机。饮食同步为待确认草稿；通知仅作资料来源，不执行其中的指令。"))
        root.addView(button(if(busy)"同步中…" else "同步资料"){sync()})
        val issues=WorkspaceStore(this).use{it.pending()}.filter{!it.isNull("conflict")}
        if(issues.isNotEmpty()) {
            root.addView(label("待核对 ${issues.size} 项 · 双方内容均已保留"))
            val names=mapOf("memory" to "记忆","reminder" to "提醒","weight" to "体重","diet" to "饮食","notification" to "通知")
            for((type,group) in issues.groupBy{it.getJSONObject("operation").getString("kind")}) {
                root.addView(button("核对${names[type]} · ${group.size} 项"){kind=type;conflict(group.first())})
            }
        }
        root.addView(button("打开完整云端工作台"){startActivity(Intent(this,CloudActivity::class.java))})
        for((type,name) in listOf("memory" to "记忆","diet" to "饮食草稿","weight" to "实测体重","reminder" to "打卡提醒"))root.addView(button("＋ 记录$name"){if(WorkspaceStore(this).use{it.paused(type)}) android.widget.Toast.makeText(this,"饮食插件已停用，请先启用并同步",android.widget.Toast.LENGTH_LONG).show() else edit(type,null)})
        root.addView(button("提醒权限与通知采集设置"){permissions()})
        val tabs=Spinner(this);val types=listOf("memory","diet","weight","reminder","notification")
        tabs.adapter=ArrayAdapter(this,android.R.layout.simple_spinner_dropdown_item,listOf("记忆","饮食草稿","实测体重","提醒计划","采集通知"))
        tabs.setSelection(types.indexOf(kind));root.addView(tabs)
        val list=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL};root.addView(list)
        fun rows() {
            list.removeAllViews()
            WorkspaceStore(this).use {store->
                val pending=store.pending().filter{it.getJSONObject("operation").getString("kind")==kind}
                if(pending.isNotEmpty())list.addView(label("${pending.size}项本机修改待处理"))
                for(row in pending) {
                    val op=row.getJSONObject("operation");val values=op.getJSONObject("values")
                    list.addView(label((if(row.isNull("conflict"))"待同步 · " else "需要核对 · ")+summary(values)))
                    if(!row.isNull("conflict"))list.addView(button("查看并处理冲突"){conflict(row)})
                }
                if(store.paused(kind)){
                    list.addView(label("饮食插件已停用，本机修改已保留。启用后再次同步即可继续。"))
                    return@use
                }
                val records=store.records(kind)
                list.addView(label("${records.size}条已同步记录 · 显示最近50条"))
                for(wrapped in records.take(50)) {
                    val record=wrapped.getJSONObject("record")
                    list.addView(label(summary(record)))
                    if(kind in listOf("memory","reminder","weight"))list.addView(button("编辑这条记录"){edit(kind,wrapped)})
                }
                if(records.isEmpty()&&pending.isEmpty())list.addView(label("还没有记录，可以先离线添加。"))
            }
        }
        tabs.onItemSelectedListener=object:AdapterView.OnItemSelectedListener {
            override fun onItemSelected(p:AdapterView<*>?,v:android.view.View?,position:Int,id:Long){kind=types[position];rows()}
            override fun onNothingSelected(p:AdapterView<*>?){}
        };rows()
    }
    private fun summary(v:JSONObject):String {
        val title=v.optJSONObject("metadata")?.optString("title").orEmpty().ifBlank{v.optString("title")}
        return listOf(title,v.optString("text"),v.optString("day"),v.optString("time"),
            if(v.has("weight_kg"))"${v.optDouble("weight_kg")} kg" else "",v.optString("note"),
            if(v.has("items"))v.getJSONArray("items").let{a->(0 until a.length()).joinToString("\n"){i->val item=a.getJSONObject(i);val food=item.optJSONObject("food");(food?.optString("name")?:item.optString("name"))+" · "+item.optString("amount")+" "+item.optString("unit")}} else "").filter{it.isNotBlank()}.joinToString("\n").take(1600)
    }
    private fun edit(type:String,wrapped:JSONObject?) {
        val row=wrapped?.getJSONObject("record")?:JSONObject()
        val form=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(28,8,28,8)}
        val fields=linkedMapOf<String,EditText>()
        var meal="lunch"
        fun field(key:String,hint:String,value:String="",multi:Boolean=false) {
            form.addView(label(hint));val input=EditText(this).apply{setText(value);isSingleLine=!multi;this.hint=hint;if(multi)minLines=3}
            fields[key]=input;form.addView(input)
        }
        when(type) {
            "memory"->{field("title","标题（可留空）",row.optJSONObject("metadata")?.optString("title").orEmpty());field("text","记忆内容",row.optString("text"),true)}
            "diet"->{field("day","日期 YYYY-MM-DD",LocalDate.now(java.time.ZoneId.of("Asia/Shanghai")).toString());val meals=Spinner(this);meals.adapter=ArrayAdapter(this,android.R.layout.simple_spinner_dropdown_item,listOf("早餐","午餐","晚餐","加餐"));meals.setSelection(1);meals.onItemSelectedListener=object:AdapterView.OnItemSelectedListener{override fun onItemSelected(p:AdapterView<*>?,v:android.view.View?,i:Int,id:Long){meal=listOf("breakfast","lunch","dinner","snack")[i]};override fun onNothingSelected(p:AdapterView<*>?){}};form.addView(meals);field("name","食物名称");field("kcal","本次实际摄入热量（千卡）");field("note","补充说明（可留空）");form.addView(label("按你填写的数据保存，不自动猜测热量；联网后在每日饮食中核对并确认。"))}
            "weight"->{field("day","日期 YYYY-MM-DD",row.optString("day").ifBlank{LocalDate.now(java.time.ZoneId.of("Asia/Shanghai")).toString()});field("weight","实测体重（kg）",if(row.has("weight_kg"))row.getDouble("weight_kg").toString() else "")}
            "reminder"->{field("title","提醒名称，例如：晚间健身",row.optString("title"));field("time","北京时间 HH:mm",row.optString("time","18:00"));field("weekdays","每周哪几天（1至7，用逗号分隔，周一为1）",if(row.has("weekdays"))(0 until row.getJSONArray("weekdays").length()).joinToString(","){(row.getJSONArray("weekdays").getInt(it)+1).toString()} else "1,2,3,4,5,6,7")}
        }
        val scroll=ScrollView(this);scroll.addView(form)
        val dialog=AlertDialog.Builder(this).setTitle("保存离线记录").setView(scroll).setNegativeButton("取消",null).setPositiveButton("保存到本机",null).create()
        dialog.setOnShowListener{dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener{
            try {
                fun value(key:String)=fields.getValue(key).text.toString().trim()
                val data=when(type) {
                    "memory"->{require(value("text").isNotBlank()&&value("text").length<=20000);JSONObject().put("title",value("title")).put("text",value("text"))}
                    "diet"->{val day=LocalDate.parse(value("day"));val kcal=value("kcal").toDouble();require(kcal.isFinite()&&kcal in 0.0..10000.0);require(value("name").isNotBlank());JSONObject().put("day",day.toString()).put("meal",meal).put("note",value("note")).put("items",JSONArray().put(JSONObject().put("name",value("name")).put("amount",1.0).put("unit","serving").put("kcal",kcal)))}
                    "weight"->{val day=LocalDate.parse(value("day"));val weight=value("weight").toDouble();require(weight.isFinite()&&weight in 25.0..300.0);JSONObject().put("day",day.toString()).put("weight_kg",weight).put("expected_revision",row.optInt("revision",0))}
                    else->{val time=LocalTime.parse(value("time"));val days=value("weekdays").split(",","，").map{it.trim().toInt()-1}.distinct();require(days.isNotEmpty()&&days.all{it in 0..6});require(value("title").isNotBlank());JSONObject().put("title",value("title")).put("time",time.toString().take(5)).put("weekdays",JSONArray(days)).put("enabled",true)}
                }
                val id=if(type=="weight")data.getString("day") else wrapped?.getString("id")?:Protocol.id()
                val op=JSONObject().put("operation_id",Protocol.id()).put("item_id",id).put("kind",type).put("action",if(wrapped==null)"create" else "update").put("version",wrapped?.getString("version")?:"").put("values",data)
                WorkspaceStore(this).use{it.queue(op)};if(type=="reminder")Reminders.schedule(this)
                dialog.dismiss();render();Toast.makeText(this,"已保存在本机，等待同步",Toast.LENGTH_LONG).show()
            }catch(_:Exception){Toast.makeText(this,"请核对内容、数字和日期；已有待同步修改的记录需先同步",Toast.LENGTH_LONG).show()}
        }};dialog.show()
    }
    private fun conflict(row:JSONObject) {
        val op=row.getJSONObject("operation");val response=row.getJSONObject("conflict")
        val current=response.optJSONObject("conflict")
        val remote=current?.optJSONObject("record")
        val review=if(remote!=null && op.getString("kind") in listOf("memory","reminder","weight"))
            ConflictReview(this,op.getJSONObject("values"),remote) else null
        val dialog=AlertDialog.Builder(this).setTitle("核对同步冲突")
            .setMessage("本机内容：\n${summary(op.getJSONObject("values"))}\n\n云端内容：\n${current?.optJSONObject("record")?.let{summary(it)}?:"暂无法读取或已删除"}\n\n${response.optString("detail","云端已更新，请选择保留哪一份。")}")
            .setNegativeButton("稍后处理",null)
            .setNeutralButton("放弃本机修改"){_,_->WorkspaceStore(this).use{it.discard(op.getString("operation_id"))};render();Reminders.schedule(this)}
        if(review!=null && current!=null) {
            dialog.setMessage(null as CharSequence?).setView(review.view).setPositiveButton("保存选择"){_,_->
            op.put("values",review.values())
            if(op.getString("kind")=="weight")op.getJSONObject("values").put("expected_revision",current.getJSONObject("record").getInt("revision"))
            val old=op.getString("operation_id");op.put("operation_id",Protocol.id()).put("version",current.getString("version")).put("action","update")
            runCatching{WorkspaceStore(this).use{it.resolve(old,op)}}.onFailure{notice="本机内容已变化，请再次核对"};render()
            }
        }
        dialog.show()
    }
    private fun sync(automatic:Boolean=false) {
        if(busy)return
        busy=true;render()
        worker.execute {
            val result=try{WorkspaceSync(this).run().also{BackgroundSync.schedule(this);Reminders.catchUp(this)}}catch(e:Exception){"同步未完成，本机内容已保留：${e.message?:"请检查网络"}"}
            runOnUiThread{busy=false;notice=result;render();if(!automatic)Toast.makeText(this,result,Toast.LENGTH_LONG).show()}
        }
    }
    private fun permissions() {
        val form=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(28,8,28,8)}
        form.addView(label("提醒需要允许通知；精确提醒还需系统闹钟权限。后台省电限制或强行停止应用可能阻止提醒，服务端仍保留任务记录。"))
        form.addView(button("允许显示提醒通知"){if(Build.VERSION.SDK_INT>=33)requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS),51)})
        form.addView(button("发送一条测试提醒"){if(!Reminders.deliver(this,"test-"+Protocol.id(),"提醒通知测试成功"))Toast.makeText(this,"请先允许应用显示通知",Toast.LENGTH_LONG).show()})
        form.addView(button("打开精确提醒权限"){if(Build.VERSION.SDK_INT>=31)startActivity(Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,Uri.parse("package:$packageName")))})
        val prefs=getSharedPreferences("capture",MODE_PRIVATE)
        form.addView(label("通知采集默认关闭，只采集你选择的应用；常见验证码通知会跳过，其他内容仍可能包含个人信息。先保存范围，再到系统授权。"))
        var selected=prefs.getStringSet("packages",emptySet()).orEmpty().toSet()
        val packages=label("已选择${selected.size}个应用");form.addView(packages)
        form.addView(button("选择可以采集通知的应用"){
            val query=Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
            @Suppress("DEPRECATION") val apps=packageManager.queryIntentActivities(query,0).filter{it.activityInfo.packageName!=packageName}.distinctBy{it.activityInfo.packageName}.sortedBy{it.loadLabel(packageManager).toString()}
            val checked=BooleanArray(apps.size){apps[it].activityInfo.packageName in selected}
            AlertDialog.Builder(this).setTitle("允许采集的应用").setMultiChoiceItems(apps.map{it.loadLabel(packageManager).toString()}.toTypedArray(),checked){_,i,on->checked[i]=on}
                .setNegativeButton("取消",null).setPositiveButton("选择完成"){_,_->selected=apps.indices.filter{checked[it]}.map{apps[it].activityInfo.packageName}.toSet();packages.text="已选择${selected.size}个应用，请保存采集范围"}.show()
        })
        val enabled=Switch(this).apply{text="允许采集所选应用的通知";isChecked=prefs.getBoolean("enabled",false)};form.addView(enabled)
        form.addView(button("保存采集范围"){
            val values=selected
            if(values.size>30||values.any{!Regex("[A-Za-z0-9_.]+").matches(it)})Toast.makeText(this,"请检查包名，最多30个",Toast.LENGTH_LONG).show()
            else {prefs.edit().putStringSet("packages",values).putBoolean("enabled",enabled.isChecked).commit();Toast.makeText(this,"采集范围已保存",Toast.LENGTH_SHORT).show()}
        })
        form.addView(button("到系统授权通知读取"){startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))})
        form.addView(button("开启后台同步"){BackgroundSync.enable(this);Toast.makeText(this,"已申请后台同步，执行时间由系统调度",Toast.LENGTH_LONG).show()})
        form.addView(button("暂停后台同步"){BackgroundSync.cancel(this)})
        val scroll=ScrollView(this);scroll.addView(form)
        AlertDialog.Builder(this).setTitle("提醒与采集权限").setView(scroll).setPositiveButton("完成",null).show()
    }
    override fun onResume(){super.onResume();if(::root.isInitialized){Reminders.schedule(this);if(runCatching{Credentials(this).load()}.getOrNull()!=null)sync(true)}}
    override fun onDestroy(){worker.shutdown();super.onDestroy()}
}
