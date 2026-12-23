// Main dashboard page.
const S = {d: null, moves: {}, tag: 'All', tone: 'all', q: ''};
const TAGS = ['All', 'Price move', 'Analyst', 'Results / guidance', 'Deal', 'Business', 'Probe / legal', 'Rules / approvals', 'Leadership', 'Insiders / funds', 'Opinion'];
const $ = id => document.getElementById(id);

// Stocks or crypto (2026-12-03): one page, two views. The choice is kept in this browser and in the address (?mode=crypto).
const MODES = [['stocks', 'Stocks'], ['crypto', 'Crypto']];
S.mode = (new URLSearchParams(location.search).get('mode') || localStorageGet('mode')) === 'crypto' ? 'crypto' : 'stocks';
localStorageSet('mode', S.mode);                            // the dashboard opens on the view shown last
const isCrypto = () => S.mode === 'crypto';
function drawMode() {
  $('mode').innerHTML = MODES.map(([k, l]) => `<button data-k="${k}" role="tab" aria-selected="${k === S.mode}" class="${k === S.mode ? 'on' : ''}">${l}</button>`).join('');
  document.body.classList.toggle('mode-crypto', isCrypto());
  LQ.fast = isCrypto();                                     // coins trade around the clock
}
drawMode();
$('mode').onclick = e => {
  const b = e.target.closest('button'); if (!b || b.dataset.k === S.mode) return;
  S.mode = b.dataset.k; localStorageSet('mode', S.mode);
  const u = new URL(location.href);
  if (isCrypto()) u.searchParams.set('mode', 'crypto'); else u.searchParams.delete('mode');
  history.replaceState(null, '', u);
  drawMode();
  liveScopeFor(S.mode);
  load();
};

timeframe($('tf'), () => load());
$('theme').onclick = toggleTheme;
$('refresh').onclick = () => load(true);
searchBox($('q'), $('qs'), sym => location.href = stockHref(sym));
searchBox($('add'), $('adds'), async sym => {
  try { await api('/api/watchlist/' + encodeURIComponent(sym), {method: 'POST'}); toast(symLabel(sym) + ' added to your watchlist'); load(); }
  catch (e) { toast(e.message, 4000); }
});
$('fq').addEventListener('input', e => { S.q = e.target.value.toLowerCase(); drawFeed(); });
// All stories, or only those about the watchlist (2026-12-06); the choice is remembered
S.scope = localStorageGet('feedScope') === 'watch' ? 'watch' : 'all';
$('feedScope').innerHTML = [['all', 'All stocks'], ['watch', 'Watchlist']].map(([k, l]) =>
  `<button data-k="${k}" class="${k === S.scope ? 'on' : ''}">${l}</button>`).join('');
$('feedScope').onclick = e => {
  const b = e.target.closest('button'); if (!b) return;
  S.scope = b.dataset.k; localStorageSet('feedScope', S.scope);
  $('feedScope').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); drawFeed();
};

$('tagF').innerHTML = TAGS.map(t => `<button class="fchip ${t === 'All' ? 'on' : ''}" data-t="${esc(t)}">${esc(t)}</button>`).join('');
$('tagF').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.tag = b.dataset.t;
  $('tagF').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); drawFeed(); };
$('toneF').innerHTML = [['all', 'Any tone'], ['p', '● Positive'], ['n', '● Negative']].map(([k, l]) =>
  `<button class="fchip ${k === 'all' ? 'on' : ''}" data-k="${k}"><span class="${k === 'p' ? 'up' : k === 'n' ? 'down' : ''}">${l}</span></button>`).join('');
$('toneF').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.tone = b.dataset.k;
  $('toneF').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b)); drawFeed(); };

let loadSeq = 0, staleT = null;
async function load(force) {
  if (isCrypto()) return loadCrypto(force);
  const seq = ++loadSeq, days = getDays();
  clearTimeout(staleT);
  // First paint from the copy this browser saved last time (2026-12-01), then the server's answer replaces it.
  const saved = !force && (!S.d || S.d.days !== days) ? lsJSON('ov:' + days) : null;
  if (saved && saved.days === days) { S.d = saved; S.moves = {}; S.updating = true; drawAll(); }
  else if (!S.d || S.d.days !== days) {
    document.body.classList.add('busy');
    $('busy').textContent = `Loading ${TF_WORDS[days]}…`;
  }
  loadInsiders(days, seq);
  if (!saved) $('status').textContent = S.d ? `Updating to ${TF_WORDS[days]}…` : 'Loading the latest data…';
  try {
    const d = await api('/api/overview?days=' + days + (force ? '&fresh=1' : ''));
    if (seq !== loadSeq) return;
    S.d = d; S.moves = {}; S.updating = d.age_s > 120;
    drawAll();
    lsSaveJSON('ov:' + days, d);
    if (S.updating) staleT = setTimeout(() => load(), 15000);   // an old copy: the server is rebuilding it now
    drawSparks(days, seq);
    fillMoves(d, seq);
    fillEarnings(d, seq);
  } catch (e) {
    $('status').innerHTML = `<span class="err">Couldn't load: ${esc(e.message)}</span>`;
  } finally {
    if (seq === loadSeq) document.body.classList.remove('busy');
  }
}

