/* DesignSpace dashboard (Task #8).
 * Dependency-free browser client for the Task #6 REST API (/api/v1).
 * Shows current conditions, 24-hour history, device status, alerts, and manages activity profiles.
 * All text is inserted with textContent; nothing from the API is parsed as HTML.
 *
 * Task #10: the API key typed at sign-in is exchanged for a short-lived JWT
 * (POST /api/v1/auth/token). Only the JWT is sent with API requests and kept in sessionStorage;
 * the API key stays in memory for this page only, to renew the JWT before it expires.
 */
'use strict';

const POLL_MS = 15000;          // dashboard polling interval from the C4 architecture
const HISTORY_MS = 60000;       // history is heavier; refresh once a minute
const GAP_S = 90;               // break chart lines where readings are missing (no zero-filling)
const PAGE = 1000;              // API maximum page size
const MAX_PAGES = 30;           // safety cap for 24 h at short simulator intervals
const RENEW_BEFORE_S = 60;      // renew the JWT one minute before it expires
const SESSION_KEY = 'designspace-jwt';

const MEASUREMENTS = [
  { key: 'illuminance_lux', label: 'Light', unit: 'lx', digits: 0, color: '--light', bounds: [0, 65535] },
  { key: 'temperature_c', label: 'Temperature', unit: '°C', digits: 1, color: '--temp', bounds: [-40, 125] },
  { key: 'humidity_percent', label: 'Humidity', unit: '%', digits: 0, color: '--hum', bounds: [0, 100] },
];

const state = {
  token: null, tokenExpires: 0, apiKey: null, renewing: null, renewTimer: null, me: null, device: null, profiles: [], active: null, alerts: [],
  history: [], historyTruncated: false, editing: null, timers: [],
};

const $ = (id) => document.getElementById(id);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

/* ---------------------------------------------------------------- API ---- */

class ApiError extends Error {
  constructor(status, detail) { super(detail); this.status = status; }
}

function describeDetail(detail) {
  if (Array.isArray(detail)) {   // FastAPI/Pydantic validation errors
    return detail.map((d) => {
      const where = (d.loc || []).filter((p) => p !== 'body').join('.');
      return (where ? where + ': ' : '') + (d.msg || '').replace(/^Value error, /, '');
    }).join('; ');
  }
  return typeof detail === 'string' ? detail : 'Request failed';
}

async function api(path, { method = 'GET', body } = {}, retried = false) {
  const headers = { Authorization: 'Bearer ' + state.token };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let response;
  try {
    response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, 'Cannot reach the API. Is the Task #6 service running?');
  }
  if (response.status === 401) {
    // Expired or rejected JWT: get a fresh one once if the API key is still in memory.
    if (!retried && state.apiKey && await renewToken().catch(() => false)) {
      return api(path, { method, body }, true);
    }
    signOut('Your session has expired. Please sign in again.');
    throw new ApiError(401, 'Unauthorized');
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, describeDetail(data && data.detail));
  return data;
}

/* Exchange the API key for a JWT (Task #10). Returns true on success, false if the key is rejected. */
async function requestToken(apiKey) {
  let response;
  try {
    response = await fetch('/api/v1/auth/token', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ api_key: apiKey }) });
  } catch {
    throw new ApiError(0, 'Cannot reach the API. Is the Task #6 service running?');
  }
  if (response.status === 401 || response.status === 422) return false;
  const data = await response.json().catch(() => null);
  if (!response.ok || !data || !data.access_token) throw new ApiError(response.status, describeDetail(data && data.detail));
  setToken(data.access_token, Date.now() + data.expires_in * 1000);
  return true;
}

