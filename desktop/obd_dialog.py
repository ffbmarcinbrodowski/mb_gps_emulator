"""
OBD settings of a device (see core/obd.py): codec, VIN, mileage, service, fuel, fault codes.
ObdWidget is the "OBD" tab of the device dialog. Only edited settings are saved: a running
device keeps counting its mileage, and an old copy from the dialog must not turn it back.
"""
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from core import services

DEFAULTS = {"enabled": False, "vin": "", "odometer_km": 50000, "service_km": 15000,
            "fuel_pct": 70, "tank_l": 55, "dtcs": [], "weak_battery": False}


class ObdWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.edited = False
        self.needs_extended = False      # BLE cards are on: Codec 8 Extended is required as well
        self._loading = False

        intro = QLabel("OBD values are sent with Codec 8 Extended and change with the drive "
                       "(mileage, fuel, coolant, RPM). In Traccar set the device model to <b>FMB003</b>.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #666;")

        self.enabled = QCheckBox("Send OBD data")
        self.codec = QComboBox()
        self.codec.addItem("Codec 8", "8")
        self.codec.addItem("Codec 8 Extended", "8E")
        self.vin = QLineEdit()
        self.vin.setMaxLength(17)
        vin_btn = QPushButton("Generate")
        vin_btn.clicked.connect(lambda: self.vin.setText(services.new_vin()))
        vin_row = QHBoxLayout()
        vin_row.addWidget(self.vin, 1)
        vin_row.addWidget(vin_btn)
        self.odometer = self._spin(0, 2_000_000, " km")
        self.service = self._spin(0, 100_000, " km")
        self.fuel = self._spin(0, 100, " %")
        self.tank = self._spin(20, 200, " l")
        fuel_row = QHBoxLayout()
        fuel_row.addWidget(self.fuel)
        fuel_row.addWidget(QLabel("of"))
        fuel_row.addWidget(self.tank)
        self.dtcs = QLineEdit()
        self.dtcs.setPlaceholderText("none, e.g. P0420, P0171")
        self.weak_battery = QCheckBox("Weak battery (low voltage while parked)")

        self.fields = QWidget()
        fields = QFormLayout(self.fields)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.addRow("VIN", vin_row)
        fields.addRow("Mileage", self.odometer)
        fields.addRow("Service in", self.service)
        fields.addRow("Fuel", fuel_row)
        fields.addRow("Fault codes", self.dtcs)
        fields.addRow("", self.weak_battery)
        top = QFormLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addRow(self.enabled)
        top.addRow("Codec", self.codec)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(top)
        layout.addWidget(self.fields)
        layout.addStretch()

        for signal in (self.enabled.toggled, self.codec.currentIndexChanged, self.vin.textChanged,
                       self.odometer.valueChanged, self.service.valueChanged, self.fuel.valueChanged,
                       self.tank.valueChanged, self.dtcs.textChanged, self.weak_battery.toggled):
            signal.connect(self._changed)
        self.load(None, "8")

    @staticmethod
    def _spin(minimum, maximum, suffix):
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setSuffix(suffix)
        spin.setGroupSeparatorShown(True)
        return spin

    def _changed(self, *_):
        if not self._loading:
            self.edited = True
        self._show_fields()

    def _show_fields(self):
        enabled = self.enabled.isChecked()
        self.fields.setEnabled(enabled)
        # OBD (ids above 255, VIN, fault codes) and beacons need Codec 8 Extended.
        if enabled or self.needs_extended:
            self.codec.blockSignals(True)
            self.codec.setCurrentIndex(1)
            self.codec.blockSignals(False)
        self.codec.setEnabled(not (enabled or self.needs_extended))

    def load(self, obd, codec):
        o = {**DEFAULTS, **(obd or {})}
        self._loading = True
        self.enabled.setChecked(o["enabled"])
        self.codec.setCurrentIndex(1 if codec == "8E" else 0)
        self.vin.setText(o["vin"] or "")
        self.odometer.setValue(round(o["odometer_km"]))
        self.service.setValue(round(o["service_km"]))
        self.fuel.setValue(round(o["fuel_pct"]))
        self.tank.setValue(round(o["tank_l"]))
        self.dtcs.setText(", ".join(o["dtcs"]))
        self.weak_battery.setChecked(o["weak_battery"])
        self._loading = False
        self.edited = False
        self._show_fields()

    def require_extended(self, on):
        """Called by the BLE tab: beacons need Codec 8 Extended too."""
        self.needs_extended = on
        self._show_fields()

    def is_on(self):
        return self.enabled.isChecked()

    def value(self):
        """The settings to save, or None when they were not edited (the stored values are kept)."""
        if not self.edited:
            return None
        return {
            "enabled": self.enabled.isChecked(),
            "codec": self.codec.currentData(),
            "vin": self.vin.text(),
            "odometer_km": self.odometer.value(),
            "service_km": self.service.value(),
            "fuel_pct": self.fuel.value(),
            "tank_l": self.tank.value(),
            "dtcs": self.dtcs.text(),
            "weak_battery": self.weak_battery.isChecked(),
        }
