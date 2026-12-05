#!/usr/bin/env python3
"""가짜 키커 검증: 예측기와 분석이 기대대로 나오는지 600판 시뮬레이션으로 확인한다.

사용법
    python analysis/simulate.py                 # 키커마다 200세션
    python analysis/simulate.py --sessions 50   # 빠르게
결과
    data/sim/simulation_report.md   표 모음(예측기 적중률, 주 지표 N1·N3·LZ, 자동 판정이 나오는 비율, 수반성의 강도, 구분력)
    data/sim/trials.csv, sessions.csv, codes.txt   키커마다 한 세션씩(분석 스크립트 시험용)
"""

import argparse
import math
import os
import random
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pk.analysis import ALPHA, EXPLOITED, analyze_session, hit_rate    # noqa: E402
from pk.engine import KEEPER_MIN_CHI, PREDICTOR_WINDOW                # noqa: E402
from pk.kickers import KICKER_KINDS, make_kicker                      # noqa: E402
from pk.metrics import (binom_pmf, critical_count, family_null, family_test, family_thresholds,   # noqa: E402
                        lz76, lz_reference, online_hits, power_one_sample, power_two_sample, rate)
from pk.records import (code_from_session, random_pid, simulate_session,   # noqa: E402
                        write_sessions_csv, write_trials_csv)

EXPECTED = {
    "random": "모든 예측기 50% 근처",
    "biased": "쏠림만으로도 50%보다 높게 읽힘",
    "alt70": "P1부터 잘 읽힘",
    "alt60": "P1부터 읽히지만 약하게",
    "pattern": "P2부터 거의 100%",
    "pattern_noisy": "P1은 50% 근처, P2부터 읽힘",
    "wsls": "P3에서만 거의 100%",
    "wsls80": "P3에서 가장 잘 읽힘",
    "learner": "쿼터에 따라 변함",
    "switcher": "쿼터에 따라 변함",
}
# 비교용: 예전 설계(첫 판부터 누적). 지금 설계는 최근 150판만 센다.
CUMULATIVE = {"P1": {"window": None}, "P2": {"window": None}, "P3": {"window": None}}


def pct(x):
    return "%.1f%%" % (100 * x)


HITS = ("p1", "p2", "p3", "k4", "k5", "n1", "n3")
MEASURES = ("goal",) + HITS + ("lz", "alt")
# 자동 판정이 나온 세션의 비율. read = 세 주 지표를 함께 본 판정(지금 방식), read_any = 지표를 따로따로 본 판정(예전 방식),
# read_n1 등 = 그 지표 하나만 봤을 때
FLAGS = ("read", "read_any", "read_n1", "read_n3", "read_lz", "exploit")
READING = (2, 3)                                                  # 골키퍼가 읽고 뛰는 쿼터


def run_many(kind, n_sessions, predictor_options=None, analyze=True):
    """한 종류의 키커로 여러 세션을 돌려 쿼터별 평균을 낸다. analyze=False면 골 성공률과 블록만(빠르다)."""
    rnd = random.Random(1000 + KICKER_KINDS.index(kind))   # 키커 종류마다 다른 참여자 ID들
    acc = {q: {m: [] for m in MEASURES + FLAGS} for q in (1, 2, 3, 4)}
    cont = {q: {"share": [], "n_read": 0, "saves_read": 0, "n_guess": 0, "saves_guess": 0} for q in READING}
    blocks = {m: [[] for _ in range(20)] for m in ("p1", "p3", "goal")}
    first = None
    for i in range(n_sessions):
        pid = random_pid(rnd)
        s = simulate_session(make_kicker(kind, seed=i + 1), pid, predictor_options=predictor_options)
        if first is None:
            first = s
        for b in range(20):
            rows = s.trials[b * 30:(b + 1) * 30]
            blocks["p1"][b].append(rate([r["p1_hit"] for r in rows]))
            blocks["p3"][b].append(rate([r["p3_hit"] for r in rows]))
            blocks["goal"][b].append(rate([r["goal"] for r in rows]))
        if not analyze:
            for q in (1, 2, 3, 4):
                acc[q]["goal"].append(rate(s.column("goal", q)))
            continue
        r = analyze_session(s, n_shuffle=0)                # 실제 분석과 같은 계산을 그대로 쓴다
        for q in (1, 2, 3, 4):
            e = r["quarters"][q]
            acc[q]["goal"].append(e["goal_rate"])
            for m in HITS:
                acc[q][m].append(hit_rate(r, q, m.upper()))
            acc[q]["lz"].append(e["lz"]["norm"])
            acc[q]["alt"].append(e["alt"])
            alone = {"N1": e["p_gt"]["N1"] < ALPHA, "N3": e["p_gt"]["N3"] < ALPHA,
                     "LZ": e["lz"]["norm"] < e["lz"]["ref_lo"]}
            acc[q]["read"].append(1 if e["readable"] else 0)
            acc[q]["read_any"].append(1 if any(alone.values()) else 0)
            acc[q]["read_n1"].append(1 if alone["N1"] else 0)
            acc[q]["read_n3"].append(1 if alone["N3"] else 0)
            acc[q]["read_lz"].append(1 if alone["LZ"] else 0)
            acc[q]["exploit"].append(1 if e["reinforce"]["status"] == EXPLOITED else 0)
            c = e["contingency"]
            if q in cont and c["applies"]:
                cont[q]["share"].append(c["read_rate"])
                for name in ("n_read", "saves_read", "n_guess", "saves_guess"):
                    cont[q][name] += c[name]
    mean = {q: {m: st.mean(v) for m, v in acc[q].items() if v} for q in acc}
    sd = {q: {m: st.pstdev(v) for m, v in acc[q].items() if v} for q in acc}
    block_mean = {m: [st.mean(v) for v in blocks[m]] for m in blocks}
    return {"mean": mean, "sd": sd, "blocks": block_mean, "first": first, "raw": acc, "cont": cont}


