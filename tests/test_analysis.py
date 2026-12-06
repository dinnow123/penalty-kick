"""분석 쪽 테스트: 자료 합치기(동의 규칙), 결과 코드 찾기, 표·보고서·그림 출력."""

import csv
import json
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "analysis"))

from pk.analysis import (ALPHA, COMPARE_PAIRS, EXPLOITED, GUESS_LEVEL, HIT_NAMES, NEAR_CHANCE,           # noqa: E402
                         NONCONTINGENT, POSTHOC_PAIRS, PREMISE, READ, analyze_session, contingency, contingency_baseline,
                         group_summary, hit_rate, lz_change, moved, pooled_premise, readable, reinforcement,
                         verdict_text)
from pk.codec import code_length, encode_code, find_codes, unreadable_lines                  # noqa: E402
from pk.dataset import load_dataset, read_pilot_ids                                          # noqa: E402
from pk.kickers import make_kicker                                                           # noqa: E402
from pk.metrics import (FAMILY, NULL_FILE, SHORT_WINDOWS, binom_pmf, critical_count,          # noqa: E402
                        family_null, family_reference, family_test, family_thresholds, load_null_cells, lz76,
                        lz_reference, minp_test, null_cells, null_triples, online_hits, rate, short_memory_rate,
                        short_memory_reference, short_memory_scores, short_memory_test, shuffle_test)
from pk.records import (Session, code_from_session, random_pid, simulate_session,            # noqa: E402
                        write_sessions_csv, write_trials_csv)
from pk.reward import reward, reward_text, won                                               # noqa: E402
from pk.report import (FAMILY_LABEL, POSTHOC_LABEL, TABLE_RULES, block_table, build_report, comparison_table,     # noqa: E402
                       contingency_cells, levels_text, premise_table, quarter_table, read_cell, shorten,
                       summary_table, table_rows, text_width, wrap)

KINDS = ("learner", "random", "alt70", "wsls80")


@pytest.fixture(scope="module")
def sessions():
    rnd = random.Random(7)
    return [simulate_session(make_kicker(kind, seed=3), random_pid(rnd)) for kind in KINDS]


@pytest.fixture(scope="module")
def results(sessions):
    return [analyze_session(s, n_shuffle=40, n_lz_ref=200) for s in sessions]


def meta_for(s, **over):
    m = {"pid": s.pid, "dev": 0, "version": "test", "completed": 1, "reconsent": 1, "q_how": "그냥 느낌대로 찼어요",
         "q_changed": "예", "q_changed_detail": "중간부터 잘 막는 것 같았음", "q_read": 5, "n_per_quarter": s.n_per_quarter}
    m.update(over)
    return m


def write_files(tmp_path, sessions, metas=None, codes=None, name=""):
    trials = str(tmp_path / ("trials%s.csv" % name))
    write_trials_csv(trials, sessions)
    out = {"trials": [trials], "sessions": [], "codes": []}
    if metas is not None:
        path = str(tmp_path / ("sessions%s.csv" % name))
        write_sessions_csv(path, metas)
        out["sessions"] = [path]
    if codes is not None:
        path = str(tmp_path / ("codes%s.txt" % name))
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(codes) + "\n")
        out["codes"] = [path]
    return out


def test_analysis_has_everything(results):
    r = results[0]
    assert sorted(r["quarters"]) == [1, 2, 3, 4]
    assert len(r["blocks"]) == 20 and all(b["n"] == 30 for b in r["blocks"])
    assert len(r["comparisons"]) == len(COMPARE_PAIRS) * len(HIT_NAMES)
    assert r["integrity"]["ok"] and r["complete"]
    assert set(PREMISE) == {"N1", "N2", "N3", "K4", "K5"}
    assert set(r["q1_shuffle"]) == set(PREMISE) | {"LZ", "family"}    # 예측기 5개, 섞은 수열의 LZ, 세 주 지표 종합
    for number, q in r["quarters"].items():
        assert q["n"] == 150 and set(q["hit"]) == set(HIT_NAMES)
        assert abs(sum(q["run_hist"]) - 1) < 1e-9
        assert q["goals"] + round(q["save_rate"] * q["n"]) == q["n"]
        # 받은 강화: 무관한 쿼터(1·4)는 구분하지 않고, 읽는 쿼터(2·3)만 파고듦/읽힘/50% 근처로 나눈다
        assert (q["reinforce"]["status"] == NONCONTINGENT) == (number in (1, 4))
        assert q["exploited"] == (q["reinforce"]["status"] == EXPLOITED)
        assert set(q["readable"]) <= {"N1", "N3", "LZ"}
        assert bool(q["readable"]) == (q["read_test"]["p"] < ALPHA)       # '읽힘'은 종합 p로 정한다
        assert q["contingency"]["applies"] == (number in (2, 3))         # 수반성의 강도는 읽는 골키퍼의 쿼터에만
    assert [v["q"] for v in r["verdicts"]] == [1, 2, 3, 4] and len(r["notes"]) == 4
    assert r["note"] == " / ".join(r["notes"])
    # 4쿼터의 골 수는 3쿼터와 같게 맞춰진다
    assert r["quarters"][4]["goals"] == r["quarters"][3]["goals"]


def test_learner_shows_the_expected_story(results):
    learner = results[0]
    assert hit_rate(learner, 1, "N1") > 0.6                 # 기저선: 번갈아 차는 버릇이 읽힘
    assert hit_rate(learner, 3, "N1") < hit_rate(learner, 1, "N1") - 0.08   # 읽히면 버릇을 줄임
    assert hit_rate(learner, 4, "N1") > 0.57                # 수반성을 끄면 되돌아감
    assert "N1" in learner["quarters"][1]["readable"] and not learner["quarters"][3]["readable"]
    assert "되돌아감" in learner["note"]
    down, up = moved(learner, 3, 4)
    assert "N1" in up and not down
    rnd = results[1]
    assert "전제가 약함" in rnd["note"] and not any(q["readable"] for q in rnd["quarters"].values())
    assert not any(q["exploited"] for q in rnd["quarters"].values())
    # 짧은 판정 문장은 주 지표 값을 뺀 것
    v = learner["verdicts"][2]
    assert verdict_text(v) == learner["notes"][2] and v["values"] in verdict_text(v)
    assert v["values"] not in verdict_text(v, values=False) and verdict_text(v, values=False).startswith("3쿼터: ")


def test_reinforcement_status():
    """골 성공률이 50%보다 뚜렷이 높으면 파고듦(150판이면 86골부터), 뚜렷이 낮으면 읽힘."""
    def status(goals, mode="p1", q=2):
        return reinforcement([1] * goals + [0] * (150 - goals), [mode] * 150, q)["status"]

    assert status(86) == EXPLOITED and status(85) == NEAR_CHANCE
    assert status(64) == READ and status(65) == NEAR_CHANCE
    assert status(110, mode="p3", q=3) == EXPLOITED
    assert status(110, mode="sched", q=1) == NONCONTINGENT      # 무관한 쿼터의 골 수는 선택과 상관없이 정해진 것
    assert status(110, mode=None, q=4) == NONCONTINGENT         # 방식 기록이 없으면 쿼터 번호로 판단
    assert status(110, mode=None, q=2) == EXPLOITED
    r = reinforcement([1] * 100 + [0] * 50, ["p1"] * 150, 2)
    assert r["contingent"] and r["p_gt"] < 0.001 and r["ci"][0] > 0.58


