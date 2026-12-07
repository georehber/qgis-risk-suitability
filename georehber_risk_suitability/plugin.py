import os
import traceback

from qgis.core import Qgis, QgsApplication
from qgis.PyQt.QtWidgets import QAction, QMessageBox

from . import common
from . import layers as L
from .core import model
from .dialog import RiskDialog, tr
from .runner import BIG_PIXELS, UserError, prepare
from .tasks import OverlayTask

TITLE = "GeoRehber Risk & Uygunluk"


class RiskSuitabilityPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None
        self.task = None

    def initGui(self):
        self.action = QAction(common.icon(), tr("Risk & Uygunluk Analizi"), self.iface.mainWindow())
        self.action.setObjectName("GeoRehberRiskSuitabilityAction")
        self.action.setToolTip(tr("Rasterlarla ağırlıklı risk veya uygunluk analizi"))
        self.action.triggered.connect(self.show_dialog)
        common.add_action(self.iface, self.action)

    def unload(self):
        if self.task is not None:
            try:
                self.task.on_done = lambda *_: None
                self.task.cancel()
            except RuntimeError:
                pass
            self.task = None
        if self.dialog is not None:
            if self.dialog.stats_task is not None:
                try:
                    self.dialog.stats_task.on_done = lambda *_: None
                    self.dialog.stats_task.cancel()
                except RuntimeError:
                    pass
            self.dialog.current_task = None
            self.dialog.close()
            self.dialog.deleteLater()
            self.dialog = None
        if self.action is not None:
            common.remove_action(self.iface, self.action)
            self.action.deleteLater()
            self.action = None

    def show_dialog(self):
        try:
            if self.dialog is None:
                self.dialog = RiskDialog(self.iface.mainWindow())
                self.dialog.run_button.clicked.connect(self.run)
                self.dialog.cancel_button.clicked.connect(self.cancel)
            self.dialog.show()
            self.dialog.raise_()
            self.dialog.activateWindow()
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            QMessageBox.critical(self.iface.mainWindow(), TITLE, tr("Eklenti açılamadı: {e}").format(e=e))

    def _warn(self, text):
        QMessageBox.warning(self.dialog, TITLE, text)

    def run(self):
        if self.task is not None:
            return
        d = self.dialog
        try:
            started = self._start(d)
        except UserError as e:
            self._warn(str(e))
            return
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            self._warn(tr("Beklenmeyen bir hata oluştu. Ayrıntı: Günlük Mesajları > GeoRehber.\n\n{e}")
                       .format(e=e))
            return
        if started:
            d.save_settings()

    def _start(self, d):
        params, notes, px = prepare(d.state())
        if os.path.exists(params.out_path):
            ans = QMessageBox.question(
                d, TITLE, tr("'{f}' zaten var. Üzerine yazılsın mı?").format(f=os.path.basename(params.out_path)))
            if ans != QMessageBox.StandardButton.Yes:
                return False
        if px > BIG_PIXELS:
            ans = QMessageBox.question(
                d, TITLE,
                tr("Sonuç rasterı yaklaşık {n} milyon piksel olacak. İşlem uzun sürebilir, bu sırada "
                   "QGIS'i kullanmaya devam edebilirsiniz. Devam edilsin mi?").format(n=round(px / 1e6)))
            if ans != QMessageBox.StandardButton.Yes:
                return False
        for n in notes:
            self.iface.messageBar().pushMessage(TITLE, n, Qgis.MessageLevel.Warning, 10)
        task = OverlayTask(params, self._done)
        d.current_task = task
        task.progressChanged.connect(d.on_task_progress)
        self.task = task
        d.set_running(True)
        QgsApplication.taskManager().addTask(task)
        return True

    def cancel(self):
        if self.task is not None:
            self.dialog.cancel_button.setEnabled(False)
            self.dialog.set_progress(self.dialog.progress.value(), tr("İptal ediliyor"))
            self.task.cancel()

    def _done(self, task, ok):
        self.task = None
        if self.dialog is not None:
            self.dialog.set_running(False)
        if not ok:
            if task.error:
                self._warn(tr("Analiz tamamlanamadı:\n{e}").format(e=task.error))
            else:
                self.iface.messageBar().pushMessage(TITLE, tr("İşlem iptal edildi."), Qgis.MessageLevel.Info, 5)
            return
        p = task.p
        try:
            L.add_result(p.out_path, p.score_min, p.score_max)
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            self._warn(tr("Sonuç katmanı eklenemedi:\n{e}").format(e=e))
            return
        o = task.out
        parts = [f"{model.RESULT_LABELS[i]} %{model.format_number(100 * c / o.valid, 1)}"
                 for i, c in enumerate(o.counts)] if o.valid else []
        msg = tr("Analiz tamamlandı: {f}. Ortalama puan {m}.").format(
            f=os.path.basename(p.out_path), m=model.format_number(o.mean))
        if parts:
            msg += " " + ", ".join(parts)
        self.iface.messageBar().pushMessage(TITLE, msg, Qgis.MessageLevel.Success, 12)
