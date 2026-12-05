"""기록 형식: 판 기록(trials)과 세션 기록(sessions)을 읽고 쓰고, 다시 계산해 검증한다.

판 기록은 세 가지 길로 들어온다.
    1) 구글 시트에서 내려받은 CSV   read_trials_csv()
    2) 결과 코드                   session_from_code()
    3) 가짜 키커 시뮬레이션         simulate_session()
어느 쪽이든 Session 하나로 맞춰서 분석 코드가 똑같이 다룬다.
"""

import csv
import random

from . import DIR_CHARS
from .codec import ALPHABET, LETTERS, PID_LENGTH, decode_code, encode_code
from .engine import Engine, N_QUARTERS, TRIALS_PER_QUARTER
from .rng import fnv1a32

TRIAL_COLUMNS = [
    "pid", "dev", "q", "t", "trial", "shot", "keeper", "goal",
    "p1", "p1_hit", "p1_lvl", "p2", "p2_hit", "p2_lvl", "p3", "p3_hit", "p3_lvl",
    "gk_mode", "gk_plan", "gk_lvl", "decided_ms", "shown_ms", "touch_ms", "rt_ms", "away",
]
SESSION_COLUMNS = [
    "pid", "dev", "version", "started_at", "ended_at", "completed", "reconsent",
    "q_how", "q_changed", "q_changed_detail", "q_read",
    "goals_q1", "goals_q2", "goals_q3", "goals_q4",
    "n_per_quarter", "n_away", "resumed",
    "ua", "platform", "lang", "screen_w", "screen_h", "dpr", "inapp", "code",
]
_DIR_FIELDS = ("shot", "keeper", "p1", "p2", "p3")
_INT_FIELDS = ("q", "t", "trial", "goal", "p1_hit", "p2_hit", "p3_hit")
_OPT_NUM_FIELDS = ("decided_ms", "shown_ms", "touch_ms", "rt_ms", "away")


class Session:
    """한 사람의 한 번 참여 기록."""

    def __init__(self, pid, trials, source, label="", meta=None, dev=False, n_per_quarter=None):
        self.pid = pid
        self.trials = trials            # 판 기록(dict) 목록, 판 순서대로
        self.source = source            # "csv" | "code" | "sim"
        self.label = label              # 가짜 키커 이름 등
        self.meta = meta or {}          # 세션 기록(질문 답변 등)
        self.dev = dev
        self._n_per_quarter = n_per_quarter

    @property
    def seed(self):
        return fnv1a32(self.pid)

    @property
    def n_per_quarter(self):
        """쿼터당 판수. 따로 알려 주지 않았으면 기록에서 짐작한다.

        끝까지 간 쿼터가 있으면 그 길이, 첫 쿼터 도중에 끝난 기록이면 기본값(150판)으로 본다.
        """
        if self._n_per_quarter:
            return self._n_per_quarter
        if not self.trials:
            return 0
        longest = max(r["t"] for r in self.trials)
        if len(set(r["q"] for r in self.trials)) > 1 or longest >= TRIALS_PER_QUARTER:
            return longest
        return TRIALS_PER_QUARTER if not self.dev else longest

    @n_per_quarter.setter
    def n_per_quarter(self, value):
        self._n_per_quarter = int(value) if value else None

    @property
    def quarters(self):
        return sorted(set(r["q"] for r in self.trials))

    def quarter(self, q):
        return [r for r in self.trials if r["q"] == q]

    def column(self, name, q=None):
        return [r[name] for r in self.trials if q is None or r["q"] == q]

    @property
    def complete(self):
        n = self.n_per_quarter
        return (self.quarters == list(range(1, N_QUARTERS + 1))
                and all(len(self.quarter(q)) == n for q in self.quarters)
                and [r["trial"] for r in self.trials] == list(range(1, N_QUARTERS * n + 1)))

    def title(self):
        src = {"csv": "시트 기록", "code": "결과 코드", "sim": "가짜 키커"}.get(self.source, self.source)
        return "%s (%s%s)" % (self.pid, src, ": " + self.label if self.label else "")


def random_pid(rnd=None):
    rnd = rnd or random.SystemRandom()
    return rnd.choice(LETTERS) + "".join(rnd.choice(ALPHABET) for _ in range(PID_LENGTH - 1))


