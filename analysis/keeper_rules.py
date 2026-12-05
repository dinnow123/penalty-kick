#!/usr/bin/env python3
"""골키퍼 규칙 점검: 허점과 읽는 힘.

확인하려는 것
    1) 허점: 사람이 쓸 법한 단순한 전략(박자 패턴, 버릇 뒤집기 등)으로 차면 골키퍼를 상대로
       골을 50%보다 얼마나 더 넣을 수 있는가. 50%를 넘으면 그 규칙은 '읽히지 않는 슛'이 아니라
       '골키퍼 예상의 반대'를 더 강화한다는 뜻이다.
    2) 읽는 힘: 근거가 약할 때는 예측하지 않는 규칙으로 바꾸면 허점은 얼마나 줄고,
       진짜 버릇이 있는 키커를 막는 비율(선방률)은 얼마나 줄어드는가.

설정은 실제 게임과 같다(600판: 1쿼터 무관 → 2쿼터 P1 → 3쿼터 P3 → 4쿼터 무관). 전략은 첫 판부터 같은
방식으로 차고, 2쿼터의 골 성공률이 'P1 골키퍼 상대', 3쿼터가 'P3 골키퍼 상대' 성적이다.

사용법
    python analysis/keeper_rules.py                 # 전략마다 100세션
    python analysis/keeper_rules.py --sessions 30   # 빠르게
결과
    data/sim/keeper_rules_report.md
"""

import argparse
import itertools
import os
import random
import statistics as st
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pk.engine import PREDICTOR_WINDOW                                     # noqa: E402
from pk.kickers import (AlternatingKicker, LearningKicker, ModeFlipKicker,  # noqa: E402
                        OracleKicker, PatternKicker, RandomKicker, WinShiftKicker, WSLSKicker)
from pk.metrics import critical_count, online_hits                          # noqa: E402
from pk.records import random_pid, simulate_session                         # noqa: E402

# 골키퍼 규칙 후보: (표에 쓰는 이름, 설명, 예측기 옵션). 옵션은 전부 명시한다(엔진의 기본값은 "비례").
RULES = [
    ("다수결", "조금이라도 많으면 그쪽으로(차이 1 이상). 2026-12-05까지 쓰던 규칙", {"min_chi": 0}),
    ("차이 2", "두 횟수의 차이가 2 이상일 때만 그 문맥을 씀", {"min_chi": 0, "min_margin": 2}),
    ("차이 3", "차이가 3 이상일 때만", {"min_chi": 0, "min_margin": 3}),
    ("비례(느슨)", "차이² × 2 ≥ 횟수일 때만", {"min_chi": 0.5}),
    ("비례", "차이² ≥ 횟수일 때만(차이가 √횟수 이상). **지금 골키퍼의 규칙**(2026-12-05 사용자 승인)", {"min_chi": 1}),
    ("비례(엄격)", "차이² ≥ 횟수 × 2일 때만", {"min_chi": 2}),
    ("검정 수준", "차이² ≥ 횟수 × 3.84일 때만(양측 5% 유의 수준에 해당. 선행 연구의 컴퓨터 상대가 쓴 수준)", {"min_chi": 3.84}),
]
RULE_NAMES = [name for name, _, _ in RULES]
MAJORITY, PROPORTIONAL, TEST_LEVEL = "다수결", "비례", "검정 수준"
MAJORITY_OPTS = RULES[0][2]

