package cn.personalmemory.companion

import org.json.JSONObject
import java.net.URI
import java.util.UUID

object Protocol {
    fun id(): String = UUID.randomUUID().toString().replace("-", "")
    fun endpoint(raw: String, debug: Boolean): String {
        val uri = URI(raw.trim())
        require(uri.host != null && uri.rawUserInfo == null && uri.rawQuery == null && uri.rawFragment == null && uri.rawPath.orEmpty() in listOf("", "/")) { "请输入完整 HTTPS 服务地址，不含路径、账号或查询参数" }
        val localDebug = debug && uri.scheme == "http" && uri.host in setOf("127.0.0.1", "localhost", "10.0.2.2")
        require(uri.scheme == "https" || localDebug) { "正式连接必须使用 HTTPS；不要忽略证书错误" }
        return raw.trim().trimEnd('/')
    }
    fun operation(item: String, revision: Long, action: String, values: JSONObject = JSONObject()): JSONObject = JSONObject()
        .put("operation_id", id()).put("item_id", item).put("base_revision", revision).put("action", action).put("values", values)
    fun display(server: JSONObject?, operation: JSONObject?): JSONObject? {
        if (operation == null) return server?.let { JSONObject(it.toString()) }
        return when (operation.getString("action")) {
            "delete" -> null
            "complete" -> JSONObject(server?.toString() ?: "{}").put("status", "completed")
            else -> JSONObject(server?.toString() ?: "{}").also { result ->
                val values = operation.getJSONObject("values")
                values.keys().forEach { key -> result.put(key, values.get(key)) }
                result.put("id", operation.getString("item_id"))
                if (!result.has("status")) result.put("status", "pending")
            }
        }
    }
}
