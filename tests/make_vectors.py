#!/usr/bin/env python3
"""Python 기준 구현의 출력을 테스트 벡터(JSON)로 저장한다.

JavaScript 구현(docs/js)은 같은 입력에 대해 이 파일과 한 글자도 다르지 않은 출력을 내야 한다.
기준 구현을 일부러 바꿨을 때만 다시 만든다:  python tests/make_vectors.py
"""

import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "analysis"))

from pk.codec import encode_code                                  # noqa: E402
from pk.reward import reward, reward_text                         # noqa: E402
from pk.engine import Engine, make_schedule, practice_schedule    # noqa: E402
from pk.kickers import make_kicker                                # noqa: E402
from pk.rng import Mulberry32, fnv1a32, sub_seed                  # noqa: E402

OUT = os.path.join(HERE, "vectors", "vectors.json")


def lr(values):
    return "".join("LR"[v] for v in values)


def bits(values):
    return "".join(str(v) for v in values)


def engine_case(name, pid, shots=None, kicker=None, n=150, block=30, options=None):
    """슛 수열(고정) 또는 가짜 키커로 엔진을 돌리고 입력과 기대 출력을 기록한다."""
    seed = fnv1a32(pid)
    eng = Engine(seed, n_per_quarter=n, block=block, predictor_options=options)
    rows = []
    i = 0
    while not eng.finished:
        eng.prepare()
        shot = shots[i] if shots is not None else kicker.choose()
        row = eng.resolve(shot)
        if kicker is not None:
            kicker.observe(shot, row["goal"])
        rows.append(row)
        i += 1
    case = {
        "name": name, "pid": pid, "seed": seed, "n_per_quarter": n, "block": block,
        "options": options or {},
        "shots": lr(r["shot"] for r in rows),
        "expect": {
            "keeper": lr(r["keeper"] for r in rows),
            "goal": bits(r["goal"] for r in rows),
            "gk_mode": ",".join(r["gk_mode"] for r in rows),
            "gk_plan": ",".join(r["gk_plan"] for r in rows),
            "gk_lvl": ",".join(r["gk_lvl"] for r in rows),
            "practice": bits(practice_schedule(seed)),
        },
    }
    for p in ("p1", "p2", "p3"):
        case["expect"][p] = lr(r[p] for r in rows)
        case["expect"][p + "_lvl"] = ",".join(r[p + "_lvl"] for r in rows)
    return case