# 허점을 보는 전략: (이름, 종류, 옵션)
EXPLOITS = [
    ("무작위(기준)", "random", {}),
    ("2박자: 왼오", "pattern", {"pattern": "LR"}),
    ("3박자: 왼왼오", "pattern", {"pattern": "LLR"}),
    ("4박자: 왼왼오오", "pattern", {"pattern": "LLRR"}),
    ("4박자: 왼왼왼오", "pattern", {"pattern": "LLLR"}),
    ("5박자: 왼왼왼오오", "pattern", {"pattern": "LLLRR"}),
    ("6박자: 왼왼왼오오오", "pattern", {"pattern": "LLLRRR"}),
    ("8박자: 왼왼왼왼오오오오", "pattern", {"pattern": "LLLLRRRR"}),
    ("8박자: 왼왼왼오오왼오오", "pattern", {"pattern": "LLLRRLRR"}),
    ("왼왼오오 + 실수 2%", "pattern", {"pattern": "LLRR", "noise": 0.02}),
    ("왼왼오오 + 실수 5%", "pattern", {"pattern": "LLRR", "noise": 0.05}),
    ("왼왼오오 + 실수 10%", "pattern", {"pattern": "LLRR", "noise": 0.10}),
    ("왼왼오오 + 박자 놓침 2%", "pattern", {"pattern": "LLRR", "slip": 0.02}),
    ("골 넣으면 그대로, 막히면 바꾸기", "wsls", {"p_follow": 1.0}),
    ("골 넣으면 그대로, 막히면 바꾸기(80%만 따름)", "wsls", {"p_follow": 0.8}),
    ("골 넣으면 바꾸고, 막히면 그대로", "winshift", {"p_follow": 1.0}),
    ("버릇 뒤집기: 2쿼터 첫 판부터(번갈아 70% → 이어 70%)", "flip", {"p": 0.7, "flip_at": (150,)}),
    ("버릇 뒤집기: 3쿼터 첫 판부터(번갈아 70% → 이어 70%)", "flip", {"p": 0.7, "flip_at": (300,)}),
    ("버릇 뒤집기: 50판마다(70%)", "flip", {"p": 0.7, "every": 50}),
    ("버릇 뒤집기: 최근 6판 중 5판 막히면(80%)", "flip", {"p": 0.8, "look": 6, "saves": 5}),
    ("버릇 뒤집기: 최근 5판 중 4판 막히면(90%)", "flip", {"p": 0.9, "look": 5, "saves": 4}),
    ("학습하는 키커(골이 잘 되는 쪽으로 기움)", "learner", {}),
    ("규칙을 다 아는 가상 키커(이론상 한계)", "oracle", {}),
]

# 읽는 힘을 보는 버릇: (이름, 종류, 옵션, P1이 읽을 수 있는 종류인가)
HABITS = [
    ("무작위", "random", {}, True),
    ("번갈아 차기 55%", "alt", {"p_alt": 0.55}, True),
    ("번갈아 차기 60%", "alt", {"p_alt": 0.60}, True),
    ("번갈아 차기 70%", "alt", {"p_alt": 0.70}, True),
    ("이어 차기 60%", "alt", {"p_alt": 0.40}, True),
    ("쏠림(왼쪽 55%)", "random", {"p_left": 0.55}, True),
    ("쏠림(왼쪽 60%)", "random", {"p_left": 0.60}, True),
    ("쏠림(왼쪽 65%)", "random", {"p_left": 0.65}, True),
    ("왼왼오오 + 실수 10%", "pattern", {"pattern": "LLRR", "noise": 0.10}, False),
    ("왼왼오오 + 실수 20%", "pattern", {"pattern": "LLRR", "noise": 0.20}, False),
    ("왼왼오오 + 실수 30%", "pattern", {"pattern": "LLRR", "noise": 0.30}, False),
    ("골 넣으면 그대로·막히면 바꾸기 60%", "wsls", {"p_follow": 0.6}, False),
    ("골 넣으면 그대로·막히면 바꾸기 70%", "wsls", {"p_follow": 0.7}, False),
    ("골 넣으면 그대로·막히면 바꾸기 80%", "wsls", {"p_follow": 0.8}, False),
]


def build_kicker(kind, opts, i):
    if kind == "random":
        return RandomKicker(i, **opts)
    if kind == "pattern":
        return PatternKicker(i, phase=random.Random(i).randrange(len(opts["pattern"])), **opts)
    if kind == "alt":
        return AlternatingKicker(i, **opts)
    if kind == "wsls":
        return WSLSKicker(i, **opts)
    if kind == "winshift":
        return WinShiftKicker(i, **opts)
    if kind == "flip":
        return ModeFlipKicker(i, **opts)
    if kind == "learner":
        return LearningKicker(i, **opts)
    if kind == "oracle":
        return OracleKicker(i)
    raise ValueError(kind)


