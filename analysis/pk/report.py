"""표와 글로 된 출력: 전체 요약 표, 쿼터별 기록 표(학습 일지용), 블록 표, 쿼터 비교 표, 전제 확인 표, report.md.

지표의 역할은 analysis.py의 설명과 같다: 주 지표(N1·N3 적중률, LZ 압축률과 셋을 함께 본 '읽힘' 판정),
받은 강화(골 성공률), 수반성의 강도(골키퍼가 읽고 뛴 판의 비율과 그 판의 선방률), 골키퍼 쪽 기록(P1·P2·P3),
보조(N2, K4, K5, 버릇 지표), 자료를 본 뒤에 만든 보조 지표(기억이 짧은 예측기, N3의 2→3쿼터 비교).
그림(figures.py)과 달리 추가 패키지 없이 돌아간다.
"""

import csv
import datetime
import os
import unicodedata

from .analysis import (ALPHA, COMPARE_PAIRS, HIT_NAMES, LEVEL_TEXT, LOGGED, MAIN, POSTHOC_PAIRS, PREMISE,
                       QUARTER_KEEPER, QUARTER_NAMES, contingency_baseline, hit_rate, lz_change)
from .engine import BLOCK_SIZE, PREDICTOR_WINDOW, TRIALS_PER_QUARTER
from .metrics import SHORT_WINDOWS, binom_test, critical_count, detectable_difference, family_thresholds

SOURCE_NAMES = {"csv": "시트 기록", "code": "결과 코드에서 복원", "sim": "가짜 키커"}
ALL_HITS = HIT_NAMES                                   # N1, N2, N3, P1, P2, P3, K4, K5
OTHER_HITS = tuple(n for n in HIT_NAMES if n not in MAIN)
ROLE = {"N1": "주 지표", "N3": "주 지표", "LZ": "주 지표", "P1": "골키퍼 쪽 기록", "P2": "골키퍼 쪽 기록",
        "P3": "골키퍼 쪽 기록", "N2": "보조", "K4": "보조", "K5": "보조"}
COMPARE_EXTRA = ("P1", "P3", "K5")                     # 쿼터 비교 표에 보조로 보여 주는 것
PREDICTOR_DESC = {"N1": "직전 1번", "N2": "직전 2번", "N3": "직전 3번+결과", "K4": "직전 4번", "K5": "직전 5번"}
TABLE_RULES = (4, 6, 9, 11, 16)                        # 참여자별 표에서 위에 가는 선을 넣는 행(묶음의 경계)
FAMILY_LABEL = "종합(N1·N3·LZ)"                         # 세 주 지표를 함께 본 판정
POSTHOC_LABEL = "자료를 본 뒤에 만든 보조 지표"                # 분석 계획에 처음부터 있지 않았던 것(2026-12-06에 더함)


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


def read_cell(entry, reasons=False):
    """세 주 지표를 함께 본 '읽힘' 판정과 종합 p. reasons=True면 근거가 된 지표 이름도 적는다."""
    p = pvalue(entry["read_test"]["p"])
    if not entry["readable"]:
        return "읽히지 않음 (%s)" % p
    return "읽힘%s (%s)" % (": " + "·".join(entry["readable"]) if reasons else "", p)


def contingency_cells(entry):
    """수반성의 강도 세 칸: 읽고 뛴 판(비율), 읽고 뛴 판의 선방률, 찍은 판의 선방률. 선택과 무관한 쿼터는 줄표.

    읽고 뛴 판의 선방률이 50%와 다르면(양측 이항 검정 p<.05) 별표.
    """
    c = entry["contingency"]
    if not c["applies"]:
        return ("–", "–", "–")
    read = "%d / %d (%s)" % (c["n_read"], c["n"], pct(c["read_rate"]))
    saved = "–" if not c["n_read"] else "%s%s (%d/%d)" % (pct(c["save_rate_read"]), "*" if c["p_two"] < ALPHA else "",
                                                          c["saves_read"], c["n_read"])
    guess = "–" if not c["n_guess"] else "%s (%d/%d)" % (pct(c["save_rate_guess"]), c["saves_guess"], c["n_guess"])
    return read, saved, guess


def levels_text(result):
    """읽는 골키퍼의 쿼터마다 골키퍼가 어느 문맥으로 뛰었는지(판수와 그 가운데 선방). 없으면 빈 글."""
    parts = []
    for q, e in sorted(result["quarters"].items()):
        c = e["contingency"]
        if c["applies"]:
            parts.append("%d쿼터 — %s" % (q, ", ".join("%s %d판(선방 %d)" % (LEVEL_TEXT.get(lvl, lvl), m, s)
                                                      for lvl, m, s in c["levels"])))
    return " / ".join(parts)


