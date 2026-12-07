import os

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsProject,
    QgsRasterLayer,
    QgsSettings,
    QgsVectorLayer,
)
from qgis.gui import (
    QgsFileWidget,
    QgsMapLayerComboBox,
    QgsProjectionSelectionWidget,
    QgsRasterBandComboBox,
)
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import common
from .ahp_dialog import AhpDialog
from .core import ahp, model
from .core import settings as S
from .core.language import percent, tr
from .runner import UserError, aoi_geometry, default_crs, finest_resolution, raster_path
from .stats import StatsTask, compute_breaks
from .widgets import ComboBox, IntSpin, NumberSpin, show_percent

SETTINGS_KEY = "georehber/risk_suitability/"

METHOD_NAMES = [(model.JENKS, "Doğal kırılmalar (Jenks)"), (model.QUANTILE, "Quantile (eşit sayıda)"),
                (model.EQUAL, "Eşit aralık")]
STEP_TITLES = ["Kriterler", "Çalışma alanı ve ayarlar", "Sınıflar ve puanlar", "Ağırlıklar", "Özet"]


def scroll_wrap(widget):
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setWidget(widget)
    return sa


def layer_key(layer, band):
    path = layer.dataProvider().dataSourceUri().split("|")[0] if layer is not None else ""
    return (path, int(band))


