"""Account-only playback data. The authenticated listener owns every row."""

import json
from datetime import datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from downtify.auth import wallpapers
from downtify.player.play_history import parse_played_at, play_row


class AccountRequest(BaseModel):
    action: Literal[
        'sync',
        'listen',
        'recent',
        'preferences',
        'playback',
        'web_history',
        'web_contexts',
        'web_searches',
    ]
    accountId: int = Field(gt=0)
    fields: list[str] | None = Field(default=None, max_length=128)
    after: int = Field(default=0, ge=0)
    play: str = Field(default='', max_length=64)
    track: str = Field(default='', max_length=256)
    started: str = Field(default='', max_length=48)
    value: str = Field(default='', max_length=4000000)
    key: str = Field(default='', max_length=512)
    time: int = Field(default=0, ge=0, le=9999999999999)


def init(conn):
    wallpapers.init(conn)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sound_state (
            owner BIGINT REFERENCES users(id) ON DELETE CASCADE,
            kind TEXT NOT NULL, ref TEXT NOT NULL, value TEXT NOT NULL,
            changed BIGINT NOT NULL, PRIMARY KEY (owner,kind,ref)
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sound_listen_ids (
            owner BIGINT REFERENCES users(id) ON DELETE CASCADE,
            play TEXT NOT NULL, track TEXT NOT NULL,
            PRIMARY KEY (owner,play)
        )""")


def command(db, state, uid, cmd):
    # The client echoes its expected identity to reject delayed jobs after a switch.
    if uid != cmd.accountId:
        raise HTTPException(403)
    if cmd.action == 'web_history':
        with db.connect() as conn:
            rows = conn.execute(
                """SELECT kind,value FROM sound_state WHERE owner=?
                   AND kind IN ('web_contexts','web_searches')""",
                (uid,),
            ).fetchall()
        return {
            'accountId': uid,
            **{row['kind']: json.loads(row['value'])['items'] for row in rows},
        }
    if cmd.action == 'sync':
        return snapshot(db, state.play_history, uid, cmd.after)
    if cmd.action == 'listen':
        listen(db, state, uid, cmd)
    else:
        save(db, uid, cmd)
    return {'accountId': uid}


def _merge_preferences(conn, uid, cmd, payload):
    # Serialise edits to this document and merge only keys the device edited.
    # A full write from an older client still establishes the base timestamp.
    conn.execute(
        """INSERT INTO sound_state (owner,kind,ref,value,changed)
           VALUES (?,'preferences','','{}',0)
           ON CONFLICT (owner,kind,ref) DO UPDATE SET changed=sound_state.changed""",
        (uid,),
    )
    previous = conn.execute(
        "SELECT value,changed FROM sound_state WHERE owner=? AND kind='preferences'",
        (uid,),
    ).fetchone()
    row = conn.execute(
        "SELECT value FROM sound_state WHERE owner=? AND kind='pref_times'",
        (uid,),
    ).fetchone()
    times = json.loads(row['value']) if row else {'*': previous['changed']}
    merged = json.loads(previous['value'])
    for key in cmd.fields:
        if not key or len(key) > 128 or key == '*':
            raise HTTPException(422)
        if cmd.time < times.get(key, times['*']):
            continue
        if key in payload:
            merged[key] = payload[key]
        else:
            merged.pop(key, None)
        times[key] = cmd.time
    value = json.dumps(merged, ensure_ascii=False, separators=(',', ':'))
    if len(value) > 262144 or len(times) > 256:
        raise HTTPException(422)
    conn.execute(
        """INSERT INTO sound_state (owner,kind,ref,value,changed)
           VALUES (?,'pref_times','',?,?) ON CONFLICT (owner,kind,ref)
           DO UPDATE SET value=excluded.value, changed=excluded.changed""",
        (uid, json.dumps(times), cmd.time),
    )
    return value, max(previous['changed'], cmd.time)


def save(db, uid, cmd):
    recent = cmd.action == 'recent'
    if (recent and (not cmd.key or len(cmd.value) > 8192)) or (
        cmd.action == 'preferences' and len(cmd.value) > 262144
    ):
        raise HTTPException(422)
    try:
        payload = json.loads(cmd.value)
        if not isinstance(payload, dict):
            raise ValueError
        if cmd.action in ('web_contexts', 'web_searches'):
            items = payload.get('items')
            kind = str if cmd.action == 'web_searches' else dict
            if (
                len(cmd.value) > 65536
                or not isinstance(items, list)
                or len(items) > 12
                or not all(isinstance(i, kind) for i in items)
            ):
                raise ValueError
    except (ValueError, RecursionError):
        raise HTTPException(422) from None
    with db.connect() as conn:
        value, changed = cmd.value, cmd.time
        if cmd.action == 'preferences' and cmd.fields is not None:
            value, changed = _merge_preferences(conn, uid, cmd, payload)
        updated = conn.execute(
            """INSERT INTO sound_state (owner,kind,ref,value,changed)
               VALUES (?,?,?,?,?) ON CONFLICT (owner,kind,ref) DO UPDATE
               SET value=excluded.value, changed=excluded.changed
               WHERE sound_state.changed <= excluded.changed""",
            (uid, cmd.action, cmd.key if recent else '', value, changed),
        )
        if cmd.action == 'preferences' and updated.rowcount:
            if cmd.fields is None:
                conn.execute(
                    "DELETE FROM sound_state WHERE owner=? AND kind='pref_times'",
                    (uid,),
                )
            # Old clients cannot represent the opt-in list. Only an explicit
            # edit from a capable client should garbage-collect images.
            elif 'theme_studio_v1' in cmd.fields:
                wallpapers.reconcile(
                    conn, uid, json.loads(value).get('theme_studio_v1')
                )
        if recent:
            conn.execute(
                """DELETE FROM sound_state WHERE owner=? AND kind='recent'
                   AND ref NOT IN (SELECT ref FROM sound_state
                   WHERE owner=? AND kind='recent'
                   ORDER BY changed DESC,ref LIMIT 24)""",
                (uid, uid),
            )


def listen(db, state, uid, cmd):
    if not cmd.track or not cmd.play:
        raise HTTPException(422)
    if state.play_history is None or state.library_sync is None:
        raise HTTPException(503)
    song = state.library_sync.row_for(cmd.track)
    if not song:
        raise HTTPException(404)
    artist = song.get('artist') or song.get('album_artist') or 'Unknown artist'
    when = parse_played_at(cmd.started)
    play = play_row(
        artist=artist,
        title=song.get('title') or cmd.track,
        album=song.get('album'),
        genre=song.get('genre'),
        seconds=song.get('duration'),
    )
    if not play['artist_key']:
        raise HTTPException(422)
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO sound_listen_ids (owner,play,track)
               VALUES (?,?,?) ON CONFLICT (owner,play) DO NOTHING""",
            (uid, cmd.play, cmd.track),
        )
    state.play_history.record(uid, play, when, cmd.play)
    if state.discover is not None:
        state.discover.record_listen(artist, when, cmd.play, uid)


