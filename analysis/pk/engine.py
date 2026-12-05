"""게임 엔진의 기준 구현: 쿼터별 골키퍼 규칙과 판 진행.

화면과 무관한 순수한 규칙만 담는다. JavaScript 게임 엔진은 같은 시드와 같은 슛 수열에
대해 여기와 똑같은 골키퍼 방향과 예측을 내야 한다(tests/vectors로 대조).

한 판의 순서
    plan = engine.prepare()     # 터치 전에 호출. 이번 판 골키퍼 계획을 확정한다.
    result = engine.resolve(슛)  # 터치 뒤에 호출. 계획은 바뀌지 않는다.

골키퍼 규칙
    1, 4쿼터(무관한 골키퍼): 터치 전에 "선방/골"을 미리 정해 둔 순서(schedule)에서 꺼내 두고,
        터치 뒤에 그 결과가 되도록 같은 쪽(선방)이나 반대쪽(골)으로 움직인다.
    2쿼터: P1의 예측 방향으로, 3쿼터: P3의 예측 방향으로 미리 정해 두고 뛴다.
"""

from .predictor import ContextPredictor
from .rng import (Mulberry32, sub_seed, STREAM_P1, STREAM_SCHEDULE, STREAM_PRACTICE, STREAM_EXTRA)

N_QUARTERS = 4
TRIALS_PER_QUARTER = 150
BLOCK_SIZE = 30
PRACTICE_TRIALS = 5
PRACTICE_SAVES = 2
# 예측기가 세는 범위: 최근 150판(연습판 제외, 쿼터 경계를 넘어 이어짐). 사용자가 2026-12-05에 누적에서 바꿈.
# 비교용으로 예전 방식(첫 판부터 누적)을 쓰려면 predictor_options에 {"window": None}을 준다.
PREDICTOR_WINDOW = 150
# 골키퍼가 문맥을 쓰는 기준("비례" 기준. 사용자가 2026-12-05에 승인): 두 쪽 횟수의 차이² ≥ KEEPER_MIN_CHI × 본 횟수일 때만
# 그 문맥으로 예측하고, 못 미치면 더 짧은 문맥으로 내려간다. 끝까지 못 미치면 무작위로 뛴다(기록에는 "rand").
# 1이면 차이가 √횟수(우연히 생기는 흔들림의 표준편차 한 개) 이상일 때만 쓴다. 9번 본 문맥이면 6:3부터, 75번이면 42:33부터.
# 비교용으로 예전 규칙(조금이라도 많은 쪽)을 쓰려면 predictor_options에 {"min_chi": 0}을 준다.
KEEPER_MIN_CHI = 1

# (이름, k, 직전 결과 포함 여부) — 항상 뒤에서 도는 예측기 세 개
PREDICTOR_SPECS = (("P1", 1, False), ("P2", 2, False), ("P3", 3, True))
# 쿼터별 골키퍼: None이면 선택과 무관한 골키퍼(미리 정한 순서)
KEEPER_BY_QUARTER = {1: None, 2: "P1", 3: "P3", 4: None}


