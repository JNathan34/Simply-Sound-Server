"""Simply Sound listener profiles, reciprocal friendships and ephemeral rooms."""

import base64
import secrets
import threading
from difflib import SequenceMatcher
from io import BytesIO
from time import monotonic
from typing import Annotated

from fastapi import HTTPException
from PIL import Image
from pydantic import BaseModel, Field

from downtify.auth import chat, dj_chats, listening, preview_friend
from downtify.auth.banner import MAX_ENCODED, BannerCrop, animated_banner


class Profile(BaseModel):
    name: str = Field(default='', max_length=40)
    bio: str = Field(default='', max_length=160)
    pins: list[Annotated[str, Field(min_length=1, max_length=256)]] | None = (
        Field(default=None, max_length=3)
    )
    shareStats: bool | None = None
    shareActivity: bool | None = None
    avatar: str = Field(default='', max_length=120000)
    banner: str = Field(default='', max_length=MAX_ENCODED)
    bannerCrop: BannerCrop | None = None
    anthem: str = Field(default='', max_length=256)


class Command(BaseModel):
    days: int = Field(default=30, ge=0, le=30)
    offsetMinutes: int = Field(default=0, ge=-840, le=840)
    action: str = Field(max_length=20)
    foreground: bool = False
    manualRead: bool = False
    receipts: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Field(
        default_factory=list, max_length=100
    )
    roomId: str = Field(default='', max_length=32)
    roster: int = Field(default=0, ge=0)
    peer: int = Field(default=0, ge=0, le=2147483647)
    track: str = Field(default='', max_length=256)
    position: int = Field(default=0, ge=0, le=604800000)
    playing: bool = False
    supportsPlayNow: bool = False
    queue: list[Annotated[str, Field(max_length=256)]] = Field(
        default_factory=list, max_length=12
    )
    ack: int = Field(default=0, ge=0)
    profile: Profile | None = None
    query: str = Field(default='', max_length=33)
    text: str = Field(default='', max_length=2000)
    before: int = Field(default=0, ge=0, le=2**63 - 1)


def require(condition, status=403):
    if not condition:
        raise HTTPException(status)


def new_code():
    return secrets.token_hex(5).upper()


def picture(encoded, width, height):
    """Decode small JPEGs only. Strip metadata and generate the list thumbnail."""
    if not encoded:
        return '', ''
    try:
        with Image.open(
            BytesIO(base64.b64decode(encoded, validate=True)), formats=['JPEG']
        ) as image:
            require(image.width <= width and image.height <= height, 422)
            rgb = image.convert('RGB')
            rgb.info.clear()

            def jpeg():
                stream = BytesIO()
                rgb.save(stream, 'JPEG', quality=86)
                return base64.b64encode(stream.getvalue()).decode('ascii')

            full = jpeg()
            if width != height:
                return full, ''
            rgb.thumbnail((96, 96))
            return full, jpeg()
    except (ValueError, OSError, Image.DecompressionBombError) as error:
        raise HTTPException(422, 'Invalid photo') from error


