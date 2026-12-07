import os

import numpy as np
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
from .core.language import tr

GROUP_NAME = "GeoRehber – Risk & Uygunluk"
GROUP_NAMES = (GROUP_NAME, "GeoRehber – Risk & Suitability")


def style_result(layer, lo, hi, result_type=model.SUITABILITY):
    bounds = model.result_bounds(lo, hi)
    labels = model.result_labels(lo, hi)
    items = []
    for i, (color, label) in enumerate(zip(model.result_colors(result_type), labels)):
        upper = float("inf") if i == len(labels) - 1 else float(np.float32(bounds[i + 1]))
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


def add_result(path, lo, hi, name=None, result_type=model.SUITABILITY):
    project = QgsProject.instance()
    layer = QgsRasterLayer(path, name or os.path.splitext(os.path.basename(path))[0], "gdal")
    if not layer.isValid():
        raise RuntimeError(tr("Sonuç rasterı açılamadı: {p}").format(p=path))
    style_result(layer, lo, hi, result_type)
    root = project.layerTreeRoot()
    group = next((g for g in map(root.findGroup, GROUP_NAMES) if g is not None), None)
    if group is None:
        group = root.insertGroup(0, tr(GROUP_NAME))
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
        log(tr("Lejant sırası ayarlanamadı: {e}").format(e=e), Qgis.MessageLevel.Warning)
