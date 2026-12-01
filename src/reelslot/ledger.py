from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
import json

from .domain import LoanWindow, InputError, RevisionConflict, LoanRelease, canonical, fingerprint, integer


class BookingRegister:
    """Content-addressed blocks keep unchanged lists and record rows across feeds."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS blocks(hash TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS manifests(id INTEGER PRIMARY KEY, clock INTEGER NOT NULL,
                    hash TEXT NOT NULL REFERENCES blocks(hash));
                CREATE TABLE IF NOT EXISTS release_marks(sequence INTEGER PRIMARY KEY,
                    starts INTEGER NOT NULL, manifest INTEGER NOT NULL REFERENCES manifests(id), event TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS by_time ON release_marks(starts DESC,sequence DESC);
                CREATE TABLE IF NOT EXISTS displayed(owner TEXT, call TEXT, sequence INTEGER, output TEXT NOT NULL,
                    PRIMARY KEY(owner,call,sequence));
                CREATE TABLE IF NOT EXISTS open_turns(owner TEXT, thread TEXT, step INTEGER,
                    entitlement TEXT, last_hint TEXT, generation_mark INTEGER, PRIMARY KEY(owner,thread));
            ''')

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path,timeout=8)) as conn:
            conn.execute('PRAGMA foreign_keys=ON')
            conn.row_factory = sqlite3.Row
            with conn:
                yield conn

    def save_block(self, conn, value):
        checksum = fingerprint(value)
        conn.execute('INSERT OR IGNORE INTO blocks(hash,data) VALUES (?,?)',(checksum,canonical(value)))
        return checksum

    @staticmethod
    def read_block(conn, checksum):
        found = conn.execute('SELECT data FROM blocks WHERE hash=?',(checksum,)).fetchone()
        if not found:
            raise InputError('manifest block unavailable')
        return json.loads(found['data'])

    def unpack(self, conn, header):
        manifest = self.read_block(conn,header)
        arrays = {name:[self.read_block(conn,key) for key in hashes] for name,hashes in manifest['arrays'].items()}
        values = {name:self.read_block(conn,key) for name,key in manifest['values'].items()}
        return arrays | values

    def current(self, conn, point=None):
        args = () if point is None else (point,)
        terms = '' if point is None else 'WHERE starts<=?'
        return conn.execute('SELECT sequence,starts,manifest,event FROM release_marks '+terms+
                            ' ORDER BY starts DESC,sequence DESC LIMIT 1',args).fetchone()

    def view(self, conn, mark):
        if not mark:
            return LoanWindow(LoanRelease(0,0,fingerprint({})),{})
        row = conn.execute('SELECT hash FROM manifests WHERE id=?',(mark['manifest'],)).fetchone()
        decoded = self.unpack(conn,row['hash'])
        rights_revision = LoanRelease(mark['sequence'],mark['manifest'],fingerprint(decoded))
        return LoanWindow(rights_revision,decoded)

    @contextmanager
    def writer(self, expected, point):
        integer(expected,'expected cursor')
        integer(point,'activation time')
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            head = self.current(conn)
            actual = head['sequence'] if head else 0
            if expected != actual:
                raise RevisionConflict(f'expected cursor {expected}, current {actual}')
            if head and point < head['starts']:
                raise InputError('cannot backdate a release')
            yield conn,actual+1,head

    def publish(self, expected, at, mutate):
        with self.writer(expected,at) as (conn,sequence,head):
            body = mutate(self.view(conn,head).data)
            index = {'arrays':{},'values':{}}
            try:
                for name, contents in body.items():
                    if isinstance(contents,list):
                        index['arrays'][name] = [self.save_block(conn,item) for item in contents]
                    else:
                        index['values'][name] = self.save_block(conn,contents)
                digest = self.save_block(conn,index)
            except (TypeError,ValueError) as exc:
                raise InputError('unserializable release block') from exc
            root = conn.execute('INSERT INTO manifests(clock,hash) VALUES (?,?)',(at,digest)).lastrowid
            conn.execute('INSERT INTO release_marks VALUES (?,?,?,?)',(sequence,at,root,'publish'))
        return LoanWindow(LoanRelease(sequence,root,fingerprint(body)),body)

    def rollback(self, expected, at, target):
        integer(target,'rollback generation',1)
        with self.writer(expected,at) as (conn,sequence,_):
            version = conn.execute('SELECT clock,hash FROM manifests WHERE id=?',(target,)).fetchone()
            if version is None or version['clock'] > at:
                raise InputError('unknown edition or future generation')
            content = self.unpack(conn,version['hash'])
            conn.execute('INSERT INTO release_marks VALUES (?,?,?,?)',(sequence,at,target,'restore'))
            return LoanWindow(LoanRelease(sequence,target,fingerprint(content)),content)

    def frame(self, as_of):
        with self.connect() as conn:
            conn.execute('BEGIN')
            head = self.current(conn)
            chosen = self.current(conn,as_of)
            return self.view(conn,chosen),head['sequence'] if head else 0

    def status(self):
        with self.connect() as connection:
            mark = self.current(connection)
        if not mark:
            return dict(status='ready',cursor=0,generation=0,effective=None)
        return dict(status='ready',cursor=mark['sequence'],generation=mark['manifest'],effective=mark['starts'])

    def timeline(self):
        with self.connect() as conn:
            events = conn.execute('''SELECT sequence AS cursor,starts AS at,manifest AS generation,event AS operation
                FROM release_marks ORDER BY sequence DESC LIMIT 50''')
            return [dict(event) for event in events]

    def contextual_hint(self, actor, session, turn, cursor, visibility):
        with self.connect() as conn:
            result = conn.execute('''SELECT last_hint FROM open_turns WHERE owner=? AND thread=?
                AND step=? AND entitlement=? AND generation_mark=?''',(actor,session,turn-1,visibility,cursor)).fetchone()
        return result['last_hint'] if result else ''

    def record(self, actor, request, rights_revision, reply, conversation=None):
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            values = actor,request,rights_revision.cursor
            changed = conn.execute('INSERT OR IGNORE INTO displayed VALUES (?,?,?,?)',(*values,canonical(reply))).rowcount
            if changed and conversation:
                thread, step, permissions, anchor = conversation
                marker = self.current(conn)
                if marker and marker['sequence'] == rights_revision.cursor:
                    conn.execute('''INSERT INTO open_turns VALUES (?,?,?,?,?,?) ON CONFLICT(owner,thread) DO UPDATE
                        SET step=excluded.step, entitlement=excluded.entitlement,last_hint=excluded.last_hint,
                        generation_mark=excluded.generation_mark WHERE excluded.generation_mark>open_turns.generation_mark
                        OR (excluded.generation_mark=open_turns.generation_mark AND excluded.step>open_turns.step)''',
                                 (actor,thread,step,permissions,anchor,rights_revision.cursor))
            content = conn.execute('SELECT output FROM displayed WHERE owner=? AND call=? AND sequence=?',values).fetchone()
            return json.loads(content['output'])
