import os

from qgis.core import Qgis, QgsApplication, QgsMessageLog, QgsSettings
from qgis.PyQt.QtCore import QLocale, Qt
from qgis.PyQt.QtGui import QIcon, QPalette
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QMenu, QToolBar, QVBoxLayout, QWidget

from .core import language
from .core.language import tr

MENU_NAME = "GeoRehberMenu"
TOOLBAR_NAME = "GeoRehberToolBar"
LOG_TAG = "GeoRehber"
LANGUAGE_KEY = "georehber/language"
HELP_URL = "https://georehber.com/qgis-eklentileri.html"

_DIR = os.path.dirname(__file__)
ICON_DIR = os.path.join(_DIR, "resources", "icons")


def saved_language():
    chosen = QgsSettings().value(LANGUAGE_KEY, "") or ""
    if chosen in language.LANGUAGES:
        return chosen
    names = [str(QgsApplication.locale())] + list(QLocale.system().uiLanguages())
    return "tr" if any(n.lower().startswith("tr") for n in names) else "en"


def save_language(name):
    QgsSettings().setValue(LANGUAGE_KEY, name)
    language.use(name)


def icon(name="icon.svg"):
    return QIcon(os.path.join(ICON_DIR, name))


def log(message, level=Qgis.MessageLevel.Info):
    QgsMessageLog.logMessage(str(message), LOG_TAG, level)


def _menu(iface, create=True):
    bar = iface.mainWindow().menuBar()
    for m in bar.findChildren(QMenu, MENU_NAME):
        return m
    if not create:
        return None
    m = QMenu("GeoRehber", bar)
    m.setObjectName(MENU_NAME)
    help_menu = iface.helpMenu()
    if help_menu is not None:
        bar.insertMenu(help_menu.menuAction(), m)
    else:
        bar.addMenu(m)
    return m


def _toolbar(iface, create=True):
    win = iface.mainWindow()
    for t in win.findChildren(QToolBar, TOOLBAR_NAME):
        return t
    if not create:
        return None
    t = iface.addToolBar("GeoRehber")
    t.setObjectName(TOOLBAR_NAME)
    t.setToolTip("GeoRehber")
    return t


def add_action(iface, action):
    _menu(iface).addAction(action)
    _toolbar(iface).addAction(action)


def remove_action(iface, action):
    m = _menu(iface, create=False)
    if m is not None:
        m.removeAction(action)
        if not m.actions():
            iface.mainWindow().menuBar().removeAction(m.menuAction())
            m.setObjectName("")
            m.deleteLater()
    t = _toolbar(iface, create=False)
    if t is not None:
        t.removeAction(action)
        if not t.actions():
            iface.mainWindow().removeToolBar(t)
            t.setObjectName("")
            t.deleteLater()


def state_color(widget, state):
    dark = widget.palette().color(QPalette.ColorRole.Window).lightness() < 128
    return {"ok": ("#067a2a", "#4cc777"), "warning": ("#a84b00", "#f0a030"),
            "error": ("#b2182b", "#ff8080")}[state][dark]


def header(title, subtitle=""):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 4)
    logo = QLabel()
    logo.setPixmap(QIcon(os.path.join(ICON_DIR, "logo.svg")).pixmap(36, 36))
    logo.setFixedSize(38, 38)
    h.addWidget(logo)
    v = QVBoxLayout()
    v.setSpacing(0)
    t = QLabel(f"<b style='font-size:13pt'>{title}</b>")
    v.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setWordWrap(True)
        s.setEnabled(False)
        v.addWidget(s)
    h.addLayout(v, 1)
    return w


def help_link(text=None):
    lbl = QLabel(f"<a href='{HELP_URL}'>{text or tr('Yardım')}</a>")
    lbl.setOpenExternalLinks(True)
    lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    return lbl


def language_link(on_change):
    other, text = ("en", "English") if language.current() == "tr" else ("tr", "Türkçe")
    lbl = QLabel(f"<a href='{other}'>{text}</a>")
    lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    lbl.linkActivated.connect(on_change)
    return lbl
