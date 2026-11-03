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
import android.widget.Toast

/**
 * Narrow, confirmation-first bridge between the trusted JARVIS web page and Android.
 * It deliberately supports only explicit, easily validated voice intents.
 */
class JarvisAndroidActionBridge(private val activity: Activity) {

    fun handleVoiceCommand(command: String) {
        if (command.length !in 1..500) return
        val action = JarvisVoiceCommandParser.parse(command) ?: return
        activity.runOnUiThread { confirmAndRun(action) }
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
            is PendingAction.ContactCall, is PendingAction.Reminder, is PendingAction.FilePicker, is PendingAction.DeletePhoto, is PendingAction.Email -> return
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
