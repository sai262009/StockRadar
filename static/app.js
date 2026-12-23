/* ═══════════════════════════════════════════════════════════════════
   Stock Radar — Dashboard-first + KLineChart + sparklines
   ═══════════════════════════════════════════════════════════════════ */

const $ = id => document.getElementById(id);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const fmt = (n, d = 2) => {
  n = Number(n);
  if (!isFinite(n)) return '—';
  return n.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
};
const fmtPct = n => {
  n = Number(n);
  if (!isFinite(n)) return '—';
  return (n >= 0 ? '+' : '') + n.toFixed(2) + '%';
};
const fmtVol = n => {
  n = Number(n) || 0;
  if (n >= 1e7) return (n / 1e7).toFixed(2) + 'Cr';
  if (n >= 1e5) return (n / 1e5).toFixed(2) + 'L';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K';
  return String(Math.round(n));
};
const dayName = d => new Date(d + 'T12:00:00').toLocaleDateString('en-IN',
  { weekday: 'short', day: 'numeric', month: 'short' });
const formatTime = iso => {
  try {
    return new Date(iso).toLocaleTimeString('en-IN',
      { hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: 'Asia/Kolkata' });
  } catch (_) { return '—'; }
};

/* ───────────── State ───────────── */
const state = {
  stocks: [],
  days: [],
  selected: null,
  settings: { key_value: 2.0, atr_period: 10 },
  timeframe: 5,
  filters: {
    search: '', minPrice: 0, maxPrice: Infinity,
    minChange: -Infinity, minVolume: 0, signal: 'ALL',
  },
  sort: { key: 'change_pct', dir: 'desc' },
  // chart
  chart: null,
  chartKey: null,
  chartBars: [],
  pushBar: null,
  chartMeta: null,
  lastChartFetch: 0,
  lastBarSig: '',
  activeIndicators: new Set(['MA', 'VOL']),
  _status: {},
  _selSig: '',
};

/* ───────────── API ───────────── */
async function apiGet(url) {
  const r = await fetch(url, { cache: 'no-store' });
  let j = null;
  try { j = await r.json(); } catch (_) {}
  if (!r.ok) throw new Error((j && j.error) || `HTTP ${r.status}`);
  return j;
}
async function apiPost(url, body) {
  const r = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  let j = null;
  try { j = await r.json(); } catch (_) {}
  if (!r.ok) throw new Error((j && j.error) || `HTTP ${r.status}`);
  return j;
}

/* ───────────── Toast ───────────── */
function toast(msg, kind = 'ok', ms = 3200) {
  const el = document.createElement('div');
  el.className = 'toast ' + kind;
  el.textContent = msg;
  $('toasts').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity .3s'; }, ms - 300);
  setTimeout(() => el.remove(), ms);
}

/* ───────────── Modal helpers ───────────── */
const openModal = id => $(id).classList.remove('hidden');
const closeModal = id => $(id).classList.add('hidden');

/* ───────────── Status ───────────── */
function renderStatus() {
  const dot = $('connection-dot'), txt = $('connection');
  const s = state._status || {};
  const phase = s.phase || 'starting';
  dot.className = 'status-dot';
  if (phase === 'live' && s.connected) {
    dot.classList.add('live');
    txt.textContent = 'Live';
  } else if (phase === 'error') {
    dot.classList.add('error');
    txt.textContent = s.message || 'Error';
  } else if (phase === 'scanning') {
    txt.textContent = `Scanning ${s.scanned || 0} / ${s.total || 0}`;
  } else {
    txt.textContent = s.message || phase;
  }
  $('tf-badge').textContent = (state.timeframe || 5) + 'm';
  const sessionTf = $('session-timeframe');
  if (sessionTf) sessionTf.textContent = (state.timeframe || 5) + '-minute';
}