class Social:
    def __init__(self, db):
        self.db = db
        self.rooms = {}
        self.online = {}
        self.presence_lock = threading.Lock()
        self.lock = threading.Lock()
        with db.connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sound_people (
                    id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    code TEXT UNIQUE NOT NULL, name TEXT DEFAULT '', bio TEXT DEFAULT '',
                    accent INTEGER DEFAULT 0, avatar TEXT DEFAULT '', thumb TEXT DEFAULT '',
                    banner TEXT DEFAULT '', anthem TEXT DEFAULT ''
                )""")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sound_showcase (
                    id BIGINT PRIMARY KEY REFERENCES sound_people(id) ON DELETE CASCADE,
                    second_pin TEXT NOT NULL DEFAULT '',
                    third_pin TEXT NOT NULL DEFAULT '',
                    share_stats INTEGER NOT NULL DEFAULT 1
                )""")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sound_links (
                    sender BIGINT REFERENCES users(id) ON DELETE CASCADE,
                    recipient BIGINT REFERENCES users(id) ON DELETE CASCADE,
                    PRIMARY KEY(sender, recipient)
                )""")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sound_inbox (
                    sender BIGINT REFERENCES users(id) ON DELETE CASCADE,
                    recipient BIGINT REFERENCES users(id) ON DELETE CASCADE,
                    track TEXT, sent BIGINT, PRIMARY KEY(sender, recipient, track)
                )""")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS sound_presence_settings (
                    id BIGINT PRIMARY KEY REFERENCES sound_people(id) ON DELETE CASCADE,
                    enabled INTEGER NOT NULL
                )""")
            chat.init(conn)
            preview_friend.init(conn)
            listening.init(conn)
            dj_chats.init(conn)

    def presence(self, conn, uid, players, result, viewed):
        # Only an open app or tab marks a user online, never a notification worker.
        with self.presence_lock:
            now = monotonic()
            self.online[uid] = now
            self.online = {
                k: t for k, t in self.online.items() if now - t < 35
            }
            online = set(self.online)
        allowed = {
            row['recipient']
            for row in conn.execute(
                """SELECT l.recipient FROM sound_links l JOIN sound_links r
                     ON l.sender=r.recipient AND l.recipient=r.sender
                   LEFT JOIN sound_presence_settings s ON s.id=l.recipient
                   WHERE l.sender=? AND COALESCE(s.enabled, 1)=1""",
                (uid,),
            ).fetchall()
        }
        songs = players.listening_now(allowed) if allowed else {}
        # Only a viewed, mutually accepted friend can have an offline card.
        # Keep it out of presence so old clients never label history as live.
        if viewed in allowed:
            result['profileActivity'] = dict(
                id=viewed,
                online=viewed in online or viewed in songs,
                playing=viewed in songs,
                **songs.get(viewed, {}),
            )
        return [
            dict(id=peer, **songs.get(peer, {}))
            for peer in sorted((allowed & online) | songs.keys())
        ]

    def leaderboard_members(self, uid):
        # The viewer can always compare privately. Never trust client-supplied IDs.
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT u.id, COALESCE(NULLIF(p.name,''),u.username) AS name,
                          COALESCE(p.thumb,'') AS avatar
                   FROM users u
                   LEFT JOIN sound_people p ON p.id=u.id
                   LEFT JOIN sound_showcase s ON s.id=u.id
                   WHERE u.id=? OR (COALESCE(s.share_stats,1)=1 AND u.id IN (
                       SELECT a.recipient FROM sound_links a JOIN sound_links b
                       ON b.sender=a.recipient AND b.recipient=a.sender
                       WHERE a.sender=?))""",
                (uid, uid),
            ).fetchall()
            return [dict(row) for row in rows]

    def command(self, uid, username, cmd, players=None):
        if cmd.action in {
            'room_host',
            'room_join',
            'room_inbox',
            'room_invite',
            'room_decline',
            'room_cancel',
            'pulse',
            'add',
            'play_now',
            'leave',
            'poll',
        }:
            with self.lock:
                result = room(self.rooms, self.db, uid, cmd)
            if cmd.action == 'room_inbox':
                with self.db.connect() as conn:
                    result['people'] = chat.unread_alerts(conn, uid)
                    if cmd.foreground and players is not None:
                        result['presence'] = self.presence(
                            conn, uid, players, result, cmd.peer
                        )
                        preview_friend.presence(conn, uid, result, cmd.peer)
            return result
        if cmd.peer == preview_friend.PEER and cmd.action != 'friends':
            with self.db.transaction(lock=True) as conn:
                result = preview_friend.command(conn, uid, cmd)
                if result is None:
                    return friends(conn, uid, Command(action='friends'))
                return result
        if cmd.action == 'search':
            with self.db.connect() as conn:
                return search(conn, uid, cmd.query)
        if cmd.action == 'chat_style':
            with self.db.transaction(lock=True) as conn:
                chat.check(conn, uid, cmd.peer)
                return chat.set_style(conn, uid, cmd)
        if cmd.action == 'messages':
            return chat.history(self.db, uid, cmd.peer, cmd.before, cmd.manualRead)
        if cmd.action in {'read', 'delivered'}:
            return chat.acknowledge(self.db, uid, cmd)
        if cmd.action == 'update_profile':
            data = cmd.profile
            require(data and not cmd.peer, 422)
            if data.pins is not None:
                require(
                    len(set(data.pins)) == len(data.pins)
                    and all(pin.strip() for pin in data.pins),
                    422,
                )
            # Preserve saved JPEGs and animations on text-only edits.
            with self.db.connect() as read:
                old = read.execute(
                    'SELECT avatar,thumb,banner FROM sound_people WHERE id=?',
                    (uid,),
                ).fetchone()
            if old and data.avatar == old['avatar']:
                avatar, thumb = old['avatar'], old['thumb']
            else:
                avatar, thumb = picture(data.avatar, 256, 256)
            if data.bannerCrop is not None:
                banner = animated_banner(data.banner, data.bannerCrop)
            elif old and data.banner == old['banner']:
                banner = old['banner']
            else:
                require(len(data.banner) <= 580000, 413)
                banner, _ = picture(data.banner, 1200, 480)
        with self.db.transaction(lock=True) as conn:
            # A profile upload can finish decoding after the account was removed.
            require(
                conn.execute(
                    'SELECT 1 FROM users WHERE id=?', (uid,)
                ).fetchone(),
                401,
            )
            conn.execute(
                'INSERT INTO sound_people (id,code) VALUES (?,?) ON CONFLICT(id) DO NOTHING',
                (uid, new_code()),
            )
            if cmd.action == 'update_profile':
                # Legacy clients only edit the first pin. Keep any others
                # and the owner's sharing preference on those writes.
                old_prefs = conn.execute(
                    'SELECT * FROM sound_showcase WHERE id=?', (uid,)
                ).fetchone()
                pins = data.pins
                if pins is None:
                    pins = [data.anthem]
                    if old_prefs:
                        pins.extend((
                            old_prefs['second_pin'],
                            old_prefs['third_pin'],
                        ))
                    pins = list(dict.fromkeys(filter(None, pins)))
                first, second, third = (pins + ['', '', ''])[:3]
                share = data.shareStats
                if data.shareActivity is not None:
                    conn.execute(
                        """INSERT INTO sound_presence_settings (id,enabled) VALUES (?,?)
                           ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled""",
                        (uid, int(data.shareActivity)),
                    )
                if share is None:
                    share = old_prefs is None or bool(old_prefs['share_stats'])
                conn.execute(
                    """INSERT INTO sound_showcase (id,second_pin,third_pin,share_stats)
                       VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                       second_pin=excluded.second_pin,third_pin=excluded.third_pin,
                       share_stats=excluded.share_stats""",
                    (uid, second, third, int(share)),
                )
                conn.execute(
                    """UPDATE sound_people SET name=?,bio=?,avatar=?,thumb=?,banner=?,anthem=?
                              WHERE id=?""",
                    (
                        ' '.join(data.name.split()),
                        data.bio.strip(),
                        avatar,
                        thumb,
                        banner,
                        first,
                        uid,
                    ),
                )
            if cmd.action in {'profile', 'update_profile'}:
                peer = cmd.peer or uid
                require(
                    peer == uid
                    or (
                        connected(conn, uid, peer)
                        and connected(conn, peer, uid)
                    )
                )
                result = dict(profile=profile(conn, peer, own=peer == uid))
                if peer != uid and cmd.foreground and players is not None:
                    self.presence(conn, uid, players, result, peer)
                return result
            result = friends(conn, uid, cmd)
        if cmd.action == 'remove':
            # Revoking a friendship also revokes any invitation and active guest access.
            with self.lock:
                for session in self.rooms.values():
                    if session['host'] in {uid, cmd.peer}:
                        guest = cmd.peer if session['host'] == uid else uid
                        session['invited'].pop(guest, None)
                        if (
                            guest != session['host']
                            and guest in session['members']
                        ):
                            del session['members'][guest]
                            session['roster'] += 1
        return result


