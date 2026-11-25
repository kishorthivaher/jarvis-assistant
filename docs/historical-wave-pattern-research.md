# JARVIS Combined Historical Wave Research

## Scope

The first implementation adds a read-only research engine for NIFTY, BANK NIFTY
and SENSEX using five-minute index OHLC candles. It combines two views:

1. **Four-level context:** previous-session high/low and current-session
   running high/low.
2. **Candle-path context:** normalized five-minute candle body, range,
   close position and distance from the four levels.

The engine compares the latest rolling window with completed windows from
earlier trading sessions using constrained multivariate Dynamic Time Warping
(DTW). To reduce false sample inflation, it keeps at most one best match per
historical session. Each historical match is labelled from the following
horizon candles as up, down, sideways or ambiguous.

## Read-only API

`GET /api/trading/indstocks/wave-research/<underlying>`

Supported underlying values: `NIFTY`, `BANKNIFTY`, `SENSEX`.

Query parameters:

- `interval=5minute` (only supported interval)
- `start_time=<unix milliseconds>` (optional; defaults to 30 days before end)
- `end_time=<unix milliseconds>` (optional; defaults to current IST time)
- `window_bars=12` (5-minute bars; default 60 minutes)
- `horizon_bars=6` (default 30-minute forward outcome horizon)
- `max_matches=20`
- `minimum_similarity=0.60`
- `threshold_pct=0.001`

The requested history is capped at 60 calendar days. The route fetches the
history in sequential chunks no wider than the provider's seven-day limit and
uses only the existing owner-authenticated INDstocks read-only adapter.

## Interpretation and safety

- Similarity is a shape score, not a success probability.
- `historical_frequency` is the observed up/down/sideways distribution among
  resolved best-per-session matches only.
- Ambiguous same-candle double barrier touches are excluded from the resolved
  denominator and reported separately.
- `probability` deliberately remains `null`; no calibrated forward model has
  been validated for this wave strategy.
- Insufficient history produces `insufficient_data`, not a guessed signal.
- This endpoint never places, modifies or cancels broker orders. Live orders
  remain disabled.

## Current limitations / next steps

- The current endpoint researches the latest wave in a bounded 30-day default
  window (up to 60 days when explicitly requested).
- The Trading page now includes a user-triggered Historical Wave Research
  panel, four-level candlestick overlay, historical match list and frequency
  summary. The panel does not auto-poll; the owner explicitly starts each scan.
- Broader historical coverage requires a provider-supported index-history
  entitlement or an approved archive source. Do not scrape or invent candles.
- Before using any frequency as a decision input, validate the matching
  settings with a chronological walk-forward study and realistic costs.
