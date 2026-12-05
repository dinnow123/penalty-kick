"""JavaScript 게임 규칙(docs/js/core.js)을 Python 기준 구현과 대조한다. Node가 없으면 건너뛴다."""

import os
import shutil
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.mark.skipif(shutil.which("node") is None, reason="node가 없음")
def test_js_core_matches_python():
    done = subprocess.run(["node", os.path.join(HERE, "check_js_core.js")], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "모두 통과" in done.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node가 없음")
def test_js_check_really_detects_a_difference(tmp_path):
    """대조 스크립트가 실제로 차이를 잡아내는지: 벡터의 한 글자를 바꾸면 실패해야 한다."""
    import json
    with open(os.path.join(HERE, "vectors", "vectors.json"), encoding="utf-8") as f:
        data = json.load(f)
    keeper = data["engine"][0]["expect"]["keeper"]
    data["engine"][0]["expect"]["keeper"] = keeper[:400] + ("L" if keeper[400] == "R" else "R") + keeper[401:]
    work = tmp_path / "tests"
    (work / "vectors").mkdir(parents=True)
    (work / "vectors" / "vectors.json").write_text(json.dumps(data), encoding="utf-8")
    shutil.copy(os.path.join(HERE, "check_js_core.js"), work / "check_js_core.js")
    shutil.copytree(os.path.join(HERE, "..", "docs"), tmp_path / "docs")
    done = subprocess.run(["node", str(work / "check_js_core.js")], capture_output=True, text=True, timeout=120)
    # 같은 기준값을 쓰는 검사가 둘(전체 진행, 중간에서 이어 하기)이라 2건이 걸린다
    assert done.returncode == 1 and "실패 2건" in done.stdout and "401번째 글자부터 다름" in done.stdout
