import unittest
from trading.liquidity import evaluate_option_contract_liquidity

def contract(underlying="NIFTY", side="CE"):
    return {"security_id":"12345","trading_symbol":f"{underlying}26DEC25000{side}"}

def quote(symbol="NIFTY26DEC25000CE", security_id="12345"):
    return {"security_id":security_id,"trading_symbol":symbol,"timestamp":990,
            "last_price":100,"top_bid_price":99.5,"top_bid_quantity":100,
            "top_ask_price":100.5,"top_ask_quantity":120,"volume":5000,"oi":25000}

class OptionLiquidityTests(unittest.TestCase):
    def evaluate(self,q=None,c=None,underlying="NIFTY",option_type="CE",now_epoch=1000):
        return evaluate_option_contract_liquidity(q if q is not None else quote(),
            c if c is not None else contract(),underlying=underlying,
            option_type=option_type,now_epoch=now_epoch)
    def test_valid_quote_passes(self):
        r=self.evaluate(); self.assertTrue(r["passed"]); self.assertFalse(r["live_orders_enabled"])
    def test_contract_identity_mismatch_fails(self):
        r=self.evaluate(q=quote(security_id="999")); self.assertFalse(r["passed"])
    def test_missing_ask_fails(self):
        q=quote(); q["top_ask_price"]=None; self.assertFalse(self.evaluate(q=q)["passed"])
    def test_wide_spread_fails(self):
        q=quote(); q["top_ask_price"]=104; self.assertFalse(self.evaluate(q=q)["passed"])
    def test_stale_quote_fails(self):
        q=quote(); q["timestamp"]=800; self.assertFalse(self.evaluate(q=q)["passed"])
    def test_future_quote_fails(self):
        q=quote(); q["timestamp"]=1001; self.assertFalse(self.evaluate(q=q)["passed"])
    def test_zero_depth_fails(self):
        q=quote(); q["top_bid_quantity"]=0; self.assertFalse(self.evaluate(q=q)["passed"])
    def test_missing_volume_and_oi_fail(self):
        q=quote(); q["volume"]=0; q["oi"]=None; self.assertFalse(self.evaluate(q=q)["passed"])
    def test_sensex_bfo_identity_passes(self):
        c=contract("SENSEX","PE"); q=quote("SENSEX26DEC25000PE")
        self.assertTrue(self.evaluate(q=q,c=c,underlying="SENSEX",option_type="PE")["passed"])

if __name__ == "__main__": unittest.main()
