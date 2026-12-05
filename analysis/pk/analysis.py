"""분석 계획(CLAUDE.md)의 계산 부분. 한 세션을 받아 지표를 모두 계산한다.

    1. 전제 확인(1쿼터): 이항 검정, 순서 섞기 검정, 버릇 지표
    2. 학습 곡선: 30판 블록별 적중률
    3. 쿼터 비교: 1 대 2·3, 3 대 4
    4. 덜 읽히게 된 것인가, 버릇이 옮겨 간 것인가: K4/K5, 쿼터마다 새로 배우는 예측기, Lempel–Ziv
    5. 버릇별 변화: 쿼터별 버릇 지표
"""

import statistics as st

from .engine import BLOCK_SIZE, PREDICTOR_WINDOW
from .metrics import (alternation_rate, binom_test, left_rate, lz_normalized, online_hits, rate,
                      run_histogram, run_lengths, shuffle_test, sign_flip_test, two_proportions,
                      wilson_ci, win_stay_lose_shift)
from .records import check_integrity
from .rng import STREAM_EXTRA, sub_seed

LOGGED = ("P1", "P2", "P3")                       # 게임에서 기록한 예측기
EXTRA = (("K4", 4, False), ("K5", 5, False))      # 훈련에 쓰지 않은 더 긴 예측기(골키퍼처럼 최근 150판만 셈)
RESET = (("N1", 1, False), ("N2", 2, False), ("N3", 3, True))   # 쿼터마다 빈 표에서 새로 배우는 예측기
ALL_SPECS = (("P1", 1, False), ("P2", 2, False), ("P3", 3, True)) + EXTRA
HIT_NAMES = LOGGED + tuple(n for n, _, _ in EXTRA) + tuple(n for n, _, _ in RESET)
COMPARE_PAIRS = ((1, 2), (1, 3), (3, 4), (1, 4))

QUARTER_NAMES = {1: "기저선", 2: "수반 강화", 3: "조형", 4: "비수반 강화"}
QUARTER_KEEPER = {1: "선택과 무관(선방 50%)", 2: "P1로 읽고 뜀", 3: "P3로 읽고 뜀", 4: "선택과 무관(3쿼터 선방률)"}


def _median(values):
    values = [v for v in values if v is not None]
    return st.median(values) if values else None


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
                 "hit": {}, "ci": {}, "p_gt": {}, "p_two": {}}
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
        result["quarters"][q] = entry

        if q == 1 and n_shuffle:
            observed = {name: rate(qhits[name]) for name, _, _ in ALL_SPECS}
            result["q1_shuffle"] = shuffle_test(qs, qg, ALL_SPECS, observed, n_shuffle)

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
    result["note"] = interpret(result)
    return result


def hit_rate(result, q, name):
    k, n = result["quarters"][q]["hit"][name]
    return k / n


def interpret(result):
    """4번 질문(덜 읽히게 됐나, 버릇이 옮겨 갔나)에 대한 기계적인 1차 판정. 최종 해석은 사람이 한다."""
    qd = result["quarters"]
    if not all(q in qd for q in (1, 2, 3, 4)):
        return ""
    notes = []
    premise = [n for n in LOGGED if qd[1]["p_gt"][n] < 0.05]
    shuffle = result.get("q1_shuffle")
    ordered = [n for n in premise if shuffle and shuffle[n]["p"] < 0.05]
    if not premise:
        notes.append("1쿼터에 뚜렷이 읽히는 버릇이 없음(전제가 약함)")
    elif shuffle and not ordered:
        notes.append("1쿼터에 읽히기는 하지만(%s) 한쪽으로 쏠린 탓이고, 순서에 든 버릇은 뚜렷하지 않음" % ", ".join(premise))
    else:
        notes.append("1쿼터에 읽히는 버릇이 있음(%s)" % ", ".join(premise))
    for q, keeper in ((2, "P1"), (3, "P3")):
        base = hit_rate(result, 1, keeper)
        now = hit_rate(result, q, keeper)
        cmp = two_proportions(*qd[1]["hit"][keeper], *qd[q]["hit"][keeper])
        if cmp["p"] < 0.05 and now < base:
            fresh = "N1" if keeper == "P1" else "N3"
            # 다른 지표로는 아직 읽히는가: 새로 배운 예측기가 50%보다 높거나, 더 긴 예측기가 50%와 다르거나,
            # LZ가 난수 범위보다 낮으면 '읽힌다'로 본다.
            still = (qd[q]["lz"]["norm"] < qd[q]["lz"]["ref_lo"] or qd[q]["p_gt"][fresh] < 0.05
                     or min(qd[q]["p_two"]["K4"], qd[q]["p_two"]["K5"]) < 0.05)
            if still:
                notes.append("%d쿼터: %s 적중률은 떨어졌지만(%.0f%%→%.0f%%) 다른 지표로는 여전히 읽힘 → 버릇이 옮겨 갔을 가능성"
                             % (q, keeper, 100 * base, 100 * now))
            else:
                notes.append("%d쿼터: %s 적중률이 떨어지고(%.0f%%→%.0f%%) 다른 지표도 무작위 수준 → 덜 읽히게 됨"
                             % (q, keeper, 100 * base, 100 * now))
        else:
            notes.append("%d쿼터: %s 적중률 변화가 뚜렷하지 않음(%.0f%%→%.0f%%)" % (q, keeper, 100 * base, 100 * now))
    back = two_proportions(*qd[3]["hit"]["N1"], *qd[4]["hit"]["N1"])
    if back["p"] < 0.05 and back["diff"] > 0:
        notes.append("4쿼터: 수반성을 끄자 다시 읽히기 시작함(되돌아감)")
    return " / ".join(notes)


def group_summary(results):
    """참여자 전체 요약(보조): 쿼터별 평균과 짝지은 차이의 부호 뒤집기 검정."""
    results = [r for r in results if r and all(q in r["quarters"] for q in (1, 2, 3, 4))]
    out = {"n": len(results), "means": {}, "paired": []}
    if not results:
        return out
    measures = {name: (lambda r, q, name=name: hit_rate(r, q, name)) for name in HIT_NAMES}
    measures["LZ"] = lambda r, q: r["quarters"][q]["lz"]["norm"]
    measures["골 비율"] = lambda r, q: r["quarters"][q]["goal_rate"]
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
