import os
import traceback

from qgis.core import Qgis, QgsApplication
from qgis.PyQt.QtCore import QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QAction, QMessageBox, QPushButton

from . import common, report
from . import layers as L
from .core import language, model
from .core.language import percent, tr
from .dialog import RiskDialog
from .runner import BIG_PIXELS, UserError, prepare
from .tasks import OverlayTask


class RiskSuitabilityPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dialog = None
        self.task = None
        self.job = {}

    def initGui(self):
        language.use(common.saved_language())
        self.action = QAction(common.icon(), "", self.iface.mainWindow())
        self.action.setObjectName("GeoRehberRiskSuitabilityAction")
        self._translate_action()
        self.action.triggered.connect(self.show_dialog)
        common.add_action(self.iface, self.action)

    @staticmethod
    def name():
        return tr("GeoRehber Risk & Uygunluk")

    def _translate_action(self):
        self.action.setText(tr("Risk & Uygunluk Analizi").replace("&", "&&"))
        self.action.setToolTip(tr("Rasterlarla ağırlıklı risk veya uygunluk analizi"))

    def unload(self):
        if self.task is not None:
            try:
                self.task.on_done = lambda *_: None
                self.task.cancel()
            except RuntimeError:
                pass
            self.task = None
        self._drop_dialog()
        if self.action is not None:
            common.remove_action(self.iface, self.action)
            self.action.deleteLater()
            self.action = None

    def _drop_dialog(self):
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

    def _create_dialog(self):
        self.dialog = RiskDialog(self.iface.mainWindow())
        self.dialog.run_button.clicked.connect(self.run)
        self.dialog.cancel_button.clicked.connect(self.cancel)
        self.dialog.language_chosen.connect(self.change_language)

    def change_language(self, name):
        if self.task is None:
            common.save_language(name)
            QTimer.singleShot(0, self._reopen)

    def _reopen(self):
        if self.action is None or self.task is not None:
            return
        self._translate_action()
        data = self.dialog.transfer() if self.dialog is not None else None
        self._drop_dialog()
        self.show_dialog()
        if data is not None and self.dialog is not None:
            self.dialog.resume(data)

    def show_dialog(self):
        if self.task is None and common.saved_language() != language.current():
            language.use(common.saved_language())
            self._reopen()
            return
        try:
            if self.dialog is None:
                self._create_dialog()
            self.dialog.show()
            self.dialog.raise_()
            self.dialog.activateWindow()
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            QMessageBox.critical(self.iface.mainWindow(), self.name(), tr("Eklenti açılamadı: {e}").format(e=e))

    def _warn(self, text):
        QMessageBox.warning(self.dialog, self.name(), text)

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
        state = d.state()
        params, notes, px = prepare(state)
        targets = [params.out_path] + ([report.report_path(params.out_path)] if state["report"] else [])
        existing = [os.path.basename(t) for t in targets if os.path.exists(t)]
        if existing:
            ans = QMessageBox.question(
                d, self.name(), tr("{f} zaten var. Üzerine yazılsın mı?").format(f=", ".join(existing)))
            if ans != QMessageBox.StandardButton.Yes:
                return False
        if px > BIG_PIXELS:
            ans = QMessageBox.question(
                d, self.name(),
                tr("Sonuç rasterı yaklaşık {n} milyon piksel olacak. İşlem uzun sürebilir, bu sırada "
                   "QGIS'i kullanmaya devam edebilirsiniz. Devam edilsin mi?").format(n=round(px / 1e6)))
            if ans != QMessageBox.StandardButton.Yes:
                return False
        for n in notes:
            self.iface.messageBar().pushMessage(self.name(), n, Qgis.MessageLevel.Warning, 10)
        info, criteria = d.summary_parts(state)
        crs = state["crs"]
        self.job = {"result_type": state["result_type"], "report": state["report"], "info": info,
                    "criteria": criteria, "comparison": d.ahp_result(),
                    "square_metres": not crs.isGeographic() and
                    crs.mapUnits() == Qgis.DistanceUnit.Meters}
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
                self.iface.messageBar().pushMessage(self.name(), tr("İşlem iptal edildi."), Qgis.MessageLevel.Info, 5)
            return
        p = task.p
        try:
            L.add_result(p.out_path, p.score_min, p.score_max, result_type=self.job["result_type"])
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            self._warn(tr("Sonuç katmanı eklenemedi:\n{e}").format(e=e))
            return
        o = task.out
        parts = [f"{tr(model.RESULT_LABELS[i])} {percent(model.format_number(100 * c / o.valid, 1))}"
                 for i, c in enumerate(o.counts)] if o.valid else []
        msg = tr("Analiz tamamlandı: {f}. Ortalama puan {m}.").format(
            f=os.path.basename(p.out_path), m=model.format_number(o.mean))
        if parts:
            msg += " " + ", ".join(parts)
        written = self._write_report(p, o) if self.job["report"] else None
        bar = self.iface.messageBar()
        item = bar.createMessage(self.name(), msg)
        if written:
            button = QPushButton(tr("Raporu aç"))
            button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(written)))
            item.layout().addWidget(button)
        bar.pushWidget(item, Qgis.MessageLevel.Success, 20)

    def _write_report(self, params, out):
        path = report.report_path(params.out_path)
        job = self.job
        try:
            text = report.build(job["info"], job["criteria"], params, out, job["result_type"],
                                job["comparison"], job["square_metres"])
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return path
        except Exception as e:
            common.log(traceback.format_exc(), Qgis.MessageLevel.Critical)
            self._warn(tr("Sonuç rasterı hazır ama rapor yazılamadı:\n{e}").format(e=e))
            return None
