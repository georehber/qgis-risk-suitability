import math
import os

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeatureRequest,
    QgsGeometry,
    QgsProject,
)

from .common import log
from .core import model
from .core.language import tr
from .tasks import Criterion, TaskInput

BIG_PIXELS = 50_000_000
MAX_PIXELS = 2_000_000_000


class UserError(Exception):
    pass


def raster_path(layer):
    if layer is None or not layer.isValid():
        raise UserError(tr("Katman geçerli değil."))
    if layer.providerType() != "gdal":
        raise UserError(tr("'{n}' dosya tabanlı bir raster değil (ör. web servisi). Yalnızca GeoTIFF gibi "
                           "dosya tabanlı rasterlar kullanılabilir.").format(n=layer.name()))
    path = layer.dataProvider().dataSourceUri().split("|")[0]
    if not path or not os.path.exists(path):
        raise UserError(tr("'{n}' katmanının dosyası bulunamadı.").format(n=layer.name()))
    return path


def default_crs(aoi_layer, selected_only=False):
    project = QgsProject.instance()
    pcrs = project.crs()
    if pcrs.isValid() and not pcrs.isGeographic():
        return pcrs
    if aoi_layer is not None and aoi_layer.crs().isValid():
        if not aoi_layer.crs().isGeographic():
            return aoi_layer.crs()
        ext = aoi_layer.extent()
        if selected_only and aoi_layer.selectedFeatureCount():
            ext = aoi_layer.boundingBoxOfSelected()
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        c = QgsCoordinateTransform(aoi_layer.crs(), wgs, project).transformBoundingBox(ext).center()
        return QgsCoordinateReferenceSystem(f"EPSG:{model.utm_epsg(c.x(), c.y())}")
    return pcrs


def native_resolution(layer, crs):
    project = QgsProject.instance()
    if layer.crs() == crs:
        return min(layer.rasterUnitsPerPixelX(), layer.rasterUnitsPerPixelY())
    ext = QgsCoordinateTransform(layer.crs(), crs, project).transformBoundingBox(layer.extent())
    w, h = max(layer.width(), 1), max(layer.height(), 1)
    return min(ext.width() / w, ext.height() / h)


def finest_resolution(layers, crs):
    vals = []
    for lyr in layers:
        try:
            r = native_resolution(lyr, crs)
        except Exception as e:
            log(tr("Çözünürlük okunamadı ({n}): {e}").format(n=lyr.name(), e=e), Qgis.MessageLevel.Warning)
            continue
        if r > 0 and math.isfinite(r):
            vals.append(r)
    return model.round_resolution(min(vals)) if vals else 0.0


def aoi_geometry(layer, selected_only, crs):
    if layer is None or not layer.isValid():
        raise UserError(tr("Lütfen bir çalışma alanı (poligon) katmanı seçin."))
    if not layer.crs().isValid():
        raise UserError(tr("'{n}' katmanının koordinat sistemi tanımlı değil. Katman Özellikleri > Kaynak "
                           "bölümünden tanımlayın.").format(n=layer.name()))
    if selected_only:
        ids = layer.selectedFeatureIds()
        if not ids:
            raise UserError(tr("'Yalnızca seçili objeler' işaretli ama katmanda seçili obje yok."))
        feats = layer.getFeatures(QgsFeatureRequest().setFilterFids(ids))
    else:
        feats = layer.getFeatures()
    geoms = [f.geometry() for f in feats if f.hasGeometry() and not f.geometry().isEmpty()]
    if not geoms:
        raise UserError(tr("Çalışma alanı katmanında geometri yok."))
    g = QgsGeometry.unaryUnion([x.makeValid() for x in geoms])
    if g is None or g.isEmpty():
        raise UserError(tr("Çalışma alanı geometrisi oluşturulamadı."))
    g.transform(QgsCoordinateTransform(layer.crs(), crs, QgsProject.instance()))
    if g.isEmpty() or g.area() <= 0:
        raise UserError(tr("Çalışma alanının alanı sıfır."))
    return g


def open_in_project(path):
    norm = os.path.normcase(os.path.abspath(path))
    for lyr in QgsProject.instance().mapLayers().values():
        src = lyr.source().split("|")[0]
        if src and os.path.normcase(os.path.abspath(src)) == norm:
            return lyr.name()
    return None


