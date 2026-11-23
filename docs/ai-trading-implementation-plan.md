# JARVIS AI Trading — Implementation Plan

**Project scope:** Private, owner-only trading assistant for the existing JARVIS website and Android app. The website will expose a separate **AI Trading** sidebar link that opens `/trading`; the existing JARVIS assistant remains separate.

## Non-negotiable development rules

- Keep the permanent production repository's `main` branch and the live Render service unchanged during development.
- Work only on isolated development branches; maintain a dated backup before changes.
- Do not deploy to Render or alter Render environment variables, databases, services, or secrets without separate approval.
- Use GitHub Actions only in the temporary/test GitHub account/repository.
- Test each feature before starting the next one; do not claim tests passed unless they ran.
- Keep all broker credentials, tokens, TOTP secrets, and static-IP details out of source control and chat.
- Paper trading and risk controls must be validated before any live order feature is enabled.

## Product requirements

### Platform and audience
- Android + website, sharing a backend and trading domain model.
- Owner's personal use only; no public customers, paid signals, or redistribution.
- Instruments: NIFTY 50, BANK NIFTY, and SENSEX index options; analyse CE and PE.
- Discover all available listed strikes and expiries from the broker's current instrument/contract master, rather than hard-coding a strike list.

### Options scanner and analysis
- Live underlying and option quotes, volume, bid/ask, OI, previous OI, IV, and available Greeks.
- Technical indicator engine using free/open-source calculations: RSI, MACD, EMA/SMA, VWAP, Supertrend, Bollinger Bands, ADX, Stochastic, ATR, volume/price action, support/resistance.
- OI change, PCR, IV and Greeks analysis.
- Score/rank the strongest opportunities; show the top five by default while allowing the full scan to be inspected.
- Each candidate must show signal timestamp, data freshness, CE/PE, strike, expiry, entry range, target, stop-loss, risk/reward, liquidity/spread checks, and reasons for/against the setup.
- Probability means a calibrated historical estimate of reaching target before stop-loss over a stated horizon. It must be backed by out-of-sample backtesting and show sample size/accuracy; if data is inadequate, show **Insufficient data** rather than a made-up percentage. No profit guarantee.

### Capital and risk filter
- Starting capital: **₹20,000**.
- Reserve: **20% = ₹4,000**.
- Maximum deployable capital: **₹16,000**.
- Show only contracts affordable for at least one complete exchange lot.
- Include estimated brokerage, taxes/statutory charges, bid-ask spread and slippage.
- Check actual funds/margin required from the broker; reject any candidate exceeding deployable capital.
- Calculate maximum loss at stop-loss and apply separate per-trade/daily risk limits.
- Recheck available funds and lot size immediately before order submission.
- If no candidate passes all checks, display **NO TRADE**. Capital affordability alone does not make a trade safe.
- Initial implementation is long-option buying only; short-option selling is out of scope until margin and risk requirements are separately designed.

## API research and adapter plan

### First candidate: INDstocks (INDmoney)
Official docs currently state:
- API access has no subscription fee; brokerage is ₹10 per order.
- REST APIs cover instruments, live/historical data, option chain, orders, margin, and portfolio.
- WebSockets provide live price and order updates.
- Option-chain responses include CE and PE legs with LTP, OI, previous OI, volume, top bid/ask, IV and Delta/Gamma/Theta/Vega. The documented endpoint is per underlying and expiry; lot size/tick size and the complete expiry list must be read from the instrument/expiry master.
- Access tokens expire after 24 hours.
- Static-IP whitelisting is required for order placement/modification/cancellation; read-only data endpoints are not affected.

Official documentation:
- https://api-docs.indstocks.com/faq/
- https://api-docs.indstocks.com/utility/
- https://api-docs.indstocks.com/Websockets/

### Alternative adapter: Groww
- Groww publishes a Trading API subscription of ₹499/month plus taxes.
- Official docs include live data, historical data, option-chain retrieval with Greeks, margin and order APIs.
- Keep a separate adapter so the app can support Groww if the owner chooses it later.

Official documentation:
- https://groww.in/trade-api/
- https://groww.in/trade-api/docs/curl/live-data

### MarketWolf signal source
- Do not scrape private app endpoints or assume an API/webhook exists.
- Integrate MarketWolf signals only if an official, permitted API/webhook/export is confirmed. Otherwise the scanner must work independently from broker market data.

## Regulatory / hosting gate for live algo execution

- SEBI's retail-algo framework applies from 1 April 2026.
- NSE circular NSE/INSP/77559 dated 20 November 2026 states that the static-IP route is intended for tech-savvy retail clients who develop their own algos; such clients must provide an undertaking. It says the algo logic for those clients is hosted at their end using static IP, not on the trading member's cloud server.
- INDstocks also states static-IP whitelisting is mandatory for order APIs.
- Therefore, do not host live order execution on the existing Render service by default. Keep Render untouched. Before enabling live automation, obtain broker confirmation of the owner's eligibility and compliant hosting/approval path. A local execution agent or another broker-approved arrangement may be required.
- Until this gate is cleared, the system remains read-only / paper-trading only.

