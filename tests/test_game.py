"""게임 화면(docs/)을 실제 브라우저로 돌려 보고, 거기서 나온 기록을 Python 기준 구현과 대조한다.

브라우저 검사는 tests/check_game.js가 한다(Node와 Playwright가 없으면 건너뛴다).
"""

import json
import os
import re
import shutil
import subprocess

import pytest

from pk.codec import code_length, decode_code
from pk.engine import N_QUARTERS
from pk.records import Session, check_integrity

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.normpath(os.path.join(HERE, "..", "docs"))
GAME_FILES = [".nojekyll", "css/style.css", "index.html", "js/app.js", "js/config.js", "js/core.js",
              "js/stage.js", "js/store.js"]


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
    """게임 폴더는 그 폴더만으로 돌아가야 한다: 바깥 주소나 다른 폴더의 파일을 부르지 않는다."""
    for name in GAME_FILES[1:]:
        text = read(name)
        assert not re.search(r"https?:|//[a-z]|\.\./|@import|url\(", text), name
    assert sorted(ref.split("?")[0] for ref in file_refs()) == [
        "css/style.css", "js/app.js", "js/config.js", "js/core.js", "js/stage.js", "js/store.js"]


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
    for name in GAME_FILES[1:]:
        text = read(name)
        assert [word for word in banned if word in text] == [], name
    # 설명 화면(app.js 안의 글) 전에 보이는 글에는 골키퍼가 읽는다는 말이 없어야 한다
    html = read("index.html")
    assert [word for word in ("패턴", "버릇", "읽", "예측", "학습", "심리") if word in html] == []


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
    assert data["checks"] >= 150 and not data["failed"] and not data["crashed"]
    # 터치부터 다음 판 준비까지 0.9초 안쪽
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
    assert {"tap", "resume", "full", "alt", "llrr", "wsls", "left", "q3", "nostorage"} <= names
    full = [run for run in data["runs"] if run["name"] == "full"][0]
    assert len(full["rows"]) == 600 and session_is_complete(full)


def session_is_complete(run):
    return Session(run["pid"], run["rows"], "csv", dev=True, n_per_quarter=run["n"]).complete


def test_game_codes_decode(game):
    """브라우저가 만든 결과 코드를 Python으로 풀어 판 기록과 대조한다."""
    _, data = game
    seen = 0
    for run in data["runs"]:
        if run["name"] == "q3":
            assert run["code"] == ""          # 일부 쿼터만 한 기록에는 코드가 없다
            continue
        info = decode_code(run["code"])
        seen += 1
        assert info["pid"] == run["pid"] and info["completed"] and info["dev"]
        assert (info["n_quarters"], info["n_per_quarter"]) == (N_QUARTERS, run["n"])
        if run["name"] == "decline":
            assert not info["has_data"] and not info["reconsent"] and info["shots"] is None
            assert not info["changed"] and info["read"] == 0
            assert len(run["code"]) == code_length(N_QUARTERS, run["n"], has_data=False) == 21
            continue
        answers = run["session"]["answers"]
        assert info["has_data"] and info["reconsent"]
        assert info["shots"] == [row["shot"] for row in run["rows"]]
        assert info["keepers"] == [row["keeper"] for row in run["rows"]]
        assert info["changed"] == (answers["changed"] == "예") and info["read"] == answers["read"]
        assert len(run["code"]) == code_length(N_QUARTERS, run["n"])
    assert seen >= 8
