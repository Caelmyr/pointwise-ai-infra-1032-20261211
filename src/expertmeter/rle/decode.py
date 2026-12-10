from .contracts import MAX_FRAME_BYTES, MAX_VARINT, RECORD, Reject, RunFrame, VERSION, Word


class Leb128:
    def __init__(self):
        self.value = 0
        self.shift = 0

    def accept(self, byte):
        self.value |= (byte & 127) << self.shift
        if self.value > MAX_VARINT or (self.shift == 28 and byte >= 128):
            raise ValueError('varint_overflow')
        if byte >= 128:
            self.shift += 7
            return None
        if self.shift and byte == 0:
            raise ValueError('varint_noncanonical')
        result = self.value
        self.value = self.shift = 0
        return result


class Reader:
    def __init__(self, max_runs=4096):
        if not 1 <= max_runs <= 4096:
            raise ValueError('run count outside bounds')
        self.max_runs = max_runs
        self.position = 0
        self.begin = None
        self.shard = None
        self.first = None
        self.run_count = None
        self.run_length = None
        self.values = []
        self.word = Leb128()
        self.mode = 'separator'
        self.rejected_from = None
        self.frame_bytes = 0

    def read(self, chunk):
        for byte in chunk:
            current = self.position
            self.position += 1
            if self.mode == 'separator':
                if byte != RECORD:
                    if self.rejected_from is None:
                        self.rejected_from = current
                    continue
                if self.rejected_from is not None:
                    yield Reject(self.rejected_from, current, 'seek_marker')
                    self.rejected_from = None
                self.begin = current
                self.frame_bytes = 0
                self.mode = 'version'
                continue
            self.frame_bytes += 1
            if self.frame_bytes > MAX_FRAME_BYTES:
                yield Reject(self.begin, self.position, 'frame_too_large')
                self._reset()
                continue
            try:
                frame = self._advance(byte)
            except ValueError as exc:
                yield Reject(self.begin, self.position, str(exc))
                self._reset()
            else:
                if frame is not None:
                    yield frame
                    self._reset()

    def _advance(self, byte):
        if self.mode == 'version':
            if byte != VERSION:
                raise ValueError('wrong_version')
            self.mode = 'fields'
            return None
        value = self.word.accept(byte)
        if value is None:
            return None
        if self.shard is None:
            self.shard = value
        elif self.first is None:
            self.first = value
        elif self.run_count is None:
            if not 1 <= value <= self.max_runs:
                raise ValueError('run_count_limit')
            self.run_count = value
        elif self.run_length is None:
            self.run_length = value
        else:
            self.values.append(Word(self.run_length, value))
            self.run_length = None
            if len(self.values) == self.run_count:
                return RunFrame(self.shard, self.first, tuple(self.values), self.begin, self.position)
        return None

    def _reset(self):
        self.mode = 'separator'
        self.begin = self.shard = self.first = self.run_count = self.run_length = None
        self.values.clear()
        self.word = Leb128()
        self.frame_bytes = 0

    def finish(self):
        if self.begin is not None:
            tail = Reject(self.begin, self.position, 'truncated_frame')
            self._reset()
            return tail
        if self.rejected_from is not None:
            tail = Reject(self.rejected_from, self.position, 'seek_marker')
            self.rejected_from = None
            return tail
        return None
