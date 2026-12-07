from .english import STRINGS

LANGUAGES = ("tr", "en")
_state = {"language": "tr"}


def current():
    return _state["language"]


def use(language):
    _state["language"] = language if language in LANGUAGES else "en"


def tr(text):
    return text if current() == "tr" else STRINGS.get(text, text)


def percent(text):
    return f"%{text}" if current() == "tr" else f"{text}%"
