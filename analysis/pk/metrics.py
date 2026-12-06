"""분석에 쓰는 지표와 검정. 추가 패키지 없이 Python 기본 기능만 쓴다."""

import json
import math
import os
import random
from bisect import bisect_left, bisect_right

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


def shuffle_test(shots, goals, specs, observed, n_shuffle=1000, seed=20261205, family=()):
    """순서를 섞은 수열에서의 적중률 분포와 실제 적중률을 비교한다.

    순서를 섞으면 '왼쪽을 더 자주 찬다' 같은 쏠림은 남고 순서에 든 버릇만 사라진다.
    실제 적중률이 섞은 분포보다 높으면 순서에 버릇이 있다는 뜻이다.
    shots/goals는 한 쿼터의 기록. 결과(goals)의 자리는 그대로 두고 슛의 순서만 섞는다.
    specs: [(이름, k, 결과 포함 여부)], observed: {이름: 실제 적중률}

    family에 지표 이름들을 주면(예: ("N1", "N3", "LZ")) 그 지표들 가운데 가장 강한 것을 섞은 수열들의
    '가장 강한 것'과 견준 종합 p값도 낸다(결과의 "family"). "LZ"가 들어 있으면 섞은 수열의 LZ 복잡도도
    구한다(결과의 "LZ". 값은 조각 수이고 작을수록 규칙적).
    """
    rnd = random.Random(seed)
    null = {name: [] for name, _, _ in specs}
    lz_null = []
    perm = list(shots)
    for i in range(n_shuffle):
        rnd.shuffle(perm)
        for name, k, wo in specs:
            null[name].append(rate(online_hits(perm, goals, k, wo, seed=i)))
        if "LZ" in family:
            lz_null.append(lz76(perm))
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
    if lz_null:
        dist = sorted(lz_null)
        c = lz76(shots)
        out["LZ"] = {"observed": c, "n": len(shots), "null": lz_null, "null_mean": sum(dist) / len(dist),
                     "null_05": dist[int(0.05 * len(dist))], "p": (1 + bisect_right(dist, c)) / (len(dist) + 1)}
    if family and n_shuffle:
        out["family"] = minp_test({name: out[name]["observed"] for name in family},
                                  {name: out[name]["null"] for name in family}, lower=("LZ",))
    return out


# ---------- 여러 지표를 함께 볼 때: '가장 강한 것'끼리 견주기 ----------

FAMILY = ("N1", "N3", "LZ")       # '읽힘' 판정에 함께 쓰는 주 지표 셋


def minp_test(observed, null, lower=()):
    """여러 지표 가운데 가장 강한 것을, 귀무 분포에서 같은 방식으로 뽑은 '가장 강한 것'과 견준다.

    지표를 여러 개 보면 그중 하나쯤은 우연히 강하게 나온다. 그래서 지표마다 따로 판정하지 않고, 지표별 p값 가운데
    가장 작은 것(가장 강한 지표)을 통계량으로 삼아 귀무 분포의 회차마다 똑같이 구한 '가장 작은 p값'과 견준다
    (min-p 순열 검정). 이렇게 하면 지표가 몇 개든 우연히 걸리는 비율이 정한 수준(5%)을 넘지 않는다.

    observed: {이름: 실제 값}, null: {이름: [귀무 분포의 값 B개. 같은 회차는 같은 자리]},
    lower: 값이 작을수록 강한(읽히는) 지표의 이름들.
    돌려주는 것: p(종합 p값), each(지표별 p값), strongest(가장 강한 지표).
    """
    names = [name for name in observed if name in null]
    size = len(null[names[0]])
    each, minp = {}, [1.0] * size
    for name in names:
        sign = -1.0 if name in lower else 1.0
        values = [sign * v for v in null[name]]
        ordered = sorted(values)
        obs = sign * observed[name]
        each[name] = (1 + size - bisect_left(ordered, obs - 1e-12)) / (size + 1)
        for b, v in enumerate(values):
            # 실제 값까지 한데 놓고 매긴 순위(자기 자신 포함). 실제 값과 귀무 회차를 똑같이 다룬다.
            p = (size - bisect_left(ordered, v - 1e-12) + (1 if obs >= v - 1e-12 else 0)) / (size + 1)
            if p < minp[b]:
                minp[b] = p
    stat = min(each.values())
    return {"p": (1 + sum(1 for v in minp if v <= stat + 1e-12)) / (size + 1), "each": each,
            "strongest": min(names, key=lambda name: each[name]), "n_null": size}


