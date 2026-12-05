"""자료 모으기: 시트에서 내려받은 CSV와 결과 코드를 합쳐 '분석해도 되는 세션' 목록을 만든다.

원칙
    - 실습 설명을 들은 뒤 자료 사용에 동의하지 않은 사람의 기록은 어떤 경우에도 분석하지 않는다.
    - 재동의 기록이 아예 없는 기록(끝까지 하지 않은 경우 등)은 기본으로 빼고, 본인 시험용으로만 넣을 수 있다.
    - 개발 모드(?dev=1) 기록은 기본으로 뺀다.
    - 같은 사람의 기록이 시트와 결과 코드 양쪽에 있으면 서로 맞는지 대조한다.
"""

from .codec import find_codes, unreadable_lines
from .records import read_sessions_csv, read_trials_csv, session_from_code

YES = ("1", "TRUE", "Y", "YES", "예")
NO = ("0", "FALSE", "N", "NO", "아니오")


def _flag(value):
    """예/아니오로 읽히면 True/False, 비어 있거나 모르겠으면 None."""
    text = str(value if value is not None else "").strip().upper()
    if text in YES:
        return True
    if text in NO:
        return False
    try:
        return bool(int(float(text)))
    except ValueError:
        return None


class Dataset:
    def __init__(self):
        self.sessions = []      # 분석할 세션
        self.log = []           # 참여자별 포함/제외 기록
        self.problems = []      # 풀지 못한 코드 등

    @property
    def included(self):
        return [e for e in self.log if e["included"]]

    @property
    def excluded(self):
        return [e for e in self.log if not e["included"]]


def read_codes(path):
    """결과 코드 파일(한 줄에 하나가 기본)을 읽어 (세션 목록, 풀지 못한 줄 목록)을 돌려준다."""
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    found = find_codes(text)
    sessions = []
    for code, _ in found:
        s = session_from_code(code)
        s.meta["code"] = code
        sessions.append(s)
    return sessions, unreadable_lines(text, found)


def cross_check(csv_session, code_session):
    """시트 기록과 결과 코드의 슛·골키퍼 방향이 같은지 본다. 어긋난 판 번호 목록."""
    by_trial = {r["trial"]: r for r in code_session.trials}
    bad = []
    for r in csv_session.trials:
        c = by_trial.get(r["trial"])
        if c is not None and (c["shot"] != r["shot"] or c["keeper"] != r["keeper"]):
            bad.append(r["trial"])
    return bad


def load_dataset(trials=(), sessions=(), codes=(), include_dev=False, include_incomplete=False):
    """파일들을 읽어 Dataset을 만든다. trials/sessions/codes는 파일 경로 목록."""
    data = Dataset()
    csv_sessions = {}
    order = []
    for path in trials:
        for s in read_trials_csv(path):
            if s.pid not in csv_sessions:
                order.append(s.pid)
                csv_sessions[s.pid] = s
            elif len(s.trials) > len(csv_sessions[s.pid].trials):
                csv_sessions[s.pid] = s
    metas = {}
    for path in sessions:
        for pid, m in read_sessions_csv(path).items():
            metas.setdefault(pid, {}).update(m)
            if pid not in order:
                order.append(pid)
    code_sessions = {}
    for path in codes:
        found, bad = read_codes(path)
        for s in found:
            code_sessions[s.pid] = s
            if s.pid not in order:
                order.append(s.pid)
        data.problems.extend("%s: 풀지 못한 코드 → %s" % (path, line[:40] + ("…" if len(line) > 40 else ""))
                             for line in bad)

    for pid in order:
        csv_s, code_s, meta = csv_sessions.get(pid), code_sessions.get(pid), metas.get(pid, {})
        if csv_s is not None and meta.get("n_per_quarter"):
            csv_s.n_per_quarter = int(float(meta["n_per_quarter"]))
        elif csv_s is not None and code_s is not None:
            csv_s.n_per_quarter = code_s.n_per_quarter

        consent = _flag(meta.get("reconsent"))
        if code_s is not None:
            if not code_s.meta.get("reconsent"):
                consent = False                       # 어느 한쪽이라도 '동의 안 함'이면 쓰지 않는다
            elif consent is None:
                consent = True
        dev = bool((csv_s and csv_s.dev) or (code_s and code_s.dev) or _flag(meta.get("dev")))

        chosen = None
        if csv_s is not None and csv_s.complete:
            chosen = csv_s
        elif code_s is not None and code_s.trials:
            chosen = code_s
        elif csv_s is not None and csv_s.trials:
            chosen = csv_s
        mismatch = None
        if csv_s is not None and code_s is not None and code_s.trials:
            mismatch = cross_check(csv_s, code_s)

        entry = {"pid": pid, "in_sheet": csv_s is not None, "in_code": code_s is not None,
                 "source": chosen.source if chosen else "", "n_trials": len(chosen.trials) if chosen else 0,
                 "complete": bool(chosen and chosen.complete), "dev": dev, "consent": consent,
                 "cross_mismatch": mismatch, "included": False, "reason": ""}
        if consent is False:
            entry["reason"] = "설명을 들은 뒤 자료 사용에 동의하지 않음"
            if csv_s is not None and csv_s.trials:
                # 지워 달라는 요청이 서버에 닿지 않은 경우(연결이 끊긴 채 창을 닫음 등). 손으로 지워야 한다.
                data.problems.append(
                    "%s: 자료 사용에 동의하지 않은 참여자인데 시트에 판 기록이 %d줄 남아 있습니다. "
                    "시트(trials)에서 이 참여자의 줄을 지워 주세요. 분석에는 쓰지 않았습니다." % (pid, len(csv_s.trials)))
        elif chosen is None:
            entry["reason"] = "판 기록 없음"
        elif dev and not include_dev:
            entry["reason"] = "개발 모드 기록"
        elif consent is None and not include_incomplete:
            entry["reason"] = "재동의 기록 없음(끝까지 하지 않았거나 세션 기록·결과 코드가 없음)"
        else:
            entry["included"] = True
            if consent is None:
                entry["reason"] = "재동의 기록 없이 포함(본인 시험용)"
            elif not chosen.complete:
                entry["reason"] = "일부 판 기록만 있음"
            merged = dict(code_s.meta) if code_s is not None else {}
            merged.update(meta)                        # 시트의 세션 기록이 더 자세하므로 우선
            if mismatch is not None:
                merged["cross_mismatch"] = mismatch
            chosen.meta = merged
            chosen.dev = dev
            if str(meta.get("version", "")) == "sim":
                chosen.label = str(meta.get("q_how", ""))
            data.sessions.append(chosen)
        data.log.append(entry)
    return data
