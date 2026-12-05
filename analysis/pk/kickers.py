"""검증용 가짜 키커들. choose()로 방향을 고르고 observe()로 결과를 본다."""

import math
import random


class Kicker:
    label = "키커"

    def __init__(self, seed=0):
        self.rnd = random.Random(seed)
        self.prev = None        # 직전 선택
        self.prev_goal = None   # 직전 결과
        self.count = 0          # 지금까지 찬 횟수

    def choose(self):
        raise NotImplementedError

    def observe(self, shot, goal):
        self.prev = shot
        self.prev_goal = goal
        self.count += 1

    def _coin(self, p_one=0.5):
        return 1 if self.rnd.random() < p_one else 0


class RandomKicker(Kicker):
    """완전 무작위(또는 한쪽으로 쏠린 무작위)."""

    def __init__(self, seed=0, p_left=0.5):
        super().__init__(seed)
        self.p_left = p_left
        self.label = "무작위" if p_left == 0.5 else "쏠림(왼쪽 %d%%)" % round(p_left * 100)

    def choose(self):
        return 0 if self.rnd.random() < self.p_left else 1


class AlternatingKicker(Kicker):
    """p_alt 확률로 직전과 반대쪽으로 찬다."""

    def __init__(self, seed=0, p_alt=0.7):
        super().__init__(seed)
        self.p_alt = p_alt
        self.label = "번갈아 차기 %d%%" % round(p_alt * 100)

    def choose(self):
        if self.prev is None:
            return self._coin()
        return 1 - self.prev if self.rnd.random() < self.p_alt else self.prev


class PatternKicker(Kicker):
    """정해진 패턴을 반복한다.

    noise  이 확률로 그 판만 반대로 찬다(박자는 그대로 이어짐)
    slip   이 확률로 박자를 한 번 놓친다(같은 자리를 한 번 더 참. 그 뒤로 박자가 한 칸 밀림)
    phase  패턴의 몇 번째 글자에서 시작할지
    """

    def __init__(self, seed=0, pattern="LLRR", noise=0.0, phase=0, slip=0.0):
        super().__init__(seed)
        self.pattern = [0 if ch == "L" else 1 for ch in pattern]
        self.noise = noise
        self.slip = slip
        self.phase = phase
        self.label = "패턴 %s" % pattern + (" (잡음 %d%%)" % round(noise * 100) if noise else "") + (
            " (박자 놓침 %d%%)" % round(slip * 100) if slip else "")

    def choose(self):
        if self.slip and self.count and self.rnd.random() < self.slip:
            self.phase -= 1
        d = self.pattern[(self.count + self.phase) % len(self.pattern)]
        if self.noise and self.rnd.random() < self.noise:
            d = 1 - d
        return d


class WSLSKicker(Kicker):
    """이기면(골) 그대로, 지면(선방) 바꾼다. p_follow 확률로만 이 규칙을 따른다."""

    def __init__(self, seed=0, p_follow=1.0):
        super().__init__(seed)
        self.p_follow = p_follow
        self.label = "이기면 그대로·지면 바꾸기" + (" %d%%" % round(p_follow * 100) if p_follow < 1 else "")

    def choose(self):
        if self.prev is None:
            return self._coin()
        d = self.prev if self.prev_goal else 1 - self.prev
        if self.rnd.random() >= self.p_follow:
            d = 1 - d
        return d


class WinShiftKicker(Kicker):
    """골을 넣으면 바꾸고 막히면 그대로 찬다. 골키퍼가 방금 몸을 날린 쪽으로 차는 것과 같다."""

    def __init__(self, seed=0, p_follow=1.0):
        super().__init__(seed)
        self.p_follow = p_follow
        self.label = "골 넣으면 바꾸고 막히면 그대로" + (" %d%%" % round(p_follow * 100) if p_follow < 1 else "")

    def choose(self):
        if self.prev is None:
            return self._coin()
        d = 1 - self.prev if self.prev_goal else self.prev
        if self.rnd.random() >= self.p_follow:
            d = 1 - d
        return d


class ModeFlipKicker(Kicker):
    """'번갈아 차기'와 '이어 차기' 두 버릇을 오가는 키커(버릇 뒤집기).

    p            지금 버릇을 따를 확률(번갈아 차는 버릇이면 직전과 반대로 찰 확률)
    flip_at      이 판들을 마친 뒤에 버릇을 뒤집는다(예: [150] = 2쿼터 첫 판부터 반대 버릇)
    every        정해진 판수마다 뒤집는다
    look, saves  최근 look판 가운데 saves번 이상 막히면 뒤집는다('안 먹히면 반대로'). 뒤집은 뒤에는 look판을 다시 모은다.
    """

    def __init__(self, seed=0, p=0.7, start_alternating=True, flip_at=(), every=None, look=None, saves=None):
        super().__init__(seed)
        self.p = p
        self.alternating = start_alternating
        self.flip_at = set(flip_at)
        self.every = every
        self.look = look
        self.saves = saves
        self.recent = []
        self.flips = 0
        self.label = "버릇 뒤집기"

    def choose(self):
        if self.prev is None:
            return self._coin()
        follow = self.rnd.random() < self.p
        change = follow if self.alternating else not follow
        return 1 - self.prev if change else self.prev

    def observe(self, shot, goal):
        super().observe(shot, goal)
        flip = self.count in self.flip_at or bool(self.every and self.count % self.every == 0)
        if self.look:
            self.recent.append(goal)
            self.recent = self.recent[-self.look:]
            if len(self.recent) == self.look and self.recent.count(0) >= self.saves:
                flip = True
        if flip:
            self.alternating = not self.alternating
            self.recent = []
            self.flips += 1


class OracleKicker(Kicker):
    """골키퍼의 규칙과 표를 전부 아는 가상의 키커. 이론상 한계를 보려는 것이고 사람은 이렇게 찰 수 없다.

    골키퍼로 쓰이는(또는 곧 쓰일) 예측기가 문맥에서 예측을 내놓으면 그 반대로 찬다.
    예측기가 무작위로 찍는 판에는 가장 긴 문맥에서 지금까지 더 많이 찬 쪽을 차서, 횟수 차이를
    '예측이 막 나오기 시작하는 선'으로 되돌려 놓는다(난수는 알 수 없다고 본다).
    """

    def __init__(self, seed=0):
        super().__init__(seed)
        self.label = "규칙을 다 아는 가상 키커"

    def choose_with_engine(self, engine, plan):
        target = 0 if plan["q"] <= 2 else 2          # 1·2쿼터에는 P1, 3·4쿼터에는 P3을 상대한다
        direction, level = plan["preds"][target]
        if level != "rand":
            return 1 - direction
        for counts in engine.predictors[target].context_counts():
            if counts and counts[0] != counts[1]:
                return 0 if counts[0] > counts[1] else 1
        return self._coin()

    def choose(self):
        raise RuntimeError("OracleKicker는 choose_with_engine(engine, plan)으로 부른다")


class LearningKicker(Kicker):
    """읽히면 버릇을 줄이는 단순 학습 모형.

    원래 번갈아 차는 버릇(habit)이 있다. '그대로 차기'와 '바꿔 차기' 각각에 대해 최근에 골이 된
    비율을 어림값(q)으로 들고 있다가, 골이 더 잘 되는 쪽으로 선택 확률이 기운다.
        P(바꿔 차기) = 로지스틱( 버릇 + sensitivity × (q_바꿈 − q_그대로) )
    결과가 선택과 무관하면 두 어림값이 같아져 원래 버릇으로 돌아간다.
    """

    def __init__(self, seed=0, habit=0.7, rate=0.1, sensitivity=3.0):
        super().__init__(seed)
        self.bias = math.log(habit / (1 - habit))
        self.rate = rate
        self.sensitivity = sensitivity
        self.q = [0.5, 0.5]     # [그대로, 바꿈]
        self._last_action = None
        self.label = "학습하는 키커"

    def p_switch(self):
        x = self.bias + self.sensitivity * (self.q[1] - self.q[0])
        return 1 / (1 + math.exp(-x))

    def choose(self):
        if self.prev is None:
            self._last_action = None
            return self._coin()
        action = 1 if self.rnd.random() < self.p_switch() else 0
        self._last_action = action
        return 1 - self.prev if action else self.prev

    def observe(self, shot, goal):
        if self._last_action is not None:
            a = self._last_action
            self.q[a] += self.rate * (goal - self.q[a])
        super().observe(shot, goal)


class HabitSwitchKicker(Kicker):
    """중간에 버릇이 바뀌는 키커: switch_at판까지는 번갈아 차고, 그 뒤에는 같은 쪽을 이어 찬다."""

    def __init__(self, seed=0, p_alt_before=0.7, p_alt_after=0.3, switch_at=300):
        super().__init__(seed)
        self.p_before = p_alt_before
        self.p_after = p_alt_after
        self.switch_at = switch_at
        self.label = "버릇이 바뀌는 키커"

    def choose(self):
        if self.prev is None:
            return self._coin()
        p_alt = self.p_before if self.count < self.switch_at else self.p_after
        return 1 - self.prev if self.rnd.random() < p_alt else self.prev


def make_kicker(kind, seed=0):
    """이름으로 가짜 키커를 만든다."""
    table = {
        "random": lambda: RandomKicker(seed),
        "biased": lambda: RandomKicker(seed, p_left=0.65),
        "alt70": lambda: AlternatingKicker(seed, 0.7),
        "alt60": lambda: AlternatingKicker(seed, 0.6),
        "pattern": lambda: PatternKicker(seed, "LLRR"),
        "pattern_noisy": lambda: PatternKicker(seed, "LLRR", noise=0.1),
        "wsls": lambda: WSLSKicker(seed, 1.0),
        "wsls80": lambda: WSLSKicker(seed, 0.8),
        "learner": lambda: LearningKicker(seed),
        "switcher": lambda: HabitSwitchKicker(seed),
    }
    return table[kind]()


KICKER_KINDS = ["random", "biased", "alt70", "alt60", "pattern", "pattern_noisy",
                "wsls", "wsls80", "learner", "switcher"]
