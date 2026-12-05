"""시드가 있는 난수 생성기.

무작위 찍기와 선방/골 순서 섞기를 Python과 JavaScript에서 똑같이 재현하려고
mulberry32(32비트 정수 연산만 쓰는 생성기)를 양쪽에 같은 식으로 구현한다.
실수 연산을 거치지 않으므로 언어가 달라도 한 비트도 다르지 않다.
"""

MASK32 = 0xFFFFFFFF
_GOLDEN = 0x9E3779B9
_FNV_OFFSET = 0x811C9DC5
_FNV_PRIME = 0x01000193


def imul(a, b):
    """JavaScript의 Math.imul과 같은 32비트 곱(부호 없는 값으로 돌려줌)."""
    return (a * b) & MASK32


class Mulberry32:
    __slots__ = ("state",)

    def __init__(self, seed):
        self.state = seed & MASK32

    def next_u32(self):
        self.state = (self.state + 0x6D2B79F5) & MASK32
        a = self.state
        t = imul(a ^ (a >> 15), a | 1)
        t = ((t + imul(t ^ (t >> 7), t | 61)) & MASK32) ^ t
        return (t ^ (t >> 14)) & MASK32

    def bit(self):
        """0 또는 1 (최상위 비트)."""
        return self.next_u32() >> 31

    def below(self, n):
        """0 이상 n 미만의 정수."""
        return (self.next_u32() * n) >> 32

    def shuffle(self, items):
        """피셔–예이츠 섞기(제자리)."""
        for i in range(len(items) - 1, 0, -1):
            j = self.below(i + 1)
            items[i], items[j] = items[j], items[i]


def fnv1a32(text):
    """문자열(ASCII)을 32비트 정수로 바꾸는 해시. 참여자 ID에서 시드를 만든다."""
    h = _FNV_OFFSET
    for byte in text.encode("ascii"):
        h ^= byte
        h = imul(h, _FNV_PRIME)
    return h


def sub_seed(seed, index):
    """세션 시드에서 용도별(예측기, 선방 순서 등) 시드를 갈라낸다."""
    return Mulberry32((seed + _GOLDEN * (index + 1)) & MASK32).next_u32()


# 용도별 시드 번호 (JavaScript와 같아야 한다)
STREAM_P1 = 0
STREAM_P2 = 1
STREAM_P3 = 2
STREAM_SCHEDULE = 3
STREAM_PRACTICE = 4
STREAM_EXTRA = 10  # 분석용 예측기 등은 10번부터
