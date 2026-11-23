const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');

test('AI Trading page is a separate authenticated route', () => {
  const app = read('app.py');
  assert.match(app, /@app\.route\("\/trading"\)\s+@login_required\s+def trading_dashboard/);
  assert.match(app, /render_template\(\s*"trading\/index\.html"/);
});

test('JARVIS sidebar links to the separate AI Trading page', () => {
  const html = read('templates/index.html');
  assert.match(html, /href="\/trading"[^>]*>[\s\S]*?AI Trading/);
});

test('trading page requires user-configured capital and reserve amounts in paper mode', () => {
  const html = read('templates/trading/index.html');
  assert.match(html, /PAPER MODE/);
  assert.match(html, /id="tradingCapital"[^>]*type="number"[^>]*required/);
  assert.match(html, /id="tradingCapital"[^>]*placeholder="Enter your capital amount"/);
  assert.match(html, /id="tradingReserve"[^>]*type="number"[^>]*required/);
  assert.match(html, /id="tradingReserve"[^>]*placeholder="Enter amount to keep aside"/);
  assert.match(html, /Live trading is locked/);
});

test('trading UI never fabricates live prices or probability', () => {
  const html = read('templates/trading/index.html');
  assert.match(html, /No live prices or trade recommendations are being fabricated/);
  assert.match(html, /Insufficient data/);
  assert.match(html, /Data not connected/);
});

test('capital calculator subtracts the owner-entered rupee reserve from capital', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('const reserveValue = Number(reserve && reserve.value);'));
  assert.ok(js.includes('const deployable = capitalValue - reserveValue;'));
  assert.ok(js.includes('const held = reserveValue;'));
  assert.match(js, /tradingCapital/);
});