def test_exploiting_pattern_is_flagged():
    """왼왼오오 반복은 예전 규칙(다수결)의 2쿼터 골키퍼(P1)를 파고든다. 주 지표로는 여전히 읽히는 수열이다."""
    majority = {name: {"min_chi": 0} for name in ("P1", "P2", "P3")}
    now = analyze_session(simulate_session(make_kicker("pattern", seed=3), "PATTERN2"), n_shuffle=0, n_lz_ref=200)
    assert not now["quarters"][2]["exploited"] and now["quarters"][2]["goal_rate"] < 0.57   # 지금 규칙("비례")에서는 안 뚫린다
    r = analyze_session(simulate_session(make_kicker("pattern", seed=3), "PATTERN2", predictor_options=majority),
                        n_shuffle=0, n_lz_ref=200)
    q2 = r["quarters"][2]
    assert q2["exploited"] and q2["goal_rate"] > 0.65
    assert "N3" in q2["readable"] and "LZ" in q2["readable"] and hit_rate(r, 2, "N1") < 0.4
    assert "골키퍼를 파고든 경우" in r["notes"][1] and "여전히 읽힘" in r["notes"][1]
    assert not r["quarters"][3]["exploited"] and r["quarters"][3]["reinforce"]["status"] == READ
    g = group_summary([r])
    assert [(pid, q) for pid, q, _, _, _ in g["exploited"]] == [("PATTERN2", 2)]
    assert not lz_change(r, 1, 2)["clear"]                   # 같은 패턴이므로 LZ는 그대로


def test_contingency_counts_read_and_guessed_trials():
    """수반성의 강도: 골키퍼가 읽고 뛴 판과 찍은 판을 나누어 센다."""
    def row(lvl, goal, mode="P1"):
        return {"gk_mode": mode, "gk_lvl": lvl, "goal": goal}

    rows = ([row("k1", 0)] * 30 + [row("k1", 1)] * 10 + [row("k0", 0)] * 5 + [row("k0", 1)] * 5
            + [row("rand", 0)] * 20 + [row("rand", 1)] * 30)
    c = contingency(rows)
    assert c["applies"] and c["n"] == 100 and c["n_read"] == 50 and c["read_rate"] == 0.5
    assert c["saves_read"] == 35 and c["save_rate_read"] == 0.7 and c["p_read"] < 0.01 and c["p_two"] < 0.01
    assert c["n_guess"] == 50 and c["saves_guess"] == 20 and c["save_rate_guess"] == 0.4
    assert c["levels"] == [("k1", 40, 30), ("k0", 10, 5), (GUESS_LEVEL, 50, 20)]
    assert c["ci_read"][0] < 0.7 < c["ci_read"][1]
    assert contingency_cells({"contingency": c}) == ("50 / 100 (50%)", "70%* (35/50)", "40% (20/50)")
    # 선택과 무관한 쿼터에는 해당하지 않는다
    assert contingency([row("", 1, mode="sched")] * 10) == {"applies": False}
    assert contingency_cells({"contingency": {"applies": False}}) == ("–", "–", "–")
    # 전부 찍은 쿼터: 읽고 뛴 판이 없으면 그 판의 선방률은 비워 둔다
    only_guess = contingency([row("rand", 1)] * 6 + [row("rand", 0)] * 4)
    assert only_guess["read_rate"] == 0 and only_guess["save_rate_read"] is None and only_guess["p_read"] is None
    assert contingency_cells({"contingency": only_guess}) == ("0 / 10 (0%)", "–", "40% (4/10)")
    only_read = contingency([row("k3o", 0, mode="P3")] * 3 + [row("k0", 1, mode="P3")])
    assert only_read["read_rate"] == 1 and only_read["save_rate_guess"] is None
    assert contingency_cells({"contingency": only_read}) == ("4 / 4 (100%)", "75% (3/4)", "–")
    text = levels_text({"quarters": {1: {"contingency": {"applies": False}}, 3: {"contingency": only_read}}})
    assert text == "3쿼터 — 직전 3번+결과 3판(선방 3), 전체 좌우 횟수 1판(선방 0)"


def test_contingency_strength_depends_on_the_habit():
    """버릇의 종류에 따라 골키퍼가 읽고 뛴 판의 비율과 그 판의 선방률이 달라진다."""
    def strength(kind, pid, quarter):
        r = analyze_session(simulate_session(make_kicker(kind, seed=3), pid), n_shuffle=0, n_lz_ref=200)
        return r["quarters"][quarter]["contingency"]

    # 번갈아 차는 버릇(70%)은 2쿼터 골키퍼(P1)가 거의 매 판 읽고, 읽은 판에서 뚜렷이 많이 막는다
    alt = strength("alt70", "CNTA2345", 2)
    assert alt["read_rate"] > 0.95 and alt["save_rate_read"] > 0.6 and alt["p_read"] < 0.01
    # 왼왼오오는 P1이 볼 수 없는 버릇이라 2쿼터에는 전부 찍고(수반성이 걸리지 않음), 3쿼터(P3)에는 전부 읽힌다
    assert strength("pattern", "CNTB2345", 2)["n_read"] == 0
    p3 = strength("pattern", "CNTB2345", 3)
    assert p3["read_rate"] > 0.95 and p3["save_rate_read"] > 0.95
    # 버릇 없는 키커: 기준을 우연히 넘는 문맥 때문에 읽고 뛴 판이 생기지만 그 판의 선방률은 50% 근처다
    base = contingency_baseline(150, 40)
    assert base["n_sessions"] == 40 and set(base["quarters"]) == {2, 3}
    for b in base["quarters"].values():
        assert 0.1 < b["share_mean"] < 0.95 and b["share_lo"] <= b["share_mean"] <= b["share_hi"]
        assert 0.45 < b["save_read"] < 0.55 and 0.45 < b["save_guess"] < 0.55
    assert base["quarters"][2]["share_mean"] < base["quarters"][3]["share_mean"]   # P3은 볼 문맥이 많아 더 자주 읽는다
    assert contingency_baseline(150, 40) is base                                    # 한 번만 계산한다


def test_family_test_keeps_the_chance_rate_under_five_percent():
    """'읽힘' 판정: 세 주 지표 가운데 가장 강한 것을 난수 수열의 '가장 강한 것'과 견준다."""
    table = family_null(150)                            # 저장해 둔 큰 기준 분포(난수 수열 20만 개)
    assert table["n_ref"] == table["stat_cum"][-1] == table["lz_cum"][-1] == 200000
    assert table["stat_values"] == sorted(table["stat_values"]) and table["lz_values"] == sorted(table["lz_values"])
    # 기준 분포에 쓰지 않은 새 난수 수열이 '읽힘'으로 나오는 비율은 5%를 넘지 않는다(계단식이라 4% 근처)
    fresh = null_triples(150, 3000, seed=99)
    flagged = sum(1 for k1, k3, c in fresh if family_test(k1, k3, c, 150)["p"] < ALPHA) / 3000
    assert 0.025 < flagged < 0.055
    # 지표를 따로따로 5%로 보면(예전 방식) 훨씬 자주 걸린다
    crit = critical_count(150)
    lz_low = lz_reference(150)[int(0.025 * 1000)]
    separately = sum(1 for k1, k3, c in fresh if k1 >= crit or k3 >= crit or c < lz_low) / 3000
    assert separately > flagged + 0.03
    # 경계는 지표 하나만 볼 때(86판, 21조각)보다 조금 엄격하다
    th = family_thresholds(150)
    mid = th["lz_median"]
    assert crit == 86 and lz_low == 22 and (th["hits"], th["pieces"], th["lz_median"]) == (88, 20, 24)
    assert 0.035 < th["rate"] < ALPHA                                   # 기준 분포에서 읽힘으로 나오는 비율(약 3.9%)
    assert family_test(88, 75, mid, 150)["p"] < ALPHA <= family_test(87, 75, mid, 150)["p"]
    assert family_test(75, 75, 20, 150)["p"] < ALPHA <= family_test(75, 75, 21, 150)["p"]
    strong = family_test(100, 75, mid, 150)
    assert strong["p"] < 0.001 and strong["strongest"] == "N1" and strong["each"]["N1"] < 0.001
    assert family_test(75, 75, 14, 150)["strongest"] == "LZ" and family_test(75, 101, mid, 150)["strongest"] == "N3"
    assert 0 < family_test(75, 75, 5, 150)["each"]["LZ"] < 1e-5          # 기준 분포에 없는 값이어도 0이 되지 않는다
    assert family_test(75, 101, mid, 150)["p"] == family_test(101, 75, mid, 150)["p"]
    # 종합 p는 가장 강한 지표 하나의 p보다 작을 수 없고, 지표가 강해질수록 작아진다
    ps = [family_test(k, 75, mid, 150) for k in range(75, 110)]
    assert all(t["p"] >= t["stat"] for t in ps) and all(x["p"] >= y["p"] for x, y in zip(ps, ps[1:]))
    # 저장해 둔 표가 없는 판수(개발용 짧은 쿼터 등)는 그 자리에서 만든 기준 분포를 쓴다
    small = family_test(15, 10, 6, 20)
    assert small["n_ref"] == 2000 and 0 < small["p"] <= 1 and load_null_cells(20) is None
    assert family_test(88, 75, mid, 150, n_ref=500)["n_ref"] == 500
    assert len(family_reference(20)) == 2000 and family_reference(20) is family_reference(20)


