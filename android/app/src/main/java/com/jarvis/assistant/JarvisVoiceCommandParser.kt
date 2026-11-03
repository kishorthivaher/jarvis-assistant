package com.jarvis.assistant

/** Pure, side-effect-free parser for explicit JARVIS Android voice actions. */
internal sealed class PendingAction(val title: String, val description: String) {
    class Call(val number: String) : PendingAction("Place call?", "Open the phone dialer for $number?")
    class Sms(val number: String, val body: String) :
        PendingAction("Prepare message?", "Open your SMS app with this message to $number:\n\n$body")
    class Email(val address: String, val subject: String, val body: String) :
        PendingAction("Prepare email?", "Open your email app to:\n$address\n\nSubject: $subject\n\n" + (body.ifBlank { "(No message body)" }) + "\n\nJARVIS will not send it automatically.")
    class Alarm(val hour: Int, val minute: Int) :
        PendingAction("Set alarm?", "Open Clock to set an alarm for %02d:%02d.".format(hour, minute))
    class Timer(val seconds: Int) :
        PendingAction("Start timer?", "Open Clock to start a timer for ${seconds / 60} minutes and ${seconds % 60} seconds.")
    class ContactCall(val name: String) :
        PendingAction("Choose contact?", "Open your contacts and select $name. JARVIS will then open the dialer for your confirmation.")
    class Reminder(val delayMillis: Long, val message: String, val delayLabel: String) :
        PendingAction("Set reminder?", "Notify you in $delayLabel:\n\n$message")
    class FilePicker(val mimeType: String, val label: String) :
        PendingAction("Find $label?", "Open Android's file picker so you can choose a $label. JARVIS will only access the item you select.")
    class DeletePhoto :
        PendingAction("Choose a photo to delete?", "Select one photo in your gallery. Android will show its own final deletion confirmation; nothing is deleted unless you approve it.")
}

internal object JarvisVoiceCommandParser {
    fun parse(raw: String): PendingAction? {
        val text = raw.trim()

        val emailMatch = Regex(
            """(?:send|compose|write|email)\s+(?:an?\s+)?email\s+to\s+([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})(?:\s+subject\s+(.+?))?(?:\s+(?:saying|with\s+body|body)\s+(.+))?$""",
            RegexOption.IGNORE_CASE
        ).matchEntire(text)
        if (emailMatch != null) {
            val address = emailMatch.groupValues[1].trim()
            val subject = emailMatch.groupValues[2].trim().take(160)
            val body = emailMatch.groupValues[3].trim().take(4000)
            if (address.length <= 254 && !address.contains("..")) {
                return PendingAction.Email(address, subject, body)
            }
        }

        val callMatch = Regex("""(?:call|dial|phone)\s+(?:number\s+)?([+0-9][0-9\s-]{7,18})""", RegexOption.IGNORE_CASE).matchEntire(text)
        if (callMatch != null) {
            val number = callMatch.groupValues[1].replace(Regex("""[\s-]"""), "")
            if (number.count { it.isDigit() } in 8..15) return PendingAction.Call(number)
        }

        val smsMatch = Regex(
            """(?:send|text)\s+(?:a\s+)?(?:message|sms)\s+to\s+([+0-9][0-9\s-]{7,18})\s+(?:saying|message|that)\s+(.+)""", RegexOption.IGNORE_CASE
        ).matchEntire(text)
        if (smsMatch != null) {
            val number = smsMatch.groupValues[1].replace(Regex("""[\s-]"""), "")
            val body = smsMatch.groupValues[2].trim()
            if (number.count { it.isDigit() } in 8..15 && body.isNotBlank()) {
                return PendingAction.Sms(number, body)
            }
        }

        val alarmMatch = Regex(
            """(?:set\s+)?alarm(?:\s+(?:for|at))?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?""", RegexOption.IGNORE_CASE
        ).matchEntire(text)
        if (alarmMatch != null) {
            var hour = alarmMatch.groupValues[1].toIntOrNull() ?: return null
            val minute = alarmMatch.groupValues[2].ifBlank { "0" }.toIntOrNull() ?: return null
            val meridiem = alarmMatch.groupValues[3]
            if (minute !in 0..59 || hour !in 0..23) return null
            if (meridiem == "pm" && hour in 1..11) hour += 12
            if (meridiem == "am" && hour == 12) hour = 0
            return PendingAction.Alarm(hour, minute)
        }

        val timerMatch = Regex(
            """(?:set\s+)?timer\s+(?:for\s+)?(\d{1,3})\s*(seconds?|secs?|minutes?|mins?)""", RegexOption.IGNORE_CASE
        ).matchEntire(text)
        if (timerMatch != null) {
            val amount = timerMatch.groupValues[1].toIntOrNull() ?: return null
            val unit = timerMatch.groupValues[2]
            val seconds = amount * if (unit.startsWith("min", ignoreCase = true)) 60 else 1
            if (seconds in 1..86400) return PendingAction.Timer(seconds)
        }

        val reminderMatch = Regex(
            """remind\s+me\s+in\s+(\d{1,5})\s*(seconds?|secs?|minutes?|mins?|hours?)\s+to\s+(.+)""",
            RegexOption.IGNORE_CASE
        ).matchEntire(text)
        if (reminderMatch != null) {
            val amount = reminderMatch.groupValues[1].toLongOrNull() ?: return null
            val unit = reminderMatch.groupValues[2].lowercase()
            val message = reminderMatch.groupValues[3].trim().take(500)
            val multiplier = when {
                unit.startsWith("hour") -> 3_600_000L
                unit.startsWith("min") -> 60_000L
                else -> 1_000L
            }
            val delay = amount * multiplier
            if (delay in 1_000L..604_800_000L && message.isNotBlank()) {
                return PendingAction.Reminder(delay, message, "$amount $unit")
            }
        }

        if (Regex("""(?:delete|remove|erase)\s+(?:my\s+)?(?:photos?|images?|pictures?)\b""", RegexOption.IGNORE_CASE).matches(text)) {
            return PendingAction.DeletePhoto()
        }

        val fileMatch = Regex(
            """(?:find|search|open|show|browse|locate|get)\s+(?:my\s+)?(?:.*?\s+)?(photos?|images?|pictures?|videos?|pdfs?|documents?|files?)\b""",
            RegexOption.IGNORE_CASE
        ).matchEntire(text)
        if (fileMatch != null) {
            val requested = fileMatch.groupValues[1].lowercase()
            val (mimeType, label) = when {
                requested.startsWith("photo") || requested.startsWith("image") || requested.startsWith("picture") -> "image/*" to "photo"
                requested.startsWith("video") -> "video/*" to "video"
                requested.startsWith("pdf") -> "application/pdf" to "PDF file"
                requested.startsWith("document") -> "application/*" to "document"
                else -> "*/*" to "file"
            }
            return PendingAction.FilePicker(mimeType, label)
        }

        val contactMatch = Regex("""(?:call|dial|phone)\s+([A-Za-z][A-Za-z .'-]{1,59})""", RegexOption.IGNORE_CASE).matchEntire(text)
        if (contactMatch != null) {
            val name = contactMatch.groupValues[1].trim()
            if (name.isNotBlank() && !name.equals("number", ignoreCase = true)) {
                return PendingAction.ContactCall(name)
            }
        }
        return null
    }

}
