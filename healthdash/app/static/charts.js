import { h, s, $, dayName, shift, toDate, n } from './dom.js';

function niceStep(raw) {
  const p = 10 ** Math.floor(Math.log10(raw)), f = raw / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p;
}
function scale(lo, hi, zero) {
  if (zero) lo = 0;
  if (hi - lo < 1e-9) { hi += hi ? Math.abs(hi) * .05 : 1; if (!zero) lo -= Math.abs(lo) * .05; }
  const step = niceStep((hi - lo) / 4);
  lo = Math.floor(lo / step + 1e-9) * step; hi = Math.ceil(hi / step - 1e-9) * step;
  const ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(+v.toFixed(6));
  return { lo, hi, ticks };
}

// Past three months daily marks get too thin to read, so show the average day of each week.
export function byWeek(days, keys) {
  const weeks = new Map();
  for (const d of days) {
    const monday = shift(d.day, -((toDate(d.day).getDay() + 6) % 7));
    if (!weeks.has(monday)) weeks.set(monday, []);
    weeks.get(monday).push(d);
  }
  return [...weeks].map(([day, list]) => {
    const row = { day, week: true };
    for (const k of keys) {
      const vals = list.map(x => x[k]).filter(v => v != null);
      if (vals.length) row[k] = vals.reduce((a, b) => a + b, 0) / vals.length;
    }
    return row;
  });
}

function showTip(x, y, title, rows) {
  const tip = $('tip');
  tip.replaceChildren(h('div', { class: 'muted' }, title), ...rows.map(r =>
    h('div', { class: 'k', c: r.color }, h('i'), h('b', {}, r.value), r.name && h('span', { class: 'muted' }, r.name))));
  tip.hidden = false;
  const box = tip.getBoundingClientRect();
  tip.style.left = Math.max(8, Math.min(innerWidth - box.width - 8, x + 14)) + 'px';
  tip.style.top = Math.max(8, y - box.height - 14) + 'px';
}
export const hideTip = () => { $('tip').hidden = true; };