def test_stored_null_matches_the_current_code():
    """저장해 둔 기준 분포가 지금의 지표 계산과 맞는지. 예측기나 LZ 계산을 바꿨으면 analysis/make_read_null.py로 다시 만든다."""
    with open(NULL_FILE % 150, encoding="utf-8") as f:
        data = json.load(f)
    assert data["n"] == 150 and data["n_seq"] == data["chunk_size"] * data["chunks"] == sum(c[2] for c in data["cells"])
    assert len(data["check"]) == 200
    assert [list(t) for t in null_triples(150, len(data["check"]))] == data["check"]       # 첫 묶음의 앞부분을 다시 계산
    cells = load_null_cells(150)
    assert cells == {(m, c): count for m, c, count in data["cells"]}
    assert null_cells([(80, 70, 24), (70, 80, 24), (75, 75, 22)]) == {(80, 24): 2, (75, 22): 1}
    # 둘 중 큰 적중 수가 88 이상인 비율은 한 지표의 이항 확률(2.04%)과 그 두 배 사이에 있어야 한다
    share = sum(count for (m, _), count in cells.items() if m >= 88) / data["n_seq"]
    one = sum(binom_pmf(k, 150) for k in range(88, 151))
    assert one < share < 2 * one


def test_readable_follows_the_family_p():
    entry = {"read_test": {"p": 0.2, "each": {"N1": 0.04, "N3": 0.5, "LZ": 0.6}}}
    assert readable(entry) == []                 # 지표 하나가 5% 안쪽이어도 종합 p가 크면 '읽힘'이 아니다
    entry = {"read_test": {"p": 0.01, "each": {"N1": 0.004, "N3": 0.03, "LZ": 0.6}}}
    assert readable(entry) == ["N1", "N3"]
    assert read_cell({"read_test": {"p": 0.2}, "readable": []}) == "읽히지 않음 (p=.200)"
    assert read_cell({"read_test": {"p": 0.0004}, "readable": ["N1", "LZ"]}) == "읽힘 (p<.001)"
    assert read_cell({"read_test": {"p": 0.0004}, "readable": ["N1", "LZ"]}, reasons=True) == "읽힘: N1·LZ (p<.001)"


def test_minp_test_and_the_shuffle_family():
    """'가장 강한 것'끼리 견주기. 순서 섞기 기준으로 하면 한쪽 쏠림은 버릇으로 치지 않는다."""
    null = {"A": [0.50, 0.52, 0.48, 0.55, 0.45, 0.50, 0.51, 0.49, 0.53, 0.47], "B": [20, 22, 21, 23, 19, 22, 21, 20, 24, 22]}
    weak = minp_test({"A": 0.50, "B": 22}, null, lower=("B",))
    assert weak["p"] > 0.5 and weak["n_null"] == 10 and set(weak["each"]) == {"A", "B"}
    strong = minp_test({"A": 0.90, "B": 22}, null, lower=("B",))
    assert strong["strongest"] == "A" and strong["each"]["A"] == pytest.approx(1 / 11) and strong["p"] < weak["p"]
    low = minp_test({"A": 0.50, "B": 10}, null, lower=("B",))       # B는 작을수록 강한 지표
    assert low["strongest"] == "B" and low["each"]["B"] == pytest.approx(1 / 11)
    assert strong["p"] >= strong["each"]["A"] and low["p"] >= low["each"]["B"]   # 종합 p는 가장 작은 개별 p보다 작을 수 없다

    rnd = random.Random(5)
    goals = [rnd.getrandbits(1) for _ in range(150)]
    biased = [0 if rnd.random() < 0.72 else 1 for _ in range(150)]            # 쏠림만 있음
    alternating = [0]
    for _ in range(149):
        alternating.append(1 - alternating[-1] if rnd.random() < 0.75 else alternating[-1])   # 순서의 버릇
    specs = [("N1", 1, False), ("N3", 3, True)]

    def both(shots):
        hits = {"N1": online_hits(shots, goals, 1), "N3": online_hits(shots, goals, 3, True)}
        shuffled = shuffle_test(shots, goals, specs, {k: rate(v) for k, v in hits.items()}, n_shuffle=200, family=FAMILY)
        return family_test(sum(hits["N1"]), sum(hits["N3"]), lz76(shots), 150), shuffled

    against_random, shuffled = both(biased)
    assert against_random["p"] < 0.01 and shuffled["family"]["p"] > 0.05      # 난수 기준으로는 읽히지만 순서의 버릇은 아니다
    assert set(shuffled) == {"N1", "N3", "LZ", "family"} and len(shuffled["LZ"]["null"]) == 200
    assert shuffled["LZ"]["observed"] == lz76(biased)
    against_random, shuffled = both(alternating)
    assert against_random["p"] < 0.01 and shuffled["family"]["p"] < 0.02      # 순서의 버릇은 두 기준 모두에서 뚜렷하다
    # family를 주지 않으면 예전과 같은 결과만 낸다
    assert set(shuffle_test(biased, goals, specs, {"N1": 0.6, "N3": 0.6}, n_shuffle=5)) == {"N1", "N3"}


def test_lz_change_marks_only_large_differences():
    r = analyze_session(simulate_session(make_kicker("wsls", seed=3), "WSLSWSLS"), n_shuffle=0, n_lz_ref=200)
    ch = lz_change(r, 1, 3)                                  # 3쿼터에서는 매번 막혀서 계속 번갈아 차게 된다
    assert ch["clear"] and ch["diff"] < -0.5 and 0.08 < ch["limit"] < 0.2
    down, up = moved(r, 1, 3)
    assert "LZ" in up and "N1" in up and not down


