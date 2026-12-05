"""표와 글로 된 출력: 전체 요약 표, 쿼터별 기록 표(학습 일지용), 블록 표, 쿼터 비교 표, report.md.

그림(figures.py)과 달리 추가 패키지 없이 돌아간다.
"""

import csv
import datetime
import os
import unicodedata

from .analysis import LOGGED, QUARTER_KEEPER, QUARTER_NAMES, hit_rate
from .metrics import critical_count, detectable_difference

SOURCE_NAMES = {"csv": "시트 기록", "code": "결과 코드에서 복원", "sim": "가짜 키커"}
ALL_HITS = ("P1", "P2", "P3", "K4", "K5", "N1", "N2", "N3")
COMPARE_SHOWN = ("P1", "P3", "N1", "N3", "K5")


# ---------- 글자 다루기 ----------

def char_width(ch):
    return 2 if unicodedata.east_asian_width(ch) in "WF" else 1


def text_width(text):
    return sum(char_width(ch) for ch in text)


def wrap(text, limit):
    """한글은 2칸, 영문·숫자는 1칸으로 세어 limit칸마다 줄을 바꾼다(낱말 사이에서 끊는다)."""
    lines = []
    for para in str(text).split("\n"):
        line = ""
        for word in para.split(" "):
            while text_width(word) > limit:                      # 띄어쓰기 없는 긴 글은 중간에서 끊는다
                room = limit - text_width(line) - (1 if line else 0)
                cut, used = 0, 0
                for ch in word:
                    if used + char_width(ch) > max(room, 2):
                        break
                    used += char_width(ch)
                    cut += 1
                lines.append((line + " " if line else "") + word[:cut])
                line, word = "", word[cut:]
            if text_width(line) + text_width(word) + (1 if line else 0) > limit:
                lines.append(line)
                line = word
            else:
                line = (line + " " + word) if line else word
        lines.append(line)
    return lines


def shorten(text, limit):
    text = " ".join(str(text).split())
    out, used = "", 0
    for ch in text:
        if used + char_width(ch) > limit - 1:
            return out + "…"
        out += ch
        used += char_width(ch)
    return out


def pct(x, digits=0):
    if x is None or x != x:
        return "–"
    return "%.*f%%" % (digits, 100 * x)


def pvalue(p):
    if p is None or p != p:
        return "–"
    return "p<.001" if p < 0.001 else ("p=%.3f" % p).replace("0.", ".")


def num(x, digits=1):
    """CSV에 넣을 백분율 숫자(67.3). 값이 없으면 빈칸."""
    if x is None or x != x:
        return ""
    return round(100 * x, digits)


# ---------- 참여자 한 명의 표와 글(그림과 같이 쓴다) ----------

def mark(entry, name):
    """적중률. 50%와 다르면(양측 이항 검정 p<.05) 별표."""
    k, n = entry["hit"][name]
    return "%s%s" % (pct(k / n), "*" if entry["p_two"][name] < 0.05 else "")


def lz_mark(entry):
    lz = entry["lz"]
    return "%.2f%s" % (lz["norm"], "*" if lz["norm"] < lz["ref_lo"] or lz["norm"] > lz["ref_hi"] else "")


def table_rows(result):
    """쿼터별 지표 표의 행. (행 목록, 쿼터 목록)"""
    qd = result["quarters"]
    quarters = sorted(qd)

    def row(label, fn):
        return [label] + [fn(qd[q]) for q in quarters]

    rows = [
        row("골 수 (골 비율)", lambda e: "%d / %d (%s)" % (e["goals"], e["n"], pct(e["goal_rate"]))),
        row("P1 적중률", lambda e: mark(e, "P1")),
        row("P2 적중률", lambda e: mark(e, "P2")),
        row("P3 적중률", lambda e: mark(e, "P3")),
        row("K4 · K5 적중률", lambda e: "%s · %s" % (mark(e, "K4"), mark(e, "K5"))),
        row("쿼터마다 새로 배운 N1 · N3", lambda e: "%s · %s" % (mark(e, "N1"), mark(e, "N3"))),
        row("LZ 복잡도 (무작위=1)", lz_mark),
        row("왼쪽으로 찬 비율", lambda e: pct(e["left"])),
        row("직전과 반대로 찬 비율", lambda e: pct(e["alt"])),
        row("이어 찬 길이 평균 (최장)", lambda e: "%.2f (%d)" % (e["mean_run"], e["max_run"])),
        row("골 뒤 같은 쪽", lambda e: pct(e["win_stay"])),
        row("선방 뒤 반대쪽", lambda e: pct(e["lose_shift"])),
    ]
    if any(qd[q]["rt_median"] is not None for q in quarters):
        rows.append(row("터치까지 걸린 시간 중앙값", lambda e: "–" if e["rt_median"] is None else "%d ms" % e["rt_median"]))
        rows.append(row("화면을 벗어났던 판", lambda e: "%d" % e["away"]))
    return rows, quarters


