from dataclasses import dataclass
import re

LABEL = re.compile(r'[a-zA-Z][a-zA-Z0-9_.-]{0,39}\Z')


def tag(value):
    if not isinstance(value, str) or not LABEL.fullmatch(value):
        raise ValueError('invalid route capture label')
    return value


@dataclass(frozen=True)
class Window:
    tokens: int
    experts: int

    def __post_init__(self):
        if type(self.tokens) is not int or not 1 <= self.tokens <= 65536:
            raise ValueError('invalid token count')
        if type(self.experts) is not int or not 1 <= self.experts <= 511:
            raise ValueError('invalid expert count')


@dataclass(frozen=True)
class Lane:
    shard: int
    number: int
    low: int
    high: int
    symbol: int
    evidence: tuple[int, int]

    def __post_init__(self):
        if self.shard < 0 or self.number < 0 or not 0 <= self.low < self.high:
            raise ValueError('invalid route bounds')
        if self.symbol < 0 or not 0 <= self.evidence[0] < self.evidence[1]:
            raise ValueError('invalid run proof')
