import { h, api, toast, n, toDate } from './dom.js';
import * as F from './forms.js';

const PER_G = { protein: 4, carbs: 4, fat: 9 };
const MACROS = [['protein', 'Protein', 'steps'], ['carbs', 'Carbs', 'move'], ['fat', 'Fat', 'water']];
// Protein in grams per kg of body weight, fat as a share of the calories; carbs are what is left.
const PRESETS = { balanced: ['Balanced', 1.6, .3], protein: ['High protein', 2.2, .25], lowcarb: ['Low carb', 1.8, .45], highcarb: ['High carb', 1.6, .2] };
const AIMS = { lose: 'Lose weight', keep: 'Keep my weight', gain: 'Gain weight' };
const day = d => toDate(d).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });

export async function nutrition({ ctx, head, card, render, reload }) {
  const v = await api('nutrition');
  return [head('Nutrition', ctx.modules.food && h('button', { class: 'btn primary', onclick: () => F.foodForm(ctx, undefined, render) }, 'Log food')),
    h('div', { class: 'cols' },
      h('div', { class: 'stack' }, ctx.modules.food && eaten(v, card), calculator(v, card, render)),
      h('div', { class: 'stack' }, needs(v, card), builder(v, card, reload)))];
}

function eaten({ today, average, average_days, goals }, card) {
  const row = ([key, name, color], unit) => {
    const goal = goals[key], now = today[key];
    return h('div', { class: 'eaten', c: `var(--${color})` }, h('div', { class: 'row' }, h('span', { class: 'dot' }), h('span', { class: 'grow' }, name), h('span', { class: 'num' }, h('b', {}, n(now)), goal ? ` of ${n(goal)} ${unit}` : ` ${unit}`)),
      goal ? h('div', { class: 'meter', role: 'img', 'aria-label': `${name}: ${Math.round(100 * now / goal)}% of goal` }, h('i', { css: { width: Math.min(100, 100 * now / goal) + '%' } })) : null);
  };
  return card('Eaten today', null, row(['kcal', 'Calories', 'food'], 'kcal'), MACROS.map(m => row(m, 'g')),
    h('p', { class: 'muted small pad' }, average ? `Average of the last week, over ${average_days} logged day${average_days === 1 ? '' : 's'}: ${n(average.kcal)} kcal, ${n(average.protein)} g protein, ${n(average.carbs)} g carbs, ${n(average.fat)} g fat.` : 'Nothing logged in the week before today.'));
}

function needs({ energy: e, details, body_fat: fat, weight }, card) {
  if (!e) return card('Your energy needs', null, h('p', { class: 'empty' }, 'Fill in your details to see your BMR (what your body burns at complete rest), your maintenance calories, and a daily target.'));
  if (!e.bmr) return card('Your energy needs', null, h('p', { class: 'err' }, e.problem));
  const fact = (value, label) => h('div', {}, h('b', {}, value), h('span', {}, label));
  const pace = e.rate ? `${e.aim} about ${n(e.rate, 2)} kg a week` : 'keep your weight';
  return card('Your energy needs', h('span', { class: 'muted small' }, `At ${n(weight.value, 1)} kg, age ${e.age}`),
    h('div', { class: 'facts' }, fact(`${n(e.bmr)} kcal`, 'BMR, at complete rest'), fact(`${n(e.maintenance)} kcal`, 'Maintenance'), e.kcal && fact(`${n(e.kcal)} kcal`, 'Daily target')),
    e.problem ? h('p', { class: 'err' }, e.problem) : h('p', {}, `The target should let you ${pace}.`, e.weeks ? ` Your target weight is about ${n(Math.max(1, e.weeks))} week${Math.round(e.weeks) > 1 ? 's' : ''} away.` : ''),
    e.limited && h('p', { class: 'pad' }, 'Your chosen pace would need fewer calories than is sensible without a doctor, so the target stops at the usual minimum.'),
    e.formulas.katch && h('p', { class: 'muted small pad' }, `${details.formula === 'katch' ? `Mifflin-St Jeor gives a BMR of ${n(e.formulas.mifflin)}` : `Katch-McArdle gives a BMR of ${n(e.formulas.katch)}`} kcal, with ${n(fat.value, 1)}% body fat from ${day(fat.day)}.`),
    h('p', { class: 'muted small pad' }, 'These are estimates and can easily be 10% off. Watch your weight for a few weeks and adjust. They do not apply during pregnancy or breastfeeding; with a medical condition, ask your doctor first.'));
}

