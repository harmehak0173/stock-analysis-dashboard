// Stock page: price history chart, key numbers, lean, expected moves and headlines.
const $ = id => document.getElementById(id);
const SYM = decodeURIComponent(location.pathname.split('/').filter(Boolean).pop() || '').toUpperCase();
const RANGES = [['1D', 'Today'], ['5D', '5 days'], ['1M', '1 month'], ['6M', '6 months'], ['1Y', '1 year'], ['5Y', '5 years']];
const TAGS = ['All', 'Price move', 'Analyst', 'Results / guidance', 'Deal', 'Business', 'Probe / legal', 'Rules / approvals', 'Leadership', 'Insiders / funds', 'Opinion'];
const S = {info: null, tag: 'All', range: localStorageGet('range') || '1Y', daily: null};
document.title = SYM + ' · Stock Analysis Dashboard';
$('home').href = '/?mode=stocks&days=' + getDays();

timeframe($('tf'), () => { $('home').href = '/?mode=stocks&days=' + getDays(); loadInfo().then(() => drawInsider()); loadNews(); });
$('theme').onclick = toggleTheme;
searchBox($('q'), $('qs'), sym => location.href = stockHref(sym));
$('rng').innerHTML = RANGES.map(([r, t]) => `<button data-r="${r}" title="${t}" class="${r === S.range ? 'on' : ''}">${r}</button>`).join('');
$('rng').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.range = b.dataset.r; localStorageSet('range', S.range);
  $('rng').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); loadChart(); };
$('tagF').innerHTML = TAGS.map(t => `<button class="fchip ${t === 'All' ? 'on' : ''}" data-t="${esc(t)}">${esc(t)}</button>`).join('');
$('tagF').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.tag = b.dataset.t;
  $('tagF').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); drawNews(); };
// tone of each headline (from its wording), like the main page's filter (2026-12-01)
S.tone = 'all';
function toneButtons() {
  const it = (S.news && S.news.items) || [], np = it.filter(n => n.tone > 0).length, nn = it.filter(n => n.tone < 0).length;
  $('toneF').innerHTML = [['all', 'Any tone', ''], ['p', '● Positive', np], ['n', '● Negative', nn]].map(([k, l, c]) =>
    `<button class="fchip ${k === S.tone ? 'on' : ''}" data-k="${k}"><span class="${k === 'p' ? 'up' : k === 'n' ? 'down' : ''}">${l}</span>${c !== '' ? ` <span class="faint">${c}</span>` : ''}</button>`).join('');
}
toneButtons();
$('toneF').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.tone = b.dataset.k; toneButtons(); drawNews(); };

// ---------------------------------------------------------------- chart
// Chart tools (2026-12-01): bar length on the 1D and 5D charts, pre-market and after-hours bars, an
// indicator menu (averages, volume, the current-price line) and lines you draw yourself (kept for each stock in this
// browser). EMA 9/21, RSI 14, MACD and VWAP came off the chart on 2026-12-02: they failed as buy/sell rules (1 Dec 2026).
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
let chart, candles, volume, ma1, ma2;
const TF_OPTS = {'1D': [['1Min', '1 min'], ['5Min', '5 min'], ['15Min', '15 min']], '5D': [['15Min', '15 min'], ['30Min', '30 min'], ['1Hour', '1 hour']]};
const TF_DEF = {'1D': '5Min', '5D': '30Min'};
const TF_SEC = {'1Min': 60, '5Min': 300, '15Min': 900, '30Min': 1800, '1Hour': 3600};
const RANGE_WORD = Object.fromEntries(RANGES);
S.tf = lsJSON('tf') || {};
S.ext = localStorageGet('ext') === '1';
const isIntra = () => S.range === '1D' || S.range === '5D';
const tfOf = r => (TF_OPTS[r] || []).some(x => x[0] === S.tf[r]) ? S.tf[r] : TF_DEF[r];
function barWords() {
  if (!isIntra()) return S.range === '5Y' ? 'weekly bars' : 'daily bars';
  return TF_OPTS[S.range].find(x => x[0] === tfOf(S.range))[1].replace(' ', '-') + ' bars' + (S.ext ? ', with overnight, pre-market and after-hours trading' : '');
}
function drawTfButtons() {
  const r = S.range, intra = isIntra();
  $('tfSel').innerHTML = intra
    ? TF_OPTS[r].map(([k, l]) => `<button data-tf="${k}" class="${k === tfOf(r) ? 'on' : ''}" title="${l} bars">${l}</button>`).join('')
    : `<button class="on" disabled title="${r === '5Y' ? 'The 5-year chart uses weekly bars' : 'Daily bars: choose 1D or 5D for shorter ones'}">${r === '5Y' ? '1 week' : '1 day'}</button>`;
  $('extBtn').disabled = !intra;
  $('extBtn').classList.toggle('on', S.ext && intra);
  $('extBtn').title = intra ? 'Show trading outside 9:30 am - 4 pm ET, drawn lighter: overnight (8 pm - 4 am), pre-market (4-9:30 am) and after hours (4-8 pm)'
    : 'Overnight, pre-market and after-hours trading: on the 1D and 5D charts';
}
$('tfSel').onclick = e => { const b = e.target.closest('button[data-tf]'); if (!b) return; S.tf[S.range] = b.dataset.tf; lsSaveJSON('tf', S.tf); loadChart(); };
$('extBtn').onclick = () => { S.ext = !S.ext; localStorageSet('ext', S.ext ? '1' : '0'); loadChart(); };

// indicator menu
const IND = [
  ['ma', '50- and 200-day averages', 'var(--ind-ma50)', 'Simple averages of the last 50 and 200 daily closes (10 and 40 weeks on the 5Y chart). Trend rules on them did not predict returns (lean score test 2017-2026; 200-day trend-following across funds, 27 Nov 2026)'],
  ['vol', 'Volume', 'var(--line2)', 'Shares traded in each bar'],
  ['last', 'Current price line', 'var(--muted)', 'A dotted line across the chart at the latest price'],
];
S.ind = Object.assign({ma: 1, vol: 1, last: 1}, lsJSON('ind') || {});
const indOff = k => k === 'ma' && isIntra();
function drawIndMenu() {
  const n = IND.filter(([k]) => S.ind[k] && !indOff(k)).length;
  $('indN').textContent = n || '';
  $('ind').innerHTML = IND.map(([k, l, c, t]) => `<label class="dd-i${indOff(k) ? ' off' : ''}" title="${esc(t)}">
      <input type="checkbox" data-k="${k}" ${S.ind[k] ? 'checked' : ''} ${indOff(k) ? 'disabled' : ''}><i style="background:${c}"></i>
      <span>${l}${indOff(k) ? '<em>On the daily and weekly charts</em>' : ''}</span></label>`).join('')
    + '<div class="dd-n">For reading a chart, not signals: trend rules on the averages did not predict returns, and EMA, RSI, MACD and VWAP '
    + 'were taken off the chart after failing as buy/sell rules (tests of 1 Dec 2026). Hover an item for its numbers.</div>';
}
$('ind').onchange = e => {
  const k = e.target.dataset.k; if (!k) return;
  S.ind[k] = e.target.checked ? 1 : 0; lsSaveJSON('ind', S.ind);
  drawIndMenu(); drawIndicators();
};
$('indBtn').onclick = e => { e.stopPropagation(); $('ind').hidden = !$('ind').hidden; };
document.addEventListener('click', e => { if (!e.target.closest('#indDD')) $('ind').hidden = true; });

const fade = (c, a) => {                                    // a theme colour, see-through
  const m = /^#([0-9a-f]{6})$/i.exec(c);
  if (m) { const n = parseInt(m[1], 16); return `rgba(${n >> 16 & 255},${n >> 8 & 255},${n & 255},${a})`; }
  const r = /rgba?\(([^)]+)\)/.exec(c);
  if (r) { const p = r[1].split(','); return `rgba(${p[0]},${p[1]},${p[2]},${a})`; }
  return c;
};
const chartOpts = () => ({
  autoSize: true,
  layout: {background: {type: 'solid', color: css('--panel')}, textColor: css('--faint'), fontFamily: css('--mono'), fontSize: 11},
  grid: {vertLines: {visible: false}, horzLines: {color: css('--rule')}},          // horizontal grid only
  rightPriceScale: {borderColor: css('--line'), minimumWidth: 78},          // the same width in every pane, so they line up
  timeScale: {borderColor: css('--line'), timeVisible: isIntra(), secondsVisible: false},
  crosshair: {mode: LightweightCharts.CrosshairMode.Normal,
    vertLine: {color: css('--line2'), labelBackgroundColor: css('--line2')}, horzLine: {color: css('--line2'), labelBackgroundColor: css('--line2')}},
});
function makeChart() {
  const el = $('chart'); el.innerHTML = '';
  chart = LightweightCharts.createChart(el, chartOpts());
  candles = chart.addCandlestickSeries({upColor: css('--up-c'), downColor: css('--down-c'), borderVisible: false, wickUpColor: css('--up-c'), wickDownColor: css('--down-c'),
    priceLineStyle: LightweightCharts.LineStyle.Dotted});
  volume = chart.addHistogramSeries({priceFormat: {type: 'volume'}, priceScaleId: '', color: css('--line2'), lastValueVisible: false, priceLineVisible: false});
  volume.priceScale().applyOptions({scaleMargins: {top: 0.82, bottom: 0}});
  const line = c => ({color: c, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false});
  ma1 = chart.addLineSeries(line(css('--ind-ma50')));
  ma2 = chart.addLineSeries(Object.assign(line(css('--ind-ma200')), {lineStyle: LightweightCharts.LineStyle.Dashed}));
  chart.subscribeClick(onChartClick);
  DRAW.objs = null;
}
function dropCharts() {
  if (chart) { try { chart.remove(); } catch (e) {} }
  chart = null; DRAW.objs = null;
}

function drawIndicators() {
  if (!chart || !S.rows) return;
  const rows = S.rows, vis = rows.filter(r => !r.w);
  const intraday = isIntra(), weekly = S.range === '5Y';
  ma1.setData(S.ind.ma && !intraday ? sma(rows, weekly ? 10 : 50) : []);
  ma2.setData(S.ind.ma && !intraday ? sma(rows, weekly ? 40 : 200) : []);
  volume.applyOptions({visible: !!S.ind.vol});
  candles.applyOptions({priceLineVisible: !!S.ind.last});
  const seg = [];
  if (S.ind.ma && !intraday) seg.push(`<span style="color:var(--ind-ma50)">━</span> ${weekly ? '10-week' : '50-day'} average <span style="color:var(--ind-ma200)">┅</span> ${weekly ? '40-week' : '200-day'} average`);
  if (vis.some(r => r.x)) seg.push('lighter bars: outside 9:30 am – 4 pm' + (vis.some(r => r.o) ? ' (overnight bars from Blue Ocean, one of the overnight venues)' : ''));
  const iex = rows.some(r => r.iex);
  seg.push('prices adjusted for splits and dividends' + (iex ? ' · the latest ~15 minutes are real-time IEX bars (lighter volume: IEX trades only)' : '')
    + (lqLive() ? ' · last price live' : ''));
  $('legend').innerHTML = seg.join(' &nbsp;·&nbsp; ');
}
const sma = (rows, n) => rows.map((r, i) => i + 1 < n ? null : {time: r.time, value: rows.slice(i + 1 - n, i + 1).reduce((a, b) => a + b.close, 0) / n}).filter(Boolean);
function candleOf(r) {                                     // pre-market and after-hours bars are drawn lighter
  const o = {time: r.time, open: r.open, high: r.high, low: r.low, close: r.close};
  if (r.x) { const c = fade(r.close >= r.open ? css('--up-c') : css('--down-c'), 0.38); Object.assign(o, {color: c, wickColor: c, borderColor: c}); }
  return o;
}

