"""게임 화면(docs/)을 실제 브라우저로 돌려 보고, 거기서 나온 기록을 Python 기준 구현과 대조한다.

브라우저 검사는 tests/check_game.js가 한다(Node와 Playwright가 없으면 건너뛴다).
기록 올리기는 가짜 저장 주소(tests/fake_sheets.js)로 돌리고, 가짜 시트에서 내려받은 CSV를 분석 코드로 읽어 본다.
"""

import json
import os
import re
import shutil
import subprocess

import pytest

from pk.codec import code_length, decode_code
from pk.dataset import load_dataset
from pk.engine import N_QUARTERS, TRIALS_PER_QUARTER
from pk.records import Session, check_integrity, read_sessions_csv, read_trials_csv
from pk.reward import REWARD_BASE, REWARD_PER_GOAL, reward, reward_text, won

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.normpath(os.path.join(HERE, "..", "docs"))
GAME_FILES = [".nojekyll", "css/style.css", "index.html", "js/app.js", "js/config.js", "js/core.js",
              "js/stage.js", "js/store.js", "js/sync.js"]
# 설정 파일의 저장 주소: 비어 있거나, 기록을 받는 주소 하나
ENDPOINT = re.compile(r"endpoint: '(https://script\.google\.com/macros/s/[A-Za-z0-9_-]+/exec)?'")


def read(name):
    with open(os.path.join(DOCS, name), encoding="utf-8") as f:
        return f.read()


def file_refs():
    """index.html이 부르는 파일들(페이지 안에서만 쓰는 "#" 연결은 뺀다)."""
    return [ref for ref in re.findall(r'(?:src|href)="([^"]+)"', read("index.html")) if not ref.startswith("#")]


# ---------- 파일만 보고 하는 검사 ----------

def test_docs_holds_only_game_files():
    found = []
    for folder, _, names in os.walk(DOCS):
        for name in names:
            found.append(os.path.relpath(os.path.join(folder, name), DOCS).replace(os.sep, "/"))
    assert sorted(found) == GAME_FILES


def test_docs_calls_nothing_outside():
    """게임 폴더는 그 폴더만으로 돌아가야 한다: 바깥 주소나 다른 폴더의 파일을 부르지 않는다.

    하나만 예외다: 설정 파일에 적는 저장 주소(기록을 올리는 곳).
    """
    assert len(ENDPOINT.findall(read("js/config.js"))) == 1 and read("js/config.js").count("endpoint") == 1
    for name in GAME_FILES[1:]:
        text = read(name)
        if name == "js/config.js":
            text = ENDPOINT.sub("endpoint: ''", text)
        assert not re.search(r"https?:|//[a-z]|\.\./|@import|url\(", text), name
    assert sorted(ref.split("?")[0] for ref in file_refs()) == [
        "css/style.css", "js/app.js", "js/config.js", "js/core.js", "js/stage.js", "js/store.js", "js/sync.js"]


def test_docs_says_about_fifteen_minutes():
    """걸리는 시간은 안내 화면과 카톡 미리보기(og:description) 양쪽에 "약 15분"으로 적는다(2026-12-05 사용자 결정)."""
    page = read("index.html")
    preview = re.search(r'<meta property="og:description" content="([^"]*)"', page).group(1)
    assert "약 15분" in preview
    assert "<b>약 15분</b>" in page
    for name in GAME_FILES[1:]:
        assert "12분" not in read(name), name


def test_docs_file_versions_match():
    """index.html이 부르는 파일의 ?v= 값이 설정의 version과 같아야 한다(예전 파일이 섞여 열리지 않게)."""
    version = re.search(r"version: '([^']+)'", read("js/config.js")).group(1)
    refs = file_refs()
    assert refs and all(ref.endswith("?v=" + version) for ref in refs), refs


