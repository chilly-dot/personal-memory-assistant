package cn.personalmemory.companion

import android.app.Notification
import android.content.Context
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import org.json.JSONObject

class CaptureService:NotificationListenerService() {
    private val executor=java.util.concurrent.ThreadPoolExecutor(1,1,0L,java.util.concurrent.TimeUnit.MILLISECONDS,java.util.concurrent.ArrayBlockingQueue<Runnable>(100),java.util.concurrent.ThreadPoolExecutor.DiscardPolicy())
    override fun onNotificationPosted(sbn:StatusBarNotification) {
        val prefs=getSharedPreferences("capture",Context.MODE_PRIVATE)
        if(!prefs.getBoolean("enabled",false)||sbn.packageName==packageName)return
        if(sbn.packageName !in prefs.getStringSet("packages",emptySet()).orEmpty())return
        if(sbn.notification.flags and Notification.FLAG_GROUP_SUMMARY!=0)return
        val title=sbn.notification.extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty().take(300)
        val text=(sbn.notification.extras.getCharSequence(Notification.EXTRA_BIG_TEXT)?:sbn.notification.extras.getCharSequence(Notification.EXTRA_TEXT))?.toString().orEmpty().take(10000)
        if(text.isBlank())return
        // Skip common authentication notifications; this is filtering, not a
        // promise that other apps' sensitive text can always be recognized.
        if(Regex("验证码|动态码|校验码|verification\\s*code|one.?time|\\bOTP\\b",RegexOption.IGNORE_CASE).containsMatchIn(title+text))return
        val key=java.security.MessageDigest.getInstance("SHA-256").digest((sbn.packageName+sbn.key+sbn.postTime+title+text).toByteArray()).joinToString(""){"%02x".format(it)}
        val op=JSONObject().put("operation_id",key.take(32)).put("item_id",key.take(32)).put("kind","notification").put("action","create")
            .put("values",JSONObject().put("package",sbn.packageName).put("title",title).put("text",text).put("posted_at",sbn.postTime).put("source_key",key))
        executor.execute {synchronized(WorkspaceSync.lock) {
            if(!prefs.getBoolean("enabled",false)||sbn.packageName !in prefs.getStringSet("packages",emptySet()).orEmpty())return@synchronized
            try {WorkspaceStore(this).use {store ->store.queue(op)}} catch(_:Exception) { /* Repeated updates never overwrite queued evidence. */ }
        }}
    }
    override fun onDestroy(){executor.shutdown();super.onDestroy()}
}
