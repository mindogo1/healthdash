import test from 'node:test';
import assert from 'node:assert/strict';
import { connect, address, dayOf, blankDay } from '../src/offline.js';

const H = { 'X-HealthDash': '2' };
const memory = (box = new Map()) => ({ box, get: k => box.get(k) ?? null, set: (k, v) => { box.set(k, v); }, remove: k => box.delete(k), keys: () => [...box.keys()] });
const day = (over = {}) => ({ day: dayOf(new Date()), today: dayOf(new Date()), summary: { active_min: 0, workouts: 0, water_ml: 100 }, last: {}, strip: [{ day: dayOf(new Date()), due: 1, done: 0 }],
  habits: [{ id: 7, value: 0, target: 3, done: false, due: true, weekdays: 127 }], activities: [], food: [], sleep: [], water: [{ id: 1, ml: 100, ts: 1, source: 'manual' }], ...over });

/* A phone with a pretend HealthDash. net: 'up' | 'down' | 'portal' | 'lost' (stored, but the answer never arrives) */
async function phone(answer) {
  const p = { net: 'up', calls: [], store: memory(), cache: memory(), time: Date.now() };
  p.answer = answer || (() => ({}));
  p.http = async (url, o) => {
    if (p.net === 'down') throw new Error('no route');
    if (p.net === 'hang') { await new Promise(r => setTimeout(r, 400)); throw new Error('timeout'); }
    if (p.net === 'portal') return { status: 200, headers: { 'content-type': 'text/html' }, data: '<html>Please accept our terms' };
    const path = url.split('/api/')[1], call = { path, method: o.method, data: o.data, entry: o.headers['X-Entry-Id'], ago: +o.headers['X-Made-Ago'] };
    if (path === 'pair') return { status: 200, headers: H, data: p.pair || { id: 1, name: 'Ann', token: 't' } };
    if (path === 'sync') return { status: 200, headers: H, data: p.snapshot || {} };
    if (o.method !== 'GET') p.calls.push(call);
    const { status = 200, ...data } = await p.answer(call) ?? {};
    if (p.net === 'lost') throw new Error('timeout');
    return { status, headers: H, data };
  };
  p.start = async () => { p.app = connect({ http: p.http, store: p.store, cache: p.cache, clock: () => new Date(p.time), patience: 40 }); await p.app.load(); return p.app; };
  await p.start();
  await p.app.pair('10.0.0.2', 'CODE', 'Test');
  return p;
}
const waiting = p => p.app.status().waiting;

test('logging offline survives a restart and is sent once back', async () => {
  const p = await phone(() => ({ id: 5 }));
  p.net = 'down';
  const { id, waiting: w } = await p.app.api('water', 'POST', { ml: 250 });
  assert.ok(w && id);
  await p.start(); // the app was closed
  assert.equal(waiting(p), 1);
  p.net = 'up'; p.time += 3600e3;
  await p.app.sync();
  assert.equal(waiting(p), 0);
  assert.equal(p.calls.length, 1);
  assert.equal(p.calls[0].entry, id);
  assert.equal(p.calls[0].ago, 3600);
  assert.equal(p.calls[0].data.at, new Date(p.time - 3600e3).toISOString()); // the time it was drunk, not sent
});

test('a lost answer is sent again under the same id', async () => {
  const p = await phone(() => ({ id: 5 }));
  p.net = 'lost';
  await p.app.api('water', 'POST', { ml: 250 });
  assert.equal(waiting(p), 1);
  p.net = 'up';
  await p.app.sync();
  assert.equal(p.calls.length, 2);
  assert.equal(p.calls[0].entry, p.calls[1].entry);
  assert.equal(waiting(p), 0);
});

test('a login page or another server does not swallow entries', async () => {
  const p = await phone(() => ({ id: 5 }));
  p.net = 'portal';
  await p.app.api('food', 'POST', { name: 'Egg', kcal: 80 });
  await p.app.sync();
  assert.equal(waiting(p), 1);
  assert.equal(p.app.status().online, false);
});

