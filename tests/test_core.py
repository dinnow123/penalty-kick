"""기준 구현(Python)의 성질 검사: 난수, 예측기, 엔진, 결과 코드, 지표."""

import json
import os
import random

import pytest

from pk.codec import (ALPHABET, clean_code, code_length, decode_code, encode_code, find_codes, is_valid_pid)
from pk.engine import Engine, make_schedule, practice_schedule
from pk.kickers import KICKER_KINDS, make_kicker
from pk.metrics import (alternation_rate, binom_test, lz76, lz_normalized, online_hits, rate,
                        run_lengths, shuffle_test, sign_flip_test, win_stay_lose_shift)
from pk.predictor import ContextPredictor
from pk.records import (check_integrity, code_from_session, random_pid, read_trials_csv,
                        session_from_code, simulate_session, write_trials_csv)
from pk.reward import REWARD_BASE, REWARD_PER_GOAL, reward, reward_text, won
from pk.rng import Mulberry32, fnv1a32, sub_seed

VECTORS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vectors", "vectors.json")


# ---------- 난수 ----------

def test_rng_known_values():
    # JavaScript의 mulberry32로 직접 뽑아 확인한 값
    r = Mulberry32(12345)
    assert [r.next_u32() for _ in range(5)] == [4207900869, 1317490944, 2079646450, 3513001552, 2187978186]
    assert fnv1a32("ABCD2345") == 2511309853
    assert sub_seed(12345, 0) == 975574523
    assert sub_seed(12345, 3) == 2402713905


def test_rng_below_and_shuffle():
    r = Mulberry32(7)
    assert all(0 <= r.below(n) < n for n in (1, 2, 3, 30, 150) for _ in range(200))
    items = list(range(50))
    Mulberry32(9).shuffle(items)
    assert sorted(items) == list(range(50)) and items != list(range(50))
    again = list(range(50))
    Mulberry32(9).shuffle(again)
    assert items == again


# ---------- 예측기 ----------

def test_predictor_first_guess_is_random_and_reproducible():
    a, b = ContextPredictor(1, False, seed=5), ContextPredictor(1, False, seed=5)
    da, la = a.predict()
    db, lb = b.predict()
    assert (da, la) == (db, lb)
    assert a.level_name(la) == "rand"


def test_predictor_level_order():
    assert ContextPredictor(1, False).level_names == ["k1", "k0", "rand"]
    assert ContextPredictor(2, False).level_names == ["k2", "k1", "k0", "rand"]
    assert ContextPredictor(3, True).level_names == ["k3o", "k2o", "k1o", "k0o", "k0", "rand"]


def test_predictor_backs_off_on_unseen_and_tie():
    p = ContextPredictor(1, False, seed=1)
    p.update(0, 0)                      # L
    d, li = p.predict()                 # 문맥 L은 처음 봄 → 전체 횟수(L 1번)로 내려가 L 예측
    assert (d, p.level_name(li)) == (0, "k0")
    p.update(1, 0)                      # L 뒤에 R
    d, li = p.predict()                 # 문맥 R은 처음 봄, 전체는 L1:R1 동률 → 무작위
    assert p.level_name(li) == "rand"
    p.update(0, 0)                      # R 뒤에 L
    d, li = p.predict()                 # 문맥 L 뒤: R 1번 → R 예측
    assert (d, p.level_name(li)) == (1, "k1")
    p.update(0, 0)                      # L 뒤에 L → 문맥 L 뒤: L1:R1 동률
    d, li = p.predict()                 # 동률 → 전체 횟수 L3:R1 → L
    assert (d, p.level_name(li)) == (0, "k0")


def test_predictor_majority_follow():
    # '번갈아 차기'를 계속 보면 P1은 반대쪽을 예측한다
    p = ContextPredictor(1, False, seed=3)
    seq = [i % 2 for i in range(40)]
    hits = 0
    for c in seq:
        d, _ = p.predict()
        hits += d == c
        p.update(c, 0)
    assert hits >= 36


