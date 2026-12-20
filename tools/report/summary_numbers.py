#!/usr/bin/env python3
"""보고서 본문에 쓴 전체 요약 숫자를 다시 계산한다.

    python tools/report/summary_numbers.py --xlsx data/sheet/kick.xlsx          # data/out/quarters.csv 를 읽는다
    python tools/report/summary_numbers.py --quarters data/report/analysis/quarters.csv --xlsx data/sheet/kick.xlsx
    python tools/report/summary_numbers.py --windows --xlsx data/sheet/kick.xlsx   # 6.4절 표의 가정 계산도 함께

내는 것(화면에 글로)
    - 쿼터별 평균(전체와, 따로 본 참여자를 뺀 것): N1·N3 적중률, LZ 압축률, 골 성공률, 골키퍼 쪽 P1·P3, K5, 버릇 지표
    - 쿼터 사이의 변화: 평균 차이, 내려간 사람 수(↓)와 올라간 사람 수(↑), 부호 뒤집기 검정의 p
    - 2·3쿼터를 모두 합친 골 성공률, 읽고 뛴 판의 비율과 그 판의 선방률, 찍은 판의 선방률
    - 참여자별 한 줄 요약
    - (--windows) 실제 슛 수열에, 세는 범위(기억 길이)만 바꾼 골키퍼 예측기를 다시 돌렸을 때의 적중률.
      참여자의 선택이 그대로였다고 가정한 계산이다(골키퍼가 달랐다면 선택도 달라졌을 것이다).

평균과 검정에는 반올림하지 않은 값을 쓴다. 쿼터별 표(quarters.csv)의 백분율은 소수 한 자리로 반올림되어 있어서
그대로 쓰면 평균의 끝자리가 달라지고, 부호 뒤집기 검정에서 "관찰한 것과 똑같이 큰 경우"(동률)가 깨져 p가 달라진다
(2026-12-20에 겪음: 보고서 표 12의 p 28개 가운데 10개가 .01~.17 달랐다). 그래서
    - 적중률·왼쪽 비율·직전과 반대로 찬 비율·골 성공률은 표에 적힌 값에서 횟수를 되찾아 분수로 쓰고,
    - LZ 압축률은 조각 수를 난수 수열의 평균으로 나눈 값을 쓰고,
    - 골 뒤 같은 쪽·선방 뒤 반대쪽·터치 시간 중앙값은 판 기록(--xlsx)에서 다시 센다.
--xlsx 가 없으면 뒤의 세 가지는 표의 반올림된 값으로 계산하고 그 줄에 ≈ 를 붙인다.

참여자 번호는 analysis/report_order.txt 의 순서다. 자료를 본 뒤에 한 계산이므로 보고서에서도 그렇게 밝힌다.
"""

import argparse
import csv
import math
import os
import statistics as st
import sys
from fractions import Fraction

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pk.metrics import lz_reference             # noqa: E402
from make_figures import read_order               # noqa: E402

# (이름, 쿼터별 표의 칸, 반올림하지 않은 값을 얻는 방법)
#   "판수"    그 쿼터의 판수로 나눈 비율. 표의 백분율에서 횟수를 되찾는다
#   "판수-1"  분모가 판수 − 1인 비율(직전과 반대로 찬 비율)
#   "골"      골 / 판수
#   "LZ"      조각 수 ÷ 같은 길이 난수 수열의 평균 조각 수
#   "판"      판 기록에서 다시 센다(판 기록이 없으면 표의 반올림된 값)
KEYS = (
    ("N1", "N1 적중률(%)", "판수"), ("N3", "N3 적중률(%)", "판수"), ("LZ", "LZ 압축률(무작위=1)", "LZ"),
    ("골", "골 성공률(%)", "골"), ("P1", "P1 적중률(%)", "판수"), ("P3", "P3 적중률(%)", "판수"),
    ("K5", "K5 적중률(%)", "판수"), ("반대", "직전과 반대로 찬 비율(%)", "판수-1"),
    ("골뒤", "골 뒤 같은 쪽(%)", "판"), ("선방뒤", "선방 뒤 반대쪽(%)", "판"),
    ("시간", "터치 시간 중앙값(ms)", "판"), ("왼쪽", "왼쪽 비율(%)", "판수"),
)
PAIRS = ((1, 2), (1, 3), (2, 3), (3, 4), (1, 4))
QUARTERS = (1, 2, 3, 4)


