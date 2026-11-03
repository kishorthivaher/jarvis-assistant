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
    fun parsesExplicitSmsCommand() {
        val action = JarvisVoiceCommandParser.parse("send message to 9876543210 saying hello there")
        assertTrue(action is PendingAction.Sms)
        action as PendingAction.Sms
        assertEquals("9876543210", action.number)
        assertEquals("hello there", action.body)
    }

    @Test
    fun parsesExplicitEmailCommand() {
        val action = JarvisVoiceCommandParser.parse(
            "send email to boss@example.com subject Status saying Build is ready"
        )
        assertTrue(action is PendingAction.Email)
        action as PendingAction.Email
        assertEquals("boss@example.com", action.address)
        assertEquals("Status", action.subject)
        assertEquals("Build is ready", action.body)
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

    @Test
    fun preservesCompleteSmsBodyThroughEndOfCommand() {
        val action = JarvisVoiceCommandParser.parse(
            "send message to 9876543210 saying hello and then do something else"
        )
        assertTrue(action is PendingAction.Sms)
        assertEquals(
            "hello and then do something else",
            (action as PendingAction.Sms).body
        )
    }

    @Test
    fun rejectsIncidentalEmailMention() {
        assertNull(
            JarvisVoiceCommandParser.parse(
                "I might send email to boss@example.com when I get home"
            )
        )
    }

    @Test
    fun rejectsDeletePhotoCommandWithTrailingText() {
        assertNull(JarvisVoiceCommandParser.parse("delete my photos after I review them"))
    }

    @Test
    fun rejectsFilePickerCommandWithTrailingText() {
        assertNull(JarvisVoiceCommandParser.parse("show me photos after work maybe"))
    }

    @Test
    fun rejectsIncidentalContactCallMention() {
        assertNull(JarvisVoiceCommandParser.parse("I should call Alice tomorrow"))
    }

    @Test
    fun parsesExplicitPhotoFileAndContactCommands() {
        assertTrue(JarvisVoiceCommandParser.parse("show my recent photos") is PendingAction.FilePicker)
        assertTrue(JarvisVoiceCommandParser.parse("delete my photos") is PendingAction.DeletePhoto)
        assertTrue(JarvisVoiceCommandParser.parse("call Alice Johnson") is PendingAction.ContactCall)
    }

    @Test
    fun rejectsOutOfRangeAlarmAndTimerValues() {
        assertNull(JarvisVoiceCommandParser.parse("set alarm for 25:90"))
        assertNull(JarvisVoiceCommandParser.parse("set timer for 0 seconds"))
    }

    @Test
    fun acceptsOuterWhitespaceButStillRequiresExactCommand() {
        val action = JarvisVoiceCommandParser.parse("  set timer for 5 minutes  ")
        assertTrue(action is PendingAction.Timer)
        assertEquals(300, (action as PendingAction.Timer).seconds)
    }

}