def test_predictor_uses_previous_outcome():
    # 골 뒤에는 그대로, 선방 뒤에는 바꾸는 키커는 결과를 보는 P3만 읽는다
    rnd = random.Random(4)
    goals = [rnd.getrandbits(1) for _ in range(300)]
    shots = [0]
    for i in range(1, 300):
        shots.append(shots[-1] if goals[i - 1] else 1 - shots[-1])
    assert rate(online_hits(shots, goals, 3, True, seed=1)[50:]) > 0.95
    assert 0.35 < rate(online_hits(shots, goals, 2, False, seed=1)[50:]) < 0.65


def test_predictor_window_matches_recount():
    rnd = random.Random(11)
    shots = [rnd.getrandbits(1) for _ in range(400)]
    goals = [rnd.getrandbits(1) for _ in range(400)]
    win = ContextPredictor(2, True, seed=1, window=50)
    for i, (c, o) in enumerate(zip(shots, goals)):
        win.update(c, o)
    # 마지막 50판만으로 새로 센 표와 같아야 한다(문맥은 그 앞 판들까지 이어서 본다)
    fresh = ContextPredictor(2, True, seed=1)
    for i, (c, o) in enumerate(zip(shots, goals)):
        if i >= 350:
            fresh.update(c, o)
        else:
            fresh.ctx = ((fresh.ctx << 1) | c) & 3
            fresh.last_outcome = o
            fresh.n += 1
    assert win.counts == fresh.counts


# ---------- 엔진 ----------

def run(kind, pid, **kw):
    return simulate_session(make_kicker(kind, seed=fnv1a32(pid) % 997), pid, **kw)


@pytest.mark.parametrize("kind", KICKER_KINDS)
def test_engine_rules_hold_for_every_kicker(kind):
    s = run(kind, random_pid(random.Random(KICKER_KINDS.index(kind))))
    assert s.complete and len(s.trials) == 600
    # 1쿼터: 30판 블록마다 선방이 정확히 15개
    q1 = s.quarter(1)
    assert [sum(1 - r["goal"] for r in q1[i:i + 30]) for i in range(0, 150, 30)] == [15] * 5
    # 2쿼터는 P1, 3쿼터는 P3의 예측 방향으로 뛴다
    assert all(r["keeper"] == r["p1"] and r["gk_mode"] == "P1" for r in s.quarter(2))
    assert all(r["keeper"] == r["p3"] and r["gk_mode"] == "P3" for r in s.quarter(3))
    # 4쿼터: 선방 수가 3쿼터와 같고, 블록별로 고르게(차이 1 이하)
    saves3 = sum(1 - r["goal"] for r in s.quarter(3))
    q4 = s.quarter(4)
    blocks4 = [sum(1 - r["goal"] for r in q4[i:i + 30]) for i in range(0, 150, 30)]
    assert sum(blocks4) == saves3 and max(blocks4) - min(blocks4) <= 1
    # 골 = 골키퍼가 다른 쪽으로 뜀
    assert all(r["goal"] == (1 if r["keeper"] != r["shot"] else 0) for r in s.trials)
    assert all(r[p + "_hit"] == (1 if r[p] == r["shot"] else 0) for r in s.trials for p in ("p1", "p2", "p3"))
    assert check_integrity(s)["ok"]


def test_noncontingent_outcomes_do_not_depend_on_shots():
    # 같은 시드면 1쿼터의 골/선방 순서는 어떻게 차든 같다
    seed = fnv1a32("KQ7M2XPA")
    outcomes = []
    for shots in ([0] * 150, [1] * 150, [i % 2 for i in range(150)]):
        eng = Engine(seed)
        seq = []
        for shot in shots:
            eng.prepare()
            seq.append(eng.resolve(shot)["goal"])
        outcomes.append(seq)
    assert outcomes[0] == outcomes[1] == outcomes[2]


def test_reading_keeper_is_fixed_before_the_shot():
    # 2·3쿼터: 터치 전에 정한 방향이 그대로 쓰인다(어느 쪽으로 차든)
    for shot_choice in (0, 1):
        eng = Engine(123)
        for i in range(450):
            plan = eng.prepare()
            assert eng.prepare() is plan            # 다시 불러도 계획은 그대로
            shot = shot_choice if i >= 150 else i % 2
            row = eng.resolve(shot)
            if row["q"] in (2, 3):
                assert plan["keeper"] is not None and row["keeper"] == plan["keeper"]
            else:
                assert plan["keeper"] is None and plan["save"] in (0, 1)
                assert row["goal"] == 1 - plan["save"]