function calculator({ details: d, weight, body_fat: fat, activity, rates, recent }, card, render) {
  const x = d || {}, cell = f => { const node = F.field(f); node.input = node.querySelector('select'); return node; };
  const aim = cell({ key: 'aim', label: 'I want to', type: 'select', value: x.aim || 'keep', options: AIMS, half: true, onchange: () => update() });
  const rate = cell({ key: 'rate', label: 'Pace', type: 'select', options: {}, half: true });
  const update = value => {
    const list = rates[aim.input.value];
    rate.hidden = !list;
    rate.input.replaceChildren(...(list || []).map(r => h('option', { value: r }, `${n(r, 2)} kg a week`)));
    if (list) rate.input.value = list.includes(value) ? value : list[Math.min(1, list.length - 1)];
  };
  update(x.rate);
  const seen = [recent.steps && `${n(recent.steps)} steps a day`, recent.workouts && `${n(recent.workouts, 1)} workouts a week`].filter(Boolean).join(' and ');
  return card('BMR calculator', null, F.form({
    button: 'Calculate', parts: [
      { key: 'sex', label: 'Sex, for the formula', type: 'select', value: x.sex || '', options: { '': 'Choose…', male: 'Male', female: 'Female' }, half: true },
      { key: 'birth', label: 'Date of birth', type: 'date', value: x.birth, half: true },
      { key: 'height', label: 'Height (cm)', type: 'number', step: 'any', value: x.height, half: true },
      { key: 'weight', label: 'Weight (kg)', type: 'number', step: 'any', value: weight && +weight.value.toFixed(1), half: true },
      { key: 'body_fat', label: 'Body fat (%), optional', type: 'number', step: 'any', value: fat && +fat.value.toFixed(1), half: true },
      { key: 'formula', label: 'Formula', type: 'select', value: x.formula || 'mifflin', options: { mifflin: 'Mifflin-St Jeor', katch: 'Katch-McArdle (body fat)' }, half: true },
      { key: 'activity', label: 'Activity', type: 'select', value: x.activity || '1.375', options: activity },
      seen && h('p', { class: 'muted small' }, `Your last four weeks: ${seen}.`), aim, rate,
      h('p', { class: 'muted small' }, 'A new weight or body fat is also saved as today’s measurement.'),
    ],
    save: async v => { await api('nutrition', 'PUT', v); toast('Calculated'); render(); },
  }));
}

