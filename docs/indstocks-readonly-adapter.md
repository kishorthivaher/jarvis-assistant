# INDstocks read-only adapter

## Safety boundary
- This adapter exposes read-only contract/expiry discovery and option-chain methods only.
- It has no order placement, modification, cancellation, or funds-transfer methods.
- Authentication is handled separately by `indstocks_auth.py` and `indstocks_token_manager.py`; neither is exposed as a browser endpoint.
- Managed mode generates a token server-side through INDstocks' documented TOTP endpoint and stores it encrypted in Turso. A legacy static `INDSTOCKS_ACCESS_TOKEN` remains supported only when none of the managed credential settings are present; partial managed configuration is rejected rather than silently falling back.
- Never put a broker token, MPIN, Client ID, TOTP secret, or encryption key in browser JavaScript, HTML, Git, logs, or chat.
- The existing Render service and environment are not modified by this module.

## Implemented endpoints
- `GET /market/instruments/expiries`
- `GET /market/instruments/search` with paginated `OPTIDX` results
- `GET /market/option-chain` for one index underlying and expiry

The API's contract-search endpoint is the authoritative source for complete listed option contracts. The option-chain endpoint returns a bounded strike window around ATM, not the complete listed universe. The client therefore keeps full contract discovery separate from the convenience option-chain view.

## Runtime limits and behavior
- HTTPS only.
- Serialized request-start pacing with at least 200 ms between requests across all adapter instances in one Python worker. The shared in-process limiter prevents each new HTTP request's client instance from resetting the pacing window. The current `render.yaml` runs one Gunicorn worker with four threads, so this limiter is shared across the current web process. If the service is later scaled to multiple worker processes or instances, a distributed request limiter must be added before relying on the provider's aggregate 5 requests/second limit.
- Search pages contain at most 100 rows and stop at the provider's reported count.
- A hard page limit prevents runaway pagination.
- HTTP 429 is surfaced to the caller; no aggressive retry loop is used.
- HTTP 401/403 is surfaced as a sanitized expired/invalid-token error.
- INDstocks officially supports server-side TOTP token generation through `POST /generate/token` using Client ID, MPIN and a current TOTP code. The setup/enrolment of TOTP remains a one-time website action; JARVIS does not automate enrolment.
- Tokens expire 24 hours after generation, and only one TOTP-generated token is live at a time. A successful new generation invalidates the previous token.
- The managed token manager stores the token encrypted server-side, shares one database-backed refresh lease across workers, and enforces the provider's one-generation-per-60-seconds cooldown. It attempts renewal five minutes before expiry only when the managed credentials and encryption key are configured.
- A provider-rejected token is invalidated only if it is still the exact cached token; a delayed 401/403 must not erase a newer token.
- If managed credentials are absent, incomplete, or rejected, JARVIS does not expose secrets or retry aggressively; the owner must correct the server-side configuration or re-authenticate.

## Not yet connected
No production broker credentials are configured or tested. The adapter and token lifecycle are covered by automated tests, including an isolated non-production Turso integration test. A real account read-only smoke test still requires the owner to configure managed credentials or a static token securely in the approved server-side secret store. Do not deploy or alter Render settings as part of this task.

## Index security-ID discovery
The `source=index` instrument master is a CSV with positional index names and security IDs. The adapter parses the documented `EXCH,SEGMENT,SECURITY_ID` columns and resolves:
- NIFTY → NSE / NIFTY 50
- BANKNIFTY → NSE / NIFTY BANK (with BANK NIFTY alias)
- SENSEX → BSE / SENSEX

It rejects missing or ambiguous matches rather than guessing an ID.

## Authenticated JARVIS read endpoints
- `GET /api/trading/indstocks/indices` resolves all three index IDs.
- `GET /api/trading/indstocks/option-chain/<underlying>/<expiry>?strike_count=100` resolves the underlying and fetches the option chain.
- Both require the existing JARVIS login and remain read-only.

## Scanner completeness note
The complete listed CE/PE contract universe comes from paginated `/market/instruments/search` results, grouped by expiry and strike. The live option-chain endpoint supplies quote/OI/IV/Greeks for its strike window. Do not assume a bounded option-chain response contains every listed strike; merge it with contract discovery and clearly mark contracts for which live quote fields are not returned.

## All-expiry scanner
- Authenticated endpoint: `GET /api/trading/indstocks/scan/<underlying>?strike_count=100`.
- Resolves the index ID from the official index master.
- Retrieves every upcoming expiry, then paginates the complete option-contract list for each expiry.
- Requests the live option chain per expiry and merges quote fields by strike and CE/PE side.
- Every listed contract remains visible even when its quote is outside the option-chain window or unavailable.
- Each contract carries `quote_status`: `available`, `not_returned`, or `chain_unavailable`.
- This endpoint is read-only and requires the authenticated JARVIS session.

## Technical indicator engine
The pure-Python calculation module is `trading/indicators.py`. It accepts chronological OHLCV candles (up to 2,000) and returns aligned series, latest values, readiness flags and explicit warm-up nulls.