let chartSeq = 0;
async function loadChart() {
  const seq = ++chartSeq, r = S.range, daily = ['1M', '6M', '1Y'].includes(r), intraday = isIntra();
  drawTfButtons(); drawIndMenu();
  $('chartSub').textContent = RANGE_WORD[r] + ' · ' + barWords();
  let rows;
  try {
    if (daily) { S.daily = S.daily || await api(`/api/bars/${encodeURIComponent(SYM)}?range=1Y`); rows = S.daily; }
    else rows = await api(`/api/bars/${encodeURIComponent(SYM)}?range=${r}` + (intraday ? `&tf=${tfOf(r)}&ext=${S.ext ? 1 : 0}` : ''));
  } catch (e) {
    if (seq !== chartSeq) return;
    dropCharts(); $('chart').innerHTML = `<div class="empty err">Couldn't load prices: ${esc(e.message)}</div>`; return;
  }
  if (seq !== chartSeq) return;                            // a newer choice is already loading
  if (!chart) makeChart();
  S.rows = rows.map(x => Object.assign({}, x));            // copies: the live price updates the last one
  const vis = S.rows.filter(x => !x.w);                    // "w": the session before (sent for settling indicators; not drawn)
  candles.setData(vis.map(candleOf));
  const up = fade(css('--up-c'), 0.4), dn = fade(css('--down-c'), 0.4), grey = fade(css('--faint'), 0.3);     // volume at 40%
  volume.setData(vis.map(x => ({time: x.time, value: x.volume, color: x.iex || x.x ? grey : x.close >= x.open ? up : dn})));
  chart.applyOptions({timeScale: {timeVisible: intraday}});
  drawIndicators();
  if (daily) { const n = {'1M': 21, '6M': 126, '1Y': 252}[r]; chart.timeScale().setVisibleLogicalRange({from: Math.max(0, vis.length - n), to: vis.length + 1}); }
  else chart.timeScale().fitContent();
  paintDrawings(); drawTools();
}
window.addEventListener('themechange', () => { dropCharts(); loadChart(); });

// ---------------------------------------------------------------- lines you draw (kept for each stock in this browser)
const DRAW = {mode: null, first: null, objs: null};
S.draw = Object.assign({h: [], t: []}, lsJSON('draw:' + SYM) || {});
const saveDraw = () => lsSaveJSON('draw:' + SYM, S.draw);
const p2s = n => String(n).padStart(2, '0');
const tKey = t => t && typeof t === 'object' ? `${t.year}-${p2s(t.month)}-${p2s(t.day)}` : t;
const tWord = t => typeof t === 'string' ? new Date(t + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'})
  : new Date(t * 1000).toLocaleString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'});
function drawTools() {
  const n = S.draw.h.length + S.draw.t.length;
  $('draw').innerHTML = `<button class="tbtn ${DRAW.mode === 'h' ? 'on' : ''}" data-m="h" title="A line across the chart at one price: click this, then the chart">─ Price line</button>
    <button class="tbtn ${DRAW.mode === 't' ? 'on' : ''}" data-m="t" title="A line between two points: click this, then two places on the chart">╱ Trend line</button>
    ${n ? `<button class="tbtn" data-m="clear" title="Remove all your lines on ${esc(SYM)}">Clear</button>` : ''}
    ${DRAW.mode ? `<span class="hint">${DRAW.mode === 'h' ? 'Click the chart at the price you want' : DRAW.first ? 'Now click the second point' : 'Click the first point on the chart'} · Esc cancels</span>` : ''}`;
  $('chart').classList.toggle('drawing', !!DRAW.mode);
}
$('draw').onclick = e => {
  const b = e.target.closest('button[data-m]'); if (!b) return;
  if (b.dataset.m === 'clear') { S.draw = {h: [], t: []}; saveDraw(); DRAW.mode = null; }
  else DRAW.mode = DRAW.mode === b.dataset.m ? null : b.dataset.m;
  DRAW.first = null; drawTools(); paintDrawings();
};
document.addEventListener('keydown', e => { if (e.key === 'Escape' && DRAW.mode) { DRAW.mode = DRAW.first = null; drawTools(); } });
function onChartClick(p) {
  if (!DRAW.mode || !p || !p.point || !candles) return;
  const v = candles.coordinateToPrice(p.point.y);
  if (v == null || !isFinite(v)) return;
  const px = +v.toFixed(v < 10 ? 4 : 2);
  if (DRAW.mode === 'h') { S.draw.h.push(px); DRAW.mode = null; }
  else {
    if (p.time === undefined) return;                       // past the last bar
    const pt = {t: tKey(p.time), p: px};
    if (!DRAW.first) { DRAW.first = pt; drawTools(); return; }
    if (pt.t === DRAW.first.t) return;
    S.draw.t.push(DRAW.first.t < pt.t ? {a: DRAW.first, b: pt} : {a: pt, b: DRAW.first});
    DRAW.mode = DRAW.first = null;
  }
  saveDraw(); drawTools(); paintDrawings();
}
function paintDrawings() {
  if (!chart || !candles) return;
  const o = DRAW.objs || {pl: [], ts: []};
  o.pl.forEach(l => { try { candles.removePriceLine(l); } catch (e) {} });
  o.ts.forEach(s => { try { chart.removeSeries(s); } catch (e) {} });
  o.pl = S.draw.h.map(p => candles.createPriceLine({price: p, color: css('--draw'), lineWidth: 1, lineStyle: LightweightCharts.LineStyle.Dashed, axisLabelVisible: true, title: ''}));
  const have = new Set((S.rows || []).filter(r => !r.w).map(r => r.time));
  const on = S.draw.t.filter(l => have.has(l.a.t) && have.has(l.b.t));      // a trend line shows on the bars it was drawn on
  o.ts = on.map(l => {
    const s = chart.addLineSeries({color: css('--draw'), lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
      autoscaleInfoProvider: () => null});
    s.setData([{time: l.a.t, value: l.a.p}, {time: l.b.t, value: l.b.p}]);
    return s;
  });
  DRAW.objs = o;
  const off = S.draw.t.length - on.length;
  $('drawList').innerHTML = !(S.draw.h.length || S.draw.t.length) ? '' : '<span>Your lines:</span>'
    + S.draw.h.map((p, i) => `<span class="dchip">─ ${money(p)}<button data-dh="${i}" title="Remove">×</button></span>`).join('')
    + S.draw.t.map((l, i) => `<span class="dchip${on.includes(l) ? '' : ' off'}">╱ ${esc(tWord(l.a.t))} ${money(l.a.p)} → ${esc(tWord(l.b.t))} ${money(l.b.p)}<button data-dt="${i}" title="Remove">×</button></span>`).join('')
    + (off ? `<span class="faint">(${off === 1 ? 'one trend line was' : off + ' trend lines were'} drawn on another chart range: switch back to see ${off === 1 ? 'it' : 'them'})</span>` : '');
}
$('drawList').onclick = e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.dh !== undefined) S.draw.h.splice(+b.dataset.dh, 1);
  if (b.dataset.dt !== undefined) S.draw.t.splice(+b.dataset.dt, 1);
  saveDraw(); drawTools(); paintDrawings();
};

// ---------------------------------------------------------------- info
// Opened from an index (^GSPC opens SPY, 2026-12-01): say so at the top of the fund's page.
const FROM_INDEX = new URLSearchParams(location.search).get('from');
if (FROM_INDEX && INDEX_INFO[FROM_INDEX] && INDEX_INFO[FROM_INDEX][1] === SYM) {
  const ix = INDEX_INFO[FROM_INDEX];
  $('idxNote').innerHTML = `You opened <b>${esc(FROM_INDEX)}</b>, the ${esc(ix[0])} index. An index can't be bought, so this page
    shows <b>${esc(SYM)}</b>, ${esc(ix[2] || 'the fund that tracks it')}.`;
  $('idxNote').hidden = false;
}
// A symbol no US exchange lists (2026-12-01): one plain message instead of a page of failed cards.
function notListed() {
  document.body.classList.add('unlisted');
  $('sym').textContent = SYM;
  $('status').textContent = 'Not a US-listed stock or fund';
  const ix = INDEX_INFO[SYM];
  $('idxNote').innerHTML = (ix ? `<b>${esc(SYM)}</b> is the ${esc(ix[0])}. It isn't a stock or fund, so there's no page for it here.`
    : /\.PVT$/.test(SYM) ? `<b>${esc(SYM)}</b> is how Yahoo Finance tags a private company: it has no shares on a stock exchange, so there are no prices to show.`
    : `No US exchange lists <b>${esc(SYM)}</b>. It may be a private company, a foreign or delisted stock, or a typo.`)
    + ' Search for a company above, or go back to the <a href="/">main page</a>.';
  $('idxNote').hidden = false;
}
async function loadInfo() {
  $('status').textContent = S.info ? `Updating to ${TF_WORDS[getDays()]}…` : 'Loading…';
  document.body.classList.add('busy');
  $('busy').textContent = `Loading ${TF_WORDS[getDays()]}…`;
  let d;
  try { d = await api(`/api/stock/${encodeURIComponent(SYM)}?days=${getDays()}`); }
  catch (e) {
    if (/^Unknown symbol/.test(e.message)) return notListed();
    $('status').innerHTML = `<span class="err">${esc(e.message)}</span>`; $('sym').textContent = SYM; return;
  }
  finally { document.body.classList.remove('busy'); }
  S.info = d;
  drawInsider();                                           // the insider list follows the window (needs S.info)
  const w = TF_WORDS[d.days];
  $('status').textContent = 'Prices as of ' + dayLabel(d.last) + ' · delayed ~15 min';
  $('sym').textContent = d.sym; $('name').textContent = d.name;
  $('px').textContent = money(d.price); $('px').dataset.lp = d.sym; delete $('px').dataset.px;
  const ref = d.chg != null ? d.price / (1 + d.chg) : '';
  const lw = refAttrs(d.sym, ref, d.refn, d.last);
  $('pxchg').innerHTML = `<span data-l24="${esc(d.sym)}" data-nd="2"><span class="faint">—</span></span> <span class="muted">24 hours</span>`
    + ` &nbsp;<span ${lw} data-nd="2">${chg(d.chg, 2)}</span> <span class="muted">over ${w}</span><span class="livebadge off" id="pxlive"></span>`;
  topQuote(d.sym, d.price, `<span ${lw} data-nd="2">${chg(d.chg, 2)}</span><span class="tq-w">${Object.fromEntries(TFS)[d.days]}</span>`);
  setWatch(d.watched);
  const pos = d.hi52 > d.lo52 ? (d.price - d.lo52) / (d.hi52 - d.lo52) * 100 : 50;
  const k = (l, v, t) => `<div class="kpi"><div class="l">${t ? tipSpan(l, t) : esc(l)}</div><div class="v">${v}</div></div>`;
  const PERF_TIP = {'1D': 'since the previous close', '1W': 'over the last week', '1M': 'over the last month', '3M': 'over the last 3 months',
    'YTD': 'since the last close of last year', '1Y': 'over the last year'};
  $('kpis').innerHTML = [
    k('Change · ' + w, `<span ${lw}>${chg(d.chg)}</span>`, 'The price change over the window chosen at the top, dividends not counted.'),
    ...['1D', '1W', '1M', '3M', 'YTD', '1Y'].filter(x => d.perf[x] != null && x !== {1: '1D', 7: '1W', 30: '1M', 90: '3M', 365: '1Y'}[d.days])
      .map(x => k(x, x === '1D' ? `<span data-lc="${esc(d.sym)}" data-nd="1">${chg(d.perf[x])}</span>`
        : `<span ${d.perf_ref && d.perf_ref[x] ? refAttrs(d.sym, d.perf_ref[x][0], d.perf_ref[x][1], d.last) : ''}>${chg(d.perf[x])}</span>`, 'The price change ' + PERF_TIP[x] + ', dividends not counted.')),
    `<div class="kpi"><div class="l">${tipSpan('52-week range', "The lowest and highest prices of the last 52 weeks; the dot shows where today's price sits.")}</div><div class="v num" style="font-size:13px">${money(d.lo52)} – ${money(d.hi52)}</div><div class="rangebar"><i style="left:${pos.toFixed(1)}%"></i></div></div>`,
    k('50-day average', money(d.sma50), 'The average closing price of the last 50 trading days.'),
    k('200-day average', money(d.sma200), 'The average closing price of the last 200 trading days.'),
    k('Avg daily $ traded', compact(d.dv20), TIPS['Avg daily $ traded']),
    k('Expected move · ' + w, d.em ? `±${(d.em * 100).toFixed(1)}%` : '—', 'The move option prices imply over the window chosen at the top, up or down.'),
    k('Implied volatility', d.iv ? (d.iv * 100).toFixed(0) + '%' : '—', 'The yearly swing that at-the-money options about a month out assume. Higher means the market expects bigger moves.'),
    k('Next earnings', `<span id="kEarn">${d.earnings ? dayLabel(d.earnings) + (d.earnings_est ? ' <span class="faint">est.</span>' : '') : d.fund ? '—' : d.earnings_pending ? '<span class="faint">checking…</span>' : '<span class="faint" title="Yahoo has no date yet">Not set yet</span>'}</span>`, 'The date of the next quarterly report (Yahoo Finance\'s calendar). “est.” means the company hasn\'t announced it yet: the estimate can be off by a week or two.'),
  ].join('');
  $('leanSub').textContent = 'Headlines and analyst calls over ' + w;
  $('lean').innerHTML = d.fund ? '<div class="note">Funds are not scored: the lean is meant for single companies.</div>'
    : `<div style="display:flex;gap:12px;align-items:center">${scoreBadge(d.lean.score, d.lean.why)}<div class="note">on a scale from −4 (all negative) to +4 (all positive)</div></div>
       ${leanParts(d.lean, w)}
       <div class="note" style="margin-top:10px">Headline tone (up to ±2) plus analyst upgrades, downgrades and price-target changes (up to ±2). It describes the news, not the future: tested May–Dec 2026, it did not predict moves. The trend signals (50-day and 200-day averages, 3-month return) were taken out on 24 Nov 2026 because they did not predict anything over 2017–2026.</div>`;
  lqSet(S.wl || [], [], d.sym); lqApply(); lqPoll();
  if (d.earnings_pending && !S.earnRetry) { S.earnRetry = 1; setTimeout(() => loadInfo(), 8000); }   // Yahoo was slow: ask again
}