def test_keeper_level_is_recorded_and_restored_from_a_code():
    """판마다 골키퍼가 어느 문맥으로 뛰었는지(gk_lvl) 기록하고, 결과 코드에서도 그대로 되살아난다."""
    s = simulate_session(make_kicker("alt60", seed=5), "LVLA2345")
    for r in s.trials:
        if r["gk_mode"] == "sched":
            assert r["gk_lvl"] == ""                                       # 선택과 무관한 쿼터에는 단계가 없다
        else:
            assert r["gk_lvl"] == r[r["gk_mode"].lower() + "_lvl"] != ""   # 그 판의 골키퍼였던 예측기의 단계
    assert {r["gk_mode"] for r in s.quarter(2)} == {"P1"} and {r["gk_mode"] for r in s.quarter(3)} == {"P3"}
    assert {r["gk_lvl"] for r in s.quarter(2)} <= {"k1", "k0", "rand"}
    assert {r["gk_lvl"] for r in s.quarter(3)} <= {"k3o", "k2o", "k1o", "k0o", "k0", "rand"}
    assert "rand" in s.column("gk_lvl", 3) and "k3o" in s.column("gk_lvl", 3)
    restored = session_from_code(code_from_session(s))                     # 코드에는 슛과 골키퍼 방향만 들어 있다
    assert restored.column("gk_lvl") == s.column("gk_lvl") and restored.meta["code_keeper_mismatch"] == []
    assert check_integrity(restored)["ok"]
    # 왼왼오오만 차면 2쿼터 골키퍼(P1)는 기준에 드는 문맥이 없어 전부 찍고, 3쿼터 골키퍼(P3)는 읽는다
    p = simulate_session(make_kicker("pattern", seed=1), "LVLB2345")
    assert set(p.column("gk_lvl", 2)) == {"rand"} and "rand" not in p.column("gk_lvl", 3)[30:]
    # 기록의 단계를 바꿔 놓으면 검증에서 걸린다
    rows = [dict(r) for r in s.trials]
    rows[200]["gk_lvl"] = "k1" if rows[200]["gk_lvl"] != "k1" else "rand"
    bad = check_integrity(type(s)(s.pid, rows, "sim", n_per_quarter=150))
    assert not bad["ok"] and bad["mismatch"] == {"gk_lvl": [201]}


def test_make_schedule_exact_counts():
    rnd = random.Random(2)
    for _ in range(200):
        n = rnd.choice([150, 150, 150, 20, 45, 7, 30, 60])
        total = rnd.randint(0, n)
        sched = make_schedule(n, 30, total, Mulberry32(rnd.getrandbits(32)))
        assert len(sched) == n and sum(sched) == total
        full_blocks = [sum(sched[i:i + 30]) for i in range(0, n - n % 30, 30)]
        if full_blocks:
            assert max(full_blocks) - min(full_blocks) <= 1


def test_practice_schedule():
    for seed in range(50):
        sched = practice_schedule(seed)
        assert len(sched) == 5 and sum(sched) == 2


def test_dev_sizes_run_to_completion():
    for n in (7, 20, 45):
        eng = Engine(99, n_per_quarter=n)
        count = 0
        while not eng.finished:
            eng.prepare()
            eng.resolve(count % 2)
            count += 1
        assert count == 4 * n


# ---------- 결과 코드 ----------

def test_code_roundtrip_and_damage_detection():
    rnd = random.Random(3)
    for _ in range(30):
        pid = random_pid(rnd)
        assert is_valid_pid(pid)
        n = rnd.choice([150, 20, 7])
        shots = [rnd.getrandbits(1) for _ in range(4 * n)]
        keepers = [rnd.getrandbits(1) for _ in range(4 * n)]
        read = rnd.randint(0, 7)
        code = encode_code(pid, shots, keepers, 4, n, changed=bool(read % 2), read=read)
        assert set(code) <= set(ALPHABET)
        d = decode_code(code)
        assert (d["pid"], d["shots"], d["keepers"], d["read"], d["n_per_quarter"]) == (pid, shots, keepers, read, n)
        # 한 글자만 바뀌어도, 끝이 잘려도 걸러낸다
        i = rnd.randrange(len(code))
        wrong = ALPHABET[(ALPHABET.index(code[i]) + 1 + rnd.randrange(31)) % 32]
        for bad in (code[:i] + wrong + code[i + 1:], code[:-3], code[5:]):
            with pytest.raises(ValueError):
                decode_code(bad)
    assert len(encode_code("KQ7M2XPA", [0] * 600, [1] * 600, 4, 150)) == 261


