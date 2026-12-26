package cn.personalmemory.companion

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class WorkspaceProtocolTest {
    private val hash = "a".repeat(64)
    private fun page() = JSONObject("""{"items":[{"id":"a"}],"offset":0,"snapshot":"$hash","next_offset":1,"total":2}""")
    @Test fun capabilities() {
        assertTrue("weight" in WorkspaceProtocol.kinds(JSONObject()))
        val status = JSONObject("""{"workspace_kinds":["memory","notification","event","reminder"]}""")
        assertEquals(listOf("memory","reminder","notification","event"), WorkspaceProtocol.kinds(status).toList())
    }
    @Test fun legacy() {
        val pages = WorkspacePages(hash,false)
        assertEquals("&offset=0",pages.query())
        assertFalse(pages.accept(page().put("next_offset",JSONObject.NULL).apply { remove("total") }))
    }
    @Test fun unchanged() {
        val pages = WorkspacePages(hash,true)
        assertEquals("&offset=0&known=$hash",pages.query())
        val same = page().put("items",org.json.JSONArray()).put("unchanged",true).put("next_offset",JSONObject.NULL)
        assertFalse(pages.accept(same))
        assertTrue(pages.unchanged)
        assertThrows(IllegalStateException::class.java){WorkspacePages(null,true).accept(same)}
    }
    @Test fun validatePages() {
        fun first() = WorkspacePages(null,true).apply { assertTrue(accept(page())) }
        fun last() = page().put("offset",1).put("next_offset",JSONObject.NULL)
        assertEquals("&offset=1&expected=$hash",first().query())
        assertThrows(IllegalStateException::class.java){first().accept(last())}
        assertThrows(IllegalStateException::class.java){first().accept(last().put("snapshot","b".repeat(64)))}
        assertThrows(IllegalStateException::class.java){WorkspacePages(null,true).accept(page().put("next_offset",JSONObject.NULL))}
        val pages = first()
        assertFalse(pages.accept(last().apply{getJSONArray("items").getJSONObject(0).put("id","b")}))
        assertEquals(2,pages.rows.size)
    }
}