def check_output(path):
    if not path:
        raise UserError(tr("Lütfen çıktı dosyasını seçin."))
    if not path.lower().endswith((".tif", ".tiff")):
        path += ".tif"
    folder = os.path.dirname(path)
    if not folder or not os.path.isdir(folder):
        raise UserError(tr("Çıktı klasörü bulunamadı."))
    if not os.access(folder, os.W_OK):
        raise UserError(tr("Çıktı klasörüne yazma izni yok."))
    busy = open_in_project(path)
    if busy:
        raise UserError(tr("Çıktı dosyası QGIS'te açık ('{n}'). Önce o katmanı projeden kaldırın veya başka "
                           "bir ad seçin.").format(n=busy))
    if os.path.exists(path):
        try:
            with open(path, "ab"):
                pass
        except OSError:
            raise UserError(tr("Çıktı dosyası başka bir programda açık. Kapatıp tekrar deneyin."))
    return path


def prepare(state):
    crs = state["crs"]
    if crs is None or not crs.isValid():
        raise UserError(tr("Lütfen geçerli bir hedef koordinat sistemi seçin."))
    res = float(state["resolution"])
    if res <= 0:
        raise UserError(tr("Çözünürlük sıfırdan büyük olmalı."))
    weights = [c["weight"] for c in state["criteria"]]
    if abs(sum(weights) - 100.0) > 0.01:
        raise UserError(tr("Ağırlıkların toplamı %100 olmalı."))
    if any(w <= 0 for w in weights):
        raise UserError(tr("Her kriterin ağırlığı sıfırdan büyük olmalı."))
    out_path = check_output(state["output"])
    aoi = aoi_geometry(state["aoi_layer"], state["selected_only"], crs)

    project = QgsProject.instance()
    notes = []
    criteria = []
    srcs = set()
    for c in state["criteria"]:
        lyr = c["layer"]
        path = raster_path(lyr)
        if (path, c["band"]) in srcs:
            raise UserError(tr("'{n}' aynı bantla iki kez seçilmiş.").format(n=lyr.name()))
        srcs.add((path, c["band"]))
        if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(out_path)):
            raise UserError(tr("Çıktı dosyası, girdi rasterlarından biriyle aynı olamaz."))
        if not lyr.crs().isValid():
            raise UserError(tr("'{n}' katmanının koordinat sistemi tanımlı değil.").format(n=lyr.name()))
        bb = QgsCoordinateTransform(crs, lyr.crs(), project).transformBoundingBox(aoi.boundingBox())
        if not bb.intersects(lyr.extent()):
            raise UserError(tr("'{n}' çalışma alanıyla örtüşmüyor.").format(n=lyr.name()))
        if not lyr.extent().contains(bb):
            notes.append(tr("'{n}' çalışma alanının tamamını kapsamıyor. Kapsanmayan kısımlar sonuçta "
                            "NoData olur.").format(n=lyr.name()))
        criteria.append(model_criterion(c, path))

    bounds = model.snap_bounds(*_bbox(aoi), res)
    width, height = model.grid_size(bounds, res)
    px = width * height
    if px > MAX_PIXELS:
        raise UserError(tr("Çıktı yaklaşık {n} milyon piksel olur. Daha büyük bir çözünürlük değeri "
                           "seçin.").format(n=round(px / 1e6)))
    params = TaskInput(
        criteria=criteria,
        aoi_wkt=aoi.asWkt(),
        target_wkt=crs.toWkt(Qgis.CrsWktVariant.Preferred),
        bounds=bounds,
        res=res,
        width=width,
        height=height,
        out_path=out_path,
        score_min=float(state["score_min"]),
        score_max=float(state["score_max"]),
        ignore_missing=bool(state["ignore_missing"]),
        sensitivity=float(state.get("sensitivity") or 0),
    )
    return params, notes, px


def model_criterion(c, path):
    item = Criterion(name=c["layer"].name(), path=path, band=int(c["band"]), kind=c["kind"],
                     weight=float(c["weight"]))
    if c["kind"] == model.CATEGORICAL:
        if not c["categories"]:
            raise UserError(tr("'{n}' için kategori puanı yok.").format(n=item.name))
        item.categories = {float(k): float(v) for k, v in c["categories"].items()}
    else:
        if not model.validate_inner(c["breaks"]) or len(c["scores"]) != len(c["breaks"]) + 1:
            raise UserError(tr("'{n}' için sınıf sınırları artan sırada olmalı.").format(n=item.name))
        item.inner = [float(b) for b in c["breaks"]]
        item.scores = [float(s) for s in c["scores"]]
    return item


def _bbox(g):
    r = g.boundingBox()
    return r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum()
