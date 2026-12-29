/* Sends what Health Connect holds to HealthDash. Nothing is kept here: if it cannot be sent, it is read again later.
   plugin: status(), allow(), manage(), read({days, changes}) -> {data, changes} */
const OFTEN = 5 * 60e3, DAY = 86400e3;
// Watches deliver late and workouts get corrected, so every time also reads the week before.
const FIRST = 30, AGAIN = 7;

export function healthSync({ plugin, store, clock = () => Date.now() }) {
  let state = {}, now = false;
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

  return {
    send,
    load: async () => { state = JSON.parse(await store.get('health') || '{}'); state.tried = 0; },
    hurry: () => { now = true; },
    status: async () => ({ allowed: [], wanted: 0, ...await plugin.status(), on: !!state.on, at: state.at, error: state.error, count: state.count }),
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
