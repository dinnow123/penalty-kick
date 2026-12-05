"""공개용 저장소로 게임 파일을 옮기는 도구(tools/publish_game.py)가 docs/의 파일만, 빠짐없이 옮기는지 본다."""

import filecmp
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))

import publish_game  # noqa: E402


def listing(folder):
    out = []
    for where, dirs, names in os.walk(folder):
        if ".git" in dirs:
            dirs.remove(".git")
        out.extend(os.path.relpath(os.path.join(where, n), folder).replace(os.sep, "/") for n in names)
    return sorted(out)


@pytest.fixture
def target(tmp_path):
    folder = tmp_path / "kick"
    (folder / ".git").mkdir(parents=True)
    (folder / ".git" / "HEAD").write_text("ref: refs/heads/gh-pages\n")
    return folder


def test_only_game_files_are_published(target):
    # 예전에 올렸던 파일과 있어서는 안 되는 파일이 남아 있는 상태에서 시작한다
    (target / "README.md").write_text("지워져야 함")
    (target / "js").mkdir()
    (target / "js" / "old.js").write_text("지워져야 함")
    (target / "analysis").mkdir()
    (target / "analysis" / "notes.txt").write_text("지워져야 함")
    files = publish_game.publish(str(target))
    docs = os.path.join(ROOT, "docs")
    assert files == listing(docs) == listing(str(target))
    assert "index.html" in files and "js/core.js" in files and ".nojekyll" in files
    assert not any(name.lower().startswith("readme") for name in files)
    for rel in files:
        assert filecmp.cmp(os.path.join(docs, rel), os.path.join(str(target), rel), shallow=False), rel
    assert (target / ".git" / "HEAD").read_text() == "ref: refs/heads/gh-pages\n"          # .git은 건드리지 않는다
    # 이 저장소의 다른 폴더에 있는 이름은 하나도 따라가지 않는다
    for name in ("analysis", "tests", "notes", "apps_script", "tools", "CLAUDE.md", "data", "requirements.txt"):
        assert not (target / name).exists(), name


def test_publishing_twice_gives_the_same_folder(target):
    first = publish_game.publish(str(target))
    assert publish_game.publish(str(target)) == first == listing(str(target))


def test_wrong_targets_are_refused(tmp_path, target):
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "keep.txt").write_text("그대로")
    with pytest.raises(ValueError, match=".git 없음"):
        publish_game.publish(str(plain))
    assert (plain / "keep.txt").read_text() == "그대로"
    for inside in (ROOT, os.path.join(ROOT, "docs"), os.path.join(ROOT, "..")):
        with pytest.raises(ValueError):
            publish_game.publish(inside)
    assert os.path.exists(os.path.join(ROOT, "CLAUDE.md")) and os.path.exists(os.path.join(ROOT, "docs", "index.html"))


def test_command_line_reports_the_version(target):
    done = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "publish_game.py"), str(target)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "판 번호 %s" % publish_game.version() in done.stdout and "index.html" in done.stdout
    done = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "publish_game.py"), os.path.join(ROOT, "docs")],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and "멈춤" in done.stdout
