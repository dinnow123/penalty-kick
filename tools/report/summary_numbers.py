#!/usr/bin/env python3
"""보고서 본문에 쓴 전체 요약 숫자를 다시 계산한다.

    python tools/report/summary_numbers.py                                   # data/out/quarters.csv 를 읽는다
    python tools/report/summary_numbers.py --quarters data/report/analysis/quarters.csv
    python tools/report/summary_numbers.py --windows --xlsx data/sheet/kick.xlsx   # 6.4절 표의 가정 계산도 함께

내는 것(화면에 글로)
    - 쿼터별 평균(전체와, 따로 본 참여자를 뺀 것): N1·N3 적중률, LZ 압축률, 골 성공률, 골키퍼 쪽 P1·P3, K5, 버릇 지표
    - 쿼터 사이의 변화: 평균 차이, 내려간 사람 수(↓)와 올라간 사람 수(↑), 부호 뒤집기 검정의 p
    - 2·3쿼터를 모두 합친 골 성공률, 읽고 뛴 판의 비율과 그 판의 선방률, 찍은 판의 선방률
    - 참여자별 한 줄 요약
    - (--windows) 실제 슛 수열에, 세는 범위(기억 길이)만 바꾼 골키퍼 예측기를 다시 돌렸을 때의 적중률.
      참여자의 선택이 그대로였다고 가정한 계산이다(골키퍼가 달랐다면 선택도 달라졌을 것이다).

참여자 번호는 analysis/report_order.txt 의 순서다. 자료를 본 뒤에 한 계산이므로 보고서에서도 그렇게 밝힌다.
"""

import argparse
import csv
import os
import statistics as st
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pk.metrics import sign_flip_test          # noqa: E402
from make_figures import read_order               # noqa: E402

KEYS = (
    ("N1", "N1 적중률(%)"), ("N3", "N3 적중률(%)"), ("LZ", "LZ 압축률(무작위=1)"), ("골", "골 성공률(%)"),
    ("P1", "P1 적중률(%)"), ("P3", "P3 적중률(%)"), ("K5", "K5 적중률(%)"),
    ("반대", "직전과 반대로 찬 비율(%)"), ("골뒤", "골 뒤 같은 쪽(%)"), ("선방뒤", "선방 뒤 반대쪽(%)"),
    ("시간", "터치 시간 중앙값(ms)"), ("왼쪽", "왼쪽 비율(%)"),
)
PAIRS = ((1, 2), (1, 3), (2, 3), (3, 4), (1, 4))


def load_quarters(path):
    with open(path, encoding="utf-8-sig") as f:
        return {(r["참여자"], int(r["쿼터"])): r for r in csv.DictReader(f)}


def value(table, pid, quarter, column):
    v = table[(pid, quarter)].get(column, "")
    return float(v) if v not in ("", "–") else None


def group_lines(table, people):
    for name, column in KEYS:
        if column not in next(iter(table.values())):
            continue
        means = []
        for q in (1, 2, 3, 4):
            values = [value(table, p, q, column) for p in people]
            means.append(st.mean(v for v in values if v is not None))
        line = "%-4s %s" % (name, " / ".join("%.2f" % m for m in means))
        for a, b in PAIRS:
            diffs = [value(table, p, b, column) - value(table, p, a, column) for p in people
                     if value(table, p, a, column) is not None and value(table, p, b, column) is not None]
            test = sign_flip_test(diffs)
            down = sum(1 for d in diffs if d < -1e-9)
            up = sum(1 for d in diffs if d > 1e-9)
            line += " | %d→%d %+.2f (↓%d ↑%d, p=%.3f)" % (a, b, st.mean(diffs), down, up, test["p"])
        print(line)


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


def window_lines(xlsx, order, windows=(150, 100, 60, 40, 30, 20), seeds=40):
    """세는 범위만 바꾼 골키퍼 예측기를 실제 슛 수열에 다시 돌린다(무작위 찍기는 여러 번 돌려 평균)."""
    from pk.predictor import run_online
    from pk.xlsx import read_sheet

    sheet = read_sheet(xlsx, "trials")
    head = sheet[0]
    totals = {}
    for i, pid in enumerate(order, 1):
        trials = [dict(zip(head, row)) for row in sheet[1:] if row[0] == pid]
        trials.sort(key=lambda d: int(float(d["trial"])))
        if len(trials) != 600:
            raise SystemExit("%s 의 판 기록이 600줄이 아닙니다(%d줄)" % (pid, len(trials)))
        shots = [0 if d["shot"] == "L" else 1 for d in trials]
        goals = [int(float(d["goal"])) for d in trials]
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
    ap.add_argument("--xlsx", default=None, help="시트를 엑셀 파일로 내려받은 것 (--windows 에 쓴다)")
    args = ap.parse_args(argv)

    order = read_order()
    table = load_quarters(args.quarters)
    missing = [p for p in order if (p, 1) not in table]
    if missing:
        raise SystemExit("쿼터별 표에 없는 참여자: " + ", ".join(missing))
    number = {pid: i + 1 for i, pid in enumerate(order)}
    rest = [p for p in order if number[p] not in args.apart]
    groups = [("%d명" % len(order), order)]
    if len(rest) != len(order):
        groups.append(("%d명(참여자 %s 제외)" % (len(rest), ", ".join("%d" % n for n in args.apart)), rest))

    for label, people in groups:
        print("== 쿼터별 평균과 변화:", label)
        group_lines(table, people)
    for label, people in groups:
        print("== 2·3쿼터를 모두 합친 값:", label)
        pooled_lines(table, people)
    print("== 참여자별")
    for pid in order:
        print("참여자 %-2d" % number[pid],
              "골", [int(table[(pid, q)]["골"]) for q in (1, 2, 3, 4)],
              "N1", [value(table, pid, q, "N1 적중률(%)") for q in (1, 2, 3, 4)],
              "N3", [value(table, pid, q, "N3 적중률(%)") for q in (1, 2, 3, 4)],
              "LZ", [value(table, pid, q, "LZ 압축률(무작위=1)") for q in (1, 2, 3, 4)],
              "읽힘 종합 p", [table[(pid, q)]["읽힘 종합 p"] for q in (1, 2, 3, 4)])

    if args.windows:
        if not args.xlsx:
            ap.error("--windows 에는 --xlsx 가 필요합니다")
        print("== 세는 범위만 바꾼 골키퍼의 적중률(가정 계산. 참여자의 선택은 그대로라고 봄)")
        totals = window_lines(args.xlsx, order)
        windows = sorted({w for _, w in totals}, reverse=True)
        keep = [i for i, pid in enumerate(order) if number[pid] not in args.apart]
        for name in ("P1", "P3"):
            print(name, "평균(%d명):" % len(order), " ".join("%.1f" % st.mean(totals[(name, w)]) for w in windows),
                  "| 따로 본 참여자를 뺀 %d명:" % len(keep),
                  " ".join("%.1f" % st.mean([totals[(name, w)][i] for i in keep]) for w in windows))
            for w in windows:
                values = [totals[(name, w)][i] for i in keep]
                print("   범위 %d: 50%%를 넘는 사람 %d/%d" % (w, sum(1 for v in values if v > 50), len(values)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
