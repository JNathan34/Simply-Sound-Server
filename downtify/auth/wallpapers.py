"""Private, opt-in Theme Studio images. Never part of a public profile."""

import json
import re
import time
from io import BytesIO

from fastapi import HTTPException
from PIL import Image

MAX_BYTES = 16 * 1024 * 1024
_FORMATS = {'jpg': 'JPEG', 'webp': 'WEBP', 'gif': 'GIF'}
_NAME = re.compile(r'[a-f0-9-]{36}\.(jpg|webp|gif)')


def init(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sound_wallpapers (
            owner BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL, content BYTEA NOT NULL,
            size BIGINT NOT NULL, created BIGINT NOT NULL,
            linked INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(owner,name)
        )""")


def _valid(name, data):
    suffix = _NAME.fullmatch(name)
    if not suffix or not (0 < len(data) <= MAX_BYTES):
        return False
    try:
        with Image.open(BytesIO(data), formats=[_FORMATS[suffix[1]]]) as image:
            if image.width * image.height > 6_000_000:
                return False
            image.load()
        return True
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError):
        return False


def upload(db, uid, name, data):
    if not _valid(name, data):
        raise HTTPException(422)
    now = int(time.time())
    with db.connect() as conn:
        # Serialise the quota check on this account. An interrupted Apply
        # can retry the same upload without using more space.
        conn.execute('UPDATE users SET id=id WHERE id=?', (uid,))
        conn.execute(
            'DELETE FROM sound_wallpapers WHERE owner=? AND linked=0 AND created<?',
            (uid, now - 86400),
        )
        existing = conn.execute(
            'SELECT content FROM sound_wallpapers WHERE owner=? AND name=?',
            (uid, name),
        ).fetchone()
        if existing:
            if bytes(existing['content']) != data:
                raise HTTPException(409)
            return
        usage = conn.execute(
            'SELECT COUNT(*) AS n, SUM(size) AS used FROM sound_wallpapers WHERE owner=?',
            (uid,),
        ).fetchone()
        if (
            usage['n'] >= 32
            or (usage['used'] or 0) + len(data) > 128 * 1024**2
        ):
            raise HTTPException(413)
        conn.execute(
            'INSERT INTO sound_wallpapers(owner,name,content,size,created) VALUES(?,?,?,?,?)',
            (uid, name, data, len(data), now),
        )


def download(db, uid, name):
    with db.connect() as conn:
        row = conn.execute(
            'SELECT content FROM sound_wallpapers WHERE owner=? AND name=?',
            (uid, name),
        ).fetchone()
    if not row:
        raise HTTPException(404)
    return bytes(row['content'])


def reconcile(conn, uid, book):
    """Remove previously linked images once a synced look stops using them."""
    try:
        decoded = json.loads(book or '{}')
        names = decoded.get('syncedPhotos', [])
    except (AttributeError, TypeError, ValueError, RecursionError):
        return
    if not isinstance(names, list) or len(names) > 25:
        return
    for row in conn.execute(
        'SELECT name,linked FROM sound_wallpapers WHERE owner=?', (uid,)
    ).fetchall():
        key = uid, row['name']
        if row['name'] in names and not row['linked']:
            conn.execute(
                'UPDATE sound_wallpapers SET linked=1 WHERE owner=? AND name=?',
                key,
            )
        elif row['name'] not in names and row['linked']:
            conn.execute(
                'DELETE FROM sound_wallpapers WHERE owner=? AND name=?', key
            )
