// Shared helpers for the Stock Analysis Dashboard pages.
const TFS = [[1, '1D'], [7, '7D'], [30, '30D'], [90, '90D'], [365, '1Y']];
const TF_WORDS = {1: '1 day', 7: '7 days', 30: '30 days', 90: '90 days', 365: '1 year'};

function getDays() {
  const q = +new URLSearchParams(location.search).get('days');
  let d = q || +localStorageGet('days') || 7;
  return TFS.some(t => t[0] === d) ? d : 7;
}
function localStorageGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
function localStorageSet(k, v) { try { localStorage.setItem(k, v); } catch (e) {} }

function applyTheme() {
  const t = localStorageGet('theme') || 'dark';
  document.documentElement.setAttribute('data-theme', t);
}
function toggleTheme() {
  const t = (localStorageGet('theme') || 'dark') === 'dark' ? 'light' : 'dark';
  localStorageSet('theme', t); applyTheme();
  window.dispatchEvent(new Event('themechange'));
}
applyTheme();
// Every page follows the last theme chosen (2026-12-01). Going Back restores a page from the browser's memory as it was,
// and other open tabs keep their own copy, so check again whenever a page is shown or another tab changes the theme.
function syncTheme() {
  if (document.documentElement.getAttribute('data-theme') === (localStorageGet('theme') || 'dark')) return;
  applyTheme();
  window.dispatchEvent(new Event('themechange'));          // the stock page redraws its charts in the new colours
}
window.addEventListener('pageshow', syncTheme);
window.addEventListener('storage', e => { if (e.key === 'theme') syncTheme(); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) syncTheme(); });

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = r.status + ' ' + r.statusText;
    try { const j = await r.json(); if (j.detail) msg = j.detail; } catch (e) {}
    throw new Error(msg);
  }
  return r.json();
}

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const money = x => x == null ? '—' : '$' + (Math.abs(x) < 1 ? x.toFixed(4) : x.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2}));
const pctTxt = (x, d = 1) => x == null ? '—' : (x > 0 ? '+' : '') + (x * 100).toFixed(d) + '%';
function chg(x, d = 1) {
  if (x == null) return '<span class="faint">—</span>';
  const c = x > 0 ? 'up' : x < 0 ? 'down' : '';
  return `<span class="chg ${c}">${pctTxt(x, d)}</span>`;
}
// The range an expected move gives around a price. Over a long window it can be 100% or more, and a price can't fall below zero.
const emRange = (p, em) => em < 1 ? `${money(p * (1 - em))} – ${money(p * (1 + em))}` : `up to ${money(p * (1 + em))}`;
const emEdge = (p, em, side) => side > 0 ? `top of range ${money(p * (1 + em))}` : em < 1 ? `bottom of range ${money(p * (1 - em))}` : 'no lower limit';
// With a symbol, lqApply() keeps the range around the latest price; the close (m.price) is only the start.
function emCell(m, sym) {
  if (!m) return '<span class="faint">—</span>';
  return `<span class="em">±${(m.em * 100).toFixed(1)}%</span><div class="rng"${sym ? ` data-er="${esc(sym)}" data-move="${m.em}"` : ''}>${emRange(m.price, m.em)}</div>`;
}
function compact(x) {
  if (x == null) return '—';
  if (x >= 1e9) return '$' + (x / 1e9).toFixed(1) + 'B';
  if (x >= 1e6) return '$' + (x / 1e6).toFixed(0) + 'M';
  return '$' + Math.round(x).toLocaleString();
}
function scoreBadge(s, why) {
  if (s == null) return '<span class="faint">—</span>';
  const c = s > 0 ? 'p' : s < 0 ? 'n' : 'z';
  return `<span class="score ${c}" title="${esc((why || []).join(' · '))}">${s > 0 ? '+' : ''}${s}</span>`;
}
const etFmt = new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'});
const etDay = new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', weekday: 'short', month: 'short', day: 'numeric'});
const when = iso => iso ? etFmt.format(new Date(iso)) : '';
const dayLabel = isoDate => etDay.format(new Date(isoDate + 'T12:00:00-05:00'));
// Market indexes that news sources tag stories with (2026-12-01): [name, the fund that tracks it, how to describe the
// fund]. An index can't be bought and the dashboard's prices cover stocks and funds, so a link opens the fund; an index
// without one is a plain label. The server redirects /stock/^GSPC the same way (INDEX_ETF in dashboard/server.py).
const INDEX_INFO = {'^GSPC': ['S&P 500', 'SPY'], '^SPX': ['S&P 500', 'SPY'],
  '^IXIC': ['Nasdaq Composite', 'QQQ', "the most-traded Nasdaq fund. It tracks the Nasdaq-100, the Composite's 100 largest non-financial companies"],
  '^NDX': ['Nasdaq-100', 'QQQ'], '^DJI': ['Dow Jones Industrial Average', 'DIA'], '^RUT': ['Russell 2000', 'IWM'],
  '^VIX': ['VIX volatility index'], '^TNX': ['10-year Treasury yield'], '^GSPTSE': ['S&P/TSX Composite']};