function builder({ energy, goals, weight }, card, reload) {
  const kg = energy?.protein_weight || weight?.value;
  const target = energy?.kcal, saved = goals.carbs != null && goals.fat != null && (!target || target === goals.kcal);
  const g = { kcal: target || goals.kcal || 2000, protein: 0, fat: 0, carbs: 0 };
  let preset = null;

  const fit = () => { // protein first, then fat; carbs take the rest
    g.protein = Math.max(0, Math.min(Math.round(g.protein), Math.floor(g.kcal / 4)));
    g.fat = Math.max(0, Math.min(Math.round(g.fat), Math.floor((g.kcal - 4 * g.protein) / 9)));
    g.carbs = Math.max(0, Math.round((g.kcal - 4 * g.protein - 9 * g.fat) / 4));
  };
  const apply = key => {
    const [, perKg, fatShare] = PRESETS[key];
    preset = key;
    g.protein = kg ? Math.min(perKg * kg, .4 * g.kcal / 4) : g.kcal * perKg / 6.4 / 4;
    g.fat = g.kcal * fatShare / 9;
    fit();
  };
  if (saved) {
    preset = Object.keys(PRESETS).find(key => { apply(key); return g.protein === goals.protein && g.fat === goals.fat; }) || null;
    g.protein = goals.protein; g.fat = goals.fat; fit();
  } else apply('balanced');

  const kcal = h('input', { type: 'number', inputmode: 'decimal', min: 800, max: 8000, step: 10, value: g.kcal, onchange(e) {
    const next = Math.min(8000, Math.max(800, Math.round(+e.target.value || g.kcal))), scale = next / g.kcal;
    g.kcal = next;
    if (preset) apply(preset); else { g.protein *= scale; g.fat *= scale; fit(); }
    show();
  } });
  const picks = Object.entries(PRESETS).map(([key, [name]]) => h('button', { type: 'button', class: 'btn', onclick() { apply(key); show(); } }, name));
  const rows = {}, bar = h('div', { class: 'split', role: 'img' });
  for (const [key, name, color] of MACROS) {
    const set = e => { // the one being moved wins, up to what the other leaves
      const other = key === 'fat' ? 'protein' : 'fat', room = (g.kcal - g[other] * PER_G[other]) / PER_G[key];
      preset = null; g[key] = Math.min(Math.max(0, +e.target.value || 0), Math.floor(room)); fit(); show();
    };
    const fixed = key === 'carbs';
    rows[key] = { note: h('span', { class: 'muted small' }), grams: h('input', { class: 'in', type: 'number', inputmode: 'numeric', min: 0, 'aria-label': `${name} in grams`, disabled: fixed, onchange: set }),
      slide: fixed ? null : h('input', { type: 'range', min: 0, step: 1, 'aria-label': `${name} in grams`, oninput: set }) };
    rows[key].node = h('div', { class: 'macro', c: `var(--${color})` }, h('div', { class: 'row' }, h('span', { class: 'dot' }), h('div', { class: 'grow' }, h('b', {}, name), ' ', rows[key].note), rows[key].grams, h('span', { class: 'muted' }, 'g')), rows[key].slide);
  }
  function show() {
    kcal.value = g.kcal;
    const share = key => 100 * g[key] * PER_G[key] / g.kcal;
    for (const [key] of MACROS) {
      const r = rows[key];
      r.grams.value = g[key];
      if (r.slide) { r.slide.max = Math.floor(.65 * g.kcal / PER_G[key]); r.slide.value = g[key]; }
      r.note.textContent = `${Math.round(share(key))}%${key === 'carbs' ? ', the rest' : kg ? `, ${n(g[key] / kg, 1)} g per kg` : ''}`;
    }
    picks.forEach((b, i) => b.setAttribute('aria-pressed', String(Object.keys(PRESETS)[i] === preset)));
    bar.replaceChildren(...MACROS.filter(([key]) => g[key]).map(([key, , color]) => h('i', { css: { flex: share(key), background: `var(--${color})` } })));
    bar.setAttribute('aria-label', MACROS.map(([key, name]) => `${name} ${Math.round(share(key))}%`).join(', '));
  }
  show();
  const now = [goals.protein != null && `${n(goals.protein)} g protein`, goals.carbs != null && `${n(goals.carbs)} g carbs`, goals.fat != null && `${n(goals.fat)} g fat`].filter(Boolean).join(', ');
  return card('Macro builder', null, h('div', { class: 'stack' },
    h('label', { class: 'f' }, target ? 'Calories a day, from your energy needs' : 'Calories a day', kcal),
    h('div', { class: 'picks', role: 'group', 'aria-label': 'Starting point' }, picks), bar, Object.values(rows).map(r => r.node),
    h('p', { class: 'muted small' }, `Your goals now: ${n(goals.kcal)} kcal, ${now}.`),
    h('div', { class: 'actions' }, h('button', { class: 'btn primary', async onclick(e) {
      e.target.disabled = true;
      try { await api('settings', 'PUT', { goals: { ...g } }); toast('Saved as your daily goals'); reload(); } catch (x) { toast(x.message); e.target.disabled = false; }
    } }, 'Use as my daily goals'))));
}
