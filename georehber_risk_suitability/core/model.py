import math

import numpy as np

from . import language

CONTINUOUS = "continuous"
CATEGORICAL = "categorical"

EQUAL = "equal"
QUANTILE = "quantile"
JENKS = "jenks"
METHODS = (EQUAL, QUANTILE, JENKS)

SUITABILITY = "suitability"
RISK = "risk"
RESULT_TYPES = (SUITABILITY, RISK)

MIN_CLASSES = 2
MAX_CLASSES = 9
MAX_CATEGORIES = 50
OUT_NODATA = -9999.0

RESULT_LABELS = ["Çok düşük", "Düşük", "Orta", "Yüksek", "Çok yüksek"]
RESULT_COLORS = ["#b2182b", "#ef8a62", "#fddb87", "#a6d9a0", "#1b7f6a"]


def result_colors(result_type=SUITABILITY):
    return RESULT_COLORS[::-1] if result_type == RISK else list(RESULT_COLORS)


def equal_breaks(vmin, vmax, n):
    if n < 2 or vmax <= vmin:
        return []
    step = (vmax - vmin) / n
    return [vmin + step * i for i in range(1, n)]


def quantile_breaks(values, n):
    v = np.asarray(values, dtype=np.float64)
    v = v[np.isfinite(v)]
    if n < 2 or v.size == 0:
        return []
    qs = np.quantile(v, [i / n for i in range(1, n)])
    vmin, vmax = float(v.min()), float(v.max())
    out = []
    for q in qs:
        q = float(q)
        if vmin < q < vmax and (not out or q > out[-1]):
            out.append(q)
    return out


def rounding_step(vmin, vmax, n):
    span = vmax - vmin
    if span <= 0 or n < 1:
        return 1.0
    raw = span / n / 10
    exp = math.floor(math.log10(raw))
    best = 10 ** exp
    for m in (1, 2, 5):
        if m * 10 ** exp <= raw * (1 + 1e-9):
            best = m * 10 ** exp
    return best


def round_breaks(inner, vmin, vmax, n):
    step = rounding_step(vmin, vmax, n)
    out = []
    for b in inner:
        r = None
        for k in range(4):
            st = step / 10 ** k
            cand = clean(round(round(b / st) * st, 12))
            if vmin < cand < vmax and (not out or cand > out[-1]):
                r = cand
                break
        if r is None and vmin < b < vmax and (not out or b > out[-1]):
            r = clean(b)
        if r is not None:
            out.append(r)
    return out


def clean(v):
    v = float(v)
    r = round(v, 10)
    if r == int(r) and abs(r) < 1e15:
        return float(int(r))
    return r


def default_scores(n, lo, hi):
    if n <= 1:
        return [clean(hi)]
    return [clean(round(lo + (hi - lo) * i / (n - 1), 2)) for i in range(n)]


def validate_inner(inner):
    return all(b > a for a, b in zip(inner, inner[1:])) and all(math.isfinite(b) for b in inner)


def reclass_continuous(arr, valid, inner, scores):
    if len(scores) != len(inner) + 1:
        raise ValueError("score count must be break count + 1")
    idx = np.searchsorted(np.asarray(inner, dtype=np.float64), arr, side="right")
    out = np.asarray(scores, dtype=np.float32)[idx]
    out[~valid] = np.nan
    return out


def reclass_categorical(arr, valid, mapping):
    out = np.full(arr.shape, np.nan, dtype=np.float32)
    for code, score in mapping.items():
        out[valid & (arr == code)] = score
    return out


def valid_mask(arr, nodata):
    m = np.isfinite(arr)
    if nodata is not None and not (isinstance(nodata, float) and math.isnan(nodata)):
        m &= arr != nodata
    return m


def normalize_weights(weights):
    total = float(sum(weights))
    if total <= 0:
        raise ValueError("weights must sum to a positive value")
    return [w / total for w in weights]


class Combiner:
    def __init__(self, shape, ignore_missing=False):
        self.num = np.zeros(shape, dtype=np.float64)
        self.wsum = np.zeros(shape, dtype=np.float64)
        self.missing = np.zeros(shape, dtype=bool)
        self.ignore_missing = ignore_missing

    def add(self, scored, weight):
        ok = np.isfinite(scored)
        self.num[ok] += scored[ok].astype(np.float64) * weight
        self.wsum[ok] += weight
        self.missing |= ~ok

    def result(self, outside=None):
        out = np.full(self.num.shape, np.nan, dtype=np.float64)
        has = self.wsum > 0
        out[has] = self.num[has] / self.wsum[has]
        if not self.ignore_missing:
            out[self.missing] = np.nan
        if outside is not None:
            out[outside] = np.nan
        return out


def result_bounds(lo, hi, n=5):
    step = (hi - lo) / n
    return [clean(lo + step * i) for i in range(n + 1)]


def result_class_index(values, lo, hi, n=5):
    inner = result_bounds(lo, hi, n)[1:-1]
    return np.searchsorted(np.asarray(inner), np.round(values, 9), side="left")


def result_class_counts(values, lo, hi, n=5):
    v = np.asarray(values)
    v = v[np.isfinite(v)]
    return np.bincount(result_class_index(v, lo, hi, n), minlength=n)[:n].astype(np.int64)


def shifted_weights(weights, i, factor):
    total = float(sum(weights))
    w = [x / total for x in weights]
    if w[i] >= 1:
        return w
    new = min(1.0, w[i] * factor)
    rest = (1 - new) / (1 - w[i])
    return [new if k == i else x * rest for k, x in enumerate(w)]


def shifted_score(base, scored, old, new):
    return (base - old * scored) * ((1 - new) / (1 - old)) + new * scored


def format_number(v, decimals=2, grouping=True):
    v = clean(v)
    s = f"{int(v):,}" if v == int(v) else f"{v:,.{decimals}f}".rstrip("0").rstrip(".")
    if not grouping:
        s = s.replace(",", "")
    if language.current() == "en":
        return s
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def parse_number(text):
    t = "".join(str(text).split())
    if "," in t and "." in t:
        group, point = (".", ",") if t.rindex(",") > t.rindex(".") else (",", ".")
        t = t.replace(group, "").replace(point, ".")
    elif t.count(",") > 1 or t.count(".") > 1:
        t = t.replace(",", "").replace(".", "")
    value = float(t.replace(",", "."))
    if not math.isfinite(value):
        raise ValueError("number must be finite")
    return value


def result_labels(lo, hi, n=5):
    b = result_bounds(lo, hi, n)
    return [f"{language.tr(RESULT_LABELS[i])} ({format_number(b[i])} – {format_number(b[i + 1])})" for i in range(n)]


def snap_bounds(xmin, ymin, xmax, ymax, res):
    return (math.floor(xmin / res) * res, math.floor(ymin / res) * res,
            math.ceil(xmax / res) * res, math.ceil(ymax / res) * res)


def grid_size(bounds, res):
    xmin, ymin, xmax, ymax = bounds
    return max(1, int(round((xmax - xmin) / res))), max(1, int(round((ymax - ymin) / res)))


def round_resolution(res, digits=4):
    if res <= 0 or not math.isfinite(res):
        return res
    exp = math.floor(math.log10(res))
    return clean(round(res, digits - 1 - exp))


def utm_epsg(lon, lat):
    zone = int(math.floor((lon + 180) / 6)) + 1
    zone = min(max(zone, 1), 60)
    return (32600 if lat >= 0 else 32700) + zone
