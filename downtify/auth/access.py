"""Simply Sound access requests. Pending rows are never principals."""

import re
import secrets
import time

from downtify.auth import recovery
from downtify.auth.users import (
    UserError,
    _now,
    check_password_rules,
    clean_username,
    hash_password,
)
from downtify.core.db.dialect import column_names, insert_returning_id
from downtify.core.db.errors import IntegrityError


def init_accounts(users):
    with users.db.connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sound_video_links (
              user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              file TEXT NOT NULL, url TEXT NOT NULL,
              PRIMARY KEY (user_id, file)
            )""")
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
        if 'email_verified' not in column_names(conn, 'sound_requests'):
            conn.execute(
                'ALTER TABLE sound_requests ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0'
            )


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


class InvalidSignupCode(UserError):
    pass


def send_signup_code(users, payload):
    name = clean_username(payload.get('username'))
    email = clean_email(payload.get('email'))
    if not username_available(users, name):
        raise UserError('That username is already taken. Try another.')
    try:
        return recovery.signup_codes.send(email, (name.lower(),), signup=True)
    except ValueError as exc:
        raise UserError('Enter a valid email address') from exc


def request_access(users, payload):
    name = clean_username(payload.get('username'))
    email = clean_email(payload.get('email'))
    password = payload.get('password')
    if not isinstance(password, str):
        raise UserError('Enter a password')
    check_password_rules(password)
    if not recovery.signup_codes.consume(email, (name.lower(),), payload.get('code')):
        raise InvalidSignupCode('Invalid or expired code. Check your latest email or request a new code.')
    hashed = hash_password(password)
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
                'INSERT INTO sound_requests (id, username, name_key, email, password_hash, requested, email_verified) VALUES (?,?,?,?,?,?,1)',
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
            dict(row, email_verified=bool(row['email_verified']))
            for row in conn.execute(
                'SELECT id,username,email,requested,email_verified FROM sound_requests ORDER BY requested'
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
            if not row['email_verified']:
                raise UserError('Email not verified. Decline this request so the applicant can sign up again.')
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
