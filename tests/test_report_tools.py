"""보고서의 전체 요약 숫자를 다시 계산하는 도구(tools/report/summary_numbers.py)를 본다.

이 도구는 쿼터별 표(quarters.csv)를 읽는데, 표의 백분율은 소수 한 자리로 반올림되어 있다. 반올림된 값으로 평균과
부호 뒤집기 검정을 하면 끝자리가 달라지고 동률이 깨져 p가 달라진다(2026-12-20에 겪음). 그래서 도구가 분석 코드의
반올림하지 않은 값과 똑같은 값을 되찾아 쓰는지, 그렇게 하지 못한 줄에는 표시를 하는지를 여기서 지킨다.
"""

import copy
import os
import random
import sys
from fractions import Fraction

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools", "report"))

import summary_numbers as sn                                            # noqa: E402
from pk.analysis import analyze_session                                 # noqa: E402
from pk.kickers import make_kicker                                      # noqa: E402
from pk.metrics import sign_flip_test                                   # noqa: E402
from pk.records import random_pid, simulate_session, write_trials_csv   # noqa: E402
from pk.report import quarter_table, write_csv                          # noqa: E402
from test_xlsx import make_xlsx, table_of                               # noqa: E402

KINDS = ("learner", "random", "alt70", "wsls80", "pattern")      # 마지막은 3·4쿼터에 골이 없다(값이 없는 칸이 생긴다)
HIT_KEYS = ("N1", "N3", "P1", "P3", "K5")


@pytest.fixture(scope="module")
def material(tmp_path_factory):
    folder = tmp_path_factory.mktemp("report_numbers")
    rnd = random.Random(11)
    sessions = [simulate_session(make_kicker(kind, seed=5), random_pid(rnd)) for kind in KINDS]
    for s in sessions:
        for row in s.trials:
            row["rt_ms"] = rnd.randint(60, 900)
    results = [analyze_session(s, n_shuffle=0) for s in sessions]
    quarters = str(folder / "quarters.csv")
    write_csv(quarters, *quarter_table(results))
    trials_csv = str(folder / "trials.csv")
    write_trials_csv(trials_csv, sessions)
    xlsx = str(folder / "kick.xlsx")
    make_xlsx(xlsx, [("시트1", []), ("trials", table_of(trials_csv))])
    order = [s.pid for s in sessions]
    return {"order": order, "results": {r["pid"]: r for r in results}, "quarters": quarters, "xlsx": xlsx,
            "table": sn.load_quarters(quarters), "trials": sn.read_trials(xlsx, order)}


def test_values_match_the_unrounded_analysis(material):
    values, rounded = sn.exact_values(material["table"], material["order"], material["trials"])
    assert rounded == set()
    empty = 0
    for pid in material["order"]:
        for q, e in material["results"][pid]["quarters"].items():
            for name in HIT_KEYS:
                k, n = e["hit"][name]
                assert values[(name, pid, q)] == Fraction(100 * k, n)
            assert values[("골", pid, q)] == Fraction(100 * e["goals"], e["n"])
            assert float(values[("LZ", pid, q)]) == pytest.approx(e["lz"]["norm"], abs=1e-12)
            assert float(values[("반대", pid, q)]) == pytest.approx(100 * e["alt"], abs=1e-9)
            assert float(values[("왼쪽", pid, q)]) == pytest.approx(100 * e["left"], abs=1e-9)
            assert values[("시간", pid, q)] == Fraction(e["rt_median"])
            for name, ratio, count in (("골뒤", "win_stay", "n_win"), ("선방뒤", "lose_shift", "n_lose")):
                if e[count]:
                    assert float(values[(name, pid, q)]) == pytest.approx(100 * e[ratio], abs=1e-9)
                    assert values[(name, pid, q)].denominator <= e[count]
                else:
                    assert (name, pid, q) not in values
                    empty += 1
    assert empty >= 2                         # 값이 없는 칸(골이 없던 쿼터)도 실제로 거쳤다


def test_rounded_table_values_would_differ(material):
    """표의 값은 반올림되어 있어서 그대로 쓰면 평균이 달라진다(되찾은 값을 써야 하는 까닭)."""
    values, _ = sn.exact_values(material["table"], material["order"], material["trials"])
    differ = 0
    for (name, pid, q), v in values.items():
        column = next(c for n, c, _ in sn.KEYS if n == name)
        shown = Fraction(material["table"][(pid, q)][column])
        assert abs(v - shown) <= (Fraction(1) if name == "시간" else Fraction(1, 1000) if name == "LZ" else Fraction(1, 10))
        differ += v != shown
    assert differ > 20


def test_without_trials_the_outcome_habits_are_marked_as_rounded(material):
    full, _ = sn.exact_values(material["table"], material["order"], material["trials"])
    values, rounded = sn.exact_values(material["table"], material["order"], None)
    assert rounded == {"골뒤", "선방뒤", "시간"}
    for key, v in full.items():
        if key[0] not in rounded:
            assert values[key] == v                      # 횟수를 되찾을 수 있는 지표는 판 기록이 없어도 정확하다
    assert set(values) == set(full)