Regulatory reference:
- https://archives.nseindia.com/content/circulars/INSP77559.pdf
- https://www.sebi.gov.in/sebi_data/attachdocs/sep-2025/1759232056254.pdf

## Development phases

1. **Foundation and isolation:** backup, separate feature branch, route/page shell, access control, no production changes.
2. **Market scanner:** NIFTY, BANK NIFTY, SENSEX; CE/PE; all available strikes and expiries; data freshness and rate-limit handling.
3. **Indicator and options analysis:** free indicators, OI/PCR/IV/Greeks, liquidity filters.
4. **Capital filter:** ₹20,000 capital, ₹4,000 reserve, ₹16,000 deployment cap, complete-lot and all-cost checks.
5. **Probability and ranking:** historical dataset, walk-forward/out-of-sample backtests, calibrated probabilities, top-five ranking and accuracy report.
6. **Paper trading:** simulated orders, realistic costs/slippage, portfolio and P&L, duplicate prevention.
7. **Broker read-only connection:** securely connect data APIs and WebSockets after owner setup; verify NIFTY/BANK NIFTY/SENSEX contract coverage.
8. **Live order readiness review:** broker permissions, static IP, 2026 retail-algo compliance, hosting architecture, risk limits and emergency stop.
9. **Live trading (disabled by default):** only after explicit owner approval and all compliance/security tests.
10. **Android integration:** consume the same backend and preserve owner-only authentication.

## Current status

- Plan captured in the isolated test repository.
- Production backup branch created: `backup/pre-ai-trading-2026-11-22`.
- Test backup branch created: `backup/pre-ai-trading-2026-11-22`.
- Development branch: `feature/ai-trading-foundation-2026-11-22`.
- No Render service, environment variable, production database, broker account, or live order has been changed.
- No broker API token has been configured yet.

## Additional API constraints verified on 22 November 2026

- INDstocks contract discovery supports paginated searches (up to 100 rows per page) and a separate upcoming-expiry list. The option-chain endpoint is per underlying and expiry; contract/instrument master supplies security IDs, lot sizes and tick sizes.
- INDstocks published limits: Data and Quote APIs 5 requests/second and 100,000/day; order APIs 10/second; up to 3 WebSocket connections per user and 3,000 instrument subscriptions per connection. The implementation must page results, cache instrument masters, batch subscriptions, reconnect safely and respect 429 responses.
- INDstocks access tokens expire after 24 hours. TOTP token generation is limited to once per 60 seconds and only one TOTP-generated token remains active; never generate a new token from multiple workers.
- MarketWolf's public website/app information describes Expert View and Trade Ideas, but public developer API/webhook documentation was not found in this review. Its Terms of Use prohibit data-mining/robot-like extraction and high-speed automated repeated access, and prohibit reverse engineering/tampering. Do not scrape MarketWolf, automate its UI, or consume undocumented endpoints. Any future signal integration requires official API documentation and explicit written permission from MarketWolf.

## Development progress — technical indicator foundation

- Added `trading/indicators.py` with pure-Python EMA/SMA, Wilder RSI, MACD, Bollinger Bands, ATR, ADX/+DI/-DI, Stochastic, VWAP, Supertrend, and rolling support/resistance.
- Added OHLCV input validation, a 2,000-candle safety cap, chronological timestamp checks, warm-up nulls, and readiness flags.
- Added `tests/test_indicators.py` for readiness, warm-up behavior, rising/falling RSI, VWAP arithmetic, malformed candles, and flat-price edge cases.
- This is a calculation library only. It is not yet connected to a verified historical-candle API, the scanner UI, or a trade-signal/probability engine.
- Automated execution of the full test suite is still pending; do not interpret added tests as passing tests.

## Development progress — historical candles and indicator route

- Added an INDstocks historical OHLCV adapter for the documented active-instrument endpoint.
- Enforced the provider's interval list, maximum per-call date windows, five-scrip batch limit, exchange/token code format, chronological candles and requested-window timestamps.
- Normalized provider candle fields and assigned IST session dates so session VWAP resets correctly.
- Added owner-authenticated read-only route: `GET /api/trading/indstocks/indicators/<underlying>` with `interval`, `start_time` and `end_time` query parameters.
- The route resolves the current index ID, retrieves candles, and calculates indicators from up to the latest 2,000 candles. It returns the candle data and indicator readiness/warm-up status.
- Added adapter and route contract tests. They are written but have not yet been run in the full GitHub Actions suite; current commit has no reported status checks.
- No live broker request was made, no token was configured, and no Render deployment or production change was made.