def test_code_tolerates_whitespace_and_case():
    code = encode_code("KQ7M2XPA", [0, 1] * 300, [1, 0] * 300, 4, 150)
    messy = "\n  " + code[:80].lower() + " \n" + code[80:] + "\n"
    assert clean_code(messy) == code
    assert decode_code(messy)["pid"] == "KQ7M2XPA"


def test_code_without_data():
    code = encode_code("KQ7M2XPA", None, None, 4, 150, reconsent=False, include_data=False)
    d = decode_code(code)
    assert d["has_data"] is False and d["shots"] is None and d["reconsent"] is False and d["completed"] is True


def test_code_with_total_goals_only():
    """자료 사용에 동의하지 않은 사람의 코드: 판 기록 없이 총 골 수만 든다(보상 계산용. 2026-12-05 사용자 결정)."""
    code = encode_code("KQ7M2XPA", None, None, 4, 150, reconsent=False, include_data=False, goals=302)
    assert len(code) == code_length(4, 150, has_data=False) == 24
    d = decode_code(code)
    assert (d["version"], d["goals"], d["has_data"], d["shots"], d["keepers"]) == (2, 302, False, None, None)
    assert d["pid"] == "KQ7M2XPA" and d["completed"] and not d["reconsent"] and not d["dev"]
    assert (d["n_quarters"], d["n_per_quarter"]) == (4, 150)
    for goals in (0, 1, 255, 256, 600):
        made = encode_code("KQ7M2XPA", None, None, 4, 150, reconsent=False, include_data=False, goals=goals)
        assert decode_code(made)["goals"] == goals and len(made) == 24
    for bad in (-1, 601):
        with pytest.raises(ValueError):
            encode_code("KQ7M2XPA", None, None, 4, 150, reconsent=False, include_data=False, goals=bad)
    # 글자 하나가 바뀌거나 빠지면 풀리지 않는다(골 수를 고쳐 적을 수 없다)
    for i in range(len(code)):
        other = code[:i] + ("B" if code[i] != "B" else "C") + code[i + 1:]
        with pytest.raises(ValueError):
            decode_code(other)
    with pytest.raises(ValueError):
        decode_code(code[:-1])
    # 예전 모양(게임 1.2.1까지. 골 수 없음, 21글자)도 읽는다
    old = encode_code("KQ7M2XPA", None, None, 4, 150, reconsent=False, include_data=False)
    assert len(old) == code_length(4, 150, has_data=False, with_total=False) == 21
    assert (decode_code(old)["version"], decode_code(old)["goals"]) == (1, None)
    # 판 기록이 든 코드에서는 골 수를 판 기록에서 센다(슛과 골키퍼 방향이 다른 판)
    shots, keepers = [0, 1] * 300, [0] * 450 + [1] * 150
    full = decode_code(encode_code("KQ7M2XPA", shots, keepers, 4, 150))
    assert (full["version"], full["goals"]) == (1, 225 + 75)
    # 대화 글에 섞여 있어도 세 가지 모양을 모두 찾는다
    text = "보냅니다 %s\n\n예전 것: %s 그리고\n%s 입니다" % (code, old, encode_code("B3HT9WQ2", shots, keepers, 4, 150))
    assert [(c, d["pid"], d["goals"]) for c, d in find_codes(text)][:2] == [(code, "KQ7M2XPA", 302), (old, "KQ7M2XPA", None)]
    assert [d["goals"] for _, d in find_codes(text)] == [302, None, 300]


