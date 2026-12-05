"""보고서용 그림. matplotlib만 쓴다(화면 없이 파일로 저장).

    participant_page()   참여자별 한 장짜리 요약(학습 곡선, 쿼터별 주 지표와 받은 강화, 버릇 지표 표)
    group_figure()       참여자 전체를 한눈에 보는 보조 그림

색은 예측기가 보는 문맥마다 고정한다(직전 1번 = 파랑: P1과 N1, 직전 2번 = 주황: P2, 직전 3번+결과 = 청록:
P3와 N3, K4 노랑, K5 분홍). 참여자의 행동 자체를 나타내는 값(골 성공률, LZ, 이어 찬 길이)은 무채색으로 그린다.
글자는 모두 무채색이고 색은 표식에만 쓴다.
"""

import logging
import math

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt                      # noqa: E402
from matplotlib import font_manager                  # noqa: E402
from matplotlib.lines import Line2D                  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle   # noqa: E402

from .analysis import EXPLOITED, LOGGED, QUARTER_NAMES, hit_rate, verdict_text   # noqa: E402
from .engine import PREDICTOR_WINDOW                         # noqa: E402
from .report import (TABLE_RULES, answers_text, integrity_text, pct, premise_text, shorten,   # noqa: E402
                     table_rows, wrap)

SURFACE = "#ffffff"
INK = "#191919"
INK2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
NEUTRAL = "#666666"          # 참여자의 행동을 나타내는 선과 막대
BAND = "#f1f1f1"             # 우연 범위, 강조 띠
SERIES = {"P1": "#257de0", "P2": "#f47230", "P3": "#00b894", "K4": "#f2a600", "K5": "#ee7fac"}
SERIES.update({"N1": SERIES["P1"], "N3": SERIES["P3"]})     # 같은 문맥을 보는 예측기는 같은 색
SERIES_DESC = {"P1": "P1 (직전 1번)", "P2": "P2 (직전 2번)", "P3": "P3 (직전 3번+결과)",
               "K4": "K4 (직전 4번)", "K5": "K5 (직전 5번)"}
KEEPER_QUARTER = {"P1": 2, "P3": 3}      # 그 예측기가 골키퍼였던 쿼터
READING_QUARTERS = (2, 3)                # 골키퍼가 읽고 뛴 쿼터
QUARTER_HEAD = {1: "1쿼터 · 기저선", 2: "2쿼터 · 수반 강화", 3: "3쿼터 · 조형", 4: "4쿼터 · 비수반 강화"}
QUARTER_SUB = {1: "골키퍼: 선택과 무관", 2: "골키퍼: P1", 3: "골키퍼: P3", 4: "골키퍼: 선택과 무관"}
FONT_CANDIDATES = ["NanumGothic", "NanumBarunGothic", "Noto Sans CJK KR", "Noto Sans KR", "Malgun Gothic",
                   "Apple SD Gothic Neo", "AppleGothic", "WenQuanYi Zen Hei"]
DPI = 200
_font = None


def setup_fonts():
    """한글이 나오는 글꼴을 하나 고른다. 없으면 기본 글꼴을 쓰고 한 번만 알린다."""
    global _font
    if _font is not None:
        return _font
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    installed = {f.name for f in font_manager.fontManager.ttflist}
    _font = next((name for name in FONT_CANDIDATES if name in installed), "")
    if _font:
        plt.rcParams["font.family"] = [_font]
    else:
        print("주의: 한글 글꼴을 찾지 못해 그림의 한글이 깨질 수 있습니다. (예: 나눔고딕을 설치하세요)")
    plt.rcParams.update({
        "axes.unicode_minus": False, "figure.facecolor": SURFACE, "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE, "text.color": INK, "axes.labelcolor": INK2,
        "xtick.color": INK2, "ytick.color": INK2, "axes.edgecolor": AXIS, "font.size": 8,
    })
    return _font


# ---------- 작은 도구 ----------

def style_axis(ax, grid_axis="y"):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.spines["bottom"].set_linewidth(0.8)
    ax.tick_params(length=0, labelsize=7.5, colors=INK2, pad=3)
    if grid_axis:
        ax.grid(axis=grid_axis, color=GRID, linewidth=0.8, linestyle="-")
    ax.set_axisbelow(True)


