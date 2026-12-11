"""
BLE driver cards of a device (see core/ble.py): beacon cards (Eddystone / iBeacon, IO 385) and
iButton keys (IO 78). Edited in its own window like the OBD settings; the device dialog keeps
the result until the device is saved.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from core import ble, services

TYPES = [("eddystone", "Eddystone"), ("ibeacon", "iBeacon"), ("ibutton", "iButton")]
ROLES = [("driver", "Driver"), ("passenger", "Passenger"), ("outside", "Outside the vehicle")]
PLACEHOLDER = {"eddystone": "Namespace:Instance (20 + 12 hex)", "ibeacon": "UUID:Major:Minor",
               "ibutton": "16 hex digits (driverUniqueId)"}
DAY_NAMES = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]


def summary(ble_settings):
    """One-line description, e.g. 'On · 2 cards (Anna, Ben) · scan every 30 s'."""
    cards = (ble_settings or {}).get("cards") or []
    count = f"{len(cards)} card{'' if len(cards) == 1 else 's'}"
    if not ble_settings or not ble_settings["enabled"]:
        return f"Off · {count}" if cards else "Off"
    return f"On · {count} ({', '.join(c['name'] for c in cards)}) · scan every {ble_settings['period_s']} s"


class CardRow(QFrame):
    """One card: name, type, id (+ Generate), role, signal, chance, days."""

    def __init__(self, dialog, card):
        super().__init__()
        self.dialog = dialog
        self.setFrameShape(QFrame.StyledPanel)

        self.name = QLineEdit(card["name"])
        self.name.setMaxLength(40)
        self.name.setPlaceholderText("Name")
        self.type = self._combo(TYPES, card["type"])
        remove = QToolButton()
        remove.setText("✕")
        remove.setToolTip("Remove card")
        remove.clicked.connect(lambda: dialog.remove_row(self))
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

    def _generate(self):
        others = [r.card() for r in self.dialog.rows if r is not self]
        self.id.setText(services.new_ble_card_id(self.type.currentData(), others))

    def card(self):
        return {"name": self.name.text(), "type": self.type.currentData(), "id": self.id.text(),
                "role": self.role.currentData(), "rssi": self.rssi.value(), "chance_pct": self.chance.value(),
                "days": [n for n, box in enumerate(self.days) if box.isChecked()]}


class BleDialog(QDialog):
    def __init__(self, parent, ble_settings):
        super().__init__(parent)
        self.setWindowTitle("BLE cards (driver identification)")
        self.resize(720, 560)
        self.ble = ble_settings
        b = ble_settings or {"enabled": False, "period_s": ble.DEFAULT_PERIOD_S, "cards": []}
        self.rows = []

        intro = QLabel("Beacon cards (Eddystone / iBeacon) the tracker's beacon list sees in the vehicle - IO 385, "
                       "sent with Codec 8 Extended, in Traccar <i>beacon1…</i> - or an iButton key (IO 78, in "
                       "Traccar <i>driverUniqueId</i>). Cards get in when the ignition is switched on and get out "
                       "when it is switched off; the strongest signal is the driver.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #666;")

        self.enabled = QCheckBox("Send BLE cards")
        self.enabled.setChecked(b["enabled"])
        self.period = QSpinBox()
        self.period.setRange(5, 600)
        self.period.setSuffix(" s")
        self.period.setValue(b["period_s"])
        self.period.setToolTip('"Record Period on Move" of the beacon list (recommended 30 s)')
        period_row = QHBoxLayout()
        period_row.addWidget(QLabel("Beacon scan every"))
        period_row.addWidget(self.period)
        period_row.addStretch()

        self.cards_box = QVBoxLayout()
        self.cards_box.addStretch()
        holder = QWidget()
        holder.setLayout(self.cards_box)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(holder)
        add_btn = QPushButton("Add card")
        add_btn.clicked.connect(self._add_card)
        add_row = QHBoxLayout()
        add_row.addWidget(add_btn)
        add_row.addStretch()

        self.error = QLabel()
        self.error.setStyleSheet("color: #c0392b;")
        self.error.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Apply).clicked.connect(self._apply)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.enabled)
        layout.addLayout(period_row)
        layout.addWidget(scroll, 1)
        layout.addLayout(add_row)
        layout.addWidget(self.error)
        layout.addWidget(buttons)

        for card in b["cards"]:
            self._add_row(card)

    def _add_row(self, card):
        row = CardRow(self, card)
        self.rows.append(row)
        self.cards_box.insertWidget(self.cards_box.count() - 1, row)    # before the stretch

    def _add_card(self):
        cards = [r.card() for r in self.rows]
        card_type = "ibeacon" if cards and cards[0]["type"] == "ibeacon" else "eddystone"
        role = "passenger" if cards else "driver"
        self._add_row({"name": f"Card {len(cards) + 1}", "type": card_type,
                       "id": services.new_ble_card_id(card_type, cards), "role": role, "rssi": ble.ROLES[role],
                       "chance_pct": 100, "days": list(range(7))})

    def remove_row(self, row):
        self.rows.remove(row)
        row.setParent(None)
        row.deleteLater()

    def _apply(self):
        try:
            self.ble = services.parse_ble({"enabled": self.enabled.isChecked(), "period_s": self.period.value(),
                                           "cards": [r.card() for r in self.rows]})
        except services.ServiceError as err:
            self.error.setText(err.message)
            return
        self.accept()