/* ───────────── Filters + sort ───────────── */
function applyFilters(stocks) {
  const f = state.filters;
  const q = (f.search || '').trim().toLowerCase();
  return stocks.filter(s => {
    if (q) {
      const sym = (s.symbol || '').toLowerCase();
      const nam = (s.name || '').toLowerCase();
      if (!sym.includes(q) && !nam.includes(q)) return false;
    }
    if (f.minPrice > 0 && (s.ltp || 0) < f.minPrice) return false;
    if (f.maxPrice < Infinity && (s.ltp || 0) > f.maxPrice) return false;
    if ((s.change_pct || 0) < f.minChange) return false;
    if ((s.volume || 0) < f.minVolume) return false;
    const sig = s.ut_signal || 'NONE';
    if (f.signal !== 'ALL' && sig !== f.signal) return false;
    return true;
  });
}

function rowValue(s, key) {
  switch (key) {
    case 'symbol':      return (s.symbol || '').toLowerCase();
    case 'name':        return (s.name || '').toLowerCase();
    case 'open':        return s.day_open ?? 0;
    case 'high':        return s.day_high ?? 0;
    case 'low':         return s.day_low ?? 0;
    case 'prev':        return s.previous_close ?? 0;
    case 'signal':      return s.ut_signal || '';
    case 'signal_time': return s.signal_time || '';
    default:            return Number(s[key]) || 0;
  }
}
function applySort(rows) {
  const { key, dir } = state.sort;
  const mul = dir === 'asc' ? 1 : -1;
  return rows.slice().sort((a, b) => {
    const va = rowValue(a, key), vb = rowValue(b, key);
    if (typeof va === 'string' || typeof vb === 'string') {
      return String(va).localeCompare(String(vb)) * mul;
    }
    return (va - vb) * mul;
  });
}

/* ───────────── Mini price charts ───────────── */
function miniCandleSVG(candles, fallbackValues, width = 108, height = 40) {
  // Dashboard sparklines use the actual OHLCV bars cached by the backend.
  // Candles and volume columns are real market data, not generated decoration.
  const rows = (candles || []).filter(c =>
    c && [c.open, c.high, c.low, c.close].every(v => Number.isFinite(Number(v)))
  ).slice(-18);
  if (rows.length >= 2) {
    const top = Math.max(...rows.map(c => Number(c.high)));
    const bottom = Math.min(...rows.map(c => Number(c.low)));
    const range = top - bottom || Math.max(Math.abs(top) * 0.001, 0.01);
    const chartTop = 2, chartBottom = 29, volumeTop = 32, volumeBottom = 39;
    const y = price => chartBottom - ((Number(price) - bottom) / range) * (chartBottom - chartTop);
    const maxVolume = Math.max(1, ...rows.map(c => Number(c.volume) || 0));
    const slot = width / rows.length;
    const bodyWidth = Math.max(2, Math.min(4.1, slot * 0.62));
    const candlesMarkup = rows.map((c, i) => {
      const open = Number(c.open), close = Number(c.close);
      const high = Number(c.high), low = Number(c.low);
      const rising = close >= open;
      const color = rising ? '#f2f2f2' : '#858585';
      const x = (i * slot) + slot / 2;
      const bodyY = Math.min(y(open), y(close));
      const bodyH = Math.max(1.5, Math.abs(y(open) - y(close)));
      const volH = Math.max(1, ((Number(c.volume) || 0) / maxVolume) * (volumeBottom - volumeTop));
      return `<g opacity=".96"><line x1="${x.toFixed(2)}" y1="${y(high).toFixed(2)}" x2="${x.toFixed(2)}" y2="${y(low).toFixed(2)}" stroke="${color}" stroke-width="1"/><rect x="${(x-bodyWidth/2).toFixed(2)}" y="${bodyY.toFixed(2)}" width="${bodyWidth.toFixed(2)}" height="${bodyH.toFixed(2)}" rx=".6" fill="${color}"/><rect x="${(x-bodyWidth/2).toFixed(2)}" y="${(volumeBottom-volH).toFixed(2)}" width="${bodyWidth.toFixed(2)}" height="${volH.toFixed(2)}" rx=".5" fill="${color}" opacity=".36"/></g>`;
    }).join('');
    const grid = [9, 19, 29].map(gy =>
      `<line x1="0" y1="${gy}" x2="${width}" y2="${gy}" stroke="#777777" stroke-opacity=".34" stroke-width=".45"/>`
    ).join('');
    return `<svg class="mini-candle-chart" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="Recent intraday candlesticks and volume">${grid}${candlesMarkup}</svg>`;
  }
  return sparkSVG(fallbackValues, width, height);
}

