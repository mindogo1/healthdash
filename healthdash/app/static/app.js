import { h, s, $, api, platform, setPerson, toast, shift, toDate, dayName, clockTime, n, mins, hours, ago } from './dom.js';
import { olderData } from './samsung.js';
import { chart, byWeek, ring, heatmap, near, hideTip, spark } from './charts.js';
import * as F from './forms.js';
import { say } from './remind.js';
import { nutrition } from './nutrition.js';

const main = $('main');
let ctx, loads = 0;

const icon = d => s('svg', { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' }, s('path', { d }));
const tick = () => icon('M5 12.5l4.5 4.5L19 7.5');
const shield = () => icon('M12 3l7 3v5c0 4.6-3 8.3-7 10-4-1.7-7-5.4-7-10V6z');
const PAGES = {
  today: ['Today', 'M4 6h16v14H4zM4 10h16M8 3v4M16 3v4', today],
  habits: ['Habits', 'M4 6l2 2 3-3M4 13l2 2 3-3M4 20l2 2 3-3M13 6h7M13 13h7M13 20h7', habits],
  training: ['Training', 'M6.5 7v10M17.5 7v10M3 9.5v5M21 9.5v5M6.5 12h11', training],
  nutrition: ['Nutrition', 'M12 7c-2-2.5-7-2-7 4 0 5 3.5 9 5.5 9 .8 0 1-.5 1.5-.5s.7.5 1.5.5c2 0 5.5-4 5.5-9 0-6-5-6.5-7-4zM12 7c0-2 1-3.5 3-4', () => nutrition({ ctx, head, card, render, reload })],
  logs: ['Logs', 'M8 6h12M8 12h12M8 18h12M3.5 6h.01M3.5 12h.01M3.5 18h.01', logs],
  trends: ['Trends', 'M3 17l6-6 4 4 8-9M15 6h6v6', trends],
  settings: ['Settings', 'M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5', settings],
};

function route() {
  const [name, query] = location.hash.replace(/^#\/?/, '').split('?');
  return [PAGES[name] ? name : 'today', new URLSearchParams(query)];
}
const go = (page, params = {}) => { location.hash = `/${page}?${new URLSearchParams(params)}`; };

async function render() {
  Object.assign(platform, { render, reload });
  const [name, params] = route(), mine = ++loads;
  $('nav').replaceChildren(h('div', { class: 'brand' }, 'HealthDash'), ...Object.entries(PAGES).map(([k, p]) =>
    h('a', { href: `#/${k}`, 'aria-current': k === name && 'page' }, icon(p[1]), p[0])));
  hideTip();
  main.classList.add('busy');
  try {
    if (!ctx) { setPerson(null); ctx = await api('me'); setPerson(ctx.id); }
    document.body.classList.remove('out');
    const nodes = await PAGES[name][2](params);
    if (mine !== loads) return; // a newer page was opened meanwhile
    const same = main.dataset.page === name, y = scrollY;
    main.replaceChildren(...nodes.filter(Boolean));
    main.dataset.page = name;
    scrollTo(0, same ? y : 0);
  } catch (e) {
    if (mine !== loads) return;
    if (e.status === 401) return signIn(e.setup);
    if (e.status === 409) { toast(e.message); return reload(); }
    main.replaceChildren(h('div', { class: 'card stack' }, h('p', {}, e.message), h('div', {}, h('button', { class: 'btn', onclick: render }, 'Try again'))));
  } finally { if (mine === loads) main.classList.remove('busy'); }
}
const reload = () => { ctx = null; return render(); };

function signIn(setup) {
  ctx = null; F.close();
  document.body.classList.add('out');
  delete main.dataset.page;
  if (platform.pairing) return main.replaceChildren(platform.pairing(reload));
  main.replaceChildren(h('section', { class: 'card welcome' }, h('h1', {}, setup ? 'Welcome to HealthDash' : 'HealthDash'),
    h('p', { class: 'muted' }, setup ? 'Create your account. It is stored only here, and it can add accounts for other people.' : 'Sign in to see your data.'), F.signInForm(reload, setup)));
  main.querySelector('input').focus();
}

// Somebody else on the same screen: tablets in a kitchen, one computer for the family.
function personMenu() {
  const leave = async () => { try { await api('logout', 'POST'); } catch (e) { toast(e.message); } F.close(); $('toast').classList.remove('on'); reload(); };
  const other = () => F.open('Sign in as someone else', F.signInForm(async id => {
    $('toast').classList.remove('on'); location.hash = '/today'; await reload();
    if (ctx && ctx.id !== id) toast('This browser did not keep the sign-in. Allow cookies and try again.');
  }));
  F.open(ctx.name, h('div', {}, h('p', { class: 'muted' }, ctx.by_password ? 'Signed in with a password.' : 'Signed in through Home Assistant.'),
    h('div', { class: 'choices two' }, h('button', { onclick: other }, 'Switch person'), ctx.by_password ? h('button', { onclick: leave }, ctx.in_ha ? 'Back to my own account' : 'Sign out') : null,
      h('button', { onclick: () => { F.close(); go('settings'); } }, 'Settings'))));
}

async function act(path, method, data) { try { await api(path, method, data); } catch (e) { toast(e.message); } render(); }

const head = (title, ...right) => h('div', { class: 'head' }, h('h1', {}, title), right,
  h('button', { class: 'person', 'aria-label': `${ctx.name}: switch person or sign out`, title: ctx.name, onclick: () => platform.menu ? platform.menu(reload) : personMenu() }, [...ctx.name][0].toUpperCase()));
const card = (title, actions, ...body) => h('section', { class: 'card' }, h('header', {}, h('h2', {}, title), actions), body);
const segment = (label, options, value, pick) => h('div', { class: 'seg', role: 'group', 'aria-label': label }, options.map(([v, text]) =>
  h('button', { 'aria-pressed': String(v === value), onclick: () => pick(v) }, text)));

// ---- today ----

const nameOf = d => d.day === d.today ? 'Today' : d.day === shift(d.today, -1) ? 'Yesterday' : dayName(d.day, { weekday: 'long', day: 'numeric', month: 'long' });

/* The heading of a page about one day, with the days around it. */
function dayHead(page, d) {
  const { day } = d, to = v => go(page, v >= d.today ? {} : { d: v }), rings = page === 'today';
  return [head(page === 'logs' ? `Logs: ${nameOf(d)}` : nameOf(d),
    h('div', { class: 'row' },
      h('button', { class: 'btn icon', 'aria-label': 'Previous day', onclick: () => to(shift(day, -1)) }, '‹'),
      h('button', { class: 'btn icon', 'aria-label': 'Next day', disabled: day === d.today, onclick: () => to(shift(day, 1)) }, '›'),
      h('button', { class: 'btn primary', onclick: () => F.logMenu(ctx, day, render) }, 'Log'))),
  h('div', { class: 'strip' }, d.strip.map(q => h('button', { 'aria-current': q.day === day && 'date', onclick: () => to(q.day),
    'aria-label': dayName(q.day) + (rings ? `: ${q.done} of ${q.due} habits done` : '') },
    dayName(q.day, { weekday: 'short' }), rings ? ring(q.due ? q.done / q.due : 0, toDate(q.day).getDate()) : h('b', { class: 'date num' }, toDate(q.day).getDate()))))];
}

async function today(params) {
  const d = await api(`day?date=${params.get('d') || ''}`);
  const { summary: x, day } = d, { goals: g, modules: m } = ctx, isToday = day === d.today;
  // The whole tile opens the history; the buttons on it lie on top of that link.
  const tile = (key, label, value, unit, extra = {}) => h('div', { class: 'tile open', c: paint(key) },
    h('div', { class: 'label' }, h('span', { class: 'dot' }), h('a', { href: `#/trends?${new URLSearchParams({ m: key, from: day })}`, 'aria-label': `${label}: history` }, label),
      h('span', { class: 'more', 'aria-hidden': 'true' }, '›')),
    h('div', { class: 'value' }, value, unit && h('small', {}, ' ' + unit)), d.ratings?.[key] && h('div', {}, pill(d.ratings[key])),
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
  const done = due.filter(q => q.done).length, count = due.filter(q => q.done || !q.protected).length;
  return [
    ...dayHead('today', d),
    h('div', { class: 'cols today' },
      h('div', { class: 'stack' },
        card('Habits', count ? h('span', { class: 'muted' }, `${done} of ${count} done`) : null,
          due.map(q => habitRow(q, day)),
          !d.habits.length && h('div', { class: 'stack' }, h('p', { class: 'empty' }, 'No habits yet. Add one to tick off, count, or have filled in from your health data.'),
            h('div', {}, h('button', { class: 'btn', onclick: () => F.habitForm(ctx, render) }, 'Add a habit'))),
          rest.length > 0 && h('p', { class: 'muted small pad' }, `Not planned today: ${rest.map(q => q.name).join(', ')}`))),
      h('div', { class: 'stack' },
        h('div', { class: 'tiles' },
          tile('steps', 'Steps', n(x.steps), '', { goal: g.steps, now: x.steps, sub: [x.distance_km && `${n(x.distance_km, 1)} km`, x.floors && `${n(x.floors)} floors`].filter(Boolean).join(', ') || `Goal ${n(g.steps)}` }),
          tile('active_min', 'Workout time', mins(x.active_min), '', { goal: g.active_min, now: x.active_min, sub: x.active_kcal ? `${n(x.active_kcal)} kcal active` : `Goal ${g.active_min} min` }),
          m.water && tile('water_ml', 'Water', n(x.water_ml || 0), 'ml', { goal: g.water_ml, now: x.water_ml, acts: [drink(250), drink(500), h('button', { class: 'btn', onclick: () => F.waterForm(day, render) }, 'Other')] }),
          m.food && tile('kcal', 'Calories', n(x.kcal || 0), 'kcal', { goal: g.kcal, now: x.kcal,
            sub: x.kcal ? (x.kcal > g.kcal ? `${n(x.kcal - g.kcal)} over goal` : `${n(g.kcal - x.kcal)} left`) : `Goal ${n(g.kcal)}`, acts: [h('button', { class: 'btn', onclick: () => F.foodForm(ctx, day, render) }, 'Log food')] }),
          m.sleep && tile('sleep_h', 'Sleep', hours(x.sleep_h), '', { goal: g.sleep_h, now: x.sleep_h,
            sub: x.deep_h != null ? `Deep ${hours(x.deep_h)}, REM ${hours(x.rem_h)}` : d.sleep.length ? `${clockTime(d.sleep[0].start_ts)} to ${clockTime(d.sleep.at(-1).end_ts)}` : `Goal ${g.sleep_h} h` }),
          tile('resting_hr', 'Resting heart rate', x.resting_hr ? n(x.resting_hr) : '–', x.resting_hr ? 'bpm' : '', { sub: [x.resting_hr_estimated && 'Estimated from your sleep', x.hr_min && `Range ${n(x.hr_min)} to ${n(x.hr_max)}`, x.hrv && `HRV ${n(x.hrv)} ms`].filter(Boolean).join(', ') || 'No data' }),
          m.body && tile('weight', 'Weight', weight ? n(weight.value, 1) : '–', weight ? 'kg' : '', {
            sub: weight ? (weight.day === day ? 'Measured this day' : `Measured ${dayName(weight.day, { day: 'numeric', month: 'short' })}`) : 'No data', acts: [h('button', { class: 'btn', onclick: () => F.bodyForm(day, render) }, 'Log weight')] }),
          x.spo2 && tile('spo2', 'Blood oxygen', n(x.spo2, 1), '%', { sub: 'Average' }))))];
}

// ---- logs ----

/* Everything entered or brought in on one day, to look up, correct or delete. */
async function logs(params) {
  const d = await api(`day?date=${params.get('d') || ''}`), { day } = d, m = ctx.modules;
  const list = (title, rows, add, none) => card(title, h('button', { class: 'btn quiet', 'aria-label': `Add to ${title.toLowerCase()}`, onclick: add }, 'Add'), rows.length ? h('div', {}, rows) : h('p', { class: 'empty' }, none));
  return [...dayHead('logs', d), h('div', { class: 'cols' },
    list('Workouts', d.activities.map(activityRow), () => F.workoutForm(ctx, day, render), 'No workouts on this day.'),
    m.water && list('Water', d.water.map(w => entry(`${n(w.ml)} ml`, clockTime(w.ts), w, 'water', () => F.waterForm(day, render, w))), () => F.waterForm(day, render), 'No water on this day.'),
    m.food && (d.food.length ? foodCard(d.food, d.summary, day) : list('Food', [], () => F.foodForm(ctx, day, render), 'No food on this day.')),
    m.sleep && list('Sleep', d.sleep.map(q => entry(`${clockTime(q.start_ts)} to ${clockTime(q.end_ts)}`, mins((q.end_ts - q.start_ts) / 60), q, 'sleep')), () => F.sleepForm(day, render), 'No sleep on this day.'))];
}

const entry = (title, sub, row, table, edit) => h('div', { class: 'item' }, h('div', { class: 'grow' }, h('div', { class: 'title' }, title), h('div', { class: 'muted small' }, sub, row.source !== 'manual' && `, ${F.SOURCES[row.source]}`, row.waiting && ', waiting to sync')),
  edit && row.source === 'manual' && h('button', { class: 'btn quiet', 'aria-label': `Edit ${title}`, onclick: edit }, 'Edit'),
  h('button', { class: 'btn quiet danger', 'aria-label': `Delete ${title}`, onclick: () => act(`${table}/${row.id}`, 'DELETE') }, 'Delete'));

function foodCard(food, x, day) {
  const macros = [['Protein', x.protein, ctx.goals.protein], ['Carbs', x.carbs, ctx.goals.carbs], ['Fat', x.fat, ctx.goals.fat]].filter(q => q[1] != null);
  return card('Food', h('button', { class: 'btn quiet', 'aria-label': 'Add to food', onclick: () => F.foodForm(ctx, day, render) }, 'Add'),
    macros.length > 0 && h('p', { class: 'muted small' }, macros.map(q => `${q[0]} ${n(q[1])}${q[2] ? ` of ${n(q[2])}` : ''} g`).join(', ')),
    ctx.meals.filter(q => food.some(f => f.meal === q)).map(meal => h('div', {}, h('h3', { class: 'muted' }, meal[0].toUpperCase() + meal.slice(1)),
      food.filter(f => f.meal === meal).map(f => entry(f.name, `${n(f.kcal)} kcal`, f, 'food')))));
}

function habitRow(q, day) {
  const log = value => act(`habits/${q.id}/log`, 'POST', { date: day, value });
  const goal = `${q.at_most ? 'at most ' : ''}${n(q.target, 1)} ${q.unit}`;
  const streak = q.per_week ? `${q.week_done} of ${q.per_week} this week` : q.streak > 1 ? `${q.streak} day streak` : '';
  const part = near(q, q.value, q.done), mark = q.done ? ' on' : part == null ? '' : ' part', css = part == null ? {} : { '--part': part };
  let control;
  if (q.kind === 'check') control = h('button', { class: 'check', 'aria-pressed': String(q.done), 'aria-label': `${q.name} done`, onclick: () => log(q.done ? 0 : 1) }, tick());
  else if (q.kind === 'count') {
    const step = q.target >= 20 ? 5 : 1;
    control = h('div', { class: 'stepper' }, h('button', { 'aria-label': `Less ${q.name}`, onclick: () => log(Math.max(0, q.value - step)) }, '−'),
      h('button', { class: 'btn val quiet num' + mark, 'aria-label': `Set ${q.name}`, css: { ...css, width: 'auto', 'border-radius': '10px', 'font-size': '15px' }, onclick: () => F.open(q.name, F.form({
        parts: [{ key: 'value', label: `Value${q.unit ? ` (${q.unit})` : ''}`, type: 'number', step: 'any', value: q.value }], save: async v => { await api(`habits/${q.id}/log`, 'POST', { date: day, value: v.value || 0 }); F.close(); render(); } })) }, n(q.value, 1)),
      h('button', { 'aria-label': `More ${q.name}`, onclick: () => log(q.value + step) }, '+'));
  } else if (!q.at_most && (!q.done || q.marked)) { // the watch missed it: one may say so oneself
    control = h('button', { class: 'check' + mark, css, 'aria-pressed': String(q.done), 'aria-label': `${q.name} done`, onclick: () => log(q.done ? 0 : 1) }, tick());
  } else control = h('span', { class: 'check' + mark, css, role: 'img', 'aria-label': q.done ? 'Done' : part == null ? 'Not done yet' : q.at_most ? 'Over the limit' : `${Math.floor(part * 100)}% of the goal` }, tick());
  const session = q.unit === 'sessions' && q.target === 1;
  const detail = [session ? '' : q.kind === 'auto' ? `${n(q.value, 1)} of ${goal}` : q.kind === 'count' ? `Goal ${goal}` : '', q.marked && 'marked by hand', streak].filter(Boolean).join(', ').replace(/^m/, 'M');
  return h('div', { class: 'habit' }, h('span', { class: 'emoji', 'aria-hidden': 'true' }, q.icon || '•'),
    h('div', { class: 'grow' }, h('div', { class: 'name' }, q.name), detail && h('div', { class: 'muted small' }, detail),
      !q.done && (q.protected || q.can_protect) && h('button', { class: 'protect', 'aria-pressed': String(q.protected), onclick: () => act(`habits/${q.id}/protect`, 'POST', { date: day, on: !q.protected }) },
        shield(), q.protected ? 'Streak protected' : `Protect my streak (${q.passes_left} left)`)), control);
}

function activityRow(a) {
  const facts = [mins(a.duration_s / 60), F.distance(a), F.pace(a), a.volume_kg && `${n(a.volume_kg)} kg lifted`, a.avg_hr && `${n(a.avg_hr)} bpm`, a.waiting && 'waiting to sync'].filter(Boolean).join(', ');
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
  const auto = q => /^(did|min):/.test(q.metric) && ctx.auto[q.metric] ? ` (automatic, from ${ctx.auto[q.metric.replace('min:', 'did:')][0]})` : ' (automatic)';
  const what = q => q.kind === 'check' ? '' : q.unit === 'sessions' && q.target === 1 ? auto(q) : `, ${q.at_most ? 'at most' : 'at least'} ${n(q.target, 1)} ${q.unit}${q.kind === 'auto' ? auto(q) : ''}`;
  const units = (v, u) => `${v} ${u}${v === 1 ? '' : 's'}`;
  return [head('Habits', h('button', { class: 'btn primary', onclick: () => F.habitForm(ctx, render) }, 'New habit')),
    !live.length && h('section', { class: 'card' }, h('p', { class: 'empty' }, 'No habits yet. Automatic habits, such as 8,000 steps or 3 workouts a week, fill themselves in from your data.')),
    h('div', { class: 'cols' }, live.map((q, i) => h('section', { class: 'card' },
      h('div', { class: 'row' }, h('span', { css: { 'font-size': '22px' }, 'aria-hidden': 'true' }, q.icon || '•'),
        h('div', { class: 'grow' }, h('h2', {}, q.name), h('p', { class: 'muted small' }, when(q) + what(q)), q.remind && h('p', { class: 'muted small' }, `Reminder: ${say(q.remind)}`))),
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

// How a value compares with published ranges, see ratings.py. The word is always there: colour alone says nothing to some.
const LEVELS = { excellent: 'Excellent', good: 'Good', fair: 'Fair', poor: 'Poor' };
const pill = level => LEVELS[level] && h('span', { class: `rate ${level}` }, LEVELS[level]);

function ratingCard(r, value) {
  if (!r) return null;
  if (r.missing) return h('section', { class: 'card' }, h('h2', {}, 'Is that good?'),
    h('p', { class: 'muted' }, 'That depends on your age, sex and height. ', h('a', { href: '#/nutrition' }, 'Fill them in under Nutrition'), ' to see it here.'));
  return h('section', { class: 'card stack' }, h('div', { class: 'row' }, h('h2', { class: 'grow' }, 'Is that good?'), pill(r.level)),
    r.ranges.length > 0 && h('ul', { class: 'ranges' }, r.ranges.map((q, i) => h('li', { class: i === r.here ? 'here' : '', 'aria-current': i === r.here && 'true' },
      h('span', { class: `dot ${q.level}` }), h('span', { class: 'grow' }, q.label), i === r.here && h('b', { class: 'num' }, r.bmi ? `Your BMI: ${n(r.bmi, 1)}` : `You: ${value}`), h('span', { class: 'muted word' }, LEVELS[q.level])))),
    r.notes.map(t => h('p', { class: 'small' }, t)),
    h('p', { class: 'muted small' }, 'For healthy adults who are not pregnant. A guide, not a diagnosis. Sources: ', r.sources.map((q, i) => [i > 0 && '; ', h('a', { href: q.url, target: '_blank', rel: 'noopener noreferrer' }, q.name)]), '.'));
}

// ---- trends ----

const mmss = m => { const t = Math.round(m * 60); return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`; };
const oclock = v => { const m = Math.round((((v % 24) + 24) % 24) * 60) % 1440; return new Date(2000, 0, 1, 0, m).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }); };
// How each metric looks. diff: a change reads better in its own unit than in percent.
const unit = (u, digits = 0) => v => `${n(v, digits)}${u}`;
const LOOK = {
  sleep_h: { color: 'steps', fmt: hours, axis: unit('h', 1), diff: true },
  resting_hr: { color: 'heart', fmt: unit(' bpm', 1), axis: unit('', 1), line: true, diff: true },
  hrv: { color: 'heart', fmt: unit(' ms'), axis: unit('', 1), line: true, diff: true },
  spo2: { color: 'heart', fmt: unit('%', 1), axis: unit('', 1), line: true, diff: true },
  respiratory_rate: { color: 'heart', fmt: unit(' a min', 1), axis: unit('', 1), line: true, diff: true },
  weight: { color: 'body', fmt: unit(' kg', 1), axis: unit('', 1), line: true, diff: true },
  body_fat: { color: 'body', fmt: unit('%', 1), axis: unit('', 1), line: true, diff: true },
  water_ml: { color: 'water', fmt: unit(' ml'), axis: unit('') },
  kcal: { color: 'food', fmt: unit(' kcal'), axis: unit('') },
  protein: { color: 'food', fmt: unit(' g'), axis: unit('') },
  steps: { color: 'steps', fmt: unit(''), axis: unit('') },
  distance_km: { color: 'steps', fmt: unit(' km', 1), axis: unit('', 1) },
  active_kcal: { color: 'move', fmt: unit(' kcal'), axis: unit('') },
  active_min: { color: 'move', fmt: mins, axis: unit(' min') },
  workouts: { color: 'move', fmt: unit('', 1), axis: unit('', 1), diff: true },
  run_km: { color: 'steps', fmt: unit(' km', 1), axis: unit('', 1) },
  run_pace: { color: 'steps', fmt: v => `${mmss(v)} /km`, axis: mmss, line: true, diff: true },
  swim_m: { color: 'water', fmt: unit(' m'), axis: unit('') },
  swim_pace: { color: 'water', fmt: v => `${mmss(v)} /100 m`, axis: mmss, line: true, diff: true },
  ride_km: { color: 'steps', fmt: unit(' km', 1), axis: unit('', 1) },
  volume_kg: { color: 'move', fmt: unit(' kg'), axis: unit('') },
  vo2_max: { color: 'heart', fmt: unit('', 1), axis: unit('', 1), line: true, diff: true },
};
const PERIODS = [['7', '7 days'], ['30', '30 days'], ['90', '90 days'], ['365', 'Year'], ['all', 'All']];
const paint = key => `var(--${LOOK[key].color})`;

function change(c) {
  if (c.change == null) return h('span', { class: 'muted small' }, 'Nothing to compare with yet');
  const look = LOOK[c.key], size = Math.abs(c.change), before = look.fmt(c.previous);
  if (look.fmt(c.average) === before || (c.percent != null && Math.abs(c.percent) < (look.diff ? .01 : .02))) return h('span', { class: 'muted small' }, 'About the same as before');
  const text = look.diff || c.percent == null || Math.abs(c.percent) > 5 ? look.fmt(size) : `${n(100 * Math.abs(c.percent))}%`;
  return h('span', { class: 'small' }, h('b', { class: c.good == null ? '' : c.good ? 'up' : 'down' }, `${c.change > 0 ? '▲' : '▼'} ${text}`), h('span', { class: 'muted' }, ` from ${before}`));
}

const PATTERNS = {
  workout_sleep: p => ['Sleep after a workout day', 'After a workout', 'After a rest day'],
  workout_resting_hr: p => ['Resting heart rate after a workout day', 'After a workout', 'After a rest day'],
  workout_hrv: p => ['Heart rate variability after a workout day', 'After a workout', 'After a rest day'],
  sleep_steps: p => ['Steps after a longer night', `Over ${hours(p.limit)} of sleep`, 'Shorter nights'],
  sleep_kcal: p => ['Calories eaten after a longer night', `Over ${hours(p.limit)} of sleep`, 'Shorter nights'],
  sleep_hrv: p => ['Heart rate variability after a longer night', `Over ${hours(p.limit)} of sleep`, 'Shorter nights'],
  sleep_resting_hr: p => ['Resting heart rate after a longer night', `Over ${hours(p.limit)} of sleep`, 'Shorter nights'],
  steps_sleep: p => ['Sleep after an active day', `Over ${n(p.limit)} steps`, 'Fewer steps'],
};

async function trends(params) {
  const days = params.get('days') || '30', metric = params.get('m'), from = params.get('from');
  const periods = segment('Period', PERIODS, days, v => go('trends', metric ? { m: metric, days: v, ...(from ? { from } : {}) } : { days: v }));
  if (LOOK[metric]) return trendDetail(metric, days, periods, from);
  const t = await api(`trends?days=${days}`);
  const tile = c => h('a', { class: 'tile trend', href: `#/trends?m=${c.key}&days=${days}`, c: paint(c.key) },
    h('div', { class: 'grow' }, h('div', { class: 'label' }, h('span', { class: 'dot' }), c.name, pill(c.level)),
      h('div', { class: 'value' }, LOOK[c.key].fmt(c.average), c.weekly && h('small', {}, ' a week')), days !== 'all' && change(c),
      c.missing && h('div', { class: 'muted small' }, 'Fill in your age, sex and height under Nutrition to rate this'),
      c.goal_days != null && h('div', { class: 'muted small' }, `Goal met on ${c.goal_days} of ${c.count} days`)),
    spark(c.spark, paint(c.key)));
  const wall = (section, title, hint) => {
    const cards = t.cards.filter(c => c.section === section);
    return h('section', { class: 'wall' }, h('h2', {}, title), cards.length ? h('div', { class: 'trends' }, cards.map(tile)) : h('div', { class: 'card muted' }, hint));
  };
  const span = `${dayName(t.start, { day: 'numeric', month: 'short', year: 'numeric' })} to today`;
  return [head('Trends', periods),
    h('p', { class: 'muted lead' }, days === 'all' ? `Averages from ${span}.` : t.compared ? `Averages from ${span}, compared with the ${t.days} days before.` : `Averages from ${span}. Comparisons appear once there are two full periods of data.`),
    wall('health', 'Health', 'Sleep, heart rate, weight, water and food show up here once there is data.'),
    wall('exercise', 'Exercise', 'Steps, workouts, runs and swims show up here once there is data.'),
    patternCard(t.patterns)];
}

function patternCard({ tested, found }) {
  const row = p => {
    const [title, a, b] = PATTERNS[p.key](p), f = LOOK[p.metric].fmt, top = Math.max(p.with, p.without);
    const bar = (label, v, count) => h('div', { class: 'pair' }, h('span', { class: 'muted small' }, `${label} (${count} days)`),
      h('div', { class: 'row' }, h('div', { class: 'track' }, h('i', { css: { width: 100 * v / top + '%', background: paint(p.metric) } })), h('b', { class: 'num' }, f(v))));
    return h('div', {}, h('h3', {}, title), bar(a, p.with, p.n_with), bar(b, p.without, p.n_without));
  };
  return h('section', { class: 'wall' }, h('h2', {}, 'What goes together'), h('div', { class: 'card stack' },
    found.length ? h('div', { class: 'cols' }, found.map(row)) : h('p', { class: 'muted' }, tested ? `Compared ${tested} pairs, such as sleep after workout days. None differ clearly in this period.` : 'Needs a few weeks of sleep, steps or workouts in the chosen period. Try a longer one.'),
    found.length > 0 && h('p', { class: 'muted small' }, `Clear differences among ${tested} comparisons. They show what happens together, not what causes what.`)));
}

async function trendDetail(key, days, periods, from) {
  const t = await api(`trends/${key}?days=${days}`), look = LOOK[key], color = paint(key), c = t.summary, f = look.fmt;
  const now = new Date(), today = !from || toDate(from).toDateString() === now.toDateString();
  const top = [from ? h('a', { class: 'back', href: today ? '#/today' : `#/today?d=${encodeURIComponent(from)}` }, today ? '‹ Today' : `‹ ${dayName(from)}`) : h('a', { class: 'back', href: `#/trends?days=${days}` }, '‹ All trends'), head(t.name, periods)];
  if (!c) return [...top, h('div', { class: 'card muted' }, 'No data in this period. Try a longer one.')];
  const on = day => dayName(day, { weekday: 'short', day: 'numeric', month: 'short', year: day.slice(0, 4) === t.end.slice(0, 4) ? undefined : 'numeric' });
  const stat = (label, value, sub) => h('div', { class: 'tile' }, h('div', { class: 'label' }, label), h('div', { class: 'value' }, value), sub instanceof Node ? sub : h('div', { class: 'muted small' }, sub));
  const best = t.better === 'down' ? ['lowest', 'highest'] : ['highest', 'lowest'];
  const names = t.better ? ['Best', t.weekly ? 'Smallest' : 'Weakest'] : ['Highest', 'Lowest'];
  const fourth = c.goal_days != null ? stat('Goal met', `${Math.round(100 * c.goal_days / c.count)}%`, `${c.goal_days} of ${c.count} days, ${c.at_most ? 'at most' : 'at least'} ${f(c.goal)}`)
    : t.pace != null ? stat('Pace', `${t.pace > 0 ? '+' : t.pace < 0 ? '−' : ''}${n(Math.abs(t.pace), 2)} ${key === 'weight' ? 'kg' : '%'}`, c.goal ? `a week, target ${f(c.goal)}` : 'a week, straight line through all values')
      : stat('Latest', f(c.latest), on(c.latest_day));

  const weekly = t.weekly ? t.points.length > 7 : t.points.length > 92, stages = key === 'sleep_h' && t.points.some(p => p.deep_h != null);
  const main = stages ? [{ key: 'deep_h', name: 'Deep', color: 'var(--sleep-deep)' }, { key: 'rem_h', name: 'REM', color: 'var(--sleep-rem)' }, { key: 'light_h', name: 'Light', color: 'var(--sleep-light)' }]
    : [{ key: 'value', name: t.name, color, as: look.line && !weekly ? 'dot' : undefined }];
  const series = weekly || t.weekly ? main : [...main, { key: 'average', name: '7-day average', color: look.line ? color : 'var(--ink)', as: 'line' }];
  // A week cut off by the start of the period would look like a weak one.
  const monday = t.points.findIndex(p => new Date(`${p.day}T12:00`).getDay() === 1), whole = weekly && t.weekly && t.points.length > 21;
  const rows = weekly ? byWeek(whole ? t.points.slice(monday) : t.points, ['value', 'deep_h', 'rem_h', 'light_h'], t.weekly) : t.points;
  const goal = t.weekly ? undefined : c.goal;
  const charts = [h('div', { class: 'span' }, chart({ title: !weekly ? 'Day by day' : t.weekly ? 'Week by week' : 'Weekly averages', note: weekly && t.weekly ? 'The last bar is this week so far' : t.estimated ? `${t.estimated === c.count ? 'Estimated' : `${n(t.estimated)} of ${n(c.count)} days estimated`}: the lowest steady half hour of heart rate while you slept` : '', rows, series, kind: look.line ? 'line' : 'bar', fmt: f, axis: look.axis,
    goal, goalName: key === 'weight' ? 'Target' : 'Goal' }))];

  if (t.bed) charts.push(chart({ title: 'Bedtime and waking up', rows: t.points, kind: 'range', step: 2, fmt: oclock, axis: oclock,
    note: `Usually ${oclock(t.bed.median)} to ${oclock(t.wake.median)}. Bedtime varies by ${mins(t.bed.varies * 60)}, waking up by ${mins(t.wake.varies * 60)}.`,
    series: [{ key: 'bed', name: 'asleep', color }, { key: 'wake', name: 'awake', color }] }));
  if (t.weekdays && !look.line) {
    const week = t.weekdays.map((value, i) => ({ day: shift('2024-01-01', i), value })), known = week.filter(q => q.value != null);
    const hi = known.reduce((a, b) => b.value > a.value ? b : a), lo = known.reduce((a, b) => b.value < a.value ? b : a), long = q => dayName(q.day, { weekday: 'long' });
    charts.push(chart({ title: 'By day of the week', rows: week, series: [{ key: 'value', name: 'Average', color }], fmt: f, axis: look.axis, label: long, tick: q => dayName(q.day, { weekday: 'short' }),
      note: hi.value === lo.value ? '' : known.filter(q => q.value === lo.value).length > 1 ? `Most on ${long(hi)}` : `Most on ${long(hi)}, least on ${long(lo)}`, goal }));
  }
  if (t.months.filter(q => q.count).length > 1) charts.push(chart({ title: 'Month by month', note: t.weekly ? 'Average per week, last 12 months' : 'Monthly average, last 12 months', rows: t.months, kind: look.line ? 'line' : 'bar',
    series: [{ key: 'value', name: 'Average', color }], fmt: f, axis: look.axis, label: q => dayName(q.day, { month: 'long', year: 'numeric' }), tick: q => dayName(q.day, { month: 'short' }), goal, goalName: key === 'weight' ? 'Target' : 'Goal' }));
  if (charts.length % 2 === 0) charts.at(-1).classList.add('span');
  return [...top, h('div', { class: 'tiles four' }, stat(t.weekly ? 'Average a week' : 'Average', f(c.average), days === 'all' ? `Since ${on(t.start)}` : change(c)),
    stat(`${names[0]} day`, f(t[best[0]].value), on(t[best[0]].day)), stat(`${names[1]} day`, f(t[best[1]].value), on(t[best[1]].day)), fourth), h('div', { class: 'judged' }, ratingCard(t.rating, f(c.average))), h('div', { class: 'cols' }, charts)];
}

// ---- settings ----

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
  const phoneCard = card('Samsung Health', state(ps ? Date.now() / 1000 - ps.at < 2 * 86400 : null, ps ? `Received ${ago(ps.at)}` : 'No data yet'),
    h('div', { class: 'stack' }, ps && h('p', { class: 'muted small' }, `Last delivery: ${n(total)} ${total === 1 ? 'record' : 'records'}${ps.skipped ? `, ${n(ps.skipped)} not understood` : ''}.`),
    h('p', { class: 'muted' }, 'The HealthDash app reads your steps, sleep, heart rate and workouts from Health Connect, a part of Android that Samsung Health shares its data with.'),
    h('ol', { class: 'how' }, h('li', {}, 'Connect your Android phone under Phone app.'),
      h('li', {}, 'On the phone, open Samsung Health, then Settings, Health Connect, and allow all data.'),
      h('li', {}, 'In the HealthDash app, open Settings and turn on Health Connect.')),
    olderData(ctx.samsung, reload)));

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
    hassCard = card('Home Assistant sensors', null, h('p', { class: 'muted' }, 'Use sensors you already have, such as watch steps or a smart scale. They are read every 5 minutes. If the phone sends the same data, it is counted once.'), h('div', { class: 'pad' }, rows), h('div', { class: 'pad' }, box));
  }

  const account = card('Your account', null, h('p', { class: 'muted' }, ctx.login ? `You sign in as ${ctx.login}.` : 'Home Assistant signs you in. Set a password to also sign in without it, or on a screen where someone else is signed in.'),
    F.form({ button: ctx.login ? 'Change' : 'Set password', parts: [{ key: 'name', label: 'Name to sign in with', value: ctx.login || ctx.name, autocomplete: 'username' },
      ctx.by_password && { key: 'old', label: 'Current password', type: 'password', autocomplete: 'current-password' },
      { key: 'password', label: 'New password, at least 8 characters', type: 'password', autocomplete: 'new-password' }],
    save: async v => { await api('password', 'PUT', v); toast('Saved. Other devices are signed out.'); reload(); } }));
  const people = ctx.people && card('People', h('button', { class: 'btn quiet', onclick: () => F.personForm(reload) }, 'Add person'),
    h('p', { class: 'muted' }, `Everyone has their own data, goals and connections, and sees only their own.${ctx.in_ha ? ' Home Assistant users get an account when they first open HealthDash.' : ''}`),
    h('div', { class: 'pad' }, ctx.people.map(p => h('div', { class: 'item' }, h('div', { class: 'grow' }, h('div', { class: 'title' }, p.name), h('div', { class: 'muted small' }, `Signs in with ${[p.ha && 'Home Assistant', p.login && 'a password'].filter(Boolean).join(' or ')}`)),
      h('button', { class: 'btn quiet', 'aria-label': `Set password for ${p.name}`, onclick: () => F.personForm(reload, p) }, 'Set password'),
      h('button', { class: 'btn quiet danger', 'aria-label': `Remove ${p.name}`, onclick: () => confirm(`Remove ${p.name} and delete all of their health data? This cannot be undone.`) && act(`people/${p.id}`, 'DELETE') }, 'Remove')))));

  const goalCard = card('Daily goals', null, F.form({ button: 'Save goals', save: v => put('Goals saved')({ goals: v }), parts: [goal('steps', 'Steps'), goal('active_min', 'Workout minutes'), goal('sleep_h', 'Sleep (hours)'), goal('water_ml', 'Water (ml)'),
          goal('kcal', 'Calories eaten (kcal)'), goal('protein', 'Protein (g)'), goal('carbs', 'Carbs (g), optional'), goal('fat', 'Fat (g), optional'), goal('weight', 'Target weight (kg), optional')] }));
  const trackCard = card('What to track', null, h('p', { class: 'muted' }, 'Turned off parts are hidden. Their data is kept.'), Object.entries(names).map(([k, label]) => h('label', { class: 'switch' },
          h('input', { type: 'checkbox', checked: m[k], onchange: e => put('Saved')({ modules: { ...m, [k]: e.target.checked } }).catch(x => toast(x.message)) }), label)));
  const phones = card('Phone app', h('button', { class: 'btn quiet', onclick: () => connectPhone().catch(e => toast(e.message)) }, 'Connect a phone'),
    h('p', { class: 'muted' }, 'The HealthDash app for Android and iPhone works without a connection and syncs when it can reach this server.'),
    h('div', { class: 'pad' }, ctx.phones.map(p => h('div', { class: 'item' }, h('div', { class: 'grow' }, h('div', { class: 'title' }, p.device), h('div', { class: 'muted small' }, `Last synced ${ago(p.seen)}`)),
      h('button', { class: 'btn quiet danger', 'aria-label': `Disconnect ${p.device}`, onclick: () => confirm(`Disconnect ${p.device}? Entries it has not sent yet stay on that phone.`) && act(`phones/${p.id}`, 'DELETE') }, 'Disconnect')))),
    F.form({ parts: [{ key: 'lan_url', label: 'Address of this server as the phone sees it', value: phone.base }], button: 'Update address', save: put('Address updated') }));
  if (platform.api) return [head('Settings'), h('div', { class: 'cols' }, h('div', { class: 'stack' }, platform.health(), goalCard, trackCard), h('div', { class: 'stack' }, hevyCard,
    h('p', { class: 'muted small' }, 'Changing settings needs a connection. People, passwords and connections are managed in HealthDash in a browser.')))];

  return [head('Settings', h('span', { class: 'muted small' }, `${ctx.name}, version ${ctx.version}`)),
    h('div', { class: 'cols' },
      h('div', { class: 'stack' }, phones, phoneCard, hevyCard),
      h('div', { class: 'stack' },
        goalCard, trackCard, account, people, hassCard))];
}

async function connectPhone() {
  const p = await api('phones', 'POST');
  F.open('Connect a phone', h('div', { class: 'stack pad' },
    h('ol', { class: 'how' }, h('li', {}, 'Install the HealthDash app on the phone.'), h('li', {}, 'Scan this with the phone’s camera and tap Open in the app. Or open the app yourself and enter the address and code.')),
    local(p.base) && h('p', { class: 'err' }, 'The phone cannot reach “localhost”. Close this and first correct the address in the Phone app card.'),
    h('img', { class: 'qr', src: `api/phones/qr.svg?code=${p.code}`, alt: 'QR code that connects the app', width: 250, height: 250 }),
    h('div', { class: 'f' }, 'Address', h('code', {}, p.base)), h('div', { class: 'f' }, 'Code', h('code', { class: 'big' }, p.code)),
    h('p', { class: 'muted small' }, `The code works once, for ${p.minutes} minutes.`),
    h('div', {}, h('a', { class: 'btn', href: p.link }, 'Open in the app on this device'))));
}
const local = url => /\/\/(localhost|127\.|\[::1)/.test(url);

addEventListener('hashchange', () => { F.close(); render(); });
// Coming back to an open tab: show fresh data, unless something is being typed.
document.addEventListener('visibilitychange', () => { if (!document.hidden && route()[0] !== 'settings' && !$('dialog').open) render(); });
render();
