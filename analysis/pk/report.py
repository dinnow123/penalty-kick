"""표와 글로 된 출력: 전체 요약 표, 쿼터별 기록 표(학습 일지용), 블록 표, 쿼터 비교 표, 전제 확인 표, report.md.

지표의 역할은 analysis.py의 설명과 같다: 주 지표(N1·N3 적중률, LZ 압축률), 받은 강화(골 성공률),
골키퍼 쪽 기록(P1·P2·P3), 보조(N2, K4, K5, 버릇 지표).
그림(figures.py)과 달리 추가 패키지 없이 돌아간다.
"""

import csv
import datetime
import os
import unicodedata

from .analysis import (ALPHA, COMPARE_PAIRS, HIT_NAMES, LOGGED, MAIN, PREMISE, QUARTER_KEEPER, QUARTER_NAMES,
                       hit_rate, lz_change)
from .engine import PREDICTOR_WINDOW
from .metrics import critical_count, detectable_difference

SOURCE_NAMES = {"csv": "시트 기록", "code": "결과 코드에서 복원", "sim": "가짜 키커"}
ALL_HITS = HIT_NAMES                                   # N1, N2, N3, P1, P2, P3, K4, K5
OTHER_HITS = tuple(n for n in HIT_NAMES if n not in MAIN)
ROLE = {"N1": "주 지표", "N3": "주 지표", "LZ": "주 지표", "P1": "골키퍼 쪽 기록", "P2": "골키퍼 쪽 기록",
        "P3": "골키퍼 쪽 기록", "N2": "보조", "K4": "보조", "K5": "보조"}
COMPARE_EXTRA = ("P1", "P3", "K5")                     # 쿼터 비교 표에 보조로 보여 주는 것
PREDICTOR_DESC = {"N1": "직전 1번", "N2": "직전 2번", "N3": "직전 3번+결과", "K4": "직전 4번", "K5": "직전 5번"}
TABLE_RULES = (3, 5, 7, 12)                            # 참여자별 표에서 위에 가는 선을 넣는 행(묶음의 경계)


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
    return "%s%s" % (pct(k / n), "*" if entry["p_two"][name] < ALPHA else "")


def lz_mark(entry):
    """LZ 압축률. 난수 수열의 95% 범위를 벗어나면 별표."""
    lz = entry["lz"]
    return "%.2f%s" % (lz["norm"], "*" if lz["norm"] < lz["ref_lo"] or lz["norm"] > lz["ref_hi"] else "")


def goal_cell(entry):
    return "%d / %d (%s)" % (entry["goals"], entry["n"], pct(entry["goal_rate"]))


def status_cell(entry):
    """골키퍼 선방률과 강화 구분(선택과 무관 / 50% 근처 / 파고듦 / 읽힘)."""
    return "%s · %s" % (pct(entry["save_rate"]), entry["reinforce"]["status"])


