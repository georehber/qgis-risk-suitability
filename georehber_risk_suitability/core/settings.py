import json
import math

from . import ahp, model
from .language import tr

FORMAT = "georehber-risk-suitability"
VERSION = 1


class SettingsError(Exception):
    pass


def dump(data):
    payload = {"format": FORMAT, "version": VERSION}
    payload.update(data)
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _num(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SettingsError(tr("'{n}' sayı olmalı.").format(n=name))
    return float(value)


def load(text):
    try:
        data = json.loads(text)
    except ValueError as e:
        raise SettingsError(tr("Dosya okunamadı (geçerli bir JSON değil): {e}").format(e=e))
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise SettingsError(tr("Bu dosya bir GeoRehber Risk & Uygunluk ayar dosyası değil."))
    if data.get("version") != VERSION:
        raise SettingsError(tr("Desteklenmeyen ayar dosyası sürümü: {v}").format(v=data.get("version")))
    out = {
        "aoi": data.get("aoi") or {},
        "crs": str(data.get("crs") or ""),
        "resolution": _num(data.get("resolution", 0), "resolution"),
        "score_min": _num(data.get("score_min", 1), "score_min"),
        "score_max": _num(data.get("score_max", 5), "score_max"),
        "ignore_missing": bool(data.get("ignore_missing", False)),
        "output": str(data.get("output") or ""),
        "result_type": data.get("result_type") if data.get("result_type") in model.RESULT_TYPES
        else model.SUITABILITY,
        "report": bool(data.get("report", True)),
        "sensitivity": bool(data.get("sensitivity", False)),
        "sensitivity_percent": min(50, max(1, int(_num(data.get("sensitivity_percent", 10),
                                                       "sensitivity_percent")))),
        "ahp": [],
        "criteria": [],
    }
    if out["score_max"] <= out["score_min"]:
        raise SettingsError(tr("Puan aralığı geçersiz."))
    crit = data.get("criteria")
    if not isinstance(crit, list) or not crit:
        raise SettingsError(tr("Dosyada kriter yok."))
    for i, c in enumerate(crit, 1):
        if not isinstance(c, dict) or not c.get("source"):
            raise SettingsError(tr("{i}. kriterin kaynağı eksik.").format(i=i))
        kind = c.get("kind", model.CONTINUOUS)
        if kind not in (model.CONTINUOUS, model.CATEGORICAL):
            raise SettingsError(tr("{i}. kriterin türü geçersiz: {k}").format(i=i, k=kind))
        item = {
            "source": str(c["source"]),
            "name": str(c.get("name") or ""),
            "band": int(c.get("band", 1)),
            "kind": kind,
            "method": c.get("method", model.JENKS) if c.get("method") in model.METHODS else model.JENKS,
            "classes": int(c.get("classes", 5)),
            "weight": _num(c.get("weight", 0), "weight"),
        }
        if kind == model.CONTINUOUS:
            breaks = [_num(b, "breaks") for b in c.get("breaks", [])]
            scores = [_num(s, "scores") for s in c.get("scores", [])]
            if not model.validate_inner(breaks) or len(scores) != len(breaks) + 1:
                raise SettingsError(tr("{i}. kriterin sınıf sınırları veya puanları tutarsız.").format(i=i))
            item["breaks"], item["scores"] = breaks, scores
        else:
            cats = c.get("categories", {})
            if not isinstance(cats, dict) or not cats:
                raise SettingsError(tr("{i}. kriterin kategori puanları eksik.").format(i=i))
            try:
                item["categories"] = {float(k): _num(v, "categories") for k, v in cats.items()}
            except ValueError:
                raise SettingsError(tr("{i}. kriterin kategori kodları sayı olmalı.").format(i=i))
            labels = c.get("labels", {})
            item["labels"] = {float(k): str(v) for k, v in labels.items()} if isinstance(labels, dict) else {}
        out["criteria"].append(item)
    out["ahp"] = _comparisons(data.get("ahp"), len(crit))
    return out


def _comparisons(items, count):
    if not items:
        return []
    if not isinstance(items, list):
        raise SettingsError(tr("AHP karşılaştırmaları okunamadı."))
    out = []
    for c in items:
        a, b = (c.get("a"), c.get("b")) if isinstance(c, dict) else (None, None)
        if type(a) is not int or type(b) is not int or a == b or not (0 <= a < count and 0 <= b < count):
            raise SettingsError(tr("AHP karşılaştırmaları okunamadı."))
        value = _num(c.get("value"), "ahp")
        if value <= 0:
            raise SettingsError(tr("AHP karşılaştırma değeri sıfırdan büyük olmalı."))
        out.append((a, b, ahp.nearest_scale(value)))
    return out


def code_key(code):
    code = model.clean(code)
    return str(int(code)) if code == int(code) else repr(code)
