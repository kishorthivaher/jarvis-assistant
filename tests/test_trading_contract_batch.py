"""Tests for isolated multi-contract backtesting coordination."""
import unittest
from unittest.mock import patch

from trading.backtesting.contract_batch import (
    ContractBatchInputError,
    evaluate_option_contract_batch,
)


class ContractBatchTests(unittest.TestCase):
    def contract(self, **overrides):
        value = {
            "underlying": "NIFTY",
            "expiry": "2026-11-26",
            "trading_symbol": "NIFTY26NOV26000CE",
            "option_type": "CE",
            "strike": 26000,
            "lot_size": 75,
            "candles": [],
        }
        value.update(overrides)
        return value

    def test_short_contract_is_reported_without_probability(self):
        result = evaluate_option_contract_batch(
            [self.contract()],
            round_trip_cost=20,
            slippage_bps=5,
        )
        self.assertEqual(result["contract_count"], 1)
        self.assertEqual(result["processed_contracts"][0]["status"], "insufficient_data")
        self.assertIsNone(result["processed_contracts"][0]["probability"])
        self.assertFalse(result["live_eligible"])

    def test_contracts_are_kept_as_separate_records(self):
        first = self.contract()
        second = self.contract(
            expiry="2026-12-03",
            trading_symbol="NIFTY26DEC26000PE",
            option_type="PE",
        )
        result = evaluate_option_contract_batch(
            [first, second],
            round_trip_cost=20,
            slippage_bps=5,
        )
        self.assertEqual(result["contract_count"], 2)
        records = result["processed_contracts"]
        self.assertNotEqual(records[0]["expiry"], records[1]["expiry"])
        self.assertNotEqual(records[0]["trading_symbol"], records[1]["trading_symbol"])
        self.assertFalse(result["pooled_contract_samples"])
        self.assertTrue(all(item["probability"] is None for item in records))

    def test_duplicate_contract_identity_is_rejected(self):
        with self.assertRaises(ContractBatchInputError):
            evaluate_option_contract_batch(
                [self.contract(), self.contract()],
                round_trip_cost=20,
                slippage_bps=5,
            )

    def test_verified_lot_size_is_used_for_fee_and_slippage_calculation(self):
        candles = [
            {
                "timestamp": index + 1,
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
            }
            for index in range(30)
        ]
        dataset = {
            "status": "insufficient_data",
            "sample_count": 0,
            "target_before_stop_count": 0,
            "stop_before_target_count": 0,
            "excluded": {},
            "rows": [],
        }
        with patch(
            "trading.backtesting.contract_batch.build_target_before_stop_dataset",
            return_value=dataset,
        ) as build_dataset:
            result = evaluate_option_contract_batch(
                [self.contract(candles=candles, lot_size=75)],
                round_trip_cost=20,
                slippage_bps=5,
            )
        self.assertEqual(result["processed_contracts"][0]["lot_size"], 75)
        self.assertEqual(
            build_dataset.call_args.kwargs["quantity"],
            75,
        )

    def test_missing_verified_lot_size_is_rejected(self):
        with self.assertRaises(ContractBatchInputError):
            evaluate_option_contract_batch(
                [self.contract(lot_size=None)],
                round_trip_cost=20,
                slippage_bps=5,
            )

    def test_unknown_option_type_is_rejected(self):
        with self.assertRaises(ContractBatchInputError):
            evaluate_option_contract_batch(
                [self.contract(option_type="FUT")],
                round_trip_cost=20,
                slippage_bps=5,
            )

    def test_batch_limit_is_enforced(self):
        contracts = [
            self.contract(
                expiry=f"2026-12-{(index % 28) + 1:02d}",
                trading_symbol=f"NIFTY26DEC{index:05d}CE",
                strike=25000 + index,
            )
            for index in range(51)
        ]
        with self.assertRaises(ContractBatchInputError):
            evaluate_option_contract_batch(
                contracts,
                round_trip_cost=20,
                slippage_bps=5,
            )


if __name__ == "__main__":
    unittest.main()
