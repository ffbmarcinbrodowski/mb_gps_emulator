"""
BLE driver cards of a device (see core/ble.py): beacon cards (Eddystone / iBeacon, IO 385) and
iButton keys (IO 78). BleWidget is the "BLE" tab of the device dialog; only edited settings are
saved (validated by services.parse_ble when the device is saved).
"""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QToolButton,
    QVBoxLayout, QWidget,
)

from core import ble, services

TYPES = [("eddystone", "Eddystone"), ("ibeacon", "iBeacon"), ("ibutton", "iButton")]
ROLES = [("driver", "Driver"), ("passenger", "Passenger"), ("outside", "Outside the vehicle")]
PLACEHOLDER = {"eddystone": "Namespace:Instance (20 + 12 hex)", "ibeacon": "UUID:Major:Minor",
               "ibutton": "16 hex digits (driverUniqueId)"}
DAY_NAMES = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]


class CardRow(QFrame):
    """One card: name, type, id (+ Generate), role, signal, chance, days."""
    changed = Signal()

    def __init__(self, panel, card):
        super().__init__()
        self.panel = panel
        self.setFrameShape(QFrame.StyledPanel)

        self.name = QLineEdit(card["name"])
        self.name.setMaxLength(40)
        self.name.setPlaceholderText("Name")
        self.type = self._combo(TYPES, card["type"])
        remove = QToolButton()
        remove.setText("✕")
        remove.setToolTip("Remove card")
        remove.clicked.connect(lambda: panel.remove_row(self))
        self.id = QLineEdit(card["id"])
        generate = QPushButton("Generate")
        generate.clicked.connect(self._generate)
        self.role = self._combo(ROLES, card["role"])
        self.rssi = QSpinBox()
        self.rssi.setRange(-110, -30)
        self.rssi.setSuffix(" dBm")
        self.rssi.setValue(card["rssi"])
        self.rssi.setToolTip("Signal strength (RSSI)")
        self.chance = QSpinBox()
        self.chance.setRange(0, 100)
        self.chance.setSuffix(" %")
        self.chance.setValue(card["chance_pct"])
        self.chance.setToolTip("Chance to ride along on its days (holidays, sick days)")
        self.days = []
        for n, day in enumerate(DAY_NAMES):
            box = QCheckBox(day)
            box.setChecked(n in card["days"])
            self.days.append(box)

        top = QHBoxLayout()
        top.addWidget(self.name, 1)
        top.addWidget(self.type)
        top.addWidget(remove)
        id_row = QHBoxLayout()
        id_row.addWidget(self.id, 1)
        id_row.addWidget(generate)
        signal_row = QHBoxLayout()
        signal_row.addWidget(self.role)
        signal_row.addWidget(self.rssi)
        signal_row.addWidget(self.chance)
        signal_row.addStretch()
        # The days get a line of their own - 7 check boxes next to the rest would not fit.
        days_row = QHBoxLayout()
        days_row.addWidget(QLabel("Days"))
        for box in self.days:
            days_row.addWidget(box)
        days_row.addStretch()
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(id_row)
        layout.addLayout(signal_row)
        layout.addLayout(days_row)

        self.type.currentIndexChanged.connect(self._type_changed)
        self.role.currentIndexChanged.connect(
            lambda: self.rssi.setValue(ble.ROLES[self.role.currentData()]))   # typical signal of the role
        for signal in (self.name.textChanged, self.id.textChanged, self.role.currentIndexChanged,
                       self.rssi.valueChanged, self.chance.valueChanged, *(b.toggled for b in self.days)):
            signal.connect(lambda *_: self.changed.emit())
        self._show_type()

    @staticmethod
    def _combo(items, selected):
        combo = QComboBox()
        for value, label in items:
            combo.addItem(label, value)
        combo.setCurrentIndex(max(0, combo.findData(selected)))
        return combo

    def _show_type(self):
        card_type = self.type.currentData()
        self.id.setPlaceholderText(PLACEHOLDER[card_type])
        # An iButton has no signal strength: it is the key of the driver.
        self.role.setEnabled(card_type != "ibutton")
        self.rssi.setEnabled(card_type != "ibutton")

    def _type_changed(self):
        self.id.clear()         # another format - generate or enter a new id
        self._show_type()
        self.changed.emit()

    def _generate(self):
        others = [r.card() for r in self.panel.rows if r is not self]
        self.id.setText(services.new_ble_card_id(self.type.currentData(), others))

    def card(self):
        return {"name": self.name.text(), "type": self.type.currentData(), "id": self.id.text(),
                "role": self.role.currentData(), "rssi": self.rssi.value(), "chance_pct": self.chance.value(),
                "days": [n for n, box in enumerate(self.days) if box.isChecked()]}