class CriterionRow(QWidget):
    def __init__(self, on_remove, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.layer_combo = QgsMapLayerComboBox()
        self.layer_combo.setFilters(Qgis.LayerFilter.RasterLayer)
        self.layer_combo.setAllowEmptyLayer(True)
        self.layer_combo.setLayer(None)
        self.band_combo = QgsRasterBandComboBox()
        self.band_combo.setMinimumWidth(110)
        self.remove_button = QToolButton()
        self.remove_button.setText("✕")
        self.remove_button.setToolTip(tr("Kriteri kaldır"))
        self.remove_button.clicked.connect(lambda: on_remove(self))
        h.addWidget(self.layer_combo, 1)
        h.addWidget(self.band_combo)
        h.addWidget(self.remove_button)
        self.layer_combo.layerChanged.connect(self.band_combo.setLayer)

    def layer(self):
        lyr = self.layer_combo.currentLayer()
        return lyr if isinstance(lyr, QgsRasterLayer) else None

    def band(self):
        b = self.band_combo.currentBand()
        return b if b and b > 0 else 1


class ClassPanel(QGroupBox):
    def __init__(self, dialog, layer, band, stats, preset=None):
        super().__init__(layer.name() if band == 1 else tr("{n} (bant {b})").format(n=layer.name(), b=band))
        self.dialog = dialog
        self.layer = layer
        self.band = band
        self.st = stats
        self.inner = []
        self.score_spins = []
        self._building = False
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        self.kind_combo = ComboBox()
        self.kind_combo.addItem(tr("Sürekli"), model.CONTINUOUS)
        self.kind_combo.addItem(tr("Kategorik"), model.CATEGORICAL)
        self.method_combo = ComboBox()
        for key, name in METHOD_NAMES:
            self.method_combo.addItem(tr(name), key)
        self.n_spin = IntSpin()
        self.n_spin.setRange(model.MIN_CLASSES, model.MAX_CLASSES)
        self.n_spin.setValue(5)
        self.reverse_button = QPushButton(tr("Puanları ters çevir"))
        self.reverse_button.setAutoDefault(False)
        top.addWidget(QLabel(tr("Tür:")))
        top.addWidget(self.kind_combo)
        self.method_label = QLabel(tr("Yöntem:"))
        top.addWidget(self.method_label)
        top.addWidget(self.method_combo)
        self.n_label = QLabel(tr("Sınıf:"))
        top.addWidget(self.n_label)
        top.addWidget(self.n_spin)
        top.addStretch(1)
        top.addWidget(self.reverse_button)
        v.addLayout(top)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setEnabled(False)
        v.addWidget(self.info)
        self.table = QTableWidget()
        self.table.verticalHeader().setVisible(False)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        v.addWidget(self.table)
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet(f"color:{common.state_color(self, 'error')}")
        self.warn.setVisible(False)
        v.addWidget(self.warn)

        if preset:
            self._apply_preset(preset)
        elif stats.labels and stats.can_be_categorical:
            self.kind_combo.setCurrentIndex(1)
        self.kind_combo.currentIndexChanged.connect(self._kind_changed)
        self.method_combo.currentIndexChanged.connect(self.recompute)
        self.n_spin.valueChanged.connect(self.recompute)
        self.reverse_button.clicked.connect(self.reverse)
        self.table.itemChanged.connect(self._item_changed)
        if preset and self.kind() == preset["kind"]:
            self._build_table(preset.get("scores"), preset.get("categories"))
        else:
            self._kind_changed()

    def key(self):
        return layer_key(self.layer, self.band)

    def kind(self):
        return self.kind_combo.currentData()

    def _apply_preset(self, p):
        self.kind_combo.setCurrentIndex(1 if p["kind"] == model.CATEGORICAL else 0)
        if p["kind"] == model.CATEGORICAL and not self.st.can_be_categorical:
            self.kind_combo.setCurrentIndex(0)
            return
        i = self.method_combo.findData(p.get("method", model.JENKS))
        self.method_combo.setCurrentIndex(max(i, 0))
        self.n_spin.blockSignals(True)
        self.n_spin.setValue(max(model.MIN_CLASSES, min(model.MAX_CLASSES, int(p.get("classes", 5)))))
        self.n_spin.blockSignals(False)
        if p["kind"] == model.CONTINUOUS:
            self.inner = list(p.get("breaks", []))

    def _kind_changed(self):
        if self.kind() == model.CATEGORICAL and not self.st.can_be_categorical:
            self.kind_combo.blockSignals(True)
            self.kind_combo.setCurrentIndex(0)
            self.kind_combo.blockSignals(False)
            self.warn.setText(tr("Bu raster kategorik olarak kullanılamaz: {n}'den fazla farklı değer "
                                 "veya ondalıklı değerler içeriyor.").format(n=model.MAX_CATEGORIES))
            self.warn.setVisible(True)
        else:
            self.warn.setVisible(False)
        self.recompute()

    def recompute(self):
        if self.kind() == model.CONTINUOUS:
            self.inner = compute_breaks(self.st, self.method_combo.currentData(), self.n_spin.value())
        self._build_table()

    def _score_range(self):
        return self.dialog.score_min.value(), self.dialog.score_max.value()

    def _make_spin(self, value):
        lo, hi = self._score_range()
        s = NumberSpin()
        s.setDecimals(2)
        s.setRange(lo, hi)
        s.setSingleStep(0.5)
        s.setValue(value)
        s.setFrame(False)
        return s

    def _build_table(self, scores=None, categories=None):
        self._building = True
        cont = self.kind() == model.CONTINUOUS
        for w in (self.method_label, self.method_combo, self.n_label, self.n_spin):
            w.setVisible(cont)
        lo, hi = self._score_range()
        t = self.table
        t.clear()
        self.score_spins = []
        if cont:
            n = len(self.inner) + 1
            t.setColumnCount(3)
            t.setHorizontalHeaderLabels([tr("Alt sınır"), tr("Üst sınır"), tr("Puan")])
            t.setRowCount(n)
            sc = scores if scores and len(scores) == n else model.default_scores(n, lo, hi)
            for i in range(n):
                low = self.st.vmin if i == 0 else self.inner[i - 1]
                up = self.st.vmax if i == n - 1 else self.inner[i]
                a = QTableWidgetItem(model.format_number(low, 4, False))
                a.setFlags(Qt.ItemFlag.ItemIsEnabled)
                b = QTableWidgetItem(model.format_number(up, 4, False))
                if i == n - 1:
                    b.setFlags(Qt.ItemFlag.ItemIsEnabled)
                t.setItem(i, 0, a)
                t.setItem(i, 1, b)
                spin = self._make_spin(sc[i])
                t.setCellWidget(i, 2, spin)
                self.score_spins.append(spin)
            self.info.setText(tr("Değer aralığı {a} – {b}. İlk sınıf en düşük, son sınıf en yüksek "
                                 "değerleri de kapsar. Üst sınırlar düzenlenebilir.")
                              .format(a=model.format_number(self.st.vmin, 4),
                                      b=model.format_number(self.st.vmax, 4)) + self._category_hint())
        else:
            codes = self.st.categories or []
            t.setColumnCount(3)
            t.setHorizontalHeaderLabels([tr("Kod"), tr("Sınıf adı"), tr("Puan")])
            t.setRowCount(len(codes))
            defaults = model.default_scores(len(codes), lo, hi) if len(codes) > 1 else [hi]
            for i, code in enumerate(codes):
                a = QTableWidgetItem(model.format_number(code))
                a.setFlags(Qt.ItemFlag.ItemIsEnabled)
                b = QTableWidgetItem(self.st.labels.get(code, ""))
                b.setFlags(Qt.ItemFlag.ItemIsEnabled)
                t.setItem(i, 0, a)
                t.setItem(i, 1, b)
                val = categories.get(code, defaults[i]) if categories else defaults[i]
                spin = self._make_spin(val)
                t.setCellWidget(i, 2, spin)
                self.score_spins.append(spin)
            self.info.setText(tr("{n} farklı kod bulundu. Yalnızca NoData değeri hariç tutulur.")
                              .format(n=len(codes)))
        hh = t.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        t.resizeRowsToContents()
        height = hh.height() + sum(t.rowHeight(i) for i in range(t.rowCount())) + 4
        t.setFixedHeight(height)
        self._building = False

    def _category_hint(self):
        codes = self.st.categories
        if not codes:
            return ""
        return " " + tr("Rasterda yalnızca {n} farklı tam sayı değeri var. Bunlar sınıf koduysa türü "
                        "Kategorik yapın.").format(n=len(codes))

    def _item_changed(self, item):
        if self._building or item.column() != 1 or self.kind() != model.CONTINUOUS:
            return
        r = item.row()
        if r >= len(self.inner):
            return
        try:
            v = model.parse_number(item.text())
        except ValueError:
            v = None
        self._building = True
        if v is None:
            item.setText(model.format_number(self.inner[r], 4, False))
        else:
            self.inner[r] = model.clean(v)
            item.setText(model.format_number(v, 4, False))
            nxt = self.table.item(r + 1, 0)
            if nxt is not None:
                nxt.setText(model.format_number(v, 4, False))
        self._building = False

    def reverse(self):
        vals = [s.value() for s in self.score_spins]
        for s, v in zip(self.score_spins, reversed(vals)):
            s.setValue(v)

    def update_score_range(self):
        lo, hi = self._score_range()
        for s in self.score_spins:
            s.setRange(lo, hi)

    def scores(self):
        return [model.clean(s.value()) for s in self.score_spins]

    def validate(self):
        if self.kind() == model.CONTINUOUS and not model.validate_inner(self.inner):
            return tr("'{n}' için üst sınırlar küçükten büyüğe sıralı olmalı.").format(n=self.title())
        if self.kind() == model.CATEGORICAL and not self.score_spins:
            return tr("'{n}' için kategori bulunamadı.").format(n=self.title())
        return ""

    def config(self):
        c = {"kind": self.kind(), "method": self.method_combo.currentData(),
             "classes": self.n_spin.value()}
        if self.kind() == model.CONTINUOUS:
            c["breaks"] = list(self.inner)
            c["scores"] = self.scores()
        else:
            c["categories"] = dict(zip(self.st.categories, self.scores()))
            c["labels"] = dict(self.st.labels)
        return c


class RiskDialog(QDialog):
    language_chosen = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("GeoRehber Risk & Uygunluk Analizi"))
        self.resize(760, 640)
        self.stats = {}
        self.stats_task = None
        self.current_task = None
        self.panels = {}
        self.weight_spins = {}
        self.presets = {}
        self.preset_weights = {}
        self.comparisons = {}
        self.rows = []
        self._finest = 0.0
        self._auto_crs = True
        self._setting_crs = False

        root = QVBoxLayout(self)
        root.addWidget(common.header(
            tr("GeoRehber Risk & Uygunluk Analizi"),
            tr("Rasterları puanlar, ağırlıklandırır ve tek bir risk veya uygunluk haritasında birleştirir.")))
        self.step_label = QLabel()
        self.step_label.setStyleSheet("font-weight:bold")
        root.addWidget(self.step_label)
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self._page_criteria()
        self._page_area()
        self._page_classes()
        self._page_weights()
        self._page_summary()

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        self.status = QLabel()
        self.status.setVisible(False)
        root.addWidget(self.status)
        root.addWidget(self.progress)

        bottom = QHBoxLayout()
        bottom.addWidget(common.help_link())
        self.language_link = common.language_link(self.language_chosen)
        bottom.addSpacing(8)
        bottom.addWidget(self.language_link)
        bottom.addSpacing(8)
        self.load_button = QPushButton(tr("Ayarları yükle"))
        self.save_button = QPushButton(tr("Ayarları kaydet"))
        bottom.addWidget(self.load_button)
        bottom.addWidget(self.save_button)
        bottom.addStretch(1)
        self.back_button = QPushButton(tr("< Geri"))
        self.next_button = QPushButton(tr("İleri >"))
        self.run_button = QPushButton(tr("Çalıştır"))
        self.cancel_button = QPushButton(tr("İptal"))
        self.cancel_button.setVisible(False)
        self.close_button = QPushButton(tr("Kapat"))
        self.close_button.clicked.connect(self.reject)
        for b in (self.back_button, self.next_button, self.run_button, self.cancel_button,
                  self.close_button):
            bottom.addWidget(b)
        root.addLayout(bottom)

        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.load_button.clicked.connect(self.load_json)
        self.save_button.clicked.connect(self.save_json)
        self.back_button.clicked.connect(self.go_back)
        self.next_button.clicked.connect(self.go_next)
        self.load_settings()
        self._show_page(0)

    def _page_criteria(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel(tr("Analize girecek rasterları seçin (eğim, arazi kullanımı, yola uzaklık gibi). "
                              "Yalnızca dosya tabanlı rasterlar kullanılabilir.")))
        self.rows_box = QVBoxLayout()
        holder = QWidget()
        holder.setLayout(self.rows_box)
        self.rows_box.addStretch(1)
        v.addWidget(scroll_wrap(holder), 1)
        self.add_button = QPushButton(tr("+ Kriter ekle"))
        self.add_button.clicked.connect(lambda: self.add_row())
        h = QHBoxLayout()
        h.addWidget(self.add_button)
        h.addStretch(1)
        v.addLayout(h)
        self.stack.addWidget(w)
        self.add_row()
        self.add_row()

    def add_row(self, layer=None, band=1):
        row = CriterionRow(self.remove_row)
        if layer is not None:
            row.layer_combo.setLayer(layer)
            row.band_combo.setLayer(layer)
            row.band_combo.setBand(band)
        self.rows_box.insertWidget(self.rows_box.count() - 1, row)
        self.rows.append(row)
        return row

    def remove_row(self, row):
        if row in self.rows:
            self.rows.remove(row)
            row.setParent(None)
            row.deleteLater()
        if not self.rows:
            self.add_row()

    def _page_area(self):
        w = QWidget()
        v = QVBoxLayout(w)
        g1 = QGroupBox(tr("Çalışma alanı"))
        f1 = QFormLayout(g1)
        self.aoi_combo = QgsMapLayerComboBox()
        self.aoi_combo.setFilters(Qgis.LayerFilter.PolygonLayer)
        self.selected_check = QCheckBox(tr("Yalnızca seçili objeler"))
        f1.addRow(tr("Poligon katmanı:"), self.aoi_combo)
        f1.addRow("", self.selected_check)
        v.addWidget(g1)

        g2 = QGroupBox(tr("Izgara"))
        f2 = QFormLayout(g2)
        self.crs_widget = QgsProjectionSelectionWidget()
        self.res_spin = NumberSpin()
        self.res_spin.setDecimals(6)
        self.res_spin.setRange(0.000001, 1e7)
        self.finest_button = QPushButton(tr("En ince"))
        self.finest_button.setToolTip(tr("Girdi rasterlarının en ince çözünürlüğünü kullan"))
        rh = QHBoxLayout()
        rh.addWidget(self.res_spin, 1)
        rh.addWidget(self.finest_button)
        self.grid_info = QLabel()
        self.grid_info.setEnabled(False)
        self.grid_info.setWordWrap(True)
        f2.addRow(tr("Hedef CRS:"), self.crs_widget)
        f2.addRow(tr("Çözünürlük:"), rh)
        f2.addRow("", self.grid_info)
        v.addWidget(g2)

        g3 = QGroupBox(tr("Puanlama"))
        f3 = QFormLayout(g3)
        self.score_min = NumberSpin()
        self.score_max = NumberSpin()
        for s, val in ((self.score_min, 1), (self.score_max, 5)):
            s.setDecimals(2)
            s.setRange(-1000, 1000)
            s.setValue(val)
        sh = QHBoxLayout()
        sh.addWidget(self.score_min)
        sh.addWidget(QLabel("–"))
        sh.addWidget(self.score_max)
        sh.addStretch(1)
        self.missing_check = QCheckBox(tr("Eksik kriterleri yok say (gelişmiş)"))
        self.missing_check.setToolTip(tr("Kapalıyken herhangi bir kriterde veri olmayan piksel sonuçta "
                                         "NoData olur. Açıkken o piksel kalan kriterlerle puanlanır."))
        self.type_combo = ComboBox()
        self.type_combo.addItem(tr("Uygunluk (yüksek puan yeşil)"), model.SUITABILITY)
        self.type_combo.addItem(tr("Risk (yüksek puan kırmızı)"), model.RISK)
        self.type_combo.setToolTip(tr("Yalnızca sonuç haritasının renklerini değiştirir, puanları değiştirmez."))
        f3.addRow(tr("Harita türü:"), self.type_combo)
        f3.addRow(tr("Puan aralığı:"), sh)
        f3.addRow("", self.missing_check)
        v.addWidget(g3)

        g4 = QGroupBox(tr("Çıktı"))
        f4 = QFormLayout(g4)
        self.out_widget = QgsFileWidget()
        self.out_widget.setStorageMode(QgsFileWidget.StorageMode.SaveFile)
        self.out_widget.setFilter("GeoTIFF (*.tif *.tiff)")
        self.out_widget.setConfirmOverwrite(False)
        f4.addRow(tr("Sonuç rasterı:"), self.out_widget)
        self.report_check = QCheckBox(tr("Yöntem raporu oluştur (HTML)"))
        self.report_check.setChecked(True)
        self.report_check.setToolTip(tr("Ayarları, ağırlıkları, sınıf alanlarını ve AHP kullanıldıysa "
                                        "karşılaştırma matrisini sonuç rasterının yanına kaydeder."))
        self.sens_check = QCheckBox(tr("Ağırlık duyarlılığını rapora ekle"))
        self.sens_check.setToolTip(tr("Her ağırlığı sırayla azaltıp artırır ve kaç pikselin sınıfının "
                                      "değiştiğini raporlar. İşlem süresini uzatır."))
        self.sens_spin = IntSpin()
        self.sens_spin.setRange(1, 50)
        self.sens_spin.setValue(10)
        show_percent(self.sens_spin, "±")
        self.sens_spin.setEnabled(False)
        dh = QHBoxLayout()
        dh.addWidget(self.sens_check)
        dh.addWidget(self.sens_spin)
        dh.addStretch(1)
        f4.addRow("", self.report_check)
        f4.addRow("", dh)
        self.report_check.toggled.connect(self._report_toggled)
        self.sens_check.toggled.connect(self._report_toggled)
        v.addWidget(g4)
        v.addStretch(1)
        self.stack.addWidget(scroll_wrap(w))

        self.crs_widget.crsChanged.connect(self._crs_changed)
        self.res_spin.valueChanged.connect(self._update_grid_info)
        self.aoi_combo.layerChanged.connect(self._prepare_area_defaults)
        self.selected_check.toggled.connect(self._prepare_area_defaults)
        self.finest_button.clicked.connect(self._use_finest)
        self.score_min.valueChanged.connect(self._score_range_changed)
        self.score_max.valueChanged.connect(self._score_range_changed)

    def _report_toggled(self, *_):
        self.sens_check.setEnabled(self.report_check.isChecked())
        self.sens_spin.setEnabled(self.report_check.isChecked() and self.sens_check.isChecked())

    def _page_classes(self):
        w = QWidget()
        self.classes_box = QVBoxLayout(w)
        self.classes_wait = QLabel(tr("Raster istatistikleri hesaplanıyor..."))
        self.classes_box.addWidget(self.classes_wait)
        self.classes_box.addStretch(1)
        self.stack.addWidget(scroll_wrap(w))

    def _page_weights(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel(tr("Her kriterin sonuca etkisini yüzde olarak girin veya AHP ile hesaplayın. "
                              "Toplam %100 olmalı.")))
        self.weights_form = QFormLayout()
        v.addLayout(self.weights_form)
        h = QHBoxLayout()
        self.total_label = QLabel()
        self.equal_button = QPushButton(tr("Eşit dağıt"))
        self.equal_button.clicked.connect(self.equal_weights)
        self.ahp_button = QPushButton(tr("AHP ile hesapla..."))
        self.ahp_button.clicked.connect(self.open_ahp)
        h.addWidget(self.total_label)
        h.addStretch(1)
        h.addWidget(self.ahp_button)
        h.addWidget(self.equal_button)
        v.addLayout(h)
        self.ahp_label = QLabel()
        self.ahp_label.setWordWrap(True)
        v.addWidget(self.ahp_label)
        v.addStretch(1)
        self.stack.addWidget(scroll_wrap(w))

    def _page_summary(self):
        self.summary = QTextBrowser()
        self.summary.setOpenLinks(False)
        self.stack.addWidget(self.summary)

    def _show_page(self, i):
        self.stack.setCurrentIndex(i)
        self.step_label.setText(tr("Adım {i} / {n}: {t}").format(i=i + 1, n=len(STEP_TITLES),
                                                                 t=tr(STEP_TITLES[i])))
        self.back_button.setEnabled(i > 0)
        last = i == len(STEP_TITLES) - 1
        self.next_button.setVisible(not last)
        self.run_button.setVisible(last)
        self.run_button.setDefault(last)
        self._refresh_next()

    def _refresh_next(self):
        if self.stack.currentIndex() == 2:
            self.next_button.setEnabled(self.stats_task is None and bool(self.panels))
        else:
            self.next_button.setEnabled(True)

    def warn(self, text):
        QMessageBox.warning(self, tr("GeoRehber Risk & Uygunluk"), text)

    def go_back(self):
        i = self.stack.currentIndex()
        if i > 0:
            self._show_page(i - 1)

    def go_next(self):
        i = self.stack.currentIndex()
        handlers = [self._leave_criteria, self._leave_area, self._leave_classes, self._leave_weights]
        if i < len(handlers) and not handlers[i]():
            return
        self._show_page(i + 1)
        if i + 1 == 4:
            self.summary.setHtml(self.summary_html())

    def selected(self):
        out = []
        for r in self.rows:
            lyr = r.layer()
            if lyr is not None:
                out.append((lyr, r.band()))
        return out

    def _leave_criteria(self):
        sel = self.selected()
        if not sel:
            self.warn(tr("En az bir raster seçin."))
            return False
        keys = set()
        for lyr, band in sel:
            try:
                raster_path(lyr)
            except UserError as e:
                self.warn(str(e))
                return False
            k = layer_key(lyr, band)
            if k in keys:
                self.warn(tr("'{n}' aynı bantla iki kez seçilmiş.").format(n=lyr.name()))
                return False
            keys.add(k)
        self._prepare_area_defaults()
        self._start_stats()
        return True

    def _prepare_area_defaults(self, *_):
        if self._auto_crs or not self.crs_widget.crs().isValid():
            crs = default_crs(self.aoi_combo.currentLayer(), self.selected_check.isChecked())
            if crs.isValid():
                self._setting_crs = True
                self.crs_widget.setCrs(crs)
                self._setting_crs = False
        self._crs_changed()

    def _crs_changed(self, *_):
        if not self._setting_crs and self.sender() is self.crs_widget:
            self._auto_crs = False
        crs = self.crs_widget.crs()
        if not crs.isValid():
            return
        old = self._finest
        self._finest = finest_resolution([layer for layer, _ in self.selected()], crs)
        if self._finest > 0 and (self.res_spin.value() <= 0.000001 or self.res_spin.value() == old):
            self.res_spin.setValue(self._finest)
        unit = "°" if crs.isGeographic() else " m"
        self.res_spin.setDecimals(8 if crs.isGeographic() else 2)
        self.res_spin.setSuffix(unit)
        self._update_grid_info()

    def _use_finest(self):
        if self._finest > 0:
            self.res_spin.setValue(self._finest)

    def _update_grid_info(self, *_):
        crs = self.crs_widget.crs()
        lyr = self.aoi_combo.currentLayer()
        res = self.res_spin.value()
        if not crs.isValid() or lyr is None or res <= 0:
            self.grid_info.setText("")
            return
        try:
            sel = self.selected_check.isChecked() and lyr.selectedFeatureCount() > 0
            ext = aoi_geometry(lyr, sel, crs).boundingBox()
        except Exception:
            self.grid_info.setText("")
            return
        w, h = model.grid_size(model.snap_bounds(ext.xMinimum(), ext.yMinimum(), ext.xMaximum(),
                                                 ext.yMaximum(), res), res)
        size = model.format_number(w * h) if w * h < 1e6 else tr("{m} milyon").format(
            m=model.format_number(w * h / 1e6, 1))
        text = tr("Izgara: {w} × {h}, toplam {s} piksel.").format(
            w=model.format_number(w), h=model.format_number(h), s=size)
        if crs.isGeographic():
            text += " " + tr("Coğrafi CRS seçili: çözünürlük derece cinsinden.")
        self.grid_info.setText(text)

    def _score_range_changed(self):
        for p in self.panels.values():
            p.update_score_range()

    def _leave_area(self):
        if self.aoi_combo.currentLayer() is None:
            self.warn(tr("Lütfen bir çalışma alanı (poligon) katmanı seçin."))
            return False
        if not self.crs_widget.crs().isValid():
            self.warn(tr("Lütfen geçerli bir hedef koordinat sistemi seçin."))
            return False
        if self.score_max.value() <= self.score_min.value():
            self.warn(tr("Puan aralığında üst değer alt değerden büyük olmalı."))
            return False
        if not self.out_widget.filePath().strip():
            self.warn(tr("Lütfen sonuç rasterının kaydedileceği dosyayı seçin."))
            return False
        return True

    def _start_stats(self):
        jobs = []
        for lyr, band in self.selected():
            k = (raster_path(lyr), band)
            if k not in self.stats and k not in jobs:
                jobs.append(k)
        self._sync_panels()
        if not jobs:
            return
        if self.stats_task is not None:
            try:
                self.stats_task.on_done = lambda *_: None
                self.stats_task.cancel()
            except RuntimeError:
                pass
        task = StatsTask(jobs, self._stats_done)
        self.stats_task = task
        self.classes_wait.setVisible(True)
        self._refresh_next()
        QgsApplication.taskManager().addTask(task)

    def _stats_done(self, task, ok):
        if task is not self.stats_task:
            return
        self.stats_task = None
        if ok:
            self.stats.update(task.results)
        elif task.error:
            self.warn(tr("Raster istatistikleri hesaplanamadı:\n{e}").format(e=task.error))
        self._sync_panels()
        self._refresh_next()

    def _sync_panels(self):
        wanted = []
        for lyr, band in self.selected():
            k = layer_key(lyr, band)
            if k in self.stats:
                wanted.append((k, lyr, band))
        keys = [k for k, _, _ in wanted]
        for k in list(self.panels):
            if k not in keys:
                p = self.panels.pop(k)
                p.setParent(None)
                p.deleteLater()
        errors = []
        for k, lyr, band in wanted:
            st = self.stats[k]
            if not st.ok:
                errors.append(f"{lyr.name()}: {st.error}")
                continue
            if k not in self.panels:
                self.panels[k] = ClassPanel(self, lyr, band, st, self.presets.pop(k, None))
        while self.classes_box.count():
            self.classes_box.takeAt(0)
        self.classes_box.addWidget(self.classes_wait)
        pending = self.stats_task is not None
        self.classes_wait.setVisible(pending or bool(errors))
        self.classes_wait.setText(tr("Raster istatistikleri hesaplanıyor...") if pending else
                                  tr("Kullanılamayan rasterlar:\n") + "\n".join(errors))
        for k, _, _ in wanted:
            if k in self.panels:
                self.classes_box.addWidget(self.panels[k])
                self.panels[k].show()
        self.classes_box.addStretch(1)

    def _leave_classes(self):
        ready = [layer_key(layer, band) for layer, band in self.selected()]
        missing = [k for k in ready if k not in self.panels]
        if missing:
            self.warn(tr("Bazı rasterlar kullanılamıyor. Kriterler adımına dönüp onları kaldırın."))
            return False
        for k in ready:
            err = self.panels[k].validate()
            if err:
                self.warn(err)
                return False
        self._build_weights()
        return True

    def _build_weights(self):
        old = {k: s.value() for k, s in self.weight_spins.items()}
        old.update(self.preset_weights)
        self.preset_weights = {}
        while self.weights_form.rowCount():
            self.weights_form.removeRow(0)
        self.weight_spins = {}
        sel = self.selected()
        for lyr, band in sel:
            k = layer_key(lyr, band)
            s = NumberSpin()
            s.setRange(0, 100)
            s.setDecimals(2)
            show_percent(s)
            s.setValue(old.get(k, 0))
            s.valueChanged.connect(self._update_total)
            self.weight_spins[k] = s
            self.weights_form.addRow(self.panels[k].title() + ":", s)
        if not any(s.value() for s in self.weight_spins.values()):
            self.equal_weights()
        self._update_total()

    def comparison_values(self):
        keys = list(self.weight_spins)
        out = []
        for i, j in ahp.pairs(len(keys)):
            a, b = keys[i], keys[j]
            if (a, b) in self.comparisons:
                out.append(self.comparisons[a, b])
            elif (b, a) in self.comparisons:
                out.append(1 / self.comparisons[b, a])
            else:
                out.append(None)
        return out

    def ahp_result(self):
        n = len(self.weight_spins)
        if not ahp.MIN_CRITERIA <= n <= ahp.MAX_CRITERIA:
            return None
        values = self.comparison_values()
        if None in values:
            return None
        result = ahp.solve(n, values)
        current = [s.value() for s in self.weight_spins.values()]
        same = all(abs(a - b) < 0.005 for a, b in zip(ahp.percentages(result.weights), current))
        return result if same else None

    def open_ahp(self):
        keys = list(self.weight_spins)
        if len(keys) < ahp.MIN_CRITERIA:
            self.warn(tr("AHP için en az iki kriter gerekir."))
            return
        if len(keys) > ahp.MAX_CRITERIA:
            self.warn(tr("AHP en çok {n} kriterle kullanılabilir. Kriterleri azaltın veya ağırlıkları elle "
                         "girin.").format(n=ahp.MAX_CRITERIA))
            return
        d = AhpDialog([self.panels[k].title() for k in keys], self.comparison_values(), self)
        if d.exec() == QDialog.DialogCode.Accepted:
            self.apply_comparisons(d.values())
        d.deleteLater()

    def apply_comparisons(self, values):
        keys = list(self.weight_spins)
        for (i, j), v in zip(ahp.pairs(len(keys)), values):
            self.comparisons.pop((keys[j], keys[i]), None)
            self.comparisons[keys[i], keys[j]] = v
        result = ahp.solve(len(keys), values)
        for s, p in zip(self.weight_spins.values(), ahp.percentages(result.weights)):
            s.setValue(p)
        self._update_total()

    def equal_weights(self):
        n = len(self.weight_spins)
        if not n:
            return
        base = round(100.0 / n, 2)
        spins = list(self.weight_spins.values())
        for s in spins:
            s.setValue(base)
        spins[-1].setValue(round(100.0 - base * (n - 1), 2))

    def total_weight(self):
        return round(sum(s.value() for s in self.weight_spins.values()), 2)

    def _update_total(self, *_):
        total = self.total_weight()
        ok = abs(total - 100) < 0.01
        color = common.state_color(self, "ok" if ok else "warning")
        self.total_label.setText(f"<b style='color:{color}'>" + tr("Toplam: %{t}").format(
            t=model.format_number(total)) + "</b>")
        result = self.ahp_result()
        self.ahp_label.setText("" if result is None else self.ahp_text(result))

    def ahp_text(self, result):
        if len(result.weights) == 2:
            return tr("Ağırlıklar AHP ile hesaplandı.")
        return tr("Ağırlıklar AHP ile hesaplandı. Tutarlılık oranı (CR): {c}").format(
            c=model.format_number(result.cr, 3))

    def _leave_weights(self):
        if abs(self.total_weight() - 100) >= 0.01:
            self.warn(tr("Ağırlıkların toplamı %100 olmalı (şu an %{t}).").format(
                t=model.format_number(self.total_weight())))
            return False
        if any(s.value() <= 0 for s in self.weight_spins.values()):
            self.warn(tr("Her kriterin ağırlığı sıfırdan büyük olmalı. Kullanmak istemediğiniz "
                         "kriteri birinci adımda kaldırın."))
            return False
        return True

    def state(self):
        crits = []
        for lyr, band in self.selected():
            k = layer_key(lyr, band)
            c = {"layer": lyr, "band": band, "weight": self.weight_spins[k].value()}
            c.update(self.panels[k].config())
            crits.append(c)
        out = self.out_widget.filePath().strip()
        if out and not out.lower().endswith((".tif", ".tiff")):
            out += ".tif"
        out = os.path.normpath(out) if out else ""
        return {
            "aoi_layer": self.aoi_combo.currentLayer(),
            "selected_only": self.selected_check.isChecked(),
            "crs": self.crs_widget.crs(),
            "resolution": self.res_spin.value(),
            "score_min": self.score_min.value(),
            "score_max": self.score_max.value(),
            "ignore_missing": self.missing_check.isChecked(),
            "result_type": self.type_combo.currentData(),
            "report": self.report_check.isChecked(),
            "sensitivity": self.sens_spin.value() if self.sens_spin.isEnabled() and len(crits) > 1 else 0,
            "output": out,
            "criteria": crits,
        }

    def summary_parts(self, s):
        crs = s["crs"]
        unit = "°" if crs.isGeographic() else " m"
        rows = []
        for c in s["criteria"]:
            if c["kind"] == model.CONTINUOUS:
                b = [model.format_number(x, 4) for x in c["breaks"]]
                classes = tr("Sürekli, {n} sınıf. Sınırlar: {b}. Puanlar: {p}").format(
                    n=len(c["scores"]), b="; ".join(b) or "-",
                    p="; ".join(model.format_number(x) for x in c["scores"]))
            else:
                classes = tr("Kategorik, {n} kod. Puanlar: {p}").format(
                    n=len(c["categories"]),
                    p="; ".join(f"{model.format_number(k)}→{model.format_number(v)}"
                                for k, v in c["categories"].items()))
            title = self.panels[layer_key(c["layer"], c["band"])].title()
            rows.append((title, c["weight"], classes))
        aoi = s["aoi_layer"]
        result = self.ahp_result()
        info = [
            (tr("Harita türü"), self.type_combo.currentText()),
            (tr("Ağırlık yöntemi"), tr("Elle girildi") if result is None else "AHP" if len(rows) == 2 else
             tr("AHP, tutarlılık oranı (CR) {c}").format(c=model.format_number(result.cr, 3))),
            (tr("Çalışma alanı"), (aoi.name() if aoi else "-") +
             (" " + tr("(yalnızca seçili objeler)") if s["selected_only"] else "")),
            (tr("Hedef CRS"), f"{crs.authid()} {crs.description()}"),
            (tr("Çözünürlük"), model.format_number(s["resolution"], 6) + unit),
            (tr("Puan aralığı"), f"{model.format_number(s['score_min'])} – {model.format_number(s['score_max'])}"),
            (tr("Eksik veri"), tr("Kalan kriterlerle puanla") if s["ignore_missing"] else
             tr("Herhangi bir kriter eksikse NoData")),
            (tr("Sonuç dosyası"), s["output"]),
        ]
        return info, rows

    def summary_html(self):
        s = self.state()
        info, crits = self.summary_parts(s)
        info.append((tr("Rapor"), tr("Oluşturulmayacak") if not s["report"] else
                     tr("HTML, ağırlık duyarlılığı ±%{p}").format(p=s["sensitivity"]) if s["sensitivity"] else "HTML"))
        rows = [f"<tr><td><b>{_esc(name)}</b></td><td align='right'>{percent(model.format_number(weight))}</td>"
                f"<td>{_esc(classes)}</td></tr>" for name, weight, classes in crits]
        html = "<table cellspacing='0' cellpadding='3'>"
        html += "".join(f"<tr><td><b>{_esc(a)}:</b></td><td>{_esc(b)}</td></tr>" for a, b in info)
        html += "</table><h4>" + tr("Kriterler") + "</h4>"
        html += "<table cellspacing='0' cellpadding='4' border='0'>"
        html += (f"<tr><th align='left'>{tr('Raster')}</th><th>{tr('Ağırlık')}</th>"
                 f"<th align='left'>{tr('Sınıflar ve puanlar')}</th></tr>")
        html += "".join(rows) + "</table>"
        html += "<p>" + tr("Sonuç 5 sınıfla gösterilir: Çok düşük, Düşük, Orta, Yüksek, Çok yüksek.") + "</p>"
        return html

    def set_running(self, running):
        for w in (self.stack, self.back_button, self.next_button, self.run_button, self.load_button,
                  self.save_button, self.close_button, self.language_link):
            w.setEnabled(not running)
        self.run_button.setVisible(not running)
        self.cancel_button.setVisible(running)
        self.cancel_button.setEnabled(running)
        self.progress.setVisible(running)
        self.status.setVisible(running)
        if running:
            self.set_progress(0, tr("Başlatılıyor"))
        else:
            self.current_task = None
            self._show_page(self.stack.currentIndex())

    def set_progress(self, value, text=""):
        self.progress.setValue(int(value))
        if text:
            self.status.setText(text)

    def on_task_progress(self, value):
        t = self.current_task
        step = t.step_text if t is not None else ""
        self.set_progress(value, step)

    def load_settings(self):
        s = QgsSettings()
        self.score_min.setValue(float(s.value(SETTINGS_KEY + "score_min", 1.0)))
        self.score_max.setValue(float(s.value(SETTINGS_KEY + "score_max", 5.0)))
        last = s.value(SETTINGS_KEY + "last_dir", "")
        if last and os.path.isdir(last):
            self.out_widget.setDefaultRoot(last)

    def save_settings(self):
        s = QgsSettings()
        s.setValue(SETTINGS_KEY + "score_min", self.score_min.value())
        s.setValue(SETTINGS_KEY + "score_max", self.score_max.value())
        out = self.out_widget.filePath().strip()
        if out:
            s.setValue(SETTINGS_KEY + "last_dir", os.path.dirname(out))

    def settings_dict(self):
        crits = []
        for lyr, band in self.selected():
            k = layer_key(lyr, band)
            c = {"source": k[0], "name": lyr.name(), "band": band}
            if k in self.panels:
                cfg = self.panels[k].config()
                if "categories" in cfg:
                    cfg["categories"] = {S.code_key(a): b for a, b in cfg["categories"].items()}
                    cfg["labels"] = {S.code_key(a): b for a, b in cfg["labels"].items()}
                c.update(cfg)
            else:
                c["kind"] = model.CONTINUOUS
            if k in self.weight_spins:
                c["weight"] = self.weight_spins[k].value()
            crits.append(c)
        aoi = self.aoi_combo.currentLayer()
        crs = self.crs_widget.crs()
        return {
            "aoi": {"source": aoi.source() if aoi else "", "name": aoi.name() if aoi else "",
                    "selected_only": self.selected_check.isChecked()},
            "crs": (crs.authid() or crs.toWkt(Qgis.CrsWktVariant.Preferred)) if crs.isValid() else "",
            "resolution": self.res_spin.value(),
            "score_min": self.score_min.value(),
            "score_max": self.score_max.value(),
            "ignore_missing": self.missing_check.isChecked(),
            "result_type": self.type_combo.currentData(),
            "report": self.report_check.isChecked(),
            "sensitivity": self.sens_check.isChecked(),
            "sensitivity_percent": self.sens_spin.value(),
            "ahp": self.comparison_list(),
            "output": self.out_widget.filePath().strip(),
            "criteria": crits,
        }

    def comparison_list(self):
        keys = [layer_key(layer, band) for layer, band in self.selected()]
        return [{"a": keys.index(a), "b": keys.index(b), "value": v}
                for (a, b), v in self.comparisons.items() if a in keys and b in keys]

    def save_json(self):
        if not self.selected():
            self.warn(tr("Kaydedilecek kriter yok."))
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("Ayarları kaydet"), tr("risk_uygunluk_ayarlari.json"),
                                              "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(S.dump(self.settings_dict()))
        except OSError as e:
            self.warn(tr("Dosya yazılamadı:\n{e}").format(e=e))

    def load_json(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Ayarları yükle"), "", "JSON (*.json)")
        if path:
            self.apply_settings_file(path)

    def apply_settings_file(self, path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = S.load(f.read())
        except (OSError, S.SettingsError) as e:
            self.warn(str(e))
            return False
        return self.apply_data(data)

    def transfer(self):
        data = self.settings_dict()
        for item, (lyr, band) in zip(data["criteria"], self.selected()):
            k = layer_key(lyr, band)
            item.update(self.panels[k].config() if k in self.panels else self.presets.get(k, {}))
            item["layer"] = lyr
            item["band"] = band
            item["weight"] = self.weight_spins[k].value() if k in self.weight_spins else \
                self.preset_weights.get(k, 0)
        data["ahp"] = [(c["a"], c["b"], c["value"]) for c in data["ahp"]]
        data["aoi"]["layer"] = self.aoi_combo.currentLayer()
        data.update(page=self.stack.currentIndex(), finest=self._finest, auto_crs=self._auto_crs, stats=self.stats,
                    geometry=self.saveGeometry())
        return data

    def resume(self, data):
        self.stats = {k: st for k, st in data["stats"].items() if st.ok}
        if data["criteria"]:
            self.apply_data(data)
        else:
            self._apply_options(data)
        self._finest, self._auto_crs = data["finest"], data["auto_crs"]
        self.restoreGeometry(data["geometry"])
        while self.stack.currentIndex() < data["page"]:
            before = self.stack.currentIndex()
            self.go_next()
            if self.stack.currentIndex() == before:
                break

    def apply_data(self, data):
        project = QgsProject.instance()
        notes = []
        layers = []
        for c in data["criteria"]:
            lyr = c.get("layer") or _find_layer(c["source"], QgsRasterLayer)
            if lyr is None:
                if not os.path.exists(c["source"]):
                    notes.append(tr("Bulunamadı: {p}").format(p=c["source"]))
                    continue
                lyr = QgsRasterLayer(c["source"], c["name"] or os.path.basename(c["source"]), "gdal")
                if not lyr.isValid():
                    notes.append(tr("Açılamadı: {p}").format(p=c["source"]))
                    continue
                project.addMapLayer(lyr)
                notes.append(tr("Projeye eklendi: {n}").format(n=lyr.name()))
            layers.append((lyr, c))
        if not layers:
            self.warn(tr("Ayar dosyasındaki rasterların hiçbiri bulunamadı.") + "\n" + "\n".join(notes))
            return False
        for r in list(self.rows):
            self.rows.remove(r)
            r.setParent(None)
            r.deleteLater()
        for k in list(self.panels):
            p = self.panels.pop(k)
            p.setParent(None)
            p.deleteLater()
        self.weight_spins = {}
        self.presets = {}
        self.preset_weights = {}
        keys = {id(c): layer_key(lyr, c["band"]) for lyr, c in layers}
        order = [keys.get(id(c)) for c in data["criteria"]]
        self.comparisons = {(order[a], order[b]): v for a, b, v in data["ahp"]
                            if order[a] is not None and order[b] is not None}
        for lyr, c in layers:
            self.add_row(lyr, c["band"])
            k = layer_key(lyr, c["band"])
            if "breaks" in c or "categories" in c:
                self.presets[k] = c
            self.preset_weights[k] = c["weight"]
        self._apply_options(data, notes)
        self._show_page(0)
        if notes:
            QMessageBox.information(self, tr("GeoRehber Risk & Uygunluk"), "\n".join(notes))
        return True

    def _apply_options(self, data, notes=None):
        notes = [] if notes is None else notes
        aoi = data["aoi"]
        if aoi.get("source"):
            lyr = aoi.get("layer") or _find_layer(aoi["source"], QgsVectorLayer)
            if lyr is not None:
                self.aoi_combo.setLayer(lyr)
            else:
                notes.append(tr("Çalışma alanı katmanı projede yok: {n}").format(n=aoi.get("name", "")))
        self.selected_check.setChecked(bool(aoi.get("selected_only")))
        crs = QgsCoordinateReferenceSystem(data["crs"]) if data["crs"] else QgsCoordinateReferenceSystem()
        if crs.isValid():
            self.crs_widget.setCrs(crs)
            self._auto_crs = False
        self.score_min.setValue(data["score_min"])
        self.score_max.setValue(data["score_max"])
        self.missing_check.setChecked(data["ignore_missing"])
        self.type_combo.setCurrentIndex(self.type_combo.findData(data["result_type"]))
        self.report_check.setChecked(data["report"])
        self.sens_check.setChecked(data["sensitivity"])
        self.sens_spin.setValue(data["sensitivity_percent"])
        if data["resolution"] > 0:
            self.res_spin.setValue(data["resolution"])
            self._finest = 0.0
        if data["output"]:
            self.out_widget.setFilePath(data["output"])

    def closeEvent(self, e):
        if self.current_task is not None:
            e.ignore()
            return
        super().closeEvent(e)

    def reject(self):
        if self.current_task is not None:
            return
        super().reject()


def _find_layer(source, cls):
    norm = os.path.normcase(os.path.abspath(source.split("|")[0]))
    for lyr in QgsProject.instance().mapLayers().values():
        if not isinstance(lyr, cls):
            continue
        if lyr.source() == source:
            return lyr
        src = lyr.source().split("|")[0]
        if src and os.path.normcase(os.path.abspath(src)) == norm:
            return lyr
    return None


def _esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
