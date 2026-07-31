"""5대5 내전 팀 밸런스. 발로농장 서버 전용.

티어는 Riot API가 아니라 디스코드 랭크 역할이 단일 출처라 매핑을 하드코딩한다.
"""
import itertools
import random

TIER_WEIGHTS = {
    "아이언": 1,
    "브론즈": 2,
    "실버": 3,
    "골드": 4,
    "플래티넘": 5,
    "다이아몬드": 6,
    "초월자": 7,
    "불멸": 8,
    "레디언트": 9,
}

TEAM_SIZE = 5
ROSTER = TEAM_SIZE * 2

# 이 이름의 음성채널이 서버에 있어야 이동된다.
VC_ATTACK = "내전 공격팀"
VC_DEFENSE = "내전 수비팀"


def tier_of(role_names):
    """역할명들 중 가장 높은 티어를 (이름, 가중치)로 반환. 티어 역할이 없으면 None."""
    best = None
    for name in role_names:
        weight = TIER_WEIGHTS.get(name)
        if weight is not None and (best is None or weight > best[1]):
            best = (name, weight)
    return best


def balance(players, exclude=None, rng=random):
    """티어합 차가 최소인 5:5 분할을 무작위로 하나 고른다.

    players: [(id, weight), ...], 정확히 ROSTER(10)명.
    exclude: 직전 분할(첫 side의 frozenset). 재배정 시 직전 조합은 후보에서 아예
    빼므로(대안 분할이 항상 존재) 같은 조합이 다시 나오지 않고, 남은 최소차 후보
    중에서는 직전과 팀메이트가 가장 덜 겹치는 분할만 남긴다.
    반환: (side_a, side_b). side_a는 항상 players[0]을 포함(대칭 중복 제거 → 재배정
    제외가 일관). 어느 쪽이 공격인지는 호출부에서 코인플립으로 정한다.
    """
    ids = [p[0] for p in players]
    wmap = dict(players)
    first = ids[0]
    total = sum(wmap.values())
    half = len(ids) // 2

    best_diff = None
    candidates = []
    # first를 고정하고 나머지에서 half-1명을 뽑으면 {a,b} 대칭쌍 중 한쪽만 생성된다.
    # 전체 합은 불변이므로 한쪽 합만으로 차이를 구한다: |side - (total-side)| = |2*side - total|.
    for combo in itertools.combinations(ids[1:], half - 1):
        side = frozenset((first, *combo))
        if side == exclude:
            continue
        diff = abs(2 * sum(wmap[i] for i in side) - total)
        if best_diff is None or diff < best_diff:
            best_diff, candidates = diff, [side]
        elif diff == best_diff:
            candidates.append(side)

    if exclude is not None:
        # |side∩직전|이 절반(2.5)에 가까울수록 같은 팀을 또 하는 쌍이 적다.
        # 두 side 모두 first를 포함하므로 겹침만으로 라벨 대칭 없이 비교된다.
        rekey = lambda side: abs(2 * len(side & exclude) - half)
        best = min(map(rekey, candidates))
        candidates = [c for c in candidates if rekey(c) == best]
    pick = rng.choice(candidates)
    return list(pick), [i for i in ids if i not in pick]
