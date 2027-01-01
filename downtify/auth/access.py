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
            CREATE TABLE IF NOT EXISTS sound_profiles (
              user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
              email TEXT UNIQUE NOT NULL, subject TEXT UNIQUE,
              display_name TEXT NOT NULL, picture TEXT NOT NULL
            )""")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sound_requests (
              id TEXT PRIMARY KEY, username TEXT NOT NULL, name_key TEXT UNIQUE NOT NULL,
              email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, subject TEXT UNIQUE,
              display_name TEXT NOT NULL, picture TEXT NOT NULL, requested BIGINT NOT NULL
            )""")


def profile(users, user_id):
    with users.db.connect() as conn:
        row = conn.execute(
            'SELECT display_name, picture FROM sound_profiles WHERE user_id=?',
            (user_id,),
        ).fetchone()
        return dict(row) if row and row['display_name'] else {}


def request_access(users, payload, google=None):
    name = clean_username(payload.get('username'))
    google = google or {}
    email = (
        str(google.get('email') or payload.get('email') or '').strip().lower()
    )
    if len(email) > 254 or not re.fullmatch(
        r'[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+', email
    ):
        raise UserError('Enter a valid email address')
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
                    'SELECT 1 FROM sound_profiles WHERE email=? OR subject=?',
                    (email, google.get('subject')),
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
                'INSERT INTO sound_requests (id, username, name_key, email, password_hash, subject, display_name, picture, requested) VALUES (?,?,?,?,?,?,?,?,?)',
                (
                    secrets.token_hex(16),
                    name,
                    name.lower(),
                    email,
                    hashed,
                    google.get('subject'),
                    google.get('display_name', ''),
                    google.get('picture', ''),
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
                'SELECT id,username,email,requested,display_name,subject IS NOT NULL AS verified FROM sound_requests ORDER BY requested'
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
                'INSERT INTO sound_profiles (user_id,email,subject,display_name,picture) VALUES (?,?,?,?,?)',
                (
                    uid,
                    row['email'],
                    row['subject'],
                    row['display_name'],
                    row['picture'],
                ),
            )
    except IntegrityError as exc:
        raise UserError(
            'This username or email is now taken. Decline this request.'
        ) from exc
    users._changed()


def linked_id(users, subject):
    with users.db.connect() as conn:
        row = conn.execute(
            'SELECT user_id FROM sound_profiles WHERE subject=?', (subject,)
        ).fetchone()
        return row['user_id'] if row else None


def google_login(users, google, username, password):
    # Never use the email address to infer ownership of an existing account.
    uid = linked_id(users, google['subject'])
    if uid is None:
        user = users.authenticate(username, password)
        if not user or user['default_password']:
            return None
        uid = user['id']
    try:
        with users.db.transaction(lock=True) as conn:
            row = conn.execute(
                'SELECT subject FROM sound_profiles WHERE user_id=?', (uid,)
            ).fetchone()
            if row and row['subject'] and row['subject'] != google['subject']:
                raise UserError('A different Google account is already linked')
            if row:
                updated = conn.execute(
                    'UPDATE sound_profiles SET subject=?, display_name=?, picture=? WHERE user_id=? AND (subject IS NULL OR subject=?)',
                    (
                        google['subject'],
                        google['display_name'],
                        google['picture'],
                        uid,
                        google['subject'],
                    ),
                )
                if updated.rowcount != 1:
                    raise UserError('Account changed. Please sign in again.')
            else:
                conn.execute(
                    'INSERT INTO sound_profiles (user_id,email,subject,display_name,picture) VALUES (?,?,?,?,?)',
                    (
                        uid,
                        google['email'],
                        google['subject'],
                        google['display_name'],
                        google['picture'],
                    ),
                )
    except IntegrityError as exc:
        raise UserError(
            'This Google account or email is already in use'
        ) from exc
    return users.get(uid)