def connected(conn, a, b):
    return conn.execute(
        'SELECT 1 FROM sound_links WHERE sender=? AND recipient=?', (a, b)
    ).fetchone()


def profile(conn, uid, *, own=False):
    row = conn.execute(
        """SELECT p.name,u.username AS handle,p.bio,p.avatar,p.banner,p.anthem,
                   s.second_pin,s.third_pin,COALESCE(s.share_stats, 1) AS share_stats,
                   COALESCE(a.enabled, 1) AS active
            FROM sound_people p JOIN users u ON u.id=p.id
            LEFT JOIN sound_presence_settings a ON a.id=p.id
            LEFT JOIN sound_showcase s ON s.id=p.id WHERE p.id=?""",
        (uid,),
    ).fetchone()
    count = conn.execute(
        """SELECT count(*) AS n FROM sound_links l JOIN sound_links r
                    ON l.sender=r.recipient AND l.recipient=r.sender WHERE l.sender=?""",
        (uid,),
    ).fetchone()
    result = dict(row, friends=count['n'] + int(own and preview_friend.enabled(conn, uid)))
    result['pins'] = list(
        filter(
            None,
            (
                result['anthem'],
                result.pop('second_pin'),
                result.pop('third_pin'),
            ),
        )
    )
    result['shareStats'] = bool(result.pop('share_stats'))
    share_activity = bool(result.pop('active'))
    if own:
        result['shareActivity'] = share_activity
    return result


