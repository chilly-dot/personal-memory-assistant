package cn.personalmemory.companion

import android.content.Context
import android.graphics.Color
import android.widget.*
import org.json.JSONObject

internal object ConflictFields {
    val labels = linkedMapOf("title" to "标题", "text" to "正文", "notes" to "补充说明",
        "due_at" to "截止时间", "time" to "提醒时间", "weekdays" to "每周重复",
        "enabled" to "启用提醒", "weight_kg" to "体重 (kg)", "note" to "备注")
    fun serverValue(remote:JSONObject,key:String):Any {
        if(key=="title" && remote.has("metadata")) return remote.optJSONObject("metadata")?.optString("title").orEmpty()
        return remote.opt(key) ?: JSONObject.NULL
    }
    fun merge(local:JSONObject, remote:JSONObject, useRemote:Set<String>):JSONObject {
        val result=JSONObject(local.toString())
        for(key in useRemote) {
            require(key in labels && local.has(key))
            result.put(key,serverValue(remote,key))
        }
        return result
    }
}

internal class ConflictReview(context:Context, private val local:JSONObject, private val remote:JSONObject) {
    private val cloud=mutableSetOf<String>()
    val view=ScrollView(context)
    fun values()=ConflictFields.merge(local,remote,cloud)
    init {
        val list=LinearLayout(context).apply{orientation=LinearLayout.VERTICAL;setPadding(36,12,36,8)}
        view.addView(list)
        fun label(text:String,color:Int=Color.DKGRAY) {
            list.addView(TextView(context).apply{this.text=text;setTextColor(color);textSize=16f;setPadding(0,14,0,6)})
        }
        fun show(value:Any)=when(value){
            JSONObject.NULL -> "空"
            true -> "开启"
            false -> "关闭"
            is org.json.JSONArray -> (0 until value.length()).joinToString("、"){"周"+"一二三四五六日"[value.getInt(it)]}
            else -> value.toString().ifBlank{"空"}
        }
        label("逐项核对差异，保存后会在下次同步时再次校验版本。")
        var count=0
        for((key,title) in ConflictFields.labels) {
            if(!local.has(key)) continue
            val a=local.get(key)
            val b=ConflictFields.serverValue(remote,key)
            if(a.toString()==b.toString())continue
            count++
            label(title,Color.rgb(160,76,0))
            val group=RadioGroup(context)
            for((isCloud,value) in listOf(false to a,true to b)) {
                val option=RadioButton(context).apply {
                    id=android.view.View.generateViewId()
                    text=(if(isCloud)"共享端  " else "手机端  ")+show(value)
                    setTextColor(Color.DKGRAY)
                    setOnCheckedChangeListener { _,checked -> if(checked){if(isCloud)cloud.add(key) else cloud.remove(key)} }
                }
                group.addView(option)
                if(!isCloud)group.check(option.id)
            }
            list.addView(group)
        }
        if(count==0)label("可编辑字段相同，可直接保留共享端版本。")
    }
}
