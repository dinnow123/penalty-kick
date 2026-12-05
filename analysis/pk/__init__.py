"""승부차기 실습의 기준 구현(Python).

게임(docs/js)의 JavaScript 구현은 같은 입력에 대해 여기와 똑같은 결과를 내야 한다.
방향은 0 = 왼쪽(L), 1 = 오른쪽(R). 결과는 1 = 골, 0 = 선방.
"""

LEFT = 0
RIGHT = 1
DIR_CHARS = "LR"


def dir_char(d):
    return DIR_CHARS[d]


def dir_code(ch):
    return DIR_CHARS.index(ch)