def friends(conn, uid, cmd):
    peer = cmd.peer
    if cmd.action in {'invite', 'accept'}:
        if cmd.action == 'invite':
            require(
                peer
                and peer != uid
                and conn.execute(
                    'SELECT 1 FROM users WHERE id=?', (peer,)
                ).fetchone(),
                404,
            )
            conn.execute(
                'INSERT INTO sound_people (id,code) VALUES (?,?) ON CONFLICT(id) DO NOTHING',
                (peer, new_code()),
            )
        else:
            require(connected(conn, peer, uid))
        conn.execute(
            'INSERT INTO sound_links VALUES(?,?) ON CONFLICT DO NOTHING',
            (uid, peer),
        )
    elif cmd.action == 'remove':
        for a, b in ((uid, peer), (peer, uid)):
            conn.execute(
                'DELETE FROM sound_links WHERE sender=? AND recipient=?',
                (a, b),
            )
            conn.execute(
                'DELETE FROM sound_inbox WHERE sender=? AND recipient=?',
                (a, b),
            )
            conn.execute(
                'DELETE FROM sound_chat_styles WHERE owner=? AND peer=?',
                (a, b),
            )
            conn.execute(
                'DELETE FROM sound_messages WHERE sender=? AND recipient=?',
                (a, b),
            )
    elif cmd.action == 'unsend':
        chat.check(conn, uid, peer)
        conn.execute(
            'DELETE FROM sound_inbox WHERE sender=? AND recipient=? AND sent=?',
            (uid, peer, cmd.before),
        )
        conn.execute(
            'DELETE FROM sound_messages WHERE sender=? AND recipient=? AND sent=?',
            (uid, peer, cmd.before),
        )
        return {}
    elif cmd.action == 'message':
        require(cmd.text.strip() and chr(0) not in cmd.text, 422)
        return chat.save(conn, uid, peer, 'text', cmd.text.strip())
    elif cmd.action == 'send':
        require(cmd.track.strip(), 403)
        saved = chat.save(conn, uid, peer, 'song', cmd.track)
        conn.execute(
            """INSERT INTO sound_inbox VALUES(?,?,?,?) ON CONFLICT(sender,recipient,track)
                     DO UPDATE SET sent=excluded.sent""",
            (uid, peer, cmd.track, saved['messages'][0]['id']),
        )
        conn.execute(
            """DELETE FROM sound_inbox WHERE recipient=? AND sent < (
                        SELECT sent FROM sound_inbox WHERE recipient=? ORDER BY sent DESC LIMIT 1 OFFSET 99)""",
            (peer, peer),
        )
    else:
        require(cmd.action == 'friends', 400)
    people = conn.execute(
        """
        SELECT p.id,COALESCE(NULLIF(p.name,''),u.username) AS name,u.username AS handle,
               p.thumb AS avatar,CASE WHEN a.sender IS NULL THEN 'request'
               WHEN b.sender IS NULL THEN 'pending' ELSE 'friend' END AS state
        FROM sound_people p JOIN users u ON u.id=p.id
        LEFT JOIN sound_links a ON a.sender=? AND a.recipient=p.id
        LEFT JOIN sound_links b ON b.recipient=? AND b.sender=p.id
        WHERE a.sender IS NOT NULL OR b.sender IS NOT NULL ORDER BY name,p.id""",
        (uid, uid),
    ).fetchall()
    inbox = conn.execute(
        """SELECT COALESCE(NULLIF(p.name,''),u.username) AS name,i.track
        FROM sound_inbox i JOIN sound_people p ON p.id=i.sender JOIN users u ON u.id=p.id
        WHERE i.recipient=? ORDER BY i.sent DESC LIMIT 100""",
        (uid,),
    ).fetchall()
    entries = chat.previews(conn, uid, people)
    preview_friend.friend(conn, uid, entries)
    return dict(people=entries, inbox=[dict(r) for r in inbox])


