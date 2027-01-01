"""Native Google sign-in, separate from optional browser OIDC provisioning."""

import os
import secrets
import threading
import time
from urllib.parse import urlsplit

import httpx

from downtify.auth.oidc import OIDCConfig, OIDCError, verify_id_token


def client_id():
    return os.environ.get('SIMPLY_GOOGLE_WEB_CLIENT_ID', '').strip()


_lock = threading.Lock()
_pending = {}
_keys = {}
_expiry = 0


def issue(kind, data):
    now = time.monotonic()
    with _lock:
        for key in list(_pending):
            if _pending[key][0] < now:
                del _pending[key]
        if len(_pending) >= 2048:
            raise OIDCError('Busy')
        ticket = secrets.token_urlsafe(32)
        _pending[kind, ticket] = (now + 300, data)
        return ticket


def take(kind, ticket):
    with _lock:
        expiry, data = _pending.pop((kind, str(ticket)), (0, None))
    if expiry < time.monotonic() or not client_id():
        raise OIDCError('Expired')
    return data


async def exchange(payload):
    global _keys, _expiry
    nonce = str(payload.get('nonce', ''))
    take('nonce', nonce)
    if _expiry < time.monotonic():
        async with httpx.AsyncClient(timeout=6) as client:
            response = await client.get(
                'https://www.googleapis.com/oauth2/v3/certs'
            )
            response.raise_for_status()
            _keys = response.json()
            _expiry = time.monotonic() + 900
    claims = verify_id_token(
        str(payload.get('credential', '')),
        _keys,
        OIDCConfig('https://accounts.google.com', client_id(), ''),
        nonce,
        android_client=os.environ.get(
            'SIMPLY_GOOGLE_ANDROID_CLIENT_ID', ''
        ).strip(),
    )
    if (
        claims.get('email_verified') is not True
        or not claims.get('email')
        or not claims.get('sub')
    ):
        raise OIDCError('Missing Google identity')
    picture = str(claims.get('picture') or '')
    url = urlsplit(picture)
    if url.scheme != 'https' or not (url.hostname or '').endswith(
        '.googleusercontent.com'
    ):
        picture = ''
    return dict(
        subject=str(claims['sub']),
        email=str(claims['email']).lower(),
        display_name=str(claims.get('name') or claims['email'])[:120],
        picture=picture[:2048],
    )
