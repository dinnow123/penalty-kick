"""골키퍼 규칙 점검 스크립트(analysis/keeper_rules.py)가 돌아가고, 핵심 결과가 유지되는지."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "analysis"))

import keeper_rules                                           # noqa: E402


def test_necklaces_counts():
    # 길이 n의 박자 패턴 수(시작 위치·좌우 바꿈을 하나로 침): 1, 1, 1, 2, 3, 5, 9, 16
    assert [len(keeper_rules.necklaces(n)) for n in range(1, 9)] == [1, 1, 1, 2, 3, 5, 9, 16]
    assert keeper_rules.necklaces(4) == ["LLLR", "LLRR"]
    assert keeper_rules.korean("LLRR") == "왼왼오오"


def cell(kind, opts, rule, n=12):
    job = (("t",), kind, opts, rule, 150, n, 4242)
    return keeper_rules.run_cell(job)[1]


def test_double_alternation_beats_the_majority_rule_but_not_the_proportional_one():
    llrr = {"pattern": "LLRR"}
    now = cell("pattern", llrr, {"min_chi": 0})
    margin2 = cell("pattern", llrr, {"min_chi": 0, "min_margin": 2})
    proportional = cell("pattern", llrr, {"min_chi": 1})
    assert cell("pattern", llrr, {}) == proportional      # 옵션을 주지 않으면 엔진의 기본값("비례")
    assert now[2] > 0.70                    # 예전 규칙(다수결): P1 골키퍼(2쿼터)를 상대로 골 70% 이상
    assert margin2[2] > 0.70                # '차이 2 이상'으로는 막지 못한다(최근 150판에서는 전체 횟수 단계가 대신 속는다)
    assert 0.42 < proportional[2] < 0.58    # 비례 기준: 무작위와 같은 수준
    assert max(now[3], margin2[3], proportional[3]) < 0.10    # P3 골키퍼(3쿼터)는 어느 규칙이든 읽어 낸다


def test_proportional_rule_still_reads_a_real_habit():
    alt70 = {"p_alt": 0.7}
    now, proportional = cell("alt", alt70, {"min_chi": 0}), cell("alt", alt70, {"min_chi": 1})
    assert now[2] < 0.36 and proportional[2] < 0.36          # 번갈아 차기 70%는 둘 다 막아 낸다(골 30%대 초반)
    assert abs(now[2] - proportional[2]) < 0.03


def test_script_runs_end_to_end(tmp_path, capsys):
    code = keeper_rules.main(["--sessions", "2", "--pattern-sessions", "1", "--max-period", "4",
                              "--workers", "1", "--out", str(tmp_path)])
    assert code == 0
    text = (tmp_path / "keeper_rules_report.md").read_text(encoding="utf-8")
    for needle in ("표 1.", "표 2.", "표 7.", "왼왼오오", "비례", "다수결", "검정 수준", "규칙을 다 아는 가상 키커"):
        assert needle in text
    capsys.readouterr()
