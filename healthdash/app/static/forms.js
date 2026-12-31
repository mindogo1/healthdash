import { h, $, api, toast, toDay, n, dayName, clockTime, mins } from './dom.js';
import { EVERY, list as reminderTimes } from './remind.js';

const dialog = $('dialog');
dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });

export function open(title, content, wide) {
  dialog.className = wide ? 'wide' : '';
  dialog.replaceChildren(h('div', { class: 'row' }, h('h2', { id: 'dialog-title', class: 'grow' }, title),
    h('button', { class: 'btn icon quiet', 'aria-label': 'Close', onclick: () => dialog.close() }, '✕')), content);
  if (!dialog.open) dialog.showModal();
}
export const close = () => dialog.close();

export function field(f) {
  const props = { name: f.key, required: f.required, placeholder: f.placeholder, step: f.step, min: f.min, max: f.max, list: f.list, autocomplete: f.autocomplete || 'off',
    inputmode: f.type === 'number' ? 'decimal' : undefined, onchange: f.onchange, oninput: f.oninput };
  let input;
  if (f.type === 'select') {
    input = h('select', props, Object.entries(f.options).map(([v, label]) => typeof label === 'object' // a group
      ? h('optgroup', { label: v }, Object.entries(label).map(([w, text]) => h('option', { value: w }, text))) : h('option', { value: v }, label)));
    if (f.value != null) input.value = f.value;
  } else if (f.type === 'textarea') input = h('textarea', { ...props, value: f.value });
  else input = h('input', { ...props, type: f.type || 'text', value: f.value });
  return h('label', { class: 'f' + (f.half ? ' half' : '') }, f.label, input);
}

/* parts: field descriptions or ready nodes; save(values) may throw to show an error */
export function form({ parts, save, button = 'Save', extra }) {
  const err = h('p', { class: 'err', role: 'alert', hidden: true });
  const ok = h('button', { class: 'btn primary', type: 'submit' }, button);
  return h('form', { class: 'form', novalidate: true, async onsubmit(e) {
    e.preventDefault();
    ok.disabled = true; err.hidden = true;
    try { await save(Object.fromEntries(new FormData(e.target))); }
    catch (x) { err.textContent = x.message; err.hidden = false; }
    finally { ok.disabled = false; }
  } }, parts.map(p => p instanceof Node ? p : p && field(p)), err, h('div', { class: 'actions' }, extra, ok));
}

