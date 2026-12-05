"""분석 계획(CLAUDE.md)의 계산 부분. 한 세션을 받아 지표를 모두 계산한다.

지표의 역할
    주 지표     N1·N3 적중률과 LZ 압축률. 쿼터 사이의 비교는 이것으로 한다.
                N1·N3은 쿼터마다 빈 표에서 새로 배우는 예측기라서 그 쿼터의 수열만으로 값이 정해진다.
    받은 강화   쿼터별 골 성공률(= 1 − 골키퍼 선방률). '실제로 받은 강화의 양'으로 따로 보고한다.
                읽는 골키퍼의 쿼터에서 골 성공률이 50%를 뚜렷이 넘으면 '골키퍼를 파고든 경우'로 표시한다.
    보조        게임에서 기록한 P1·P2·P3(골키퍼가 실제로 읽은 정도), 더 긴 K4·K5, N2, 버릇 지표.

계산하는 것
    1. 전제 확인(1쿼터): 이항 검정, 순서 섞기 검정(참여자별. 전체를 합친 것은 group_summary), 버릇 지표
    2. 학습 곡선: 30판 블록별 적중률
    3. 쿼터 비교: 1 대 2·3, 3 대 4
    4. 덜 읽히게 된 것인가, 버릇이 옮겨 간 것인가
    5. 버릇별 변화: 쿼터별 버릇 지표
"""

import random
import statistics as st

from .engine import BLOCK_SIZE, KEEPER_BY_QUARTER, PREDICTOR_WINDOW
from .metrics import (alternation_rate, binom_test, left_rate, lz_normalized, lz_reference, online_hits, rate,
                      run_histogram, run_lengths, shuffle_test, sign_flip_test, two_proportions,
                      wilson_ci, win_stay_lose_shift)
from .records import check_integrity
from .rng import STREAM_EXTRA, sub_seed

LOGGED = ("P1", "P2", "P3")                       # 게임에서 기록한 예측기(골키퍼와 같은 방식: 최근 150판)
EXTRA = (("K4", 4, False), ("K5", 5, False))      # 훈련에 쓰지 않은 더 긴 예측기(골키퍼처럼 최근 150판만 셈)
RESET = (("N1", 1, False), ("N2", 2, False), ("N3", 3, True))   # 쿼터마다 빈 표에서 새로 배우는 예측기
MAIN = ("N1", "N3")                               # 쿼터 비교의 주 지표(여기에 LZ 압축률을 더한다)
PREMISE_SPECS = RESET + EXTRA                     # 1쿼터 전제 확인에 쓰는 예측기
PREMISE = tuple(name for name, _, _ in PREMISE_SPECS)
HIT_NAMES = tuple(n for n, _, _ in RESET) + LOGGED + tuple(n for n, _, _ in EXTRA)
COMPARE_PAIRS = ((1, 2), (1, 3), (3, 4), (1, 4))
ALPHA = 0.05

QUARTER_NAMES = {1: "기저선", 2: "수반 강화", 3: "조형", 4: "비수반 강화"}
QUARTER_KEEPER = {1: "선택과 무관(선방 50%)", 2: "P1로 읽고 뜀", 3: "P3로 읽고 뜀", 4: "선택과 무관(3쿼터 선방률)"}
# 읽는 골키퍼의 쿼터에서 골 성공률로 나눈 강화 상태
EXPLOITED, READ, NEAR_CHANCE, NONCONTINGENT = "파고듦", "읽힘", "50% 근처", "선택과 무관"


def _median(values):
    values = [v for v in values if v is not None]
    return st.median(values) if values else None