function sparkSVG(values, width = 64, height = 20) {
  if (!values || values.length < 2) return '<span class="spark-empty">Collecting</span>';
  const clean = values.map(Number).filter(Number.isFinite);
  if (clean.length < 2) return '<span class="spark-empty">—</span>';
  const min = Math.min(...clean), max = Math.max(...clean);
  const range = max - min || Math.max(Math.abs(max) * 0.001, 0.01);
  const pad = 3, step = width / (clean.length - 1);
  const coords = clean.map((v, i) => {
    const x = i * step;
    const y = height - pad - ((v - min) / range) * (height - pad * 2);
    return [x, y];
  });
  const points = coords.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  const area = `0,${height} ${points} ${width},${height}`;
  const isUp = clean[clean.length - 1] >= clean[0];
  const color = isUp ? '#35d6a2' : '#ff7184';
  const last = coords[coords.length - 1];
  return `<svg class="spark" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="Recent price movement"><polygon points="${area}" fill="${color}" opacity=".12"/><polyline points="${points}" fill="none" stroke="${color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/><circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="2" fill="${color}"/></svg>`;
}

/* ───────────── Summary strip ───────────── */
function renderSummary(rows) {
  const advancingCount = rows.filter(s => (Number(s.change_pct) || 0) > 0).length;
  $('sum-count').textContent = advancingCount;
  if (!rows.length) {
    $('sum-avg').textContent = '—';
    $('sum-avg').className = 'metric-value';
    $('sum-top').textContent = '—';
    $('sum-top').className = 'metric-value metric-value-compact';
    $('sum-vol').textContent = '—';
    $('sum-buys').textContent = '0';
    $('sum-sells').textContent = '0';
    return;
  }
  const top = rows.reduce((a, b) =>
    (Number(b.change_pct) || 0) > (Number(a.change_pct) || 0) ? b : a);
  $('sum-top').textContent = `${top.symbol} ${fmtPct(top.change_pct)}`;
  $('sum-top').className = 'metric-value metric-value-compact ' + ((Number(top.change_pct) || 0) >= 0 ? 'up' : 'down');

  const totalVol = rows.reduce((s, x) => s + (Number(x.volume) || 0), 0);
  $('sum-vol').textContent = fmtVol(totalVol);

  const avg = rows.reduce((s, x) => s + (Number(x.change_pct) || 0), 0) / rows.length;
  $('sum-avg').textContent = fmtPct(avg);
  $('sum-avg').className = 'metric-value ' + (avg >= 0 ? 'up' : 'down');

  $('sum-buys').textContent = rows.filter(s => s.ut_signal === 'BUY').length;
  $('sum-sells').textContent = rows.filter(s => s.ut_signal === 'SELL').length;
}