def snapshot(db, history, uid, after):
    if history is None:
        raise HTTPException(503)
    with history.db.connect() as conn:
        rows = conn.execute(
            """SELECT id,play_id,played_at,title,artist,album,seconds
               FROM play_history WHERE user_id=? AND id>?
               ORDER BY id LIMIT 501""",
            (uid, after),
        ).fetchall()
        count = conn.execute(
            'SELECT COUNT(*) AS n FROM play_history WHERE user_id=?',
            (uid,),
        ).fetchone()['n']
    data = dict(accountId=uid, total=count, more=len(rows) > 500)
    rows = rows[:500]
    ids = [r['play_id'] for r in rows if r['play_id']]
    tracks = {}
    with db.connect() as conn:
        if ids:
            marks = ','.join('?' for _ in ids)
            tracks = {
                r['play']: r['track']
                for r in conn.execute(
                    'SELECT play,track FROM sound_listen_ids '
                    f'WHERE owner=? AND play IN ({marks})',
                    (uid, *ids),
                ).fetchall()
            }
        data['recent'] = []
        for row in conn.execute(
            'SELECT kind,value,changed FROM sound_state WHERE owner=? '
            "AND kind NOT IN ('web_contexts','web_searches','pref_times') "
            'ORDER BY changed DESC,ref',
            (uid,),
        ).fetchall():
            if row['kind'] == 'recent':
                data['recent'].append(row['value'])
            else:
                data[row['kind']] = row['value']
                data[row['kind'] + 'Time'] = row['changed']
    data['plays'] = [
        dict(
            id=r['id'],
            play=r['play_id'] or '',
            track=tracks.get(r['play_id'], ''),
            time=int(
                datetime.fromisoformat(r['played_at']).timestamp() * 1000
            ),
            title=r['title'],
            artist=r['artist'],
            album=r['album'],
            seconds=r['seconds'],
        )
        for r in rows
    ]
    return data