def test_pooled_premise(results):
    pooled = pooled_premise(results)
    assert pooled["n_people"] == 4 and set(pooled["tests"]) == set(PREMISE)
    for name, t in pooled["tests"].items():
        assert t["k"] == sum(r["quarters"][1]["hit"][name][0] for r in results) and t["n"] == 600
        assert 0 <= t["p_gt"] <= 1 and t["ci"][0] < t["rate"] < t["ci"][1]
        sh = t["shuffle"]
        assert abs(sh["observed"] - t["rate"]) < 1e-9 and 0 < sh["p"] <= 1 and 0.4 < sh["null_mean"] < 0.6
    assert pooled["tests"]["N1"]["p_gt"] < 0.01              # 네 명 중 두 명이 번갈아 차는 버릇이 뚜렷하다
    lz = pooled["lz"]
    assert lz["n_people"] == 4 and lz["null_lo"] < 1 < lz["null_hi"] and 0 < lz["p_lt"] <= 1
    # 세 주 지표를 전체로 합쳐 함께 본 종합 p: 난수 수열 기준과 순서 섞기 기준
    family = pooled["family"]
    assert family["random"]["p"] < 0.01 and family["random"]["strongest"] in FAMILY
    assert 0 < family["shuffle"]["p"] <= 1 and family["shuffle"]["n_null"] == 40
    assert abs(lz["mean"] - sum(r["quarters"][1]["lz"]["norm"] for r in results) / 4) < 1e-9
    # 사람마다 섞는 순서가 달라야 한다(같은 순서로 섞으면 합친 분포가 좁아지지 않는다).
    # 같은 수열(왼왼오오)을 찬 두 사람의 섞은 결과가 서로 달라야 한다.
    twins = [analyze_session(simulate_session(make_kicker("pattern", seed=1), pid), n_shuffle=40, n_lz_ref=200)
             for pid in ("TWINAAAA", "TWINBBBB")]
    a, b = (t["q1_shuffle"]["N1"] for t in twins)
    assert len(a["null"]) == len(b["null"]) == 40 and a["n"] == b["n"] == 150
    assert a["observed"] == b["observed"] and a["null"] != b["null"]
    # 무작위 키커들만 합치면 전제가 서지 않아야 한다
    rnd = random.Random(11)
    randoms = [analyze_session(simulate_session(make_kicker("random", seed=20 + i), random_pid(rnd)), n_shuffle=40,
                               n_lz_ref=200) for i in range(4)]
    weak = pooled_premise(randoms)
    assert all(t["p_gt"] > 0.01 and t["shuffle"]["p"] > 0.01 for t in weak["tests"].values())
    assert weak["family"]["random"]["p"] > 0.01 and weak["family"]["shuffle"]["p"] > 0.01
    assert pooled_premise([])["tests"] == {} and pooled_premise([])["lz"] is None
    assert pooled_premise([])["family"] == {"random": None, "shuffle": None}


def test_group_summary(results):
    g = group_summary(results)
    assert g["n"] == len(results)
    assert set(g["means"]["P1"]) == {1, 2, 3, 4}
    assert {"N1", "N3", "LZ", "골 성공률", "번갈아 차기"} <= set(g["means"])
    t = next(x for x in g["paired"] if x["measure"] == "골 성공률" and (x["a"], x["b"]) == (3, 4))
    assert t["mean"] == 0 and t["p"] == 1.0                 # 3·4쿼터의 골 성공률은 설계상 같다
    assert g["q1_pooled"]["n_people"] == len(results)
    for pid, q, goals, n, p in g["exploited"]:              # 파고든 경우: 읽는 쿼터에서만, 86골 이상
        assert q in (2, 3) and goals >= 86 and n == 150 and p < 0.05
    flagged = {(r["pid"], q) for r in results for q, e in r["quarters"].items() if e["exploited"]}
    assert {(pid, q) for pid, q, _, _, _ in g["exploited"]} == flagged


def test_sheet_and_code_give_the_same_analysis(tmp_path, sessions):
    s = sessions[0]
    files = write_files(tmp_path, [s], [meta_for(s)], [code_from_session(s, read=5, changed=True)])
    from_sheet = load_dataset(files["trials"], files["sessions"]).sessions[0]
    from_code = load_dataset(codes=files["codes"]).sessions[0]
    assert from_sheet.source == "csv" and from_code.source == "code"
    for key in ("shot", "keeper", "goal", "p1", "p1_hit", "p2_hit", "p3", "p3_hit", "p3_lvl", "gk_mode", "gk_lvl"):
        assert from_sheet.column(key) == from_code.column(key) == s.column(key)
    a = analyze_session(from_sheet, n_shuffle=20, n_lz_ref=100)
    b = analyze_session(from_code, n_shuffle=20, n_lz_ref=100)
    original = analyze_session(s, n_shuffle=20, n_lz_ref=100)
    for q in (1, 2, 3, 4):
        assert a["quarters"][q]["hit"] == b["quarters"][q]["hit"]
        assert a["quarters"][q]["lz"] == b["quarters"][q]["lz"]
        # 결과 코드에는 슛과 골키퍼 방향만 들어 있지만, 예측기를 다시 돌려서 '읽고 뛴 판 / 찍은 판'까지 그대로 되살린다
        assert a["quarters"][q]["contingency"] == b["quarters"][q]["contingency"] == original["quarters"][q]["contingency"]
        assert a["quarters"][q]["read_test"] == b["quarters"][q]["read_test"]
    assert original["quarters"][2]["contingency"]["n"] == 150
    assert from_code.meta["q_read"] == 5 and from_code.meta["q_changed"] == "예"


def test_consent_rules(tmp_path, sessions):
    agreed, declined, unknown, dev = sessions
    dev = Session(dev.pid, dev.trials, "sim", dev=True, n_per_quarter=150)
    metas = [meta_for(agreed), meta_for(declined, reconsent=0), meta_for(dev, dev=1)]
    files = write_files(tmp_path, [agreed, declined, unknown, dev], metas)
    data = load_dataset(files["trials"], files["sessions"])
    assert [s.pid for s in data.sessions] == [agreed.pid]
    reasons = {e["pid"]: e["reason"] for e in data.excluded}
    assert "동의하지 않음" in reasons[declined.pid]
    assert "재동의 기록 없음" in reasons[unknown.pid]
    assert "개발 모드" in reasons[dev.pid]
    # 시험용 옵션을 켜도 '동의 안 함'은 절대 들어오지 않는다
    data = load_dataset(files["trials"], files["sessions"], include_dev=True, include_incomplete=True)
    assert sorted(s.pid for s in data.sessions) == sorted([agreed.pid, unknown.pid, dev.pid])
    assert declined.pid not in [s.pid for s in data.sessions]
    # 세션 기록 없이 판 기록만 주면 동의 여부를 알 수 없으므로 아무것도 분석하지 않는다
    assert load_dataset(files["trials"]).sessions == []


def test_pilot_records_are_kept_apart(tmp_path, sessions):
    """시험 운영 기록(설계를 아는 사람이 해 본 것)은 어떤 옵션으로도 참여자 분석에 들어가지 않고 따로 담긴다."""
    friend, me, me_dev, me_declined = sessions
    me_dev = Session(me_dev.pid, me_dev.trials, "sim", dev=True, n_per_quarter=150)
    metas = [meta_for(friend), meta_for(me), meta_for(me_dev, dev=1), meta_for(me_declined, reconsent=0)]
    files = write_files(tmp_path, [friend, me, me_dev, me_declined], metas)
    mine = [me.pid.lower(), " %s " % me_dev.pid, me_declined.pid, "ZZZZ2222"]
    for options in ({}, {"include_dev": True, "include_incomplete": True}):
        data = load_dataset(files["trials"], files["sessions"], pilot=mine, **options)
        assert [s.pid for s in data.sessions] == [friend.pid]                  # 참여자는 친구 한 명뿐
        assert [s.pid for s in data.pilots] == [me.pid, me_dev.pid]            # 개발 모드로 한 것도 시험 운영으로 따로 담긴다
        assert data.pilots[0].meta["q_how"] == "그냥 느낌대로 찼어요" and data.pilots[1].dev
        log = {e["pid"]: e for e in data.log}
        assert log[me.pid]["pilot"] and not log[me.pid]["included"] and "시험 운영" in log[me.pid]["reason"]
        assert "개발 모드" in log[me_dev.pid]["reason"]
        assert [e["pid"] for e in data.pilot_log] == [me.pid, me_dev.pid]
        # '동의 안 함'은 시험 운영이라도 분석하지 않는다
        assert [e["pid"] for e in data.excluded] == [me_declined.pid] and "동의하지 않음" in log[me_declined.pid]["reason"]
        assert data.pilot_missing == ["ZZZZ2222"]
    # 목록을 주지 않으면 예전과 같다(같은 기록이 참여자로 들어간다). 그래서 목록을 저장소에 적어 둔다
    assert [s.pid for s in load_dataset(files["trials"], files["sessions"]).sessions] == [friend.pid, me.pid]
    # 결과 코드로만 온 기록도 같은 규칙
    codes = write_files(tmp_path, [], codes=[code_from_session(friend), code_from_session(me)], name="c")
    data = load_dataset(codes=codes["codes"], pilot=[me.pid])
    assert [s.pid for s in data.sessions] == [friend.pid] and [s.pid for s in data.pilots] == [me.pid]