def chance_rate_check(n=150, n_seq=20000, seed=4242):
    """버릇 없는 난수 수열 n_seq개(기준 분포를 만들 때 쓰지 않은 것)에서 '읽힘'으로 나오는 비율.

    돌려주는 것: (세 주 지표를 함께 본 판정의 비율, 지표를 따로따로 5%로 본 예전 방식의 비율)
    """
    rnd = random.Random(seed)
    crit = critical_count(n)
    ref = lz_reference(n)
    lz_low = ref[int(0.025 * len(ref))]                 # 예전 방식: 조각 수가 난수 수열의 95% 범위보다 적으면 읽힘
    together = separately = 0
    for i in range(n_seq):
        shots = [rnd.getrandbits(1) for _ in range(n)]
        goals = [rnd.getrandbits(1) for _ in range(n)]
        k1 = sum(online_hits(shots, goals, 1, False, seed=3 * i))
        k3 = sum(online_hits(shots, goals, 3, True, seed=3 * i + 1))
        c = lz76(shots)
        together += family_test(k1, k3, c, n)["p"] < ALPHA
        separately += (k1 >= crit or k3 >= crit or c < lz_low)
    return together / n_seq, separately / n_seq


def share_range(values):
    """가운데 95% 범위(값이 적으면 최소~최대)."""
    values = sorted(values)
    return values[int(0.025 * len(values))], values[max(0, int(0.975 * len(values)) - 1)]


def section_discrimination(lines, random_result):
    lines.append("## 150판으로 적중률 차이를 어디까지 구분할 수 있나\n")
    lines.append("### (가) 한 쿼터의 적중률이 50%보다 높은지\n")
    lines.append("| 판수 | 우연 수준(50%)에서 95%가 들어가는 범위 | 50%보다 높다고 볼 수 있는 최소 적중률(단측 5%) |")
    lines.append("|---|---|---|")
    for n in (30, 150, 300, 600):
        lo = max(k for k in range(n + 1) if sum(binom_pmf(i, n) for i in range(k)) <= 0.025)
        hi = n - lo
        crit = critical_count(n)
        lines.append("| %d | %d~%d개 (%s~%s) | %d개 (%s) |" % (n, lo, hi, pct(lo / n), pct(hi / n), crit, pct(crit / n)))
    lines.append("")
    lines.append("무작위 키커 시뮬레이션에서 실제로 나온 범위(쿼터 150판, 가운데 95%): "
                 + ", ".join("%s %s~%s" % (name.upper(), pct(lo), pct(hi)) for name, (lo, hi) in random_result.items()) + "\n")
    lines.append("### (나) 150판에서 실제 버릇을 잡아낼 확률(검정력, 단측 5%)\n")
    lines.append("| 진짜 적중률 | 55% | 57.5% | 60% | 62.5% | 65% | 70% |")
    lines.append("|---|---|---|---|---|---|---|")
    lines.append("| 잡아낼 확률 | " + " | ".join(pct(power_one_sample(150, p)) for p in (0.55, 0.575, 0.60, 0.625, 0.65, 0.70)) + " |\n")
    lines.append("### (다) 두 쿼터(각 150판)의 적중률 차이를 잡아낼 확률(양측 5%)\n")
    lines.append("| 진짜 차이 | 5%p (60→55) | 10%p (60→50) | 12.5%p (62.5→50) | 15%p (65→50) | 20%p (70→50) |")
    lines.append("|---|---|---|---|---|---|")
    lines.append("| 잡아낼 확률 | " + " | ".join(pct(power_two_sample(150, a, b)) for a, b in
                                              ((0.60, 0.55), (0.60, 0.50), (0.625, 0.50), (0.65, 0.50), (0.70, 0.50))) + " |\n")
    se = math.sqrt(2 * 0.25 / 150)
    lines.append("두 쿼터 차이의 표준오차는 약 %.1f%%p라서, 한 사람 안에서는 차이가 약 %.0f%%p를 넘어야 우연과 구분되고(양측 5%%), "
                 "80%% 확률로 잡아내려면 진짜 차이가 약 %.0f%%p는 되어야 한다. 30판 블록은 %s 범위에서 우연히 오르내리므로 "
                 "추세를 보는 용도로만 쓴다.\n" % (100 * se, 100 * 1.96 * se, 100 * 2.8 * se, "33%~67%"))