// What makes up the lean (2026-12-02): the two halves of the score, then every headline that counted, newest first.
function leanParts(L, w) {
  if (!L || L.items === undefined) return `<div style="margin-top:10px">${((L && L.why) || []).map(x => `<span class="chip">${esc(x)}</span>`).join('') || '<span class="muted">No signals.</span>'}</div>`;
  const pts = v => `<b class="${v > 0 ? 'up' : v < 0 ? 'down' : ''}">${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v)}</b>`;
  const pl = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  const parts = `<div class="lean-parts">
      <div>${tipSpan('Headline tone', "Each headline that reports good news for this company counts +1 and bad news −1; the total counts up to ±2. Opinion pieces, questions and routine announcements count 0. Headlines count when they name this stock and at most two others.")}
        ${pts(L.tone_pts)} <span class="faint">from ${pl(L.news_pos, 'positive headline', 'positive headlines')} and ${pl(L.news_neg, 'negative', 'negative')}${Math.abs(L.news_pos - L.news_neg) > 2 ? ', capped at ±2' : ''}</span></div>
      <div>${tipSpan('Analyst calls', 'Upgrades and price-target raises count +1, downgrades and cuts −1; the total counts up to ±2.')}
        ${pts(L.analyst_pts)} <span class="faint">from ${pl(L.raises, 'raise or upgrade', 'raises or upgrades')} and ${pl(L.cuts, 'cut or downgrade', 'cuts or downgrades')}${Math.abs(L.raises - L.cuts) > 2 ? ', capped at ±2' : ''}</span></div></div>`;
  if (!L.items.length) return parts + `<div class="note" style="margin-top:8px">No headline over ${esc(w)} had a clear tone${L.n ? ` (${pl(L.n, 'headline', 'headlines')} read, none positive or negative)` : ''}.</div>`;
  const rows = L.items.map(n => `<div class="lean-i"><span class="lean-s ${n.tone > 0 ? 'up' : 'down'}">${n.tone > 0 ? '+1' : '−1'}</span>
      <div><a href="${esc(n.u || '#')}" target="_blank" rel="noopener">${esc(n.h)}</a>
        <div class="faint">${when(n.t)} · ${esc(n.src || 'fiscal.ai')}${n.analyst ? ' · analyst call' : ''}</div></div></div>`).join('');
  return parts + `<div class="lean-list">${rows}</div>`
    + (L.neutral ? `<div class="note" style="margin-top:6px">${pl(L.neutral, 'other headline', 'other headlines')} over ${esc(w)} had no clear tone and did not count.</div>` : '');
}

// The option card and the headlines load on their own, so the page's main numbers show first (2026-12-01).
document.querySelectorAll('#term')[0].closest('table').querySelectorAll('th .tip').forEach(s => { s.dataset.tip = TIPS[s.dataset.tipH] || ''; });
async function loadTerm() {
  try {
    const rows = await api('/api/term/' + encodeURIComponent(SYM));
    $('term').innerHTML = rows.map(t => `<tr><td>${esc(t.label)}</td><td class="num">${dayLabel(t.expiry)}</td><td class="r num">${(t.iv * 100).toFixed(0)}%</td><td class="r">${emCell(t, SYM)}</td></tr>`).join('')
      || '<tr><td colspan="4" class="empty">No option quotes for this symbol.</td></tr>';
    lqApply();
  } catch (e) { $('term').innerHTML = `<tr><td colspan="4" class="empty">${esc(e.message)}</td></tr>`; }
}
let newsSeq = 0;
async function loadNews() {
  const seq = ++newsSeq;
  try {
    const d = await api(`/api/news/${encodeURIComponent(SYM)}?days=${getDays()}`);
    if (seq === newsSeq) { S.news = d; drawNews(); }
  } catch (e) { $('news').innerHTML = `<div class="empty err">Couldn't load headlines: ${esc(e.message)}</div>`; }
}

// Live price on the stock page: the header, the 1D tile and the chart's last candle (2026-12-01).
const nyParts = new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23'});
function nyWall(dt) {
  const p = Object.fromEntries(nyParts.formatToParts(dt).map(x => [x.type, x.value]));
  return {sec: Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute, +p.second) / 1000, day: `${p.year}-${p.month}-${p.day}`};
}
function liveCandle(q) {
  if (!q || !chart || !S.rows || !S.rows.length || S.range === '5Y') return;
  const intraday = isIntra();
  if (q.ext && !(intraday && S.ext)) return;               // pre-market and after-hours trades only on the charts that show them
  const at = nyWall(new Date(q.t));
  let last = S.rows[S.rows.length - 1];
  const t = intraday ? at.sec - at.sec % (TF_SEC[tfOf(S.range)] || 300) : at.day;
  if (t < last.time) return;
  if (t === last.time) Object.assign(last, {high: Math.max(last.high, q.p), low: Math.min(last.low, q.p), close: q.p});
  else {
    if (intraday && Math.floor((t + 14400) / 86400) !== Math.floor((last.time + 14400) / 86400)) return;   // a new trading day (from 8 pm) starts with the next load
    last = {time: t, open: last.close, high: Math.max(last.close, q.p), low: Math.min(last.close, q.p), close: q.p, volume: 0, iex: 1};
    const m = Math.floor(t % 86400 / 60);
    if (intraday && !(m >= 570 && m < 960)) last.x = 1;
    S.rows.push(last);
  }
  candles.update(candleOf(last));
  drawIndicators();
}
LQ.listeners.push(r => {
  const q = r.q[SYM]; if (!q) return;
  liveCandle(q);
  const b = $('pxlive');
  if (b) {
    const s = r.session, fresh = q.t && Date.now() - Date.parse(q.t) < 15 * 60e3, night = q.src === 'overnight' || s === 'overnight';
    b.textContent = s === 'pause' ? 'Evening pause' : night ? 'Overnight · ' + hmNY(q.t)
      : s === 'open' ? (fresh ? 'Live' : 'Last trade ' + hmNY(q.t))
      : s === 'pre' ? 'Pre-market' : s === 'post' ? 'After hours' : 'Closed';
    b.className = 'livebadge ' + (night || s === 'pause' ? 'ext' : s === 'open' ? '' : s === 'closed' ? 'off' : 'ext');
    topBadge(b);
  }
  if (!document.body.classList.contains('busy'))            // "Updating to 30 days…" stays until the new window is in
    $('status').textContent = `${SESSION_WORD[r.session] || ''} · ${SRC_WORD[q.src] || SRC_WORD.stream}`   // the badge shows the trade time
      + (S.info ? ' · other numbers as of ' + dayLabel(S.info.last) + (r.session === 'open' ? ', ~15 min delayed' : '') : '');
  drawQuote();                                             // market cap and P/E follow the live price
});

function drawNews() {
  const d = S.news; if (!d) return;
  const by = d.by_source || {};
  $('newsSub').textContent = `${d.total} headlines over ${TF_WORDS[d.days]} · Alpaca's feed ${by.Alpaca || 0}, Yahoo ${by.Yahoo || 0}, Nasdaq ${by.Nasdaq || 0}`
    + (Date.parse(d.news_from) > Date.parse(d.since) + 864e5 ? ` · that feed's archive starts ${when(d.news_from)}` : '')
    + (d.days > 1 ? ' · Yahoo and Nasdaq give their latest stories only' : '');
  toneButtons();
  const items = d.items.filter(n => (S.tag === 'All' || n.tag === S.tag) && (S.tone === 'all' || (S.tone === 'p' ? n.tone > 0 : n.tone < 0)));
  $('news').innerHTML = items.map(n => `<div class="feed-item"><div class="time">${n.approx ? '~' : ''}${when(n.time)}<div class="src">${esc(n.source || n.via)}</div></div>
    <div><div class="h"><a href="${esc(n.url)}" target="_blank" rel="noopener">${n.video ? '▶ ' : ''}${esc(n.headline)}</a></div>
    <div class="meta"><span class="tag">${esc(n.tag)}</span>${(n.symbols || []).filter(s => s !== d.sym).slice(0, 5).map(symChip).join('')}</div></div></div>`).join('')
    || '<div class="empty">No headlines in this window.</div>';
}

function setWatch(on) {
  const b = $('watch'); b.dataset.on = on ? '1' : '';
  b.textContent = on ? '★ On your watchlist' : '☆ Add to watchlist';
  b.classList.toggle('primary', !on);
}
$('watch').onclick = async () => {
  const on = $('watch').dataset.on === '1';
  try { await api('/api/watchlist/' + encodeURIComponent(SYM), {method: on ? 'DELETE' : 'POST'}); setWatch(!on); loadWl(); toast(on ? SYM + ' removed from your watchlist' : SYM + ' added to your watchlist'); }
  catch (e) { toast(e.message, 4000); }
};

// Every Form 4 transaction for this stock over 2 years (widened 2026-12-01 from open-market buys/sales over 12 months).
const INS_KIND = [['all', 'All', 'Every Form 4 transaction.'], ['buy', 'Buys', 'Open-market purchases: insiders spending their own money on the stock.'],
  ['sale', 'Sales', 'Open-market sales. Sales are common and say little: taxes, planned sales, diversifying.'],
  ['other', 'Options, grants, gifts', 'Option exercises, stock grants and awards, gifts, tax withholding and other transactions that are not market trades.']];
S.insKind = 'all';
$('insKind').innerHTML = INS_KIND.map(([k, l, t]) => `<button data-k="${k}" class="${k === 'all' ? 'on' : ''}" data-tip-h="${l}" data-tip="${esc(t)}">${l}</button>`).join('');
$('insKind').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.insKind = b.dataset.k;
  $('insKind').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); drawInsider(); };
