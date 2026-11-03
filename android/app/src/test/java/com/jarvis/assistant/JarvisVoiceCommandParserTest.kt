package com.jarvis.assistant

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class JarvisVoiceCommandParserTest {
    @Test
    fun parsesExplicitCallCommand() {
        val action = JarvisVoiceCommandParser.parse("call 9876543210")
        assertTrue(action is PendingAction.Call)
        assertEquals("9876543210", (action as PendingAction.Call).number)
    }

    @Test
    fun parsesExplicitAlarmCommand() {
        val action = JarvisVoiceCommandParser.parse("set alarm for 7 pm")
        assertTrue(action is PendingAction.Alarm)
        action as PendingAction.Alarm
        assertEquals(19, action.hour)
        assertEquals(0, action.minute)
    }

    @Test
    fun parsesExplicitTimerCommand() {
        val action = JarvisVoiceCommandParser.parse("set timer for 5 minutes")
        assertTrue(action is PendingAction.Timer)
        assertEquals(300, (action as PendingAction.Timer).seconds)
    }

    @Test
    fun parsesExplicitReminderCommand() {
        val action = JarvisVoiceCommandParser.parse("remind me in 10 minutes to drink water")
        assertTrue(action is PendingAction.Reminder)
        action as PendingAction.Reminder
        assertEquals(600_000L, action.delayMillis)
        assertEquals("drink water", action.message)
    }

    @Test
    fun rejectsIncidentalCallMention() {
        assertNull(JarvisVoiceCommandParser.parse("I will call 9876543210 later"))
    }

    @Test
    fun rejectsTrailingTextAfterAlarmIntent() {
        assertNull(JarvisVoiceCommandParser.parse("please set alarm for 7 pm after I finish"))
    }

    @Test
    fun rejectsIncidentalTimerMention() {
        assertNull(JarvisVoiceCommandParser.parse("I like the word timer but no timer intent"))
    }
}
