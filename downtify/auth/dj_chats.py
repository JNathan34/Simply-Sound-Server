"""Private, account-scoped AI DJ conversations. No device login data here."""

import os
import time
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from downtify.auth import dj

Source = Literal['', 'library', 'liked', 'downloads']


class Record(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Options(Record):
    personal: bool = True
    likes: bool = True
    suggestions: bool = True
    name: str = Field(default='AI DJ', max_length=32)

    @field_validator('name')
    @classmethod
    def display_name(cls, value):
        name = ' '.join(value.split())
        if not name or not name.isprintable():
            raise ValueError('Use a visible DJ name')
        return name


def _options(conn, uid):
    row = conn.execute(
        "SELECT body FROM sound_dj WHERE owner=? AND id=''", (uid,)
    ).fetchone()
    return Options.model_validate_json(row[0]) if row else Options()


def dj_name(db, uid):
    with db.connect() as conn:
        return _options(conn, uid).name


class Pick(Record):
    title: str = Field(max_length=2048)
    artist: str = Field(max_length=2048)
    id: str | None = Field(None, max_length=512)


class Line(Record):
    text: str = Field(max_length=4096)
    mine: bool = False
    cards: list[Pick] = Field(default_factory=list, max_length=100)
    mix: str = Field('', max_length=256)
    playlist: str = Field('', max_length=512)


class Conversation(Record):
    lines: list[Line] = Field(min_length=1, max_length=2000)
    choices: list[Annotated[str, Field(max_length=600)]] = Field(
        default_factory=list, max_length=10
    )
    source: Source = ''
    draftIndex: int = Field(-1, ge=-1)
    draftSource: Source = ''
    title: str = Field('', max_length=70)
    target: int = Field(0, ge=0, le=100)


class Command(Record):
    action: Literal['start', 'options', 'list', 'read', 'save', 'delete']
    accountId: int = Field(gt=0)
    options: Options | None = None
    id: str = Field('', pattern=r'^([a-f0-9-]{36})?$')
    revision: int = Field(0, ge=0, lt=2**62)
    offset: int = Field(0, ge=0, le=10000000)
    chat: Conversation | None = None


def init(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sound_dj (
            owner BIGINT REFERENCES users(id) ON DELETE CASCADE,
            id TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
            revision BIGINT NOT NULL, changed BIGINT NOT NULL,
            PRIMARY KEY (owner,id)
        )""")


def summary(row):
    return dict(id=row[0], title=row[1], revision=row[2], changed=row[3])


def command(db, me, cmd):
    uid = me.user_id
    if me.kind not in ('device', 'session') or not uid or uid != cmd.accountId:
        raise HTTPException(403)
    now = time.time_ns() // 1000000
    with db.connect() as conn:
        if cmd.action == 'start':
            home = os.getenv('SIMPLY_DJ_HOME')
            key = (uid, dj.identity(uid, me.device_id))
            # Presence only. Opening the app must never spawn a Codex worker.
            linked = bool(home and dj.account_file(uid).is_file())
            state = dj.jobs.states.get(key, {}) if linked else {}
            return dict(
                connected=linked,
                email=state.get('email', ''),
                options=_options(conn, uid),
            )
        if cmd.action == 'options' and cmd.options is not None:
            options = cmd.options
            # Older phones send all three switches, but no display name.
            if 'name' not in options.model_fields_set:
                options = options.model_copy(update={'name': _options(conn, uid).name})
            conn.execute(
                """INSERT INTO sound_dj (owner,id,title,body,revision,changed)
                   VALUES (?,'','',?,1,?) ON CONFLICT (owner,id) DO UPDATE
                   SET body=excluded.body, changed=excluded.changed""",
                (uid, options.model_dump_json(), now),
            )
            return {}
        if cmd.action == 'list':
            rows = conn.execute(
                """SELECT id,title,revision,changed FROM sound_dj
                   WHERE owner=? AND id<>'' ORDER BY changed DESC,id
                   LIMIT 51 OFFSET ?""",
                (uid, cmd.offset),
            ).fetchall()
            return dict(
                chats=[summary(r) for r in rows[:50]], more=len(rows) > 50
            )
        if not cmd.id:
            raise HTTPException(422)
        key = (uid, cmd.id)
        if cmd.action == 'read':
            row = conn.execute(
                """SELECT id,title,revision,changed,body FROM sound_dj
                   WHERE owner=? AND id=?""",
                key,
            ).fetchone()
            if not row:
                raise HTTPException(404)
            return dict(
                entry=summary(row),
                chat=Conversation.model_validate_json(row[4]),
            )
        if cmd.action == 'delete':
            result = conn.execute(
                'DELETE FROM sound_dj WHERE owner=? AND id=? AND revision=?',
                (*key, cmd.revision),
            )
            if result.rowcount != 1:
                raise HTTPException(409)
            return {}
        chat = cmd.chat
        if (
            cmd.action != 'save'
            or not chat
            or chat.draftIndex >= len(chat.lines)
        ):
            raise HTTPException(422)
        first = chat.lines[0]
        title = ' '.join(first.text.split()) or (
            first.cards[0].title if first.cards else 'Music chat'
        )
        title = title[:100]
        body = chat.model_dump_json(exclude_defaults=True)
        if len(body.encode()) > 2000000:
            raise HTTPException(413)
        # A late write cannot recreate a deleted thread or clobber another phone.
        if cmd.revision:
            result = conn.execute(
                """UPDATE sound_dj SET title=?, body=?, changed=?, revision=revision+1
                   WHERE owner=? AND id=? AND revision=?""",
                (title, body, now, *key, cmd.revision),
            )
        else:
            result = conn.execute(
                """INSERT INTO sound_dj (owner,id,title,body,revision,changed)
                   VALUES (?,?,?,?,1,?) ON CONFLICT (owner,id) DO NOTHING""",
                (*key, title, body, now),
            )
        if result.rowcount != 1:
            raise HTTPException(409)
        return dict(entry=summary((cmd.id, title, cmd.revision + 1, now)))
