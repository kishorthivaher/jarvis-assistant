package com.jarvis.assistant

import android.Manifest
import android.app.Activity
import android.app.AlarmManager
import android.app.AlertDialog
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.AlarmClock
import android.provider.ContactsContract
import android.provider.MediaStore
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
        class AppLaunch(val requestedName: String) :
            PendingAction("Open app?", "Find and open the installed app matching '$requestedName'. If more than one app matches, you can choose one.")
    }

    @JavascriptInterface
    fun handleVoiceCommand(command: String) {
        if (command.length !in 1..500) return
        val action = parseCommand(command) ?: return
        activity.runOnUiThread { confirmAndRun(action) }
    }

    private fun parseCommand(raw: String): PendingAction? {
        val text = raw.trim()

        val emailMatch = Regex(
            """(?:send|compose|write|email)\\s+(?:an?\\s+)?email\\s+to\\s+([A-Z0-9._%+-]+@[A-Z0-9.-]+\\.[A-Z]{2,})(?:\\s+subject\\s+(.+?))?(?:\\s+(?:saying|with\\s+body|body)\\s+(.+))?$""",
            RegexOption.IGNORE_CASE
        ).find(text)
        if (emailMatch != null) {
            val address = emailMatch.groupValues[1].trim()
            val subject = emailMatch.groupValues[2].trim().take(160)
            val body = emailMatch.groupValues[3].trim().take(4000)
            if (address.length <= 254 && !address.contains("..")) {
                return PendingAction.Email(address, subject, body)
            }
        }

        val callMatch = Regex("""(?:call|dial|phone)\s+(?:number\s+)?([+0-9][0-9\s-]{7,18})""", RegexOption.IGNORE_CASE).find(text)
        if (callMatch != null) {
            val number = callMatch.groupValues[1].replace(Regex("""[\s-]"""), "")
            if (number.count { it.isDigit() } in 8..15) return PendingAction.Call(number)
        }

        val smsMatch = Regex(
            """(?:send|text)\s+(?:a\s+)?(?:message|sms)\s+to\s+([+0-9][0-9\s-]{7,18})\s+(?:saying|message|that)\s+(.+)""", RegexOption.IGNORE_CASE
        ).find(text)
        if (smsMatch != null) {
            val number = smsMatch.groupValues[1].replace(Regex("""[\s-]"""), "")
            val body = smsMatch.groupValues[2].trim()
            if (number.count { it.isDigit() } in 8..15 && body.isNotBlank()) {
                return PendingAction.Sms(number, body)
            }
        }

        val alarmMatch = Regex(
            """(?:set\s+)?alarm(?:\s+(?:for|at))?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?""", RegexOption.IGNORE_CASE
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
            """(?:set\s+)?timer\s+(?:for\s+)?(\d{1,3})\s*(seconds?|secs?|minutes?|mins?)""", RegexOption.IGNORE_CASE
        ).find(text)
        if (timerMatch != null) {
            val amount = timerMatch.groupValues[1].toIntOrNull() ?: return null
            val unit = timerMatch.groupValues[2]
            val seconds = amount * if (unit.startsWith("min", ignoreCase = true)) 60 else 1
            if (seconds in 1..86400) return PendingAction.Timer(seconds)
        }

        val reminderMatch = Regex(
            """remind\s+me\s+in\s+(\d{1,5})\s*(seconds?|secs?|minutes?|mins?|hours?)\s+to\s+(.+)""",
            RegexOption.IGNORE_CASE
        ).find(text)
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

        if (Regex("""(?:delete|remove|erase)\s+(?:my\s+)?(?:photos?|images?|pictures?)\b""", RegexOption.IGNORE_CASE).containsMatchIn(text)) {
            return PendingAction.DeletePhoto()
        }

        val fileMatch = Regex(
            """(?:find|search|open|show|browse|locate|get)\s+(?:my\s+)?(?:.*?\s+)?(photos?|images?|pictures?|videos?|pdfs?|documents?|files?)\b""",
            RegexOption.IGNORE_CASE
        ).find(text)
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

        val appMatch = Regex(
            """(?:open|launch|start)\\s+([A-Za-z0-9][A-Za-z0-9 ._+-]{0,39})""",
            RegexOption.IGNORE_CASE
        ).find(text)
        if (appMatch != null) {
            val requestedName = appMatch.groupValues[1].trim()
            if (requestedName.isNotBlank()) return PendingAction.AppLaunch(requestedName)
        }

        val contactMatch = Regex("""(?:call|dial|phone)\s+([A-Za-z][A-Za-z .'-]{1,59})""", RegexOption.IGNORE_CASE).find(text)
        if (contactMatch != null) {
            val name = contactMatch.groupValues[1].trim()
            if (name.isNotBlank() && !name.equals("number", ignoreCase = true)) {
                return PendingAction.ContactCall(name)
            }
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
        if (action is PendingAction.AppLaunch) {
            openInstalledApp(action.requestedName)
            return
        }
        if (action is PendingAction.ContactCall) {
            try {
                activity.startActivityForResult(
                    Intent(Intent.ACTION_PICK, ContactsContract.CommonDataKinds.Phone.CONTENT_URI),
                    REQUEST_PICK_CONTACT
                )
            } catch (_: Exception) {
                Toast.makeText(activity, "Could not open contacts.", Toast.LENGTH_LONG).show()
            }
            return
        }
        if (action is PendingAction.Reminder) {
            scheduleReminderOrRequestPermission(action)
            return
        }
        if (action is PendingAction.Email) {
            val emailIntent = Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:${action.address}")).apply {
                putExtra(Intent.EXTRA_SUBJECT, action.subject)
                putExtra(Intent.EXTRA_TEXT, action.body)
            }
            try {
                activity.startActivity(Intent.createChooser(emailIntent, "Choose email app"))
            } catch (_: Exception) {
                Toast.makeText(activity, "No email app is available on this device.", Toast.LENGTH_LONG).show()
            }
            return
        }
        if (action is PendingAction.DeletePhoto) {
            try {
                val picker = Intent(Intent.ACTION_PICK, MediaStore.Images.Media.EXTERNAL_CONTENT_URI).apply {
                    type = "image/*"
                }
                activity.startActivityForResult(picker, REQUEST_DELETE_PHOTO)
            } catch (_: Exception) {
                Toast.makeText(activity, "Could not open the photo gallery.", Toast.LENGTH_LONG).show()
            }
            return
        }
        if (action is PendingAction.FilePicker) {
            try {
                val picker = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = action.mimeType
                }
                activity.startActivityForResult(picker, REQUEST_PICK_FILE)
            } catch (_: Exception) {
                Toast.makeText(activity, "Could not open the file picker.", Toast.LENGTH_LONG).show()
            }
            return
        }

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
            is PendingAction.ContactCall, is PendingAction.Reminder, is PendingAction.FilePicker, is PendingAction.DeletePhoto, is PendingAction.Email, is PendingAction.AppLaunch -> return
            is PendingAction.Timer -> Intent(AlarmClock.ACTION_SET_TIMER).apply {
                putExtra(AlarmClock.EXTRA_LENGTH, action.seconds)
                putExtra(AlarmClock.EXTRA_MESSAGE, "JARVIS timer")
                putExtra(AlarmClock.EXTRA_SKIP_UI, false)
            }
        }

        try {
            activity.startActivity(intent)
        } catch (_: Exception) {
            Toast.makeText(activity, "Could not open the required Android app.", Toast.LENGTH_LONG).show()
        }
    }

    private fun openInstalledApp(requestedName: String) {
        try {
            val launcherIntent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
            val matches = activity.packageManager.queryIntentActivities(launcherIntent, 0)
                .mapNotNull { info ->
                    val label = info.loadLabel(activity.packageManager)?.toString()?.trim()
                    val packageName = info.activityInfo?.packageName
                    if (label.isNullOrBlank() || packageName.isNullOrBlank()) null
                    else label to packageName
                }
                .distinctBy { it.second }
            val query = requestedName.lowercase().filter { it.isLetterOrDigit() }
            val candidates = matches.filter { (label, _) ->
                val normalized = label.lowercase().filter { it.isLetterOrDigit() }
                normalized == query || normalized.contains(query) || query.contains(normalized)
            }.sortedBy { (label, _) ->
                if (label.lowercase().filter { it.isLetterOrDigit() } == query) 0 else 1
            }

            when {
                candidates.isEmpty() -> Toast.makeText(
                    activity, "No installed app matched '$requestedName'.", Toast.LENGTH_LONG
                ).show()
                candidates.size == 1 -> startSelectedApp(candidates.first().second)
                else -> AlertDialog.Builder(activity)
                    .setTitle("Choose an app")
                    .setItems(candidates.map { it.first }.toTypedArray()) { _, which ->
                        startSelectedApp(candidates[which].second)
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            }
        } catch (_: Exception) {
            Toast.makeText(activity, "Could not search installed apps.", Toast.LENGTH_LONG).show()
        }
    }

    private fun startSelectedApp(packageName: String) {
        try {
            val launchIntent = activity.packageManager.getLaunchIntentForPackage(packageName)
            if (launchIntent == null) {
                Toast.makeText(activity, "This app cannot be launched.", Toast.LENGTH_LONG).show()
            } else {
                activity.startActivity(launchIntent)
            }
        } catch (_: Exception) {
            Toast.makeText(activity, "Could not open the selected app.", Toast.LENGTH_LONG).show()
        }
    }

    private fun scheduleReminderOrRequestPermission(reminder: PendingAction.Reminder) {
        if (Build.VERSION.SDK_INT >= 33 &&
            activity.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            activity.requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST_POST_NOTIFICATIONS)
            Toast.makeText(activity, "Allow notifications, then repeat your reminder command.", Toast.LENGTH_LONG).show()
            return
        }
        scheduleReminder(reminder)
    }

    private fun scheduleReminder(reminder: PendingAction.Reminder) {
        try {
            val intent = Intent(activity, JarvisReminderReceiver::class.java).apply {
                putExtra(JarvisReminderReceiver.EXTRA_MESSAGE, reminder.message)
            }
            val requestCode = (System.currentTimeMillis() and 0x7fffffff).toInt()
            val pendingIntent = PendingIntent.getBroadcast(
                activity, requestCode, intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            val alarmManager = activity.getSystemService(Context.ALARM_SERVICE) as AlarmManager
            alarmManager.setAndAllowWhileIdle(
                AlarmManager.RTC_WAKEUP,
                System.currentTimeMillis() + reminder.delayMillis,
                pendingIntent
            )
            Toast.makeText(activity, "JARVIS reminder scheduled.", Toast.LENGTH_LONG).show()
        } catch (_: Exception) {
            Toast.makeText(activity, "Could not schedule the reminder.", Toast.LENGTH_LONG).show()
        }
    }

    fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == REQUEST_DELETE_PHOTO && resultCode == Activity.RESULT_OK) {
            val selectedPhoto = data?.data ?: return
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    val deleteRequest = MediaStore.createDeleteRequest(
                        activity.contentResolver,
                        listOf(selectedPhoto)
                    )
                    activity.startIntentSenderForResult(
                        deleteRequest.intentSender,
                        REQUEST_DELETE_PHOTO_CONFIRM,
                        null,
                        0,
                        0,
                        0
                    )
                } else {
                    val deleteIntent = Intent(Intent.ACTION_DELETE, selectedPhoto).apply {
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
                    }
                    activity.startActivityForResult(deleteIntent, REQUEST_DELETE_PHOTO_CONFIRM)
                }
            } catch (_: android.content.IntentSender.SendIntentException) {
                Toast.makeText(activity, "Could not request Android deletion approval.", Toast.LENGTH_LONG).show()
            } catch (_: Exception) {
                Toast.makeText(activity, "Could not prepare photo deletion.", Toast.LENGTH_LONG).show()
            }
            return
        }
        if (requestCode == REQUEST_DELETE_PHOTO_CONFIRM) {
            val message = if (resultCode == Activity.RESULT_OK) "Android confirmed the photo deletion." else "Photo deletion was cancelled."
            Toast.makeText(activity, message, Toast.LENGTH_LONG).show()
            return
        }
        if (requestCode == REQUEST_PICK_FILE && resultCode == Activity.RESULT_OK) {
            val selectedUri = data?.data ?: return
            try {
                val mimeType = activity.contentResolver.getType(selectedUri) ?: "*/*"
                val openIntent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(selectedUri, mimeType)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                activity.startActivity(Intent.createChooser(openIntent, "Open with"))
            } catch (_: Exception) {
                Toast.makeText(activity, "No app is available to open this file.", Toast.LENGTH_LONG).show()
            }
            return
        }
        if (requestCode != REQUEST_PICK_CONTACT || resultCode != Activity.RESULT_OK) return
        val contactUri = data?.data ?: return
        try {
            val projection = arrayOf(ContactsContract.CommonDataKinds.Phone.NUMBER)
            activity.contentResolver.query(contactUri, projection, null, null, null)?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val numberIndex = cursor.getColumnIndex(ContactsContract.CommonDataKinds.Phone.NUMBER)
                    if (numberIndex >= 0) {
                        val number = cursor.getString(numberIndex)
                        if (!number.isNullOrBlank()) {
                            activity.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:$number")))
                        }
                    }
                }
            }
        } catch (_: Exception) {
            Toast.makeText(activity, "Could not read the selected phone number.", Toast.LENGTH_LONG).show()
        }
    }

    companion object {
        private const val REQUEST_PICK_CONTACT = 7412
        private const val REQUEST_POST_NOTIFICATIONS = 7413
        private const val REQUEST_PICK_FILE = 7414
        private const val REQUEST_DELETE_PHOTO = 7415
        private const val REQUEST_DELETE_PHOTO_CONFIRM = 7416
    }
}
