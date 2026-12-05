#!/usr/bin/env python3
"""게임 파일(docs/)만 공개용 저장소의 작업 폴더로 옮긴다.

사용법
    python tools/publish_game.py <공개용 저장소(dinnow123/kickgame)를 받아 둔 폴더>

하는 일
    - 그 폴더에서 .git 말고는 전부 지운다(예전 파일이 남지 않게).
    - docs/ 안의 파일을 그대로 복사한다. 다른 폴더의 파일은 하나도 가져가지 않는다.
    - 옮긴 파일 목록과 판 번호를 보여 준다.
커밋과 올리기는 하지 않는다. 옮긴 뒤 그 폴더에서 git으로 직접 한다(작성자와 커밋 글을 눈으로 확인하려고).
공개용 저장소에는 이 저장소의 커밋 기록을 가져가지 않고, README를 두지 않으며, 커밋 글에는 "게임 파일 <판 번호>"만 적는다.
"""

import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "..", "docs")


def game_files(root=SOURCE):
    """docs/ 안의 파일 목록(폴더 기준 경로, 정렬됨)."""
    out = []
    for folder, _, names in os.walk(root):
        for name in names:
            out.append(os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/"))
    return sorted(out)


def version(root=SOURCE):
    with open(os.path.join(root, "js", "config.js"), encoding="utf-8") as f:
        return re.search(r"version: '([^']+)'", f.read()).group(1)


def publish(target, source=SOURCE):
    """source의 파일만 target에 남긴다. 옮긴 파일 목록을 돌려준다."""
    source, target = os.path.realpath(source), os.path.realpath(target)
    project = os.path.realpath(os.path.join(source, ".."))
    if not os.path.isdir(os.path.join(target, ".git")):
        raise ValueError("git 저장소를 받아 둔 폴더가 아닙니다(.git 없음): %s" % target)
    if target == project or target.startswith(project + os.sep) or project.startswith(target + os.sep):
        raise ValueError("이 저장소 안이나 바깥을 감싼 폴더로는 옮기지 않습니다: %s" % target)
    for name in os.listdir(target):
        if name == ".git":
            continue
        path = os.path.join(target, name)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
    files = game_files(source)
    for rel in files:
        to = os.path.join(target, rel)
        os.makedirs(os.path.dirname(to), exist_ok=True)
        shutil.copyfile(os.path.join(source, rel), to)
    left = sorted(p for p in game_files(target) if not p.startswith(".git/"))
    if left != files:
        raise RuntimeError("옮긴 뒤의 파일 목록이 docs/와 다릅니다: %s" % sorted(set(left) ^ set(files)))
    return files


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__)
        return 1
    try:
        files = publish(args[0])
    except ValueError as e:
        print("멈춤:", e)
        return 1
    print("판 번호 %s, 파일 %d개를 옮겼습니다 → %s" % (version(), len(files), os.path.realpath(args[0])))
    for rel in files:
        print("  ", rel)
    print('다음: 그 폴더에서 git add -A → git status로 확인 → git commit -m "게임 파일 %s" → 올리기' % version())
    return 0


if __name__ == "__main__":
    sys.exit(main())
