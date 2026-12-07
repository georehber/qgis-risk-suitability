import ast
import glob
import json
import os
import re
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from georehber_risk_suitability.core import language
from georehber_risk_suitability.core import model as M
from georehber_risk_suitability.core import settings as S
from georehber_risk_suitability.core.english import STRINGS


def test_equal_breaks():
    assert M.equal_breaks(0, 100, 4) == [25, 50, 75]
    assert M.equal_breaks(5, 5, 4) == []
    assert M.equal_breaks(0, 10, 1) == []


def test_quantile_breaks_skip_duplicates():
    v = [1] * 80 + list(range(2, 22))
    b = M.quantile_breaks(v, 5)
    assert all(b2 > b1 for b1, b2 in zip(b, b[1:]))
    assert all(1 < x < 21 for x in b)
    assert M.quantile_breaks([np.nan, np.inf], 3) == []


def test_round_breaks_increasing_inside_range():
    b = M.round_breaks([12.3456, 12.3457, 55.55, 99.99], 0, 100, 5)
    assert b == [12.0, 12.4, 56.0, 99.99]
    assert M.round_breaks([0.123, 0.456], 0.1, 0.9, 3) == [0.12, 0.46]


def test_default_scores():
    assert M.default_scores(5, 1, 5) == [1, 2, 3, 4, 5]
    assert M.default_scores(3, 1, 5) == [1, 3, 5]
    assert M.default_scores(4, 0, 1) == [0, 0.33, 0.67, 1]


def test_reclass_continuous_open_ends_and_boundaries():
    arr = np.array([-100, 0, 9.99, 10, 20, 1e9], dtype=np.float32)
    ok = np.ones(arr.shape, bool)
    ok[1] = False
    out = M.reclass_continuous(arr, ok, [10, 20], [1, 3, 5])
    assert out[0] == 1 and np.isnan(out[1]) and out[2] == 1
    assert out[3] == 3 and out[4] == 5 and out[5] == 5


def test_reclass_continuous_score_count():
    with pytest.raises(ValueError):
        M.reclass_continuous(np.zeros(2), np.ones(2, bool), [1], [1])


def test_reclass_categorical_keeps_zero_and_unknown_is_nan():
    arr = np.array([0, 1, 2, 7], dtype=np.float32)
    out = M.reclass_categorical(arr, np.ones(4, bool), {0.0: 5, 1.0: 2, 2.0: 1})
    assert out[0] == 5 and out[1] == 2 and out[2] == 1 and np.isnan(out[3])


def test_valid_mask():
    arr = np.array([1, -9999, np.nan, 3], dtype=np.float32)
    assert M.valid_mask(arr, -9999).tolist() == [True, False, False, True]
    assert M.valid_mask(arr, None).tolist() == [True, True, False, True]
    assert M.valid_mask(arr, float("nan")).tolist() == [True, True, False, True]


def test_combiner_missing_gives_nodata_by_default():
    a = np.array([5, 5, np.nan], dtype=np.float32)
    b = np.array([1, np.nan, np.nan], dtype=np.float32)
    w = M.normalize_weights([75, 25])
    c = M.Combiner(a.shape)
    c.add(a, w[0])
    c.add(b, w[1])
    r = c.result()
    assert r[0] == pytest.approx(4.0)
    assert np.isnan(r[1]) and np.isnan(r[2])


def test_combiner_ignore_missing_renormalizes():
    a = np.array([5, 5, np.nan], dtype=np.float32)
    b = np.array([1, np.nan, np.nan], dtype=np.float32)
    c = M.Combiner(a.shape, ignore_missing=True)
    c.add(a, 0.75)
    c.add(b, 0.25)
    r = c.result()
    assert r[0] == pytest.approx(4.0) and r[1] == pytest.approx(5.0) and np.isnan(r[2])