def main():
    ap = argparse.ArgumentParser(description="가짜 키커 검증")
    ap.add_argument("--sessions", type=int, default=200, help="키커마다 돌릴 세션 수")
    ap.add_argument("--out", default="data/sim", help="결과 폴더")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    lines = ["# 가짜 키커 검증 결과\n",
             "키커마다 %d세션(각 600판)을 돌린 평균이다. P1~P3(골키퍼 쪽 기록)과 K4·K5(더 긴 예측기, k=4, 5)는 최근 %d판만 세고, "
             "주 지표인 N1·N3은 쿼터마다 빈 표에서 새로 배운다. LZ는 같은 길이 난수 수열의 평균을 1로 둔 압축률이다.\n"
             % (args.sessions, PREDICTOR_WINDOW),
             "골키퍼(P1~P3)는 '비례' 기준으로 뛴다: 두 쪽 횟수의 차이²이 %g × 횟수 이상인 문맥만 쓰고(차이가 √횟수 이상), 그런 문맥이 없으면 "
             "무작위로 뛴다. 분석용 예측기(N1~N3, K4·K5)는 조금이라도 많이 나온 쪽을 고르는 예전 규칙 그대로다.\n" % KEEPER_MIN_CHI]
    results = {}
    for kind in KICKER_KINDS:
        results[kind] = run_many(kind, args.sessions)
        print("돌림:", kind, flush=True)

    lines.append("## 표 1. 1쿼터(골키퍼가 선택과 무관할 때)의 예측기 적중률\n")
    lines.append("| 가짜 키커 | P1 | P2 | P3 | K4 | K5 | 기대 |")
    lines.append("|---|---|---|---|---|---|---|")
    for kind in KICKER_KINDS:
        r = results[kind]
        lines.append("| %s | %s | %s |" % (
            r["first"].label,
            " | ".join("%s ±%.1f" % (pct(r["mean"][1][m]), 100 * r["sd"][1][m]) for m in ("p1", "p2", "p3", "k4", "k5")),
            EXPECTED[kind]))
    lines.append("")

    lines.append("## 표 2. 쿼터별 주 지표(N1·N3·LZ), 받은 강화(골 성공률), 그 밖의 예측기\n")
    lines.append("쿼터 사이의 비교는 N1·N3·LZ로 한다. 골 성공률은 받은 강화의 양이다(2쿼터의 선방률은 P1 적중률, 3쿼터의 선방률은 P3 적중률과 같다).\n")
    lines.append("| 가짜 키커 | 쿼터 | N1 | N3 | LZ | 골 성공률 | P1 | P2 | P3 | K4 | K5 | 번갈아 찬 비율 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for kind in KICKER_KINDS:
        r = results[kind]
        for q in (1, 2, 3, 4):
            m = r["mean"][q]
            lines.append("| %s | %d | %s | %s | %.2f | %s |" % (
                r["first"].label if q == 1 else "", q, pct(m["n1"]), pct(m["n3"]), m["lz"],
                " | ".join(pct(m[k]) for k in ("goal", "p1", "p2", "p3", "k4", "k5", "alt"))))
    lines.append("")

    limits = family_thresholds(150)
    lines.append("## 표 2-2. 자동 판정이 나오는 비율\n")
    lines.append("한 쿼터(150판)의 기록만으로 '읽힘'과 '골키퍼를 파고든 경우'(읽는 골키퍼의 쿼터에서 골 성공률이 50%보다 뚜렷이 높음)가 "
                 "표시된 세션의 비율이다. 무작위 키커의 줄이 '아무 버릇도 없는데 잘못 표시되는 비율'이다.\n")
    lines.append("'읽힘'은 세 주 지표(N1·N3·LZ)를 함께 보고 판정한다: 셋 가운데 가장 강한 것을 같은 길이 난수 수열 %s개의 '가장 강한 것'과 "
                 "견준 종합 p가 .05보다 작을 때다(150판이면 대략 N1이나 N3이 %d판 이상 맞히거나 LZ 조각 수가 %d개 이하). "
                 "괄호 안은 견주어 보려고 적은 예전 방식이다: 지표를 따로따로 5%% 수준으로 봐서 하나라도 걸리면 읽힘(N1·N3은 %d판 이상, "
                 "LZ 조각 수는 %d개 이하), 그리고 지표 하나씩만 봤을 때 걸리는 비율.\n"
                 % ("{:,}".format(family_null(150)["n_ref"]), limits["hits"], limits["pieces"], critical_count(150),
                    lz_reference(150)[int(0.025 * len(lz_reference(150)))] - 1))
    lines.append("| 가짜 키커 | 1쿼터 읽힘 | (예전 방식: 하나라도 / N1 / N3 / LZ) | 2쿼터 읽힘 (예전) | 3쿼터 읽힘 (예전) | 4쿼터 읽힘 (예전) | 2쿼터 파고듦 | 3쿼터 파고듦 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for kind in KICKER_KINDS:
        m = results[kind]["mean"]
        lines.append("| %s | %s | (%s / %s / %s / %s) | %s (%s) | %s (%s) | %s (%s) | %s | %s |" % (
            results[kind]["first"].label, pct(m[1]["read"]), pct(m[1]["read_any"]), pct(m[1]["read_n1"]), pct(m[1]["read_n3"]),
            pct(m[1]["read_lz"]), pct(m[2]["read"]), pct(m[2]["read_any"]), pct(m[3]["read"]), pct(m[3]["read_any"]),
            pct(m[4]["read"]), pct(m[4]["read_any"]), pct(m[2]["exploit"]), pct(m[3]["exploit"])))
    lines.append("")
    m = results["random"]["mean"]
    total = 4 * args.sessions
    lines.append("무작위 키커 %d세션에서 '읽힘'이 나온 비율(쿼터당 우연 비율): " % args.sessions
                 + ", ".join("%d쿼터 %s" % (q, pct(m[q]["read"])) for q in (1, 2, 3, 4))
                 + ", 네 쿼터 평균 %s. 예전 방식으로는 %s, 평균 %s. (쿼터 %d개에서 잰 비율이라 5%% 근처에서 ±%.1f%%p쯤은 우연히 오르내린다)\n"
                 % (pct(st.mean(m[q]["read"] for q in (1, 2, 3, 4))),
                    ", ".join(pct(m[q]["read_any"]) for q in (1, 2, 3, 4)), pct(st.mean(m[q]["read_any"] for q in (1, 2, 3, 4))),
                    total, 100 * 1.96 * math.sqrt(0.05 * 0.95 / total)))
    n_seq = 100 * args.sessions
    together, separately = chance_rate_check(150, n_seq)
    lines.append("더 정확히 보려고 150판짜리 난수 수열 %s개(기준 분포를 만들 때 쓰지 않은 것)로 따로 쟀다: 세 지표를 함께 본 판정 %s, "
                 "지표를 따로 본 예전 방식 %s.\n" % ("{:,}".format(n_seq), pct(together), pct(separately)))
    print("확인: 난수 수열의 읽힘 비율", flush=True)

    lines.append("## 표 2-3. 수반성의 강도: 골키퍼가 읽고 뛴 판의 비율과 그 판의 선방률\n")
    lines.append("읽는 골키퍼의 쿼터에서, 기준에 드는 문맥으로 방향을 정한 판이 '읽고 뛴 판'이고 그런 문맥이 없어 무작위로 뛴 판이 '찍은 판'이다. "
                 "읽고 뛴 판의 비율은 세션 평균(괄호 안은 세션들의 가운데 95%), 선방률은 모든 세션의 판을 합친 값이다. "
                 "버릇이 없어도(무작위 키커) 기준을 우연히 넘는 문맥이 생겨서 읽고 뛴 판이 적지 않지만, 그 판의 선방률은 50%다. "
                 "즉 '읽고 뛴 판의 비율'만으로는 버릇의 강도를 알 수 없고 그 판의 선방률과 함께 봐야 한다. "
                 "선방률이 50%보다 낮은 줄은 골키퍼가 읽은 것과 반대로 찬 경우다.\n")
    lines.append("| 가짜 키커 | 2쿼터(P1) 읽고 뛴 판 | 2쿼터 읽고 뛴 판의 선방률 | 2쿼터 찍은 판의 선방률 | 3쿼터(P3) 읽고 뛴 판 | 3쿼터 읽고 뛴 판의 선방률 | 3쿼터 찍은 판의 선방률 |")
    lines.append("|---|---|---|---|---|---|---|")
    for kind in KICKER_KINDS:
        cells = []
        for q in READING:
            c = results[kind]["cont"][q]
            lo, hi = share_range(c["share"])
            cells.append("%s (%s~%s)" % (pct(st.mean(c["share"])), pct(lo), pct(hi)))
            cells.append(pct(c["saves_read"] / c["n_read"]) if c["n_read"] else "–")
            cells.append(pct(c["saves_guess"] / c["n_guess"]) if c["n_guess"] >= 30 else "– (%d판)" % c["n_guess"])
        lines.append("| %s | %s |" % (results[kind]["first"].label, " | ".join(cells)))
    lines.append("")

    raw = results["random"]["raw"]
    band = {}
    for m in ("p1", "p2", "p3"):
        vals = sorted(v for q in (1, 2, 3, 4) for v in raw[q][m])
        band[m] = (vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1])
    section_discrimination(lines, band)

    lines.append("## 표 3. 골키퍼가 버릇 변화를 따라가는 속도: 지금 설계(최근 %d판만 세기) 대 예전 설계(첫 판부터 누적)\n"
                 % PREDICTOR_WINDOW)
    lines.append("골키퍼가 읽는 쿼터의 선방률. 버릇이 있는 키커라면 선방률이 50%보다 높아야 '읽히는 슛은 막힌다'가 성립한다.\n")
    lines.append("| 가짜 키커 | 2쿼터 선방률 (최근 %d판) | 2쿼터 (누적) | 3쿼터 선방률 (최근 %d판) | 3쿼터 (누적) |"
                 % (PREDICTOR_WINDOW, PREDICTOR_WINDOW))
    lines.append("|---|---|---|---|---|")
    variant = {}
    for kind in ("alt60", "alt70", "pattern_noisy", "wsls80", "learner", "switcher", "random"):
        variant[kind] = run_many(kind, args.sessions, predictor_options=CUMULATIVE, analyze=False)
        a, b = results[kind]["mean"], variant[kind]["mean"]
        lines.append("| %s | %s | %s | %s | %s |" % (results[kind]["first"].label, pct(1 - a[2]["goal"]), pct(1 - b[2]["goal"]),
                                                  pct(1 - a[3]["goal"]), pct(1 - b[3]["goal"])))
        print("돌림(누적):", kind, flush=True)
    lines.append("")
    lines.append("버릇이 바뀌는 키커(300판째부터 '번갈아 차기 70%' → '이어 차기 70%')의 30판 블록별 P3 적중률, 11~20블록:\n")
    lines.append("| | " + " | ".join("블록 %d" % b for b in range(11, 21)) + " |")
    lines.append("|---|" + "---|" * 10)
    lines.append("| 최근 %d판 | " % PREDICTOR_WINDOW + " | ".join(pct(v) for v in results["switcher"]["blocks"]["p3"][10:]) + " |")
    lines.append("| 누적 | " + " | ".join(pct(v) for v in variant["switcher"]["blocks"]["p3"][10:]) + " |\n")

    report_path = os.path.join(args.out, "simulation_report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    # 분석 스크립트 시험용 자료: 키커마다 한 세션
    examples = [results[kind]["first"] for kind in KICKER_KINDS]
    write_trials_csv(os.path.join(args.out, "trials.csv"), examples)
    metas = []
    for kind, s in zip(KICKER_KINDS, examples):
        metas.append({"pid": s.pid, "dev": 0, "version": "sim", "completed": 1, "reconsent": 1,
                      "q_how": "(가짜 키커) " + s.label, "q_changed": "아니오", "q_changed_detail": "",
                      "q_read": 4, "n_per_quarter": 150,
                      **{"goals_q%d" % q: sum(s.column("goal", q)) for q in (1, 2, 3, 4)}})
    write_sessions_csv(os.path.join(args.out, "sessions.csv"), metas)
    with open(os.path.join(args.out, "codes.txt"), "w", encoding="utf-8") as f:
        for s in examples:
            f.write(code_from_session(s, read=4) + "\n")

    print("\n".join(lines))
    print("\n저장:", report_path)


if __name__ == "__main__":
    main()
