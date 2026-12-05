"""분석 쪽 테스트: 자료 합치기(동의 규칙), 결과 코드 찾기, 표·보고서·그림 출력."""

import csv
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "analysis"))

from pk.analysis import (COMPARE_PAIRS, EXPLOITED, HIT_NAMES, NEAR_CHANCE, NONCONTINGENT, PREMISE, READ,   # noqa: E402
                         analyze_session, group_summary, hit_rate, lz_change, moved, pooled_premise,
                         reinforcement, verdict_text)
from pk.codec import code_length, find_codes, unreadable_lines                               # noqa: E402
from pk.dataset import load_dataset                                                          # noqa: E402
from pk.kickers import make_kicker                                                           # noqa: E402
from pk.records import (Session, code_from_session, random_pid, simulate_session,            # noqa: E402
                        write_sessions_csv, write_trials_csv)
from pk.report import (block_table, build_report, comparison_table, premise_table, quarter_table,   # noqa: E402
                       shorten, summary_table, table_rows, text_width, wrap)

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
    assert set(r["q1_shuffle"]) == set(PREMISE) == {"N1", "N2", "N3", "K4", "K5"}
    for number, q in r["quarters"].items():
        assert q["n"] == 150 and set(q["hit"]) == set(HIT_NAMES)
        assert abs(sum(q["run_hist"]) - 1) < 1e-9
        assert q["goals"] + round(q["save_rate"] * q["n"]) == q["n"]
        # 받은 강화: 무관한 쿼터(1·4)는 구분하지 않고, 읽는 쿼터(2·3)만 파고듦/읽힘/50% 근처로 나눈다
        assert (q["reinforce"]["status"] == NONCONTINGENT) == (number in (1, 4))
        assert q["exploited"] == (q["reinforce"]["status"] == EXPLOITED)
        assert set(q["readable"]) <= {"N1", "N3", "LZ"}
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
    """왼왼오오 반복은 2쿼터 골키퍼(P1)를 파고든다. 주 지표로는 여전히 읽히는 수열이다."""
    r = analyze_session(simulate_session(make_kicker("pattern", seed=3), "PATTERN2"), n_shuffle=0, n_lz_ref=200)
    q2 = r["quarters"][2]
    assert q2["exploited"] and q2["goal_rate"] > 0.65
    assert "N3" in q2["readable"] and "LZ" in q2["readable"] and hit_rate(r, 2, "N1") < 0.4
    assert "골키퍼를 파고든 경우" in r["notes"][1] and "여전히 읽힘" in r["notes"][1]
    assert not r["quarters"][3]["exploited"] and r["quarters"][3]["reinforce"]["status"] == READ
    g = group_summary([r])
    assert [(pid, q) for pid, q, _, _, _ in g["exploited"]] == [("PATTERN2", 2)]
    assert not lz_change(r, 1, 2)["clear"]                   # 같은 패턴이므로 LZ는 그대로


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
    assert pooled_premise([])["tests"] == {} and pooled_premise([])["lz"] is None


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
    for key in ("shot", "keeper", "goal", "p1", "p1_hit", "p2_hit", "p3", "p3_hit", "p3_lvl", "gk_mode"):
        assert from_sheet.column(key) == from_code.column(key) == s.column(key)
    a = analyze_session(from_sheet, n_shuffle=20, n_lz_ref=100)
    b = analyze_session(from_code, n_shuffle=20, n_lz_ref=100)
    for q in (1, 2, 3, 4):
        assert a["quarters"][q]["hit"] == b["quarters"][q]["hit"]
        assert a["quarters"][q]["lz"] == b["quarters"][q]["lz"]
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


def test_code_overrides_when_consent_was_declined_there(tmp_path, sessions):
    s = sessions[0]
    no_data = code_from_session(s, reconsent=False, include_data=False)
    assert len(no_data) == code_length(4, 150, has_data=False) == 21
    files = write_files(tmp_path, [s], [meta_for(s)], [no_data])
    data = load_dataset(files["trials"], files["sessions"], files["codes"], include_incomplete=True)
    assert data.sessions == [] and "동의하지 않음" in data.excluded[0]["reason"]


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
    header, rows = block_table(res)
    assert len(rows) == 80 and all(len(r) == len(header) for r in rows)
    header, rows = comparison_table(res)                     # 적중률 8개와 LZ
    assert len(rows) == 4 * len(COMPARE_PAIRS) * (len(HIT_NAMES) + 1) and all(len(r) == len(header) for r in rows)
    assert sum(1 for r in rows if r[1] == "LZ") == 4 * len(COMPARE_PAIRS)
    group = group_summary(res)
    header, rows = premise_table(res, group)                 # 참여자마다 예측기 5개와 LZ, 그리고 전체를 합친 것
    assert len(rows) == 4 * (len(PREMISE) + 1) + len(PREMISE) + 1 and all(len(r) == len(header) for r in rows)
    assert rows[-1][0] == rows[-2][0] == "전체(4명 합침)" and rows[-1][1] == "LZ(평균)"
    rows, quarters = table_rows(res[0])
    assert quarters == [1, 2, 3, 4] and [r[0][:2] for r in rows[:3]] == ["N1", "N3", "LZ"]   # 주 지표가 맨 위
    text = build_report(res, data, group, [("판 기록", files["trials"])], {res[0]["pid"]: "p.png"})
    for needle in ("## 1. 자료 목록", "표 2-1. 주 지표", "표 2-2. 실제로 받은 강화의 양", "골키퍼를 파고든 경우",
                   "## 3. 전제 확인", "표 3-1. 참여자별 결과", "표 3-2. 전체 참여자를 합친 결과", "## 4. 쿼터 비교",
                   "표 4-2. 주 지표: LZ 압축률의 변화", "## 7. 참여자별 기록", "그냥 느낌대로 찼어요",
                   "중간부터 잘 막는 것 같았음", res[0]["pid"], "p.png"):
        assert needle in text
    for pid, q, goals, n, _ in group["exploited"]:
        assert "참여자 %s, %d쿼터: 골 %d/%d" % (pid, q, goals, n) in text
    tables = [b for b in text.split("\n\n") if b.lstrip().startswith("|")]
    assert len(tables) >= 18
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
    assert analyze.main(["--trials"] + files["trials"] + ["--out", out, "--no-figures"]) == 1   # 동의 확인 불가


def test_figures_are_written(tmp_path, results):
    pytest.importorskip("matplotlib")
    from pk.figures import group_figure, participant_page
    path = participant_page(results[0], str(tmp_path / "p.png"))
    assert os.path.getsize(path) > 50_000
    assert os.path.getsize(group_figure(results, str(tmp_path / "g.png"))) > 20_000


def test_wrap_and_shorten():
    assert text_width("가나다abc") == 9
    lines = wrap("가나다라마바사 아자차카타파하 abcdefg", 14)
    assert lines == ["가나다라마바사", "아자차카타파하", "abcdefg"]
    assert all(text_width(line) <= 20 for line in wrap("띄어쓰기없이아주길게이어지는답변" * 4, 20))
    assert "".join(wrap("띄어쓰기없이아주길게이어지는답변" * 4, 20)) == "띄어쓰기없이아주길게이어지는답변" * 4
    assert shorten("짧은 글", 20) == "짧은 글"
    assert shorten("아주 아주 아주 긴 글입니다", 12).endswith("…") and text_width(shorten("아주 아주 아주 긴 글입니다", 12)) <= 12
