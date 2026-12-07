from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import common
from .core import ahp, model
from .core.language import percent, tr
from .widgets import ComboBox

SCALE_WORDS = {9: "kesin üstün", 8: "çok güçlü ile kesin arası", 7: "çok güçlü derecede önemli",
               6: "güçlü ile çok güçlü arası", 5: "güçlü derecede önemli", 4: "orta ile güçlü arası",
               3: "orta derecede önemli", 2: "eşit ile orta arası"}


def short(text, limit=34):
    return text if len(text) <= limit else text[:limit - 1] + "…"


class PairCombo(ComboBox):
    def __init__(self, first, second, value=None):
        super().__init__()
        self.addItem(tr("Seçin..."), None)
        for v in ahp.SCALE:
            if v == 1:
                self.addItem(tr("1 · Eşit önemde"), v)
                continue
            level = int(round(v if v > 1 else 1 / v))
            name = first if v > 1 else second
            self.addItem(f"{level} · {short(name)}: {tr(SCALE_WORDS[level])}", v)
        self.set_value(value)

    def value(self):
        return self.currentData()

    def set_value(self, value):
        self.setCurrentIndex(0 if value is None else 1 + ahp.SCALE.index(ahp.nearest_scale(value)))


class AhpDialog(QDialog):
    def __init__(self, names, values=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("AHP ile ağırlık hesapla"))
        self.resize(820, 420 + 30 * min(len(names), 10))
        self.names = list(names)
        self.pairs = ahp.pairs(len(self.names))
        self.result = None
        self.suggestion = None
        values = values or [None] * len(self.pairs)

        root = QVBoxLayout(self)
        intro = QLabel(tr("Her satırda iki kriterden hangisinin sonuç için daha önemli olduğunu ve ne kadar "
                          "önemli olduğunu seçin. Ağırlıklar Saaty'nin 1-9 ölçeği ve özvektör yöntemiyle "
                          "hesaplanır."))
        intro.setWordWrap(True)
        root.addWidget(intro)

        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setColumnStretch(1, 1)
        self.combos = []
        self.labels = []
        for r, ((i, j), v) in enumerate(zip(self.pairs, values)):
            left = QLabel(f"{short(self.names[i])}  ↔  {short(self.names[j])}")
            left.setToolTip(f"{self.names[i]} ↔ {self.names[j]}")
            combo = PairCombo(self.names[i], self.names[j], v)
            combo.currentIndexChanged.connect(self.refresh)
            grid.addWidget(left, r, 0)
            grid.addWidget(combo, r, 1)
            self.labels.append(left)
            self.combos.append(combo)
        grid.setRowStretch(len(self.pairs), 1)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setWidget(holder)
        root.addWidget(self.area, 1)

        box = QGroupBox(tr("Sonuç"))
        v = QVBoxLayout(box)
        self.table = QTableWidget(len(self.names), len(self.names) + 1)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setVerticalHeaderLabels([short(n, 22) for n in self.names])
        self.table.setHorizontalHeaderLabels([short(n, 90 // len(self.names)) for n in self.names] + [tr("Ağırlık")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for i, name in enumerate(self.names):
            self.table.horizontalHeaderItem(i).setToolTip(name)
            self.table.verticalHeaderItem(i).setToolTip(name)
        self.table.verticalHeader().setDefaultSectionSize(26)
        rows = min(len(self.names), 7)
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height() + 26 * rows + 4)
        v.addWidget(self.table)
        self.state_label = QLabel()
        self.state_label.setWordWrap(True)
        v.addWidget(self.state_label)
        self.hint_row = QWidget()
        h = QHBoxLayout(self.hint_row)
        h.setContentsMargins(0, 0, 0, 0)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.show_button = QPushButton(tr("Satırı göster"))
        self.show_button.clicked.connect(self.show_suggestion)
        h.addWidget(self.hint, 1)
        h.addWidget(self.show_button)
        v.addWidget(self.hint_row)
        root.addWidget(box)

        buttons = QHBoxLayout()
        self.clear_button = QPushButton(tr("Seçimleri temizle"))
        self.clear_button.clicked.connect(self.clear)
        self.cancel_button = QPushButton(tr("Vazgeç"))
        self.cancel_button.clicked.connect(self.reject)
        self.apply_button = QPushButton(tr("Ağırlıkları uygula"))
        self.apply_button.setDefault(True)
        self.apply_button.clicked.connect(self.apply)
        buttons.addWidget(self.clear_button)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.apply_button)
        root.addLayout(buttons)
        self.refresh()

    def values(self):
        return [c.value() for c in self.combos]

    def clear(self):
        for c in self.combos:
            c.set_value(None)

    def refresh(self, *_):
        values = self.values()
        done = sum(v is not None for v in values)
        complete = done == len(values)
        n = len(self.names)
        self.result = ahp.solve(n, values) if complete else None
        cells = {(i, i): "1" for i in range(n)}
        for (i, j), v in zip(self.pairs, values):
            cells[i, j] = ahp.scale_text(v) if v else ""
            cells[j, i] = ahp.scale_text(1 / v) if v else ""
        shares = ahp.percentages(self.result.weights) if self.result else None
        for i in range(n):
            cells[i, n] = percent(model.format_number(shares[i])) if shares else ""
            for j in range(n + 1):
                item = QTableWidgetItem(cells[i, j])
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(i, j, item)
        self.apply_button.setEnabled(complete)
        self.suggestion = None
        if not complete:
            self.state_label.setText(tr("{d} / {t} karşılaştırma yapıldı.").format(d=done, t=len(values)))
        elif n == 2:
            self.state_label.setText(tr("İki kriterde tek karşılaştırma vardır, tutarsızlık oluşmaz."))
        else:
            r = self.result
            ok = r.consistent
            color = common.state_color(self, "ok" if ok else "warning")
            verdict = tr("tutarlı") if ok else tr("0,10 sınırının üzerinde, karşılaştırmaları gözden geçirin")
            self.state_label.setText(
                f"<b style='color:{color}'>" + tr("Tutarlılık oranı (CR): {c}, {v}").format(
                    c=model.format_number(r.cr, 3), v=verdict) + "</b><br>" +
                f"λmax = {model.format_number(r.lambda_max, 3)}, CI = {model.format_number(r.ci, 4)}, "
                f"RI = {model.format_number(r.ri, 4)}")
            if not ok:
                self.suggestion = ahp.best_revision(r)
        if self.suggestion:
            i, j, v = self.suggestion
            combo = self.combos[self.pairs.index((i, j))]
            self.hint.setText(tr("Tek başına tutarlılığı en çok düzeltecek satır: {a} ↔ {b}. Diğer seçimlerle en "
                                 "uyumlu değer: {t}. Yalnızca görüşünüze uyuyorsa değiştirin.").format(
                a=self.names[i], b=self.names[j], t=combo.itemText(1 + ahp.SCALE.index(v))))
        self.hint_row.setVisible(self.suggestion is not None)

    def show_suggestion(self):
        if self.suggestion:
            combo = self.combos[self.pairs.index(self.suggestion[:2])]
            self.area.ensureWidgetVisible(combo)
            combo.setFocus()

    def apply(self):
        if self.result is None:
            return
        if not self.result.consistent:
            answer = QMessageBox.question(
                self, tr("GeoRehber Risk & Uygunluk"),
                tr("Tutarlılık oranı {c}. Kabul edilen sınır 0,10. Ağırlıklar yine de uygulansın mı?").format(
                    c=model.format_number(self.result.cr, 3)))
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.accept()