def reinforcement(goals, modes, q):
    """그 쿼터에 실제로 받은 강화의 양. goals는 판마다 골(1)/선방(0), modes는 판마다 골키퍼를 정한 방식.

    읽는 골키퍼의 쿼터에서만 상태를 나눈다(무관한 쿼터의 골 수는 선택과 상관없이 미리 정해져 있다).
        파고듦     골 성공률이 50%보다 뚜렷이 높음(단측 이항 검정 p<.05). 읽히지 않은 정도를 넘어 골키퍼 예상의 반대로 찬 것.
        읽힘       50%보다 뚜렷이 낮음.
        50% 근처   어느 쪽도 아님.
    """
    n, k = len(goals), sum(goals)
    known = [m for m in modes if m]
    contingent = any(m != "sched" for m in known) if known else KEEPER_BY_QUARTER.get(q) is not None
    p_gt = binom_test(k, n, alternative="greater")
    p_lt = binom_test(k, n, alternative="less")
    if not contingent:
        status = NONCONTINGENT
    elif p_gt < ALPHA:
        status = EXPLOITED
    elif p_lt < ALPHA:
        status = READ
    else:
        status = NEAR_CHANCE
    return {"contingent": contingent, "p_gt": p_gt, "p_lt": p_lt, "status": status, "ci": wilson_ci(k, n)}


def analyze_session(session, n_shuffle=1000, n_lz_ref=1000):
    """한 세션의 모든 지표. 판 기록이 없는 세션(재동의 안 함 등)은 None."""
    if not session.trials:
        return None
    n = session.n_per_quarter
    shots = session.column("shot")
    goals = session.column("goal")
    hits = {name: session.column(name.lower() + "_hit") for name in LOGGED}
    for i, (name, k, wo) in enumerate(EXTRA):
        hits[name] = online_hits(shots, goals, k, wo, sub_seed(session.seed, STREAM_EXTRA + i),
                                 window=PREDICTOR_WINDOW)

    result = {"pid": session.pid, "title": session.title(), "source": session.source,
              "label": session.label, "n_per_quarter": n, "complete": session.complete,
              "dev": session.dev, "meta": dict(session.meta), "integrity": check_integrity(session),
              "quarters": {}, "blocks": [], "comparisons": [], "q1_shuffle": None}

    index = {}
    for i, r in enumerate(session.trials):
        index.setdefault(r["q"], []).append(i)

    for q, idx in sorted(index.items()):
        qs = [shots[i] for i in idx]
        qg = [goals[i] for i in idx]
        entry = {"n": len(idx), "goals": sum(qg), "goal_rate": rate(qg), "save_rate": 1 - rate(qg),
                 "reinforce": reinforcement(qg, [session.trials[i].get("gk_mode") for i in idx], q),
                 "hit": {}, "ci": {}, "p_gt": {}, "p_two": {}}
        entry["exploited"] = entry["reinforce"]["status"] == EXPLOITED
        qhits = {name: [hits[name][i] for i in idx] for name in hits}
        for j, (name, k, wo) in enumerate(RESET):
            qhits[name] = online_hits(qs, qg, k, wo, sub_seed(session.seed, STREAM_EXTRA + 20 + j) + q)
        for name, h in qhits.items():
            kk = sum(h)
            entry["hit"][name] = (kk, len(h))
            entry["ci"][name] = wilson_ci(kk, len(h))
            entry["p_gt"][name] = binom_test(kk, len(h), alternative="greater")
            entry["p_two"][name] = binom_test(kk, len(h), alternative="two-sided")
        runs = run_lengths(qs)
        ws, n_win, ls, n_lose = win_stay_lose_shift(qs, qg)
        entry.update({
            "left": left_rate(qs), "alt": alternation_rate(qs),
            "mean_run": sum(runs) / len(runs), "max_run": max(runs), "run_hist": run_histogram(qs),
            "win_stay": ws, "n_win": n_win, "lose_shift": ls, "n_lose": n_lose,
            "lz": lz_normalized(qs, n_lz_ref),
            "rt_median": _median([session.trials[i].get("rt_ms") for i in idx]),
            "away": sum(1 for i in idx if session.trials[i].get("away")),
        })
        entry["readable"] = readable(entry)
        result["quarters"][q] = entry

        if q == 1 and n_shuffle:
            observed = {name: rate(qhits[name]) for name in PREMISE}
            result["q1_shuffle"] = shuffle_test(qs, qg, PREMISE_SPECS, observed, n_shuffle,
                                                seed=sub_seed(session.seed, STREAM_EXTRA + 40))

        for b0 in range(0, len(idx), BLOCK_SIZE):
            part = idx[b0:b0 + BLOCK_SIZE]
            block = {"q": q, "block": len(result["blocks"]) + 1, "n": len(part),
                     "goal": rate([goals[i] for i in part])}
            for name in LOGGED + tuple(nm for nm, _, _ in EXTRA):
                block[name] = rate([hits[name][i] for i in part])
            result["blocks"].append(block)

    qd = result["quarters"]
    for a, b in COMPARE_PAIRS:
        if a in qd and b in qd:
            for name in HIT_NAMES:
                ka, na = qd[a]["hit"][name]
                kb, nb = qd[b]["hit"][name]
                cmp = two_proportions(ka, na, kb, nb)
                cmp.update({"measure": name, "a": a, "b": b, "rate_a": ka / na, "rate_b": kb / nb})
                result["comparisons"].append(cmp)
    result["verdicts"] = interpret(result)
    result["notes"] = [verdict_text(v) for v in result["verdicts"]]
    result["note"] = " / ".join(result["notes"])
    return result


