// OBD settings of a device (see core/obd.py), edited in the "OBD" tab of the device dialog.
// Only edited settings are sent: a running device keeps updating its mileage meanwhile, and an
// old copy from the dialog must not turn it back. The server validates them when the device is saved.

import { api } from './api.js';

const $ = (id) => document.getElementById(id);
const DEFAULTS = {
  enabled: false, codec: '8', vin: '', odometer_km: 50000, service_km: 15000,
  fuel_pct: 70, tank_l: 55, dtcs: [], weak_battery: false,
};

export function initObdForm() {
  let edited = false;
  let needsExtended = false;     // BLE cards are on: Codec 8 Extended is required as well

  $('paneObd').addEventListener('input', () => { edited = true; });
  $('paneObd').addEventListener('change', () => { edited = true; showFields(); });

  $('btnGenerateVin').addEventListener('click', async () => {
    $('obdError').textContent = '';
    try {
      $('obdVin').value = (await api.devices.newVin()).vin;
      edited = true;
    } catch (err) {
      $('obdError').textContent = err.message;
    }
  });

  function showFields() {
    const enabled = $('obdEnabled').checked;
    $('obdFields').classList.toggle('opacity-50', !enabled);
    // OBD (ids above 255, VIN, fault codes) and beacons need Codec 8 Extended.
    if (enabled || needsExtended) $('obdCodec').value = '8E';
    $('obdCodec').disabled = enabled || needsExtended;
    $('tabStateObd').classList.toggle('d-none', !enabled);
  }

  function load(obd, codec) {
    const o = { ...DEFAULTS, ...(obd || {}) };
    $('obdError').textContent = '';
    $('obdEnabled').checked = o.enabled;
    $('obdCodec').value = codec || '8';
    $('obdVin').value = o.vin || '';
    $('obdOdometer').value = Math.round(o.odometer_km);
    $('obdService').value = Math.round(o.service_km);
    $('obdFuel').value = Math.round(o.fuel_pct);
    $('obdTank').value = Math.round(o.tank_l);
    $('obdDtcs').value = o.dtcs.join(', ');
    $('obdWeakBattery').checked = o.weak_battery;
    edited = false;
    showFields();
  }

  function value() {
    if (!edited) return null;      // not edited -> the server keeps the stored values
    return {
      enabled: $('obdEnabled').checked,
      codec: $('obdCodec').value,
      vin: $('obdVin').value,
      odometer_km: Number($('obdOdometer').value),
      service_km: Number($('obdService').value),
      fuel_pct: Number($('obdFuel').value),
      tank_l: Number($('obdTank').value),
      dtcs: $('obdDtcs').value,
      weak_battery: $('obdWeakBattery').checked,
    };
  }

  return {
    load,
    value,
    reset: () => load(null, '8'),
    // Called by the BLE tab: beacons need Codec 8 Extended too.
    requireExtended: (on) => { needsExtended = on; showFields(); },
  };
}
