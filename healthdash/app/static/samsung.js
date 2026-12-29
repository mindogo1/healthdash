/* Settings: older data from the export of Samsung Health. It is a ZIP file, or the folder that was in it. */
import { api, dayName, h, n, toast } from './dom.js';

const PIECE = 4 * 1024 * 1024;
const TABLES = /^com\.samsung\.s?health\.(tracker\.)?(step_daily_trend|pedometer_day_summary|calories_burned\.details|floors_climbed|heart_rate|hrv|oxygen_saturation|respiratory_rate|skin_temperature|weight|sleep|sleep_stage|exercise|water_intake|food_info|food_intake|nutrition)\.\d+\.csv$/;
const wanted = f => TABLES.test(f.name) || (f.name.endsWith('.json') && /\.(heart_rate|hrv)\//.test(f.webkitRelativePath));

const CRC = Uint32Array.from({ length: 256 }, (_, i) => { for (let k = 0; k < 8; k++) i = i & 1 ? (i >>> 1) ^ 0xedb88320 : i >>> 1; return i; });
function crc(bytes) {
  let c = -1;
  for (let i = 0; i < bytes.length; i++) c = CRC[(c ^ bytes[i]) & 255] ^ (c >>> 8);
  return ~c >>> 0;
}

/* The files as one uncompressed ZIP file, so that a folder arrives the same way as a ZIP file. */
export async function pack(files, progress = () => {}) {
  const parts = [], index = [];
  let at = 0, size = 0;
  const record = (signature, fields) => {
    const view = new DataView(new ArrayBuffer(4 + fields.reduce((sum, [bytes]) => sum + bytes, 0)));
    view.setUint32(0, signature, true);
    let p = 4;
    for (const [bytes, value] of fields) { view[bytes === 2 ? 'setUint16' : 'setUint32'](p, value, true); p += bytes; }
    return view.buffer;
  };
  for (const [i, file] of files.entries()) {
    const name = new TextEncoder().encode(file.name), bytes = new Uint8Array(await file.arrayBuffer());
    // version, UTF-8 names, stored, time, date, checksum, sizes, length of the name, nothing extra
    const about = [[2, 20], [2, 0x800], [2, 0], [2, 0], [2, 33], [4, crc(bytes)], [4, bytes.length], [4, bytes.length], [2, name.length], [2, 0]];
    parts.push(record(0x04034b50, about), name, file);
    const entry = record(0x02014b50, [[2, 20], ...about, [2, 0], [2, 0], [2, 0], [4, 0], [4, at]]);
    index.push(entry, name);
    at += 30 + name.length + bytes.length;
    size += entry.byteLength + name.length;
    if (i % 50 === 0) progress(i / files.length);
  }
  const count = files.length & 0xffff; // the server goes by the size of the index
  return new Blob([...parts, ...index, record(0x06054b50, [[2, 0], [2, 0], [2, count], [2, count], [4, size], [4, at], [2, 0]])]);
}

export function olderData(status, reload) {
  const box = h('div', { class: 'stack' });
  const say = text => box.replaceChildren(h('p', { role: 'status' }, text));

  async function wait() {
    say('Reading the export. This can take a few minutes; you can leave this page.');
    for (;;) {
      await new Promise(done => setTimeout(done, 1500));
      if (!box.isConnected) return;
      const { status: now } = await api('samsung').catch(() => ({ status: { state: 'running' } }));
      if (now?.state !== 'running') { status = now; if (now?.state === 'done') toast('Your older data is in'); return idle(); }
    }
  }

  async function take(input, folder) {
    let files = [...input.files];
    if (!files.length) return;
    try {
      let zip = files[0];
      if (folder) {
        files = files.filter(wanted);
        if (!files.some(f => TABLES.test(f.name))) throw new Error('There is no Samsung Health data in that folder. Choose the one that contains files such as com.samsung.shealth.sleep.….csv.');
        zip = await pack(files, part => say(`Preparing ${Math.round(100 * part)}%`));
      }
      for (let at = 0; at < zip.size || at === 0; at += PIECE) {
        say(`Uploading ${Math.round(100 * at / zip.size)}%. Please keep this page open.`);
        await api(`samsung/piece?at=${at}`, 'POST', new Blob([await zip.slice(at, at + PIECE).arrayBuffer()]));
      }
      await api('samsung', 'POST');
      await wait();
    } catch (e) { status = { state: 'failed', error: e.message }; idle(); }
  }

  function chooser(text, attributes, folder) {
    const input = h('input', { type: 'file', hidden: true, ...attributes, onchange: () => take(input, folder) });
    return [h('button', { class: 'btn', onclick: () => input.click() }, text), input];
  }

  function idle() {
    const s = status, date = d => dayName(d, { day: 'numeric', month: 'short', year: 'numeric' });
    const counts = s?.state === 'done' ? Object.entries(s.counts).filter(([, v]) => v).map(([k, v]) => `${n(v)} ${k}`).join(', ') : '';
    box.replaceChildren(...[
      s?.state === 'failed' && h('p', { class: 'err' }, s.error),
      s?.state === 'done' && h('p', {}, counts ? `Imported ${date(s.first)} to ${date(s.last)}: ${counts}.` : 'Nothing usable was in that export.'),
      s?.skipped > 0 && h('p', { class: 'muted small' }, `${n(s.skipped)} incomplete entries were left out.`),
      s?.useless?.length > 0 && h('p', { class: 'err' }, `Not understood: ${s.useless.join(', ')}. HealthDash’s log lists the columns.`),
      s?.state !== 'done' && h('p', { class: 'muted' }, 'HealthDash gets the last 30 days from Health Connect. For everything before, open Samsung Health on the phone, then Settings, Download personal data. Copy the result to this computer and choose it here.'),
      h('div', { class: 'row wrap' }, chooser('Choose ZIP file', { accept: '.zip' }, false), chooser('Choose folder', { webkitdirectory: true }, true),
        s?.state === 'done' && h('button', { class: 'btn danger', async onclick() {
          if (!confirm('Remove everything that came from the Samsung Health export? What Health Connect sent stays.')) return;
          try { await api('samsung', 'DELETE'); toast('Removed'); reload(); } catch (e) { toast(e.message); }
        } }, 'Remove import')),
    ].filter(Boolean));
  }

  if (status?.state === 'running') setTimeout(wait); else idle();
  return h('div', { class: 'stack' }, h('h3', {}, 'Older data'), box);
}