def test_docs_has_no_study_talk():
    """참여자가 열어 볼 수 있는 폴더에는 가설이나 분석 이야기를 주석에도 적지 않는다."""
    banned = ["가설", "분석", "수반", "조형", "기저선", "강화", "조건형성", "시뮬", "가짜", "실험", "연구",
              "Neuringer", "Lempel", "hypothes", "analysis", "operant", "baseline", "contingen", "shaping",
              "yoked", "simulat"]
    # 예외는 안내 화면의 세 문장뿐이다(2026-12-05 사용자 요청: 무엇을 위한 것인지, 자료를 어떻게 다루는지, 위험이 있는지).
    # 이 문장 그대로, 한 번씩만.
    allowed = ["이 실험은 학습심리학 과제를 위한 실험입니다.", "본 실험에서 사용된 데이터는 철저하게 관리하겠습니다.",
               "이 실험으로 예상되는 위험은 없습니다."]

    def without_allowed(text):
        for sentence in allowed:
            text = text.replace(sentence, "")
        return text

    assert [read("index.html").count(sentence) for sentence in allowed] == [1, 1, 1]
    for name in GAME_FILES[1:]:
        assert [word for word in banned if word in without_allowed(read(name))] == [], name
    # 설명 화면(app.js 안의 글) 전에 보이는 글에는 골키퍼가 읽는다는 말이 없어야 한다
    html = without_allowed(read("index.html"))
    assert [word for word in ("패턴", "버릇", "읽", "예측", "학습", "심리") if word in html] == []


def test_docs_reward_rule():
    """보상 규칙(2026-12-05 사용자 결정): 참여 보상 5,000원 + 본 경기의 골 1개당 15원.
    안내 화면의 문장과 예시는 규칙대로 계산한 값이어야 하고, 지급 수단과 확률 이야기는 화면에 적지 않는다."""
    assert (REWARD_BASE, REWARD_PER_GOAL) == (5000, 15)
    core = read("js/core.js")
    assert "var REWARD_BASE = %d;" % REWARD_BASE in core and "var REWARD_PER_GOAL = %d;" % REWARD_PER_GOAL in core
    page = re.sub(r"<[^>]+>", "", read("index.html"))
    assert "참여 보상 %s에, 넣은 골 1개당 %d원을 더해 보내 드립니다." % (won(REWARD_BASE), REWARD_PER_GOAL) in page
    example = reward(300)
    assert "예: 600번 중 300골이면 %s + %s = %s" % (won(example["base"]), won(example["bonus"]), won(example["total"])) in page
    assert reward_text(300) == "300골 → 5,000원 + 4,500원 = 9,500원"
    assert N_QUARTERS * TRIALS_PER_QUARTER == 600
    for name in GAME_FILES[1:]:
        text = read(name)
        assert [word for word in ("기프티콘", "스타벅스", "송금", "계좌", "확률", "기대 수익", "기대수익", "기댓값") if word in text] == [], name


# ---------- 브라우저로 돌려 보는 검사 ----------

@pytest.fixture(scope="module")
def game(tmp_path_factory):
    if shutil.which("node") is None:
        pytest.skip("node가 없음")
    out = tmp_path_factory.mktemp("game") / "game.json"
    done = subprocess.run(["node", os.path.join(HERE, "check_game.js"), "--out", str(out)],
                          capture_output=True, text=True, timeout=900)
    if done.returncode == 2:
        pytest.skip("playwright가 없음")
    data = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {"runs": []}
    return done, data


def test_game_screens_pass(game):
    done, data = game
    assert done.returncode == 0, done.stdout + done.stderr
    assert "모두 통과" in done.stdout
    assert data["checks"] >= 320 and not data["failed"] and not data["crashed"]
    # 차고 나서 다음 판 준비까지 0.9초 안쪽
    assert 700 <= data["timing"]["cycleMedian"] < 900