const refOf = m => (m && m.price != null && m.chg != null ? m.price / (1 + m.chg) : '');
const lwOf = (m, keep) => refAttrs(m.sym, refOf(m), keep ? '' : m.refn, m.crypto ? '' : S.d && S.d.last);          // keep: a list of one session's movers
function statusLine() {
  if (isCrypto()) return cryptoStatus();
  const d = S.d; if (!d) return;
  const t = new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit'}).format(new Date(d.updated));
  const ses = LQ.session || (d.open ? 'open' : 'closed');
  const px = lqLive() ? pxWords(ses) : (d.open ? 'prices delayed ~15 min' : 'as of ' + dayLabel(d.last) + ' close');
  $('dot').className = 'dot' + (ses === 'open' ? ' open' : '');
  if (document.body.classList.contains('busy')) return;     // "Updating to 30 days…" stays until the new window is in
  $('status').textContent = `${SESSION_WORD[ses] || 'Market closed'} · ${px} · lists updated ${t} ET` + (S.updating ? ' · updating…' : '');
}
LQ.listeners.push(statusLine);

function drawAll() {
  const d = S.d, w = TF_WORDS[d.days];
  statusLine();
  $('idx').innerHTML = d.indexes.map(m => `<a class="tile" href="${stockHref(m.sym)}"><div class="t"><span>${esc(m.sym)}</span><span>${w}</span></div>
    <div class="v num" data-lp="${esc(m.sym)}">${money(m.price)}</div><div class="tc" ${lwOf(m)} data-nd="2">${chg(m.chg, 2)}</div><svg class="spark" data-spark="${esc(m.sym)}"></svg></a>`).join('');
  drawTape(d);
  rememberAbout([...d.watch, ...d.gainers, ...d.losers, ...d.up, ...d.down, ...d.earnings]);
  $('watchSub').textContent = `Change and expected move over ${w}`;
  $('gainSub').textContent = $('loseSub').textContent = `Over ${w} · companies over $5 with $50M+ traded a day`;
  drawWatch(); drawLean('upL', d.up, true); drawLean('downL', d.down, false);
  drawMovers('gainB', d.gainers); drawMovers('loseB', d.losers);
  drawFeed(); drawEarn();
  ['watchT', 'gainT', 'loseT', 'earnT'].forEach(id => { const t = $(id); if (!t._s) { sortable(t); t._s = 1; } });
  // live prices: the tiles and the watchlist are streamed first, the other lists after them
  lqSet([...d.indexes, ...d.watch].map(m => m.sym), [...d.gainers, ...d.losers, ...d.up, ...d.down, ...d.earnings].map(m => m.sym));
  lqApply();
  lqPoll();
}

function drawWatch() {
  const rows = S.d.watch;
  if (!rows.length) { $('watchB').innerHTML = '<tr><td colspan="8" class="empty">Your watchlist is empty. Add a stock with the box above.</td></tr>'; return; }
  $('watchB').innerHTML = rows.map(m => `<tr>
    <td data-about="${esc(m.sym)}"><div class="sym">${symLink(m.sym)}</div><div class="nm">${esc(m.name)}</div></td>
    <td class="r num" data-v="${m.price ?? ''}" data-lp="${esc(m.sym)}">${money(m.price)}</td>
    <td class="r" data-v="" data-l24="${esc(m.sym)}" data-nd="2"><span class="faint">—</span></td>
    <td class="r" data-v="${m.chg ?? ''}" ${lwOf(m)}>${chg(m.chg)}</td>
    ${m.crypto ? '<td class="r"><span class="faint" title="Coins have no listed options here">—</span></td>'
      : `<td class="r" data-em="${esc(m.sym)}"><div class="skel" style="width:70px;margin:0 0 0 auto"></div></td>`}
    <td class="r" data-v="${m.score ?? ''}">${m.crypto ? '<span class="faint" title="Coins are not scored">coin</span>' : m.fund ? '<span class="faint" title="Funds are not scored">fund</span>' : scoreBadge(m.score, m.why)}</td>
    <td>${m.latest ? `<a class="head" href="${esc(m.latest.url)}" target="_blank" rel="noopener" title="${esc(m.latest.headline)}">${esc(m.latest.headline)}</a><div class="rng">${when(m.latest.time)}</div>` : '<span class="faint">No headlines in this window</span>'}</td>
    <td class="r"><button class="x" title="Remove from watchlist" data-rm="${esc(m.sym)}">×</button></td></tr>`).join('');
  $('watchB').querySelectorAll('[data-rm]').forEach(b => b.onclick = async () => {
    await api('/api/watchlist/' + encodeURIComponent(b.dataset.rm), {method: 'DELETE'}); toast(symLabel(b.dataset.rm) + ' removed'); load();
  });
}

function drawLean(id, rows, isUp) {
  if (!rows.length) { $(id).innerHTML = `<div class="empty">No stock has a lean of ${isUp ? '+2 or more' : '−2 or less'} in this window.</div>`; return; }
  $(id).innerHTML = rows.map(m => `<div class="lean-row">
    <div>${scoreBadge(m.score, m.why)}</div>
    <div><div data-about="${esc(m.sym)}"><span class="sym">${symLink(m.sym)}</span> <span class="nm">${esc(m.name)}</span></div>
      <div class="why">${m.why.map(x => `<span class="chip">${esc(x)}</span>`).join('')}</div></div>
    <div class="right"><div><span data-lp="${esc(m.sym)}">${money(m.price)}</span> <span ${lwOf(m)}>${chg(m.chg)}</span></div>
      <div class="rng" data-lean="${esc(m.sym)}" data-dir="${isUp ? 1 : -1}">expected move…</div></div></div>`).join('');
}

