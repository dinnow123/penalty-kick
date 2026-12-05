"""시트를 엑셀 파일(.xlsx)로 내려받은 것을 분석 코드가 CSV와 똑같이 읽는지 본다.

여기서 만드는 엑셀 파일은 구글 시트가 내보내는 모양을 흉내 낸 것이다(실제 시트에서 받은 파일로 확인한 모양):
첫 탭은 빈 탭, 글자는 공유 문자열, 숫자는 "150.0" 모양, 빈칸은 값 없는 칸이거나 아예 빠져 있음.
"""

import csv
import os
import random
import re
import zipfile
from xml.sax.saxutils import escape

import pytest

from pk.kickers import make_kicker
from pk.records import (random_pid, read_sessions_csv, read_trials_csv, simulate_session, write_sessions_csv,
                        write_trials_csv)
from pk.xlsx import _number, read_sheet, sheet_names

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def letters(c):
    out = ""
    c += 1
    while c:
        c, rest = divmod(c - 1, 26)
        out = chr(65 + rest) + out
    return out


def make_xlsx(path, tabs, absolute=False):
    """tabs: [(탭 이름, 줄의 목록)]. 줄의 값은 모두 글자이고, 머리글 아래의 정수 모양 값은 숫자 칸으로 넣는다."""
    shared, index = [], {}
    sheets = []
    for name, table in tabs:
        rows = []
        for r, line in enumerate(table, 1):
            cells = []
            for c, value in enumerate(line):
                at = letters(c) + str(r)
                if value == "":
                    if r % 2:
                        cells.append('<c r="%s" s="2"/>' % at)                 # 값 없는 칸(짝수 줄에서는 아예 뺀다)
                elif r > 1 and re.fullmatch(r"-?\d+", value):
                    cells.append('<c r="%s" s="1"><v>%s.0</v></c>' % (at, value))
                else:
                    if value not in index:
                        index[value] = len(shared)
                        shared.append(value)
                    cells.append('<c r="%s" s="1" t="s"><v>%d</v></c>' % (at, index[value]))
            rows.append('<row r="%d">%s</row>' % (r, "".join(cells)))
        data = "<sheetData>%s</sheetData>" % "".join(rows) if rows else "<sheetData/>"
        sheets.append((name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                             '<worksheet xmlns="%s" xmlns:r="%s">%s</worksheet>' % (MAIN, REL, data)))
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    workbook = head + '<workbook xmlns="%s" xmlns:r="%s"><workbookPr/><sheets>%s</sheets></workbook>' % (
        MAIN, REL, "".join('<sheet state="visible" name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(name), i + 1, i + 5)
                           for i, (name, _) in enumerate(sheets)))
    where = "/xl/worksheets/sheet%d.xml" if absolute else "worksheets/sheet%d.xml"
    rels = head + '<Relationships xmlns="%s"><Relationship Id="rId3" Type="%s/sharedStrings" Target="sharedStrings.xml"/>%s' \
                  '</Relationships>' % (PKG, REL, "".join(
                      '<Relationship Id="rId%d" Type="%s/worksheet" Target="%s"/>' % (i + 5, REL, where % (i + 1))
                      for i in range(len(sheets))))
    strings = head + '<sst xmlns="%s" count="%d" uniqueCount="%d">%s</sst>' % (
        MAIN, len(shared), len(shared), "".join('<si><t xml:space="preserve">%s</t></si>' % escape(text) for text in shared))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/sharedStrings.xml", strings)
        for i, (_, text) in enumerate(sheets):
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), text)


def table_of(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.reader(f))


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """가짜 키커 두 명의 기록을 CSV 두 개와 엑셀 파일 하나로."""
    folder = tmp_path_factory.mktemp("xlsx")
    rnd = random.Random(11)
    sessions = [simulate_session(make_kicker(kind, seed=5), random_pid(rnd)) for kind in ("alt70", "wsls80")]
    metas = [
        {"pid": sessions[0].pid, "dev": 0, "version": "1.1.0", "completed": 1, "reconsent": 1, "q_how": "=1+1 처럼 찼어요",
         "q_changed": "예", "q_changed_detail": "쉼표, 그리고 줄\n바꿈 <뒤> & 따옴표 \"", "q_read": 5,
         "n_per_quarter": sessions[0].n_per_quarter},
        {"pid": sessions[1].pid, "dev": 0, "version": "1.1.0", "completed": 1, "reconsent": 1, "q_how": "-_- 그냥 번갈아",
         "q_changed": "아니오", "q_read": 2, "n_per_quarter": sessions[1].n_per_quarter},
    ]
    trials, meta = str(folder / "trials.csv"), str(folder / "sessions.csv")
    write_trials_csv(trials, sessions)
    write_sessions_csv(meta, metas)
    book = str(folder / "kick.xlsx")
    make_xlsx(book, [("시트1", []), ("sessions", table_of(meta)), ("trials", table_of(trials)),
                     ("uploads", [["received_at", "pid"], ["2026-12-11T05:00:00.000Z", sessions[0].pid]])])
    return {"trials": trials, "sessions": meta, "xlsx": book, "pids": [s.pid for s in sessions], "folder": folder}