NULL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "read_null_%d.json")   # 저장해 둔 큰 기준 분포
NULL_SEED = 20261205


def null_triples(n, count, seed=NULL_SEED, chunk=0):
    """길이 n인 난수 수열 count개 각각의 주 지표 셋 (N1 적중 수, N3 적중 수, LZ 조각 수).

    '아무 버릇 없이 반반으로 찼을 때 세 지표가 어떻게 나오는가'의 기준이다. 골/선방도 반반으로 뽑는다(슛이 무작위면
    골키퍼가 무엇이든 골은 반반이고, 어떤 예측기든 적중 수는 정확히 이항분포를 따른다). chunk마다 다른 난수 흐름을 쓴다.
    """
    rnd = random.Random(seed * 1000003 + 17 * n + 5 + 104729 * chunk)
    out = []
    for i in range(count):
        shots = [rnd.getrandbits(1) for _ in range(n)]
        goals = [rnd.getrandbits(1) for _ in range(n)]
        out.append((sum(online_hits(shots, goals, 1, False, seed=2 * i + 31 * chunk)),
                    sum(online_hits(shots, goals, 3, True, seed=2 * i + 1 + 31 * chunk)), lz76(shots)))
    return out


_FAMILY_REFERENCE = {}


def family_reference(n, n_ref=2000, seed=NULL_SEED):
    """길이 n인 난수 수열 n_ref개의 주 지표 셋 목록. 같은 길이는 한 번만 계산한다.

    저장해 둔 큰 기준 분포가 없는 판수에서 판정할 때와, 전체 참여자를 합친 판정에서 '참여자 수만큼 뽑아 더하기'에 쓴다.
    """
    key = (n, n_ref, seed)
    if key not in _FAMILY_REFERENCE:
        _FAMILY_REFERENCE[key] = null_triples(n, n_ref, seed)
    return _FAMILY_REFERENCE[key]


def null_cells(triples):
    """수열별 주 지표 셋을 판정에 필요한 만큼만 줄인 표: {(N1·N3 중 큰 적중 수, LZ 조각 수): 수열 수}."""
    cells = {}
    for k1, k3, c in triples:
        key = (max(k1, k3), c)
        cells[key] = cells.get(key, 0) + 1
    return cells


def load_null_cells(n):
    """저장해 둔 큰 기준 분포(analysis/make_read_null.py가 만든 것)를 읽는다. 그 판수의 파일이 없으면 None."""
    path = NULL_FILE % n
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return {(m, c): count for m, c, count in data["cells"]}


def _lz_p(table, c):
    """기준 난수 수열 가운데 LZ 조각 수가 c 이하인 비율(0이 되지 않게 분자와 분모에 1을 더한다)."""
    i = bisect_right(table["lz_values"], c)
    return (1 + (table["lz_cum"][i - 1] if i else 0)) / (table["n_ref"] + 1)


def _null_table(n, cells):
    """기준 분포를 판정에 쓰기 좋게 정리한다: 이항 꼬리 확률, LZ의 누적 분포, '가장 강한 지표의 p값'의 누적 분포."""
    total = sum(cells.values())
    sf = [0.0] * (n + 2)                           # sf[k] = P(적중 수 >= k), 적중 확률 50%
    for k in range(n, -1, -1):
        sf[k] = sf[k + 1] + binom_pmf(k, n)
    lz_counts = {}
    for (_, c), count in cells.items():
        lz_counts[c] = lz_counts.get(c, 0) + count
    table = {"n": n, "n_ref": total, "sf": sf, "lz_values": sorted(lz_counts), "lz_cum": []}
    run = 0
    for c in table["lz_values"]:
        run += lz_counts[c]
        table["lz_cum"].append(run)
    stats = {}
    for (m, c), count in cells.items():
        stat = min(min(1.0, sf[m]), _lz_p(table, c))
        stats[stat] = stats.get(stat, 0) + count
    table["stat_values"] = sorted(stats)
    table["stat_cum"] = []
    run = 0
    for stat in table["stat_values"]:
        run += stats[stat]
        table["stat_cum"].append(run)
    return table


_FAMILY_NULL = {}


