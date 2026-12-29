import test from 'node:test';
import assert from 'node:assert/strict';
import { healthSync } from '../src/health.js';

const DAY = 86400e3;
async function phone() {
  const p = { time: 1e12, allowed: ['steps', 'sleep'], reads: [], posts: [], box: {}, answer: () => ({ stored: { steps: 2 } }) };
  p.plugin = { status: async () => ({ state: 'ready', allowed: p.allowed, wanted: 18 }), allow: async () => ({ allowed: p.allowed }), manage: async () => {},
    read: async o => { p.reads.push(o); return { data: { steps: [] }, changes: `c${p.reads.length}` }; } };
  p.store = { get: async k => p.box[k] ?? null, set: async (k, v) => { p.box[k] = v; } };
  p.post = async d => { p.posts.push(d); return p.answer(); };
  p.start = async () => { p.health = healthSync({ plugin: p.plugin, store: p.store, clock: () => p.time }); await p.health.load(); };
  await p.start();
  return p;
}

test('nothing is read until it is turned on', async () => {
  const p = await phone();
  await p.health.send(p.post);
  p.allowed = [];
  assert.equal(await p.health.on(), false);
  await p.health.send(p.post);
  assert.equal(p.reads.length, 0);
});

test('first a month, then the last week, also after a restart', async () => {
  const p = await phone();
  await p.health.on();
  await p.health.send(p.post);
  await p.health.send(p.post); // moments later: nothing
  p.time += 2 * DAY;
  await p.start();
  await p.health.send(p.post);
  p.time += 90 * DAY;
  await p.health.send(p.post);
  assert.deepEqual(p.reads.map(r => [r.days, r.changes]), [[30, undefined], [9, 'c1'], [30, 'c2']]);
  assert.equal((await p.health.status()).count, 2);
});

test('without a connection it is read again later, with nothing skipped', async () => {
  const p = await phone();
  await p.health.on();
  p.answer = () => { throw Object.assign(new Error(), { unreachable: true }); };
  await p.health.send(p.post);
  p.answer = () => ({ stored: {} });
  await p.health.send(p.post);
  assert.deepEqual(p.reads.map(r => r.days), [30, 30]);
  assert.equal((await p.health.status()).error, null);
});

test('allowing more reads the whole month again', async () => {
  const p = await phone();
  await p.health.on(); await p.health.send(p.post);
  p.allowed = ['steps', 'sleep', 'weight'];
  await p.health.on(); await p.health.send(p.post);
  assert.deepEqual(p.reads.map(r => r.days), [30, 30]);
});

test('problems are shown', async () => {
  const p = await phone();
  await p.health.on();
  p.answer = () => { throw Object.assign(new Error('Not Found'), { status: 404 }); };
  await p.health.send(p.post);
  assert.match((await p.health.status()).error, /2\.2\.0/);
  p.allowed = []; p.health.hurry();
  await p.health.send(p.post);
  assert.match((await p.health.status()).error, /no longer/);
  await p.health.off();
  assert.equal((await p.health.status()).on, false);
});
