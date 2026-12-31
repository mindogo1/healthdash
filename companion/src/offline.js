/* The companion app's two-way sync with HealthDash. Down: a copy of the last 30 days, replaced as a whole on every
   sync. Up: an outbox with everything logged, edited or deleted on the phone, until HealthDash has confirmed it.
   Until then the outbox is laid over the copy, so the screen always shows what you did.

   Rules the outbox keeps:
   - An entry is on the phone's storage before the screen says it is saved.
   - It leaves only after a successful answer from HealthDash itself, never from a hotel Wi-Fi login page.
   - It has its own id, so sending it again after a lost answer does not store it twice.
   - Changed in both places: HealthDash keeps the newest change. Deleted there: it stays deleted.
   No DOM and no plugins in here, so that all of it can be tested. */

const LOG = /^(water|food|activities|body|sleep|habits\/\d+\/(log|protect))$/;
const OWN_ID = '[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}';
const OWN_ROW = new RegExp(`^(water|food|activities|sleep)/(${OWN_ID})$`);
const ROW = /^(water|food|activities|sleep)\/(\d+)$/;
const RETRY_MS = 20000, KEEP_SENT = 50, GIVE_UP = 5;

const pad = n => String(n).padStart(2, '0');
export const dayOf = date => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
export const shiftDay = (day, by) => { const [y, m, d] = day.split('-').map(Number); return dayOf(new Date(y, m - 1, d + by)); };
export const weekday = day => { const [y, m, d] = day.split('-').map(Number); return (new Date(y, m - 1, d).getDay() + 6) % 7; };
const num = v => v == null || v === '' ? null : Number(v);
const fail = (message, more) => Object.assign(new Error(message), more);
const copy = x => JSON.parse(JSON.stringify(x));
class Unreachable extends Error { unreachable = true; }

