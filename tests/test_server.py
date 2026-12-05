"""기록 올리기 검사: 받아 적는 서버 코드(apps_script/Code.gs)와 게임의 올리기 코드(docs/js/sync.js).

실제 검사는 tests/check_server.js(가짜 시트 위에서 서버 코드를 돌림)와
tests/check_sync.js(가짜 시계·가짜 통신으로 올리기 코드를 돌림)가 한다. Node가 없으면 건너뛴다.
브라우저에서 둘을 이어 돌리는 검사는 test_game.py에 있다.
"""

import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


def test_server_code_passes():
    if shutil.which("node") is None:
        pytest.skip("node가 없음")
    done = subprocess.run(["node", os.path.join(HERE, "check_server.js")], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "모두 통과" in done.stdout


def test_sync_code_passes():
    if shutil.which("node") is None:
        pytest.skip("node가 없음")
    done = subprocess.run(["node", os.path.join(HERE, "check_sync.js")], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "모두 통과" in done.stdout


def test_server_and_game_agree_on_columns():
    """서버 코드의 칸 이름이 분석 코드의 칸 이름을 모두 담고 있고, 게임이 보내는 칸과 맞는다."""
    import re

    from pk.records import SESSION_COLUMNS, TRIAL_COLUMNS

    def names(text, label):
        block = re.search(r"var %s = \[(.*?)\];" % label, text, re.S).group(1)
        return re.findall(r"'([a-z0-9_]+)'", block)

    with open(os.path.join(HERE, "..", "apps_script", "Code.gs"), encoding="utf-8") as f:
        server = f.read()
    with open(os.path.join(HERE, "..", "docs", "js", "app.js"), encoding="utf-8") as f:
        app = f.read()
    trial_columns = names(server, "TRIAL_COLUMNS")
    session_columns = names(server, "SESSION_COLUMNS")
    assert trial_columns[:len(TRIAL_COLUMNS)] == TRIAL_COLUMNS and trial_columns[len(TRIAL_COLUMNS):] == ["received_at"]
    assert session_columns[:len(SESSION_COLUMNS)] == SESSION_COLUMNS
    assert session_columns[len(SESSION_COLUMNS):] == ["storage", "replay_mismatch", "seq", "updated_at"]
    # 게임이 보내는 판 기록의 칸: pid와 dev(요청에 따로 실어 보냄)를 뺀 나머지 전부
    assert names(app, "TRIAL_FIELDS") == TRIAL_COLUMNS[2:]
