package cn.personalmemory.companion

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class ProtocolTest {
    @Test fun productionEndpointRequiresHttpsAndNoEmbeddedCredentials() {
        assertEquals("https://pc.example",Protocol.endpoint("https://pc.example/",false))
        for(value in listOf("http://pc.example","https://user:secret@pc.example","https://pc.example/api","https://pc.example?token=secret","https://pc.example#fragment")) {
            try {Protocol.endpoint(value,false);fail(value)}catch(_:IllegalArgumentException){}
        }
        assertEquals("http://10.0.2.2:8000",Protocol.endpoint("http://10.0.2.2:8000",true))
        try {Protocol.endpoint("http://192.0.2.1",true);fail()}catch(_:IllegalArgumentException){}
    }
    @Test fun queuedEditOverlaysServerWithoutDestroyingEitherCopy() {
        val server=JSONObject().put("title","电脑版本").put("notes","保留备注")
        val op=Protocol.operation("a".repeat(32),42,"update",JSONObject().put("title","手机版本"))
        val view=Protocol.display(server,op)!!
        assertEquals("手机版本",view.getString("title"));assertEquals("保留备注",view.getString("notes"))
        assertEquals("电脑版本",server.getString("title"));assertEquals(42,op.getInt("base_revision"))
    }
    @Test fun eachIntentHasNewStableOperationIdentity() {
        val op=Protocol.operation("b".repeat(32),0,"create",JSONObject().put("title","离线任务"))
        val reloaded=JSONObject(op.toString())
        assertEquals(op.getString("operation_id"),reloaded.getString("operation_id"))
        assertNotEquals(op.getString("operation_id"),Protocol.operation("b".repeat(32),0,"create").getString("operation_id"))
        assertEquals("pending",Protocol.display(null,op)!!.getString("status"))
    }
    @Test fun deleteAndCompleteAreOptimisticViews() {
        val server=JSONObject().put("title","任务").put("status","pending")
        assertNull(Protocol.display(server,Protocol.operation("c".repeat(32),1,"delete")))
        assertEquals("completed",Protocol.display(server,Protocol.operation("c".repeat(32),1,"complete"))!!.getString("status"))
        assertEquals("pending",server.getString("status"))
    }
}
