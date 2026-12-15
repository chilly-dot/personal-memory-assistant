package cn.personalmemory.companion

import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

class Api(private val endpoint: String, private val token: String = "") {
    class Failure(val status: Int, val response: JSONObject) : Exception(response.optString("detail", "请求失败 HTTP $status"))
    fun call(path: String, body: JSONObject? = null): JSONObject {
        val connection = URL(endpoint + "/api/mobile/" + path).openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = 12000; connection.readTimeout = 20000; connection.instanceFollowRedirects = false
            connection.setRequestProperty("Accept", "application/json")
            if (token.isNotEmpty()) connection.setRequestProperty("Authorization", "Bearer $token")
            if (body != null) {
                connection.requestMethod = "POST"; connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
            val text = stream?.use { input ->
                val buffer = java.io.ByteArrayOutputStream(); val chunk = ByteArray(8192)
                while (true) { val count = input.read(chunk); if (count < 0) break; buffer.write(chunk, 0, count); check(buffer.size() <= 8*1024*1024) { "同步响应过大，请联系维护者" } }
                buffer.toString("UTF-8")
            }.orEmpty()
            val data = try { JSONObject(text) } catch (_: Exception) { JSONObject().put("detail", "服务器返回了无法识别的内容 HTTP $status") }
            if (status !in 200..299) throw Failure(status, data)
            return data
        } finally { connection.disconnect() }
    }
}