def hit_rate(result, q, name):
    k, n = result["quarters"][q]["hit"][name]
    return k / n


def readable(entry):
    """그 쿼터의 수열이 주 지표로 '읽히는가'. 읽히는 근거가 된 지표 이름들을 돌려준다(없으면 빈 목록).

    N1이나 N3의 적중률이 50%보다 뚜렷이 높거나(단측 p<.05), LZ 압축률이 같은 길이 난수 수열의 95% 범위보다
    낮으면 읽힌다고 본다.
    """
    reasons = [name for name in MAIN if entry["p_gt"][name] < ALPHA]
    if entry["lz"]["norm"] < entry["lz"]["ref_lo"]:
        reasons.append("LZ")
    return reasons


def comparison(result, name, a, b):
    for c in result["comparisons"]:
        if c["measure"] == name and c["a"] == a and c["b"] == b:
            return c
    return None


def lz_change(result, a, b):
    """두 쿼터의 LZ 압축률 차이(b − a)와, 그 차이가 '난수 수열 둘 사이에서는 드문 크기'인지.

    LZ에는 정확한 검정이 없어서 어림으로 본다: 같은 길이 난수 수열 1,000개의 표준편차로 두 값의 차이의
    95% 범위(±1.96×√2×표준편차)를 잡고, 그 밖이면 뚜렷한 변화로 친다.
    """
    la, lb = result["quarters"][a]["lz"], result["quarters"][b]["lz"]
    limit = 1.96 * (la["ref_sd"] ** 2 + lb["ref_sd"] ** 2) ** 0.5
    diff = lb["norm"] - la["norm"]
    return {"a": a, "b": b, "norm_a": la["norm"], "norm_b": lb["norm"], "diff": diff, "limit": limit,
            "clear": abs(diff) > limit}


def moved(result, a, b):
    """a쿼터에서 b쿼터로 가며 주 지표가 뚜렷이 변한 것. (덜 읽히는 쪽으로 변한 지표들, 더 읽히는 쪽으로 변한 지표들)"""
    down, up = [], []
    for name in MAIN:
        c = comparison(result, name, a, b)
        if c["p"] < ALPHA:
            (down if c["diff"] < 0 else up).append(name)
    lz = lz_change(result, a, b)
    if lz["clear"]:
        (down if lz["diff"] > 0 else up).append("LZ")      # LZ는 올라가는 것이 덜 읽히는 쪽
    return down, up


def _values(result, q):
    e = result["quarters"][q]
    return "N1 %.0f%%, N3 %.0f%%, LZ %.2f" % (100 * hit_rate(result, q, "N1"), 100 * hit_rate(result, q, "N3"),
                                              e["lz"]["norm"])