def main():
    rnd = random.Random(20261205)
    data = {"about": "Python 기준 구현(analysis/pk)이 만든 대조용 벡터. tests/make_vectors.py로 생성."}

    data["rng"] = []
    for seed in (0, 1, 12345, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 20261205):
        r = Mulberry32(seed)
        u32 = [r.next_u32() for _ in range(8)]
        r2 = Mulberry32(seed)
        below = [r2.below(n) for n in (2, 3, 5, 30, 150, 1000, 65536, 1 << 20)]
        r3 = Mulberry32(seed)
        items = list(range(30))
        r3.shuffle(items)
        data["rng"].append({"seed": seed, "u32": u32, "below_args": [2, 3, 5, 30, 150, 1000, 65536, 1 << 20],
                            "below": below, "shuffle30": items,
                            "sub_seeds": [sub_seed(seed, i) for i in range(6)]})

    data["fnv1a32"] = [{"text": t, "hash": fnv1a32(t)} for t in
                       ("A2345678", "ABCD2345", "ZZZZ9999", "KQ7M2XPA", "PENALTYK", "H")]

    data["schedule"] = []
    for seed, n, block, total in ((1, 150, 30, 75), (2, 150, 30, 83), (3, 150, 30, 0), (4, 150, 30, 150),
                                  (5, 150, 30, 91), (6, 20, 30, 10), (7, 45, 30, 22), (8, 7, 30, 3), (9, 150, 30, 149)):
        data["schedule"].append({"seed": seed, "n": n, "block": block, "total_saves": total,
                                 "schedule": bits(make_schedule(n, block, total, Mulberry32(seed)))})

    cases = []
    kinds = ["random", "alt70", "pattern", "wsls80", "learner", "biased"]
    pids = ["KQ7M2XPA", "B3HT9WQ2", "ZZZZ9999", "A2345678", "MNPQ2R7S", "HJKL4567"]
    for kind, pid in zip(kinds, pids):
        cases.append(engine_case("full-" + kind, pid, kicker=make_kicker(kind, seed=fnv1a32(pid) % 1000)))
    # 경계 상황: 한쪽만, 완전 교대, 짧은 개발용 판수, 홀수 판수
    cases.append(engine_case("all-left", "LLLL2222", shots=[0] * 600))
    cases.append(engine_case("all-right", "RRRR3333", shots=[1] * 600))
    cases.append(engine_case("strict-alternation", "ALTA4444", shots=[i % 2 for i in range(600)]))
    cases.append(engine_case("dev-20", "DEVA5555", shots=[rnd.getrandbits(1) for _ in range(80)], n=20))
    cases.append(engine_case("dev-odd-7", "DEVB6666", shots=[rnd.getrandbits(1) for _ in range(28)], n=7))
    cases.append(engine_case("dev-45", "DEVC7777", shots=[rnd.getrandbits(1) for _ in range(180)], n=45))
    # 옵션을 바꾼 경우: 예전 방식(첫 판부터 누적)과 더 짧은 범위(최근 60판)
    cumulative = {"P1": {"window": None}, "P2": {"window": None}, "P3": {"window": None}}
    cases.append(engine_case("cumulative-switcher", "WNDA8888", kicker=make_kicker("switcher", seed=8), options=cumulative))
    cases.append(engine_case("cumulative-wsls80", "WNDB9999", kicker=make_kicker("wsls80", seed=9), options=cumulative))
    window60 = {"P1": {"window": 60}, "P2": {"window": 60}, "P3": {"window": 60}}
    cases.append(engine_case("window60-switcher", "WNDC2222", kicker=make_kicker("switcher", seed=10), options=window60))
    cases.append(engine_case("window60-pattern", "WNDD3333", kicker=make_kicker("pattern_noisy", seed=11), options=window60))
    # 문맥을 쓰는 기준(차이² >= min_chi × 횟수)을 바꾼 경우. 게임의 기본값은 1("비례" 기준)이고,
    # 0은 예전 규칙(조금이라도 많은 쪽)이다. 옵션이 양쪽에서 같게 도는지 본다.
    majority = {"P1": {"min_chi": 0}, "P2": {"min_chi": 0}, "P3": {"min_chi": 0}}
    for kind, pid in (("pattern", "CHAA2222"), ("alt60", "CHBB3333"), ("learner", "CHCC4444"), ("wsls80", "CHDD5555")):
        cases.append(engine_case("majority-" + kind, pid, kicker=make_kicker(kind, seed=fnv1a32(pid) % 1000),
                                 options=majority))
    strict = {"P1": {"min_chi": 3.84}, "P2": {"min_chi": 3.84}, "P3": {"min_chi": 3.84}}
    cases.append(engine_case("chi384-alt60", "CHFF7777", kicker=make_kicker("alt60", seed=13), options=strict))
    mixed = {"P1": {"min_chi": 0.5, "min_margin": 2}, "P2": {"min_chi": 2}, "P3": {"min_chi": 0.5, "window": 90}}
    cases.append(engine_case("chi-mixed-random", "CHEE6666", kicker=make_kicker("random", seed=12), options=mixed))
    data["engine"] = cases

    data["codec"] = []
    for pid, n in (("KQ7M2XPA", 150), ("B3HT9WQ2", 150), ("DEVA5555", 20), ("DEVB6666", 7)):
        total = 4 * n
        shots = [rnd.getrandbits(1) for _ in range(total)]
        keepers = [rnd.getrandbits(1) for _ in range(total)]
        for kw in ({"completed": True, "reconsent": True, "changed": True, "read": 5, "dev": n != 150},
                   {"completed": True, "reconsent": True, "changed": False, "read": 0, "dev": False},
                   {"completed": True, "reconsent": False, "changed": False, "read": 7, "dev": False,
                    "include_data": False},
                   # 자료 사용에 동의하지 않은 사람의 코드: 판 기록 없이 총 골 수만 담는다
                   {"completed": True, "reconsent": False, "changed": False, "read": 0, "dev": n != 150,
                    "include_data": False, "goals": sum(1 for a, b in zip(shots, keepers) if a != b)}):
            data["codec"].append({"pid": pid, "n_quarters": 4, "n_per_quarter": n, "shots": lr(shots),
                                  "keepers": lr(keepers), "args": kw,
                                  "code": encode_code(pid, shots, keepers, 4, n, **kw)})
    for pid, n, goals in (("KQ7M2XPA", 150, 0), ("KQ7M2XPA", 150, 600), ("DEVB6666", 7, 28)):
        kw = {"completed": True, "reconsent": False, "changed": False, "read": 0, "dev": n != 150,
              "include_data": False, "goals": goals}
        data["codec"].append({"pid": pid, "n_quarters": 4, "n_per_quarter": n, "shots": "", "keepers": "", "args": kw,
                              "code": encode_code(pid, [], [], 4, n, **kw)})

    data["reward"] = [dict(reward(goals), text=reward_text(goals)) for goals in (0, 1, 67, 302, 333, 600)]

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0, separators=(",", ":"))
        f.write("\n")
    print("저장:", OUT, "(%d KB, 엔진 사례 %d개)" % (os.path.getsize(OUT) // 1024, len(cases)))


if __name__ == "__main__":
    main()
