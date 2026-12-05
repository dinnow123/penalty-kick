"""분석 쪽 테스트: 자료 합치기(동의 규칙), 결과 코드 찾기, 표·보고서·그림 출력."""

import csv
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "analysis"))

from pk.analysis import COMPARE_PAIRS, HIT_NAMES, analyze_session, group_summary, hit_rate   # noqa: E402
from pk.codec import code_length, find_codes, unreadable_lines                               # noqa: E402
from pk.dataset import load_dataset                                                          # noqa: E402
from pk.kickers import make_kicker                                                           # noqa: E402
from pk.records import (Session, code_from_session, random_pid, simulate_session,            # noqa: E402
                        write_sessions_csv, write_trials_csv)
from pk.report import (block_table, build_report, comparison_table, quarter_table, shorten,  # noqa: E402
                       summary_table, text_width, wrap)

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
    assert set(r["q1_shuffle"]) == {"P1", "P2", "P3", "K4", "K5"}
    for q in r["quarters"].values():
        assert q["n"] == 150 and set(q["hit"]) == set(HIT_NAMES)
        assert abs(sum(q["run_hist"]) - 1) < 1e-9
        assert q["goals"] + round(q["save_rate"] * q["n"]) == q["n"]
    # 4쿼터의 골 수는 3쿼터와 같게 맞춰진다
    assert r["quarters"][4]["goals"] == r["quarters"][3]["goals"]


def test_learner_shows_the_expected_story(results):
    learner = results[0]
    assert hit_rate(learner, 1, "P1") > 0.6                 # 기저선: 번갈아 차는 버릇이 읽힘
    assert hit_rate(learner, 2, "P1") < hit_rate(learner, 1, "P1") - 0.1   # 읽히면 버릇을 줄임
    assert hit_rate(learner, 4, "N1") > 0.57                # 수반성을 끄면 되돌아감
    assert "되돌아감" in learner["note"]
    rnd = results[1]
    assert "전제가 약함" in rnd["note"] or "뚜렷하지 않음" in rnd["note"]


def test_group_summary(results):
    g = group_summary(results)
    assert g["n"] == len(results)
    assert set(g["means"]["P1"]) == {1, 2, 3, 4}
    t = next(x for x in g["paired"] if x["measure"] == "골 비율" and (x["a"], x["b"]) == (3, 4))
    assert t["mean"] == 0 and t["p"] == 1.0                 # 3·4쿼터의 골 비율은 설계상 같다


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
    header, rows = comparison_table(res)
    assert len(rows) == 4 * len(COMPARE_PAIRS) * len(HIT_NAMES) and all(len(r) == len(header) for r in rows)
    text = build_report(res, data, group_summary(res), [("판 기록", files["trials"])], {res[0]["pid"]: "p.png"})
    for needle in ("## 1. 자료 목록", "## 3. 전제 확인", "## 4. 쿼터 비교", "## 7. 참여자별 기록", "그냥 느낌대로 찼어요",
                   "중간부터 잘 막는 것 같았음", res[0]["pid"], "p.png"):
        assert needle in text
    tables = [b for b in text.split("\n\n") if b.lstrip().startswith("|")]
    assert len(tables) >= 12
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
    assert sorted(os.listdir(out)) == ["blocks.csv", "comparisons.csv", "quarters.csv", "report.md", "summary.csv"]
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
