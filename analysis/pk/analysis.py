"""분석 계획(CLAUDE.md)의 계산 부분. 한 세션을 받아 지표를 모두 계산한다.

지표의 역할
    주 지표     N1·N3 적중률과 LZ 압축률. 쿼터 사이의 비교는 이것으로 한다.
                N1·N3은 쿼터마다 빈 표에서 새로 배우는 예측기라서 그 쿼터의 수열만으로 값이 정해진다.
                '읽힘' 판정은 세 지표를 따로 보지 않고 가장 강한 것을 난수 수열의 '가장 강한 것'과 견준다
                (종합 p. 무작위로 차는 사람이 한 쿼터에서 읽힌다고 나올 확률이 5%를 넘지 않게 하려는 것).
    받은 강화   쿼터별 골 성공률(= 1 − 골키퍼 선방률). '실제로 받은 강화의 양'으로 따로 보고한다.
                읽는 골키퍼의 쿼터에서 골 성공률이 50%를 뚜렷이 넘으면 '골키퍼를 파고든 경우'로 표시한다.
    수반성의 강도  읽는 골키퍼의 쿼터에서 골키퍼가 실제로 '읽고 뛴' 판의 비율과 그 판에서의 선방률.
                기준에 드는 문맥이 없어 무작위로 뛴 판('찍은 판')에서는 결과가 선택과 무관하다.
    보조        게임에서 기록한 P1·P2·P3(골키퍼가 실제로 읽은 정도), 더 긴 K4·K5, N2, 버릇 지표.
    사후 보조   자료를 본 뒤에 만든 보조 지표(2026-12-06 사용자 요청). 분석 계획에 처음부터 있던 것이 아니므로 보조 근거로만 쓴다.
                기억이 짧은 예측기(최근 10·20·30판, metrics.short_memory_test)와 N3의 2→3쿼터 비교(POSTHOC_PAIRS).

계산하는 것
    1. 전제 확인(1쿼터): 이항 검정, 순서 섞기 검정(참여자별. 전체를 합친 것은 group_summary), 버릇 지표
    2. 학습 곡선: 30판 블록별 적중률
    3. 쿼터 비교: 1 대 2·3, 3 대 4
    4. 덜 읽히게 된 것인가, 버릇이 옮겨 간 것인가
    5. 버릇별 변화: 쿼터별 버릇 지표
"""

import random
import statistics as st

from .engine import BLOCK_SIZE, KEEPER_BY_QUARTER, PREDICTOR_WINDOW, TRIALS_PER_QUARTER
from .kickers import make_kicker
from .metrics import (FAMILY, alternation_rate, binom_test, family_reference, family_test, left_rate, lz_normalized,
                      lz_reference, minp_test, online_hits, rate, run_histogram, run_lengths, short_memory_test,
                      shuffle_test, sign_flip_test, two_proportions, wilson_ci, win_stay_lose_shift)
from .records import check_integrity, random_pid, simulate_session
from .rng import STREAM_EXTRA, sub_seed

LOGGED = ("P1", "P2", "P3")                       # 게임에서 기록한 예측기(골키퍼와 같은 방식: 최근 150판)
EXTRA = (("K4", 4, False), ("K5", 5, False))      # 훈련에 쓰지 않은 더 긴 예측기(골키퍼처럼 최근 150판만 셈)
RESET = (("N1", 1, False), ("N2", 2, False), ("N3", 3, True))   # 쿼터마다 빈 표에서 새로 배우는 예측기
MAIN = ("N1", "N3")                               # 쿼터 비교의 주 지표(여기에 LZ 압축률을 더한다)
PREMISE_SPECS = RESET + EXTRA                     # 1쿼터 전제 확인에 쓰는 예측기
PREMISE = tuple(name for name, _, _ in PREMISE_SPECS)
HIT_NAMES = tuple(n for n, _, _ in RESET) + LOGGED + tuple(n for n, _, _ in EXTRA)
COMPARE_PAIRS = ((1, 2), (1, 3), (3, 4), (1, 4))
POSTHOC_PAIRS = (("N3", 2, 3),)                   # 자료를 본 뒤에 더한 비교(3쿼터 골키퍼가 결과까지 보게 되었을 때 N3가 줄었나)
ALPHA = 0.05

