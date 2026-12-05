#!/usr/bin/env python3
"""실습 기록 분석: 시트에서 내려받은 기록과 결과 코드를 읽어 표와 그림을 만든다.

사용법
    python analysis/analyze.py --xlsx data/kick.xlsx --codes data/codes.txt
    python analysis/analyze.py --trials data/trials.csv --sessions data/sessions.csv --codes data/codes.txt
        --xlsx      시트를 [파일 > 다운로드 > Microsoft Excel]로 받은 파일 (trials, sessions 탭을 읽는다)
        --trials    판 기록 시트를 내려받은 CSV (여러 개 가능)
        --sessions  세션 기록 시트를 내려받은 CSV (질문 답변, 재동의 여부)
        --codes     참여자가 보내 준 결과 코드를 모은 글 파일 (한 줄에 하나, 카톡 대화를 그대로 붙여도 됨)
    있는 것만 주면 된다. 시트 기록이 빠진 사람은 결과 코드에서 복원한다.

결과 (기본 data/out/)
    report.md                  전체 결과를 글과 표로 정리
    summary.csv                전체 요약 표(참여자 한 명이 한 줄)
    quarters.csv               쿼터별 기록 표(학습 일지용)
    blocks.csv                 30판 블록별 적중률
    comparisons.csv            쿼터 비교(적중률과 LZ 압축률)
    premise.csv                1쿼터 전제 확인(참여자별 결과와 전체를 합친 결과)
    participant_<ID>.png       참여자별 한 장 요약
    group.png                  참여자 전체 그림(보조)
    pilot_<ID>.png             시험 운영 기록의 한 장 요약(있을 때만)
    pilot_quarters.csv         시험 운영 기록의 쿼터별 기록 표(있을 때만)

자료 사용에 동의하지 않은 사람의 기록은 분석하지 않는다. 결과물에는 참여자 기록이 들어 있으므로
data/ 밖으로 옮기거나 커밋하지 않는다.

시험 운영 기록(이 실습을 만든 사람처럼 설계를 아는 사람이 해 본 것)은 참여자 분석에 넣지 않는다.
그 참여자 ID를 analysis/pilot_ids.txt에 적어 두면(또는 --pilot으로 주면) 어떤 옵션으로도 참여자 표와
전체 통계에 들어가지 않고, report.md의 맨 끝(8절)에 따로 나온다.
"""

import argparse
import os
import sys
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pk.analysis import analyze_session, group_summary              # noqa: E402
from pk.codec import is_valid_pid                                   # noqa: E402
from pk.dataset import load_dataset, read_pilot_ids                 # noqa: E402
from pk.xlsx import sheet_names                                     # noqa: E402
from pk.report import (block_table, build_report, comparison_table, premise_table,   # noqa: E402
                       quarter_table, summary_table, write_csv)


PILOT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pilot_ids.txt")


