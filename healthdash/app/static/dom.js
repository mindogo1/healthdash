// Small helpers. Everything goes in as text nodes, so names from other apps can never become markup.
const SVG = 'http://www.w3.org/2000/svg';

function make(node, props, kids) {
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'c') node.style.setProperty('--c', v);
    else if (k === 'css') for (const [p, x] of Object.entries(v)) node.style.setProperty(p, x);
    else if (k === 'value') node.value = v;
    else node.setAttribute(k, v === true ? '' : v);
  }
  node.append(...kids.flat(4).filter(x => x != null && x !== false));
  return node;
}
export const h = (tag, props, ...kids) => make(document.createElement(tag), props, kids);
export const s = (tag, props, ...kids) => make(document.createElementNS(SVG, tag), props, kids);
export const $ = id => document.getElementById(id);

// Sent along with every request, so a page left open cannot write into the data of whoever signed in later.
let person;
export const setPerson = id => { person = id; };

// The companion app puts its own connection, pairing page and menu in here. Empty in a browser.
export const platform = {};
export const api = (path, method = 'GET', data) => (platform.api || fromServer)(path, method, data);

async function fromServer(path, method, data) {
  let res;
  const file = data instanceof Blob;
  try {
    res = await fetch('api/' + path, {
      method, headers: { 'X-Requested-With': 'HealthDash', ...(person ? { 'X-Person': person } : {}), ...(data === undefined ? {} : { 'Content-Type': file ? 'application/octet-stream' : 'application/json' }) },
      body: data === undefined || file ? data : JSON.stringify(data),
    });
  } catch { throw new Error('No connection to HealthDash.'); }
  const out = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(out.error || `Something went wrong (${res.status}).`), { status: res.status, setup: out.setup });
  return out;
}

let toastTimer;
export function toast(message, action) {
  const t = $('toast');
  t.replaceChildren(message, ...(action ? [h('button', { onclick() { t.classList.remove('on'); action.run(); } }, action.label)] : []));
  t.classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('on'), action ? 7000 : 3200);
}

// ---- dates and numbers ----
export const toDate = day => { const [y, m, d] = day.split('-').map(Number); return new Date(y, m - 1, d); };
export const toDay = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
export const shift = (day, n) => { const d = toDate(day); d.setDate(d.getDate() + n); return toDay(d); };
export const dayName = (day, opts = { weekday: 'short', day: 'numeric', month: 'short' }) => toDate(day).toLocaleDateString(undefined, opts);
export const clockTime = ts => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
export const n = (v, digits = 0) => v == null ? '–' : Number(v).toLocaleString(undefined, { maximumFractionDigits: digits });
export function mins(m) {
  m = Math.round(m);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`;
}
export const hours = v => v == null ? '–' : mins(v * 60);
export function ago(ts) {
  const m = (Date.now() / 1000 - ts) / 60;
  if (m < 2) return 'just now';
  if (m < 90) return `${Math.round(m)} min ago`;
  if (m < 36 * 60) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / 1440)} days ago`;
}