QUARTER_NAMES = {1: "기저선", 2: "수반 강화", 3: "조형", 4: "비수반 강화"}
QUARTER_KEEPER = {1: "선택과 무관(선방 50%)", 2: "P1로 읽고 뜀", 3: "P3로 읽고 뜀", 4: "선택과 무관(3쿼터 선방률)"}
# 읽는 골키퍼의 쿼터에서 골 성공률로 나눈 강화 상태
EXPLOITED, READ, NEAR_CHANCE, NONCONTINGENT = "파고듦", "읽힘", "50% 근처", "선택과 무관"
GUESS_LEVEL = "rand"                              # 골키퍼가 무작위로 뛴 판의 단계 이름
LEVEL_ORDER = ("k5", "k4", "k3o", "k3", "k2o", "k2", "k1o", "k1", "k0o", "k0", GUESS_LEVEL)
LEVEL_TEXT = {"k3o": "직전 3번+결과", "k2o": "직전 2번+결과", "k1o": "직전 1번+결과", "k0o": "직전 결과만",
              "k3": "직전 3번", "k2": "직전 2번", "k1": "직전 1번", "k0": "전체 좌우 횟수", GUESS_LEVEL: "찍음"}


def _median(values):
    values = [v for v in values if v is not None]
    return st.median(values) if values else None


def play_timing(trials):
    """경기에 걸린 시간: 첫 판이 화면에 나온 때부터 마지막 판을 찬 때까지(ms), 멈춘 뒤 찬 판의 수.

    시각이 없는 기록(결과 코드에서 되살린 것)이면 None.
    """
    shown = [r.get("shown_ms") for r in trials]
    touch = [r.get("touch_ms") for r in trials]
    if not trials or shown[0] is None or touch[-1] is None:
        return None
    return {"play_ms": touch[-1] - shown[0], "away_trials": sum(1 for r in trials if r.get("away"))}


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


def contingency(rows):
    """수반성의 강도: 읽는 골키퍼의 쿼터에서 골키퍼가 실제로 읽고 뛴 판이 얼마나 되고, 그 판에서 얼마나 막았는가.

    rows는 한 쿼터의 판 기록. 판마다 골키퍼가 쓴 문맥 단계(gk_lvl)가 기록되어 있다.
        읽고 뛴 판   기준에 드는 문맥(어느 길이든)의 횟수로 방향을 정한 판. 이 판의 결과는 '지난 선택에서 읽힌 대로
                     찼는가'에 달려 있다(읽힌 대로 차면 선방, 벗어나면 골).
        찍은 판      기준에 드는 문맥이 하나도 없어 무작위로 뛴 판("rand"). 결과가 선택과 무관하게 반반이다.
    선택과 무관한 쿼터(1·4쿼터)에는 해당하지 않는다(applies=False).
    """
    used = [r for r in rows if (r.get("gk_mode") or "sched") != "sched" and r.get("gk_lvl")]
    if not used:
        return {"applies": False}
    read = [r for r in used if r["gk_lvl"] != GUESS_LEVEL]
    guess = [r for r in used if r["gk_lvl"] == GUESS_LEVEL]
    saves_read = sum(1 - r["goal"] for r in read)
    saves_guess = sum(1 - r["goal"] for r in guess)
    counts = {}
    for r in used:
        c = counts.setdefault(r["gk_lvl"], [0, 0])
        c[0] += 1
        c[1] += 1 - r["goal"]
    levels = [(lvl, counts[lvl][0], counts[lvl][1]) for lvl in LEVEL_ORDER if lvl in counts]
    levels += [(lvl, c[0], c[1]) for lvl, c in sorted(counts.items()) if lvl not in LEVEL_ORDER]
    return {
        "applies": True, "n": len(used),
        "n_read": len(read), "read_rate": len(read) / len(used),
        # 아래 비율과 p값은 해당하는 판이 하나도 없으면 None
        "saves_read": saves_read, "save_rate_read": saves_read / len(read) if read else None,
        "ci_read": wilson_ci(saves_read, len(read)) if read else None,
        "p_read": binom_test(saves_read, len(read), alternative="greater") if read else None,     # 50%보다 높은가(단측)
        "p_two": binom_test(saves_read, len(read), alternative="two-sided") if read else None,    # 50%와 다른가(양측)
        "n_guess": len(guess), "saves_guess": saves_guess,
        "save_rate_guess": saves_guess / len(guess) if guess else None,
        "levels": levels,                      # [(단계 이름, 판수, 그 가운데 선방)]
    }


