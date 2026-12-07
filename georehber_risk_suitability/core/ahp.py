import math

import numpy as np

MIN_CRITERIA = 2
MAX_CRITERIA = 10
CR_LIMIT = 0.10
RANDOM_INDEX = {3: 0.5245, 4: 0.884, 5: 1.109, 6: 1.249, 7: 1.341, 8: 1.404, 9: 1.451, 10: 1.486}
SCALE = [9.0, 8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0] + [1.0 / k for k in range(2, 10)]


class AhpResult:
    def __init__(self, matrix, weights, lambda_max, ci, ri, cr):
        self.matrix = matrix
        self.weights = weights
        self.lambda_max = lambda_max
        self.ci = ci
        self.ri = ri
        self.cr = cr

    @property
    def consistent(self):
        return self.cr <= CR_LIMIT


def pairs(n):
    return [(i, j) for i in range(n) for j in range(i + 1, n)]


def nearest_scale(value):
    if not math.isfinite(value) or value <= 0:
        raise ValueError("comparison must be positive")
    return min(SCALE, key=lambda s: abs(math.log(s) - math.log(value)))


def build_matrix(n, values):
    todo = pairs(n)
    if len(values) != len(todo):
        raise ValueError("comparison count does not match criteria count")
    a = np.ones((n, n), dtype=np.float64)
    for (i, j), v in zip(todo, values):
        v = float(v)
        if not math.isfinite(v) or v <= 0:
            raise ValueError("comparison must be positive")
        a[i, j] = v
        a[j, i] = 1.0 / v
    return a


def principal_eigen(a, tolerance=1e-13, limit=10000):
    w = np.full(len(a), 1.0 / len(a))
    for _ in range(limit):
        v = a @ w
        v /= v.sum()
        done = np.abs(v - w).max() < tolerance
        w = v
        if done:
            break
    return w, float(((a @ w) / w).mean())


def solve(n, values):
    if not MIN_CRITERIA <= n <= MAX_CRITERIA:
        raise ValueError("unsupported criteria count")
    a = build_matrix(n, values)
    w, lam = principal_eigen(a)
    if n == 2:
        return AhpResult(a, w, 2.0, 0.0, 0.0, 0.0)
    ci = max(0.0, (lam - n) / (n - 1))
    if ci < 1e-12:
        ci = 0.0
    ri = RANDOM_INDEX[n]
    return AhpResult(a, w, lam, ci, ri, ci / ri)


def best_revision(result, sweeps=60):
    n = len(result.weights)
    if n < 3:
        return None
    options = [(i, j, v) for i, j in pairs(n) for v in SCALE if not math.isclose(v, result.matrix[i, j])]
    a = np.repeat(result.matrix[None], len(options), axis=0)
    k = np.arange(len(options))
    i, j, v = (np.array(c) for c in zip(*options))
    a[k, i, j] = v
    a[k, j, i] = 1.0 / v
    w = np.repeat(result.weights[None], len(options), axis=0)
    for _ in range(sweeps):
        w = np.einsum("kij,kj->ki", a, w)
        total = w.sum(axis=1, keepdims=True)
        w /= total
    best = int(np.argmin(total[:, 0]))
    if total[best, 0] >= result.lambda_max:
        return None
    return options[best]


def percentages(weights, decimals=2):
    unit = 10 ** decimals
    raw = [float(w) * 100 * unit for w in weights]
    out = [max(1, math.floor(r)) for r in raw]
    order = sorted(range(len(raw)), key=lambda i: raw[i] - math.floor(raw[i]), reverse=True)
    left = 100 * unit - sum(out)
    k = 0
    while left > 0:
        out[order[k % len(order)]] += 1
        left -= 1
        k += 1
    while left < 0:
        out[out.index(max(out))] -= 1
        left += 1
    return [round(v / unit, decimals) for v in out]


def scale_text(value):
    if value >= 1:
        return str(int(round(value)))
    return f"1/{int(round(1 / value))}"
