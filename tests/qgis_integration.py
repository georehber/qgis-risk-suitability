import json
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import numpy as np
from osgeo import gdal, osr
from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsGeometry,
    QgsMapLayerLegendUtils,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsSettings,
    QgsVectorLayer,
)
from qgis.gui import QgsMessageBar
from qgis.PyQt.QtCore import QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QColor, QWheelEvent
from qgis.PyQt.QtWidgets import QApplication, QMainWindow, QMenu, QMessageBox, QPushButton, QToolBar

app = QgsApplication([], True)
app.initQgis()

from georehber_risk_suitability import classFactory, common
from georehber_risk_suitability import layers as L
from georehber_risk_suitability.ahp_dialog import AhpDialog
from georehber_risk_suitability.core import language
from georehber_risk_suitability.core import model as M
from georehber_risk_suitability.core import settings as S
from georehber_risk_suitability.runner import UserError, default_crs, finest_resolution, prepare
from georehber_risk_suitability.stats import compute_breaks, compute_stats
from georehber_risk_suitability.tasks import OverlayTask

failures = []
old_language = QgsSettings().value(common.LANGUAGE_KEY, None)
QgsSettings().setValue(common.LANGUAGE_KEY, "tr")


def check(cond, label):
    print(("OK   " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


def wait_for(cond, timeout=180):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.02)
    return cond()


def srs_wkt(epsg):
    s = osr.SpatialReference()
    s.ImportFromEPSG(epsg)
    return s.ExportToWkt()


def make_slope(path):
    n = 600
    yy, xx = np.mgrid[0:n, 0:n]
    z = (xx + yy) / (2 * n) * 40.0 + 0.37 * np.sin(xx / 7.0)
    z[:50, :50] = -9999
    ds = gdal.GetDriverByName("GTiff").Create(path, n, n, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((500000, 10, 0, 4250000, 0, -10))
    ds.SetProjection(srs_wkt(32635))
    b = ds.GetRasterBand(1)
    b.SetNoDataValue(-9999)
    b.WriteArray(z.astype(np.float32))
    ds = None


def make_landuse(path):
    n = 400
    yy, xx = np.mgrid[0:n, 0:n]
    z = ((xx // 100) % 4).astype(np.uint8)
    z[:10, :] = 255
    ds = gdal.GetDriverByName("GTiff").Create(path, n, n, 1, gdal.GDT_Byte)
    ds.SetGeoTransform((26.95, 0.0005, 0, 38.45, 0, -0.0005))
    ds.SetProjection(srs_wkt(4326))
    b = ds.GetRasterBand(1)
    b.SetNoDataValue(255)
    b.WriteArray(z)
    rat = gdal.RasterAttributeTable()
    rat.CreateColumn("Value", gdal.GFT_Integer, gdal.GFU_MinMax)
    rat.CreateColumn("Ad", gdal.GFT_String, gdal.GFU_Name)
    for i, name in enumerate(["Su", "Orman", "Mera", "Tarım"]):
        rat.SetValueAsInt(i, 0, i)
        rat.SetValueAsString(i, 1, name)
    b.SetDefaultRAT(rat)
    ds = None


def make_simple(path, arr, gt, epsg, nodata=None, dtype=gdal.GDT_Float32):
    ds = gdal.GetDriverByName("GTiff").Create(path, arr.shape[1], arr.shape[0], 1, dtype)
    ds.SetGeoTransform(gt)
    ds.SetProjection(srs_wkt(epsg))
    b = ds.GetRasterBand(1)
    if nodata is not None:
        b.SetNoDataValue(nodata)
    b.WriteArray(arr)
    ds = None


def make_aoi():
    lyr = QgsVectorLayer("Polygon?crs=EPSG:4326&field=ad:string", "calisma_alani", "memory")
    rows = [("A", "POLYGON((26.998 38.346,27.06 38.346,27.06 38.396,26.998 38.396,26.998 38.346))"),
            ("Uzak", "POLYGON((40 40,41 40,41 41,40 41,40 40))")]
    feats = []
    for ad, wkt in rows:
        f = QgsFeature(lyr.fields())
        f.setAttributes([ad])
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    return lyr


print("QGIS", Qgis.QGIS_VERSION)
tmp = tempfile.mkdtemp()
slope_file = os.path.join(tmp, "eğim.tif")
land_file = os.path.join(tmp, "arazi.tif")
empty_file = os.path.join(tmp, "bos.tif")
many_file = os.path.join(tmp, "cok.tif")
far_file = os.path.join(tmp, "uzak.tif")
make_slope(slope_file)
make_landuse(land_file)
make_simple(empty_file, np.full((50, 50), -1, np.float32), (500000, 10, 0, 4250000, 0, -10), 32635, -1)
make_simple(many_file, (np.arange(10000).reshape(100, 100) % 120).astype(np.int16),
            (500000, 10, 0, 4250000, 0, -10), 32635, None, gdal.GDT_Int16)
make_simple(far_file, np.ones((50, 50), np.float32), (100000, 10, 0, 1000000, 0, -10), 32635)

project = QgsProject.instance()
project.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
slope = QgsRasterLayer(slope_file, "Eğim", "gdal")
land = QgsRasterLayer(land_file, "Arazi", "gdal")
far = QgsRasterLayer(far_file, "Uzak", "gdal")
aoi = make_aoi()
project.addMapLayers([aoi, slope, land, far])
aoi.selectByIds([1])

st_s = compute_stats(slope_file, 1)
check(st_s.ok and 1 < st_s.vmin < 2.5 and 39 < st_s.vmax <= 41, f"slope stats {st_s.vmin:.2f}..{st_s.vmax:.2f}")
check(not st_s.can_be_categorical, "continuous raster cannot be categorical")
st_l = compute_stats(land_file, 1)
check(st_l.categories == [0, 1, 2, 3], f"categories include 0, NoData excluded {st_l.categories}")
check(st_l.labels.get(0) == "Su" and st_l.labels.get(3) == "Tarım", f"RAT labels {st_l.labels}")
st_e = compute_stats(empty_file, 1)
check(not st_e.ok and "NoData" in st_e.error, f"empty raster reported: {st_e.error}")
st_m = compute_stats(many_file, 1)
check(st_m.ok and not st_m.can_be_categorical, "more than 50 codes cannot be categorical")
check(not compute_stats(slope_file, 3).ok, "missing band reported")

for method in M.METHODS:
    b = compute_breaks(st_s, method, 5)
    check(len(b) == 4 and M.validate_inner(b) and st_s.vmin < b[0] and b[-1] < st_s.vmax,
          f"{method} breaks {b}")

one = QgsVectorLayer("Polygon?crs=EPSG:4326", "tek", "memory")
f1 = QgsFeature()
f1.setGeometry(QgsGeometry.fromWkt("POLYGON((26.998 38.346,27.06 38.346,27.06 38.396,26.998 38.396,26.998 38.346))"))
one.dataProvider().addFeatures([f1])
one.updateExtents()
crs = default_crs(one)
check(crs.authid() == "EPSG:32635", f"UTM chosen when project CRS is geographic ({crs.authid()})")
res = finest_resolution([slope, land], crs)
check(abs(res - 10) < 0.01, f"finest resolution {res}")

out_tif = os.path.join(tmp, "sonuç.tif")
BREAKS = [10.0, 20.0, 30.0]
SCORES = [5.0, 4.0, 2.0, 1.0]
CATS = {0.0: 1.0, 1.0: 5.0, 2.0: 3.5, 3.0: 2.0}


def state(**kw):
    s = {
        "aoi_layer": aoi, "selected_only": False, "crs": crs, "resolution": 10.0,
        "score_min": 1.0, "score_max": 5.0, "ignore_missing": False, "output": out_tif,
        "criteria": [
            {"layer": slope, "band": 1, "weight": 60.0, "kind": M.CONTINUOUS,
             "breaks": BREAKS, "scores": SCORES},
            {"layer": land, "band": 1, "weight": 40.0, "kind": M.CATEGORICAL, "categories": CATS},
        ],
    }
    s.update(kw)
    return s


def refused(label, **kw):
    try:
        prepare(state(**kw))
        check(False, label)
    except UserError as e:
        check(True, f"{label}: {e}")


refused("weights must total 100", criteria=[dict(state()["criteria"][0], weight=50.0),
                                            state()["criteria"][1]])
refused("zero weight refused", criteria=[dict(state()["criteria"][0], weight=100.0),
                                         dict(state()["criteria"][1], weight=0.0)])
refused("non-overlapping raster refused", criteria=[
    {"layer": far, "band": 1, "weight": 100.0, "kind": M.CONTINUOUS, "breaks": [1.0], "scores": [1.0, 2.0]}])
refused("duplicate raster refused", criteria=[dict(state()["criteria"][0], weight=50.0),
                                             dict(state()["criteria"][0], weight=50.0)])
refused("decreasing breaks refused", criteria=[dict(state()["criteria"][0], breaks=[20.0, 10.0, 30.0]),
                                               state()["criteria"][1]])
refused("missing output refused", output="")
refused("output equal to input refused", output=slope_file)
aoi.removeSelection()
refused("selected only without selection refused", selected_only=True)
aoi.selectByIds([1])
nocrs = QgsVectorLayer("Polygon?field=ad:string", "nocrs", "memory")
nocrs.setCrs(QgsCoordinateReferenceSystem())
refused("AOI without CRS refused", aoi_layer=nocrs)

params, notes, px = prepare(state(selected_only=True))
check(params.width * params.height == px and 400 < params.width < 700, f"grid {params.width}x{params.height}")
check(any("kapsamıyor" in n for n in notes), "partial coverage note")
check(all(v % 10 == 0 for v in params.bounds), f"bounds snapped to resolution {params.bounds}")


def run_task(params, cancel=False):
    result = {}
    task = OverlayTask(params, lambda t, ok: result.update(ok=ok))
    QgsApplication.taskManager().addTask(task)
    if cancel:
        task.cancel()
    wait_for(lambda: "ok" in result)
    return task, result.get("ok")


task, ok = run_task(params)
check(ok is True, f"overlay task succeeded (error: {task.error})")
check(not os.path.exists(task.tmp), "temporary files removed")
ds = gdal.Open(out_tif)
band = ds.GetRasterBand(1)
arr = band.ReadAsArray()
gt = ds.GetGeoTransform()
osrs = osr.SpatialReference(wkt=ds.GetProjection())
check(osrs.GetAuthorityCode(None) == "32635", "output in target CRS")
check(gt[1] == 10 and gt[5] == -10, f"output resolution {gt[1]}")
check(band.GetNoDataValue() == M.OUT_NODATA, "output NoData -9999")
valid = arr != M.OUT_NODATA
check(int(valid.sum()) == task.out.valid and sum(task.out.counts) == task.out.valid, "class counts add up")
check(arr[valid].min() >= 1 and arr[valid].max() <= 5, "values within score range")

to_wgs = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"), project)
sds = gdal.Open(slope_file)
sarr = sds.GetRasterBand(1).ReadAsArray()
lds = gdal.Open(land_file)
larr = lds.GetRasterBand(1).ReadAsArray()
lds = None
rng = np.random.default_rng(3)
inside = QgsGeometry.fromWkt("POLYGON((26.998 38.346,27.06 38.346,27.06 38.396,26.998 38.396,26.998 38.346))")
tested = wrong = 0
for _ in range(4000):
    r, c = int(rng.integers(0, arr.shape[0])), int(rng.integers(0, arr.shape[1]))
    x, y = gt[0] + (c + 0.5) * gt[1], gt[3] + (r + 0.5) * gt[5]
    sc, sr = int((x - 500000) // 10), int((4250000 - y) // 10)
    p = to_wgs.transform(QgsPointXY(x, y))
    lc, lr = (p.x() - 26.95) / 0.0005, (38.45 - p.y()) / 0.0005
    if abs(lc - round(lc)) < 0.3 or abs(lr - round(lr)) < 0.3:
        continue
    if not (0 <= sc < 600 and 0 <= sr < 600):
        continue
    sv = sarr[sr, sc]
    lv = larr[int(lr), int(lc)]
    if not inside.contains(QgsGeometry.fromPointXY(p)):
        continue
    if sv == -9999 or lv == 255:
        expected = None
    else:
        s1 = SCORES[int(np.searchsorted(BREAKS, sv, side="right"))]
        expected = 0.6 * s1 + 0.4 * CATS[float(lv)]
    tested += 1
    got = None if arr[r, c] == M.OUT_NODATA else float(arr[r, c])
    if (expected is None) != (got is None) or (expected is not None and abs(expected - got) > 1e-4):
        wrong += 1
check(tested > 500 and wrong <= tested * 0.002, f"pixel values match hand calculation ({wrong}/{tested} off)")
west = arr[:, 0]
check((west == M.OUT_NODATA).all(), "pixels outside a criterion are NoData by default")
ds = None
sds = None

params_ig, _, _ = prepare(state(selected_only=True, ignore_missing=True,
                                output=os.path.join(tmp, "yoksay.tif")))
task_ig, ok_ig = run_task(params_ig)
ids = gdal.Open(params_ig.out_path)
a2 = ids.GetRasterBand(1).ReadAsArray()
ids = None
check(ok_ig and (a2 != M.OUT_NODATA).sum() > (arr != M.OUT_NODATA).sum(),
      "ignore missing scores pixels with remaining criteria")

params_s, _, _ = prepare(state(selected_only=True, sensitivity=20, output=os.path.join(tmp, "duyarlilik.tif")))
task_s, ok_s = run_task(params_s)
sds = gdal.Open(params_s.out_path)
same = np.array_equal(sds.GetRasterBand(1).ReadAsArray(), arr)
sds = None
check(ok_s and same, "sensitivity does not change the result")
check([(i, round(w, 4)) for i, w, _ in task_s.out.sensitivity] == [(0, .48), (0, .72), (1, .32), (1, .48)],
      f"sensitivity weights {task_s.out.sensitivity}")
direct = []
base_class = M.result_class_index(arr[valid].astype(np.float64).round(5), 1, 5)
for w1 in (48.0, 72.0):
    crit = state()["criteria"]
    ps, _, _ = prepare(state(selected_only=True, output=os.path.join(tmp, f"w{int(w1)}.tif"),
                             criteria=[dict(crit[0], weight=w1), dict(crit[1], weight=100 - w1)]))
    run_task(ps)
    wds = gdal.Open(ps.out_path)
    other = wds.GetRasterBand(1).ReadAsArray()[valid].astype(np.float64).round(5)
    wds = None
    direct.append(int((M.result_class_index(other, 1, 5) != base_class).sum()))
check([c for _, _, c in task_s.out.sensitivity[:2]] == direct,
      f"changed pixels equal separate runs {direct}")

params_c, _, _ = prepare(state(selected_only=True, output=os.path.join(tmp, "iptal.tif")))
task_c, ok_c = run_task(params_c, cancel=True)
check(ok_c is False and not task_c.error, "cancel reported as cancel")
check(not os.path.exists(params_c.out_path) and not os.path.exists(task_c.tmp or ""), "cancel removed files")

before = set(project.mapLayers())
crs_before = project.crs().authid()
lyr = L.add_result(out_tif, 1, 5)
check(lyr.isValid() and lyr.renderer().type() == "singlebandpseudocolor", "result styled")
items = lyr.renderer().shader().rasterShaderFunction().colorRampItemList()
check(len(items) == 5 and items[0].label.startswith("Çok düşük"), "five labelled classes")
shader = lyr.renderer().shader()
shown = []
for limit in M.result_bounds(1, 5)[1:]:
    _, red, green, blue, _ = shader.shade(float(np.float32(limit)))
    shown.append(QColor(red, green, blue).name())
check(shown == M.RESULT_COLORS, f"scores on a class limit drawn in the counted class {shown}")
L.style_result(lyr, 1, 5, M.RISK)
items = lyr.renderer().shader().rasterShaderFunction().colorRampItemList()
check(items[4].color.name() == M.RESULT_COLORS[0] and items[4].label.startswith("Çok yüksek"),
      "risk map shows high scores in red")
L.style_result(lyr, 1, 5)
grp = project.layerTreeRoot().findGroup(L.GROUP_NAME)
check(grp is not None and grp.findLayer(lyr.id()) is not None, "result in GeoRehber group")
check(QgsMapLayerLegendUtils.legendNodeOrder(grp.findLayer(lyr.id())) == [1, 2, 3, 4, 5],
      "band name row hidden in legend")
check(set(project.mapLayers()) >= before, "no user layer removed")
check(project.crs().authid() == crs_before, "project CRS unchanged")
check(aoi.selectedFeatureIds() == [1], "user selection unchanged")
refused("output open in project refused", selected_only=True)


names = ["Eğim", "Arazi", "Yola uzaklık", "Yağış"]
dlg = AhpDialog(names)
check(len(dlg.combos) == 6 and not dlg.apply_button.isEnabled(), "AHP needs every comparison")
for combo, v in zip(dlg.combos, [2, 4, 1 / 8, 2, 4, 2]):
    combo.set_value(v)
check(dlg.result is not None and not dlg.result.consistent and dlg.suggestion[:2] == (0, 3),
      f"contradicting row found (CR {dlg.result.cr:.2f})")
dlg.show_suggestion()
dlg.combos[2].set_value(dlg.suggestion[2])
check(dlg.result.consistent and dlg.suggestion is None, f"corrected row is consistent (CR {dlg.result.cr:.3f})")
check(dlg.table.item(1, 0).text() == "1/2" and dlg.table.item(0, 1).text() == "2", "reciprocal shown in matrix")
dlg.clear()
check(dlg.result is None and not dlg.apply_button.isEnabled(), "clear empties comparisons")
dlg.deleteLater()


class Bar:
    def __init__(self):
        self.bar = QgsMessageBar()

    def pushMessage(self, *a):
        print("   messageBar:", a[1])

    def createMessage(self, title, text):
        print("   messageBar:", text)
        return self.bar.createMessage(title, text)

    def pushWidget(self, *a):
        self.bar.pushWidget(*a)


class FakeIface:
    def __init__(self):
        self.win = QMainWindow()
        self.help = self.win.menuBar().addMenu("Help")
        self.bar = Bar()

    def mainWindow(self):
        return self.win

    def helpMenu(self):
        return self.help

    def addToolBar(self, name):
        return self.win.addToolBar(name)

    def messageBar(self):
        return self.bar


warnings = []
QMessageBox.warning = staticmethod(lambda *a, **k: warnings.append(a[2] if len(a) > 2 else a))
QMessageBox.information = staticmethod(lambda *a, **k: None)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
iface = FakeIface()
settings_file = os.path.join(tmp, "ayarlar.json")
for round_ in range(2):
    p = classFactory(iface)
    p.initGui()
    check(len(iface.win.menuBar().findChildren(QMenu, common.MENU_NAME)) == 1
          and len(iface.win.findChildren(QToolBar, common.TOOLBAR_NAME)) == 1,
          f"round {round_}: one GeoRehber menu and toolbar")
    p.show_dialog()
    d = p.dialog
    out_r = os.path.join(tmp, f"eklenti_{round_}.tif")
    if round_ == 0:
        d.rows[0].layer_combo.setLayer(slope)
        d.rows[1].layer_combo.setLayer(land)
        check(not any(b.autoDefault() for b in d.findChildren(QPushButton) if b is not d.run_button),
              "Enter key does not press another button")
        d.go_next()
        check(d.stack.currentIndex() == 1, "criteria page passed")
        d.aoi_combo.setLayer(aoi)
        d.selected_check.setChecked(True)
        check(d.crs_widget.crs().authid() == "EPSG:32635" and abs(d.res_spin.value() - 10) < 0.01,
              f"area page defaults follow selected AOI ({d.crs_widget.crs().authid()}, {d.res_spin.value()})")
        d.out_widget.setFilePath(out_r)
        d.go_next()
        check(wait_for(lambda: d.stats_task is None and len(d.panels) == 2), "statistics computed in background")
        check(d.stack.currentIndex() == 2 and d.next_button.isEnabled(), "classes page ready")
        panels = list(d.panels.values())
        check(panels[1].kind() == M.CATEGORICAL, "raster with RAT starts as categorical")
        check(panels[0].table.rowCount() == 5, "five continuous classes by default")
        panels[0].reverse()
        check(panels[0].scores() == [5, 4, 3, 2, 1], "reverse scores")
        panels[0].kind_combo.setCurrentIndex(1)
        check(panels[0].kind() == M.CONTINUOUS and panels[0].warn.isVisible(), "categorical refused for slope")
        panels[0].method_combo.setCurrentIndex(panels[0].method_combo.findData(M.EQUAL))
        panels[0].n_spin.setValue(4)
        check(panels[0].table.rowCount() == 4, "class count change rebuilds table")
        panels[0].table.item(0, 1).setText("1250")
        check(panels[0].inner[0] == 1250 and panels[0].table.item(0, 1).text() == "1250",
              "large limit has no separator")
        panels[0].table.item(0, 1).setText("7,5")
        check(panels[0].inner[0] == 7.5 and panels[0].table.item(1, 0).text() == "7,5", "edit upper bound")
        d.go_next()
        check(d.stack.currentIndex() == 3 and abs(d.total_weight() - 100) < 0.01, "equal weights by default")
        check(d.ahp_result() is None and not d.ahp_label.text(), "equal weights not reported as AHP")
        spin = list(d.weight_spins.values())[0]
        spin.lineEdit().setText("%12.5")
        spin.interpretText()
        dot = spin.value()
        spin.lineEdit().setText("%12,5")
        spin.interpretText()
        check(dot == spin.value() == 12.5 and spin.text() == "%12,5", f"decimal point and comma accepted ({spin.text()})")
        wheel = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        spin.clearFocus()
        app.sendEvent(spin, wheel)
        check(spin.value() == 12.5, "wheel over an unfocused field changes nothing")
        d.apply_comparisons([3.0])
        check([s.value() for s in d.weight_spins.values()] == [75, 25] and d.ahp_result() is not None,
              "AHP weights applied")
        list(d.weight_spins.values())[0].setValue(70)
        check(d.ahp_result() is None and not d.ahp_label.text(), "manual edit ends AHP label")
        d.go_next()
        check(d.stack.currentIndex() == 3, "weights must total 100")
        d.apply_comparisons([1 / 3])
        d.type_combo.setCurrentIndex(1)
        d.sens_check.setChecked(True)
        d.go_next()
        check(d.stack.currentIndex() == 4 and "Eğim" in d.summary.toHtml(), "summary page")
        with open(settings_file, "w", encoding="utf-8") as f:
            f.write(S.dump(d.settings_dict()))
        saved = json.load(open(settings_file, encoding="utf-8"))
        check(sorted(saved["criteria"][1]["categories"]) == ["0", "1", "2", "3"] and
              saved["criteria"][0]["breaks"][0] == 7.5, "settings saved with breaks and categories")
    else:
        check(d.apply_settings_file(settings_file), "settings loaded")
        d.out_widget.setFilePath(out_r)
        d.go_next()
        d.go_next()
        check(wait_for(lambda: d.stats_task is None and len(d.panels) == 2), "statistics after load")
        panels = list(d.panels.values())
        check(panels[0].table.rowCount() == 4 and panels[0].inner[0] == 7.5, "loaded breaks applied")
        check(panels[1].kind() == M.CATEGORICAL, "loaded categorical applied")
        d.go_next()
        d.go_next()
        check(d.stack.currentIndex() == 4, "summary after load")
        check([s.value() for s in d.weight_spins.values()] == [25, 75] and d.ahp_result() is not None
              and d.type_combo.currentData() == M.RISK and d.sens_check.isChecked(), "AHP restored from file")
    d.run_button.click()
    check(p.task is not None and d.cancel_button.isVisible() and not d.run_button.isVisible(),
          f"round {round_}: task started, run hidden")
    check(wait_for(lambda: p.task is None), f"round {round_}: task done")
    check(os.path.exists(out_r), f"round {round_}: output written")
    rep = os.path.join(tmp, f"eklenti_{round_}_rapor.html")
    text = open(rep, encoding="utf-8").read() if os.path.exists(rep) else ""
    check(all(t in text for t in ("AHP ikili karşılaştırma", "%75", "Ağırlık duyarlılığı", "Alan (ha)", "Saaty")),
          f"round {round_}: report has AHP, sensitivity and areas")
    check(iface.bar.bar.currentItem() is not None and
          any(b.text() == "Raporu aç" for b in iface.bar.bar.findChildren(QPushButton)),
          f"round {round_}: report button shown")
    p.unload()
    app.processEvents()
    check(not iface.win.menuBar().findChildren(QMenu, common.MENU_NAME), f"round {round_}: menu removed")

with open(settings_file, encoding="utf-8") as f:
    turkish_settings = f.read()
p = classFactory(iface)
p.initGui()
p.show_dialog()
p.change_language("en")
app.processEvents()
check(p.dialog.windowTitle() == "GeoRehber Risk & Suitability Analysis" and p.action.text() ==
      "Risk && Suitability Analysis", "empty dialog reopened in English")
p.dialog.apply_settings_file(settings_file)
out_e = os.path.join(tmp, "english.tif")
p.dialog.out_widget.setFilePath(out_e)
p.dialog.go_next()
p.dialog.go_next()
wait_for(lambda: p.dialog.stats_task is None and len(p.dialog.panels) == 2)
p.dialog.go_next()
spin = list(p.dialog.weight_spins.values())[0]
check(spin.text() == "25%", f"English percent sign ({spin.text()})")
spin.lineEdit().setText("25.5%")
spin.interpretText()
check(spin.value() == 25.5 and spin.text() == "25.5%", f"English decimal point ({spin.text()})")
p.dialog.apply_comparisons([1 / 3])
p.dialog.panels[list(p.dialog.panels)[0]].score_spins[0].setValue(4.25)
before_dict = p.dialog.settings_dict()
for name, title in (("tr", "Adım 4 / 5: Ağırlıklar"), ("en", "Step 4 of 5: Weights")):
    p.change_language(name)
    app.processEvents()
    after_dict = p.dialog.settings_dict()
    check(p.dialog.step_label.text() == title, f"{name}: same step after switching ({p.dialog.step_label.text()})")
    check(after_dict == before_dict, f"{name}: nothing lost after switching")
    check(p.dialog.ahp_result() is not None, f"{name}: AHP kept")
p.dialog.go_next()
left = {w.text() for w in p.dialog.findChildren(QPushButton)} | {p.dialog.summary.toPlainText()}
turkish = [t for t in left if any(c in t.replace("Eğim", "").replace("çalışma", "") for c in "ğışİŞĞ")]
check(not turkish, f"no Turkish text left in the summary and buttons {turkish}")
p.dialog.run_button.click()
check(not p.dialog.language_link.isEnabled(), "language fixed while running")
p.change_language("tr")
check(language.current() == "en", "language does not change while running")
check(wait_for(lambda: p.task is None), "English run done")
rep = os.path.join(tmp, "english_report.html")
text = open(rep, encoding="utf-8").read() if os.path.exists(rep) else ""
check(all(t in text for t in ("AHP pairwise comparison", "75%", "Weight sensitivity", "Area (ha)",
                             "<html lang='en'>")),
      "English report")
plain = text.replace("Eğim", "").replace("Çoban", "").replace("Ágoston", "")
check(text and not any(c in plain for c in "ğışİŞĞ"), "no Turkish text in the English report")
result_e = [x for x in project.mapLayers().values() if x.name() == "english"]
items = result_e[0].renderer().shader().rasterShaderFunction().colorRampItemList() if result_e else []
check(len(items) == 5 and items[0].label.startswith("Very low (1 – 1.8)"), "English legend")
check(project.layerTreeRoot().findGroup("GeoRehber – Risk & Suitability") is None, "existing result group reused")
QgsSettings().setValue(common.LANGUAGE_KEY, "tr")
p.show_dialog()
check(p.dialog.windowTitle() == "GeoRehber Risk & Uygunluk Analizi", "language changed in another plugin is followed")
p.dialog._show_page(3)
out_t = os.path.join(tmp, "turkce.tif")
p.dialog.out_widget.setFilePath(out_t)
p.dialog.go_next()
p.dialog.run_button.click()
wait_for(lambda: p.task is None)
arrays = []
for name in (out_e, out_t):
    rds = gdal.Open(name)
    arrays.append(rds.GetRasterBand(1).ReadAsArray())
    rds = None
check(np.array_equal(*arrays), "same result in both languages")
p.unload()
with open(settings_file, encoding="utf-8") as f:
    check(f.read() == turkish_settings, "settings file untouched")
if old_language is None:
    QgsSettings().remove(common.LANGUAGE_KEY)
else:
    QgsSettings().setValue(common.LANGUAGE_KEY, old_language)

project.clear()
shutil.rmtree(tmp, ignore_errors=True)
print("\nRESULT:", "FAIL " + str(failures) if failures else "ALL OK")
for w in QApplication.topLevelWidgets():
    w.close()
    w.deleteLater()
app.processEvents()
sys.stdout.flush()
sys.stderr.flush()
app.exitQgis()
os._exit(1 if failures else 0)
