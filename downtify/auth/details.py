"""Private account fields, always keyed by the authenticated principal."""

import time
from datetime import date

from downtify.auth.access import clean_email
from downtify.auth.social import new_code
from downtify.auth.users import UserError, clean_username, verify_password
from downtify.core.db.errors import IntegrityError


class WrongPassword(UserError):
    pass


def read(users, uid):
    with users.db.connect() as conn:
        row = conn.execute(
            """SELECT u.username, COALESCE(p.name,'') AS name,
                      COALESCE(s.email,'') AS email, COALESCE(b.birthday,'') AS birthday
               FROM users u LEFT JOIN sound_people p ON u.id=p.id
               LEFT JOIN sound_profiles s ON u.id=s.user_id
               LEFT JOIN sound_birthdays b ON u.id=b.user_id WHERE u.id=?""",
            (uid,),
        ).fetchone()
    if row is None:
        raise UserError('Account unavailable')
    return dict(row)


def save(users, uid, data):
    if not data or set(data) - {
        'name',
        'username',
        'email',
        'birthday',
        'password',
    }:
        raise UserError('Invalid account fields')
    if not all(isinstance(value, str) for value in data.values()):
        raise UserError('Use text for account fields')
    name = ' '.join(data.get('name', '').split())
    if len(name) > 40:
        raise UserError('Use up to 40 characters for your display name')
    birthday = data.get('birthday', '')
    if birthday:
        try:
            day = date.fromisoformat(birthday)
            if day.isoformat() != birthday or day > date.today():
                raise ValueError
        except ValueError as exc:
            raise UserError('Enter a valid date of birth') from exc
    username = clean_username(data['username']) if 'username' in data else None
    email = clean_email(data['email']) if 'email' in data else None
    if email:
        # Recheck this hash inside the write transaction in case of a password reset.
        with users.db.connect() as conn:
            row = conn.execute(
                'SELECT password_hash FROM users WHERE id=?', (uid,)
            ).fetchone()
        if not row or not verify_password(
            data.get('password', ''), row['password_hash']
        ):
            raise WrongPassword('Check your current password')
    conflict = 'That username or email is already in use or awaiting approval'
    try:
        with users.db.transaction(lock=True) as conn:
            current = conn.execute(
                'SELECT password_hash FROM users WHERE id=?', (uid,)
            ).fetchone()
            if not current:
                raise UserError('Account unavailable')
            if (username or email) and conn.execute(
                'SELECT 1 FROM sound_requests WHERE (email=? OR name_key=?) AND requested>=?',
                (
                    email,
                    username.lower() if username else None,
                    int(time.time()) - 30 * 86400,
                ),
            ).fetchone():
                raise UserError(conflict)
            if email:
                if current['password_hash'] != row['password_hash']:
                    raise WrongPassword('Check your current password')
                conn.execute(
                    """INSERT INTO sound_profiles (user_id,email) VALUES (?,?)
                       ON CONFLICT(user_id) DO UPDATE SET email=excluded.email""",
                    (uid, email),
                )
            if username:
                if conn.execute(
                    'SELECT 1 FROM users WHERE lower(username)=? AND id<>?',
                    (username.lower(), uid),
                ).fetchone():
                    raise UserError(conflict)
                conn.execute(
                    'UPDATE users SET username=? WHERE id=?', (username, uid)
                )
            if 'name' in data:
                conn.execute(
                    """INSERT INTO sound_people (id,code,name) VALUES (?,?,?)
                       ON CONFLICT(id) DO UPDATE SET name=excluded.name""",
                    (uid, new_code(), name),
                )
            if 'birthday' in data:
                conn.execute(
                    'DELETE FROM sound_birthdays WHERE user_id=?', (uid,)
                )
                if birthday:
                    conn.execute(
                        'INSERT INTO sound_birthdays (user_id,birthday) VALUES (?,?)',
                        (uid, birthday),
                    )
    except IntegrityError as exc:
        raise UserError(conflict) from exc
    if username:
        users._changed()
    return read(users, uid)