test('INDstocks broker adapter is server-side and read-only', () => {
  const app = read('app.py');
  const adapter = read('trading/brokers/indstocks.py');
  assert.match(app, /from trading\.brokers\.indstocks import/);
  assert.match(app, /@app\.route\("\/api\/trading\/indstocks\/status", methods=\["GET"\]\)\s+@login_required/);
  assert.match(app, /@app\.route\("\/api\/trading\/indstocks\/expiries\/\<underlying\>", methods=\["GET"\]\)\s+@login_required/);
  assert.match(app, /@app\.route\("\/api\/trading\/indstocks\/contracts\/\<underlying\>", methods=\["GET"\]\)\s+@login_required/);
  assert.match(app, /live_orders_enabled": False/);
  assert.match(adapter, /INDSTOCKS_ACCESS_TOKEN/);
  assert.doesNotMatch(adapter, /place_order|modify_order|cancel_order/i);
});

test('INDstocks index and option-chain endpoints are authenticated GET-only reads', () => {
  const app = read('app.py');
  assert.ok(app.includes('@app.route("/api/trading/indstocks/indices", methods=["GET"])'));
  assert.ok(app.includes('@app.route("/api/trading/indstocks/option-chain/<underlying>/<expiry>", methods=["GET"])'));
  assert.ok(app.includes('client.get_index_security_id(underlying)'));
  assert.ok(app.includes('strike_count = request.args.get("strike_count", default=100, type=int)'));
  assert.ok(app.includes('def trading_indstocks_indices():'));
  assert.ok(app.includes('def trading_indstocks_option_chain(underlying, expiry):'));
});
test('all-expiry options scanner endpoint is authenticated and read-only', () => {
  const app = read('app.py');
  const adapter = read('trading/brokers/indstocks.py');
  assert.ok(app.includes('@app.route("/api/trading/indstocks/scan/<underlying>", methods=["GET"])'));
  assert.ok(app.includes('def trading_indstocks_scan(underlying):'));
  assert.ok(app.includes('_indstocks_client().scan_index_options('));
  assert.ok(adapter.includes('def scan_index_options('));
  assert.ok(adapter.includes('"quote_status": "available"'));
  assert.ok(adapter.includes('"not_returned"'));
  assert.ok(adapter.includes('"chain_unavailable"'));
});
test('options scanner UI exposes index, expiry and side filters and safe table rendering', () => {
  const html = read('templates/trading/index.html');
  const js = read('static/js/trading.js');
  assert.ok(html.includes('id="scannerUnderlying"'));
  assert.ok(html.includes('id="scannerExpiry"'));
  assert.ok(html.includes('id="scannerSide"'));
  assert.ok(html.includes('id="scannerRows"'));
  assert.ok(js.includes("fetch('/api/trading/indstocks/scan/'"));
  assert.ok(js.includes('td.textContent = String(value)'));
  assert.ok(js.includes('credentials: \'same-origin\''));
});
test('historical candle and indicator endpoint is authenticated and read-only', () => {
  const app = read('app.py');
  const adapter = read('trading/brokers/indstocks.py');
  const indicators = read('trading/indicators.py');
  assert.ok(app.includes('@app.route("/api/trading/indstocks/indicators/<underlying>", methods=["GET"])'));
  assert.ok(app.includes('def trading_indstocks_indicators(underlying):'));
  assert.ok(app.includes('calculate_indicators(indicator_input)'));
  assert.ok(adapter.includes('def get_historical_candles('));
  assert.ok(adapter.includes('/market/historical/{interval}'));
  assert.ok(indicators.includes('def calculate_indicators('));
});
test('historical indicator endpoint validates authenticated read-only market data', () => {
  const app = read('app.py');
  const adapter = read('trading/brokers/indstocks.py');
  assert.ok(app.includes('@app.route("/api/trading/indstocks/indicators/<underlying>", methods=["GET"])'));
  assert.ok(app.includes('@login_required\ndef trading_indstocks_indicators(underlying):'));
  assert.ok(app.includes('f\'{index["exchange"]}_{index["security_id"]}\''));
  assert.ok(app.includes('calculate_indicators(indicator_input)'));
  assert.ok(adapter.includes('def get_historical_candles('));
  assert.ok(adapter.includes('timestamp * 1000 < start_time'));
  assert.ok(adapter.includes('self._HISTORICAL_RANGES_MS[interval]'));
});
test('expired options history endpoints are authenticated and read-only', () => {
  const app = read('app.py');
  const adapter = read('trading/brokers/indstocks.py');
  assert.ok(app.includes('@app.route("/api/trading/indstocks/expired-expiries/<underlying>", methods=["GET"])'));
  assert.ok(app.includes('@app.route("/api/trading/indstocks/expired-contracts/<underlying>/<expiry>", methods=["GET"])'));
  assert.ok(app.includes('@app.route("/api/trading/indstocks/expired-candles/<underlying>/<expiry>", methods=["GET"])'));
  assert.ok(app.includes('@login_required\ndef trading_indstocks_expired_candles(underlying, expiry):'));
  assert.ok(adapter.includes('def get_expired_option_contracts('));
  assert.ok(adapter.includes('def get_expired_contract_candles('));
  assert.ok(adapter.includes('/market/historical/expired/{interval}'));
  assert.ok(adapter.includes('"trading-symbols": ",".join(symbols)'));
});
test('backtesting engine is conservative and does not fabricate calibrated probability', () => {
  const engine = read('trading/backtesting/engine.py');
  assert.ok(engine.includes('def run_bracket_backtest('));
  assert.ok(engine.includes('entry_index = signal_index + 1'));
  assert.ok(engine.includes('# Intrabar order is unknowable from OHLC alone: choose stop first.'));
  assert.ok(engine.includes('"calibrated_probability": None'));
  assert.ok(engine.includes('"round_trip_cost_per_trade"'));
});

test('historical walk-forward endpoint is authenticated and uses verified expired option candles', () => {
  const app = read('app.py');
  assert.ok(app.includes('@app.route("/api/trading/indstocks/walk-forward/<underlying>/<expiry>", methods=["GET"])'));
  assert.ok(app.includes('@login_required\ndef trading_indstocks_walk_forward(underlying, expiry):'));
  assert.ok(app.includes('client.get_expired_option_contracts(underlying, expiry)'));
  assert.ok(app.includes('client.get_expired_contract_candles('));
  assert.ok(app.includes('evaluate_long_momentum_walk_forward('));
  assert.ok(app.includes('round_trip_cost=request.args.get("round_trip_cost", type=float)') === false);
  assert.ok(app.includes('slippage_bps=request.args.get("slippage_bps", type=float)') === false);
  assert.ok(app.includes('round_trip_cost=round_trip_cost'));
  assert.ok(app.includes('slippage_bps=slippage_bps'));
  assert.ok(app.includes('math.isfinite(round_trip_cost)'));
  assert.ok(app.includes('math.isfinite(slippage_bps)'));
});

test('historical research UI requires an actual expired option contract and explicit cost estimates', () => {
  const html = read('templates/trading/index.html');
  const js = read('static/js/trading.js');
  assert.ok(html.includes('id="researchExpiry"'));
  assert.ok(html.includes('id="researchContract"'));
  assert.ok(html.includes('id="researchStart"'));
  assert.ok(html.includes('id="researchEnd"'));
  assert.ok(html.includes('id="researchCosts"'));
  assert.ok(html.includes('id="researchSlippage"'));
  assert.ok(js.includes('/api/trading/indstocks/expired-expiries/'));
  assert.ok(js.includes('/api/trading/indstocks/expired-contracts/'));
  assert.ok(js.includes('/api/trading/indstocks/walk-forward/'));
  assert.ok(js.includes('Calibrated probability: NOT AVAILABLE'));
});

test('walk-forward results display descriptive sample rate, Wilson interval and excluded time exits', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('metrics.target_before_stop_wilson_95_ci'));
  assert.ok(js.includes('95% Wilson confidence interval:'));
  assert.ok(js.includes('Time exits excluded:'));
  assert.ok(js.includes('Historical target-before-stop rate (descriptive only):'));
  assert.ok(js.includes('Calibrated probability: NOT AVAILABLE'));
});