Implemented calculations:
- EMA 9/20/50/200 and SMA 20
- RSI 14 using Wilder smoothing
- MACD 12/26/9 and histogram
- Bollinger Bands 20, 2 standard deviations
- ATR 14, ADX 14, +DI and -DI
- Stochastic %K 14 / %D 3
- Session-cumulative VWAP (caller must provide one session)
- Supertrend 10, multiplier 3
- 20-candle rolling support and resistance

Input validation rejects non-finite values, invalid OHLC relationships, negative volume, non-increasing timestamps and oversized candle batches. Indicators remain descriptive only; no trade probability or recommendation is inferred from them. The next integration step is a verified broker historical-candle feed, timeframe/session normalization, then a protected backend endpoint and scanner presentation.

## Historical candles and indicator API
- Broker endpoint: `GET /market/historical/{interval}`.
- JARVIS endpoint: `GET /api/trading/indstocks/indicators/<underlying>?interval=5minute&start_time=<epoch-ms>&end_time=<epoch-ms>`.
- The JARVIS route requires the owner-authenticated session and returns read-only data only.
- Provider request timestamps are Unix milliseconds; returned candle `ts` values are Unix seconds.
- Supported intervals: 1/2/3/4/5/10/15/30-minute, 60/120/180/240-minute, daily, weekly and monthly.
- Per-call limits enforced in the adapter: 7 days for minute intervals, 15 days for hour intervals, and 365 days for day/week/month intervals.
- The provider allows up to five active instrument scrip codes per request; the adapter validates the count and exchange-token format.
- Candle rows are normalized to OHLCV, checked for finite/positive prices, valid high/low relationships, increasing timestamps and requested-window membership.
- Each returned candle gets an IST session label so VWAP resets on a new trading date.
- The indicators route currently calculates from the latest 2,000 returned candles; it also returns the complete fetched candle window and reports both counts.
- Historical expired-contract candles use a different `trading-symbols` endpoint and will be added separately for expiry-aware backtesting.

## Expired options and historical option candles
- `list_expired_expiries` calls `GET /market/instruments/expired/expiries` and enforces the provider's maximum one-year date window.
- `get_expired_option_contracts` first verifies that the expiry is returned by the expired-expiries endpoint, then calls `GET /market/instruments/expired/contracts?instrument_type=OPTIDX` to retrieve the full CE/PE chain.
- Expired contracts are identified by stable `trading_symbol`; no recycled security ID is stored or assumed.
- `get_expired_contract_candles` calls `GET /market/historical/expired/{interval}`, accepts 1–50 symbols per request, and sets `segment=NFO` for NSE or `segment=BFO` for BSE.
- Historical rows receive the same OHLCV validation and IST session labels as active-instrument candles.
- Authenticated JARVIS routes:
  - `GET /api/trading/indstocks/expired-expiries/<underlying>?expiry_from=YYYY-MM-DD&expiry_to=YYYY-MM-DD`
  - `GET /api/trading/indstocks/expired-contracts/<underlying>/<expiry>`
  - `GET /api/trading/indstocks/expired-candles/<underlying>/<expiry>?trading_symbols=SYMBOL1,SYMBOL2&interval=5minute&start_time=<epoch-ms>&end_time=<epoch-ms>`
- The candle route verifies every selected symbol belongs to the requested underlying and expiry before requesting data. It allows 1–50 contracts per call.
- These endpoints are read-only. They do not submit orders or create a trade recommendation.

## Conservative backtesting engine
- Pure-Python engine: `trading/backtesting/engine.py`.
- Signals are evaluated at the signal candle close and enter at the next candle open to avoid same-bar look-ahead.
- Only one open position is simulated at a time. A later signal while a prior trade remains open is skipped.
- OHLC candles cannot reveal intrabar event order. If stop and target both touch within one candle, the simulator assumes stop first.
- LONG and SHORT bracket trades are supported. Exit types are target, stop or maximum-hold time exit.
- Slippage is applied adversely to entry and exit. Round-trip fees/taxes are explicit caller-supplied inputs; no INDstocks tariff is assumed.
- Outputs include net/gross P&L, target/stop/time-exit counts, descriptive target-before-stop sample rate, win rate, profit factor, expectancy and drawdown.
- `calibrated_probability` is deliberately `null`. A historical sample rate is not a calibrated forward probability; walk-forward validation and a sufficient independent sample are still required.
- The engine is not connected to live orders and does not generate signals.


## Dependency security baseline (reviewed 2026-11-23)
- Flask is constrained to `>=3.1.3,<4.0` to include the upstream fix for GHSA-68rp-wp8r-4726.
- Requests is constrained to `>=2.33.0,<3.0`; versions below 2.33.0 include the fix boundary for GHSA-gc5v-m9x4-r6x2 (the affected helper is not used by this adapter, but the project-wide floor is raised).
- Cryptography is constrained to `>=50.0.2,<51.0`; this avoids known 2026 advisories affecting earlier release lines, including the OpenSSL wheel issue and subsequent X.509 / PKCS#7 issues.
- These are direct-dependency minimums, not a complete transitive dependency lock or a substitute for a fresh `pip-audit` run in the deployment environment. No CI workflow or production deployment is triggered by this documentation update.
