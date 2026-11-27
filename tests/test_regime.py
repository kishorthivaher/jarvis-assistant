import unittest
from trading.regime import build_verified_regime_context, classify_market_regime

def snap(direction="BULLISH", adx=28, atr_ratio=1.0):
    if direction == "BULLISH":
        values = (101.0,100.0,102.0,100.5,60.0,1)
    elif direction == "BEARISH":
        values = (99.0,100.0,98.0,99.5,40.0,-1)
    else:
        values = (100.02,100.0,100.0,100.0,50.0,1)
    ema9,ema20,close,vwap,rsi,st = values
    return {"status":"verified","completed_candles":True,"age_seconds":5,
            "max_age_seconds":60,"close":close,"ema_9":ema9,"ema_20":ema20,
            "adx_14":adx,"rsi_14":rsi,"vwap":vwap,"supertrend_direction":st,
            "atr_pct":0.01*atr_ratio,"atr_pct_baseline":0.01}

def candles(now, step, count=90, trend=1):
    rows=[]
    base=now-count*step
    for i in range(count):
        close=100+i*0.12*trend
        rows.append({"timestamp":base+i*step,"open":close-0.03*trend,
                     "high":close+0.15,"low":close-0.15,"close":close,
                     "volume":1000,"session":"2026-11-27"})
    return rows

class MarketRegimeTests(unittest.TestCase):
    def test_bullish_requires_both_timeframes(self):
        r=classify_market_regime({"15m":snap(),"5m":snap()})
        self.assertEqual(r["regime"],"STRONG_BULLISH")
        self.assertTrue(r["timeframe_alignment"])
    def test_bearish_requires_both_timeframes(self):
        r=classify_market_regime({"15m":snap("BEARISH"),"5m":snap("BEARISH")})
        self.assertEqual(r["regime"],"STRONG_BEARISH")
    def test_missing_timeframe_fails_closed(self):
        self.assertEqual(classify_market_regime({"15m":snap()})["decision"],"NO_TRADE")
    def test_unverified_or_incomplete_fails_closed(self):
        for key,val in (("status","unverified"),("completed_candles",False)):
            frames={"15m":snap(),"5m":snap()}; frames["5m"][key]=val
            self.assertEqual(classify_market_regime(frames)["decision"],"NO_TRADE")
    def test_stale_data_fails_closed(self):
        frames={"15m":snap(),"5m":snap()}; frames["15m"]["age_seconds"]=61
        self.assertEqual(classify_market_regime(frames)["decision"],"NO_TRADE")
    def test_high_volatility_blocks(self):
        r=classify_market_regime({"15m":snap(atr_ratio=2.1),"5m":snap()})
        self.assertEqual(r["regime"],"HIGH_VOLATILITY")
        self.assertEqual(r["decision"],"NO_TRADE")
    def test_sideways_and_low_momentum_block(self):
        r=classify_market_regime({"15m":snap("SIDEWAYS",12),"5m":snap("SIDEWAYS",13)})
        self.assertEqual(r["regime"],"SIDEWAYS")
        self.assertEqual(r["decision"],"NO_TRADE")
        r=classify_market_regime({"15m":snap(adx=15),"5m":snap(adx=16)})
        self.assertEqual(r["regime"],"LOW_MOMENTUM")
    def test_conflicting_directions_block(self):
        r=classify_market_regime({"15m":snap(),"5m":snap("BEARISH")})
        self.assertEqual(r["decision"],"NO_TRADE")
    def test_invalid_values_block(self):
        for key,val in (("rsi_14",101),("adx_14",-1),("atr_pct",0)):
            frames={"15m":snap(),"5m":snap()}; frames["5m"][key]=val
            self.assertEqual(classify_market_regime(frames)["decision"],"NO_TRADE")
    def test_candle_builder_rejects_missing_and_stale_history(self):
        now=1790000000
        r=build_verified_regime_context([],[],now_epoch=now)
        self.assertEqual(r["decision"],"NO_TRADE")
        old=candles(now-5000,300)
        r=build_verified_regime_context(old,old,now_epoch=now)
        self.assertEqual(r["decision"],"NO_TRADE")
    def test_candle_builder_never_accepts_incomplete_latest_bar(self):
        now=1790000000
        recent=candles(now-100,300)
        r=build_verified_regime_context(recent,recent,now_epoch=now)
        self.assertEqual(r["decision"],"NO_TRADE")
        self.assertIn("CANDLE_EVIDENCE_INVALID",r["blockers"][0])

if __name__=="__main__":
    unittest.main()
