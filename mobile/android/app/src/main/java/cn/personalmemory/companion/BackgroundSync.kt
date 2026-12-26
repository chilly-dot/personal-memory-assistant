package cn.personalmemory.companion

import android.app.job.*
import android.content.*
import java.util.concurrent.Executors

object BackgroundSync {
    fun schedule(context:Context) {
        if(!context.getSharedPreferences("background",Context.MODE_PRIVATE).getBoolean("enabled",true))return
        if(runCatching{Credentials(context).load()}.getOrNull()==null)return
        if(context.getSystemService(JobScheduler::class.java).getPendingJob(21701)!=null)return
        val job=JobInfo.Builder(21701,ComponentName(context,SyncJob::class.java))
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).setPeriodic(15*60*1000L)
            .setBackoffCriteria(30000,JobInfo.BACKOFF_POLICY_EXPONENTIAL).build()
        context.getSystemService(JobScheduler::class.java).schedule(job)
    }
    fun enable(context:Context) {context.getSharedPreferences("background",Context.MODE_PRIVATE).edit().putBoolean("enabled",true).commit();schedule(context)}
    fun cancel(context:Context) {context.getSharedPreferences("background",Context.MODE_PRIVATE).edit().putBoolean("enabled",false).commit();context.getSystemService(JobScheduler::class.java).cancel(21701)}
}

class SyncJob:JobService() {
    private val executor=Executors.newSingleThreadExecutor()
    private val generation=java.util.concurrent.atomic.AtomicInteger()
    override fun onStartJob(params:JobParameters):Boolean {
        val ticket=generation.incrementAndGet()
        executor.execute {
            var retry=false
            try {
                synchronized(WorkspaceSync.lock) {
                val c=Credentials(this).load()
                if(c!=null) {
                    LocalStore(this).use {Sync(it,c){ticket!=generation.get()}.run()};Credentials(this).save(c)
                    WorkspaceSync(this){ticket!=generation.get()}.run();Reminders.catchUp(this)
                }
                }
            } catch(e:Api.Failure){if(e.status in listOf(401,403)){BackgroundSync.cancel(this);retry=false}else retry=true}
            catch(_:Exception){retry=true}
            if(ticket==generation.get())jobFinished(params,retry)
        }
        return true
    }
    override fun onStopJob(params:JobParameters):Boolean {generation.incrementAndGet();return true}
    override fun onDestroy(){generation.incrementAndGet();executor.shutdown();super.onDestroy()}
}
