// Random events of a device (see core/incidents.py), edited in the "Random" tab of the device dialog,
// with the log of what really happened.

import { api } from './api.js';
import { esc } from './ui.js';

const $ = (id) => document.getElementById(id);
const DEFAULTS = { enabled: false, sickness: true, jam: true, accident: true, frequency: 'normal' };
// The same numbers as FREQUENCIES in core/incidents.py.
const RATES = {
  rare: 'Sick about once a year, an accident every 3 years, a jam on 5 % of the rush-hour drives.',
  normal: 'Sick 2–3 times a year, an accident once a year, a jam on 15 % of the rush-hour drives.',
  often: 'Sick and an accident about once a month, a jam on 45 % of the rush-hour drives.',
};

export function initRandomForm({ deviceId }) {
  $('paneRandom').addEventListener('change', showFields);
  $('tabRandom').addEventListener('shown.bs.tab', loadLog);

  function showFields() {
    const enabled = $('rndEnabled').checked;
    $('rndFields').classList.toggle('opacity-50', !enabled);
    $('tabStateRandom').classList.toggle('d-none', !enabled);
    $('rndRates').textContent = RATES[$('rndFrequency').value];
  }

  async function loadLog() {
    const el = $('rndLog');
    const id = deviceId();
    el.innerHTML = '';
    if (!id) return;
    try {
      const log = await api.devices.incidents(id);
      if (id !== deviceId()) return;       // another device was opened meanwhile
      el.innerHTML = '<div class="text-secondary border-top pt-2">What happened so far:</div>'
        + (log.map((i) => `<div>${esc(i.when)} &nbsp; ${esc(i.label)}
            <span class="text-secondary">· ${esc(i.detail)}${i.source === 'history' ? ' · history' : ''}</span></div>`)
          .join('') || '<div>Nothing yet.</div>');
    } catch (err) {
      el.innerHTML = `<div class="text-danger">${esc(err.message)}</div>`;
    }
  }

  function load(settings) {
    const s = { ...DEFAULTS, ...(settings || {}) };
    $('rndEnabled').checked = s.enabled;
    $('rndSickness').checked = s.sickness;
    $('rndJam').checked = s.jam;
    $('rndAccident').checked = s.accident;
    $('rndFrequency').value = s.frequency;
    $('rndLog').innerHTML = '';
    showFields();
  }

  function value() {
    return {
      enabled: $('rndEnabled').checked,
      sickness: $('rndSickness').checked,
      jam: $('rndJam').checked,
      accident: $('rndAccident').checked,
      frequency: $('rndFrequency').value,
    };
  }

  return { load, value, reset: () => load(null) };
}
