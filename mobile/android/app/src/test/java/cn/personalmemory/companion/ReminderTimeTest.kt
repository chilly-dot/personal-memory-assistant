package cn.personalmemory.companion

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.time.ZonedDateTime

class ReminderTimeTest {
    private fun row()=JSONObject().put("title","合成健身").put("time","18:00").put("enabled",true).put("weekdays",JSONArray(listOf(0,2,4)))
    @Test fun weekdayAndTimezoneAreStable() {
        val next=ReminderTime.next(row(),ZonedDateTime.parse("2026-12-14T09:00:00Z"))!!
        assertEquals("2026-12-14T18:00+08:00[Asia/Shanghai]",next.toString())
    }
    @Test fun missedAlarmDoesNotLoopOrRingAgainToday() {
        val next=ReminderTime.next(row(),ZonedDateTime.parse("2026-12-14T18:00:01+08:00"))!!
        assertEquals("2026-12-16",next.toLocalDate().toString())
    }
    @Test fun disabledReminderDoesNotSchedule() {
        assertNull(ReminderTime.next(row().put("enabled",false),ZonedDateTime.parse("2026-12-14T09:00:00Z")))
    }
    @Test fun occurrenceMatchesCloudAndDifferentDaysStayDistinct() {
        val a=Reminders.occurrence("a".repeat(32),"2026-12-14")
        assertEquals("d782108bfab5011df785e613e98ea6b9",a)
        assertEquals(a,Reminders.occurrence("a".repeat(32),"2026-12-14"))
        assertNotEquals(a,Reminders.occurrence("a".repeat(32),"2026-12-15"))
        assertEquals(32,a.length)
    }
}
