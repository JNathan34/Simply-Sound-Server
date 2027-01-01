"""Private listener conversations. Media never appears under the public music tree."""

import json
import subprocess
from io import BytesIO
from time import time_ns

from fastapi import HTTPException
from PIL import Image

MAX_FILE = 20 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024


def init(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sound_messages (
            sent BIGINT PRIMARY KEY,
            sender BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            recipient BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind TEXT NOT NULL, body TEXT NOT NULL, mime TEXT NOT NULL,
            content BYTEA, size BIGINT NOT NULL, seen INTEGER NOT NULL DEFAULT 0
        )""")
    conn.execute("""
        CREATE INDEX IF NOT EXISTS sound_thread ON sound_messages(sender, recipient, sent)
    """)

    conn.execute("""
        CREATE INDEX IF NOT EXISTS sound_unread ON sound_messages(recipient, sender, sent)
        WHERE seen=0
    """)


def unread_alerts(conn, uid):
    """One summary per mutual friend. Reading alerts never marks messages seen."""
    rows = conn.execute(
        """
        SELECT m.sender, m.kind, m.body, m.sent, unread.n,
               COALESCE(NULLIF(p.name,''),u.username) AS name
        FROM (
            SELECT sender, max(sent) AS latest, count(*) AS n
            FROM sound_messages WHERE recipient=? AND seen=0 GROUP BY sender
        ) unread
        JOIN sound_messages m ON m.sent=unread.latest
        JOIN users u ON u.id=m.sender
        LEFT JOIN sound_people p ON p.id=m.sender
        JOIN sound_links a ON a.sender=m.sender AND a.recipient=m.recipient
        JOIN sound_links b ON b.recipient=m.sender AND b.sender=m.recipient
        ORDER BY m.sent DESC""",
        (uid,),
    ).fetchall()
    return [
        dict(
            id=row['sender'],
            name=row['name'],
            state='friend',
            latest=row['sent'] // 1000000,
            unread=row['n'],
            preview=preview(row),
        )
        for row in rows
    ]


def preview(row):
    if row['kind'] == 'text':
        return row['body'][:100]
    return {'song': 'Song', 'photo': 'Photo', 'gif': 'GIF', 'video': 'Video'}[
        row['kind']
    ]


def check(conn, uid, peer):
    if (
        not 0 < peer <= 2147483647
        or peer == uid
        or not conn.execute(
            """SELECT 1 FROM sound_links a JOIN sound_links b
           ON a.sender=b.recipient AND a.recipient=b.sender
           WHERE a.sender=? AND a.recipient=?""",
            (uid, peer),
        ).fetchone()
    ):
        raise HTTPException(403)


def previews(conn, uid, people):
    results = []
    for person in people:
        entry = dict(person)
        if entry['state'] == 'friend':
            peer = entry['id']
            last = conn.execute(
                """
                SELECT sent,sender,body,kind FROM sound_messages WHERE
                  (sender=? AND recipient=?) OR (sender=? AND recipient=?)
                  ORDER BY sent DESC LIMIT 1""",
                (uid, peer, peer, uid),
            ).fetchone()
            if last:
                label = preview(last)
                entry['preview'] = (
                    'You · ' if last['sender'] == uid else ''
                ) + label
                entry['latest'] = last['sent'] // 1000000
                entry['unread'] = conn.execute(
                    """
                    SELECT count(*) AS n FROM sound_messages
                    WHERE sender=? AND recipient=? AND seen=0""",
                    (peer, uid),
                ).fetchone()['n']
        results.append(entry)
    return sorted(results, key=lambda entry: -entry.get('latest', 0))


def message(key, mine, kind, body):
    return dict(id=key, mine=mine, kind=kind, body=body, time=key // 1000000)


def save(conn, uid, peer, kind, body='', mime='', content=None):
    check(conn, uid, peer)
    # The transaction lock serializes sends and friendship changes.
    last = conn.execute(
        'SELECT max(sent) AS last FROM sound_messages'
    ).fetchone()['last']
    key = max(time_ns(), (last or 0) + 1)
    size = len(content) if content else 0
    if size:
        total = conn.execute(
            'SELECT sum(size) AS n FROM sound_messages WHERE sender=?', (uid,)
        ).fetchone()['n']
        if (total or 0) + size > MAX_TOTAL:
            raise HTTPException(413, 'Attachment storage full')
    conn.execute(
        """INSERT INTO sound_messages
        (sent,sender,recipient,kind,body,mime,content,size) VALUES(?,?,?,?,?,?,?,?)""",
        (key, uid, peer, kind, body, mime, content, size),
    )
    return dict(messages=[message(key, True, kind, body)])


def history(db, uid, peer, before):
    with db.connect() as conn:
        check(conn, uid, peer)
        rows = conn.execute(
            """
            SELECT sent,sender,kind,body,seen FROM sound_messages WHERE sent<? AND (
               (sender=? AND recipient=?) OR (sender=? AND recipient=?))
            ORDER BY sent DESC LIMIT 51""",
            (before or 2**63 - 1, uid, peer, peer, uid),
        ).fetchall()
    if not before and any(r['sender'] == peer and not r['seen'] for r in rows):
        with db.transaction(lock=True) as conn:
            check(conn, uid, peer)
            conn.execute(
                """UPDATE sound_messages SET seen=1
                WHERE sender=? AND recipient=? AND sent<=?""",
                (peer, uid, rows[0]['sent']),
            )
    return dict(
        messages=[
            message(r['sent'], r['sender'] == uid, r['kind'], r['body'])
            for r in rows[:50]
        ],
        more=len(rows) > 50,
    )


def check_upload(db, uid, peer):
    with db.connect() as conn:
        check(conn, uid, peer)


def inspect_media(data):
    if data[4:8] == b'ftyp' and data[8:12] not in {b'heic', b'avif', b'mif1'}:
        try:
            result = subprocess.run(
                [
                    'ffprobe',
                    '-v',
                    'error',
                    '-protocol_whitelist',
                    'pipe',
                    '-f',
                    'mov',
                    '-select_streams',
                    'v:0',
                    '-show_entries',
                    'stream=codec_name,width,height',
                    '-of',
                    'json',
                    'pipe:0',
                ],
                input=data,
                capture_output=True,
                check=True,
                timeout=8,
            )
            stream = json.loads(result.stdout)['streams'][0]
            if stream['codec_name'] in {'h264', 'hevc', 'av1', 'mpeg4'} and (
                0 < stream['width'] <= 4096 and 0 < stream['height'] <= 4096
            ):
                return 'video', 'video/mp4'
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            KeyError,
            IndexError,
        ):
            pass
        raise HTTPException(415)
    try:
        with Image.open(
            BytesIO(data), formats=['JPEG', 'GIF', 'PNG', 'WEBP']
        ) as image:
            if image.width * image.height > 24000000:
                raise HTTPException(413)
            if image.format == 'GIF' and image.width * image.height > 4000000:
                raise HTTPException(413)
            kind = 'gif' if image.format == 'GIF' else 'photo'
            mime = Image.MIME[image.format]
            image.verify()
            return kind, mime
    except (
        Image.DecompressionBombError,
        OSError,
        ValueError,
        SyntaxError,
    ) as error:
        raise HTTPException(415) from error


def upload(db, uid, peer, data):
    kind, mime = inspect_media(data)
    with db.transaction(lock=True) as conn:
        return save(conn, uid, peer, kind, mime=mime, content=data)


def download(db, uid, key):
    if not 0 < key < 2**63:
        raise HTTPException(404)
    with db.connect() as conn:
        row = conn.execute(
            """SELECT sender,recipient,mime,content FROM sound_messages
             WHERE sent=? AND (sender=? OR recipient=?) AND size>0""",
            (key, uid, uid),
        ).fetchone()
        if not row:
            raise HTTPException(404)
        check(
            conn,
            uid,
            row['recipient'] if row['sender'] == uid else row['sender'],
        )
        return row['mime'], bytes(row['content'])
