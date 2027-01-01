"""Short-lived, single-use codes for the server's single-process auth service."""

from __future__ import annotations

import hmac
import math
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
from loguru import logger

from downtify.auth.users import _now, check_password_rules, hash_password

_ADDRESS = re.compile(
    r"[a-zA-Z0-9.!#$%&'*+/=?^_~-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+"
)
TTL = 600


def _key():
    path = os.getenv('SIMPLY_RESEND_KEY_FILE')
    if path:
        try:
            return Path(path).read_text(encoding='utf-8').strip()
        except (OSError, UnicodeError):
            return ''
    return os.getenv('SIMPLY_RESEND_API_KEY', '').strip()


def enabled():
    return bool(
        _ADDRESS.fullmatch(os.getenv('SIMPLY_RESET_FROM', '')) and _key()
    )


def message(code=None, *, signup=False):
    if signup:
        title = 'Verify your email'
        body = 'Enter this six-digit code in Simply Sound to request an account. It expires in 10 minutes.'
        note = 'Never share this code. If you didn’t sign up, ignore this email. No account has been created.'
    elif code:
        title = 'Reset your password'
        body = 'Enter this code in Simply Sound to choose a new password. It expires in 10 minutes.'
        note = 'Never share this code. If you didn’t request it, ignore this email. Your password hasn’t changed.'
    else:
        title = 'Your password was changed'
        body = 'Your Simply Sound password has been reset. Sign in again on your devices with your new password.'
        note = 'If you didn’t make this change, contact your server owner immediately.'
    block = (
        (
            f'<p style="margin:24px 0;background:#e8f8ee;color:#103820;'
            f'border-radius:14px;padding:18px 0;text-align:center;font:bold 32px monospace;'
            f'letter-spacing:5px">{code}</p>'
        )
        if code
        else ''
    )
    html = f"""<!doctype html><html lang="en"><body style="margin:0;background:#f3f5f4">
<div style="padding:28px 14px;font:16px/1.5 Arial,sans-serif;color:#18231d">
<div style="max-width:440px;margin:auto;background:#fff;border-radius:20px;padding:26px">
<div style="font-size:17px;font-weight:bold"><span style="color:#148647">&#9654;</span>&nbsp; Simply Sound</div>
<h1 style="font-size:24px;line-height:1.25;margin:26px 0 10px">{title}</h1>
<p style="margin:0 0 18px">{body}</p>{block}
<p style="font-size:14px;color:#546159;margin:0">{note}</p>
</div></div></body></html>"""
    text = '\n\n'.join(
        part for part in ['Simply Sound', title, body, code, note] if part
    )
    return {'subject': f'Simply Sound · {title}', 'text': text, 'html': html}


def deliver(email, code=None, *, signup=False):
    try:
        response = httpx.post(
            'https://api.resend.com/emails',
            headers={'Authorization': 'Bearer ' + _key()},
            json={
                'from': f'Simply Sound <{os.environ["SIMPLY_RESET_FROM"]}>',
                'to': [email],
                **message(code, signup=signup),
            },
            timeout=10,
        )
        response.raise_for_status()
        return True
    except (httpx.HTTPError, KeyError):
        logger.warning(
            'Simply Sound account email delivery failed. Check the sending domain and key.'
        )
        return False


@dataclass
class Challenge:
    digest: bytes
    expires: float
    attempts: int = 5


def _account(users, email):
    with users.db.connect() as conn:
        return conn.execute(
            'SELECT u.id,u.password_hash FROM users u JOIN sound_profiles p '
            'ON p.user_id=u.id WHERE p.email=?',
            (email,),
        ).fetchone()


def _replace_password(users, user_id, email, previous_hash, password):
    """Consume the original credential and revoke every login atomically."""
    hashed = hash_password(check_password_rules(password))
    with users.db.transaction(lock=True) as conn:
        changed = conn.execute(
            'UPDATE users SET password_hash=?, default_password=0 '
            'WHERE id=? AND password_hash=? AND EXISTS '
            '(SELECT 1 FROM sound_profiles WHERE user_id=? AND email=?)',
            (hashed, user_id, previous_hash, user_id, email),
        )
        if changed.rowcount != 1:
            return None
        conn.execute('DELETE FROM auth_sessions WHERE user_id=?', (user_id,))
        conn.execute(
            'UPDATE auth_devices SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL',
            (_now(), user_id),
        )
    users._changed()
    return user_id


class EmailCodes:
    """Separate stores and keys for each purpose. Only keep digests in memory."""

    def __init__(self):
        self.lock = threading.Lock()
        self.secret = secrets.token_bytes(32)
        self.codes = {}
        self.sent = []

    def digest(self, binding, email, code):
        values = (*binding, email, code)
        return hmac.digest(self.secret, '\0'.join(values).encode(), 'sha256')

    def send(self, email, binding, *, signup=False):
        """Return zero on delivery, seconds to retry on throttling, or None on failure."""
        if not _ADDRESS.fullmatch(email):
            raise ValueError('Unsupported email address')
        with self.lock:
            now = time.monotonic()
            self.codes = {
                k: v for k, v in self.codes.items() if v.expires > now
            }
            self.sent = [(t, addr) for t, addr in self.sent if t > now - 3600]
            recent = [t for t, addr in self.sent if addr == email]
            if len(self.sent) >= 60:
                return math.ceil(self.sent[0][0] + 3600 - now)
            if len(recent) >= 3:
                return math.ceil(recent[0] + 3600 - now)
            if recent and now - recent[-1] < 60:
                return math.ceil(recent[-1] + 60 - now)
            code = f'{secrets.randbelow(1_000_000):06d}'
            challenge = Challenge(self.digest(binding, email, code), now + TTL)
            self.sent.append((now, email))
        sent = deliver(email, code, signup=True) if signup else deliver(email, code)
        if not sent:
            return None
        with self.lock:
            self.codes[email] = challenge
        return 0

    def consume(self, email, binding, code):
        if not isinstance(code, str) or not re.fullmatch(r'[0-9]{6}', code):
            return False
        with self.lock:
            challenge = self.codes.get(email)
            if not challenge or challenge.expires <= time.monotonic():
                self.codes.pop(email, None)
                return False
            if not hmac.compare_digest(
                challenge.digest, self.digest(binding, email, code)
            ):
                challenge.attempts -= 1
                if not challenge.attempts:
                    self.codes.pop(email)
                return False
            self.codes.pop(email)
            return True


class Recovery(EmailCodes):
    def issue(self, users, email):
        if not _ADDRESS.fullmatch(email):
            return
        row = _account(users, email)
        if row:
            self.send(email, (str(row['id']), row['password_hash']))

    def confirm(self, users, email, code, password):
        check_password_rules(password)
        row = _account(users, email)
        if not row or not self.consume(
            email, (str(row['id']), row['password_hash']), code
        ):
            return None
        return _replace_password(
            users, row['id'], email, row['password_hash'], password
        )


codes = Recovery()
signup_codes = EmailCodes()