def load_quarters(path):
    with open(path, encoding="utf-8-sig") as f:
        return {(r["참여자"], int(r["쿼터"])): r for r in csv.DictReader(f)}


def value(table, pid, quarter, column):
    v = table[(pid, quarter)].get(column, "")
    return float(v) if v not in ("", "–") else None


def read_trials(xlsx, order):
    """판 기록을 참여자별로(판 번호 순서). 칸의 값은 시트에 적힌 글자 그대로다."""
    from pk.xlsx import read_sheet

    sheet = read_sheet(xlsx, "trials")
    head = sheet[0]
    out = {}
    for pid in order:
        trials = [dict(zip(head, row)) for row in sheet[1:] if row[0] == pid]
        trials.sort(key=lambda d: int(float(d["trial"])))
        if len(trials) != 600:
            raise SystemExit("%s 의 판 기록이 600줄이 아닙니다(%d줄)" % (pid, len(trials)))
        out[pid] = trials
    return out


# ---------- 반올림하지 않은 값 ----------

def count_back(text, n):
    """소수 한 자리로 반올림된 백분율(표의 글자)과 분모에서 횟수를 되찾는다. 되찾을 수 없으면 None."""
    k = round(Fraction(text) * n / 100)
    if n <= 0 or round(100 * (k / n), 1) != float(text):      # 분석 코드가 표에 적을 때와 같은 반올림
        return None
    return k


def _mismatch(pid, q, column, shown, got):
    raise SystemExit("쿼터별 표와 다시 센 값이 맞지 않습니다: %s %d쿼터 %s (표 %s, 다시 센 값 %s). "
                     "표와 판 기록이 같은 자료에서 나온 것인지 확인하세요." % (pid, q, column, shown, got))


def exact_values(table, people, trials=None):
    """평균과 검정에 쓸 값. {(이름, 참여자, 쿼터): Fraction}과, 표의 반올림된 값을 그대로 쓴 지표의 이름들.

    값이 없는 칸(예: 골이 하나도 없던 쿼터의 '골 뒤 같은 쪽')은 넣지 않는다.
    """
    columns = next(iter(table.values())).keys()
    values, rounded = {}, set()
    for pid in people:
        for q in QUARTERS:
            row = table[(pid, q)]
            n = int(row["판수"])
            part = None
            if trials is not None:
                part = [d for d in trials[pid] if int(float(d["q"])) == q]
                shots = [d["shot"] for d in part]
                goals = [int(float(d["goal"])) for d in part]
                if len(part) != n or sum(goals) != int(row["골"]):
                    _mismatch(pid, q, "판수·골", "%s판 %s골" % (row["판수"], row["골"]),
                              "%d판 %d골" % (len(part), sum(goals)))
            for name, column, how in KEYS:
                if column not in columns:
                    continue
                shown = row[column]
                if how == "골":
                    values[(name, pid, q)] = Fraction(100 * int(row["골"]), n)
                elif how == "LZ":
                    ref = lz_reference(n)
                    v = Fraction(int(row["LZ 조각 수"])) / Fraction(sum(ref), len(ref))
                    if abs(float(v) - float(shown)) > 0.0005 + 1e-9:
                        _mismatch(pid, q, column, shown, "%.4f" % float(v))
                    values[(name, pid, q)] = v
                elif how in ("판수", "판수-1"):
                    if shown in ("", "–"):
                        continue
                    den = n if how == "판수" else n - 1
                    k = count_back(shown, den)
                    if k is None:
                        _mismatch(pid, q, column, shown, "분모 %d로는 나올 수 없는 값" % den)
                    values[(name, pid, q)] = Fraction(100 * k, den)
                elif part is None:                               # 판 기록이 없으면 표의 값(반올림된 것)
                    rounded.add(name)
                    if shown not in ("", "–"):
                        values[(name, pid, q)] = Fraction(shown)
                elif name == "시간":
                    times = [float(d["rt_ms"]) for d in part if d.get("rt_ms") not in (None, "")]
                    if not times:
                        continue
                    v = Fraction(st.median(times))
                    if shown == "" or int(v) != int(float(shown)):
                        _mismatch(pid, q, column, shown, "%.1f" % float(v))
                    values[(name, pid, q)] = v
                else:                                            # 골 뒤 같은 쪽, 선방 뒤 반대쪽
                    after_goal = name == "골뒤"
                    pairs = [(shots[i - 1], shots[i]) for i in range(1, len(part)) if (goals[i - 1] == 1) == after_goal]
                    if not pairs:
                        if shown not in ("", "–"):
                            _mismatch(pid, q, column, shown, "해당하는 판 없음")
                        continue
                    k = sum(1 for a, b in pairs if (a == b) == after_goal)
                    if shown in ("", "–") or round(100 * (k / len(pairs)), 1) != float(shown):
                        _mismatch(pid, q, column, shown, "%d/%d" % (k, len(pairs)))
                    values[(name, pid, q)] = Fraction(100 * k, len(pairs))
    return values, rounded