/* ───────────── Dashboard table ───────────── */
function renderDashboard() {
  const rows = applySort(applyFilters(state.stocks));
  renderSummary(rows);
  const visibleCount = $('visible-count');
  if (visibleCount) visibleCount.textContent = `${rows.length} ${rows.length === 1 ? 'stock' : 'stocks'}`;

  const tbody = $('stocks-body');
  if (!rows.length) {
    tbody.innerHTML = `<tr class="empty-row"><td colspan="12">${state.stocks.length
      ? 'No stocks match the current filters'
      : 'Waiting for live market data…'}</td></tr>`;
    return;
  }

  const frag = document.createDocumentFragment();
  rows.forEach(s => {
    const tr = document.createElement('tr');
    tr.dataset.key = s.instrument_key;
    if (s.instrument_key === state.selected) tr.classList.add('selected');
    const chg = Number(s.change_pct) || 0;
    const sig = s.ut_signal || '';
    const company = s.name && s.name !== s.symbol ? s.name : 'NSE · EQUITY';
    tr.innerHTML = `
      <td class="td-sym"><div class="symbol-cell"><span class="symbol-code">${esc(s.symbol || s.instrument_key)}</span><span class="symbol-name">${esc(company)}</span></div></td>
      <td class="td-spark">${miniCandleSVG(s.mini_candles, s.spark)}</td>
      <td class="num price-cell">₹${fmt(s.ltp)}</td>
      <td class="num change-cell"><span class="change-pill ${chg >= 0 ? 'up' : 'down'}">${fmtPct(chg)}</span></td>
      <td class="num">${s.day_open != null ? fmt(s.day_open) : '—'}</td>
      <td class="num up">${s.day_high != null ? fmt(s.day_high) : '—'}</td>
      <td class="num down">${s.day_low != null ? fmt(s.day_low) : '—'}</td>
      <td class="num">${s.previous_close != null ? fmt(s.previous_close) : '—'}</td>
      <td class="num">${fmtVol(s.volume)}</td>
      <td class="num">${s.atp != null ? fmt(s.atp) : '—'}</td>
      <td class="signal-cell">${sig ? `<span class="sig-badge ${esc(sig)}">${esc(sig)}</span>` : '<span class="spark-empty">—</span>'}</td>
      <td class="num signal-time">${s.signal_time ? formatTime(s.signal_time) : '—'}</td>`;
    frag.appendChild(tr);
  });
  tbody.innerHTML = '';
  tbody.appendChild(frag);

  document.querySelectorAll('.stock-table thead th[data-sort]').forEach(th => {
    const isSorted = th.dataset.sort === state.sort.key;
    th.classList.toggle('sorted', isSorted);
    th.classList.toggle('asc', isSorted && state.sort.dir === 'asc');
    th.classList.toggle('desc', isSorted && state.sort.dir === 'desc');
  });
}

/* ───────────── Chart view ───────────── */
function toKLineBars(candles) {
  const seen = new Set();
  const bars = [];
  for (const c of (candles || [])) {
    const ts = new Date(c[0]).getTime();
    if (!isFinite(ts) || seen.has(ts)) continue;
    const close = Number(c[4]);
    if (!isFinite(close)) continue;
    seen.add(ts);
    bars.push({
      timestamp: ts,
      open: Number(c[1]), high: Number(c[2]), low: Number(c[3]),
      close, volume: Number(c[5]) || 0,
    });
  }
  bars.sort((a, b) => a.timestamp - b.timestamp);
  return bars;
}

function calcRSI(closes, period = 14) {
  if (closes.length < period + 1) return null;
  let gains = 0, losses = 0;
  for (let i = 1; i <= period; i++) {
    const d = closes[i] - closes[i - 1];
    if (d >= 0) gains += d; else losses -= d;
  }
  let avgGain = gains / period, avgLoss = losses / period;
  for (let i = period + 1; i < closes.length; i++) {
    const d = closes[i] - closes[i - 1];
    avgGain = (avgGain * (period - 1) + Math.max(d, 0)) / period;
    avgLoss = (avgLoss * (period - 1) + Math.max(-d, 0)) / period;
  }
  if (avgLoss === 0) return 100;
  return 100 - 100 / (1 + avgGain / avgLoss);
}

function disposeChart() {
  try { if (state.chart) klinecharts.dispose($('kline-chart')); } catch (_) {}
  state.chart = null;
  state.pushBar = null;
}

function applyIndicator(name, paneType, on) {
  const chart = state.chart;
  if (!chart) return;
  try {
    if (on) {
      if (paneType === 'main') chart.createIndicator({ name, paneId: 'candle_pane' }, true);
      else chart.createIndicator(name);
    } else {
      chart.removeIndicator({ name });
    }
  } catch (e) { console.warn('indicator toggle failed', name, e); }
}

function applyAllIndicators() {
  document.querySelectorAll('.ind-btn').forEach(btn => {
    const name = btn.dataset.ind;
    const pane = btn.dataset.pane;
    const on = state.activeIndicators.has(name);
    btn.classList.toggle('active', on);
    if (on) applyIndicator(name, pane, true);
  });
}

