package cn.personalmemory.companion

import org.json.JSONObject

internal object WorkspaceProtocol {
    val optional = setOf("food","diet","weight")
    private val core = listOf("memory","reminder","notification","event")
    fun kinds(status: JSONObject): Set<String> {
        val supported = status.optJSONArray("workspace_kinds")
            ?: return (core + optional).toSet()
        val advertised = (0 until supported.length()).map { supported.getString(it) }.toSet()
        check(advertised.containsAll(core)) { "服务端授权不完整，已保留离线资料" }
        return (core + optional).filter { it in advertised }.toSet()
    }
}

// A page sequence is disposable until fully validated and committed in one transaction.
internal class WorkspacePages(val known: String?, private val negotiated: Boolean, private val allowDelta: Boolean = false) {
    val rows = mutableListOf<JSONObject>()
    private val ids = mutableSetOf<String>()
    var total: Int? = null
        private set
    private var expectedRows: Int? = null
    var delta = false
        private set
    var stamp = ""
        private set
    var unchanged = false
        private set
    fun query(): String {
        val condition = when {
            !negotiated -> ""
            rows.isNotEmpty() -> "&expected=$stamp"
            known != null && hash.matches(known) -> "&known=$known"
            else -> ""
        }
        val extra = when {
            !allowDelta || !negotiated || known == null || !hash.matches(known) -> ""
            rows.isEmpty() -> "&delta=true"
            delta -> "&delta=true&known=$known"
            else -> ""
        }
        return "&offset=${rows.size}$condition$extra"
    }
    fun accept(page: JSONObject): Boolean {
        val token = page.getString("snapshot")
        check(hash.matches(token) && (stamp.isEmpty() || stamp == token)) { "资料正在更新，请再次同步" }
        stamp = token
        check(page.getInt("offset") == rows.size && page.has("next_offset")) { "资料分页不完整" }
        if (negotiated) {
            val size = page.getInt("total")
            check(size in 0..20000 && (total == null || total == size)) { "记录数量异常" }
            total = size
            val partial = page.optBoolean("delta")
            check(rows.isEmpty() || partial == delta) { "同步模式发生变化" }
            delta = partial
            if (delta) check(allowDelta && known != null && known == page.getString("base") && token != known)
            val count = if (delta) page.getInt("changes_count") else size
            check(count in 0..20000 && (expectedRows == null || expectedRows == count))
            expectedRows = count
        }
        val items = page.getJSONArray("items")
        unchanged = page.optBoolean("unchanged")
        check(!page.optBoolean("delta") || (negotiated && !unchanged))
        if (unchanged) {
            check(negotiated && rows.isEmpty() && known == stamp && items.length() == 0 && page.isNull("next_offset"))
            return false
        }
        for (i in 0 until items.length()) {
            val row = items.getJSONObject(i)
            check(ids.add(row.getString("id")) && rows.size < 20000) { "移动缓存超限或记录重复" }
            if (allowDelta) {
                check(row.has("record"))
                if (row.isNull("record")) check(delta && row.getString("version").isEmpty())
                else check(row.getJSONObject("record").getString("id") == row.getString("id") && hash.matches(row.getString("version")))
            }
            rows.add(row)
        }
        val more = !page.isNull("next_offset")
        if (more) check(items.length() > 0 && page.getInt("next_offset") == rows.size)
        expectedRows?.let { check(if (more) rows.size < it else rows.size == it) { "资料分页不完整" } }
        return more
    }
    companion object { private val hash = Regex("[a-f0-9]{64}") }
}