def test_pilot_id_list(tmp_path):
    path = tmp_path / "pilot.txt"
    path.write_text("# 설명\n\nABCD2345  # 첫 점검\nwxyz6789, ABCD2345\n엉뚱한말 12345678\n", encoding="utf-8")
    assert read_pilot_ids(str(path)) == (["ABCD2345", "WXYZ6789"], ["엉뚱한말", "12345678"])
    # 저장소에 적어 둔 목록은 모두 참여자 ID 모양이어야 한다
    stored = os.path.join(os.path.dirname(__file__), "..", "analysis", "pilot_ids.txt")
    ids, bad = read_pilot_ids(stored)
    assert ids and bad == []


def test_code_overrides_when_consent_was_declined_there(tmp_path, sessions):
    s = sessions[0]
    no_data = code_from_session(s, reconsent=False, include_data=False)
    assert len(no_data) == code_length(4, 150, has_data=False) == 24
    files = write_files(tmp_path, [s], [meta_for(s)], [no_data])
    data = load_dataset(files["trials"], files["sessions"], files["codes"], include_incomplete=True)
    assert data.sessions == [] and "동의하지 않음" in data.excluded[0]["reason"]
    # 게임 1.2.1까지의 코드(골 수 없음, 21글자)로도 똑같이 빠진다
    old = code_from_session(s, reconsent=False, include_data=False, with_total=False)
    assert len(old) == 21
    files = write_files(tmp_path, [s], [meta_for(s)], [old], name="old")
    data = load_dataset(files["trials"], files["sessions"], files["codes"], include_incomplete=True)
    assert data.sessions == [] and "동의하지 않음" in data.excluded[0]["reason"]


def test_leftover_rows_of_a_declined_participant_are_reported(tmp_path, sessions):
    """빼 달라고 한 사람의 판 기록이 시트에 남아 있으면(지워 달라는 요청이 닿지 않은 경우) 지우라고 알려 준다."""
    s = sessions[1]
    no_data = code_from_session(s, reconsent=False, include_data=False)
    files = write_files(tmp_path, [s], None, [no_data])                    # 세션 기록 없이 판 기록만 남은 경우
    data = load_dataset(files["trials"], codes=files["codes"], include_incomplete=True)
    assert data.sessions == [] and "동의하지 않음" in data.log[0]["reason"]
    assert len(data.problems) == 1 and s.pid in data.problems[0] and "지워 주세요" in data.problems[0]
    gone = write_files(tmp_path, [], None, [no_data], name="gone")          # 제대로 지워진 경우에는 알릴 것이 없다
    assert load_dataset(gone["trials"], codes=gone["codes"]).problems == []


def test_session_answers_that_look_like_formulas_are_read_as_written(tmp_path):
    """수식처럼 생긴 답에는 서버가 작은따옴표를 붙여 시트에 넣는다. 그 따옴표가 남아 내려와도 답은 원래대로 읽힌다."""
    from pk.records import read_sessions_csv
    path = tmp_path / "sessions.csv"
    path.write_text("pid,q_how,q_changed_detail\r\n"
                    "AAAAAAAA,'=1+1,=1+1\r\n"
                    "BBBBBBBB,'-_- 그냥,''따옴표로 시작\r\n"
                    "CCCCCCCC,'따옴표로 시작,\"쉼표, 그리고 줄\n바꿈\"\r\n", encoding="utf-8", newline="")
    got = read_sessions_csv(str(path))
    assert (got["AAAAAAAA"]["q_how"], got["AAAAAAAA"]["q_changed_detail"]) == ("=1+1", "=1+1")
    assert (got["BBBBBBBB"]["q_how"], got["BBBBBBBB"]["q_changed_detail"]) == ("-_- 그냥", "'따옴표로 시작")
    assert (got["CCCCCCCC"]["q_how"], got["CCCCCCCC"]["q_changed_detail"]) == ("'따옴표로 시작", "쉼표, 그리고 줄\n바꿈")


def test_code_fills_in_when_sheet_is_partial(tmp_path, sessions):
    s = sessions[2]
    partial = Session(s.pid, s.trials[:300], "sim", n_per_quarter=150)
    files = write_files(tmp_path, [partial], [meta_for(s)], [code_from_session(s)])
    data = load_dataset(files["trials"], files["sessions"], files["codes"])
    got = data.sessions[0]
    assert got.source == "code" and len(got.trials) == 600 and got.complete
    assert data.log[0]["cross_mismatch"] == []
    assert got.meta["q_how"] == "그냥 느낌대로 찼어요"       # 시트의 질문 답변은 그대로 쓴다
    # 결과 코드가 없으면 있는 만큼만 분석한다
    data = load_dataset(files["trials"], files["sessions"])
    assert len(data.sessions[0].trials) == 300 and not data.sessions[0].complete
    assert data.log[0]["reason"] == "일부 판 기록만 있음"
    r = analyze_session(data.sessions[0], n_shuffle=10, n_lz_ref=50)
    assert sorted(r["quarters"]) == [1, 2] and r["integrity"]["ok"] and r["note"] == ""


def test_quit_during_first_quarter_keeps_integrity(tmp_path, sessions):
    s = sessions[1]
    early = Session(s.pid, s.trials[:40], "sim")
    files = write_files(tmp_path, [early])
    data = load_dataset(files["trials"], include_incomplete=True)
    got = data.sessions[0]
    assert got.n_per_quarter == 150 and not got.complete
    assert analyze_session(got, n_shuffle=0, n_lz_ref=50)["integrity"]["ok"]


def test_cross_check_catches_differences(tmp_path, sessions):
    s = sessions[3]
    rows = [dict(r) for r in s.trials]
    for i in (10, 200, 599):
        rows[i]["shot"] ^= 1
    tampered = Session(s.pid, rows, "sim", n_per_quarter=150)
    files = write_files(tmp_path, [tampered], [meta_for(s)], [code_from_session(s)])
    data = load_dataset(files["trials"], files["sessions"], files["codes"])
    assert data.log[0]["cross_mismatch"] == [11, 201, 600]
    r = analyze_session(data.sessions[0], n_shuffle=0, n_lz_ref=50)
    assert not r["integrity"]["ok"]


def test_find_codes_in_messy_text(sessions):
    codes = [code_from_session(s) for s in sessions]
    assert all(len(c) == code_length(4, 150) == 261 for c in codes)
    chat = ("[홍길동] [오후 3:12] 코드 보내요~\n" + codes[0][:100] + "\n" + codes[0][100:] + "\n감사합니다 OK!! 2026-12-12\n"
            "[김철수] [오후 4:01] " + codes[1].lower() + " 입니다\n"
            + " ".join(codes[2][i:i + 4] for i in range(0, 261, 4)) + "\n"
            + codes[3][:-3] + "\n" + codes[1] + "\n")
    found = find_codes(chat)
    assert [d["pid"] for _, d in found] == [s.pid for s in sessions[:3]]       # 중복은 한 번만, 잘린 것은 제외
    assert [c for c, _ in found] == codes[:3]
    bad = unreadable_lines(chat, found)
    assert bad == [codes[3][:-3]]
    assert find_codes("아무 코드도 없는 글 ABCDEFGH 12345") == []


