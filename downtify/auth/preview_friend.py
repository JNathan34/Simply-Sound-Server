"""An opt-in private test contact, provisioned offline for one authenticated owner.

No login, global directory entry, device, public listening events or real permission
grants. The normal profile, activity, message and media responses drive both apps.
"""

import json
from time import time_ns
from urllib.parse import quote, urlencode

from fastapi import HTTPException

from downtify.auth import chat

# Virtual peer, never inserted into users. The handle cannot be a login or ACL target.
PEER = 2_147_483_647
IDENTITY = dict(name='Echo', handle='echo·bot')
HELP = (
    'I’m your private test bot. Try /live, /last or /auto to change my profile. '
    'Send /next for a new track, /history for recent plays or /samples for more cards.'
)
SECOND = 1_000_000_000
DAY = 86400
BREAK = 60


def init(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sound_preview_friend (
            owner BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            created BIGINT NOT NULL, catalog TEXT NOT NULL, avatar TEXT NOT NULL,
            thumb TEXT NOT NULL, banner TEXT NOT NULL, mode TEXT NOT NULL DEFAULT 'auto',
            offset_seconds BIGINT NOT NULL DEFAULT 0, paused BIGINT
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sound_preview_messages (
            owner BIGINT NOT NULL REFERENCES sound_preview_friend(owner) ON DELETE CASCADE,
            sent BIGINT NOT NULL, mine INTEGER NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL,
            mime TEXT NOT NULL DEFAULT '', content BYTEA, size BIGINT NOT NULL DEFAULT 0,
            sample TEXT, PRIMARY KEY(owner,sent), UNIQUE(owner,sample)
        )""")


def enabled(conn, uid):
    return bool(
        conn.execute(
            'SELECT 1 FROM sound_preview_friend WHERE owner=?', (uid,)
        ).fetchone()
    )


def require_owner(conn, uid):
    if not enabled(conn, uid):
        raise HTTPException(403)


def friend(conn, uid, people):
    row = conn.execute(
        'SELECT thumb FROM sound_preview_friend WHERE owner=?', (uid,)
    ).fetchone()
    if not row:
        return
    person = dict(IDENTITY, id=PEER, avatar=row['thumb'], state='friend')
    last = conn.execute(
        'SELECT sent,mine,kind,body FROM sound_preview_messages WHERE owner=? ORDER BY sent DESC LIMIT 1',
        (uid,),
    ).fetchone()
    if last:
        person.update(
            latest=last['sent'] // 1000000,
            preview=('You · ' if last['mine'] else '') + chat.preview(last),
        )
    people.append(person)
    people.sort(key=lambda p: -p.get('latest', 0))


def session(conn, uid):
    row = conn.execute(
        'SELECT created,catalog,mode,offset_seconds,paused FROM sound_preview_friend WHERE owner=?',
        (uid,),
    ).fetchone()
    if not row:
        return None
    data = json.loads(row['catalog'])
    songs = data['songs']
    elapsed = (
        max(0, (row['paused'] or time_ns() // SECOND) - row['created'])
        + row['offset_seconds']
    )
    cycle = sum(t['duration'] for t in songs) + BREAK
    rounds, remaining = divmod(elapsed, cycle)
    index = 0
    while index < len(songs) and remaining >= songs[index]['duration']:
        remaining -= songs[index]['duration']
        index += 1
    playing = row['mode'] == 'live' or (
        row['mode'] == 'auto' and index < len(songs)
    )
    if index == len(songs):
        remaining += songs[-1]['duration']
    current = min(index, len(songs) - 1)
    played = current + int(not playing)
    # A simulated backlog and the completed plays in this rotation. Never write
    # into the listener's own history, weekly charts or transfer queue.
    totals = dict(
        artists=len({t['artist'] for t in songs}),
        tracks=len(songs),
        plays=(32 + rounds) * len(songs) + played,
        seconds=(32 + rounds) * (cycle - BREAK)
        + sum(t['duration'] for t in songs[:played]),
    )
    return data, current, playing, totals, remaining


def presence(conn, uid, result, viewed):
    state = session(conn, uid)
    if not state:
        return
    data, index, playing, _, _ = state
    track = data['songs'][index]
    labels = dict(id=PEER, title=track['title'], artist=track['artist'])
    if playing:
        result.setdefault('presence', []).append(labels)
    if viewed == PEER:
        result['profileActivity'] = dict(
            labels, online=playing, playing=playing
        )


def profile(conn, uid):
    row = conn.execute(
        'SELECT avatar,banner FROM sound_preview_friend WHERE owner=?', (uid,)
    ).fetchone()
    data, index, _, totals, _ = session(conn, uid)
    tracks = data['songs']
    pins = [t['id'] for t in tracks[:3]]
    previous = tracks[index - 1]
    return dict(
        IDENTITY,
        avatar=row['avatar'],
        banner=row['banner'],
        friends=1,
        pins=pins,
        anthem=pins[0],
        shareStats=True,
        totals=totals,
        bio=(
            'Private listening bot 🎧  •  Previously played '
            + previous['title']
            + ' — '
            + previous['artist']
        )[:160],
    )


def cards(data):
    songs = data['songs']
    yield 'single', 'song', songs[0]['id']
    for n, item in enumerate(data['lists']):
        title = item['name']
        link = (
            data['base']
            + '/library/playlist?'
            + urlencode({'name': title}, quote_via=quote)
        )
        yield (
            'list' + str(n),
            'text',
            f'{title} — {item["count"]} songs\n{link}',
        )
    album = next(
        (s for s in songs if s.get('album_id') and s.get('album')), None
    )
    if album:
        link = (
            data['base']
            + '/library/album?'
            + urlencode(
                dict(
                    artist=album['artist'],
                    title=album['album'],
                    albumId=album['album_id'],
                ),
                quote_via=quote,
            )
        )
        yield 'album', 'text', f'{album["album"]} — {album["artist"]}\n{link}'
    yield (
        'look',
        'text',
        'SS1:{"accent":-11665738,"secondary":-36276,"backdrop":"Stars","speed":60}',
    )
    yield 'second', 'song', songs[1]['id']


def install(conn, uid, catalog, avatar, thumb, banner, media):
    """Offline only. Refresh named examples without overwriting personal messages."""
    if len(catalog['songs']) < 3 or not catalog['lists']:
        raise ValueError('Choose at least three songs and one playlist')
    if conn.execute('SELECT 1 FROM users WHERE id=?', (PEER,)).fetchone():
        raise ValueError('Virtual peer ID already allocated')
    conn.execute(
        """INSERT INTO sound_preview_friend(owner,created,catalog,avatar,thumb,banner)
           VALUES(?,?,?,?,?,?) ON CONFLICT(owner) DO UPDATE SET catalog=excluded.catalog,
           avatar=excluded.avatar,thumb=excluded.thumb,banner=excluded.banner""",
        (uid, time_ns() // SECOND, json.dumps(catalog), avatar, thumb, banner),
    )
    created = conn.execute(
        'SELECT created FROM sound_preview_friend WHERE owner=?', (uid,)
    ).fetchone()['created']

    def sample(key, age, kind, body='', mine=False, mime='', content=None):
        conn.execute(
            """INSERT INTO sound_preview_messages(owner,sample,sent,mine,kind,body,mime,content,size)
               VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(owner,sample) DO UPDATE SET
               kind=excluded.kind,body=excluded.body,mime=excluded.mime,
               content=excluded.content,size=excluded.size""",
            (
                uid,
                key,
                (created - age) * SECOND,
                int(mine),
                kind,
                body,
                mime,
                content,
                len(content or b''),
            ),
        )

    sample(
        'intro',
        4 * DAY,
        'text',
        'Hey! I’m Echo 🎧 This is our private sample chat.',
    )
    sample(
        'request', 4 * DAY - 37, 'text', 'What’s on repeat this week?', True
    )
    sample('opener', 4 * DAY - 52, 'song', catalog['songs'][2]['id'])
    sample('mine', 3 * DAY, 'song', catalog['songs'][0]['id'], True)
    sample(
        'studio', 2 * DAY, 'text', 'The view from my listening room tonight 🌙'
    )
    for n, (kind, mime, content) in enumerate(media):
        sample(
            'attachment-' + kind,
            2 * DAY - 30 * (n + 1),
            kind,
            mime=mime,
            content=content,
        )
    sample(
        'reply',
        DAY,
        'text',
        'Love the colours. Send your playlists and that look too?',
        True,
    )
    for n, (key, kind, body) in enumerate(cards(catalog)):
        sample(key, 3600 - n * 100, kind, body)
    sample('help', 60, 'text', HELP)


def history(conn, uid, before):
    rows = conn.execute(
        """SELECT sent,mine,kind,body FROM sound_preview_messages
           WHERE owner=? AND sent<? ORDER BY sent DESC LIMIT 51""",
        (uid, before or 2**63 - 1),
    ).fetchall()
    return dict(
        messages=[
            chat.message(
                r['sent'], bool(r['mine']), r['kind'], r['body'], 'seen'
            )
            for r in rows[:50]
        ],
        more=len(rows) > 50,
    )


def save(conn, uid, mine, kind, body='', mime='', content=None):
    last = conn.execute(
        'SELECT MAX(sent) AS last FROM sound_preview_messages WHERE owner=?',
        (uid,),
    ).fetchone()['last']
    sent = max(time_ns(), (last or 0) + 1)
    size = len(content or b'')
    if size:
        used = conn.execute(
            'SELECT SUM(size) AS used FROM sound_preview_messages WHERE owner=? AND mine=1',
            (uid,),
        ).fetchone()['used']
        if (used or 0) + size > chat.MAX_TOTAL:
            raise HTTPException(413, 'Attachment storage full')
    conn.execute(
        """INSERT INTO sound_preview_messages(owner,sent,mine,kind,body,mime,content,size)
           VALUES(?,?,?,?,?,?,?,?)""",
        (uid, sent, int(mine), kind, body, mime, content, size),
    )
    return dict(messages=[chat.message(sent, mine, kind, body, 'seen')])


def reply(conn, uid, text):
    data, index, was_playing, _, position = session(conn, uid)
    songs = data['songs']
    command = text.casefold()
    if command in {'/live', '/last', '/auto', '/next'}:
        now = time_ns() // SECOND
        mode = 'live' if command == '/next' else command[1:]
        skip = 0
        if command == '/next':
            skip = (
                songs[index]['duration']
                - position
                + (BREAK if index == len(songs) - 1 else 0)
            )
        conn.execute(
            """UPDATE sound_preview_friend SET mode=?,offset_seconds=offset_seconds+?+COALESCE(paused-?,0),
               paused=? WHERE owner=?""",
            (mode, skip, now, now if mode == 'last' else None, uid),
        )
        data, index, playing, _, _ = session(conn, uid)
        save(
            conn,
            uid,
            False,
            'text',
            ('Auto rotation on. ' if mode == 'auto' else '')
            + ('Listening now 🎧' if playing else 'Offline · Last played'),
        )
        save(conn, uid, False, 'song', songs[index]['id'])
    elif command == '/samples':
        for _, kind, body in cards(data):
            save(conn, uid, False, kind, body)
    elif command == '/history':
        save(conn, uid, False, 'text', 'My last three plays, newest first')
        for n in range(int(was_playing), int(was_playing) + 3):
            save(conn, uid, False, 'song', songs[index - n]['id'])
    elif command == '/help':
        save(conn, uid, False, 'text', HELP)
    else:
        save(conn, uid, False, 'text', 'Here’s what’s on my rotation 🎧')
        save(conn, uid, False, 'song', songs[index]['id'])


def command(conn, uid, cmd):
    require_owner(conn, uid)
    if cmd.action == 'profile':
        result = dict(profile=profile(conn, uid))
        if cmd.foreground:
            presence(conn, uid, result, PEER)
        return result
    if cmd.action == 'chat_style':
        return chat.set_style(conn, uid, cmd)
    if cmd.action == 'messages':
        result = history(conn, uid, cmd.before)
        if cmd.manualRead and not cmd.before:
            result['chatStyle'] = chat.style(conn, uid, PEER)
        return result
    if cmd.action == 'read':
        return {}
    if cmd.action == 'unsend':
        conn.execute(
            'DELETE FROM sound_preview_messages WHERE owner=? AND sent=? AND mine=1',
            (uid, cmd.before),
        )
        return {}
    if cmd.action == 'message':
        text = cmd.text.strip()
        if not text or chr(0) in text:
            raise HTTPException(422)
        result = save(conn, uid, True, 'text', text)
        reply(conn, uid, text)
        return result
    if cmd.action == 'send' and cmd.track.strip():
        save(conn, uid, True, 'song', cmd.track)
        save(conn, uid, False, 'text', 'Got it 🎧')
        return None
    if cmd.action == 'remove':
        conn.execute('DELETE FROM sound_preview_messages WHERE owner=?', (uid,))
        conn.execute('DELETE FROM sound_preview_friend WHERE owner=?', (uid,))
        return None
    raise HTTPException(403)


def check_upload(db, uid, peer):
    if peer != PEER:
        return chat.check_upload(db, uid, peer)
    with db.connect() as conn:
        require_owner(conn, uid)


def upload(db, uid, peer, payload):
    if peer != PEER:
        return chat.upload(db, uid, peer, payload)
    kind, mime = chat.inspect_media(payload)
    with db.transaction(lock=True) as conn:
        require_owner(conn, uid)
        return save(conn, uid, True, kind, mime=mime, content=payload)


def download(db, uid, key):
    if 0 < key < 2**63:
        with db.connect() as conn:
            row = conn.execute(
                """SELECT mime,content FROM sound_preview_messages
                   JOIN sound_preview_friend USING(owner) WHERE owner=? AND sent=? AND size>0""",
                (uid, key),
            ).fetchone()
            if row:
                return row['mime'], bytes(row['content'])
    return chat.download(db, uid, key)