/* rows: [{day, ...}], series: [{key, name, color}], kind: 'bar' | 'line' */
export function chart({ title, note, rows, series, kind = 'bar', goal, goalName = 'Goal', fmt = v => n(v), axis = fmt, label }) {
  const named = r => label ? label(r) : r.week ? `Week of ${dayName(r.day, { day: 'numeric', month: 'short' })}` : dayName(r.day);
  const total = r => series.reduce((a, q) => a + (r[q.key] || 0), 0);
  const has = rows.some(r => series.some(q => r[q.key] != null && (kind === 'line' || r[q.key] > 0)));
  const plot = h('div', { class: 'chart' });
  const legend = series.length > 1 && h('div', { class: 'legend' }, series.map(q => h('span', { c: q.color }, h('i'), q.name)));
  const view = h('div', {}, plot, legend);
  const toggle = h('button', { class: 'btn quiet', 'aria-pressed': 'false', onclick() {
    const on = toggle.getAttribute('aria-pressed') !== 'true';
    toggle.setAttribute('aria-pressed', on);
    toggle.textContent = on ? 'Chart' : 'Table';
    view.replaceChildren(...(on ? [table()] : [plot, legend].filter(Boolean)));
  } }, 'Table');
  const card = h('section', { class: 'card' }, h('header', {}, h('div', { class: 'grow' }, h('h2', {}, title),
    note && h('p', { class: 'muted small' }, note)), has && toggle), has ? view : h('p', { class: 'empty' }, 'No data in this period.'));

  function table() {
    return h('div', { class: 'chart-table' }, h('table', {},
      h('thead', {}, h('tr', {}, h('th', {}, 'Date'), series.map(q => h('th', { class: 'r' }, q.name)))),
      h('tbody', {}, [...rows].reverse().filter(r => series.some(q => r[q.key] != null)).map(r =>
        h('tr', {}, h('td', {}, named(r)), series.map(q => h('td', { class: 'r' }, r[q.key] == null ? '–' : fmt(r[q.key]))))))));
  }

  function draw() {
    const W = plot.clientWidth, H = 190;
    if (!W) return;
    const values = kind === 'bar' ? rows.map(total) : rows.flatMap(r => series.map(q => r[q.key])).filter(v => v != null);
    if (goal) values.push(goal);
    const { lo, hi, ticks } = scale(Math.min(...values), Math.max(...values), kind === 'bar');
    const left = Math.max(...ticks.map(t => axis(t).length)) * 7.4 + 12, right = 10, top = 14, bottom = 24;
    const slot = (W - left - right) / rows.length;
    const X = i => left + slot * (i + .5), Y = v => top + (H - top - bottom) * (1 - (v - lo) / (hi - lo));
    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, height: H, tabindex: 0, role: 'img', 'aria-label': `${title}. Use the arrow keys to read values.` });
    for (const t of ticks) svg.append(
      s('line', { class: t === lo ? 'base' : 'grid', x1: left, x2: W - right, y1: Y(t), y2: Y(t) }),
      s('text', { x: left - 8, y: Y(t) + 4, 'text-anchor': 'end' }, axis(t)));
    const every = Math.ceil(rows.length / Math.max(2, Math.floor((W - left) / 74)));
    rows.forEach((r, i) => { if (i % every === 0 && X(i) < W - 26) svg.append(
      s('text', { x: X(i), y: H - 6, 'text-anchor': 'middle' }, dayName(r.day, { day: 'numeric', month: 'short' }))); });
    const cross = s('line', { class: 'cross', y1: top, y2: H - bottom, visibility: 'hidden' });
    if (kind === 'line') svg.append(cross);
    const marks = rows.map(() => []);
    const goalLine = goal && [s('line', { class: 'goal', x1: left, x2: W - right, y1: Y(goal), y2: Y(goal) }),
      s('text', { class: 'halo', x: W - right, y: Y(goal) - 5, 'text-anchor': 'end' }, `${goalName} ${fmt(goal)}`)];
    if (kind === 'bar') {
      const bw = Math.min(24, Math.max(1.5, slot - 2 - slot * .15));
      rows.forEach((r, i) => {
        let base = 0;
        const parts = series.filter(q => r[q.key] > 0);
        parts.forEach((q, j) => {
          const y0 = Y(base), y1 = Y(base += r[q.key]), last = j === parts.length - 1;
          const height = Math.max(1, y0 - y1 - (j && y0 - y1 > 4 ? 2 : 0)), y = y1, x = X(i) - bw / 2, rad = last ? Math.min(4, bw / 2, height) : 0;
          const m = s('path', { d: `M${x},${y + height}V${y + rad}Q${x},${y} ${x + rad},${y}H${x + bw - rad}Q${x + bw},${y} ${x + bw},${y + rad}V${y + height}Z`, css: { fill: q.color } });
          marks[i].push(m); svg.append(m);
        });
      });
      if (goalLine) svg.append(...goalLine);
    } else {
      if (goalLine) svg.append(...goalLine);
      for (const q of series) {
        const pts = rows.map((r, i) => [i, r[q.key]]).filter(p => p[1] != null);
        svg.append(s('path', { class: 'line', d: pts.map(([i, v], k) => `${k ? 'L' : 'M'}${X(i)},${Y(v)}`).join(''), css: { stroke: q.color } }));
        pts.forEach(([i, v], k) => {
          const m = s('circle', { class: 'pt', cx: X(i), cy: Y(v), r: 4.5, css: { fill: q.color } });
          if (pts.length > 24 && k < pts.length - 1) m.setAttribute('visibility', 'hidden');
          marks[i].push(m); svg.append(m);
        });
      }
    }
    let at = -1;
    const hidden = new Set(marks.flat().filter(m => m.getAttribute('visibility')));
    function focus(i, px, py) {
      marks.flat().forEach(m => { m.classList.remove('dim'); if (hidden.has(m)) m.setAttribute('visibility', 'hidden'); });
      at = i;
      cross.setAttribute('visibility', i < 0 ? 'hidden' : 'visible');
      if (i < 0) return hideTip();
      if (kind === 'bar') marks.forEach((ms, j) => j !== i && ms.forEach(m => m.classList.add('dim')));
      marks[i].forEach(m => m.removeAttribute('visibility'));
      cross.setAttribute('x1', X(i)); cross.setAttribute('x2', X(i));
      const box = svg.getBoundingClientRect(), r = rows[i];
      const lines = series.map(q => ({ color: q.color, name: series.length > 1 ? q.name : '', value: r[q.key] == null ? 'No data' : fmt(r[q.key]) }));
      if (goal) lines.push({ color: 'var(--ink-2)', name: goalName.toLowerCase(), value: fmt(goal) });
      showTip(px ?? box.left + X(i), py ?? box.top + 40, named(r), lines);
    }
    const usable = i => kind === 'bar' || series.some(q => rows[i][q.key] != null);
    svg.addEventListener('pointermove', e => {
      const x = e.clientX - svg.getBoundingClientRect().left;
      let best = -1;
      rows.forEach((_, i) => { if (usable(i) && (best < 0 || Math.abs(X(i) - x) < Math.abs(X(best) - x))) best = i; });
      focus(best, e.clientX, e.clientY);
    });
    svg.addEventListener('pointerleave', () => focus(-1));
    svg.addEventListener('blur', () => focus(-1));
    svg.addEventListener('keydown', e => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (!step) return;
      e.preventDefault();
      let i = at < 0 ? (step < 0 ? rows.length : -1) : at;
      do i += step; while (rows[i] && !usable(i));
      if (rows[i]) focus(i);
    });
    plot.replaceChildren(svg);
  }
  if (has) { let w = 0; new ResizeObserver(() => { if (plot.clientWidth && plot.clientWidth !== w) { w = plot.clientWidth; draw(); } }).observe(plot); }
  return card;
}

