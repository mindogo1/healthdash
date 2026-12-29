// Starts HealthDash's own pages on top of the offline connection.
import { h, $, platform, toast, clockTime, ago, dayName } from '../../healthdash/app/static/dom.js';
import * as F from '../../healthdash/app/static/forms.js';
import { connect } from './offline.js';
import { http, store, cache, deviceName, listen } from './native.js';

const app = connect({ http, store, cache, onChange: bar });
const plural = (count, one, many) => `${count} ${count === 1 ? one : many}`;
let offered = null; // a scanned pairing link

function bar(s = app.status()) {
  const el = $('sync'), waiting = plural(s.waiting, 'change', 'changes');
  const text = !s.paired ? '' : s.refused ? `${plural(s.refused, 'change needs', 'changes need')} your attention`
    : s.online === false ? (s.waiting ? `Offline. ${waiting} waiting to sync` : 'Offline. Showing the copy on this phone') : '';
  el.hidden = !text;
  el.className = s.refused ? 'bad' : '';
  el.textContent = text;
}

async function syncNow() {
  const before = app.status().waiting, news = await app.sync(), s = app.status();
  if (s.skipped) { toast(`${plural(s.skipped, 'change was', 'changes were')} skipped: HealthDash had a newer one, or the entry was deleted there.`); app.seenSkipped(); }
  // Not while something is being filled in.
  if ((news || before !== s.waiting) && !$('dialog').open && !$('main').querySelector('form')) platform.reload?.();
  return s;
}

function habitName(id) {
  const list = JSON.parse(cache.get('habits') || '{}').data;
  return (Array.isArray(list) ? list : list?.habits || []).find(x => x.id === id)?.name || 'Habit';
}
const WHAT = { water: d => `Water, ${d.ml} ml`, food: d => d.name, activities: d => d.title || 'Workout', body: () => 'Body measurements', sleep: () => 'Sleep' };
function describe(e) {
  const kind = e.path.split('/')[0], when = e.data?.at || e.data?.end || e.data?.date;
  const what = kind === 'habits' ? `${habitName(+e.path.split('/')[1])}: ${e.data.value}` : e.method === 'DELETE' ? `Delete ${{ water: 'water', food: 'food', activities: 'a workout', sleep: 'sleep' }[kind]}` : `${e.method === 'PUT' ? 'Edit: ' : ''}${WHAT[kind](e.data)}`;
  return [what, when ? (kind === 'habits' ? dayName(when) : new Date(when).toLocaleString(undefined, { weekday: 'short', hour: '2-digit', minute: '2-digit' })) : clockTime(e.made / 1000)];
}

function menu(reload) {
  const s = app.status();
  const refresh = () => $('dialog').open && menu(reload);
  F.open(s.person.name, h('div', { class: 'stack pad' },
    h('p', { class: 'muted' }, `${s.server}. ${s.lastSync ? `Last synced ${ago(s.lastSync / 1000)}.` : 'Not synced yet.'}`),
    s.entries.length ? h('div', {}, h('h3', {}, 'Waiting to sync'), s.entries.map(e => { const [title, sub] = describe(e);
      return h('div', { class: 'item' }, h('div', { class: 'grow' }, h('div', { class: 'title' }, title), h('div', { class: e.error ? 'err' : 'muted small' }, e.error || sub)),
        h('button', { class: 'btn quiet danger', 'aria-label': `Discard ${title}`, onclick: async () => { if (confirm('Discard this change? It has not reached HealthDash.')) { await app.discard(e.id); refresh(); platform.render(); } } }, 'Discard')); })) : h('p', {}, 'Everything on this phone is synced.'),
    h('div', { class: 'actions' }, h('button', { class: 'btn danger', async onclick() {
      if (!confirm(s.waiting ? `Disconnect this phone? ${plural(s.waiting, 'change', 'changes')} not yet synced will be lost.` : 'Disconnect this phone from HealthDash?')) return;
      await app.unpair(); F.close(); reload();
    } }, 'Disconnect'), h('button', { class: 'btn primary', async onclick(e) {
      e.target.disabled = true; e.target.textContent = 'Syncing…';
      const now = await syncNow();
      toast(!now.paired ? 'This phone was disconnected.' : now.online ? 'Synced' : 'HealthDash cannot be reached from here.');
      platform.render(); refresh();
    } }, 'Sync now'))));
}

function pairing(reload) {
  const s = app.status(), from = offered || { url: s.server || '', code: '' };
  offered = null;
  return h('section', { class: 'card welcome' }, h('h1', {}, 'Connect to HealthDash'),
    h('p', { class: 'muted' }, 'On your computer, open HealthDash, go to Settings, Phone app, and choose Connect a phone. Scan the code there with the camera, or enter it here.'),
    s.waiting > 0 && h('p', {}, `${plural(s.waiting, 'change is', 'changes are')} still on this phone and will be sent once it is connected again.`),
    F.form({ button: 'Connect', parts: [{ key: 'url', label: 'Address', value: from.url, placeholder: '192.168.1.20:8098' }, { key: 'code', label: 'Code', value: from.code, placeholder: 'ABCD-2345' },
      { key: 'device', label: 'Name of this phone', value: deviceName }],
    save: async v => { await app.pair(v.url, v.code, v.device); await reload(); } }));
}

function link(url) {
  const u = new URL(url);
  if (u.protocol !== 'healthdash:') return;
  // Filled in, not carried out: somebody else's link must not quietly connect this phone to their server.
  offered = { url: u.searchParams.get('url') || '', code: u.searchParams.get('code') || '' };
  if (!app.status().paired) platform.render?.();
  else { offered = null; toast('This phone is already connected. Disconnect it first.'); }
}

Object.assign(platform, { api: app.api, pairing, menu });
$('sync').onclick = () => menu(() => platform.render());
start();
async function start() {
  await app.load();
  listen({ awake: syncNow, link });
  await import('../../healthdash/app/static/app.js');
  syncNow();
  setInterval(() => { if (!document.hidden) syncNow(); }, 60000);
}
