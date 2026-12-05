"""분석에 쓰는 지표와 검정. 추가 패키지 없이 Python 기본 기능만 쓴다."""

import math
import random

from .predictor import ContextPredictor


# ---------- 비율과 검정 ----------

def rate(values):
    return sum(values) / len(values) if values else float("nan")


def binom_pmf(k, n, p=0.5):
    if p == 0.5:
        return math.comb(n, k) / (1 << n)          # 정수 나눗셈이라 판수가 많아도(여러 사람을 합쳐도) 넘치지 않는다
    if n > 500:
        return math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
                        + k * math.log(p) + (n - k) * math.log(1 - p))
    return math.comb(n, k) * (p ** k) * ((1 - p) ** (n - k))


def binom_sf(k, n, p=0.5):
    """P(X >= k)"""
    return sum(binom_pmf(i, n, p) for i in range(max(k, 0), n + 1))


def binom_test(k, n, p=0.5, alternative="greater"):
    """이항 검정의 p값. alternative: greater(더 높다) | less | two-sided"""
    if n == 0:
        return float("nan")
    if alternative == "greater":
        return min(1.0, binom_sf(k, n, p))
    if alternative == "less":
        return min(1.0, sum(binom_pmf(i, n, p) for i in range(0, k + 1)))
    ref = binom_pmf(k, n, p) * (1 + 1e-9)
    return min(1.0, sum(pm for pm in (binom_pmf(i, n, p) for i in range(n + 1)) if pm <= ref))


def wilson_ci(k, n, z=1.96):
    """비율의 95% 신뢰구간(윌슨)."""
    if n == 0:
        return (float("nan"), float("nan"))
    ph = k / n
    denom = 1 + z * z / n
    center = (ph + z * z / (2 * n)) / denom
    half = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def normal_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2))


def two_proportions(k1, n1, k2, n2):
    """두 비율의 차이(p2 − p1), 95% 신뢰구간, 양쪽 검정 p값."""
    p1, p2 = k1 / n1, k2 / n2
    diff = p2 - p1
    se = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    pooled = (k1 + k2) / (n1 + n2)
    se0 = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    z = diff / se0 if se0 > 0 else 0.0
    return {"diff": diff, "lo": diff - 1.96 * se, "hi": diff + 1.96 * se, "z": z,
            "p": 2 * normal_sf(abs(z))}


def sign_flip_test(diffs):
    """짝지은 차이들의 평균이 0인지 보는 정확 순열 검정(부호 뒤집기). 사람이 적을 때 쓴다."""
    diffs = [d for d in diffs if d == d]
    n = len(diffs)
    if n == 0:
        return {"n": 0, "mean": float("nan"), "p": float("nan"), "min_p": float("nan")}
    obs = abs(sum(diffs))
    count = 0
    for mask in range(1 << n):
        s = sum(d if (mask >> i) & 1 else -d for i, d in enumerate(diffs))
        if abs(s) >= obs - 1e-12:
            count += 1
    return {"n": n, "mean": sum(diffs) / n, "p": count / (1 << n), "min_p": 2 / (1 << n)}