def interpret(result):
    """4번 질문(덜 읽히게 됐나, 버릇이 옮겨 갔나)에 대한 기계적인 1차 판정. 최종 해석은 사람이 한다.

    쿼터마다 주 지표(N1·N3·LZ)로 '읽히는가'를 정하고 1쿼터와 견준다. '읽힘'에서 '안 읽힘'으로 바뀐 것만으로는
    변했다고 하지 않고, 지표 자체가 뚜렷이 변했을 때만 '덜 읽히게 됨'으로 적는다. 받은 강화(골 성공률)는 따로 덧붙인다.
    쿼터마다 {"q", "verdict"(판정), "values"(주 지표 값), "tail"(받은 강화)}를 돌려준다(네 쿼터가 다 있지 않으면 빈 목록).
    """
    qd = result["quarters"]
    if not all(q in qd for q in (1, 2, 3, 4)):
        return []
    out = []

    def add(q, verdict, tail=""):
        out.append({"q": q, "verdict": verdict, "values": _values(result, q), "tail": tail})

    base = qd[1]["readable"]
    shuffle = result.get("q1_shuffle")
    if not base:
        add(1, "주 지표로는 읽히는 버릇이 뚜렷하지 않음(전제가 약함)")
    else:
        verdict = "읽히는 버릇이 있음(%s)" % "·".join(base)
        if shuffle and "LZ" not in base and not any(shuffle[n]["p"] < ALPHA for n in base):
            verdict += ". 다만 순서를 섞어도 비슷하게 읽히므로 순서의 버릇이라기보다 한쪽 쏠림일 수 있음"
        add(1, verdict)

    for q in (2, 3):
        now = qd[q]["readable"]
        down, up = moved(result, 1, q)
        if base and not now:
            verdict = "덜 읽히게 됨(%s 뚜렷이 변함)" % "·".join(down) if down else "읽히지 않는 쪽으로 바뀌었으나 변화는 우연 범위 안"
        elif base and now:
            if [n for n in base if n not in now] and [n for n in now if n not in base]:
                verdict = "버릇이 옮겨 갔을 가능성(%s → %s)" % ("·".join(base), "·".join(now))
            elif down:
                verdict = "줄었지만 여전히 읽힘(%s)" % "·".join(now)
            else:
                verdict = "여전히 읽힘(%s)" % "·".join(now)
        elif now:
            verdict = ("1쿼터에 없던 버릇이 읽힘(%s)" % "·".join(now) if up
                       else "읽히는 쪽으로 바뀌었으나 변화는 우연 범위 안(%s)" % "·".join(now))
        else:
            verdict = "계속 읽히지 않음"
        rf = qd[q]["reinforce"]
        tail = "받은 강화: 골 %.0f%%(%s)" % (100 * qd[q]["goal_rate"], rf["status"])
        if rf["status"] == EXPLOITED:
            tail += " → 골키퍼를 파고든 경우"
        elif rf["status"] != READ and now:
            tail += " → 골키퍼는 못 읽었지만 수열에는 규칙이 남아 있음"
        add(q, verdict, tail)

    before, after = qd[3]["readable"], qd[4]["readable"]
    down, up = moved(result, 3, 4)
    if after and up:
        verdict = "수반성을 끄자 다시 읽히기 시작함(되돌아감: %s 뚜렷이 변함)" % "·".join(up)
    elif after and before:
        verdict = "3쿼터와 비슷하게 읽힘"
    elif after:
        verdict = "읽히는 쪽으로 바뀌었으나 변화는 우연 범위 안"
    elif before:
        verdict = "3쿼터보다 덜 읽힘(%s 뚜렷이 변함)" % "·".join(down) if down else "읽히지 않는 쪽으로 바뀌었으나 변화는 우연 범위 안"
    else:
        verdict = "수반성을 꺼도 읽히지 않는 상태가 이어짐"
    add(4, verdict)
    return out


def verdict_text(v, values=True):
    """판정 한 줄. values=False면 주 지표 값은 빼고(표에 이미 있을 때) 짧게."""
    parts = [v["verdict"]] + ([v["values"]] if values else []) + ([v["tail"]] if v["tail"] else [])
    return "%d쿼터: %s" % (v["q"], ". ".join(parts))