test('refused at once shows in the form; refused later stays on the phone', async () => {
  const p = await phone(() => ({ status: 400, error: 'Amount is too big.' }));
  await assert.rejects(p.app.api('water', 'POST', { ml: 1e9 }), /too big/);
  assert.equal(waiting(p), 0);
  p.net = 'down';
  await p.app.api('water', 'POST', { ml: 1e9 });
  await p.app.api('water', 'POST', { ml: 5 });
  p.net = 'up'; p.answer = c => c.data.ml > 1000 ? { status: 400, error: 'Amount is too big.' } : { id: 9 };
  await p.app.sync();
  assert.equal(waiting(p), 1); // the good one was not held up
  assert.equal(p.app.status().refused, 1);
  await p.app.discard(p.app.status().entries[0].id);
  assert.equal(waiting(p), 0);
});

test('a struggling server is retried, but does not block forever', async () => {
  const p = await phone(() => ({ status: 500 }));
  await p.app.api('water', 'POST', { ml: 5 });
  assert.equal(p.app.status().refused, 0);
  for (let i = 0; i < 5; i++) await p.app.sync();
  assert.equal(p.app.status().refused, 1);
  assert.equal(waiting(p), 1);
});

test('undo and edit of an unsent entry never reach the server', async () => {
  const p = await phone(() => ({ id: 5 }));
  p.net = 'down';
  const a = await p.app.api('water', 'POST', { ml: 250 }), b = await p.app.api('water', 'POST', { ml: 500 });
  await p.app.api(`water/${a.id}`, 'DELETE');
  await p.app.api(`water/${b.id}`, 'PUT', { ml: 400, at: new Date().toISOString() });
  p.net = 'up';
  await p.app.sync();
  assert.deepEqual(p.calls.map(c => [c.method, c.path, c.data.ml]), [['POST', 'water', 400]]);
  await p.app.api(`water/${b.id}`, 'DELETE'); // an Undo button from before it was sent
  assert.deepEqual([p.calls[1].method, p.calls[1].path], ['DELETE', 'water/5']);
});

test('changing an entry while it is being sent is not lost', async () => {
  const p = await phone();
  let release;
  p.answer = c => c.method === 'POST' ? new Promise(r => { release = () => r({ id: 5 }); }) : { ok: true };
  const adding = p.app.api('water', 'POST', { ml: 250 });
  while (!release) await new Promise(r => setTimeout(r));
  const id = p.app.status().entries[0].id;
  const deleting = p.app.api(`water/${id}`, 'DELETE');
  release();
  await Promise.all([adding, deleting]);
  await p.app.sync();
  assert.deepEqual(p.calls.map(c => `${c.method} ${c.path}`), ['POST water', 'DELETE water/5']);
  assert.equal(waiting(p), 0);
});

test('editing and deleting existing entries offline shows at once and is sent later', async () => {
  const p = await phone(() => ({ ok: true }));
  p.snapshot = { [`day:${dayOf(new Date())}`]: day() };
  assert.equal(await p.app.sync(), true);
  assert.equal(await p.app.sync(), false); // nothing new the second time
  p.net = 'down';
  const at = new Date().toISOString();
  await p.app.api('water/1', 'PUT', { ml: 300, at });
  await p.app.api('water/1', 'PUT', { ml: 350, at });
  let d = await p.app.api('day?date=');
  assert.deepEqual([d.water.length, d.water[0].id, d.water[0].ml, d.summary.water_ml], [1, 1, 350, 350]);
  await p.app.api('water/1', 'DELETE');
  d = await p.app.api('day?date=');
  assert.deepEqual([d.water.length, d.summary.water_ml], [0, 0]);
  p.net = 'up';
  await p.app.sync();
  assert.deepEqual(p.calls.map(c => `${c.method} ${c.path}`), ['DELETE water/1']); // only what counts in the end
});