def test_tables_and_report(tmp_path, sessions, results):
    files = write_files(tmp_path, sessions, [meta_for(s) for s in sessions], [code_from_session(s) for s in sessions])
    data = load_dataset(files["trials"], files["sessions"], files["codes"])
    res = [analyze_session(s, n_shuffle=10, n_lz_ref=50) for s in data.sessions]
    header, rows = summary_table(res)
    assert len(rows) == 4 and all(len(r) == len(header) for r in rows)
    header, rows = quarter_table(res)
    assert len(rows) == 16 and all(len(r) == len(header) for r in rows)
    marked = [h for h in header if POSTHOC_LABEL in h]        # 자료를 본 뒤에 만든 보조 지표는 칸 이름에 표시한다
    assert len(marked) == 2 * len(SHORT_WINDOWS) and all("짧은 기억" in h for h in marked)
    header, rows = block_table(res)
    assert len(rows) == 80 and all(len(r) == len(header) for r in rows)
    header, rows = comparison_table(res)                     # 적중률 8개와 LZ, 그리고 자료를 본 뒤에 더한 비교
    assert len(rows) == 4 * (len(COMPARE_PAIRS) * (len(HIT_NAMES) + 1) + len(POSTHOC_PAIRS))
    assert all(len(r) == len(header) for r in rows)
    posthoc = [r for r in rows if r[2] == POSTHOC_LABEL]
    assert [(r[1], r[3]) for r in posthoc] == [("N3", "2쿼터→3쿼터")] * 4
    assert sum(1 for r in rows if r[1] == "LZ") == 4 * len(COMPARE_PAIRS)
    group = group_summary(res)
    header, rows = premise_table(res, group)                 # 참여자마다 예측기 5개, LZ, 종합. 그리고 전체를 합친 것
    assert len(rows) == 5 * (len(PREMISE) + 2) and all(len(r) == len(header) for r in rows)
    assert rows[-1][0] == rows[-2][0] == "전체(4명 합침)" and rows[-2][1] == "LZ(평균)" and rows[-1][1] == FAMILY_LABEL
    assert all(isinstance(r[-1], float) and isinstance(r[-2], float) for r in rows if r[1] == FAMILY_LABEL)
    rows, quarters = table_rows(res[0])
    assert quarters == [1, 2, 3, 4] and [r[0][:2] for r in rows[:3]] == ["N1", "N3", "LZ"]   # 주 지표가 맨 위
    labels = [r[0] for r in rows]
    # 묶음의 경계(위에 선을 긋는 행): 받은 강화, 수반성의 강도, 다른 예측기, 버릇 지표, (있으면) 터치 시간
    assert [labels[i][:5] for i in TABLE_RULES[:4]] == ["받은 강화", "수반성의 ", "골키퍼 쪽", "왼쪽으로 "]
    assert labels[3].startswith("세 지표 종합 판정") and len(rows) == TABLE_RULES[4]
    by_label = {r[0]: r[1:] for r in rows}
    assert by_label["수반성의 강도: 읽고 뛴 판 (비율)"][0] == by_label["읽고 뛴 판의 선방률"][3] == "–"   # 1·4쿼터는 해당 없음
    assert " / 150 (" in by_label["수반성의 강도: 읽고 뛴 판 (비율)"][1]
    text = build_report(res, data, group, [("판 기록", files["trials"])], {res[0]["pid"]: "p.png"}, baseline_sessions=20)
    for needle in ("## 1. 자료 목록", "표 2-1. 주 지표", "표 2-2. 세 주 지표를 함께 본 '읽힘' 판정",
                   "표 2-3. 실제로 받은 강화의 양", "골키퍼를 파고든 경우", "표 2-4. 수반성의 강도", "버릇 없이 반반으로 차는 가짜 키커 20명",
                   "표 2-8. 버릇 지표", "## 3. 전제 확인", "표 3-1. 참여자별 결과", "종합 p (순서 섞기 기준)",
                   "표 3-2. 전체 참여자를 합친 결과", "세 주 지표를 전체로 합쳐서 함께 본 종합 p", "## 4. 쿼터 비교",
                   "표 4-2. 주 지표: LZ 압축률의 변화", "## 7. 참여자별 기록", "골키퍼가 쓴 문맥(수반성의 강도의 내역)",
                   "그냥 느낌대로 찼어요", "중간부터 잘 막는 것 같았음", res[0]["pid"], "p.png",
                   "표 2-9. 읽는 골키퍼의 쿼터: 30판 블록별 선방률", "2쿼터 1~30판", "3쿼터 121~150판",
                   "표 4-4. %s: 기억이 짧은 예측기" % POSTHOC_LABEL, "표 4-5. %s: N3 적중률의 2→3쿼터 변화" % POSTHOC_LABEL,
                   "평균으로의 회귀"):
        assert needle in text
    assert "%%" not in text and "%s" not in text and "%d" not in text      # 서식 문자가 그대로 남지 않았는지
    for pid, q, goals, n, _ in group["exploited"]:
        assert "참여자 %s, %d쿼터: 골 %d/%d" % (pid, q, goals, n) in text
    tables = [b for b in text.split("\n\n") if b.lstrip().startswith("|")]
    assert len(tables) >= 21
    for block in tables:                                     # 표의 칸 수가 줄마다 같아야 한다
        widths = {line.count("|") for line in block.strip().splitlines()}
        assert len(widths) == 1, block[:200]


def test_cli_end_to_end(tmp_path, sessions, capsys):
    import analyze
    import decode_code
    files = write_files(tmp_path, sessions[:2], [meta_for(s) for s in sessions[:2]],
                        [code_from_session(s) for s in sessions[:3]])
    out = str(tmp_path / "out")
    code = analyze.main(["--trials"] + files["trials"] + ["--sessions"] + files["sessions"] + ["--codes"] + files["codes"]
                        + ["--out", out, "--shuffles", "10", "--no-figures"])
    assert code == 0
    assert sorted(os.listdir(out)) == ["blocks.csv", "comparisons.csv", "premise.csv", "quarters.csv", "report.md",
                                       "summary.csv"]
    with open(os.path.join(out, "summary.csv"), encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0][0] == "참여자" and len(rows) == 4          # 시트 2명 + 코드로만 온 1명
    assert rows[3][1] == "결과 코드에서 복원"
    capsys.readouterr()
    assert decode_code.main(["--file", files["codes"][0], "--csv", str(tmp_path / "restored.csv")]) == 0
    printed = capsys.readouterr().out
    assert "코드 3개를 풀었습니다" in printed and sessions[2].pid in printed and "모두 일치" in printed
    restored = load_dataset([str(tmp_path / "restored.csv")], include_incomplete=True).sessions
    assert [s.column("p3_hit") for s in restored] == [s.column("p3_hit") for s in sessions[:3]]
    assert decode_code.main([code_from_session(sessions[0])[:-5]]) == 1
    assert "풀지 못한 코드" in capsys.readouterr().out
    # 코드마다 보상이 나오고, 끝에 한 번에 정리된다
    for s in sessions[:3]:
        assert "보상: " + reward_text(sum(s.column("goal"))) in printed
    total = sum(reward(sum(s.column("goal")))["total"] for s in sessions[:3])
    assert "보낼 사람 3명, 합계 %s" % won(total) in printed
    assert analyze.main(["--trials"] + files["trials"] + ["--out", out, "--no-figures"]) == 1   # 동의 확인 불가