def replay(seed, shots, n_per_quarter=TRIALS_PER_QUARTER, start_quarter=1):
    """같은 시드와 슛 수열로 엔진을 다시 돌려 '나왔어야 하는' 판 기록을 만든다."""
    eng = Engine(seed, n_per_quarter=n_per_quarter, start_quarter=start_quarter)
    rows = []
    for shot in shots:
        eng.prepare()
        rows.append(eng.resolve(shot))
    return rows


def check_integrity(session):
    """기록이 엔진 규칙과 맞는지 다시 계산해 본다. 어긋난 판 번호를 항목별로 돌려준다."""
    expected = replay(session.seed, session.column("shot"), session.n_per_quarter,
                      start_quarter=session.trials[0]["q"] if session.trials else 1)
    bad = {"keeper": [], "p1": [], "p2": [], "p3": [], "gk_mode": [], "goal": [],
           "p1_lvl": [], "p2_lvl": [], "p3_lvl": [], "gk_lvl": []}
    for got, exp in zip(session.trials, expected):
        for key in bad:
            if key in got and got[key] != exp[key]:
                bad[key].append(got["trial"])
    return {"ok": not any(bad.values()), "mismatch": {k: v for k, v in bad.items() if v},
            "n_checked": min(len(session.trials), len(expected))}


def simulate_session(kicker, pid, n_per_quarter=TRIALS_PER_QUARTER, label=None, **engine_kwargs):
    """가짜 키커로 한 세션을 돌린다."""
    eng = Engine(fnv1a32(pid), n_per_quarter=n_per_quarter, **engine_kwargs)
    rows = []
    while not eng.finished:
        plan = eng.prepare()
        # 골키퍼의 표를 들여다보는 가상 키커(OracleKicker)만 엔진을 건네받는다
        shot = kicker.choose_with_engine(eng, plan) if hasattr(kicker, "choose_with_engine") else kicker.choose()
        row = eng.resolve(shot)
        kicker.observe(shot, row["goal"])
        rows.append(row)
    return Session(pid, rows, "sim", label=label if label is not None else kicker.label,
                   n_per_quarter=n_per_quarter)


def session_from_code(text):
    """결과 코드에서 세션을 복원한다. 예측기 기록은 같은 시드로 다시 계산해 채운다."""
    d = decode_code(text)
    meta = {"completed": int(d["completed"]), "reconsent": int(d["reconsent"]),
            "q_changed": "예" if d["changed"] else "아니오", "q_read": d["read"] or ""}
    if not d["has_data"]:
        return Session(d["pid"], [], "code", meta=meta, dev=d["dev"], n_per_quarter=d["n_per_quarter"])
    rows = replay(fnv1a32(d["pid"]), d["shots"], d["n_per_quarter"])
    mismatch = []
    for row, keeper in zip(rows, d["keepers"]):
        if row["keeper"] != keeper:
            mismatch.append(row["trial"])
            row["keeper"] = keeper
            row["goal"] = 1 if keeper != row["shot"] else 0
    meta["code_keeper_mismatch"] = mismatch   # 비어 있어야 정상
    return Session(d["pid"], rows, "code", meta=meta, dev=d["dev"], n_per_quarter=d["n_per_quarter"])


def code_from_session(session, completed=True, reconsent=True, changed=False, read=0, include_data=True,
                      with_total=True):
    """세션의 결과 코드. include_data=False면 게임이 자료 사용에 동의하지 않은 사람에게 주는 코드(총 골 수만 든 것)가 된다.

    with_total=False면 게임 1.2.1까지의 모양(골 수도 없는 것)으로 만든다.
    """
    goals = sum(session.column("goal")) if (with_total and not include_data) else None
    return encode_code(session.pid, session.column("shot"), session.column("keeper"),
                       len(session.quarters), session.n_per_quarter, completed=completed,
                       reconsent=reconsent, changed=changed, read=read, dev=session.dev,
                       include_data=include_data, goals=goals)


# ---------- CSV ----------