def search(conn, uid, query):
    term = query.strip().removeprefix('@').casefold()
    if not term:
        return dict(people=[])
    # Rank handles only. Resolve thumbnails just for the short list.
    ranked = []
    for row in conn.execute(
        'SELECT id,username FROM users WHERE id<>?', (uid,)
    ).fetchall():
        handle = row['username'].casefold()
        if term in handle:
            score = (
                0 if term == handle else 1 if handle.startswith(term) else 2
            )
        elif len(term) >= 3 and abs(len(term) - len(handle)) <= 3:
            similarity = SequenceMatcher(None, term, handle).ratio()
            if similarity < 0.72:
                continue
            score = 4 - similarity
        else:
            continue
        ranked.append((score, len(handle), handle, row['id']))
    people = []
    for *_, peer in sorted(ranked)[:15]:
        row = conn.execute(
            """
            SELECT u.id, u.username AS handle, COALESCE(NULLIF(p.name,''),u.username) AS name,
                   COALESCE(p.thumb,'') AS avatar FROM users u
                   LEFT JOIN sound_people p ON p.id=u.id WHERE u.id=?""",
            (peer,),
        ).fetchone()
        if row:
            sent = connected(conn, uid, peer)
            received = connected(conn, peer, uid)
            state = (
                ('friend' if received else 'pending')
                if sent
                else ('request' if received else 'new')
            )
            people.append(dict(row, state=state))
    return dict(people=people)


def room_person(conn, uid, role):
    row = conn.execute(
        """SELECT u.id, u.username AS handle,
                  COALESCE(NULLIF(p.name,''),u.username) AS name,
                  COALESCE(p.thumb,'') AS avatar
           FROM users u LEFT JOIN sound_people p ON p.id=u.id WHERE u.id=?""",
        (uid,),
    ).fetchone()
    require(row, 404)
    return dict(row, state=role)


def friends_with(conn, a, b):
    return a != b and connected(conn, a, b) and connected(conn, b, a)