function initChart(meta) {
  disposeChart();
  const el = $('kline-chart');
  const chart = klinecharts.init(el, {
    styles: 'dark',
    locale: 'en-US',
    timezone: 'Asia/Kolkata',
  });
  state.chart = chart;

  try {
    chart.setStyles({
      grid: {
        horizontal: { color: '#303030', style: 'solid' },
        vertical:   { color: '#242424', style: 'solid' },
      },
      candle: {
        bar: {
          upColor: '#f5f5f5', downColor: '#777777',
          upBorderColor: '#f5f5f5', downBorderColor: '#777777',
          upWickColor: '#f5f5f5', downWickColor: '#777777',
        },
      },
      xAxis: { tickText: { size: 14, color: '#f0f0f0' } },
      yAxis: { tickText: { size: 14, color: '#f0f0f0' } },
    });
  } catch (_) {}

  try { chart.removeIndicator(); } catch (_) {}
  applyAllIndicators();

  chart.setSymbol({
    ticker: meta.symbol || state.selected || '—',
    pricePrecision: 2,
    volumePrecision: 0,
  });
  chart.setPeriod({ span: state.timeframe || 5, type: 'minute' });

  chart.setDataLoader({
    getBars: ({ callback }) => {
      callback(state.chartBars, { forward: false, backward: false });
    },
    subscribeBar: ({ callback }) => { state.pushBar = callback; },
    unsubscribeBar: () => { state.pushBar = null; },
  });

  // Auto-focus: candlesticks with comfortable spacing, scrolled to the latest bar
  setTimeout(() => {
    try { chart.setBarSpace?.(7); } catch (_) {}
    try { chart.scrollToRealTime(); } catch (_) {}
  }, 80);
}

function showChartEmpty(text) {
  $('chart-empty').classList.remove('hidden');
  $('chart-empty-text').textContent = text;
}
function hideChartEmpty() { $('chart-empty').classList.add('hidden'); }

function renderChartHeader(meta) {
  const s = getSelected();
  const sym = (s && s.symbol) || meta?.symbol || state.chartKey;
  const name = (s && s.name) || meta?.name || '';
  $('chart-symbol').textContent = sym;
  $('chart-name').textContent = name;
  const crumb = $('chart-breadcrumb-symbol');
  if (crumb) crumb.textContent = sym || 'STOCK';

  if (s) {
    const chg = Number(s.change_pct) || 0;
    $('chart-ltp').textContent = '₹' + fmt(s.ltp);
    $('chart-ltp').className = 'chart-ltp ' + (chg >= 0 ? 'up' : 'down');
    $('chart-chg').textContent = fmtPct(chg);
    $('chart-chg').className = 'chart-chg ' + (chg >= 0 ? 'up' : 'down');
    const sig = s.ut_signal || '';
    $('chart-sig').innerHTML = sig
      ? `<span class="sig-badge ${esc(sig)}">${esc(sig)}</span>` : '';
  } else {
    $('chart-ltp').textContent = '—';
    $('chart-ltp').className = 'chart-ltp';
    $('chart-chg').textContent = '';
    $('chart-chg').className = 'chart-chg';
    $('chart-sig').innerHTML = '';
  }
}

function renderChartStats() {
  const s = getSelected();
  const bars = state.chartBars || [];
  if (!bars.length && !s) { $('chart-stats').innerHTML = ''; return; }
  const last = bars[bars.length - 1];
  const closes = bars.map(b => b.close);
  const rsi = calcRSI(closes, 14);

  const open = s?.day_open ?? last?.open;
  const high = s?.day_high ?? last?.high;
  const low  = s?.day_low  ?? last?.low;
  const prev = s?.previous_close
    ?? (bars.length > 1 ? bars[bars.length - 2].close : null);
  const vol  = s?.volume ?? last?.volume;

  const item = (label, value, cls = '') =>
    `<span class="stat"><span class="stat-label">${label}</span>` +
    `<span class="stat-value ${cls}">${value}</span></span>`;

  $('chart-stats').innerHTML = [
    item('Open', open != null ? fmt(open) : '—'),
    item('High', high != null ? fmt(high) : '—', 'up'),
    item('Low',  low  != null ? fmt(low)  : '—', 'down'),
    item('Prev', prev != null ? fmt(prev) : '—'),
    item('Volume', vol != null ? fmtVol(vol) : '—'),
    item('RSI 14', rsi != null ? rsi.toFixed(1) : '—',
      rsi != null ? (rsi >= 70 ? 'down' : rsi <= 30 ? 'up' : '') : ''),
    item('Bars', bars.length),
  ].join('');
}