class BleWidget(QWidget):
    enabled_changed = Signal(bool)     # beacons need Codec 8 Extended (the OBD tab follows)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []
        self.edited = False

        intro = QLabel("Driver cards in the vehicle: beacons (Eddystone / iBeacon, IO 385 → Traccar <i>beacon1…</i>) "
                       "or an iButton key (IO 78 → <i>driverUniqueId</i>). They ride along from ignition on to off; "
                       "the strongest signal is the driver. Needs Codec 8 Extended.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #666;")

        self.enabled = QCheckBox("Send BLE cards")
        self.enabled.toggled.connect(self._enabled_toggled)
        self.period = QSpinBox()
        self.period.setRange(5, 600)
        self.period.setSuffix(" s")
        self.period.setToolTip('"Record Period on Move" of the beacon list (recommended 30 s)')
        self.period.valueChanged.connect(self._mark_edited)
        period_row = QHBoxLayout()
        period_row.addWidget(QLabel("Beacon scan every"))
        period_row.addWidget(self.period)
        period_row.addStretch()

        self.cards_box = QVBoxLayout()
        add_btn = QPushButton("Add card")
        add_btn.clicked.connect(self._add_card)
        add_row = QHBoxLayout()
        add_row.addWidget(add_btn)
        add_row.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.enabled)
        layout.addLayout(period_row)
        layout.addLayout(self.cards_box)
        layout.addLayout(add_row)
        layout.addStretch()
        self.load(None)

    def load(self, ble_settings):
        b = ble_settings or {"enabled": False, "period_s": ble.DEFAULT_PERIOD_S, "cards": []}
        for row in list(self.rows):
            self._drop(row)
        self.enabled.setChecked(b["enabled"])
        self.period.setValue(b["period_s"])
        for card in b["cards"]:
            self._add_row(card)
        self.edited = False
        self.enabled_changed.emit(b["enabled"])

    def _mark_edited(self, *_):
        self.edited = True

    def _enabled_toggled(self, on):
        self.edited = True
        self.enabled_changed.emit(on)

    def _add_row(self, card):
        row = CardRow(self, card)
        row.changed.connect(self._mark_edited)
        self.rows.append(row)
        self.cards_box.addWidget(row)

    def _add_card(self):
        cards = [r.card() for r in self.rows]
        card_type = "ibeacon" if cards and cards[0]["type"] == "ibeacon" else "eddystone"
        role = "passenger" if cards else "driver"
        self._add_row({"name": f"Card {len(cards) + 1}", "type": card_type,
                       "id": services.new_ble_card_id(card_type, cards), "role": role, "rssi": ble.ROLES[role],
                       "chance_pct": 100, "days": list(range(7))})
        self.edited = True

    def _drop(self, row):
        self.rows.remove(row)
        row.setParent(None)
        row.deleteLater()

    def remove_row(self, row):
        self._drop(row)
        self.edited = True

    def is_on(self):
        return self.enabled.isChecked()

    def value(self):
        """The settings to save, or None when they were not edited (the stored values are kept)."""
        if not self.edited:
            return None
        return {"enabled": self.enabled.isChecked(), "period_s": self.period.value(),
                "cards": [r.card() for r in self.rows]}