async function loadInsider() {
  try { S.insd = await api('/api/insiders/' + encodeURIComponent(SYM)); drawInsider(); if (S.hold) drawHolders(); }
  catch (e) { $('insSum').innerHTML = `<span class="err">Couldn't load insider filings: ${esc(e.message)}</span>`; }
}
function drawInsider() {
  const d = S.insd; if (!d) return;
  const y = d.year, t = d.two_years, ppl = n => `${n} ${n === 1 ? 'person' : 'people'}`;
  // the top bar's window (1D ... 1Y) filters the list, unless "all 2 years" is chosen (2026-12-01)
  const since = S.info && S.info.since ? S.info.since.slice(0, 10) : null, days = getDays();
  const inWin = r => S.insAll || !since || r.filed.slice(0, 10) > since;
  const kindOk = r => S.insKind === 'all' || r.side === S.insKind;
  let rows = d.rows.filter(r => kindOk(r) && inWin(r));
  const nWin = d.rows.filter(inWin).length;
  // nothing filed in the window: show the latest filings instead of an empty table (2026-12-02); newest first
  const latest = !S.insAll && !rows.length ? d.rows.filter(kindOk).slice(0, 25) : null;
  if (latest) rows = latest;
  $('insSum').innerHTML = (t.n
    ? `Last 12 months: insiders <b class="up">bought ${kmb(y.bought)}</b> (${ppl(y.buyers)}) and <b class="down">sold ${kmb(y.sold)}</b>
       (${ppl(y.sellers)}), plus ${y.other} option exercises, grants, gifts and tax withholdings. Over 2 years: ${t.n} filings,
       bought ${kmb(t.bought)}, sold ${kmb(t.sold)}.
       <span class="faint">Sales are common and say little (taxes, planned sales, diversifying); open-market buys are the rarer event.</span>`
    : 'No insider transactions filed in the last 2 years.')
    + `<div class="ins-win">${S.insAll ? `Showing all ${d.rows.length} filings from the last 2 years.`
        : latest && latest.length ? `No ${S.insKind === 'all' ? '' : INS_KIND.find(k => k[0] === S.insKind)[1].toLowerCase() + ' '}filings in the last ${TF_WORDS[days]} (the top bar), so these are the latest ${latest.length}, back to ${dayLabel(latest[latest.length - 1].filed.slice(0, 10))}.`
        : `Showing filings from the last ${TF_WORDS[days]} (the top bar): ${nWin} of ${d.rows.length} in 2 years.`}
       <button class="linkbtn" id="insAllBtn">${S.insAll ? `Follow the top bar (${TF_WORDS[days]})` : 'Show all 2 years'}</button></div>`
    + `<div class="note" style="margin-top:6px">Source: ${esc(d.source)}. ${esc(d.note)}</div>`;
  $('insAllBtn').onclick = () => { S.insAll = !S.insAll; drawInsider(); };
  $('insB').innerHTML = rows.map(r => `<tr><td class="num" data-v="${Date.parse(r.filed)}">${dayLabel(r.filed.slice(0, 10))}</td><td>${esc(r.insider)}</td>
    <td class="faint">${esc(r.title)}</td>
    <td>${r.side === 'other' ? `<span class="tag">${esc(r.type)}</span>` : `<span class="chg ${r.side === 'buy' ? 'up' : 'down'}">${esc(r.type)}</span>`}</td>
    <td class="r num" data-v="${r.price ?? ''}">${r.price ? money(r.price) : '—'}</td>
    <td class="r num" data-v="${r.qty ?? ''}">${r.qty == null ? '—' : Math.round(r.qty).toLocaleString()}</td>
    <td class="r num" data-v="${r.value ?? ''}">${r.value ? kmb(r.value) : '—'}</td>
    <td class="r num" data-v="${r.owned ?? ''}">${r.owned == null ? '—' : Math.round(r.owned).toLocaleString()}${r.dOwn ? ` <span class="${/^-/.test(r.dOwn) ? 'down' : 'up'}">${esc(r.dOwn)}</span>` : ''}</td></tr>`).join('')
    || `<tr><td colspan="8" class="empty">No ${S.insKind === 'all' ? '' : INS_KIND.find(k => k[0] === S.insKind)[1].toLowerCase() + ' '}filings
        in the last 2 years.</td></tr>`;
  const tb = $('insTS'); if (!tb._s) { sortable(tb); tb._s = 1; }       // click a column title to sort
}

async function loadReact() {
  try { S.react = await api('/api/earnreact/' + encodeURIComponent(SYM)); }
  catch (e) { S.react = {error: e.message}; }
  drawReact();
}

// ---------------------------------------------------------------- before and after earnings, day by day
const DAYS = ['start', '−7', '−6', '−5', '−4', '−3', '−2', '−1', 'News', '+1', '+2', '+3', '+4', '+5', '+6', '+7'];
const dayWords = i => i === 0 ? 'Start: the close 8 trading days before the news'
  : i < 8 ? `${8 - i} trading day${i === 7 ? '' : 's'} before the news${i === 7 ? ' (last close before it)' : ''}`
  : i === 8 ? 'First close after the news' : `${i - 8} trading day${i === 9 ? '' : 's'} after the reaction`;
const sp = v => v == null ? '—' : (v >= 0 ? '+' : '−') + Math.abs(v * 100).toFixed(1) + '%';
S.pathMode = localStorageGet('pathMode') || 'raw';

function niceStep(x) { const p = Math.pow(10, Math.floor(Math.log10(x))); const f = x / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * p; }

// One line per series over the 16 points (start, 7 days before, news, 7 days after); hover shows every series' value.
function pathChart(box, series) {
  const el = box.querySelector('.plot'), tip = box.querySelector('.tip');
  const W = Math.max(260, el.clientWidth), H = 220, M = {l: 48, r: 96, t: 16, b: 26}, N = DAYS.length;
  const vals = series.flatMap(x => x.values).filter(v => v != null);
  if (!vals.length) { el.innerHTML = '<div class="empty">Not enough reports.</div>'; return; }
  let lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  const pad = (hi - lo || 0.01) * 0.1; lo -= pad; hi += pad;
  const step = niceStep((hi - lo) / 4);
  const X = i => M.l + i * (W - M.l - M.r) / (N - 1), Y = v => M.t + (hi - v) / (hi - lo) * (H - M.t - M.b);
  let g = '';
  for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-12; t += step) {
    const z = Math.abs(t) < step / 1000;
    g += `<line x1="${M.l}" x2="${W - M.r}" y1="${Y(t)}" y2="${Y(t)}" style="stroke:var(${z ? '--line2' : '--line'})" stroke-width="1"/>`
      + `<text x="${M.l - 6}" y="${Y(t) + 4}" text-anchor="end" font-size="11" style="fill:var(--muted)">${z ? '0%' : sp(t)}</text>`;
  }
  const nx = (X(7) + X(8)) / 2;
  g += `<line x1="${nx}" x2="${nx}" y1="${M.t - 6}" y2="${H - M.b}" style="stroke:var(--faint)" stroke-dasharray="3 3"/>`
    + `<text x="${nx}" y="${M.t - 8}" text-anchor="middle" font-size="10.5" style="fill:var(--muted)">earnings news</text>`;
  const every = W < 520 ? 2 : 1;
  DAYS.forEach((d, i) => {
    if (i % every === 0 || i === 8) g += `<text x="${X(i)}" y="${H - 8}" text-anchor="middle" font-size="10.5" style="fill:var(--muted)">${d}</text>`;
  });
  const ends = [];
  series.forEach(x => {
    let dpath = '', pen = false;
    x.values.forEach((v, i) => {
      if (v == null) { pen = false; return; }
      dpath += `${pen ? 'L' : 'M'}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`; pen = true;
    });
    g += `<path d="${dpath}" fill="none" style="stroke:${x.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
    const li = x.values.map((v, i) => v == null ? -1 : i).filter(i => i >= 0).pop();
    if (li != null) ends.push({x, i: li, y: Y(x.values[li])});
  });
  ends.sort((a, b) => a.y - b.y);
  for (let k = 1; k < ends.length; k++) if (ends[k].y - ends[k - 1].y < 14) ends[k].y = ends[k - 1].y + 14;   // keep end labels apart
  ends.forEach(e => {
    g += `<circle cx="${X(e.i)}" cy="${Y(e.x.values[e.i])}" r="3" style="fill:${e.x.color}"/>`
      + `<text x="${X(e.i) + 7}" y="${e.y + 4}" font-size="11.5" style="fill:var(--ink)">${esc(e.x.name.replace(/ \(.*/, ''))} ${sp(e.x.values[e.i])}</text>`;
  });
  g += `<line class="xh" x1="0" x2="0" y1="${M.t}" y2="${H - M.b}" style="stroke:var(--muted);display:none" stroke-width="1"/>`
    + series.map((x, k) => `<circle class="hd" data-k="${k}" r="4.5" style="fill:${x.color};stroke:var(--panel2);display:none" stroke-width="2"/>`).join('')
    + `<rect x="${M.l - 10}" y="0" width="${W - M.l - M.r + 20}" height="${H}" fill="transparent"/>`;
  el.innerHTML = `<svg width="${W}" height="${H}" role="img" aria-label="${esc(series.map(x => x.name).join(' vs '))}, day by day around earnings">${g}</svg>`;
  const svg = el.querySelector('svg'), xh = svg.querySelector('.xh');
  const move = ev => {
    const r = svg.getBoundingClientRect();
    const i = Math.max(0, Math.min(N - 1, Math.round((ev.clientX - r.left - M.l) / ((W - M.l - M.r) / (N - 1)))));
    xh.setAttribute('x1', X(i)); xh.setAttribute('x2', X(i)); xh.style.display = '';
    svg.querySelectorAll('.hd').forEach(c => {
      const v = series[+c.dataset.k].values[i];
      if (v == null) { c.style.display = 'none'; return; }
      c.setAttribute('cx', X(i)); c.setAttribute('cy', Y(v)); c.style.display = '';
    });
    tip.innerHTML = `<b>${dayWords(i)}</b>` + series.map(x => `<div><i style="display:inline-block;width:10px;height:2px;background:${x.color};`
      + `vertical-align:middle;margin-right:6px"></i>${esc(x.name)}: <b style="display:inline">${sp(x.values[i])}</b></div>`).join('');
    tip.style.display = 'block';
    const bx = box.getBoundingClientRect(), tw = tip.offsetWidth;
    let left = ev.clientX - bx.left + 14;
    if (left + tw > bx.width - 4) left = ev.clientX - bx.left - tw - 14;
    tip.style.left = left + 'px'; tip.style.top = (ev.clientY - bx.top - 10) + 'px';
  };
  const leave = () => { xh.style.display = 'none'; svg.querySelectorAll('.hd').forEach(c => c.style.display = 'none'); tip.style.display = 'none'; };
  svg.addEventListener('mousemove', move);
  svg.addEventListener('mouseleave', leave);
  svg.addEventListener('touchstart', ev => move(ev.touches[0]), {passive: true});
}