def premise_text(result):
    sh = result["q1_shuffle"]
    q1 = result["quarters"].get(1)
    if not q1:
        return ""
    parts = []
    for name in LOGGED:
        k, n = q1["hit"][name]
        s = " · 순서 섞기 %s" % pvalue(sh[name]["p"]) if sh else ""
        parts.append("%s %s (이항 %s%s)" % (name, pct(k / n), pvalue(q1["p_gt"][name]), s))
    return "1쿼터 전제 확인(50%보다 높은가): " + ",  ".join(parts)


def answers_text(meta, limit=150):
    """질문 답변 요약(없으면 빈 글). limit은 자유 응답을 줄이는 길이(None이면 그대로)."""
    def cut(text, n):
        return " ".join(str(text).split()) if limit is None else shorten(text, n)

    parts = []
    if meta.get("q_how"):
        parts.append("어떻게 찼나: “%s”" % cut(meta["q_how"], limit or 0))
    if meta.get("q_changed"):
        detail = meta.get("q_changed_detail")
        parts.append("골키퍼가 달라졌다고 느꼈나: %s%s" % (meta["q_changed"], " (“%s”)" % cut(detail, 80) if detail else ""))
    if str(meta.get("q_read", "")).strip() not in ("", "0"):
        parts.append("읽는다고 느낀 정도: %s/7" % meta["q_read"])
    return "   ".join(parts)


def integrity_text(result):
    integ = result["integrity"]
    text = ("골키퍼 규칙과 예측기 기록이 다시 계산한 값과 모두 일치" if integ["ok"] else
            "다시 계산한 값과 어긋난 판이 있음 → " + ", ".join("%s %d판" % (k, len(v)) for k, v in integ["mismatch"].items()))
    cross = result["meta"].get("cross_mismatch")
    if cross is not None:
        text += " / 시트 기록과 결과 코드: " + ("일치" if not cross else "%d판이 다름" % len(cross))
    code_bad = result["meta"].get("code_keeper_mismatch")
    if code_bad:
        text += " / 결과 코드의 골키퍼 방향이 다시 계산한 값과 %d판 다름" % len(code_bad)
    return text


# ---------- CSV ----------

def write_csv(path, header, rows):
    """엑셀에서 한글이 깨지지 않도록 BOM을 붙여 쓴다."""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def summary_table(results):
    """전체 요약 표: 참여자 한 명이 한 줄."""
    quarters = (1, 2, 3, 4)
    header = ["참여자", "출처", "판수", "끝까지 함", "골 수"]
    header += ["골 비율(%%) %d쿼터" % q for q in quarters]
    for name in ALL_HITS:
        header += ["%s 적중률(%%) %d쿼터" % (name, q) for q in quarters]
    header += ["LZ(무작위=1) %d쿼터" % q for q in quarters]
    header += ["왼쪽 비율(%%) %d쿼터" % q for q in quarters]
    header += ["반대로 찬 비율(%%) %d쿼터" % q for q in quarters]
    header += ["골 뒤 같은 쪽(%%) %d쿼터" % q for q in quarters]
    header += ["선방 뒤 반대쪽(%%) %d쿼터" % q for q in quarters]
    for name in LOGGED:
        header += ["1쿼터 %s 이항 p" % name, "1쿼터 %s 순서 섞기 p" % name]
    header += ["어떻게 찼나", "골키퍼가 달라졌다고 느꼈나", "언제 어떻게", "읽는다고 느낀 정도(1~7)",
               "자동 판정(참고용)", "기록 검증"]
    rows = []
    for r in results:
        qd = r["quarters"]

        def per_q(fn):
            return [fn(qd[q]) if q in qd else "" for q in quarters]

        row = [r["pid"], SOURCE_NAMES.get(r["source"], r["source"]), sum(e["n"] for e in qd.values()),
               "예" if r["complete"] else "아니오", sum(e["goals"] for e in qd.values())]
        row += per_q(lambda e: num(e["goal_rate"]))
        for name in ALL_HITS:
            row += per_q(lambda e, name=name: num(e["hit"][name][0] / e["hit"][name][1]))
        row += per_q(lambda e: round(e["lz"]["norm"], 3))
        row += per_q(lambda e: num(e["left"]))
        row += per_q(lambda e: num(e["alt"]))
        row += per_q(lambda e: num(e["win_stay"]))
        row += per_q(lambda e: num(e["lose_shift"]))
        for name in LOGGED:
            row += [round(qd[1]["p_gt"][name], 4) if 1 in qd else "",
                    round(r["q1_shuffle"][name]["p"], 4) if r["q1_shuffle"] else ""]
        meta = r["meta"]
        row += [meta.get("q_how", ""), meta.get("q_changed", ""), meta.get("q_changed_detail", ""),
                meta.get("q_read", ""), r.get("note", ""), integrity_text(r)]
        rows.append(row)
    return header, rows