def test_decode_tool_reward_summary(tmp_path, sessions, capsys, monkeypatch):
    """해독 도구의 보상 정리(사용자가 보상을 보낼 때 확인용): 기록을 뺀 사람도 같은 금액,
    개발 모드·시험 운영·끝까지 하지 않은 기록·같은 참여자의 두 번째 코드는 합계에서 뺀다."""
    import decode_code
    a, b, c, d = sessions
    goals = {s.pid: sum(s.column("goal")) for s in sessions}
    kept = code_from_session(a)                                              # 기록을 써도 좋다고 한 사람
    gone = code_from_session(b, reconsent=False, include_data=False)         # 기록은 뺀 사람(총 골 수만 든 코드)
    dev = encode_code(c.pid, c.column("shot"), c.column("keeper"), 4, 150, dev=True)   # 개발 모드
    pilot = code_from_session(d)                                             # 시험 운영(목록에 적힌 ID)
    half = code_from_session(c, completed=False)                             # 끝까지 하지 않은 기록
    old = code_from_session(a, reconsent=False, include_data=False, with_total=False)   # 같은 사람의 예전 모양 코드
    listed = tmp_path / "pilot_ids.txt"
    listed.write_text("# 시험 운영\n%s  # 본인\n" % d.pid, encoding="utf-8")
    monkeypatch.setattr(decode_code, "PILOT_FILE", str(listed))
    path = tmp_path / "chat.txt"
    path.write_text("\n".join(["[오후 3:01] 친구1: " + kept, "[오후 3:05] 친구2: 여기요 " + gone, dev, pilot, half, old]),
                    encoding="utf-8")
    capsys.readouterr()
    assert decode_code.main(["--file", str(path)]) == 0
    printed = capsys.readouterr().out
    assert "코드 6개를 풀었습니다" in printed
    assert "총 골 수만 들어 있음: %d골" % goals[b.pid] in printed
    summary = printed[printed.index("보상 정리"):]
    rows = summary.splitlines()[1:7]
    assert [row.split()[0] for row in rows] == [a.pid, b.pid, c.pid, d.pid, c.pid, a.pid]
    assert reward_text(goals[a.pid]) in rows[0] and "합계에서 뺌" not in rows[0] and "[" not in rows[0]
    assert reward_text(goals[b.pid]) in rows[1] and "[기록은 뺌]" in rows[1] and "합계에서 뺌" not in rows[1]
    assert "개발 모드" in rows[2] and "합계에서 뺌" in rows[2]
    assert "시험 운영" in rows[3] and "합계에서 뺌" in rows[3]
    assert "끝까지 하지 않음" in rows[4] and "합계에서 뺌" in rows[4]
    assert "같은 참여자의 코드가 또 있음" in rows[5] and "합계에서 뺌" in rows[5]
    total = reward(goals[a.pid])["total"] + reward(goals[b.pid])["total"]
    assert "보낼 사람 2명, 합계 %s" % won(total) in summary
    # 계산 함수만 따로: 목록을 주지 않으면 시험 운영 기록도 합계에 들어간다
    found = find_codes(path.read_text(encoding="utf-8"))
    assert decode_code.payout(found, [d.pid])[1:] == (2, total)
    assert decode_code.payout(found)[1:] == (3, total + reward(goals[d.pid])["total"])


def test_cli_keeps_pilot_records_out_of_the_participant_tables(tmp_path, sessions, capsys):
    import analyze
    friend_a, friend_b, me = sessions[:3]
    files = write_files(tmp_path, [friend_a, friend_b, me], [meta_for(s) for s in (friend_a, friend_b, me)],
                        [code_from_session(me)])
    pilot = tmp_path / "pilot.txt"
    pilot.write_text("%s  # 내가 해 본 것\n" % me.pid, encoding="utf-8")
    out = str(tmp_path / "out")
    args = ["--trials"] + files["trials"] + ["--sessions"] + files["sessions"] + ["--codes"] + files["codes"] + [
        "--out", out, "--shuffles", "10", "--no-figures"]
    assert analyze.main(args + ["--pilot-file", str(pilot), "--include-dev", "--include-incomplete"]) == 0
    printed = capsys.readouterr().out
    assert "분석 2명" in printed and "시험 운영 1건" in printed and "따로 %s" % me.pid in printed
    assert "pilot_quarters.csv" in os.listdir(out)
    for name in ("summary.csv", "quarters.csv", "blocks.csv", "comparisons.csv", "premise.csv"):
        with open(os.path.join(out, name), encoding="utf-8-sig") as f:
            text = f.read()
        assert me.pid not in text and friend_a.pid in text, name
    with open(os.path.join(out, "premise.csv"), encoding="utf-8-sig") as f:
        assert "전체(2명 합침)" in f.read()                     # 전체 통계도 친구 두 명만으로
    with open(os.path.join(out, "pilot_quarters.csv"), encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 5 and {r[0] for r in rows[1:]} == {me.pid}
    with open(os.path.join(out, "report.md"), encoding="utf-8") as f:
        report = f.read()
    assert "분석한 참여자: 2명 (제외 0건). 시험 운영 기록 1건은 참여자 분석에 넣지 않고 8절에 따로 적었다" in report
    before, after = report.split("## 8. 시험 운영 기록 (참여자 분석에 넣지 않음)")
    assert "### 시험 운영 %s" % me.pid in after and "### 참여자" not in after
    assert "### 참여자 %s" % friend_a.pid in before and "### 참여자 %s" % me.pid not in before
    assert before.count(me.pid) == 1 and "따로(시험 운영)" in before          # 자료 목록에 한 번만 나온다
    assert "%%" not in report and "%s" not in report and "%d" not in report
    # --pilot으로 주어도 같다
    assert analyze.main(args + ["--pilot", me.pid.lower()]) == 0
    assert "분석 2명" in capsys.readouterr().out
    # 시험 운영 기록만 있어도 따로 정리한 보고서가 나온다
    alone = str(tmp_path / "alone")
    only_me = write_files(tmp_path, [me], [meta_for(me)], name="me")
    assert analyze.main(["--trials"] + only_me["trials"] + ["--sessions"] + only_me["sessions"] + [
        "--out", alone, "--shuffles", "10", "--no-figures", "--pilot", me.pid]) == 0
    assert "분석할 참여자 기록은 아직 없습니다" in capsys.readouterr().out
    with open(os.path.join(alone, "report.md"), encoding="utf-8") as f:
        report = f.read()
    assert "분석할 참여자 기록이 아직 없다." in report and "### 시험 운영 %s" % me.pid in report and "## 2. 전체 요약" not in report
    with open(os.path.join(alone, "summary.csv"), encoding="utf-8-sig", newline="") as f:
        assert len(list(csv.reader(f))) == 1                    # 머리글만
    # 목록 파일에 참여자 ID 모양이 아닌 것이 있으면 멈춘다(잘못 적어서 내 기록이 참여자로 들어가는 일이 없게)
    pilot.write_text("내기록\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        analyze.main(args + ["--pilot-file", str(pilot)])
    with pytest.raises(SystemExit):
        analyze.main(args + ["--pilot", "내기록"])


def test_figures_are_written(tmp_path, results):
    pytest.importorskip("matplotlib")
    from pk.figures import group_figure, participant_page
    path = participant_page(results[0], str(tmp_path / "p.png"))
    assert os.path.getsize(path) > 50_000
    assert os.path.getsize(participant_page(results[1], str(tmp_path / "pilot.png"), heading="시험 운영")) > 50_000
    assert os.path.getsize(group_figure(results, str(tmp_path / "g.png"))) > 20_000


def test_wrap_and_shorten():
    assert text_width("가나다abc") == 9
    lines = wrap("가나다라마바사 아자차카타파하 abcdefg", 14)
    assert lines == ["가나다라마바사", "아자차카타파하", "abcdefg"]
    assert all(text_width(line) <= 20 for line in wrap("띄어쓰기없이아주길게이어지는답변" * 4, 20))
    assert "".join(wrap("띄어쓰기없이아주길게이어지는답변" * 4, 20)) == "띄어쓰기없이아주길게이어지는답변" * 4
    assert shorten("짧은 글", 20) == "짧은 글"
    assert shorten("아주 아주 아주 긴 글입니다", 12).endswith("…") and text_width(shorten("아주 아주 아주 긴 글입니다", 12)) <= 12


def test_device_and_progress_text():
    """보고서의 '진행' 줄: 기기, 걸린 시간, 멈춘 횟수, 이어 한 횟수. 시각이 없는 기록(결과 코드만)에는 시간이 없다."""
    from pk.analysis import play_timing
    from pk.report import device_text, progress_text, session_time_cells
    kakao = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) " \
            "Version/18.0 Mobile/15E148 Safari/604.1 KAKAOTALK/26.10.2 (INAPP)"
    mac = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) " \
          "Chrome/148.0.0.0 Safari/537.36"
    android = "Mozilla/5.0 (Linux; Android 14; SM-S918N) AppleWebKit/537.36 (KHTML, like Gecko) " \
              "SamsungBrowser/25.0 Chrome/121.0.0.0 Mobile Safari/537.36"
    assert device_text({"ua": kakao, "inapp": "kakaotalk", "screen_w": "390", "screen_h": "844"}) == \
        "아이폰 · 카톡 안, 화면 390×844"
    assert device_text({"ua": mac, "screen_w": "1470.0", "screen_h": "956"}) == "컴퓨터(Mac) · Chrome, 화면 1470×956"
    assert device_text({"ua": android}) == "안드로이드 폰 · 삼성 인터넷"
    assert device_text({"ua": mac.replace("Chrome/148.0.0.0 ", "Version/18.0 ")}) == "Mac 또는 아이패드 · Safari"
    assert device_text({}) == ""

    trials = [{"shown_ms": 19634, "touch_ms": 21961, "away": 0}, {"shown_ms": 30000, "touch_ms": 893948, "away": 1}]
    timing = play_timing(trials)
    assert timing == {"play_ms": 893948 - 19634, "away_trials": 1}
    assert play_timing([{"shown_ms": None, "touch_ms": None}]) is None
    meta = {"ua": mac, "started_at": "2026-12-05T14:13:15.243Z", "ended_at": "2026-12-05T14:30:02.699Z",
            "n_away": "1", "resumed": "0"}
    text = progress_text({"meta": meta, "timing": timing})
    assert text == ("기기: 컴퓨터(Mac) · Chrome · 걸린 시간: 동의하고 시작한 때부터 마지막 선택까지 16분 47초, "
                    "첫 판부터 마지막 판까지 14분 34초 · 멈춤 1번, 이어 하기 0번")
    assert session_time_cells({"meta": meta, "timing": timing}) == ["컴퓨터(Mac) · Chrome", 16.8, 14.6, "1", "0"]
    assert progress_text({"meta": {}, "timing": None}) == ""
    assert session_time_cells({"meta": {}, "timing": None}) == ["", "", "", "", ""]