export function address(text) {
  let url = text.trim().replace(/\/+$/, '');
  if (!/^[a-z]+:\/\//i.test(url)) url = `http://${url}`;
  let u;
  try { u = new URL(url); } catch { throw fail('That address is not valid.'); }
  if (!/^https?:$/.test(u.protocol)) throw fail('That address is not valid.');
  if (u.protocol === 'http:' && !u.port) u.port = '8098';
  return u.href.replace(/\/+$/, '');
}

// crypto.randomUUID does not exist in every web view.
const newId = () => [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join('').replace(/^(.{8})(.{4})(.{4})(.{4})/, '$1-$2-$3-$4-');

/* http(url, {method, headers, data}) -> {status, headers, data}; rejects without a connection
   store: durable get/set of strings (async); cache: disposable get/set/keys/remove (sync) */
export function connect({ http, store, cache, onChange = () => {}, patience = 1500, clock = () => new Date(), uuid = newId, health = async () => {}, water = { on: () => false, write: async () => {} } }) {
  let link = null, queue = [], sent = [], offlineUntil = 0, online = null, rejected = false, lastSync = null, skipped = 0, late = false;
  let turn = Promise.resolve(), saving = Promise.resolve();

  const save = () => { const text = JSON.stringify({ queue, sent, lastSync }); return saving = saving.catch(() => {}).then(() => store.set('outbox', text)); };
  const status = () => ({ paired: !!link && !rejected, online, server: link?.server, person: link?.person, waiting: queue.length,
    refused: queue.filter(e => e.error).length, lastSync, skipped, entries: copy(queue) });
  const changed = () => onChange(status());

  async function load() {
    link = JSON.parse(await store.get('link') || 'null');
    ({ queue = [], sent = [], lastSync = null } = JSON.parse(await store.get('outbox') || '{}'));
    changed();
  }

  async function call(server, path, method, data, extra) {
    let res;
    try { res = await http(`${server}/api/${path}`, { method, data, headers: { 'X-Requested-With': 'HealthDash', ...(data === undefined ? {} : { 'Content-Type': 'application/json' }), ...extra } }); }
    catch { throw new Unreachable(); }
    const names = Object.fromEntries(Object.entries(res.headers || {}).map(([k, v]) => [k.toLowerCase(), v]));
    let body = res.data;
    if (typeof body === 'string') try { body = JSON.parse(body); } catch { body = null; }
    // Something else answered: a login page, a router, another machine with the same address.
    if (!names['x-healthdash'] || !body || typeof body !== 'object') throw new Unreachable();
    if (res.status >= 200 && res.status < 300) return body;
    throw fail(body.error || `Something went wrong (${res.status}).`, { status: res.status });
  }

  async function request(path, method, data, extra) {
    if (!link || rejected) throw fail('Connect this phone to HealthDash.', { status: 401 });
    try {
      const out = await call(link.server, path, method, data, { Authorization: `Bearer ${link.token}`, ...extra });
      if (!online) { online = true; offlineUntil = 0; changed(); }
      return out;
    } catch (e) {
      if (e instanceof Unreachable) { offlineUntil = clock().getTime() + RETRY_MS; if (online !== false) { online = false; changed(); } }
      else if (e.status === 401) { rejected = true; changed(); }
      throw e;
    }
  }

  // ---- outbox ----

  /* Sends what is waiting, oldest first, then fetches the current data. Resolves to true if the copy changed.
     force: also when the last attempt has only just failed. */
  function sync(force = true) { return turn = turn.catch(() => {}).then(async () => { if (force) offlineUntil = 0; await send();
    // What the phone measured goes up before the pull, so that the pull already includes it.
    if (reachable()) await health(data => request('health', 'POST', data)).catch(() => {});
    return pull(); }); }
  const push = () => turn = turn.catch(() => {}).then(send);
  const reachable = () => link && !rejected && clock().getTime() >= offlineUntil;

  async function send() {
    for (const e of [...queue]) {
      if (!reachable()) break;
      if (e.error || !queue.includes(e)) continue;
      const data = e.data;
      e.sending = true;
      try {
        const out = await request(e.path, e.method, data, { 'X-Entry-Id': e.id, 'X-Made-Ago': String(Math.max(0, (clock().getTime() - e.made) / 1000)) });
        if (out.kept) skipped++;
        done(e, out.id, data);
        await save();
      } catch (x) {
        if (x instanceof Unreachable || x.status === 401) break;
        if (x.status === 404 && e.method !== 'POST') { // already deleted in HealthDash
          if (e.method === 'PUT') skipped++;
          queue = queue.filter(q => q !== e);
          await save();
          continue;
        }
        e.tries = (e.tries || 0) + 1;
        const busy = x.status >= 500 || x.status === 409 || x.status === 429;
        if (!busy || e.tries >= GIVE_UP) e.error = x.message; // stays on the phone, to be corrected or deleted
        await save();
        if (busy) break;
      } finally { delete e.sending; }
    }
    changed();
  }

  function done(e, id, data) {
    queue = queue.filter(x => x !== e);
    if (e.method !== 'POST' || !id) return;
    sent = [...sent, { id: e.id, server: id }].slice(-KEEP_SENT);
    // Changed or deleted on the phone while it was under way: that is now a change to the entry in HealthDash.
    if (e.deleted) change(`${e.path}/${id}`, 'DELETE');
    else if (e.data !== data) change(`${e.path}/${id}`, 'PUT', e.data);
  }

  async function pull() {
    if (!reachable()) return false;
    let all;
    try { all = await request('sync', 'GET'); } catch { return false; }
    let news = late;
    late = false;
    for (const [key, data] of Object.entries(all)) news = remember(key, data) || news;
    lastSync = clock().getTime();
    await save();
    changed();
    await water.write(all).catch(() => {});
    histories(all['trends?days=30']?.cards || []); // on its own, without holding anything up
    return news;
  }

  /* The history behind each measurement, so that it opens without a connection too. A few times a day is enough. */
  let fetching = false;
  async function histories(cards) {
    if (fetching) return;
    fetching = true;
    const mine = link;
    try {
      for (const { key } of cards) {
        const path = `trends/${key}?days=30`, had = cache.get(path);
        if (had && clock().getTime() - JSON.parse(had).at < 6 * 3600e3) continue;
        const data = await request(path, 'GET');
        if (link !== mine) break;
        remember(path, data);
      }
    } catch { /* next time */ } finally { fetching = false; }
  }

  const enqueue = (method, path, data) => { const e = { id: uuid(), method, path, data, made: clock().getTime() }; queue.push(e); return e; };

  /* An edit or deletion of an entry that is in HealthDash. A later one replaces an earlier one. */
  function change(path, method, data) {
    queue = queue.filter(x => x.path !== path || x.sending);
    return enqueue(method, path, data);
  }

  /* Keeps the entry on the phone, tries to send it, and tells a form at once if HealthDash refuses it. */
  async function commit(e) {
    try { await save(); } catch { queue = queue.filter(x => x !== e); throw fail('The phone could not save this. Is its storage full?'); }
    changed();
    // Away from home it can take long to find out that nobody answers. By then it is safe in the outbox anyway.
    if (await soon(push()) === SLOW) return { id: e.id, waiting: true };
    if (e.error && queue.includes(e)) {
      queue = queue.filter(x => x !== e);
      await save(); changed();
      throw fail(e.error, { status: 400 });
    }
    if (water.on() && /^water/.test(e.path) && !queue.includes(e)) sync(false); // on to Health Connect, without waiting for it
    return queue.includes(e) ? { id: e.id, waiting: true } : { ok: true, id: sent.find(x => x.id === e.id)?.server };
  }

  function add(path, data) {
    data = { ...data };
    if (!/^habits/.test(path)) { if (path !== 'sleep') data.at ||= clock().toISOString(); return commit(enqueue('POST', path, data)); }
    data.date ||= dayOf(clock());
    // Tapping a counter five times is one value, not five.
    queue = queue.filter(x => x.path !== path || x.data.date !== data.date || x.sending);
    return commit(enqueue('POST', path, data));
  }

  /* An entry made on this phone that may or may not have been sent by now. */
  async function changeOwn(kind, id, method, data) {
    const e = queue.find(x => x.id === id);
    if (!e) {
      const known = sent.find(x => x.id === id);
      if (!known) throw fail('That entry is no longer on this phone.', { status: 404 });
      return commit(change(`${kind}/${known.server}`, method, data));
    }
    if (method === 'DELETE') {
      if (e.sending) e.deleted = true; else queue = queue.filter(x => x !== e);
      await save(); changed();
      return { ok: true };
    }
    e.data = { ...data }; delete e.error; delete e.tries;
    return commit(e);
  }

  async function direct(path, method, data) {
    try { return await request(path, method, data); }
    catch (e) { throw e instanceof Unreachable ? fail('This needs a connection to HealthDash. Try again at home.') : e; }
  }

  // ---- reading ----

  const wantedDay = path => path.startsWith('day') ? new URLSearchParams(path.split('?')[1]).get('date') || dayOf(clock()) : null;

  /* Returns whether this was new. */
  function remember(path, data) {
    const key = path.startsWith('day') ? `day:${data.day}` : path, last = cache.get(key);
    const text = JSON.stringify({ at: clock().getTime(), data });
    for (let room = 150; room >= 0; room -= 30) { // drop the oldest; when storage is full, drop more
      const old = cache.keys().filter(k => k !== key && k !== 'me').map(k => [k, JSON.parse(cache.get(k)).at]).sort((a, b) => a[1] - b[1]);
      old.slice(0, Math.max(0, old.length - room)).forEach(([k]) => cache.remove(k));
      try { cache.set(key, text); break; } catch { /* full */ }
    }
    return !last || JSON.stringify(JSON.parse(last).data) !== JSON.stringify(data);
  }
  const recall = key => { const text = cache.get(key); return text ? JSON.parse(text).data : null; };

  function known(path) {
    const day = wantedDay(path);
    if (!day) return recall(path);
    const today = dayOf(clock()), hit = recall(`day:${day}`);
    if (hit) return { ...hit, today };
    const near = cache.keys().filter(k => k.startsWith('day:')).sort().at(-1);
    return near ? blankDay(recall(near), day, today) : null;
  }

  /* In turn with sending, so that an entry is never both in the answer and still in the outbox. */
  async function read(path) {
    const own = OWN_ROW.exec(path), e = own && queue.find(x => x.id === own[2]);
    if (e) return { ...activity(e, recall('me')?.types), sets: [] };
    const result = turn.catch(() => {}).then(() => readNow(path));
    turn = result.catch(() => {});
    if (!known(path)) return result;
    const out = await soon(result);
    if (out !== SLOW) return out;
    late = true; // the screen now shows the copy, so the next sync has to refresh it
    return overlay(path, known(path));
  }

  const SLOW = Symbol('slow');
  function soon(work) {
    let timer;
    work.catch(() => {});
    return Promise.race([work, new Promise(r => { timer = setTimeout(r, patience, SLOW); })]).finally(() => clearTimeout(timer));
  }

  async function readNow(path) {
    const types = recall('me')?.types;
    const own = OWN_ROW.exec(path), e = own && queue.find(x => x.id === own[2]);
    if (e) return { ...activity(e, types), sets: [] };
    if (own) path = `${own[1]}/${sent.find(x => x.id === own[2])?.server}`;
    if (!link || rejected) throw fail('Connect this phone to HealthDash.', { status: 401 });
    let data;
    if (reachable()) {
      try { data = await request(path, 'GET'); remember(path, data); }
      catch (x) { if (!(x instanceof Unreachable)) throw x; }
    }
    data ||= known(path);
    if (!data) throw fail('This is not on the phone. It holds the last 30 days; for the rest, connect to HealthDash.');
    return overlay(path, data);
  }

  function overlay(path, data) {
    const types = recall('me')?.types, open = queue.filter(x => !x.deleted);
    if (path.startsWith('day')) return withOutbox(copy(data), open, types);
    if (path === 'nutrition') return withEaten(copy(data), open, dayOf(clock()));
    const edit = open.find(x => x.path === path && x.method === 'PUT');
    return edit ? { ...data, ...activity(edit, types), id: data.id } : data;
  }

  /* What this phone knows right now, without asking HealthDash. */
  const local = path => { const data = known(path); return data && overlay(path, data); };

  function api(path, method = 'GET', data) {
    if (method === 'GET') return read(path);
    const own = OWN_ROW.exec(path);
    if (own) return changeOwn(own[1], own[2], method, data);
    if (ROW.test(path) && link && !rejected) return commit(change(path, method, data));
    if (method === 'POST' && LOG.test(path)) return link && !rejected ? add(path, data) : Promise.reject(fail('Connect this phone to HealthDash.', { status: 401 }));
    return direct(path, method, data);
  }

  // ---- pairing ----

  async function pair(server, code, device) {
    server = address(server);
    let out;
    try { out = await call(server, 'pair', 'POST', { code, device }); }
    catch (e) { throw e instanceof Unreachable ? fail(`HealthDash does not answer at ${server}. Check the address and that this phone is on the same network.`) : e; }
    if (link && link.person.id !== out.id && queue.length) {
      await call(server, 'unpair', 'POST', undefined, { Authorization: `Bearer ${out.token}` }).catch(() => {});
      throw fail(`This phone still holds ${queue.length} entries of ${link.person.name}. Connect it to ${link.person.name} again to send them, or disconnect it first.`);
    }
    if (link && link.person.id !== out.id) cache.keys().forEach(cache.remove);
    link = { server, token: out.token, person: { id: out.id, name: out.name } };
    await store.set('link', JSON.stringify(link));
    rejected = false; offlineUntil = 0; online = true;
    changed();
    await sync();
  }

  /* The same HealthDash at another address, such as after its port was changed. Keeps everything. */
  async function move(server) {
    server = address(server);
    let me;
    try { me = await call(server, 'me', 'GET', undefined, { Authorization: `Bearer ${link.token}` }); }
    catch (e) { throw e.status === 401 ? fail('That HealthDash does not know this phone. Disconnect the phone and connect it again.')
      : e instanceof Unreachable ? fail(`HealthDash does not answer at ${server}. Check the address and that this phone is on the same network.`) : e; }
    if (me.id !== link.person.id) throw fail('That HealthDash belongs to someone else.');
    link = { ...link, server };
    await store.set('link', JSON.stringify(link));
    rejected = false; online = true; changed();
    await sync();
  }

  async function unpair() {
    if (link && !rejected) await request('unpair', 'POST').catch(() => {});
    link = null; queue = []; sent = []; lastSync = null; skipped = 0; rejected = false; online = null;
    cache.keys().forEach(cache.remove);
    await store.set('link', 'null'); await save();
    changed();
  }

  async function discard(id) { queue = queue.filter(e => e.id !== id || e.sending); await save(); changed(); }

  const seenSkipped = () => { skipped = 0; };

  return { load, api, local, sync, pair, move, unpair, discard, seenSkipped, status };
}

// ---- showing what is still waiting ----

const ts = at => new Date(at).getTime() / 1000;
const dayFor = e => /^habits/.test(e.path) ? e.data.date : dayOf(new Date(e.path.startsWith('sleep') ? e.data.end : e.data.at));
const eaten = d => {
  const [protein, carbs, fat] = ['protein', 'carbs', 'fat'].map(k => num(d[k]));
  return { protein, carbs, fat, kcal: num(d.kcal) ?? 4 * (protein || 0) + 4 * (carbs || 0) + 9 * (fat || 0) };
};
const activity = (e, types = {}) => ({ id: e.id, source: 'manual', waiting: true, type: e.data.type, title: e.data.title || types[e.data.type] || e.data.type,
  start_ts: ts(e.data.at), day: dayFor(e), duration_s: num(e.data.minutes) * 60, distance_m: num(e.data.distance_km) ? num(e.data.distance_km) * 1000 : null,
  calories: num(e.data.calories), avg_hr: num(e.data.avg_hr), notes: e.data.notes || '' });
const habitDone = (h, v) => h.at_most ? v > 0 && v <= h.target : v > 0 && v >= h.target - 1e-9;

export function withOutbox(d, queue, types) {
  // Changed here and not yet known to HealthDash, which does the rating.
  if (d.ratings) for (const e of queue) if (/^sleep/.test(e.path)) delete d.ratings.sleep_h; else if (e.path === 'body') delete d.ratings.resting_hr;
  const x = d.summary, plus = (key, v) => { if (v != null) x[key] = Math.max(0, (x[key] || 0) + v); };
  for (let e of queue) {
    let id = e.id;
    if (e.method !== 'POST') { // an entry that is in HealthDash: take the old one out, and put the edited one in
      const [kind, server] = e.path.split('/');
      id = +server;
      const row = d[kind].find(r => r.id === id);
      if (row) {
        d[kind] = d[kind].filter(r => r !== row);
        if (kind === 'water') plus('water_ml', -row.ml);
        else if (kind === 'food') for (const k of ['kcal', 'protein', 'carbs', 'fat']) plus(k, row[k] && -row[k]);
        else if (kind === 'activities') { plus('active_min', -row.duration_s / 60); plus('workouts', -1); }
        else plus('sleep_h', (row.start_ts - row.end_ts) / 3600);
      }
      if (e.method === 'DELETE') continue;
      e = { ...e, id, path: kind };
    }
    if (dayFor(e) !== d.day) continue;
    const row = { id, source: 'manual', waiting: true };
    if (e.path === 'water') { d.water.unshift({ ...row, ml: num(e.data.ml), ts: ts(e.data.at) }); plus('water_ml', num(e.data.ml)); }
    else if (e.path === 'food') {
      const m = eaten(e.data);
      d.food.push({ ...row, ...m, name: e.data.name, meal: e.data.meal, ts: ts(e.data.at) });
      for (const k in m) plus(k, m[k]);
    } else if (e.path === 'activities') { const a = activity(e, types); d.activities.push(a); plus('active_min', a.duration_s / 60); plus('workouts', 1); }
    else if (e.path === 'body') {
      for (const k of ['weight', 'body_fat']) if (num(e.data[k])) d.last[k] = { value: num(e.data[k]), day: d.day };
      for (const k of ['weight', 'body_fat', 'resting_hr']) if (num(e.data[k])) x[k] = num(e.data[k]);
    } else if (e.path === 'sleep') { d.sleep.push({ ...row, start_ts: ts(e.data.start), end_ts: ts(e.data.end) }); plus('sleep_h', (ts(e.data.end) - ts(e.data.start)) / 3600); }
    else {
      const h = d.habits.find(q => q.id === +e.path.split('/')[1]);
      if (!h) continue;
      const was = h.done, counts = () => h.done || !h.protected, due = counts();
      if (/protect$/.test(e.path)) {
        const on = !!e.data.on;
        if (on !== !!h.protected) { h.protected = on; h.passes_left += on ? -1 : 1; h.can_protect = !on; }
      } else if (h.kind === 'auto') { // marked by hand: what the health data says stays
        const own = habitDone(h, h.value);
        h.marked = num(e.data.value) > 0 && !own; h.done = own || h.marked;
      } else { h.value = num(e.data.value); h.done = habitDone(h, h.value); }
      const box = d.strip.find(q => q.day === d.day);
      if (box && !h.per_week && h.due) { box.done += h.done - was; box.due += counts() - due; }
      if (h.per_week) h.week_done += h.done - was;
    }
  }
  return d;
}

export function withEaten(v, queue, today) {
  for (const e of queue) if (e.path === 'food' && e.method === 'POST' && dayFor(e) === today) { const m = eaten(e.data); for (const k in m) v.today[k] += m[k] || 0; }
  return v;
}

/* A day this phone has never loaded: the habits are known, the rest is empty. */
export function blankDay(near, day, today) {
  const strip = [], end = day >= shiftDay(today, -6) ? today : shiftDay(day, 3); // like day_data in web.py
  for (let i = -6; i <= 0; i++) {
    const at = shiftDay(end, i);
    strip.push(near.strip.find(q => q.day === at) || { day: at, done: 0, due: near.habits.filter(h => !h.per_week && h.weekdays >> weekday(at) & 1).length });
  }
  const sameWeek = shiftDay(day, -weekday(day)) === shiftDay(near.day, -weekday(near.day));
  return { day, today, strip, summary: { day, active_min: 0, workouts: 0 }, last: copy(near.last), activities: [], water: [], food: [], sleep: [],
    habits: near.habits.map(h => ({ ...h, value: 0, done: false, marked: false, protected: false, can_protect: false, due: !!h.per_week || !!(h.weekdays >> weekday(day) & 1), week_done: sameWeek ? h.week_done : 0 })) };
}