def test_reward_rule():
    """보상: 참여 보상 5,000원 + 본 경기에서 넣은 골 1개당 15원(2026-12-05 사용자 결정)."""
    assert (REWARD_BASE, REWARD_PER_GOAL) == (5000, 15)
    assert reward(0) == {"goals": 0, "base": 5000, "bonus": 0, "total": 5000}
    assert reward(302) == {"goals": 302, "base": 5000, "bonus": 4530, "total": 9530}
    assert reward(600)["total"] == 14000
    assert reward_text(302) == "302골 → 5,000원 + 4,530원 = 9,530원"       # 사용자가 준 예시 그대로
    assert reward_text(300) == "300골 → 5,000원 + 4,500원 = 9,500원"
    assert reward_text(0) == "0골 → 5,000원 + 0원 = 5,000원"
    assert (won(0), won(999), won(1000), won(1234567)) == ("0원", "999원", "1,000원", "1,234,567원")
    # 기록을 뺀 사람도 같은 금액: 세션에서 만든 "총 골 수만 든 코드"의 골 수가 판 기록의 골 수와 같다
    s = run("alt70", "KQ7M2XPA")
    scored = sum(s.column("goal"))
    kept = decode_code(code_from_session(s, reconsent=False, include_data=False))
    assert kept["goals"] == scored == decode_code(code_from_session(s))["goals"] and not kept["has_data"]
    assert session_from_code(code_from_session(s, reconsent=False, include_data=False)).trials == []


def test_session_restored_from_code_and_csv(tmp_path):
    s = run("wsls80", "B3HT9WQ2")
    restored = session_from_code(code_from_session(s, changed=True, read=6))
    keys = ("q", "t", "trial", "shot", "keeper", "goal", "p1", "p1_lvl", "p2", "p2_lvl", "p3", "p3_lvl", "gk_mode", "gk_plan")
    assert [[r[k] for k in keys] for r in restored.trials] == [[r[k] for k in keys] for r in s.trials]
    assert restored.meta["code_keeper_mismatch"] == []
    path = tmp_path / "trials.csv"
    write_trials_csv(path, [s, run("alt70", "KQ7M2XPA")])
    loaded = read_trials_csv(path)
    assert [x.pid for x in loaded] == ["B3HT9WQ2", "KQ7M2XPA"]
    assert [[r[k] for k in keys] for r in loaded[0].trials] == [[r[k] for k in keys] for r in s.trials]
    assert all(check_integrity(x)["ok"] for x in loaded)


def test_integrity_check_catches_tampering():
    s = run("alt70", "KQ7M2XPA")
    s.trials[200]["keeper"] ^= 1
    result = check_integrity(s)
    assert not result["ok"] and 201 in result["mismatch"]["keeper"]


# ---------- 지표 ----------

def test_lz76_known_values():
    assert lz76([int(c) for c in "0001101001000101"]) == 6      # Kaspar & Schuster(1987)의 예
    assert lz76([0] * 50) == 2
    assert lz76([0, 1] * 25) == 3
    patterned = lz_normalized([0, 0, 1, 1] * 37 + [0, 0])
    assert patterned["norm"] < 0.3 and patterned["pct"] == 0.0
    rnd = random.Random(8)
    values = [lz_normalized([rnd.getrandbits(1) for _ in range(150)])["norm"] for _ in range(40)]
    assert 0.95 < sum(values) / len(values) < 1.05


def test_binomial_thresholds_for_150_trials():
    assert binom_test(86, 150) < 0.05 <= binom_test(85, 150)
    assert binom_test(88, 150, alternative="two-sided") < 0.05 <= binom_test(87, 150, alternative="two-sided")
    assert abs(binom_test(75, 150, alternative="two-sided") - 1.0) < 1e-9


def test_habit_measures():
    assert alternation_rate([0, 1, 0, 1, 1]) == 0.75
    assert run_lengths([0, 0, 1, 1, 1, 0]) == [2, 3, 1]
    assert win_stay_lose_shift([0, 0, 1, 1, 0], [1, 0, 1, 0, 1]) == (1.0, 2, 1.0, 2)
    assert sign_flip_test([0.1, 0.12, 0.08, 0.15, 0.05])["p"] == 2 / 32


