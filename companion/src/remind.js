// Works out what the phone should remind of, and takes over what was tapped on a reminder while the app was closed.
import { minutes } from '../../healthdash/app/static/remind.js';
import { dayOf, shiftDay, weekday } from './offline.js';

const num = v => v.toLocaleString(undefined, { maximumFractionDigits: 1 });
export const DRINK = 250;

/* One rule per habit. days: bit 0 is Monday. until: silent up to and including that day, because it is done. */
export function plan(habits, day) {
  return habits.filter(q => q.remind && !q.archived).map(q => {
    const now = day.habits.find(x => x.id === q.id) || q;
    // What was logged on the phone since the last sync is in the summary, but not yet in the automatic habit.
    const value = q.kind === 'auto' ? day.summary[q.metric] ?? now.value : now.value;
    const done = !q.at_most && (now.marked || value > 0 && value >= q.target - 1e-9), workout = /^(did|min):/.test(q.metric), once = q.kind === 'check' || workout && q.target === 1 && q.unit === 'sessions';
    const until = now.protected ? day.day : q.at_most ? null : q.per_week && now.week_done >= q.per_week ? shiftDay(day.day, 6 - weekday(day.day)) : done ? day.day : null;
    const tap = q.kind === 'check' || workout && !q.at_most ? 'check' : q.kind === 'count' && q.target <= 20 ? 'count' : q.metric === 'water_ml' ? 'water' : null;
    // Skip today asks whether to protect the streak, if there is one. Weekly habits have other days left.
    const protect = !q.per_week && now.passes_left != null && (now.streak > 0 || now.can_protect) ? { month: day.day.slice(0, 7), left: now.passes_left } : null;
    return { id: q.id, protect, title: `${q.icon || ''} ${q.name}`.trim(), days: q.per_week ? 127 : q.weekdays, at: minutes(q.remind), until, tap,
      text: once ? 'Time for your habit' : `Goal: ${q.at_most ? 'at most' : 'at least'} ${num(q.target)} ${q.unit || ''}`.trim(),
      button: { check: 'Done', count: `+1 ${q.unit || ''}`.trim(), water: `+${DRINK} ml` }[tap] || null };
  });
}

/* plugin: set({reminders}), taps() -> {taps: [{id, tap, date, at}]}, forget({at}), forget({}), status(), allow() */
export function reminders({ plugin, store, app, clock = () => new Date() }) {
  let last, busy = null;

  async function update() {
    const paired = app.status().paired, today = dayOf(clock());
    const habits = paired ? app.local('habits')?.habits : [], day = paired ? app.local(`day?date=${today}`) : {};
    if (!habits || !day) return; // nothing known yet: leave what is set
    const list = plan(habits, day), text = JSON.stringify([paired, list]);
    if (text === last) return;
    if (!paired) await plugin.forget({});
    await plugin.set({ reminders: list });
    last = text;
    if (list.length && !await store.get('remind-asked')) {
      await store.set('remind-asked', '1');
      await plugin.allow();
    }
  }

  /* Logs what was tapped. Resolves to how many. Each is forgotten only once it is safe in the outbox. */
  async function take() {
    let count = 0;
    if (!app.status().paired) return 0;
    for (const t of (await plugin.taps()).taps) {
      try {
        if (t.tap === 'water') await app.api('water', 'POST', { ml: DRINK, at: new Date(t.at).toISOString() });
        else if (t.tap === 'protect') await app.api(`habits/${t.id}/protect`, 'POST', { date: t.date, on: true });
        else {
          const had = app.local(`day?date=${t.date}`)?.habits.find(q => q.id === t.id)?.value || 0;
          await app.api(`habits/${t.id}/log`, 'POST', { date: t.date, value: t.tap === 'count' ? had + 1 : 1 });
        }
        count++;
      } catch (e) { if (!e.status || e.status === 401) break; /* else refused, such as for a deleted habit */ }
      await plugin.forget({ at: t.at });
    }
    return count;
  }

  return { update, take: () => busy ||= take().finally(() => { busy = null; }), status: () => plugin.status() };
}