test('capital filter shows only verified affordable complete lots after estimated charges and slippage', () => {
  const html = read('templates/trading/index.html');
  const js = read('static/js/trading.js');
  assert.ok(html.includes('id="estimatedCharges"'));
  assert.ok(html.includes('id="estimatedSlippageBps"'));
  assert.ok(html.includes('<th>Capital filter</th>'));
  assert.ok(js.includes('const premiumNotional = premium * lotSize;'));
  assert.ok(js.includes('const slippageCost = premiumNotional * (slippageValue / 10000) * 2;'));
  assert.ok(js.includes('const totalEstimatedCost = premiumNotional + chargesValue + slippageCost;'));
  assert.ok(js.includes("contract.quote_status !== 'available'"));
  assert.ok(js.includes("!affordabilityLabel(contract).startsWith('Affordable')"));
  assert.ok(js.includes("return 'Not verified'"));
  assert.ok(js.includes('Capital-fit estimate only; broker funds and strategy risk are not verified.'));
  assert.match(html, /<tbody id="scannerRows"><tr><td colspan="17">/);
  assert.ok(html.includes('role="region" aria-label="Option contracts table. Swipe horizontally to view all columns." tabindex="0"'));
  assert.ok(html.includes('aria-label="Option contract liquidity and quote details"'));
  assert.ok(html.includes('This is not broker funds, margin or strategy-risk validation.'));
});

test('available quotes must be plain objects before counting as returned market data', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('function isValidQuoteObject(quote)'));
  assert.ok(js.includes("return !!quote && typeof quote === 'object' && !Array.isArray(quote);"));
  assert.ok(js.includes("contract.quote_status === 'available' && isValidQuoteObject(contract.quote)"));
  assert.ok(js.includes("contract.quote_status === 'available' && !isValidQuoteObject(contract.quote)"));
  assert.ok(js.includes('provider returned malformed quote data'));
  assert.ok(js.includes('partial coverage; some quote payloads malformed'));
});

test('affordability rejects coercible booleans, blank numbers and malformed quote objects', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('function safeFiniteNumber(value)'));
  assert.ok(js.includes("typeof value === 'boolean'"));
  assert.ok(js.includes("typeof value === 'string' && value.trim() === ''"));
  assert.ok(js.includes("!quote || typeof quote !== 'object' || Array.isArray(quote)"));
  assert.ok(js.includes('const chargesValue = safeFiniteNumber(chargesText);'));
  assert.ok(js.includes('const slippageValue = safeFiniteNumber(slippageText);'));
  assert.ok(js.includes('const premium = safeFiniteNumber(quote && quote.last_price);'));
  assert.ok(js.includes('const lotSize = safeFiniteNumber(contract && contract.lot_size);'));
  assert.ok(js.includes('const totalEstimatedCost = premiumNotional + chargesValue + slippageCost;'));
});

test('AI Scanner does not claim zero-contract expiries are fully quoted and validates coverage counts', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('No discovered contracts to assess'));
  assert.ok(js.includes('coverage counts unavailable or inconsistent'));
  assert.ok(js.includes('quoted <= total'));
  assert.ok(js.includes('no quotes returned'));
});

test('contracts from failed option-chain expiries cannot enter liquidity ranking', () => {
  const ranking = require('../static/js/trading-ranking.js');
  const entry = status => ({ expiry: '2026-12-03', contract: {
    trading_symbol: status, lot_size: 75, quote_status: status,
    quote: { last_price: 100, oi: 1000, volume: 500, top_bid_price: 99, top_ask_price: 101 }
  }});
  const ranked = ranking.rankAffordableContracts([
    entry('available'), entry('chain_unavailable'), entry('not_returned')
  ]);
  assert.deepEqual(ranked.map(item => item.contract.quote_status), ['available']);
});

test('AI Scanner shows per-expiry quote coverage and flags chain failures separately', () => {
  const html = read('templates/trading/index.html');
  const js = read('static/js/trading.js');
  assert.ok(html.includes('id="scannerExpiryCoverage"'));
  assert.ok(js.includes('function renderExpiryCoverage(expiries)'));
  assert.ok(js.includes('Per-expiry quote coverage'));
  assert.ok(js.includes('option-chain request unavailable'));
  assert.ok(js.includes('partial quote coverage'));
  assert.ok(js.includes('all discovered contracts quoted'));
  assert.ok(js.includes('renderExpiryCoverage(scannerData.expiries)'));
});

