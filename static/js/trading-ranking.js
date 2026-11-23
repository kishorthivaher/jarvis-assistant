(function (root) {
  'use strict';
  function numeric(value) {
    if (value === null || value === undefined || typeof value === 'boolean' ||
        (typeof value === 'string' && value.trim() === '') ||
        !['number', 'string'].includes(typeof value)) return NaN;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : NaN;
  }
  function metricState(value, minimum, maximum) {
    if (value === null || value === undefined ||
        (typeof value === 'string' && value.trim() === '')) return 'missing';
    const parsed = numeric(value);
    if (!Number.isFinite(parsed) ||
        (minimum !== null && parsed < minimum) ||
        (maximum !== null && parsed > maximum)) return 'invalid';
    return 'valid';
  }
  function percentileRanks(values) {
    const sorted = values.slice().sort((a, b) => a - b);
    return values.map(value => {
      if (sorted.length <= 1) return 100;
      let lower = 0;
      let equal = 0;
      for (const candidate of sorted) {
        if (candidate < value) lower += 1;
        else if (candidate === value) equal += 1;
      }
      return (lower + (equal - 1) / 2) / (sorted.length - 1) * 100;
    });
  }
  function contractIdentity(entry, contract) {
    const expiry = String(entry && entry.expiry || '').trim();
    const symbol = String(contract && contract.trading_symbol || '').trim().toUpperCase();
    if (symbol) return expiry + '|symbol|' + symbol;
    const strike = numeric(contract && contract.strike_price);
    const side = String(contract && contract.option_type || '').trim().toUpperCase();
    if (Number.isFinite(strike) && side) {
      return expiry + '|strike|' + strike + '|side|' + side;
    }
    return null;
  }
  function rankAffordableContracts(entries) {
    const eligible = [];
    const seenContracts = new Set();
    for (const entry of Array.isArray(entries) ? entries : []) {
      const contract = entry && entry.contract;
      const quote = contract && contract.quote;
      const ltp = numeric(quote && quote.last_price);
      const oi = numeric(quote && quote.oi);
      const volume = numeric(quote && quote.volume);
      const bid = numeric(quote && quote.top_bid_price);
      const ask = numeric(quote && quote.top_ask_price);
      const lotSize = numeric(contract && contract.lot_size);
      if (!contract || typeof contract !== 'object' ||
          !quote || typeof quote !== 'object' || Array.isArray(quote) ||
          contract.quote_status !== 'available' ||
          !Number.isFinite(ltp) || ltp <= 0 ||
          !Number.isInteger(lotSize) || lotSize <= 0 ||
          !Number.isFinite(oi) || oi <= 0 ||
          !Number.isFinite(volume) || volume <= 0 ||
          !Number.isFinite(bid) || bid <= 0 ||
          !Number.isFinite(ask) || ask < bid) continue;
      const midpoint = (bid + ask) / 2;
      if (!Number.isFinite(midpoint) || midpoint <= 0) continue;
      const spreadPct = ((ask - bid) / midpoint) * 100;
      if (!Number.isFinite(spreadPct) || spreadPct < 0) continue;
      const identity = contractIdentity(entry, contract);
      if (identity && seenContracts.has(identity)) continue;
      if (identity) seenContracts.add(identity);
      eligible.push({
        expiry: entry.expiry, contract, oi: Math.log1p(oi),
        volume: Math.log1p(volume), spreadQuality: -spreadPct, spreadPct
      });
    }
    if (!eligible.length) return [];
    const oiPercentiles = percentileRanks(eligible.map(item => item.oi));
    const volumePercentiles = percentileRanks(eligible.map(item => item.volume));
    const spreadPercentiles = percentileRanks(eligible.map(item => item.spreadQuality));
    return eligible.map((item, index) => ({
      expiry: item.expiry,
      contract: item.contract,
      spread_pct: Math.round(item.spreadPct * 10000) / 10000,
      liquidity_score: Math.round((
        oiPercentiles[index] * 0.4 +
        volumePercentiles[index] * 0.4 +
        spreadPercentiles[index] * 0.2
      ) * 10) / 10
    })).sort((a, b) =>
      b.liquidity_score - a.liquidity_score ||
      numeric(b.contract.quote.volume) - numeric(a.contract.quote.volume) ||
      numeric(b.contract.quote.oi) - numeric(a.contract.quote.oi) ||
      String(a.expiry || '').localeCompare(String(b.expiry || '')) ||
      String(a.contract.trading_symbol || '').localeCompare(String(b.contract.trading_symbol || '')) ||
      numeric(a.contract.strike_price) - numeric(b.contract.strike_price) ||
      String(a.contract.option_type || '').localeCompare(String(b.contract.option_type || '')) ||
      numeric(a.contract.lot_size) - numeric(b.contract.lot_size)
    );
  }
  function diagnoseAffordableContracts(entries) {
    const counts = {
      total: 0, rankable: 0, invalidLtp: 0, invalidLotSize: 0,
      invalidOi: 0, invalidVolume: 0, invalidBid: 0, invalidAsk: 0,
      crossedBook: 0,
      missingIv: 0, invalidIv: 0,
      missingDelta: 0, invalidDelta: 0,
      missingGamma: 0, invalidGamma: 0,
      missingTheta: 0, invalidTheta: 0,
      missingVega: 0, invalidVega: 0
    };
    for (const entry of Array.isArray(entries) ? entries : []) {
      const contract = entry && entry.contract;
      const quote = contract && contract.quote;
      counts.total += 1;
      const ltp = numeric(quote && quote.last_price);
      const lotSize = numeric(contract && contract.lot_size);
      const oi = numeric(quote && quote.oi);
      const volume = numeric(quote && quote.volume);
      const bid = numeric(quote && quote.top_bid_price);
      const ask = numeric(quote && quote.top_ask_price);
      if (!Number.isFinite(ltp) || ltp <= 0) counts.invalidLtp += 1;
      if (!Number.isInteger(lotSize) || lotSize <= 0) counts.invalidLotSize += 1;
      if (!Number.isFinite(oi) || oi <= 0) counts.invalidOi += 1;
      if (!Number.isFinite(volume) || volume <= 0) counts.invalidVolume += 1;
      if (!Number.isFinite(bid) || bid <= 0) counts.invalidBid += 1;
      if (!Number.isFinite(ask) || ask <= 0) counts.invalidAsk += 1;
      if (Number.isFinite(bid) && Number.isFinite(ask) && ask < bid) counts.crossedBook += 1;

      const analytics = [
        ['iv', 0, null], ['delta', -1, 1], ['gamma', 0, null],
        ['theta', null, null], ['vega', 0, null]
      ];
      for (const [field, minimum, maximum] of analytics) {
        const state = metricState(quote && quote[field], minimum, maximum);
        if (state === 'missing') counts['missing' + field[0].toUpperCase() + field.slice(1)] += 1;
        if (state === 'invalid') counts['invalid' + field[0].toUpperCase() + field.slice(1)] += 1;
      }
    }
    counts.rankable = rankAffordableContracts(entries).length;
    return counts;
  }
  const api = { rankAffordableContracts, diagnoseAffordableContracts };
  root.JarvisTradingRanking = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