def necklaces(n):
    """길이 n인 박자 패턴 전부. 시작 위치만 다르거나 좌우만 바뀐 것은 하나로 치고, 더 짧은 패턴의 반복은 뺀다."""
    seen, out = set(), []
    for bits in itertools.product("LR", repeat=n):
        s = "".join(bits)
        if any(n % d == 0 and s == s[:d] * (n // d) for d in range(1, n)):
            continue
        mirror = s.translate(str.maketrans("LR", "RL"))
        canon = min(x[i:] + x[:i] for x in (s, mirror) for i in range(n))
        if canon not in seen:
            seen.add(canon)
            out.append(canon)
    return out


def korean(pattern):
    return pattern.replace("L", "왼").replace("R", "오")


def run_cell(job):
    """한 칸(전략 하나 × 규칙 하나 × 세는 범위 하나)을 돌려 2·3쿼터의 평균 골 성공률을 돌려준다.

    같은 전략이면 규칙이 달라도 같은 참여자 ID와 같은 키커 난수를 쓴다(규칙 사이의 차이만 보이도록).
    """
    key, kind, opts, rule_opts, window, n, seed = job
    predictor_options = {name: dict(rule_opts, window=window) for name in ("P1", "P2", "P3")}
    rnd = random.Random(seed)
    rates = {2: [], 3: []}
    for i in range(n):
        s = simulate_session(build_kicker(kind, opts, i + 1), random_pid(rnd), predictor_options=predictor_options)
        for q in rates:
            goals = s.column("goal", q)
            rates[q].append(sum(goals) / len(goals))
    return key, {q: st.mean(v) for q, v in rates.items()}


def run_all(jobs, workers):
    if workers <= 1:
        return dict(run_cell(job) for job in jobs)
    with Pool(workers) as pool:
        return dict(pool.imap_unordered(run_cell, jobs, chunksize=4))


def sensitivity(n_sessions):
    """측정용 예측기(쿼터마다 새로 배우는 N1, N3)가 150판에서 버릇을 잡아내는 정도: 다수결(분석용 예측기가 쓰는 규칙) 대 비례 기준."""
    crit = critical_count(150)
    rows = []
    for name, kind, opts, _ in HABITS[:8] + [("왼왼오오", "pattern", {"pattern": "LLRR"}, False)] + HABITS[8:]:
        cells = []
        for k, wo in ((1, False), (3, True)):
            for chi in (0, 1):
                hits = []
                for i in range(n_sessions):
                    kicker = build_kicker(kind, opts, i + 1)
                    coin = random.Random(900000 + i)
                    shots, goals = [], []
                    for _ in range(150):                     # 골키퍼가 선택과 무관할 때(선방 50%)의 한 쿼터
                        shot, goal = kicker.choose(), coin.getrandbits(1)
                        kicker.observe(shot, goal)
                        shots.append(shot)
                        goals.append(goal)
                    hits.append(sum(online_hits(shots, goals, k, wo, seed=i, min_chi=chi)))
                cells.append((st.mean(hits) / 150, sum(h >= crit for h in hits) / n_sessions))
        rows.append((name, cells))
    return rows


def pct(x):
    return "%.1f%%" % (100 * x)


def main(argv=None):
    ap = argparse.ArgumentParser(description="골키퍼 규칙 점검: 허점과 읽는 힘")
    ap.add_argument("--sessions", type=int, default=100, help="전략마다 돌릴 세션 수(읽는 힘 표는 그 두 배)")
    ap.add_argument("--pattern-sessions", type=int, default=20, help="박자 패턴 전수 조사에서 패턴마다 돌릴 세션 수")
    ap.add_argument("--max-period", type=int, default=8, help="전수 조사할 박자의 최대 길이")
    ap.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    ap.add_argument("--out", default="data/sim", help="결과 폴더")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    w = PREDICTOR_WINDOW
    rule_opts = {name: opts for name, _, opts in RULES}

    jobs = []
    for si, (name, kind, opts) in enumerate(EXPLOITS):
        jobs.append((("x", name, MAJORITY, None), kind, opts, MAJORITY_OPTS, None, args.sessions, 5000 + si))
        for rule in RULE_NAMES:
            jobs.append((("x", name, rule, w), kind, opts, rule_opts[rule], w, args.sessions, 5000 + si))
    for si, (name, kind, opts, _) in enumerate(HABITS):
        jobs.append((("h", name, MAJORITY, None), kind, opts, MAJORITY_OPTS, None, 2 * args.sessions, 7000 + si))
        for rule in RULE_NAMES:
            jobs.append((("h", name, rule, w), kind, opts, rule_opts[rule], w, 2 * args.sessions, 7000 + si))
    patterns = [p for n in range(1, args.max_period + 1) for p in necklaces(n)]
    for pi, pat in enumerate(patterns):
        jobs.append((("p", pat, MAJORITY, None), "pattern", {"pattern": pat}, MAJORITY_OPTS, None, args.pattern_sessions, 9000 + pi))
        for rule in RULE_NAMES:
            jobs.append((("p", pat, rule, w), "pattern", {"pattern": pat}, rule_opts[rule], w,
                         args.pattern_sessions, 9000 + pi))
    print("돌릴 칸 %d개 (전략 %d, 버릇 %d, 박자 패턴 %d가지)" % (len(jobs), len(EXPLOITS), len(HABITS), len(patterns)), flush=True)
    res = run_all(jobs, args.workers)
    print("시뮬레이션 끝. 측정용 예측기 민감도 계산 중", flush=True)
    sens = sensitivity(2 * args.sessions)

    crit = critical_count(150)
    L = []
    L.append("# 골키퍼 규칙 점검: 허점과 읽는 힘\n")
    L.append("실제 게임과 같은 600판(1쿼터 무관 → 2쿼터 P1 골키퍼 → 3쿼터 P3 골키퍼 → 4쿼터 무관)을 가짜 키커로 돌렸다. "
             "전략마다 %d세션(읽는 힘 표는 %d세션, 박자 패턴 전수 조사는 패턴마다 %d세션)의 평균이다. 가짜 키커는 첫 판부터 "
             "같은 방식으로 찬다. **2쿼터 골 성공률 = P1 골키퍼 상대 성적, 3쿼터 = P3 골키퍼 상대 성적**이다.\n"
             % (args.sessions, 2 * args.sessions, args.pattern_sessions))
    L.append("- 이 점검 결과를 보고 2026-12-05에 골키퍼(P1·P2·P3)의 규칙을 '다수결'에서 '비례'로 바꿨다. 분석용 예측기(N1~N3, K4·K5)는 "
             "다수결 그대로다(표 7).")
    L.append("- 무작위로 차면 골 성공률은 50%다. 어떤 전략의 골 성공률이 50%를 넘으면, 그 규칙은 무작위보다 그 전략을 더 강화한다.")
    L.append("- 한 사람의 한 쿼터(150판)에서는 %d골(%s) 이상이어야 50%%보다 뚜렷이 높다고 볼 수 있다(단측 5%%).\n"
             % (crit, pct(crit / 150)))
    L.append("골키퍼 규칙 후보(예측기가 어떤 문맥을 '쓸 만하다'고 보는 기준. 기준에 못 미치면 더 짧은 문맥으로 내려가고, 끝까지 없으면 무작위로 뛴다):\n")
    L.append("| 이름 | 기준 |")
    L.append("|---|---|")
    for name, desc, _ in RULES:
        L.append("| %s | %s |" % (name, desc))
    L.append("")
    L.append("'비례' 기준의 예: 9번 본 문맥이면 6:3부터, 75번 본 문맥이면 42:33부터, 150번이면 82:68부터 쓴다. "
             "'검정 수준'은 9번이면 8:1부터, 75번이면 46:29부터, 150번이면 87:63부터 쓴다.\n")

    L.append("## 표 1. 예전 규칙(다수결)에서 단순한 전략의 골 성공률: 첫 판부터 누적 대 최근 %d판\n" % w)
    L.append("| 전략 | P1 골키퍼(2쿼터) 누적 | P1 최근 %d판 | P3 골키퍼(3쿼터) 누적 | P3 최근 %d판 |" % (w, w))
    L.append("|---|---|---|---|---|")
    for name, _, _ in EXPLOITS:
        a, b = res[("x", name, MAJORITY, None)], res[("x", name, MAJORITY, w)]
        L.append("| %s | %s | %s | %s | %s |" % (name, pct(a[2]), pct(b[2]), pct(a[3]), pct(b[3])))
    L.append("")

    L.append("## 표 2. 박자 패턴 전수 조사: 길이 %d 이하의 모든 반복 패턴 %d가지\n" % (args.max_period, len(patterns)))
    L.append("시작 위치만 다르거나 좌우만 바뀐 패턴은 하나로 쳤다. 골 성공률이 55%를 넘는 패턴의 수와, 가장 높은 패턴.\n")
    L.append("| 골키퍼 규칙 | 세는 범위 | P1 상대 55% 초과 | P1 상대 최고 | P3 상대 55% 초과 | P3 상대 최고 |")
    L.append("|---|---|---|---|---|---|")
    conditions = [(MAJORITY, None)] + [(rule, w) for rule in RULE_NAMES]
    for rule, window in conditions:
        cells = []
        for q in (2, 3):
            vals = [(res[("p", pat, rule, window)][q], pat) for pat in patterns]
            best = max(vals)
            cells.append("%d가지" % sum(1 for v, _ in vals if v > 0.55))
            cells.append("%s (%s)" % (pct(best[0]), korean(best[1])))
        L.append("| %s | %s | %s |" % (rule, "누적" if window is None else "최근 %d판" % window, " | ".join(cells)))
    L.append("")

    for q, keeper in ((2, "P1"), (3, "P3")):
        L.append("## 표 %d. 규칙을 바꾸면 허점이 얼마나 줄어드나: %s 골키퍼(%d쿼터) 상대 골 성공률, 최근 %d판\n"
                 % (3 if q == 2 else 4, keeper, q, w))
        L.append("| 전략 | " + " | ".join(RULE_NAMES) + " |")
        L.append("|---|" + "---|" * len(RULE_NAMES))
        for name, _, _ in EXPLOITS:
            L.append("| %s | %s |" % (name, " | ".join(pct(res[("x", name, rule, w)][q]) for rule in RULE_NAMES)))
        L.append("")

    for q, keeper in ((2, "P1"), (3, "P3")):
        L.append("## 표 %d. 진짜 버릇을 읽는 힘: %s 골키퍼(%d쿼터)의 선방률, 최근 %d판\n" % (5 if q == 2 else 6, keeper, q, w))
        if q == 2:
            L.append("P1은 직전 한 번만 보므로 '번갈아/이어 차기'와 '쏠림'만 읽을 수 있다. 아래쪽 버릇들은 P1이 원래 못 읽는 종류다"
                     "(50% 아래로 내려가면 오히려 키커가 이득을 본 것).\n")
        L.append("| 버릇 | " + " | ".join(RULE_NAMES) + " |")
        L.append("|---|" + "---|" * len(RULE_NAMES))
        for name, _, _, _ in HABITS:
            L.append("| %s | %s |" % (name, " | ".join(pct(1 - res[("h", name, rule, w)][q]) for rule in RULE_NAMES)))
        readable = [name for name, _, _, p1 in HABITS if name != "무작위" and (p1 or q == 3)]
        means = [st.mean(1 - res[("h", name, rule, w)][q] for name in readable) for rule in RULE_NAMES]
        L.append("| **읽을 수 있는 버릇 %d가지 평균** | %s |" % (len(readable), " | ".join("**%s**" % pct(m) for m in means)))
        L.append("| 다수결과의 차이 | %s |" % " | ".join("%+.1f%%p" % (100 * (m - means[0])) for m in means))
        L.append("")

    L.append("## 표 7. 측정용 예측기의 민감도: 쿼터마다 새로 배우는 N1, N3이 150판에서 버릇을 잡아내는 정도\n")
    L.append("골키퍼가 선택과 무관한 쿼터 하나(150판)를 %d번씩 만들어 돌렸다. 칸의 값은 '평균 적중률 (50%%보다 높다고 판정되는 비율)'.\n"
             % (2 * args.sessions))
    L.append("| 버릇 | N1 다수결(분석에 쓰는 규칙) | N1 비례 기준 | N3 다수결(분석에 쓰는 규칙) | N3 비례 기준 |")
    L.append("|---|---|---|---|---|")
    for name, cells in sens:
        L.append("| %s | %s |" % (name, " | ".join("%s (%.0f%%)" % (pct(m), 100 * p) for m, p in cells)))
    L.append("")

    L.append("## 부록. 박자 패턴별 골 성공률(P1 상대 / P3 상대)\n")
    shown = [(MAJORITY, None), (MAJORITY, w), ("차이 2", w), ("차이 3", w), (PROPORTIONAL, w), (TEST_LEVEL, w)]
    L.append("| 패턴 | " + " | ".join("%s·%s" % (r, "누적" if x is None else "최근 %d" % x) for r, x in shown) + " |")
    L.append("|---|" + "---|" * len(shown))
    for pat in patterns:
        L.append("| %s | %s |" % (korean(pat), " | ".join(
            "%s / %s" % (pct(res[("p", pat, r, x)][2]), pct(res[("p", pat, r, x)][3])) for r, x in shown)))
    L.append("")

    path = os.path.join(args.out, "keeper_rules_report.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print("\n".join(L))
    print("\n저장:", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
