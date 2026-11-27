import unittest
from trading.option_chain_intelligence import evaluate_option_chain_oi

def chain(call_oi=1000, put_oi=1400, call_change=-100, put_change=150):
    return [{"option_type":"CE","quote":{"open_interest":call_oi,"oi_change":call_change}},
            {"option_type":"PE","quote":{"open_interest":put_oi,"oi_change":put_change}}]

class OptionChainOITests(unittest.TestCase):
    def test_bullish_pcr_and_oi_change_support_long_call(self):
        result=evaluate_option_chain_oi(chain(),intended_direction="LONG_CALL")
        self.assertEqual(result["status"],"verified")
        self.assertEqual(result["decision"],"OI_SUPPORTS")
        self.assertEqual(result["oi_bias"],"BULLISH")
        self.assertTrue(result["direction_aligned"])
        self.assertEqual(result["pcr"],1.4)
    def test_bearish_pcr_and_oi_change_support_long_put(self):
        result=evaluate_option_chain_oi(chain(1500,900,180,-120),intended_direction="LONG_PUT")
        self.assertTrue(result["direction_aligned"])
        self.assertEqual(result["oi_bias"],"BEARISH")
    def test_missing_chain_fails_closed(self):
        result=evaluate_option_chain_oi(None,intended_direction="LONG_CALL")
        self.assertEqual(result["decision"],"NO_TRADE")
        self.assertIsNone(result["pcr"])
    def test_missing_quote_or_fields_fail_closed(self):
        cases=[[{"option_type":"CE","quote":None},{"option_type":"PE","quote":{"oi":10,"oi_change":1}}],
               [{"option_type":"CE","quote":{"oi":10}},{"option_type":"PE","quote":{"oi":12,"oi_change":1}}]]
        for rows in cases:
            self.assertEqual(evaluate_option_chain_oi(rows,intended_direction="LONG_CALL")["decision"],"NO_TRADE")
    def test_conflicting_oi_never_confirms(self):
        result=evaluate_option_chain_oi(chain(1000,1400,100,-150),intended_direction="LONG_CALL")
        self.assertFalse(result["direction_aligned"])
        self.assertEqual(result["decision"],"OI_DOES_NOT_CONFIRM")
    def test_zero_call_oi_does_not_fabricate_pcr(self):
        result=evaluate_option_chain_oi(chain(0),intended_direction="LONG_CALL")
        self.assertEqual(result["decision"],"NO_TRADE")
        self.assertIsNone(result["pcr"])
    def test_invalid_oi_rejected(self):
        for value in (-1,float("nan"),float("inf"),True):
            self.assertEqual(evaluate_option_chain_oi(chain(value),intended_direction="LONG_CALL")["decision"],"NO_TRADE")
    def test_bad_direction_or_threshold_rejected(self):
        with self.assertRaises(ValueError): evaluate_option_chain_oi(chain(),intended_direction="SHORT_CALL")
        with self.assertRaises(ValueError): evaluate_option_chain_oi(chain(),intended_direction="LONG_CALL",minimum_pcr=.7,maximum_pcr=.8)

if __name__=="__main__": unittest.main()