def test_combiner_result_stays_in_score_range():
    rng = np.random.default_rng(1)
    c = M.Combiner((1000,))
    for w in M.normalize_weights([10, 30, 60]):
        c.add(rng.uniform(1, 5, 1000).astype(np.float32), w)
    r = c.result()
    assert r.min() >= 1 and r.max() <= 5


def test_normalize_weights():
    assert M.normalize_weights([50, 50]) == [0.5, 0.5]
    with pytest.raises(ValueError):
        M.normalize_weights([0, 0])


def test_result_bounds_and_counts():
    assert M.result_bounds(1, 5) == [1, 1.8, 2.6, 3.4, 4.2, 5]
    counts = M.result_class_counts([1, 1.8, 1.81, 3, 5, np.nan], 1, 5)
    assert counts.tolist() == [2, 1, 1, 0, 1]


def test_result_labels():
    labels = M.result_labels(1, 5)
    assert labels[0] == "Çok düşük (1 – 1,8)"
    assert labels[-1] == "Çok yüksek (4,2 – 5)"


def test_format_number():
    assert M.format_number(1234567) == "1.234.567"
    assert M.format_number(1234.5) == "1.234,5"
    assert M.format_number(0.125, 2) == "0,12" or M.format_number(0.125, 2) == "0,13"
    assert M.format_number(-3.0) == "-3"


def test_snap_and_grid():
    b = M.snap_bounds(103, 207, 391, 498, 10)
    assert b == (100, 200, 400, 500)
    assert M.grid_size(b, 10) == (30, 30)


def test_round_resolution():
    assert M.round_resolution(27.384912) == 27.38
    assert M.round_resolution(0.000277777) == 0.0002778
    assert M.round_resolution(30) == 30


def test_utm():
    assert M.utm_epsg(27.1, 38.4) == 32635
    assert M.utm_epsg(-70, -33) == 32719


def test_palette_is_distinct_for_colour_blindness():
    sims = {
        "deut": np.array([[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413],
                          [-0.011820, 0.042940, 0.968881]]),
        "prot": np.array([[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216],
                          [-0.003882, -0.048116, 1.051998]]),
        "trit": np.array([[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602],
                          [0.004733, 0.691367, 0.303900]]),
        "normal": np.eye(3),
    }

    def lin(c):
        c = c / 255
        return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)

    def lab(rgb):
        xyz = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722],
                        [0.0193, 0.1192, 0.9505]]) @ rgb / np.array([0.95047, 1, 1.08883])
        f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
        return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])

    rgb = [np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], float) for c in M.RESULT_COLORS]
    for name, m in sims.items():
        labs = [lab(np.clip(m @ lin(c), 0, 1)) for c in rgb]
        dmin = min(np.linalg.norm(labs[i] - labs[j]) for i in range(5) for j in range(i + 1, 5))
        assert dmin > 15, name


def _settings():
    return {
        "aoi": {"source": "/data/alan.gpkg|layername=alan", "selected_only": False},
        "crs": "EPSG:32635", "resolution": 30.0, "score_min": 1.0, "score_max": 5.0,
        "ignore_missing": False, "output": "/out/sonuc.tif",
        "criteria": [
            {"source": "/data/egim.tif", "name": "Eğim", "band": 1, "kind": "continuous",
             "method": "jenks", "classes": 3, "breaks": [5.0, 15.0], "scores": [5.0, 3.0, 1.0],
             "weight": 60.0},
            {"source": "/data/arazi.tif", "name": "Arazi", "band": 1, "kind": "categorical",
             "categories": {"0": 1.0, "12": 4.5}, "labels": {"0": "Su", "12": "Mera"}, "weight": 40.0},
        ],
    }


def test_settings_roundtrip():
    data = S.load(S.dump(_settings()))
    assert data["crs"] == "EPSG:32635" and data["resolution"] == 30.0
    c0, c1 = data["criteria"]
    assert c0["breaks"] == [5.0, 15.0] and c0["scores"] == [5.0, 3.0, 1.0]
    assert c1["categories"] == {0.0: 1.0, 12.0: 4.5} and c1["labels"][12.0] == "Mera"