_CONTINGENCY_BASELINE = {}


def contingency_baseline(n_per_quarter=TRIALS_PER_QUARTER, n_sessions=200, seed=20261205):
    """버릇 없이(반반으로 무작위) 차는 가짜 키커가 얻는 '수반성의 강도'. 실제 참여자의 값을 읽을 때 기준으로 쓴다.

    골키퍼가 문맥을 쓰는 기준은 느슨해서(표준편차 한 개) 버릇이 전혀 없어도 기준을 우연히 넘는 문맥이 자주 생긴다.
    그래서 '읽고 뛴 판의 비율'은 버릇이 없어도 0이 아니다(대신 그 판의 선방률이 50%다).
    쿼터마다 {"share_mean", "share_lo", "share_hi"(읽고 뛴 판의 비율: 평균과 가운데 95%), "save_read", "save_guess"}.
    """
    key = (n_per_quarter, n_sessions, seed)
    if key not in _CONTINGENCY_BASELINE:
        rnd = random.Random(seed + 31)
        acc = {}
        for i in range(n_sessions):
            s = simulate_session(make_kicker("random", seed=seed + i), random_pid(rnd), n_per_quarter=n_per_quarter)
            for q in s.quarters:
                c = contingency(s.quarter(q))
                if c["applies"]:
                    a = acc.setdefault(q, {"share": [], "n_read": 0, "saves_read": 0, "n_guess": 0, "saves_guess": 0})
                    a["share"].append(c["read_rate"])
                    for name in ("n_read", "saves_read", "n_guess", "saves_guess"):
                        a[name] += c[name]
        out = {"n_sessions": n_sessions, "quarters": {}}
        for q, a in acc.items():
            share = sorted(a["share"])
            out["quarters"][q] = {
                "share_mean": sum(share) / len(share), "share_lo": share[int(0.025 * len(share))],
                "share_hi": share[max(0, int(0.975 * len(share)) - 1)],
                "save_read": a["saves_read"] / a["n_read"] if a["n_read"] else float("nan"),
                "save_guess": a["saves_guess"] / a["n_guess"] if a["n_guess"] else float("nan")}
        _CONTINGENCY_BASELINE[key] = out
    return _CONTINGENCY_BASELINE[key]


def analyze_session(session, n_shuffle=1000, n_lz_ref=1000, n_read_ref=None):
    """한 세션의 모든 지표. 판 기록이 없는 세션(재동의 안 함 등)은 None.

    n_read_ref는 '읽힘' 판정의 기준 분포 크기. 주지 않으면 저장해 둔 큰 기준 분포를 쓴다(metrics.family_null).
    """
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
              "quarters": {}, "blocks": [], "comparisons": [], "q1_shuffle": None, "n_read_ref": n_read_ref,
              "timing": play_timing(session.trials)}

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
        entry["contingency"] = contingency([session.trials[i] for i in idx])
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
            "short_memory": short_memory_test(qs, qg),          # 자료를 본 뒤에 만든 보조 지표
        })
        entry["read_test"] = family_test(entry["hit"]["N1"][0], entry["hit"]["N3"][0], entry["lz"]["c"], len(idx),
                                         n_read_ref)
        entry["readable"] = readable(entry)
        result["quarters"][q] = entry

        if q == 1 and n_shuffle:
            observed = {name: rate(qhits[name]) for name in PREMISE}
            result["q1_shuffle"] = shuffle_test(qs, qg, PREMISE_SPECS, observed, n_shuffle,
                                                seed=sub_seed(session.seed, STREAM_EXTRA + 40), family=FAMILY)

        for b0 in range(0, len(idx), BLOCK_SIZE):
            part = idx[b0:b0 + BLOCK_SIZE]
            block = {"q": q, "block": len(result["blocks"]) + 1, "n": len(part),
                     "goal": rate([goals[i] for i in part]), "goals": sum(goals[i] for i in part)}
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
    result["posthoc"] = []                       # 자료를 본 뒤에 더한 비교
    for name, a, b in POSTHOC_PAIRS:
        if a in qd and b in qd:
            ka, na = qd[a]["hit"][name]
            kb, nb = qd[b]["hit"][name]
            cmp = two_proportions(ka, na, kb, nb)
            cmp.update({"measure": name, "a": a, "b": b, "rate_a": ka / na, "rate_b": kb / nb})
            result["posthoc"].append(cmp)
    result["verdicts"] = interpret(result)
    result["notes"] = [verdict_text(v) for v in result["verdicts"]]
    result["note"] = " / ".join(result["notes"])
    return result