test('AI Scanner refreshes expiry analytics for CE/PE filters and distinguishes unverified affordability', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('renderExpiryCoverage(scannerData.expiries);'));
  assert.ok(js.includes('overBudgetContracts > 0 && notVerifiedContracts === 0'));
  assert.ok(js.includes('affordability could not be verified for '));
  assert.ok(js.includes('Check that capital, reserve, estimated charges, slippage, lot size and LTP are complete and valid'));
});

test('AI Scanner distinguishes failed option-chain requests from contracts with no returned quotes', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes("contract.quote_status === 'chain_unavailable'"));
  assert.ok(js.includes("contract.quote_status === 'not_returned'"));
  assert.ok(js.includes("'; chain request unavailable: ' + chainUnavailableContracts"));
  assert.ok(js.includes("'; quote not returned: ' + quoteNotReturnedContracts"));
  assert.ok(js.includes('The option-chain request was unavailable for all matching contracts.'));
  assert.ok(js.includes('The option-chain request completed, but the provider returned no quotes for '));
  assert.ok(js.includes('marked available without quote details.'));
});

test('Per-expiry quote coverage follows the selected CE/PE side and reports partial chain failures', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('function renderExpiryCoverage(expiries, sideFilter)'));
  assert.ok(js.includes('const filteredContracts = allContracts.filter(contract =>'));
  assert.ok(js.includes("contract && typeof contract === 'object'"));
  assert.ok(js.includes("contract.quote_status === 'available' && contract.quote"));
  assert.ok(js.includes("contract.quote_status === 'chain_unavailable'"));
  assert.ok(js.includes('partial quote coverage; some chain requests failed'));
  assert.ok(js.includes("renderExpiryCoverage(scannerData.expiries, scannerSide && scannerSide.value);"));
  assert.ok(js.includes("' ' + (sideFilter || 'CE + PE') + ' contracts quoted"));
});

test('AI Scanner reports IV and Greeks data quality separately for each expiry', () => {
  const js = read('static/js/trading.js');
  const ranking = read('static/js/trading-ranking.js');
  assert.ok(js.includes("analyticsLine.textContent = '  Analytics quality ('"));
  assert.ok(js.includes("diagnostics.total + ' quotes): missing/invalid IV '"));
  assert.ok(js.includes('diagnostics.missingDelta + \'/\' + diagnostics.invalidDelta'));
  assert.ok(js.includes('Informational only; liquidity ranking is unchanged.'));
  assert.ok(js.includes('const sideFilter = scannerSide && scannerSide.value;'));
  assert.ok(ranking.includes('function diagnoseAffordableContracts(entries)'));
});

test('AI Scanner displays successful fetch time without claiming provider quote freshness', () => {
  const html = read('templates/trading/index.html');
  const js = read('static/js/trading.js');
  assert.ok(html.includes('id="scannerUpdatedAt"'));
  assert.ok(html.includes('Provider quote timestamp is not supplied'));
  assert.ok(js.includes("timeZone: 'Asia/Kolkata'"));
  assert.ok(js.includes('Last successful fetch:'));
  assert.ok(js.includes('freshness cannot be independently verified'));
});

test('AI Scanner explains empty results using quote, budget and liquidity reasons', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('Live quotes:'));
  assert.ok(js.includes('Affordable complete lots:'));
  assert.ok(js.includes('over your deployable budget:'));
  assert.ok(js.includes('No contracts match these expiry and option-side filters.'));
  assert.ok(js.includes('No live quotes were returned for these contracts.'));
  assert.ok(js.includes('no complete lot fits your available capital'));
  assert.ok(js.includes('none has all the liquidity data needed for ranking'));
});

test('Top 5 liquidity ranking is transparent and not a trade signal', () => {
  const html = read('templates/trading/index.html');
  const js = read('static/js/trading.js');
  const ranking = read('static/js/trading-ranking.js');
  assert.ok(html.includes('Top 5 · Relative liquidity only'));
  assert.ok(html.includes('<th>Liquidity score</th>'));
  assert.ok(html.includes('trading-ranking.js'));
  assert.ok(html.includes("filename='js/trading-ranking.js') }}?v=20261123-friendlyui1"));
  assert.ok(html.includes("filename='js/trading.js') }}?v=20261123-friendlyui1"));
  assert.ok(js.includes('ranking.rankAffordableContracts(affordableRows)'));
  assert.ok(js.includes('rankedRows.slice(0, 5)'));
  assert.ok(html.includes('provider quote freshness is not supplied'));
  assert.ok(ranking.includes('Math.log1p(oi)'));
  assert.ok(ranking.includes('Math.log1p(volume)'));
  assert.ok(ranking.includes('top_bid_price'));
  assert.ok(ranking.includes('top_ask_price'));
  assert.ok(ranking.includes('Number.isFinite'));
});

