from contextlib import closing
import json
from pathlib import Path
import sqlite3


class PlaybackJournal:
    def __init__(self, file):
        database = Path(file)
        database.parent.mkdir(parents=True, exist_ok=True)
        self.path = database
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS replay (
                launch INTEGER PRIMARY KEY AUTOINCREMENT,
                cycle TEXT NOT NULL,
                immutable TEXT NOT NULL
            )''')
            conn.execute('CREATE INDEX IF NOT EXISTS by_cycle ON replay(cycle, launch)')

    def append(self, cycle, outcome):
        payload = json.dumps(outcome, sort_keys=True, separators=(',', ':'))
        with closing(sqlite3.connect(self.path)) as conn, conn:
            job = conn.execute('INSERT INTO replay(cycle,immutable) VALUES(?,?)', (cycle, payload)).lastrowid
        return {'launch': job, **json.loads(payload)}

    def fetch(self, ref):
        with closing(sqlite3.connect(self.path)) as conn:
            row = conn.execute('SELECT immutable FROM replay WHERE launch=?', (ref,)).fetchone()
        if row is None:
            raise KeyError(ref)
        return {'launch': ref, **json.loads(row[0])}

    def history(self, cycle):
        with closing(sqlite3.connect(self.path)) as conn:
            entries = conn.execute('SELECT launch FROM replay WHERE cycle=? ORDER BY launch', (cycle,))
            return [row[0] for row in entries]