function drawReact() {
  const r = S.react; if (!r) return;
  const clear = () => { $('reactT').innerHTML = ''; $('reactNote').innerHTML = ''; };
  if (r.error) { clear(); $('react').innerHTML = `<span class="err">Couldn't load past earnings reports: ${esc(r.error)}</span>`; return; }
  if (r.fund) { clear(); $('react').innerHTML = '<span class="muted">Funds have no earnings reports.</span>'; return; }
  const s = r.summary, n = r.next, P = r.pooled, by = r.by_result || [], X = S.pathMode === 'x';
  const cell = (a, x) => !a ? '<span class="faint">—</span>'
    : `${chg(a.avg)}<div class="why">${x ? `vs S&amp;P 500 ${pctTxt(x.avg)} · ` : ''}rose ${a.up} of ${a.n}</div>`;
  const head = (n ? `<b>Next report ${dayLabel(n.time.slice(0, 10))}</b> (${pd(n.time)}).` : '<b>No upcoming report date yet.</b>')
    + (r.next_em ? ` Options price <b>±${(r.next_em.em * 100).toFixed(1)}%</b> through ${dayLabel(r.next_em.expiry)}, report included.` : '')
    + (s ? ` On its last ${s.n} reports ${esc(r.sym)} rose ${s.up} times and fell ${s.down} on the news; the average reaction was`
      + ` <b>±${(s.avg_abs * 100).toFixed(1)}%</b> (largest ${pctTxt(s.max)} and ${pctTxt(s.min)}).` : '');
  const groups = by.length ? `<div style="overflow-x:auto;margin-top:10px"><table class="t"><thead><tr><th>${esc(r.sym)} when it…</th><th class="r">Reports</th>
      <th class="r">7 days before</th><th class="r">Reaction</th><th class="r">7 days after</th></tr></thead><tbody>
      ${by.map(g => `<tr><td><span class="chg ${g.result === 'beat' ? 'up' : g.result === 'missed' ? 'down' : ''}">${g.result === 'beat' ? 'Beat' : g.result === 'missed' ? 'Missed' : 'In line'}</span>
        <div class="why">the analysts' estimate</div></td><td class="r num">${g.n}<div class="why">since ${g.first.slice(0, 4)}</div></td>
        <td class="r">${cell(g.pre, g.pre_x)}</td><td class="r">${cell(g.move, g.move_x)}</td><td class="r">${cell(g.post, g.post_x)}</td></tr>`).join('')}
      </tbody></table></div>` : '';
  const T = r.tell;
  const tell = T ? `<div class="note" style="margin-top:8px"><b>Is ${esc(r.sym)}'s run-up a tell?</b> Against the S&amp;P 500 it averaged
      ${pctTxt(T.gap, 1)} ${T.gap >= 0 ? 'more' : 'less'} in the 7 days before its ${T.nb} beats than before its ${T.nm} misses.
      ${T.t != null && Math.abs(T.t) >= 2.5 ? `That gap is large for this many reports (t = ${T.t.toFixed(1)}), but one stock's past can still mislead; check the all-company chart.`
        : `With this few reports and moves this big, a gap like that turns up by chance (t = ${T.t == null ? '—' : T.t.toFixed(1)}; 2.5+ would be needed).`}</div>` : '';
  const RU = r.runup || [], ru = k => RU.find(g => g.group === k);
  const usable = ru('rose') && ru('fell') ? `<div class="note" style="margin-top:6px"><b>What you'd have known beforehand.</b>
      You see the run-up before the report, not the result. When ${esc(r.sym)} beat the S&amp;P 500 in the 7 days before (${ru('rose').n} times),
      it went on to beat the estimate ${ru('rose').beats} times and the news moved it ${pctTxt(ru('rose').move)} on average (up ${ru('rose').up} of ${ru('rose').n}).
      When it lagged (${ru('fell').n} times): ${ru('fell').beats} beats, ${pctTxt(ru('fell').move)} on the news (up ${ru('fell').up} of ${ru('fell').n}).</div>` : '';
  const pick = res => by.find(g => g.result === res);
  const mine = [['beat', 'Beat', 'var(--s1)'], ['missed', 'Missed', 'var(--s2)']].filter(([k]) => pick(k))
    .map(([k, name, color]) => ({name: `${name} (${pick(k).n})`, color, values: pick(k)[X ? 'path_x' : 'path']}));
  const pp = P && P.path;
  const theirs = pp ? [['beat', 'Beat', 'var(--s1)'], ['miss', 'Missed', 'var(--s2)']].filter(([k]) => pp[k])
    .map(([k, name, color]) => ({name: `${name} (${pp[k].n.toLocaleString()})`, color, values: pp[k][X ? 'ex' : 'raw']})) : [];
  const chartBox = (id, title, sub, list) => `<div class="pchart" id="${id}"><h3>${title}</h3><div class="sub">${sub}</div>
      <div class="legend">${list.map(x => `<span><i style="background:${x.color}"></i>${esc(x.name)}</span>`).join('')}</div>
      <div class="plot"></div><div class="tip"></div></div>`;
  let pooled = '';
  if (P && P.leak && P.beat && P.miss) {
    const L = P.leak, fails = (P.rules || []).filter(x => !x.pass).length, all = (P.rules || []).length;
    pooled = `<div class="verdict" style="margin-top:12px"><b>Across ${P.companies.toLocaleString()} companies (${P.reports.toLocaleString()} reports, ${P.from.slice(0, 4)}–${P.to.slice(0, 4)}):</b>
      in the 7 days before a beat, stocks were ${pctTxt(P.beat.pre.ex, 2)} vs the average stock; before a miss, ${pctTxt(P.miss.pre.ex, 2)}.
      The gap of ${pctTxt(L.gap, 2)} is ${Math.abs(L.t) >= 2.5 ? 'consistent across months' : 'too small and too uneven to be a tell (t = ' + L.t.toFixed(1) + '; 2.5+ needed)'}.
      Companies beat ${pctTxt(P.shares.beat, 0).replace('+', '')} of the time, so a beat is what the market already expects.
      ${all ? `Trading on it (owning the days before reports, buying after a run-up or a sell-off into the news, or buying after a beat) ${fails === all ? `passed none of ${all} tests` : `passed ${all - fails} of ${all} tests`}.` : ''}</div>`;
  }
  const since = by.length ? by.map(g => g.first).sort()[0].slice(0, 4) : '';
  const charts = mine.length ? `<div style="display:flex;align-items:center;gap:10px;margin-top:14px;flex-wrap:wrap"><b>Day by day, on average</b>
      <span class="muted" style="font-size:12px">move from the close 8 trading days before the news</span><div style="flex:1"></div>
      <div class="seg" id="pathMode"><button data-m="raw" class="${X ? '' : 'on'}">Stock price</button><button data-m="x" class="${X ? 'on' : ''}">vs the market</button></div></div>
      <div class="paths one">${chartBox('pc1', esc(r.sym), `its ${by.reduce((a, g) => a + g.n, 0)} reports since ${since}`, mine)}</div>` : '';
  $('react').innerHTML = `<div>${head}</div>${groups}${tell}${usable}${charts}${pooled}`;
  if (mine.length) pathChart($('pc1'), mine);
  const pm = $('pathMode');
  if (pm) pm.onclick = e => { const b = e.target.closest('button'); if (!b) return; S.pathMode = b.dataset.m; localStorageSet('pathMode', S.pathMode); drawReact(); };

  const dcell = v => `<td class="d ${v == null ? 'faint' : v > 0 ? 'up' : v < 0 ? 'down' : ''}">${v == null ? '·' : sp(v)}</td>`;
  $('reactT').innerHTML = r.rows.length ? `<table class="t days" id="reactRows"><thead>
      <tr><th colspan="2"></th><th class="d" colspan="8" style="text-align:center">7 trading days before the news</th><th class="d news"></th>
        <th class="d" colspan="8" style="text-align:center">7 trading days after</th></tr>
      <tr><th>Report</th><th>Result</th>${DAYS.slice(1, 8).map(d => `<th class="d">${d}</th>`).join('')}<th class="d tot">Total</th>
        <th class="d news">Reaction</th>${DAYS.slice(9).map(d => `<th class="d">${d}</th>`).join('')}<th class="d tot">Total</th></tr></thead><tbody>
      ${r.rows.map(x => `<tr><td class="num" style="white-space:nowrap">${dayYear(x.date)}<div class="why">${esc(x.timing)}</div></td>
        <td>${x.result ? `<span class="chg ${x.result === 'beat' ? 'up' : x.result === 'missed' ? 'down' : ''}">${x.result}</span>`
          : x.listing ? '<span class="faint" title="The quarter came mostly before the stock listed, when the company had far fewer shares: its earnings per share can\'t be compared with the estimate">before listing</span>'
          : '<span class="faint">—</span>'}
          ${x.surprise == null ? '' : `<div class="why">${pctTxt(x.surprise / 100)}</div>`}</td>
        ${(x.before || []).map(dcell).join('')}<td class="d tot">${x.pre == null ? '—' : chg(x.pre)}</td>
        <td class="d news">${chg(x.move)}</td>${(x.after || []).map(dcell).join('')}
        <td class="d tot">${x.post == null ? '<span class="faint">—</span>' : chg(x.post)}</td></tr>`).join('')}
      </tbody></table>` : '';
  $('reactNote').innerHTML = `<b>How this is measured.</b> The 7 trading days before = the 7 daily moves up to the last close before the news
    (for a report after the close that includes the report day itself). Reaction = that close to the first close after the news (reports before the open react
    the same day, after the close the next day). The 7 days after start from the reaction close; a dot means that day hasn't happened yet.
    “vs the market” takes off the S&amp;P 500's move (SPY) for this stock and the average liquid stock's move for all companies.
    With ${r.reports || r.rows.length} reports in all (${by.map(g => `${g.n} ${g.result}`).join(', ')}), one stock's averages swing a lot from a few quarters;
    the all-company chart is the reliable one. Report times and estimates from Yahoo; closes adjusted for splits.`;
}
let _rz;
window.addEventListener('resize', () => { clearTimeout(_rz); _rz = setTimeout(() => S.react && drawReact(), 200); });
window.addEventListener('themechange', () => S.react && drawReact());
const dayYear = isoDate => new Date(isoDate + 'T12:00:00-05:00').toLocaleDateString('en-US', {timeZone: 'America/New_York', month: 'short', day: 'numeric', year: 'numeric'});
const pd = iso => { const h = +iso.slice(11, 13); return h >= 16 ? 'after the close' : h > 0 && h < 12 ? 'before the open' : 'time not given'; };

// ---------------------------------------------------------------- BlackRock and other big holders (13F)
const shs = x => x == null ? '—' : x >= 1e9 ? (x / 1e9).toFixed(2) + 'B' : x >= 1e6 ? (x / 1e6).toFixed(1) + 'M'
  : x >= 1e3 ? (x / 1e3).toFixed(0) + 'K' : String(Math.round(x));
const pctN = (x, d = 1) => x == null ? '—' : (x * 100).toFixed(d) + '%';

// Big holders (2026-12-01): every institution in the
// latest quarter's 13F filings and every insider with a reported position, in one list, largest first.
S.holdKind = 'all';
async function loadHolders() {
  try { S.hold = await api('/api/holders/' + encodeURIComponent(SYM)); }
  catch (e) { $('holdSum').innerHTML = `<span class="err">Couldn't load holder data: ${esc(e.message)}</span>`; return; }
  drawHolders();
}
// Insiders' Form 4 trades (the Insider trades card's 2 years, S.insd), merged into the holder list on 2026-12-01: each
// insider's latest transaction with its price per share, the average price of their open-market buys, and the insiders
// Yahoo's list leaves out (often the directors who bought).
const insKey = s => String(s || '').toLowerCase().replace(/[^a-z ]/g, '').replace(/\s+/g, ' ').trim();
const tDay = t => (/^\d{4}-\d\d-\d\d/.test(t.traded || '') ? t.traded : t.filed).slice(0, 10);
const ROLE_WORD = {Dir: 'Director', '10%': '10% owner', Pres: 'President', COB: 'Chair'};
function holdInsiders(d) {
  const f4 = new Map();
  for (const r of (S.insd && S.insd.rows) || []) {                  // newest filing first
    const k = insKey(r.insider); let p = f4.get(k);
    if (!p) f4.set(k, p = {last: r, buys: []});
    if (r.side === 'buy' && r.price > 0 && r.qty > 0) p.buys.push(r);
  }
  for (const p of f4.values()) {
    const q = p.buys.reduce((s, b) => s + b.qty, 0);
    p.avg = q ? p.buys.reduce((s, b) => s + b.price * b.qty, 0) / q : null;
  }
  const seen = new Set();
  const out = (d.insiders || []).map(r => {
    const k = insKey(r.name), p = f4.get(k); seen.add(k);
    const newer = p && (!r.date || tDay(p.last) >= r.date);         // Yahoo's "latest" skips tax withholding, so Form 4 is often newer
    return Object.assign({kind: 'insider'}, r, {f4: p, trade: newer ? p.last : null, date: newer ? tDay(p.last) : r.date});
  });
  for (const [k, p] of f4) if (!seen.has(k) && p.last.owned > 0)
    out.push({kind: 'insider', name: p.last.insider, role: String(p.last.title || 'Insider').split(/,\s*/).map(w => ROLE_WORD[w] || w).join(', '),
              shares: p.last.owned, pct: d.shares_out ? p.last.owned / d.shares_out : null, f4: p, trade: p.last, date: tDay(p.last)});
  return out;
}
function holdTrade(r) {
  const t = r.trade;
  if (!t) return `<span class="muted">${esc(r.last || '—')}</span>`;
  const cls = t.side === 'buy' ? 'up' : t.side === 'sale' ? 'down' : 'muted', n = Math.round(t.qty || 0).toLocaleString();
  return `<span class="${cls}">${esc(t.type)}</span> <span class="num">${t.price > 0 ? `${n} at ${money(t.price)}` : `${n} shares`}</span>`;
}
function holdBuy(r, px) {
  const p = r.f4;
  if (!p || p.avg == null) return `<td class="r col-buy" data-v="-1" data-tip-h="Bought at" data-tip="${esc(S.insd
    ? 'No open-market purchases in the last 2 years of Form 4 filings. Most insiders get their shares from grants, awards or option exercises.'
    : 'Loading their Form 4 filings…')}"><span class="faint">—</span></td>`;
  const ch = px ? px / p.avg - 1 : null, nb = p.buys.length;
  const list = p.buys.map(b => `${Math.round(b.qty).toLocaleString()} shares at ${money(b.price)} on ${dayYear(tDay(b))}`).join('; ');
  return `<td class="r col-buy num" data-v="${p.avg}" data-tip-h="${nb} open-market ${nb === 1 ? 'buy' : 'buys'}, last 2 years" data-tip="${esc(list)}.">`
    + `${money(p.avg)}${ch == null ? '' : ` <span class="${ch >= 0 ? 'up' : 'down'}">${pctTxt(ch, 1)}</span>`}</td>`;
}
function drawHolders() {
  const d = S.hold; if (!d) return;
  const inst = (d.rows || []).map(r => Object.assign({kind: 'inst'}, r));
  const ins = holdInsiders(d);
  const all = inst.concat(ins).sort((x, y) => (y.shares || 0) - (x.shares || 0));
  const A = d.active || {}, h = k => A[k] && A[k].holders != null ? A[k].holders.toLocaleString() : '—';
  $('holdSub').textContent = (d.as_of ? `Institutions on ${dayYear(d.as_of)} from 13F filings (filed up to 45 days after the quarter ends)` : 'Institutions from 13F filings')
    + ' · insiders from their latest Form 4';
  const own = [];
  if (d.inst_pct) own.push(`institutions own <b>${pctN(d.inst_pct)}</b> of ${esc(d.sym)} (${d.top ? `the ${inst.length} largest are listed` : `${inst.length.toLocaleString()} holders`})`);
  if (d.insiders_pct != null) own.push(`insiders <b>${pctN(d.insiders_pct)}</b>`);
  $('holdSum').innerHTML = !all.length ? '<span class="muted">No holder data for this symbol.</span>'
    : (own.length ? own.join(', ').replace(/^./, ch => ch.toUpperCase()) + '.' : '')
      + (A['Increased Positions'] ? ` Last quarter ${h('Increased Positions')} institutions added shares, ${h('Decreased Positions')} cut,
         ${h('New Positions')} bought for the first time and ${h('Sold Out Positions')} sold out.` : '');
  $('holdKind').innerHTML = [['all', 'All', all.length], ['inst', 'Institutions', inst.length], ['insider', 'Insiders', ins.length]]
    .map(([k, l, n]) => `<button data-k="${k}" class="${k === S.holdKind ? 'on' : ''}">${l} <span class="faint">${n.toLocaleString()}</span></button>`).join('');
  const q = ($('holdQ').value || '').trim().toLowerCase(), px = livePx() || (S.info && S.info.price) || null;
  S.holdPx = px;
  const rows = all.filter(r => (S.holdKind === 'all' || r.kind === S.holdKind) && (!q || r.name.toLowerCase().includes(q)));
  const tb = $('holdT'), insView = S.holdKind === 'insider';
  tb.classList.toggle('ins-view', insView);                         // "Bought at" shows in the Insiders view only
  const chTh = tb.tHead.rows[0].cells[6], chWant = insView ? 'Latest trade' : 'Change';
  if (chTh && chTh.textContent.trim() !== chWant) chTh.innerHTML = tipSpan(chWant, TIPS['holdT:' + chWant]);
  $('holdB').innerHTML = rows.map(r => `<tr><td>${esc(r.name)}</td><td class="muted">${r.kind === 'inst' ? 'Institution' : esc(r.role || 'Insider')}</td>
      <td class="r num" data-v="${r.shares ?? ''}">${shs(r.shares)}</td>
      <td class="r num" data-v="${r.pct ?? ''}">${r.pct == null ? '—' : pctN(r.pct, 2)}</td>
      <td class="r num" data-v="${r.shares && px ? r.shares * px : ''}">${r.shares && px ? kmb(r.shares * px) : '—'}</td>
      ${r.kind === 'inst' ? '<td class="r col-buy" data-v=""></td>' : holdBuy(r, px)}
      <td class="r" data-v="${r.kind === 'inst' ? (r.chg ?? '') : ''}">${r.kind === 'inst'
        ? `<span class="num ${r.chg > 0 ? 'up' : r.chg < 0 ? 'down' : 'muted'}">${r.chg > 0 ? '+' : r.chg < 0 ? '−' : ''}${shs(Math.abs(r.chg || 0))}</span><span class="faint num"> (${pctTxt(r.chg_pct, 1)})</span>`
        : holdTrade(r)}</td>
      <td class="r num" data-v="${r.date ? Date.parse(r.date) : ''}">${r.date ? dayYear(r.date) : '—'}</td></tr>`).join('')
    || `<tr><td colspan="8" class="empty">${all.length ? 'No holder matches.' : 'No holder data.'}</td></tr>`;
  if (!tb._s) { sortable(tb); tb._s = 1; }
  $('holdNote').innerHTML = `${d.note ? `<b>${esc(d.note)}</b> ` : ''}Institutions: ${d.top ? 'the largest fund managers' : 'every fund manager that filed a 13F for the latest quarter'}, with ${d.top ? 'their positions' : 'its position'} at the quarter's end (${d.top ? 'Yahoo Finance' : 'Nasdaq'}).
    Insiders: officers, directors and owners of 10% or more, with the shares they reported holding directly and indirectly (Yahoo Finance),
    plus anyone else with a Form 4 filing in the last 2 years, with the shares they owned after it. Each insider's latest trade with its price,
    and the average price of their open-market buys, come from those Form 4 filings (OpenInsider).
    % of company uses ${shs(d.shares_out)} shares outstanding.${d.stale ? ` ${d.stale.toLocaleString()} managers whose newest filing is from an
    earlier quarter (often renamed or merged firms) are left out.` : ''}`;
}
$('holdKind').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.holdKind = b.dataset.k; drawHolders(); };
$('holdQ').oninput = () => drawHolders();

