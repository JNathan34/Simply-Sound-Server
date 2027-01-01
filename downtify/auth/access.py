"""Simply Sound access requests. Pending rows are never principals."""

import re
import secrets
import time

from downtify.auth.users import (
    UserError,
    _now,
    check_password_rules,
    clean_username,
    hash_password,
)
from downtify.core.db.dialect import insert_returning_id
from downtify.core.db.errors import IntegrityError


def init_accounts(users):
    with users.db.connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sound_birthdays (
              user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
              birthday TEXT NOT NULL
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sound_profiles (
              user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
              email TEXT UNIQUE NOT NULL
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sound_requests (
              id TEXT PRIMARY KEY, username TEXT NOT NULL, name_key TEXT UNIQUE NOT NULL,
              email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, requested BIGINT NOT NULL
            )""")


def clean_email(value):
    email = value.strip().lower() if isinstance(value, str) else ''
    if len(email) > 254 or not re.fullmatch(
        r'[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+', email
    ):
        raise UserError('Enter a valid email address')
    return email


def link_email(users, user_id, value):
    """Attach an address at creation or after verifying an existing password."""
    email = clean_email(value)
    unavailable = 'That email or account is already linked or awaiting approval.'
    try:
        with users.db.transaction(lock=True) as conn:
            if conn.execute(
                'SELECT 1 FROM sound_requests WHERE email=? AND requested >= ?',
                (email, int(time.time()) - 30 * 86400),
            ).fetchone():
                raise UserError(unavailable)
            conn.execute(
                'INSERT INTO sound_profiles (user_id,email) VALUES (?,?)',
                (user_id, email),
            )
    except IntegrityError as exc:
        raise UserError(unavailable) from exc


def username_available(users, value):
    """A hint only. Registration still checks and reserves the name."""
    name = clean_username(value).lower()
    with users.db.connect() as conn:
        return conn.execute(
            'SELECT 1 FROM users WHERE lower(username)=? '
            'UNION ALL SELECT 1 FROM sound_requests '
            'WHERE name_key=? AND requested>=? LIMIT 1',
            (name, name, int(time.time()) - 30 * 86400),
        ).fetchone() is None


def request_access(users, payload):
    name = clean_username(payload.get('username'))
    email = clean_email(payload.get('email'))
    password = payload.get('password')
    if not isinstance(password, str):
        raise UserError('Enter a password')
    hashed = hash_password(check_password_rules(password))
    now = int(time.time())
    unavailable = (
        'That username or email is already in use or awaiting approval'
    )
    try:
        with users.db.transaction(lock=True) as conn:
            conn.execute(
                'DELETE FROM sound_requests WHERE requested < ?',
                (now - 30 * 86400,),
            )
            if (
                conn.execute(
                    'SELECT 1 FROM users WHERE lower(username)=?',
                    (name.lower(),),
                ).fetchone()
                or conn.execute(
                    'SELECT 1 FROM sound_profiles WHERE email=?',
                    (email,),
                ).fetchone()
            ):
                raise UserError(unavailable)
            if (
                conn.execute(
                    'SELECT count(*) AS n FROM sound_requests'
                ).fetchone()['n']
                >= 500
            ):
                raise UserError('Requests are full. Contact the server owner.')
            conn.execute(
                'INSERT INTO sound_requests (id, username, name_key, email, password_hash, requested) VALUES (?,?,?,?,?,?)',
                (
                    secrets.token_hex(16),
                    name,
                    name.lower(),
                    email,
                    hashed,
                    now,
                ),
            )
    except IntegrityError as exc:
        raise UserError(unavailable) from exc


def pending(users):
    with users.db.transaction(lock=True) as conn:
        conn.execute(
            'DELETE FROM sound_requests WHERE requested < ?',
            (int(time.time()) - 30 * 86400,),
        )
        return [
            dict(row)
            for row in conn.execute(
                'SELECT id,username,email,requested FROM sound_requests ORDER BY requested'
            )
        ]


def decide(users, key, approve):
    try:
        with users.db.transaction(lock=True) as conn:
            row = conn.execute(
                'SELECT * FROM sound_requests WHERE id=?', (key,)
            ).fetchone()
            if (
                not row
                or conn.execute(
                    'DELETE FROM sound_requests WHERE id=?', (key,)
                ).rowcount
                != 1
            ):
                raise UserError('Request already resolved')
            if not approve:
                return
            if row['requested'] < int(time.time()) - 30 * 86400:
                raise UserError('Request expired')
            uid = insert_returning_id(
                conn,
                'INSERT INTO users (username,password_hash,role,created_at) VALUES (?,?,?,?)',
                (row['username'], row['password_hash'], 'user', _now()),
            )
            conn.execute(
                'INSERT INTO sound_profiles (user_id,email) VALUES (?,?)',
                (
                    uid,
                    row['email'],
                ),
            )
    except IntegrityError as exc:
        raise UserError(
            'This username or email is now taken. Decline this request.'
        ) from exc
    users._changed()
