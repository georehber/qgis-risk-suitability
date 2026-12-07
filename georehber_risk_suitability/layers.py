import os

from qgis.core import (
    Qgis,
    QgsColorRampShader,
    QgsMapLayerLegendUtils,
    QgsProject,
    QgsRasterLayer,
    QgsRasterShader,
    QgsSingleBandPseudoColorRenderer,
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor

from .common import log
from .core import model

GROUP_NAME = "GeoRehber – Risk & Uygunluk"


def style_result(layer, lo, hi):
    bounds = model.result_bounds(lo, hi)
    labels = model.result_labels(lo, hi)
    items = []
    for i, (color, label) in enumerate(zip(model.RESULT_COLORS, labels)):
        upper = float("inf") if i == len(labels) - 1 else float(bounds[i + 1])
        items.append(QgsColorRampShader.ColorRampItem(upper, QColor(color), label))
    ramp = QgsColorRampShader(float(lo), float(hi))
    ramp.setColorRampType(QgsColorRampShader.Type.Discrete)
    ramp.setColorRampItemList(items)
    shader = QgsRasterShader(float(lo), float(hi))
    shader.setRasterShaderFunction(ramp)
    r = QgsSingleBandPseudoColorRenderer(layer.dataProvider(), 1, shader)
    r.setClassificationMin(float(lo))
    r.setClassificationMax(float(hi))
    layer.setRenderer(r)


def add_result(path, lo, hi, name=None):
    project = QgsProject.instance()
    layer = QgsRasterLayer(path, name or os.path.splitext(os.path.basename(path))[0], "gdal")
    if not layer.isValid():
        raise RuntimeError(f"Sonuç rasterı açılamadı: {path}")
    style_result(layer, lo, hi)
    root = project.layerTreeRoot()
    group = root.findGroup(GROUP_NAME)
    if group is None:
        group = root.insertGroup(0, GROUP_NAME)
    project.addMapLayer(layer, False)
    node = group.insertLayer(0, layer)
    only_class_items(node, layer)
    return layer


def only_class_items(node, layer):
    try:
        wanted = {i.label for i in layer.renderer().shader().rasterShaderFunction().colorRampItemList()}
        nodes = layer.legend().createLayerTreeModelLegendNodes(node)
        order = [i for i, n in enumerate(nodes) if n.data(Qt.ItemDataRole.DisplayRole) in wanted]
        if order and len(order) < len(nodes):
            QgsMapLayerLegendUtils.setLegendNodeOrder(node, order)
    except Exception as e:
        log(f"Lejant sırası ayarlanamadı: {e}", Qgis.MessageLevel.Warning)
