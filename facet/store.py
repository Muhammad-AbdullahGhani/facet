"""The index on disk: one SQLite file.

item   one file in the library (a photo, a recording, a video, a PDF, a note)
piece  something searchable inside it: a passage of a page, a stretch of speech, a video frame, the photo itself,
       text read off an image. Every piece has a vector in each embedding space it was indexed in.
"""
import json
import sqlite3
import threading
import time

import numpy as np

from . import config

SCHEMA = '''
create table if not exists items (
  id integer primary key, path text unique not null, kind text not null, name text not null,
  size integer, mtime real, info text default '{}', status text default 'new', error text default '', added real
);
create table if not exists pieces (
  id integer primary key, item_id integer not null references items(id) on delete cascade,
  kind text not null,          -- 'text' or 'image'
  source text not null,        -- page, ocr, speech, frame, photo, page-image, note
  page integer, start real, end real,
  text text default ''
);
create index if not exists pieces_item on pieces(item_id);
create table if not exists vectors (
  piece_id integer not null references pieces(id) on delete cascade, space text not null, vec blob not null,
  primary key (piece_id, space)
);
create table if not exists events (
  id integer primary key, at real, kind text, detail text
);
'''


class Store:
    def __init__(self, path=None):
        self.path = path or (config.home() / 'facet.db')
        self.lock = threading.RLock()   # one writer at a time
        self._local = threading.local()  # one connection per thread: the web server reads from many threads at once
        self._all = []
        self.db.execute('pragma journal_mode = wal')
        self.db.executescript(SCHEMA)

    @property
    def db(self):
        con = getattr(self._local, 'con', None)
        if con is None:
            con = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
            con.row_factory = sqlite3.Row
            con.execute('pragma foreign_keys = on')
            self._local.con = con
            with self.lock:
                self._all.append(con)
        return con

    def close(self):
        with self.lock:
            for con in self._all:
                con.close()
            self._all.clear()
        self._local = threading.local()

    # items
    def item_by_path(self, path):
        return self.db.execute('select * from items where path = ?', (str(path),)).fetchone()

    def add_item(self, path, kind, name, size, mtime):
        with self.lock, self.db:
            old = self.item_by_path(path)
            if old:
                self.db.execute('delete from pieces where item_id = ?', (old['id'],))
                self.db.execute('update items set kind=?, name=?, size=?, mtime=?, status=?, error=?, info=? where id=?',
                                (kind, name, size, mtime, 'indexing', '', '{}', old['id']))
                return old['id']
            cur = self.db.execute('insert into items (path, kind, name, size, mtime, status, added) values (?,?,?,?,?,?,?)',
                                  (str(path), kind, name, size, mtime, 'indexing', time.time()))
            return cur.lastrowid

    def finish_item(self, item_id, info, status='ready', error=''):
        with self.lock, self.db:
            self.db.execute('update items set info=?, status=?, error=? where id=?', (json.dumps(info), status, error, item_id))

    def remove_item(self, item_id):
        with self.lock, self.db:
            self.db.execute('delete from items where id = ?', (item_id,))

    def items(self, kind=None):
        q, args = 'select * from items', ()
        if kind:
            q, args = q + ' where kind = ?', (kind,)
        return [self._item(r) for r in self.db.execute(q + ' order by id', args)]

    def item(self, item_id):
        r = self.db.execute('select * from items where id = ?', (item_id,)).fetchone()
        return self._item(r) if r else None

    @staticmethod
    def _item(r):
        d = dict(r)
        d['info'] = json.loads(d['info'] or '{}')
        return d

    # pieces and vectors
    def add_piece(self, item_id, kind, source, text='', page=None, start=None, end=None):
        with self.lock, self.db:
            cur = self.db.execute('insert into pieces (item_id, kind, source, page, start, end, text) values (?,?,?,?,?,?,?)',
                                  (item_id, kind, source, page, start, end, text))
            return cur.lastrowid

    def add_vectors(self, space, piece_ids, matrix):
        rows = [(pid, space, np.asarray(v, dtype=np.float16).tobytes()) for pid, v in zip(piece_ids, matrix)]
        with self.lock, self.db:
            self.db.executemany('insert or replace into vectors (piece_id, space, vec) values (?,?,?)', rows)

    def pieces(self, item_id=None):
        if item_id is None:
            rows = self.db.execute('select * from pieces order by id')
        else:
            rows = self.db.execute('select * from pieces where item_id = ? order by id', (item_id,))
        return [dict(r) for r in rows]

    def piece(self, piece_id):
        r = self.db.execute('select * from pieces where id = ?', (piece_id,)).fetchone()
        return dict(r) if r else None

    def matrix(self, space):
        """All vectors of one space: (piece ids, float32 matrix). Only pieces of finished items."""
        rows = self.db.execute('''select v.piece_id, v.vec from vectors v join pieces p on p.id = v.piece_id
                                  join items i on i.id = p.item_id where v.space = ? and i.status = 'ready' order by v.piece_id''', (space,)).fetchall()
        if not rows:
            return np.zeros(0, np.int64), None
        ids = np.array([r[0] for r in rows], dtype=np.int64)
        mat = np.stack([np.frombuffer(r[1], dtype=np.float16) for r in rows]).astype(np.float32)
        return ids, mat

    def spaces(self):
        return [r[0] for r in self.db.execute('select distinct space from vectors')]

    # a log of everything that left the computer
    def log(self, kind, detail):
        with self.lock, self.db:
            self.db.execute('insert into events (at, kind, detail) values (?,?,?)', (time.time(), kind, json.dumps(detail)))

    def events(self, limit=50):
        rows = self.db.execute('select * from events order by id desc limit ?', (limit,)).fetchall()
        return [{**dict(r), 'detail': json.loads(r['detail'])} for r in rows]

    def counts(self):
        out = {r[0]: r[1] for r in self.db.execute("select kind, count(*) from items where status = 'ready' group by kind")}
        out['pieces'] = self.db.execute('select count(*) from pieces').fetchone()[0]
        out['failed'] = self.db.execute("select count(*) from items where status = 'failed'").fetchone()[0]
        return out