def hit_rate(result, q, name):
    k, n = result["quarters"][q]["hit"][name]
    return k / n


def readable(entry):
    """그 쿼터의 수열이 주 지표로 '읽히는가'. 읽히는 근거가 된 지표 이름들을 돌려준다(없으면 빈 목록).

    세 주 지표(N1, N3, LZ)를 따로따로 판정하면 무작위로 차도 9%쯤이 읽힌다고 나온다. 그래서 세 지표 가운데
    가장 강한 것을 난수 수열의 '가장 강한 것'과 견준 종합 p(entry["read_test"]["p"])가 5%보다 작을 때만
    읽힌다고 본다. 읽힌다고 본 쿼터에서는 근거로 '지표 하나만 봐도 뚜렷한(단측 p<.05)' 지표들을 적는다.
    """
    test = entry["read_test"]
    if not test["p"] < ALPHA:
        return []
    return [name for name in FAMILY if test["each"][name] < ALPHA]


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
        if shuffle and shuffle.get("family") and not shuffle["family"]["p"] < ALPHA:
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
    out["family"] = pooled_family(rows)
    return out


def pooled_family(rows, n_draw=5000, seed=20261205, n_ref=2000):
    """1쿼터의 세 주 지표를 전체 참여자로 합친 뒤(적중 수는 더하고 LZ 조각 수도 더함) 가장 강한 것을 견준 종합 p.

    random   난수 기준: 난수 수열 n_ref개의 지표 가운데 참여자 수만큼 뽑아 똑같이 합치기를 n_draw번 되풀이한 분포와
             견준다. (쏠림도 버릇으로 친다)
    shuffle  순서 섞기 기준: 사람마다 자기 수열을 섞은 결과를 같은 회차끼리 합친 분포와 견준다.
             (쏠림은 남기고 순서의 버릇만 본다)
    계산할 수 없으면 None(판수가 다른 기록이 섞였거나 순서 섞기를 하지 않은 경우).
    """
    rows = [r for r in rows if 1 in r["quarters"]]
    out = {"random": None, "shuffle": None}
    if not rows:
        return out
    q1 = [r["quarters"][1] for r in rows]
    lengths = {e["n"] for e in q1}
    if len(lengths) == 1:
        triples = family_reference(lengths.pop(), n_ref)
        rnd = random.Random(seed + 7)
        null = {name: [] for name in FAMILY}
        for _ in range(n_draw):
            picks = [rnd.choice(triples) for _ in rows]
            for j, name in enumerate(FAMILY):
                null[name].append(sum(t[j] for t in picks))
        observed = {"N1": sum(e["hit"]["N1"][0] for e in q1), "N3": sum(e["hit"]["N3"][0] for e in q1),
                    "LZ": sum(e["lz"]["c"] for e in q1)}
        out["random"] = minp_test(observed, null, lower=("LZ",))
    shuffled = [r.get("q1_shuffle") for r in rows]
    if all(s and "family" in s for s in shuffled):
        size = min(len(s["LZ"]["null"]) for s in shuffled)
        weight = sum(s["N1"]["n"] for s in shuffled)
        null, observed = {}, {}
        for name in ("N1", "N3"):
            null[name] = [sum(s[name]["null"][i] * s[name]["n"] for s in shuffled) / weight for i in range(size)]
            observed[name] = sum(s[name]["observed"] * s[name]["n"] for s in shuffled) / weight
        null["LZ"] = [sum(s["LZ"]["null"][i] for s in shuffled) for i in range(size)]
        observed["LZ"] = sum(s["LZ"]["observed"] for s in shuffled)
        out["shuffle"] = minp_test(observed, null, lower=("LZ",))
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