def test_shuffle_test_separates_bias_from_order_habits():
    rnd = random.Random(21)
    goals = [rnd.getrandbits(1) for _ in range(150)]
    specs = [("P1", 1, False)]
    biased = [0 if rnd.random() < 0.7 else 1 for _ in range(150)]           # 쏠림만 있음
    alternating = [0]
    for _ in range(149):
        alternating.append(1 - alternating[-1] if rnd.random() < 0.75 else alternating[-1])   # 순서 버릇
    obs_b = {"P1": rate(online_hits(biased, goals, 1))}
    obs_a = {"P1": rate(online_hits(alternating, goals, 1))}
    assert obs_b["P1"] > 0.6 and obs_a["P1"] > 0.6                  # 둘 다 50%보다 높게 읽히지만
    assert shuffle_test(biased, goals, specs, obs_b, n_shuffle=300)["P1"]["p"] > 0.05     # 쏠림은 섞어도 남고
    assert shuffle_test(alternating, goals, specs, obs_a, n_shuffle=300)["P1"]["p"] < 0.01  # 순서 버릇은 사라진다


# ---------- 테스트 벡터 ----------

def test_vectors_match_reference():
    """저장된 벡터가 지금의 기준 구현과 같은지(기준 구현이 모르는 사이 바뀌지 않았는지)."""
    with open(VECTORS, encoding="utf-8") as f:
        data = json.load(f)
    for v in data["rng"]:
        r = Mulberry32(v["seed"])
        assert [r.next_u32() for _ in range(8)] == v["u32"]
        assert [sub_seed(v["seed"], i) for i in range(6)] == v["sub_seeds"]
    for v in data["fnv1a32"]:
        assert fnv1a32(v["text"]) == v["hash"]
    for v in data["schedule"]:
        sched = make_schedule(v["n"], v["block"], v["total_saves"], Mulberry32(v["seed"]))
        assert "".join(map(str, sched)) == v["schedule"]
    for case in data["engine"]:
        eng = Engine(case["seed"], n_per_quarter=case["n_per_quarter"], block=case["block"],
                     predictor_options=case["options"])
        rows = []
        for ch in case["shots"]:
            eng.prepare()
            rows.append(eng.resolve("LR".index(ch)))
        exp = case["expect"]
        assert "".join("LR"[r["keeper"]] for r in rows) == exp["keeper"], case["name"]
        assert "".join(str(r["goal"]) for r in rows) == exp["goal"], case["name"]
        for p in ("p1", "p2", "p3"):
            assert "".join("LR"[r[p]] for r in rows) == exp[p], case["name"]
            assert ",".join(r[p + "_lvl"] for r in rows) == exp[p + "_lvl"], case["name"]
        assert "".join(map(str, practice_schedule(case["seed"]))) == exp["practice"]
    for v in data["codec"]:
        shots = ["LR".index(c) for c in v["shots"]]
        keepers = ["LR".index(c) for c in v["keepers"]]
        assert encode_code(v["pid"], shots, keepers, v["n_quarters"], v["n_per_quarter"], **v["args"]) == v["code"]


# ---------- 예측기가 세는 범위와 '근거가 충분할 때만' 옵션 ----------

def test_engine_counts_only_the_last_150_trials_by_default():
    from pk.engine import PREDICTOR_WINDOW
    assert PREDICTOR_WINDOW == 150
    pid = "WNDA8888"
    names = ("P1", "P2", "P3")
    default = run("switcher", pid)
    explicit = run("switcher", pid, predictor_options={n: {"window": 150} for n in names})
    cumulative = run("switcher", pid, predictor_options={n: {"window": None} for n in names})
    assert default.column("keeper") == explicit.column("keeper")
    assert default.column("p3") == explicit.column("p3")
    # 첫 150판은 어느 쪽이든 같고, 그 뒤에는 누적 방식과 달라진다
    assert default.column("p1")[:150] == cumulative.column("p1")[:150]
    assert default.column("p3")[150:] != cumulative.column("p3")[150:]


