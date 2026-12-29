/* Sends what Health Connect holds to HealthDash, and if wanted the water logged in HealthDash the other way. Nothing is kept here: if it cannot be sent, it is read again later.
   plugin: status(), allow(), manage(), read({days, changes}) -> {data, changes}, allowWater(), writeWater({from, drinks}) */
const OFTEN = 5 * 60e3, DAY = 86400e3;
// Watches deliver late and workouts get corrected, so every time also reads the week before.
const FIRST = 30, AGAIN = 7;

export function healthSync({ plugin, store, clock = () => Date.now() }) {
  let state = {}, now = false, wrote;
  const save = () => store.set('health', JSON.stringify(state));

  async function send(post) {
    if (!state.on || (!now && clock() - (state.tried || 0) < OFTEN)) return;
    now = false; state.tried = clock();
    try {
      const { allowed = [] } = await plugin.status(), types = [...allowed].sort().join();
      if (!types) throw new Error('Health Connect no longer lets HealthDash read. Turn it off and on again.');
      const since = types === state.types && state.at ? Math.ceil((clock() - state.at) / DAY) + AGAIN : FIRST;
      const at = clock(), { data, changes } = await plugin.read({ days: Math.min(FIRST, since), changes: state.changes });
      const out = await post(data);
      state = { ...state, at, types, changes, error: null, count: Object.values(out.stored || {}).reduce((a, b) => a + b, 0) };
    } catch (e) {
      if (e.unreachable) { state.tried = 0; return; } // try again as soon as there is a connection
      state.error = e.status === 404 ? 'Update HealthDash on your server to 2.2.0 or newer.' : e.message;
    }
    await save();
  }

  /* days: the current data by address, as it came from HealthDash. The plugin compares and changes only what differs. */
  async function write(days) {
    if (!state.on || !state.water) return;
    const own = Object.entries(days).filter(([key]) => key.startsWith('day:')).sort(([a], [b]) => a < b ? -1 : 1);
    if (!own.length) return;
    const drinks = own.flatMap(([, d]) => d.water.filter(w => w.source === 'manual').map(w => ({ id: String(w.id), at: Math.round(w.ts * 1000), ml: w.ml })));
    const all = { from: own[0][0].slice(4), drinks }, same = JSON.stringify(all);
    if (same === wrote) return;
    try { await plugin.writeWater(all); wrote = same; state.waterError = null; }
    catch (e) { state.waterError = `Water could not be sent: ${e.message}`; }
    await save();
  }

  return {
    send,
    water: { on: () => !!(state.on && state.water), write },
    async sendWater(on) {
      if (on && !(await plugin.allowWater()).water) return false;
      state = { ...state, water: on, waterError: null }; wrote = null;
      await save();
      return true;
    },
    load: async () => { state = JSON.parse(await store.get('health') || '{}'); state.tried = 0; },
    hurry: () => { now = true; },
    status: async () => ({ allowed: [], wanted: 0, ...await plugin.status(), on: !!state.on, at: state.at, error: state.error || state.waterError || null, sending: !!state.water, count: state.count }),
    manage: () => plugin.manage(),
    /* Asks for the permissions. False if nothing was allowed: after two refusals Android no longer asks. */
    async on() {
      const { allowed = [] } = await plugin.allow();
      if (!allowed.length) return false;
      state = { ...state, on: true, error: null }; now = true;
      await save();
      return true;
    },
    async off() { state = {}; await save(); },
  };
}