// Coins (2026-12-03): keyed BTCUSD, ETHUSD and SOLUSD, the way news feeds tag them ("BTC" alone is a US-listed fund),
// shown as BTC, ETH and SOL, each with its own page.
const COINS = {BTCUSD: ['BTC', 'Bitcoin'], ETHUSD: ['ETH', 'Ether'], SOLUSD: ['SOL', 'Solana']};
const symLabel = s => COINS[s] ? COINS[s][0] : INDEX_INFO[s] ? INDEX_INFO[s][0] : s;
const stockHref = sym => {
  if (COINS[sym]) return `/crypto/${COINS[sym][0]}?days=${getDays()}`;
  const to = (INDEX_INFO[sym] && INDEX_INFO[sym][1]) || sym;
  return `/stock/${encodeURIComponent(to)}?days=${getDays()}` + (to !== sym ? '&from=' + encodeURIComponent(sym) : '');
};
const symLink = sym => `<a href="${stockHref(sym)}">${esc(symLabel(sym))}</a>`;
function symChip(s) {                                      // a ticker chip in a headline
  const ix = INDEX_INFO[s];
  if (ix && !ix[1]) return `<span class="schip">${esc(ix[0])}</span>`;
  const tip = ix ? ` data-tip-h="${esc(ix[0])}" data-tip="${esc(`An index can't be bought; this opens ${ix[1]}, ${ix[2] || 'the fund that tracks it'}.`)}"` : '';
  return `<a class="schip" href="${stockHref(s)}"${tip || ` data-about="${esc(s)}"`}>${esc(symLabel(s))}</a>`;
}

function toast(msg, ms = 2600) {
  let t = document.querySelector('.toast');
  if (!t) { t = document.createElement('div'); t.className = 'toast'; document.body.appendChild(t); }
  t.textContent = msg; t.classList.add('show');
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('show'), ms);
}

// Symbol search box with suggestions. onPick(sym) is called on Enter or click.
function searchBox(input, box, onPick) {
  let items = [], act = -1, timer;
  const draw = () => {
    box.innerHTML = items.map((it, i) => `<div data-i="${i}" class="${i === act ? 'act' : ''}"><b>${esc(it.label || it.sym)}</b><span>${esc(it.name)}</span></div>`).join('');
    box.classList.toggle('show', items.length > 0);
  };
  input.addEventListener('input', () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (!q) { items = []; draw(); return; }
    timer = setTimeout(async () => {
      try { items = await api('/api/search?q=' + encodeURIComponent(q)); act = items.length ? 0 : -1; draw(); } catch (e) {}
    }, 160);
  });
  input.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { act = Math.min(items.length - 1, act + 1); draw(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { act = Math.max(0, act - 1); draw(); e.preventDefault(); }
    else if (e.key === 'Enter') {
      const sym = act >= 0 && items[act] ? items[act].sym : input.value.trim().toUpperCase();
      if (sym) { items = []; draw(); input.value = ''; onPick(sym); }
    } else if (e.key === 'Escape') { items = []; draw(); }
  });
  box.addEventListener('mousedown', e => {
    const d = e.target.closest('[data-i]');
    if (d) { const sym = items[+d.dataset.i].sym; items = []; draw(); input.value = ''; onPick(sym); }
  });
  input.addEventListener('blur', () => setTimeout(() => { items = []; draw(); }, 150));
}

// Timeframe buttons; onChange(days) is called when one is clicked.
function timeframe(el, onChange) {
  const cur = getDays();
  el.innerHTML = TFS.map(([d, l]) => `<button data-d="${d}" class="${d === cur ? 'on' : ''}" title="${TF_WORDS[d]}">${l}</button>`).join('');
  el.addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    const d = +b.dataset.d;
    localStorageSet('days', d);
    const u = new URL(location.href); u.searchParams.set('days', d); history.replaceState(null, '', u);
    el.querySelectorAll('button').forEach(x => x.classList.toggle('on', +x.dataset.d === d));
    onChange(d);
  });
}

// Sortable tables: click a header to sort by that column (cells may carry data-v).
function sortable(table) {
  table.querySelectorAll('th').forEach((th, i) => th.addEventListener('click', () => {
    const tb = table.tBodies[0]; const rows = [...tb.rows]; const asc = th.dataset.asc !== '1';
    const v = r => { const c = r.cells[i]; if (!c) return ''; const d = c.dataset.v; return d !== undefined && d !== '' ? parseFloat(d) : c.innerText.trim(); };
    rows.sort((a, b) => { const x = v(a), y = v(b); const r = (typeof x === 'number' && typeof y === 'number') ? x - y : String(x).localeCompare(String(y)); return asc ? r : -r; });
    table.querySelectorAll('th').forEach(t => t.dataset.asc = ''); th.dataset.asc = asc ? '1' : '0';
    rows.forEach(r => tb.appendChild(r));
  }));
}

// Dollar amounts as $950, $25K, $4.3M, $1.25B.
function kmb(x) {
  if (x == null || isNaN(x)) return '—';
  const a = Math.abs(x);
  // thresholds sit just under each unit, so $999,910 reads $1.0M rather than $1000K
  return '$' + (a >= 999.5e6 ? (x / 1e9).toFixed(2) + 'B' : a >= 999.5e3 ? (x / 1e6).toFixed(1) + 'M' : a >= 999.5 ? (x / 1e3).toFixed(0) + 'K' : Math.round(x));
}

// ---------------------------------------------------------------- buy/sell signals (the two rules that passed testing)
const p1 = x => x == null ? '—' : (x >= 0 ? '+' : '−') + Math.abs(x * 100).toFixed(1) + '%';
const p2 = x => x == null ? '—' : (x >= 0 ? '+' : '−') + Math.abs(x * 100).toFixed(2) + '%';
const usd0 = x => x == null ? '—' : '$' + Math.round(x).toLocaleString('en-US');