async function openChart(key) {
  if (!key) return;
  state.selected = key;
  state.chartKey = key;
  state.chartBars = [];
  state.chartMeta = null;
  state.lastBarSig = '';
  state._selSig = '';

  $('dashboard-view').classList.add('hidden');
  $('chart-view').classList.remove('hidden');
  renderChartHeader(null);
  showChartEmpty('Loading chart…');

  try {
    const data = await apiGet('/api/chart?key=' + encodeURIComponent(key));
    if (state.chartKey !== key) return;
    state.chartMeta = data;
    state.chartBars = toKLineBars(data.candles);

    if (state.chartBars.length < 2) {
      showChartEmpty('Not enough candles to draw a chart');
      renderChartHeader(data);
      return;
    }
    hideChartEmpty();
    renderChartHeader(data);
    initChart(data);
    renderChartStats();
    state.lastChartFetch = Date.now();
    state.lastBarSig = barSig(state.chartBars);
  } catch (e) {
    if (!String(e.message).includes('No candles')) console.warn(e);
    showChartEmpty(e.message || 'No chart data');
  }
}

function closeChart() {
  disposeChart();
  state.chartKey = null;
  $('chart-view').classList.add('hidden');
  $('dashboard-view').classList.remove('hidden');
  renderDashboard();
}

function barSig(bars) {
  if (!bars.length) return '';
  const b = bars[bars.length - 1];
  return `${b.timestamp}|${b.close}|${b.volume}|${bars.length}`;
}

async function refreshChartData() {
  const key = state.chartKey;
  if (!key || !state.chart) return;
  if (Date.now() - state.lastChartFetch < 5000) return;
  state.lastChartFetch = Date.now();
  try {
    const data = await apiGet('/api/chart?key=' + encodeURIComponent(key));
    if (state.chartKey !== key) return;
    const bars = toKLineBars(data.candles);
    if (bars.length < 2) return;
    const sig = barSig(bars);
    if (sig === state.lastBarSig) return;
    state.lastBarSig = sig;
    state.chartBars = bars;
    if (state.pushBar) {
      const start = Math.max(0, bars.length - 3);
      for (let i = start; i < bars.length; i++) {
        try { state.pushBar(bars[i]); } catch (_) {}
      }
    }
    renderChartStats();
  } catch (_) {}
}

function getSelected() {
  return state.stocks.find(s => s.instrument_key === state.selected) || null;
}

/* ───────────── Week modal ───────────── */
async function openWeek() {
  openModal('week-modal');
  $('week-content').innerHTML =
    '<div style="padding:36px;text-align:center"><div class="spinner" style="margin:0 auto 10px"></div>' +
    '<div style="color:var(--muted);font-size:14px">Loading history…</div></div>';
  $('week-tabs').innerHTML = '';
  try {
    const data = await apiGet('/api/week?min_price=' + Number($('minPrice').value || 0) +
      '&min_volume=' + Number($('minVolume').value || 0));
    state.days = data.days || [];
    renderWeek();
  } catch (e) {
    $('week-content').innerHTML =
      `<div style="padding:24px;color:var(--muted)">Failed: ${esc(e.message)}</div>`;
  }
}