function drawMovers(id, rows) {
  $(id).innerHTML = rows.map(m => `<tr>
    <td data-about="${esc(m.sym)}"><div class="sym">${symLink(m.sym)}</div><div class="nm">${esc(m.name)}</div></td>
    <td class="r num" data-v="${m.price}" data-lp="${esc(m.sym)}">${money(m.price)}</td>
    <td class="r" data-v="${m.chg}" ${lwOf(m, true)}>${chg(m.chg)}</td>
    <td class="r" data-em="${esc(m.sym)}"><div class="skel" style="width:70px;margin:0 0 0 auto"></div></td>
    <td class="r num" data-v="${m.dv20}">${compact(m.dv20)}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No data.</td></tr>';
}

function drawFeed() {
  const d = S.d; if (!d) return;
  const cut = Date.parse(d.news_from) > Date.parse(d.since) + 864e5;
  const wset = new Set(d.watch.map(m => m.sym)), mine = S.scope === 'watch';
  const base = d.feed.filter(n => mine ? (n.w ?? n.symbols.some(s => wset.has(s))) : n.main !== false);
  $('feedSub').textContent = (mine ? `${base.length} about your watchlist · ` : '') + `${TF_WORDS[d.days]} since ${when(d.since)} ET`
    + (mine ? '' : ` · ${base.length} biggest of ${d.news_count} scanned`) + (cut ? ` · the news archive starts ${when(d.news_from)}` : '');
  const items = base.filter(n => (S.tag === 'All' || n.tag === S.tag)
    && (S.tone === 'all' || (S.tone === 'p' ? n.tone > 0 : n.tone < 0))
    && (!S.q || n.headline.toLowerCase().includes(S.q) || n.symbols.join(' ').toLowerCase().includes(S.q)));
  $('feed').innerHTML = items.map(n => `<div class="feed-item">
    <div class="time">${when(n.time)}</div>
    <div><div class="h"><a href="${esc(n.url)}" target="_blank" rel="noopener">${esc(n.headline)}</a></div>
      <div class="meta"><span class="tag">${esc(n.tag)}</span>${n.stocks.map(s => `<a class="schip" href="${stockHref(s.sym)}" data-about="${esc(s.sym)}">${esc(symLabel(s.sym))} <span class="${s.chg > 0 ? 'up' : s.chg < 0 ? 'down' : ''}">${pctTxt(s.chg)}</span></a>`).join('')}</div></div></div>`).join('')
    || `<div class="empty">${mine && !base.length ? 'No headlines about your watchlist stocks in this window.' : 'No headlines match these filters.'}</div>`;
}

function drawEarn() {
  const rows = S.d.earnings;
  $('earnB').innerHTML = rows.map(r => `<tr>
    <td class="num" data-v="${Date.parse(r.date)}">${dayLabel(r.date)}${r.est ? ' <span class="faint">est.</span>' : ''}</td>
    <td data-about="${esc(r.sym)}"><div class="sym">${symLink(r.sym)}</div><div class="nm"><span data-lp="${esc(r.sym)}">${money(r.price)}</span> ${r.chg != null ? `<span ${lwOf(r)}>${chg(r.chg)}</span>` : ''}</div></td>
    <td class="r" data-earn="${esc(r.sym)}"><div class="skel" style="width:70px;margin:0 0 0 auto"></div></td></tr>`).join('')
    || '<tr><td colspan="3" class="empty">Earnings dates are still loading (first run of the day takes about a minute). Refresh shortly.</td></tr>';
}

async function fillMoves(d, seq) {
  const syms = [...new Set([...d.watch, ...d.up, ...d.down, ...d.gainers, ...d.losers].filter(m => !m.crypto).map(m => m.sym))];
  for (let i = 0; i < syms.length; i += 20) {
    let res = {};
    try { res = await api(`/api/moves?days=${d.days}&symbols=${syms.slice(i, i + 20).join(',')}`); } catch (e) {}
    if (seq !== loadSeq) return;
    Object.assign(S.moves, res);
    for (const s of syms.slice(i, i + 20)) {
      const m = res[s];
      document.querySelectorAll(`[data-em="${CSS.escape(s)}"]`).forEach(td => { td.innerHTML = emCell(m, s); td.dataset.v = m ? m.em : ''; });
      document.querySelectorAll(`[data-lean="${CSS.escape(s)}"]`).forEach(el => {
        el.innerHTML = m ? `expected ±${(m.em * 100).toFixed(1)}% · <span data-er="${esc(s)}" data-move="${m.em}" data-side="${el.dataset.dir}">${emEdge(m.price, m.em, +el.dataset.dir)}</span>` : 'no options data';
      });
    }
    lqApply();
  }
}

async function fillEarnings(d, seq) {
  const syms = d.earnings.map(r => r.sym);
  for (let i = 0; i < syms.length; i += 15) {
    let res = {};
    try { res = await api(`/api/earnings_moves?symbols=${syms.slice(i, i + 15).join(',')}`); } catch (e) {}
    if (seq !== loadSeq) return;
    for (const s of syms.slice(i, i + 15)) {
      const m = res[s];
      document.querySelectorAll(`[data-earn="${CSS.escape(s)}"]`).forEach(td => {
        td.innerHTML = m ? `${emCell(m, s)}<div class="rng">by ${dayLabel(m.expiry)}</div>` : '<span class="faint">—</span>';
        td.dataset.v = m ? m.em : '';
      });
    }
    lqApply();
  }
}

// ---------------------------------------------------------------- insider buying
// Every insider's buys and sales (widened 2026-12-01): by stock, or filing by filing, newest first.
const INS_F = [['all', 'All', 'Every stock with insider trades in the window.'],
  ['cluster', '3+ insiders', 'Stocks where three or more different insiders traded in the window (a cluster).'],
  ['ceo', 'CEO or CFO', 'Stocks where the chief executive or the chief financial officer traded.'],
  ['off', 'Officers & directors', 'Stocks where an officer or director traded, not only large outside owners.'],
  ['big', '$1M+', 'Stocks where insiders traded $1 million or more in the window.'], ['watch', 'My watchlist', 'Only stocks on your watchlist.']];
const INS_SIDE = [['both', 'Buys & sales', 'Open-market purchases and sales together.'], ['buy', 'Buys', 'Only open-market purchases: insiders spending their own money on the stock.'],
  ['sale', 'Sales', 'Only open-market sales. Sales are common and say little: taxes, planned sales, diversifying.']];
const INS_VIEW = [['stock', 'By stock', "One row per stock, with its insiders' trades added up."], ['each', 'Each filing', 'Every filing one by one, newest first (the latest 500).']];
const tipAttrs = (l, t) => t ? ` data-tip-h="${esc(l)}" data-tip="${esc(t)}"` : '';
S.insF = 'all';
S.insSide = INS_SIDE.some(x => x[0] === localStorageGet('insSide')) ? localStorageGet('insSide') : 'both';
S.insView = INS_VIEW.some(x => x[0] === localStorageGet('insView')) ? localStorageGet('insView') : 'stock';
function insButtons() {
  $('insF').innerHTML = INS_F.map(([k, l, t]) => `<button class="fchip ${k === S.insF ? 'on' : ''}" data-k="${k}"${tipAttrs(l, t)}>${l}</button>`).join('');
  $('insSide').innerHTML = INS_SIDE.map(([k, l, t]) => `<button data-k="${k}" class="${k === S.insSide ? 'on' : ''}"${tipAttrs(l, t)}>${l}</button>`).join('');
  $('insView').innerHTML = INS_VIEW.map(([k, l, t]) => `<button data-k="${k}" class="${k === S.insView ? 'on' : ''}"${tipAttrs(l, t)}>${l}</button>`).join('');
}
insButtons();
$('insF').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.insF = b.dataset.k; insButtons(); drawInsiders(); };
$('insSide').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.insSide = b.dataset.k; localStorageSet('insSide', S.insSide); insButtons(); drawInsiders(); };
$('insView').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.insView = b.dataset.k; localStorageSet('insView', S.insView); insButtons(); drawInsiders(); };

async function loadInsiders(days, seq) {
  $('insB').innerHTML = '<tr><td colspan="9"><div class="skel"></div><div class="skel"></div></td></tr>';
  try {
    const d = await api('/api/insiders?days=' + days);
    if (seq !== loadSeq) return;
    S.ins = d; drawInsiders();
  } catch (e) {
    if (seq === loadSeq) $('insB').innerHTML = `<tr><td colspan="9" class="empty err">Couldn't load insider filings: ${esc(e.message)}</td></tr>`;
  }
}