def critical_count(n, alpha=0.05, two_sided=False):
    """n판에서 적중률이 50%보다 높다고 말할 수 있는 최소 적중 수."""
    for k in range(n // 2, n + 1):
        if binom_test(k, n, alternative="two-sided" if two_sided else "greater") < alpha:
            return k
    return n + 1


def power_one_sample(n, p_true, alpha=0.05):
    """진짜 적중률이 p_true일 때 n판에서 '50%보다 높다'를 잡아낼 확률(단측)."""
    return binom_sf(critical_count(n, alpha), n, p_true)


def power_two_sample(n, p1, p2):
    """두 쿼터(각 n판)의 적중률 차이를 양쪽 5% 수준에서 잡아낼 확률(정규 근사)."""
    se = math.sqrt(p1 * (1 - p1) / n + p2 * (1 - p2) / n)
    z = abs(p2 - p1) / se
    return normal_sf(1.96 - z) + normal_sf(1.96 + z)


def detectable_difference(n):
    """두 쿼터(각 n판)의 적중률 차이가 이보다 커야 우연과 구분된다(양쪽 5%, 50% 근처 기준)."""
    return 1.96 * math.sqrt(2 * 0.25 / n)


# ---------- 버릇 지표 ----------

def left_rate(shots):
    return rate([1 - s for s in shots])


def alternation_rate(shots):
    """직전과 반대쪽으로 찬 비율."""
    return rate([1 if a != b else 0 for a, b in zip(shots, shots[1:])])


def run_lengths(shots):
    """같은 쪽을 이어 찬 길이들."""
    runs = []
    for i, s in enumerate(shots):
        if i and s == shots[i - 1]:
            runs[-1] += 1
        else:
            runs.append(1)
    return runs


def run_histogram(shots, cap=6):
    """이어 찬 길이의 분포. 길이 1, 2, ..., cap 이상의 비율."""
    runs = run_lengths(shots)
    hist = [0] * cap
    for r in runs:
        hist[min(r, cap) - 1] += 1
    total = len(runs) or 1
    return [h / total for h in hist]


def win_stay_lose_shift(shots, goals):
    """(골 뒤 그대로 찬 비율, 골 뒤 판수, 선방 뒤 바꿔 찬 비율, 선방 뒤 판수)"""
    ws = [1 if shots[i] == shots[i - 1] else 0 for i in range(1, len(shots)) if goals[i - 1] == 1]
    ls = [1 if shots[i] != shots[i - 1] else 0 for i in range(1, len(shots)) if goals[i - 1] == 0]
    return rate(ws), len(ws), rate(ls), len(ls)


# ---------- Lempel–Ziv 복잡도 ----------

def lz76(seq):
    """Lempel–Ziv(1976) 복잡도: 수열을 앞에서부터 '처음 보는 조각'으로 나눌 때의 조각 수.

    규칙적일수록 작고 무작위일수록 크다. (Kaspar & Schuster 1987의 계산법)
    """
    n = len(seq)
    if n == 0:
        return 0
    if n == 1:
        return 1
    i, k, l = 0, 1, 1
    c, k_max = 1, 1
    while True:
        if seq[i + k - 1] == seq[l + k - 1]:
            k += 1
            if l + k > n:
                c += 1
                break
        else:
            if k > k_max:
                k_max = k
            i += 1
            if i == l:
                c += 1
                l += k_max
                if l + 1 > n:
                    break
                i, k, k_max = 0, 1, 1
            else:
                k = 1
    return c


_LZ_REFERENCE = {}


def lz_reference(n, n_ref=1000, seed=20261205):
    """길이 n인 난수 수열 n_ref개의 LZ 복잡도(정렬된 목록). 같은 길이는 한 번만 계산한다."""
    key = (n, n_ref, seed)
    if key not in _LZ_REFERENCE:
        rnd = random.Random(seed * 1000003 + n)
        _LZ_REFERENCE[key] = sorted(lz76([rnd.getrandbits(1) for _ in range(n)]) for _ in range(n_ref))
    return _LZ_REFERENCE[key]


def lz_normalized(seq, n_ref=1000, seed=20261205):
    """LZ 복잡도를 같은 길이의 난수 수열 평균으로 나눈 값(1 근처면 무작위 수준, 작을수록 규칙적).

    pct는 난수 수열 가운데 이 수열보다 복잡도가 낮거나 같은 것의 비율. ref_lo~ref_hi는 난수 수열의 95% 범위,
    ref_sd는 난수 수열끼리의 표준편차(정규화한 값 기준).
    """
    ref = lz_reference(len(seq), n_ref, seed)
    c = lz76(seq)
    mean = sum(ref) / len(ref)
    sd = math.sqrt(sum((r - mean) ** 2 for r in ref) / len(ref)) / mean
    return {"c": c, "norm": c / mean, "pct": sum(1 for r in ref if r <= c) / len(ref), "n_ref": len(ref),
            "ref_mean": mean, "ref_sd": sd, "ref_lo": ref[int(0.025 * len(ref))] / mean,
            "ref_hi": ref[int(0.975 * len(ref)) - 1] / mean}


# ---------- 예측기 돌리기 ----------

def online_hits(shots, goals, k, use_outcome=False, seed=0, window=None, min_margin=1, min_chi=0):
    """예측기를 빈 표에서 시작해 한 판씩 돌려 판마다 적중(1)/빗나감(0)을 돌려준다.

    window를 주면 최근 그만큼의 판만 세고, 주지 않으면 첫 판부터 계속 쌓는다.
    """
    p = ContextPredictor(k, use_outcome, seed, window, min_margin, min_chi)
    hits = []
    for c, o in zip(shots, goals):
        d, _ = p.predict()
        hits.append(1 if d == c else 0)
        p.update(c, o)
    return hits


def shuffle_test(shots, goals, specs, observed, n_shuffle=1000, seed=20261205):
    """순서를 섞은 수열에서의 적중률 분포와 실제 적중률을 비교한다.

    순서를 섞으면 '왼쪽을 더 자주 찬다' 같은 쏠림은 남고 순서에 든 버릇만 사라진다.
    실제 적중률이 섞은 분포보다 높으면 순서에 버릇이 있다는 뜻이다.
    shots/goals는 한 쿼터의 기록. 결과(goals)의 자리는 그대로 두고 슛의 순서만 섞는다.
    specs: [(이름, k, 결과 포함 여부)], observed: {이름: 실제 적중률}
    """
    rnd = random.Random(seed)
    null = {name: [] for name, _, _ in specs}
    perm = list(shots)
    for i in range(n_shuffle):
        rnd.shuffle(perm)
        for name, k, wo in specs:
            null[name].append(rate(online_hits(perm, goals, k, wo, seed=i)))
    out = {}
    for name, _, _ in specs:
        dist = sorted(null[name])
        obs = observed[name]
        out[name] = {
            "observed": obs,
            "n": len(shots),
            "null": null[name],            # 섞은 회차 순서 그대로(여러 사람을 합칠 때 같은 회차끼리 묶는다)
            "null_mean": sum(dist) / len(dist),
            "null_95": dist[int(0.95 * len(dist)) - 1],
            "p": (1 + sum(1 for v in dist if v >= obs - 1e-12)) / (len(dist) + 1),
        }
    return out
