// The phone's side: network, storage and app events, through Capacitor.
import { Capacitor, CapacitorHttp, registerPlugin } from '@capacitor/core';
import { App } from '@capacitor/app';
import { Network } from '@capacitor/network';
import { Preferences } from '@capacitor/preferences';

/* Requests go through the phone's own network code: a page inside an app may not talk to a plain HTTP server. */
export const http = async (url, { method, headers, data }) => {
  const connectTimeout = Capacitor.getPlatform() === 'ios' ? 15000 : 5000; // on iPhone it limits the whole request
  const res = await CapacitorHttp.request({ url, method, headers, data, connectTimeout, readTimeout: 20000, responseType: 'json' });
  return { status: res.status, headers: res.headers, data: res.data };
};

/* Preferences is kept by the system; the browser storage inside an app may be cleared when space is short.
   So the outbox lives here, and only the copy of the server's data in localStorage. */
export const store = {
  get: async key => (await Preferences.get({ key })).value,
  set: (key, value) => Preferences.set({ key, value }),
};
export const cache = {
  get: key => localStorage.getItem(`copy:${key}`), set: (key, value) => localStorage.setItem(`copy:${key}`, value),
  remove: key => localStorage.removeItem(`copy:${key}`),
  keys: () => Object.keys(localStorage).filter(k => k.startsWith('copy:')).map(k => k.slice(5)),
};

export const healthConnect = Capacitor.getPlatform() === 'android' ? registerPlugin('Health') : null;
export const alarms = Capacitor.getPlatform() === 'android' ? registerPlugin('Reminders') : null;

export const deviceName = { android: 'Android phone', ios: 'iPhone' }[Capacitor.getPlatform()] || 'Browser';

export function listen({ awake, link }) {
  App.addListener('resume', awake);
  App.addListener('appUrlOpen', ({ url }) => link(url));
  Network.addListener('networkStatusChange', ({ connected }) => connected && awake());
  App.getLaunchUrl().then(launch => launch?.url && link(launch.url)).catch(() => {});
}