def test_game_rows_match_python_engine(game):
    """브라우저에서 나온 판 기록을 참여자 ID와 슛 수열만으로 다시 계산해 대조한다."""
    _, data = game
    names = set()
    for run in data["runs"]:
        if not run["rows"]:
            continue
        session = Session(run["pid"], run["rows"], "csv", dev=bool(run["dev"]), n_per_quarter=run["n"])
        result = check_integrity(session)
        assert result["ok"], (run["name"], result["mismatch"])
        assert result["n_checked"] == len(run["rows"])
        assert all(row["goal"] == (0 if row["keeper"] == row["shot"] else 1) for row in run["rows"])
        names.add(run["name"])
    assert {"tap", "resume", "full", "alt", "llrr", "wsls", "left", "q3", "nostorage",
            "sync", "sync-outage", "sync-flaky", "sync-keep", "sync-resume", "sync-xhr", "sync-beacon"} <= names
    full = [run for run in data["runs"] if run["name"] == "full"][0]
    assert len(full["rows"]) == 600 and session_is_complete(full)


def session_is_complete(run):
    return Session(run["pid"], run["rows"], "csv", dev=True, n_per_quarter=run["n"]).complete


def test_game_codes_decode(game):
    """브라우저가 만든 결과 코드를 Python으로 풀어 판 기록과 대조한다."""
    _, data = game
    seen = shown_reward = 0
    for run in data["runs"]:
        if run["name"] == "q3":
            assert run["code"] == ""          # 일부 쿼터만 한 기록에는 코드가 없다
            continue
        info = decode_code(run["code"])
        seen += 1
        assert info["pid"] == run["pid"] and info["completed"] and info["dev"]
        assert (info["n_quarters"], info["n_per_quarter"]) == (N_QUARTERS, run["n"])
        if run["name"] == "decline" or run.get("declined"):
            assert not info["has_data"] and not info["reconsent"] and info["shots"] is None
            assert not info["changed"] and info["read"] == 0
            assert len(run["code"]) == code_length(N_QUARTERS, run["n"], has_data=False) == 24
            # 판 기록은 없어도 총 골 수는 남는다(보상 계산용). 화면에 보였던 쿼터별 골 수의 합과 같아야 한다
            assert info["version"] == 2 and info["goals"] == run["total"]
            # 화면에 보인 금액이 해독 도구가 계산하는 금액과 같다
            assert run["reward"] == reward_text(info["goals"])
            continue
        answers = run["session"]["answers"]
        assert info["has_data"] and info["reconsent"]
        assert info["shots"] == [row["shot"] for row in run["rows"]]
        assert info["keepers"] == [row["keeper"] for row in run["rows"]]
        assert info["changed"] == (answers["changed"] == "예") and info["read"] == answers["read"]
        assert len(run["code"]) == code_length(N_QUARTERS, run["n"])
        assert info["version"] == 1 and info["goals"] == sum(row["goal"] for row in run["rows"])
        if "reward" in run:
            assert run["reward"] == reward_text(info["goals"])
            shown_reward += 1
    assert seen >= 17 and shown_reward >= 1


# ---------- 가짜 시트에 올라간 기록을 분석 코드로 읽어 보기 ----------

TIMING = ("decided_ms", "shown_ms", "touch_ms", "rt_ms", "away")
ENGINE = ("q", "t", "trial", "shot", "keeper", "goal", "p1", "p1_hit", "p1_lvl", "p2", "p2_hit", "p2_lvl",
          "p3", "p3_hit", "p3_lvl", "gk_mode", "gk_plan", "gk_lvl")


def write_sheets(folder, sheet, runs):
    """가짜 시트의 CSV와, 그 시트에 올린 사람들의 결과 코드를 파일로 적는다."""
    paths = {}
    for key in ("trials", "sessions"):
        paths[key] = folder / (sheet["name"] + "_" + key + ".csv")
        paths[key].write_text(sheet[key], encoding="utf-8", newline="")
    paths["codes"] = folder / (sheet["name"] + "_codes.txt")
    paths["codes"].write_text("\n".join(run["code"] for run in runs) + "\n", encoding="utf-8")
    return paths


def runs_of(data, sheet):
    """그 시트에 기록을 올린 진행들."""
    pids = set(read_sessions_csv_text(sheet["sessions"]))
    return [run for run in data["runs"] if run["name"].startswith("sync") and run["pid"] in pids]


def read_sessions_csv_text(text):
    import csv
    import io
    return [row["pid"] for row in csv.DictReader(io.StringIO(text)) if row.get("pid")]