def exact_sign_flip(diffs):
    """짝지은 차이의 평균이 0인지 보는 부호 뒤집기 검정을 정수로 정확히 센다.

    (부호를 뒤집은 2^n가지 가운데 합의 크기가 관찰한 것 이상인 경우의 수, 2^n). 차이는 분수(Fraction)로 준다.
    """
    diffs = [Fraction(d) for d in diffs]
    scale = 1
    for d in diffs:
        scale = scale * d.denominator // math.gcd(scale, d.denominator)
    whole = [int(d * scale) for d in diffs]
    n, observed, count = len(whole), abs(sum(whole)), 0
    for mask in range(1 << n):
        s = 0
        for i, d in enumerate(whole):
            s += d if (mask >> i) & 1 else -d
        if abs(s) >= observed:
            count += 1
    return count, 1 << n


def group_lines(values, rounded, people):
    for name, _, _ in KEYS:
        if not any((name, p, q) in values for p in people for q in QUARTERS):
            continue
        digits = 3 if name == "LZ" else 2
        cells = []
        for q in QUARTERS:
            got = [values[(name, p, q)] for p in people if (name, p, q) in values]
            cell = "%.*f" % (digits, float(sum(got) / len(got))) if got else "–"
            cells.append(cell + ("(%d명)" % len(got) if len(got) != len(people) else ""))
        line = "%s%-4s %s" % ("≈" if name in rounded else " ", name, " / ".join(cells))
        for a, b in PAIRS:
            diffs = [values[(name, p, b)] - values[(name, p, a)] for p in people
                     if (name, p, a) in values and (name, p, b) in values]
            if not diffs:
                continue
            count, total = exact_sign_flip(diffs)
            down = sum(1 for d in diffs if d < 0)
            up = sum(1 for d in diffs if d > 0)
            line += " | %d→%d %+.*f (↓%d ↑%d%s, p=%.4f)" % (
                a, b, digits, float(sum(diffs) / len(diffs)), down, up,
                ", %d명" % len(diffs) if len(diffs) != len(people) else "", count / total)
        print(line)
    if rounded:
        print("  ≈ 표시한 줄(%s)은 쿼터별 표의 반올림된 값으로 계산했다. --xlsx 로 판 기록을 주면 다시 세어 계산한다."
              % ", ".join(name for name, _, _ in KEYS if name in rounded))


def pooled_lines(table, people):
    def total(q, column):
        return sum(int(table[(p, q)][column]) for p in people)

    for q in (2, 3):
        goals, n = total(q, "골"), total(q, "판수")
        read, read_saves = total(q, "읽고 뛴 판수"), total(q, "읽고 뛴 판의 선방")
        guess, guess_saves = total(q, "찍은 판수"), total(q, "찍은 판의 선방")
        half = [int(table[(p, q)]["판수"]) / 2 for p in people]
        got = [int(table[(p, q)]["골"]) for p in people]
        print("%d쿼터: 골 %d/%d = %.1f%% ; 읽고 뛴 판 %d/%d = %.1f%% ; 그 판의 선방 %d/%d = %.1f%% ; "
              "찍은 판의 선방 %d/%d = %s ; 골이 절반보다 많은 사람 %d, 적은 사람 %d, 같은 사람 %d" % (
                  q, goals, n, 100 * goals / n, read, n, 100 * read / n, read_saves, read,
                  100 * read_saves / read if read else float("nan"), guess_saves, guess,
                  "%.1f%%" % (100 * guess_saves / guess) if guess else "–",
                  sum(1 for g, h in zip(got, half) if g > h), sum(1 for g, h in zip(got, half) if g < h),
                  sum(1 for g, h in zip(got, half) if g == h)))