function sigState(cls, text) { return `<div class="sig-state ${cls}">${text}</div>`; }

// Weak-close bounce on QQQ / SPY: live state, what to do at 3:55 pm, and the tested record.
function bouncePanel(d) {
  if (!d || d.error) return `<div class="sigbox"><div class="err">Couldn't load the bounce rule: ${esc((d && d.error) || '')}</div></div>`;
  const r = d.replay, L = d.live, o = r.open, s = d.sym;
  let state, now;
  if (o) {
    const exitPx = r.last_high;
    state = d.action === 'sell' ? sigState('down', `SELL at 3:55 pm if ${s} stays above ${money(exitPx)}`)
      : sigState('acc', `HOLDING since ${dayLabel(o.buy)}`);
    now = `The rule bought ${s} at ${money(o.buy_px)} on ${dayLabel(o.buy)}`
      + (L ? `; now ${money(L.price)} (${p1(L.price / o.buy_px - 1)}).` : `; last close ${money(o.now)} (${p1(o.ret)}).`)
      + ` It sells at the first close above the previous day's high: <b>${money(exitPx)}</b> today.`;
  } else if (L) {
    const buyBelow = L.low + 0.2 * (L.high - L.low);
    state = d.action === 'buy' ? sigState('up', `BUY at 3:55 pm if ${s} stays in the bottom 20% of today's range`)
      : sigState('wait', 'No buy signal right now');
    now = `${s} ${money(L.price)} is at <b>${(L.pos * 100).toFixed(0)}%</b> of today's range (${money(L.low)} – ${money(L.high)}).
      A buy needs the bottom 20%: below about <b>${money(buyBelow)}</b> at 3:55 pm (the range can still widen).`;
  } else {
    state = sigState('wait', d.market_open ? 'Waiting for live prices' : 'Market closed: no position');
    now = `At the last close (${dayLabel(r.last_date)}) ${s} finished at ${(r.ibs_last * 100).toFixed(0)}% of its day's range
      (${r.ibs_last < 0.2 ? 'a buy signal' : 'no signal'}). Next check: 3:55 pm on the next trading day.`;
  }
  const Lv = d.lever && !d.lever.error ? d.lever : null;
  const lvRet = t => { const x = Lv && (Lv.last || []).find(y => y.buy === t.buy); return x ? chg(x.ret) : '<span class="faint">—</span>'; };
  const last = (r.last || []).slice(0, 4).map(t => `<tr><td class="num">${dayLabel(t.buy)} → ${dayLabel(t.sell)}</td>
    <td class="r num">${money(t.buy_px)} → ${money(t.sell_px)}</td><td class="r">${chg(t.ret)}</td>${Lv ? `<td class="r">${lvRet(t)}</td>` : ''}</tr>`).join('');
  const lvLine = Lv ? `<div class="sig-now" style="margin-top:10px"><b>You trade it in ${Lv.sym}</b> (twice QQQ's daily move): buy and sell ${Lv.sym}
      on the same QQQ signals.${Lv.open ? ` The rule's ${Lv.sym} position: bought ${dayLabel(Lv.open.buy)} at ${money(Lv.open.buy_px)}${Lv.live ? `, now ${money(Lv.live.price)} (${p1(Lv.live.price / Lv.open.buy_px - 1)})` : ''}.` : (Lv.live ? ` ${Lv.sym} now ${money(Lv.live.price)}.` : '')}
      <span class="faint">Since ${Lv.from.slice(0, 4)} in ${Lv.sym}: ${Lv.trades} trades, ${(Lv.win * 100).toFixed(0)}% winners, ${p2(Lv.avg)} a trade, worst ${p1(Lv.worst)};
      <b>${p1(Lv.cagr)}/yr</b> with a <b>${(Lv.mdd * 100).toFixed(0)}% worst drop</b> (holding ${Lv.sym}: ${p1(Lv.hold_cagr)}/yr, ${(Lv.hold_mdd * 100).toFixed(0)}%).
      Twice the swings: a −10% day in QQQ is about −20% in ${Lv.sym}.</span></div>` : '';
  return `<div class="sigbox"><div class="sig-h"><b>${s} bounce rule</b><span class="chip">passed testing</span></div>${state}
    <div class="sig-now">${now}</div>
    <div class="sig-rec">Since ${r.from.slice(0, 4)}: ${r.trades} trades (${r.per_year.toFixed(0)} a year), ${(r.win * 100).toFixed(0)}% winners,
      ${p2(r.avg)} a trade, worst ${p1(r.worst)}. <b>${p1(r.cagr)}/yr</b> with a ${(r.mdd * 100).toFixed(0)}% worst drop,
      vs ${p1(r.hold_cagr)}/yr and ${(r.hold_mdd * 100).toFixed(0)}% for holding ${s}. It's in the market about 4 days in 10.</div>
    ${lvLine}
    ${last ? `<table class="t sig-t"><thead><tr><th>Last trades</th><th class="r">${esc(s)} prices</th><th class="r">${esc(s)}</th>${Lv ? `<th class="r">${esc(Lv.sym)}</th>` : ''}</tr></thead><tbody>${last}</tbody></table>` : ''}</div>`;
}

// Bitcoin 50-day rule, traded in a spot Bitcoin ETF.
function btcPanel(d, etf) {
  if (!d || d.error) return `<div class="sigbox"><div class="err">Couldn't load the Bitcoin rule: ${esc((d && d.error) || '')}</div></div>`;
  const state = d.in ? sigState('up', `IN: hold ${etf || 'a spot Bitcoin ETF'}`) : sigState('down', `OUT: stay out of ${etf || 'Bitcoin ETFs'}`);
  const sw = (d.switches || []).slice(0, 4).map(x => `${x.to} ${dayLabel(x.date)} at ${usd0(x.price)}`).join(' · ');
  return `<div class="sigbox"><div class="sig-h"><b>Bitcoin 50-day rule</b><span class="chip">passed testing</span></div>${state}
    <div class="sig-now">Bitcoin ${usd0(d.price)} vs its 50-day level <b>${usd0(d.level)}</b> (the average of the last 49 daily closes):
      ${p1(d.gap)}. ${d.in ? `It turns OUT below ${usd0(d.level)}.` : `It turns IN above ${usd0(d.level)}.`}
      Check at 3:55 pm ET and trade a spot Bitcoin ETF such as IBIT before the close; the level moves a little each day.</div>
    <div class="sig-rec">${esc(d.record)}</div>
    ${sw ? `<div class="note" style="margin-top:6px">Switches (daily closes, UTC): ${sw}</div>` : ''}</div>`;
}

