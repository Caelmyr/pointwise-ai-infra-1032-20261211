from dataclasses import dataclass
from hashlib import sha256
import json

from ..fragments.contracts import tag


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


@dataclass(frozen=True)
class Measurement:
    name: str
    revision: str
    raw: bytes

    @classmethod
    def create(cls, name, report):
        raw = encode({'name': tag(name), 'report': report})
        return cls(name, sha256(raw).hexdigest(), raw)

    def verified(self):
        if sha256(self.raw).hexdigest() != self.revision:
            raise ValueError('measurement checksum mismatch')
        value = json.loads(self.raw)
        if value['name'] != self.name:
            raise ValueError('measurement has different capture identity')
        return {'revision': self.revision, **value}