def pooled_premise(results):
    """1쿼터 전제 확인을 참여자 전체를 합쳐서 한 것.

    이항 검정은 모든 참여자의 적중 수와 판수를 더해서 한다. 순서 섞기 검정은 사람마다 자기 수열을 따로
    섞은 결과를 같은 회차끼리 합쳐서(판수로 가중) '전체 적중률'의 분포를 만든 뒤 실제 값과 견준다.
    """
    rows = [r for r in results if r and 1 in r["quarters"]]
    out = {"n_people": len(rows), "tests": {}}
    for name in PREMISE:
        if not rows:
            break
        k = sum(r["quarters"][1]["hit"][name][0] for r in rows)
        n = sum(r["quarters"][1]["hit"][name][1] for r in rows)
        entry = {"k": k, "n": n, "rate": k / n, "ci": wilson_ci(k, n),
                 "p_gt": binom_test(k, n, alternative="greater"), "shuffle": None}
        shuffled = [r["q1_shuffle"][name] for r in rows if r.get("q1_shuffle")]
        if len(shuffled) == len(rows):
            m = min(len(s["null"]) for s in shuffled)
            weight = sum(s["n"] for s in shuffled)
            null = sorted(sum(s["null"][i] * s["n"] for s in shuffled) / weight for i in range(m))
            observed = sum(s["observed"] * s["n"] for s in shuffled) / weight
            entry["shuffle"] = {"observed": observed, "null_mean": sum(null) / m, "null_95": null[int(0.95 * m) - 1],
                                "p": (1 + sum(1 for v in null if v >= observed - 1e-12)) / (m + 1)}
        out["tests"][name] = entry
    out["lz"] = pooled_lz(rows)
    return out


def pooled_lz(rows, n_draw=5000, seed=20261205):
    """1쿼터 LZ 압축률의 참여자 평균이 '난수 수열을 같은 수만큼 뽑았을 때의 평균'보다 낮은지.

    기준이 되는 난수 수열 1,000개에서 참여자 수만큼 뽑아 평균 내기를 n_draw번 되풀이해 분포를 만든다.
    """
    rows = [r for r in rows if 1 in r["quarters"]]
    if not rows:
        return None
    lengths = {r["quarters"][1]["n"] for r in rows}
    values = [r["quarters"][1]["lz"]["norm"] for r in rows]
    mean = sum(values) / len(values)
    out = {"n_people": len(rows), "mean": mean, "values": values, "null_lo": None, "null_hi": None, "p_lt": None}
    if len(lengths) != 1:                 # 판수가 다른 기록이 섞이면 기준 분포를 하나로 잡을 수 없다
        return out
    refs = {r["quarters"][1]["lz"]["n_ref"] for r in rows}
    if len(refs) != 1:
        return out
    ref = lz_reference(lengths.pop(), refs.pop())
    ref_mean = sum(ref) / len(ref)
    rnd = random.Random(seed)
    null = sorted(sum(rnd.choice(ref) for _ in rows) / len(rows) / ref_mean for _ in range(n_draw))
    out.update({"null_lo": null[int(0.025 * n_draw)], "null_hi": null[int(0.975 * n_draw) - 1],
                "p_lt": (1 + sum(1 for v in null if v <= mean + 1e-12)) / (n_draw + 1)})
    return out


def group_summary(results):
    """참여자 전체 요약(보조): 쿼터별 평균, 짝지은 차이의 부호 뒤집기 검정, 1쿼터 전제 확인(전체), 파고든 경우 목록."""
    everyone = [r for r in results if r]
    results = [r for r in everyone if all(q in r["quarters"] for q in (1, 2, 3, 4))]
    out = {"n": len(results), "means": {}, "paired": [], "q1_pooled": pooled_premise(everyone),
           "exploited": [(r["pid"], q, e["goals"], e["n"], e["reinforce"]["p_gt"])
                         for r in everyone for q, e in sorted(r["quarters"].items()) if e["exploited"]]}
    if not results:
        return out
    measures = {name: (lambda r, q, name=name: hit_rate(r, q, name)) for name in HIT_NAMES}
    measures["LZ"] = lambda r, q: r["quarters"][q]["lz"]["norm"]
    measures["골 성공률"] = lambda r, q: r["quarters"][q]["goal_rate"]
    measures["번갈아 차기"] = lambda r, q: r["quarters"][q]["alt"]
    for name, fn in measures.items():
        out["means"][name] = {}
        for q in (1, 2, 3, 4):
            vals = [fn(r, q) for r in results]
            out["means"][name][q] = {"mean": st.mean(vals), "sd": st.pstdev(vals) if len(vals) > 1 else 0.0,
                                     "values": vals}
        for a, b in COMPARE_PAIRS:
            diffs = [fn(r, b) - fn(r, a) for r in results]
            test = sign_flip_test(diffs)
            test.update({"measure": name, "a": a, "b": b, "n_down": sum(1 for d in diffs if d < 0),
                         "n_up": sum(1 for d in diffs if d > 0)})
            out["paired"].append(test)
    return out