test('liquidity ranking orders candidates by OI, volume and spread and supports a top-five cut', () => {
  const { rankAffordableContracts } = require('../static/js/trading-ranking.js');
  const entries = Array.from({ length: 7 }, (_, index) => ({
    expiry: '2026-12-0' + (index + 1),
    contract: { trading_symbol: 'NIFTY' + index + 'CE', lot_size: 75, quote_status: 'available',
      quote: { last_price: 100, oi: (index + 1) * 1000, volume: (index + 1) * 500, top_bid_price: 99, top_ask_price: 101 } }
  }));
  const ranked = rankAffordableContracts(entries);
  assert.equal(ranked.length, 7);
  assert.equal(ranked[0].contract.trading_symbol, 'NIFTY6CE');
  assert.equal(ranked[0].liquidity_score, 90); // Equal spread percentile contributes 10 points.
  assert.equal(ranked.slice(0, 5).length, 5);
});

test('liquidity ranking excludes missing, zero and invalid OI or volume', () => {
  const { rankAffordableContracts } = require('../static/js/trading-ranking.js');
  const make = quote => ({ expiry: '2026-12-03', contract: {
    lot_size: 75, quote_status: 'available', quote: { last_price: 100, oi: 10, volume: 20, top_bid_price: 99, top_ask_price: 101, ...quote }
  }});
  const invalid = [
    make({ oi: 0 }), make({ volume: 0 }), make({ volume: 'NaN' }),
    { ...make({}), contract: { ...make({}).contract, quote_status: 'not_returned' } }
  ];
  assert.equal(rankAffordableContracts([make({}), ...invalid]).length, 1);
});

test('liquidity ranking removes duplicate contracts without merging different expiries', () => {
  const { rankAffordableContracts } = require('../static/js/trading-ranking.js');
  const make = (expiry, symbol, strike = 25000, side = 'CE', oi = 1000) => ({
    expiry,
    contract: {
      trading_symbol: symbol, strike_price: strike, option_type: side,
      lot_size: 75, quote_status: 'available',
      quote: { last_price: 100, oi, volume: 500, top_bid_price: 99, top_ask_price: 101 }
    }
  });
  const ranked = rankAffordableContracts([
    make('2026-12-03', 'NIFTY25000CE', 25000, 'CE', 1000),
    make('2026-12-03', 'NIFTY25000CE', 25000, 'CE', 9999),
    make('2026-12-10', 'NIFTY25000CE', 25000, 'CE', 1000),
    make('2026-12-03', '', 25000, 'PE'),
    make('2026-12-03', '', 25000, 'PE', 2000)
  ]);
  assert.equal(ranked.length, 3);
  assert.equal(ranked.filter(item => item.expiry === '2026-12-03' &&
    item.contract.trading_symbol === 'NIFTY25000CE').length, 1);
  assert.equal(ranked.filter(item => item.expiry === '2026-12-10').length, 1);
  assert.equal(ranked.filter(item => item.contract.option_type === 'PE').length, 1);
});

test('duplicate contract selection prefers OI, then volume, then tighter spread', () => {
  const { rankAffordableContracts } = require('../static/js/trading-ranking.js');
  const make = (oi, volume, bid, ask) => ({
    expiry: '2026-12-03',
    contract: {
      trading_symbol: 'NIFTY25000CE', strike_price: 25000, option_type: 'CE',
      lot_size: 75, quote_status: 'available',
      quote: { last_price: 100, oi, volume, top_bid_price: bid, top_ask_price: ask }
    }
  });

  const highestOi = rankAffordableContracts([
    make(1000, 9000, 99.9, 100.1),
    make(2000, 100, 98, 102)
  ]);
  assert.equal(highestOi.length, 1);
  assert.equal(highestOi[0].contract.quote.oi, 2000);

  const highestVolume = rankAffordableContracts([
    make(1000, 100, 99.9, 100.1),
    make(1000, 200, 98, 102)
  ]);
  assert.equal(highestVolume.length, 1);
  assert.equal(highestVolume[0].contract.quote.volume, 200);

  const tightestSpread = rankAffordableContracts([
    make(1000, 100, 98, 102),
    make(1000, 100, 99.9, 100.1)
  ]);
  assert.equal(tightestSpread.length, 1);
  assert.equal(tightestSpread[0].spread_pct, 0.2);
});

test('liquidity ranking excludes malformed quote arrays and deterministically breaks symbol ties', () => {
  const { rankAffordableContracts } = require('../static/js/trading-ranking.js');
  const make = (symbol, strike, quote) => ({
    expiry: '2026-12-03',
    contract: {
      trading_symbol: symbol, strike_price: strike, option_type: 'CE',
      lot_size: 75, quote_status: 'available',
      quote: quote || { last_price: 100, oi: 1000, volume: 500, top_bid_price: 99, top_ask_price: 101 }
    }
  });
  const ranked = rankAffordableContracts([
    make('SAME', 25100), make('SAME', 25000),
    make('ARRAY', 24900, [])
  ]);
  assert.deepEqual(ranked.map(item => item.contract.strike_price), [25000, 25100]);
});