def test_table_and_trials_from_different_data_are_refused(material):
    trials = copy.deepcopy(material["trials"])
    row = trials[material["order"][1]][200]
    row["goal"] = str(1 - int(float(row["goal"])))
    with pytest.raises(SystemExit, match="맞지 않습니다"):
        sn.exact_values(material["table"], material["order"], trials)

    table = copy.deepcopy(material["table"])
    table[(material["order"][0], 2)]["N1 적중률(%)"] = "58.5"          # 150판에서는 나올 수 없는 값
    with pytest.raises(SystemExit, match="맞지 않습니다"):
        sn.exact_values(table, material["order"], material["trials"])

    table = copy.deepcopy(material["table"])
    cell = table[(material["order"][2], 3)]
    cell["골"] = str(int(cell["골"]) + 1)                              # 표의 골 수가 판 기록과 다름
    with pytest.raises(SystemExit, match="판수·골"):
        sn.exact_values(table, material["order"], material["trials"])


def test_count_back():
    assert sn.count_back("58.7", 150) == 88
    assert sn.count_back("59.3", 150) == 89
    assert sn.count_back("58.0", 150) == 87
    assert sn.count_back("100.0", 150) == 150
    assert sn.count_back("0.0", 150) == 0
    assert sn.count_back("46.3", 149) == 69
    assert sn.count_back("58.5", 150) is None
    for n in (12, 149, 150):
        for k in range(n + 1):
            assert sn.count_back(str(round(100 * (k / n), 1)), n) == k


def test_sign_flip_counts_ties_exactly():
    # 네 사람의 적중 수가 +1, +1, +3, −1판 변했다(150판 기준). 합이 관찰값(4판)과 같은 경우까지 세면 16가지 중 8가지다.
    exact = [Fraction(100 * d, 150) for d in (1, 1, 3, -1)]
    assert sn.exact_sign_flip(exact) == (8, 16)
    assert sign_flip_test(exact)["p"] == 0.5
    # 같은 변화를 표의 반올림된 백분율로 적으면(87→88판은 58.0→58.7, 88→89판은 58.7→59.3) 동률이 깨진다.
    shown = [58.7 - 58.0, 59.3 - 58.7, 62.0 - 60.0, 58.7 - 59.3]
    assert sign_flip_test(shown)["p"] == 6 / 16

    assert sn.exact_sign_flip([Fraction(1, 3), Fraction(2, 3), Fraction(-1)]) == (8, 8)       # 관찰한 합이 0이면 p = 1
    assert sn.exact_sign_flip([Fraction(1, 2)] * 5) == (2, 32)
    rnd = random.Random(3)
    for _ in range(30):
        diffs = [Fraction(rnd.randint(-40, 40), rnd.choice((149, 150, 73, 77))) for _ in range(rnd.randint(1, 9))]
        count, total = sn.exact_sign_flip(diffs)
        assert count / total == pytest.approx(sign_flip_test(diffs)["p"])


def test_main_prints_numbers_from_unrounded_values(material, monkeypatch, capsys):
    monkeypatch.setattr(sn, "read_order", lambda: list(material["order"]))
    assert sn.main(["--quarters", material["quarters"], "--xlsx", material["xlsx"], "--apart", "5"]) == 0
    out = capsys.readouterr().out
    assert "≈" not in out
    assert "== 쿼터별 평균과 변화(반올림하지 않은 값으로 계산): 5명" in out
    assert "4명(참여자 5 제외)" in out

    people = material["order"]
    results = material["results"]
    rates = {q: [Fraction(100 * results[p]["quarters"][q]["hit"]["N1"][0], results[p]["quarters"][q]["hit"]["N1"][1])
                 for p in people] for q in (1, 2)}
    diffs = [b - a for a, b in zip(rates[1], rates[2])]
    count, total = sn.exact_sign_flip(diffs)
    line = next(text for text in out.splitlines() if text.startswith(" N1 "))
    assert line.startswith(" N1   %.2f / %.2f" % (float(sum(rates[1]) / 5), float(sum(rates[2]) / 5)))
    assert "1→2 %+.2f (↓%d ↑%d, p=%.4f)" % (float(sum(diffs) / 5), sum(d < 0 for d in diffs), sum(d > 0 for d in diffs),
                                           count / total) in line
    win = next(text for text in out.splitlines() if text.startswith(" 골뒤"))
    assert "명)" in win                                      # 값이 없는 사람이 있으면 몇 명의 평균인지 적는다

    assert sn.main(["--quarters", material["quarters"]]) == 0          # 판 기록 없이
    out = capsys.readouterr().out
    assert "≈골뒤" in out and "≈선방뒤" in out and "≈시간" in out and "≈N1" not in out
    assert "반올림된 값으로 계산했다" in out
