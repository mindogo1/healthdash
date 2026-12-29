// Reminders of a habit: {times: ['08:00', …]} or {every: 120, from: '09:00', to: '21:00'}. Shared with the phone app.
const mins = t => +t.slice(0, 2) * 60 + +t.slice(3);
const clock = m => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;

/* All times of one day, in minutes after midnight. */
export function minutes(r) {
  if (!r) return [];
  if (r.times) return r.times.map(mins);
  const out = [];
  for (let m = mins(r.from); m <= mins(r.to); m += r.every) out.push(m);
  return out;
}
export const EVERY = { 30: '30 minutes', 60: 'hour', 90: '1½ hours', 120: '2 hours', 180: '3 hours', 240: '4 hours', 360: '6 hours' };
export const say = r => !r ? '' : r.times ? r.times.join(', ') : `every ${EVERY[r.every] || `${r.every} minutes`}, ${r.from} to ${r.to}`;
export const list = r => minutes(r).map(clock).join(', ');