def family_null(n, n_ref=None, seed=NULL_SEED):
    """'읽힘' 판정의 기준 분포.

    n_ref를 주지 않으면 저장해 둔 큰 기준 분포(150판은 난수 수열 20만 개)를 쓰고, 그 판수의 파일이 없으면 2,000개를
    그 자리에서 만든다. n_ref를 주면 그만큼을 그 자리에서 만든다(시험용).
    """
    key = (n, n_ref, seed)
    if key not in _FAMILY_NULL:
        cells = load_null_cells(n) if n_ref is None else None
        if cells is None:
            cells = null_cells(family_reference(n, n_ref or 2000, seed))
        _FAMILY_NULL[key] = _null_table(n, cells)
    return _FAMILY_NULL[key]


def family_test(k1, k3, c, n, n_ref=None, seed=NULL_SEED):
    """한 쿼터의 수열이 '읽히는가'를 세 주 지표(N1, N3, LZ)를 함께 보고 판정한다.

    k1, k3: N1·N3의 적중 수, c: LZ 조각 수, n: 판수.
    지표마다 '버릇이 없을 때 우연히 이만큼 강하게 나올 확률'을 구한다(N1·N3은 적중 수가 이만큼 이상일 정확한 이항
    확률, LZ는 기준 난수 수열 가운데 조각 수가 이만큼 이하인 비율). 그 셋 가운데 가장 작은 값(가장 강한 지표)을,
    같은 길이의 난수 수열들에서 똑같이 구한 '가장 강한 것'의 분포와 견준 것이 종합 p다. p가 5%보다 작으면 읽힌다고 본다.
    이렇게 하면 무작위로 차는 사람이 한 쿼터에서 읽힌다고 나올 확률이 지표 수와 상관없이 5%를 넘지 않는다
    (지표를 따로따로 5%로 보면 9%쯤 된다).
    """
    table = family_null(n, n_ref, seed)
    each = {"N1": min(1.0, table["sf"][k1]), "N3": min(1.0, table["sf"][k3]), "LZ": _lz_p(table, c)}
    stat = min(each.values())
    i = bisect_right(table["stat_values"], stat * (1 + 1e-9))
    p = (1 + (table["stat_cum"][i - 1] if i else 0)) / (table["n_ref"] + 1)
    return {"p": p, "stat": stat, "each": each, "strongest": min(FAMILY, key=lambda name: each[name]),
            "n_ref": table["n_ref"]}