def room(rooms, db, uid, cmd):
    now = monotonic()
    for key, session in list(rooms.items()):
        if now - session['updated'] > 45:
            del rooms[key]
    action = cmd.action
    if action == 'room_inbox':
        invites = []
        for key, session in rooms.items():
            if uid not in session['invited']:
                continue
            with db.connect() as conn:
                host_id = session['host']
                if not friends_with(conn, uid, host_id):
                    session['invited'].pop(uid, None)
                    continue
                invites.append(
                    dict(
                        roomId=key,
                        sender=room_person(conn, host_id, 'host'),
                        eventId=session['invited'][uid],
                    )
                )
        return dict(invitations=invites)

    key = cmd.roomId
    if action == 'room_host':
        for old_key, session in list(rooms.items()):
            if session['host'] == uid:
                del rooms[old_key]
        key = secrets.token_urlsafe(18)
        rooms[key] = dict(
            host=uid,
            members={},
            pending=[],
            serial=0,
            supports_play_now=cmd.supportsPlayNow,
            updated=now,
            invited={},
            roster=1,
        )
    state = rooms.get(key)
    require(state, 404)
    members, invited = state['members'], state['invited']
    host = uid == state['host']
    for member, last in list(members.items()):
        if member != state['host'] and now - last > 45:
            del members[member]
            state['roster'] += 1
    if action == 'room_decline':
        invited.pop(uid, None)
        return {}
    if action == 'room_join':
        require(uid in invited and not host)
        with db.connect() as conn:
            if not friends_with(conn, state['host'], uid):
                invited.pop(uid, None)
                raise HTTPException(403)
        require(len(members) < 24, 409)
        invited.pop(uid)
        state['roster'] += 1
    elif action != 'room_host':
        require(uid in members)
    if action in {'room_invite', 'room_cancel'}:
        require(host)
        if action == 'room_invite':
            with db.connect() as conn:
                require(friends_with(conn, uid, cmd.peer))
            require(cmd.peer not in members and len(members) < 24, 409)
            invited.setdefault(cmd.peer, secrets.token_hex(8))
        else:
            invited.pop(cmd.peer, None)
        return dict(invited=sorted(invited))
    if action == 'leave':
        members.pop(uid)
        state['roster'] += 1
        if host:
            del rooms[key]
        return {}
    if action == 'pulse':
        require(host)
    members[uid] = now
    if action in {'room_host', 'pulse'}:
        state.update(
            track=cmd.track,
            position=cmd.position,
            playing=cmd.playing,
            updated=now,
            queue=cmd.queue,
        )
        state['pending'] = [
            item for item in state['pending'] if item['id'] > cmd.ack
        ]
    elif action in {'add', 'play_now'}:
        # Older hosts treat every pending item as an append. Never silently
        # change a play-now tap into a queue addition on those clients.
        if action == 'play_now':
            require(state['supports_play_now'], 409)
        require(cmd.track and len(state['pending']) < 50, 409)
        state['serial'] += 1
        item = dict(id=state['serial'], track=cmd.track)
        if action == 'play_now':
            item['playNow'] = True
        state['pending'].append(item)
        return {}
    else:
        require(action in {'room_join', 'poll'}, 400)
    # Do not retransmit every listener's photo on each playback heartbeat.
    people = []
    if cmd.roster != state['roster'] or action in {'room_join', 'room_host'}:
        with db.connect() as conn:
            for member in list(members):
                if member != state['host'] and not friends_with(
                    conn, member, state['host']
                ):
                    del members[member]
                    state['roster'] += 1
                    continue
                role = 'host' if member == state['host'] else 'listener'
                people.append(room_person(conn, member, role))
        require(uid in members)
    elapsed = int((now - state['updated']) * 1000) if state['playing'] else 0
    return dict(
        roomId=key,
        host=host,
        members=people,
        roster=state['roster'],
        invited=sorted(invited) if host else [],
        track=state['track'],
        playing=state['playing'],
        position=state['position'] + elapsed,
        queue=state['queue'],
        pending=state['pending'],
    )
