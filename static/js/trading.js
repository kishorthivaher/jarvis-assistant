'use strict';

(function () {

  const brokerRefreshButton = document.getElementById('refreshBrokerStatus');
  const brokerTestButton = document.getElementById('testBrokerConnection');
  const brokerConfigured = document.getElementById('brokerConfigured');
  const brokerTokenState = document.getElementById('brokerTokenState');
  const brokerTokenExpiry = document.getElementById('brokerTokenExpiry');
  const brokerTokenRemaining = document.getElementById('brokerTokenRemaining');
  const brokerStatusMessage = document.getElementById('brokerStatusMessage');
  let brokerTokenExpiryEpoch = null;

  function renderBrokerTokenCountdown() {
    if (!brokerTokenRemaining) return;
    if (!Number.isFinite(brokerTokenExpiryEpoch)) {
      brokerTokenRemaining.textContent = 'Expired / unavailable';
      return;
    }
    const remaining = Math.max(0, brokerTokenExpiryEpoch - Math.floor(Date.now() / 1000));
    brokerTokenRemaining.textContent = formatTokenRemaining(remaining);
    if (remaining === 0 && brokerTokenState) brokerTokenState.textContent = 'expired';
  }

  function formatTokenRemaining(seconds) {
    if (!Number.isFinite(Number(seconds)) || Number(seconds) <= 0) return 'Expired / unavailable';
    const total = Math.floor(Number(seconds));
    const days = Math.floor(total / 86400);
    const hours = Math.floor((total % 86400) / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    return (days ? days + 'd ' : '') + hours + 'h ' + minutes + 'm';
  }

  async function refreshBrokerStatus() {
    if (!brokerStatusMessage) return;
    if (brokerRefreshButton) brokerRefreshButton.disabled = true;
    brokerStatusMessage.textContent = 'Checking private broker configuration…';
    try {
      const response = await fetch('/api/trading/indstocks/status', {
        method: 'GET',
        credentials: 'same-origin',
        headers: { 'Accept': 'application/json' }
      });
      const payload = await response.json();
      if (!response.ok || !payload.success) {
        throw new Error(payload.error || 'Broker status is unavailable.');
      }
      const alertPanel = document.getElementById('brokerOwnerAlerts');
      if (alertPanel) {
        alertPanel.replaceChildren();
        const alerts = Array.isArray(payload.owner_alerts) ? payload.owner_alerts : [];
        for (const alert of alerts) {
          const item = document.createElement('article');
          item.className = 'broker-owner-alert ' + (alert.severity === 'critical' ? 'critical' : 'warning');
          const heading = document.createElement('strong');
          heading.textContent = String(alert.title || 'Broker notification');
          const message = document.createElement('p');
          message.textContent = String(alert.message || 'Broker authentication requires attention.');
          const time = document.createElement('small');
          time.textContent = alert.created_at
            ? new Date(Number(alert.created_at) * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) + ' IST'
            : '';
          item.append(heading, message, time);
          alertPanel.appendChild(item);
        }
        if (payload.alerts_available === false) {
          const item = document.createElement('article');
          item.className = 'broker-owner-alert warning';
          const heading = document.createElement('strong');
          heading.textContent = 'Owner alerts unavailable';
          const message = document.createElement('p');
          message.textContent = 'JARVIS could not load saved broker alerts. Refresh the status later; do not assume there are no pending alerts.';
          item.append(heading, message);
          alertPanel.appendChild(item);
        }
        alertPanel.hidden = alerts.length === 0 && payload.alerts_available !== false;
      }
      if (brokerConfigured) brokerConfigured.textContent = payload.configured ? 'Configured' : 'Not configured';
      const connectionSummary = document.getElementById('brokerConnectionSummary');
      const connectionDetail = document.getElementById('brokerConnectionDetail');
      if (connectionSummary) {
        connectionSummary.textContent = payload.configured ? 'Configured' : 'Needs setup';
        connectionSummary.classList.toggle('status-pending', !payload.configured);
      }
      if (connectionDetail) {
        connectionDetail.textContent = payload.configured
          ? 'Read-only credentials detected · market request not yet verified'
          : 'Secure broker setup is incomplete';
      }
      if (brokerTokenState) brokerTokenState.textContent = String(payload.token_state || 'unknown').replaceAll('_', ' ');
      if (brokerTokenExpiry) {
        brokerTokenExpiry.textContent = payload.token_expires_at
          ? new Date(Number(payload.token_expires_at) * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) + ' IST'
          : 'Not issued / not available';
      }
      const expiryEpoch = Number(payload.token_expires_at);
      brokerTokenExpiryEpoch = Number.isSafeInteger(expiryEpoch) && expiryEpoch > 0
        ? expiryEpoch : null;
      renderBrokerTokenCountdown();
      brokerStatusMessage.textContent = payload.status_available === false
        ? 'Configuration is known, but token metadata could not be read. No credentials were exposed.'
        : (payload.configured
          ? 'Secure read-only connection configuration detected. Market API access is not verified until a request succeeds.'
          : 'Add broker credentials securely in the server environment. Never paste them into this page or chat.');
    } catch (error) {
      const alertPanel = document.getElementById('brokerOwnerAlerts');
      if (alertPanel) {
        alertPanel.replaceChildren();
        const item = document.createElement('article');
        item.className = 'broker-owner-alert warning';
        const heading = document.createElement('strong');
        heading.textContent = 'Owner alerts could not be refreshed';
        const message = document.createElement('p');
        message.textContent = 'The latest broker alert status is unknown. Retry the status refresh; do not rely on previously displayed alerts.';
        item.append(heading, message);
        alertPanel.appendChild(item);
        alertPanel.hidden = false;
      }
      if (brokerConfigured) brokerConfigured.textContent = 'Unavailable';
      if (brokerTokenState) brokerTokenState.textContent = 'Status unavailable';
      if (brokerTokenExpiry) brokerTokenExpiry.textContent = '—';
      brokerTokenExpiryEpoch = null;
      if (brokerTokenRemaining) brokerTokenRemaining.textContent = '—';
      brokerStatusMessage.textContent = error instanceof Error ? error.message : 'Could not load broker status.';
    } finally {
      if (brokerRefreshButton) brokerRefreshButton.disabled = false;
    }
  }

  async function testBrokerConnection() {
    if (!brokerStatusMessage || !brokerTestButton) return;
    brokerTestButton.disabled = true;
    brokerStatusMessage.textContent = 'Testing read-only broker connection…';
    let outcomeMessage = '';
    let connected = false;
    try {
      const response = await fetch('/api/trading/indstocks/test-connection', {
        method: 'GET',
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { 'Accept': 'application/json' }
      });
      const payload = await response.json();
      if (!response.ok || !payload.success) {
        throw new Error(payload.error || 'Broker connection could not be verified.');
      }
      connected = true;
      outcomeMessage =
        'Broker connection verified successfully. Profile details were not retrieved or displayed. Live orders remain disabled.';
    } catch (error) {
      outcomeMessage =
        error instanceof Error ? error.message : 'Broker connection test failed.';
    } finally {
      brokerTestButton.disabled = false;
    }

    // Reload token metadata and owner alerts after either result. A 401/403
    // may have invalidated the cached token and created an owner alert.
    await refreshBrokerStatus();
    brokerStatusMessage.textContent = outcomeMessage;
    if (connected && brokerTokenState &&
        String(brokerTokenState.textContent).toLowerCase().includes('active')) {
      brokerTokenState.textContent = 'Active · connection verified';
    }
  }

  if (brokerRefreshButton) brokerRefreshButton.addEventListener('click', refreshBrokerStatus);
  if (brokerTestButton) brokerTestButton.addEventListener('click', testBrokerConnection);
  refreshBrokerStatus();
  window.setInterval(renderBrokerTokenCountdown, 1000);

  const capital = document.getElementById('tradingCapital');
  const reserve = document.getElementById('tradingReserve');
  const reserveAmount = document.getElementById('reserveAmount');
  const deployableAmount = document.getElementById('deployableAmount');
  const estimatedCharges = document.getElementById('estimatedCharges');
  const estimatedSlippageBps = document.getElementById('estimatedSlippageBps');
  const maxTradeLossInput = document.getElementById('paperMaxTradeLoss');
  const dailyLossLimitInput = document.getElementById('paperDailyLossLimit');
  const savePaperSettingsButton = document.getElementById('savePaperSettings');
  const paperSettingsStatus = document.getElementById('paperSettingsStatus');

  const scannerButton = document.getElementById('runScanner');
  const scannerUnderlying = document.getElementById('scannerUnderlying');
  const scannerExpiry = document.getElementById('scannerExpiry');
  const scannerSide = document.getElementById('scannerSide');
  const scannerStatus = document.getElementById('scannerStatus');
  const scannerSummary = document.getElementById('scannerSummary');
  const scannerRows = document.getElementById('scannerRows');
  let scannerData = null;

  function displayValue(value, digits = 2) {
    if (value === null || value === undefined || value === '') return '—';
    const number = Number(value);
    return Number.isFinite(number) ? number.toLocaleString('en-IN', { maximumFractionDigits: digits }) : '—';
  }

  function displayMarketMetric(value, digits, minimum, maximum) {
    if (value === null || value === undefined || typeof value === 'boolean' ||
        (typeof value === 'string' && value.trim() === '') ||
        !['number', 'string'].includes(typeof value)) return '—';
    const number = Number(value);
    if (!Number.isFinite(number) ||
        (minimum !== null && number < minimum) ||
        (maximum !== null && number > maximum)) return 'Invalid';
    return number.toLocaleString('en-IN', { maximumFractionDigits: digits });
  }

  function isValidQuoteObject(quote) {
    if (!quote || typeof quote !== 'object' || Array.isArray(quote)) return false;
    const knownQuoteFields = [
      'last_price', 'oi', 'previous_oi', 'oi_change', 'oi_change_pct',
      'volume', 'iv', 'delta', 'gamma', 'theta', 'vega',
      'top_bid_price', 'top_bid_quantity', 'top_ask_price', 'top_ask_quantity'
    ];
    return knownQuoteFields.some(field => Object.prototype.hasOwnProperty.call(quote, field));
  }

  function safeFiniteNumber(value) {
    if (value === null || value === undefined || typeof value === 'boolean' ||
        (typeof value === 'string' && value.trim() === '') ||
        !['number', 'string'].includes(typeof value)) return NaN;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : NaN;
  }

  function affordabilityLabel(contract) {
    const quote = contract && contract.quote;
    const capitalValue = safeFiniteNumber(capital && capital.value);
    const reserveValue = safeFiniteNumber(reserve && reserve.value);
    const chargesText = estimatedCharges && estimatedCharges.value;
    const slippageText = estimatedSlippageBps && estimatedSlippageBps.value;
    const chargesValue = safeFiniteNumber(chargesText);
    const slippageValue = safeFiniteNumber(slippageText);
    const premium = safeFiniteNumber(quote && quote.last_price);
    const lotSize = safeFiniteNumber(contract && contract.lot_size);
    if (!contract || typeof contract !== 'object' ||
        !isValidQuoteObject(quote) ||
        !Number.isFinite(capitalValue) || capitalValue <= 0 ||
        !reserve || !Number.isFinite(reserveValue) || reserveValue < 0 || reserveValue > capitalValue ||
        !Number.isFinite(chargesValue) || chargesValue < 0 ||
        !Number.isFinite(slippageValue) || slippageValue < 0 ||
        !Number.isFinite(premium) || premium <= 0 ||
        !Number.isInteger(lotSize) || lotSize <= 0 ||
        contract.quote_status !== 'available') {
      return 'Not verified';
    }
    const deployable = capitalValue - reserveValue;
    const premiumNotional = premium * lotSize;
    const slippageCost = premiumNotional * (slippageValue / 10000) * 2;
    const totalEstimatedCost = premiumNotional + chargesValue + slippageCost;
    if (!Number.isFinite(totalEstimatedCost)) return 'Not verified';
    return totalEstimatedCost <= deployable
      ? 'Affordable · ₹' + displayValue(totalEstimatedCost)
      : 'Over budget · ₹' + displayValue(totalEstimatedCost);
  }

  function renderDerivativesSummary() {
    const fields = {
      call: document.getElementById('derivCallOi'),
      put: document.getElementById('derivPutOi'),
      pcr: document.getElementById('derivPcr'),
      change: document.getElementById('derivOiChange'),
      callChange: document.getElementById('derivCallOiChange'),
      putChange: document.getElementById('derivPutOiChange')
    };
    if (!scannerData) {
      for (const field of Object.values(fields)) if (field) field.textContent = 'Unavailable';
      return;
    }
    const selectedExpiry = scannerExpiry && scannerExpiry.value;
    const expiryRows = (scannerData.expiries || []).filter(item => !selectedExpiry || item.expiry === selectedExpiry);
    const quoted = expiryRows.flatMap(item => (item.contracts || [])
      .filter(contract => contract.quote_status === 'available' && isValidQuoteObject(contract.quote)));
    const sides = {
      CE: { current: 0, previous: 0, count: 0, currentComplete: quoted.length > 0, previousComplete: quoted.length > 0 },
      PE: { current: 0, previous: 0, count: 0, currentComplete: quoted.length > 0, previousComplete: quoted.length > 0 }
    };
    let callOi = 0, putOi = 0, previousOi = 0;
    let currentComplete = quoted.length > 0;
    let previousComplete = quoted.length > 0;
    let callCount = 0, putCount = 0;
    for (const contract of quoted) {
      const quote = contract.quote;
      const side = sides[contract.option_type];
      const oi = Number(quote.oi);
      if (!Number.isFinite(oi) || oi < 0) {
        currentComplete = false;
        if (side) side.currentComplete = false;
      } else {
        if (contract.option_type === 'CE') { callOi += oi; callCount += 1; }
        if (contract.option_type === 'PE') { putOi += oi; putCount += 1; }
        if (side) { side.current += oi; side.count += 1; }
      }
      const prior = Number(quote.previous_oi);
      if (quote.previous_oi === null || quote.previous_oi === undefined ||
          quote.previous_oi === '' || !Number.isFinite(prior) || prior < 0) {
        previousComplete = false;
        if (side) side.previousComplete = false;
      } else {
        previousOi += prior;
        if (side) side.previous += prior;
      }
    }
    if (fields.call) fields.call.textContent = callCount ? displayValue(callOi, 0) : 'Unavailable';
    if (fields.put) fields.put.textContent = putCount ? displayValue(putOi, 0) : 'Unavailable';
    if (fields.pcr) fields.pcr.textContent = currentComplete && callCount && putCount && callOi > 0
      ? displayValue(putOi / callOi, 3) : 'Unavailable · current OI incomplete';
    if (fields.change) fields.change.textContent = currentComplete && previousComplete && previousOi > 0
      ? displayValue(((callOi + putOi - previousOi) / previousOi) * 100, 2) + '%'
      : 'Unavailable · current or previous OI incomplete';
    for (const [sideName, field] of [['CE', fields.callChange], ['PE', fields.putChange]]) {
      const side = sides[sideName];
      if (!field) continue;
      field.textContent = side.count > 0 && side.currentComplete && side.previousComplete && side.previous > 0
        ? displayValue(((side.current - side.previous) / side.previous) * 100, 2) + '%'
        : 'Unavailable · side OI incomplete';
    }
  }
  function renderExpiryCoverage(expiries, sideFilter) {
    const coverage = document.getElementById('scannerExpiryCoverage');
    if (!coverage) return;
    coverage.replaceChildren();
    if (!Array.isArray(expiries) || !expiries.length) {
      coverage.textContent = 'No expiry coverage details were returned by the market-data service.';
      return;
    }
    const heading = document.createElement('strong');
    heading.textContent = 'Per-expiry quote coverage';
    coverage.appendChild(heading);
    for (const item of expiries) {
      if (!item || typeof item.expiry !== 'string') continue;
      const allContracts = Array.isArray(item.contracts) ? item.contracts : [];
      const filteredContracts = allContracts.filter(contract =>
        contract && typeof contract === 'object' &&
        (!sideFilter || contract.option_type === sideFilter)
      );
      const total = filteredContracts.length;
      const quotedRows = filteredContracts
        .filter(contract => contract.quote_status === 'available' && isValidQuoteObject(contract.quote))
        .map(contract => ({ expiry: item.expiry, contract }));
      const quoted = quotedRows.length;
      const chainUnavailable = filteredContracts.filter(contract =>
        contract.quote_status === 'chain_unavailable'
      ).length;
      const notReturned = filteredContracts.filter(contract =>
        contract.quote_status === 'not_returned'
      ).length;
      const malformedAvailable = filteredContracts.filter(contract =>
        contract.quote_status === 'available' && !isValidQuoteObject(contract.quote)
      ).length;
      const validCounts = Number.isInteger(total) && total >= 0 &&
        Number.isInteger(quoted) && quoted >= 0 && quoted <= total;
      const line = document.createElement('p');
      if (!validCounts || !Array.isArray(item.contracts)) {
        line.textContent = item.expiry + ': filtered coverage counts unavailable or inconsistent';
        coverage.appendChild(line);
        continue;
      }
      const pct = total ? (quoted / total * 100).toFixed(1) : '0.0';
      let status = 'No discovered contracts to assess for this side';
      if (total > 0 && quoted === total) status = 'all discovered contracts quoted';
      else if (quoted > 0 && malformedAvailable > 0) status = 'partial coverage; some quote payloads malformed';
      else if (quoted > 0 && chainUnavailable > 0) status = 'partial quote coverage; some chain requests failed';
      else if (quoted > 0) status = 'partial quote coverage';
      else if (malformedAvailable > 0) status = 'provider returned malformed quote data';
      else if (chainUnavailable === total && total > 0) status = 'option-chain request unavailable';
      else if (notReturned > 0) status = 'provider returned no quotes';
      else if (total > 0) status = 'quote coverage unavailable';
      line.textContent = item.expiry + ': ' + quoted + '/' + total +
        ' ' + (sideFilter || 'CE + PE') + ' contracts quoted (' + pct + '%) · ' + status;
      coverage.appendChild(line);

      // Analytics quality is informational and does not alter liquidity eligibility.
      const ranking = window.JarvisTradingRanking;
      const diagnostics = ranking && typeof ranking.diagnoseAffordableContracts === 'function'
        ? ranking.diagnoseAffordableContracts(quotedRows) : null;
      const analyticsLine = document.createElement('small');
      if (!diagnostics) {
        analyticsLine.textContent = '  Analytics quality: unavailable';
      } else if (!diagnostics.total) {
        analyticsLine.textContent = '  Analytics quality: no returned quotes for this side/filter';
      } else {
        analyticsLine.textContent = '  Analytics quality (' + diagnostics.total + ' quotes): missing/invalid IV ' +
          diagnostics.missingIv + '/' + diagnostics.invalidIv +
          ', Delta ' + diagnostics.missingDelta + '/' + diagnostics.invalidDelta +
          ', Gamma ' + diagnostics.missingGamma + '/' + diagnostics.invalidGamma +
          ', Theta ' + diagnostics.missingTheta + '/' + diagnostics.invalidTheta +
          ', Vega ' + diagnostics.missingVega + '/' + diagnostics.invalidVega +
          '. Informational only; liquidity ranking is unchanged.';
      }
      coverage.appendChild(analyticsLine);
    }
  }

  function renderRecommendationDiagnostics() {
    const reasonNode=document.getElementById('recommendationDiagnosticsReason');
    const blockersNode=document.getElementById('recommendationBlockers');
    const watchlistNode=document.getElementById('recommendationWatchlistRows');
    const metricNodes={
      contracts:document.getElementById('diagnosticContracts'),
      quotes:document.getElementById('diagnosticQuotes'),
      rankable:document.getElementById('diagnosticRankable'),
      affordable:document.getElementById('diagnosticAffordable')
    };
    if(!reasonNode||!blockersNode||!watchlistNode)return;
    if(!scannerData||!Array.isArray(scannerData.expiries)){
      reasonNode.textContent='Scanner data is not available yet. Check the read-only broker connection and retry the scan.';
      Object.values(metricNodes).forEach(node=>{if(node)node.textContent='—';});
      blockersNode.replaceChildren();watchlistNode.replaceChildren();
      const row=document.createElement('tr'),cell=document.createElement('td');
      cell.colSpan=5;cell.textContent='No verified scanner data. No candidate has been invented.';
      row.appendChild(cell);watchlistNode.appendChild(row);return;
    }
    const expiryFilter=scannerExpiry&&scannerExpiry.value,sideFilter=scannerSide&&scannerSide.value;
    const entries=[];
    for(const expiry of scannerData.expiries){
      if(expiryFilter&&expiry.expiry!==expiryFilter)continue;
      for(const contract of Array.isArray(expiry.contracts)?expiry.contracts:[]){
        if(sideFilter&&contract.option_type!==sideFilter)continue;
        entries.push({expiry:expiry.expiry,contract});
      }
    }
    const quoted=entries.filter(item=>item.contract&&item.contract.quote_status==='available'&&isValidQuoteObject(item.contract.quote));
    const ranking=window.JarvisTradingRanking;
    const ranked=ranking&&typeof ranking.rankAffordableContracts==='function'?ranking.rankAffordableContracts(quoted):[];
    const affordable=quoted.filter(item=>affordabilityLabel(item.contract).startsWith('Affordable')).length;
    if(metricNodes.contracts)metricNodes.contracts.textContent=displayValue(entries.length,0);
    if(metricNodes.quotes)metricNodes.quotes.textContent=displayValue(quoted.length,0);
    if(metricNodes.rankable)metricNodes.rankable.textContent=displayValue(ranked.length,0);
    if(metricNodes.affordable)metricNodes.affordable.textContent=displayValue(affordable,0);
    reasonNode.textContent='No validated recommendation is published. The current probability model has not passed independent out-of-time validation for live option contracts. Liquidity and 4/5 indicator consensus are research filters only; they cannot be presented as a win probability.';
    const reasons=[];
    const noQuote=entries.length-quoted.length;
    let missingOi=0,missingVolume=0,missingBidAsk=0,invalidBook=0;
    for(const item of quoted){
      const quote=item.contract.quote||{};
      const oi=safeFiniteNumber(quote.oi),volume=safeFiniteNumber(quote.volume);
      const bid=safeFiniteNumber(quote.top_bid_price),ask=safeFiniteNumber(quote.top_ask_price);
      if(!Number.isFinite(oi)||oi<=0)missingOi++;
      if(!Number.isFinite(volume)||volume<=0)missingVolume++;
      if(!Number.isFinite(bid)||bid<=0||!Number.isFinite(ask)||ask<=0)missingBidAsk++;
      else if(ask<bid)invalidBook++;
    }
    if(noQuote)reasons.push(noQuote+' contract(s) have no verified quote.');
    if(missingOi)reasons.push(missingOi+' quoted contract(s) are missing positive open interest.');
    if(missingVolume)reasons.push(missingVolume+' quoted contract(s) are missing positive volume.');
    if(missingBidAsk)reasons.push(missingBidAsk+' quoted contract(s) are missing a valid bid/ask pair.');
    if(invalidBook)reasons.push(invalidBook+' quoted contract(s) have crossed bid/ask prices.');
    if(!ranked.length&&quoted.length)reasons.push('No quoted contract currently passes every liquidity-ranking input.');
    if(!affordable)reasons.push('No verified quote currently passes the user-entered affordability estimate, or required capital/cost inputs are incomplete.');
    reasons.push('Probability gate: NOT VALIDATED. No percentage or trade recommendation will be fabricated.');
    blockersNode.replaceChildren();
    for(const reason of reasons){const item=document.createElement('li');item.textContent=reason;blockersNode.appendChild(item);}
    watchlistNode.replaceChildren();
    const candidates=ranked.length?ranked.slice(0,5):quoted.slice(0,5);
    if(!candidates.length){
      const row=document.createElement('tr'),cell=document.createElement('td');
      cell.colSpan=5;cell.textContent='No verified quote candidates for the selected filters.';
      row.appendChild(cell);watchlistNode.appendChild(row);return;
    }
    const rankedSymbols=new Set(ranked.map(item=>item.contract.trading_symbol));
    for(const candidate of candidates){
      const contract=candidate.contract,quote=contract.quote||{};
      const isRanked=rankedSymbols.has(contract.trading_symbol);
      const note=isRanked?'Liquidity-ranked research candidate · probability not validated':'Not liquidity-rankable · review missing OI, volume or bid/ask data';
      const row=document.createElement('tr');
      const values=[contract.trading_symbol||'Symbol unavailable',candidate.expiry||'—',
        Number.isFinite(safeFiniteNumber(quote.last_price))?'₹'+displayValue(quote.last_price):'—',
        isRanked?displayValue(candidate.liquidity_score,1)+'/100':'Unranked',note];
      for(const value of values){const cell=document.createElement('td');cell.textContent=String(value);row.appendChild(cell);}
      watchlistNode.appendChild(row);
    }
  }

  let liquidityLtpRefreshInFlight = false;
  async function refreshLiquidityWatchlistLtp() {
    if (liquidityLtpRefreshInFlight || document.hidden || !scannerData || !Array.isArray(scannerData.expiries) || !scannerUnderlying) return;
    const status = document.getElementById('liquidityWatchlistRefreshStatus');
    const expiryFilter = scannerExpiry && scannerExpiry.value;
    const sideFilter = scannerSide && scannerSide.value;
    const entries = [];
    for (const expiry of scannerData.expiries) {
      if (expiryFilter && expiry.expiry !== expiryFilter) continue;
      for (const contract of Array.isArray(expiry.contracts) ? expiry.contracts : []) {
        if (!contract || contract.quote_status !== 'available' || !isValidQuoteObject(contract.quote)) continue;
        if (sideFilter && contract.option_type !== sideFilter) continue;
        entries.push({ expiry: expiry.expiry, contract });
      }
    }
    const ranking = window.JarvisTradingRanking;
    const ranked = ranking && typeof ranking.rankAffordableContracts === 'function'
      ? ranking.rankAffordableContracts(entries) : [];
    const candidates = (ranked.length ? ranked : entries).slice(0, 5);
    const ids = [...new Set(candidates.map(item => String(item.contract.security_id || '')).filter(id => /^\d+$/.test(id)))];
    if (!ids.length) {
      if (status) status.textContent = 'LTP auto-refresh: no verified shortlist contracts for the selected filters.';
      return;
    }
    liquidityLtpRefreshInFlight = true;
    try {
      const params = new URLSearchParams({ security_ids: ids.join(','), underlying: scannerUnderlying.value });
      const response = await fetch('/api/trading/indstocks/shortlist-ltp?' + params.toString(), {
        method: 'GET', credentials: 'same-origin', headers: { 'Accept': 'application/json' }
      });
      const payload = await response.json();
      if (!response.ok || !payload || !payload.success) throw new Error(payload && payload.error || 'LTP refresh unavailable');
      let updated = 0;
      for (const item of candidates) {
        const id = String(item.contract.security_id || '');
        const price = Number(payload.quotes && payload.quotes[id]);
        if (Number.isFinite(price) && price > 0) {
          item.contract.quote = item.contract.quote || {};
          item.contract.quote.last_price = price;
          updated++;
        }
      }
      renderRecommendationDiagnostics();
      if (status) {
        const fetchedAt = new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'medium' }).format(new Date());
        status.textContent = 'LTP auto-refresh: ' + updated + '/' + ids.length + ' shortlist quotes updated at ' + fetchedAt + ' IST. OI, volume and spread remain from the last full scan.';
      }
    } catch (error) {
      if (status) status.textContent = 'LTP auto-refresh paused after an error: ' + (error instanceof Error ? error.message : 'market quote unavailable') + '. Manual full scan remains available.';
    } finally {
      liquidityLtpRefreshInFlight = false;
    }
  }

  function renderScannerRows() {
    if (!scannerData || !scannerRows) {
      renderDerivativesSummary();
      return;
    }
    renderDerivativesSummary();
    renderExpiryCoverage(scannerData.expiries, scannerSide && scannerSide.value);
    const expiryFilter = scannerExpiry.value;
    const sideFilter = scannerSide.value;
    const affordableRows = [];
    const quotedRows = [];
    let matchingContracts = 0;
    let quotedContracts = 0;
    let chainUnavailableContracts = 0;
    let quoteNotReturnedContracts = 0;
    let malformedAvailableQuotes = 0;
    let overBudgetContracts = 0;
    let notVerifiedContracts = 0;
    for (const expiry of scannerData.expiries || []) {
      if (expiryFilter && expiry.expiry !== expiryFilter) continue;
      for (const contract of expiry.contracts || []) {
        if (sideFilter && contract.option_type !== sideFilter) continue;
        matchingContracts += 1;
        const entry = { expiry: expiry.expiry, contract };
        if (contract.quote_status === 'available' && isValidQuoteObject(contract.quote)) {
          quotedContracts += 1;
          quotedRows.push(entry);
        } else if (contract.quote_status === 'chain_unavailable') {
          chainUnavailableContracts += 1;
        } else if (contract.quote_status === 'not_returned') {
          quoteNotReturnedContracts += 1;
        } else if (contract.quote_status === 'available' && !isValidQuoteObject(contract.quote)) {
          malformedAvailableQuotes += 1;
        }
        const affordability = affordabilityLabel(contract);
        if (affordability.startsWith('Affordable')) {
          affordableRows.push(entry);
        } else if (affordability.startsWith('Over budget')) {
          overBudgetContracts += 1;
        } else {
          notVerifiedContracts += 1;
        }
      }
    }
    const ranking = window.JarvisTradingRanking;
    // Show verified quote readings even before capital/cost settings are entered.
    // Affordability is a separate label and never hides real market data.
    const rankedRows = ranking ? ranking.rankAffordableContracts(quotedRows) : [];
    const affordableRankedCount = rankedRows.filter(item =>
      affordabilityLabel(item.contract).startsWith('Affordable')).length;
    const diagnostics = ranking && typeof ranking.diagnoseAffordableContracts === 'function'
      ? ranking.diagnoseAffordableContracts(quotedRows) : null;
    const rows = rankedRows.length
      ? rankedRows.slice(0, 5)
      : quotedRows.slice(0, 5);
    renderRecommendationDiagnostics();
    scannerRows.replaceChildren();
    if (scannerSummary) {
      const quoteCoverage = matchingContracts
        ? (quotedContracts / matchingContracts * 100).toFixed(1) + '%'
        : '0.0%';
      scannerSummary.textContent = 'Live quotes: ' + quotedContracts + '/' + matchingContracts +
        ' matching contracts (' + quoteCoverage + '). Option-chain request: up to ' +
        displayValue(scannerData.quote_strike_limit_per_expiry, 0) + ' strikes on each side of ATM (auto-expanded using discovered strikes, capped at 100 per expiry); ' +
        displayValue(scannerData.strike_request_truncated_expiry_count, 0) + ' expiry request(s) reached the 100-strikes-per-side cap (up to 201 strikes per expiry). Coverage is measured against discovered contracts. Affordable complete lots: ' + affordableRows.length +
        '; over your deployable budget: ' + overBudgetContracts +
        '; not verified: ' + notVerifiedContracts +
        '; chain request unavailable: ' + chainUnavailableContracts +
        '; quote not returned: ' + quoteNotReturnedContracts +
        '; inconsistent available quote: ' + malformedAvailableQuotes + '. Top ' + rows.length +
        (rankedRows.length
          ? ' relative-liquidity candidates from ' + rankedRows.length + ' contracts with complete liquidity data. '
          : (quotedRows.length ? 'Showing verified quote records; liquidity rank is unavailable until OI, volume and spread are complete. ' : '')) +
        'Ranking uses relative OI (40%), volume (40%) and tighter bid/ask spread (20%). ' +
        (diagnostics ? 'Quote-data checks across all returned quotes: missing/invalid OI ' + diagnostics.invalidOi +
          ', volume ' + diagnostics.invalidVolume + ', bid ' + diagnostics.invalidBid +
          ', ask ' + diagnostics.invalidAsk + ', invalid LTP ' + diagnostics.invalidLtp +
          ', invalid lot size ' + diagnostics.invalidLotSize + ', crossed books ' + diagnostics.crossedBook +
          '. Analytics data (missing/invalid): IV ' + diagnostics.missingIv + '/' + diagnostics.invalidIv +
          ', Delta ' + diagnostics.missingDelta + '/' + diagnostics.invalidDelta +
          ', Gamma ' + diagnostics.missingGamma + '/' + diagnostics.invalidGamma +
          ', Theta ' + diagnostics.missingTheta + '/' + diagnostics.invalidTheta +
          ', Vega ' + diagnostics.missingVega + '/' + diagnostics.invalidVega +
          '. These analytics checks do not independently exclude otherwise valid liquidity quotes. ' +
          'Liquidity-eligible quotes: ' + diagnostics.rankable + '/' + diagnostics.total +
          '; affordable and rankable: ' + affordableRankedCount + '. ' : '') +
        'This is not a buy/sell signal, profitability prediction or calibrated probability. Capital fit is an estimate only; broker funds and strategy risk are not verified.';
    }
    if (!rows.length) {
      const tr = document.createElement('tr');
      const td = document.createElement('td');
      td.colSpan = 18;
      if (!matchingContracts) {
        td.textContent = 'No contracts match these expiry and option-side filters. Choose another expiry or select CE + PE to broaden the results.';
      } else if (!quotedContracts && chainUnavailableContracts === matchingContracts) {
        td.textContent = 'The option-chain request was unavailable for all matching contracts. Check broker/API connectivity and retry; no live quotes were verified.';
      } else if (!quotedContracts && chainUnavailableContracts > 0) {
        td.textContent = 'No live quotes were verified. The option-chain request failed for ' + chainUnavailableContracts +
          ' contracts and the provider returned no quote for ' + quoteNotReturnedContracts +
          ' others. Check the broker/API status and retry later.';
      } else if (!quotedContracts && quoteNotReturnedContracts > 0) {
        td.textContent = 'The option-chain request completed, but the provider returned no quotes for ' +
          quoteNotReturnedContracts + ' discovered contracts. This may be partial strike coverage; refresh or select another expiry.';
      } else if (!quotedContracts) {
        td.textContent = 'No valid quote payloads were available. ' + malformedAvailableQuotes +
          ' contracts were marked available without quote details. Refresh market data and check the API response.';
      } else {
        td.textContent = 'No complete verified quote records were returned for these filters. Market data has not been replaced with estimates.';
      }
      tr.appendChild(td);
      scannerRows.appendChild(tr);
      return;
    }
    const fragment = document.createDocumentFragment();
    for (const item of rows) {
      const contract = item.contract;
      const quote = contract.quote || {};
      const values = [
        item.expiry,
        displayValue(contract.strike_price, 2),
        contract.option_type || '—',
        contract.trading_symbol || '—',
        displayValue(contract.lot_size, 0),
        displayValue(quote.last_price),
        displayValue(quote.oi, 0),
        displayValue(quote.volume, 0),
        displayValue(item.liquidity_score, 1) + '/100',
        displayValue(item.spread_pct, 4) + '%',
        displayMarketMetric(quote.iv, 2, 0, null),
        displayMarketMetric(quote.delta, 4, -1, 1),
        displayMarketMetric(quote.gamma, 6, 0, null),
        displayMarketMetric(quote.theta, 4, null, null),
        displayMarketMetric(quote.vega, 4, 0, null),
        contract.quote_status || 'not_returned',
        affordabilityLabel(contract)
      ];
      const tr = document.createElement('tr');
      for (const value of values) {
        const td = document.createElement('td');
        td.textContent = String(value);
        tr.appendChild(td);
      }
      const actionCell = document.createElement('td');
      const useButton = document.createElement('button');
      useButton.type = 'button';
      useButton.className = 'scanner-use-option';
      useButton.textContent = 'Use';
      useButton.setAttribute('data-use-option', 'true');
      useButton.dataset.symbol = String(contract.trading_symbol || '');
      useButton.dataset.side = String(contract.option_type || '');
      useButton.dataset.entry = String(quote.last_price);
      useButton.dataset.lotSize = String(contract.lot_size);
      useButton.setAttribute('aria-label', 'Use ' + String(contract.trading_symbol || 'selected option') + ' in Possibility Diagram');
      actionCell.appendChild(useButton);
      const premiumButton = document.createElement('button');
      premiumButton.type = 'button';
      premiumButton.className = 'scanner-use-option';
      premiumButton.textContent = 'Premium';
      premiumButton.setAttribute('data-analyze-option', 'true');
      premiumButton.dataset.securityId = String(contract.security_id || '');
      premiumButton.dataset.expiry = String(item.expiry || '');
      premiumButton.dataset.underlying = String(scannerData.underlying || '');
      premiumButton.dataset.symbol = String(contract.trading_symbol || '');
      premiumButton.setAttribute('aria-label', 'Load current premium indicators for ' + String(contract.trading_symbol || 'selected option'));
      premiumButton.disabled = !/^\d+$/.test(premiumButton.dataset.securityId) || !premiumButton.dataset.expiry;
      actionCell.appendChild(premiumButton);
      tr.appendChild(actionCell);
      fragment.appendChild(tr);
    }
    scannerRows.appendChild(fragment);
  }

  async function loadScanner() {
    if (!scannerButton || !scannerUnderlying || !scannerExpiry || !scannerRows) return;
    scannerButton.disabled = true;
    scannerStatus.textContent = 'Connecting securely…';
    scannerSummary.textContent = 'Requesting index IDs, expiries, contracts and available live quotes.';
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 90000);
    try {
      const symbol = scannerUnderlying.value;
      const response = await fetch('/api/trading/indstocks/scan/' + encodeURIComponent(symbol), {
        method: 'GET',
        credentials: 'same-origin',
        headers: { 'Accept': 'application/json' },
        signal: controller.signal
      });
      let payload;
      try {
        payload = await response.json();
      } catch (_parseError) {
        throw new Error('Market data service returned an unreadable response. Please retry.');
      }
      if (!response.ok || !payload || !payload.success) {
        throw new Error(payload && payload.error
          ? payload.error
          : 'Market data is temporarily unavailable. Please retry.');
      }
      if (!payload.scanner || !Array.isArray(payload.scanner.expiries)) {
        throw new Error('Market data response is incomplete. Please retry.');
      }
      scannerData = payload.scanner;
      renderExpiryCoverage(scannerData.expiries);
      scannerExpiry.replaceChildren();
      const allOption = document.createElement('option');
      allOption.value = '';
      allOption.textContent = 'All expiries';
      scannerExpiry.appendChild(allOption);
      for (const item of scannerData.expiries) {
        if (!item || typeof item.expiry !== 'string') continue;
        const option = document.createElement('option');
        option.value = item.expiry;
        option.textContent = item.expiry;
        scannerExpiry.appendChild(option);
      }
      scannerSummary.textContent =
        scannerData.contract_count + ' listed CE/PE contracts · ' +
        scannerData.quoted_count + ' with quote data · ' +
        scannerData.expiry_count + ' expiries loaded. Only verified affordable complete lots will be shown.';
      const updatedAt = document.getElementById('scannerUpdatedAt');
      if (updatedAt) {
        const fetchedAt = new Intl.DateTimeFormat('en-IN', {
          timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'medium'
        }).format(new Date());
        updatedAt.textContent = 'Last successful fetch: ' + fetchedAt +
          ' IST. Provider quote timestamp is not supplied; freshness cannot be independently verified.';
      }
      scannerStatus.textContent = 'Read-only market data loaded';
      renderScannerRows();
      const firstPremiumButton = scannerRows.querySelector('button[data-analyze-option="true"]:not(:disabled)');
      if (firstPremiumButton) await loadCurrentOptionPremium(firstPremiumButton);
    } catch (error) {
      refreshBrokerStatus();
      scannerData = null;
      renderRecommendationDiagnostics();
      scannerRows.replaceChildren();
      const tr = document.createElement('tr');
      const td = document.createElement('td');
      td.colSpan = 18;
      td.textContent = error && error.name === 'AbortError'
        ? 'Market data request timed out after 90 seconds. Check the connection and retry.'
        : (error instanceof Error ? error.message : 'Market data connection failed. Please retry.');
      tr.appendChild(td);
      scannerRows.appendChild(tr);
      scannerSummary.textContent = 'No live data loaded. No recommendations or prices are being fabricated.';
      scannerStatus.textContent = 'Connection unavailable · Retry available';
    } finally {
      window.clearTimeout(timeoutId);
      scannerButton.disabled = false;
    }
  }

  if (scannerButton) scannerButton.addEventListener('click', loadScanner);
  if (scannerUnderlying) scannerUnderlying.addEventListener('change', loadScanner);
  if (scannerExpiry) scannerExpiry.addEventListener('change', renderScannerRows);
  if (scannerSide) scannerSide.addEventListener('change', renderScannerRows);
  // Populate the live scanner on page entry; the button remains available for manual refresh.
  loadScanner().finally(() => loadIndicators());


  const possibilitySymbol = document.getElementById('possibilitySymbol');
  const possibilitySide = document.getElementById('possibilitySide');
  const possibilityLotSize = document.getElementById('possibilityLotSize');
  const possibilityEntry = document.getElementById('possibilityEntry');
  const possibilityStop = document.getElementById('possibilityStop');
  const possibilityRatio = document.getElementById('possibilityRatio');
  const possibilityCustomRatio = document.getElementById('possibilityCustomRatio');
  const possibilityCustomRatioWrap = document.getElementById('possibilityCustomRatioWrap');
  const possibilityStatus = document.getElementById('possibilityStatus');
  const applyPossibilityToPaper = document.getElementById('applyPossibilityToPaper');
  let possibilityLevels = null;

  function possibilityCurrentRatio() {
    if (!possibilityRatio || !possibilityRatio.value) return NaN;
    return possibilityRatio.value === 'custom'
      ? safeFiniteNumber(possibilityCustomRatio && possibilityCustomRatio.value)
      : safeFiniteNumber(possibilityRatio.value);
  }

  function updatePossibilityDiagram() {
    const entryValue = document.getElementById('possibilityEntryValue');
    const stopValue = document.getElementById('possibilityStopValue');
    const targetValue = document.getElementById('possibilityTargetValue');
    const riskValue = document.getElementById('possibilityRiskValue');
    const rewardValue = document.getElementById('possibilityRewardValue');
    const ratioValue = document.getElementById('possibilityRatioValue');
    if (possibilityCustomRatioWrap && possibilityRatio) {
      const custom = possibilityRatio.value === 'custom';
      possibilityCustomRatioWrap.hidden = !custom;
      if (possibilityCustomRatio) possibilityCustomRatio.required = custom;
    }
    possibilityLevels = null;
    if (applyPossibilityToPaper) applyPossibilityToPaper.disabled = true;
    if (!window.JarvisRiskReward || typeof window.JarvisRiskReward.calculateLongOptionLevels !== 'function') {
      if (possibilityStatus) possibilityStatus.textContent = 'Risk/reward calculator is unavailable. Refresh the page and retry.';
      return;
    }
    try {
      const levels = window.JarvisRiskReward.calculateLongOptionLevels({
        entryPrice: possibilityEntry && possibilityEntry.value,
        stopPrice: possibilityStop && possibilityStop.value,
        riskRewardRatio: possibilityCurrentRatio()
      });
      const symbol = String(possibilitySymbol && possibilitySymbol.value || '').trim();
      const lotSize = safeFiniteNumber(possibilityLotSize && possibilityLotSize.value);
      if (!symbol || symbol.length > 120) throw new RangeError('Enter or select a valid contract symbol.');
      if (!Number.isInteger(lotSize) || lotSize <= 0) throw new RangeError('Enter the contract lot size as a positive whole number.');
      possibilityLevels = levels;
      if (entryValue) entryValue.textContent = '₹' + displayValue(levels.entryPrice);
      if (stopValue) stopValue.textContent = '₹' + displayValue(levels.stopPrice);
      if (targetValue) targetValue.textContent = '₹' + displayValue(levels.targetPrice);
      if (riskValue) riskValue.textContent = 'Risk: ₹' + displayValue(levels.riskPerUnit) + ' / unit';
      if (rewardValue) rewardValue.textContent = 'Reward: ₹' + displayValue(levels.rewardPerUnit) + ' / unit';
      if (ratioValue) ratioValue.textContent = '1 : ' + displayValue(levels.riskRewardRatio, 2);
      if (possibilityStatus) possibilityStatus.textContent = 'Target calculated from your entry, stop-loss and selected ratio. This is a planning level, not a trade recommendation.';
      if (applyPossibilityToPaper) applyPossibilityToPaper.disabled = false;
    } catch (error) {
      if (entryValue) entryValue.textContent = '—';
      if (stopValue) stopValue.textContent = '—';
      if (targetValue) targetValue.textContent = '—';
      if (riskValue) riskValue.textContent = 'Risk: —';
      if (rewardValue) rewardValue.textContent = 'Reward: —';
      if (ratioValue) ratioValue.textContent = '—';
      if (possibilityStatus) possibilityStatus.textContent = error instanceof Error ? error.message : 'Enter valid premium and risk/reward values.';
    }
  }

  for (const field of [possibilitySymbol, possibilityLotSize, possibilityEntry, possibilityStop, possibilityCustomRatio]) {
    if (field) field.addEventListener('input', updatePossibilityDiagram);
  }
  if (possibilitySide) possibilitySide.addEventListener('change', updatePossibilityDiagram);
  if (possibilityRatio) possibilityRatio.addEventListener('change', updatePossibilityDiagram);

  async function loadCurrentOptionPremium(button) {
    const status = document.getElementById('livePremiumStatus');
    const symbolNode = document.getElementById('livePremiumSymbol');
    const probability = document.getElementById('liveProbabilityValue');
    const probabilityNote = document.getElementById('liveProbabilityNote');
    const requiredNodes = [
      'livePremiumClose', 'livePremiumRsi', 'livePremiumEma',
      'livePremiumMacd', 'livePremiumAdx', 'livePremiumTrend'
    ].map(id => document.getElementById(id));
    if (!status || !symbolNode || !probability || !probabilityNote || requiredNodes.some(node => !node)) return;
    const securityId = String(button.dataset.securityId || '');
    const expiry = String(button.dataset.expiry || '');
    const underlying = String(button.dataset.underlying || '');
    const symbol = String(button.dataset.symbol || '');
    if (!/^\d+$/.test(securityId) || !expiry || !underlying || !symbol) {
      status.textContent = 'This scanner result is missing a verified current contract identifier.';
      return;
    }
    button.disabled = true;
    status.textContent = 'Fetching current option-premium candles and calculating indicators…';
    symbolNode.textContent = symbol;
    probability.textContent = 'Not validated';
    probabilityNote.textContent = 'Current option indicators are not a probability. No live estimate is published.';
    try {
      const end = Date.now();
      const start = end - 6 * 24 * 60 * 60 * 1000;
      const query = new URLSearchParams({
        security_id: securityId, interval: '5minute',
        start_time: String(start), end_time: String(end)
      });
      const response = await fetch(
        '/api/trading/indstocks/option-indicators/' +
        encodeURIComponent(underlying) + '/' + encodeURIComponent(expiry) + '?' + query.toString(),
        { method: 'GET', credentials: 'same-origin', cache: 'no-store',
          headers: { 'Accept': 'application/json' } }
      );
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(payload.error || 'Option-premium indicators are unavailable.');
      if (!payload.candle_count || !payload.indicators || !payload.indicators.latest) {
        requiredNodes.forEach(node => { node.textContent = 'Insufficient data'; });
        document.getElementById('livePremiumClose').textContent = 'No candles';
        status.textContent = payload.note || 'No current option-premium candles were returned.';
        return;
      }
      const latest = payload.indicators.latest;
      document.getElementById('livePremiumClose').textContent = '₹' + displayValue(payload.indicators.latest_close);
      document.getElementById('livePremiumRsi').textContent = displayValue(latest.rsi_14, 2);
      document.getElementById('livePremiumEma').textContent =
        displayValue(latest.ema_9, 2) + ' / ' + displayValue(latest.ema_20, 2);
      document.getElementById('livePremiumMacd').textContent = displayValue(latest.macd_histogram, 4);
      document.getElementById('livePremiumAdx').textContent = displayValue(latest.adx_14, 2);
      document.getElementById('livePremiumTrend').textContent =
        latest.supertrend_direction === 1 ? 'Bullish' :
        latest.supertrend_direction === -1 ? 'Bearish' : 'Not ready';
      const consensus = payload.indicators.consensus || null;
      const consensusNode = document.getElementById('livePremiumConsensus');
      if (consensusNode) {
        if (consensus && consensus.candidate) {
          const count = consensus.direction === 'BULLISH'
            ? consensus.bullish_votes : consensus.bearish_votes;
          consensusNode.textContent = consensus.direction + ' · ' + count + '/5 indicators agree';
        } else if (consensus) {
          consensusNode.textContent = 'No candidate · Bullish ' +
            consensus.bullish_votes + '/5 · Bearish ' + consensus.bearish_votes + '/5';
        } else {
          consensusNode.textContent = 'Insufficient indicator data';
        }
      }
      let watchlistSaveMessage = '';
      if (consensus && consensus.candidate) {
        const votes = consensus.direction === 'BULLISH'
          ? Number(consensus.bullish_votes) : Number(consensus.bearish_votes);
        if (Number.isInteger(votes) && votes >= 4) {
          const candidate = {
            underlying, option_symbol: payload.trading_symbol,
            side: payload.option_type, direction: consensus.direction,
            votes, latest_close: payload.indicators.latest_close,
            security_id: payload.security_id, expiry: payload.expiry,
            indicators: {
              rsi: latest.rsi_14,
              ema: { ema_9: latest.ema_9, ema_20: latest.ema_20 },
              macd: latest.macd_histogram,
              adx: latest.adx_14,
              supertrend: latest.supertrend_direction
            }
          };
          try {
            const saved = await fetch('/api/trading/paper/watchlist', {
              method: 'POST', credentials: 'same-origin',
              headers: paperMutationHeaders(), body: JSON.stringify(candidate)
            });
            const result = await saved.json();
            if (!saved.ok || !result.success) throw new Error(result.error || 'Watchlist save failed.');
            watchlistSaveMessage = result.duplicate
              ? 'Existing WATCHLIST candidate found in Trade Tracker.'
              : 'WATCHLIST candidate saved to Trade Tracker.';
            await loadTradeTracker();
          } catch (saveError) {
            watchlistSaveMessage = 'WATCHLIST save failed: ' +
              (saveError instanceof Error ? saveError.message : 'unknown error');
          }
        }
      }
      status.textContent = payload.candle_count + ' verified premium candles loaded (' +
        payload.interval + '). Consensus requires 4/5 indicators. ' +
        (watchlistSaveMessage ? watchlistSaveMessage + ' ' : '') +
        (consensus && consensus.candidate
          ? 'Apply remains locked until probability and risk fields are validated. '
          : '') +
        'This is not a calibrated probability or trade recommendation. ' +
        'Latest provider candle is not guaranteed real-time. Probability: ' +
        (payload.probability_status || 'not validated') + '.';
    } catch (error) {
      status.textContent = error instanceof Error ? error.message : 'Current option-premium analysis failed.';
    } finally {
      button.disabled = false;
    }
  }

  if (scannerRows) scannerRows.addEventListener('click', event => {
    const premiumButton = event.target && event.target.closest
      ? event.target.closest('[data-analyze-option="true"]') : null;
    if (premiumButton) {
      loadCurrentOptionPremium(premiumButton);
      return;
    }
    const button = event.target && event.target.closest ? event.target.closest('[data-use-option="true"]') : null;
    if (!button) return;
    const entry = safeFiniteNumber(button.dataset.entry);
    const lotSize = safeFiniteNumber(button.dataset.lotSize);
    const symbol = String(button.dataset.symbol || '').trim();
    const side = String(button.dataset.side || '').toUpperCase();
    if (!symbol || !Number.isFinite(entry) || entry <= 0 || !Number.isInteger(lotSize) || lotSize <= 0 || !['CE', 'PE'].includes(side)) {
      if (possibilityStatus) possibilityStatus.textContent = 'This scanner row does not contain a verified premium, lot size and option side.';
      return;
    }
    possibilitySymbol.value = symbol;
    possibilitySide.value = side;
    possibilityLotSize.value = String(lotSize);
    possibilityEntry.value = String(entry);
    possibilityStop.value = '';
    updatePossibilityDiagram();
    if (possibilityStatus) possibilityStatus.textContent = 'Scanner contract selected. Entry uses the returned LTP snapshot; set your own stop-loss and ratio. Quote freshness is not verified.';
    const section = document.getElementById('possibility');
    if (section && typeof section.scrollIntoView === 'function') section.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  if (applyPossibilityToPaper) applyPossibilityToPaper.addEventListener('click', () => {
    if (!possibilityLevels || !possibilitySymbol || !possibilitySide || !possibilityLotSize) return;
    const paperSymbol = document.getElementById('paperSymbol');
    const paperSide = document.getElementById('paperSide');
    const paperEntry = document.getElementById('paperEntry');
    const paperStop = document.getElementById('paperStop');
    const paperTarget = document.getElementById('paperTarget');
    const paperLotSize = document.getElementById('paperLotSize');
    if (!paperSymbol || !paperSide || !paperEntry || !paperStop || !paperTarget || !paperLotSize) return;
    paperSymbol.value = possibilitySymbol.value.trim();
    paperSide.value = possibilitySide.value;
    paperEntry.value = String(possibilityLevels.entryPrice);
    paperStop.value = String(possibilityLevels.stopPrice);
    paperTarget.value = String(possibilityLevels.targetPrice);
    paperLotSize.value = possibilityLotSize.value;
    const status = document.getElementById('paperTradeStatus');
    if (status) status.textContent = 'Your Possibility Diagram levels were copied into the paper form. Review all values and enter costs/slippage before opening a paper position.';
    const form = document.getElementById('paperTradeForm');
    if (form && typeof form.scrollIntoView === 'function') form.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  updatePossibilityDiagram();

  const researchUnderlying = document.getElementById('researchUnderlying');
  const researchExpiryFrom = document.getElementById('researchExpiryFrom');
  const researchExpiryTo = document.getElementById('researchExpiryTo');
  const researchExpiry = document.getElementById('researchExpiry');
  const researchContract = document.getElementById('researchContract');
  const researchInterval = document.getElementById('researchInterval');
  const researchStart = document.getElementById('researchStart');
  const researchEnd = document.getElementById('researchEnd');
  const researchCosts = document.getElementById('researchCosts');
  const researchSlippage = document.getElementById('researchSlippage');
  const researchStatus = document.getElementById('researchStatus');
  const researchResults = document.getElementById('researchResults');

  async function researchRequest(url) {
    const response = await fetch(url, {
      method: 'GET',
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json' }
    });
    const payload = await response.json();
    if (!response.ok || !payload.success) {
      if (response.status === 503) refreshBrokerStatus();
      throw new Error(payload.error || 'Historical research request failed.');
    }
    return payload;
  }

  function fillSelect(select, items, valueOf, labelOf, emptyLabel) {
    select.replaceChildren();
    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = emptyLabel;
    select.appendChild(placeholder);
    for (const item of items) {
      const option = document.createElement('option');
      option.value = valueOf(item);
      option.textContent = labelOf(item);
      select.appendChild(option);
    }
  }

  async function loadResearchExpiries() {
    if (!researchExpiryFrom.value || !researchExpiryTo.value) {
      researchStatus.textContent = 'Choose both expiry-search dates.';
      return;
    }
    researchStatus.textContent = 'Loading verified expired expiries…';
    try {
      const query = new URLSearchParams({
        expiry_from: researchExpiryFrom.value,
        expiry_to: researchExpiryTo.value
      });
      const payload = await researchRequest(
        '/api/trading/indstocks/expired-expiries/' +
        encodeURIComponent(researchUnderlying.value) + '?' + query.toString()
      );
      fillSelect(researchExpiry, payload.expiries || [], item => item, item => item, 'Select expiry');
      researchContract.replaceChildren();
      researchStatus.textContent = (payload.expiries || []).length +
        ' expired expiries found. Select up to ten expiries, then load their CE / PE contracts.';
    } catch (error) {
      researchStatus.textContent = error instanceof Error ? error.message : 'Expiry lookup failed.';
    }
  }

  async function loadResearchContracts() {
    const expiries = Array.from(researchExpiry.selectedOptions || [])
      .map(option => option.value).filter(Boolean);
    if (!expiries.length) {
      researchStatus.textContent = 'Select at least one expired expiry.';
      return;
    }
    if (expiries.length > 10) {
      researchStatus.textContent = 'Select no more than ten expiries in one research batch.';
      return;
    }
    researchStatus.textContent = 'Loading verified CE / PE chains for ' + expiries.length + ' expiries…';
    try {
      const contracts = [];
      for (const expiry of expiries) {
        const payload = await researchRequest(
          '/api/trading/indstocks/expired-contracts/' +
          encodeURIComponent(researchUnderlying.value) + '/' +
          encodeURIComponent(expiry)
        );
        for (const item of payload.contracts || []) {
          contracts.push({ ...item, expiry });
        }
      }
      fillSelect(
        researchContract,
        contracts,
        item => item.expiry + '|' + item.trading_symbol,
        item => item.expiry + ' · ' + item.trading_symbol + ' · ' + item.option_type +
          ' · strike ' + displayValue(item.strike_price, 2),
        'Select contracts'
      );
      researchStatus.textContent = contracts.length +
        ' verified CE / PE contracts loaded across ' + expiries.length +
        ' expiries. Select up to 50 contracts for batch research, or one for the single-contract evaluation.';
    } catch (error) {
      researchStatus.textContent = error instanceof Error ? error.message : 'Contract lookup failed.';
    }
  }

  function localDateEpoch(value, endOfDay) {
    if (!value) return NaN;
    return new Date(value + (endOfDay ? 'T23:59:59+05:30' : 'T00:00:00+05:30')).getTime();
  }

  function researchRangeLimitMessage(start, end) {
    const maxDays = researchInterval.value === '1day' ? 365 : 7;
    const maxRange = maxDays * 24 * 60 * 60 * 1000;
    if (end - start > maxRange) {
      return 'This interval supports at most ' + maxDays +
        ' days per provider request. Shorten the history window.';
    }
    return '';
  }

  async function runWalkForward() {
    if (!researchContract.value ||
        !researchStart.value || !researchEnd.value ||
        researchCosts.value === '' || researchSlippage.value === '') {
      researchStatus.textContent = 'Select a contract, history dates, estimated round-trip costs and slippage.';
      return;
    }
    const selectedIdentity = researchContract.value.split('|');
    const selectedExpiry = selectedIdentity[0];
    const selectedTradingSymbol = selectedIdentity.slice(1).join('|');
    if (!selectedExpiry || !selectedTradingSymbol) {
      researchStatus.textContent = 'Select a verified expiry and contract.';
      return;
    }
    const start = localDateEpoch(researchStart.value, false);
    const end = localDateEpoch(researchEnd.value, true);
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
      researchStatus.textContent = 'History end date must be after its start date.';
      return;
    }
    const rangeError = researchRangeLimitMessage(start, end);
    if (rangeError) {
      researchStatus.textContent = rangeError;
      return;
    }
    const button = document.getElementById('runWalkForward');
    button.disabled = true;
    researchStatus.textContent = 'Fetching actual expired option candles and evaluating held-out windows…';
    researchResults.textContent = 'Evaluation in progress. No live orders will be sent.';
    try {
      const query = new URLSearchParams({
        trading_symbol: selectedTradingSymbol,
        interval: researchInterval.value,
        start_time: String(start),
        end_time: String(end),
        round_trip_cost: researchCosts.value,
        slippage_bps: researchSlippage.value,
        train_bars: '260',
        validation_bars: '40',
        test_bars: '40'
      });
      const payload = await researchRequest(
        '/api/trading/indstocks/walk-forward/' +
        encodeURIComponent(researchUnderlying.value) + '/' +
        encodeURIComponent(selectedExpiry) + '?' + query.toString()
      );
      const evaluation = payload.evaluation;
      const metrics = evaluation.metrics || {};
      let probabilityResearch = null;
      let probabilityResearchError = '';
      try {
        probabilityResearch = await researchRequest(
          '/api/trading/indstocks/probability/' +
          encodeURIComponent(researchUnderlying.value) + '/' +
          encodeURIComponent(selectedExpiry) + '?' + query.toString()
        );
      } catch (probabilityError) {
        probabilityResearchError = probabilityError instanceof Error
          ? probabilityError.message : 'Probability research could not be completed.';
      }
      const probabilityModel = probabilityResearch && probabilityResearch.model_evaluation
        ? probabilityResearch.model_evaluation : {};
      const probabilityCounts = probabilityModel.sample_counts || {};
      const probabilityMetrics = probabilityModel.calibration && probabilityModel.calibration.metrics
        ? probabilityModel.calibration.metrics : {};
      const probabilityValue = document.getElementById('possibilityProbability');
      const probabilityNote = document.getElementById('possibilityProbabilityNote');
      if (probabilityValue && probabilityNote) {
        const resolved = Number(metrics.target_before_stop_sample_count || 0);
        const observed = metrics.target_before_stop_sample_rate;
        if (resolved > 0 && observed !== null && observed !== undefined && Number.isFinite(Number(observed))) {
          probabilityValue.textContent = displayValue(Number(observed) * 100, 1) + '%';
          probabilityNote.textContent = 'Observed in ' + resolved + ' resolved historical outcomes · not a live forecast';
        } else {
          probabilityValue.textContent = 'Insufficient data';
          probabilityNote.textContent = 'No resolved target/stop outcomes in this test window';
        }
      }
      researchResults.textContent = [
        payload.trading_symbol + ' · ' + payload.interval + ' · ' + payload.candle_count + ' candles',
        'Status: ' + evaluation.status + ' · Test windows: ' + evaluation.split_count,
        'Closed trades: ' + displayValue(metrics.trade_count, 0) + ' · Skipped: ' + displayValue(metrics.skipped_count, 0),
        'Net P&L: ₹' + displayValue(metrics.net_pnl) + ' · Win rate: ' +
          (metrics.win_rate === null ? 'Insufficient data' : displayValue(metrics.win_rate * 100) + '%'),
        'Profit factor: ' + displayValue(metrics.profit_factor) + ' · Expectancy: ₹' +
          displayValue(metrics.expectancy_per_trade) + ' · Max drawdown: ₹' + displayValue(metrics.max_drawdown),
        'Historical target-before-stop rate (descriptive only): ' +
          (metrics.target_before_stop_sample_rate === null ? 'Insufficient data' :
            displayValue(metrics.target_before_stop_sample_rate * 100) + '%'),
        'Resolved target/stop outcomes: ' + displayValue(metrics.target_before_stop_sample_count, 0) +
          ' · Time exits excluded: ' + displayValue(metrics.time_exits, 0),
        '95% Wilson confidence interval: ' +
          (Array.isArray(metrics.target_before_stop_wilson_95_ci) &&
            metrics.target_before_stop_wilson_95_ci.length === 2
            ? displayValue(metrics.target_before_stop_wilson_95_ci[0] * 100) + '%–' +
              displayValue(metrics.target_before_stop_wilson_95_ci[1] * 100) + '%'
            : 'Insufficient data'),
        'Indicator model: ' + (probabilityModel.status || 'not evaluated') +
          (probabilityCounts.total ? ' · samples ' + displayValue(probabilityCounts.total, 0) +
            ' (train ' + displayValue(probabilityCounts.train, 0) +
            ', calibration ' + displayValue(probabilityCounts.calibration, 0) +
            ', test ' + displayValue(probabilityCounts.test, 0) + ')' : ''),
        'Calibration Brier score: ' + (typeof probabilityMetrics.brier_score === 'number' && Number.isFinite(probabilityMetrics.brier_score)
          ? displayValue(probabilityMetrics.brier_score, 4) : 'Not available') +
          ' · ECE: ' + (typeof probabilityMetrics.expected_calibration_error === 'number' && Number.isFinite(probabilityMetrics.expected_calibration_error)
          ? displayValue(probabilityMetrics.expected_calibration_error, 4) : 'Not available'),
        'Current trade probability: NOT PUBLISHED' +
          (probabilityResearchError ? ' · ' + probabilityResearchError : ''),
        'Fees/slippage are user-supplied estimates, not broker-verified charges. Historical results do not predict future returns.'
      ].join('\n');
      researchStatus.textContent = 'Historical evaluation finished. Review sample size and each test window before drawing conclusions.';
    } catch (error) {
      researchResults.textContent = 'No valid evaluation result. Check the selected expired contract, date range and provider limits.';
      researchStatus.textContent = error instanceof Error ? error.message : 'Walk-forward evaluation failed.';
    } finally {
      button.disabled = false;
    }
  }

  const loadExpiriesButton = document.getElementById('loadResearchExpiries');
  const loadContractsButton = document.getElementById('loadResearchContracts');
  const runResearchButton = document.getElementById('runWalkForward');
  const runResearchBatchButton = document.getElementById('runResearchBatch');

  async function runResearchBatch() {
    const selectedContracts = Array.from(researchContract.selectedOptions || [])
      .map(option => option.value).filter(Boolean).map(value => {
        const parts = value.split('|');
        return { expiry: parts[0], trading_symbol: parts.slice(1).join('|') };
      });
    if (!selectedContracts.length || selectedContracts.length > 50) {
      researchStatus.textContent = 'Select between one and fifty verified contracts for batch research.';
      return;
    }
    const expiryCount = new Set(selectedContracts.map(item => item.expiry)).size;
    if (expiryCount > 10) {
      researchStatus.textContent = 'A batch can contain no more than ten expiries.';
      return;
    }
    if (!researchStart.value || !researchEnd.value ||
        researchCosts.value === '' || researchSlippage.value === '') {
      researchStatus.textContent = 'Enter the historical date range, round-trip costs and slippage estimate.';
      return;
    }
    const start = localDateEpoch(researchStart.value, false);
    const end = localDateEpoch(researchEnd.value, true);
    const costs = Number(researchCosts.value);
    const slippage = Number(researchSlippage.value);
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start ||
        !Number.isFinite(costs) || costs < 0 ||
        !Number.isFinite(slippage) || slippage < 0 || slippage >= 10000) {
      researchStatus.textContent = 'Check the historical dates, costs and slippage values.';
      return;
    }
    const rangeError = researchRangeLimitMessage(start, end);
    if (rangeError) {
      researchStatus.textContent = rangeError;
      return;
    }

    if (runResearchBatchButton) runResearchBatchButton.disabled = true;
    if (runResearchButton) runResearchButton.disabled = true;
    researchStatus.textContent = 'Fetching verified historical premium candles for ' +
      selectedContracts.length + ' contracts across ' + expiryCount + ' expiries…';
    researchResults.textContent = 'Contract-isolated research in progress. No probability or order is being generated.';
    try {
      const response = await fetch(
        '/api/trading/indstocks/research-batch/' + encodeURIComponent(researchUnderlying.value),
        {
          method: 'POST',
          credentials: 'same-origin',
          headers: paperMutationHeaders(),
          body: JSON.stringify({
            contracts: selectedContracts,
            interval: researchInterval.value,
            start_time: Math.trunc(start),
            end_time: Math.trunc(end),
            round_trip_cost: costs,
            slippage_bps: slippage
          })
        }
      );
      const payload = await response.json();
      if (!response.ok || !payload.success) {
        if (response.status === 503) refreshBrokerStatus();
        throw new Error(payload.error || 'Multi-contract research failed.');
      }
      const evaluation = payload.evaluation || {};
      const rows = evaluation.processed_contracts || [];
      const summary = rows.map(item =>
        item.expiry + ' · ' + item.trading_symbol +
        ' · ' + item.status +
        ' · candles ' + displayValue(item.candle_count, 0) +
        ' · labelled ' + displayValue(item.label_count, 0) +
        ' · lot ' + displayValue(item.lot_size, 0) +
        ' · model ' + (item.model && item.model.status ? item.model.status : 'not evaluated')
      );
      researchResults.textContent = [
        'Research status: ' + (evaluation.status || 'not evaluated'),
        'Verified contracts: ' + displayValue(evaluation.contract_count, 0) +
          ' · expiries: ' + displayValue(payload.expiry_count, 0),
        ...summary,
        'Cross-contract pooling: disabled',
        'Current probability: NOT PUBLISHED · live orders: DISABLED',
        'Historical diagnostics only. Fees and slippage are user estimates; results do not predict future returns.'
      ].join('\\n');
      researchStatus.textContent = 'Multi-contract historical research finished. Review each contract separately; insufficient data remains blocked.';
    } catch (error) {
      researchResults.textContent = 'No valid batch evaluation result. Review selected contracts, history range and provider limits.';
      researchStatus.textContent = error instanceof Error ? error.message : 'Multi-contract research failed.';
    } finally {
      if (runResearchBatchButton) runResearchBatchButton.disabled = false;
      if (runResearchButton) runResearchButton.disabled = false;
    }
  }

  if (researchUnderlying) researchUnderlying.addEventListener('change', () => {
    researchExpiry.replaceChildren();
    researchContract.replaceChildren();
    researchStatus.textContent = 'Underlying changed. Load expired expiries again before selecting contracts.';
    researchResults.textContent = 'No backtest result yet. Probability remains unavailable until separate calibration validation.';
  });
  if (researchExpiry) researchExpiry.addEventListener('change', () => {
    researchContract.replaceChildren();
    researchStatus.textContent = 'Expiry selection changed. Load CE / PE contracts for the selected expiries.';
  });
  if (loadExpiriesButton) loadExpiriesButton.addEventListener('click', loadResearchExpiries);
  if (loadContractsButton) loadContractsButton.addEventListener('click', loadResearchContracts);
  if (runResearchButton) runResearchButton.addEventListener('click', runWalkForward);
  if (runResearchBatchButton) runResearchBatchButton.addEventListener('click', runResearchBatch);

  const indicatorButton = document.getElementById('loadIndicators');
  const indicatorUnderlying = document.getElementById('indicatorUnderlying');
  const indicatorInterval = document.getElementById('indicatorInterval');
  const indicatorStart = document.getElementById('indicatorStart');
  const indicatorEnd = document.getElementById('indicatorEnd');
  const indicatorStatus = document.getElementById('indicatorStatus');
  const indicatorMetrics = document.getElementById('indicatorMetrics');

  function renderIndicatorMetrics(payload) {
    indicatorMetrics.replaceChildren();
    const snapshot = payload.indicators && payload.indicators.latest;
    if (!snapshot) {
      const empty = document.createElement('div');
      empty.className = 'indicator-empty';
      empty.textContent = payload.message || 'No indicator values are available for this date range.';
      indicatorMetrics.appendChild(empty);
      return;
    }
    const summary = document.createElement('div');
    summary.className = 'indicator-metric indicator-summary';
    const summaryTitle = document.createElement('small');
    summaryTitle.textContent = 'Market structure snapshot';
    const summaryText = document.createElement('strong');
    const numeric = value => typeof value === 'number' && Number.isFinite(value);
    const close = payload.indicators.latest_close;
    const ema9 = snapshot.ema_9, ema20 = snapshot.ema_20;
    const ema50 = snapshot.ema_50;
    const rsi = snapshot.rsi_14, macdHist = snapshot.macd_histogram;
    const adx = snapshot.adx_14;
    const trendReady = [close, ema9, ema20, ema50].every(numeric);
    const momentumReady = numeric(rsi) && numeric(macdHist);
    const trend = !trendReady ? 'Trend: insufficient EMA history' :
      (close > ema20 && ema9 > ema20 && ema20 > ema50) ? 'Trend alignment: bullish' :
      (close < ema20 && ema9 < ema20 && ema20 < ema50) ? 'Trend alignment: bearish' :
      'Trend alignment: mixed';
    const momentum = !momentumReady ? 'Momentum: insufficient history' :
      (rsi > 50 && macdHist > 0) ? 'Momentum: positive' :
      (rsi < 50 && macdHist < 0) ? 'Momentum: negative' : 'Momentum: mixed';
    const strength = !numeric(adx) ? 'Trend strength: unavailable' :
      (adx >= 25 ? 'Trend strength: stronger directional movement' :
        'Trend strength: weak / range-like');
    summaryText.textContent = trend + ' · ' + momentum + ' · ' + strength +
      '. Descriptive context only; not an entry signal or probability.';
    summary.append(summaryTitle, summaryText);
    indicatorMetrics.appendChild(summary);
    const metrics = [
      ['Index close', payload.indicators.latest_close, 2],
      ['EMA 9', snapshot.ema_9, 2],
      ['EMA 20', snapshot.ema_20, 2],
      ['EMA 50', snapshot.ema_50, 2],
      ['EMA 200', snapshot.ema_200, 2],
      ['SMA 20', snapshot.sma_20, 2],
      ['RSI 14', snapshot.rsi_14, 2],
      ['MACD', snapshot.macd, 4],
      ['MACD signal', snapshot.macd_signal, 4],
      ['MACD histogram', snapshot.macd_histogram, 4],
      ['VWAP', snapshot.vwap, 2],
      ['ADX 14', snapshot.adx_14, 2],
      ['ATR 14', snapshot.atr_14, 4],
      ['Bollinger upper', snapshot.bollinger_upper, 2],
      ['Bollinger middle', snapshot.bollinger_middle, 2],
      ['Bollinger lower', snapshot.bollinger_lower, 2],
      ['Stochastic %K', snapshot.stochastic_k_14, 2],
      ['Stochastic %D', snapshot.stochastic_d_3, 2],
      ['Supertrend', snapshot.supertrend_10_3, 2],
      ['Supertrend direction', snapshot.supertrend_direction === 1 ? 'Bullish' : snapshot.supertrend_direction === -1 ? 'Bearish' : null, 2],
      ['20-candle support', snapshot.support_20, 2],
      ['20-candle resistance', snapshot.resistance_20, 2]
    ];
    for (const [label, value, digits] of metrics) {
      const card = document.createElement('div');
      card.className = 'indicator-metric';
      const name = document.createElement('small');
      name.textContent = label;
      const reading = document.createElement('strong');
      reading.textContent = typeof value === 'string' ? value : displayValue(value, digits);
      card.append(name, reading);
      indicatorMetrics.appendChild(card);
    }
  }

  async function loadIndicators() {
    if (!indicatorButton || !indicatorUnderlying || !indicatorInterval ||
        !indicatorStart || !indicatorEnd || !indicatorStatus || !indicatorMetrics) return;
    if (!indicatorStart.value || !indicatorEnd.value) {
      indicatorStatus.textContent = 'Choose both start and end dates.';
      return;
    }
    const start = localDateEpoch(indicatorStart.value, false);
    const end = new Date(indicatorEnd.value + 'T00:00:00+05:30').getTime() + 86400000;
    const interval = indicatorInterval.value;
    const maxDays = interval === '1day' ? 365 : 7;
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
      indicatorStatus.textContent = 'End date must be on or after the start date.';
      return;
    }
    if (end - start > maxDays * 86400000) {
      indicatorStatus.textContent = 'Selected range exceeds the ' + maxDays + '-day limit for this interval.';
      return;
    }
    indicatorButton.disabled = true;
    indicatorStatus.textContent = 'Loading historical index candles and calculating indicators…';
    indicatorMetrics.replaceChildren();
    try {
      const query = new URLSearchParams({
        interval,
        start_time: String(start),
        end_time: String(end)
      });
      const response = await fetch(
        '/api/trading/indstocks/indicators/' +
        encodeURIComponent(indicatorUnderlying.value) + '?' + query.toString(),
        { method: 'GET', credentials: 'same-origin', headers: { 'Accept': 'application/json' } }
      );
      const payload = await response.json();
      if (!response.ok || !payload.success) {
        throw new Error(payload.error || 'Historical indicator request failed.');
      }
      renderIndicatorMetrics(payload);
      const status = payload.indicators ? payload.indicators.status : 'no_data';
      const latest = payload.indicators && payload.indicators.latest_timestamp;
      const latestDate = latest ? new Date(Number(latest) * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) : 'not available';
      indicatorStatus.textContent = payload.candle_count + ' candles loaded for ' +
        payload.underlying + ' · ' + interval + ' · ' + status.replaceAll('_', ' ') +
        ' · Latest candle: ' + latestDate + ' IST.';
    } catch (error) {
      refreshBrokerStatus();
      const empty = document.createElement('div');
      empty.className = 'indicator-empty';
      empty.textContent = error instanceof Error ? error.message : 'Indicator request failed.';
      indicatorMetrics.replaceChildren(empty);
      indicatorStatus.textContent = 'Historical indicator data unavailable.';
    } finally {
      indicatorButton.disabled = false;
    }
  }

  if (indicatorButton) indicatorButton.addEventListener('click', loadIndicators);

  function indiaDateInput(offsetDays) {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit'
    }).formatToParts(new Date());
    const values = Object.fromEntries(parts.map(part => [part.type, part.value]));
    const date = new Date(Date.UTC(
      Number(values.year), Number(values.month) - 1, Number(values.day) + offsetDays
    ));
    return date.getUTCFullYear() + '-' +
      String(date.getUTCMonth() + 1).padStart(2, '0') + '-' +
      String(date.getUTCDate()).padStart(2, '0');
  }

  if (indicatorStart && !indicatorStart.value) indicatorStart.value = indiaDateInput(-6);
  if (indicatorEnd && !indicatorEnd.value) indicatorEnd.value = indiaDateInput(0);
  if (indicatorUnderlying) indicatorUnderlying.addEventListener('change', loadIndicators);
  if (indicatorInterval) indicatorInterval.addEventListener('change', loadIndicators);

  function formatINR(value) {
    return new Intl.NumberFormat('en-IN', {
      style: 'currency',
      currency: 'INR',
      maximumFractionDigits: 0
    }).format(value);
  }

  function updateCapital() {
    const amount = Number(capital && capital.value);
    const reserveValue = Number(reserve && reserve.value);
    if (!Number.isFinite(amount) || amount <= 0 || !reserve || reserve.value === '' || !Number.isFinite(reserveValue) || reserveValue < 0 || reserveValue > amount) {
      reserveAmount.textContent = '—';
      deployableAmount.textContent = '—';
      return;
    }
    const held = reserveValue;
    reserveAmount.textContent = formatINR(held);
    deployableAmount.textContent = formatINR(amount - held);
  }

  if (capital && reserve && reserveAmount && deployableAmount) {
    capital.addEventListener('input', () => { updateCapital(); renderScannerRows(); });
    reserve.addEventListener('input', () => { updateCapital(); renderScannerRows(); });
    updateCapital();
  }
  const paperTradeForm = document.getElementById('paperTradeForm');
  const paperTradeStatus = document.getElementById('paperTradeStatus');
  const paperOpenButton = document.getElementById('paperOpenButton');
  let paperSettingsReady = false;
  if (paperOpenButton) paperOpenButton.disabled = true;
  const paperCsrfToken = document.querySelector('meta[name="jarvis-csrf-token"]')?.content || '';
  function paperMutationHeaders() {
    if (!paperCsrfToken) throw new Error('Security token missing. Reload the Trading page.');
    return {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      'X-Jarvis-CSRF-Token': paperCsrfToken
    };
  }
  const paperPositionRows = document.getElementById('paperPositionRows');
  const paperRefreshButton = document.getElementById('refreshPaperLedger');

  function formatPaperMoney(value) {
    if (value === null || value === undefined || value === '') return '—';
    const number = Number(value);
    return Number.isFinite(number) ? formatINR(number) : '—';
  }

  async function refreshPaperLedger() {
    if (!paperTradeStatus) return;
    if (paperRefreshButton) paperRefreshButton.disabled = true;
    try {
      const response = await fetch('/api/trading/paper/snapshot', {
        method: 'GET', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Accept': 'application/json' }
      });
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(payload.error || 'Paper ledger is unavailable.');
      const ledger = payload.ledger;
      const metrics = {
        paperEquity: ledger.current_equity,
        paperDeployed: ledger.deployed_capital,
        paperAvailable: ledger.available_capital,
        paperOpenRisk: ledger.open_risk_exposure,
        paperRealizedPnl: ledger.realized_pnl
      };
      for (const [id, value] of Object.entries(metrics)) {
        const node = document.getElementById(id);
        if (node) node.textContent = formatPaperMoney(value);
      }
      const reserveNode = document.getElementById('paperReserveStatus');
      if (reserveNode) reserveNode.textContent = ledger.reserve_protected ? 'Protected' : 'Reserve breached';
      paperPositionRows.replaceChildren();
      const positions = Array.isArray(ledger.positions) ? ledger.positions : [];
      if (!positions.length) {
        const row = document.createElement('tr');
        const cell = document.createElement('td');
        cell.colSpan = 10;
        cell.textContent = 'No paper positions yet.';
        row.appendChild(cell);
        paperPositionRows.appendChild(row);
      }
      for (const position of positions.slice().reverse()) {
        const row = document.createElement('tr');
        const values = [
          position.symbol, position.side, position.quantity,
          formatPaperMoney(position.entry_price), formatPaperMoney(position.stop_price),
          formatPaperMoney(position.target_price), position.status,
          formatPaperMoney(position.net_pnl), formatPaperMoney(position.exit_price)
        ];
        for (const value of values) {
          const cell = document.createElement('td');
          cell.textContent = String(value ?? '—');
          row.appendChild(cell);
        }
        const actionCell = document.createElement('td');
        if (position.status === 'OPEN') {
          const exitInput = document.createElement('input');
          exitInput.type = 'number';
          exitInput.min = '0';
          exitInput.step = '0.01';
          exitInput.placeholder = 'Exit ₹';
          exitInput.setAttribute('aria-label', 'Exit premium for ' + position.symbol);
          const closeButton = document.createElement('button');
          closeButton.type = 'button';
          closeButton.textContent = 'Close paper';
          closeButton.dataset.tradeId = position.trade_id;
          closeButton.addEventListener('click', () => closePaperTrade(position.trade_id, exitInput.value));
          actionCell.append(exitInput, closeButton);
        } else {
          actionCell.textContent = 'Closed';
        }
        row.appendChild(actionCell);
        paperPositionRows.appendChild(row);
      }
      paperTradeStatus.textContent = 'Paper ledger loaded. All positions are simulated; no broker order was sent.';
    } catch (error) {
      paperTradeStatus.textContent = error instanceof Error ? error.message : 'Paper ledger could not be loaded.';
    } finally {
      if (paperRefreshButton) paperRefreshButton.disabled = false;
    }
  }

  async function closePaperTrade(tradeId, exitPrice) {
    if (!exitPrice || !Number.isFinite(Number(exitPrice)) || Number(exitPrice) < 0) {
      paperTradeStatus.textContent = 'Enter a valid exit premium before closing.';
      return;
    }
    paperTradeStatus.textContent = 'Closing simulated paper position…';
    try {
      const response = await fetch('/api/trading/paper/trades/' + encodeURIComponent(tradeId) + '/close', {
        method: 'POST', credentials: 'same-origin',
        headers: paperMutationHeaders(),
        body: JSON.stringify({ exit_price: exitPrice })
      });
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(payload.error || 'Paper position could not be closed.');
      paperTradeStatus.textContent = 'Paper position closed and P&L saved.';
      await refreshPaperLedger();
    } catch (error) {
      paperTradeStatus.textContent = error instanceof Error ? error.message : 'Paper position could not be closed.';
    }
  }

  if (paperTradeForm) {
    paperTradeForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      const values = {
        symbol: document.getElementById('paperSymbol').value.trim(),
        side: document.getElementById('paperSide').value,
        entry_price: document.getElementById('paperEntry').value,
        stop_price: document.getElementById('paperStop').value,
        target_price: document.getElementById('paperTarget').value,
        lot_size: Number(document.getElementById('paperLotSize').value),
        lots: Number(document.getElementById('paperLots').value),
        entry_charges: document.getElementById('paperEntryCharges').value,
        exit_charges_estimate: document.getElementById('paperExitCharges').value,
        slippage_per_unit: document.getElementById('paperSlippage').value
      };
      if (!paperSettingsReady) {
        paperTradeStatus.textContent = 'Save and verify your capital and risk limits before opening a paper position.';
        return;
      }
      if (!paperTradeForm.reportValidity()) return;
      const openButton = paperOpenButton;
      openButton.disabled = true;
      paperTradeStatus.textContent = 'Checking owner risk limits and saving simulated position…';
      try {
        const response = await fetch('/api/trading/paper/trades', {
          method: 'POST', credentials: 'same-origin',
          headers: paperMutationHeaders(),
          body: JSON.stringify(values)
        });
        const payload = await response.json();
        if (!response.ok || !payload.success) throw new Error(payload.error || 'Paper position was rejected.');
        paperTradeForm.reset();
        paperTradeStatus.textContent = 'Paper position opened and saved. No broker order was sent.';
        await refreshPaperLedger();
      } catch (error) {
        paperTradeStatus.textContent = error instanceof Error ? error.message : 'Paper position could not be opened.';
      } finally {
        openButton.disabled = !paperSettingsReady;
      }
    });
  }
  if (paperRefreshButton) paperRefreshButton.addEventListener('click', refreshPaperLedger);

  async function loadPaperSettings() {
    if (!paperSettingsStatus) return;
    paperSettingsStatus.textContent = 'Loading your saved capital and risk settings…';
    try {
      const response = await fetch('/api/trading/paper/settings', {
        method: 'GET', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Accept': 'application/json' }
      });
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(payload.error || 'Settings could not be loaded.');
      const settings = payload.settings;
      if (settings) {
        const savedAmounts = [
          settings.starting_capital,
          settings.reserve_amount,
          settings.max_trade_loss_amount,
          settings.daily_loss_limit_amount
        ].map(value => {
          if (value === null || value === undefined || value === '' || typeof value === 'boolean') return NaN;
          return Number(value);
        });
        const [savedCapital, savedReserve, savedTradeLoss, savedDailyLoss] = savedAmounts;
        const savedSettingsValid = savedAmounts.every(Number.isFinite) &&
          savedCapital > 0 &&
          savedReserve >= 0 && savedReserve <= savedCapital &&
          savedTradeLoss > 0 && savedDailyLoss > 0;
        if (!savedSettingsValid) {
          paperSettingsReady = false;
          if (paperOpenButton) paperOpenButton.disabled = true;
          paperSettingsStatus.textContent =
            'Saved risk settings are invalid or incomplete. Correct all four amounts and save again before paper trading.';
          return false;
        }
        capital.value = String(savedCapital);
        reserve.value = String(savedReserve);
        maxTradeLossInput.value = String(savedTradeLoss);
        dailyLossLimitInput.value = String(savedDailyLoss);
        updateCapital();
        renderScannerRows();
        paperSettingsStatus.textContent = 'Your saved capital and risk settings are loaded and verified.';
        paperSettingsReady = true;
        if (paperOpenButton) paperOpenButton.disabled = false;
        return true;
      }
      paperSettingsStatus.textContent = 'No saved settings yet. Enter all four amounts and save.';
      return false;
    } catch (error) {
      paperSettingsStatus.textContent = error instanceof Error ? error.message : 'Settings could not be loaded.';
      return null;
    }
  }

  async function savePaperSettings() {
    if (!paperSettingsStatus || !savePaperSettingsButton) return;
    const values = {
      starting_capital: capital.value,
      reserve_amount: reserve.value,
      max_trade_loss_amount: maxTradeLossInput.value,
      daily_loss_limit_amount: dailyLossLimitInput.value
    };
    const amounts = Object.values(values).map(value =>
      value === '' || typeof value !== 'string' ? NaN : Number(value)
    );
    const [startingCapital, reserveValue, maxTradeLoss, dailyLossLimit] = amounts;
    if (amounts.some(value => !Number.isFinite(value))) {
      paperSettingsStatus.textContent = 'Enter valid numeric amounts in all four fields before saving.';
      return;
    }
    if (startingCapital <= 0) {
      paperSettingsStatus.textContent = 'Starting capital must be greater than ₹0.';
      return;
    }
    if (reserveValue < 0 || reserveValue > startingCapital) {
      paperSettingsStatus.textContent = 'Reserve must be between ₹0 and your starting capital.';
      return;
    }
    if (maxTradeLoss <= 0 || dailyLossLimit <= 0) {
      paperSettingsStatus.textContent = 'Maximum trade loss and daily loss limit must both be greater than ₹0.';
      return;
    }
    savePaperSettingsButton.disabled = true;
    paperSettingsStatus.textContent = 'Saving your private settings…';
    try {
      const response = await fetch('/api/trading/paper/settings', {
        method: 'PUT', credentials: 'same-origin', cache: 'no-store',
        headers: paperMutationHeaders(),
        body: JSON.stringify(values)
      });
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(payload.error || 'Settings could not be saved.');
      paperSettingsStatus.textContent = 'Capital and risk settings saved securely to your JARVIS account.';
      paperSettingsReady = true;
      if (paperOpenButton) paperOpenButton.disabled = false;
      updateCapital();
      renderScannerRows();
      await refreshPaperLedger();
    } catch (error) {
      paperSettingsStatus.textContent = error instanceof Error ? error.message : 'Settings could not be saved.';
    } finally {
      savePaperSettingsButton.disabled = false;
    }
  }

  function markPaperSettingsDirty() {
    paperSettingsReady = false;
    if (paperOpenButton) paperOpenButton.disabled = true;
    if (paperSettingsStatus) {
      paperSettingsStatus.textContent =
        'Risk settings changed. Save and verify the updated amounts before opening a paper position.';
    }
  }

  for (const field of [capital, reserve, maxTradeLossInput, dailyLossLimitInput]) {
    if (field) field.addEventListener('input', markPaperSettingsDirty);
  }

  if (savePaperSettingsButton) savePaperSettingsButton.addEventListener('click', savePaperSettings);
  if (estimatedCharges) estimatedCharges.addEventListener('input', renderScannerRows);
  if (estimatedSlippageBps) estimatedSlippageBps.addEventListener('input', renderScannerRows);

  const tradeTrackerRows = document.getElementById('tradeTrackerRows');
  const tradeTrackerHistoryRows = document.getElementById('tradeTrackerHistoryRows');
  const tradeTrackerStatus = document.getElementById('tradeTrackerStatus');

  function trackerCell(row, value) {
    const cell = document.createElement('td');
    cell.textContent = value === null || value === undefined || value === '' ? '—' : String(value);
    row.appendChild(cell);
    return cell;
  }

  let tradeTrackerRefreshInFlight = false;
  const latestPaperQuoteByTradeId = new Map();
  const latestPaperQuoteByRecommendationId = new Map();
  async function loadTradeTracker() {
    if (!tradeTrackerRows || !tradeTrackerHistoryRows || !tradeTrackerStatus || tradeTrackerRefreshInFlight) return;
    tradeTrackerRefreshInFlight = true;
    if (!tradeTrackerRows.children.length) tradeTrackerStatus.textContent = 'Loading saved recommendation history…';
    try {
      const response = await fetch('/api/trading/paper/recommendations?limit=500&offset=0', {
        method: 'GET', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Accept': 'application/json' }
      });
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(payload.error || 'Trade Tracker could not be loaded.');
      let paperPositions = [];
      let paperTradeRecords = [];
      try {
        const snapshotResponse = await fetch('/api/trading/paper/snapshot', {
          method: 'GET', credentials: 'same-origin', cache: 'no-store',
          headers: { 'Accept': 'application/json' }
        });
        const snapshot = await snapshotResponse.json();
        if (snapshotResponse.ok && snapshot.success &&
            snapshot.ledger && Array.isArray(snapshot.ledger.positions)) {
          paperPositions = snapshot.ledger.positions;
          paperTradeRecords = Array.isArray(snapshot.trades) ? snapshot.trades : [];
        }
      } catch (_snapshotError) {
        // Keep recommendation history visible even if the paper snapshot is unavailable.
      }
      tradeTrackerRows.replaceChildren();
      tradeTrackerHistoryRows.replaceChildren();
      const records = Array.isArray(payload.recommendations) ? payload.recommendations : [];
      let activeRowNumber = 0;
      let historyRowNumber = 0;
      for (let index = 0; index < records.length; index += 1) {
        const item = records[index];
        const tr = document.createElement('tr');
        trackerCell(tr, '');
        const details = item.recommendation || {};
        trackerCell(tr, item.option_symbol);
        const observedEntry = safeFiniteNumber(details.entry_price ?? details.observed_premium);
        trackerCell(tr, Number.isFinite(observedEntry) && observedEntry > 0 ? '₹' + displayValue(observedEntry) : '—');
        let displayTarget = safeFiniteNumber(details.target_price);
        let displayStop = safeFiniteNumber(details.stop_price);
        if (Number.isFinite(observedEntry) && observedEntry > 0) {
          const settings = (() => {
            try { return JSON.parse(window.localStorage.getItem('jarvis.aiProbability.preferences.v1') || '{}'); }
            catch (_error) { return {}; }
          })();
          const configuredRatio = Number(settings.riskRewardRatio || '2');
          const configuredRiskAmount = Number(settings.riskAmount || (aiRiskAmount && aiRiskAmount.value) || '');
          const pointValue = ({ NIFTY: 70, BANKNIFTY: 50, SENSEX: 20 })[String(item.underlying || '').toUpperCase()];
          const targetPoints = Number.isFinite(configuredRiskAmount) && configuredRiskAmount > 0 && pointValue
            ? Math.floor(configuredRiskAmount / pointValue) : NaN;
          if (Number.isFinite(targetPoints) && targetPoints > 0 && Number.isFinite(configuredRatio) && configuredRatio > 0) {
            if (!Number.isFinite(displayStop) || displayStop <= 0) displayStop = observedEntry - (targetPoints / configuredRatio);
            if (!Number.isFinite(displayTarget) || displayTarget <= observedEntry) displayTarget = observedEntry + targetPoints;
          }
        }
        trackerCell(tr, Number.isFinite(displayTarget) ? '₹' + displayValue(displayTarget) : '—');
        trackerCell(tr, Number.isFinite(displayStop) && displayStop > 0 ? '₹' + displayValue(displayStop) : '—');
        const validatedProbability = details.probability_status === 'validated_current' &&
          Number.isFinite(Number(details.probability)) && Number(details.probability) >= 0 && Number(details.probability) <= 1;
        const paperPosition = details.paper_trade_id
          ? paperPositions.find(position => position.trade_id === details.paper_trade_id)
          : null;
        const paperTradeRecord = details.paper_trade_id
          ? paperTradeRecords.find(record => record.trade_id === details.paper_trade_id)
          : null;
        const isClosed = Boolean(
          (paperPosition && String(paperPosition.status).toUpperCase() === 'CLOSED') ||
          (paperTradeRecord && String(paperTradeRecord.status).toUpperCase() === 'CLOSED')
        );
        const exitReason = paperTradeRecord && paperTradeRecord.trade
          ? paperTradeRecord.trade.exit_reason : null;
        const cachedQuote = details.paper_trade_id
          ? latestPaperQuoteByTradeId.get(String(details.paper_trade_id))
          : latestPaperQuoteByRecommendationId.get(String(item.recommendation_id));
        const savedExitPrice = paperTradeRecord && paperTradeRecord.trade &&
          paperTradeRecord.trade.close_args
          ? safeFiniteNumber(paperTradeRecord.trade.close_args.exit_price) : NaN;
        const watchlistOutcome = ['TARGET_HIT', 'STOP_LOSS_HIT'].includes(
          String(details.outcome_status || '').toUpperCase()
        );
        const watchlistExitPrice = safeFiniteNumber(details.exit_price);
        const savedCurrentValue = safeFiniteNumber(details.last_current_value);
        const currentPrice = isClosed && Number.isFinite(savedExitPrice)
          ? savedExitPrice
          : watchlistOutcome && Number.isFinite(watchlistExitPrice)
            ? watchlistExitPrice
            : cachedQuote && Number.isFinite(cachedQuote.price) ? cachedQuote.price
            : Number.isFinite(savedCurrentValue) && savedCurrentValue > 0 ? savedCurrentValue : NaN;
        const currentValueCell = trackerCell(tr, Number.isFinite(currentPrice)
          ? '₹' + displayValue(currentPrice) : '—');
        if (cachedQuote && Number.isFinite(cachedQuote.observedAt)) {
          currentValueCell.title = 'Last verified broker quote · ' +
            new Date(cachedQuote.observedAt * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) + ' IST';
        } else if (isClosed && Number.isFinite(savedExitPrice)) {
          currentValueCell.title = 'Final saved exit value';
        } else {
          const savedQuoteAt = safeFiniteNumber(details.last_quote_observed_at);
          if (Number.isFinite(savedQuoteAt) && savedQuoteAt > 0) {
            currentValueCell.title = 'Last saved broker quote · ' +
              new Date(savedQuoteAt * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) + ' IST';
          }
        }
        const livePnlPerUnit = Number.isFinite(currentPrice) && Number.isFinite(observedEntry)
          ? currentPrice - observedEntry : NaN;
        trackerCell(tr, isClosed && paperPosition && Number.isFinite(Number(paperPosition.net_pnl))
          ? '₹' + displayValue(paperPosition.net_pnl)
          : Number.isFinite(livePnlPerUnit)
            ? (livePnlPerUnit > 0 ? '+' : '') + '₹' + displayValue(livePnlPerUnit) + ' / unit'
            : '—');
        trackerCell(tr, validatedProbability
          ? (Number(details.probability) * 100).toFixed(1) + '%'
          : 'Not validated');
        trackerCell(tr, isClosed
          ? exitReason === 'TARGET' ? 'Target Hit'
          : exitReason === 'STOP_LOSS' ? 'Stop-loss Hit'
          : (paperPosition && Number(paperPosition.net_pnl) >= 0 ? 'Win' : 'Loss')
          : String(details.outcome_status || '').toUpperCase() === 'TARGET_HIT' ? 'WIN · TARGET HIT'
          : String(details.outcome_status || '').toUpperCase() === 'STOP_LOSS_HIT' ? 'LOSS · STOPLOSS HIT'
          : item.status === 'CANCELLED' ? 'Cancelled'
          : item.status === 'NOT_TAKEN' ? 'Not taken'
          : item.status === 'APPLIED' ? 'Applied · open'
          : details.record_type === 'WATCHLIST'
            ? 'Pending · ' + String(details.direction || '—') + ' · ' +
              displayValue(details.indicator_votes, 0) + '/5'
            : 'Pending');
        const isHistoryRow = item.status === 'CANCELLED' || item.status === 'NOT_TAKEN' || Boolean(isClosed);
        const actions = document.createElement('td');
        if (isHistoryRow) {
          actions.textContent = 'Saved in history';
        }
        const apply = document.createElement('button');
        apply.type = 'button';
        apply.textContent = 'Apply';
        const entry = Number(details.entry_price);
        const target = Number(details.target_price);
        const step = ({ NIFTY: 5, BANKNIFTY: 10, SENSEX: 20 })[String(item.underlying || '').toUpperCase()];
        const costs = ['entry_charges', 'exit_charges_estimate', 'slippage_per_unit']
          .every(key => details[key] !== null && details[key] !== undefined &&
            details[key] !== '' && Number.isFinite(Number(details[key])) && Number(details[key]) >= 0);
        const complete = Number.isFinite(entry) && Number.isFinite(target) &&
          target >= entry && Number.isFinite(step) && target <= entry + step &&
          Number(details.stop_price) > 0 &&
          Number.isInteger(Number(details.lot_size)) && Number(details.lot_size) > 0 &&
          Number.isInteger(Number(details.lots)) && Number(details.lots) > 0 &&
          ['CE', 'PE'].includes(details.side) && costs && validatedProbability;
        apply.disabled = item.status !== 'PENDING' || !complete;
        apply.title = complete
          ? 'Run server-side Paper Trading capital, charges and risk checks. No broker order will be sent.'
          : 'A verified current probability plus complete entry, stop, target, option side, lot size, lots and cost estimates are required before applying.';
        apply.addEventListener('click', async () => {
          apply.disabled = true;
          try {
            const applied = await fetch(
              '/api/trading/paper/recommendations/' + encodeURIComponent(item.recommendation_id) + '/apply',
              { method: 'POST', credentials: 'same-origin',
                headers: paperMutationHeaders(), body: JSON.stringify({}) }
            );
            const result = await applied.json();
            if (!applied.ok || !result.success) throw new Error(result.error || 'Paper risk validation rejected this recommendation.');
            tradeTrackerStatus.textContent = 'Paper position opened successfully. No broker order was sent.';
            await Promise.all([loadTradeTracker(), refreshPaperLedger()]);
          } catch (error) {
            tradeTrackerStatus.textContent = error instanceof Error ? error.message : 'Recommendation could not be applied.';
            apply.disabled = false;
          }
        });
        if (!isHistoryRow) actions.appendChild(apply);
        if (!isHistoryRow && item.status === 'PENDING') {
          const cancel = document.createElement('button');
          cancel.type = 'button';
          cancel.textContent = 'Cancel';
          cancel.className = 'tracker-cancel-button';
          cancel.addEventListener('click', async () => {
            cancel.disabled = true;
            try {
              const changed = await fetch(
                '/api/trading/paper/recommendations/' + encodeURIComponent(item.recommendation_id) + '/status',
                { method: 'POST', credentials: 'same-origin',
                  headers: paperMutationHeaders(),
                  body: JSON.stringify({ status: 'CANCELLED' }) }
              );
              const result = await changed.json();
              if (!changed.ok || !result.success) throw new Error(result.error || 'Cancel was not saved.');
              await loadTradeTracker();
            } catch (error) {
              tradeTrackerStatus.textContent = error instanceof Error ? error.message : 'Cancel could not be saved.';
              cancel.disabled = false;
            }
          });
          actions.appendChild(cancel);
        }
        tr.appendChild(actions);
        if (isHistoryRow) {
          historyRowNumber += 1;
          tr.cells[0].textContent = historyRowNumber;
          tradeTrackerHistoryRows.appendChild(tr);
        } else {
          activeRowNumber += 1;
          tr.cells[0].textContent = activeRowNumber;
          tradeTrackerRows.appendChild(tr);
        }
      }
      if (!activeRowNumber) {
        const empty = document.createElement('tr');
        const cell = trackerCell(empty, 'No open recommendations.');
        cell.colSpan = 10;
        tradeTrackerRows.appendChild(empty);
      }
      if (!historyRowNumber) {
        const empty = document.createElement('tr');
        const cell = trackerCell(empty, 'No completed or cancelled recommendations yet.');
        cell.colSpan = 10;
        tradeTrackerHistoryRows.appendChild(empty);
      }
      const refreshedAt = new Date().toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata' });
      tradeTrackerStatus.textContent = 'Current: ' + activeRowNumber +
        ' · History: ' + historyRowNumber + ' (latest 15-day records) · Last updated ' +
        refreshedAt + ' IST · Auto-refresh every 3 seconds.';
    } catch (error) {
      tradeTrackerRows.replaceChildren();
      tradeTrackerHistoryRows.replaceChildren();
      const row = document.createElement('tr');
      const cell = trackerCell(row, 'Recommendation history unavailable. Retry the page later.');
      cell.colSpan = 10;
      tradeTrackerRows.appendChild(row);
      tradeTrackerHistoryRows.appendChild(row.cloneNode(true));
      tradeTrackerStatus.textContent = error instanceof Error ? error.message : 'Trade Tracker is unavailable.';
    } finally {
      tradeTrackerRefreshInFlight = false;
    }
  }


  const aiProbabilityRows = document.getElementById('aiProbabilityRows');
  const aiProbabilityStatus = document.getElementById('aiProbabilityStatus');
  const aiWinThreshold = document.getElementById('aiWinThreshold');
  const aiRiskRewardRatio = document.getElementById('aiRiskRewardRatio');
  const aiRiskAmount = document.getElementById('aiRiskAmount');
  const aiProbabilitySettingsStatus = document.getElementById('aiProbabilitySettingsStatus');
  const aiProbabilityPreferencesKey = 'jarvis.aiProbability.preferences.v1';
  function loadAIProbabilityPreferences() {
    try {
      const saved = JSON.parse(window.localStorage.getItem(aiProbabilityPreferencesKey) || '{}');
      const threshold = Number(saved.winThreshold);
      const ratio = String(saved.riskRewardRatio === '1.1' ? '2' : (saved.riskRewardRatio || '2'));
      if (aiWinThreshold && Number.isFinite(threshold) && threshold >= 0 && threshold <= 100) aiWinThreshold.value = String(threshold);
      if (aiRiskRewardRatio && ['1', '1.1', '1.5', '2', '3'].includes(ratio)) aiRiskRewardRatio.value = ratio;
      const riskAmount = safeFiniteNumber(saved.riskAmount);
      if (aiRiskAmount && Number.isFinite(riskAmount) && riskAmount > 0) aiRiskAmount.value = String(riskAmount);
    } catch (_error) {
      if (aiProbabilitySettingsStatus) aiProbabilitySettingsStatus.textContent = 'Browser settings could not be loaded; using 70% and 1:2 defaults.';
    }
  }
  function saveAIProbabilityPreferences() {
    const threshold = safeFiniteNumber(aiWinThreshold && aiWinThreshold.value);
    const ratio = String(aiRiskRewardRatio && aiRiskRewardRatio.value || '');
    const riskAmount = safeFiniteNumber(aiRiskAmount && aiRiskAmount.value);
    if (!Number.isFinite(riskAmount) || riskAmount <= 0 || !Number.isFinite(threshold) || threshold < 0 || threshold > 100 || !['1', '1.1', '1.5', '2', '3'].includes(ratio)) {
      if (aiProbabilitySettingsStatus) aiProbabilitySettingsStatus.textContent = 'Enter a win threshold from 0 to 100 and choose a supported ratio.';
      return false;
    }
    try {
      window.localStorage.setItem(aiProbabilityPreferencesKey, JSON.stringify({ winThreshold: threshold, riskRewardRatio: ratio, riskAmount }));
      if (aiProbabilitySettingsStatus) aiProbabilitySettingsStatus.textContent = 'Saved in this browser · minimum ' + threshold + '% · risk/reward 1:' + ratio + '.';
      return true;
    } catch (_error) {
      if (aiProbabilitySettingsStatus) aiProbabilitySettingsStatus.textContent = 'Could not save browser preferences. Current selections will still apply until this page closes.';
      return false;
    }
  }
  loadAIProbabilityPreferences();
  if (aiWinThreshold) aiWinThreshold.addEventListener('change', () => { saveAIProbabilityPreferences(); loadAIProbabilityRecommendations(); });
  if (aiRiskAmount) aiRiskAmount.addEventListener('change', () => { saveAIProbabilityPreferences(); loadTradeTracker(); });
  if (aiRiskRewardRatio) aiRiskRewardRatio.addEventListener('change', () => {
    saveAIProbabilityPreferences();
    if (possibilityRatio) {
      possibilityRatio.value = aiRiskRewardRatio.value;
      updatePossibilityDiagram();
    }
  });
  if (possibilityRatio && aiRiskRewardRatio) {
    possibilityRatio.value = aiRiskRewardRatio.value;
    updatePossibilityDiagram();
  }

  async function loadAIProbabilityRecommendations() {
    if (!aiProbabilityRows || !aiProbabilityStatus) return;
    aiProbabilityStatus.textContent = 'Checking saved recommendations for a validated current probability…';
    try {
      const response = await fetch('/api/trading/paper/recommendations?limit=100&offset=0', {
        method: 'GET', credentials: 'same-origin', cache: 'no-store',
        headers: { 'Accept': 'application/json' }
      });
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(payload.error || 'AI recommendations are unavailable.');
      const minimumProbability = safeFiniteNumber(aiWinThreshold && aiWinThreshold.value) / 100;
      const records = (Array.isArray(payload.recommendations) ? payload.recommendations : [])
        .filter(item => {
          const details = item && item.recommendation ? item.recommendation : {};
          const probability = Number(details.probability);
          return item.status === 'PENDING' && details.probability_status === 'validated_current' &&
            Number.isFinite(probability) && probability >= minimumProbability && probability <= 1;
        }).slice(0, 10);
      aiProbabilityRows.replaceChildren();
      if (!records.length) {
        const row = document.createElement('tr');
        const cell = document.createElement('td');
        cell.colSpan = 8;
        cell.className = 'ai-empty-cell';
        cell.textContent = 'No independently validated current recommendation meets the selected ' + displayValue(minimumProbability * 100, 0) + '% minimum filter.';
        row.appendChild(cell);
        aiProbabilityRows.appendChild(row);
        aiProbabilityStatus.textContent = 'No current probability is published. Historical walk-forward results are research only and cannot unlock Apply.';
        return;
      }
      records.forEach(item => {
        const details = item.recommendation || {};
        const row = document.createElement('tr');
        const premium = safeFiniteNumber(details.entry_price);
        const lotSizeForAmount = safeFiniteNumber(details.lot_size);
        const lotsForAmount = safeFiniteNumber(details.lots);
        const entryCharges = safeFiniteNumber(details.entry_charges);
        const exitCharges = safeFiniteNumber(details.exit_charges_estimate);
        const slippagePerUnit = safeFiniteNumber(details.slippage_per_unit);
        const requiredAmount = [premium, lotSizeForAmount, lotsForAmount, entryCharges, exitCharges, slippagePerUnit].every(Number.isFinite) &&
          premium > 0 && Number.isInteger(lotSizeForAmount) && lotSizeForAmount > 0 &&
          Number.isInteger(lotsForAmount) && lotsForAmount > 0 && entryCharges >= 0 && exitCharges >= 0 && slippagePerUnit >= 0
          ? premium * lotSizeForAmount * lotsForAmount + entryCharges + exitCharges + slippagePerUnit * lotSizeForAmount * lotsForAmount
          : NaN;
        const values = [
          item.option_symbol,
          '₹' + displayValue(details.entry_price),
          '₹' + displayValue(details.target_price),
          Number.isFinite(requiredAmount) ? '₹' + displayValue(requiredAmount) : 'Not verified',
          '₹' + displayValue(details.stop_price),
          displayValue(Number(details.probability) * 100, 1) + '%'
        ];
        values.forEach((value, index) => {
          const cell = document.createElement('td');
          cell.textContent = value;
          if (index === 5) cell.className = 'probability-value';
          row.appendChild(cell);
        });
        const resultCell = document.createElement('td');
        resultCell.textContent = 'Pending';
        row.appendChild(resultCell);
        const actionCell = document.createElement('td');
        const apply = document.createElement('button');
        apply.type = 'button';
        apply.textContent = 'Apply';
        const entry = Number(details.entry_price);
        const target = Number(details.target_price);
        const stop = Number(details.stop_price);
        const step = ({ NIFTY: 5, BANKNIFTY: 10, SENSEX: 20 })[String(item.underlying || '').toUpperCase()];
        const costsValid = ['entry_charges', 'exit_charges_estimate', 'slippage_per_unit'].every(key =>
          details[key] !== null && details[key] !== undefined && details[key] !== '' &&
          Number.isFinite(Number(details[key])) && Number(details[key]) >= 0);
        const complete = Number.isFinite(entry) && entry > 0 && Number.isFinite(target) &&
          target >= entry && Number.isFinite(step) && target <= entry + step &&
          Number.isFinite(stop) && stop > 0 && stop < entry &&
          Number.isInteger(Number(details.lot_size)) && Number(details.lot_size) > 0 &&
          Number.isInteger(Number(details.lots)) && Number(details.lots) > 0 &&
          ['CE', 'PE'].includes(details.side) && costsValid;
        apply.disabled = !complete;
        apply.title = complete
          ? 'Apply only after server-side paper capital, charges and risk checks. No broker order will be sent.'
          : 'Complete entry, target, stop-loss, lot size and cost estimates are required.';
        apply.addEventListener('click', async () => {
          apply.disabled = true;
          try {
            const applied = await fetch('/api/trading/paper/recommendations/' +
              encodeURIComponent(item.recommendation_id) + '/apply', {
              method: 'POST', credentials: 'same-origin',
              headers: paperMutationHeaders(), body: JSON.stringify({})
            });
            const result = await applied.json();
            if (!applied.ok || !result.success) throw new Error(result.error || 'Paper risk validation rejected this recommendation.');
            aiProbabilityStatus.textContent = 'Paper position opened after server-side validation. No broker order was sent.';
            await Promise.all([loadAIProbabilityRecommendations(), loadTradeTracker(), refreshPaperLedger()]);
          } catch (error) {
            aiProbabilityStatus.textContent = error instanceof Error ? error.message : 'Apply failed; no live order was sent.';
            apply.disabled = false;
          }
        });
        actionCell.appendChild(apply);
        const close = document.createElement('button');
        close.type = 'button';
        close.textContent = '×';
        close.className = 'ai-recommendation-close';
        close.setAttribute('aria-label', 'Cancel recommendation');
        close.title = 'Cancel and keep this recommendation in Trade Tracker history';
        close.addEventListener('click', async () => {
          close.disabled = true;
          try {
            const changed = await fetch('/api/trading/paper/recommendations/' +
              encodeURIComponent(item.recommendation_id) + '/status', {
              method: 'POST', credentials: 'same-origin',
              headers: paperMutationHeaders(),
              body: JSON.stringify({ status: 'CANCELLED' })
            });
            const result = await changed.json();
            if (!changed.ok || !result.success) throw new Error(result.error || 'Recommendation could not be cancelled.');
            aiProbabilityStatus.textContent = 'Recommendation cancelled and retained in Trade Tracker history.';
            await Promise.all([loadAIProbabilityRecommendations(), loadTradeTracker()]);
          } catch (error) {
            aiProbabilityStatus.textContent = error instanceof Error ? error.message : 'Cancel failed.';
            close.disabled = false;
          }
        });
        actionCell.appendChild(close);
        row.appendChild(actionCell);
        aiProbabilityRows.appendChild(row);
      });
      aiProbabilityStatus.textContent = 'Showing ' + records.length + ' pending recommendation(s) with validated current probability. Apply remains subject to server-side risk checks.';
    } catch (error) {
      aiProbabilityRows.replaceChildren();
      const row = document.createElement('tr');
      const cell = document.createElement('td');
      cell.colSpan = 8;
      cell.className = 'ai-empty-cell';
      cell.textContent = 'AI recommendation data unavailable.';
      row.appendChild(cell);
      aiProbabilityRows.appendChild(row);
      aiProbabilityStatus.textContent = error instanceof Error ? error.message : 'AI recommendation data could not be loaded.';
    }
  }

  let paperMonitorInFlight = false;
  async function monitorPaperPositions() {
    if (paperMonitorInFlight) return;
    paperMonitorInFlight = true;
    try {
      const monitorRiskAmount = safeFiniteNumber(aiRiskAmount && aiRiskAmount.value);
      const monitorRiskRewardRatio = safeFiniteNumber(aiRiskRewardRatio && aiRiskRewardRatio.value);
      const response = await fetch('/api/trading/paper/monitor', {
        method: 'POST', credentials: 'same-origin',
        headers: paperMutationHeaders(),
        body: JSON.stringify({
          watchlist_risk_amount: monitorRiskAmount,
          watchlist_risk_reward_ratio: monitorRiskRewardRatio
        })
      });
      const payload = await response.json();
      if (!response.ok || !payload.success) {
        if (payload.error && paperTradeStatus) paperTradeStatus.textContent = payload.error;
        return;
      }
      const currentValues = Array.isArray(payload.current_values) ? payload.current_values : [];
      for (const quote of currentValues) {
        const tradeId = quote && String(quote.trade_id || '');
        const price = safeFiniteNumber(quote && quote.current_value);
        const observedAt = safeFiniteNumber(quote && quote.observed_at);
        if (tradeId && Number.isFinite(price) && price > 0 && Number.isFinite(observedAt) && observedAt > 0) {
          latestPaperQuoteByTradeId.set(tradeId, { price, observedAt });
        }
        const recommendationId = quote && String(quote.recommendation_id || '');
        if (recommendationId && Number.isFinite(price) && price > 0 &&
            Number.isFinite(observedAt) && observedAt > 0) {
          latestPaperQuoteByRecommendationId.set(recommendationId, { price, observedAt });
        }
      }
      if (payload.closed_count > 0 || Number(payload.watchlist_closed_count || 0) > 0) {
        const watchlistClosedCount = Number(payload.watchlist_closed_count || 0);
        if (paperTradeStatus) {
          paperTradeStatus.textContent = [
            payload.closed_count > 0
              ? payload.closed_count + ' paper position(s) auto-closed at verified Target / Stop-loss.'
              : '',
            watchlistClosedCount > 0
              ? watchlistClosedCount + ' WATCHLIST row(s) moved to WIN / LOSS history.'
              : '',
            'History updated. Paper mode only; no broker order was sent.'
          ].filter(Boolean).join(' ');
        }
        await Promise.all([refreshPaperLedger(), loadTradeTracker(), loadAIProbabilityRecommendations()]);
      } else {
        if (currentValues.length > 0) await loadTradeTracker();
        const watchlistSkipped = Array.isArray(payload.watchlist_skipped)
          ? payload.watchlist_skipped : [];
        if (watchlistSkipped.length > 0 && paperTradeStatus) {
          const firstReason = String(watchlistSkipped[0].reason || 'market_data_unavailable')
            .replaceAll('_', ' ');
          paperTradeStatus.textContent = 'Current quotes checked. ' +
            watchlistSkipped.length + ' WATCHLIST row(s) not auto-closed: ' + firstReason + '.';
        }
      }
    } catch (_error) {
      // A temporary quote failure must never close a paper position.
    } finally {
      paperMonitorInFlight = false;
    }
  }

  // Historical Wave Research: explicit user-triggered, read-only market history scan.
  const waveResearchButton = document.getElementById('runWaveResearch');
  const waveMarketSelect = document.getElementById('waveMarket');
  const waveHistoryDays = document.getElementById('waveHistoryDays');
  const waveResearchStatus = document.getElementById('waveResearchStatus');
  const waveResearchChart = document.getElementById('waveResearchChart');
  const waveMatchRows = document.getElementById('waveMatchRows');

  function setWaveMetric(id, value) {
    const element = document.getElementById(id);
    if (element) element.textContent = value;
  }

  function drawWaveResearchChart(candles, levels) {
    if (!waveResearchChart) return;
    while (waveResearchChart.firstChild) waveResearchChart.removeChild(waveResearchChart.firstChild);
    const svgNs = 'http://www.w3.org/2000/svg';
    const rows = Array.isArray(candles) ? candles.slice(-60) : [];
    if (!rows.length) {
      const empty = document.createElementNS(svgNs, 'text');
      empty.setAttribute('x', '500');
      empty.setAttribute('y', '160');
      empty.setAttribute('text-anchor', 'middle');
      empty.setAttribute('class', 'wave-chart-placeholder');
      empty.textContent = 'No five-minute candles available';
      waveResearchChart.appendChild(empty);
      return;
    }
    const values = rows.flatMap((row) => [Number(row.high), Number(row.low)]);
    Object.values(levels || {}).forEach((value) => {
      if (Number.isFinite(Number(value))) values.push(Number(value));
    });
    const minValue = Math.min(...values);
    const maxValue = Math.max(...values);
    const padding = Math.max((maxValue - minValue) * 0.08, maxValue * 0.0002);
    const chartMin = minValue - padding;
    const chartMax = maxValue + padding;
    const yFor = (value) => 24 + ((chartMax - value) / (chartMax - chartMin || 1)) * 260;
    const xFor = (index) => rows.length === 1 ? 500 : 28 + index * (944 / (rows.length - 1));

    for (let line = 0; line < 5; line += 1) {
      const y = 24 + line * 65;
      const grid = document.createElementNS(svgNs, 'line');
      grid.setAttribute('x1', '20');
      grid.setAttribute('x2', '980');
      grid.setAttribute('y1', String(y));
      grid.setAttribute('y2', String(y));
      grid.setAttribute('class', 'wave-chart-grid');
      waveResearchChart.appendChild(grid);
    }

    const levelDefinitions = [
      ['yesterday_high', 'YH', 'wave-level-yh'],
      ['yesterday_low', 'YL', 'wave-level-yl'],
      ['today_high', 'TH', 'wave-level-th'],
      ['today_low', 'TL', 'wave-level-tl']
    ];
    levelDefinitions.forEach(([key, label, className]) => {
      const value = Number(levels && levels[key]);
      if (!Number.isFinite(value)) return;
      const y = yFor(value);
      const line = document.createElementNS(svgNs, 'line');
      line.setAttribute('x1', '20');
      line.setAttribute('x2', '980');
      line.setAttribute('y1', String(y));
      line.setAttribute('y2', String(y));
      line.setAttribute('class', className);
      waveResearchChart.appendChild(line);
      const text = document.createElementNS(svgNs, 'text');
      text.setAttribute('x', '24');
      text.setAttribute('y', String(Math.max(12, y - 4)));
      text.setAttribute('class', 'wave-chart-level-label');
      text.textContent = label + ' ' + value.toFixed(2);
      waveResearchChart.appendChild(text);
    });

    const closePoints = [];
    rows.forEach((candle, index) => {
      const x = xFor(index);
      const open = Number(candle.open);
      const high = Number(candle.high);
      const low = Number(candle.low);
      const close = Number(candle.close);
      if (![open, high, low, close].every(Number.isFinite)) return;
      const up = close >= open;
      const wick = document.createElementNS(svgNs, 'line');
      wick.setAttribute('x1', String(x));
      wick.setAttribute('x2', String(x));
      wick.setAttribute('y1', String(yFor(high)));
      wick.setAttribute('y2', String(yFor(low)));
      wick.setAttribute('class', up ? 'wave-candle-wick-up' : 'wave-candle-wick-down');
      waveResearchChart.appendChild(wick);
      const body = document.createElementNS(svgNs, 'rect');
      body.setAttribute('x', String(x - 4));
      body.setAttribute('y', String(Math.min(yFor(open), yFor(close))));
      body.setAttribute('width', '8');
      body.setAttribute('height', String(Math.max(2, Math.abs(yFor(open) - yFor(close)))));
      body.setAttribute('class', up ? 'wave-candle-up' : 'wave-candle-down');
      waveResearchChart.appendChild(body);
      closePoints.push(x + ',' + yFor(close));
    });
    if (closePoints.length > 1) {
      const path = document.createElementNS(svgNs, 'polyline');
      path.setAttribute('points', closePoints.join(' '));
      path.setAttribute('class', 'wave-close-path');
      waveResearchChart.appendChild(path);
    }
  }

  function renderWaveMatches(matches) {
    if (!waveMatchRows) return;
    waveMatchRows.replaceChildren();
    const items = Array.isArray(matches) ? matches : [];
    if (!items.length) {
      const row = document.createElement('tr');
      const cell = document.createElement('td');
      cell.colSpan = 3;
      cell.textContent = 'No sufficiently similar completed historical sessions found.';
      row.appendChild(cell);
      waveMatchRows.appendChild(row);
      return;
    }
    items.forEach((match) => {
      const row = document.createElement('tr');
      [String(match.session_date || '—'),
        Number.isFinite(Number(match.similarity)) ? (Number(match.similarity) * 100).toFixed(1) + '%' : '—',
        String(match.outcome || '—').toUpperCase()].forEach((value) => {
        const cell = document.createElement('td');
        cell.textContent = value;
        row.appendChild(cell);
      });
      waveMatchRows.appendChild(row);
    });
  }

  function renderWaveResearch(payload) {
    const research = payload && payload.research ? payload.research : {};
    const frequency = research.historical_frequency || {};
    setWaveMetric('waveMatchCount', String(research.match_count || 0));
    setWaveMetric('waveUpFrequency', Number.isFinite(Number(frequency.up)) ? (Number(frequency.up) * 100).toFixed(1) + '%' : '—');
    setWaveMetric('waveDownFrequency', Number.isFinite(Number(frequency.down)) ? (Number(frequency.down) * 100).toFixed(1) + '%' : '—');
    setWaveMetric('waveSidewaysFrequency', Number.isFinite(Number(frequency.sideways)) ? (Number(frequency.sideways) * 100).toFixed(1) + '%' : '—');
    setWaveMetric('waveSampleCount', String(research.sample_count || 0));
    drawWaveResearchChart(payload.chart_candles || [], research.levels || {});
    renderWaveMatches(research.matches || []);
    if (waveResearchStatus) {
      waveResearchStatus.textContent = research.status === 'ready'
        ? 'Research complete. Frequencies use ' + String(research.sample_count || 0) + ' resolved best-per-session matches. These are historical observations, not predictions.'
        : (research.message || 'Insufficient historical matches. JARVIS will not invent a probability.');
    }
  }

  async function runHistoricalWaveResearch() {
    if (!waveResearchButton || !waveMarketSelect || !waveHistoryDays) return;
    waveResearchButton.disabled = true;
    if (waveResearchStatus) waveResearchStatus.textContent = 'Fetching historical five-minute candles securely…';
    const endTime = Date.now();
    const startTime = endTime - Number(waveHistoryDays.value || 30) * 24 * 60 * 60 * 1000;
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 90000);
    try {
      const market = waveMarketSelect.value;
      const url = '/api/trading/indstocks/wave-research/' + encodeURIComponent(market) +
        '?start_time=' + startTime + '&end_time=' + endTime;
      const response = await fetch(url, {
        method: 'GET',
        credentials: 'same-origin',
        headers: { 'Accept': 'application/json' },
        signal: controller.signal
      });
      let payload;
      try {
        payload = await response.json();
      } catch (_parseError) {
        throw new Error('Historical market data service returned an unreadable response.');
      }
      if (!response.ok || !payload || !payload.success) {
        throw new Error(payload && payload.error ? payload.error : 'Historical wave research is unavailable.');
      }
      renderWaveResearch(payload);
    } catch (error) {
      if (waveResearchStatus) {
        waveResearchStatus.textContent = error && error.name === 'AbortError'
          ? 'The history request timed out. Try a shorter history window.'
          : (error && error.message ? error.message : 'Historical wave research could not be completed.');
      }
    } finally {
      window.clearTimeout(timeoutId);
      waveResearchButton.disabled = false;
    }
  }

  if (waveResearchButton) {
    waveResearchButton.addEventListener('click', runHistoricalWaveResearch);
  }

  loadTradeTracker();
  // Refresh only Trade Tracker data every three seconds; never reload the page.
  // Quote checks remain on their safer broker polling interval to avoid rate limits.
  // Pause while this browser tab is hidden and avoid overlapping requests.
  const scheduleTradeTrackerRefresh = () => {
    window.setTimeout(async () => {
      if (!document.hidden) await loadTradeTracker();
      scheduleTradeTrackerRefresh();
    }, 3000);
  };
  scheduleTradeTrackerRefresh();

  // Refresh only the top-five shortlist LTP every 15 seconds; never rescan all expiries.
  window.setInterval(refreshLiquidityWatchlistLtp, 15000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshLiquidityWatchlistLtp();
  });
  loadAIProbabilityRecommendations();

  // Load owner settings before requesting a paper-ledger snapshot. A first-time
  // user has no ledger until all four risk settings have been saved.
  loadPaperSettings().then((hasSettings) => {
    if (hasSettings) {
      refreshPaperLedger();
    } else if (hasSettings === false && paperTradeStatus) {
      paperTradeStatus.textContent =
        'Set your capital and risk limits above, then save to activate the paper ledger. No paper positions can be opened until settings are saved.';
    } else if (paperTradeStatus) {
      paperTradeStatus.textContent =
        'Saved capital and risk settings could not be verified. Retry loading settings before opening a paper position.';
    }
    // Quote display for pending WATCHLIST recommendations does not require a
    // configured paper ledger. The endpoint remains read-only for these rows.
    monitorPaperPositions();
    window.setInterval(monitorPaperPositions, 30000);
  });
})();