def _to_int(value, default=None):
    if value is None:
        return default
    s = str(value).strip()
    if s == "":
        return default
    if s.upper() in ("TRUE", "FALSE"):
        return 1 if s.upper() == "TRUE" else 0
    return int(float(s))


def write_trials_csv(path, sessions):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=TRIAL_COLUMNS, extrasaction="ignore")
        w.writeheader()
        for s in sessions:
            for r in s.trials:
                row = dict(r)
                row["pid"] = s.pid
                row["dev"] = int(s.dev)
                for key in _DIR_FIELDS:
                    row[key] = DIR_CHARS[r[key]]
                w.writerow(row)


def _table_rows(path, tab):
    """표를 줄마다 {칸 이름: 값}으로 읽는다. CSV면 그 파일을, 엑셀 파일(.xlsx)이면 그 안의 tab 탭을 읽는다.

    엑셀 파일은 구글 시트의 [파일 > 다운로드 > Microsoft Excel]로 받은 것이다(탭이 모두 들어 있다).
    """
    if str(path).lower().endswith(".xlsx"):
        from .xlsx import read_sheet
        table = read_sheet(path, tab)
        header = [h.strip() for h in table[0]] if table else []
        for line in table[1:]:
            yield {h: v for h, v in zip(header, line + [""] * (len(header) - len(line))) if h}
        return
    with open(path, newline="", encoding="utf-8-sig") as f:
        for raw in csv.DictReader(f):
            yield raw


def read_trials_csv(path):
    """시트에서 내려받은 판 기록(CSV, 또는 엑셀 파일의 trials 탭)을 읽는다. 같은 판이 두 번 올라와 있으면 먼저 온 것만 쓴다."""
    by_pid = {}
    dev_flag = {}
    for raw in _table_rows(path, "trials"):
        pid = (raw.get("pid") or "").strip()
        if not pid:
            continue
        row = {}
        for key in _DIR_FIELDS:
            row[key] = DIR_CHARS.index(raw[key].strip().upper())
        for key in _INT_FIELDS:
            row[key] = _to_int(raw[key])
        for key in ("p1_lvl", "p2_lvl", "p3_lvl", "gk_mode", "gk_plan"):
            row[key] = (raw.get(key) or "").strip()
        if "gk_lvl" in raw:
            row["gk_lvl"] = (raw.get("gk_lvl") or "").strip()
        else:                                   # 이 열이 없는 기록: 그 판의 골키퍼였던 예측기의 단계로 채운다
            row["gk_lvl"] = row.get(row["gk_mode"].lower() + "_lvl", "") if row["gk_mode"] in ("P1", "P2", "P3") else ""
        for key in _OPT_NUM_FIELDS:
            row[key] = _to_int(raw.get(key))
        dev_flag[pid] = dev_flag.get(pid, False) or bool(_to_int(raw.get("dev"), 0))
        by_pid.setdefault(pid, {}).setdefault(row["trial"], row)
    sessions = []
    for pid, rows in by_pid.items():
        trials = [rows[k] for k in sorted(rows)]
        sessions.append(Session(pid, trials, "csv", dev=dev_flag[pid]))
    return sessions


def write_sessions_csv(path, metas):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SESSION_COLUMNS, extrasaction="ignore")
        w.writeheader()
        for m in metas:
            w.writerow(m)


def _plain_text(value):
    """수식처럼 생긴 글(=, +, -, @로 시작)을 시트에 글자 그대로 넣으려고 붙인 맨 앞의 작은따옴표를 뗀다.

    시트는 보통 이 따옴표를 스스로 감추지만, 그대로 내려오는 경우에도 답이 원래대로 읽히게 한다.
    """
    if isinstance(value, str) and len(value) > 1 and value[0] == "'" and value[1] in "=+-@'":
        return value[1:]
    return value


def read_sessions_csv(path):
    """세션 기록(CSV, 또는 엑셀 파일의 sessions 탭)을 {참여자 ID: 기록}으로 읽는다. 같은 ID가 여러 줄이면 마지막 줄이 이긴다."""
    out = {}
    for raw in _table_rows(path, "sessions"):
        pid = (raw.get("pid") or "").strip()
        if pid:
            out.setdefault(pid, {}).update({k: _plain_text(v) for k, v in raw.items() if v not in (None, "")})
    return out