function renderWeek() {
  const days = state.days || [];
  if (!days.length) {
    $('week-content').innerHTML =
      '<div style="padding:24px;color:var(--muted)">No historical data yet</div>';
    return;
  }
  const tabs = $('week-tabs');
  tabs.innerHTML = '';
  days.forEach((d, i) => {
    const b = document.createElement('button');
    b.className = 'week-tab' + (i === days.length - 1 ? ' active' : '');
    b.textContent = d.is_today ? 'Today' : dayName(d.date);
    b.onclick = () => {
      tabs.querySelectorAll('.week-tab').forEach(x => x.classList.remove('active'));
      b.classList.add('active');
      showWeekDay(i);
    };
    tabs.appendChild(b);
  });
  showWeekDay(days.length - 1);
}

function showWeekDay(idx) {
  const days = state.days || [];
  const d = days[idx];
  if (!d) return;
  const q = ($('search').value || '').trim().toLowerCase();
  const found = s => `${s.symbol || ''} ${s.name || ''}`.toLowerCase().includes(q);
  const top = (d.top || []).filter(found);

  $('week-content').innerHTML = `
    <div class="week-day-header">
      <span style="font-weight:600;color:var(--text)">${esc(dayName(d.date))}${d.is_today ? ' · Today' : ''}</span>
      <span class="up">▲ ${d.advancers} advancing</span>
      <span class="down">▼ ${d.decliners} declining</span>
    </div>
    ${top.length ? top.map((r, i) => `
      <div class="week-row" data-key="${esc(r.key)}">
        <div class="week-sym">${i + 1}. ${esc(r.symbol)}</div>
        <div class="week-spark">${sparkSVG(r.spark, 84, 22)}</div>
        <div class="week-price">₹${fmt(r.close)}</div>
        <div class="week-chg ${r.change_pct >= 0 ? 'up' : 'down'}">${fmtPct(r.change_pct)}</div>
      </div>
    `).join('') : '<div style="padding:24px;color:var(--muted)">No matches for the current search</div>'}
  `;
  $('week-content').querySelectorAll('.week-row').forEach(el => {
    el.onclick = () => {
      closeModal('week-modal');
      openChart(el.dataset.key);
    };
  });
}

/* ───────────── Settings modal ───────────── */
function openSettings() {
  $('in-keyvalue').value = state.settings.key_value ?? 2.0;
  $('in-atrperiod').value = state.settings.atr_period ?? 10;
  openModal('settings-modal');
}
async function saveSettings() {
  const btn = $('btn-save-settings');
  btn.disabled = true;
  btn.textContent = 'Saving…';
  try {
    const kv = parseFloat($('in-keyvalue').value);
    const ap = parseInt($('in-atrperiod').value, 10);
    const res = await apiPost('/api/settings', { key_value: kv, atr_period: ap });
    state.settings = res.settings || state.settings;
    closeModal('settings-modal');
    toast(res.message || 'Settings saved', 'ok');
    if (state.chartKey) refreshChartData();
  } catch (e) {
    toast('Failed: ' + e.message, 'err', 4200);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Save & Recalculate';
  }
}

/* ───────────── Polling ───────────── */
async function pollStocks() {
  try {
    const data = await apiGet('/api/stocks');
    state.stocks = data.stocks || [];
    state._status = data.status || {};
    state.settings = data.settings || state.settings;
    state.timeframe = data.timeframe || state.timeframe;

    renderStatus();

    const dashboardVisible = !$('dashboard-view').classList.contains('hidden');
    if (dashboardVisible) {
      renderDashboard();
    } else {
      renderChartHeader(state.chartMeta);
      renderChartStats();
      const sel = getSelected();
      if (sel && state.chart) {
        const sig = `${sel.candle?.close}|${sel.candle?.volume}|${sel.ltp}`;
        if (sig !== state._selSig) {
          state._selSig = sig;
          refreshChartData();
        }
      }
    }
  } catch (e) {
    state._status = { phase: 'error', message: e.message };
    renderStatus();
  } finally {
    setTimeout(pollStocks, 2000);
  }
}

async function pollWeek() {
  try {
    const data = await apiGet('/api/week?min_price=' + Number($('minPrice').value || 0) +
      '&min_volume=' + Number($('minVolume').value || 0));
    state.days = data.days || [];
    if (!$('week-modal').classList.contains('hidden')) renderWeek();
  } catch (_) {}
  finally { setTimeout(pollWeek, 30000); }
}

