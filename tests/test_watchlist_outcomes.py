"""Paper-only WATCHLIST target/stop outcome tests."""
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

try:
    with patch.dict(os.environ, {
        "SECRET_KEY": "jarvis-watchlist-outcome-test-secret",
        "JARVIS_SKIP_STARTUP": "1",
    }):
        import app as jarvis_app
except ModuleNotFoundError as error:
    if error.name == "flask":
        jarvis_app = None
    else:
        raise


@unittest.skipIf(jarvis_app is None, "Flask is required for trading route tests")
class WatchlistOutcomeRouteTests(unittest.TestCase):
    def setUp(self):
        self.client = jarvis_app.app.test_client()
        with self.client.session_transaction() as session:
            session["jarvis_authenticated"] = True
            session["jarvis_server_token"] = "watchlist-test-session"
            session["jarvis_session_id"] = "watchlist-outcome-test"

    def _run_monitor(self, current_price, risk_amount=2000, ratio=2, saved_levels=None):
        recommendation = {
            "recommendation_id": "rec_testwatchlist123",
            "status": "PENDING",
            "underlying": "NIFTY",
            "option_symbol": "NIFTY26DEC0125800CE",
            "recommendation": {
                "record_type": "WATCHLIST",
                "side": "CE",
                "expiry": "2026-12-01",
                "security_id": "12345",
                "observed_premium": "61.6000",
                **(saved_levels or {}),
            },
        }
        store = MagicMock()
        store.list_trades.return_value = []
        store.list_recommendations.return_value = [recommendation]
        market_client = MagicMock()
        market_client.get_ltp_quotes.return_value = {
            "quotes": {"NFO_12345": {"live_price": current_price}}
        }
        market_open = datetime(2026, 11, 25, 5, 0, tzinfo=timezone.utc)

        with (
            patch.object(jarvis_app, "is_server_session_valid", return_value=True),
            patch.object(jarvis_app, "_paper_mutation_is_authorized", return_value=True),
            patch.object(jarvis_app, "_indstocks_configured", return_value=True),
            patch.object(jarvis_app, "_paper_store_for_owner", return_value=(store, "owner-1")),
            patch.object(jarvis_app, "_indstocks_client", return_value=market_client),
            patch.object(jarvis_app, "log_audit"),
            patch.object(jarvis_app, "datetime") as datetime_mock,
        ):
            datetime_mock.now.return_value = market_open
            response = self.client.post(
                "/api/trading/paper/monitor",
                json={
                    "watchlist_risk_amount": risk_amount,
                    "watchlist_risk_reward_ratio": ratio,
                },
            )
        return response, store

    def test_target_hit_moves_watchlist_to_win_history(self):
        response, store = self._run_monitor(216.45)
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["watchlist_closed_count"], 1)
        self.assertEqual(payload["watchlist_closed"][0]["outcome"], "WIN")
        self.assertEqual(payload["watchlist_closed"][0]["outcome_status"], "TARGET_HIT")
        self.assertEqual(store.transition_recommendation.call_count, 2)
        lock_kwargs = store.transition_recommendation.call_args_list[0].kwargs
        close_kwargs = store.transition_recommendation.call_args_list[-1].kwargs
        self.assertEqual(lock_kwargs["expected_status"], "PENDING")
        self.assertEqual(lock_kwargs["new_status"], "PENDING")
        self.assertEqual(close_kwargs["expected_status"], "PENDING")
        self.assertEqual(close_kwargs["new_status"], "NOT_TAKEN")
        self.assertEqual(close_kwargs["payload"]["outcome"], "WIN")
        self.assertEqual(close_kwargs["payload"]["target_price"], "89.6000")
        self.assertEqual(close_kwargs["payload"]["stop_price"], "47.6000")
        self.assertEqual(close_kwargs["payload"]["exit_price"], "216.4500")


    def test_saved_levels_are_not_recalculated_when_risk_settings_change(self):
        response, store = self._run_monitor(
            90.00,
            risk_amount=5000,
            ratio=3,
            saved_levels={"target_price": "89.6000", "stop_price": "47.6000"},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["watchlist_closed_count"], 1)
        self.assertEqual(payload["watchlist_closed"][0]["outcome"], "WIN")
        close_kwargs = store.transition_recommendation.call_args.kwargs
        self.assertEqual(close_kwargs["payload"]["target_price"], "89.6000")
        self.assertEqual(close_kwargs["payload"]["stop_price"], "47.6000")

    def test_missing_risk_amount_keeps_current_quote_but_does_not_close(self):
        recommendation = {
            "recommendation_id": "rec_testwatchlist456",
            "status": "PENDING",
            "underlying": "NIFTY",
            "option_symbol": "NIFTY26DEC0125800CE",
            "recommendation": {
                "record_type": "WATCHLIST",
                "side": "CE",
                "expiry": "2026-12-01",
                "security_id": "12345",
                "observed_premium": "61.6000",
            },
        }
        store = MagicMock()
        store.list_trades.return_value = []
        store.list_recommendations.return_value = [recommendation]
        market_client = MagicMock()
        market_client.get_ltp_quotes.return_value = {
            "quotes": {"NFO_12345": {"live_price": 216.45}}
        }
        market_open = datetime(2026, 11, 25, 5, 0, tzinfo=timezone.utc)
        with (
            patch.object(jarvis_app, "is_server_session_valid", return_value=True),
            patch.object(jarvis_app, "_paper_mutation_is_authorized", return_value=True),
            patch.object(jarvis_app, "_indstocks_configured", return_value=True),
            patch.object(jarvis_app, "_paper_store_for_owner", return_value=(store, "owner-1")),
            patch.object(jarvis_app, "_indstocks_client", return_value=market_client),
            patch.object(jarvis_app, "log_audit"),
            patch.object(jarvis_app, "datetime") as datetime_mock,
        ):
            datetime_mock.now.return_value = market_open
            response = self.client.post(
                "/api/trading/paper/monitor",
                json={"watchlist_risk_amount": None, "watchlist_risk_reward_ratio": 2},
            )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["current_values"][0]["current_value"], 216.45)
        self.assertEqual(payload["watchlist_closed_count"], 0)
        self.assertEqual(payload["watchlist_skipped"][0]["reason"], "risk_amount_or_ratio_not_configured")
        store.transition_recommendation.assert_not_called()

    def test_stoploss_hit_moves_watchlist_to_loss_history(self):
        response, store = self._run_monitor(40.00)
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["watchlist_closed_count"], 1)
        self.assertEqual(payload["watchlist_closed"][0]["outcome"], "LOSS")
        self.assertEqual(payload["watchlist_closed"][0]["outcome_status"], "STOP_LOSS_HIT")
        self.assertEqual(store.transition_recommendation.call_count, 2)
        kwargs = store.transition_recommendation.call_args_list[-1].kwargs
        self.assertEqual(kwargs["payload"]["outcome"], "LOSS")
        self.assertEqual(kwargs["payload"]["exit_price"], "40.0000")


if __name__ == "__main__":
    unittest.main()
