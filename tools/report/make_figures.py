#!/usr/bin/env python3
"""보고서(Claude 문서)에 올릴 그림 재료를 만든다.

    node tools/report/game_screens.js data/report/shots          # 그림 1의 재료(게임 화면 사진). 먼저 돌린다
    python tools/report/make_figures.py --xlsx data/sheet/kick.xlsx --codes data/codes.txt

만드는 것 (기본 data/report/ 아래. data/ 아래라서 커밋되지 않는다)
    fig1_game_screens.png             그림 1: 게임 화면 사진 세 장(차기 전, 골, 선방)을 나란히 붙인 것
    fig2_rows.json                    그림 2(문서 안의 차트)의 자료: 참여자·쿼터별 N1·N3 적중률
    appendix_c/participant_NN.png     부록 C: 참여자별 한 장 요약. 제목이 참여자 ID가 아니라 "참여자 N"
    analysis/                         위 그림을 만들며 다시 돌린 분석 결과(data/out 과 같은 내용)

참여자 번호는 analysis/report_order.txt 의 순서다. 분석 코드(analysis/pk/)는 건드리지 않고,
한 장 요약의 제목만 바꿔서 그린다.
"""

import argparse
import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "analysis"))

ORDER_FILE = os.path.join(ROOT, "analysis", "report_order.txt")
SCREENS = ("e_play", "f_goal", "g_save")


def read_order(path=ORDER_FILE):
    """보고서의 참여자 번호 순서(참여자 ID의 목록)."""
    order = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            pid = line.split("#", 1)[0].strip()
            if pid:
                order.append(pid)
    if len(set(order)) != len(order):
        raise SystemExit("report_order.txt 에 같은 참여자 ID가 두 번 있습니다")
    return order


def compose_screens(shots_dir, out_path, gap=60, radius=44):
    """게임 화면 사진 세 장을 모서리를 둥글려 흰 바탕에 나란히 붙인다."""
    from PIL import Image, ImageDraw

    images = [Image.open(os.path.join(shots_dir, name + ".png")).convert("RGBA") for name in SCREENS]
    width, height = images[0].size
    sheet = Image.new("RGBA", (width * len(images) + gap * (len(images) - 1), height), (255, 255, 255, 0))
    x = 0
    for im in images:
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, im.size[0] - 1, im.size[1] - 1], radius=radius, fill=255)
        sheet.paste(im, (x, 0), mask)
        x += width + gap
    # 투명 바탕은 내보낸 파일에서 검게 나올 수 있어서 흰 바탕에 얹는다.
    white = Image.new("RGB", sheet.size, "white")
    white.paste(sheet, (0, 0), sheet)
    white.save(out_path, optimize=True)
    return white.size


def participant_pages(argv, order, out_dir, analysis_dir):
    """분석을 다시 돌리면서 참여자별 한 장 요약의 제목만 "참여자 N"으로 바꿔 그린다."""
    import pk.figures as figures
    from PIL import Image

    number = {pid: i + 1 for i, pid in enumerate(order)}
    original = figures.participant_page
    made = []

    def renamed(result, path, heading="참여자"):
        pid = result["pid"]
        if heading == "참여자" and pid in number:
            shown = dict(result)
            shown["pid"] = "%d" % number[pid]
            target = os.path.join(out_dir, "participant_%02d.png" % number[pid])
            made.append(target)
            return original(shown, target, heading)
        return original(result, path, heading)

    figures.participant_page = renamed
    try:
        import analyze
        code = analyze.main(list(argv) + ["--out", analysis_dir])
    finally:
        figures.participant_page = original
    if code:
        raise SystemExit("분석이 끝까지 돌지 않았습니다(%r)" % (code,))
    # 문서에 올리기 가볍게 색 수를 줄인다(그림의 글자와 선은 그대로 보인다).
    for path in made:
        Image.open(path).convert("RGB").quantize(colors=128).save(path, optimize=True)
    return made


def chart_rows(quarters_csv, order):
    """그림 2의 자료. 문서 안의 차트가 쓰는 긴 형식: 지표, 참여자 번호, 이름, 쿼터, 값, 따로 표시할 사람인지."""
    number = {pid: i + 1 for i, pid in enumerate(order)}
    with open(quarters_csv, encoding="utf-8-sig") as f:
        table = list(csv.DictReader(f))
    rows = []
    for key, column in (("N1", "N1 적중률(%)"), ("N3", "N3 적중률(%)")):
        for r in sorted(table, key=lambda r: (number.get(r["참여자"], 0), int(r["쿼터"]))):
            if r["참여자"] not in number:
                continue
            n = number[r["참여자"]]
            rows.append({"m": key, "p": n, "name": "참여자 %d" % n, "q": int(r["쿼터"]),
                         "v": float(r[column]), "ex": 0})
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="보고서용 그림 재료 만들기")
    ap.add_argument("--xlsx", nargs="*", default=[], help="시트를 엑셀 파일로 내려받은 것")
    ap.add_argument("--codes", nargs="*", default=[], help="결과 코드를 모은 글 파일")
    ap.add_argument("--out", default=os.path.join("data", "report"), help="결과 폴더 (기본 data/report)")
    ap.add_argument("--shots", default=None, help="게임 화면 사진 폴더 (기본 <out>/shots)")
    ap.add_argument("--apart", nargs="*", type=int, default=[6],
                    help="그림 2에서 평균을 따로 낼 때 빼는 참여자 번호 (기본 6)")
    args = ap.parse_args(argv)
    if not args.xlsx and not args.codes:
        ap.error("--xlsx 나 --codes 가운데 하나는 주어야 합니다")

    out = os.path.abspath(args.out)
    os.makedirs(os.path.join(out, "appendix_c"), exist_ok=True)
    order = read_order()

    shots = os.path.abspath(args.shots) if args.shots else os.path.join(out, "shots")
    if all(os.path.exists(os.path.join(shots, name + ".png")) for name in SCREENS):
        size = compose_screens(shots, os.path.join(out, "fig1_game_screens.png"))
        print("그림 1: fig1_game_screens.png %dx%d" % size)
    else:
        print("그림 1: 화면 사진이 없어 건너뜀 (먼저 node tools/report/game_screens.js %s)" % shots)

    inputs = []
    if args.xlsx:
        inputs += ["--xlsx"] + [os.path.abspath(p) for p in args.xlsx]
    if args.codes:
        inputs += ["--codes"] + [os.path.abspath(p) for p in args.codes]
    analysis_dir = os.path.join(out, "analysis")
    made = participant_pages(inputs, order, os.path.join(out, "appendix_c"), analysis_dir)
    print("부록 C: 참여자별 그림 %d장 (%s)" % (len(made), os.path.join(out, "appendix_c")))
    if len(made) != len(order):
        print("  주의: report_order.txt 에는 %d명인데 그림은 %d장입니다" % (len(order), len(made)))

    rows = chart_rows(os.path.join(analysis_dir, "quarters.csv"), order)
    for r in rows:
        if r["p"] in args.apart:
            r["ex"] = 1
    with open(os.path.join(out, "fig2_rows.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    print("그림 2: fig2_rows.json %d줄" % len(rows))
    for key in ("N1", "N3"):
        for label, keep in (("전체", lambda r: True), ("따로 표시한 사람을 뺀", lambda r: r["ex"] == 0)):
            means = []
            for q in (1, 2, 3, 4):
                values = [r["v"] for r in rows if r["m"] == key and r["q"] == q and keep(r)]
                means.append(sum(values) / len(values))
            print("  %s %s 평균: %s" % (key, label, " → ".join("%.1f" % m for m in means)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