async function loadSignal() {
  try {
    const d = await api('/api/signal/' + encodeURIComponent(SYM));
    $('sigCard').hidden = d.kind === 'none';              // shown only where a tested rule applies (2026-12-01)
    if (d.kind === 'none') return;
    $('sig').innerHTML = d.kind === 'tested' ? bouncePanel(d) : btcPanel(d, SYM);
    if (d.kind === 'btc') $('sigSub').textContent = `${SYM} holds Bitcoin, so the Bitcoin 50-day rule applies (checked on Bitcoin's own price)`;
    clearTimeout(S.sigT);
    if (d.kind === 'tested' && d.market_open) S.sigT = setTimeout(loadSignal, 60000);
  } catch (e) { $('sig').innerHTML = `<div class="err">Couldn't load a signal: ${esc(e.message)}</div>`; }
}

// ---------------------------------------------------------------- what the company does (2026-11-27)
async function loadAbout() {
  let p;
  try { p = await api('/api/profile/' + encodeURIComponent(SYM)); } catch (e) { $('about').innerHTML = ''; return; }
  const what = p.kind === 'fund' ? (p.category ? 'Fund · ' + p.category : 'Fund') : [p.sector, p.industry].filter(Boolean).join(' · ');
  const facts = [what, p.hq, p.employees ? Number(p.employees).toLocaleString() + ' employees' : null].filter(Boolean);
  const site = p.website ? `<a class="chip" href="${esc(p.website)}" target="_blank" rel="noopener">${esc(p.website.replace(/^https?:\/\/(www\.)?/, '').replace(/\/$/, ''))} ↗</a>` : '';
  const more = p.full && p.full.length > (p.about || '').length + 30;
  $('about').innerHTML = `<div class="about-t">${esc(p.about || '')}</div>
    <div class="about-f">${facts.map(f => `<span class="chip">${esc(f)}</span>`).join('')}${site}
      ${more ? '<button class="linkbtn" id="aboutMore">Full description</button>' : ''}</div>
    <div class="about-full" id="aboutFull" hidden>${esc(p.full || '')}<div class="faint" style="margin-top:4px">Source: ${esc(p.source)}</div></div>`;
  const b = $('aboutMore');
  if (b) b.onclick = () => { const f = $('aboutFull'); f.hidden = !f.hidden; b.textContent = f.hidden ? 'Full description' : 'Hide description'; };
}

// ---------------------------------------------------------------- Wall Street analysts (2026-11-27)
const RATINGS = [['strongBuy', 'Strong buy', 'var(--up)'], ['buy', 'Buy', 'color-mix(in srgb, var(--up) 50%, transparent)'],
  ['hold', 'Hold', 'var(--faint)'], ['sell', 'Sell', 'color-mix(in srgb, var(--down) 50%, transparent)'], ['strongSell', 'Strong sell', 'var(--down)']];
function ratingBar(r) {
  const tot = RATINGS.reduce((a, [k]) => a + (r[k] || 0), 0);
  if (!tot) return '<div class="s">No ratings</div>';
  return `<div class="rbar">${RATINGS.map(([k, l, c]) => r[k] ? `<i style="flex:${r[k]};background:${c}" title="${l}: ${r[k]}"></i>` : '').join('')}</div>
    <div class="rleg">${RATINGS.map(([k, l, c]) => `<span><i style="background:${c}"></i>${l} <b>${r[k] || 0}</b></span>`).join('')}</div>`;
}
function targetBar(d) {
  const lo = Math.min(d.low, d.price), hi = Math.max(d.high, d.price), span = hi - lo || 1, at = x => ((x - lo) / span * 100).toFixed(1);
  return `<div class="tbar"><div class="tb-rng" style="left:${at(d.low)}%;width:${(at(d.high) - at(d.low)).toFixed(1)}%"></div>
      <i class="tb-px" style="left:${at(d.price)}%" title="Price now ${money(d.price)}"></i>
      <i class="tb-mean" style="left:${at(d.mean)}%" title="Average target ${money(d.mean)}"></i></div>
    <div class="tb-leg"><span>Lowest target ${money(d.low)}</span><span><i class="dotpx"></i>Price now ${money(d.price)}</span>
      <span><i class="dotmean"></i>Average target ${money(d.mean)}</span><span>Highest target ${money(d.high)}</span></div>`;
}
const ratingWord = d => (d.rating && d.rating.split(' - ')[1])
  || (d.key && d.key !== 'none' ? d.key.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()) : '—');
// When Yahoo gives no average rating (its key is "none", as for QBTS), it is worked out from this month's ratings
// on the same 1-5 scale and Yahoo's labels (2026-12-07).
function countRating(r) {
  const w = {strongBuy: 1, buy: 2, hold: 3, sell: 4, strongSell: 5}, n = Object.keys(w).reduce((a, k) => a + (r[k] || 0), 0);
  if (!n) return null;
  const s = Object.keys(w).reduce((a, k) => a + w[k] * (r[k] || 0), 0) / n;
  return {score: s, n, word: s < 1.5 ? 'Strong Buy' : s < 2.5 ? 'Buy' : s < 3.5 ? 'Hold' : s < 4.5 ? 'Sell' : 'Strong Sell'};
}
const usd = (x, cur) => x == null ? '—' : (x < 0 ? '−' : '') + (cur && cur !== 'USD' ? cur + ' ' : '$') + Math.abs(x).toFixed(2);
const inCur = (txt, cur) => cur && cur !== 'USD' ? txt.replace('$', cur + ' ') : txt;
function callCell(c) {
  const cls = c.action === 'Upgrade' ? 'up' : c.action === 'Downgrade' ? 'down' : 'muted';
  return `<span class="call ${cls}">${esc(c.action)}</span>`;
}