def family_thresholds(n, alpha=0.05, n_ref=None, seed=NULL_SEED):
    """종합 판정이 '읽힘'이 되는 경계(설명용).

    hits    다른 두 지표가 평범할 때, N1(또는 N3)이 이만큼 이상 맞혀야 읽힘이 된다.
    pieces  다른 두 지표가 평범할 때, LZ 조각 수가 이 값 이하여야 읽힘이 된다.
    rate    기준 분포의 난수 수열 가운데 읽힘으로 판정되는 비율(버릇이 없을 때 잘못 읽힘으로 나올 확률).
            지표의 값이 띄엄띄엄해서 alpha에 딱 맞지 않고 그보다 조금 작다.
    지표를 하나만 볼 때의 경계(critical_count)보다 조금 엄격하다. 없으면 None.
    """
    table = family_null(n, n_ref, seed)
    half = table["n_ref"] / 2
    mid = next(c for c, cum in zip(table["lz_values"], table["lz_cum"]) if cum >= half)     # LZ 조각 수의 중앙값
    hits = next((k for k in range(n // 2, n + 1) if family_test(k, n // 2, mid, n, n_ref, seed)["p"] < alpha), None)
    pieces = next((c for c in range(mid, 0, -1) if family_test(n // 2, n // 2, c, n, n_ref, seed)["p"] < alpha), None)
    flagged = max([cum for cum in table["stat_cum"] if (1 + cum) / (table["n_ref"] + 1) < alpha], default=0)
    return {"hits": hits, "pieces": pieces, "lz_median": mid, "rate": flagged / table["n_ref"]}


# ---------- 자료를 본 뒤에 만든 보조 지표 (2026-12-06 사용자 요청) ----------
#
# 분석 계획(CLAUDE.md)에 처음부터 있던 지표가 아니다. 실제 참여자 5명의 기록을 본 뒤에, 주 지표(N1·N3)가 쿼터 150판을
# 하나의 표로 세어서 '규칙을 자주 바꾸는 사람'을 놓칠 수 있다는 의문이 생겨 더했다. 그래서 보조 근거로만 쓴다.

SHORT_WINDOWS = (10, 20, 30)          # 기억이 짧은 예측기가 보는 범위(최근 몇 판). 세 가지를 모두 본다.


def short_memory_scores(shots, goals, window):
    """기억이 짧은 예측기의 판별 점수.

    최근 window판의 '넘어감'(앞 판 → 이번 판)만 기억한다. 넘어감마다 앞 판이 골이었는지 선방이었는지와, 이번 판에
    같은 쪽으로 찼는지 반대쪽으로 찼는지를 적어 둔다. 새 판에서는 직전 판의 결과(골/선방)와 같은 결과 뒤의 넘어감만 보고
    '같은 쪽'과 '반대쪽' 가운데 더 많았던 쪽으로 찰 것이라고 예측한다.
    점수: 맞으면 1, 틀리면 0, 둘이 같은 수면 0.5. 첫 판과, 같은 결과 뒤의 넘어감이 기억에 하나도 없는 판은 None(세지 않음).
    한 번에 한 판씩 앞으로 가며 세므로 판수에 비례하는 시간이 든다.
    """
    scores = [None] * len(shots)
    memory = []                                   # (앞 판의 결과, 바꿨는가)
    counts = {(o, s): 0 for o in (0, 1) for s in (0, 1)}
    for i in range(1, len(shots)):
        ctx = 1 if goals[i - 1] else 0
        switched = 1 if shots[i] != shots[i - 1] else 0
        n_switch, n_stay = counts[(ctx, 1)], counts[(ctx, 0)]
        if n_switch + n_stay:
            if n_switch == n_stay:
                scores[i] = 0.5
            else:
                scores[i] = 1.0 if (n_switch > n_stay) == bool(switched) else 0.0
        memory.append((ctx, switched))
        counts[(ctx, switched)] += 1
        if len(memory) > window:
            counts[memory[-window - 1]] -= 1
    return scores


def short_memory_rate(shots, goals, window):
    """기억이 짧은 예측기의 적중률과 센 판수. 센 판이 없으면 (nan, 0)."""
    scores = [s for s in short_memory_scores(shots, goals, window) if s is not None]
    return (sum(scores) / len(scores) if scores else float("nan")), len(scores)


_SHORT_REFERENCE = {}


def short_memory_reference(n, windows=SHORT_WINDOWS, n_ref=2000, seed=NULL_SEED):
    """길이 n인 난수 수열 n_ref개(슛도 골도 반반)에서 낸 기억이 짧은 예측기의 적중률 분포. {window: 정렬된 목록}.

    버릇 없이 찼을 때의 기준이다. 같은 길이는 한 번만 계산한다.
    """
    key = (n, tuple(windows), n_ref, seed)
    if key not in _SHORT_REFERENCE:
        rnd = random.Random(seed * 1000003 + 31 * n + 11)
        out = {w: [] for w in windows}
        for _ in range(n_ref):
            shots = [rnd.getrandbits(1) for _ in range(n)]
            goals = [rnd.getrandbits(1) for _ in range(n)]
            for w in windows:
                value, counted = short_memory_rate(shots, goals, w)
                if counted:
                    out[w].append(value)
        _SHORT_REFERENCE[key] = {w: sorted(v) for w, v in out.items()}
    return _SHORT_REFERENCE[key]


def short_memory_test(shots, goals, windows=SHORT_WINDOWS, n_ref=2000, seed=NULL_SEED):
    """한 쿼터의 수열을 기억이 짧은 예측기로 읽은 결과. {window: {rate, counted, p, ref_mean, ref_hi}}.

    p는 난수 수열 가운데 적중률이 이만큼 이상 나온 비율(단측). ref_hi는 난수 수열의 95% 범위의 위쪽 끝(위 2.5%).
    범위를 세 가지 보므로, 표에서는 위쪽 끝을 넘은 것만 표시한다(지표 하나를 5%로 보는 것보다 조금 엄격하다).
    """
    ref = short_memory_reference(len(shots), windows, n_ref, seed)
    out = {}
    for w in windows:
        value, counted = short_memory_rate(shots, goals, w)
        null = ref[w]
        m = len(null)
        out[w] = {"rate": value, "counted": counted, "n_ref": m,
                  "p": (1 + m - bisect_left(null, value - 1e-12)) / (m + 1) if counted and m else float("nan"),
                  "ref_mean": sum(null) / m if m else float("nan"),
                  "ref_hi": null[int(0.975 * m) - 1] if m else float("nan")}
    return out
