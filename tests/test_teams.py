import itertools
import random

from bot import teams


def test_tier_of_picks_highest():
    # 여러 티어 역할이 섞여 있으면 가장 높은 티어를 채택.
    assert teams.tier_of(["골드", "다이아몬드", "@everyone"]) == ("다이아몬드", 6)


def test_tier_of_none_when_no_tier_role():
    # 티어 역할이 하나도 없으면 None(→ 호출부에서 리젝).
    assert teams.tier_of(["발로봇", "@everyone"]) is None


def test_balance_splits_into_two_teams_of_five():
    players = [(i, 5) for i in range(10)]
    a, b = teams.balance(players, rng=random.Random(0))
    assert len(a) == 5 and len(b) == 5
    assert set(a) | set(b) == {i for i in range(10)} and not (set(a) & set(b))


def test_balance_achieves_zero_diff_when_possible():
    # 좌우 대칭 가중치 → 완전 균형(차이 0) 분할이 존재.
    weights = [9, 9, 1, 1, 5, 5, 3, 3, 7, 7]
    players = list(enumerate(weights))
    a, b = teams.balance(players, rng=random.Random(0))
    wmap = dict(players)
    assert sum(wmap[i] for i in a) == sum(wmap[i] for i in b)


def test_balance_is_minimal_over_all_splits():
    # 반환 분할의 티어합 차가 전수 조사 최소값과 같아야 한다.
    weights = [9, 8, 7, 6, 5, 5, 4, 3, 2, 1]
    players = list(enumerate(weights))
    a, b = teams.balance(players, rng=random.Random(1))
    wmap = dict(players)
    diff = abs(sum(wmap[i] for i in a) - sum(wmap[i] for i in b))
    ids = list(range(10))
    best = min(
        abs(sum(wmap[i] for i in c) - sum(wmap[i] for i in set(ids) - set(c)))
        for c in itertools.combinations(ids, 5))
    assert diff == best


def test_balance_reroll_excludes_previous_split():
    # 전원 동일 가중치 → 최소차 후보가 많음. 직전 조합은 재배정에서 제외.
    players = [(i, 5) for i in range(10)]
    a, _ = teams.balance(players, rng=random.Random(2))
    prev = frozenset(a)
    a2, _ = teams.balance(players, exclude=prev, rng=random.Random(2))
    assert frozenset(a2) != prev


def test_balance_reroll_never_repeats_even_when_unique_minimum():
    # 가중치가 2의 거듭제곱 → 모든 분할의 티어합 차가 서로 달라 최소차 분할이 유일.
    # 직전 조합이 유일한 최소차여도 그대로 반환하지 않는다(반복 회피가 밸런스보다 우선).
    players = list(enumerate([1, 2, 4, 8, 16, 32, 64, 128, 256, 512]))
    a, _ = teams.balance(players, rng=random.Random(0))
    prev = frozenset(a)
    for seed in range(5):
        a2, _ = teams.balance(players, exclude=prev, rng=random.Random(seed))
        assert frozenset(a2) != prev


def test_balance_reroll_minimizes_repeated_teammates():
    # 전원 동일 가중치(모든 분할이 최소차) → 직전 side와 2~3명만 겹치는 분할만 나와야 한다.
    # (겹침 2~3명 = 같은 팀을 또 하는 팀메이트 쌍 최소)
    players = [(i, 5) for i in range(10)]
    a, _ = teams.balance(players, rng=random.Random(0))
    prev = frozenset(a)
    for seed in range(20):
        a2, _ = teams.balance(players, exclude=prev, rng=random.Random(seed))
        assert len(frozenset(a2) & prev) in (2, 3)


def test_balance_canonical_side_contains_first_player():
    # 재배정 제외가 일관되게 동작하도록, 첫 번째 side는 항상 players[0]을 포함(대칭 중복 제거).
    players = list(enumerate([9, 1, 8, 2, 7, 3, 6, 4, 5, 5]))
    a, _ = teams.balance(players, rng=random.Random(3))
    assert players[0][0] in a