def main(argv=None):
    ap = argparse.ArgumentParser(description="승부차기 실습 기록 분석")
    ap.add_argument("--xlsx", nargs="*", default=[], help="시트를 엑셀 파일로 내려받은 것 (trials, sessions 탭)")
    ap.add_argument("--trials", nargs="*", default=[], help="판 기록 CSV")
    ap.add_argument("--sessions", nargs="*", default=[], help="세션 기록 CSV")
    ap.add_argument("--codes", nargs="*", default=[], help="결과 코드를 모은 글 파일")
    ap.add_argument("--out", default="data/out", help="결과 폴더 (기본 data/out)")
    ap.add_argument("--include-dev", action="store_true", help="개발 모드(?dev=1) 기록도 분석")
    ap.add_argument("--include-incomplete", action="store_true",
                    help="재동의 기록이 없는 기록도 분석 (본인 시험용. '동의 안 함'은 이 옵션으로도 포함되지 않음)")
    ap.add_argument("--pilot", nargs="*", default=[], metavar="ID",
                    help="시험 운영 기록의 참여자 ID (참여자 분석에 넣지 않고 따로 표시. 목록 파일에 더해진다)")
    ap.add_argument("--pilot-file", default=None,
                    help="시험 운영 기록의 참여자 ID 목록 파일 (기본 analysis/pilot_ids.txt)")
    ap.add_argument("--shuffles", type=int, default=1000, help="순서 섞기 횟수 (기본 1000)")
    ap.add_argument("--no-figures", action="store_true", help="그림을 만들지 않음")
    args = ap.parse_args(argv)
    args.trials = args.xlsx + args.trials            # 엑셀 파일은 판 기록과 세션 기록 양쪽으로 읽는다
    args.sessions = args.xlsx + args.sessions
    if not (args.trials or args.codes):
        ap.error("--xlsx, --trials, --codes 중 하나는 있어야 합니다.")
    for path in args.trials + args.sessions + args.codes:
        if not os.path.exists(path):
            ap.error("파일이 없습니다: %s" % path)
    for path in args.xlsx:
        try:
            tabs = sheet_names(path)
        except (zipfile.BadZipFile, KeyError):
            ap.error("엑셀 파일(.xlsx)로 읽을 수 없습니다: %s" % path)
        missing = [tab for tab in ("trials", "sessions") if tab not in tabs]
        if missing:
            ap.error("엑셀 파일에 %s 탭이 없습니다: %s (있는 탭: %s)" % (", ".join(missing), path, ", ".join(tabs) or "없음"))

    pilot_file = args.pilot_file or PILOT_FILE
    pilot_ids = []
    if args.pilot_file and not os.path.exists(pilot_file):
        ap.error("파일이 없습니다: %s" % pilot_file)
    if os.path.exists(pilot_file):
        pilot_ids, bad = read_pilot_ids(pilot_file)
        if bad:
            ap.error("%s에 참여자 ID 모양이 아닌 것이 있습니다: %s" % (pilot_file, ", ".join(bad)))
    for pid in args.pilot:
        if not is_valid_pid(pid.strip().upper()):
            ap.error("--pilot에 참여자 ID 모양이 아닌 것이 있습니다: %s" % pid)
        pilot_ids.append(pid.strip().upper())

    data = load_dataset(args.trials, args.sessions, args.codes, include_dev=args.include_dev,
                        include_incomplete=args.include_incomplete, pilot=pilot_ids)
    print("읽은 참여자 %d명 → 분석 %d명, 제외 %d건%s"
          % (len(data.log), len(data.sessions), len(data.excluded),
             ", 시험 운영 %d건(참여자 분석에 넣지 않고 따로 표시)" % len(data.pilots) if data.pilots else ""))
    for e in data.excluded:
        print("  제외 %s: %s" % (e["pid"], e["reason"]))
    for e in data.pilot_log:
        print("  따로 %s: %s" % (e["pid"], e["reason"]))
    for problem in data.problems:
        print("  주의:", problem)
    if not data.sessions and not data.pilots:
        print("분석할 기록이 없습니다.")
        if any("재동의 기록 없음" in e["reason"] for e in data.excluded):
            print("재동의 여부는 세션 기록(--sessions)이나 결과 코드(--codes)로 확인합니다. "
                  "본인 시험 기록이라면 --include-incomplete를 붙이세요.")
        return 1
    if not data.sessions:
        print("분석할 참여자 기록은 아직 없습니다. 시험 운영 기록만 따로 정리합니다.")

    os.makedirs(args.out, exist_ok=True)
    started = time.time()

    def run(sessions, word):
        found = []
        for s in sessions:
            r = analyze_session(s, n_shuffle=args.shuffles)
            if r:
                found.append(r)
                flags = []
                if not r["integrity"]["ok"]:
                    flags.append("기록이 다시 계산한 값과 다름")
                if r["meta"].get("cross_mismatch"):
                    flags.append("시트와 결과 코드가 다름")
                print("  %s %s (%d판)%s" % (word, s.pid, len(s.trials), " ← 확인 필요: " + ", ".join(flags) if flags else ""))
        return found

    results = run(data.sessions, "분석")
    pilots = run(data.pilots, "시험 운영")
    group = group_summary(results)
    for pid, q, goals, n, p in group["exploited"]:
        print("  골키퍼를 파고든 경우: %s %d쿼터 (골 %d/%d, p=%.4f)" % (pid, q, goals, n, p))

    figures = {}
    if not args.no_figures:
        try:
            from pk.figures import group_figure, participant_page
        except ImportError:
            print("그림은 건너뜁니다(matplotlib이 없음). 설치: pip install -r requirements.txt")
        else:
            for r in results:
                name = "participant_%s.png" % r["pid"]
                participant_page(r, os.path.join(args.out, name))
                figures[r["pid"]] = name
            for r in pilots:
                name = "pilot_%s.png" % r["pid"]
                participant_page(r, os.path.join(args.out, name), heading="시험 운영")
                figures[r["pid"]] = name
            if results and group_figure(results, os.path.join(args.out, "group.png")):
                figures["group"] = "group.png"

    write_csv(os.path.join(args.out, "summary.csv"), *summary_table(results))
    write_csv(os.path.join(args.out, "quarters.csv"), *quarter_table(results))
    write_csv(os.path.join(args.out, "blocks.csv"), *block_table(results))
    write_csv(os.path.join(args.out, "comparisons.csv"), *comparison_table(results))
    write_csv(os.path.join(args.out, "premise.csv"), *premise_table(results, group))
    if pilots:
        write_csv(os.path.join(args.out, "pilot_quarters.csv"), *quarter_table(pilots))
    inputs = [("판 기록", args.trials), ("세션 기록", args.sessions), ("결과 코드", args.codes)]
    with open(os.path.join(args.out, "report.md"), "w", encoding="utf-8") as f:
        f.write(build_report(results, data, group, inputs, figures, pilots=pilots))
    print("끝 (%.0f초). 결과 폴더: %s" % (time.time() - started, args.out))
    for name in sorted(os.listdir(args.out)):
        print("  ", name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