async function loadAnalysts() {
  let d;
  try { d = await api('/api/analysts/' + encodeURIComponent(SYM)); }
  catch (e) { $('an').innerHTML = `<div class="err">Couldn't load analyst data: ${esc(e.message)}</div>`; return; }
  if (d.fund) {
    $('an').innerHTML = `<div class="note">Wall Street analysts cover companies, not funds.${d.underlying
      ? ` This fund follows <a href="${stockHref(d.underlying)}"><b>${esc(d.underlying)}</b></a>; that page shows its analysts.` : ''}</div>`;
    return;
  }
  const up = x => (x && d.price ? x / d.price - 1 : null), parts = [];
  const R = (d.ratings || []).find(r => r.period === '0m') || (d.ratings || [])[0] || {};
  const own = !d.score && ratingWord(d) === '—' ? countRating(R) : null;   // no Yahoo average: from this month's counts
  if (d.mean && d.price) {
    const u = up(d.mean);
    parts.push(`<div class="odds-top">
      <div class="tile"><div class="l">Average 12-month target</div><div class="big num">${money(d.mean)}</div>
        <div class="s"><b class="${u >= 0 ? 'up' : 'down'}">${pctTxt(u)}</b> from ${money(d.price)} now · median ${money(d.median)}</div></div>
      <div class="tile"><div class="l">Range of targets</div><div class="big num" style="font-size:21px">${money(d.low)} – ${money(d.high)}</div>
        <div class="s">${d.n || '—'} analysts with a target</div></div>
      <div class="tile"><div class="l">Average rating</div><div class="big" style="font-size:21px">${esc(own ? own.word : ratingWord(d))}</div>
        <div class="s">${d.score ? d.score.toFixed(1) + ' on a scale of 1 (strong buy) to 5 (strong sell)'
          : own ? `${own.score.toFixed(1)} on a scale of 1 (strong buy) to 5 (strong sell), from this month's ${own.n} ratings: Yahoo gives no average` : ''}</div></div>
      <div class="tile"><div class="l">Ratings this month</div>${ratingBar(R)}</div></div>${targetBar(d)}`);
  } else parts.push('<div class="note">Yahoo Finance has no analyst price targets for this stock.</div>');

  const rc = d.record;
  if (rc && rc.n >= 5) {
    parts.push(`<div class="verdict"><b>How past targets on ${esc(SYM)} turned out.</b> ${rc.n.toLocaleString()} price targets from ${rc.firms} firms,
      set between ${dayYear(rc.from)} and ${dayYear(rc.to)}, each checked a year later: the stock reached the target at some point within
      12 months <b>${pctN(rc.hit, 0)}</b> of the time, and was past it at the 12-month mark ${pctN(rc.ended_past, 0)} of the time. The typical
      target was ${pctTxt(rc.implied_med, 0)} from the price on the day it was set; the typical actual move over the next 12 months was
      <b>${pctTxt(rc.actual_med, 0)}</b>.
      <details><summary>Year by year</summary><table class="t" style="margin-top:6px"><thead><tr><th>Year set</th><th class="r">Targets</th>
        <th class="r">Typical target vs price</th><th class="r">Typical move, next 12 months</th><th class="r">Reached within 12 months</th></tr></thead><tbody>
        ${rc.by_year.map(y => `<tr><td>${y.year}</td><td class="r num">${y.n}</td><td class="r">${pctTxt(y.implied, 0)}</td>
          <td class="r">${chg(y.actual, 0)}</td><td class="r num">${pctN(y.hit, 0)}</td></tr>`).join('')}</tbody></table></details></div>`);
  }

  const eps = d.eps || [], rev = d.revenue || [], PE = d.period_end || {};
  const monYr = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', year: 'numeric'});
  const perDates = p => !PE[p] ? '' : (p.endsWith('q') ? 'quarter ending ' : 'year ending ') + monYr(PE[p])
    + (p === '0q' && d.next_report ? '<br>reported ' + dayLabel(d.next_report) : '');            // dates for each period (2026-12-01)
  const est = ['0q', '+1q', '0y', '+1y'].map(p => {
    const e = eps.find(x => x.period === p) || {}, r = rev.find(x => x.period === p) || {};
    if (e.avg == null && r.avg == null) return '';
    return `<tr><td>${esc(e.label || r.label || p)}${perDates(p) ? `<div class="rng per">${perDates(p)}</div>` : ''}</td>
      <td class="r num">${usd(e.avg, e.currency)}<div class="rng">${e.low != null ? usd(e.low, e.currency) + ' – ' + usd(e.high, e.currency) : ''}</div></td>
      <td class="r num">${usd(e.yearAgoEps, e.currency)}</td><td class="r">${e.growth != null ? chg(e.growth, 0) : '—'}</td>
      <td class="r num">${r.avg != null ? inCur(compact(r.avg), r.currency) : '—'}<div class="rng">${r.low != null ? inCur(compact(r.low), r.currency) + ' – ' + inCur(compact(r.high), r.currency) : ''}</div></td>
      <td class="r">${r.growth != null ? chg(r.growth, 0) : '—'}</td><td class="r num">${e.numberOfAnalysts ?? r.numberOfAnalysts ?? '—'}</td></tr>`;
  }).join('');
  const tr = (d.eps_trend || []).find(x => x.period === '0y');
  const trend = tr && tr.current && tr['90daysAgo'] ? `<div class="note" style="margin-top:8px">Analysts' estimate of this fiscal year's earnings
    per share${PE['0y'] ? ` (the year ending ${monYr(PE['0y'])})` : ''}: <b>${usd(tr.current, tr.currency)}</b> now, ${usd(tr['30daysAgo'], tr.currency)} a month ago and ${usd(tr['90daysAgo'], tr.currency)} three months ago
    (${pctTxt(tr.current / tr['90daysAgo'] - 1, 0)}).</div>` : '';
  const calls = (d.calls || []).slice(0, 12).map(c => `<tr><td class="num">${dayYear(c.date)}</td><td>${c.url ? `<a class="link" href="${esc(c.url)}" target="_blank" rel="noopener" title="${esc(c.headline || '')}">${esc(c.firm)}</a>` : esc(c.firm || '')}</td><td>${callCell(c)}</td>
      <td>${c.from && c.from !== c.to ? `<span class="faint">${esc(c.from)} →</span> ` : ''}${esc(c.to || '')}</td>
      <td class="r num">${c.prior && c.prior !== c.target ? `<span class="faint">${money(c.prior)} →</span> ` : ''}${c.target ? `<span class="${c.pt_action === 'Raises' ? 'up' : c.pt_action === 'Lowers' ? 'down' : ''}">${money(c.target)}</span>` : '—'}</td></tr>`).join('');
  const fromNews = (d.calls || []).filter(c => c.src === 'news').length, split = (d.calls || []).slice(0, 12).some(c => c.split);
  const oldList = d.yahoo_last && (fromNews || Date.now() - Date.parse(d.yahoo_last) > 21 * 864e5);
  parts.push(`<div class="grid2 an-grid">
    <div><h3 class="sub-h">What analysts expect the company to earn</h3>${est ? `<div class="tw"><table class="t"><thead><tr><th>Period</th>
      <th class="r">Earnings / share</th><th class="r">Year before</th><th class="r">${tipSpan('Growth', 'Earnings per share: the estimate against the same period a year earlier.')}</th><th class="r">Revenue</th><th class="r">${tipSpan('Growth', 'Revenue: the estimate against the same period a year earlier.')}</th>
      <th class="r">Analysts</th></tr></thead><tbody>${est}</tbody></table></div>${trend}` : '<div class="note">No estimates.</div>'}</div>
    <div><h3 class="sub-h">Latest calls by firm</h3>${calls ? `<div class="tw"><table class="t"><thead><tr><th>Date</th><th>Firm</th><th>Call</th>
      <th>Rating</th><th class="r">Target</th></tr></thead><tbody>${calls}</tbody></table></div>` : '<div class="note">No recent calls.</div>'}
      ${oldList ? `<div class="note" style="margin-top:8px">Yahoo's list of single calls has nothing newer than ${dayYear(d.yahoo_last)}. ${fromNews
        ? 'Newer ones are read from headlines (the linked firms)' : 'Newer ones are looked for in headlines, and none was found'}: headlines have about one call in four and half of the
        upgrades and downgrades. The averages above are Yahoo's and include changes that aren't listed here.${split ? ' Targets from before a stock split are divided by it.' : ''}</div>` : ''}</div></div>`);

  const fc = d.forecasts || [];
  parts.push(`<h3 class="sub-h">The company's own forecasts and results</h3>` + (fc.length
    ? fc.map(f => `<div class="fc-i"><div class="time">${when(f.time)}</div><div><span class="tag">${f.kind === 'forecast' ? 'Forecast' : 'Results'}</span>
        <a href="${esc(f.url)}" target="_blank" rel="noopener">${esc(f.headline)}</a>${f.summary ? `<div class="note">${esc(f.summary)}</div>` : ''}</div></div>`).join('')
    : `<div class="note">No headlines with a company forecast or results since ${dayYear(d.news_from)}.</div>`));
  parts.push(`<div class="note" style="margin-top:12px">Targets and ratings are analysts' opinions about the next 12 months, shown as information:
    this dashboard hasn't tested them as a buy/sell signal, and the record above is for ${esc(SYM)} alone (a stock that rose a lot makes past targets look
    too low; one that fell makes them look too high). Sources: Yahoo Finance (targets, ratings, estimates, each firm's older calls), headlines via Alpaca (newer calls), Alpaca's split-adjusted
    prices (the record), headlines from Alpaca's feed since ${dayYear(d.news_from)} (company forecasts). Averages checked ${when(d.updated)} ET, headlines every 10 minutes.
    Other sites can show different figures: they count different analysts (with a target or with a rating, this month or the last three),
    read them on different days, and label the average their own way. Here "Strong Buy" means Yahoo's average score is under 1.5; some sites
    say "Strong Buy" whenever most ratings are buys. Yahoo's average rating and its monthly counts come from different data sets, so they
    can disagree.</div>`);
  $('an').innerHTML = parts.join('');
}

// ---------------------------------------------------------------- market details, financials, earnings (2026-12-01)
// Like a broker's stock page: open, bid and ask with sizes, last sale, high, low, volume, 52 weeks and exchange;
// market cap, P/E, EPS, dividend and beta; and the last 8 reports' earnings per share and revenue against estimates.
const big = x => x == null || isNaN(x) ? '—' : Math.abs(x) >= 1e12 ? (x / 1e12).toFixed(2) + 'T' : Math.abs(x) >= 1e9 ? (x / 1e9).toFixed(2) + 'B'
  : Math.abs(x) >= 1e6 ? (x / 1e6).toFixed(2) + 'M' : Math.abs(x) >= 1e4 ? (x / 1e3).toFixed(1) + 'K' : Math.round(x).toLocaleString();
const livePx = () => (LQ.data[SYM] && LQ.data[SYM].p) || (S.q && S.q.last) || (S.det && S.det.last_close) || null;
const etTime = iso => iso ? new Date(iso).toLocaleTimeString('en-US', {timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit', second: '2-digit'}) : '—';
S.earnView = localStorageGet('earnView') || 'eps';
async function loadDetails() {
  try {
    S.det = await api('/api/details/' + encodeURIComponent(SYM));
    drawDetails();
    if (S.hold && !S.holdPx) drawHolders();                 // the holder values need a price
  } catch (e) { $('det').innerHTML = `<div class="empty err">Couldn't load market details: ${esc(e.message)}</div>`; }
}
// bid, ask and last sale: every 3 seconds while stocks trade (incl. pre-market and after hours) and the tab is open
let qTimer = null;
async function pollQuote() {
  clearTimeout(qTimer);
  if (!document.hidden) {
    try { S.q = await api('/api/quote/' + encodeURIComponent(SYM)); drawQuote(); } catch (e) {}
  }
  qTimer = setTimeout(pollQuote, S.q && ['open', 'pre', 'post'].includes(S.q.session) ? 3000 : 60000);   // IEX quotes only 4 am - 8 pm
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) pollQuote(); });

