from qgis.PyQt.QtCore import QLocale, Qt
from qgis.PyQt.QtWidgets import QComboBox, QDoubleSpinBox, QSpinBox

from .core import language


class _FocusWheel:
    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class ComboBox(_FocusWheel, QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


class IntSpin(_FocusWheel, QSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


class NumberSpin(_FocusWheel, QDoubleSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        turkish = language.current() == "tr"
        self.point, self.other = (",", ".") if turkish else (".", ",")
        locale = QLocale(QLocale.Language.Turkish if turkish else QLocale.Language.English)
        locale.setNumberOptions(QLocale.NumberOption.OmitGroupSeparator | QLocale.NumberOption.RejectGroupSeparator)
        self.setLocale(locale)

    def textFromValue(self, value):
        text = f"{value:.{self.decimals()}f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return "0" if text == "-0" else text.replace(".", self.point)

    def valueFromText(self, text):
        return super().valueFromText(text.replace(self.other, self.point))

    def validate(self, text, pos):
        return super().validate(text.replace(self.other, self.point), pos)


def show_percent(spin, sign=""):
    if language.current() == "tr":
        spin.setPrefix(sign + "%")
    else:
        spin.setPrefix(sign)
        spin.setSuffix("%")
