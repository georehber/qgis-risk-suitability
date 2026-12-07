import json
import os
import sys
from fractions import Fraction

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from georehber_risk_suitability.core import ahp as A
from georehber_risk_suitability.core import model as M
from georehber_risk_suitability.core import settings as S

DRINKS = ["1 9 5 2 1 1 1/2", "1/9 1 1/3 1/9 1/9 1/9 1/9", "1/5 3 1 1/3 1/4 1/3 1/9", "1/2 9 3 1 1/2 1 1/3",
          "1 9 4 2 1 2 1/2", "1 9 3 1 1/2 1 1/3", "2 9 9 3 2 3 1"]
JOB = ["1 1/4 1/6 1/4 1/8", "4 1 1/3 3 1/7", "6 3 1 4 1/2", "4 1/3 1/4 1 1/7", "8 7 2 7 1"]
FLEXIBILITY = ["1 1/3 1/6", "3 1 1/4", "6 4 1"]
SALARY = ["1 4 3 6", "1/4 1 3 5", "1/3 1/3 1 2", "1/6 1/5 1/2 1"]


def upper(rows):
    m = [[float(Fraction(x)) for x in r.split()] for r in rows]
    return len(m), [m[i][j] for i, j in A.pairs(len(m))]


@pytest.mark.parametrize("rows, published", [
    (DRINKS, [.177, .019, .042, .116, .190, .129, .327]),
    (JOB, [.036, .122, .262, .075, .506]),
    (FLEXIBILITY, [.091, .218, .691]),
    (SALARY, [.555, .258, .124, .064]),
])
def test_saaty_published_priorities(rows, published):
    r = A.solve(*upper(rows))
    assert np.allclose(r.weights, published, atol=0.00105)


def test_saaty_published_consistency_ratio():
    r = A.solve(*upper(DRINKS))
    assert round(r.cr, 3) == 0.022
    assert r.consistent


@pytest.mark.parametrize("rows", [DRINKS, JOB, FLEXIBILITY, SALARY])
def test_matches_general_eigen_solver(rows):
    r = A.solve(*upper(rows))
    values, vectors = np.linalg.eig(r.matrix)
    k = int(np.argmax(values.real))
    v = np.abs(vectors[:, k].real)
    assert np.allclose(r.weights, v / v.sum(), atol=1e-9)
    assert abs(values[k].real - r.lambda_max) < 1e-9


@pytest.mark.parametrize("n", range(3, 11))
def test_consistent_matrix_recovers_weights(n):
    w = np.random.default_rng(n).uniform(1, 5, n)
    w /= w.sum()
    r = A.solve(n, [w[i] / w[j] for i, j in A.pairs(n)])
    assert np.allclose(r.weights, w)
    assert r.cr < 1e-9 and abs(r.lambda_max - n) < 1e-9


@pytest.mark.parametrize("n", [3, 5, 7, 10])
def test_random_index_reproduced(n):
    m = 20000
    rng = np.random.default_rng(1)
    i, j = np.triu_indices(n, 1)
    draws = rng.choice(A.SCALE, (m, len(i)))
    a = np.ones((m, n, n))
    a[:, i, j] = draws
    a[:, j, i] = 1 / draws
    v = np.full((m, n), 1 / n)
    for _ in range(60):
        v = np.einsum("kij,kj->ki", a, v)
        total = v.sum(1, keepdims=True)
        v /= total
    ci = (total[:, 0] - n) / (n - 1)
    assert abs(ci.mean() - A.RANDOM_INDEX[n]) < 4 * ci.std() / m ** 0.5 + 0.001


def test_contradiction_found():
    n = 4
    w = [8, 4, 2, 1]
    values = [w[i] / w[j] for i, j in A.pairs(n)]
    values[A.pairs(n).index((0, 3))] = 1 / 8
    r = A.solve(n, values)
    assert not r.consistent
    assert A.best_revision(r) == (0, 3, 8.0)
    values[A.pairs(n).index((0, 3))] = 8
    assert A.solve(n, values).cr < 1e-9


def test_best_revision_matches_brute_force():
    rng = np.random.default_rng(11)
    for n in (3, 4, 5):
        values = list(rng.choice(A.SCALE, len(A.pairs(n))))
        i, j, v = A.best_revision(A.solve(n, values))
        k = A.pairs(n).index((i, j))
        chosen = A.solve(n, values[:k] + [v] + values[k + 1:]).cr
        lowest = min(A.solve(n, values[:m] + [x] + values[m + 1:]).cr
                     for m in range(len(values)) for x in A.SCALE)
        assert abs(chosen - lowest) < 1e-6


def test_two_criteria_and_limits():
    r = A.solve(2, [3])
    assert np.allclose(r.weights, [.75, .25]) and r.cr == 0
    for n in (1, 11):
        with pytest.raises(ValueError):
            A.solve(n, [1] * len(A.pairs(n)))
    for bad in ([0, 1, 1], [-2, 1, 1], [float("nan"), 1, 1], [1, 1]):
        with pytest.raises(ValueError):
            A.solve(3, bad)


def test_percentages_total_100():
    rng = np.random.default_rng(5)
    for n in range(2, 11):
        for _ in range(200):
            p = A.percentages(A.solve(n, list(rng.choice(A.SCALE, len(A.pairs(n))))).weights)
            assert round(sum(p), 2) == 100 and min(p) > 0


def test_scale_text():
    assert [A.scale_text(v) for v in (9, 1, 1 / 3, 1 / 9)] == ["9", "1", "1/3", "1/9"]
    assert A.nearest_scale(0.34) == 1 / 3 and A.nearest_scale(40) == 9


def test_shifted_weights_and_score():
    w = [.5, .3, .2]
    s = [1.0, 4.0, 5.0]
    base = sum(a * b for a, b in zip(w, s))
    for i in range(3):
        for f in (.8, 1.2):
            new = M.shifted_weights(w, i, f)
            assert abs(sum(new) - 1) < 1e-12 and abs(new[i] - w[i] * f) < 1e-12
            direct = sum(a * b for a, b in zip(new, s))
            assert abs(M.shifted_score(base, s[i], w[i], new[i]) - direct) < 1e-12
    assert M.shifted_weights([.9, .1], 0, 1.5) == [1.0, 0.0]


def test_scores_on_class_limit_ignore_float_noise():
    limit = M.result_bounds(1, 5)[2]
    noisy = [limit, limit + 4e-16 * 4, limit - 4e-16 * 4]
    assert list(M.result_class_index(np.array(noisy), 1, 5)) == [1, 1, 1]


def settings(**extra):
    crit = [{"source": f"{c}.tif", "kind": "continuous", "breaks": [1], "scores": [1, 5], "weight": 50}
            for c in "ab"]
    return json.dumps(dict({"format": S.FORMAT, "version": 1, "criteria": crit}, **extra))


def test_settings_from_2_0_still_load():
    d = S.load(settings())
    assert d["ahp"] == [] and d["result_type"] == M.SUITABILITY and d["sensitivity"] is False


def test_settings_comparisons():
    d = S.load(settings(ahp=[{"a": 0, "b": 1, "value": 0.3333}], result_type="risk"))
    assert d["ahp"] == [(0, 1, 1 / 3)] and d["result_type"] == M.RISK
    for bad in ([{"a": 0, "b": 5, "value": 1}], [{"a": 0, "b": 0, "value": 1}], ["x"], {"a": 1},
                [{"a": 0, "b": 1, "value": -3}], [{"a": 0, "b": 1}]):
        with pytest.raises(S.SettingsError):
            S.load(settings(ahp=bad))