test('a single rankable contract receives a neutral relative-liquidity score', () => {
  const { rankAffordableContracts } = require('../static/js/trading-ranking.js');
  const ranked = rankAffordableContracts([{
    expiry: '2026-12-03',
    contract: {
      trading_symbol: 'ONLY-CANDIDATE', lot_size: 75, quote_status: 'available',
      quote: { last_price: 100, oi: 1000, volume: 500, top_bid_price: 99, top_ask_price: 101 }
    }
  }]);
  assert.equal(ranked.length, 1);
  assert.equal(ranked[0].liquidity_score, 50);
});

test('equal OI and volume receive equal relative liquidity scores', () => {
  const { rankAffordableContracts } = require('../static/js/trading-ranking.js');
  const make = symbol => ({ expiry: '2026-12-03', contract: {
    trading_symbol: symbol, lot_size: 75, quote_status: 'available',
    quote: { last_price: 100, oi: 1000, volume: 500, top_bid_price: 99, top_ask_price: 101 }
  }});
  assert.deepEqual(rankAffordableContracts([make('A'), make('B')]).map(x => x.liquidity_score), [50, 50]);
});

test('tighter valid bid-ask spreads improve liquidity rank and invalid books are excluded', () => {
  const { rankAffordableContracts } = require('../static/js/trading-ranking.js');
  const make = (symbol, bid, ask) => ({ expiry: '2026-12-03', contract: {
    trading_symbol: symbol, lot_size: 75, quote_status: 'available',
    quote: { last_price: 100, oi: 1000, volume: 500, top_bid_price: bid, top_ask_price: ask }
  }});
  const ranked = rankAffordableContracts([
    make('WIDE', 98, 102), make('TIGHT', 99.9, 100.1),
    make('CROSSED', 101, 100), make('MISSING', null, 100)
  ]);
  assert.deepEqual(ranked.map(item => item.contract.trading_symbol), ['TIGHT', 'WIDE']);
  assert.ok(ranked[0].liquidity_score > ranked[1].liquidity_score);
  assert.ok(ranked[0].spread_pct < ranked[1].spread_pct);
});


test('derivatives panel calculates OI, PCR and previous-OI change without fabricating missing values', () => {
  const html = read('templates/trading/index.html');
  const js = read('static/js/trading.js');
  assert.ok(html.includes('id="derivCallOi"'));
  assert.ok(html.includes('id="derivPutOi"'));
  assert.ok(html.includes('id="derivPcr"'));
  assert.ok(html.includes('id="derivOiChange"'));
  assert.ok(html.includes('id="derivCallOiChange"'));
  assert.ok(html.includes('id="derivPutOiChange"'));
  assert.ok(js.includes('side.current - side.previous'));
  assert.ok(js.includes('Number(quote.previous_oi)'));
  assert.ok(js.includes('putOi / callOi'));
  assert.ok(js.includes('previous OI incomplete'));
  assert.ok(html.includes('partial strike ladder'));
});

test('PCR is withheld when any returned quote lacks valid current OI', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('if (fields.pcr) fields.pcr.textContent = currentComplete && callCount && putCount && callOi > 0'));
  assert.match(js, /Unavailable · current OI incomplete/);
});

test('scanner validates IV and Greeks before displaying provider metrics', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('function displayMarketMetric(value, digits, minimum, maximum)'));
  assert.ok(js.includes('displayMarketMetric(quote.iv, 2, 0, null)'));
  assert.ok(js.includes('displayMarketMetric(quote.delta, 4, -1, 1)'));
  assert.ok(js.includes('displayMarketMetric(quote.gamma, 6, 0, null)'));
  assert.ok(js.includes('displayMarketMetric(quote.theta, 4, null, null)'));
  assert.ok(js.includes('displayMarketMetric(quote.vega, 4, 0, null)'));
  assert.match(js, /return 'Invalid'/);
  assert.match(js, /typeof value === 'boolean'/);
  assert.ok(html.includes('<th>IV (%)</th>'));
});

test('empty and unrecognized quote objects are not treated as valid market data', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('function isValidQuoteObject(quote)'));
  assert.ok(js.includes("'last_price', 'oi', 'previous_oi', 'oi_change', 'oi_change_pct'"));
  assert.ok(js.includes('knownQuoteFields.some(field => Object.prototype.hasOwnProperty.call(quote, field))'));
  assert.ok(js.includes('return false;'));
});

test('per-expiry quote coverage counts only valid quote payloads', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes(".filter(contract => contract.quote_status === 'available' && isValidQuoteObject(contract.quote))"));
  assert.ok(js.includes("const malformedAvailable = filteredContracts.filter(contract =>"));
});

