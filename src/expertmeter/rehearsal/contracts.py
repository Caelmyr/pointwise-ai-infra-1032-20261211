from dataclasses import dataclass
from hashlib import sha256

from ..fragments.contracts import tag


@dataclass(frozen=True)
class Reservation:
    cycle: str
    capture: str
    revision: str
    slots: int
    mode: str
    expert: int | None = None

    def __post_init__(self):
        tag(self.cycle)
        tag(self.capture)
        if not isinstance(self.revision, str) or len(self.revision) != 64 or len(bytes.fromhex(self.revision)) != 32:
            raise ValueError('invalid measurement revision')
        if type(self.slots) is not int or not 1 <= self.slots <= 65536:
            raise ValueError('invalid replay scope')
        if self.mode not in ('contention', 'isolated'):
            raise ValueError('unknown replay mode')
        if self.mode == 'isolated' and (type(self.expert) is not int or self.expert < 0):
            raise ValueError('isolated replay needs an expert')
        if self.mode == 'contention' and self.expert is not None:
            raise ValueError('contention replay uses the full window')


def activation_key(revision, expert, position):
    return sha256(f'{revision}\n{expert}\n{position}'.encode()).hexdigest()[:20]
