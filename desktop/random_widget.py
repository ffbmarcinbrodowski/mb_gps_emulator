"""
Random events of a device (see core/incidents.py): sick days, traffic jams, accidents.
RandomWidget is the "Random" tab of the device dialog, with the log of what really happened.
"""
from html import escape

from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QVBoxLayout, QWidget

from core import incidents

EVENTS = [
    ("sickness", "Driver sick", "Stays parked for 1–5 days (only with a scenario)."),
    ("jam", "Traffic jam", "Stop-and-go for 0.5–3 km, mostly Mo–Fr 7–9 and 16–18 h."),
    ("accident", "Accident", "Harsh braking, crash event, 30–90 min standing, then it drives on."),
]
# The same numbers as FREQUENCIES in core/incidents.py.
FREQUENCIES = [
    ("rare", "Rare", "Sick about once a year, an accident every 3 years, a jam on 5 % of the rush-hour drives."),
    ("normal", "Normal", "Sick 2–3 times a year, an accident once a year, a jam on 15 % of the rush-hour drives."),
    ("often", "Often (for tests)", "Sick and an accident about once a month, a jam on 45 % of the rush-hour drives."),
]


def _hint(text=""):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: #666; font-size: 11px;")
    return label


class RandomWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        intro = QLabel("Now and then something gets in the way of the scenario. Needs realistic driving.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #666;")
        self.enabled = QCheckBox("Random events")

        self.fields = QWidget()
        fields = QVBoxLayout(self.fields)
        fields.setContentsMargins(0, 0, 0, 0)
        self.boxes = {}
        for kind, label, hint in EVENTS:
            self.boxes[kind] = QCheckBox(label)
            fields.addWidget(self.boxes[kind])
            fields.addWidget(_hint(hint))
        self.frequency = QComboBox()
        for value, label, _rates in FREQUENCIES:
            self.frequency.addItem(label, value)
        row = QFormLayout()
        row.addRow("How often", self.frequency)
        fields.addLayout(row)
        self.rates = _hint()
        fields.addWidget(self.rates)

        self.log = QLabel()
        self.log.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (intro, self.enabled, self.fields, self.log):
            layout.addWidget(widget)
        layout.addStretch()

        self.enabled.toggled.connect(self.fields.setEnabled)
        self.frequency.currentIndexChanged.connect(lambda i: self.rates.setText(FREQUENCIES[i][2]))
        self.load(None)

    def load(self, settings):
        s = {**incidents.DEFAULTS, **(settings or {})}
        self.enabled.setChecked(s["enabled"])
        self.fields.setEnabled(s["enabled"])
        for kind, box in self.boxes.items():
            box.setChecked(s[kind])
        index = self.frequency.findData(s["frequency"])
        self.frequency.setCurrentIndex(index)
        self.rates.setText(FREQUENCIES[index][2])
        self.log.clear()

    def value(self):
        return {"enabled": self.enabled.isChecked(), "frequency": self.frequency.currentData(),
                **{kind: box.isChecked() for kind, box in self.boxes.items()}}

    def show_log(self, log):
        """log: models.list_incidents()."""
        if not log:
            self.log.setText("<span style='color:#666'>Nothing happened yet.</span>")
            return
        lines = ["<span style='color:#666'>What happened so far:</span>"]
        lines += [f"{i['when']} &nbsp; {i['label']} <span style='color:#666'>· {escape(i['detail'])}"
                  f"{' · history' if i['source'] == 'history' else ''}</span>" for i in log]
        self.log.setText("<br>".join(lines))
