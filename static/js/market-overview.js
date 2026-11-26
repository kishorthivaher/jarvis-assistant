(function(){
'use strict';
const symbols=['NIFTY','BANKNIFTY','SENSEX'];
const badge=document.getElementById('marketStatusBadge');
const statusText=document.getElementById('marketStatusText');
const updated=document.getElementById('marketUpdatedAt');
let busy=false;
function status(state,label){
  if(!badge||!statusText)return;
  badge.className='market-status-badge market-status-'+state;
  statusText.textContent=label;
}
function formatTime(timestamp){
  const value=Number(timestamp);
  if(!Number.isFinite(value)||value<=0)return 'time unavailable';
  return new Date(value*1000).toLocaleString('en-IN',{
    timeZone:'Asia/Kolkata',day:'2-digit',month:'short',
    hour:'2-digit',minute:'2-digit',hour12:true
  })+' IST';
}
function clearPrices(message){
  for(const symbol of symbols){
    const price=document.getElementById('marketPrice'+symbol);
    const change=document.getElementById('marketChange'+symbol);
    if(price)price.textContent='—';
    if(change){
      change.className='market-index-change market-change-stale';
      change.textContent=message||'Price unavailable';
    }
  }
}
async function refresh(){
  if(busy||document.hidden||!badge)return;
  busy=true;
  try{
    const response=await fetch('/api/trading/indstocks/market-snapshot',{
      method:'GET',credentials:'same-origin',cache:'no-store',
      headers:{Accept:'application/json'}
    });
    const payload=await response.json();
    if(!response.ok||!payload.success||!Array.isArray(payload.indices))
      throw new Error(payload.error||'Market data unavailable');
    const received=new Set();
    for(const item of payload.indices){
      if(!item||!symbols.includes(item.underlying))continue;
      const price=Number(item.live_price);
      if(!Number.isFinite(price)||price<=0)continue;
      received.add(item.underlying);
      const p=document.getElementById('marketPrice'+item.underlying);
      const c=document.getElementById('marketChange'+item.underlying);
      if(p)p.textContent=price.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
      if(c){
        c.className='market-index-change'+(item.price_source==='last_known'?' market-change-stale':'');
        c.textContent=item.price_source==='last_known'
          ? 'Last available · '+formatTime(item.price_timestamp)
          : 'Live price · '+formatTime(item.price_timestamp);
      }
    }
    if(payload.market_status==='CLOSED'){
      status('closed','MARKET CLOSED');
      for(const symbol of symbols){
        if(!received.has(symbol)){
          const p=document.getElementById('marketPrice'+symbol);
          const c=document.getElementById('marketChange'+symbol);
          if(p)p.textContent='—';
          if(c){c.className='market-index-change market-change-stale';c.textContent='No saved closing price yet';}
        }
      }
    }else if(payload.market_status==='LIVE'&&received.size===symbols.length){
      status('live','MARKET LIVE');
    }else{
      status('unavailable','DATA UNAVAILABLE');
      clearPrices('Live feed unavailable');
    }
    if(updated&&Number.isFinite(Number(payload.checked_at))){
      updated.textContent='Checked: '+formatTime(payload.checked_at);
    }
  }catch(_error){
    status('unavailable','DATA UNAVAILABLE');
    clearPrices('Live feed unavailable · retrying');
    if(updated)updated.textContent='Last checked: refresh failed · retrying';
  }finally{
    busy=false;
  }
}
refresh();
window.setInterval(refresh,3000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
})();