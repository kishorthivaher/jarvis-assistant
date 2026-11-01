# JARVIS background reminder notifications

This feature uses the browser Push API and a Service Worker. Reminders are stored in Turso; the scheduled dispatcher sends due notifications even when the dashboard tab is closed.

## 1. Configure VAPID credentials

After checking out the feature branch, run:

```bash
python -m automation.generate_vapid_keys
```

Copy the generated values into the **existing JARVIS web service** environment in Render:

- `VAPID_PUBLIC_KEY`
- `VAPID_PRIVATE_KEY` (keep secret; never commit it)
- `VAPID_SUBJECT` (replace the sample email with your contact email, e.g. `mailto:you@example.com`)
- `AUTOMATION_DISPATCH_TOKEN` (keep secret)

Save the environment changes and wait for the web service to redeploy.

## 2. Create the scheduled dispatcher

A scheduler is required: a service worker cannot wake itself at a reminder's due time. Create a **Render Cron Job** using this same repository after the feature is merged:

- Branch: `main`
- Runtime: Python
- Region: Singapore
- Build command: `pip install -r requirements.txt`
- Start command: `python -m automation.push_dispatch`
- Schedule: `* * * * *` (every minute, UTC)
- Environment:
  - `JARVIS_BASE_URL` = `https://jarvis-assistant-f5tw.onrender.com`
  - `AUTOMATION_DISPATCH_TOKEN` = the exact same token set on the web service

Choose the smallest available compute plan. Render currently lists a **$1 minimum monthly charge per Cron Job**, plus any compute usage; do not create this service unless that cost is acceptable. See https://render.com/pricing and https://render.com/docs/cronjobs.

The dispatcher checks once per minute, so delivery is best-effort and may be late if the scheduler or Render service is delayed. Render Free web services can spin down after 15 minutes without inbound traffic and can take about a minute to wake; the minute-by-minute dispatcher will normally keep this service active and will use its included free instance hours.

## 3. Enable alerts on each browser/device

1. Sign in to JARVIS over HTTPS.
2. Open **Automation**.
3. Select **Enable background alerts**.
4. Allow browser notifications.

Each browser/device needs its own permission and subscription. Notifications require the device to be online and the browser/OS push service to be available. On iPhone/iPad, web push generally requires adding the site to the Home Screen and using the installed web app.

## 4. Test

Create a reminder for 2 minutes in the future, close the JARVIS tab, and wait for the notification. Keep the browser running during the first desktop test. Confirm that the notification arrives before relying on reminders.

The current implementation sends an OS/browser notification; voice playback is not guaranteed while the page is closed because browsers restrict background audio. When a JARVIS page is visible, the service worker forwards the reminder to the page and JARVIS can speak it.