test('changes that lost against HealthDash are counted, not retried', async () => {
  const p = await phone(c => c.path === 'water/1' ? { kept: true } : { status: 404, error: 'Not found' });
  p.net = 'down';
  await p.app.api('water/1', 'PUT', { ml: 1 });
  await p.app.api('water/2', 'PUT', { ml: 1 });
  await p.app.api('water/3', 'DELETE');
  p.net = 'up';
  await p.app.sync();
  assert.deepEqual([waiting(p), p.app.status().skipped], [0, 2]); // deleting what is gone already is no loss
});

test('the day shows everything that is waiting', async () => {
  const p = await phone();
  p.snapshot = { me: { types: { run: 'Run' } }, [`day:${dayOf(new Date())}`]: day() };
  await p.app.sync();
  p.net = 'down';
  await p.app.api('water', 'POST', { ml: '250' });
  await p.app.api('food', 'POST', { name: 'Egg', meal: 'lunch', protein: '10', carbs: '1', fat: '10', kcal: '' });
  const run = await p.app.api('activities', 'POST', { type: 'run', minutes: '30', distance_km: '5' });
  await p.app.api('body', 'POST', { weight: '80' });
  for (const value of [1, 2, 3]) await p.app.api('habits/7/log', 'POST', { value });
  const d = await p.app.api('day?date=');
  assert.deepEqual([d.summary.water_ml, d.summary.kcal, d.summary.active_min, d.summary.workouts, d.last.weight.value], [350, 134, 30, 1, 80]);
  assert.deepEqual([d.habits[0].value, d.habits[0].done, d.strip[0].done], [3, true, 1]);
  assert.equal(p.app.status().entries.filter(e => e.path.startsWith('habits')).length, 1);
  assert.equal((await p.app.api(`activities/${run.id}`)).title, 'Run');
});

test('a new day starts empty, with the habits, even offline', async () => {
  const p = await phone();
  p.snapshot = { [`day:${dayOf(new Date())}`]: day({ habits: [{ id: 7, value: 3, target: 3, done: true, due: true, weekdays: 127 }] }) };
  await p.app.sync();
  p.net = 'down'; p.time += 86400e3;
  const d = await p.app.api('day?date=');
  assert.equal(d.day, dayOf(new Date(p.time)));
  assert.equal(d.today, d.day);
  assert.deepEqual([d.water.length, d.habits[0].value, d.habits[0].done, d.strip.length], [0, 0, false, 7]);
  const wednesdays = blankDay(day({ habits: [{ id: 1, weekdays: 4 }] }), '2026-03-17', '2026-03-17');
  assert.deepEqual([wednesdays.habits[0].due, wednesdays.strip.map(q => q.due).join('')], [false, '1000000']);
});

test('goals and other settings say that they need a connection', async () => {
  const p = await phone();
  p.net = 'down';
  await assert.rejects(p.app.api('settings', 'PUT', { goals: {} }), /needs a connection/);
  await assert.rejects(p.app.api('day?date=2020-01-01'), /not on the phone/);
});

test('a revoked phone keeps its entries until it is connected again', async () => {
  const p = await phone(() => ({ status: 401, error: 'Please sign in.' }));
  await p.app.api('water', 'POST', { ml: 250 });
  assert.deepEqual([p.app.status().paired, waiting(p)], [false, 1]);
  await assert.rejects(p.app.api('day?date='), e => e.status === 401);
  p.pair = { id: 2, name: 'Bob', token: 'b' };
  await assert.rejects(p.app.pair('10.0.0.2', 'CODE', 'Test'), /entries of Ann/); // never into Bob's data
  p.pair = null; p.answer = () => ({ id: 1 });
  await p.app.pair('10.0.0.2', 'CODE', 'Test');
  assert.equal(waiting(p), 0);
});

test('a full or failing storage is reported, not hidden', async () => {
  const p = await phone();
  p.net = 'down';
  p.store.set = async () => { throw new Error('disk'); };
  await assert.rejects(p.app.api('water', 'POST', { ml: 250 }), /could not save/);
  assert.equal(waiting(p), 0);
});