const now = day => { const d = new Date(); return `${day || toDay(d)}T${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
const local = ts => { const d = new Date(ts * 1000); return `${toDay(d)}T${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
// The browser knows its own offset; send it, so the server never has to guess.
const iso = value => value ? new Date(value).toISOString() : undefined;

async function send(path, method, data, message, done) {
  await api(path, method, data);
  close(); toast(message); done();
}

export function workoutForm(ctx, day, done, preset = 'strength', edit) {
  const a = edit || {};
  open(edit ? 'Edit workout' : 'Log a workout', form({
    parts: [
      { key: 'type', label: 'Type', type: 'select', options: ctx.types, value: a.type || preset },
      { key: 'at', label: 'Started', type: 'datetime-local', value: edit ? local(a.start_ts) : now(day), half: true },
      { key: 'minutes', label: 'Duration (min)', type: 'number', min: 1, step: 'any', value: edit ? +(a.duration_s / 60).toFixed(1) : '', half: true },
      { key: 'distance_km', label: 'Distance (km), optional', type: 'number', step: 'any', value: a.distance_m ? a.distance_m / 1000 : '', half: true },
      { key: 'calories', label: 'Calories, optional', type: 'number', value: a.calories, half: true },
      { key: 'avg_hr', label: 'Average heart rate, optional', type: 'number', value: a.avg_hr && Math.round(a.avg_hr), half: true },
      { key: 'title', label: 'Name, optional', value: a.title, half: true },
      { key: 'notes', label: 'Notes', type: 'textarea', value: a.notes },
    ],
    save: v => send(edit ? `activities/${a.id}` : 'activities', edit ? 'PUT' : 'POST', { ...v, at: iso(v.at) }, 'Workout saved', done),
  }));
}

export function waterForm(day, done, edit) {
  open(edit ? 'Edit water' : 'Add water', form({
    parts: [{ key: 'ml', label: 'Amount (ml)', type: 'number', value: edit ? edit.ml : 250, half: true }, { key: 'at', label: 'When', type: 'datetime-local', value: edit ? local(edit.ts) : now(day), half: true }],
    save: v => send(edit ? `water/${edit.id}` : 'water', edit ? 'PUT' : 'POST', { ...v, at: iso(v.at) }, edit ? 'Water updated' : 'Water added', done),
  }));
}

export async function foodForm(ctx, day, done) {
  const hour = new Date().getHours();
  const meal = hour < 11 ? 'breakfast' : hour < 16 ? 'lunch' : hour < 22 ? 'dinner' : 'snack';
  const node = form({
    parts: [
      { key: 'name', label: 'What did you eat?', list: 'foods', placeholder: 'Type, or pick something you logged before', oninput: e => fill(e.target.value) },
      h('datalist', { id: 'foods' }),
      { key: 'meal', label: 'Meal', type: 'select', options: Object.fromEntries(ctx.meals.map(m => [m, m[0].toUpperCase() + m.slice(1)])), value: meal, half: true },
      { key: 'kcal', label: 'Calories (kcal)', type: 'number', placeholder: 'From macros if empty', half: true },
      { key: 'protein', label: 'Protein (g)', type: 'number', step: 'any', half: true },
      { key: 'carbs', label: 'Carbs (g)', type: 'number', step: 'any', half: true },
      { key: 'fat', label: 'Fat (g)', type: 'number', step: 'any', half: true },
      { key: 'at', label: 'When', type: 'datetime-local', value: now(day), half: true },
    ],
    save: v => send('food', 'POST', { ...v, at: iso(v.at) }, 'Food logged', done),
  });
  let known = [];
  function fill(name) {
    const f = known.find(x => x.name.toLowerCase() === name.trim().toLowerCase());
    if (f) for (const k of ['kcal', 'protein', 'carbs', 'fat']) node.elements[k].value = f[k] == null ? '' : +f[k].toFixed(1);
  }
  open('Log food', node);
  known = (await api('food/recent').catch(() => ({ foods: [] }))).foods;
  node.querySelector('datalist').append(...known.map(f => h('option', { value: f.name }, `${n(f.kcal)} kcal`)));
}

export function bodyForm(day, done) {
  open('Log body measurements', form({
    parts: [
      { key: 'weight', label: 'Weight (kg)', type: 'number', step: 'any', half: true },
      { key: 'body_fat', label: 'Body fat (%)', type: 'number', step: 'any', half: true },
      { key: 'resting_hr', label: 'Resting heart rate (bpm)', type: 'number', half: true },
      { key: 'at', label: 'When', type: 'datetime-local', value: now(day), half: true },
    ],
    save: v => send('body', 'POST', { ...v, at: iso(v.at) }, 'Measurement saved', done),
  }));
}

export function sleepForm(day, done) {
  const d = new Date(`${day}T12:00`); d.setDate(d.getDate() - 1);
  open('Log sleep', form({
    parts: [
      { key: 'start', label: 'Fell asleep', type: 'datetime-local', value: `${toDay(d)}T23:00`, half: true },
      { key: 'end', label: 'Woke up', type: 'datetime-local', value: `${day}T07:00`, half: true },
    ],
    save: v => send('sleep', 'POST', { start: iso(v.start), end: iso(v.end) }, 'Sleep saved', done),
  }));
}

export function signInForm(done, setup) {
  return form({
    button: setup ? 'Create account' : 'Sign in',
    parts: [{ key: 'name', label: 'Name', autocomplete: 'username' },
      { key: 'password', label: setup ? 'Password, at least 8 characters' : 'Password', type: 'password', autocomplete: setup ? 'new-password' : 'current-password' }],
    save: async v => { const { id } = await api(setup ? 'setup' : 'login', 'POST', v); close(); await done(id); },
  });
}

export function personForm(done, who) {
  open(who ? `New password for ${who.name}` : 'Add a person', form({
    parts: [{ key: 'name', label: 'Name to sign in with', value: who ? who.login || who.name : '' },
      { key: 'password', label: 'Password, at least 8 characters', type: 'password', autocomplete: 'new-password' }],
    save: v => send(who ? `people/${who.id}` : 'people', who ? 'PUT' : 'POST', v, who ? 'Password set' : `${v.name} can sign in now`, done),
  }));
}

export function logMenu(ctx, day, done) {
  const pick = (label, fn) => h('button', { onclick: fn }, label);
  open('What do you want to log?', h('div', { class: 'choices' },
    pick('Workout', () => workoutForm(ctx, day, done)), pick('Run', () => workoutForm(ctx, day, done, 'run')),
    pick('Swim', () => workoutForm(ctx, day, done, 'swim')),
    ctx.modules.water && pick('Water', () => waterForm(day, done)), ctx.modules.food && pick('Food', () => foodForm(ctx, day, done)),
    ctx.modules.body && pick('Weight', () => bodyForm(day, done)), ctx.modules.sleep && pick('Sleep', () => sleepForm(day, done))));
}

export function habitForm(ctx, done, habit) {
  const x = habit || { kind: 'check', weekdays: 127, target: 1, metric: 'steps' };
  let weekdays = x.weekdays, named = '';
  // One kind of workout is there twice, in times ("did:…") and in minutes ("min:…"): shown once, with a choice between the two.
  const kinds = Object.fromEntries(Object.entries(ctx.auto).filter(([k]) => k.startsWith('did:')).map(([k, v]) => [k, v[0]]));
  const data = Object.fromEntries(Object.entries(ctx.auto).filter(([k]) => !/^(did|min):/.test(k)).map(([k, v]) => [k, v[0]]));
  const workout = () => parts.metric.input.value.startsWith('did:');
  const once = () => parts.kind.input.value === 'auto' && workout() && parts.measure.input.value === 'once';
  const metric = () => workout() && parts.measure.input.value === 'min' ? parts.metric.input.value.replace('did:', 'min:') : parts.metric.input.value;
  const cell = f => { const node = field(f); node.input = node.querySelector('input,select'); return node; };
  const parts = {
    name: cell({ key: 'name', label: 'Name', value: x.name, placeholder: 'Read, stretch, no sugar…' }),
    kind: cell({ key: 'kind', label: 'How is it tracked?', type: 'select', value: x.kind, onchange: follow,
      options: { check: 'I tick it off', count: 'I count something', auto: 'Automatically, from my health data' } }),
    metric: cell({ key: 'metric', label: 'Follows', type: 'select', value: x.metric?.replace(/^min:/, 'did:'), onchange: follow,
      options: Object.keys(kinds).length ? { 'Health data': data, 'One kind of workout': kinds } : data }),
    measure: cell({ key: 'measure', label: 'What counts?', type: 'select', value: x.metric?.startsWith('min:') ? 'min' : x.metric?.startsWith('did:') && (x.target !== 1 || x.at_most) ? 'did' : 'once', onchange: follow,
      options: { once: 'Just that I did it', min: 'How long, in minutes', did: 'How many times a day' } }),
    dir: cell({ key: 'at_most', label: 'Goal', type: 'select', value: x.at_most ? '1' : '', half: true, options: { '': 'At least', 1: 'At most' } }),
    target: cell({ key: 'target', label: 'Per day', type: 'number', step: 'any', value: x.target, half: true }),
    unit: cell({ key: 'unit', label: 'Unit, for example pages', value: x.unit }),
    freq: cell({ key: 'freq', label: 'How often?', type: 'select', value: x.per_week ? 'week' : 'days', onchange: update, options: { days: 'On fixed days', week: 'A number of times a week' } }),
    per: cell({ key: 'per_week', label: 'Times a week', type: 'number', min: 1, max: 7, value: x.per_week || 3 }),
  };
  const days = h('div', { class: 'daypick', role: 'group', 'aria-label': 'Days' }, ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((d, i) =>
    h('button', { type: 'button', 'aria-label': d, 'aria-pressed': String(!!(weekdays >> i & 1)), onclick(e) {
      weekdays ^= 1 << i; e.currentTarget.setAttribute('aria-pressed', String(!!(weekdays >> i & 1)));
    } }, d.slice(0, 2))));
  const r = x.remind, how = cell({ key: 'how', label: 'Remind me', type: 'select', value: !r ? '' : r.times ? 'times' : 'every', onchange: reminders,
    options: { '': 'Never', times: 'At set times', every: 'At intervals' } });
  const time = (value, label) => h('input', { type: 'time', class: 'in', value, required: true, 'aria-label': label, onchange: reminders });
  const slots = h('div', { class: 'slots' }, (r?.times || ['09:00']).map(slot));
  const add = h('button', { type: 'button', class: 'btn quiet', onclick() { const t = slot('18:00'); slots.append(t); t.firstChild.focus(); reminders(); } }, 'Add a time');
  function slot(value) {
    const row = h('div', {}, time(value, 'Time'), h('button', { type: 'button', class: 'btn icon quiet', 'aria-label': 'Remove this time', onclick() { row.remove(); reminders(); } }, '✕'));
    return row;
  }
  const every = cell({ key: 'every', label: 'Every', type: 'select', value: r?.every || 120, onchange: reminders, options: { ...EVERY, ...(r?.every && !EVERY[r.every] ? { [r.every]: `${r.every} minutes` } : {}) } });
  const from = time(r?.from || '09:00', 'First reminder'), to = time(r?.to || '21:00', 'Last reminder');
  const span = h('div', { class: 'row' }, h('label', { class: 'f grow' }, 'From', from), h('label', { class: 'f grow' }, 'Until', to));
  const note = h('p', { class: 'muted small' });
  function remind() {
    if (how.input.value === 'times') return { times: [...slots.children].map(q => q.firstChild.value).filter(Boolean) };
    return how.input.value === 'every' ? { every: +every.input.value, from: from.value, to: to.value } : null;
  }
  function reminders() {
    const v = remind(), all = v && (v.times || v.from && v.to) ? reminderTimes(v) : '';
    slots.hidden = add.hidden = !v?.times; every.hidden = span.hidden = !v?.every; note.hidden = !v;
    for (const b of slots.querySelectorAll('button')) b.hidden = slots.children.length < 2;
    note.textContent = `${v?.every && all ? `At ${all}. ` : ''}The HealthDash app on your Android phone reminds you, and stops for the day once the habit is done.`;
  }
  reminders();
  // Start from the daily goal: a target left over from ticking off would be 1 ml of water.
  function follow() {
    if (parts.kind.input.value === 'auto') parts.target.input.value = ctx.goals[metric()] || (metric().startsWith('min:') ? 10 : 1);
    const name = parts.name.input;
    if (name.value === named) name.value = named = parts.kind.input.value === 'auto' && workout() ? kinds[parts.metric.input.value] : '';
    update();
  }
  function update() {
    const kind = parts.kind.input.value, week = parts.freq.input.value === 'week';
    parts.metric.hidden = kind !== 'auto'; parts.measure.hidden = kind !== 'auto' || !workout(); parts.unit.hidden = kind !== 'count';
    parts.dir.hidden = parts.target.hidden = kind === 'check' || once();
    parts.target.firstChild.textContent = kind === 'auto' ? `Per day (${ctx.auto[metric()][1]})` : 'Per day';
    days.hidden = week; parts.per.hidden = !week;
  }
  if (habit) update(); else follow();
  open(habit ? 'Edit habit' : 'New habit', form({
    parts: [parts.name, { key: 'icon', label: 'Emoji, optional', value: x.icon },
      parts.kind, parts.metric, parts.measure, parts.dir, parts.target, parts.unit, parts.freq, days, parts.per, how, slots, add, every, span, note],
    save: v => send(habit ? `habits/${x.id}` : 'habits', habit ? 'PUT' : 'POST', {
      ...v, metric: metric(), weekdays, per_week: v.freq === 'week' ? v.per_week : null, at_most: !!v.at_most && !once(), target: once() ? 1 : v.target, remind: remind(),
    }, 'Habit saved', done),
  }));
}

export const SOURCES = { manual: 'Logged by hand', hevy: 'Hevy', hc: 'Samsung Health' };
export const pace = a => !a.distance_m || !a.duration_s ? '' : a.type === 'run' || a.type === 'walk' || a.type === 'hike'
  ? `${split(a.duration_s / (a.distance_m / 1000))} /km` : a.type === 'swim' ? `${split(a.duration_s / (a.distance_m / 100))} /100 m`
  : a.type === 'ride' ? `${n(a.distance_m / a.duration_s * 3.6, 1)} km/h` : '';
const split = sec => { sec = Math.round(sec); return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`; };
export const distance = a => !a.distance_m ? '' : a.type === 'swim' ? `${n(a.distance_m)} m` : `${n(a.distance_m / 1000, 2)} km`;

export async function showActivity(ctx, id, done) {
  const a = await api(`activities/${id}`);
  const fact = (value, label) => value ? h('div', {}, h('b', {}, value), h('span', {}, label)) : null;
  const groups = [];
  for (const x of a.sets) { if (groups.at(-1)?.idx !== x.ex_idx) groups.push({ idx: x.ex_idx, name: x.exercise, sets: [] }); groups.at(-1).sets.push(x); }
  const describe = x => [x.weight_kg != null && `${n(x.weight_kg, 2)} kg`, x.reps != null && `${n(x.reps)} reps`, x.distance_m != null && `${n(x.distance_m)} m`,
    x.duration_s != null && split(x.duration_s)].filter(Boolean).join(' × ') || '–';
  const remove = h('button', { class: 'btn danger', async onclick() {
    if (!confirm(a.source === 'manual' ? 'Delete this workout?' : `Hide this workout? It stays in ${SOURCES[a.source]}.`)) return;
    try { await send(`activities/${a.id}`, 'DELETE', undefined, 'Workout removed', done); } catch (e) { toast(e.message); }
  } }, a.source === 'manual' ? 'Delete' : 'Hide');
  open(a.title, h('div', {},
    h('p', { class: 'muted' }, `${ctx.types[a.type]}, ${dayName(a.day)}, ${clockTime(a.start_ts)}. ${SOURCES[a.source]}${a.also ? ` + ${[...new Set(a.also.split(','))].map(x => SOURCES[x]).join(', ')}` : ''}`),
    h('div', { class: 'facts' }, fact(mins(a.duration_s / 60), 'Duration'), fact(distance(a), 'Distance'), fact(pace(a), a.type === 'ride' ? 'Speed' : 'Pace'),
      fact(a.volume_kg && `${n(a.volume_kg)} kg`, 'Volume'), fact(a.calories && `${n(a.calories)} kcal`, 'Calories'),
      fact(a.avg_hr && `${n(a.avg_hr)} bpm`, 'Average heart rate'), fact(a.max_hr && `${n(a.max_hr)} bpm`, 'Highest heart rate')),
    a.notes && h('p', {}, a.notes),
    groups.map(gr => h('div', { class: 'pad' }, h('h3', {}, gr.name), h('table', {}, h('tbody', {}, gr.sets.map((x, i) =>
      h('tr', {}, h('td', { class: 'muted' }, x.kind === 'normal' ? `Set ${gr.sets.slice(0, i + 1).filter(q => q.kind === 'normal').length}` : { warmup: 'Warm-up', dropset: 'Drop set', failure: 'To failure' }[x.kind] || x.kind),
        h('td', { class: 'r' }, describe(x)), h('td', { class: 'r muted' }, x.rpe ? `RPE ${x.rpe}` : ''))))))),
    h('div', { class: 'actions pad' }, remove, a.source === 'manual' && h('button', { class: 'btn', onclick: () => workoutForm(ctx, a.day, done, a.type, a) }, 'Edit'))), true);
}