function drawInsiders() {
  const d = S.ins; if (!d || !d.list) return;
  const side = S.insSide, f = S.insF, each = S.insView === 'each';
  $('insSub').textContent = `${d.filings.toLocaleString()} filings over ${TF_WORDS[d.days]}: ${d.buys.toLocaleString()} buys, `
    + `${d.sales.toLocaleString()} sales in ${d.stocks.toLocaleString()} stocks · every insider · stocks over $1`
    + (d.size ? ` · ${d.size}` : '');
  $('insNote').textContent = d.note + ' Sales are common and say little (taxes, planned sales, diversifying); open-market buys are the rarer event.';
  $('insStock').hidden = each; $('insEach').hidden = !each;
  const val = r => side === 'buy' ? r.bought || 0 : side === 'sale' ? r.sold || 0 : (r.bought || 0) + (r.sold || 0);
  const people = r => side === 'buy' ? r.buyers : side === 'sale' ? r.sellers : r.insiders;
  const ceo = r => side === 'buy' ? r.ceo_buy : side === 'sale' ? r.ceo_sell : r.ceo_buy || r.ceo_sell;
  const off = r => side === 'buy' ? r.off_buy : side === 'sale' ? r.off_sell : r.off_buy || r.off_sell;
  const keepStock = r => (side === 'both' || val(r) > 0) && (f === 'all' || (f === 'cluster' && people(r) >= 3) || (f === 'ceo' && ceo(r))
    || (f === 'off' && off(r)) || (f === 'big' && val(r) >= 1e6) || (f === 'watch' && r.watched));
  if (!each) {
    const rows = d.rows.filter(keepStock).sort((a, b) => (a.suspect - b.suspect) || val(b) - val(a)).slice(0, 200);   // ⚠ rows last
    $('insB').innerHTML = rows.map(r => `<tr>
      <td data-about="${esc(r.sym)}"><div class="sym">${symLink(r.sym)}${r.watched ? ' <span class="faint" title="On your watchlist">★</span>' : ''}</div><div class="nm">${esc(r.name)}</div></td>
      <td><div class="who">${r.who.map(w => `${esc(w.name)} <span class="faint">${esc(w.title)}</span>${w.b ? ` <span class="up">+${kmb(w.b)}</span>` : ''}${w.s ? ` <span class="down">−${kmb(w.s)}</span>` : ''}`).join('<br>')}</div></td>
      <td class="r num" data-v="${r.bought || 0}">${r.bought ? `<span class="up">${kmb(r.bought)}</span>` : '<span class="faint">—</span>'}${r.suspect ? ' <span class="warn-x" title="Bigger than 30 days of all trading in this stock: probably a reporting error or a private deal, not an open-market trade">⚠</span>' : ''}</td>
      <td class="r num" data-v="${r.sold || 0}">${r.sold ? `<span class="down">${kmb(r.sold)}</span>` : '<span class="faint">—</span>'}</td>
      <td class="r num" data-v="${people(r)}">${people(r) >= 3 ? `<b class="${side === 'sale' ? 'down' : side === 'buy' ? 'up' : ''}">${people(r)}</b>` : people(r)}</td>
      <td class="r num" data-v="${r.avg_buy ?? ''}">${money(r.avg_buy)}</td>
      <td class="r num" data-v="${Date.parse(r.last)}">${dayLabel(r.last.slice(0, 10))}</td>
      <td class="r" data-v="${r.since ?? ''}">${chg(r.since)}</td>
      <td class="r num" data-v="${r.dv20 ?? ''}">${compact(r.dv20)}</td></tr>`).join('')
      || '<tr><td colspan="9" class="empty">No insider trades match this filter.</td></tr>';
  } else {
    const cluster = new Set(d.rows.filter(r => people(r) >= 3).map(r => r.sym));
    const L = d.list.filter(x => (side === 'both' || x.side === side) && (f === 'all' || (f === 'cluster' && cluster.has(x.sym))
      || (f === 'ceo' && x.ceo) || (f === 'off' && x.off) || (f === 'big' && x.value >= 1e6) || (f === 'watch' && x.watched)));
    $('insLB').innerHTML = L.map(x => `<tr><td class="num" data-v="${Date.parse(x.filed)}">${when(x.filed)}</td>
      <td data-about="${esc(x.sym)}"><span class="sym">${symLink(x.sym)}</span></td><td>${esc(x.insider)}</td><td class="faint">${esc(x.title)}</td>
      <td><span class="chg ${x.side === 'buy' ? 'up' : 'down'}">${x.side === 'buy' ? 'Buy' : 'Sale'}</span></td>
      <td class="r num" data-v="${x.price ?? ''}">${money(x.price)}</td>
      <td class="r num" data-v="${x.qty ?? ''}">${x.qty == null ? '—' : Math.round(x.qty).toLocaleString()}</td>
      <td class="r num" data-v="${x.value ?? ''}">${kmb(x.value)}${x.suspect ? ' <span class="warn-x" title="Bigger than 30 days of all trading in this stock: probably a reporting error or a private deal, not an open-market trade">⚠</span>' : ''}</td>
      <td class="r num ${/^-/.test(x.dOwn) ? 'down' : /^\+|New/.test(x.dOwn) ? 'up' : 'faint'}">${esc(x.dOwn || '—')}</td></tr>`).join('')
      || `<tr><td colspan="9" class="empty">No filings match this filter (this list has the latest ${d.list.length}).</td></tr>`;
  }
  ['insT', 'insL'].forEach(id => { const t = $(id); if (!t._s) { sortable(t); t._s = 1; } });
}

