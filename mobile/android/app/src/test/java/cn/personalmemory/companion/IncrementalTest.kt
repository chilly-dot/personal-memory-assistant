package cn.personalmemory.companion

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class IncrementalTest {
    private val base="a".repeat(64)
    private val stamp="b".repeat(64)
    private fun first()=JSONObject("""{"base":"$base","snapshot":"$stamp","delta":true,"offset":0,"total":56,"changes_count":2,"items":[{"id":"x","record":{"id":"x"},"version":"$stamp"}],"next_offset":1}""")
    private fun last()=JSONObject("""{"base":"$base","snapshot":"$stamp","delta":true,"offset":1,"total":56,"changes_count":2,"items":[{"id":"y","record":null,"version":""}],"next_offset":null}""")
    @Test fun deletionAndUpdate() {
        val p=WorkspacePages(base,true,true)
        assertTrue(p.query().contains("delta=true"))
        assertTrue(p.accept(first()))
        assertTrue(p.query().contains("expected=$stamp"))
        assertTrue(p.query().contains("known=$base"))
        assertFalse(p.accept(last()))
        assertTrue(p.delta)
        assertEquals(2,p.rows.size)
        assertTrue(p.rows.last().isNull("record"))
    }
    @Test fun cannotMixSnapshots() {
        val p=WorkspacePages(base,true,true)
        assertTrue(p.accept(first()))
        assertThrows(IllegalStateException::class.java){p.accept(last().put("base",stamp))}
        assertThrows(IllegalStateException::class.java){p.accept(last().put("changes_count",1))}
        assertThrows(IllegalStateException::class.java){p.accept(last().put("delta",false))}
    }
    @Test fun fallback() {
        val p=WorkspacePages(base,true,true)
        assertFalse(p.accept(first().put("delta",false).put("total",1).put("next_offset",JSONObject.NULL)))
        assertFalse(p.delta)
    }
    @Test fun mergeChoice() {
        val local=JSONObject("""{"title":"我的标题","notes":"本机","due_at":"2026-01-01"}""")
        val shared=JSONObject("""{"title":"云标题","notes":"云端","due_at":null}""")
        val result=ConflictFields.merge(local,shared,setOf("notes","due_at"))
        assertEquals("我的标题",result.getString("title"))
        assertEquals("云端",result.getString("notes"))
        assertTrue(result.isNull("due_at"))
        assertEquals("本机",local.getString("notes"))
        assertThrows(IllegalArgumentException::class.java){ConflictFields.merge(local,shared,setOf("id"))}
    }
}