// Any other stock: no tested rule; how the QQQ rule would have done on it.
function noRulePanel(d) {
  const r = d.replay;
  const tested = `For single stocks nothing has passed: 0 of 12 price and volume indicators (momentum, pullbacks, 52-week highs,
    volatility, volume), 0 of 32 insider-buying versions, 0 of 6 earnings rules, 0 of 4 BlackRock tests, and the lean score.`;
  if (!r) return `<div class="sigbox">${sigState('wait', `No tested buy/sell rule for ${esc(d.sym)}`)}<div class="sig-now">${esc(d.note || '')} ${tested}</div></div>`;
  const better = r.cagr > r.hold_cagr;
  return `<div class="sigbox">${sigState('wait', `No tested buy/sell rule for ${esc(d.sym)}`)}
    <div class="sig-now">Only one rule has passed testing: the weak-close bounce, on QQQ, SPY, DIA, EFA, EWZ, XLK and XLP (see their pages). ${tested} Trend-following and sector or country rotation across US and Canadian funds didn't pass either (0 of 4, tested 27 Nov 2026).</div>
    <div class="sig-rec"><b>The QQQ rule on ${esc(d.sym)} since ${r.from.slice(0, 4)}</b> (buy at the close in the bottom 20% of the day's range,
      sell at the first close above the previous day's high, 0.05% cost a side): ${r.trades} trades, ${(r.win * 100).toFixed(0)}% winners,
      ${p2(r.avg)} a trade, worst ${p1(r.worst)}. <b>${p1(r.cagr)}/yr</b> (worst drop ${(r.mdd * 100).toFixed(0)}%) vs
      <b>${p1(r.hold_cagr)}/yr</b> for holding (${(r.hold_mdd * 100).toFixed(0)}%): ${better ? 'better than holding' : 'worse than holding'}.</div>
    <div class="note" style="margin-top:6px">One stock's backtest isn't a test: picking the stocks where it happened to work is hindsight.
      Across S&amp;P 500 stocks using the members of the time, the rule did worse than trading QQQ alone (18.8%/yr with a 37% drop vs 17.8%/yr and 22%).</div></div>`;
}

// ---------------------------------------------------------------- "what does this company do?" hover card (2026-11-27)
// Anything with data-about="SYM" shows the company's one-line summary on hover (from Yahoo's business description).
const ABOUT = {};
function rememberAbout(rows) {
  for (const m of rows || []) if (m && m.sym && m.about) ABOUT[m.sym] = {name: m.name, about: m.about, ind: m.ind};
}
// Coins and market indexes have no company summary: they get these (2026-12-06). Any other ticker without a summary on
// the page asks the server for one the first time it is hovered, so every chip in a story can show one.
const COIN_ABOUT = {
  BTCUSD: 'The first and largest cryptocurrency: a digital currency whose supply is capped at 21 million coins. It trades around the clock.',
  ETHUSD: 'The coin of the Ethereum network, which runs programs (smart contracts) and carries most stablecoin and decentralized-finance activity.',
  SOLUSD: 'The coin of Solana, a fast, low-fee blockchain used for payments, trading apps and tokens.'};
const INDEX_ABOUT = {
  '^GSPC': 'About 500 of the largest US companies, weighted by size: the usual measure of the US stock market.',
  '^SPX': 'About 500 of the largest US companies, weighted by size: the usual measure of the US stock market.',
  '^IXIC': 'Every stock listed on the Nasdaq exchange, about 3,000 companies, heavy in technology.',
  '^NDX': 'The 100 largest non-financial companies listed on the Nasdaq.',
  '^DJI': '30 large US companies, weighted by share price.',
  '^RUT': 'About 2,000 smaller US companies.',
  '^VIX': 'How much the S&P 500 is expected to swing over the next 30 days, from option prices. It rises when markets are nervous.',
  '^TNX': 'The interest rate, in percent, on the US government\'s 10-year debt.',
  '^GSPTSE': 'The main index of the Toronto Stock Exchange.'};