// ---------------------------------------------------------------- ticker tape and index sparklines
function drawTape(d) {
  const seen = new Set(), items = [];
  for (const m of [...d.indexes, ...d.watch, ...d.gainers.slice(0, 6), ...d.losers.slice(0, 6)]) {
    if (!m || !m.sym || seen.has(m.sym) || m.price == null) continue;
    seen.add(m.sym); items.push(m);
  }
  const html = items.map(m => `<a href="${stockHref(m.sym)}"><b>${esc(symLabel(m.sym))}</b><span class="num" data-lp="${esc(m.sym)}">${money(m.price)}</span><span data-lc="${esc(m.sym)}" data-nd="2">${chg(m.chg1d ?? m.chg24h ?? m.chg, 2)}</span></a>`).join('');
  $('tape').innerHTML = html + html;                        // twice, so the scroll loops without a gap
}

const SPARK_RANGE = {1: '1D', 7: '5D', 30: '1M', 90: '6M', 365: '1Y'};
const SPARK_KEEP = {30: 22, 90: 64, 365: 253};             // the daily series is long; keep the window's sessions
S.spark = {};
async function drawSparks(days, seq) {
  for (const el of document.querySelectorAll('#idx [data-spark]')) {
    const sym = el.dataset.spark, key = sym + ':' + days;
    try {
      if (!S.spark[key]) {
        const rows = await api(`/api/bars/${encodeURIComponent(sym)}?range=${SPARK_RANGE[days] || '1M'}`);
        S.spark[key] = (SPARK_KEEP[days] ? rows.slice(-SPARK_KEEP[days]) : rows).map(r => r.close);
      }
      if (seq !== loadSeq) return;
      spark(el, S.spark[key]);
    } catch (e) { /* a tile without its sparkline is fine */ }
  }
}

function spark(svg, v) {
  if (!v || v.length < 2) return;
  const W = 300, H = 42, lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  const pts = v.map((y, i) => `${(i / (v.length - 1) * W).toFixed(1)},${(H - 3 - (y - lo) / span * (H - 6)).toFixed(1)}`).join(' ');
  const c = v[v.length - 1] >= v[0] ? 'var(--up)' : 'var(--down)', id = 'sg' + svg.dataset.spark;
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.innerHTML = `<defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:${c};stop-opacity:.18"/>`
    + `<stop offset="1" style="stop-color:${c};stop-opacity:0"/></linearGradient></defs>`
    + `<polygon points="0,${H} ${pts} ${W},${H}" style="fill:url(#${id})"/>`
    + `<polyline points="${pts}" fill="none" style="stroke:${c}" stroke-width="1.6" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>`;
}

