// Starts HealthDash's own pages on top of the offline connection.
import { h, $, platform, toast, clockTime, ago, dayName } from '../../healthdash/app/static/dom.js';
import * as F from '../../healthdash/app/static/forms.js';
import { connect, dayOf } from './offline.js';
import { healthSync } from './health.js';
import { reminders } from './remind.js';
import { http, store, cache, deviceName, healthConnect, alarms, listen } from './native.js';

const health = healthConnect && healthSync({ plugin: healthConnect, store });
const app = connect({ http, store, cache, onChange: s => { bar(s); clearTimeout(soon); soon = setTimeout(() => remind?.update().catch(() => {}), 300); }, health: health?.send, water: health?.water });
const remind = alarms && reminders({ plugin: alarms, store, app });
let soon;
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
  if (await remind?.take().catch(() => 0)) platform.reload?.(); // ticked off on a reminder
  const before = app.status().waiting, news = await app.sync(), s = app.status();
  if (s.skipped) { toast(`${plural(s.skipped, 'change was', 'changes were')} skipped: HealthDash had a newer one, or the entry was deleted there.`); app.seenSkipped(); }
  // Not while something is being filled in.
  if ((news || before !== s.waiting) && !$('dialog').open && !$('main').querySelector('form')) platform.reload?.();
  return s;
}

function habitOf(id) {
  const list = JSON.parse(cache.get('habits') || '{}').data;
  return (Array.isArray(list) ? list : list?.habits || []).find(x => x.id === id) || { name: 'Habit', kind: 'count' };
}
const WHAT = { water: d => `Water, ${d.ml} ml`, food: d => d.name, activities: d => d.title || 'Workout', body: () => 'Body measurements', sleep: () => 'Sleep' };
function describe(e) {
  const kind = e.path.split('/')[0], when = e.data?.at || e.data?.end || e.data?.date;
  const q = kind === 'habits' && habitOf(+e.path.split('/')[1]);
  const what = q && /protect$/.test(e.path) ? `${q.name}: streak ${e.data.on ? '' : 'not '}protected` : q ? `${q.name}: ${q.kind === 'count' ? e.data.value : e.data.value ? 'done' : 'not done'}` : e.method === 'DELETE' ? `Delete ${{ water: 'water', food: 'food', activities: 'a workout', sleep: 'sleep' }[kind]}` : `${e.method === 'PUT' ? 'Edit: ' : ''}${WHAT[kind](e.data)}`;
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
      await app.unpair(); await health?.off(); F.close(); reload();
    } }, 'Disconnect'), h('button', { class: 'btn', onclick: () => move(reload) }, 'Change address'), h('button', { class: 'btn primary', async onclick(e) {
      e.target.disabled = true; e.target.textContent = 'Syncing…';
      health?.hurry();
      const now = await syncNow();
      toast(!now.paired ? 'This phone was disconnected.' : now.online ? 'Synced' : 'HealthDash cannot be reached from here.');
      platform.render(); refresh();
    } }, 'Sync now'))));
}

function move(reload, url = app.status().server) {
  F.open('Address of HealthDash', F.form({ button: 'Save', parts: [{ key: 'url', label: 'Address', value: url }],
    save: async v => { await app.move(v.url); F.close(); toast('Connected'); reload(); } }));
}

/* The card in Settings. */
function healthCard() {
  if (!health) return null;
  const box = h('div', { class: 'stack' }), head = h('span', { class: 'muted small' });
  const button = (text, run, kind = '') => h('button', { class: `btn ${kind}`, async onclick(e) {
    e.target.disabled = true;
    try { await run(); } catch (x) { toast(x.message); }
    await fill();
  } }, text);
  async function fill() {
    const s = await health.status();
    head.textContent = s.on ? (s.at ? `Read ${ago(s.at / 1000)}` : 'On') : 'Off';
    const p = text => h('p', { class: 'muted' }, text);
    box.replaceChildren(...(s.state === 'missing' ? [p('This phone does not have Health Connect.')]
      : s.state === 'install' ? [p('Health Connect has to be installed or updated first.'), h('div', {}, button('Install Health Connect', health.manage))]
      : !s.on ? [p('Reads steps, sleep, heart rate, workouts and more from this phone and sends them only to your own HealthDash.'),
        p('Samsung Health has to share its data first: in Samsung Health open Settings, then Health Connect, and allow all data.'), h('div', {}, button('Turn on', turnOn, 'primary'))]
      : [s.error && h('p', { class: 'err' }, s.error), p(`${s.allowed.length} of ${s.wanted} types of data allowed${s.count == null ? '' : `, ${plural(s.count, 'record', 'records')} sent last time`}. Read while the app is open.`),
        h('div', { class: 'actions' }, button('Turn off', health.off, 'danger'), s.allowed.length < s.wanted && button('Allow more', turnOn),
          button('Read now', async () => { health.hurry(); const now = await syncNow(); if (!now.online) throw new Error('HealthDash cannot be reached from here.'); }, 'primary')),
        h('h3', {}, 'Water'), p(s.sending ? 'The water you log in HealthDash is added to Health Connect for your other apps. Changes and deletions follow. Samsung Health does not read water from there.'
          : 'Add the water you log in HealthDash to Health Connect, for other apps to read? Samsung Health does not read water from there.'),
        h('div', {}, s.sending ? button('Stop sending water', () => health.sendWater(false)) : button('Send water', sendWater))]).filter(Boolean));
  }
  fill().catch(x => { box.textContent = x.message; });
  return h('section', { class: 'card' }, h('header', {}, h('h2', {}, 'Health Connect'), head), box);
}
async function turnOn() {
  if (!await health.on()) { await health.manage(); throw new Error('Allow HealthDash to read your data in Health Connect, then turn it on here.'); }
  toast('Reading your last 30 days');
  await syncNow();
}
async function sendWater() {
  if (!await health.sendWater(true)) { await health.manage(); throw new Error('Allow HealthDash to write hydration in Health Connect, then turn it on here.'); }
  toast((await syncNow()).online ? 'Water sent' : 'Water is sent once HealthDash can be reached');
}
async function offerHealth() {
  if (!health || (await health.status()).state !== 'ready') return;
  F.open('Samsung Health', h('div', { class: 'stack pad' }, h('p', {}, 'HealthDash can read your steps, sleep, heart rate and workouts from Health Connect, where Samsung Health shares them.'),
    h('div', { class: 'actions' }, h('button', { class: 'btn', onclick: () => F.close() }, 'Not now'),
      h('button', { class: 'btn primary', onclick: async () => { F.close(); try { await turnOn(); } catch (x) { toast(x.message); } platform.reload(); } }, 'Turn on'))));
}