def table_rows(result):
    """쿼터별 지표 표의 행. (행 목록, 쿼터 목록). 묶음: 주 지표 3행, 받은 강화 2행, 다른 예측기 2행, 버릇 지표."""
    qd = result["quarters"]
    quarters = sorted(qd)

    def row(label, fn):
        return [label] + [fn(qd[q]) for q in quarters]

    rows = [
        row("N1 적중률 (직전 1번)", lambda e: mark(e, "N1")),
        row("N3 적중률 (직전 3번+결과)", lambda e: mark(e, "N3")),
        row("LZ 압축률 (무작위=1)", lz_mark),
        row("받은 강화: 골 수 (골 성공률)", goal_cell),
        row("골키퍼 선방률 · 구분", status_cell),
        row("골키퍼 쪽 기록 P1 · P2 · P3", lambda e: " · ".join(mark(e, n) for n in LOGGED)),
        row("보조 N2 · K4 · K5", lambda e: " · ".join(mark(e, n) for n in ("N2", "K4", "K5"))),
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


def lz_where(entry):
    """LZ 압축률이 난수 수열의 95% 범위의 어디에 있는지."""
    lz = entry["lz"]
    if lz["norm"] < lz["ref_lo"]:
        return "범위보다 낮음(규칙적)"
    return "범위보다 높음" if lz["norm"] > lz["ref_hi"] else "범위 안"


def premise_text(result):
    """1쿼터 전제 확인을 주 지표로 한 줄에(예측기별 전체 표는 report.md 3절)."""
    sh = result["q1_shuffle"]
    q1 = result["quarters"].get(1)
    if not q1:
        return ""
    parts = []
    for name in MAIN:
        k, n = q1["hit"][name]
        s = " · 순서 섞기 %s" % pvalue(sh[name]["p"]) if sh else ""
        parts.append("%s %s (이항 %s%s)" % (name, pct(k / n), pvalue(q1["p_gt"][name]), s))
    lz = q1["lz"]
    parts.append("LZ %.2f (난수 수열의 95%% 범위 %.2f~%.2f, %s)" % (lz["norm"], lz["ref_lo"], lz["ref_hi"], lz_where(q1)))
    return "1쿼터 전제 확인(읽히는 버릇이 있었나): " + ",  ".join(parts)


def exploit_text(result):
    """골키퍼를 파고든 쿼터(없으면 빈 글)."""
    return ", ".join("%d쿼터 (골 %d/%d = %s, %s)" % (q, e["goals"], e["n"], pct(e["goal_rate"]), pvalue(e["reinforce"]["p_gt"]))
                     for q, e in sorted(result["quarters"].items()) if e["exploited"])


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
    """전체 요약 표: 참여자 한 명이 한 줄. 주 지표, 받은 강화, 나머지 순서."""
    quarters = (1, 2, 3, 4)
    header = ["참여자", "출처", "판수", "끝까지 함", "골 수"]
    for name in MAIN:
        header += ["%s 적중률(%%) %d쿼터" % (name, q) for q in quarters]
    header += ["LZ 압축률(무작위=1) %d쿼터" % q for q in quarters]
    header += ["골 성공률(%%) %d쿼터" % q for q in quarters]
    header += ["강화 구분 2쿼터", "강화 구분 3쿼터", "골키퍼를 파고든 쿼터"]
    for name in OTHER_HITS:
        header += ["%s 적중률(%%) %d쿼터" % (name, q) for q in quarters]
    header += ["왼쪽 비율(%%) %d쿼터" % q for q in quarters]
    header += ["반대로 찬 비율(%%) %d쿼터" % q for q in quarters]
    header += ["골 뒤 같은 쪽(%%) %d쿼터" % q for q in quarters]
    header += ["선방 뒤 반대쪽(%%) %d쿼터" % q for q in quarters]
    for name in PREMISE:
        header += ["1쿼터 %s 이항 p" % name, "1쿼터 %s 순서 섞기 p" % name]
    header += ["1쿼터 LZ와 난수 범위", "어떻게 찼나", "골키퍼가 달라졌다고 느꼈나", "언제 어떻게", "읽는다고 느낀 정도(1~7)",
               "자동 판정(참고용)", "기록 검증"]
    rows = []
    for r in results:
        qd = r["quarters"]

        def per_q(fn):
            return [fn(qd[q]) if q in qd else "" for q in quarters]

        row = [r["pid"], SOURCE_NAMES.get(r["source"], r["source"]), sum(e["n"] for e in qd.values()),
               "예" if r["complete"] else "아니오", sum(e["goals"] for e in qd.values())]
        for name in MAIN:
            row += per_q(lambda e, name=name: num(e["hit"][name][0] / e["hit"][name][1]))
        row += per_q(lambda e: round(e["lz"]["norm"], 3))
        row += per_q(lambda e: num(e["goal_rate"]))
        row += [qd[q]["reinforce"]["status"] if q in qd else "" for q in (2, 3)]
        row.append(" ".join("%d쿼터" % q for q, e in sorted(qd.items()) if e["exploited"]))
        for name in OTHER_HITS:
            row += per_q(lambda e, name=name: num(e["hit"][name][0] / e["hit"][name][1]))
        row += per_q(lambda e: num(e["left"]))
        row += per_q(lambda e: num(e["alt"]))
        row += per_q(lambda e: num(e["win_stay"]))
        row += per_q(lambda e: num(e["lose_shift"]))
        for name in PREMISE:
            row += [round(qd[1]["p_gt"][name], 4) if 1 in qd else "",
                    round(r["q1_shuffle"][name]["p"], 4) if r["q1_shuffle"] else ""]
        meta = r["meta"]
        row += [lz_where(qd[1]) if 1 in qd else "", meta.get("q_how", ""), meta.get("q_changed", ""),
                meta.get("q_changed_detail", ""), meta.get("q_read", ""), r.get("note", ""), integrity_text(r)]
        rows.append(row)
    return header, rows


def quarter_table(results):
    """쿼터별 기록 표(학습 일지용): 참여자×쿼터가 한 줄."""
    header = ["참여자", "쿼터", "단계", "골키퍼", "판수", "골", "골 성공률(%)", "선방", "선방률(%)", "강화 구분",
              "골 성공률이 50%보다 높은가(단측 p)"]
    header += ["%s 적중률(%%)" % name for name in ALL_HITS]
    header += ["LZ 조각 수", "LZ 압축률(무작위=1)", "난수 범위 하한", "난수 범위 상한", "주 지표로 읽히는가",
               "왼쪽 비율(%)", "직전과 반대로 찬 비율(%)", "이어 찬 길이 평균", "이어 찬 길이 최장", "골 뒤 같은 쪽(%)",
               "선방 뒤 반대쪽(%)", "터치 시간 중앙값(ms)", "화면 이탈 판수"]
    rows = []
    for r in results:
        for q, e in sorted(r["quarters"].items()):
            row = [r["pid"], q, QUARTER_NAMES.get(q, ""), QUARTER_KEEPER.get(q, ""), e["n"], e["goals"],
                   num(e["goal_rate"]), e["n"] - e["goals"], num(e["save_rate"]), e["reinforce"]["status"],
                   round(e["reinforce"]["p_gt"], 4)]
            row += [num(e["hit"][name][0] / e["hit"][name][1]) for name in ALL_HITS]
            row += [e["lz"]["c"], round(e["lz"]["norm"], 3), round(e["lz"]["ref_lo"], 3), round(e["lz"]["ref_hi"], 3),
                    "읽힘(%s)" % "·".join(e["readable"]) if e["readable"] else "읽히지 않음",
                    num(e["left"]), num(e["alt"]), round(e["mean_run"], 2), e["max_run"], num(e["win_stay"]),
                    num(e["lose_shift"]), "" if e["rt_median"] is None else int(e["rt_median"]), e["away"]]
            rows.append(row)
    return header, rows


def block_table(results):
    header = ["참여자", "쿼터", "블록", "판수", "골 성공률(%)", "P1 적중률(%)", "P2 적중률(%)", "P3 적중률(%)",
              "K4 적중률(%)", "K5 적중률(%)"]
    rows = []
    for r in results:
        for b in r["blocks"]:
            rows.append([r["pid"], b["q"], b["block"], b["n"], num(b["goal"])] +
                        [num(b[name]) for name in ("P1", "P2", "P3", "K4", "K5")])
    return header, rows


def comparison_table(results):
    """쿼터 비교: 적중률(두 비율의 차이 검정)과 LZ 압축률(난수 수열 둘 사이의 차이 범위와 비교)."""
    header = ["참여자", "지표", "역할", "비교", "단위", "앞 쿼터", "뒤 쿼터", "차이", "95% 하한", "95% 상한", "z", "p",
              "LZ 우연 범위(±)", "뚜렷한 변화"]
    rows = []
    for r in results:
        for c in r["comparisons"]:
            rows.append([r["pid"], c["measure"], ROLE[c["measure"]], "%d쿼터→%d쿼터" % (c["a"], c["b"]), "%(차이는 %p)",
                         num(c["rate_a"]), num(c["rate_b"]), num(c["diff"]), num(c["lo"]), num(c["hi"]),
                         round(c["z"], 3), round(c["p"], 4), "", "예" if c["p"] < ALPHA else "아니오"])
        for a, b in COMPARE_PAIRS:
            if a in r["quarters"] and b in r["quarters"]:
                ch = lz_change(r, a, b)
                rows.append([r["pid"], "LZ", ROLE["LZ"], "%d쿼터→%d쿼터" % (a, b), "무작위=1", round(ch["norm_a"], 3),
                             round(ch["norm_b"], 3), round(ch["diff"], 3), "", "", "", "", round(ch["limit"], 3),
                             "예" if ch["clear"] else "아니오"])
    return header, rows


def premise_table(results, group):
    """1쿼터 전제 확인: 참여자별 결과와 전체 참여자를 합친 결과."""
    header = ["참여자", "지표", "적중 수", "판수", "값(적중률 % 또는 LZ)", "이항 검정 p(50%보다 높은가)", "섞었을 때 평균(%)",
              "섞었을 때 상위 5% 경계(%)", "순서 섞기 p", "난수 범위 하한(LZ)", "난수 범위 상한(LZ)", "난수보다 낮은가 p(LZ)"]
    rows = []
    for r in results:
        q1 = r["quarters"].get(1)
        if not q1:
            continue
        for name in PREMISE:
            k, m = q1["hit"][name]
            sh = r["q1_shuffle"][name] if r["q1_shuffle"] else None
            rows.append([r["pid"], name, k, m, num(k / m), round(q1["p_gt"][name], 4),
                         num(sh["null_mean"]) if sh else "", num(sh["null_95"]) if sh else "",
                         round(sh["p"], 4) if sh else "", "", "", ""])
        lz = q1["lz"]
        rows.append([r["pid"], "LZ", "", q1["n"], round(lz["norm"], 3), "", "", "", "", round(lz["ref_lo"], 3),
                     round(lz["ref_hi"], 3), round(lz["pct"], 4)])
    pooled = group["q1_pooled"]
    label = "전체(%d명 합침)" % pooled["n_people"]
    for name in PREMISE:
        t = pooled["tests"].get(name)
        if not t:
            continue
        sh = t["shuffle"]
        rows.append([label, name, t["k"], t["n"], num(t["rate"]), round(t["p_gt"], 4),
                     num(sh["null_mean"]) if sh else "", num(sh["null_95"]) if sh else "", round(sh["p"], 4) if sh else "",
                     "", "", ""])
    lz = pooled.get("lz")
    if lz:
        rows.append([label, "LZ(평균)", "", "", round(lz["mean"], 3), "", "", "", "",
                     "" if lz["null_lo"] is None else round(lz["null_lo"], 3),
                     "" if lz["null_hi"] is None else round(lz["null_hi"], 3),
                     "" if lz["p_lt"] is None else round(lz["p_lt"], 4)])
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


def lz_diff_cell(ch):
    return "%+.2f (%s)" % (ch["diff"], "뚜렷한 변화" if ch["clear"] else "우연 범위 안")


def build_report(results, dataset, group, inputs, figures=None):
    """report.md의 내용을 만든다. figures: {참여자 ID: 그림 파일 이름}"""
    figures = figures or {}
    quarters = (1, 2, 3, 4)
    pairs = ((1, 2), (1, 3), (3, 4), (1, 4))
    full = [r for r in results if all(q in r["quarters"] for q in quarters)]
    n = results[0]["n_per_quarter"] if results else 150
    crit, crit_strict = critical_count(n), critical_count(n, 0.01)
    lz_limit = lz_change(full[0], 1, 2)["limit"] if full else None
    out = ["# 승부차기 실습 분석 결과\n"]
    out.append("- 만든 때: %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    for label, paths in inputs:
        if paths:
            out.append("- %s: %s" % (label, ", ".join(os.path.basename(p) for p in paths)))
    out.append("- 분석한 참여자: %d명 (제외 %d건)\n" % (len(results), len(dataset.excluded)))

    out.append("## 읽는 법\n")
    out.append("- 적중률은 예측기가 그 판의 슛 방향을 미리 맞힌 비율이다. 50%면 전혀 읽히지 않은 것이고, 높을수록 선택에 읽히는 버릇이 있다는 뜻이다.")
    out.append("- **주 지표**는 N1·N3 적중률과 LZ 압축률이다. 쿼터 사이의 비교는 이 셋으로 한다. "
               "N1(직전 1번을 봄)과 N3(직전 3번과 직전 판의 골·선방을 봄)은 쿼터마다 빈 표에서 새로 배우는 예측기라서, "
               "값이 그 쿼터의 수열만으로 정해지고 골키퍼가 무엇이었는지와 상관없이 네 쿼터를 같은 잣대로 잴 수 있다. "
               "LZ 압축률은 수열이 얼마나 규칙적인지를 예측기 없이 재는 값이다. 같은 길이의 난수 수열 1,000개의 평균이 1이고, "
               "1보다 작을수록 규칙적이다(잘 압축된다).")
    out.append("- **받은 강화**는 골 성공률(= 1 − 골키퍼 선방률)이다. '덜 읽히게 됐는가'를 재는 지표가 아니라, 그 쿼터에 실제로 받은 강화의 양으로 따로 본다. "
               "1·4쿼터의 골 수는 선택과 무관하게 미리 정해져 있다(1쿼터는 절반, 4쿼터는 3쿼터와 같은 수).")
    out.append("- **골키퍼를 파고든 경우**: 무작위로 차면 읽는 골키퍼를 상대로도 골이 50%% 들어간다. 그래서 2·3쿼터의 골 성공률이 50%%보다 뚜렷이 높으면"
               "(단측 이항 검정 p<.05. %d판이면 %d골 이상) '읽히지 않게' 찬 것을 넘어 '골키퍼 예상의 반대로' 찬 것으로 보고 이렇게 표시한다(구분: 파고듦). "
               "반대로 뚜렷이 낮으면 '읽힘', 어느 쪽도 아니면 '50%% 근처'다." % (n, crit))
    out.append("- P1·P2·P3은 게임 중에 골키퍼 쪽에서 기록한 예측기(직전 1번 / 직전 2번 / 직전 3번과 직전 판의 골·선방)이고, 최근 %d판만 세어 예측한다. "
               "2쿼터 골키퍼는 P1, 3쿼터 골키퍼는 P3이었으므로 그 쿼터의 P1·P3 적중률은 선방률과 같다. "
               "N2와 K4·K5(직전 4번 / 5번, 최근 %d판)는 보조 지표다." % (PREDICTOR_WINDOW, PREDICTOR_WINDOW))
    out.append("- \\* 표시는 50%와 다르다는 뜻이다(양측 이항 검정 p<.05). LZ의 \\*는 난수 수열의 95% 범위를 벗어났다는 뜻이다. "
               "적중률이 50%보다 뚜렷이 '낮은' 것도 버릇이 없다는 뜻이 아니다. 예측기가 한 박자씩 늦게 따라가는 규칙적인 패턴(예: 왼왼오오 반복)에서 그렇게 나온다.")
    out.append("- 한 쿼터(%d판)에서는 적중률이 %s 이상이어야 50%%보다 높다고 볼 수 있고(단측 5%%), 두 쿼터의 적중률 차이는 약 %.0f%%p%s를 넘어야 우연과 구분된다. "
               "30판 블록은 버릇이 없어도 33~67%% 사이를 오르내리므로 흐름을 보는 용도로만 쓴다."
               % (n, pct(crit / n, 1), 100 * detectable_difference(n),
                  ", LZ 압축률 차이는 약 %.2f" % lz_limit if lz_limit is not None else ""))
    out.append("- 지표를 여러 개 한꺼번에 보기 때문에 우연히 \\*가 붙는 칸이 몇 개는 나올 수 있다. '자동 판정'은 정해 둔 규칙으로 기계적으로 낸 1차 판정이며 최종 해석은 사람이 한다.\n")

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
    matrix("표 2-1. 주 지표: N1·N3 적중률과 LZ 압축률",
           [("N1", lambda e: mark(e, "N1")), ("N3", lambda e: mark(e, "N3")), ("LZ", lz_mark)],
           "쿼터 사이의 비교는 이 표로 한다. 적중률은 낮아질수록, LZ 압축률은 1에 가까워질수록 덜 읽히는 것이다.")

    out.append("### 표 2-2. 실제로 받은 강화의 양: 골 성공률(= 1 − 골키퍼 선방률)\n")
    out.append("1·4쿼터는 선택과 무관하게 정해진 값이고, 2·3쿼터만 차는 방식에 따라 달라진다. 2쿼터의 선방률은 P1 적중률, 3쿼터의 선방률은 P3 적중률과 같다.\n")
    rows = []
    for r in full:
        qd = r["quarters"]
        rows.append([r["pid"], pct(qd[1]["goal_rate"])] +
                    [cell for q in (2, 3) for cell in (goal_cell(qd[q]), pct(qd[q]["save_rate"]), qd[q]["reinforce"]["status"])] +
                    [pct(qd[4]["goal_rate"])])
    out.append(md_table(["참여자", "1쿼터 골 성공률(무관)", "2쿼터 골 수 (골 성공률)", "2쿼터 선방률", "2쿼터 구분",
                         "3쿼터 골 수 (골 성공률)", "3쿼터 선방률", "3쿼터 구분", "4쿼터 골 성공률(무관)"], rows))
    out.append("**골키퍼를 파고든 경우** (읽는 골키퍼의 쿼터에서 골 성공률이 50%보다 뚜렷이 높음):\n")
    if group["exploited"]:
        for pid, q, goals, m, p in group["exploited"]:
            out.append("- 참여자 %s, %d쿼터: 골 %d/%d (%s), %s" % (pid, q, goals, m, pct(goals / m), pvalue(p)))
    else:
        out.append("- 없음")
    out.append("")
    out.append("참여자 수 × 2개 쿼터를 한꺼번에 보므로, 아무도 파고들지 않았어도 한 건쯤은 우연히 표시될 수 있다(p값을 같이 볼 것). "
               "%d판 중 %d골 이상(p<.01)이면 우연으로 보기 어렵다.\n" % (n, crit_strict))

    matrix("표 2-3. 골키퍼 쪽 기록: P1·P2·P3 적중률",
           [(name, lambda e, name=name: mark(e, name)) for name in LOGGED],
           "게임 중에 최근 %d판으로 예측한 기록이다. 골키퍼가 그때그때 얼마나 읽을 수 있었는지를 보여 준다. "
           "쿼터 초반에는 앞 쿼터의 기록으로 예측하므로, 버릇이 바뀐 직후에는 주 지표보다 낮게 나온다." % PREDICTOR_WINDOW)
    matrix("표 2-4. 보조 예측기: N2와 더 긴 K4·K5", [(name, lambda e, name=name: mark(e, name)) for name in ("N2", "K4", "K5")],
           "주 지표가 내려갔는데 더 긴 예측기의 적중률이 그대로거나 올라가면 '덜 읽히게 된 것'이 아니라 '버릇이 더 긴 패턴으로 옮겨 간 것'일 수 있다.")
    matrix("표 2-5. 버릇 지표: 쏠림과 번갈아 차기", [("왼쪽으로 찬 비율", lambda e: pct(e["left"])),
                                          ("직전과 반대로 찬 비율", lambda e: pct(e["alt"]))])
    matrix("표 2-6. 버릇 지표: 직전 판의 결과에 따른 선택", [("골 뒤 같은 쪽", lambda e: pct(e["win_stay"])),
                                               ("선방 뒤 반대쪽", lambda e: pct(e["lose_shift"]))])

    out.append("## 3. 전제 확인: 1쿼터에 읽히는 버릇이 있었나\n")
    out.append("1쿼터는 골키퍼가 선택과 무관하게 움직였으므로, 여기서의 값이 '배우기 전의 버릇'이다. "
               "'순서 섞기'는 같은 수열의 순서를 1,000번 섞어 적중률을 다시 잰 것이다. 섞어도 한쪽으로 쏠린 정도는 남으므로, "
               "실제 값이 섞은 것보다 높으면(p가 작으면) 순서 자체에 버릇이 있다는 뜻이다.\n")
    out.append("### 표 3-1. 참여자별 결과\n")
    rows = []
    for r in results:
        q1 = r["quarters"].get(1)
        if not q1:
            continue
        for name in PREMISE:
            k, m = q1["hit"][name]
            sh = r["q1_shuffle"][name] if r["q1_shuffle"] else None
            rows.append([r["pid"] if name == PREMISE[0] else "", "%s (%s)" % (name, PREDICTOR_DESC[name]),
                         "%s (%d/%d)" % (pct(k / m, 1), k, m), pvalue(q1["p_gt"][name]),
                         pct(sh["null_mean"], 1) if sh else "–", pct(sh["null_95"], 1) if sh else "–",
                         pvalue(sh["p"]) if sh else "–"])
    out.append(md_table(["참여자", "예측기", "1쿼터 적중률", "이항 검정(50%보다 높은가)", "섞었을 때 평균", "섞었을 때 상위 5% 경계", "순서 섞기 검정"], rows))
    rows = []
    for r in results:
        q1 = r["quarters"].get(1)
        if q1:
            lz = q1["lz"]
            rows.append([r["pid"], "%.2f" % lz["norm"], "%.2f ~ %.2f" % (lz["ref_lo"], lz["ref_hi"]), lz_where(q1)])
    out.append("1쿼터의 LZ 압축률. 난수 수열의 95% 범위보다 낮으면 무작위보다 규칙적인 수열이다.\n")
    out.append(md_table(["참여자", "LZ 압축률(무작위=1)", "같은 길이 난수 수열의 95% 범위", "위치"], rows))

    pooled = group["q1_pooled"]
    out.append("### 표 3-2. 전체 참여자를 합친 결과\n")
    if pooled["tests"]:
        out.append("참여자 %d명의 1쿼터를 합쳐서 같은 검정을 한 것이다. 이항 검정은 모든 참여자의 적중 수와 판수를 더해서 하고, "
                   "순서 섞기는 사람마다 자기 수열을 따로 섞은 뒤 같은 회차끼리 합쳐서 '전체 적중률'의 분포를 만들어 실제 값과 견준다. "
                   "사람이 적어서 한 명의 강한 버릇이 전체 결과를 끌고 갈 수 있으므로 표 3-1과 같이 본다.\n" % pooled["n_people"])
        rows = []
        for name in PREMISE:
            t = pooled["tests"][name]
            sh = t["shuffle"]
            rows.append(["%s (%s)" % (name, PREDICTOR_DESC[name]), "%s (%d/%d)" % (pct(t["rate"], 1), t["k"], t["n"]),
                         "%s ~ %s" % (pct(t["ci"][0], 1), pct(t["ci"][1], 1)), pvalue(t["p_gt"]),
                         pct(sh["null_mean"], 1) if sh else "–", pct(sh["null_95"], 1) if sh else "–",
                         pvalue(sh["p"]) if sh else "–"])
        out.append(md_table(["예측기", "전체 적중률", "95% 신뢰구간", "이항 검정(50%보다 높은가)", "섞었을 때 평균", "섞었을 때 상위 5% 경계",
                             "순서 섞기 검정"], rows))
        lz = pooled.get("lz")
        if lz and lz["p_lt"] is not None:
            out.append("LZ 압축률의 참여자 평균은 %.2f이다. 난수 수열을 %d개씩 뽑아 평균 냈을 때의 95%% 범위는 %.2f ~ %.2f이고, "
                       "평균이 이만큼 낮게 나올 확률은 %s이다.\n" % (lz["mean"], lz["n_people"], lz["null_lo"], lz["null_hi"],
                                                        pvalue(lz["p_lt"])))
    else:
        out.append("1쿼터 기록이 있는 참여자가 없다.\n")

    out.append("### 표 3-3. 1쿼터의 버릇 종류\n")
    rows = []
    for r in results:
        q1 = r["quarters"].get(1)
        if q1:
            hist = q1["run_hist"]
            rows.append([r["pid"], pct(q1["left"]), pct(q1["alt"]), "%.2f (%d)" % (q1["mean_run"], q1["max_run"]),
                         " · ".join("%d" % round(100 * h) for h in hist), pct(q1["win_stay"]), pct(q1["lose_shift"])])
    out.append("무작위라면 왼쪽 비율과 반대로 찬 비율은 50%, 이어 찬 길이의 평균은 2, 길이 분포는 50 · 25 · 13 · 6 · 3 · 3(%)에 가깝다.\n")
    out.append(md_table(["참여자", "왼쪽 비율", "직전과 반대로 찬 비율", "이어 찬 길이 평균(최장)", "이어 찬 길이 분포(%): 1 · 2 · 3 · 4 · 5 · 6 이상",
                         "골 뒤 같은 쪽", "선방 뒤 반대쪽"], rows))

    out.append("## 4. 쿼터 비교\n")
    out.append("차이는 뒤 쿼터에서 앞 쿼터를 뺀 값이다. 1→2, 1→3은 강화의 효과, 3→4는 수반성을 껐을 때 되돌아가는지를 본다. "
               "적중률은 음수면 덜 읽히게 된 것이고, LZ 압축률은 양수면 덜 읽히게 된 것이다.\n")
    out.append("### 표 4-1. 주 지표: N1·N3 적중률의 변화\n")
    out.append("대괄호는 95% 신뢰구간, p는 두 비율의 차이 검정이다.\n")
    rows = []
    for r in full:
        by = {(c["measure"], c["a"], c["b"]): c for c in r["comparisons"]}
        for i, name in enumerate(MAIN):
            rows.append([r["pid"] if i == 0 else "", name] + [diff_cell(by[(name, a, b)]) for a, b in pairs])
    out.append(md_table(["참여자", "지표", "1→2쿼터", "1→3쿼터", "3→4쿼터", "1→4쿼터"], rows))
    out.append("### 표 4-2. 주 지표: LZ 압축률의 변화\n")
    out.append("LZ에는 정확한 검정이 없어서 어림으로 본다. 같은 길이의 난수 수열 둘 사이에서도 차이가 %s까지는 흔히 나므로(95%% 범위), "
               "그보다 큰 차이만 '뚜렷한 변화'로 적었다. 쿼터 값의 \\*는 난수 수열의 95%% 범위를 벗어났다는 뜻이다.\n"
               % ("±%.2f" % lz_limit if lz_limit is not None else "어느 정도"))
    rows = []
    for r in full:
        rows.append([r["pid"]] + [lz_mark(r["quarters"][q]) for q in quarters] + [lz_diff_cell(lz_change(r, a, b)) for a, b in pairs])
    out.append(md_table(["참여자", "1쿼터", "2쿼터", "3쿼터", "4쿼터", "1→2쿼터", "1→3쿼터", "3→4쿼터", "1→4쿼터"], rows))
    out.append("### 표 4-3. 보조: 골키퍼 쪽 기록(P1·P3)과 더 긴 예측기(K5)의 변화\n")
    rows = []
    for r in full:
        by = {(c["measure"], c["a"], c["b"]): c for c in r["comparisons"]}
        for i, name in enumerate(COMPARE_EXTRA):
            rows.append([r["pid"] if i == 0 else "", name] + [diff_cell(by[(name, a, b)]) for a, b in pairs])
    out.append(md_table(["참여자", "지표", "1→2쿼터", "1→3쿼터", "3→4쿼터", "1→4쿼터"], rows))

    out.append("## 5. 참여자 전체 (보조)\n")
    if group["n"] >= 2:
        out.append("참여자가 %d명이라 집단 통계는 참고만 한다. 부호 뒤집기 검정에서 나올 수 있는 가장 작은 p는 %s이다%s. "
                   "1쿼터 전제 확인을 전체로 합친 결과는 표 3-2에 있다.\n"
                   % (group["n"], pvalue(2 / (1 << group["n"])),
                      " (이보다 작아질 수 없으므로 5% 수준의 판정은 처음부터 불가능하다)" if 2 / (1 << group["n"]) > 0.05 else ""))
        rows = []
        paired = {(t["measure"], t["a"], t["b"]): t for t in group["paired"]}
        shown = (("N1", "N1 적중률 (주 지표)"), ("N3", "N3 적중률 (주 지표)"), ("LZ", "LZ 압축률 (주 지표)"),
                 ("골 성공률", "골 성공률 (받은 강화)"), ("번갈아 차기", "직전과 반대로 찬 비율"), ("P1", "P1 적중률"),
                 ("P3", "P3 적중률"), ("K5", "K5 적중률"))
        for name, label in shown:
            means = group["means"][name]
            is_lz = name == "LZ"
            row = [label] + [("%.2f" % means[q]["mean"]) if is_lz else pct(means[q]["mean"], 1) for q in quarters]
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
                     " → ".join(pct(hit_rate(r, q, "N1")) for q in quarters),
                     " → ".join(pct(hit_rate(r, q, "N3")) for q in quarters),
                     " → ".join(pct(qd[q]["goal_rate"]) for q in quarters)])
    out.append(md_table(["참여자", "어떻게 찼나요?", "골키퍼가 중간에 달라졌다고 느꼈나요?", "읽는다고 느낀 정도(1~7)",
                         "직전과 반대로 찬 비율 (1→4쿼터)", "N1 적중률 (1→4쿼터)", "N3 적중률 (1→4쿼터)", "골 성공률 (1→4쿼터)"], rows))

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
        text = exploit_text(r)
        if text:
            out.append("- 골키퍼를 파고든 경우: %s" % text)
        if r.get("notes"):
            out.append("- 자동 판정(참고용):")
            out.extend("  - %s" % note for note in r["notes"])
        out.append("- 기록 검증: %s\n" % integrity_text(r))
        rows, qs = table_rows(r)
        rows = [["골키퍼"] + [QUARTER_KEEPER.get(q, "") for q in qs]] + rows
        out.append(md_table(["쿼터별 지표"] + ["%d쿼터 %s" % (q, QUARTER_NAMES.get(q, "")) for q in qs], rows))
    return "\n".join(out)
