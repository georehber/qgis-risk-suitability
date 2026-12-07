import os
import shutil
import tempfile
import traceback
from dataclasses import dataclass, field

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import Qgis, QgsTask

from . import common
from .core import model
from .core.language import tr

STRIP_PIXELS = 2_000_000
OVERVIEW_PIXELS = 4_000_000


@dataclass
class Criterion:
    name: str
    path: str
    band: int
    kind: str
    weight: float
    inner: list = field(default_factory=list)
    scores: list = field(default_factory=list)
    categories: dict = field(default_factory=dict)


@dataclass
class TaskInput:
    criteria: list
    aoi_wkt: str
    target_wkt: str
    bounds: tuple
    res: float
    width: int
    height: int
    out_path: str
    score_min: float
    score_max: float
    ignore_missing: bool = False
    sensitivity: float = 0.0


@dataclass
class TaskOutput:
    counts: list = field(default_factory=list)
    valid: int = 0
    vmin: float = 0.0
    vmax: float = 0.0
    mean: float = 0.0
    sensitivity: list = field(default_factory=list)
    sensitivity_pixels: int = 0


class _Cancelled(Exception):
    pass


class OverlayTask(QgsTask):
    def __init__(self, params, on_done):
        super().__init__(tr("GeoRehber Risk & Uygunluk Analizi"), QgsTask.Flag.CanCancel)
        self.p = params
        self.on_done = on_done
        self.out = TaskOutput()
        self.error = None
        self.step_text = ""
        self.tmp = None
        n = len(params.criteria)
        self.steps = [(0, 2, tr("Çalışma alanı hazırlanıyor"))]
        span = 58 / max(n, 1)
        for i, c in enumerate(params.criteria):
            self.steps.append((2 + span * i, 2 + span * (i + 1), tr("'{n}' hizalanıyor").format(n=c.name)))
        self.steps.append((60, 95, tr("Puanlar hesaplanıyor")))
        self.steps.append((95, 100, tr("Önizleme katmanları oluşturuluyor")))

    def _step(self, i):
        lo, _, text = self.steps[i]
        self.step_text = text
        self.setProgress(lo)
        if self.isCanceled():
            raise _Cancelled()

    def _cb(self, i):
        lo, hi, _ = self.steps[i]

        def cb(complete, _msg, _data):
            self.setProgress(lo + (hi - lo) * complete)
            return 0 if self.isCanceled() else 1
        return cb

    def run(self):
        try:
            with gdal.ExceptionMgr(useExceptions=True), ogr.ExceptionMgr(useExceptions=True), \
                    osr.ExceptionMgr(useExceptions=True):
                self.tmp = tempfile.mkdtemp(prefix="georehber_risk_")
                self._step(0)
                aoi = self._write_aoi()
                aligned = []
                for i, c in enumerate(self.p.criteria, 1):
                    self._step(i)
                    aligned.append(self._align(c, aoi, i))
                self._step(len(self.steps) - 2)
                self._combine(aligned)
                self._step(len(self.steps) - 1)
                self._overviews()
            self.setProgress(100)
            return True
        except _Cancelled:
            return False
        except Exception as e:
            if self.isCanceled():
                return False
            self.error = str(e)
            self.trace = traceback.format_exc()
            return False

    def _write_aoi(self):
        path = os.path.join(self.tmp, "alan.gpkg")
        srs = osr.SpatialReference()
        srs.ImportFromWkt(self.p.target_wkt)
        srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
        lyr = ds.CreateLayer("alan", srs, ogr.wkbMultiPolygon)
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.ForceToMultiPolygon(ogr.CreateGeometryFromWkt(self.p.aoi_wkt)))
        lyr.CreateFeature(f)
        f = None
        ds = None
        return path

    def _align(self, c, aoi, step):
        out_path = os.path.join(self.tmp, f"kriter_{step}.tif")
        src = gdal.Open(c.path)
        opts = gdal.WarpOptions(
            format="GTiff",
            dstSRS=self.p.target_wkt,
            outputBounds=self.p.bounds,
            width=self.p.width,
            height=self.p.height,
            srcBands=[c.band],
            outputType=gdal.GDT_Float32,
            dstNodata=float("nan"),
            resampleAlg="near" if c.kind == model.CATEGORICAL else "bilinear",
            cutlineDSName=aoi,
            cutlineLayer="alan",
            multithread=True,
            creationOptions=["TILED=YES", "BIGTIFF=IF_SAFER"],
            callback=self._cb(step),
        )
        out = gdal.Warp(out_path, src, options=opts)
        src = None
        if self.isCanceled():
            out = None
            raise _Cancelled()
        if out is None:
            raise RuntimeError(tr("'{n}' hizalanamadı.").format(n=c.name))
        out = None
        return out_path

    def _combine(self, aligned):
        p = self.p
        weights = model.normalize_weights([c.weight for c in p.criteria])
        srcs = [gdal.Open(path) for path in aligned]
        bands = [ds.GetRasterBand(1) for ds in srcs]
        _remove(p.out_path)
        drv = gdal.GetDriverByName("GTiff")
        out = drv.Create(p.out_path, p.width, p.height, 1, gdal.GDT_Float32,
                         ["COMPRESS=DEFLATE", "PREDICTOR=3", "TILED=YES", "BIGTIFF=IF_SAFER"])
        out.SetGeoTransform(srcs[0].GetGeoTransform())
        out.SetProjection(srcs[0].GetProjection())
        ob = out.GetRasterBand(1)
        ob.SetNoDataValue(model.OUT_NODATA)
        rows = max(1, min(p.height, STRIP_PIXELS // max(p.width, 1)))
        counts = np.zeros(5, dtype=np.int64)
        total, valid, vmin, vmax = 0.0, 0, np.inf, -np.inf
        lo, hi, _ = self.steps[-2]
        cases = self._sensitivity_cases(weights)
        changed = np.zeros(len(cases), dtype=np.int64)
        compared = 0
        for y in range(0, p.height, rows):
            if self.isCanceled():
                raise _Cancelled()
            h = min(rows, p.height - y)
            comb = model.Combiner((h, p.width), p.ignore_missing)
            layers = []
            for c, w, b in zip(p.criteria, weights, bands):
                arr = b.ReadAsArray(0, y, p.width, h)
                ok = np.isfinite(arr)
                if c.kind == model.CATEGORICAL:
                    scored = model.reclass_categorical(arr, ok, c.categories)
                else:
                    scored = model.reclass_continuous(arr, ok, c.inner, c.scores)
                comb.add(scored, w)
                if cases:
                    layers.append(scored)
            res = comb.result()
            if cases:
                full = ~comb.missing
                base = res[full]
                compared += int(base.size)
                before = model.result_class_index(base, p.score_min, p.score_max)
                for k, (i, new) in enumerate(cases):
                    if self.isCanceled():
                        raise _Cancelled()
                    after = model.shifted_score(base, layers[i][full].astype(np.float64), weights[i], new)
                    changed[k] += int(np.count_nonzero(
                        model.result_class_index(after, p.score_min, p.score_max) != before))
            good = np.isfinite(res)
            if good.any():
                vals = res[good]
                counts += model.result_class_counts(vals, p.score_min, p.score_max)
                total += float(vals.sum())
                valid += int(vals.size)
                vmin = min(vmin, float(vals.min()))
                vmax = max(vmax, float(vals.max()))
            res[~good] = model.OUT_NODATA
            ob.WriteArray(res.astype(np.float32), 0, y)
            self.setProgress(lo + (hi - lo) * min(1.0, (y + h) / p.height))
        ob.FlushCache()
        ob = None
        out = None
        bands = None
        srcs = None
        if valid == 0:
            raise RuntimeError(tr("Sonuçta hiç geçerli piksel yok. Kriterlerin çalışma alanıyla "
                                  "örtüştüğünden ve NoData değerlerinden emin olun."))
        self.out = TaskOutput(counts.tolist(), valid, vmin, vmax, total / valid)
        self.out.sensitivity_pixels = compared
        self.out.sensitivity = [(i, new, int(c)) for (i, new), c in zip(cases, changed)]

    def _sensitivity_cases(self, weights):
        change = self.p.sensitivity / 100.0
        if change <= 0 or len(weights) < 2:
            return []
        return [(i, model.shifted_weights(weights, i, 1 + sign * change)[i])
                for i in range(len(weights)) for sign in (-1, 1)]

    def _overviews(self):
        if self.p.width * self.p.height < OVERVIEW_PIXELS:
            return
        ds = gdal.Open(self.p.out_path, gdal.GA_Update)
        levels = []
        f = 2
        while max(self.p.width, self.p.height) / f >= 256:
            levels.append(f)
            f *= 2
        if levels:
            ds.BuildOverviews("AVERAGE", levels, callback=self._cb(len(self.steps) - 1))
        ds = None
        if self.isCanceled():
            raise _Cancelled()

    def finished(self, ok):
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
        if not ok:
            _remove(self.p.out_path)
            if self.error:
                common.log(getattr(self, "trace", self.error), Qgis.MessageLevel.Critical)
        try:
            self.on_done(self, ok)
        except Exception:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)


def _remove(path):
    for p in (path, path + ".aux.xml", path + ".ovr"):
        if p and os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass
