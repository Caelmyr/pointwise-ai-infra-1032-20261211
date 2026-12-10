from contextlib import closing
import json
from pathlib import Path
import sqlite3


class PlaybackJournal:
    """One device reservation per fault cycle.

    A cycle row is inserted exactly once; concurrent or retried launch calls
    for the same cycle read back the single committed receipt instead of
    submitting a second device task. Legacy logs created before the unique
    per-cycle constraint existed are migrated while keeping every old receipt
    readable.
    """

    def __init__(self, file):
        database = Path(file)
        database.parent.mkdir(parents=True, exist_ok=True)
        self.path = database
        with closing(sqlite3.connect(self.path, timeout=30)) as conn, conn:
            conn.execute('PRAGMA busy_timeout = 30000')
            conn.execute('''CREATE TABLE IF NOT EXISTS replay (
                launch INTEGER PRIMARY KEY AUTOINCREMENT,
                cycle TEXT NOT NULL UNIQUE,
                immutable TEXT NOT NULL
            )''')
            conn.execute('CREATE INDEX IF NOT EXISTS by_cycle ON replay(cycle, launch)')
            self._migrate_legacy(conn)

    @staticmethod
    def _has_unique_cycle(conn):
        for (name,) in conn.execute("SELECT name FROM pragma_index_list('replay')"):
            columns = [row[2] for row in conn.execute(f'PRAGMA index_info("{name}")')]
            if columns == ['cycle']:
                unique = conn.execute('SELECT "unique" FROM pragma_index_list("replay") WHERE name=?',
                                      (name,)).fetchone()[0]
                if unique:
                    return True
        return False

    def _migrate_legacy(self, conn):
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='replay'").fetchone():
            return
        if self._has_unique_cycle(conn):
            return
        # Legacy schema allowed several launches per cycle. Preserve every old
        # receipt in replay_legacy and carry the earliest launch per cycle into
        # the new single-reservation table.
        conn.execute('ALTER TABLE replay RENAME TO replay_legacy')
        conn.execute('''CREATE TABLE replay (
            launch INTEGER PRIMARY KEY AUTOINCREMENT,
            cycle TEXT NOT NULL UNIQUE,
            immutable TEXT NOT NULL
        )''')
        conn.execute('''INSERT INTO replay(launch, cycle, immutable)
                        SELECT launch, cycle, immutable FROM replay_legacy
                        WHERE launch IN (SELECT min(launch) FROM replay_legacy GROUP BY cycle)''')
        conn.execute('CREATE INDEX IF NOT EXISTS by_cycle ON replay(cycle, launch)')

    def reserve(self, cycle, outcome):
        """Commit the one device task for a cycle.

        Returns the stored receipt and whether this call performed the
        reservation (False when the cycle already held one).
        """
        payload = json.dumps(outcome, sort_keys=True, separators=(',', ':'))
        with closing(sqlite3.connect(self.path, timeout=30)) as conn:
            conn.execute('PRAGMA busy_timeout = 30000')
            try:
                with conn:
                    job = conn.execute('INSERT INTO replay(cycle,immutable) VALUES(?,?)',
                                       (cycle, payload)).lastrowid
            except sqlite3.IntegrityError:
                row = conn.execute('SELECT launch,immutable FROM replay WHERE cycle=?',
                                   (cycle,)).fetchone()
                return {'launch': row[0], **json.loads(row[1])}, False
        return {'launch': job, **json.loads(payload)}, True

    def fetch(self, ref):
        with closing(sqlite3.connect(self.path, timeout=30)) as conn:
            row = conn.execute('SELECT immutable FROM replay WHERE launch=?', (ref,)).fetchone()
            if row is None:
                legacy = conn.execute('SELECT name FROM sqlite_master WHERE type="table" AND name="replay_legacy"').fetchone()
                if legacy:
                    row = conn.execute('SELECT immutable FROM replay_legacy WHERE launch=?', (ref,)).fetchone()
        if row is None:
            raise KeyError(ref)
        return {'launch': ref, **json.loads(row[0])}

    def history(self, cycle):
        with closing(sqlite3.connect(self.path, timeout=30)) as conn:
            rows = [r[0] for r in conn.execute(
                'SELECT launch FROM replay WHERE cycle=? ORDER BY launch', (cycle,))]
            legacy = conn.execute('SELECT name FROM sqlite_master WHERE type="table" AND name="replay_legacy"').fetchone()
            if legacy:
                extra = [r[0] for r in conn.execute(
                    'SELECT launch FROM replay_legacy WHERE cycle=? ORDER BY launch', (cycle,))]
                rows = sorted(set(rows) | set(extra))
        return rows