test('options scanner summary reports quote coverage for the active filters', () => {
  const js = read('static/js/trading.js');
  assert.match(js, /quotedContracts \/ matchingContracts/);
  assert.match(js, /Quotes available for /);
  assert.match(js, /matching contracts \('/);
  assert.ok(js.includes('1,000-strikes-per-side cap'));
  assert.ok(js.includes('up to 2,001 strikes per expiry'));
});


test('broker token countdown follows server expiry and clears stale owner alerts on status failure', () => {
  const html = read('templates/trading/index.html');
  const js = read('static/js/trading.js');
  assert.ok(html.includes('20261123-friendlyui1'));
  assert.ok(js.includes('function renderBrokerTokenCountdown()'));
  assert.ok(js.includes('brokerTokenExpiryEpoch - Math.floor(Date.now() / 1000)'));
  assert.ok(js.includes('window.setInterval(renderBrokerTokenCountdown, 1000)'));
  assert.ok(js.includes("heading.textContent = 'Owner alerts could not be refreshed'"));
  assert.ok(js.includes('do not rely on previously displayed alerts'));
});


test('first-time paper trading setup waits for saved risk settings before loading the ledger', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes("paperSettingsStatus.textContent = 'No saved settings yet. Enter all four amounts and save.';"));
  assert.ok(js.includes('loadPaperSettings().then((hasSettings) => {'));
  assert.ok(js.includes('if (hasSettings) {'));
  assert.ok(js.includes('return true;'));
  assert.ok(js.includes('return false;'));
  assert.ok(js.includes('Set your capital and risk limits above, then save to activate the paper ledger.'));
  assert.ok(js.includes('await refreshPaperLedger();'));
  assert.ok(js.includes('return null;'));
  assert.ok(js.includes('hasSettings === false'));
});


test('paper position entry stays disabled until saved risk settings are verified', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes("let paperSettingsReady = false;"));
  assert.ok(js.includes('if (paperOpenButton) paperOpenButton.disabled = true;'));
  assert.ok(js.includes('if (!paperSettingsReady) {'));
  assert.ok(js.includes('paperSettingsReady = true;'));
  assert.ok(js.includes('openButton.disabled = !paperSettingsReady;'));
});

test('paper risk settings validate capital, reserve and positive loss limits before sending a save request', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('const [startingCapital, reserveValue, maxTradeLoss, dailyLossLimit] = amounts;'));
  assert.ok(js.includes('Starting capital must be greater than ₹0.'));
  assert.ok(js.includes('Reserve must be between ₹0 and your starting capital.'));
  assert.ok(js.includes('Maximum trade loss and daily loss limit must both be greater than ₹0.'));
  assert.ok(js.includes('amounts.some(value => !Number.isFinite(value))'));
});

test('paper trading refuses to unlock entries when saved risk settings are invalid', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('const savedSettingsValid = savedAmounts.every(Number.isFinite)'));
  assert.ok(js.includes('savedCapital > 0'));
  assert.ok(js.includes('savedReserve >= 0 && savedReserve <= savedCapital'));
  assert.ok(js.includes('savedTradeLoss > 0 && savedDailyLoss > 0'));
  assert.ok(js.includes('Saved risk settings are invalid or incomplete.'));
  assert.ok(js.includes('paperSettingsReady = false;'));
  assert.ok(js.includes('if (paperOpenButton) paperOpenButton.disabled = true;'));
});

test('editing any saved capital or risk amount relocks paper position entry until resaved', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('function markPaperSettingsDirty()'));
  assert.ok(js.includes('paperSettingsReady = false;'));
  assert.ok(js.includes('if (paperOpenButton) paperOpenButton.disabled = true;'));
  assert.ok(js.includes('for (const field of [capital, reserve, maxTradeLossInput, dailyLossLimitInput])'));
  assert.ok(js.includes("field.addEventListener('input', markPaperSettingsDirty)"));
  assert.ok(js.includes('Save and verify the updated amounts before opening a paper position.'));
});


test('AI Trading provides mobile-friendly quick navigation to every major workspace section', () => {
  const html = read('templates/trading/index.html');
  const css = read('static/css/trading.css');
  for (const id of ['overview', 'scanner', 'analysis', 'backtest', 'paper', 'settings']) {
    assert.ok(html.includes('href="#' + id + '"'));
    assert.ok(html.includes('id="' + id + '"'));
  }
  assert.ok(css.includes('.trading-quick-nav'));
  assert.ok(css.includes('overflow-x: auto'));
  assert.ok(css.includes('position: sticky'));
});

test('AI Trading overview reflects broker configuration instead of a hard-coded disconnected label', () => {
  const html = read('templates/trading/index.html');
  const js = read('static/js/trading.js');
  assert.ok(html.includes('id="brokerConnectionSummary"'));
  assert.ok(html.includes('id="brokerConnectionDetail"'));
  assert.ok(js.includes("document.getElementById('brokerConnectionSummary')"));
  assert.ok(js.includes("document.getElementById('brokerConnectionDetail')"));
});


