import json
import math

from . import model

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
        raise SettingsError(f"'{name}' sayı olmalı.")
    return float(value)


def load(text):
    try:
        data = json.loads(text)
    except ValueError as e:
        raise SettingsError(f"Dosya okunamadı (geçerli bir JSON değil): {e}")
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise SettingsError("Bu dosya bir GeoRehber Risk & Uygunluk ayar dosyası değil.")
    if data.get("version") != VERSION:
        raise SettingsError(f"Desteklenmeyen ayar dosyası sürümü: {data.get('version')}")
    out = {
        "aoi": data.get("aoi") or {},
        "crs": str(data.get("crs") or ""),
        "resolution": _num(data.get("resolution", 0), "resolution"),
        "score_min": _num(data.get("score_min", 1), "score_min"),
        "score_max": _num(data.get("score_max", 5), "score_max"),
        "ignore_missing": bool(data.get("ignore_missing", False)),
        "output": str(data.get("output") or ""),
        "criteria": [],
    }
    if out["score_max"] <= out["score_min"]:
        raise SettingsError("Puan aralığı geçersiz.")
    crit = data.get("criteria")
    if not isinstance(crit, list) or not crit:
        raise SettingsError("Dosyada kriter yok.")
    for i, c in enumerate(crit, 1):
        if not isinstance(c, dict) or not c.get("source"):
            raise SettingsError(f"{i}. kriterin kaynağı eksik.")
        kind = c.get("kind", model.CONTINUOUS)
        if kind not in (model.CONTINUOUS, model.CATEGORICAL):
            raise SettingsError(f"{i}. kriterin türü geçersiz: {kind}")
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
                raise SettingsError(f"{i}. kriterin sınıf sınırları veya puanları tutarsız.")
            item["breaks"], item["scores"] = breaks, scores
        else:
            cats = c.get("categories", {})
            if not isinstance(cats, dict) or not cats:
                raise SettingsError(f"{i}. kriterin kategori puanları eksik.")
            try:
                item["categories"] = {float(k): _num(v, "categories") for k, v in cats.items()}
            except ValueError:
                raise SettingsError(f"{i}. kriterin kategori kodları sayı olmalı.")
            labels = c.get("labels", {})
            item["labels"] = {float(k): str(v) for k, v in labels.items()} if isinstance(labels, dict) else {}
        out["criteria"].append(item)
    return out


def code_key(code):
    code = model.clean(code)
    return str(int(code)) if code == int(code) else repr(code)