def quarter_table(results):
    """쿼터별 기록 표(학습 일지용): 참여자×쿼터가 한 줄."""
    header = ["참여자", "쿼터", "단계", "골키퍼", "판수", "골", "골 비율(%)", "선방", "선방률(%)"]
    header += ["%s 적중률(%%)" % name for name in ALL_HITS]
    header += ["LZ 조각 수", "LZ(무작위=1)", "왼쪽 비율(%)", "직전과 반대로 찬 비율(%)", "이어 찬 길이 평균",
               "이어 찬 길이 최장", "골 뒤 같은 쪽(%)", "선방 뒤 반대쪽(%)", "터치 시간 중앙값(ms)", "화면 이탈 판수"]
    rows = []
    for r in results:
        for q, e in sorted(r["quarters"].items()):
            row = [r["pid"], q, QUARTER_NAMES.get(q, ""), QUARTER_KEEPER.get(q, ""), e["n"], e["goals"],
                   num(e["goal_rate"]), e["n"] - e["goals"], num(e["save_rate"])]
            row += [num(e["hit"][name][0] / e["hit"][name][1]) for name in ALL_HITS]
            row += [e["lz"]["c"], round(e["lz"]["norm"], 3), num(e["left"]), num(e["alt"]), round(e["mean_run"], 2),
                    e["max_run"], num(e["win_stay"]), num(e["lose_shift"]),
                    "" if e["rt_median"] is None else int(e["rt_median"]), e["away"]]
            rows.append(row)
    return header, rows


def block_table(results):
    header = ["참여자", "쿼터", "블록", "판수", "골 비율(%)", "P1 적중률(%)", "P2 적중률(%)", "P3 적중률(%)",
              "K4 적중률(%)", "K5 적중률(%)"]
    rows = []
    for r in results:
        for b in r["blocks"]:
            rows.append([r["pid"], b["q"], b["block"], b["n"], num(b["goal"])] +
                        [num(b[name]) for name in ("P1", "P2", "P3", "K4", "K5")])
    return header, rows


def comparison_table(results):
    header = ["참여자", "지표", "비교", "앞 쿼터(%)", "뒤 쿼터(%)", "차이(%p)", "95% 하한(%p)", "95% 상한(%p)", "z", "p"]
    rows = []
    for r in results:
        for c in r["comparisons"]:
            rows.append([r["pid"], c["measure"], "%d쿼터→%d쿼터" % (c["a"], c["b"]), num(c["rate_a"]), num(c["rate_b"]),
                         num(c["diff"]), num(c["lo"]), num(c["hi"]), round(c["z"], 3), round(c["p"], 4)])
    return header, rows


# ---------- report.md ----------