def table_rows(result):
    """쿼터별 지표 표의 행. (행 목록, 쿼터 목록).

    묶음: 주 지표 3행과 종합 판정, 받은 강화 2행, 수반성의 강도 3행, 다른 예측기 2행, 버릇 지표.
    """
    qd = result["quarters"]
    quarters = sorted(qd)

    def row(label, fn):
        return [label] + [fn(qd[q]) for q in quarters]

    rows = [
        row("N1 적중률 (직전 1번)", lambda e: mark(e, "N1")),
        row("N3 적중률 (직전 3번+결과)", lambda e: mark(e, "N3")),
        row("LZ 압축률 (무작위=1)", lz_mark),
        row("세 지표 종합 판정 (종합 p)", read_cell),
        row("받은 강화: 골 수 (골 성공률)", goal_cell),
        row("골키퍼 선방률 · 구분", status_cell),
        row("수반성의 강도: 읽고 뛴 판 (비율)", lambda e: contingency_cells(e)[0]),
        row("읽고 뛴 판의 선방률", lambda e: contingency_cells(e)[1]),
        row("찍은 판의 선방률", lambda e: contingency_cells(e)[2]),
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
    family = "세 지표 종합 %s" % pvalue(q1["read_test"]["p"])
    if sh and sh.get("family"):
        family += " (순서 섞기 기준 %s)" % pvalue(sh["family"]["p"])
    parts.append(family)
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


def device_text(meta):
    """세션 기록의 기기 정보를 짧은 글로(없으면 빈 글). 예: '아이폰 · 카톡 안, 화면 390×844', '컴퓨터(Mac) · Chrome, 화면 1470×956'."""
    ua = str(meta.get("ua") or "")
    if not ua:
        return ""
    if "iPad" in ua:
        kind = "아이패드"
    elif "iPhone" in ua:
        kind = "아이폰"
    elif "Android" in ua:
        kind = "안드로이드 폰" if "Mobile" in ua else "안드로이드 태블릿"
    elif "Macintosh" in ua:
        # 아이패드의 사파리는 Mac처럼 자신을 밝히기도 해서, Mac용 크롬·엣지·파이어폭스가 아니면 둘 다 적는다
        kind = "컴퓨터(Mac)" if any(b in ua for b in ("Chrome/", "Firefox/", "Edg/")) else "Mac 또는 아이패드"
    elif "Windows" in ua:
        kind = "컴퓨터(Windows)"
    elif "Linux" in ua or "CrOS" in ua:
        kind = "컴퓨터(그 밖)"
    else:
        kind = "알 수 없는 기기"
    inapp = str(meta.get("inapp") or "")
    if inapp == "kakaotalk":
        browser = "카톡 안"
    elif inapp:
        browser = "%s 안" % inapp
    elif "SamsungBrowser/" in ua:
        browser = "삼성 인터넷"
    elif "Edg/" in ua or "EdgA/" in ua or "EdgiOS/" in ua:
        browser = "Edge"
    elif "CriOS/" in ua or "Chrome/" in ua:
        browser = "Chrome"
    elif "FxiOS/" in ua or "Firefox/" in ua:
        browser = "Firefox"
    elif "Safari/" in ua:
        browser = "Safari"
    else:
        browser = "브라우저 모름"
    text = "%s · %s" % (kind, browser)
    try:
        w, h = int(float(meta.get("screen_w"))), int(float(meta.get("screen_h")))
        if w and h:
            text += ", 화면 %d×%d" % (w, h)
    except (TypeError, ValueError):
        pass
    return text


def _minutes(ms):
    sec = int(round(ms / 1000.0))
    return "%d분 %02d초" % (sec // 60, sec % 60)


def _iso_ms(text):
    try:
        t = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.timestamp() * 1000


def progress_text(result):
    """진행 기록: 기기, 걸린 시간, 멈춘 횟수, 이어 한 횟수(세션 기록이 없으면 빈 글)."""
    meta, timing = result["meta"], result.get("timing")
    parts = []
    device = device_text(meta)
    if device:
        parts.append("기기: %s" % device)
    start, end = _iso_ms(meta.get("started_at") or ""), _iso_ms(meta.get("ended_at") or "")
    spans = []
    if start is not None and end is not None and end > start:
        spans.append("동의하고 시작한 때부터 마지막 선택까지 %s" % _minutes(end - start))
    if timing:
        spans.append("첫 판부터 마지막 판까지 %s" % _minutes(timing["play_ms"]))
    if spans:
        parts.append("걸린 시간: " + ", ".join(spans))
    counts = []
    if str(meta.get("n_away", "")).strip() != "":
        counts.append("멈춤 %s번" % _int_text(meta["n_away"]))
    if str(meta.get("resumed", "")).strip() != "":
        counts.append("이어 하기 %s번" % _int_text(meta["resumed"]))
    if counts:
        parts.append(", ".join(counts))
    return " · ".join(parts)


def session_time_cells(result):
    """요약 CSV의 진행 칸: 기기, 동의~마지막 선택(분), 첫 판~마지막 판(분), 멈춘 횟수, 이어 한 횟수."""
    meta, timing = result["meta"], result.get("timing")
    start, end = _iso_ms(meta.get("started_at") or ""), _iso_ms(meta.get("ended_at") or "")
    whole = round((end - start) / 60000.0, 1) if start is not None and end is not None and end > start else ""
    play = round(timing["play_ms"] / 60000.0, 1) if timing else ""
    away = _int_text(meta["n_away"]) if str(meta.get("n_away", "")).strip() != "" else ""
    resumed = _int_text(meta["resumed"]) if str(meta.get("resumed", "")).strip() != "" else ""
    return [device_text(meta), whole, play, away, resumed]


def _int_text(value):
    try:
        return "%d" % int(float(value))
    except (TypeError, ValueError):
        return str(value)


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
    header += ["읽힘 종합 p %d쿼터" % q for q in quarters]
    header += ["골 성공률(%%) %d쿼터" % q for q in quarters]
    header += ["강화 구분 2쿼터", "강화 구분 3쿼터", "골키퍼를 파고든 쿼터"]
    for q in (2, 3):
        header += ["읽고 뛴 판 비율(%%) %d쿼터" % q, "읽고 뛴 판의 선방률(%%) %d쿼터" % q]
    for name in OTHER_HITS:
        header += ["%s 적중률(%%) %d쿼터" % (name, q) for q in quarters]
    header += ["왼쪽 비율(%%) %d쿼터" % q for q in quarters]
    header += ["반대로 찬 비율(%%) %d쿼터" % q for q in quarters]
    header += ["골 뒤 같은 쪽(%%) %d쿼터" % q for q in quarters]
    header += ["선방 뒤 반대쪽(%%) %d쿼터" % q for q in quarters]
    for name in PREMISE:
        header += ["1쿼터 %s 이항 p" % name, "1쿼터 %s 순서 섞기 p" % name]
    header += ["1쿼터 LZ와 난수 범위", "1쿼터 종합 p(순서 섞기 기준)", "어떻게 찼나", "골키퍼가 달라졌다고 느꼈나", "언제 어떻게",
               "읽는다고 느낀 정도(1~7)", "자동 판정(참고용)", "기록 검증",
               "기기", "동의~마지막 선택(분)", "첫 판~마지막 판(분)", "멈춘 횟수", "이어 한 횟수"]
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
        row += per_q(lambda e: round(e["read_test"]["p"], 4))
        row += per_q(lambda e: num(e["goal_rate"]))
        row += [qd[q]["reinforce"]["status"] if q in qd else "" for q in (2, 3)]
        row.append(" ".join("%d쿼터" % q for q, e in sorted(qd.items()) if e["exploited"]))
        for q in (2, 3):
            c = qd[q]["contingency"] if q in qd else {"applies": False}
            row += [num(c["read_rate"]), num(c["save_rate_read"])] if c["applies"] else ["", ""]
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
        sh_family = (r["q1_shuffle"] or {}).get("family")
        row += [lz_where(qd[1]) if 1 in qd else "", round(sh_family["p"], 4) if sh_family else "",
                meta.get("q_how", ""), meta.get("q_changed", ""),
                meta.get("q_changed_detail", ""), meta.get("q_read", ""), r.get("note", ""), integrity_text(r)]
        row += session_time_cells(r)
        rows.append(row)
    return header, rows


def quarter_table(results):
    """쿼터별 기록 표(학습 일지용): 참여자×쿼터가 한 줄."""
    header = ["참여자", "쿼터", "단계", "골키퍼", "판수", "골", "골 성공률(%)", "선방", "선방률(%)", "강화 구분",
              "골 성공률이 50%보다 높은가(단측 p)"]
    header += ["%s 적중률(%%)" % name for name in ALL_HITS]
    header += ["LZ 조각 수", "LZ 압축률(무작위=1)", "난수 범위 하한", "난수 범위 상한", "주 지표로 읽히는가",
               "읽힘 종합 p", "가장 강한 지표", "N1만 볼 때 p", "N3만 볼 때 p", "LZ만 볼 때 p",
               "읽고 뛴 판수", "읽고 뛴 판 비율(%)", "읽고 뛴 판의 선방", "읽고 뛴 판의 선방률(%)",
               "읽고 뛴 판의 선방률이 50%보다 높은가(단측 p)", "찍은 판수", "찍은 판의 선방", "찍은 판의 선방률(%)",
               "골키퍼가 쓴 문맥별 판수(선방)",
               "왼쪽 비율(%)", "직전과 반대로 찬 비율(%)", "이어 찬 길이 평균", "이어 찬 길이 최장", "골 뒤 같은 쪽(%)",
               "선방 뒤 반대쪽(%)", "터치 시간 중앙값(ms)", "화면 이탈 판수"]
    for w in SHORT_WINDOWS:
        header += ["짧은 기억 예측기(최근 %d판) 적중률(%%) [%s]" % (w, POSTHOC_LABEL),
                   "짧은 기억 예측기(최근 %d판) 난수보다 높은가(단측 p) [%s]" % (w, POSTHOC_LABEL)]
    rows = []
    for r in results:
        for q, e in sorted(r["quarters"].items()):
            row = [r["pid"], q, QUARTER_NAMES.get(q, ""), QUARTER_KEEPER.get(q, ""), e["n"], e["goals"],
                   num(e["goal_rate"]), e["n"] - e["goals"], num(e["save_rate"]), e["reinforce"]["status"],
                   round(e["reinforce"]["p_gt"], 4)]
            row += [num(e["hit"][name][0] / e["hit"][name][1]) for name in ALL_HITS]
            row += [e["lz"]["c"], round(e["lz"]["norm"], 3), round(e["lz"]["ref_lo"], 3), round(e["lz"]["ref_hi"], 3),
                    "읽힘(%s)" % "·".join(e["readable"]) if e["readable"] else "읽히지 않음"]
            t, c = e["read_test"], e["contingency"]
            row += [round(t["p"], 4), t["strongest"]] + [round(t["each"][name], 4) for name in ("N1", "N3", "LZ")]
            if c["applies"]:
                row += [c["n_read"], num(c["read_rate"]), c["saves_read"], num(c["save_rate_read"]),
                        "" if not c["n_read"] else round(c["p_read"], 4), c["n_guess"], c["saves_guess"],
                        num(c["save_rate_guess"]),
                        ", ".join("%s %d(%d)" % (LEVEL_TEXT.get(lvl, lvl), m, s) for lvl, m, s in c["levels"])]
            else:
                row += [""] * 9
            row += [num(e["left"]), num(e["alt"]), round(e["mean_run"], 2), e["max_run"], num(e["win_stay"]),
                    num(e["lose_shift"]), "" if e["rt_median"] is None else int(e["rt_median"]), e["away"]]
            for w in SHORT_WINDOWS:
                t = e["short_memory"][w]
                row += [num(t["rate"]), round(t["p"], 4)] if t["counted"] else ["", ""]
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
        for c in r.get("posthoc", []):
            rows.append([r["pid"], c["measure"], POSTHOC_LABEL, "%d쿼터→%d쿼터" % (c["a"], c["b"]), "%(차이는 %p)",
                         num(c["rate_a"]), num(c["rate_b"]), num(c["diff"]), num(c["lo"]), num(c["hi"]),
                         round(c["z"], 3), round(c["p"], 4), "", "예" if c["p"] < ALPHA else "아니오"])
    return header, rows


def premise_table(results, group):
    """1쿼터 전제 확인: 참여자별 결과와 전체 참여자를 합친 결과."""
    header = ["참여자", "지표", "적중 수", "판수", "값(적중률 % 또는 LZ)", "이항 검정 p(50%보다 높은가)", "섞었을 때 평균(%)",
              "섞었을 때 상위 5% 경계(%)", "순서 섞기 p", "난수 범위 하한(LZ)", "난수 범위 상한(LZ)", "난수보다 낮은가 p(LZ)",
              "종합 p(난수 수열 기준)", "종합 p(순서 섞기 기준)"]
    rows = []

    def p_or_blank(test):
        return round(test["p"], 4) if test else ""
    for r in results:
        q1 = r["quarters"].get(1)
        if not q1:
            continue
        for name in PREMISE:
            k, m = q1["hit"][name]
            sh = r["q1_shuffle"][name] if r["q1_shuffle"] else None
            rows.append([r["pid"], name, k, m, num(k / m), round(q1["p_gt"][name], 4),
                         num(sh["null_mean"]) if sh else "", num(sh["null_95"]) if sh else "",
                         round(sh["p"], 4) if sh else "", "", "", "", "", ""])
        lz = q1["lz"]
        shuffled = r["q1_shuffle"] or {}
        rows.append([r["pid"], "LZ", "", q1["n"], round(lz["norm"], 3), "", "", "", p_or_blank(shuffled.get("LZ")),
                     round(lz["ref_lo"], 3), round(lz["ref_hi"], 3), round(lz["pct"], 4), "", ""])
        rows.append([r["pid"], FAMILY_LABEL, "", q1["n"], "", "", "", "", "", "", "", "",
                     round(q1["read_test"]["p"], 4), p_or_blank(shuffled.get("family"))])
    pooled = group["q1_pooled"]
    label = "전체(%d명 합침)" % pooled["n_people"]
    for name in PREMISE:
        t = pooled["tests"].get(name)
        if not t:
            continue
        sh = t["shuffle"]
        rows.append([label, name, t["k"], t["n"], num(t["rate"]), round(t["p_gt"], 4),
                     num(sh["null_mean"]) if sh else "", num(sh["null_95"]) if sh else "", round(sh["p"], 4) if sh else "",
                     "", "", "", "", ""])
    lz = pooled.get("lz")
    if lz:
        rows.append([label, "LZ(평균)", "", "", round(lz["mean"], 3), "", "", "", "",
                     "" if lz["null_lo"] is None else round(lz["null_lo"], 3),
                     "" if lz["null_hi"] is None else round(lz["null_hi"], 3),
                     "" if lz["p_lt"] is None else round(lz["p_lt"], 4), "", ""])
    family = pooled.get("family")
    if family and pooled["n_people"]:
        rows.append([label, FAMILY_LABEL, "", "", "", "", "", "", "", "", "", "",
                     p_or_blank(family["random"]), p_or_blank(family["shuffle"])])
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


def short_cell(entry):
    """기억이 짧은 예측기의 적중률(최근 10 · 20 · 30판). \\* = 난수 수열의 95% 범위의 위쪽 끝(위 2.5%)보다 높음."""
    parts = []
    for w in SHORT_WINDOWS:
        t = entry["short_memory"][w]
        if not t["counted"]:
            parts.append("–")
        else:
            parts.append("%.0f%s" % (100 * t["rate"], "\\*" if t["rate"] > t["ref_hi"] + 1e-12 else ""))
    return " · ".join(parts)


def save_block_cell(block):
    """한 블록의 선방률. \\* = 50%와 다름(양측 이항 검정 p<.05)."""
    saves = block["n"] - block["goals"]
    p = binom_test(saves, block["n"], alternative="two-sided")
    return "%s%s" % (pct(saves / block["n"]), "\\*" if p < ALPHA else "")


def baseline_text(n_per_quarter, n_sessions):
    """버릇 없이 차는 가짜 키커의 '수반성의 강도'를 한 문장으로(견줄 기준)."""
    base = contingency_baseline(n_per_quarter, n_sessions)
    parts = ["%d쿼터는 평균 %s(가운데 95%%: %s~%s)" % (q, pct(b["share_mean"]), pct(b["share_lo"]), pct(b["share_hi"]))
             for q, b in sorted(base["quarters"].items())]
    saves = ", ".join("%d쿼터 %s" % (q, pct(b["save_read"])) for q, b in sorted(base["quarters"].items()))
    return ("버릇 없이 반반으로 차는 가짜 키커 %d명을 같은 골키퍼와 붙여 보면, 기준을 우연히 넘는 문맥이 생겨서 %s의 판에서 골키퍼가 "
            "'읽고' 뛰었다. 다만 그 판의 선방률은 %s로, 찍은 판과 다르지 않았다." % (base["n_sessions"], ", ".join(parts), saves))


def build_report(results, dataset, group, inputs, figures=None, baseline_sessions=200, pilots=()):
    """report.md의 내용을 만든다. figures: {참여자 ID: 그림 파일 이름}.

    baseline_sessions는 '수반성의 강도'의 기준(버릇 없는 가짜 키커)을 만들 때 돌릴 세션 수.
    pilots는 시험 운영 기록의 분석 결과다. 참여자 표와 전체 통계에는 넣지 않고 맨 끝에 따로 적는다.
    """
    figures = figures or {}
    pilots = list(pilots)
    quarters = (1, 2, 3, 4)
    base = results or pilots                     # 참여자가 아직 없으면 '읽는 법'의 숫자는 시험 운영 기록의 판수로 적는다
    full = [r for r in base if all(q in r["quarters"] for q in quarters)]
    n = base[0]["n_per_quarter"] if base else 150
    crit = critical_count(n)
    lz_limit = lz_change(full[0], 1, 2)["limit"] if full else None
    null_size = next((e["read_test"]["n_ref"] for r in base for e in r["quarters"].values() if e["n"] == n), 0)
    lz_mean = next((e["lz"]["ref_mean"] for r in base for e in r["quarters"].values() if e["n"] == n), None)
    limits = family_thresholds(n, ALPHA, base[0].get("n_read_ref") if base else None)
    out = ["# 승부차기 실습 분석 결과\n"]
    out.append("- 만든 때: %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
    for label, paths in inputs:
        if paths:
            out.append("- %s: %s" % (label, ", ".join(os.path.basename(p) for p in paths)))
    out.append("- 분석한 참여자: %d명 (제외 %d건)%s\n"
               % (len(results), len(dataset.excluded),
                  ". 시험 운영 기록 %d건은 참여자 분석에 넣지 않고 8절에 따로 적었다" % len(pilots) if pilots else ""))

    out.append("## 읽는 법\n")
    out.append("- 적중률은 예측기가 그 판의 슛 방향을 미리 맞힌 비율이다. 50%면 전혀 읽히지 않은 것이고, 높을수록 선택에 읽히는 버릇이 있다는 뜻이다.")
    out.append("- **주 지표**는 N1·N3 적중률과 LZ 압축률이다. 쿼터 사이의 비교는 이 셋으로 한다. "
               "N1(직전 1번을 봄)과 N3(직전 3번과 직전 판의 골·선방을 봄)은 쿼터마다 빈 표에서 새로 배우는 예측기라서, "
               "값이 그 쿼터의 수열만으로 정해지고 골키퍼가 무엇이었는지와 상관없이 네 쿼터를 같은 잣대로 잴 수 있다. "
               "LZ 압축률은 수열이 얼마나 규칙적인지를 예측기 없이 재는 값이다. 같은 길이의 난수 수열 1,000개의 평균이 1이고, "
               "1보다 작을수록 규칙적이다(잘 압축된다).")
    edge = []
    if limits["hits"] is not None:
        edge.append("N1이나 N3이 %d판 이상(%s) 맞히거나" % (limits["hits"], pct(limits["hits"] / n, 1)))
    if limits["pieces"] is not None and lz_mean:
        edge.append("LZ 압축률이 %.2f 이하여야" % (limits["pieces"] / lz_mean))
    out.append("- **'읽힘' 판정**은 세 주 지표를 함께 보고 한다. 지표마다 따로 5%% 수준으로 판정하면 버릇 없이 차는 사람도 한 쿼터에 약 9%%가 "
               "'읽힘'으로 나오기 때문이다. 그래서 세 지표 가운데 가장 강한 것을, 같은 길이의 난수 수열 %s개에서 똑같이 뽑은 '가장 강한 것'과 견주어 "
               "**종합 p**를 내고, 종합 p<.05일 때만 '읽힘'으로 적는다. 이렇게 하면 버릇 없이 차는 사람이 한 쿼터에서 '읽힘'으로 나올 확률이 "
               "5%%를 넘지 않는다(적중 수와 LZ 값이 띄엄띄엄해서 5%%에 딱 맞지는 않고, 이 판수에서는 %s다). "
               "%s '읽힘' 옆에 적은 지표 이름은 그 쿼터에서 지표 하나만 봐도 뚜렷했던(단측 p<.05) 것들이다."
               % ("{:,}".format(null_size), pct(limits["rate"], 1),
                  ("%d판이면 대략 %s 한다(지표 하나만 볼 때의 경계인 %d판보다 조금 엄격하다)." % (n, " ".join(edge), crit)) if edge else ""))
    out.append("- **받은 강화**는 골 성공률(= 1 − 골키퍼 선방률)이다. '덜 읽히게 됐는가'를 재는 지표가 아니라, 그 쿼터에 실제로 받은 강화의 양으로 따로 본다. "
               "1·4쿼터의 골 수는 선택과 무관하게 미리 정해져 있다(1쿼터는 절반, 4쿼터는 3쿼터와 같은 수).")
    out.append("- **골키퍼를 파고든 경우**: 무작위로 차면 읽는 골키퍼를 상대로도 골이 50%% 들어간다. 그래서 2·3쿼터의 골 성공률이 50%%보다 뚜렷이 높으면"
               "(단측 이항 검정 p<.05. %d판이면 %d골 이상) '읽히지 않게' 찬 것을 넘어 '골키퍼 예상의 반대로' 찬 것으로 보고 이렇게 표시한다(구분: 파고듦). "
               "반대로 뚜렷이 낮으면 '읽힘', 어느 쪽도 아니면 '50%% 근처'다." % (n, crit))
    out.append("- **수반성의 강도**는 읽는 골키퍼의 쿼터(2·3쿼터)에서 골키퍼가 실제로 '읽고 뛴' 판의 비율과 그 판에서의 선방률이다. "
               "골키퍼는 두 쪽 횟수의 차이가 우연한 흔들림의 표준편차 한 개(√횟수) 이상인 문맥이 있을 때만 그 문맥으로 방향을 정하고(읽고 뛴 판), "
               "그런 문맥이 하나도 없으면 무작위로 뛴다(찍은 판). 찍은 판에서는 어떻게 차든 골 확률이 50%라서 결과가 선택과 무관하다. "
               "읽고 뛴 판에서는 결과가 '지난 선택에서 읽힌 대로 찼는가'에 달려 있다(읽힌 대로 차면 선방, 벗어나면 골). "
               "즉 읽고 뛴 판의 비율은 수반성이 걸려 있던 판의 비율이고, 그 판의 선방률은 골키퍼가 읽은 것이 실제로 맞은 비율이다.")
    out.append("  - 두 값은 함께 본다. %s 읽고 뛴 판의 선방률이 50%%보다 뚜렷이 높아야 '읽혀서 막혔다'고 할 수 있다. "
               "50%% 근처면 수반성은 걸려 있었지만 읽을 버릇이 없었던 것이고, 50%%보다 낮으면 읽은 것과 반대로 찬 것이다. "
               "읽고 뛴 판이 거의 없으면 그 버릇은 그 골키퍼가 볼 수 없는 종류여서 수반성이 사실상 걸리지 않은 것이다."
               % baseline_text(n, baseline_sessions))
    out.append("- P1·P2·P3은 게임 중에 골키퍼 쪽에서 기록한 예측기(직전 1번 / 직전 2번 / 직전 3번과 직전 판의 골·선방)이고, 최근 %d판만 세어 예측한다. "
               "2쿼터 골키퍼는 P1, 3쿼터 골키퍼는 P3이었으므로 그 쿼터의 P1·P3 적중률은 선방률과 같다. "
               "N2와 K4·K5(직전 4번 / 5번, 최근 %d판)는 보조 지표다." % (PREDICTOR_WINDOW, PREDICTOR_WINDOW))
    out.append("- \\* 표시는 그 값 하나만 봤을 때 50%와 다르다는 뜻이다(양측 이항 검정 p<.05). LZ의 \\*는 난수 수열의 95% 범위를 벗어났다는 뜻이다. "
               "\\*는 '읽힘' 판정(종합 p)과 다른 표시다. \\*가 붙어도 종합 p가 .05 이상이면 '읽힘'으로 적지 않는다. "
               "적중률이 50%보다 뚜렷이 '낮은' 것도 버릇이 없다는 뜻이 아니다. 예측기가 한 박자씩 늦게 따라가는 규칙적인 패턴(예: 왼왼오오 반복)에서 그렇게 나온다.")
    out.append("- 한 쿼터(%d판)에서는 적중률이 %s 이상이어야 50%%보다 높다고 볼 수 있고(단측 5%%), 두 쿼터의 적중률 차이는 약 %.0f%%p%s를 넘어야 우연과 구분된다. "
               "30판 블록은 버릇이 없어도 33~67%% 사이를 오르내리므로 흐름을 보는 용도로만 쓴다."
               % (n, pct(crit / n, 1), 100 * detectable_difference(n),
                  ", LZ 압축률 차이는 약 %.2f" % lz_limit if lz_limit is not None else ""))
    out.append("- 지표를 여러 개 한꺼번에 보기 때문에 우연히 \\*가 붙는 칸이 몇 개는 나올 수 있다(그래서 '읽힘'은 종합 p로 판정한다). "
               "종합 p도 참여자 수 × 4개 쿼터를 한꺼번에 보면 한두 칸은 우연히 .05 아래로 나올 수 있다. "
               "'자동 판정'은 정해 둔 규칙으로 기계적으로 낸 1차 판정이며 최종 해석은 사람이 한다.")
    out.append("- **%s**(표 4-4, 4-5): 실제 참여자의 기록을 본 뒤(2026-12-06)에 더한 것이다. 분석 계획에 처음부터 있던 지표가 아니고, "
               "무엇을 볼지 자료를 보고 정했으므로 우연히 뚜렷하게 나온 것을 골랐을 수 있다. 보조 근거로만 쓰고, 판정('읽힘', '덜 읽히게 됨')에는 "
               "쓰지 않는다.\n" % POSTHOC_LABEL)

    out.append("## 1. 자료 목록\n")
    rows = []
    for e in dataset.log:
        cross = "–" if e["cross_mismatch"] is None else ("일치" if not e["cross_mismatch"] else "%d판 다름" % len(e["cross_mismatch"]))
        rows.append([e["pid"], "있음" if e["in_sheet"] else "–", "있음" if e["in_code"] else "–",
                     SOURCE_NAMES.get(e["source"], "–"), e["n_trials"],
                     {True: "동의", False: "동의 안 함", None: "기록 없음"}[e["consent"]],
                     cross, "포함" if e["included"] else ("따로(시험 운영)" if e.get("pilot") else "제외"), e["reason"]])
    out.append(md_table(["참여자", "시트 기록", "결과 코드", "분석에 쓴 자료", "판수", "재동의", "시트↔코드 대조", "분석", "비고"], rows))
    for problem in dataset.problems:
        out.append("- 주의: %s" % problem)
    if dataset.pilot_missing:
        out.append("- 시험 운영으로 적어 둔 ID 가운데 이번 자료에 없는 것: %s" % ", ".join(dataset.pilot_missing))
    if dataset.problems or dataset.pilot_missing:
        out.append("")

    if results:
        _participant_sections(out, results, group, figures, n, baseline_sessions)
    else:
        out.append("## 2~7. 참여자 분석\n")
        out.append("분석할 참여자 기록이 아직 없다.\n")
    if pilots:
        _pilot_section(out, pilots, figures)
    return "\n".join(out)


def _person_block(out, r, figures, heading):
    """한 사람의 기록(학습 일지용): 자료, 질문 답변, 자동 판정, 쿼터별 지표 표."""
    out.append("### %s %s\n" % (heading, r["pid"]))
    qd = r["quarters"]
    out.append("- 자료: %s, %d판%s" % (SOURCE_NAMES.get(r["source"], r["source"]), sum(e["n"] for e in qd.values()),
                                   "" if r["complete"] else " (일부만 있음)"))
    if r["pid"] in figures:
        out.append("- 그림: %s" % figures[r["pid"]])
    ans = answers_text(r["meta"], limit=None)
    if ans:
        out.append("- 질문 답변 — %s" % ans)
    text = progress_text(r)
    if text:
        out.append("- 진행 — %s" % text)
    text = premise_text(r)
    if text:
        out.append("- %s" % text)
    text = exploit_text(r)
    if text:
        out.append("- 골키퍼를 파고든 경우: %s" % text)
    text = levels_text(r)
    if text:
        out.append("- 골키퍼가 쓴 문맥(수반성의 강도의 내역): %s" % text)
    if r.get("notes"):
        out.append("- 자동 판정(참고용):")
        out.extend("  - %s" % note for note in r["notes"])
    out.append("- 기록 검증: %s\n" % integrity_text(r))
    rows, qs = table_rows(r)
    rows = [["골키퍼"] + [QUARTER_KEEPER.get(q, "") for q in qs]] + rows
    out.append(md_table(["쿼터별 지표"] + ["%d쿼터 %s" % (q, QUARTER_NAMES.get(q, "")) for q in qs], rows))


def _save_block_table(out, full):
    """표 2-9: 읽는 골키퍼의 쿼터(2·3쿼터)를 30판 블록으로 나눈 선방률. 학습 곡선(분석 계획 2번)의 그 부분을 표로 옮긴 것."""
    quarters = (2, 3)
    if not full:
        return
    blocks = {(r["pid"], q): [b for b in r["blocks"] if b["q"] == q] for r in full for q in quarters}
    header = ["참여자"]
    for q in quarters:
        longest = max((blocks[(r["pid"], q)] for r in full), key=len)
        start = 1
        for b in longest:
            header.append("%d쿼터 %d~%d판" % (q, start, start + b["n"] - 1))
            start += b["n"]
        header.append("%d쿼터 전체" % q)
    rows = []
    for r in full:
        row = [r["pid"]]
        for q in quarters:
            cells = [save_block_cell(b) for b in blocks[(r["pid"], q)]]
            width = max(len(blocks[(x["pid"], q)]) for x in full)
            row += cells + ["–"] * (width - len(cells))
            row.append(pct(r["quarters"][q]["save_rate"]))
        rows.append(row)
    out.append("### 표 2-9. 읽는 골키퍼의 쿼터: %d판 블록별 선방률\n" % BLOCK_SIZE)
    out.append("2쿼터의 선방률은 P1 적중률, 3쿼터의 선방률은 P3 적중률과 같다(학습 곡선의 2·3쿼터 부분을 표로 옮긴 것). "
               "쿼터 전체의 선방률이 50%% 근처여도 블록마다 흐름이 다를 수 있다. 예를 들어 쿼터 초반에 많이 막힌 뒤 차는 방식을 바꾸면 "
               "첫 블록만 높고 뒤 블록은 낮게 나온다. %d판 블록은 버릇이 없어도 33~67%% 사이를 오르내린다. "
               "\\* = 그 블록의 선방률이 50%%와 다름(양측 이항 검정 p<.05).\n" % BLOCK_SIZE)
    out.append(md_table(header, rows))


def _posthoc_tables(out, full):
    """표 4-4, 4-5: 자료를 본 뒤에 만든 보조 지표. 분석 계획에 처음부터 있던 것이 아니다."""
    quarters = (1, 2, 3, 4)
    if not full:
        return
    out.append("### 표 4-4. %s: 기억이 짧은 예측기의 적중률\n" % POSTHOC_LABEL)
    ref = full[0]["quarters"][1]["short_memory"]
    refs = ", ".join("최근 %d판 %s" % (w, pct(ref[w]["ref_hi"], 1)) for w in SHORT_WINDOWS)
    out.append("주 지표(N1·N3)는 한 쿼터를 하나의 표로 세므로, 짧게 보면 규칙이 있는데 그 규칙을 자주 바꾸는 사람은 읽히지 않는 것처럼 나올 수 있다. "
               "그래서 최근 몇 판만 기억하는 예측기를 더했다. 이 예측기는 쿼터마다 빈 기억에서 시작하고, 최근 W판의 넘어감(앞 판 → 이번 판)만 기억한다. "
               "직전 판이 골이었는지 선방이었는지에 따라, 같은 결과 뒤에 '같은 쪽'과 '반대쪽' 가운데 더 많았던 쪽으로 찰 것이라고 예측한다"
               "(동률이면 0.5로 셈). 칸마다 W = %s판의 적중률(%%)이다. 같은 길이의 난수 수열(슛도 골도 반반) %s개에서는 평균이 %s이고, "
               "95%% 범위의 위쪽 끝은 %s이다. \\* = 그 위쪽 끝보다 높음(범위를 세 가지 보므로 지표 하나를 5%%로 볼 때보다 조금 엄격하게 잡았다).\n"
               % (" · ".join(str(w) for w in SHORT_WINDOWS), "{:,}".format(ref[SHORT_WINDOWS[0]]["n_ref"]),
                  pct(ref[SHORT_WINDOWS[0]]["ref_mean"], 1), refs))
    rows = [[r["pid"]] + [short_cell(r["quarters"][q]) for q in quarters] for r in full]
    out.append(md_table(["참여자"] + ["%d쿼터 (최근 %s판)" % (q, "·".join(str(w) for w in SHORT_WINDOWS)) for q in quarters],
                        rows))
    for name, a, b in POSTHOC_PAIRS:
        out.append("### 표 4-5. %s: %s 적중률의 %d→%d쿼터 변화\n" % (POSTHOC_LABEL, name, a, b))
        out.append("%d쿼터 골키퍼(P3)는 직전 결과까지 보므로, %d쿼터에 결과에 따른 버릇(%s)이 컸던 사람에게서 그 버릇이 줄었는지를 본다. "
                   "대괄호는 95%% 신뢰구간, p는 두 비율의 차이 검정이다. %d쿼터 값이 높았던 사람일수록 평균으로의 회귀(우연히 높게 나온 몫이 "
                   "다음 쿼터에 빠지는 것)만으로도 내려가는 몫이 있으므로, 내려간 크기를 모두 골키퍼의 효과로 볼 수는 없다.\n"
                   % (b, a, name, a))
        rows, down, up = [], 0, 0
        for r in full:
            c = next((c for c in r["posthoc"] if (c["measure"], c["a"], c["b"]) == (name, a, b)), None)
            if c is None:
                continue
            down += c["diff"] < 0
            up += c["diff"] > 0
            rows.append([r["pid"], pct(c["rate_a"]), pct(c["rate_b"]), diff_cell(c)])
        out.append(md_table(["참여자", "%d쿼터 %s" % (a, name), "%d쿼터 %s" % (b, name), "%d→%d쿼터" % (a, b)], rows))
        out.append("내려감 %d명, 올라감 %d명.\n" % (down, up))


def _pilot_section(out, pilots, figures):
    """시험 운영 기록: 참여자 표와 전체 통계에 넣지 않고 따로 적는다."""
    out.append("## 8. 시험 운영 기록 (참여자 분석에 넣지 않음)\n")
    out.append("이 실습을 만든 사람이 직접 해 본 기록이다. 골키퍼가 지난 선택에서 패턴을 읽는다는 것과 쿼터마다 골키퍼가 달라진다는 것을 "
               "알고 찼으므로 참여자의 결과로 볼 수 없다. 그래서 2~7절의 표와 전체 통계, CSV 표(summary.csv 등)에는 들어 있지 않고, "
               "절차와 기록이 제대로 돌아가는지 확인하는 용도로만 여기에 따로 적는다.\n")
    for r in pilots:
        short = r["n_per_quarter"] < TRIALS_PER_QUARTER
        if r.get("dev") or short:
            out.append("- %s: %s%s. 지표의 값에는 뜻을 두기 어렵다(기록이 제대로 남았는지만 본다)."
                       % (r["pid"], "개발 모드 기록" if r.get("dev") else "짧은 기록",
                          ", 쿼터당 %d판" % r["n_per_quarter"] if short else ""))
    out.append("")
    for r in pilots:
        _person_block(out, r, figures, "시험 운영")


def _participant_sections(out, results, group, figures, n, baseline_sessions):
    """2~7절: 참여자 분석. 시험 운영 기록은 여기에 들어오지 않는다."""
    quarters = (1, 2, 3, 4)
    pairs = ((1, 2), (1, 3), (3, 4), (1, 4))
    full = [r for r in results if all(q in r["quarters"] for q in quarters)]
    crit, crit_strict = critical_count(n), critical_count(n, 0.01)
    lz_limit = lz_change(full[0], 1, 2)["limit"] if full else None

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
    matrix("표 2-2. 세 주 지표를 함께 본 '읽힘' 판정", [("판정", lambda e: read_cell(e, reasons=True))],
           "괄호 안은 종합 p(세 지표 가운데 가장 강한 것을 난수 수열의 '가장 강한 것'과 견준 값)이다. p<.05면 '읽힘'이고, "
           "쌍점 뒤는 지표 하나만 봐도 뚜렷했던 지표다.")

    out.append("### 표 2-3. 실제로 받은 강화의 양: 골 성공률(= 1 − 골키퍼 선방률)\n")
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

    out.append("### 표 2-4. 수반성의 강도: 골키퍼가 읽고 뛴 판의 비율과 그 판의 선방률\n")
    out.append("골키퍼가 기준에 드는 문맥으로 방향을 정한 판이 '읽고 뛴 판', 그런 문맥이 없어 무작위로 뛴 판이 '찍은 판'이다. "
               "찍은 판의 결과는 선택과 무관하다(선방률 50%% 근처). \\* = 읽고 뛴 판의 선방률이 50%%와 다름(양측 이항 검정 p<.05). "
               "%s\n" % baseline_text(n, baseline_sessions))
    rows = []
    for r in full:
        rows.append([r["pid"]] + [cell for q in (2, 3) for cell in contingency_cells(r["quarters"][q])])
    out.append(md_table(["참여자", "2쿼터(P1) 읽고 뛴 판 (비율)", "2쿼터 읽고 뛴 판의 선방률", "2쿼터 찍은 판의 선방률",
                         "3쿼터(P3) 읽고 뛴 판 (비율)", "3쿼터 읽고 뛴 판의 선방률", "3쿼터 찍은 판의 선방률"], rows))

    matrix("표 2-5. 골키퍼 쪽 기록: P1·P2·P3 적중률",
           [(name, lambda e, name=name: mark(e, name)) for name in LOGGED],
           "게임 중에 최근 %d판으로 예측한 기록이다. 골키퍼가 그때그때 얼마나 읽을 수 있었는지를 보여 준다. "
           "쿼터 초반에는 앞 쿼터의 기록으로 예측하므로, 버릇이 바뀐 직후에는 주 지표보다 낮게 나온다." % PREDICTOR_WINDOW)
    matrix("표 2-6. 보조 예측기: N2와 더 긴 K4·K5", [(name, lambda e, name=name: mark(e, name)) for name in ("N2", "K4", "K5")],
           "주 지표가 내려갔는데 더 긴 예측기의 적중률이 그대로거나 올라가면 '덜 읽히게 된 것'이 아니라 '버릇이 더 긴 패턴으로 옮겨 간 것'일 수 있다.")
    matrix("표 2-7. 버릇 지표: 쏠림과 번갈아 차기", [("왼쪽으로 찬 비율", lambda e: pct(e["left"])),
                                          ("직전과 반대로 찬 비율", lambda e: pct(e["alt"]))])
    matrix("표 2-8. 버릇 지표: 직전 판의 결과에 따른 선택", [("골 뒤 같은 쪽", lambda e: pct(e["win_stay"])),
                                               ("선방 뒤 반대쪽", lambda e: pct(e["lose_shift"]))])
    _save_block_table(out, full)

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
            sh = (r["q1_shuffle"] or {}).get("LZ")
            rows.append([r["pid"], "%.2f" % lz["norm"], "%.2f ~ %.2f" % (lz["ref_lo"], lz["ref_hi"]), lz_where(q1),
                         pvalue(sh["p"]) if sh else "–"])
    out.append("1쿼터의 LZ 압축률. 난수 수열의 95% 범위보다 낮으면 무작위보다 규칙적인 수열이다. "
               "순서 섞기 검정은 같은 수열의 순서를 섞은 것보다 규칙적인지(조각 수가 적은지)를 본 것이다.\n")
    out.append(md_table(["참여자", "LZ 압축률(무작위=1)", "같은 길이 난수 수열의 95% 범위", "위치", "순서 섞기 검정"], rows))
    rows = []
    for r in results:
        q1 = r["quarters"].get(1)
        if q1:
            t = q1["read_test"]
            sh = (r["q1_shuffle"] or {}).get("family")
            if not q1["readable"]:
                kind = "읽히는 버릇이 뚜렷하지 않음"
            elif sh is None:
                kind = "읽힘"
            elif sh["p"] < ALPHA:
                kind = "읽힘: 순서에 버릇이 있음"
            else:
                kind = "읽힘: 순서보다는 한쪽 쏠림일 수 있음"
            rows.append([r["pid"], t["strongest"], pvalue(t["p"]), pvalue(sh["p"]) if sh else "–", kind])
    out.append("세 주 지표(N1·N3·LZ)를 함께 본 판정. '난수 수열 기준'은 반반으로 무작위로 찬 수열과 견준 것이라 한쪽 쏠림도 버릇으로 잡힌다"
               "(골키퍼도 쏠림을 읽는다). '순서 섞기 기준'은 그 사람의 좌우 비율은 그대로 두고 순서만 섞은 것과 견준 것이라 순서에 든 버릇만 본다. "
               "앞의 것은 뚜렷한데 뒤의 것이 뚜렷하지 않으면 버릇이 순서가 아니라 쏠림에 있다는 뜻이다.\n")
    out.append(md_table(["참여자", "가장 강한 지표", "종합 p (난수 수열 기준)", "종합 p (순서 섞기 기준)", "판정"], rows))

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
        family = pooled.get("family") or {}
        if family.get("random") or family.get("shuffle"):
            parts = []
            if family.get("random"):
                parts.append("난수 수열 기준 %s(가장 강한 지표 %s)" % (pvalue(family["random"]["p"]), family["random"]["strongest"]))
            if family.get("shuffle"):
                parts.append("순서 섞기 기준 %s(가장 강한 지표 %s)" % (pvalue(family["shuffle"]["p"]), family["shuffle"]["strongest"]))
            out.append("세 주 지표를 전체로 합쳐서 함께 본 종합 p는 %s이다. 사람마다 낸 값을 더한 뒤(적중 수와 LZ 조각 수) 가장 강한 것을 "
                       "같은 방식으로 합친 귀무 분포의 '가장 강한 것'과 견준 것이다.\n" % ", ".join(parts))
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
    _posthoc_tables(out, full)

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
        _person_block(out, r, figures, "참여자")