// ---------------------------------------------------------------- live news (2026-11-27)
// US: headlines pushed by Alpaca's news stream; Canada: Cision's newswire. The server keeps them; this asks
// every 3 seconds for anything new in the chosen filter (every 30 s in a background tab, and not at all after a
// background tab has been hidden for 2 hours, so a forgotten tab doesn't keep the server running).
const LIVE_F = [['top', 'Top stocks'], ['us', 'US'], ['ca', 'Canada'], ['crypto', 'Crypto'], ['watch', 'Watchlist'], ['all', 'All news']];
const LIVE_EMPTY = {top: 'No headlines for the top stocks yet.', us: 'No US headlines for the top stocks yet.',
  ca: 'No Canadian headlines yet.', crypto: 'No crypto headlines yet.', watch: 'No headlines for your watchlist yet.', all: 'No headlines yet.'};
// Each view keeps its own filter (2026-12-03): the stock view starts on Top stocks, the crypto view on Crypto.
const liveKey = m => m === 'crypto' ? 'liveScopeC' : 'liveScope';
const liveSaved = m => { const v = localStorageGet(liveKey(m)); return LIVE_F.some(f => f[0] === v) ? v : m === 'crypto' ? 'crypto' : 'top'; };
S.live = {scope: liveSaved(S.mode), items: [], last: 0, cv: -1, chg: {}, busy: false, hiddenAt: null, tick: 0};
function liveButtons() {
  $('liveF').innerHTML = LIVE_F.map(([k, l]) => `<button class="fchip ${k === S.live.scope ? 'on' : ''}" data-k="${k}">${l}</button>`).join('');
}
liveButtons();
function setLiveScope(k) {
  S.live.scope = k; liveButtons();
  Object.assign(S.live, {items: [], last: 0, cv: -1});
  $('live').innerHTML = '<div class="skel"></div><div class="skel"></div><div class="skel"></div>';
  livePoll();
}
function liveScopeFor(mode) { if (liveSaved(mode) !== S.live.scope) setLiveScope(liveSaved(mode)); }
$('liveF').onclick = e => {
  const b = e.target.closest('button'); if (!b || b.dataset.k === S.live.scope) return;
  localStorageSet(liveKey(S.mode), b.dataset.k);
  setLiveScope(b.dataset.k);
};

const etClock = new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit', second: '2-digit'});
const etShort = new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit'});
const etMonthDay = new Intl.DateTimeFormat('en-US', {timeZone: 'America/New_York', month: 'short', day: 'numeric'});
const etYmd = new Intl.DateTimeFormat('en-CA', {timeZone: 'America/New_York'});
function liveWhen(iso) {
  const d = new Date(iso);
  return etYmd.format(d) === etYmd.format(new Date()) ? etClock.format(d) : `${etMonthDay.format(d)}<br>${etShort.format(d)}`;
}

function liveChip(c) {
  const v = c.q ? S.live.chg[c.q] : null, cls = v > 0 ? 'up' : v < 0 ? 'down' : '';
  const inner = `${esc(symLabel(c.s))}${c.lab ? `<span class="ex">${esc(c.lab)}</span>` : ''}<span class="lc ${cls}" data-q="${esc(c.q || '')}">${v == null ? '' : pctTxt(v)}</span>`;
  const attrs = `class="schip${c.w ? ' w' : ''}" data-about="${esc(c.q || '')}" data-label="${esc(c.s)}"`;
  const ix = INDEX_INFO[c.s], href = c.href || (ix && ix[1] ? stockHref(c.s) : null);   // an index opens its fund (2026-12-01)
  if (!href) return `<span ${attrs}>${inner}</span>`;
  const ext = href.startsWith('http');
  return `<a ${attrs} href="${ext ? esc(href) : stockHref(c.s)}"${ext ? ' target="_blank" rel="noopener"' : ''}>${inner}</a>`;
}

function liveRow(it, fresh) {
  return `<div class="lv${it.watch ? ' watch' : ''}${fresh ? ' new' : ''}">
    <div class="lt">${liveWhen(it.t)}<div class="src" title="${esc(it.src)}">${esc(it.src)}</div></div>
    <div class="lh"><a href="${esc(it.u)}" target="_blank" rel="noopener" title="${esc(it.sum || '')}">${esc(it.h)}</a>
      ${it.chips.length ? `<div class="meta">${it.chips.map(liveChip).join('')}</div>` : ''}</div></div>`;
}

function drawLive(fresh) {
  const box = $('live'), fromBottom = box.scrollTop > 8 ? box.scrollHeight - box.scrollTop : null;
  box.innerHTML = S.live.items.length ? S.live.items.map(it => liveRow(it, fresh.has(it.id))).join('')
    : `<div class="empty">${LIVE_EMPTY[S.live.scope]} New ones show up here within seconds.</div>`;
  if (fromBottom != null) box.scrollTop = box.scrollHeight - fromBottom;   // reading older items: don't jump
}

function liveChips() {
  document.querySelectorAll('#live [data-q]').forEach(el => {
    const v = S.live.chg[el.dataset.q];
    el.textContent = v == null ? '' : pctTxt(v);
    el.className = 'lc ' + (v > 0 ? 'up' : v < 0 ? 'down' : '');
  });
}

