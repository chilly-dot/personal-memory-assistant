package cn.personalmemory.companion

import android.Manifest
import android.app.*
import android.content.*
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import java.time.*
import org.json.JSONObject

object ReminderTime {
    fun next(row:JSONObject,now:ZonedDateTime):ZonedDateTime? {
        if(!row.optBoolean("enabled",true))return null
        val zone=ZoneId.of("Asia/Shanghai");val local=now.withZoneSameInstant(zone)
        val days=row.getJSONArray("weekdays");val allowed=(0 until days.length()).map{days.getInt(it)}.toSet()
        val time=LocalTime.parse(row.getString("time"))
        return (0L..7L).map{local.toLocalDate().plusDays(it).atTime(time).atZone(zone)}.firstOrNull{it.isAfter(local.plusSeconds(1))&&it.dayOfWeek.value-1 in allowed}
    }
}

object Reminders {
    private const val CHANNEL="daily-reminders"
    private fun intent(context:Context,id:String)=Intent(context,ReminderReceiver::class.java).setData(Uri.parse("pm-reminder://alarm/$id"))
    private fun pending(context:Context,id:String,title:String="",scheduled:Long=0)=PendingIntent.getBroadcast(context,0,intent(context,id).putExtra("id",id).putExtra("title",title).putExtra("scheduled",scheduled),PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
    fun occurrence(id:String,day:String):String = java.security.MessageDigest.getInstance("SHA-256").digest((id+day).toByteArray()).joinToString(""){"%02x".format(it)}.take(32)
    @Synchronized fun schedule(context:Context) {
        val prefs=context.getSharedPreferences("reminders",Context.MODE_PRIVATE)
        val manager=context.getSystemService(AlarmManager::class.java)
        val rows=WorkspaceStore(context).use { store ->
            val data=store.records("reminder").associate {it.getString("id") to it.getJSONObject("record")}.toMutableMap()
            for(item in store.pending()) {
                val op=item.getJSONObject("operation")
                if(op.getString("kind")!="reminder"||!item.isNull("conflict"))continue
                val id=op.getString("item_id")
                if(op.getString("action")=="delete")data.remove(id) else data[id]=JSONObject(op.getJSONObject("values").toString()).put("id",id)
            }
            data
        }
        val active=mutableSetOf<String>()
        for((id,row) in rows.entries.take(100)) {
            val next=ReminderTime.next(row,ZonedDateTime.now())?:continue
            active.add(id);val p=pending(context,id,row.getString("title"),next.toInstant().toEpochMilli())
            try {
                if(Build.VERSION.SDK_INT<31||manager.canScheduleExactAlarms())manager.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,next.toInstant().toEpochMilli(),p)
                else manager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,next.toInstant().toEpochMilli(),p)
            }catch(_:SecurityException){manager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,next.toInstant().toEpochMilli(),p)}
        }
        for(id in prefs.getStringSet("active",emptySet()).orEmpty()-active)manager.cancel(pending(context,id))
        prefs.edit().putStringSet("active",active).commit()
    }
    fun deliver(context:Context,id:String,title:String):Boolean {
        if(Build.VERSION.SDK_INT>=33&&context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)return false
        val manager=context.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel(CHANNEL,"健身与日常提醒",NotificationManager.IMPORTANCE_HIGH))
        if(!manager.areNotificationsEnabled())return false
        val prefs=context.getSharedPreferences("reminders",Context.MODE_PRIVATE)
        if(prefs.getBoolean("done:$id",false))return true
        val click=PendingIntent.getActivity(context,0,Intent(context,MainActivity::class.java),PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val notification=Notification.Builder(context,CHANNEL).setSmallIcon(android.R.drawable.ic_popup_reminder)
            .setContentTitle("个人记忆提醒").setContentText(title).setVisibility(Notification.VISIBILITY_PRIVATE)
            .setContentIntent(click).setAutoCancel(true).setOnlyAlertOnce(true).build()
        manager.notify(id,0,notification)
        prefs.edit().putBoolean("done:$id",true).commit();return true
    }
    fun catchUp(context:Context) {
        val now=Instant.now()
        WorkspaceStore(context).use { store ->
            for(wrapped in store.records("event")) {
                val row=wrapped.getJSONObject("record")
                val due=LocalDate.parse(row.getString("day")).atTime(LocalTime.parse(row.getString("time"))).atZone(ZoneId.of("Asia/Shanghai")).toInstant()
                if(!due.isAfter(now)&&Duration.between(due,now).toMinutes()<=120)deliver(context,row.getString("id"),"补提醒 · "+row.getString("title"))
            }
        }
    }
}

class ReminderReceiver:BroadcastReceiver() {
    override fun onReceive(context:Context,intent:Intent) {
        val id=intent.getStringExtra("id")?:return
        val time=intent.getLongExtra("scheduled",0)
        if(time<=0)return
        val day=Instant.ofEpochMilli(time).atZone(ZoneId.of("Asia/Shanghai")).toLocalDate().toString()
        Reminders.deliver(context,Reminders.occurrence(id,day),intent.getStringExtra("title")?:"日常打卡时间到了")
        Reminders.schedule(context)
    }
}

class RestoreReceiver:BroadcastReceiver() {
    override fun onReceive(context:Context,intent:Intent) {
        if(intent.action !in setOf(Intent.ACTION_BOOT_COMPLETED,Intent.ACTION_TIME_CHANGED,Intent.ACTION_TIMEZONE_CHANGED,AlarmManager.ACTION_SCHEDULE_EXACT_ALARM_PERMISSION_STATE_CHANGED))return
        Reminders.schedule(context);BackgroundSync.schedule(context)
    }
}
