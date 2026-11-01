package com.jarvis.assistant

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.provider.AlarmClock
import android.webkit.JavascriptInterface
import android.widget.Toast

/**
 * Narrow, confirmation-first bridge between the trusted JARVIS web page and Android.
 * It deliberately supports only explicit, easily validated voice intents.
 */
class JarvisAndroidActionBridge(private val activity: Activity) {

    private sealed class PendingAction(val title: String, val description: String) {
        class Call(val number: String) : PendingAction("Place call?", "Open the phone dialer for $number?")
        class Sms(val number: String, val body: String) :
            PendingAction("Prepare message?", "Open your SMS app with this message to $number:\n\n$body")
        class Alarm(val hour: Int, val minute: Int) :
            PendingAction("Set alarm?", "Open Clock to set an alarm for %02d:%02d.".format(hour, minute))
        class Timer(val seconds: Int) :
            PendingAction("Start timer?", "Open Clock to start a timer for ${seconds / 60} minutes and ${seconds % 60} seconds.")
    }

    @JavascriptInterface
    fun handleVoiceCommand(command: String) {
        if (command.length !in 1..500) return
        val action = parseCommand(command) ?: return
        activity.runOnUiThread { confirmAndRun(action) }
    }

    private fun parseCommand(raw: String): PendingAction? {
        val text = raw.trim().lowercase()

        val callMatch = Regex("""(?:call|dial|phone)\\s+(?:number\\s+)?([+0-9][0-9\\s-]{7,18})""").find(text)
        if (callMatch != null) {
            val number = callMatch.groupValues[1].replace(Regex("""[\\s-]"""), "")
            if (number.count { it.isDigit() } in 8..15) return PendingAction.Call(number)
        }

        val smsMatch = Regex(
            """(?:send|text)\\s+(?:a\\s+)?(?:message|sms)\\s+to\\s+([+0-9][0-9\\s-]{7,18})\\s+(?:saying|message|that)\\s+(.+)"""
        ).find(text)
        if (smsMatch != null) {
            val number = smsMatch.groupValues[1].replace(Regex("""[\\s-]"""), "")
            val body = smsMatch.groupValues[2].trim()
            if (number.count { it.isDigit() } in 8..15 && body.isNotBlank()) {
                return PendingAction.Sms(number, body)
            }
        }

        val alarmMatch = Regex(
            """(?:set\\s+)?alarm(?:\\s+(?:for|at))?\\s+(\\d{1,2})(?::(\\d{2}))?\\s*(am|pm)?"""
        ).find(text)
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
            """(?:set\\s+)?timer\\s+(?:for\\s+)?(\\d{1,3})\\s*(seconds?|secs?|minutes?|mins?)"""
        ).find(text)
        if (timerMatch != null) {
            val amount = timerMatch.groupValues[1].toIntOrNull() ?: return null
            val unit = timerMatch.groupValues[2]
            val seconds = amount * if (unit.startsWith("min")) 60 else 1
            if (seconds in 1..86400) return PendingAction.Timer(seconds)
        }
        return null
    }

    private fun confirmAndRun(action: PendingAction) {
        if (activity.isFinishing || activity.isDestroyed) return
        AlertDialog.Builder(activity)
            .setTitle(action.title)
            .setMessage(action.description)
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Continue") { _, _ -> launch(action) }
            .show()
    }

    private fun launch(action: PendingAction) {
        val intent = when (action) {
            is PendingAction.Call -> Intent(Intent.ACTION_DIAL, Uri.parse("tel:${action.number}"))
            is PendingAction.Sms -> Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:${action.number}")).apply {
                putExtra("sms_body", action.body)
            }
            is PendingAction.Alarm -> Intent(AlarmClock.ACTION_SET_ALARM).apply {
                putExtra(AlarmClock.EXTRA_HOUR, action.hour)
                putExtra(AlarmClock.EXTRA_MINUTES, action.minute)
                putExtra(AlarmClock.EXTRA_MESSAGE, "JARVIS alarm")
                putExtra(AlarmClock.EXTRA_SKIP_UI, false)
            }
            is PendingAction.Timer -> Intent(AlarmClock.ACTION_SET_TIMER).apply {
                putExtra(AlarmClock.EXTRA_LENGTH, action.seconds)
                putExtra(AlarmClock.EXTRA_MESSAGE, "JARVIS timer")
                putExtra(AlarmClock.EXTRA_SKIP_UI, false)
            }
        }

        try {
            if (intent.resolveActivity(activity.packageManager) != null) {
                activity.startActivity(intent)
            } else {
                Toast.makeText(activity, "No compatible app found for this action.", Toast.LENGTH_LONG).show()
            }
        } catch (_: Exception) {
            Toast.makeText(activity, "Could not open the required Android app.", Toast.LENGTH_LONG).show()
        }
    }
}
