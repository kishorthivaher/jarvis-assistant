"""SQLite-backed concurrency regression tests for authentication state.

These tests exercise atomic SQL semantics with independent SQLite connections.
They do not replace a live, non-production Turso/libSQL integration test.
"""
import sqlite3
import time
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from security.auth import JarvisAuth


class SQLiteTestDatabase:
    def __init__(self, path):
        self.path = path

    def execute(self, sql, params=None):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            # SQLite may briefly return SQLITE_BUSY while independent writers
            # contend. Retry only that transient lock condition in this test
            # adapter; the production SQL remains atomic and unchanged.
            for attempt in range(100):
                try:
                    cursor = connection.execute(sql, params or [])
                    # Consume RETURNING rows before commit; SQLite keeps a
                    # write statement active until its result set is read.
                    rows = cursor.fetchall() if cursor.description else []
                    connection.commit()
                    return SQLiteTestCursor(rows)
                except sqlite3.OperationalError as error:
                    if "locked" not in str(error).lower() or attempt == 99:
                        raise
                    time.sleep(0.02)
        finally:
            connection.close()


class SQLiteTestCursor:
    def __init__(self, rows):
        self.rows = [dict(row) for row in rows]

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class AuthenticationConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        path = self.temp.name + "/auth.sqlite3"
        self.db = SQLiteTestDatabase(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""
            CREATE TABLE jarvis_login_attempts (
                ip_key TEXT PRIMARY KEY,
                attempts INTEGER NOT NULL DEFAULT 0,
                locked_until INTEGER NOT NULL DEFAULT 0
            )
        """)
        self.db.execute("""
            CREATE TABLE jarvis_otp (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                code_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_sent_at INTEGER NOT NULL
            )
        """)
        self.auth = JarvisAuth(
            db=self.db,
            secret_key="concurrency-test-secret",
            login_max_attempts=100,
            login_lock_seconds=300,
            otp_max_attempts=5,
        )
        self.auth._now = lambda: 1_800_000_000

    def tearDown(self):
        self.temp.cleanup()

    def test_concurrent_failed_logins_do_not_lose_increments(self):
        workers = 20
        barrier = threading.Barrier(workers)

        def record():
            barrier.wait()
            self.auth.record_failed_login("192.0.2.10")

        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda _: record(), range(workers)))

        key = self.auth.client_ip_key("192.0.2.10")
        row = self.db.execute(
            "SELECT attempts FROM jarvis_login_attempts WHERE ip_key = ?",
            [key],
        ).fetchone()
        self.assertEqual(row["attempts"], workers)

    def test_concurrent_otp_verification_can_only_succeed_once(self):
        code = "246810"
        self.db.execute(
            """
            INSERT INTO jarvis_otp (
                id, code_hash, expires_at, attempts, last_sent_at
            ) VALUES (1, ?, ?, 0, ?)
            """,
            [self.auth.otp_digest(code), 1_800_000_100, 1_800_000_000],
        )

        workers = 10
        barrier = threading.Barrier(workers)

        def verify():
            barrier.wait()
            return self.auth.verify_otp_code(code)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda _: verify(), range(workers)))

        self.assertEqual(sum(results), 1)
        self.assertIsNone(
            self.db.execute(
                "SELECT id FROM jarvis_otp WHERE id = 1"
            ).fetchone()
        )

    def test_concurrent_wrong_otp_attempts_are_counted_atomically(self):
        code = "000000"
        self.db.execute(
            """
            INSERT INTO jarvis_otp (
                id, code_hash, expires_at, attempts, last_sent_at
            ) VALUES (1, ?, ?, 0, ?)
            """,
            [self.auth.otp_digest("123456"), 1_800_000_100, 1_800_000_000],
        )

        workers = 4
        barrier = threading.Barrier(workers)

        def verify_wrong():
            barrier.wait()
            return self.auth.verify_otp_code(code)

        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda _: verify_wrong(), range(workers)))

        self.assertFalse(any(results))
        row = self.db.execute(
            "SELECT attempts FROM jarvis_otp WHERE id = 1"
        ).fetchone()
        self.assertEqual(row["attempts"], workers)


if __name__ == "__main__":
    unittest.main()
