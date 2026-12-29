import { h, s, $, api, toast, shift, toDate, dayName, clockTime, n, mins, hours, ago } from './dom.js';
import { chart, byWeek, ring, heatmap, hideTip } from './charts.js';
import * as F from './forms.js';

const main = $('main');
let ctx, loads = 0;

const icon = d => s('svg', { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' }, s('path', { d }));
const tick = () => icon('M5 12.5l4.5 4.5L19 7.5');
const PAGES = {
  today: ['Today', 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4', today],
  habits: ['Habits', 'M4 6l2 2 3-3M4 13l2 2 3-3M4 20l2 2 3-3M13 6h7M13 13h7M13 20h7', habits],
  training: ['Training', 'M6.5 7v10M17.5 7v10M3 9.5v5M21 9.5v5M6.5 12h11', training],
  trends: ['Trends', 'M3 17l6-6 4 4 8-9M15 6h6v6', trends],
  settings: ['Settings', 'M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5', settings],
};

function route() {
  const [name, query] = location.hash.replace(/^#\/?/, '').split('?');
  return [PAGES[name] ? name : 'today', new URLSearchParams(query)];
}
const go = (page, params = {}) => { location.hash = `/${page}?${new URLSearchParams(params)}`; };

async function render() {
  const [name, params] = route(), mine = ++loads;
  $('nav').replaceChildren(h('div', { class: 'brand' }, 'HealthDash'), ...Object.entries(PAGES).map(([k, p]) =>
    h('a', { href: `#/${k}`, 'aria-current': k === name && 'page' }, icon(p[1]), p[0])));
  hideTip();
  main.classList.add('busy');
  try {
    ctx ||= await api('me');
    const nodes = await PAGES[name][2](params);
    if (mine !== loads) return; // a newer page was opened meanwhile
    const same = main.dataset.page === name, y = scrollY;
    main.replaceChildren(...nodes.filter(Boolean));
    main.dataset.page = name;
    scrollTo(0, same ? y : 0);
  } catch (e) {
    if (mine === loads) main.replaceChildren(h('div', { class: 'card stack' }, h('p', {}, e.message), h('div', {}, h('button', { class: 'btn', onclick: render }, 'Try again'))));
  } finally { if (mine === loads) main.classList.remove('busy'); }
}
async function act(path, method, data) { try { await api(path, method, data); } catch (e) { toast(e.message); } render(); }

const head = (title, ...right) => h('div', { class: 'head' }, h('h1', {}, title), right);
const card = (title, actions, ...body) => h('section', { class: 'card' }, h('header', {}, h('h2', {}, title), actions), body);
const segment = (label, options, value, pick) => h('div', { class: 'seg', role: 'group', 'aria-label': label }, options.map(([v, text]) =>
  h('button', { 'aria-pressed': String(v === value), onclick: () => pick(v) }, text)));

// ---- today ----

async function today(params) {
  const d = await api(`day?date=${params.get('d') || ''}`);
  const { summary: x, day } = d, { goals: g, modules: m } = ctx, isToday = day === d.today;
  const to = v => go('today', v >= d.today ? {} : { d: v });
  const title = isToday ? 'Today' : day === shift(d.today, -1) ? 'Yesterday' : dayName(day, { weekday: 'long', day: 'numeric', month: 'long' });

  const tile = (color, label, value, unit, extra = {}) => h('div', { class: 'tile', c: `var(--${color})` },
    h('div', { class: 'label' }, h('span', { class: 'dot' }), label),
    h('div', { class: 'value' }, value, unit && h('small', {}, ' ' + unit)),
    extra.goal ? h('div', { class: 'meter', role: 'img', 'aria-label': `${Math.round(100 * (extra.now || 0) / extra.goal)}% of goal` }, h('i', { css: { width: Math.min(100, 100 * (extra.now || 0) / extra.goal) + '%' } })) : null,
    extra.sub && h('div', { class: 'muted small' }, extra.sub), extra.acts && h('div', { class: 'acts' }, extra.acts));
  const drink = ml => h('button', { class: 'btn', 'aria-label': `Add ${ml} ml of water`, onclick: async () => {
    const at = new Date(); const [Y, M, D] = day.split('-'); at.setFullYear(Y, M - 1, D);
    try {
      const { id } = await api('water', 'POST', { ml, at: at.toISOString() });
      toast(`Added ${ml} ml`, { label: 'Undo', run: () => act(`water/${id}`, 'DELETE') });
    } catch (e) { toast(e.message); }
    render();
  } }, `+${ml}`);
  const weight = d.last.weight;

  const due = d.habits.filter(q => q.due), rest = d.habits.filter(q => !q.due);
  const done = due.filter(q => q.done).length;
  return [
    head(title,
      h('div', { class: 'row' },
        h('button', { class: 'btn icon', 'aria-label': 'Previous day', onclick: () => to(shift(day, -1)) }, '‹'),
        h('button', { class: 'btn icon', 'aria-label': 'Next day', disabled: isToday, onclick: () => to(shift(day, 1)) }, '›'),
        h('button', { class: 'btn primary', onclick: () => F.logMenu(ctx, day, render) }, 'Log'))),
    h('div', { class: 'strip' }, d.strip.map(q => h('button', { 'aria-current': q.day === day && 'date', onclick: () => to(q.day),
      'aria-label': `${dayName(q.day)}: ${q.done} of ${q.due} habits done` },
      dayName(q.day, { weekday: 'short' }), ring(q.due ? q.done / q.due : 0, toDate(q.day).getDate())))),
    h('div', { class: 'cols today' },
      h('div', { class: 'stack' },
        card('Habits', due.length ? h('span', { class: 'muted' }, `${done} of ${due.length} done`) : null,
          due.map(q => habitRow(q, day)),
          !d.habits.length && h('div', { class: 'stack' }, h('p', { class: 'empty' }, 'No habits yet. Add one to tick off, count, or have filled in from your health data.'),
            h('div', {}, h('button', { class: 'btn', onclick: () => F.habitForm(ctx, render) }, 'Add a habit'))),
          rest.length > 0 && h('p', { class: 'muted small pad' }, `Not planned today: ${rest.map(q => q.name).join(', ')}`)),
        card('Workouts', h('button', { class: 'btn quiet', onclick: () => F.workoutForm(ctx, day, render) }, 'Add'),
          d.activities.length ? h('div', {}, d.activities.map(activityRow)) : h('p', { class: 'empty' }, isToday ? 'Nothing yet today.' : 'No workouts on this day.'))),
      h('div', { class: 'stack' },
        h('div', { class: 'tiles' },
          tile('steps', 'Steps', n(x.steps), '', { goal: g.steps, now: x.steps, sub: [x.distance_km && `${n(x.distance_km, 1)} km`, x.floors && `${n(x.floors)} floors`].filter(Boolean).join(', ') || `Goal ${n(g.steps)}` }),
          tile('move', 'Workout time', mins(x.active_min), '', { goal: g.active_min, now: x.active_min, sub: x.active_kcal ? `${n(x.active_kcal)} kcal active` : `Goal ${g.active_min} min` }),
          m.water && tile('water', 'Water', n(x.water_ml || 0), 'ml', { goal: g.water_ml, now: x.water_ml, acts: [drink(250), drink(500), h('button', { class: 'btn', onclick: () => F.waterForm(day, render) }, 'Other')] }),
          m.food && tile('food', 'Calories', n(x.kcal || 0), 'kcal', { goal: g.kcal, now: x.kcal,
            sub: x.kcal ? (x.kcal > g.kcal ? `${n(x.kcal - g.kcal)} over goal` : `${n(g.kcal - x.kcal)} left`) : `Goal ${n(g.kcal)}`, acts: [h('button', { class: 'btn', onclick: () => F.foodForm(ctx, day, render) }, 'Log food')] }),
          m.sleep && tile('steps', 'Sleep', hours(x.sleep_h), '', { goal: g.sleep_h, now: x.sleep_h,
            sub: x.deep_h != null ? `Deep ${hours(x.deep_h)}, REM ${hours(x.rem_h)}` : d.sleep.length ? `${clockTime(d.sleep[0].start_ts)} to ${clockTime(d.sleep.at(-1).end_ts)}` : `Goal ${g.sleep_h} h` }),
          tile('heart', 'Resting heart rate', x.resting_hr ? n(x.resting_hr) : '–', x.resting_hr ? 'bpm' : '', { sub: [x.hr_min && `Range ${n(x.hr_min)} to ${n(x.hr_max)}`, x.hrv && `HRV ${n(x.hrv)} ms`].filter(Boolean).join(', ') || 'No data' }),
          m.body && tile('body', 'Weight', weight ? n(weight.value, 1) : '–', weight ? 'kg' : '', {
            sub: weight ? (weight.day === day ? 'Measured this day' : `Measured ${dayName(weight.day, { day: 'numeric', month: 'short' })}`) : 'No data', acts: [h('button', { class: 'btn', onclick: () => F.bodyForm(day, render) }, 'Log weight')] }),
          x.spo2 && tile('heart', 'Blood oxygen', n(x.spo2, 1), '%', { sub: 'Average' })),
        m.food && d.food.length > 0 && foodCard(d.food, x),
        m.water && d.water.length > 0 && card('Water log', null, h('div', {}, d.water.map(w => entry(`${n(w.ml)} ml`, clockTime(w.ts), w, 'water', () => F.waterForm(day, render, w))))),
        m.sleep && d.sleep.length > 0 && card('Sleep log', null, h('div', {}, d.sleep.map(q => entry(`${clockTime(q.start_ts)} to ${clockTime(q.end_ts)}`, mins((q.end_ts - q.start_ts) / 60), q, 'sleep'))))))];
}

const entry = (title, sub, row, table, edit) => h('div', { class: 'item' }, h('div', { class: 'grow' }, h('div', { class: 'title' }, title), h('div', { class: 'muted small' }, sub, row.source !== 'manual' && `, ${F.SOURCES[row.source]}`)),
  edit && row.source === 'manual' && h('button', { class: 'btn quiet', 'aria-label': `Edit ${title}`, onclick: edit }, 'Edit'),
  h('button', { class: 'btn quiet danger', 'aria-label': `Delete ${title}`, onclick: () => act(`${table}/${row.id}`, 'DELETE') }, 'Delete'));

function foodCard(food, x) {
  const macros = [['Protein', x.protein], ['Carbs', x.carbs], ['Fat', x.fat]].filter(q => q[1] != null);
  return card('Food', macros.length ? h('span', { class: 'muted small' }, macros.map(q => `${q[0]} ${n(q[1])} g`).join(', ')) : null,
    ctx.meals.filter(q => food.some(f => f.meal === q)).map(meal => h('div', {}, h('h3', { class: 'muted' }, meal[0].toUpperCase() + meal.slice(1)),
      food.filter(f => f.meal === meal).map(f => entry(f.name, `${n(f.kcal)} kcal`, f, 'food')))));
}

function habitRow(q, day) {
  const log = value => act(`habits/${q.id}/log`, 'POST', { date: day, value });
  const goal = `${q.at_most ? 'at most ' : ''}${n(q.target, 1)} ${q.unit}`;
  const streak = q.per_week ? `${q.week_done} of ${q.per_week} this week` : q.streak > 1 ? `${q.streak} day streak` : '';
  let control;
  if (q.kind === 'check') control = h('button', { class: 'check', 'aria-pressed': String(q.done), 'aria-label': `${q.name} done`, onclick: () => log(q.done ? 0 : 1) }, tick());
  else if (q.kind === 'count') {
    const step = q.target >= 20 ? 5 : 1;
    control = h('div', { class: 'stepper' }, h('button', { 'aria-label': `Less ${q.name}`, onclick: () => log(Math.max(0, q.value - step)) }, '−'),
      h('button', { class: 'btn val quiet num', 'aria-label': `Set ${q.name}`, css: { width: 'auto', 'border-radius': '10px', 'font-size': '15px' }, onclick: () => F.open(q.name, F.form({
        parts: [{ key: 'value', label: `Value${q.unit ? ` (${q.unit})` : ''}`, type: 'number', step: 'any', value: q.value }], save: async v => { await api(`habits/${q.id}/log`, 'POST', { date: day, value: v.value || 0 }); F.close(); render(); } })) }, n(q.value, 1)),
      h('button', { 'aria-label': `More ${q.name}`, onclick: () => log(q.value + step) }, '+'));
  } else control = h('span', { class: 'check' + (q.done ? ' on' : ''), role: 'img', 'aria-label': q.done ? 'Done' : 'Not done yet' }, tick());
  const session = q.unit === 'sessions' && q.target === 1;
  const detail = [session ? '' : q.kind === 'auto' ? `${n(q.value, 1)} of ${goal}` : q.kind === 'count' ? `Goal ${goal}` : '', streak].filter(Boolean).join(', ');
  return h('div', { class: 'habit' }, h('span', { class: 'emoji', 'aria-hidden': 'true' }, q.icon || '•'),
    h('div', { class: 'grow' }, h('div', { class: 'name' }, q.name), detail && h('div', { class: 'muted small' }, detail)), control);
}

function activityRow(a) {
  const facts = [mins(a.duration_s / 60), F.distance(a), F.pace(a), a.volume_kg && `${n(a.volume_kg)} kg lifted`, a.avg_hr && `${n(a.avg_hr)} bpm`].filter(Boolean).join(', ');
  return h('button', { class: 'item', onclick: () => F.showActivity(ctx, a.id, render).catch(e => toast(e.message)) },
    h('div', { class: 'grow' }, h('div', { class: 'title' }, a.title), h('div', { class: 'muted small' }, facts)), a.title !== ctx.types[a.type] && h('span', { class: 'badge' }, ctx.types[a.type]));
}

// ---- habits ----

async function habits() {
  const { habits: list, today: day } = await api('habits');
  const live = list.filter(q => !q.archived), old = list.filter(q => q.archived);
  const move = (i, by) => { const ids = live.map(q => q.id); [ids[i], ids[i + by]] = [ids[i + by], ids[i]]; act('habits/order', 'POST', { ids }); };
  const when = q => q.per_week ? `${q.per_week}× a week` : q.weekdays === 127 ? 'Every day' : q.weekdays === 31 ? 'Weekdays'
    : ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].filter((_, i) => q.weekdays >> i & 1).join(', ');
  const what = q => q.kind === 'check' ? '' : q.unit === 'sessions' && q.target === 1 ? ' (automatic)' : `, ${q.at_most ? 'at most' : 'at least'} ${n(q.target, 1)} ${q.unit}${q.kind === 'auto' ? ' (automatic)' : ''}`;
  const units = (v, u) => `${v} ${u}${v === 1 ? '' : 's'}`;
  return [head('Habits', h('button', { class: 'btn primary', onclick: () => F.habitForm(ctx, render) }, 'New habit')),
    !live.length && h('section', { class: 'card' }, h('p', { class: 'empty' }, 'No habits yet. Automatic habits, such as 8,000 steps or 3 workouts a week, fill themselves in from your data.')),
    h('div', { class: 'cols' }, live.map((q, i) => h('section', { class: 'card' },
      h('div', { class: 'row' }, h('span', { css: { 'font-size': '22px' }, 'aria-hidden': 'true' }, q.icon || '•'),
        h('div', { class: 'grow' }, h('h2', {}, q.name), h('p', { class: 'muted small' }, when(q) + what(q)))),
      h('div', { class: 'facts' }, h('div', {}, h('b', {}, units(q.streak, q.unit_streak)), h('span', {}, 'Current streak')), h('div', {}, h('b', {}, units(q.best, q.unit_streak)), h('span', {}, 'Best streak')),
        h('div', {}, h('b', {}, q.rate == null ? '–' : `${Math.round(q.rate * 100)}%`), h('span', {}, 'Last 30 days'))),
      heatmap(q, day),
      h('div', { class: 'row wrap pad' }, h('button', { class: 'btn quiet', onclick: () => F.habitForm(ctx, render, q) }, 'Edit'),
        h('button', { class: 'btn quiet', onclick: () => act(`habits/${q.id}/archive`, 'POST', { archived: true }) }, 'Archive'), h('span', { class: 'grow' }),
        h('button', { class: 'btn icon quiet', 'aria-label': `Move ${q.name} up`, disabled: i === 0, onclick: () => move(i, -1) }, '↑'),
        h('button', { class: 'btn icon quiet', 'aria-label': `Move ${q.name} down`, disabled: i === live.length - 1, onclick: () => move(i, 1) }, '↓'))))),
    old.length > 0 && h('div', { class: 'pad' }, card('Archived', null, h('div', {}, old.map(q => h('div', { class: 'item' }, h('div', { class: 'grow title' }, `${q.icon} ${q.name}`),
      h('button', { class: 'btn quiet', onclick: () => act(`habits/${q.id}/archive`, 'POST', { archived: false }) }, 'Restore'),
      h('button', { class: 'btn quiet danger', onclick: () => confirm(`Delete "${q.name}" and its whole history?`) && act(`habits/${q.id}`, 'DELETE') }, 'Delete'))))))];
}

// ---- training ----

const RANGES = [[30, '30 days'], [90, '90 days'], [365, 'Year']];

async function training(params) {
  const days = +(params.get('days') || 30), type = params.get('type') || '', set = o => go('training', { days, type, ...o });
  const t = await api(`training?days=${days}`);
  const present = [...new Set(t.activities.map(a => a.type))];
  const list = t.activities.filter(a => !type || a.type === type);
  const sum = f => list.reduce((acc, a) => acc + (f(a) || 0), 0);
  const weeks = new Map();
  for (let d = shift(t.start, -((toDate(t.start).getDay() + 6) % 7)); d <= t.end; d = shift(d, 7)) weeks.set(d, { day: d, week: true, minutes: 0, km: 0, m: 0 });
  for (const a of list) {
    const w = weeks.get(shift(a.day, -((toDate(a.day).getDay() + 6) % 7)));
    w.minutes += a.duration_s / 60; w.km += (a.distance_m || 0) / 1000; w.m += a.distance_m || 0;
  }
  const rows = [...weeks.values()], swim = type === 'swim';
  const stat = (label, value) => h('div', { class: 'tile' }, h('div', { class: 'label' }, label), h('div', { class: 'value' }, value));
  const gym = (!type || type === 'strength') && t.lifts.length > 0;
  let shown = 15;
  const listBox = h('div', {});
  const fill = () => listBox.replaceChildren(...list.slice(0, shown).map(a => { const r = activityRow(a); r.firstChild.lastChild.textContent = `${dayName(a.day)}: ` + r.firstChild.lastChild.textContent; return r; }),
    ...(list.length > shown ? [h('button', { class: 'btn quiet', onclick() { shown += 50; fill(); } }, 'Show more')] : []));
  fill();
  const log = card('Workouts', h('span', { class: 'muted' }, n(list.length)), list.length ? listBox : h('p', { class: 'empty' }, 'No workouts in this period.'));
  if (!gym) log.classList.add('span');
  return [head('Training', h('button', { class: 'btn primary', onclick: () => F.workoutForm(ctx, undefined, render, type || 'strength') }, 'Log workout')),
    h('div', { class: 'row wrap', css: { 'margin-bottom': '16px' } }, segment('Period', RANGES, days, v => set({ days: v })),
      h('select', { class: 'in', 'aria-label': 'Workout type', css: { width: 'auto' }, onchange: e => set({ type: e.target.value }) }, h('option', { value: '' }, 'All types'),
        [...new Set([...present, type].filter(Boolean))].map(k => h('option', { value: k, selected: k === type }, ctx.types[k])))),
    h('div', { class: 'tiles four' }, stat('Workouts', n(list.length)), stat('Time', mins(sum(a => a.duration_s) / 60)),
      stat('Distance', swim ? `${n(sum(a => a.distance_m))} m` : `${n(sum(a => a.distance_m) / 1000, 1)} km`), sum(a => a.volume_kg) ? stat('Weight lifted', `${n(sum(a => a.volume_kg) / 1000, 1)} t`) : stat('Average time', list.length ? mins(sum(a => a.duration_s) / 60 / list.length) : '–')),
    h('div', { class: 'cols' },
      chart({ title: 'Time per week', rows, series: [{ key: 'minutes', name: 'Time', color: 'var(--move)' }], fmt: mins, axis: v => `${n(v)} min` }),
      type !== 'strength' && chart({ title: 'Distance per week', rows, series: [{ key: swim ? 'm' : 'km', name: 'Distance', color: 'var(--steps)' }], fmt: v => swim ? `${n(v)} m` : `${n(v, 1)} km`, axis: v => n(v, 1) }),
      gym && t.muscles.length > 0 && card('Working sets per muscle', null, t.muscles.map(q => h('div', { class: 'hbar' }, h('span', { class: 'muted' }, q.muscle[0].toUpperCase() + q.muscle.slice(1).replace('_', ' ')),
        h('div', { class: 'bar', css: { width: 100 * q.sets / t.muscles[0].sets + '%' } }), h('span', { class: 'num' }, n(q.sets))))),
      gym && liftCard(t.lifts),
      log,
      gym && card('Personal records', h('span', { class: 'muted small' }, 'All time'), h('div', { class: 'scroll' }, h('table', {},
        h('thead', {}, h('tr', {}, h('th', {}, 'Exercise'), h('th', { class: 'r' }, 'Best set'), h('th', { class: 'r' }, 'Est. 1RM'))),
        h('tbody', {}, t.lifts.slice(0, 15).map(q => h('tr', {}, h('td', {}, q.exercise), h('td', { class: 'r' }, `${n(q.best_weight, 1)} kg`), h('td', { class: 'r' }, q.e1rm ? `${n(q.e1rm, 1)} kg` : '–'))))))))];
}

function liftCard(lifts) {
  const box = h('div', {});
  const pick = async name => {
    const { points } = await api(`lift?exercise=${encodeURIComponent(name)}`);
    const c = chart({ title: 'Estimated one-rep max', note: 'All time, from sets of 12 reps or fewer', rows: points, kind: 'line', label: r => dayName(r.day, { day: 'numeric', month: 'short', year: 'numeric' }),
      series: [{ key: 'e1rm', name: 'Est. 1RM', color: 'var(--move)' }], fmt: v => `${n(v, 1)} kg`, axis: v => n(v, 1) });
    c.querySelector('header').after(select);
    box.replaceChildren(c);
  };
  const select = h('select', { class: 'in', 'aria-label': 'Exercise', onchange: e => pick(e.target.value).catch(x => toast(x.message)) }, lifts.map(q => h('option', { value: q.exercise }, q.exercise)));
  pick(lifts[0].exercise).catch(x => toast(x.message));
  return box;
}

// ---- trends ----

async function trends(params) {
  const days = +(params.get('days') || 30), { goals: g, modules: m } = ctx;
  const { days: all } = await api(`range?days=${days}`);
  // Start where the data starts, so a new installation does not show a mostly empty year.
  const first = all.findIndex(r => ['steps', 'sleep_h', 'weight', 'resting_hr', 'water_ml', 'kcal'].some(k => r[k] != null));
  const raw = first > 0 ? all.slice(Math.min(first, all.length - 7)) : all;
  const weekly = raw.length > 92;
  const plot = (title, keys, opts) => {
    const seen = raw.filter(r => keys.some(k => r[k.key] != null));
    const avg = seen.length && seen.reduce((a, r) => a + keys.reduce((b, k) => b + (r[k.key] || 0), 0), 0) / seen.length;
    return chart({ title, rows: weekly ? byWeek(raw, keys.map(k => k.key)) : raw, series: keys, note: avg ? `${opts.avgLabel || 'Average'} ${opts.fmt(avg)}${weekly ? ', shown as weekly averages' : ''}` : '', ...opts });
  };
  const hAxis = v => `${n(v, 1)}h`;
  return [head('Trends', segment('Period', [[7, '7 days'], ...RANGES], days, v => go('trends', { days: v }))),
    h('div', { class: 'cols' },
      plot('Steps', [{ key: 'steps', name: 'Steps', color: 'var(--steps)' }], { goal: g.steps, fmt: v => n(v) }),
      m.sleep && (raw.some(r => r.deep_h != null)
        ? plot('Sleep', [{ key: 'deep_h', name: 'Deep', color: 'var(--sleep-deep)' }, { key: 'rem_h', name: 'REM', color: 'var(--sleep-rem)' }, { key: 'light_h', name: 'Light', color: 'var(--sleep-light)' }], { goal: g.sleep_h, fmt: hours, axis: hAxis })
        : plot('Sleep', [{ key: 'sleep_h', name: 'Sleep', color: 'var(--steps)' }], { goal: g.sleep_h, fmt: hours, axis: hAxis })),
      m.body && plot('Weight', [{ key: 'weight', name: 'Weight', color: 'var(--body)' }], { kind: 'line', goal: g.weight, goalName: 'Target', fmt: v => `${n(v, 1)} kg`, axis: v => n(v, 1) }),
      m.body && raw.some(r => r.body_fat) && plot('Body fat', [{ key: 'body_fat', name: 'Body fat', color: 'var(--body)' }], { kind: 'line', fmt: v => `${n(v, 1)}%`, axis: v => n(v, 1) }),
      plot('Resting heart rate', [{ key: 'resting_hr', name: 'Resting', color: 'var(--heart)' }], { kind: 'line', fmt: v => `${n(v)} bpm`, axis: v => n(v, 1) }),
      raw.some(r => r.hrv) && plot('Heart rate variability', [{ key: 'hrv', name: 'HRV', color: 'var(--heart)' }], { kind: 'line', fmt: v => `${n(v)} ms`, axis: v => n(v, 1) }),
      m.water && plot('Water', [{ key: 'water_ml', name: 'Water', color: 'var(--water)' }], { goal: g.water_ml, fmt: v => `${n(v)} ml`, axis: v => n(v) }),
      m.food && plot('Calories eaten', [{ key: 'kcal', name: 'Calories', color: 'var(--food)' }], { goal: g.kcal, fmt: v => `${n(v)} kcal`, axis: v => n(v) }),
      m.food && raw.some(r => r.protein) && plot('Protein', [{ key: 'protein', name: 'Protein', color: 'var(--food)' }], { goal: g.protein, fmt: v => `${n(v)} g`, axis: v => n(v) }),
      raw.some(r => r.vo2_max) && plot('VO₂ max', [{ key: 'vo2_max', name: 'VO₂ max', color: 'var(--heart)' }], { kind: 'line', fmt: v => n(v, 1) }))];
}

// ---- settings ----

const reload = async () => { ctx = await api('me'); render(); };
const put = message => async v => { await api('settings', 'PUT', v); toast(message); await reload(); };

async function settings() {
  ctx = await api('me');
  const { goals: g, modules: m, hevy, phone, hass } = ctx;
  const goal = (key, label) => ({ key, label, type: 'number', step: 'any', value: g[key], half: true });
  const state = (ok, text) => h('span', { class: `state ${ok === true ? 'ok' : ok === false ? 'bad' : ''}` }, text);
  const names = { water: 'Water', food: 'Food and calories', sleep: 'Sleep', body: 'Weight and body' };

  const hs = hevy.status;
  const hevyCard = card('Hevy', state(!hevy.connected ? null : hs ? hs.ok : null, !hevy.connected ? 'Not connected' : !hs ? 'First import running…' : hs.ok ? `Synced ${ago(hs.at)}` : 'Sync failed'),
    hevy.connected ? h('div', { class: 'stack' }, hs && !hs.ok && h('p', { class: 'err' }, hs.error),
      h('div', { class: 'row wrap' }, h('button', { class: 'btn', async onclick(e) {
        e.target.disabled = true; e.target.textContent = 'Syncing…';
        try { const r = await api('hevy/sync', 'POST'); toast(r.ok ? `${r.updated} workouts updated` : r.error); } catch (x) { toast(x.message); }
        reload();
      } }, 'Sync now'), h('button', { class: 'btn danger', onclick: async () => { if (confirm('Disconnect Hevy? Imported workouts stay.')) { await act('hevy', 'DELETE'); } } }, 'Disconnect')))
      : h('div', {}, h('p', { class: 'muted' }, 'Imports every workout with all sets, and your weight log. Needs Hevy Pro: create a key in Hevy’s web app under Settings, Developer.'),
        F.form({ parts: [{ key: 'key', label: 'API key', type: 'password' }], button: 'Connect', save: async v => { await api('hevy', 'PUT', v); toast('Connected. Importing your workouts.'); reload(); } })));

  const ps = phone.status;
  const total = ps && Object.values(ps.counts).reduce((a, b) => a + b, 0);
  const phoneCard = card('Samsung Health', state(ps ? Date.now() / 1000 - ps.at < 2 * 86400 : phone.test_at ? null : null, ps ? `Received ${ago(ps.at)}` : phone.test_at ? 'Test received, no data yet' : 'No data yet'),
    h('div', { class: 'stack' },
      ps && h('p', { class: 'muted small' }, `Last delivery: ${n(total)} records${ps.skipped ? `, ${n(ps.skipped)} not understood` : ''}.`),
      h('p', { class: 'muted' }, 'Samsung has no web service to read from, so your phone sends the data through Android’s Health Connect.'),
      h('ol', { class: 'how' }, h('li', {}, 'In Samsung Health, open Settings, then Health Connect, and allow all data.'),
        h('li', {}, 'Install the free, open-source app HC Webhook (Play Store or GitHub: mcnaveen/health-connect-webhook) and grant its permissions.'),
        h('li', {}, 'In its Webhooks screen, choose Scan QR code and scan this:')),
      h('img', { class: 'qr', src: `api/phone/qr.svg?${Date.now()}`, alt: 'QR code with the webhook address', width: 250, height: 250 }),
      h('div', { class: 'f' }, 'Or enter this address', h('code', {}, phone.url)),
      h('p', { class: 'muted small' }, 'Treat the code and the address like a password: whoever has them can add data to your profile.'),
      F.form({ parts: [{ key: 'lan_url', label: 'Address of Home Assistant as the phone sees it', value: phone.base }], button: 'Update address', save: put('Address updated. Scan the code again.'),
        extra: h('button', { class: 'btn', type: 'button', onclick: async () => { if (confirm('Create a new address? The phone stops syncing until you scan the new code.')) { await act('phone/token', 'POST'); } } }, 'New address') })));

  let hassCard = null;
  if (hass.available) {
    const box = h('div', {}, h('button', { class: 'btn', async onclick(e) {
      e.target.disabled = true;
      try {
        const { sensors } = await api('hass/sensors');
        const ids = new Set(sensors.map(q => q.id));
        const inputs = Object.entries(hass.metrics).map(([k, label]) => ({ key: k, label, list: 'sensors', value: hass.map[k] || '', placeholder: 'sensor.…' }));
        box.replaceChildren(h('datalist', { id: 'sensors' }, sensors.map(q => h('option', { value: q.id }, `${q.name}: ${q.state} ${q.unit}`))),
          F.form({ parts: [...inputs, { key: 'weight_tolerance', label: 'Ignore weights more than this many kg from my last one (0 = accept all)', type: 'number', step: 'any', value: hass.weight_tolerance }],
            save: v => { const { weight_tolerance, ...map } = v; for (const k in map) { map[k] = map[k].trim(); if (!map[k]) delete map[k]; else if (!ids.has(map[k])) throw new Error(`There is no sensor called ${map[k]}.`); }
              return put('Sensors saved')({ ha_map: map, weight_tolerance }); } }));
      } catch (x) { toast(x.message); e.target.disabled = false; }
    } }, Object.keys(hass.map).length ? 'Change sensors' : 'Choose sensors'));
    const rows = Object.entries(hass.map).map(([k, id]) => { const r = hass.status?.metrics[k]; return h('div', { class: 'item' }, h('div', { class: 'grow' }, h('div', { class: 'title' }, hass.metrics[k]), h('div', { class: 'muted small' }, id)), state(r === 'ok' ? true : null, r === 'ok' ? 'Working' : r || 'Waiting')); });
    hassCard = card('Home Assistant sensors', null, h('p', { class: 'muted' }, 'Use sensors you already have, such as watch steps or a smart scale. Read every 5 minutes. If the phone sends the same data, it is counted once.'), h('div', { class: 'pad' }, rows), h('div', { class: 'pad' }, box));
  }

  return [head('Settings', h('span', { class: 'muted small' }, `${ctx.name}, version ${ctx.version}`)),
    h('div', { class: 'cols' },
      h('div', { class: 'stack' }, phoneCard, hevyCard),
      h('div', { class: 'stack' },
        card('Daily goals', null, F.form({ button: 'Save goals', save: v => put('Goals saved')({ goals: v }), parts: [goal('steps', 'Steps'), goal('active_min', 'Workout minutes'), goal('sleep_h', 'Sleep (hours)'), goal('water_ml', 'Water (ml)'),
          goal('kcal', 'Calories eaten (kcal)'), goal('protein', 'Protein (g)'), goal('weight', 'Target weight (kg), optional')] })),
        card('What to track', null, h('p', { class: 'muted' }, 'Turned off parts are hidden. Their data is kept.'), Object.entries(names).map(([k, label]) => h('label', { class: 'switch' },
          h('input', { type: 'checkbox', checked: m[k], onchange: e => put('Saved')({ modules: { ...m, [k]: e.target.checked } }).catch(x => toast(x.message)) }), label))),
        hassCard))];
}

addEventListener('hashchange', () => { F.close(); render(); });
// Coming back to an open tab: show fresh data, unless something is being typed.
document.addEventListener('visibilitychange', () => { if (!document.hidden && route()[0] !== 'settings' && !$('dialog').open) render(); });
render();