function pairing(reload) {
  const s = app.status(), from = offered || { url: s.server || '', code: '' };
  offered = null;
  return h('section', { class: 'card welcome' }, h('h1', {}, 'Connect to HealthDash'),
    h('p', { class: 'muted' }, 'On your computer, open HealthDash, go to Settings, Phone app, and choose Connect a phone. Scan the code there with the camera, or enter it here.'),
    s.waiting > 0 && h('p', {}, `${plural(s.waiting, 'change is', 'changes are')} still on this phone and will be sent once it is connected again.`),
    F.form({ button: 'Connect', parts: [{ key: 'url', label: 'Address', value: from.url, placeholder: '192.168.1.20:8098' }, { key: 'code', label: 'Code', value: from.code, placeholder: 'ABCD-2345' },
      { key: 'device', label: 'Name of this phone', value: deviceName }],
    save: async v => { await app.pair(v.url, v.code, v.device); await reload(); if (!(await health?.status())?.on) await offerHealth(); } }));
}

function link(url) {
  const u = new URL(url);
  if (u.protocol !== 'healthdash:') return;
  // Filled in, not carried out: somebody else's link must not quietly connect this phone to their server.
  offered = { url: u.searchParams.get('url') || '', code: u.searchParams.get('code') || '' };
  if (!app.status().paired) platform.render?.();
  else { const { url: to } = offered; offered = null; move(platform.reload, to); } // the same HealthDash somewhere else
}

function remindCard() {
  if (!remind) return null;
  const box = h('section', { class: 'card stack' });
  const button = (text, work, kind = '') => h('button', { class: `btn ${kind}`, async onclick(e) {
    e.target.disabled = true;
    try { await work(); } catch (x) { toast(x.message); }
    draw();
  } }, text);
  async function draw() {
    const s = await remind.status(), p = text => h('p', { class: 'muted small' }, text);
    const at = s.next && new Date(s.next);
    box.replaceChildren(h('div', { class: 'row' }, h('h2', { class: 'grow' }, 'Reminders')),
      s.next ? h('p', {}, `Next: ${s.title}, ${dayName(dayOf(at)).replace('Today', 'today')} at ${clockTime(s.next / 1000)}`) : p('None set. Under Habits, tap Edit on a habit and choose Remind me.'),
      ...(s.allowed ? [p('They also come with the app closed. If they stay away, open Android’s settings for HealthDash and set battery use to Unrestricted.'),
        h('div', { class: 'actions' }, button('Android settings', () => alarms.settings()), button('Send a test', () => alarms.test()))]
        : [p('Android does not let HealthDash show notifications yet.'), h('div', { class: 'actions' }, button('Allow notifications', async () => { if (!(await alarms.allow()).allowed) await alarms.settings(); }, 'primary'))]));
  }
  draw().catch(() => {});
  return box;
}

/* A changed habit has to reach the phone's reminders at once: the app may be closed right after. */
async function api(path, method, data) {
  const out = await app.api(path, method, data);
  if (remind && method !== 'GET' && /^habits(\/\d+(\/archive)?)?$/.test(path)) app.sync().catch(() => {});
  return out;
}

Object.assign(platform, { api, pairing, menu, health: () => [healthCard(), remindCard()] });
$('sync').onclick = () => menu(() => platform.render());
start();
async function start() {
  await app.load();
  await health?.load();
  listen({ awake: syncNow, link });
  await import('../../healthdash/app/static/app.js');
  syncNow();
  setInterval(() => { if (!document.hidden) syncNow(); }, 60000);
}