function liveStatus(st) {
  const us = st.us || {}, ca = st.ca || {}, ok = us.state === 'live';
  $('liveH').className = 'live-h ' + (ok ? 'on' : 'warn');
  $('liveSub').textContent = (ok ? 'Live' : ['starting', 'connecting'].includes(us.state) ? 'Connecting…' : 'Reconnecting…')
    + ` · ${(st.today || 0).toLocaleString()} headlines today`;
  const age = ca.checked ? Math.max(0, Math.round((Date.now() - Date.parse(ca.checked)) / 1000)) : null;
  const u = st.universe || {};
  $('liveFoot').innerHTML = `<b>US</b> Alpaca's news stream (fiscal.ai), each story credited to its publisher (${ok ? 'connected' : esc(us.state || '…')})
    · <b>Canada</b> Cision newswire, ${age == null ? 'checking…' : 'checked ' + (age < 90 ? age + ' s' : Math.round(age / 60) + ' min') + ' ago'}${ca.state === 'error' ? ' <span class="err">(not reachable)</span>' : ''}
    · <b>Crypto</b> Yahoo Finance, read every few minutes
    · <b>Top stocks</b> S&amp;P 100 + Nasdaq-100 (${u.us || '—'}), TSX 60 (${u.tsx || '—'}), your watchlist and today's biggest movers.
    Ticker change: US real-time (IEX), Canada from Yahoo, coins over 24 hours (Alpaca crypto).`;
}

async function livePoll() {
  if (S.live.busy) return;
  S.live.busy = true;
  const scope = S.live.scope;
  try {
    const r = await api(`/api/live?scope=${scope}&after=${S.live.last}&cv=${S.live.cv}`);
    if (scope !== S.live.scope) return;                     // the filter changed while this was loading
    if (r.chg) { Object.assign(S.live.chg, r.chg); S.live.cv = r.cv; }
    Object.assign(ABOUT, r.about || {});
    const first = S.live.last === 0;
    if (r.items.length || first) {
      const fresh = first ? new Set() : new Set(r.items.map(x => x.id));
      const seen = new Set(S.live.items.map(x => x.id));
      S.live.items = [...r.items.filter(x => !seen.has(x.id)), ...S.live.items]
        .sort((a, b) => b.t.localeCompare(a.t) || b.id - a.id).slice(0, 250);
      drawLive(fresh);
    } else if (r.chg) liveChips();
    S.live.last = Math.max(S.live.last, r.last);
    liveStatus(r.status);
  } catch (e) {
    $('liveH').className = 'live-h warn';
    $('liveSub').innerHTML = `<span class="err">Live feed unavailable: ${esc(e.message)}</span>`;
  } finally { S.live.busy = false; }
}

document.addEventListener('visibilitychange', () => {
  S.live.hiddenAt = document.hidden ? Date.now() : null;
  if (!document.hidden) livePoll();
});
setInterval(() => {
  if (document.hidden) {
    if (Date.now() - (S.live.hiddenAt || Date.now()) > 2 * 3600e3) return;
    if (++S.live.tick % 10) return;
  }
  livePoll();
}, 3000);
livePoll();

// ---------------------------------------------------------------- crypto view (2026-12-03)
// Bitcoin, Ether and Solana: live prices from Alpaca's crypto data (real time, around the clock), each coin's change over
// 24 hours and over the window (windows of 30 days and more from Yahoo Finance's daily history), and the coins' headlines
// from Yahoo Finance. For watching: no buy/sell signal.
S.cf = {coin: 'all', tone: 'all', q: ''};
const COIN_F = [['all', 'All coins'], ...Object.entries(COINS).map(([k, c]) => [k, c[1]])];
function coinFilters() {
  const it = (S.c && S.c.feed) || [], n = k => it.filter(x => (x.symbols || []).includes(k)).length;
  $('coinF').innerHTML = COIN_F.map(([k, l]) => `<button class="fchip ${k === S.cf.coin ? 'on' : ''}" data-k="${k}">${esc(l)}${k === 'all' ? '' : ` <span class="faint">${n(k)}</span>`}</button>`).join('');
  $('ctoneF').innerHTML = [['all', 'Any tone'], ['p', '● Positive'], ['n', '● Negative']].map(([k, l]) =>
    `<button class="fchip ${k === S.cf.tone ? 'on' : ''}" data-k="${k}"><span class="${k === 'p' ? 'up' : k === 'n' ? 'down' : ''}">${l}</span></button>`).join('');
}
$('coinF').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.cf.coin = b.dataset.k; drawCoinFeed(); };
$('ctoneF').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.cf.tone = b.dataset.k; drawCoinFeed(); };
$('cfq').addEventListener('input', e => { S.cf.q = e.target.value.toLowerCase(); drawCoinFeed(); });

async function loadCrypto(force) {
  const seq = ++loadSeq, days = getDays();
  clearTimeout(staleT);
  const saved = !force && (!S.c || S.c.days !== days) ? lsJSON('cov:' + days) : null;
  if (saved && saved.days === days) { S.c = saved; drawCrypto(); }
  else if (!S.c || S.c.days !== days) {
    document.body.classList.add('busy');
    $('busy').textContent = `Loading ${TF_WORDS[days]}…`;
  }
  if (!S.c) $('status').textContent = 'Loading crypto prices…';
  try {
    const d = await api('/api/crypto/overview?days=' + days);
    if (seq !== loadSeq) return;
    S.c = d; drawCrypto();
    lsSaveJSON('cov:' + days, d);
  } catch (e) {
    if (seq === loadSeq) $('status').innerHTML = `<span class="err">Couldn't load crypto: ${esc(e.message)}</span>`;
  } finally {
    if (seq === loadSeq) document.body.classList.remove('busy');
  }
}
setInterval(() => { if (isCrypto() && !document.hidden) loadCrypto(); }, 2 * 60e3);   // ranges, mini charts, headlines

function cryptoStatus() {
  const d = S.c; if (!d) return;
  $('dot').className = 'dot open';                          // coins trade around the clock
  if (document.body.classList.contains('busy')) return;
  const last = Object.keys(COINS).map(k => LQ.data[k] && LQ.data[k].t).filter(Boolean).sort().pop();
  $('status').textContent = 'Crypto trades around the clock · '
    + (lqLive() && last ? `${SRC_WORD.crypto.replace('price', 'prices')} · ${hmNY(last)} ET` : `prices as of ${hmNY(d.updated)} ET`);
}