def test_min_chi_uses_a_context_only_when_the_lead_is_large_enough():
    def after(counts, **kw):
        """문맥 L 뒤에 왼쪽/오른쪽이 counts번씩 나온 표를 만든 뒤, 문맥 L에서의 예측 단계."""
        p = ContextPredictor(1, False, seed=1, **kw)
        left, right = counts
        seq = [0]
        for _ in range(left):
            seq += [0]                      # L 뒤에 L
        for _ in range(right):
            seq += [1, 0]                   # L 뒤에 R, 그리고 다시 L로
        for c in seq:
            p.predict()
            p.update(c, 0)
        assert p.context_counts()[0] == (left, right)
        d, li = p.predict()
        return p.level_name(li)

    assert after((1, 0)) == "k1"                         # 지금 규칙: 한 번이라도 많으면 쓴다
    assert after((3, 1), min_chi=1) == "k1"              # 차이 2, 횟수 4 → 4 ≥ 4
    assert after((6, 3), min_chi=1) == "k1"              # 차이 3, 횟수 9 → 9 ≥ 9
    assert after((5, 3), min_chi=1) != "k1"              # 차이 2, 횟수 8 → 4 < 8: 더 짧은 문맥으로
    assert after((3, 1), min_chi=2) != "k1"              # 4 < 8
    assert after((2, 1), min_margin=2) != "k1"           # 차이 1 < 2
    assert after((3, 1), min_margin=2) == "k1"
    assert after((3, 1), min_margin=2, min_chi=1) == "k1"
    assert after((4, 2), min_margin=2, min_chi=1) != "k1"   # 차이는 2지만 4 < 6


def test_default_rule_is_unchanged_by_the_new_option():
    rnd = random.Random(21)
    shots = [rnd.getrandbits(1) for _ in range(300)]
    goals = [rnd.getrandbits(1) for _ in range(300)]
    assert online_hits(shots, goals, 3, True, seed=4) == online_hits(shots, goals, 3, True, seed=4, min_margin=1, min_chi=0)
    assert online_hits(shots, goals, 3, True, seed=4) != online_hits(shots, goals, 3, True, seed=4, min_chi=1)


# ---------- 허점 점검용 가짜 키커 ----------

def test_pattern_kicker_phase_and_slip():
    from pk.kickers import PatternKicker

    def kick(k, n):
        out = []
        for _ in range(n):
            s = k.choose()
            k.observe(s, 0)
            out.append("LR"[s])
        return "".join(out)

    assert kick(PatternKicker(1, "LLRR"), 8) == "LLRRLLRR"
    assert kick(PatternKicker(1, "LLRR", phase=1), 8) == "LRRLLRRL"
    slipped = kick(PatternKicker(3, "LLRR", slip=0.2), 400)
    assert slipped != "LLRR" * 100
    assert 0.4 < slipped.count("L") / 400 < 0.6           # 박자를 놓쳐도 좌우 비율은 그대로


def test_win_shift_kicker_kicks_where_the_keeper_just_dived():
    from pk.kickers import WinShiftKicker
    s = simulate_session(WinShiftKicker(2), "KQ7M2XPA")
    shots, keepers = s.column("shot"), s.column("keeper")
    assert all(shots[i] == keepers[i - 1] for i in range(1, len(shots)))


def test_mode_flip_kicker_flips_when_told():
    from pk.kickers import ModeFlipKicker
    k = ModeFlipKicker(5, p=1.0, flip_at=(10,))
    shots = []
    for _ in range(20):
        s = k.choose()
        k.observe(s, 1)
        shots.append(s)
    assert all(shots[i] != shots[i - 1] for i in range(1, 10))    # 10판까지는 번갈아
    assert all(shots[i] == shots[i - 1] for i in range(10, 20))   # 그 뒤로는 같은 쪽
    k = ModeFlipKicker(5, p=1.0, look=4, saves=3)
    for _ in range(4):
        k.observe(k.choose(), 0)                                  # 네 판 내리 막힘
    assert k.flips == 1 and not k.alternating


def test_oracle_kicker_shows_a_deterministic_keeper_can_be_beaten():
    from pk.kickers import OracleKicker
    s = simulate_session(OracleKicker(1), "KQ7M2XPA")
    assert sum(s.column("goal", 2)) / 150 > 0.65                  # P1 골키퍼 상대("비례" 기준에서도 70% 안팎)
    assert sum(s.column("goal", 3)) / 150 > 0.8                   # P3 골키퍼 상대
    assert sum(s.column("goal", 1)) == 75                         # 무관한 쿼터는 무엇을 해도 50%
    assert check_integrity(s)["ok"]