def percent_axis(ax, lo, hi, step=None):
    if step is None:
        step = 0.1 if hi - lo <= 0.6 + 1e-9 else 0.2
        if step == 0.2:                              # 20% 단위에 맞춘다
            lo = math.floor(lo / 0.2 + 1e-9) * 0.2
            hi = min(1.0, math.ceil(hi / 0.2 - 1e-9) * 0.2)
    ticks = []
    v = lo
    while v <= hi + 1e-9:
        ticks.append(round(v, 4))
        v += step
    ax.set_ylim(lo - 0.02 * (hi - lo), hi + 0.02 * (hi - lo))
    ax.set_yticks(ticks)
    ax.set_yticklabels(["%d%%" % round(100 * t) for t in ticks])


def nice_range(values, lo_default=0.3, hi_default=0.8, step=0.1):
    """값이 모두 들어가도록 10% 단위로 잡은 축 범위."""
    values = [v for v in values if v == v]
    lo = min([lo_default] + values)
    hi = max([hi_default] + values)
    lo = math.floor(lo / step + 1e-9) * step
    hi = math.ceil(hi / step - 1e-9) * step
    return max(0.0, round(lo, 4)), min(1.0, round(hi, 4))


def marked_line(ax, xs, ys, color, lw=1.6, ms=6.2, zorder=3, label=None):
    """2px 선과 바탕색 테두리가 있는 점."""
    ax.plot(xs, ys, color=color, linewidth=lw, solid_capstyle="round", solid_joinstyle="round",
            zorder=zorder, label=label)
    ax.plot(xs, ys, linestyle="none", marker="o", markersize=ms, markerfacecolor=color,
            markeredgecolor=SURFACE, markeredgewidth=1.4, zorder=zorder + 0.1)


