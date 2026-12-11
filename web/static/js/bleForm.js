// BLE driver cards of a device (see core/ble.py): a one-line summary in the device dialog,
// edited in its own "BLE cards" modal so the device dialog keeps its size.

import { api } from './api.js';
import { bleText, esc } from './ui.js';

const $ = (id) => document.getElementById(id);
const DEFAULTS = { enabled: false, period_s: 30, cards: [] };
const TYPES = { eddystone: 'Eddystone', ibeacon: 'iBeacon', ibutton: 'iButton' };
const ROLES = { driver: ['Driver', -55], passenger: ['Passenger', -68], outside: ['Outside the vehicle', -93] };
const PLACEHOLDER = {
  eddystone: 'Namespace:Instance (20 + 12 hex)',
  ibeacon: 'UUID:Major:Minor',
  ibutton: '16 hex digits (driverUniqueId)',
};
const DAY_NAMES = ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'];
const ALL_DAYS = [0, 1, 2, 3, 4, 5, 6];

export function initBleForm({ deviceModal }) {
  const modal = new bootstrap.Modal($('bleModal'));
  let current = { ...DEFAULTS };   // settings shown in the summary
  let edited = false;              // only edited settings are sent
  let cards = [];                  // cards while the modal is open

  function showSummary() {
    $('bleSummary').textContent = bleText(current);
  }

  function load(ble) {
    current = { ...DEFAULTS, ...(ble || {}) };
    edited = false;
    showSummary();
  }

  // ---- modal (the device dialog hides while it is open, like the OBD modal) ----

  $('btnBle').addEventListener('click', () => {
    $('bleError').textContent = '';
    $('bleEnabled').checked = current.enabled;
    $('blePeriod').value = current.period_s;
    cards = current.cards.map((c) => ({ ...c, days: [...c.days] }));
    renderCards();
    showFields();
    $('deviceModal').addEventListener('hidden.bs.modal', () => modal.show(), { once: true });
    deviceModal.hide();
  });
  $('bleModal').addEventListener('hidden.bs.modal', () => deviceModal.show());
  $('btnBleCancel').addEventListener('click', () => modal.hide());
  $('bleEnabled').addEventListener('change', showFields);

  $('btnBleAdd').addEventListener('click', async () => {
    readCards();
    // A new card: next person, same company namespace as the cards there are (server generates the id).
    const card = { name: `Card ${cards.length + 1}`, type: cards[0]?.type === 'ibeacon' ? 'ibeacon' : 'eddystone',
      id: '', role: cards.length ? 'passenger' : 'driver', days: [...ALL_DAYS], chance_pct: 100 };
    card.rssi = ROLES[card.role][1];
    try {
      card.id = (await api.ble.newId(card.type, cards)).id;
    } catch (err) {
      $('bleError').textContent = err.message;
    }
    cards.push(card);
    renderCards();
  });

  $('btnBleApply').addEventListener('click', async () => {
    $('bleError').textContent = '';
    readCards();
    try {
      // The server validates and normalizes the ids (lower case, Major/Minor decimal, ...).
      current = await api.ble.check({
        enabled: $('bleEnabled').checked, period_s: Number($('blePeriod').value), cards,
      });
    } catch (err) {
      $('bleError').textContent = err.message;
      return;
    }
    edited = true;
    showSummary();
    modal.hide();
  });

  function showFields() {
    $('bleFields').classList.toggle('opacity-50', !$('bleEnabled').checked);
  }

  function options(map, selected) {
    return Object.entries(map).map(([value, label]) => `<option value="${value}" ${value === selected ? 'selected' : ''}>
      ${esc(Array.isArray(label) ? label[0] : label)}</option>`).join('');
  }

  function renderCards() {
    const box = $('bleCards');
    if (!cards.length) {
      box.innerHTML = '<p class="small text-secondary ms-1">No cards yet.</p>';
      return;
    }
    box.innerHTML = cards.map((c, i) => `
      <div class="border rounded p-2 mb-2 ble-card" data-i="${i}">
        <div class="d-flex gap-2 mb-2">
          <input class="form-control form-control-sm" data-f="name" value="${esc(c.name)}" maxlength="40"
                 placeholder="Name" aria-label="Name">
          <select class="form-select form-select-sm" data-f="type" style="max-width: 8rem" aria-label="Type">
            ${options(TYPES, c.type)}</select>
          <button type="button" class="btn btn-sm btn-outline-danger" data-act="remove" title="Remove card">
            <i class="bi bi-trash"></i></button>
        </div>
        <div class="input-group input-group-sm mb-2">
          <input class="form-control mono" data-f="id" value="${esc(c.id)}" placeholder="${PLACEHOLDER[c.type]}"
                 aria-label="Card id">
          <button class="btn btn-outline-secondary" type="button" data-act="generate">
            <i class="bi bi-shuffle"></i> Generate</button>
        </div>
        <div class="d-flex flex-wrap gap-2 align-items-center">
          <select class="form-select form-select-sm" data-f="role" style="max-width: 11rem" aria-label="Role"
                  ${c.type === 'ibutton' ? 'disabled' : ''}>${options(ROLES, c.role)}</select>
          <div class="input-group input-group-sm" style="max-width: 9rem" title="Signal strength (RSSI)">
            <input type="number" class="form-control" data-f="rssi" value="${c.rssi}" min="-110" max="-30"
                   aria-label="Signal" ${c.type === 'ibutton' ? 'disabled' : ''}>
            <span class="input-group-text">dBm</span>
          </div>
          <div class="input-group input-group-sm" style="max-width: 8rem"
               title="Chance to ride along on its days (holidays, sick days)">
            <input type="number" class="form-control" data-f="chance_pct" value="${c.chance_pct}" min="0" max="100"
                   aria-label="Chance">
            <span class="input-group-text">%</span>
          </div>
          <div class="btn-group btn-group-sm" role="group" aria-label="Days">
            ${DAY_NAMES.map((d, n) => `
              <input type="checkbox" class="btn-check" id="bleDay${i}_${n}" data-day="${n}"
                     ${c.days.includes(n) ? 'checked' : ''} autocomplete="off">
              <label class="btn btn-outline-secondary px-1" for="bleDay${i}_${n}">${d}</label>`).join('')}
          </div>
        </div>
      </div>`).join('');
  }

  // Read the edited values back into `cards`.
  function readCards() {
    for (const el of $('bleCards').querySelectorAll('.ble-card')) {
      const c = cards[Number(el.dataset.i)];
      for (const input of el.querySelectorAll('[data-f]')) {
        const f = input.dataset.f;
        c[f] = ['rssi', 'chance_pct'].includes(f) ? Number(input.value) : input.value;
      }
      c.days = [...el.querySelectorAll('[data-day]')].filter((x) => x.checked).map((x) => Number(x.dataset.day));
    }
  }

  $('bleCards').addEventListener('change', (ev) => {
    const el = ev.target.closest('.ble-card');
    if (!el) return;
    const f = ev.target.dataset.f;
    if (f === 'role') {
      // Typical signal of the role (MB ID: driver clearly stronger, outside below -90 dBm).
      el.querySelector('[data-f="rssi"]').value = ROLES[ev.target.value][1];
    } else if (f === 'type') {
      readCards();
      cards[Number(el.dataset.i)].id = '';    // another format - generate or enter a new id
      renderCards();
    }
  });

  $('bleCards').addEventListener('click', async (ev) => {
    const btn = ev.target.closest('[data-act]');
    if (!btn) return;
    readCards();
    const i = Number(btn.closest('.ble-card').dataset.i);
    if (btn.dataset.act === 'remove') {
      cards.splice(i, 1);
    } else {
      try {
        cards[i].id = (await api.ble.newId(cards[i].type, cards.filter((_, n) => n !== i))).id;
      } catch (err) {
        $('bleError').textContent = err.message;
      }
    }
    renderCards();
  });

  return {
    load,
    reset: () => load(null),
    // null = not edited in this dialog -> the server keeps the stored values.
    value: () => (edited ? current : null),
  };
}
