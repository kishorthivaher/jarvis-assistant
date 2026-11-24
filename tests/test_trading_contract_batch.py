"""Tests for isolated multi-contract backtesting coordination."""
import unittest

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