const ABOUT_ASKED = {};
function aboutOf(sym, label) {
  if (COINS[sym]) return {name: COINS[sym][1], about: COIN_ABOUT[sym], ind: 'Cryptocurrency'};
  const ix = INDEX_INFO[label] || INDEX_INFO[sym], ia = INDEX_ABOUT[label] || INDEX_ABOUT[sym];
  if (ix && ia) return {name: ix[0], about: ia + (ix[1] ? ` An index can't be bought; this opens ${ix[1]}, the fund that tracks it.` : ''), ind: 'Market index'};
  return ABOUT[sym];
}
(function hoverCard() {
  const hc = document.createElement('div');
  hc.className = 'hovercard';
  let cur = null;
  const hide = () => { hc.classList.remove('show'); cur = null; };
  // "Click TSLA to open its page", when the name is a link to another page than this one
  const clickHint = (el, label) => {
    const a = el.matches('a[href]') ? el : el.querySelector('a[href]');
    return a && a.pathname !== location.pathname ? `<div class="hc-g">Click ${esc(symLabel(label))} to open its page</div>` : '';
  };
  function show(el) {
    let html;
    if (el.dataset.tip) {                                  // plain explanations, e.g. what a measure means (2026-12-01)
      html = (el.dataset.tipH ? `<div class="hc-h"><b>${esc(el.dataset.tipH)}</b></div>` : '') + `<div class="hc-t">${esc(el.dataset.tip)}</div>`;
    } else {
      const sym = el.dataset.about, label = el.dataset.label || sym, a = aboutOf(sym, label), go = clickHint(el, label);
      if (!a || !a.about) {
        const ask = /^[A-Z][A-Z0-9.-]{0,9}$/.test(sym || '') && !ABOUT_ASKED[sym];
        if (!ask && !go) return false;
        if (ask) ABOUT_ASKED[sym] = 1;                     // ask once; show it if the pointer is still there
        if (ask) api('/api/profile/' + encodeURIComponent(sym)).then(p => {
          if (p && p.about) ABOUT[sym] = {name: p.name, about: p.about, ind: p.industry || p.category || ''};
          if (cur === el) { if (!show(el)) hide(); }
        }).catch(() => { if (cur === el) hide(); });
        html = `<div class="hc-h"><b>${esc(symLabel(label))}</b></div>${ask ? '<div class="hc-t faint">Loading what the company does…</div>' : ''}${go}`;
      } else {
        const head = symLabel(label);
        html = `<div class="hc-h"><b>${esc(head)}</b><span>${esc(a.name && a.name !== head ? a.name : '')}</span></div>`
          + (a.ind ? `<div class="hc-i">${esc(a.ind)}</div>` : '') + `<div class="hc-t">${esc(a.about)}</div>` + go;
      }
    }
    if (!hc.isConnected) document.body.appendChild(hc);
    cur = el;
    hc.innerHTML = html;
    hc.classList.add('show');
    const r = el.getBoundingClientRect(), w = hc.offsetWidth, h = hc.offsetHeight;
    const y = r.bottom + 8 + h > window.innerHeight - 10 ? Math.max(10, r.top - h - 8) : r.bottom + 8;
    hc.style.left = Math.min(window.innerWidth - w - 10, Math.max(10, r.left)) + 'px';
    hc.style.top = y + 'px';
    return true;
  }
  document.addEventListener('mouseover', e => {
    const el = e.target.closest ? e.target.closest('[data-about],[data-tip]') : null;
    if (!el || el === cur) return;
    show(el);
  });
  document.addEventListener('mouseout', e => { if (cur && !(e.relatedTarget && cur.contains(e.relatedTarget))) hide(); });
  window.addEventListener('scroll', hide, true);
})();

// ---------------------------------------------------------------- live prices (2026-12-01)
// Live prices from /api/quotes: Yahoo's stream for every symbol on screen, and IEX trades (Alpaca's free real-time feed),
// streamed for up to 30 symbols and fetched as snapshots for the rest; the newest trade wins. Elements with data-lp="SYM" show the price, data-lc="SYM" the change
// since the previous official close, data-lw="SYM" data-ref="x" the change since the window's starting close.
// Polls every 2 s while stocks trade (incl. pre-market, after hours and overnight) and the tab is visible; every 20 s when the
// market is closed, every 30 s in a background tab, and not at all after 2 hours hidden.
const LQ = {main: new Set(), more: new Set(), focus: '', data: {}, session: null, stream: null, yahoo: null, busy: false, last: 0,
  listeners: [], hiddenAt: null, fast: false};          // fast: every 2 s whatever the stock market does (coin pages, crypto view)
