import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv('REPRO_DATA', ROOT / 'data'))
END = {'SUCCEEDED','FAILED','CANCELLED','NEEDS_INFO'}
lock = threading.RLock()
wake = threading.Event()


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def db():
    with lock:
        conn = sqlite3.connect(DATA / 'repro.db')
        try:
            with conn:
                yield conn
        finally:
            conn.close()


def init():
    DATA.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, status TEXT, payload TEXT, request_key TEXT UNIQUE)')
        for (payload,) in conn.execute("SELECT payload FROM jobs WHERE status NOT IN ('QUEUED','SUCCEEDED','FAILED','CANCELLED','NEEDS_INFO')").fetchall():
            job = json.loads(payload)
            job.update(status='FAILED',error='服务中断，请重试')
            save(conn,job)


def save(conn,job):
    conn.execute('UPDATE jobs SET status=?,payload=? WHERE id=?',(job['status'],json.dumps(job,ensure_ascii=False),job['id']))


def create(repo,url,commit,key=None):
    job = dict(id=uuid.uuid4().hex,repo=repo,issue_url=url,title='示例 · 负数除法取整错误' if not url else repo+' #'+url.rstrip('/').split('/')[-1],commit=commit,status='QUEUED',created_at=now(),error='',steps=[],patch='',report='',tests=[],diagnosis=None,a2a=None,tokens=0,attempts=0)
    with db() as conn:
        if key:
            row = conn.execute('SELECT payload FROM jobs WHERE request_key=?',(key,)).fetchone()
            if row:
                return json.loads(row[0])
        conn.execute('INSERT INTO jobs VALUES (?,?,?,?)',(job['id'],job['status'],json.dumps(job),key))
    wake.set()
    return job


def get(uid):
    with db() as conn:
        row = conn.execute('SELECT payload FROM jobs WHERE id=?',(uid,)).fetchone()
    return json.loads(row[0]) if row else None


def listing(queued=False):
    sql = "WHERE status='QUEUED' ORDER BY rowid LIMIT 1" if queued else 'ORDER BY rowid DESC LIMIT 50'
    with db() as conn:
        return [json.loads(row[0]) for row in conn.execute('SELECT payload FROM jobs '+sql)]


class Stopped(Exception):
    pass


def update(uid,status=None,detail='',**fields):
    with db() as conn:
        job = json.loads(conn.execute('SELECT payload FROM jobs WHERE id=?',(uid,)).fetchone()[0])
        if job['status'] in END:
            raise Stopped()
        if status:
            job['status']=status
            job['steps'].append(dict(name=status,detail=detail,at=now()))
        job.update(fields)
        save(conn,job)
    return job
