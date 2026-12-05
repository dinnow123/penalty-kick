"""엑셀 파일(.xlsx)에서 탭 하나를 표로 꺼낸다.

구글 시트의 [파일 > 다운로드 > Microsoft Excel(.xlsx)]로 받은 파일을 읽으려는 것이다. 이 파일 하나에
탭이 모두 들어 있어서, 탭마다 CSV를 따로 내려받지 않아도 된다. 표준 라이브러리만 쓴다(패키지 설치 없음).

값은 모두 글자로 돌려준다. 숫자 칸은 화면에 보이는 모양으로 되돌린다(파일 안에는 1이 "1.0"으로 들어 있다).
수식처럼 생긴 글을 글자 그대로 두려고 붙인 맨 앞의 작은따옴표는 파일 안에서 서식으로만 남으므로 값에는 없다.
"""

import re
import xml.etree.ElementTree as ET
import zipfile

_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _column(ref):
    """칸 주소("AB12")의 열 번호(0부터)."""
    n = 0
    for ch in re.match(r"[A-Za-z]+", ref).group(0).upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _number(text):
    """숫자 칸의 글자를 화면에 보이는 모양으로: "150.0" → "150". 정수가 아니면 그대로 둔다."""
    s = (text or "").strip()
    if re.fullmatch(r"-?\d+", s):
        return s
    try:
        value = float(s)
    except ValueError:
        return s
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return s


def _parts(book):
    """[(탭 이름, 파일 안의 경로)]를 탭 순서대로."""
    workbook = ET.fromstring(book.read("xl/workbook.xml"))
    rels = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
    target = {r.get("Id"): r.get("Target") for r in rels.iter(_PKG + "Relationship")}
    out = []
    for sheet in workbook.iter(_MAIN + "sheet"):
        where = target[sheet.get(_REL + "id")]
        out.append((sheet.get("name"), where.lstrip("/") if where.startswith("/") else "xl/" + where))
    return out


def sheet_names(path):
    with zipfile.ZipFile(path) as book:
        return [name for name, _ in _parts(book)]


def read_sheet(path, name):
    """탭 name을 줄의 목록(줄마다 글자의 목록)으로 읽는다. 빈 탭이면 빈 목록. 그 탭이 없으면 ValueError."""
    with zipfile.ZipFile(path) as book:
        parts = dict(_parts(book))
        if name not in parts:
            raise ValueError("엑셀 파일에 '%s' 탭이 없습니다: %s (있는 탭: %s)" % (name, path, ", ".join(parts) or "없음"))
        shared = []
        if "xl/sharedStrings.xml" in book.namelist():
            for item in ET.fromstring(book.read("xl/sharedStrings.xml")).iter(_MAIN + "si"):
                shared.append("".join(t.text or "" for t in item.iter(_MAIN + "t")))
        root = ET.fromstring(book.read(parts[name]))
    rows = {}
    for row in root.iter(_MAIN + "row"):
        cells = {}
        for k, cell in enumerate(row.iter(_MAIN + "c")):
            kind, v = cell.get("t"), cell.find(_MAIN + "v")
            if kind == "inlineStr":
                value = "".join(t.text or "" for t in cell.iter(_MAIN + "t"))
            elif v is None or v.text is None:
                continue
            elif kind == "s":
                value = shared[int(v.text)]
            elif kind == "b":
                value = "TRUE" if v.text.strip() == "1" else "FALSE"
            elif kind in ("str", "e", "d"):
                value = v.text
            else:
                value = _number(v.text)
            cells[_column(cell.get("r")) if cell.get("r") else k] = value
        if cells:
            rows[int(row.get("r")) if row.get("r") else len(rows) + 1] = cells
    if not rows:
        return []
    width = max(max(cells) for cells in rows.values()) + 1
    return [[rows.get(r, {}).get(c, "") for c in range(width)] for r in range(1, max(rows) + 1)]