def window_lines(trials, order, windows=(150, 100, 60, 40, 30, 20), seeds=40):
    """세는 범위만 바꾼 골키퍼 예측기를 실제 슛 수열에 다시 돌린다(무작위 찍기는 여러 번 돌려 평균)."""
    from pk.predictor import run_online

    totals = {}
    for i, pid in enumerate(order, 1):
        shots = [0 if d["shot"] == "L" else 1 for d in trials[pid]]
        goals = [int(float(d["goal"])) for d in trials[pid]]
        line = ["참여자 %-2d" % i]
        for name, k, use_outcome, a, b in (("P1", 1, False, 150, 300), ("P3", 3, True, 300, 450)):
            cells = []
            for w in windows:
                rates = []
                for seed in range(seeds):
                    preds, _ = run_online(shots, goals, k, use_outcome=use_outcome, seed=1000 * i + seed,
                                          window=w, min_chi=1)
                    rates.append(100.0 * sum(int(p == s) for p, s in zip(preds[a:b], shots[a:b])) / (b - a))
                mean = st.mean(rates)
                cells.append("%5.1f" % mean)
                totals.setdefault((name, w), []).append(mean)
            actual = 100.0 * sum(1 - g for g in goals[a:b]) / (b - a)
            line.append("%s 실제 선방률 %5.1f | %s" % (name, actual, " ".join(cells)))
        print("  ".join(line))
    print("세는 범위:", " ".join("%d" % w for w in windows))
    return totals


def main(argv=None):
    ap = argparse.ArgumentParser(description="보고서의 전체 요약 숫자 다시 계산")
    ap.add_argument("--quarters", default=os.path.join("data", "out", "quarters.csv"), help="분석 결과의 쿼터별 표")
    ap.add_argument("--apart", nargs="*", type=int, default=[6], help="따로 본 참여자 번호 (기본 6)")
    ap.add_argument("--windows", action="store_true", help="세는 범위를 바꾼 가정 계산도 한다 (--xlsx 필요)")
    ap.add_argument("--xlsx", default=None,
                    help="시트를 엑셀 파일로 내려받은 것 (직전 결과에 따른 버릇 지표를 다시 세는 데와 --windows 에 쓴다)")
    args = ap.parse_args(argv)

    order = read_order()
    table = load_quarters(args.quarters)
    missing = [p for p in order if (p, 1) not in table]
    if missing:
        raise SystemExit("쿼터별 표에 없는 참여자: " + ", ".join(missing))
    trials = read_trials(args.xlsx, order) if args.xlsx else None
    number = {pid: i + 1 for i, pid in enumerate(order)}
    rest = [p for p in order if number[p] not in args.apart]
    groups = [("%d명" % len(order), order)]
    if len(rest) != len(order):
        groups.append(("%d명(참여자 %s 제외)" % (len(rest), ", ".join("%d" % n for n in args.apart)), rest))

    values, rounded = exact_values(table, order, trials)
    for label, people in groups:
        print("== 쿼터별 평균과 변화(반올림하지 않은 값으로 계산):", label)
        group_lines(values, rounded, people)
    for label, people in groups:
        print("== 2·3쿼터를 모두 합친 값:", label)
        pooled_lines(table, people)
    print("== 참여자별")
    for pid in order:
        print("참여자 %-2d" % number[pid],
              "골", [int(table[(pid, q)]["골"]) for q in QUARTERS],
              "N1", [value(table, pid, q, "N1 적중률(%)") for q in QUARTERS],
              "N3", [value(table, pid, q, "N3 적중률(%)") for q in QUARTERS],
              "LZ", [value(table, pid, q, "LZ 압축률(무작위=1)") for q in QUARTERS],
              "읽힘 종합 p", [table[(pid, q)]["읽힘 종합 p"] for q in QUARTERS])

    if args.windows:
        if trials is None:
            ap.error("--windows 에는 --xlsx 가 필요합니다")
        print("== 세는 범위만 바꾼 골키퍼의 적중률(가정 계산. 참여자의 선택은 그대로라고 봄)")
        totals = window_lines(trials, order)
        windows = sorted({w for _, w in totals}, reverse=True)
        keep = [i for i, pid in enumerate(order) if number[pid] not in args.apart]
        for name in ("P1", "P3"):
            print(name, "평균(%d명):" % len(order), " ".join("%.1f" % st.mean(totals[(name, w)]) for w in windows),
                  "| 따로 본 참여자를 뺀 %d명:" % len(keep),
                  " ".join("%.1f" % st.mean([totals[(name, w)][i] for i in keep]) for w in windows))
            for w in windows:
                got = [totals[(name, w)][i] for i in keep]
                print("   범위 %d: 50%%를 넘는 사람 %d/%d" % (w, sum(1 for v in got if v > 50), len(got)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