def test_tabs_are_found_in_order(files):
    assert sheet_names(files["xlsx"]) == ["시트1", "sessions", "trials", "uploads"]
    assert read_sheet(files["xlsx"], "시트1") == []
    with pytest.raises(ValueError, match="'없는탭' 탭이 없습니다"):
        read_sheet(files["xlsx"], "없는탭")


def test_table_comes_back_as_written(files, tmp_path):
    """머리글, 숫자의 모양(150.0 → 150), 빈칸의 자리, 여러 줄 글이 그대로 돌아온다."""
    want = table_of(files["trials"])
    assert len(want) == 1201 and read_sheet(files["xlsx"], "trials") == want
    want = table_of(files["sessions"])
    got = read_sheet(files["xlsx"], "sessions")
    assert [line + [""] * (len(want[0]) - len(line)) for line in got] == want
    # 26번째 칸을 넘는 칸(AA, AB …)과 중간의 빈 줄
    wide = [["c%d" % i for i in range(30)], [""] * 30, [""] * 26 + ["x", "", "12", "끝"], ["a"] + [""] * 29]
    book = str(tmp_path / "wide.xlsx")
    make_xlsx(book, [("wide", wide)])
    assert read_sheet(book, "wide") == wide


def test_number_shapes():
    assert [_number(x) for x in ("1.0", "150.0", "0.0", "-3.0", "42", "1.7334E12", "0.5", " 7.0 ", "abc", "")] == \
        ["1", "150", "0", "-3", "42", "1733400000000", "0.5", "7", "abc", ""]


def test_records_from_xlsx_equal_records_from_csv(files):
    from_csv = read_trials_csv(files["trials"])
    from_xlsx = read_trials_csv(files["xlsx"])
    assert [s.pid for s in from_xlsx] == files["pids"]
    assert [(s.pid, s.dev, s.trials) for s in from_xlsx] == [(s.pid, s.dev, s.trials) for s in from_csv]
    assert len(from_xlsx[0].trials) == 600
    metas = read_sessions_csv(files["xlsx"])
    assert metas == read_sessions_csv(files["sessions"])
    assert metas[files["pids"][0]]["q_how"] == "=1+1 처럼 찼어요"
    assert metas[files["pids"][0]]["q_changed_detail"] == "쉼표, 그리고 줄\n바꿈 <뒤> & 따옴표 \""
    assert metas[files["pids"][1]]["q_how"] == "-_- 그냥 번갈아" and metas[files["pids"][1]]["q_read"] == "2"


def test_other_file_layouts_are_read(files, tmp_path):
    """탭 파일의 자리를 절대 경로로 적은 파일도 읽는다."""
    book = str(tmp_path / "other.xlsx")
    make_xlsx(book, [("trials", table_of(files["trials"])[:31])], absolute=True)
    got = read_trials_csv(book)
    assert [(s.pid, len(s.trials)) for s in got] == [(files["pids"][0], 30)]


def test_analyze_takes_one_xlsx_file(files, capsys):
    import analyze
    out = str(files["folder"] / "out")
    assert analyze.main(["--xlsx", files["xlsx"], "--out", out, "--shuffles", "10", "--no-figures"]) == 0
    printed = capsys.readouterr().out
    assert "읽은 참여자 2명 → 분석 2명, 제외 0건" in printed
    with open(os.path.join(out, "summary.csv"), encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert [r[0] for r in rows[1:]] == files["pids"]
    with open(os.path.join(out, "report.md"), encoding="utf-8") as f:
        assert "다시 계산한 값과 모두 일치" in f.read()


def test_analyze_says_what_is_wrong_with_the_file(files, tmp_path, capsys):
    import analyze
    book = str(tmp_path / "half.xlsx")
    make_xlsx(book, [("시트1", []), ("trials", table_of(files["trials"])[:5])])
    with pytest.raises(SystemExit):
        analyze.main(["--xlsx", book, "--out", str(tmp_path / "out"), "--no-figures"])
    assert "sessions 탭이 없습니다" in capsys.readouterr().err
    text = str(tmp_path / "text.xlsx")
    with open(text, "w", encoding="utf-8") as f:
        f.write("pid,trial\n")
    with pytest.raises(SystemExit):
        analyze.main(["--xlsx", text, "--out", str(tmp_path / "out"), "--no-figures"])
    assert "엑셀 파일(.xlsx)로 읽을 수 없습니다" in capsys.readouterr().err
