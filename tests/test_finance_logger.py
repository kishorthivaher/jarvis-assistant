"""Tests for automatic expense and trading journal parsing."""
import os
import unittest
from unittest.mock import MagicMock, patch

with patch.dict(os.environ, {
    "SECRET_KEY": "finance-logger-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class FinanceEntryParserTests(unittest.TestCase):
    def test_tanglish_petrol_expense(self):
        entry = jarvis_app.parse_finance_entry("Innaikku 500 petrol")
        self.assertEqual(entry["entry_type"], "expense")
        self.assertEqual(entry["amount"], 500)
        self.assertEqual(entry["category"], "Petrol")

    def test_english_food_expense_with_commas(self):
        entry = jarvis_app.parse_finance_entry("Today 1,250 lunch expense")
        self.assertEqual(entry["entry_type"], "expense")
        self.assertEqual(entry["amount"], 1250)
        self.assertEqual(entry["category"], "Food")

    def test_rupee_amount_with_thousands_and_decimals(self):
        entry = jarvis_app.parse_finance_entry("₹ 2,000.50 petrol")
        self.assertEqual(entry["amount"], 2000.50)
        self.assertEqual(entry["category"], "Petrol")

    def test_zero_and_over_limit_amounts_are_rejected(self):
        self.assertIsNone(jarvis_app.parse_finance_entry("0 petrol"))
        self.assertIsNone(
            jarvis_app.parse_finance_entry("1000000001 petrol")
        )

    def test_trading_profit(self):
        entry = jarvis_app.parse_finance_entry("2000 profit")
        self.assertEqual(entry["entry_type"], "trade_profit")
        self.assertEqual(entry["amount"], 2000)

    def test_thousands_separator_is_not_treated_as_entry_separator(self):
        entries = jarvis_app.parse_finance_entries("Today 1,250 lunch expense")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["amount"], 1250)

    def test_multi_entry_keeps_thousands_separators(self):
        entries = jarvis_app.parse_finance_entries(
            "Today 1,250 lunch expense, 2,000 profit"
        )
        self.assertEqual(len(entries), 2)
        self.assertEqual([entry["amount"] for entry in entries], [1250, 2000])
        self.assertEqual(
            [entry["entry_type"] for entry in entries],
            ["expense", "trade_profit"],
        )

    def test_combined_tanglish_expense_and_profit(self):
        entries = jarvis_app.parse_finance_entries(
            "Innaikku 500 petrol, 2000 profit"
        )
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["entry_type"], "expense")
        self.assertEqual(entries[0]["amount"], 500)
        self.assertEqual(entries[1]["entry_type"], "trade_profit")
        self.assertEqual(entries[1]["amount"], 2000)

    def test_trading_loss(self):
        entry = jarvis_app.parse_finance_entry("Today 500 loss")
        self.assertEqual(entry["entry_type"], "trade_loss")
        self.assertEqual(entry["amount"], 500)

    def test_yesterday_date_is_resolved(self):
        with patch.object(
            jarvis_app, "current_time",
            return_value=jarvis_app.datetime(2026, 11, 14, 12, 0, tzinfo=jarvis_app.IST)
        ):
            entry = jarvis_app.parse_finance_entry("Yesterday 300 petrol")
        self.assertEqual(entry["entry_date"], "2026-11-13")

    def test_plural_bills_are_logged_as_bills(self):
        entry = jarvis_app.parse_finance_entry("Paid 850 electricity bills")
        self.assertEqual(entry["entry_type"], "expense")
        self.assertEqual(entry["category"], "Bills")
        self.assertEqual(entry["amount"], 850)

    def test_multi_entry_statement_inherits_yesterday_date(self):
        with patch.object(
            jarvis_app, "current_time",
            return_value=jarvis_app.datetime(2026, 11, 14, 12, 0, tzinfo=jarvis_app.IST)
        ):
            entries = jarvis_app.parse_finance_entries(
                "Yesterday 500 petrol, 2000 profit"
            )
        self.assertEqual(len(entries), 2)
        self.assertEqual([e["entry_date"] for e in entries], [
            "2026-11-13", "2026-11-13"
        ])

    def test_keyword_substrings_do_not_create_false_entries(self):
        self.assertIsNone(jarvis_app.parse_finance_entry("My window costs 500"))
        self.assertIsNone(jarvis_app.parse_finance_entry("500 team lunchroom"))

    def test_ambiguous_chat_is_not_logged(self):
        self.assertIsNone(jarvis_app.parse_finance_entry("What is profit?"))
        self.assertIsNone(jarvis_app.parse_finance_entry("I spent some money"))

    def test_negative_amount_is_not_converted_to_positive(self):
        self.assertIsNone(jarvis_app.parse_finance_entry("-500 petrol"))
        self.assertIsNone(jarvis_app.parse_finance_entry("₹-500 petrol"))
        self.assertIsNone(
            jarvis_app.parse_finance_entry("buy 2 shares for -500")
        )

    def test_multiple_entries_use_one_atomic_insert(self):
        database = MagicMock()
        entries = [
            {
                "entry_type": "expense", "amount": 500, "category": "Petrol",
                "note": "500 petrol", "entry_date": "2026-11-14",
            },
            {
                "entry_type": "trade_profit", "amount": 2000,
                "category": "Trading profit", "note": "2000 profit",
                "entry_date": "2026-11-14",
            },
        ]
        with (
            patch.object(jarvis_app, "get_db", return_value=database),
            patch.object(jarvis_app, "_device_owner_id", return_value="shared-owner"),
            patch.object(jarvis_app, "current_time") as clock,
        ):
            clock.return_value.isoformat.return_value = "2026-11-14T12:00:00+05:30"
            entry_ids = jarvis_app.save_finance_entries(entries)

        self.assertEqual(len(entry_ids), 2)
        self.assertEqual(database.execute.call_count, 1)
        sql, params = database.execute.call_args.args
        self.assertIn("VALUES (?, ?, ?, ?, ?, ?, ?, ?), (?, ?, ?, ?, ?, ?, ?, ?)", " ".join(sql.split()))
        self.assertEqual(len(params), 16)
        self.assertEqual(params[1], "shared-owner")
        self.assertEqual(params[9], "shared-owner")

    def test_empty_bulk_save_does_not_call_database(self):
        database = MagicMock()
        with patch.object(jarvis_app, "get_db", return_value=database):
            self.assertEqual(jarvis_app.save_finance_entries([]), [])
        database.execute.assert_not_called()

    def test_save_uses_owner_scoped_database_record(self):
        database = MagicMock()
        with (
            patch.object(jarvis_app, "get_db", return_value=database),
            patch.object(jarvis_app, "_device_owner_id", return_value="shared-owner"),
            patch.object(jarvis_app, "current_time") as clock,
        ):
            clock.return_value.isoformat.return_value = "2026-11-14T12:00:00+05:30"
            entry_id = jarvis_app.save_finance_entry({
                "entry_type": "expense",
                "amount": 500,
                "category": "Petrol",
                "note": "Innaikku 500 petrol",
                "entry_date": "2026-11-14",
            })
        self.assertTrue(entry_id)
        sql, params = database.execute.call_args.args
        self.assertIn("INSERT INTO jarvis_finance_entries", sql)
        self.assertEqual(params[1], "shared-owner")
        self.assertEqual(params[2], "expense")
        self.assertEqual(params[3], 500)


class VisionImageSignatureTests(unittest.TestCase):
    def test_accepts_jpeg_signature(self):
        self.assertTrue(
            jarvis_app._image_signature_matches(
                "image/jpeg", b"\xff\xd8\xff" + b"payload"
            )
        )

    def test_accepts_png_signature(self):
        self.assertTrue(
            jarvis_app._image_signature_matches(
                "image/png", b"\x89PNG\r\n\x1a\n" + b"payload"
            )
        )

    def test_accepts_webp_signature(self):
        self.assertTrue(
            jarvis_app._image_signature_matches(
                "image/webp", b"RIFF" + b"1234" + b"WEBP" + b"payload"
            )
        )

    def test_rejects_mismatched_mime_and_signature(self):
        self.assertFalse(
            jarvis_app._image_signature_matches("image/png", b"not an image")
        )

    def test_rejects_unknown_mime_type(self):
        self.assertFalse(
            jarvis_app._image_signature_matches("image/gif", b"GIF89a")
        )

    def test_rejects_truncated_webp_header(self):
        self.assertFalse(
            jarvis_app._image_signature_matches("image/webp", b"RIFF1234")
        )


if __name__ == "__main__":
    unittest.main()
