"""Web Push subscriptions and durable reminder delivery for JARVIS."""
import base64
import hashlib
import json
import os
import time
from datetime import datetime, timezone


def _endpoint_id(endpoint):
    return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()


class AutomationPushManager:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def configuration():
        public_key = os.environ.get("VAPID_PUBLIC_KEY", "").strip()
        private_key = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
        subject = os.environ.get("VAPID_SUBJECT", "").strip()
        return {
            "enabled": bool(public_key and private_key and subject),
            "public_key": public_key,
        }

    def save_subscription(self, subscription):
        if not isinstance(subscription, dict):
            raise ValueError("Invalid push subscription.")
        endpoint = subscription.get("endpoint")
        keys = subscription.get("keys")
        if (
            not isinstance(endpoint, str)
            or not endpoint.startswith("https://")
            or len(endpoint) > 2048
            or not isinstance(keys, dict)
        ):
            raise ValueError("Invalid push subscription endpoint.")
        p256dh, auth = keys.get("p256dh"), keys.get("auth")
        if (
            not isinstance(p256dh, str) or not 20 <= len(p256dh) <= 256
            or not isinstance(auth, str) or not 8 <= len(auth) <= 128
        ):
            raise ValueError("Invalid push encryption keys.")
        subscription_id = _endpoint_id(endpoint)
        now = int(time.time())
        self.db.execute(
            """
            INSERT INTO jarvis_push_subscriptions
                (subscription_id, endpoint, p256dh, auth, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(subscription_id) DO UPDATE SET
                endpoint = excluded.endpoint,
                p256dh = excluded.p256dh,
                auth = excluded.auth,
                updated_at = excluded.updated_at
            """,
            (subscription_id, endpoint, p256dh, auth, now, now),
        )
        return {"success": True}

    def remove_subscription(self, endpoint):
        if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
            raise ValueError("Invalid push subscription endpoint.")
        self.db.execute(
            "DELETE FROM jarvis_push_subscriptions WHERE subscription_id = ?",
            (_endpoint_id(endpoint),),
        )
        return True

    def dispatch_due(self, now=None):
        """Queue due tasks and deliver pending pushes with a short lease."""
        config = self.configuration()
        if not config["enabled"]:
            raise RuntimeError("Web Push VAPID settings are not configured.")

        from automation.manager import AutomationManager
        now = int(now or time.time())
        due = AutomationManager(self.db).claim_due_tasks(
            now=now, enqueue_push=True
        )
        rows = self.db.execute(
            """
            SELECT delivery_id, task_id, title, due_at
            FROM jarvis_automation_deliveries
            WHERE status = 'pending'
              AND (lease_until IS NULL OR lease_until <= ?)
            ORDER BY due_at ASC
            LIMIT 50
            """,
            (now,),
        ).fetchall()

        subscriptions = self.db.execute(
            "SELECT subscription_id, endpoint, p256dh, auth FROM jarvis_push_subscriptions"
        ).fetchall()
        if not subscriptions:
            return {"queued": len(due), "sent": 0, "pending": len(rows),
                    "reason": "No browser has enabled background alerts."}

        from pywebpush import WebPushException, webpush

        sent_count = 0
        for row in rows:
            lease = self.db.execute(
                """
                UPDATE jarvis_automation_deliveries
                SET lease_until = ?, attempts = attempts + 1
                WHERE delivery_id = ? AND status = 'pending'
                  AND (lease_until IS NULL OR lease_until <= ?)
                RETURNING delivery_id
                """,
                (now + 120, row["delivery_id"], now),
            ).fetchone()
            if not lease:
                continue

            payload = json.dumps({
                "title": "JARVIS Reminder",
                "body": str(row["title"])[:160],
                "tag": "jarvis-reminder-" + str(row["task_id"]),
                "url": "/",
            }, ensure_ascii=False)
            delivered = 0
            for sub in subscriptions:
                info = {
                    "endpoint": sub["endpoint"],
                    "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]},
                }
                try:
                    webpush(
                        subscription_info=info,
                        data=payload,
                        vapid_private_key=os.environ["VAPID_PRIVATE_KEY"],
                        vapid_claims={"sub": os.environ["VAPID_SUBJECT"]},
                        timeout=10,
                    )
                    delivered += 1
                except WebPushException as error:
                    status = getattr(getattr(error, "response", None), "status_code", None)
                    if status in {404, 410}:
                        self.db.execute(
                            "DELETE FROM jarvis_push_subscriptions WHERE subscription_id = ?",
                            (sub["subscription_id"],),
                        )
                    else:
                        print("JARVIS push delivery failed:", status or type(error).__name__)
                except Exception as error:
                    print("JARVIS push delivery failed:", type(error).__name__)

            if delivered:
                self.db.execute(
                    """
                    UPDATE jarvis_automation_deliveries
                    SET status = 'sent', sent_at = ?, lease_until = NULL,
                        last_error = NULL
                    WHERE delivery_id = ?
                    """,
                    (now, row["delivery_id"]),
                )
                sent_count += 1
            else:
                self.db.execute(
                    """
                    UPDATE jarvis_automation_deliveries
                    SET lease_until = NULL, last_error = ?
                    WHERE delivery_id = ? AND status = 'pending'
                    """,
                    ("Push providers did not accept the notification.", row["delivery_id"]),
                )

        remaining = self.db.execute(
            "SELECT COUNT(*) AS total FROM jarvis_automation_deliveries WHERE status = 'pending'"
        ).fetchone()
        return {
            "queued": len(due),
            "sent": sent_count,
            "pending": int(remaining["total"]) if remaining else 0,
        }
