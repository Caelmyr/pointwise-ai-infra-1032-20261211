from .contracts import MAX_VARINT, RECORD, Reject, VERSION, Word
from .decode import Reader


def varint(number):
    if type(number) is not int or not 0 <= number <= MAX_VARINT:
        raise ValueError('invalid binary integer')
    possible = bytearray()
    while number > 127:
        possible.append((number & 127) | 128)
        number >>= 7
    possible.append(number)
    return bytes(possible)


def packet(shard, first, words):
    words = tuple(Word(*item) for item in words)
    if not 0 <= shard <= 4095 or not 1 <= len(words) <= 4096:
        raise ValueError('invalid writer scope')
    stream = [bytes((RECORD, VERSION)), varint(shard), varint(first), varint(len(words))]
    for item in words:
        stream.extend((varint(item.length), varint(item.symbol)))
    return b''.join(stream)


def frames(chunks, cap=4096):
    state = Reader(cap)
    for chunk in chunks:
        yield from state.read(chunk)
    tail = state.finish()
    if tail is not None:
        yield tail


def inspect(chunks):
    rows = []
    for element in frames(chunks):
        if isinstance(element, Reject):
            rows.append({'range': [element.begin, element.stop], 'fault': element.reason})
        else:
            rows.append({'range': [element.begin, element.stop], 'shard': element.shard, 'first': element.first,
                         'words': [[word.length, word.symbol] for word in element.runs]})
    return rows