/* ───────────── Clock ───────────── */
function startClock() {
  const tick = () => {
    $('clock').textContent = new Date().toLocaleTimeString('en-IN',
      { hour12: false, timeZone: 'Asia/Kolkata' }) + ' IST';
  };
  tick();
  setInterval(tick, 1000);
}

/* ───────────── Events ───────────── */
function bindEvents() {
  let searchTimer;
  $('search').addEventListener('input', e => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.filters.search = e.target.value;
      renderDashboard();
    }, 180);
  });
  $('minPrice').addEventListener('input', e => {
    state.filters.minPrice = parseFloat(e.target.value) || 0;
    renderDashboard();
  });
  $('maxPrice').addEventListener('input', e => {
    state.filters.maxPrice = parseFloat(e.target.value) || Infinity;
    renderDashboard();
  });
  $('minChange').addEventListener('input', e => {
    const v = e.target.value;
    state.filters.minChange = v === '' ? -Infinity : parseFloat(v);
    renderDashboard();
  });
  $('minVolume').addEventListener('input', e => {
    state.filters.minVolume = parseFloat(e.target.value) || 0;
    renderDashboard();
  });
  $('signalFilter').addEventListener('change', e => {
    state.filters.signal = e.target.value;
    renderDashboard();
  });
  $('btn-reset').addEventListener('click', () => {
    state.filters = {
      search: '', minPrice: 0, maxPrice: Infinity,
      minChange: -Infinity, minVolume: 0, signal: 'ALL',
    };
    state.sort = { key: 'change_pct', dir: 'desc' };
    $('search').value = '';
    $('minPrice').value = '';
    $('maxPrice').value = '';
    $('minChange').value = '';
    $('minVolume').value = '';
    $('signalFilter').value = 'ALL';
    renderDashboard();
  });

  // Table sorting
  document.querySelectorAll('.stock-table thead th[data-sort]').forEach(th => {
    th.addEventListener('click', () => {
      const key = th.dataset.sort;
      if (state.sort.key === key) {
        state.sort.dir = state.sort.dir === 'asc' ? 'desc' : 'asc';
      } else {
        state.sort.key = key;
        state.sort.dir = (key === 'symbol' || key === 'name' || key === 'signal') ? 'asc' : 'desc';
      }
      renderDashboard();
    });
  });

  // Row click → open chart
  $('stocks-body').addEventListener('click', e => {
    const tr = e.target.closest('tr[data-key]');
    if (tr) openChart(tr.dataset.key);
  });

  // Chart view controls
  $('btn-back').addEventListener('click', closeChart);
  $('btn-close-chart').addEventListener('click', closeChart);
  $('btn-fit-latest').addEventListener('click', () => {
    try { state.chart?.scrollToRealTime(); } catch (_) {}
  });

  // Indicator toggles
  document.querySelectorAll('.ind-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const name = btn.dataset.ind;
      const pane = btn.dataset.pane;
      const on = !state.activeIndicators.has(name);
      if (on) state.activeIndicators.add(name);
      else state.activeIndicators.delete(name);
      btn.classList.toggle('active', on);
      applyIndicator(name, pane, on);
    });
  });

  // Header modals
  $('btn-week').addEventListener('click', openWeek);
  $('btn-settings').addEventListener('click', openSettings);
  $('btn-save-settings').addEventListener('click', saveSettings);

  // Modal close
  document.querySelectorAll('[data-close]').forEach(el => {
    el.addEventListener('click', () => closeModal(el.dataset.close));
  });
  document.querySelectorAll('.modal').forEach(m => {
    m.addEventListener('click', e => { if (e.target === m) m.classList.add('hidden'); });
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      document.querySelectorAll('.modal').forEach(m => m.classList.add('hidden'));
    }
  });

  window.addEventListener('resize', () => {
    try { state.chart?.resize(); } catch (_) {}
  });
}

/* ───────────── Init ───────────── */
function init() {
  bindEvents();
  startClock();
  renderDashboard();
  pollStocks();
  pollWeek();
}

document.addEventListener('DOMContentLoaded', init);