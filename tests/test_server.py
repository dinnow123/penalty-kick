"""기록 올리기 검사: 받아 적는 서버 코드(apps_script/Code.gs)와 게임의 올리기 코드(docs/js/sync.js).

실제 검사는 tests/check_server.js(가짜 시트 위에서 서버 코드를 돌림)와
tests/check_sync.js(가짜 시계·가짜 통신으로 올리기 코드를 돌림)가 한다. Node가 없으면 건너뛴다.
브라우저에서 둘을 이어 돌리는 검사는 test_game.py에 있다.

여기 있는 검사는 어느 것도 실제 저장 주소로 기록을 보내지 않는다.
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


def test_test_site_never_serves_the_real_endpoint():
    """검사용 서버는 설정 파일에 실제 저장 주소가 들어 있어도 비워서 내보낸다(검사가 실제 시트에 기록을 올리지 않게)."""
    if shutil.which("node") is None:
        pytest.skip("node가 없음")
    script = """
const site = require('./site.js');
const real = "window.PK_CONFIG = {\\n  version: '1.2.3',\\n  endpoint: 'https://script.google.com/macros/s/AKfycbExample_123-abc/exec'\\n};";
const emptied = site.configWith('', real);
const swapped = site.configWith('http://127.0.0.1:9/exec', real);
if (emptied.indexOf('script.google.com') >= 0 || emptied.indexOf("endpoint: ''") < 0) process.exit(1);
if (swapped.indexOf('script.google.com') >= 0 || swapped.indexOf("endpoint: 'http://127.0.0.1:9/exec'") < 0) process.exit(1);
if (emptied.indexOf("version: '1.2.3'") < 0) process.exit(1);
"""
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60, cwd=HERE)
    assert done.returncode == 0, done.stdout + done.stderr


def test_endpoint_tool_works_on_the_fake_sheet():
    """실제 주소에 시험 기록을 올려 보는 도구(tests/try_endpoint.js)가 가짜 시트에서 끝까지 돈다."""
    if shutil.which("node") is None:
        pytest.skip("node가 없음")
    tool = os.path.join(HERE, "try_endpoint.js")
    done = subprocess.run(["node", tool, "--fake", "--decline"], capture_output=True, text=True, timeout=300)
    if done.returncode == 2:
        pytest.skip("playwright가 없음")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "모두 확인됨" in done.stdout and "실패  " not in done.stdout
    assert done.stdout.count("이미 있는 줄 12개") == 4
    assert "그 뒤에 이 참여자의 기록을 보내면 받지 않는다" in done.stdout
    # 웹 앱 주소 모양이 아니면 아무것도 하지 않고 끝낸다
    done = subprocess.run(["node", tool, "https://example.com/collect"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and "주소 모양이 아닙니다" in done.stdout
