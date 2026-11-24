(function (root) {
  'use strict';
  function numeric(value) {
    if (value === null || value === undefined || typeof value === 'boolean' ||
        (typeof value === 'string' && value.trim() === '') ||
        !['number', 'string'].includes(typeof value)) return NaN;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : NaN;
  }
  function roundPremium(value) {
    return Math.round((value + Number.EPSILON) * 100) / 100;
  }
  function calculateLongOptionLevels(input) {
    const entry = numeric(input && input.entryPrice);
    const stop = numeric(input && input.stopPrice);
    const ratio = numeric(input && input.riskRewardRatio);
    if (!Number.isFinite(entry) || entry <= 0) throw new RangeError('Entry premium must be greater than ₹0.');
    if (!Number.isFinite(stop) || stop < 0 || stop >= entry) throw new RangeError('Stop-loss premium must be ₹0 or more and below entry.');
    if (!Number.isFinite(ratio) || ratio < 0.1 || ratio > 10) throw new RangeError('Risk–reward ratio must be between 0.1 and 10.');
    const risk = roundPremium(entry - stop);
    const reward = roundPremium(risk * ratio);
    const target = roundPremium(entry + reward);
    if (!Number.isFinite(target) || target <= entry) throw new RangeError('Target premium is outside the supported numeric range.');
    return { entryPrice: roundPremium(entry), stopPrice: roundPremium(stop), targetPrice: target,
      riskPerUnit: risk, rewardPerUnit: reward, riskRewardRatio: ratio };
  }
  const api = { calculateLongOptionLevels };
  root.JarvisRiskReward = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
