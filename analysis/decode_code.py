#!/usr/bin/env python3
"""결과 코드를 풀어 본다. 참여자가 보내 준 코드가 온전한지, 끝까지 했는지 확인할 때 쓴다.

사용법
    python analysis/decode_code.py 코드                     # 코드 하나를 바로 확인
    python analysis/decode_code.py --file data/codes.txt    # 파일에 모아 둔 코드 전부
    python analysis/decode_code.py --file data/codes.txt --csv data/trials_from_codes.csv
                                                            # 판 기록(예측기 기록 포함)을 CSV로 복원

코드에는 참여자 ID, 완료·재동의 여부, 600판의 슛 방향과 골키퍼 방향이 들어 있다. 예측기 기록은 같은
참여자 ID로 게임 규칙을 다시 돌려 채우고, 다시 계산한 골키퍼 방향이 코드에 든 것과 같은지도 확인한다.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pk.codec import find_codes, unreadable_lines        # noqa: E402
from pk.records import session_from_code, write_trials_csv   # noqa: E402


def describe(code, d):
    """코드 하나를 사람이 읽을 글로."""
    lines = ["참여자 %s%s" % (d["pid"], "  [개발 모드]" if d["dev"] else "")]
    lines.append("  끝까지 함: %s   자료 사용 재동의: %s" % ("예" if d["completed"] else "아니오", "예" if d["reconsent"] else "아니오"))
    lines.append("  골키퍼가 달라졌다고 느낌: %s   읽는다고 느낀 정도: %s" % ("예" if d["changed"] else "아니오",
                                                           "%d/7" % d["read"] if d["read"] else "기록 없음"))
    if not d["has_data"]:
        lines.append("  판 기록 없음(자료 사용에 동의하지 않아 코드에 기록을 담지 않음)")
        return "\n".join(lines), None
    s = session_from_code(code)
    n = d["n_per_quarter"]
    goals = [sum(s.column("goal", q)) for q in s.quarters]
    lines.append("  판수: %d쿼터 × %d판 = %d판" % (d["n_quarters"], n, len(s.trials)))
    lines.append("  쿼터별 골: " + ", ".join("%d쿼터 %d/%d" % (q, g, n) for q, g in zip(s.quarters, goals))
                 + "  (합계 %d)" % sum(goals))
    bad = s.meta.get("code_keeper_mismatch") or []
    lines.append("  기록 검증: " + ("코드의 골키퍼 방향이 다시 계산한 값과 모두 일치" if not bad else
                                "코드의 골키퍼 방향이 다시 계산한 값과 %d판 다름(판 번호: %s%s)"
                                % (len(bad), ", ".join(map(str, bad[:10])), " …" if len(bad) > 10 else "")))
    return "\n".join(lines), s


def main(argv=None):
    ap = argparse.ArgumentParser(description="결과 코드 풀기")
    ap.add_argument("code", nargs="*", help="결과 코드(띄어쓰기나 줄바꿈이 섞여 있어도 됨)")
    ap.add_argument("--file", action="append", default=[], help="코드를 모아 둔 글 파일")
    ap.add_argument("--csv", help="복원한 판 기록을 이 CSV 파일로 저장")
    args = ap.parse_args(argv)
    text = " ".join(args.code)
    for path in args.file:
        with open(path, encoding="utf-8-sig") as f:
            text += "\n" + f.read()
    if not text.strip():
        ap.error("코드를 직접 적거나 --file로 파일을 알려 주세요.")

    found = find_codes(text)
    sessions = []
    for code, d in found:
        summary, s = describe(code, d)
        print(summary)
        print()
        if s is not None and d["reconsent"]:
            sessions.append(s)
    bad = unreadable_lines(text, found)
    if args.code and not found and not bad:
        bad = [" ".join(args.code)]
    for line in bad:
        print("풀지 못한 코드: %s%s" % (line[:40], "…" if len(line) > 40 else ""))
        print("  → 잘렸거나 글자가 바뀌었습니다. 참여자에게 '코드 복사' 버튼으로 다시 보내 달라고 하세요.\n")
    print("코드 %d개를 풀었습니다%s." % (len(found), ", 풀지 못한 것 %d개" % len(bad) if bad else ""))
    if args.csv:
        if sessions:
            write_trials_csv(args.csv, sessions)
            print("판 기록 %d명분을 저장했습니다: %s" % (len(sessions), args.csv))
        else:
            print("저장할 판 기록이 없습니다.")
    return 0 if found and not bad else 1


if __name__ == "__main__":
    sys.exit(main())
