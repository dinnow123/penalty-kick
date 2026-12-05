"""문맥별 횟수를 세는 예측기.

원리: "최근 k번의 선택(문맥)" 뒤에 왼쪽/오른쪽이 각각 몇 번 나왔는지 세는 표를 두고,
더 많이 나온 쪽을 다음 선택으로 예측한다. 동률이거나 처음 보는 문맥이면 더 짧은
문맥으로 내려가고, 가장 짧은 문맥(전체 횟수)에서도 못 정하면 시드가 있는 난수로 찍는다.

문맥을 줄이는 순서 (use_outcome=True, k=3인 P3의 예):
    최근 3번+직전 결과 → 최근 2번+직전 결과 → 최근 1번+직전 결과 → 직전 결과만 → 전체 횟수 → 무작위
use_outcome=False, k=2인 P2의 예:
    최근 2번 → 최근 1번 → 전체 횟수 → 무작위

기록에 남기는 단계 이름: "k3o", "k2o", "k1o", "k0o"(o = 직전 결과 포함), "k2", "k1", "k0"(전체 횟수), "rand"(무작위).
"""

from collections import deque

from .rng import Mulberry32


class ContextPredictor:
    def __init__(self, k, use_outcome=False, seed=0, window=None, min_margin=1, min_chi=0, name=None):
        """
        k           문맥에 쓰는 최근 선택의 수
        use_outcome 직전 판의 결과(골/선방)를 문맥에 추가할지
        seed        무작위 찍기에 쓰는 시드
        window      숫자면 최근 그만큼의 판만 센다(게임의 골키퍼는 150. engine.PREDICTOR_WINDOW). None이면 첫 판부터 계속 쌓는다.
        min_margin  두 횟수의 차이가 이 값 이상일 때만 그 문맥으로 예측(1 = 조금이라도 많으면 예측).
        min_chi     차이의 제곱이 (두 횟수의 합 × min_chi) 이상일 때만 그 문맥으로 예측(0 = 끔).
                    횟수가 많을수록 더 큰 차이를 요구한다. 1이면 9번 중 6:3, 75번 중 42:33부터 쓴다.
                    min_margin과 함께 주면 둘 다 만족해야 한다.
        이 클래스의 기본값(min_margin=1, min_chi=0)은 "조금이라도 많이 나온 쪽"으로 예측하는 다수결이고,
        분석용 예측기(N1~N3, K4·K5)가 이것을 쓴다. 게임의 골키퍼(P1·P2·P3)는 엔진이 min_chi=1("비례" 기준.
        engine.KEEPER_MIN_CHI)을 넘겨서 만든다.
        """
        self.k = k
        self.use_outcome = use_outcome
        self.window = window
        self.min_margin = min_margin
        self.min_chi = min_chi
        self.name = name or ("k%d%s" % (k, "o" if use_outcome else ""))
        self.rng = Mulberry32(seed)

        # 단계 목록: (문맥에 쓰는 선택 수, 결과 포함 여부). 긴 문맥부터.
        self.levels = [(j, use_outcome) for j in range(k, -1, -1)]
        if use_outcome:
            self.levels.append((0, False))
        self.level_names = ["k%d%s" % (j, "o" if wo else "") for j, wo in self.levels] + ["rand"]
        # counts[단계][문맥키 * 2 + 방향] = 횟수
        self.counts = [[0] * (2 << (j + (1 if wo else 0))) for j, wo in self.levels]

        self.n = 0              # 지금까지 본 판 수
        self.ctx = 0            # 최근 k번의 선택(가장 최근이 맨 아래 비트)
        self.last_outcome = 0   # 직전 판 결과
        self._queue = deque() if window else None
        self._cached_keys = None  # predict()에서 구한 문맥 위치를 update()에서 다시 쓴다

    def _keys(self):
        """현재 문맥에서 각 단계의 표 위치. 기록이 모자라 쓸 수 없는 단계는 -1."""
        keys = []
        for j, wo in self.levels:
            if self.n < j or (wo and self.n < 1):
                keys.append(-1)
                continue
            key = self.ctx & ((1 << j) - 1)
            if wo:
                key = (key << 1) | self.last_outcome
            keys.append(key)
        return keys

    def predict(self):
        """다음 선택을 예측한다. (방향, 단계 번호)를 돌려준다. 단계 번호가 len(levels)면 무작위."""
        keys = self._keys()
        self._cached_keys = keys
        for li, key in enumerate(keys):
            if key < 0:
                continue
            table = self.counts[li]
            left = table[2 * key]
            right = table[2 * key + 1]
            diff = left - right
            side = 0
            if diff < 0:
                diff, side = -diff, 1
            if diff >= self.min_margin and diff * diff >= self.min_chi * (left + right):
                return side, li
        return self.rng.bit(), len(self.levels)

    def update(self, choice, outcome):
        """이번 판의 선택(0/1)과 결과(1 = 골)를 보고 표와 문맥을 갱신한다."""
        keys = self._cached_keys or self._keys()
        self._cached_keys = None
        for li, key in enumerate(keys):
            if key >= 0:
                self.counts[li][2 * key + choice] += 1
        if self._queue is not None:
            self._queue.append((keys, choice))
            if len(self._queue) > self.window:
                old_keys, old_choice = self._queue.popleft()
                for li, key in enumerate(old_keys):
                    if key >= 0:
                        self.counts[li][2 * key + old_choice] -= 1
        self.ctx = ((self.ctx << 1) | choice) & ((1 << self.k) - 1) if self.k > 0 else 0
        self.last_outcome = outcome
        self.n += 1

    def level_name(self, li):
        return self.level_names[li]

    def context_counts(self):
        """지금 문맥에서 각 단계의 (왼쪽 횟수, 오른쪽 횟수). 기록이 모자라 쓸 수 없는 단계는 None."""
        keys = self._cached_keys or self._keys()
        return [None if key < 0 else (self.counts[li][2 * key], self.counts[li][2 * key + 1])
                for li, key in enumerate(keys)]


def run_online(choices, outcomes, k, use_outcome=False, seed=0, window=None, min_margin=1, min_chi=0):
    """수열 전체를 한 판씩 예측→갱신하며 돌린다. (예측 목록, 단계 이름 목록)을 돌려준다."""
    p = ContextPredictor(k, use_outcome, seed, window, min_margin, min_chi)
    preds, levels = [], []
    for c, o in zip(choices, outcomes):
        d, li = p.predict()
        preds.append(d)
        levels.append(p.level_names[li])
        p.update(c, o)
    return preds, levels
