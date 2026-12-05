"""보상 규칙: 끝까지 마친 사람에게 참여 보상에 골 1개당 얼마를 더해 준다.

    - 본 경기(네 쿼터)에서 넣은 골만 센다. 연습 5판은 세지 않는다.
    - 끝까지 마친 사람에게, 한 사람당 한 번만 준다.
    - 자료 사용에 동의하지 않은 사람도 똑같이 받는다(그 사람의 결과 코드에는 총 골 수만 들어 있다).

게임(docs/js/core.js)에도 같은 숫자가 있고, 테스트 벡터로 서로 맞는지 본다.
"""

REWARD_BASE = 5000          # 참여 보상(원)
REWARD_PER_GOAL = 15        # 골 1개당(원)


def reward(goals):
    """골 수 → {골 수, 참여 보상, 골 보상, 합계}."""
    bonus = REWARD_PER_GOAL * goals
    return {"goals": goals, "base": REWARD_BASE, "bonus": bonus, "total": REWARD_BASE + bonus}


def won(amount):
    return "{:,}원".format(amount)


def reward_text(goals):
    """결과 화면에 나오는 것과 같은 한 줄. 예: 302골 → 5,000원 + 4,530원 = 9,530원"""
    r = reward(goals)
    return "%d골 → %s + %s = %s" % (goals, won(r["base"]), won(r["bonus"]), won(r["total"]))
