from pathlib import Path
import sqlite3
from contextlib import closing

from .contracts import Measurement


class MeasurementLog:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as conn, conn:
            conn.execute('PRAGMA journal_mode = WAL')
            conn.execute('''CREATE TABLE IF NOT EXISTS measures(
                name TEXT NOT NULL, revision TEXT NOT NULL, raw BLOB NOT NULL,
                PRIMARY KEY(name, revision)
            )''')
            conn.execute('CREATE TABLE IF NOT EXISTS head(name TEXT PRIMARY KEY, revision TEXT NOT NULL)')

    def db(self):
        return closing(sqlite3.connect(self.path))

    def pin(self, record):
        with self.db() as conn, conn:
            conn.execute('INSERT OR IGNORE INTO measures VALUES (?,?,?)', (record.name, record.revision, record.raw))
            conn.execute('INSERT INTO head VALUES(?,?) ON CONFLICT(name) DO UPDATE SET revision=excluded.revision',
                         (record.name, record.revision))

    def load(self, label, revision=None):
        with self.db() as conn:
            if revision is None:
                row = conn.execute('SELECT revision,raw FROM measures JOIN head USING(name,revision) WHERE name=?',
                                   (label,)).fetchone()
            else:
                row = conn.execute('SELECT revision,raw FROM measures WHERE name=? AND revision=?',
                                   (label, revision)).fetchone()
        if row is None:
            raise KeyError(label)
        return Measurement(label, *row)

    def history(self, name):
        with self.db() as conn:
            return [rev for rev, in conn.execute('SELECT revision FROM measures WHERE name=? ORDER BY rowid', (name,))]

    def revision_count(self, name):
        with self.db() as conn:
            return conn.execute('SELECT count(*) FROM measures WHERE name=?', (name,)).fetchone()[0]

    def head_rows(self, limit):
        with self.db() as conn:
            return conn.execute('SELECT name,revision FROM head ORDER BY name LIMIT ?', (limit,)).fetchall()