def md_table(header, rows):
    def cell(v):
        return str(v).replace("|", "/").replace("\n", " ")

    lines = ["| " + " | ".join(cell(h) for h in header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def diff_cell(c):
    return "%+.0f%%p [%+.0f, %+.0f] %s" % (100 * c["diff"], 100 * c["lo"], 100 * c["hi"], pvalue(c["p"]))


def build_report(results, dataset, group, inputs, figures=None):
    """report.md의 내용을 만든다. figures: {참여자 ID: 그림 파일 이름}"""
    figures = figures or {}
    quarters = (1, 2, 3, 4)
    full = [r for r in results if all(q in r["quarters"] for q in quarters)]
    n = results[0]["n_per_quarter"] if results else 150
    crit = critical_count(n)
    out = ["# 승부차기 실습 분석 결과\n"]
    out.append("- 만든 때: %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    for label, paths in inputs:
        if paths:
            out.append("- %s: %s" % (label, ", ".join(os.path.basename(p) for p in paths)))
    out.append("- 분석한 참여자: %d명 (제외 %d건)\n" % (len(results), len(dataset.excluded)))

    out.append("## 읽는 법\n")
    out.append("- 적중률은 예측기가 그 판의 슛 방향을 미리 맞힌 비율이다. 50%면 전혀 읽히지 않은 것이고, 높을수록 선택에 읽히는 버릇이 있다는 뜻이다.")
    out.append("- P1·P2·P3은 게임 중에 기록한 예측기(직전 1번 / 직전 2번 / 직전 3번과 직전 판의 골·선방)다. 2쿼터 골키퍼는 P1, 3쿼터 골키퍼는 P3이었다. "
               "K4·K5는 골키퍼로 쓰지 않은 더 긴 예측기(직전 4번 / 5번)다. 이들은 모두 1쿼터 첫 판부터 계속 쌓은 표로 예측한다.")
    out.append("- N1·N2·N3은 쿼터마다 빈 표에서 새로 배우는 예측기다. 쌓아 온 표는 옛 버릇을 오래 기억하므로, 버릇이 바뀐 뒤에도 '새 버릇'이 읽히는지는 N 쪽이 더 잘 보여 준다.")
    out.append("- LZ 복잡도는 수열이 얼마나 규칙적인지를 예측기 없이 재는 값이다. 같은 길이의 난수 수열 1,000개의 평균이 1이고, 1보다 작을수록 규칙적이다.")
    out.append("- * 표시는 50%와 다르다는 뜻이다(양측 이항 검정 p<.05). 적중률이 50%보다 뚜렷이 '낮은' 것도 버릇이 없다는 뜻이 아니라, 쌓인 옛 버릇과 반대로 차고 있다는 뜻이다.")
    out.append("- 한 쿼터(%d판)에서는 적중률이 %s 이상이어야 50%%보다 높다고 볼 수 있고(단측 5%%), 두 쿼터의 차이는 약 %.0f%%p를 넘어야 우연과 구분된다. "
               "30판 블록은 버릇이 없어도 33~67%% 사이를 오르내리므로 흐름을 보는 용도로만 쓴다."
               % (n, pct(crit / n, 1), 100 * detectable_difference(n)))
    out.append("- 지표를 여러 개 한꺼번에 보기 때문에 우연히 *가 붙는 칸이 몇 개는 나올 수 있다. '자동 판정'은 정해 둔 규칙으로 기계적으로 낸 1차 판정이며 최종 해석은 사람이 한다.\n")

    out.append("## 1. 자료 목록\n")
    rows = []
    for e in dataset.log:
        cross = "–" if e["cross_mismatch"] is None else ("일치" if not e["cross_mismatch"] else "%d판 다름" % len(e["cross_mismatch"]))
        rows.append([e["pid"], "있음" if e["in_sheet"] else "–", "있음" if e["in_code"] else "–",
                     SOURCE_NAMES.get(e["source"], "–"), e["n_trials"],
                     {True: "동의", False: "동의 안 함", None: "기록 없음"}[e["consent"]],
                     cross, "포함" if e["included"] else "제외", e["reason"]])
    out.append(md_table(["참여자", "시트 기록", "결과 코드", "분석에 쓴 자료", "판수", "재동의", "시트↔코드 대조", "분석", "비고"], rows))
    for problem in dataset.problems:
        out.append("- 주의: %s" % problem)
    if dataset.problems:
        out.append("")

    def matrix(title, specs, note=""):
        header = ["참여자"]
        for label, _ in specs:
            header += ["%s %d쿼터" % (label, q) for q in quarters]
        rows = []
        for r in full:
            row = [r["pid"]]
            for _, fn in specs:
                row += [fn(r["quarters"][q]) for q in quarters]
            rows.append(row)
        out.append("### %s\n" % title)
        if note:
            out.append(note + "\n")
        out.append(md_table(header, rows))

    out.append("## 2. 전체 요약\n")
    if len(full) < len(results):
        out.append("네 쿼터 기록이 모두 있는 %d명만 표에 넣었다.\n" % len(full))
    matrix("표 2-1. 골 비율과 골키퍼로 쓴 예측기의 적중률",
           [("골 비율", lambda e: pct(e["goal_rate"])), ("P1", lambda e: mark(e, "P1")), ("P3", lambda e: mark(e, "P3"))],
           "2쿼터의 선방률은 P1 적중률, 3쿼터의 선방률은 P3 적중률과 같다. 4쿼터의 골 수는 3쿼터와 같게 맞춰져 있다.")
    matrix("표 2-2. 골키퍼로 쓰지 않은 예측기", [("P2", lambda e: mark(e, "P2")), ("K4", lambda e: mark(e, "K4")),
                                       ("K5", lambda e: mark(e, "K5"))])
    matrix("표 2-3. 쿼터마다 새로 배운 예측기와 LZ 복잡도",
           [("N1", lambda e: mark(e, "N1")), ("N3", lambda e: mark(e, "N3")), ("LZ", lz_mark)],
           "골키퍼로 쓴 예측기의 적중률만 떨어지고 표 2-2, 2-3의 값이 그대로면 '덜 읽히게 된 것'이 아니라 '버릇이 다른 것으로 옮겨 간 것'으로 본다.")
    matrix("표 2-4. 버릇 지표: 쏠림과 번갈아 차기", [("왼쪽으로 찬 비율", lambda e: pct(e["left"])),
                                          ("직전과 반대로 찬 비율", lambda e: pct(e["alt"]))])
    matrix("표 2-5. 버릇 지표: 직전 판의 결과에 따른 선택", [("골 뒤 같은 쪽", lambda e: pct(e["win_stay"])),
                                               ("선방 뒤 반대쪽", lambda e: pct(e["lose_shift"]))])

    out.append("## 3. 전제 확인: 1쿼터에 읽히는 버릇이 있었나\n")
    out.append("1쿼터는 골키퍼가 선택과 무관하게 움직였으므로, 여기서의 적중률이 '배우기 전의 버릇'이다. "
               "'순서 섞기'는 같은 수열의 순서를 1,000번 섞어 적중률을 다시 잰 것이다. 섞어도 한쪽으로 쏠린 정도는 남으므로, "
               "실제 값이 섞은 것보다 높으면(p가 작으면) 순서 자체에 버릇이 있다는 뜻이다.\n")
    rows = []
    for r in results:
        q1 = r["quarters"].get(1)
        if not q1:
            continue
        for name in ("P1", "P2", "P3", "K4", "K5"):
            k, m = q1["hit"][name]
            sh = r["q1_shuffle"][name] if r["q1_shuffle"] else None
            rows.append([r["pid"] if name == "P1" else "", name, "%s (%d/%d)" % (pct(k / m, 1), k, m), pvalue(q1["p_gt"][name]),
                         pct(sh["null_mean"], 1) if sh else "–", pct(sh["null_95"], 1) if sh else "–",
                         pvalue(sh["p"]) if sh else "–"])
    out.append(md_table(["참여자", "예측기", "1쿼터 적중률", "이항 검정(50%보다 높은가)", "섞었을 때 평균", "섞었을 때 상위 5% 경계", "순서 섞기 검정"], rows))
    rows = []
    for r in results:
        q1 = r["quarters"].get(1)
        if q1:
            hist = q1["run_hist"]
            rows.append([r["pid"], pct(q1["left"]), pct(q1["alt"]), "%.2f (%d)" % (q1["mean_run"], q1["max_run"]),
                         " · ".join("%d" % round(100 * h) for h in hist), pct(q1["win_stay"]), pct(q1["lose_shift"])])
    out.append("1쿼터의 버릇 종류. 무작위라면 왼쪽 비율과 반대로 찬 비율은 50%, 이어 찬 길이의 평균은 2, 길이 분포는 50 · 25 · 13 · 6 · 3 · 3(%)에 가깝다.\n")
    out.append(md_table(["참여자", "왼쪽 비율", "직전과 반대로 찬 비율", "이어 찬 길이 평균(최장)", "이어 찬 길이 분포(%): 1 · 2 · 3 · 4 · 5 · 6 이상",
                         "골 뒤 같은 쪽", "선방 뒤 반대쪽"], rows))

    out.append("## 4. 쿼터 비교\n")
    out.append("차이는 뒤 쿼터에서 앞 쿼터를 뺀 값이다(음수면 덜 읽히게 됨). 대괄호는 95% 신뢰구간. "
               "1→2, 1→3은 강화의 효과, 3→4는 수반성을 껐을 때 되돌아가는지를 본다.\n")
    rows = []
    for r in full:
        by = {(c["measure"], c["a"], c["b"]): c for c in r["comparisons"]}
        for i, name in enumerate(COMPARE_SHOWN):
            rows.append([r["pid"] if i == 0 else "", name] + [diff_cell(by[(name, a, b)]) for a, b in ((1, 2), (1, 3), (3, 4), (1, 4))])
    out.append(md_table(["참여자", "지표", "1→2쿼터", "1→3쿼터", "3→4쿼터", "1→4쿼터"], rows))

    out.append("## 5. 참여자 전체 (보조)\n")
    if group["n"] >= 2:
        out.append("참여자가 %d명이라 집단 통계는 참고만 한다. 부호 뒤집기 검정에서 나올 수 있는 가장 작은 p는 %s이다%s.\n"
                   % (group["n"], pvalue(2 / (1 << group["n"])),
                      " (이보다 작아질 수 없으므로 5% 수준의 판정은 처음부터 불가능하다)" if 2 / (1 << group["n"]) > 0.05 else ""))
        rows = []
        paired = {(t["measure"], t["a"], t["b"]): t for t in group["paired"]}
        for name in ("P1", "P3", "K5", "N1", "N3", "LZ", "골 비율", "번갈아 차기"):
            means = group["means"][name]
            is_lz = name == "LZ"
            row = [name] + [("%.2f" % means[q]["mean"]) if is_lz else pct(means[q]["mean"], 1) for q in quarters]
            for a, b in ((1, 2), (1, 3), (3, 4)):
                t = paired[(name, a, b)]
                row.append("%s (내려감 %d명, 올라감 %d명, %s)" % (("%+.2f" % t["mean"]) if is_lz else "%+.1f%%p" % (100 * t["mean"]),
                                                          t["n_down"], t["n_up"], pvalue(t["p"])))
            rows.append(row)
        out.append(md_table(["지표", "1쿼터 평균", "2쿼터 평균", "3쿼터 평균", "4쿼터 평균", "1→2쿼터", "1→3쿼터", "3→4쿼터"], rows))
    else:
        out.append("네 쿼터를 모두 마친 참여자가 2명 이상일 때 채워진다.\n")

    out.append("## 6. 질문 답변과 행동\n")
    rows = []
    for r in full:
        meta, qd = r["meta"], r["quarters"]
        changed = str(meta.get("q_changed", "")) or "–"
        if meta.get("q_changed_detail"):
            changed += " (%s)" % meta["q_changed_detail"]
        rows.append([r["pid"], meta.get("q_how", "") or "–", changed, meta.get("q_read", "") or "–",
                     " → ".join(pct(qd[q]["alt"]) for q in quarters),
                     " → ".join(pct(hit_rate(r, q, "P1")) for q in quarters),
                     " → ".join(pct(hit_rate(r, q, "P3")) for q in quarters)])
    out.append(md_table(["참여자", "어떻게 찼나요?", "골키퍼가 중간에 달라졌다고 느꼈나요?", "읽는다고 느낀 정도(1~7)",
                         "직전과 반대로 찬 비율 (1→4쿼터)", "P1 적중률 (1→4쿼터)", "P3 적중률 (1→4쿼터)"], rows))

    out.append("## 7. 참여자별 기록 (학습 일지용)\n")
    for r in results:
        out.append("### 참여자 %s\n" % r["pid"])
        qd = r["quarters"]
        out.append("- 자료: %s, %d판%s" % (SOURCE_NAMES.get(r["source"], r["source"]), sum(e["n"] for e in qd.values()),
                                       "" if r["complete"] else " (일부만 있음)"))
        if r["pid"] in figures:
            out.append("- 그림: %s" % figures[r["pid"]])
        ans = answers_text(r["meta"], limit=None)
        if ans:
            out.append("- 질문 답변 — %s" % ans)
        text = premise_text(r)
        if text:
            out.append("- %s" % text)
        if r.get("note"):
            out.append("- 자동 판정(참고용): %s" % r["note"])
        out.append("- 기록 검증: %s\n" % integrity_text(r))
        rows, qs = table_rows(r)
        rows = [["골키퍼"] + [QUARTER_KEEPER.get(q, "") for q in qs]] + rows
        out.append(md_table(["쿼터별 지표"] + ["%d쿼터 %s" % (q, QUARTER_NAMES.get(q, "")) for q in qs], rows))
    return "\n".join(out)