test('AI Trading page explains common options terms in plain language', () => {
  const html = read('templates/trading/index.html');
  assert.ok(html.includes('CE = Call option'));
  assert.ok(html.includes('PE = Put option'));
  assert.ok(html.includes('OI = Open Interest'));
  assert.ok(html.includes('not a buy/sell signal'));
  assert.ok(html.includes('Select in AI Scanner'));
});


test('AI Scanner error rows span all 17 table columns', () => {
  const js = read('static/js/trading.js');
  assert.match(js, /td\.colSpan = 17;\s*td\.textContent = error instanceof Error/);
});


test('liquidity ranking rejects invalid LTP, lot size and incomplete or invalid quote books', () => {
  const { rankAffordableContracts } = require('../static/js/trading-ranking.js');
  const make = (symbol, quote = {}, lotSize = 75) => ({
    expiry: '2026-12-03',
    contract: {
      trading_symbol: symbol,
      lot_size: lotSize,
      quote_status: 'available',
      quote: {
        last_price: 100,
        oi: 1000,
        volume: 500,
        top_bid_price: 99,
        top_ask_price: 101,
        ...quote
      }
    }
  });
  const candidates = [
    make('VALID'),
    make('ZERO-LTP', { last_price: 0 }),
    make('MISSING-LTP', { last_price: null }),
    make('ZERO-LOT', {}, 0),
    make('FRACTIONAL-LOT', {}, 75.5),
    make('NEGATIVE-BID', { top_bid_price: -1 }),
    make('MISSING-ASK', { top_ask_price: null }),
    make('INVALID-ASK', { top_ask_price: 'not-a-price' })
  ];
  assert.deepEqual(
    rankAffordableContracts(candidates).map(item => item.contract.trading_symbol),
    ['VALID']
  );
});


test('AI Scanner diagnoses missing liquidity fields without relaxing ranking eligibility', () => {
  const { rankAffordableContracts, diagnoseAffordableContracts } = require('../static/js/trading-ranking.js');
  const make = (symbol, quote) => ({ expiry: '2026-12-03', contract: {
    trading_symbol: symbol, lot_size: 75, quote_status: 'available', quote
  }});
  const candidates = [
    make('GOOD', { last_price: 100, oi: 1000, volume: 500, top_bid_price: 99, top_ask_price: 101 }),
    make('NO-BID', { last_price: 100, oi: 1000, volume: 500, top_ask_price: 101 }),
    make('NO-OI', { last_price: 100, volume: 500, top_bid_price: 99, top_ask_price: 101 }),
    make('NO-VOLUME', { last_price: 100, oi: 1000, top_bid_price: 99, top_ask_price: 101 })
  ];
  const diagnostics = diagnoseAffordableContracts(candidates);
  assert.equal(diagnostics.total, 4);
  assert.equal(diagnostics.rankable, 1);
  assert.equal(diagnostics.invalidBid, 1);
  assert.equal(diagnostics.invalidOi, 1);
  assert.equal(diagnostics.invalidVolume, 1);
  assert.equal(diagnostics.missingIv, 4);
  assert.equal(diagnostics.missingDelta, 4);
  assert.equal(diagnostics.missingGamma, 4);
  assert.equal(diagnostics.missingTheta, 4);
  assert.equal(diagnostics.missingVega, 4);
  assert.equal(rankAffordableContracts(candidates).length, 1);
});


test('AI Scanner reports missing and invalid IV and Greeks without changing liquidity rank', () => {
  const { rankAffordableContracts, diagnoseAffordableContracts } = require('../static/js/trading-ranking.js');
  const quote = {
    last_price: 100, oi: 1000, volume: 500, top_bid_price: 99, top_ask_price: 101,
    iv: -2, delta: 1.5, gamma: 'bad', theta: null, vega: 0
  };
  const candidates = [{ expiry: '2026-12-03', contract: {
    trading_symbol: 'ANALYTICS-CHECK', lot_size: 75, quote_status: 'available', quote
  }}];
  const diagnostics = diagnoseAffordableContracts(candidates);
  assert.equal(diagnostics.invalidIv, 1);
  assert.equal(diagnostics.invalidDelta, 1);
  assert.equal(diagnostics.invalidGamma, 1);
  assert.equal(diagnostics.missingTheta, 1);
  assert.equal(diagnostics.missingVega, 0);
  assert.equal(diagnostics.rankable, 1);
  assert.equal(rankAffordableContracts(candidates).length, 1);
});

test('AI Scanner diagnoses quote quality independently of the capital filter', () => {
  const js = read('static/js/trading.js');
  assert.ok(js.includes('const quotedRows = [];'));
  assert.ok(js.includes('quotedRows.push(entry)'));
  assert.ok(js.includes('diagnoseAffordableContracts(quotedRows)'));
  assert.ok(js.includes('Quote-data checks across all returned quotes:'));
  assert.ok(js.includes('affordable and rankable:'));
});