function drawDetails() {
  const d = S.det; if (!d) return;
  const f = d.fin || {};
  const row = (l, v, t, id) => `<div class="dt-r"><span>${t ? tipSpan(l, t) : esc(l)}</span><b${id ? ` id="${id}"` : ''}>${v}</b></div>`;
  $('detSub').textContent = (d.exchange ? d.exchange + ' · ' : '') + 'bid, ask and last sale live from IEX; the rest ~15 min delayed';
  const mkt = [
    row('Open', d.open != null ? money(d.open) : '—', d.today ? "Today's opening price" : "The market hasn't opened today yet"),
    row('Bid', '—', 'The highest price a buyer is offering on IEX right now, × shares', 'dBid'),
    row('Ask', '—', 'The lowest price a seller is asking on IEX right now, × shares', 'dAsk'),
    row('Last sale', '—', 'The latest trade on IEX, × shares', 'dLast'),
    row('High', d.high != null ? money(d.high) : '—', "Today's highest price so far"),
    row('Low', d.low != null ? money(d.low) : '—', "Today's lowest price so far"),
    row('Volume', d.volume != null ? big(d.volume) : '—', 'Shares traded today on all exchanges'),
    row('Average volume', big(d.avg_volume), 'Shares traded a day: the average of the last 30 sessions'),
    row('Previous close', money(d.prev_close), "The last official closing price before today's session."),
    row('52-week high', money(d.hi52), 'The highest price of the last 52 weeks.'),
    row('52-week low', money(d.lo52), 'The lowest price of the last 52 weeks.'),
    row('Exchange', esc(d.exchange || '—'), 'Where the stock is listed.'),
  ];
  const fin = d.fund ? [
    row('Fund family', esc(f.fundFamily || '—'), 'The company that runs the fund.'),
    row('Total assets', f.totalAssets ? '$' + big(f.totalAssets) : '—', 'Money invested in the fund'),
    row('Expense ratio', f.netExpenseRatio != null ? f.netExpenseRatio.toFixed(2) + '% a year' : '—', 'The yearly fee, taken out of the fund'),
    row('Yield', f.yield != null ? pctN(f.yield, 2) : '—', 'Distributions over the last 12 months ÷ the price'),
    row('Beta, 3 years', f.beta3Year != null ? f.beta3Year.toFixed(2) : '—', 'How much it moved with the S&P 500: 1.2 means about 1.2 times as much'),
  ] : [
    row('Market cap', '—', 'All shares outstanding, every class × the live price', 'dCap'),
    row('Shares outstanding', big(f.sharesOutstanding), 'All the shares the company has issued, of every class, held by everyone.'),
    row('P/E ratio', '—', "The live price ÷ the last 12 months' earnings per share", 'dPE'),
    row('Forward P/E', '—', "The live price ÷ analysts' estimate of earnings per share over the next 12 months", 'dFPE'),
    row('EPS, last 12 months', f.trailingEps != null ? (f.trailingEps < 0 ? '−$' : '$') + Math.abs(f.trailingEps).toFixed(2) : '—', 'Earnings per share'),
    row('Dividend yield', '—', 'The yearly dividend ÷ the live price', 'dDiv'),
    row('Beta', f.beta != null ? f.beta.toFixed(2) : '—', 'How much it moved with the S&P 500 over 5 years: 1.5 means about 1.5 times as much'),
    row('Revenue, last 12 months', f.totalRevenue ? inCur('$' + big(f.totalRevenue), f.financialCurrency) : '—', 'Total sales over the last four reported quarters.'),
    row('Profit margin', f.profitMargins != null ? pctN(f.profitMargins) : '—', 'Profit ÷ revenue over the last 12 months'),
  ];
  $('det').innerHTML = `<div class="dt-cols${d.fund ? ' fund' : ''}"><div><h3 class="sub-h dt-h">Market details</h3>${mkt.join('')}</div>
      <div><h3 class="sub-h dt-h">${d.fund ? 'Fund' : 'Financials'}</h3>${fin.join('')}</div>
      ${d.fund ? '' : '<div class="earn"><div class="earn-h"><h3 class="sub-h dt-h">Earnings</h3><div class="seg" id="earnV"></div></div><div id="earnC"></div></div>'}</div>
    <div class="note" id="dQt" style="margin-top:10px"></div>
    <div class="note" style="margin-top:4px">Sources: Alpaca (prices, volume, exchange) and Yahoo Finance (financials, estimates, revenue).${
      f.listed && Date.now() - Date.parse(f.listed) < 365 * 864e5 ? ` Listed ${dayYear(f.listed)}: the 12-month figures include quarters from before the listing, when the company had far fewer shares.` : ''}</div>`;
  drawQuote(); drawEarnings();
}
function drawQuote() {
  const d = S.det, q = S.q; if (!d || !$('dBid')) return;
  const sz = n => n ? ` <span class="faint">× ${n.toLocaleString()}</span>` : '';
  $('dBid').innerHTML = q && q.bid ? money(q.bid) + sz(q.bid_size) : '—';
  $('dAsk').innerHTML = q && q.ask ? money(q.ask) + sz(q.ask_size) : '—';
  $('dLast').innerHTML = q && q.last ? money(q.last) + sz(q.last_size) : '—';
  if (q) $('dQt').innerHTML = `Bid, ask and last sale are IEX's, one exchange, in real time: quote at ${etTime(q.quote_t)}, last sale at ${etTime(q.trade_t)} ET.`
    + (q.session !== 'open' ? ' <b>Outside 9:30 am – 4:00 pm the quote can be stale or far apart:</b> check your broker\'s live quote before ordering.'
      : q.bid && q.ask ? ` The gap between them: ${money(q.ask - q.bid)} (${pctN((q.ask - q.bid) / ((q.ask + q.bid) / 2), 2)}).` : '');
  if (!$('dCap')) return;
  const f = d.fin || {}, px = livePx();
  $('dCap').textContent = f.sharesOutstanding && px ? '$' + big(f.sharesOutstanding * px) : f.marketCap ? '$' + big(f.marketCap) : '—';
  $('dPE').textContent = f.trailingEps > 0 && px ? (px / f.trailingEps).toFixed(1) : f.trailingEps != null ? 'n/a: no profit' : '—';
  $('dFPE').textContent = f.forwardEps > 0 && px ? (px / f.forwardEps).toFixed(1) : '—';
  $('dDiv').textContent = f.dividendRate === undefined ? '—' : f.dividendRate && px ? pctN(f.dividendRate / px, 2) : 'none';
}
function drawEarnings() {
  const d = S.det, box = $('earnC'); if (!d || !box) return;
  $('earnV').innerHTML = [['eps', 'EPS'], ['rev', 'Revenue']].map(([k, l]) => `<button data-k="${k}" class="${S.earnView === k ? 'on' : ''}">${l}</button>`).join('');
  $('earnV').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.earnView = b.dataset.k; localStorageSet('earnView', S.earnView); drawEarnings(); };
  box.innerHTML = S.earnView === 'rev' ? revChart(d.revenue || {}) : epsChart(d.eps || []);
}
const monYY = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short'}) + " '" + iso.slice(2, 4);
function ticksFor(lo, hi, n = 4) { const st = niceStep((hi - lo) / n), out = []; for (let v = Math.ceil(lo / st) * st; v <= hi + 1e-9; v += st) out.push(+v.toFixed(10)); return out; }
const svgW = () => Math.round(Math.max(320, Math.min(900, ($('earnC') && $('earnC').clientWidth) || 560)));
function epsChart(rows) {
  if (!rows.length) return '<div class="empty">No earnings history for this stock.</div>';
  const W = svgW(), H = 230, pl = 52, pr = 10, pt = 14, pb = 42;
  const listed = S.det && S.det.fin && S.det.fin.listed;   // quarters mostly before the listing aren't compared (2026-12-06)
  const preWhy = `This quarter came mostly before the stock listed${listed ? ' on ' + dayYear(listed) : ''}. The company then had far fewer shares, so its earnings per share can't be compared with analysts' estimates, which use today's share count.`;
  const vals = rows.flatMap(r => [r.est, r.listing ? null : r.eps]).filter(v => v != null);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi - lo) * 0.2 || Math.abs(hi) * 0.2 || 0.1; lo -= pad; hi += pad;
  const n = rows.length, X = i => pl + (i + 0.5) * (W - pl - pr) / n, Y = v => pt + (hi - v) / (hi - lo) * (H - pt - pb);
  const usdT = v => (v < 0 ? '−$' : '$') + Math.abs(v).toFixed(2);
  let s = ticksFor(lo, hi).map(v => `<line x1="${pl}" x2="${W - pr}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="gl"/>
    <text x="${pl - 6}" y="${(Y(v) + 3.5).toFixed(1)}" text-anchor="end" class="ax">${usdT(v)}</text>`).join('');
  rows.forEach((r, i) => {
    const x = X(i).toFixed(1), next = r.eps == null;
    if (r.est != null) s += `<circle cx="${x}" cy="${Y(r.est).toFixed(1)}" r="6.5" class="e-est"><title>${next ? 'Next report' : 'Reported'} ${dayYear(r.date)}: estimate ${usdT(r.est)} a share</title></circle>`;
    if (!next && r.listing) {
      s += `<text x="${x}" y="${H - 24}" text-anchor="middle" class="ax">${monYY(r.date)}</text>
        <text x="${x}" y="${H - 9}" text-anchor="middle" class="ax faint">before listing<title>${esc(preWhy)}</title></text>`;
      return;
    }
    if (!next) {
      const beat = r.est == null || r.eps >= r.est;
      s += `<circle cx="${x}" cy="${Y(r.eps).toFixed(1)}" r="6.5" class="${beat ? 'e-up' : 'e-dn'}"><title>Reported ${dayYear(r.date)}: ${usdT(r.eps)} a share`
        + (r.est != null ? ` against the ${usdT(r.est)} estimate` : '') + (r.surprise != null ? ` (${r.surprise > 0 ? '+' : ''}${r.surprise.toFixed(1)}%)` : '') + '</title></circle>';
    }
    s += `<text x="${x}" y="${H - 24}" text-anchor="middle" class="ax">${monYY(r.date)}</text>`;
    s += next ? `<text x="${x}" y="${H - 9}" text-anchor="middle" class="ax acc">next: ${new Date(r.date + 'T12:00:00Z').toLocaleDateString('en-US', {timeZone: 'UTC', month: 'short', day: 'numeric'})}</text>`
      : r.surprise != null ? `<text x="${x}" y="${H - 9}" text-anchor="middle" class="ax ${r.surprise >= 0 ? 'upf' : 'dnf'}">${r.surprise > 0 ? '+' : ''}${r.surprise.toFixed(0)}%</text>` : '';
  });
  const done = rows.filter(r => r.eps != null && r.est != null && !r.listing), beat = done.filter(r => r.eps >= r.est).length;
  const preRows = rows.filter(r => r.eps != null && r.listing), pre = preRows.length;
  const preNote = pre ? `The ${preRows.map(r => monYY(r.date)).join(' and ')} report${pre > 1 ? 's are' : ' is'} left out: ${pre > 1 ? 'their quarters' : 'its quarter'} came mostly before the stock listed${listed ? ' on ' + dayYear(listed) : ''}, when the company had far fewer shares, so the earnings per share can't be compared with analysts' estimates. ` : '';
  return `<svg class="earnsvg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Earnings per share against estimates">${s}</svg>
    <div class="e-leg"><span><i class="lg-est"></i>Wall Street's estimate</span><span><i class="lg-up"></i>Actual: met or beat</span><span><i class="lg-dn"></i>Actual: missed</span></div>
    <div class="note">${done.length ? `Met or beat the estimate in <b>${beat} of the last ${done.length}</b> reports${pre ? ' since the listing' : ''}. ` : ''}${preNote}Labels are report months; the % under each is the surprise against the estimate.
      Estimates are Yahoo Finance's analyst consensus; other providers' can differ. None of the 6 earnings rules we tested passed (our research log).</div>`;
}
function revChart(r) {
  const q = r.q || [];
  if (!q.length) return '<div class="empty">Yahoo Finance gave no revenue history for this stock.</div>';
  const cur = ((S.det || {}).fin || {}).financialCurrency, kmb = v => inCur(window.kmb(v), cur);
  const items = q.map(x => ({l: monYY(x.period), v: x.rev, d: x.period}));
  if (r.next_est) items.push({l: 'next (est.)', v: r.next_est, est: 1});
  const W = svgW(), H = 230, pl = 62, pr = 10, pt = 20, pb = 42;
  const hi = Math.max(...items.map(x => x.v)) * 1.15, n = items.length, bw = Math.min(56, (W - pl - pr) / n * 0.55);
  const X = i => pl + (i + 0.5) * (W - pl - pr) / n, Y = v => pt + (hi - v) / hi * (H - pt - pb);
  let s = ticksFor(0, hi).map(v => `<line x1="${pl}" x2="${W - pr}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}" class="gl"/>
    <text x="${pl - 6}" y="${(Y(v) + 3.5).toFixed(1)}" text-anchor="end" class="ax">${kmb(v)}</text>`).join('');
  items.forEach((it, i) => {
    const x = X(i), y = Y(it.v), yoy = !it.est && i >= 4 ? it.v / items[i - 4].v - 1 : null;
    s += `<rect x="${(x - bw / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${(Y(0) - y).toFixed(1)}" rx="3" class="${it.est ? 'r-est' : 'r-act'}">
        <title>${it.est ? "Wall Street's estimate for the quarter reported next" : 'Quarter ended ' + dayYear(it.d)}: ${kmb(it.v)}</title></rect>
      <text x="${x.toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle" class="ax val">${kmb(it.v)}</text>
      <text x="${x.toFixed(1)}" y="${H - 24}" text-anchor="middle" class="ax${it.est ? ' acc' : ''}">${it.l}</text>
      ${yoy != null ? `<text x="${x.toFixed(1)}" y="${H - 9}" text-anchor="middle" class="ax ${yoy >= 0 ? 'upf' : 'dnf'}">${yoy >= 0 ? '+' : ''}${(yoy * 100).toFixed(0)}% y/y</text>` : ''}`;
  });
  return `<svg class="earnsvg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Revenue each quarter">${s}</svg>
    <div class="note">Revenue each quarter (labels are the months the quarters ended; y/y: against the same quarter a year before)${cur && cur !== 'USD' ? `, in ${esc(cur)}, the currency the company reports in` : ''}${r.next_est ? ", and Wall Street's average estimate for the quarter reported next (dashed)" : ''}. ${q.some(x => x.worked) ? `Yahoo's table doesn't have the quarter ended ${monYY(q.find(x => x.worked).period)} yet: it is the 12-month revenue less the three quarters before. ` : ''}Source: Yahoo Finance.</div>`;
}

// ---------------------------------------------------------------- watchlist panel beside the chart (2026-12-01)
const shortName = n => String(n || '').replace(/\s+(Common Stock|Ordinary Shares|Class [A-Z] (Common Stock|Ordinary Shares|Shares|Common Shares)|American Depositary Shares|Common Shares)\b.*$/i, '');
async function loadWl() {
  try {
    S.wlRows = await api('/api/watchlist/names');
    S.wl = S.wlRows.map(r => r.sym);
    drawWl();
    lqSet(S.wl, [], SYM); lqPoll();
  } catch (e) { $('wl').innerHTML = `<div class="empty err">Couldn't load your watchlist: ${esc(e.message)}</div>`; }
}
function drawWl() {
  const rows = S.wlRows || [];
  $('wlSub').textContent = rows.length ? `${rows.length} stocks · live prices` : '';
  $('wl').innerHTML = rows.length ? `<div class="wl-list">${rows.map(r => `<a class="wl-r${r.sym === SYM ? ' cur' : ''}" href="${stockHref(r.sym)}">
      <span class="wl-s"><b>${esc(symLabel(r.sym))}</b><span class="nm">${esc(shortName(r.name))}</span></span>
      <span class="wl-p"><span class="num" data-lp="${esc(r.sym)}">—</span><span data-lc="${esc(r.sym)}" data-nd="2"></span></span></a>`).join('')}</div>`
    : '<div class="empty">Your watchlist is empty: use ☆ Add to watchlist at the top of a stock page.</div>';
  lqApply($('wl'));
}

loadInfo();
loadNews();
loadTerm();
loadAbout();
loadAnalysts();
loadChart();
loadSignal();
loadInsider();
loadReact();
loadHolders();
loadDetails();
pollQuote();
loadWl();