# ---------- 자료를 본 뒤에 만든 보조 지표 (2026-12-06) ----------

def _wsls(n, seed, inverse=False):
    """'넣으면 그대로, 막히면 반대'(inverse면 거꾸로)로 차는 수열. 골은 무작위."""
    rnd = random.Random(seed)
    shots, goals = [rnd.getrandbits(1)], [rnd.getrandbits(1)]
    for _ in range(n - 1):
        stay = goals[-1] == 1
        if inverse:
            stay = not stay
        shots.append(shots[-1] if stay else 1 - shots[-1])
        goals.append(rnd.getrandbits(1))
    return shots, goals


def test_short_memory_scores_by_hand():
    # 넘어감: (골, 그대로) (골, 그대로) → 셋째 넘어감에서 골 뒤라면 '그대로'를 예측
    shots = [0, 0, 0, 0, 1]
    goals = [1, 1, 1, 0, 1]
    assert short_memory_scores(shots, goals, 10) == [None, None, 1.0, 1.0, None]   # 마지막 판: 선방 뒤의 기억이 없음
    # 동률이면 0.5: 골 뒤에 한 번 그대로, 한 번 바꿈
    assert short_memory_scores([0, 0, 1, 1], [1, 1, 1, 1], 10) == [None, None, 0.0, 0.5]
    # 범위 1: 바로 앞 넘어감 하나만 기억한다
    assert short_memory_scores([0, 0, 1, 0, 0], [1, 1, 1, 1, 1], 1) == [None, None, 0.0, 1.0, 0.0]


def test_short_memory_follows_a_rule_that_changes():
    """규칙을 중간에 뒤집는 수열: 짧은 기억은 금방 따라가고, 긴 기억(쿼터 전체)은 뒤집힌 뒤에 틀린다."""
    a_shots, a_goals = _wsls(75, 1)
    b_shots, b_goals = _wsls(75, 2, inverse=True)
    shots, goals = a_shots + b_shots, a_goals + b_goals
    short, _ = short_memory_rate(shots, goals, 10)
    long, _ = short_memory_rate(shots, goals, 1000)
    assert short > 0.85 and long < 0.75 and short > long + 0.15
    assert short_memory_rate(*_wsls(150, 3), 10)[0] == 1.0


def test_short_memory_reference_and_test():
    ref = short_memory_reference(150)
    for w in SHORT_WINDOWS:
        values = ref[w]
        assert len(values) == 2000 and values == sorted(values)
        assert 0.49 < sum(values) / len(values) < 0.51          # 버릇이 없으면 반반
        assert 0.55 < values[int(0.975 * len(values)) - 1] < 0.60
    assert short_memory_reference(150) is ref                    # 같은 길이는 한 번만 계산
    out = short_memory_test(*_wsls(150, 4))
    assert set(out) == set(SHORT_WINDOWS)
    assert all(t["rate"] == 1.0 and t["p"] < 0.001 and t["rate"] > t["ref_hi"] for t in out.values())
    rnd = random.Random(9)
    shots = [rnd.getrandbits(1) for _ in range(150)]
    goals = [rnd.getrandbits(1) for _ in range(150)]
    out = short_memory_test(shots, goals)
    assert all(0 < t["p"] <= 1 and t["counted"] > 140 for t in out.values())


def test_posthoc_values_in_the_analysis(results):
    for r in results:
        for q, e in r["quarters"].items():
            assert set(e["short_memory"]) == set(SHORT_WINDOWS)
        assert [(c["measure"], c["a"], c["b"]) for c in r["posthoc"]] == list(POSTHOC_PAIRS)
        c = r["posthoc"][0]
        k2, n2 = r["quarters"][2]["hit"]["N3"]
        k3, n3 = r["quarters"][3]["hit"]["N3"]
        assert abs(c["diff"] - (k3 / n3 - k2 / n2)) < 1e-12
        for b in r["blocks"]:
            assert abs(b["goal"] - b["goals"] / b["n"]) < 1e-12
    by_kind = dict(zip(KINDS, results))
    wsls = by_kind["wsls80"]["quarters"][1]["short_memory"]       # 결과에 따라 차는 버릇은 짧은 기억에 잘 읽힌다
    assert all(t["rate"] > t["ref_hi"] for t in wsls.values())