@pytest.mark.parametrize("mutate,msg", [
    (lambda d: d.update(format="x"), "ayar dosyası değil"),
    (lambda d: d.update(version=99), "sürümü"),
    (lambda d: d.update(criteria=[]), "kriter yok"),
    (lambda d: d["criteria"][0].update(breaks=[15.0, 5.0]), "tutarsız"),
    (lambda d: d["criteria"][0].update(scores=[1.0]), "tutarsız"),
    (lambda d: d["criteria"][1].update(categories={}), "eksik"),
    (lambda d: d.update(score_min=5.0, score_max=1.0), "Puan aralığı"),
    (lambda d: d["criteria"][0].update(weight="yüz"), "sayı"),
])
def test_settings_rejects_bad_files(mutate, msg):
    payload = json.loads(S.dump(_settings()))
    mutate(payload)
    with pytest.raises(S.SettingsError, match=msg):
        S.load(json.dumps(payload))


def test_settings_rejects_non_json():
    with pytest.raises(S.SettingsError):
        S.load("{bozuk")


def test_code_key():
    assert S.code_key(12.0) == "12"
    assert S.code_key(1.5) == "1.5"


@pytest.fixture
def english():
    language.use("en")
    yield
    language.use("tr")


def test_english_numbers_and_labels(english):
    assert M.format_number(1234567) == "1,234,567"
    assert M.format_number(1234.5) == "1,234.5"
    assert language.percent("12.5") == "12.5%"
    assert M.result_labels(1, 5)[0] == "Very low (1 – 1.8)"
    with pytest.raises(S.SettingsError, match="not valid JSON"):
        S.load("x")


def test_unknown_language_falls_back_to_english():
    language.use("de")
    assert language.current() == "en"
    language.use("tr")
    assert language.percent("12,5") == "%12,5"


@pytest.mark.parametrize("name", ["tr", "en"])
@pytest.mark.parametrize("value", [0, 7.5, -3, 0.125, 1250, 1250.5, 1234567, 1234567.25, -1500])
def test_table_text_reads_back_as_the_same_number(name, value):
    language.use(name)
    try:
        assert M.parse_number(M.format_number(value, 4, False)) == value
        if abs(value) < 1000 or value != int(value) or abs(value) > 1e6:
            assert M.parse_number(M.format_number(value, 4)) == value
    finally:
        language.use("tr")


def test_parse_number_accepts_both_decimal_signs():
    assert M.parse_number("1,3") == M.parse_number("1.3") == 1.3
    assert M.parse_number("1.250,5") == M.parse_number("1,250.5") == 1250.5
    for bad in ("", "abc", "nan", "inf"):
        with pytest.raises(ValueError):
            M.parse_number(bad)


TABLES = ("SCALE_WORDS", "METHOD_NAMES", "STEP_TITLES", "RESULT_LABELS", "GROUP_NAME")


def _texts(node):
    keys = {id(k) for n in ast.walk(node) if isinstance(n, ast.Dict) for k in n.keys}
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in keys}


def test_every_text_has_english():
    used, loose = set(), set()
    for path in glob.glob(os.path.join(ROOT, "georehber_risk_suitability", "**", "*.py"), recursive=True):
        if path.endswith("english.py"):
            continue
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and \
                    isinstance(node.args[0], ast.Constant):
                used.add(node.args[0].value)
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in TABLES:
                used |= _texts(node.value)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and \
                    re.search("[çğışöüÇĞİŞÖÜ]", node.value):
                loose.add(node.value)
    assert used == set(STRINGS)
    assert {t for t in loose - used if "Çoban" not in t} == {"Türkçe", "değer"}
    for tr, en in STRINGS.items():
        assert sorted(re.findall(r"\{\w+\}", tr)) == sorted(re.findall(r"\{\w+\}", en)), tr
        assert not re.search("[çğışöüÇĞİŞÖÜ]", en), en
        assert "%{" not in en and "%1" not in en, en