test('away from home nothing waits for the server to not answer', async () => {
  const p = await phone(() => ({ id: 5 }));
  p.snapshot = { [`day:${dayOf(new Date())}`]: day() };
  await p.app.sync();
  p.net = 'hang';
  const start = Date.now();
  assert.equal((await p.app.api('water', 'POST', { ml: 250 })).waiting, true);
  assert.equal((await p.app.api('day?date=')).summary.water_ml, 350);
  assert.ok(Date.now() - start < 300, `${Date.now() - start} ms`);
  p.net = 'up';
  assert.equal(await p.app.sync(), true); // the screen showed the copy, so it is told to refresh
  assert.deepEqual([waiting(p), p.calls.length], [0, 1]);
});

test('moving to another address keeps what is waiting', async () => {
  const p = await phone(() => ({ id: 5 }));
  p.net = 'down';
  await p.app.api('water', 'POST', { ml: 250 });
  await assert.rejects(p.app.move('10.0.0.2:9123'), /does not answer at http:\/\/10.0.0.2:9123/);
  assert.equal(p.app.status().server, 'http://10.0.0.2:8098');
  p.net = 'up'; p.answer = c => c.path === 'me' ? { id: 9 } : { id: 5 };
  await assert.rejects(p.app.move('10.0.0.2:9123'), /someone else/);
  p.answer = c => c.path === 'me' ? { id: 1 } : { id: 5 };
  await p.app.move('10.0.0.2:9123');
  assert.deepEqual([p.app.status().server, waiting(p)], ['http://10.0.0.2:9123', 0]);
  await p.start();
  assert.equal(p.app.status().server, 'http://10.0.0.2:9123');
});

test('the history of each measurement is kept, and fetched a few times a day', async () => {
  const p = await phone(() => ({})), http = p.http, asked = [];
  p.http = async (url, o) => {
    const path = url.split('/api/')[1];
    if (!path.startsWith('trends/') || p.net === 'down') return http(url, o);
    asked.push(path);
    return { status: 200, headers: H, data: { key: path } };
  };
  p.snapshot = { 'trends?days=30': { cards: [{ key: 'steps' }, { key: 'sleep_h' }] } };
  await p.start();
  const settle = () => new Promise(r => setTimeout(r, 20));
  await p.app.sync(); await settle();
  await p.app.sync(); await settle();
  assert.deepEqual(asked, ['trends/steps?days=30', 'trends/sleep_h?days=30']);
  p.net = 'down';
  assert.equal((await p.app.api('trends/sleep_h?days=30')).key, 'trends/sleep_h?days=30');
  p.net = 'up'; p.time += 7 * 3600e3;
  await p.app.sync(); await settle();
  assert.equal(asked.length, 4);
});

test('logged water is passed on right away', async () => {
  const p = await phone(() => ({ id: 5 })), seen = [];
  p.app = connect({ http: p.http, store: p.store, cache: p.cache, water: { on: () => true, write: async all => { seen.push(Object.keys(all).length); } } });
  await p.app.load();
  await p.app.api('water', 'POST', { ml: 250 });
  await p.app.sync();
  assert.equal(seen.length, 2);
  p.net = 'down';
  await p.app.api('water', 'POST', { ml: 250 });
  await p.app.sync();
  assert.equal(seen.length, 2);
});

test('health data goes up before the copy comes down', async () => {
  const p = await phone(), order = [];
  p.app = connect({ http: async (url, o) => { order.push(url.split('/api/')[1]); return p.http(url, o); }, store: p.store, cache: p.cache, health: async post => { await post({ steps: [] }); throw new Error('no matter'); } });
  await p.app.load(); await p.app.sync();
  assert.deepEqual(order, ['health', 'sync']);
});

test('addresses as people type them', () => {
  assert.equal(address(' 192.168.0.160 '), 'http://192.168.0.160:8098');
  assert.equal(address('http://ha.local:8098/'), 'http://ha.local:8098');
  assert.equal(address('https://health.example.com'), 'https://health.example.com');
  assert.throws(() => address('ftp://x'));
});