function lqSet(main, more, focus) {
  LQ.main = new Set((main || []).filter(Boolean)); LQ.more = new Set((more || []).filter(Boolean));
  if (focus !== undefined) LQ.focus = focus || '';
}
// The trading day a trade belongs to: 8 pm to 8 pm, New York
const NY_DAY = new Intl.DateTimeFormat('en-CA', {timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit'});
const tradeDay = t => NY_DAY.format(new Date(Date.parse(t) + 4 * 3600e3));
const refAttrs = (sym, ref, refn, last) => `data-lw="${esc(sym)}" data-ref="${ref ?? ''}" data-refn="${refn ?? ''}" data-last="${last ?? ''}"`;
function lqApply(root) {
  const r = root || document;
  r.querySelectorAll('[data-lp]').forEach(el => {
    const q = LQ.data[el.dataset.lp]; if (!q) return;
    const txt = money(q.p);
    if (el.textContent === txt) return;
    const prev = parseFloat(el.dataset.px);
    el.textContent = txt; el.dataset.px = q.p;
    if (!isNaN(prev) && prev !== q.p) {
      el.classList.remove('tick-up', 'tick-down'); void el.offsetWidth;
      el.classList.add(q.p > prev ? 'tick-up' : 'tick-down');
    }
  });
  r.querySelectorAll('[data-lc]').forEach(el => {
    const q = LQ.data[el.dataset.lc]; if (q && q.chg != null) el.innerHTML = chg(q.chg, +(el.dataset.nd || 2));
  });
  r.querySelectorAll('[data-lw]').forEach(el => {
    const q = LQ.data[el.dataset.lw]; if (!q) return;
    // a trade of the next trading day (from 8 pm) counts from one session later: "1 day" is always since the last close
    const next = el.dataset.last && q.t && tradeDay(q.t) > el.dataset.last;
    if (next && !el.dataset.refn) return;                    // the movers of a finished session keep that session's change
    const ref = +(next ? el.dataset.refn : el.dataset.ref);
    if (ref > 0) el.innerHTML = chg(q.p / ref - 1, +(el.dataset.nd || 1));
  });
  r.querySelectorAll('[data-er]').forEach(el => {                 // the expected range moves with the price
    const q = LQ.data[el.dataset.er], em = +el.dataset.move, side = +el.dataset.side; if (!q || !(em > 0)) return;
    const txt = side ? emEdge(q.p, em, side) : emRange(q.p, em);
    if (el.textContent !== txt) el.textContent = txt;
  });
  r.querySelectorAll('[data-l24]').forEach(el => {                // the change over the last 24 hours (2026-12-04)
    const q = LQ.data[el.dataset.l24];
    if (q && q.p24 > 0) { el.innerHTML = chg(q.p / q.p24 - 1, +(el.dataset.nd || 2)); el.dataset.v = q.p / q.p24 - 1; }
  });
}
async function lqPoll() {
  const main = [...LQ.main], more = [...LQ.more].filter(s => !LQ.main.has(s));
  if (LQ.busy || (!main.length && !more.length && !LQ.focus)) return;
  LQ.busy = true;
  try {
    const r = await api(`/api/quotes?symbols=${encodeURIComponent(main.join(','))}&more=${encodeURIComponent(more.join(','))}&focus=${encodeURIComponent(LQ.focus)}`);
    Object.assign(LQ.data, r.q);
    Object.assign(LQ, {session: r.session, stream: r.stream, yahoo: r.yahoo, last: Date.now()});
    if (r.v && !LQ.v) LQ.v = r.v;                          // the dashboard's code changed since this page loaded:
    else if (r.v && r.v !== LQ.v && !LQ.reloading) {       // reload to pick it up (2026-12-06)
      LQ.reloading = true;
      if (document.hidden) document.addEventListener('visibilitychange', () => location.reload(), {once: true});
      else { toast('The dashboard was updated: reloading…', 1500); setTimeout(() => location.reload(), 1200); }
    }
    lqApply();
    LQ.listeners.forEach(f => { try { f(r); } catch (e) { console.error(e); } });
  } catch (e) { /* the next tick tries again */ } finally { LQ.busy = false; }
}
const lqLive = () => LQ.last && Date.now() - LQ.last < 30000;
const SESSION_WORD = {open: 'Market open', pre: 'Pre-market', post: 'After hours', pause: 'Evening pause', overnight: 'Overnight session',
  closed: 'Market closed'};      // pause 8-9 pm and overnight 9 pm-4 am ET: 23/5 trading from 2026-12-06
// Where a price came from (2026-12-01): IEX in real time, Yahoo's stream a few seconds late (2026-12-23), or a newer trade
// ~15 minutes late from every US exchange ("sip") or the overnight session, 8 pm - 4 am ET ("overnight"). The server picks the newest.
const SRC_WORD = {yahoo: 'live price (Yahoo Finance, a few seconds late)', stream: 'live price (IEX, real time)', snapshot: 'live price (IEX, real time)',
  sip: 'price from all exchanges, ~15 min delayed', overnight: 'overnight price, ~15 min delayed',
  crypto: 'live price (Alpaca crypto, real time)'};
function pxWords(session) {                                // the main page's one-line summary of its prices
  const s = new Set(Object.values(LQ.data).map(q => q.src));
  if (s.has('yahoo') && !['closed', 'pause'].includes(session)) return session === 'overnight' ? 'live overnight prices' : 'live prices';
  if (s.has('overnight')) return 'overnight prices, ~15 min delayed';
  if (session === 'open') return 'live prices (IEX)';
  return s.has('sip') ? 'latest trades, up to ~15 min delayed' : 'last trades';
}
const hmNY = t => new Date(t).toLocaleTimeString('en-US', {timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit'});
document.addEventListener('visibilitychange', () => {
  LQ.hiddenAt = document.hidden ? Date.now() : null;
  if (!document.hidden) lqPoll();
});
(function lqLoop() {
  let n = 0;
  setInterval(() => {
    n++;
    if (document.hidden && Date.now() - (LQ.hiddenAt || Date.now()) > 2 * 3600e3) return;
    const trading = LQ.fast || LQ.session === null || ['open', 'pre', 'post'].includes(LQ.session) || (LQ.session === 'overnight' && LQ.yahoo === 'live');   // without Yahoo's stream, overnight prices run ~15 min late
    const every = document.hidden ? 15 : trading ? 1 : 10;      // in 2-second ticks
    if (n % every === 0) lqPoll();
  }, 2000);
})();

// The price in the top bar (2026-12-03). On a stock or coin page, once the header row (symbol and price) scrolls under
// the top bar, the bar shows the symbol, the live price, its change (`chgHtml`, with data-lw / data-lc so it moves with
// the price) and the price badge, in place of the status line, which moves into the hover text. Click: back to the top.
function topQuote(sym, price, chgHtml) {
  const bar = document.querySelector('.topbar .in'), row = document.querySelector('.hero');
  if (!bar || !row) return;
  let el = document.getElementById('tq');
  if (!el) {
    el = document.createElement('a');
    el.id = 'tq'; el.className = 'tq'; el.href = '#';
    el.onclick = e => { e.preventDefault(); scrollTo({top: 0, behavior: 'smooth'}); };
    el.onmouseenter = () => { const s = document.getElementById('status'); el.title = (s && s.textContent ? s.textContent + ' · ' : '') + 'click to go back to the top'; };
    bar.querySelector('.brand').after(el);
    const h = document.querySelector('.topbar').offsetHeight;   // hidden under the bar counts as scrolled away
    new IntersectionObserver(([e]) => document.body.classList.toggle('tq-on', !e.isIntersecting && e.boundingClientRect.top < h),
      {rootMargin: `-${h}px 0px 0px 0px`}).observe(row);
  }
  el.innerHTML = `<b>${esc(symLabel(sym))}</b><span class="num" data-lp="${esc(sym)}">${money(price)}</span>${chgHtml || ''}<span class="livebadge" id="tqb"></span>`;
  lqApply(el);
}
function topBadge(b) {                                       // copy the header's price badge (Live, After hours ...) to the top bar
  const t = document.getElementById('tqb');
  if (t && b) { t.textContent = b.textContent; t.className = b.className; }
}

// the browser keeps the last copy of each page's data, so a page can draw at once (wrapped: storage can be blocked)
function lsJSON(k) { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } }
function lsSaveJSON(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }

// ---------------------------------------------------------------- plain-English explanations shown on hover (2026-12-01)
// Any element with data-tip (and data-tip-h for a heading) opens the hover card above; tipSpan() makes a label with one.
const TIPS = {
  'watchT:24 hours': 'The latest price against the price 24 hours earlier, counting pre-market, after-hours and overnight trades. Over a weekend it compares with Friday evening\'s last trade.',
  'coinT:24 hours': 'The latest price against the price 24 hours earlier. Coins trade around the clock.',
  'Stock': 'The company or fund. Hover a ticker for what the company does.',
  'Horizon': 'How far ahead: about 1 week, 1 month or 3 months.',
  'Expiry': 'The option expiry used for that horizon.',
  'Implied vol': 'Implied volatility of the at-the-money options for that expiry: the yearly swing their prices assume.',
  'Expected move': 'The average size of the move option prices imply by that expiry, up or down (implied volatility × √time × 0.8, the usual straddle rule of thumb). The range under it is the latest price plus and minus that move.',
};
const tipSpan = (label, tip) => tip ? `<span class="tip" data-tip-h="${esc(label)}" data-tip="${esc(tip)}">${esc(label)}</span>` : esc(label);
const tipTh = (label, cls) => `<th${cls ? ` class="${cls}"` : ''}>${tipSpan(label, TIPS[label])}</th>`;

// Every table heading on both pages gets its explanation from here (2026-12-01): "table id:Heading" when the same word
// means different things in different tables, otherwise just "Heading". Tables drawn later get theirs as they appear.
Object.assign(TIPS, {
  "Price": "The latest price, live while stocks trade, day and night. Otherwise the last trade.",
  "Change": "How much the price moved over the window chosen at the top (1D, 7D, 30D, 90D or 1Y), dividends not counted. 1D is since the last official close.",
  "gainT:Change": "How much the price moved over the window chosen at the top. Overnight and before the open this stays the last session's move.",
  "loseT:Change": "How much the price moved over the window chosen at the top. Overnight and before the open this stays the last session's move.",
  "watchT:Expected move": "The average move option prices imply over the window chosen at the top, up or down, and the range that gives around the latest price.",
  "gainT:Expected move": "The average move option prices imply over the window chosen at the top, up or down, and the range that gives around the latest price.",
  "loseT:Expected move": "The average move option prices imply over the window chosen at the top, up or down, and the range that gives around the latest price.",
  "earnT:Expected move": "The move option prices imply from now until the first options expiry after the report, up or down.",
  "earnT:Date": "The day the company reports its results. “est.” means the company hasn't announced it yet: Yahoo's estimate can be off by a week or two.",
  "Lean": "Headline tone plus analyst upgrades, downgrades and target changes over the window, from −4 (all negative) to +4 (all positive). It describes the news: tested May to December 2026, it did not predict moves. Funds are not scored.",
  "Latest headline": "The newest headline about this stock in the window. Click it to read the story.",
  "Avg daily $ traded": "The average dollar value traded each day over the last 20 sessions: how easy the stock is to buy and sell.",
  "Who traded (biggest first)": "The insiders who traded, largest first, with their titles: + is what they bought, − what they sold. Dir = director, 10% = owns 10% or more of the company.",
  "Bought": "The total value of open-market purchases by insiders filed in the window (SEC Form 4, transaction code P).",
  "Sold": "The total value of open-market sales by insiders filed in the window (SEC Form 4, transaction code S).",
  "Insiders": "How many different insiders traded: buyers, sellers or both, following the switch above. Three or more is called a cluster and is shown in colour.",
  "Avg buy price": "The average price insiders paid: the total bought divided by the shares bought.",
  "Last filed": "The date of the newest filing in the window. Insiders must file a Form 4 within 2 business days of trading.",
  "Change since": "The stock's move from the close on the day of the first filing in the window to the latest price.",
  "Filed": "When the Form 4 was filed with the SEC (Eastern time). Insiders must file within 2 business days of trading.",
  "Insider": "The person or fund that traded.",
  "Title": "Their role at the company: CEO, CFO, Dir (director), 10% (owns 10% or more), COB (chair of the board) and so on.",
  "Trade": "A buy or a sale on the open market.",
  "Transaction": "The kind of trade: a buy or sale on the open market, an option exercise, a grant or award, a gift, tax withholding (shares kept back to pay tax), or a sale back to the company.",
  "insL:Price": "The price per share in this filing (an average if it covered several trades).",
  "insTS:Price": "The price per share in this filing (an average if it covered several trades).",
  "insL:Shares": "Shares bought or sold in this filing.",
  "insTS:Shares": "Shares in this transaction.",
  "insL:Value": "The price times the shares.",
  "insTS:Value": "The price times the shares.",
  "Stake change": "How much this trade changed the insider's holding, in percent. “New” means it was their first purchase.",
  "Owned after": "Shares the insider owned after this transaction, and how much the transaction changed their holding.",
  "Holder": "The institution or person holding the shares.",
  "Type": "Institution: a fund manager that files a 13F report every quarter. Otherwise the insider's role (officer, director or owner of 10% or more).",
  "holdT:Shares": "Shares held: at the quarter's end for institutions, at their latest Form 4 for insiders.",
  "% of company": "Shares held divided by all shares outstanding.",
  "Value at today's price": "Shares held times today's price.",
  "holdT:Change": "Institutions: shares added or cut since the quarter before, and the change in percent. Insiders: their latest transaction, with the shares and the price per share.",
  "holdT:Latest trade": "The insider's latest transaction in their SEC Form 4 filings: what kind, how many shares and the price per share. Grants, awards and gifts have no price.",
  "holdT:Bought at": "The average price the insider paid in open-market purchases over the last 2 years (SEC Form 4), weighted by shares, and how today's price compares. Hover a price for each purchase. “—” means no purchases: most insiders get their shares from grants, awards or option exercises.",
  "As of": "Institutions: the quarter-end date of their 13F report. Insiders: the date of their latest transaction.",
  "Period": "The quarter or fiscal year the estimates are for, with the month it ends; the next report shows its date.",
  "Earnings / share": "Wall Street's average estimate of earnings per share for the period, with the lowest and highest estimates.",
  "Year before": "Earnings per share in the same period a year earlier.",
  "Revenue": "Wall Street's average revenue estimate for the period, with the lowest and highest estimates.",
  "Analysts": "How many analysts' estimates are averaged.",
  "Date": "When the firm published the call.",
  "Firm": "The bank or research firm.",
  "Call": "What the firm did: an upgrade, a downgrade, starting coverage, or keeping or repeating its rating.",
  "Rating": "The firm's rating. Buy, Overweight and Outperform mean it expects the stock to beat the market; Hold, Neutral and Market Perform, to keep pace; Sell and Underweight, to lag.",
  "Target": "The firm's 12-month price target; the faded number is its previous target.",
  "Year set": "The year the targets were set.",
  "Targets": "How many 12-month price targets were set that year.",
  "Typical target vs price": "The middle target that year, against the price on the day it was set.",
  "Typical move, next 12 months": "How much the stock actually moved in the 12 months after each target (the middle value).",
  "Reached within 12 months": "How often the stock hit the target at some point within 12 months.",
  "Reports": "How many past reports are in this group.",
  "7 days before": "The average move over the 7 trading days before the report.",
  "Reaction": "The move from the last close before the report to the first close after it.",
  "7 days after": "The average move over the 7 trading days after the reaction.",
  "Report": "The report date, and whether it came before the open or after the close.",
  "Result": "Whether earnings per share beat or missed Wall Street's estimate, and by how much.",
  "Total": "The total move over those 7 trading days.",
  "7 trading days before the news": "Each day's move in the 7 trading days before the report, from −7 (seven days before) to −1 (the last close before it).",
  "7 trading days after": "Each day's move in the 7 trading days after the reaction, from +1 to +7.",
});
function tipHeads(root) {
  const ths = root && root.tagName === 'TH' ? [root] : (root || document).querySelectorAll('th');
  for (const th of ths) {
    if (th.dataset.tipped || th.children.length) continue;               // headings with their own markup keep it
    th.dataset.tipped = '1';
    const label = th.textContent.trim(), t = th.closest('table');
    const tip = (t && t.id && TIPS[t.id + ':' + label]) || TIPS[label]
      || (/ when it…$/.test(label) ? 'Past reports grouped by whether earnings beat or missed Wall Street\'s estimate.' : '');
    if (tip) th.innerHTML = tipSpan(label, tip);
  }
}
new MutationObserver(ms => { for (const m of ms) for (const n of m.addedNodes) if (n.nodeType === 1 && (n.tagName === 'TH' || n.querySelector('th'))) tipHeads(n); })
  .observe(document.documentElement, {childList: true, subtree: true});
tipHeads();
