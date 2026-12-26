package cn.personalmemory.companion

import org.json.JSONObject

class Sync(private val local: LocalStore, private val credential: JSONObject,private val cancelled:()->Boolean={false}) {
    var workspaceStatus: JSONObject? = null
        private set
    fun run(): String {
        val api = Api(credential.getString("endpoint"),credential.getString("token"))
        val status = api.call("status")
        check(status.getString("device_id") == credential.getString("device_id")) { "设备身份不匹配，已停止同步" }
        if(status.getString("state") != "approved") return "等待电脑批准。请核对验证码 ${credential.getString("verification")}"
        val knownAccount = credential.optString("account_id")
        check(knownAccount.isEmpty() || knownAccount == status.getString("account_id")) { "账号绑定变化，已停止同步并保留离线修改" }
        local.checkBinding(credential.getString("endpoint"),status.getString("account_id"))
        local.checkWorkspaceBinding(credential.getString("endpoint"),status.getString("account_id"))
        credential.put("account_id",status.getString("account_id"))
        local.bind(credential.getString("endpoint"),credential.getString("device_id"),status.getString("account_id"))
        val scopes=status.optJSONArray("scopes")
        if(scopes!=null && (0 until scopes.length()).any{scopes.getString(it)=="workspace:sync"})workspaceStatus=status
        var sent = 0
        for(operation in local.queued()) {
            check(!cancelled()){"同步已暂停，未完成操作仍保留在本机"}
            try { local.acknowledged(operation,api.call("todos/operations",operation)); sent++ }
            catch(error: Api.Failure) {
                if(error.status == 409 || error.status == 422) local.conflict(operation,error.response)
                else throw error
            }
        }
        var pages = 0
        do {
            check(!cancelled()){"同步已暂停，缓存仍保留在本机"}
            val page = api.call("todos/changes?after=${local.cursor()}")
            local.page(page); pages++
            if(!page.getBoolean("has_more")) break
        } while(pages < 100)
        val rows = local.rows(); val conflicts = rows.count { it.conflict != null }
        if(status.optBoolean("sync_report") && pages < 100)
            api.call("progress",JSONObject().put("scope","todos").put("pending",rows.count{it.operation!=null}).put("conflicts",conflicts))
        return "已同步 $sent 项 · ${rows.count { it.operation != null }} 项待处理 · $conflicts 项冲突" + if(pages==100) " · 还有记录，下次继续" else ""
    }
}