## Development progress — expired options history

- Added one-year-bounded expired-expiry discovery for NIFTY, BANKNIFTY and SENSEX.
- Added provider-verified full expired OPTIDX chain lookup. Expired contracts are keyed by trading_symbol, never recycled numeric security IDs.
- Added historical expired-option OHLCV retrieval for up to 50 contracts per request, including NFO/BFO segment selection and OHLCV/timestamp validation.
- Added authenticated read-only API routes for expired expiry lists, full expired CE/PE chains and selected contract candles.
- The selected-candle route verifies each requested symbol belongs to the requested underlying and expiry.
- Added adapter and endpoint contract tests; they are written but remain unexecuted. No live token was used and no Render deployment was made.

## Development progress — conservative backtesting engine

- Added a pure-Python OHLCV bracket simulator for LONG/SHORT positions.
- Entries occur on the next candle open after a signal candle, avoiding same-candle look-ahead.
- Intrabar target/stop ambiguity is resolved conservatively by assuming stop first.
- Added explicit adverse slippage and caller-supplied round-trip cost inputs; no broker fees are invented.
- Added target/stop/time exits, one-position-at-a-time overlap prevention, net P&L, expectancy, win rate, profit factor, drawdown and descriptive target-before-stop sample rate.
- Calibrated forward probability is always null at this stage. Walk-forward validation, strategy signals and enough independent historical samples are still pending.
- Added eight deterministic unit-test cases; execution is still unverified because no Actions dispatch/test-runner tool is available in the connected GitHub integration.


## Development progress — walk-forward out-of-sample evaluator

- Added `trading/backtesting/walk_forward.py` with a chronological held-out evaluation runner for `long_momentum_v1`.
- Each test window is evaluated using only candles available through that window; prior candles are retained for indicator warm-up. Signals are executed only when formed inside the current test window.
- Test windows must be disjoint. Each test window is simulated independently, and positions cannot carry across its boundary.
- Reports per-window and aggregate closed-trade count, skipped candidates, target/stop/time exits, descriptive target-before-stop sample rate, win rate, net P&L, profit factor, expectancy and maximum drawdown.
- Fees and slippage remain explicit caller-supplied values. No broker tariff is assumed.
- Calibrated probability remains null. These sample metrics are descriptive and are not a calibrated forward probability.
- Added six evaluator test cases covering chronological windows, test-window isolation, overlap rejection, insufficient history and cost inputs. These tests are written but have not been executed.
- The evaluator is a research library only; no live trading endpoint, order placement, Render deployment or production change was added.


## Development progress — historical walk-forward API and research UI

- Added authenticated read-only endpoint `GET /api/trading/indstocks/walk-forward/<underlying>/<expiry>`.
- The endpoint verifies the selected trading symbol against the broker's full expired CE/PE contract chain before requesting historical premium candles.
- It routes SENSEX through BFO and NIFTY/BANKNIFTY through NFO, then evaluates the exact selected contract's returned OHLCV candles.
- Round-trip cost and per-side slippage estimates are mandatory query inputs; the endpoint does not silently assume zero costs.
- Added a private Trading page research panel to select an underlying, expired-expiry search window, verified contract, candle interval, history window, and explicit cost/slippage estimates.
- Results show out-of-sample trade count, net P&L, win rate, profit factor, expectancy, drawdown and descriptive target-before-stop sample rate. Calibrated probability is explicitly unavailable.
- The endpoint is historical/read-only. It does not create, modify or cancel broker orders.
- Added frontend contract checks and adjusted evaluator tests to distinguish closed trades from skipped overlapping candidates. Tests remain unexecuted; no Actions workflow was triggered.
- A configured server-side `INDSTOCKS_ACCESS_TOKEN` and valid historical date window are still required before the UI can fetch actual data. No token has been added and no live data request has been made.


## Development progress — derivatives OI and PCR panel

- Connected the options scanner's returned quote data to a derivatives summary panel.
- Aggregate CE OI and PE OI are calculated only from quoted contracts in the selected expiry scope.
- Put-call ratio is calculated as quoted PE OI divided by quoted CE OI; it is not labelled as full-market PCR because the provider option-chain response may cover only a strike ladder around ATM while the contract master lists more strikes.
- Aggregate OI change is calculated from current OI and provider `previous_oi` only when previous OI is present and valid for every quoted contract in scope. Otherwise the UI reports unavailable rather than silently treating missing values as zero.
- IV, Greeks, bid/ask and liquidity remain visible per contract in the scanner table.
- Added a UI contract test for the new metrics and missing-data guard.
- Commit: `f125a1745426fdb8cbf9a2c0aa3e7f42b288c2ae`.
- Automated verification for this commit is pending; no live broker token or market-data request has been used.