const posIn = (p, lo, hi) => hi > lo && p != null ? Math.max(0, Math.min(100, (p - lo) / (hi - lo) * 100)) : 50;
function drawCrypto() {
  const d = S.c, w = TF_WORDS[d.days];
  cryptoStatus();
  $('cidx').innerHTML = d.coins.map(c => `<a class="tile" href="${stockHref(c.sym)}"><div class="t"><span>${esc(c.short)} · ${esc(c.name)}</span><span>${w}</span></div>
    <div class="v num" data-lp="${esc(c.sym)}">${money(c.price)}</div><div class="tc" data-lw="${esc(c.sym)}" data-ref="${refOf(c)}" data-nd="2">${chg(c.chg, 2)}</div>
    <svg class="spark" data-spark="c${esc(c.sym)}"></svg></a>`).join('');
  $('cidx').querySelectorAll('svg[data-spark]').forEach((el, i) => spark(el, d.coins[i].spark));
  $('coinSub').textContent = `Change and range over ${w} (calendar days: coins trade every day)`;
  $('coinWin').textContent = 'Over ' + w;
  $('coinB').innerHTML = d.coins.map(c => `<tr>
    <td><div class="sym"><a href="${stockHref(c.sym)}">${esc(c.short)}</a></div><div class="nm">${esc(c.name)}</div></td>
    <td class="r num" data-v="${c.price ?? ''}" data-lp="${esc(c.sym)}">${money(c.price)}</td>
    <td class="r" data-v="${c.chg24h ?? ''}" data-lc="${esc(c.sym)}" data-nd="2">${chg(c.chg24h, 2)}</td>
    <td class="r" data-v="${c.chg ?? ''}" data-lw="${esc(c.sym)}" data-ref="${refOf(c)}">${chg(c.chg)}</td>
    <td class="r num" data-v="${c.hi && c.lo ? (c.hi / c.lo - 1) : ''}"><div class="rng">${money(c.lo)} – ${money(c.hi)}</div>
      <div class="rangebar coin-rb" title="Where the price sits in the range"><i style="left:${posIn(c.price, c.lo, c.hi).toFixed(1)}%"></i></div></td>
    <td>${c.latest ? `<a class="head" href="${esc(c.latest.url)}" target="_blank" rel="noopener" title="${esc(c.latest.headline)}">${esc(c.latest.headline)}</a><div class="rng">${when(c.latest.time)}</div>` : '<span class="faint">No headlines in this window</span>'}</td>
    <td class="r"><button class="btn sm${c.watched ? ' on' : ''}" data-cw="${esc(c.sym)}" data-on="${c.watched ? 1 : ''}" title="${c.watched ? 'Remove from' : 'Add to'} your watchlist">${c.watched ? '★ Watching' : '☆ Watch'}</button></td></tr>`).join('');
  $('coinB').querySelectorAll('[data-cw]').forEach(b => b.onclick = async () => {
    const k = b.dataset.cw, on = b.dataset.on === '1';
    try {
      await api('/api/watchlist/' + encodeURIComponent(k), {method: on ? 'DELETE' : 'POST'});
      toast(`${symLabel(k)} ${on ? 'removed from' : 'added to'} your watchlist`);
      const c = S.c.coins.find(x => x.sym === k); if (c) c.watched = !on;
      drawCrypto();
    } catch (e) { toast(e.message, 4000); }
  });
  $('coinNote').innerHTML = "Prices from Alpaca's crypto data: real time, around the clock, from Alpaca's own trading venue, whose prices "
    + "follow the wider market (each price is the midpoint of the best bid and ask). Changes and ranges over 30 days or more come from Yahoo Finance's daily history, which covers the whole market. "
    + 'Click a coin for its chart, order book and headlines. For watching: there is no buy/sell signal for coins '
    + '(hourly trading rules and buying dips lost money in this dashboard\'s tests, Nov 2026). Watched coins also show in the stock view\'s watchlist.';
  const t = $('coinT'); if (!t._s) { sortable(t); t._s = 1; }
  drawCoinFeed();
  lqSet(d.coins.map(c => c.sym), []);
  lqApply();
  lqPoll();
}

function drawCoinFeed() {
  const d = S.c; if (!d) return;
  coinFilters();
  $('cfeedSub').textContent = `${d.feed.length} headlines over ${TF_WORDS[d.days]} · Yahoo Finance`
    + (d.oldest && d.days > 1 ? ` (its latest stories only: back to ${when(d.oldest)})` : '');
  const items = d.feed.filter(n => (S.cf.coin === 'all' || (n.symbols || []).includes(S.cf.coin))
    && (S.cf.tone === 'all' || (S.cf.tone === 'p' ? n.tone > 0 : n.tone < 0))
    && (!S.cf.q || n.headline.toLowerCase().includes(S.cf.q)));
  $('cfeed').innerHTML = items.map(n => `<div class="feed-item">
    <div class="time">${when(n.time)}<div class="src">${esc(n.source || n.via)}</div></div>
    <div><div class="h"><a href="${esc(n.url)}" target="_blank" rel="noopener">${n.video ? '▶ ' : ''}${esc(n.headline)}</a></div>
      <div class="meta">${n.tag && n.tag !== 'Other' ? `<span class="tag">${esc(n.tag)}</span>` : ''}${(n.symbols || []).slice(0, 5).map(symChip).join('')}</div></div></div>`).join('')
    || '<div class="empty">No headlines match these filters.</div>';
}

load();                                                     // last: both views' code is defined by now