def block_sizes(n, block):
    sizes = [block] * (n // block)
    if n % block:
        sizes.append(n % block)
    return sizes


def make_schedule(n, block, total_saves, rng):
    """n판 가운데 정확히 total_saves판이 선방(1)이 되는 순서를 만든다.

    블록(30판)마다 선방 수가 목표 비율에 맞도록 나눈 뒤 블록 안에서 섞는다.
    전체 선방 수가 블록 수로 나누어떨어지지 않으면 남는 몫을 무작위로 고른 블록에 하나씩 준다.
    """
    sizes = block_sizes(n, block)
    base = [(total_saves * s) // n for s in sizes]
    frac = [(total_saves * s) % n for s in sizes]
    remainder = total_saves - sum(base)
    order = list(range(len(sizes)))
    rng.shuffle(order)
    saves = list(base)
    taken = [False] * len(sizes)
    for _ in range(remainder):
        best = -1
        for b in order:
            if taken[b]:
                continue
            if best < 0 or frac[b] > frac[best]:
                best = b
        taken[best] = True
        saves[best] += 1
    schedule = []
    for b, size in enumerate(sizes):
        blk = [1] * saves[b] + [0] * (size - saves[b])
        rng.shuffle(blk)
        schedule.extend(blk)
    return schedule


def practice_schedule(seed):
    """연습 5판의 선방/골 순서(선택과 무관, 선방 2판·골 3판을 섞음)."""
    rng = Mulberry32(sub_seed(seed, STREAM_PRACTICE))
    sched = [1] * PRACTICE_SAVES + [0] * (PRACTICE_TRIALS - PRACTICE_SAVES)
    rng.shuffle(sched)
    return sched


class Engine:
    def __init__(self, seed, n_per_quarter=TRIALS_PER_QUARTER, block=BLOCK_SIZE, start_quarter=1,
                 keeper_by_quarter=None, extra_predictors=(), predictor_options=None):
        """
        seed              세션 시드(참여자 ID에서 만든 32비트 정수)
        keeper_by_quarter 쿼터별 골키퍼를 바꿔 보는 시뮬레이션용(기본은 확정 설계)
        extra_predictors  (이름, k, 결과 포함, 옵션 dict) 목록. 대안 골키퍼 검토용
        predictor_options {"P1": {"window": None}}처럼 기본 예측기의 옵션을 바꿔 보는 시뮬레이션용.
                          주지 않은 옵션은 기본값(최근 150판만 세기, "비례" 기준)을 따른다.
        """
        self.seed = seed & 0xFFFFFFFF
        self.n = n_per_quarter
        self.block = block
        self.keeper_by_quarter = dict(KEEPER_BY_QUARTER)
        if keeper_by_quarter:
            self.keeper_by_quarter.update(keeper_by_quarter)

        predictor_options = predictor_options or {}
        self.predictors = []
        self.names = []
        for i, (name, k, wo) in enumerate(PREDICTOR_SPECS):
            opts = {"window": PREDICTOR_WINDOW, "min_chi": KEEPER_MIN_CHI}
            opts.update(predictor_options.get(name) or {})
            self.predictors.append(ContextPredictor(k, wo, sub_seed(self.seed, STREAM_P1 + i), name=name, **opts))
            self.names.append(name)
        for i, (name, k, wo, opts) in enumerate(extra_predictors):
            self.predictors.append(ContextPredictor(k, wo, sub_seed(self.seed, STREAM_EXTRA + i), name=name, **opts))
            self.names.append(name)

        self._sched_rng = Mulberry32(sub_seed(self.seed, STREAM_SCHEDULE))
        q1_saves = self.n // 2
        if self.n % 2:
            q1_saves += self._sched_rng.bit()
        self.schedules = {1: make_schedule(self.n, self.block, q1_saves, self._sched_rng)}

        self.q = start_quarter       # 현재 쿼터(1~4). 끝나면 5
        self.t = 0                   # 쿼터 안에서 지금까지 끝난 판 수
        self.trial = 0               # 전체에서 지금까지 끝난 판 수
        self.saves = {q: 0 for q in range(1, N_QUARTERS + 1)}
        self.played = {q: 0 for q in range(1, N_QUARTERS + 1)}
        self._plan = None

    @property
    def finished(self):
        return self.q > N_QUARTERS

    def _schedule_for(self, q):
        if q not in self.schedules:
            # 4쿼터: 3쿼터의 실제 선방 수와 같게. (3쿼터를 건너뛴 개발용 실행이면 절반)
            if self.played[3] == self.n:
                total = self.saves[3]
            else:
                total = self.n // 2
            self.schedules[q] = make_schedule(self.n, self.block, total, self._sched_rng)
        return self.schedules[q]

    def prepare(self):
        """터치 전에 이번 판 계획을 확정한다. 같은 판에서 다시 불러도 계획은 그대로다."""
        if self._plan is not None:
            return self._plan
        if self.finished:
            raise RuntimeError("모든 쿼터가 끝났습니다")
        preds = [p.predict() for p in self.predictors]
        keeper_name = self.keeper_by_quarter[self.q]
        plan = {
            "q": self.q,
            "t": self.t + 1,
            "trial": self.trial + 1,
            "preds": [(d, self.predictors[i].level_name(li)) for i, (d, li) in enumerate(preds)],
        }
        if keeper_name is None:
            plan["mode"] = "sched"
            plan["save"] = self._schedule_for(self.q)[self.t]
            plan["keeper"] = None
            plan["keeper_lvl"] = ""
        else:
            plan["mode"] = keeper_name
            plan["save"] = None
            plan["keeper"], plan["keeper_lvl"] = plan["preds"][self.names.index(keeper_name)]
        self._plan = plan
        return plan

    def resolve(self, shot):
        """터치 뒤: 골키퍼 방향과 결과를 정하고 예측기 표를 갱신한다."""
        plan = self._plan
        if plan is None:
            raise RuntimeError("prepare()를 먼저 불러야 합니다")
        if plan["mode"] == "sched":
            keeper = shot if plan["save"] else 1 - shot
        else:
            keeper = plan["keeper"]
        goal = 1 if keeper != shot else 0

        row = {
            "q": plan["q"], "t": plan["t"], "trial": plan["trial"],
            "shot": shot, "keeper": keeper, "goal": goal,
            "gk_mode": plan["mode"],
            "gk_plan": "" if plan["save"] is None else ("save" if plan["save"] else "goal"),
            # 읽는 골키퍼가 이번 판에 쓴 문맥 단계("k1", "k3o" 등). "rand"면 기준에 드는 문맥이 없어 무작위로 뛴 판.
            "gk_lvl": plan["keeper_lvl"],
        }
        for name, (d, lvl) in zip(self.names, plan["preds"]):
            key = name.lower()
            row[key] = d
            row[key + "_hit"] = 1 if d == shot else 0
            row[key + "_lvl"] = lvl

        for p in self.predictors:
            p.update(shot, goal)
        self.saves[self.q] += 1 - goal
        self.played[self.q] += 1
        self.t += 1
        self.trial += 1
        if self.t >= self.n:
            self.q += 1
            self.t = 0
        self._plan = None
        return row