export function ring(share, text, size = 38) {
  const r = 16, len = 2 * Math.PI * r;
  return s('svg', { class: 'ring', viewBox: '0 0 38 38', width: size, height: size, 'aria-hidden': 'true' },
    s('circle', { class: 'track', cx: 19, cy: 19, r, fill: 'none', 'stroke-width': 4 }),
    share > 0 && s('circle', { class: 'fill', cx: 19, cy: 19, r, fill: 'none', 'stroke-width': 4, transform: 'rotate(-90 19 19)',
      'stroke-dasharray': `${len * Math.min(1, share)} ${len}` }),
    s('text', { x: 19, y: 19.5 }, text));
}

// One column per week, Monday on top.
export function heatmap(habit, today, weeks = 26) {
  const cell = 13, gap = 3, step = cell + gap;
  const start = shift(shift(today, -((toDate(today).getDay() + 6) % 7)), -7 * (weeks - 1));
  const svg = s('svg', { class: 'heat', viewBox: `0 0 ${weeks * step - gap} ${7 * step - gap}`, role: 'img',
    'aria-label': `${habit.name}: ${Object.values(habit.history).filter(v => v[1]).length} days done in the last ${weeks} weeks` });
  for (let i = 0; i < weeks * 7; i++) {
    const day = shift(start, i);
    if (day > today) break;
    const [value, done] = habit.history[day] || [0, false];
    const due = habit.per_week || habit.weekdays >> (i % 7) & 1;
    const rect = s('rect', { x: Math.floor(i / 7) * step + .5, y: (i % 7) * step + .5, width: cell - 1, height: cell - 1, rx: 3,
      class: done ? 'y' : value ? 'p' : due ? '' : 'off' });
    rect.addEventListener('pointermove', e => showTip(e.clientX, e.clientY, dayName(day),
      [{ color: 'var(--accent)', value: habit.kind === 'check' ? (done ? 'Done' : due ? 'Not done' : 'Day off') : `${n(value, 1)} ${habit.unit}` }]));
    rect.addEventListener('pointerleave', hideTip);
    svg.append(rect);
  }
  return svg;
}
