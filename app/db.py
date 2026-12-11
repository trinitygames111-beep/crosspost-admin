"""SQLite storage (stdlib). The database file lives in DATA_DIR, which is git-ignored."""
import os
import sqlite3
import time
from contextlib import contextmanager

from . import config

PLATFORMS = ("youtube", "instagram")

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY,
    created_by TEXT NOT NULL,
    created_at REAL NOT NULL,
    scheduled_at REAL NOT NULL,
    caption TEXT NOT NULL,
    hashtags TEXT NOT NULL,
    video_path TEXT NOT NULL,
    yt_privacy TEXT NOT NULL DEFAULT 'public'
);
CREATE TABLE IF NOT EXISTS targets (
    post_id INTEGER NOT NULL REFERENCES posts(id),
    platform TEXT NOT NULL,
    status TEXT NOT NULL,
    remote_id TEXT,
    url TEXT,
    error TEXT,
    updated_at REAL NOT NULL,
    PRIMARY KEY (post_id, platform)
);
CREATE TABLE IF NOT EXISTS post_stats (
    post_id INTEGER NOT NULL,
    platform TEXT NOT NULL,
    fetched_at REAL NOT NULL,
    views INTEGER, likes INTEGER, comments INTEGER, shares INTEGER
);
CREATE TABLE IF NOT EXISTS account_stats (
    platform TEXT NOT NULL,
    fetched_at REAL NOT NULL,
    followers INTEGER
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (email TEXT PRIMARY KEY, password_hash TEXT NOT NULL, created_at REAL NOT NULL);
"""


def path():
    return config.DATA_DIR / "app.db"


@contextmanager
def connect():
    config.DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = sqlite3.connect(path(), timeout=30)
    os.chmod(path(), 0o600)  # tokens and keys live here: owner-only
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init():
    with connect() as c:
        c.executescript(SCHEMA)


def kv_get(key):
    with connect() as c:
        row = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def kv_set(key, value):
    with connect() as c:
        c.execute("INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  (key, value))


def kv_delete(key):
    with connect() as c:
        c.execute("DELETE FROM kv WHERE key=?", (key,))


def create_post(created_by, scheduled_at, caption, hashtags, video_path, platforms, yt_privacy):
    now = time.time()
    with connect() as c:
        cur = c.execute(
            "INSERT INTO posts(created_by, created_at, scheduled_at, caption, hashtags, video_path, yt_privacy)"
            " VALUES(?,?,?,?,?,?,?)",
            (created_by, now, scheduled_at, caption, hashtags, str(video_path), yt_privacy))
        post_id = cur.lastrowid
        for p in platforms:
            c.execute("INSERT INTO targets(post_id, platform, status, updated_at) VALUES(?,?,?,?)",
                      (post_id, p, "scheduled", now))
    return post_id


def get_post(post_id):
    with connect() as c:
        return c.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()


def list_posts(limit=100):
    with connect() as c:
        posts = [dict(r) for r in c.execute("SELECT * FROM posts ORDER BY id DESC LIMIT ?", (limit,))]
        for p in posts:
            p["targets"] = {r["platform"]: dict(r) for r in
                            c.execute("SELECT * FROM targets WHERE post_id=?", (p["id"],))}
    return posts


def get_target(post_id, platform):
    with connect() as c:
        row = c.execute("SELECT * FROM targets WHERE post_id=? AND platform=?", (post_id, platform)).fetchone()
    return dict(row) if row else None


def update_target(post_id, platform, **fields):
    fields["updated_at"] = time.time()
    cols = ", ".join(f"{k}=?" for k in fields)
    with connect() as c:
        c.execute(f"UPDATE targets SET {cols} WHERE post_id=? AND platform=?",
                  (*fields.values(), post_id, platform))


def due_targets(now):
    with connect() as c:
        return [dict(r) for r in c.execute(
            "SELECT t.post_id, t.platform FROM targets t JOIN posts p ON p.id = t.post_id"
            " WHERE t.status='scheduled' AND p.scheduled_at <= ? ORDER BY p.scheduled_at", (now,))]


def published_targets():
    with connect() as c:
        return [dict(r) for r in c.execute(
            "SELECT post_id, platform, remote_id FROM targets WHERE status='published' AND remote_id IS NOT NULL")]


def add_post_stats(post_id, platform, views, likes, comments, shares):
    with connect() as c:
        c.execute("INSERT INTO post_stats VALUES(?,?,?,?,?,?,?)",
                  (post_id, platform, time.time(), views, likes, comments, shares))


def add_account_stats(platform, followers):
    with connect() as c:
        c.execute("INSERT INTO account_stats VALUES(?,?,?)", (platform, time.time(), followers))


def latest_post_stats():
    """{(post_id, platform): row} with the newest snapshot of each published target."""
    with connect() as c:
        rows = c.execute(
            "SELECT s.* FROM post_stats s JOIN (SELECT post_id, platform, MAX(fetched_at) m FROM post_stats"
            " GROUP BY post_id, platform) x ON x.post_id=s.post_id AND x.platform=s.platform AND x.m=s.fetched_at")
        return {(r["post_id"], r["platform"]): dict(r) for r in rows}


def follower_history(platform, since):
    with connect() as c:
        return [dict(r) for r in c.execute(
            "SELECT fetched_at, followers FROM account_stats WHERE platform=? AND fetched_at>=? ORDER BY fetched_at",
            (platform, since))]


def user_hash(email):
    with connect() as c:
        row = c.execute("SELECT password_hash FROM users WHERE email=?", (email,)).fetchone()
    return row["password_hash"] if row else None


def list_users():
    with connect() as c:
        return [r["email"] for r in c.execute("SELECT email FROM users ORDER BY email")]


def add_user(email, password_hash):
    with connect() as c:
        c.execute("INSERT INTO users VALUES(?,?,?) ON CONFLICT(email) DO UPDATE SET password_hash=excluded.password_hash",
                  (email, password_hash, time.time()))


def delete_user(email):
    with connect() as c:
        c.execute("DELETE FROM users WHERE email=?", (email,))
