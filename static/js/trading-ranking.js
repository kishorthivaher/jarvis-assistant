(function (root) {
  'use strict';
  function numeric(value) {
    if (value === null || value === undefined || value === '') return NaN;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : NaN;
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
  function rankAffordableContracts(entries) {
    const eligible = [];
    for (const entry of Array.isArray(entries) ? entries : []) {
      const contract = entry && entry.contract;
      const quote = contract && contract.quote;
      const ltp = numeric(quote && quote.last_price);
      const oi = numeric(quote && quote.oi);
      const volume = numeric(quote && quote.volume);
      const bid = numeric(quote && quote.top_bid_price);
      const ask = numeric(quote && quote.top_ask_price);
      const lotSize = numeric(contract && contract.lot_size);
      if (!contract || contract.quote_status !== 'available' ||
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
      String(a.contract.trading_symbol || '').localeCompare(String(b.contract.trading_symbol || ''))
    );
  }
  function diagnoseAffordableContracts(entries) {
    const counts = {
      total: 0, rankable: 0, invalidLtp: 0, invalidLotSize: 0,
      invalidOi: 0, invalidVolume: 0, invalidBid: 0, invalidAsk: 0,
      crossedBook: 0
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
    }
    counts.rankable = rankAffordableContracts(entries).length;
    return counts;
  }
  const api = { rankAffordableContracts, diagnoseAffordableContracts };
  root.JarvisTradingRanking = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
