"""Private listener conversations. Media never appears under the public music tree."""

import json
import re
import subprocess
from io import BytesIO
from time import time_ns

from fastapi import HTTPException
from PIL import Image

from downtify.core.db.config import Dialect

MAX_FILE = 20 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024


def init(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sound_chat_styles (
            owner BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            peer BIGINT NOT NULL, style TEXT NOT NULL,
            PRIMARY KEY(owner, peer)
        )""")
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
    if conn.dialect is Dialect.POSTGRES:
        conn.execute(
            'ALTER TABLE sound_messages ADD COLUMN IF NOT EXISTS delivered INTEGER NOT NULL DEFAULT 0'
        )
    elif not any(
        row['name'] == 'delivered'
        for row in conn.execute('PRAGMA table_info(sound_messages)').fetchall()
    ):
        conn.execute(
            'ALTER TABLE sound_messages ADD COLUMN delivered INTEGER NOT NULL DEFAULT 0'
        )

    conn.execute("""
        CREATE INDEX IF NOT EXISTS sound_unread ON sound_messages(recipient, sender, sent)
        WHERE seen=0
    """)


def unread_alerts(conn, uid):
    """One summary per mutual friend. Reading alerts never marks messages seen."""
    rows = conn.execute(
        """
        SELECT m.sender, m.kind, m.body, m.sent, unread.n, m.delivered,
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
            delivery=0 if row['delivered'] else row['sent'],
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


def style(conn, uid, peer):
    row = conn.execute(
        'SELECT style FROM sound_chat_styles WHERE owner=? AND peer=?', (uid, peer)
    ).fetchone()
    return row['style'] if row else 'default'


def valid_style(text):
    if text in {'default', 'mint', 'ocean', 'violet', 'rose', 'amber'}:
        return True
    if not text.startswith('CS1:') or len(text) > 1024:
        return False
    try:
        data = json.loads(text[4:])
    except (ValueError, RecursionError):
        return False
    if not isinstance(data, dict) or data.keys() - {'look', 'opacity', 'image'}:
        return False
    # Local wallpaper references are opaque. Never accept paths or uploaded image data.
    image = data.get('image', '')
    if not isinstance(image, str) or (image and not re.fullmatch(
        r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', image
    )):
        return False
    opacity = data.get('opacity', 100)
    if type(opacity) is not int or not 80 <= opacity <= 100:
        return False
    look = data.get('look', {})
    if not isinstance(look, dict):
        return False
    limits = {
        'accent': (0, 0xffffff), 'secondary': (0, 0xffffff),
        'canvas': (0, 0xffffff), 'cards': (0, 0xffffff),
        'rounding': (0, 150), 'textSize': (85, 120),
        'strength': (0, 100), 'speed': (0, 100),
    }
    for field, value in look.items():
        if field == 'backdrop':
            if value not in ('Solid', 'Gradient', 'Aurora', 'Waves', 'Stars'):
                return False
        elif field == 'coverColors':
            if type(value) is not bool:
                return False
        elif field in limits:
            low, high = limits[field]
            if type(value) is not int or not low <= value <= high:
                return False
        else:
            return False
    return True


def set_style(conn, uid, cmd):
    if not valid_style(cmd.text):
        raise HTTPException(422)
    conn.execute(
        """INSERT INTO sound_chat_styles(owner,peer,style) VALUES(?,?,?)
           ON CONFLICT(owner,peer) DO UPDATE SET style=excluded.style""",
        (uid, cmd.peer, cmd.text),
    )
    return dict(chatStyle=cmd.text)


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


def message(key, mine, kind, body, status='sent'):
    return dict(
        id=key,
        mine=mine,
        kind=kind,
        body=body,
        time=key // 1000000,
        status=status,
    )


def acknowledge(db, uid, cmd):
    """A client confirms receipt of an inbox preview or viewing a thread.

    Only acknowledge up to an actual incoming message, never a newer send
    racing the response or a message belonging to a different recipient.
    """
    with db.transaction(lock=True) as conn:
        if cmd.action == 'read':
            check(conn, uid, cmd.peer)
            conn.execute(
                """UPDATE sound_messages SET seen=1
                   WHERE sender=? AND recipient=? AND seen=0 AND sent<=?
                   AND EXISTS (SELECT 1 FROM sound_messages
                               WHERE sender=? AND recipient=? AND sent=?)""",
                (cmd.peer, uid, cmd.before, cmd.peer, uid, cmd.before),
            )
        else:
            for key in set(cmd.receipts):
                conn.execute(
                    """UPDATE sound_messages SET delivered=1
                       WHERE recipient=? AND seen=0 AND delivered=0 AND sent<=?
                       AND sender=(SELECT sender FROM sound_messages
                                   WHERE recipient=? AND sent=?)""",
                    (uid, key, uid, key),
                )
    return {}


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


def history(db, uid, peer, before, manual_read=False):
    with db.connect() as conn:
        check(conn, uid, peer)
        theme = style(conn, uid, peer) if manual_read and not before else None
        rows = conn.execute(
            """
            SELECT sent,sender,kind,body,seen,delivered FROM sound_messages WHERE sent<? AND (
               (sender=? AND recipient=?) OR (sender=? AND recipient=?))
            ORDER BY sent DESC LIMIT 51""",
            (before or 2**63 - 1, uid, peer, peer, uid),
        ).fetchall()
    # Older clients mark read by opening the latest page. New clients
    # acknowledge only after rendering an incoming message in the viewport.
    if (
        not manual_read
        and not before
        and any(r['sender'] == peer and not r['seen'] for r in rows)
    ):
        with db.transaction(lock=True) as conn:
            check(conn, uid, peer)
            conn.execute(
                """UPDATE sound_messages SET seen=1
                WHERE sender=? AND recipient=? AND sent<=?""",
                (peer, uid, rows[0]['sent']),
            )
    return dict(
        messages=[
            message(
                r['sent'],
                r['sender'] == uid,
                r['kind'],
                r['body'],
                'seen'
                if r['seen']
                else 'delivered'
                if r['delivered']
                else 'sent',
            )
            for r in rows[:50]
        ],
        more=len(rows) > 50,
        **({'chatStyle': theme} if theme else {}),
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