function setToken(token, expiresAt) {
  state.token = token;
  state.tokenExpires = expiresAt;
  try { sessionStorage.setItem(SESSION_KEY, JSON.stringify({ token, expiresAt })); } catch { /* storage unavailable */ }
  clearTimeout(state.renewTimer);
  if (state.apiKey) {
    const delay = Math.max(5000, expiresAt - Date.now() - RENEW_BEFORE_S * 1000);
    state.renewTimer = setTimeout(() => renewToken().catch(() => {}), delay);
  }
  const until = $('session-note');
  if (until) until.textContent = `Signed in with a JWT valid until ${fmtTime(expiresAt)}.`;
}

function renewToken() {
  if (!state.apiKey) return Promise.resolve(false);
  if (!state.renewing) {
    state.renewing = requestToken(state.apiKey).finally(() => { state.renewing = null; });
  }
  return state.renewing;
}

const root = () => `/api/v1/workspaces/${encodeURIComponent(state.me.workspace_id)}`;
const deviceRoot = () => `${root()}/devices/${encodeURIComponent(state.me.device_id)}`;

/* ------------------------------------------------------------- format ---- */

function fmtTime(value, withDate = false) {
  if (!value) return '—';
  const opts = { hour: '2-digit', minute: '2-digit', timeZone: state.me?.timezone || undefined };
  if (withDate) Object.assign(opts, { day: 'numeric', month: 'short' });
  else opts.second = '2-digit';
  try { return new Intl.DateTimeFormat(undefined, opts).format(new Date(value)); }
  catch { return new Date(value).toLocaleString(); }
}

function fmtValue(m, v) {
  return Number(v).toLocaleString(undefined, { minimumFractionDigits: m.digits, maximumFractionDigits: m.digits });
}

function ago(value) {
  const s = Math.round((Date.now() - new Date(value).getTime()) / 1000);
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  return `${Math.round(s / 3600)} h ago`;
}

function activeProfile() {
  return state.active ? state.profiles.find((p) => p.id === state.active.profile_id) || null : null;
}

function compare(value, range) {
  if (!range) return null;
  if (value < range.min) return 'Too low';
  if (value > range.max) return 'Too high';
  return 'In range';
}

/* ------------------------------------------------------------- render ---- */

function showBanner(text) {
  $('banner').textContent = text || '';
  $('banner').hidden = !text;
}

function renderHeader() {
  const me = state.me;
  $('workspace-name').textContent = me.workspace_name || me.workspace_id;
  $('workspace-meta').textContent = `Workspace ${me.workspace_id} · Device ${me.device_id} · Times in ${me.timezone}`;
  const d = state.device;
  const box = $('device-status');
  if (!d) { box.className = 'status is-off'; box.textContent = 'Status unknown'; return; }
  const text = {
    online: 'Sensor online',
    offline: d.last_fresh_received_at ? `Sensor offline · last reading ${ago(d.last_fresh_received_at)}` : 'Sensor offline',
    waiting: 'Waiting for first reading',
  }[d.status] || d.status;
  box.className = 'status ' + (d.status === 'online' ? 'is-ok' : d.status === 'offline' ? 'is-warn' : 'is-off');
  box.textContent = text;
}

function renderCurrent() {
  const box = $('current');
  box.replaceChildren();
  const d = state.device;
  const latest = d && d.latest_reading;
  const profile = activeProfile();
  $('active-summary').textContent = profile
    ? `Compared with “${profile.name}” (active since ${fmtTime(state.active.activated_at, true)})`
    : 'No active profile — readings are shown without comparison';
  $('simulated-note').textContent = latest && latest.simulated ? 'Current data comes from the Task #4 device simulator.' : '';

  if (!latest) {
    box.append(el('div', { class: 'empty span-3' }, 'No readings yet. The dashboard will update when the sensor reports.'));
    return;
  }
  const stale = d.stale;
  for (const m of MEASUREMENTS) {
    const value = latest[m.key];
    const range = profile && profile.ranges[m.key];
    const verdict = stale ? null : compare(value, range);
    let pill = null;
    if (stale) pill = el('span', { class: 'pill is-off' }, 'Not current');
    else if (verdict) pill = el('span', { class: 'pill ' + (verdict === 'In range' ? 'is-ok' : 'is-warn') }, verdict);
    box.append(el('article', { class: 'metric' + (stale ? ' stale' : ''), 'data-measurement': m.key },
      el('div', { class: 'label' },
        el('span', { class: 'swatch', style: `background: var(${m.color})` }), m.label),
      el('div', { class: 'value' }, fmtValue(m, value), el('small', {}, m.unit)),
      el('div', {}, pill),
      el('div', { class: 'range' },
        range ? `Preferred ${fmtValue(m, range.min)}–${fmtValue(m, range.max)} ${m.unit}` : 'No preferred range'),
      el('div', { class: 'range' }, `Measured ${fmtTime(latest.measured_at)}${stale ? ' — last known value' : ''}`)));
  }
}

