import test from 'node:test';
import assert from 'node:assert/strict';
import { plan, reminders } from '../src/remind.js';
import { minutes, say } from '../../healthdash/app/static/remind.js';

const habit = o => ({ id: 1, name: 'Read', icon: '📖', kind: 'check', target: 1, unit: '', weekdays: 127, per_week: null, at_most: 0, archived: 0, value: 0, week_done: 0, remind: { times: ['08:00'] }, ...o });
const day = (habits, summary = {}) => ({ day: '2026-12-29', habits, summary }); // a Tuesday
const one = (o, summary) => { const q = habit(o); return plan([q], day([q], summary))[0]; };

test('times of a day', () => {
  assert.deepEqual(minutes({ times: ['08:00', '21:30'] }), [480, 1290]);
  assert.deepEqual(minutes({ every: 180, from: '09:00', to: '16:00' }), [540, 720, 900]);
  assert.equal(say({ every: 60, from: '09:00', to: '16:00' }), 'every hour, 09:00 to 16:00');
});

test('silent once done, for the day or the week', () => {
  assert.equal(one({}).until, null);
  assert.equal(one({ value: 1 }).until, '2026-12-29');
  assert.equal(one({ per_week: 3, week_done: 2, value: 1 }).until, '2026-12-29');
  assert.equal(one({ per_week: 3, week_done: 3 }).until, '2027-01-03');
  assert.equal(one({ kind: 'count', at_most: 1, target: 2, value: 1 }).until, null);
  assert.equal(one({ kind: 'auto', metric: 'water_ml', unit: 'ml', target: 2000 }, { water_ml: 2000 }).until, '2026-12-29'); // logged offline
});

test('buttons, and habits without reminders', () => {
  assert.equal(one({}).button, 'Done');
  assert.equal(one({ kind: 'count', target: 8, unit: 'glasses' }).button, '+1 glasses');
  assert.equal(one({ kind: 'count', target: 30, unit: 'min' }).button, null);
  assert.equal(one({ kind: 'auto', metric: 'water_ml', unit: 'ml', target: 2000 }).button, '+250 ml');
  assert.equal(one({ kind: 'auto', metric: 'steps', unit: 'steps', target: 8000 }).button, null);
  const stretch = o => one({ kind: 'auto', metric: 'did:stretching', unit: 'sessions', ...o });
  assert.deepEqual([stretch().button, stretch().text, stretch().until], ['Done', 'Time for your habit', null]);
  assert.equal(stretch({ marked: true }).until, '2026-12-29');
  assert.equal(stretch({ metric: 'min:stretching', unit: 'min', target: 10 }).text, 'Goal: at least 10 min');
  assert.equal(one({ protected: true }).until, '2026-12-29');
  assert.deepEqual(one({ streak: 4, passes_left: 1 }).protect, { month: '2026-12', left: 1 });
  assert.deepEqual([one({ streak: 0, passes_left: 2 }).protect, one({ streak: 4 }).protect, one({ streak: 4, passes_left: 2, per_week: 3 }).protect], [null, null, null]);
  assert.equal(plan([habit({ remind: null }), habit({ archived: 1 })], day([])).length, 0);
});

function phone(habits) {
  const p = { sets: [], taps: [], asked: 0, box: {}, posts: [], paired: true };
  p.plugin = { set: async o => { p.sets.push(o.reminders); }, taps: async () => ({ taps: [...p.taps] }), allow: async () => { p.asked++; },
    forget: async ({ at }) => { p.taps = at ? p.taps.filter(t => t.at !== at) : []; } };
  p.app = { status: () => ({ paired: p.paired }), local: path => path === 'habits' ? habits && { habits } : habits && day(habits),
    api: async (path, method, data) => { await p.refuse?.(); p.posts.push([path, data]); } };
  p.remind = reminders({ plugin: p.plugin, app: p.app, clock: () => new Date(2026, 11, 29, 12), store: { get: async k => p.box[k], set: async (k, v) => { p.box[k] = v; } } });
  return p;
}

test('the phone is told only of changes, and permission is asked once', async () => {
  const list = [habit()], p = phone(list);
  await p.remind.update(); await p.remind.update();
  list[0] = habit({ value: 1 });
  await p.remind.update();
  assert.equal(p.sets.length, 2);
  assert.equal(p.asked, 1);
  p.paired = false; p.taps = [{ at: 1 }];
  await p.remind.update();
  assert.deepEqual([p.sets.at(-1), p.taps], [[], []]);
  const empty = phone(null);
  await empty.remind.update(); // nothing known: what is set stays
  assert.equal(empty.sets.length, 0);
});

test('taps are logged once, on the day they were for', async () => {
  const p = phone([habit(), habit({ id: 2, kind: 'count', value: 3 })]);
  p.taps = [{ id: 1, tap: 'check', date: '2026-12-28', at: 1 }, { id: 2, tap: 'count', date: '2026-12-29', at: 2 }, { id: 3, tap: 'water', date: '2026-12-29', at: 3 }, { id: 1, tap: 'protect', date: '2026-12-29', at: 4 }];
  assert.deepEqual(await Promise.all([p.remind.take(), p.remind.take()]), [4, 4]);
  assert.deepEqual(p.posts, [['habits/1/log', { date: '2026-12-28', value: 1 }], ['habits/2/log', { date: '2026-12-29', value: 4 }], ['water', { ml: 250, at: new Date(3).toISOString() }], ['habits/1/protect', { date: '2026-12-29', on: true }]]);
  assert.equal(await p.remind.take(), 0);
  p.taps = [{ id: 1, tap: 'check', date: '2026-12-29', at: 4 }];
  p.refuse = () => { throw new Error('storage full'); };
  await p.remind.take();
  assert.equal(p.taps.length, 1); // kept for the next time
  p.refuse = () => { throw Object.assign(new Error('no such habit'), { status: 404 }); };
  await p.remind.take();
  assert.equal(p.taps.length, 0);
});