def rounded_bar(ax, x, height, width, color, radius_px=4.0):
    """밑은 반듯하고 끝만 둥근 막대. 축 범위를 정한 다음에 불러야 한다."""
    if height <= 0:
        return
    fig = ax.figure
    box = ax.get_window_extent()
    (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
    ux = (x1 - x0) / box.width               # 1픽셀이 x축 몇 단위인지
    uy = (y1 - y0) / box.height
    px = radius_px * fig.dpi / 96.0          # 화면 픽셀(1/96인치)을 그림의 픽셀로 환산
    rx, ry = px * ux, px * uy
    rx = min(rx, width / 2)
    if height <= ry:
        ax.add_patch(Rectangle((x - width / 2, 0), width, height, facecolor=color, edgecolor="none", zorder=3))
        return
    ax.add_patch(FancyBboxPatch((x - width / 2 + rx, ry), width - 2 * rx, height - 2 * ry,
                                boxstyle="round,pad=%f,rounding_size=%f" % (rx, rx),
                                mutation_aspect=ry / rx, facecolor=color, edgecolor="none", zorder=3))
    ax.add_patch(Rectangle((x - width / 2, 0), width, max(height - ry, 0), facecolor=color,
                           edgecolor="none", zorder=3))


def draw_table(ax, header, rows, col_x, aligns, row_h=None, size=7.6, rules=()):
    """글자만으로 그리는 표. col_x는 각 열의 기준 위치(0~1), rules는 위에 가는 선을 넣을 행 번호."""
    ax.set_axis_off()
    ax.set_xlim(0, 1)
    n = len(rows) + 1
    row_h = row_h or 1.0 / n
    y = 1 - row_h / 2
    for x, text, al in zip(col_x, header, aligns):
        ax.text(x, y, text, ha=al, va="center", fontsize=size, color=INK2)
    ax.plot([0, 1], [1 - row_h, 1 - row_h], color=AXIS, linewidth=0.8)
    for i, row in enumerate(rows):
        y = 1 - row_h * (i + 1.5)
        if i in rules:
            ax.plot([0, 1], [1 - row_h * (i + 1)] * 2, color=GRID, linewidth=0.8)
        for j, (x, text, al) in enumerate(zip(col_x, row, aligns)):
            ax.text(x, y, text, ha=al, va="center", fontsize=size, color=INK2 if j == 0 else INK)
    ax.set_ylim(1 - row_h * n, 1)


# ---------- 참여자별 한 장 ----------

def _curve_panel(ax, result):
    blocks = result["blocks"]
    xs = [b["block"] for b in blocks]
    vals = [b[name] for b in blocks for name in LOGGED]
    lo, hi = nice_range(vals, 0.2, 0.8)
    n_block = blocks[0]["n"]
    half = 1.96 * math.sqrt(0.25 / n_block)
    ax.axhspan(0.5 - half, 0.5 + half, facecolor=BAND, edgecolor="none", zorder=0)
    ax.axhline(0.5, color=AXIS, linewidth=0.8, zorder=1)
    for name in LOGGED:
        marked_line(ax, xs, [b[name] for b in blocks], SERIES[name])
    style_axis(ax)
    percent_axis(ax, lo, hi, step=0.1)
    ax.set_xlim(0.4, len(blocks) + 0.6)
    ax.set_xticks(xs)
    ax.set_xticklabels([])
    quarters = sorted(set(b["q"] for b in blocks))
    for q in quarters:
        first = min(b["block"] for b in blocks if b["q"] == q)
        last = max(b["block"] for b in blocks if b["q"] == q)
        if q != quarters[0]:
            ax.axvline(first - 0.5, color=AXIS, linewidth=0.8, zorder=1)
        mid = (first + last) / 2
        ax.annotate(QUARTER_HEAD.get(q, "%d쿼터" % q), xy=(mid, 1.0), xycoords=("data", "axes fraction"),
                    xytext=(0, 15), textcoords="offset points", ha="center", va="bottom", fontsize=8.5, color=INK)
        ax.annotate(QUARTER_SUB.get(q, ""), xy=(mid, 1.0), xycoords=("data", "axes fraction"),
                    xytext=(0, 4), textcoords="offset points", ha="center", va="bottom", fontsize=7.5, color=INK2)
    ax.set_ylabel("예측기 적중률", fontsize=8)


def curve_legend_handles(n_block):
    handles = [Line2D([0], [0], color=SERIES[n], linewidth=1.6, marker="o", markersize=6, markerfacecolor=SERIES[n],
                      markeredgecolor=SURFACE, markeredgewidth=1.2, label=SERIES_DESC[n]) for n in LOGGED]
    handles.append(Rectangle((0, 0), 1, 1, facecolor="#e2e2e2", edgecolor="none",
                             label="버릇이 없을 때 %d판 블록이 우연히 오르내리는 범위(95%%)" % n_block))
    return handles


def _goal_panel(ax, result):
    blocks = result["blocks"]
    xs = [b["block"] for b in blocks]
    ys = [b["goal"] for b in blocks]
    lo, hi = nice_range(ys, 0.2, 0.8, step=0.2)
    ax.axhline(0.5, color=AXIS, linewidth=0.8, zorder=1)
    marked_line(ax, xs, ys, NEUTRAL)
    style_axis(ax)
    percent_axis(ax, lo, hi, step=0.2)
    ax.set_xlim(0.4, len(blocks) + 0.6)
    ax.set_xticks(xs)
    n_block = blocks[0]["n"]
    ax.set_xticklabels([str(b["block"] * n_block) if i % 2 else "" for i, b in enumerate(blocks)])
    quarters = sorted(set(b["q"] for b in blocks))
    for q in quarters[1:]:
        first = min(b["block"] for b in blocks if b["q"] == q)
        ax.axvline(first - 0.5, color=AXIS, linewidth=0.8, zorder=1)
    ax.set_ylabel("골 성공률", fontsize=8)
    ax.set_xlabel("판 (%d판 블록의 끝)" % n_block, fontsize=7.5)


def _quarter_panels(axes, result, names, lo, hi, labels_on=None):
    """예측기마다 쿼터별 적중률과 95% 신뢰구간. labels_on: y축 눈금 글자를 적을 축(기본은 맨 왼쪽)."""
    qd = result["quarters"]
    quarters = sorted(qd)
    labels_on = axes[0] if labels_on is None else labels_on
    for ax, name in zip(axes, names):
        color = SERIES[name]
        kq = KEEPER_QUARTER.get(name)
        if kq in qd:
            ax.axvspan(kq - 0.42, kq + 0.42, facecolor=BAND, edgecolor="none", zorder=0)
        ax.axhline(0.5, color=AXIS, linewidth=0.8, zorder=1)
        ys = [hit_rate(result, q, name) for q in quarters]
        for q in quarters:
            a, b = qd[q]["ci"][name]
            ax.plot([q, q], [a, b], color=color, linewidth=1.2, solid_capstyle="round", zorder=2, alpha=0.55)
        marked_line(ax, quarters, ys, color)
        style_axis(ax)
        percent_axis(ax, lo, hi)
        ax.set_xlim(0.45, 4.55)
        ax.set_xticks([1, 2, 3, 4])
        ax.set_title(name, fontsize=8.5, color=INK, loc="left", pad=4)
        if ax is not labels_on:
            ax.set_yticklabels([])


def _reinforce_panel(ax, result, lo, hi):
    """받은 강화: 쿼터별 골 성공률과 95% 신뢰구간. 읽는 골키퍼의 쿼터에는 띠를 깔고, 파고든 쿼터는 겹동그라미로 표시한다."""
    qd = result["quarters"]
    quarters = sorted(qd)
    reading = [q for q in READING_QUARTERS if q in qd]
    if reading:
        ax.axvspan(min(reading) - 0.42, max(reading) + 0.42, facecolor=BAND, edgecolor="none", zorder=0)
    ax.axhline(0.5, color=AXIS, linewidth=0.8, zorder=1)
    for q in quarters:
        a, b = qd[q]["reinforce"]["ci"]
        ax.plot([q, q], [a, b], color=NEUTRAL, linewidth=1.2, solid_capstyle="round", zorder=2, alpha=0.55)
    marked_line(ax, quarters, [qd[q]["goal_rate"] for q in quarters], NEUTRAL)
    style_axis(ax)
    percent_axis(ax, lo, hi)
    for q in reading:                         # 파고든 쿼터는 점에 테두리 동그라미를 하나 더 두른다
        if qd[q]["reinforce"]["status"] == EXPLOITED:
            ax.plot([q], [qd[q]["goal_rate"]], linestyle="none", marker="o", markersize=10.5, markerfacecolor="none",
                    markeredgecolor=INK, markeredgewidth=1.0, zorder=5)
    ax.set_xlim(0.45, 4.55)
    ax.set_xticks([1, 2, 3, 4])
    ax.set_title("골 성공률", fontsize=8.5, color=INK, loc="left", pad=4)


def _lz_panel(ax, result):
    qd = result["quarters"]
    quarters = sorted(qd)
    ys = [qd[q]["lz"]["norm"] for q in quarters]
    lo_ref = min(qd[q]["lz"]["ref_lo"] for q in quarters)
    hi_ref = max(qd[q]["lz"]["ref_hi"] for q in quarters)
    ax.axhspan(lo_ref, hi_ref, facecolor=BAND, edgecolor="none", zorder=0)
    ax.axhline(1.0, color=AXIS, linewidth=0.8, zorder=1)
    marked_line(ax, quarters, ys, NEUTRAL)
    style_axis(ax)
    lo = min(0.6, math.floor(min(ys) * 5) / 5)
    hi = max(1.2, math.ceil(max(ys) * 5) / 5)
    ax.set_ylim(lo - 0.02, hi + 0.02)
    ticks = [round(lo + 0.2 * i, 2) for i in range(int(round((hi - lo) / 0.2)) + 1)]
    ax.set_yticks(ticks)
    ax.set_yticklabels(["%.1f" % t for t in ticks])
    ax.set_xlim(0.45, 4.55)
    ax.set_xticks([1, 2, 3, 4])
    ax.set_title("LZ 압축률", fontsize=8.5, color=INK, loc="left", pad=4)


def _run_panels(axes, result):
    qd = result["quarters"]
    quarters = sorted(qd)
    top = max([0.6] + [max(qd[q]["run_hist"]) for q in quarters])
    top = math.ceil(top * 5 - 1e-9) / 5
    cap = len(qd[quarters[0]]["run_hist"])
    expected = [0.5 ** (i + 1) for i in range(cap - 1)] + [0.5 ** (cap - 1)]
    for ax, q in zip(axes, quarters):
        style_axis(ax)
        ax.set_xlim(0.4, cap + 0.6)
        ax.set_ylim(0, top * 1.02)
        ticks = [round(0.2 * i, 2) for i in range(int(round(top / 0.2)) + 1)]
        ax.set_yticks(ticks)
        ax.set_yticklabels(["%d%%" % round(100 * t) for t in ticks])
        if ax is not axes[0]:
            ax.set_yticklabels([])
        for i, share in enumerate(qd[q]["run_hist"]):
            rounded_bar(ax, i + 1, share, 0.5, "#9a9a9a")
            ax.plot([i + 1 - 0.36, i + 1 + 0.36], [expected[i]] * 2, color=INK, linewidth=1.4,
                    solid_capstyle="butt", zorder=4)
        ax.set_xticks(range(1, cap + 1))
        ax.set_xticklabels([str(i) for i in range(1, cap)] + ["%d+" % cap])
        ax.set_title("%d쿼터" % q, fontsize=8.5, color=INK, loc="left", pad=4)
    axes[0].set_ylabel("비율", fontsize=8)
    handles = [Rectangle((0, 0), 1, 1, facecolor="#9a9a9a", edgecolor="none", label="이 참여자"),
               Line2D([0], [0], color=INK, linewidth=1.4, label="무작위일 때 기대값")]
    axes[-1].legend(handles=handles, loc="upper right", frameon=False, fontsize=7, handlelength=1.4,
                    labelcolor=INK2, borderpad=0.1)


def participant_page(result, path, heading="참여자"):
    """참여자별 한 장짜리 요약을 PNG로 저장한다. heading은 제목의 ID 앞에 붙는 말(시험 운영 기록은 "시험 운영")."""
    setup_fonts()
    fig = plt.figure(figsize=(8.27, 11.69), dpi=DPI)
    left, right = 0.085, 0.965
    width = right - left
    n_block = result["blocks"][0]["n"]

    # 제목
    fig.text(left, 0.980, "%s %s" % (heading, result["pid"]), fontsize=15, color=INK, ha="left", va="top")
    src = {"csv": "시트 기록", "code": "결과 코드에서 복원", "sim": "가짜 키커"}.get(result["source"], result["source"])
    n_total = sum(e["n"] for e in result["quarters"].values())
    goals = sum(e["goals"] for e in result["quarters"].values())
    sub = "%s · %d판 · 골 %d개 (%s)%s%s" % (
        src, n_total, goals, pct(goals / n_total), "" if result["complete"] else " · 미완료",
        " · " + shorten(result["label"], 60) if result["label"] else "")
    fig.text(left, 0.959, sub, fontsize=8.5, color=INK2, ha="left", va="top")

    # 학습 곡선과 골 성공률
    fig.text(left, 0.938, "학습 곡선: %d판 블록마다 골키퍼 쪽 예측기(최근 %d판으로 예측)가 슛 방향을 맞힌 비율"
             % (n_block, PREDICTOR_WINDOW), fontsize=9.5, color=INK, ha="left", va="top")
    fig.legend(handles=curve_legend_handles(n_block), loc="upper left", bbox_to_anchor=(left - 0.008, 0.927),
               ncol=4, frameon=False, fontsize=7.5, handlelength=2.0, columnspacing=1.5, borderpad=0.2,
               labelcolor=INK2, handletextpad=0.5)
    ax_curve = fig.add_axes([left, 0.766, width, 0.108])
    _curve_panel(ax_curve, result)
    ax_goal = fig.add_axes([left, 0.706, width, 0.044])
    _goal_panel(ax_goal, result)

    # 쿼터별 주 지표(N1, N3, LZ)와 받은 강화(골 성공률), 골키퍼 쪽 기록(P1, P3)
    gap, spacer = 0.012, 0.047
    w = (width - 2 * spacer - 3 * gap) / 6
    xs = [left, left + w + gap, left + 2 * (w + gap) + spacer - gap]
    x_right = xs[2] + w + spacer
    xs += [x_right, x_right + w + gap, x_right + 2 * (w + gap)]
    y_panel, h_panel = 0.552, 0.062
    fig.text(left, 0.662, "주 지표: 쿼터별 N1 · N3 적중률과 LZ 압축률", fontsize=9.5, color=INK, ha="left", va="top")
    fig.text(left, 0.646, "N1·N3은 쿼터마다 새로 배운 예측기. LZ의 띠는 난수 수열의 95% 범위",
             fontsize=7.5, color=INK2, ha="left", va="top")
    fig.text(x_right, 0.662, "받은 강화와 골키퍼 쪽 기록", fontsize=9.5, color=INK, ha="left", va="top")
    fig.text(x_right, 0.646, "띠: 골키퍼가 읽고 뛴 쿼터(2쿼터 P1, 3쿼터 P3).  겹동그라미: 파고듦",
             fontsize=7.5, color=INK2, ha="left", va="top")
    vals = [v for q in result["quarters"].values() for name in ("N1", "N3", "P1", "P3") for v in q["ci"][name]]
    vals += [v for q in result["quarters"].values() for v in q["reinforce"]["ci"]]
    lo, hi = nice_range(vals, 0.3, 0.8)
    axes = [fig.add_axes([x, y_panel, w, h_panel]) for x in xs]
    _quarter_panels(axes[0:2], result, ("N1", "N3"), lo, hi)
    _lz_panel(axes[2], result)
    _reinforce_panel(axes[3], result, lo, hi)
    _quarter_panels(axes[4:6], result, ("P1", "P3"), lo, hi, labels_on=False)
    for ax in axes:
        ax.set_xlabel("")
    fig.text(left + width / 2, 0.529, "쿼터", fontsize=7.5, color=INK2, ha="center", va="top")

    # 이어 찬 길이의 분포
    fig.text(left, 0.509, "같은 쪽을 이어 찬 길이의 분포", fontsize=9.5, color=INK, ha="left", va="top")
    n_q = len(result["quarters"])
    w4 = (width - gap * (n_q - 1)) / n_q
    run_axes = [fig.add_axes([left + i * (w4 + gap), 0.435, w4, 0.046]) for i in range(n_q)]
    _run_panels(run_axes, result)
    fig.text(left + width / 2, 0.413, "이어 찬 길이(판)", fontsize=7.5, color=INK2, ha="center", va="top")

    # 표
    rows, quarters = table_rows(result)
    header = ["쿼터별 지표"] + ["%d쿼터 %s" % (q, QUARTER_NAMES.get(q, "")) for q in quarters]
    row_h = 0.0102
    table_h = row_h * (len(rows) + 1)
    table_top = 0.394
    ax_table = fig.add_axes([left, table_top - table_h, width, table_h])
    col_x = [0.0] + [0.36 + 0.64 * (i + 1) / len(quarters) for i in range(len(quarters))]
    draw_table(ax_table, header, rows, col_x, ["left"] + ["right"] * len(quarters), size=7.5, rules=TABLE_RULES)

    # 아래 설명
    y = table_top - table_h - 0.010
    line_h = 0.0106
    paragraphs = [["* 그 값 하나만 볼 때 50%와 다름(양측 이항 검정 p<.05). LZ의 *는 같은 길이 난수 수열 1,000개의 95% 범위 밖. "
                   "종합 판정: 세 주 지표 가운데 가장 강한 것을 난수 수열의 '가장 강한 것'과 견준 종합 p가 .05보다 작으면 읽힘. "
                   "N1·N3은 그 쿼터 기록만으로 새로 배운 예측기, P1~P3·K4·K5는 최근 " + str(PREDICTOR_WINDOW) + "판으로 예측한 기록. "
                   "구분: 읽는 골키퍼의 쿼터에서 골 성공률이 50%보다 뚜렷이(단측 p<.05) 높으면 파고듦, 낮으면 읽힘. "
                   "수반성의 강도: 골키퍼가 기준에 드는 문맥으로 읽고 뛴 판의 비율과 그 판의 선방률(읽을 버릇이 없으면 50%). "
                   "찍은 판은 기준에 드는 문맥이 없어 무작위로 뛴 판(결과가 선택과 무관)."],
                  [premise_text(result)]]
    if result.get("verdicts"):
        notes = [verdict_text(v, values=False) for v in result["verdicts"]]
        paragraphs.append(["자동 판정(참고용) · " + notes[0]] + notes[1:])
    ans = answers_text(result["meta"])
    if ans:
        paragraphs.append(["질문 답변 — " + ans])
    paragraphs.append(["기록 검증: " + integrity_text(result)])
    lines = []
    for para in paragraphs:
        for text in para:
            if text:
                lines.extend(wrap(text, 138))
        lines.append(None)                           # 문단 사이 간격
    while lines and lines[-1] is None:               # 맨 끝의 간격은 필요 없다
        lines.pop()
    budget = y - 0.012
    for line in lines:
        need = 0.003 if line is None else line_h
        if budget < need:
            fig.text(right, y + line_h, "… (전체 내용은 report.md)", fontsize=7.3, color=INK2, ha="right", va="top")
            break
        if line is not None:
            fig.text(left, y, line, fontsize=7.3, color=INK2, ha="left", va="top")
        y -= need
        budget -= need
    fig.savefig(path, dpi="figure")
    plt.close(fig)
    return path


# ---------- 참여자 전체(보조) ----------

GROUP_PANELS = (
    ("N1", "N1 적중률 (주 지표)", lambda r, q: hit_rate(r, q, "N1")),
    ("N3", "N3 적중률 (주 지표)", lambda r, q: hit_rate(r, q, "N3")),
    (None, "LZ 압축률 (주 지표, 무작위=1)", lambda r, q: r["quarters"][q]["lz"]["norm"]),
    ("goal", "골 성공률 (받은 강화)", lambda r, q: r["quarters"][q]["goal_rate"]),
    (None, "직전과 반대로 찬 비율", lambda r, q: r["quarters"][q]["alt"]),
    ("K5", "K5 적중률 (보조)", lambda r, q: hit_rate(r, q, "K5")),
)


def group_figure(results, path):
    """참여자 전체: 지표마다 참여자별 선(가늘게)과 평균(굵게)."""
    setup_fonts()
    results = [r for r in results if r and all(q in r["quarters"] for q in (1, 2, 3, 4))]
    if not results:
        return None
    fig = plt.figure(figsize=(8.27, 5.9), dpi=DPI)
    fig.text(0.07, 0.965, "참여자 전체 요약 (%d명): 쿼터에 따른 변화" % len(results), fontsize=12, color=INK,
             ha="left", va="top")
    fig.text(0.07, 0.925, "가는 선은 참여자 한 명, 굵은 선은 평균. 골 성공률의 회색 띠는 골키퍼가 읽고 뛴 쿼터(2·3쿼터).",
             fontsize=8, color=INK2, ha="left", va="top")
    quarters = [1, 2, 3, 4]
    for i, (name, title, fn) in enumerate(GROUP_PANELS):
        col, rowi = i % 3, i // 3
        ax = fig.add_axes([0.07 + col * 0.315, 0.52 - rowi * 0.43, 0.265, 0.30])
        color = SERIES.get(name, NEUTRAL)
        per = [[fn(r, q) for q in quarters] for r in results]
        flat = [v for row in per for v in row]
        is_lz = "LZ" in title
        if is_lz:
            lo = min(0.6, math.floor(min(flat) * 5) / 5)
            hi = max(1.2, math.ceil(max(flat) * 5) / 5)
            ax.set_ylim(lo - 0.02, hi + 0.02)
            ticks = [round(lo + 0.2 * j, 2) for j in range(int(round((hi - lo) / 0.2)) + 1)]
            ax.set_yticks(ticks)
            ax.set_yticklabels(["%.1f" % t for t in ticks])
            ax.axhline(1.0, color=AXIS, linewidth=0.8, zorder=1)
        else:
            lo, hi = nice_range(flat, 0.3, 0.8)
            percent_axis(ax, lo, hi)
            ax.axhline(0.5, color=AXIS, linewidth=0.8, zorder=1)
        if name == "goal":
            ax.axvspan(READING_QUARTERS[0] - 0.42, READING_QUARTERS[-1] + 0.42, facecolor=BAND, edgecolor="none", zorder=0)
        for row in per:
            ax.plot(quarters, row, color="#b5b5b5", linewidth=1.0, solid_capstyle="round", zorder=2)
        mean = [sum(row[j] for row in per) / len(per) for j in range(4)]
        marked_line(ax, quarters, mean, color, zorder=4)
        style_axis(ax)
        ax.set_xlim(0.6, 4.4)
        ax.set_xticks(quarters)
        ax.set_title(title, fontsize=9, color=INK, loc="left", pad=5)
        if rowi == 1:
            ax.set_xlabel("쿼터", fontsize=8)
    fig.savefig(path, dpi="figure")
    plt.close(fig)
    return path