function downsample(points, maxPoints) {
  if (points.length <= maxPoints) return points;
  const size = Math.ceil(points.length / maxPoints);
  const out = [];
  for (let i = 0; i < points.length; i += size) {
    const chunk = points.slice(i, i + size);
    out.push({ t: chunk[chunk.length - 1].t, v: chunk.reduce((s, p) => s + p.v, 0) / chunk.length,
      gapBefore: chunk.some((p) => p.gapBefore) });
  }
  return out;
}

function renderCharts() {
  const box = $('charts');
  box.replaceChildren();
  const rows = state.history;
  const end = Date.now();
  const start = end - 24 * 3600 * 1000;
  $('history-meta').textContent = rows.length
    ? `${rows.length.toLocaleString()} readings${state.historyTruncated ? ` (limit reached: first ${(MAX_PAGES * PAGE).toLocaleString()} shown)` : ''}; gaps are left empty`
    : '';
  if (!rows.length) {
    box.append(el('div', { class: 'empty' }, 'No readings in the last 24 hours.'));
    return;
  }
  const profile = activeProfile();
  const W = 640, H = 120, padL = 44, padR = 8, padT = 6, padB = 18;
  const x = (t) => padL + (t - start) / (end - start) * (W - padL - padR);
  const svgNS = 'http://www.w3.org/2000/svg';
  const s = (tag, attrs) => {
    const n = document.createElementNS(svgNS, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    return n;
  };

  for (const m of MEASUREMENTS) {
    let prev = null;
    const points = rows.map((r) => {
      const t = new Date(r.measured_at).getTime();
      const p = { t, v: r[m.key], gapBefore: prev !== null && (t - prev) / 1000 > GAP_S };
      prev = t;
      return p;
    });
    const series = downsample(points, 600);
    const range = profile && profile.ranges[m.key];
    let lo = Math.min(...series.map((p) => p.v)), hi = Math.max(...series.map((p) => p.v));
    if (range) { lo = Math.min(lo, range.min); hi = Math.max(hi, range.max); }
    const pad = (hi - lo || Math.abs(hi) || 1) * 0.1;
    lo -= pad; hi += pad;
    const y = (v) => padT + (1 - (v - lo) / (hi - lo)) * (H - padT - padB);

    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', role: 'img',
      'aria-label': `${m.label} over the last 24 hours` });
    if (range) {
      svg.append(s('rect', { class: 'band', x: padL, width: W - padL - padR,
        y: y(range.max), height: Math.max(0, y(range.min) - y(range.max)) }));
    }
    svg.append(s('line', { class: 'axis', x1: padL, x2: W - padR, y1: H - padB, y2: H - padB }));
    for (const v of [lo + pad, hi - pad]) {
      const t = s('text', { class: 'tick', x: padL - 6, y: y(v) + 3, 'text-anchor': 'end' });
      t.textContent = fmtValue(m, v);
      svg.append(t);
    }
    for (let h = 0; h <= 24; h += 6) {
      const t0 = start + h * 3600 * 1000;
      const t = s('text', { class: 'tick', x: x(t0), y: H - 4, 'text-anchor': h === 0 ? 'start' : h === 24 ? 'end' : 'middle' });
      t.textContent = h === 24 ? 'now' : fmtTime(t0, false).slice(0, 5);
      svg.append(t);
    }
    let d = '';
    series.forEach((p, i) => { d += `${i === 0 || p.gapBefore ? 'M' : 'L'}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`; });
    svg.append(s('path', { class: 'line', d, stroke: `var(${m.color})` }));

    const cursor = s('line', { class: 'cursor', y1: padT, y2: H - padB, visibility: 'hidden' });
    svg.append(cursor);
    const readout = el('span', {}, `latest ${fmtValue(m, points[points.length - 1].v)} ${m.unit}`);
    svg.addEventListener('mousemove', (ev) => {
      const box2 = svg.getBoundingClientRect();
      const t = start + ((ev.clientX - box2.left) / box2.width * W - padL) / (W - padL - padR) * (end - start);
      let best = series[0];
      for (const p of series) if (Math.abs(p.t - t) < Math.abs(best.t - t)) best = p;
      cursor.setAttribute('x1', x(best.t)); cursor.setAttribute('x2', x(best.t));
      cursor.setAttribute('visibility', 'visible');
      readout.textContent = `${fmtTime(best.t)} · ${fmtValue(m, best.v)} ${m.unit}`;
    });
    svg.addEventListener('mouseleave', () => {
      cursor.setAttribute('visibility', 'hidden');
      readout.textContent = `latest ${fmtValue(m, points[points.length - 1].v)} ${m.unit}`;
    });
    box.append(el('figure', { class: 'chart', style: 'margin:0' }, el('h3', {}, `${m.label} (${m.unit})`, readout), svg));
  }
}