def test_game_sheets_match_page(game, tmp_path):
    """시트에 올라간 판 기록이 화면에서 나온 기록과 칸마다 같고, 엔진으로 다시 계산한 것과도 같다."""
    _, data = game
    assert {s["name"] for s in data["sheets"]} == {
        "sync", "sync-outage", "sync-flaky", "sync-decline", "sync-resume", "sync-xhr", "sync-beacon"}
    for sheet in data["sheets"]:
        runs = runs_of(data, sheet)
        paths = write_sheets(tmp_path, sheet, runs)
        by_pid = {s.pid: s for s in read_trials_csv(paths["trials"])}
        metas = read_sessions_csv(paths["sessions"])
        kept = [run for run in runs if not run.get("declined")]
        assert kept and set(by_pid) == {run["pid"] for run in kept}, sheet["name"]      # 뺀 사람의 판 기록은 시트에 없다
        for run in kept:
            session = by_pid[run["pid"]]
            session.n_per_quarter = int(metas[run["pid"]]["n_per_quarter"])
            assert session.dev and session.complete and len(session.trials) == len(run["rows"]) == 4 * run["n"]
            for got, row in zip(session.trials, run["rows"]):
                assert {k: got[k] for k in ENGINE + TIMING} == {k: row[k] for k in ENGINE + TIMING}, (sheet["name"], row["trial"])
            assert check_integrity(session)["ok"]
            meta = metas[run["pid"]]
            answers = run["session"]["answers"]
            assert (meta["completed"], meta["reconsent"], meta["code"]) == ("1", "1", run["code"])
            assert (meta["q_how"], meta["q_changed"], int(meta["q_read"])) == (answers["how"], answers["changed"], answers["read"])
            assert meta.get("q_changed_detail", "") == answers["detail"]
            assert [int(meta["goals_q%d" % q]) for q in (1, 2, 3, 4)] == run["session"]["goals"]
            assert meta["started_at"] < meta["ended_at"] and meta["ua"] == run["session"]["info"]["ua"]
        for run in runs:
            if run.get("declined"):                                                      # 뺀 사람: 표시만 남는다
                meta = metas[run["pid"]]
                assert (meta["completed"], meta["reconsent"], meta["code"]) == ("1", "0", run["code"])
                assert not any(meta.get(k) for k in ("q_how", "q_changed", "q_read", "ua", "platform", "goals_q1"))


def test_game_sheets_load_as_dataset(game, tmp_path):
    """시트 CSV와 결과 코드를 함께 넣으면 분석용 자료가 만들어지고, 둘이 서로 맞는다. 뺀 사람은 어떤 옵션으로도 빠진다."""
    _, data = game
    for sheet in data["sheets"]:
        runs = runs_of(data, sheet)
        paths = write_sheets(tmp_path, sheet, runs)
        for use_codes in (True, False):
            loaded = load_dataset(trials=[paths["trials"]], sessions=[paths["sessions"]],
                                  codes=[paths["codes"]] if use_codes else [], include_dev=True, include_incomplete=True)
            assert not loaded.problems
            log = {e["pid"]: e for e in loaded.log}
            assert set(log) == {run["pid"] for run in runs}
            for run in runs:
                entry = log[run["pid"]]
                if run.get("declined"):
                    assert not entry["included"] and "동의하지 않음" in entry["reason"] and not entry["in_sheet"]
                    continue
                assert entry["included"] and entry["source"] == "csv" and entry["complete"] and entry["dev"]
                assert entry["n_trials"] == 4 * run["n"] and entry["cross_mismatch"] == ([] if use_codes else None)
                session = [s for s in loaded.sessions if s.pid == run["pid"]][0]
                assert session.meta["q_how"] == run["session"]["answers"]["how"]
                assert [r["shot"] for r in session.trials] == [r["shot"] for r in run["rows"]]
        # 개발용 기록은 따로 말하지 않으면 분석에 들어가지 않는다
        assert not load_dataset(trials=[paths["trials"]], sessions=[paths["sessions"]], codes=[paths["codes"]]).sessions
