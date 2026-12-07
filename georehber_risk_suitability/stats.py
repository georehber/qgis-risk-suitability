import traceback
from dataclasses import dataclass, field

import numpy as np
from osgeo import gdal
from qgis.core import Qgis, QgsClassificationJenks, QgsTask

from . import common
from .core import model
from .core.language import tr

SAMPLE_MAX_SIDE = 1500
SAMPLE_SIZE = 20000
MAX_CODE_SPAN = 100000


@dataclass
class RasterStats:
    path: str
    band: int
    nodata: object = None
    vmin: float = 0.0
    vmax: float = 0.0
    sample: object = field(default_factory=lambda: np.zeros(0))
    categories: object = None
    labels: dict = field(default_factory=dict)
    error: str = ""

    @property
    def ok(self):
        return not self.error

    @property
    def can_be_categorical(self):
        return self.categories is not None


class _Cancelled(Exception):
    pass


def sample_values(band, nodata, max_side=SAMPLE_MAX_SIDE, size=SAMPLE_SIZE, seed=42):
    w, h = band.XSize, band.YSize
    f = max(w, h) / max_side
    bw, bh = (w, h) if f <= 1 else (max(1, int(w / f)), max(1, int(h / f)))
    arr = band.ReadAsArray(0, 0, w, h, buf_xsize=bw, buf_ysize=bh).astype(np.float64)
    valid = arr[model.valid_mask(arr, nodata)]
    if valid.size > size:
        valid = np.random.default_rng(seed).choice(valid, size, replace=False)
    return valid


def compute_stats(path, band_no, is_canceled=lambda: False):
    st = RasterStats(path, band_no)
    with gdal.ExceptionMgr(useExceptions=True):
        try:
            ds = gdal.Open(path)
        except RuntimeError as e:
            st.error = tr("Dosya açılamadı: {e}").format(e=e)
            return st
        if band_no < 1 or band_no > ds.RasterCount:
            st.error = tr("Rasterda {n}. bant yok.").format(n=band_no)
            return st
        band = ds.GetRasterBand(band_no)
        st.nodata = band.GetNoDataValue()
        try:
            vmin, vmax = band.ComputeRasterMinMax(False)
        except RuntimeError:
            st.error = tr("Rasterda geçerli değer yok (tüm pikseller NoData).")
            return st
        if is_canceled():
            raise _Cancelled()
        st.vmin, st.vmax = float(vmin), float(vmax)
        st.sample = sample_values(band, st.nodata)
        if st.sample.size == 0:
            st.sample = np.array([st.vmin, st.vmax])
        if is_canceled():
            raise _Cancelled()
        integral = bool(np.all(st.sample == np.round(st.sample)))
        if integral and np.unique(st.sample).size <= model.MAX_CATEGORIES and \
                st.vmax - st.vmin <= MAX_CODE_SPAN and st.vmin == round(st.vmin):
            n = int(round(st.vmax - st.vmin)) + 1

            def cb(_c, _m, _d):
                return 0 if is_canceled() else 1
            try:
                hist = band.GetHistogram(st.vmin - 0.5, st.vmax + 0.5, n, 0, 0, callback=cb)
            except RuntimeError:
                if is_canceled():
                    raise _Cancelled()
                raise
            codes = [model.clean(st.vmin + i) for i, c in enumerate(hist) if c > 0]
            if len(codes) <= model.MAX_CATEGORIES:
                st.categories = codes
                st.labels = rat_labels(band)
        ds = None
    return st


def rat_labels(band):
    try:
        rat = band.GetDefaultRAT()
    except RuntimeError:
        return {}
    if rat is None or rat.GetRowCount() == 0:
        return {}
    value_col = label_col = None
    for i in range(rat.GetColumnCount()):
        name = rat.GetNameOfCol(i).lower()
        usage = rat.GetUsageOfCol(i)
        if value_col is None and (usage in (gdal.GFU_MinMax, gdal.GFU_Min) or
                                  name in ("value", "code", "kod", "deger", "değer")):
            value_col = i
        elif label_col is None and rat.GetTypeOfCol(i) == gdal.GFT_String:
            label_col = i
    if value_col is None or label_col is None:
        return {}
    out = {}
    for r in range(rat.GetRowCount()):
        text = rat.GetValueAsString(r, label_col).strip()
        if text:
            out[model.clean(rat.GetValueAsDouble(r, value_col))] = text
    return out


def natural_breaks(values, n):
    values = np.asarray(values, dtype=np.float64)
    k = max(1, min(n, int(np.unique(values).size)))
    if k < 2:
        return []
    classes = QgsClassificationJenks().classes([float(v) for v in values], k)
    return [c.upperBound() for c in classes][:-1]


def compute_breaks(st, method, n):
    if method == model.EQUAL:
        inner = model.equal_breaks(st.vmin, st.vmax, n)
    elif method == model.QUANTILE:
        inner = model.quantile_breaks(st.sample, n)
    else:
        inner = natural_breaks(st.sample, n)
    return model.round_breaks(inner, st.vmin, st.vmax, n)


class StatsTask(QgsTask):
    def __init__(self, jobs, on_done):
        super().__init__(tr("GeoRehber Risk & Uygunluk: raster istatistikleri"), QgsTask.Flag.CanCancel)
        self.jobs = list(jobs)
        self.on_done = on_done
        self.results = {}
        self.error = None

    def run(self):
        try:
            for i, (path, band) in enumerate(self.jobs):
                if self.isCanceled():
                    return False
                self.setProgress(100 * i / max(1, len(self.jobs)))
                self.results[(path, band)] = compute_stats(path, band, self.isCanceled)
            self.setProgress(100)
            return True
        except _Cancelled:
            return False
        except Exception as e:
            self.error = str(e)
            self.trace = traceback.format_exc()
            return False

    def finished(self, ok):
        if self.error:
            common.log(getattr(self, "trace", self.error), Qgis.MessageLevel.Critical)
        try:
            self.on_done(self, ok)
        except Exception:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