function renderAlerts() {
  const list = $('alerts');
  list.replaceChildren();
  if (!state.active) {
    list.append(el('li', { class: 'muted' }, 'Activate a profile to receive alerts.'));
    return;
  }
  if (!state.alerts.length) {
    list.append(el('li', { class: 'muted' }, 'No sustained deviations since the profile was activated.'));
    return;
  }
  const items = [...state.alerts].sort((a, b) =>
    (a.resolved_at ? 1 : 0) - (b.resolved_at ? 1 : 0) || new Date(b.triggered_at) - new Date(a.triggered_at));
  for (const a of items) {
    const m = MEASUREMENTS.find((x) => x.key === a.measurement) || { label: a.measurement, unit: '', digits: 1 };
    const low = a.observed_value < a.preferred_range.min;
    list.append(el('li', {},
      el('strong', {}, `${m.label} ${low ? 'too low' : 'too high'}`,
        el('span', { class: 'pill ' + (a.resolved_at ? 'is-ok' : 'is-warn') }, a.resolved_at ? 'Resolved' : 'Ongoing')),
      el('span', { class: 'small' }, `${fmtValue(m, a.observed_value)} ${m.unit} (preferred ${fmtValue(m, a.preferred_range.min)}–${fmtValue(m, a.preferred_range.max)} ${m.unit})`),
      el('span', { class: 'small muted' },
        `Outside since ${fmtTime(a.started_at, true)}, alert at ${fmtTime(a.triggered_at)}` +
        (a.resolved_at ? `, back in range ${fmtTime(a.resolved_at)}` : ''))));
  }
}

function renderProfiles() {
  const box = $('profiles');
  box.replaceChildren();
  if (!state.profiles.length) {
    box.append(el('div', { class: 'empty' }, 'No profiles yet. Create one for an activity such as sketching or reviewing samples.'));
    return;
  }
  for (const p of state.profiles) {
    const isActive = state.active && state.active.profile_id === p.id;
    box.append(el('article', { class: 'profile' + (isActive ? ' active' : ''), 'data-profile': p.name },
      el('header', {}, el('h3', {}, p.name), isActive ? el('span', { class: 'pill is-ok' }, 'Active') : null),
      el('dl', {}, ...MEASUREMENTS.flatMap((m) => [
        el('dt', {}, m.label),
        el('dd', {}, `${fmtValue(m, p.ranges[m.key].min)}–${fmtValue(m, p.ranges[m.key].max)} ${m.unit}`)])),
      el('div', { class: 'actions' },
        isActive
          ? el('button', { type: 'button', class: 'ghost', onclick: () => run(deactivate) }, 'Deactivate')
          : el('button', { type: 'button', class: 'primary', onclick: () => run(() => activate(p)) }, 'Activate'),
        el('button', { type: 'button', class: 'link', onclick: () => openProfile(p) }, 'Edit'),
        el('button', { type: 'button', class: 'link danger', onclick: () => run(() => removeProfile(p)) }, 'Delete'))));
  }
}

function renderAll() {
  renderHeader(); renderCurrent(); renderCharts(); renderAlerts(); renderProfiles();
}

/* ------------------------------------------------------------ loading ---- */

async function loadLive() {
  const [device, profiles, active, alerts] = await Promise.all([
    api(deviceRoot()), api(`${root()}/profiles`), api(`${root()}/active-profile`), api(`${root()}/alerts`)]);
  Object.assign(state, { device, profiles, active, alerts: alerts.items });
}

async function loadHistory() {
  const end = new Date();
  const start = new Date(end.getTime() - 24 * 3600 * 1000);
  const q = `start=${encodeURIComponent(start.toISOString())}&end=${encodeURIComponent(end.toISOString())}&limit=${PAGE}`;
  // Pages are returned oldest-first; follow next_offset until the period is complete.
  const pages = [];
  let next = 0;
  while (next !== null && pages.length < MAX_PAGES) {
    const page = await api(`${deviceRoot()}/readings?${q}&offset=${next}`);
    pages.push(page.items);
    next = page.next_offset;
  }
  state.historyTruncated = next !== null;
  state.history = pages.flat();
}

async function refresh({ history = false } = {}) {
  try {
    await loadLive();
    if (history) await loadHistory();
    showBanner('');
    renderAll();
  } catch (err) {
    if (err.status !== 401) showBanner(err.message + (err.status === 503 ? ' (database unavailable)' : ''));
  }
}

async function run(action) {
  try {
    await action();
    await refresh();
  } catch (err) {
    if (err.status !== 401) showBanner(err.message);
  }
}

/* ------------------------------------------------------------ actions ---- */

async function activate(p) { await api(`${root()}/active-profile/${p.id}`, { method: 'PUT' }); }
async function deactivate() { await api(`${root()}/active-profile`, { method: 'DELETE' }); }

async function removeProfile(p) {
  if (!window.confirm(`Delete profile “${p.name}”?`)) return;
  await api(`${root()}/profiles/${p.id}`, { method: 'DELETE' });
}

function openProfile(profile = null) {
  state.editing = profile;
  const form = $('profile-form');
  form.reset();
  $('profile-error').hidden = true;
  $('profile-dialog-title').textContent = profile ? `Edit “${profile.name}”` : 'New profile';
  if (profile) {
    form.elements.name.value = profile.name;
    for (const m of MEASUREMENTS) {
      form.elements[`${m.key}.min`].value = profile.ranges[m.key].min;
      form.elements[`${m.key}.max`].value = profile.ranges[m.key].max;
    }
  }
  $('profile-dialog').showModal();
  form.elements.name.focus();
}

function readProfileForm() {
  const f = $('profile-form').elements;
  const name = f.name.value.trim();
  if (!name) throw new Error('Name is required.');
  const ranges = {};
  for (const m of MEASUREMENTS) {
    const min = f[`${m.key}.min`].value, max = f[`${m.key}.max`].value;
    if (min === '' || max === '') throw new Error(`${m.label}: enter both minimum and maximum.`);
    const r = { min: Number(min), max: Number(max) };
    if (!Number.isFinite(r.min) || !Number.isFinite(r.max)) throw new Error(`${m.label}: enter numbers.`);
    if (r.min >= r.max) throw new Error(`${m.label}: minimum must be lower than maximum.`);
    if (r.min < m.bounds[0] || r.max > m.bounds[1])
      throw new Error(`${m.label}: values must be within ${m.bounds[0]}–${m.bounds[1]} ${m.unit}.`);
    ranges[m.key] = r;
  }
  return { name, ranges };
}

async function saveProfile(ev) {
  ev.preventDefault();
  const error = $('profile-error');
  error.hidden = true;
  let body;
  try { body = readProfileForm(); } catch (e) { error.textContent = e.message; error.hidden = false; return; }
  $('profile-save').disabled = true;
  try {
    if (state.editing) await api(`${root()}/profiles/${state.editing.id}`, { method: 'PUT', body });
    else await api(`${root()}/profiles`, { method: 'POST', body });
    $('profile-dialog').close();
    await refresh({ history: false });
  } catch (e) {
    if (e.status !== 401) {
      error.textContent = e.status === 409 ? 'A profile with this name already exists.' : e.message;
      error.hidden = false;
    }
  } finally {
    $('profile-save').disabled = false;
  }
}

/* ------------------------------------------------------------ session ---- */

function stopTimers() { state.timers.forEach(clearInterval); state.timers = []; }

function signOut(message) {
  stopTimers();
  clearTimeout(state.renewTimer);
  try { sessionStorage.removeItem(SESSION_KEY); } catch { /* storage unavailable */ }
  Object.assign(state, { token: null, tokenExpires: 0, apiKey: null, renewing: null, renewTimer: null,
    me: null, device: null, profiles: [], active: null, alerts: [], history: [] });
  $('app-view').hidden = true;
  $('login-view').hidden = false;
  $('login-error').textContent = message || '';
  $('login-error').hidden = !message;
}

async function signIn(apiKey) {
  state.apiKey = apiKey;
  try {
    if (!(await requestToken(apiKey))) {
      signOut('This API key was not accepted.');
      return;
    }
  } catch (err) {
    signOut(err.message);
    return;
  }
  await start();
}

async function start() {
  try {
    state.me = await api('/api/v1/workspace');
  } catch (err) {
    if (err.status !== 401) signOut(err.message);
    return;
  }
  $('login-view').hidden = true;
  $('app-view').hidden = false;
  setToken(state.token, state.tokenExpires);   // shows the session note now that the time zone is known
  await refresh({ history: true });
  stopTimers();
  state.timers.push(setInterval(() => refresh(), POLL_MS));
  state.timers.push(setInterval(() => refresh({ history: true }), HISTORY_MS));
}

document.addEventListener('DOMContentLoaded', () => {
  $('login-form').addEventListener('submit', (ev) => {
    ev.preventDefault();
    const apiKey = $('token').value.trim();
    $('token').value = '';
    if (apiKey) signIn(apiKey);
  });
  $('logout').addEventListener('click', () => signOut());
  $('refresh').addEventListener('click', () => refresh({ history: true }));
  $('new-profile').addEventListener('click', () => openProfile());
  $('profile-cancel').addEventListener('click', () => $('profile-dialog').close());
  $('profile-form').addEventListener('submit', saveProfile);

  // After a page reload only the JWT is available; reuse it until it expires.
  let saved = null;
  try { saved = JSON.parse(sessionStorage.getItem(SESSION_KEY) || 'null'); } catch { /* storage unavailable */ }
  if (saved && saved.token && saved.expiresAt > Date.now() + 10000) {
    state.token = saved.token;
    state.tokenExpires = saved.expiresAt;
    start();
  } else {
    signOut();
  }
});
