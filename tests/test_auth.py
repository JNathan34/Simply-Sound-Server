"""Sign-in, paired devices, pairing codes, signed URLs and the middleware
that enforces them (downtify/auth/core.py, downtify/web/routes/auth.py). Accounts
themselves are tests/test_users.py."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
from ipaddress import ip_network
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, APIWebSocketRoute
from joserfc import jwt
from joserfc.jwk import RSAKey
from PIL import Image
from starlette.routing import Mount, Route
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from downtify.auth import activity, social, video_links
from downtify.auth import core as auth
from downtify.auth import preview_friend as bot
from downtify.auth.core import (
    ADMIN,
    CLIENT,
    PUBLIC,
    SESSION_COOKIE,
    USER,
    AuthStore,
    PairingStore,
    Principal,
    RateLimiter,
    TicketStore,
    allows,
    classify,
    client_ip,
    normalize_pairing_code,
    rule_for,
)
from downtify.auth.oidc import OIDCConfig, OIDCProvider
from downtify.auth.users import UserError, hash_password, verify_password
from downtify.core import paths as core_paths
from downtify.core.server_identity import ServerIdentity
from downtify.library.catalog import LibraryContext
from downtify.player.play_history import PlayHistory, play_row
from downtify.services import access
from downtify.services import state as app_state
from downtify.web import app as web_app
from downtify.web import routers
from downtify.web.routes import accounts as account_routes
from downtify.web.routes import auth as auth_routes
from downtify.web.routes import download_policy as download_policy_routes
from downtify.web.routes import mobile as mobile_routes
from downtify.web.routes import notifications as notification_routes
from downtify.web.routes import trash as trash_routes
from downtify.web.routes import wanted as wanted_routes

PASSWORD = 'correct horse battery'
DEFAULT = {'username': 'admin', 'password': 'downtify'}


def _store(tmp_path: Path, **kw: Any) -> AuthStore:
    return AuthStore(tmp_path / 'auth.db', tmp_path / '.secret', **kw)


def _admin_id(store: AuthStore) -> int:
    return store.users.by_username('admin')['id']


# ── passwords ───────────────────────────────────────────────────────────


def test_password_hash_round_trip_and_salt():
    first = hash_password(PASSWORD)
    second = hash_password(PASSWORD)

    assert first != second  # salted
    assert first.startswith('scrypt$')
    assert verify_password(PASSWORD, first)
    assert not verify_password('wrong password', first)
    assert not verify_password(PASSWORD, 'garbage')


# ── sessions ────────────────────────────────────────────────────────────


def test_sessions_belong_to_a_user(tmp_path):
    store = _store(tmp_path)
    admin = _admin_id(store)
    token = store.create_session(admin, '1.2.3.4', 'Firefox')

    assert store.session_user(token)['username'] == 'admin'
    assert store.session_user(token + 'x') is None
    assert store.session_user('') is None
    store.end_session(token)
    assert store.session_user(token) is None


def test_an_expired_session_is_gone(tmp_path):
    store = _store(tmp_path)
    token = store.create_session(_admin_id(store))
    with store._connect() as conn:
        conn.execute(
            "UPDATE auth_sessions SET expires_at = '2000-01-01T00:00:00+00:00'"
        )
    assert store.session_user(token) is None


def test_a_deleted_users_session_is_gone(tmp_path):
    store = _store(tmp_path)
    user = store.users.create('maria', PASSWORD)
    token = store.create_session(user['id'])
    store.users.delete(user['id'])
    assert store.session_user(token) is None


def test_end_user_sessions_can_keep_one(tmp_path):
    store = _store(tmp_path)
    admin = _admin_id(store)
    keep = store.create_session(admin)
    other = store.create_session(admin)
    user = store.users.create('maria', PASSWORD)
    theirs = store.create_session(user['id'])

    assert store.end_user_sessions(admin, keep) == 1
    assert store.session_user(keep)
    assert store.session_user(other) is None
    assert store.session_user(theirs)


def test_reset_restores_the_default_admin(tmp_path):
    store = _store(tmp_path)
    admin = _admin_id(store)
    store.users.set_password(admin, PASSWORD)
    session = store.create_session(admin)
    device, token = store.create_device('Pixel', user_id=admin)

    store.reset()

    assert store.users.authenticate('admin', 'downtify')['role'] == 'admin'
    assert store.users.get(admin)['default_password']
    assert store.session_user(session) is None
    assert store.verify_device_token(token)['id'] == device['id']


# ── devices ─────────────────────────────────────────────────────────────


def test_device_token_round_trip(tmp_path):
    store = _store(tmp_path)
    admin = _admin_id(store)
    device, token = store.create_device(
        '  Pixel   8 ', 'android', '10.0.0.5', admin
    )

    assert re.fullmatch(r'dtfy_[a-z2-9]{12}_[A-Za-z0-9_-]{43}', token)
    assert device['name'] == 'Pixel 8'
    assert device['username'] == 'admin'
    assert store.verify_device_token(token, '10.0.0.6') == {
        'id': device['id'],
        'name': 'Pixel 8',
        'user_id': admin,
        'username': 'admin',
        'role': 'admin',
    }
    # Only a hash is stored.
    with store._connect() as conn:
        stored = conn.execute('SELECT token_hash FROM auth_devices').fetchone()
    secret = token.removeprefix(auth.TOKEN_PREFIX + device['id'] + '_')
    assert secret not in stored['token_hash']


def test_a_revoked_token_fails(tmp_path):
    store = _store(tmp_path)
    device, token = store.create_device('Pixel', user_id=1)

    assert store.revoke_device(device['id'])
    assert store.verify_device_token(token) is None
    assert store.list_devices() == []
    assert not store.revoke_device(device['id'])


@pytest.mark.parametrize(
    'bad',
    [
        '',
        'dtfy_',
        'Bearer x',
        'dtfy_aaaaaaaaaaaa_short',
        'dtfy_UPPERCASE12_x' * 3,
    ],
)
def test_malformed_tokens_fail(tmp_path, bad):
    assert _store(tmp_path).verify_device_token(bad) is None


def test_a_wrong_secret_for_a_real_device_fails(tmp_path):
    store = _store(tmp_path)
    _device, token = store.create_device('Pixel', user_id=1)
    forged = token[:-4] + ('AAAA' if not token.endswith('AAAA') else 'BBBB')
    assert store.verify_device_token(forged) is None


def test_a_deleted_users_devices_stop_working(tmp_path):
    store = _store(tmp_path)
    user = store.users.create('maria', PASSWORD)
    _device, token = store.create_device('Pixel', user_id=user['id'])
    assert store.verify_device_token(token)['username'] == 'maria'
    store.users.delete(user['id'])
    assert store.verify_device_token(token) is None


def test_devices_are_listed_per_user(tmp_path):
    store = _store(tmp_path)
    user = store.users.create('maria', PASSWORD)
    store.create_device('Admin phone', user_id=1)
    store.create_device('Maria phone', user_id=user['id'])

    assert [d['name'] for d in store.list_devices(user['id'])] == [
        'Maria phone'
    ]
    assert len(store.list_devices()) == 2


def test_revoke_user_signs_one_user_out_everywhere(tmp_path):
    store = _store(tmp_path)
    user = store.users.create('maria', PASSWORD)
    device, token = store.create_device('Pixel', user_id=user['id'])
    _other, admin_token = store.create_device('Admin', user_id=1)
    session = store.create_session(user['id'])

    assert store.revoke_user(user['id']) == [device['id']]
    assert store.verify_device_token(token) is None
    assert store.session_user(session) is None
    assert store.verify_device_token(admin_token)


def test_revoke_everything(tmp_path):
    store = _store(tmp_path)
    device, token = store.create_device('Pixel', user_id=1)
    session = store.create_session(1)
    url = store.signer.sign_url('/cover', device_id=device['id'])

    store.revoke_everything()

    assert store.verify_device_token(token) is None
    assert store.session_user(session) is None
    path, query = url.split('?')
    assert store.signer.verify_signed('GET', path, query) is None


# ── pairing ─────────────────────────────────────────────────────────────


@pytest.fixture
def auth_clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [1000.0]
    monkeypatch.setattr(
        auth,
        'time',
        SimpleNamespace(monotonic=lambda: now[0], time=time.time),
    )
    return now


@contextmanager
def _advancing_lock(clock: list[float], elapsed: float) -> Iterator[None]:
    # Model time passing between requesting a lock and acquiring it.
    clock[0] += elapsed
    yield


def _temporary_credential(
    store: PairingStore | TicketStore,
) -> tuple[str, str | Principal]:
    if isinstance(store, PairingStore):
        started = store.create(7)
        return started['code'], started['pairing_id']
    principal = Principal('device', CLIENT, 'abc', 1, 'admin', 'admin')
    return store.create(principal), principal


def test_pairing_code_is_single_use():
    pairing = PairingStore()
    started = pairing.create(7)
    assert pairing.owner(started['pairing_id']) == 7

    assert re.fullmatch(r'[0-9A-Z]{4}-[0-9A-Z]{4}', started['code'])
    assert pairing.status(started['pairing_id'])['status'] == 'pending'
    assert pairing.claim(started['code'].lower()) == started['pairing_id']
    assert pairing.claim(started['code']) is None
    pairing.complete(started['pairing_id'], {'id': 'dev'})
    assert pairing.status(started['pairing_id']) == {
        'status': 'paired',
        'device': {'id': 'dev'},
    }


def test_pairing_code_expires(auth_clock: list[float]) -> None:
    pairing = PairingStore(ttl_seconds=0)
    started = pairing.create()

    assert pairing.claim(started['code']) is None
    assert pairing.status(started['pairing_id'])['status'] == 'expired'


@pytest.mark.parametrize('store_type', [PairingStore, TicketStore])
@pytest.mark.parametrize(
    ('elapsed', 'valid'),
    [(29.999, True), (30.0, False), (30.001, False)],
)
def test_temporary_credentials_expire_at_the_deadline(
    auth_clock: list[float],
    store_type: type[PairingStore] | type[TicketStore],
    elapsed: float,
    valid: bool,
) -> None:
    store = store_type(ttl_seconds=30)
    credential, expected = _temporary_credential(store)
    auth_clock[0] += elapsed

    assert store.claim(credential) == (expected if valid else None)
    assert store.claim(credential) is None


@pytest.mark.parametrize('elapsed', [30.0, 30.001])
def test_pairing_status_expires_at_the_deadline(
    auth_clock: list[float], elapsed: float
) -> None:
    pairing = PairingStore(ttl_seconds=30)
    started = pairing.create(7)
    assert pairing.status(started['pairing_id']) == {
        'status': 'pending',
        'expires_in': 30,
    }
    auth_clock[0] += elapsed

    assert pairing.status(started['pairing_id']) == {'status': 'expired'}
    assert pairing.owner(started['pairing_id']) is None


def test_starting_a_pairing_prunes_sessions_at_their_deadline(
    auth_clock: list[float],
) -> None:
    pairing = PairingStore(ttl_seconds=30)
    expired = pairing.create(7)
    auth_clock[0] += 30
    current = pairing.create(8)

    assert pairing.owner(expired['pairing_id']) is None
    assert pairing.owner(current['pairing_id']) == 8
    assert pairing.status(current['pairing_id'])['expires_in'] == 30


@pytest.mark.parametrize(
    ('elapsed', 'status'),
    [
        (30.0, 'paired'),
        (89.999, 'paired'),
        (90.0, 'expired'),
        (90.001, 'expired'),
    ],
)
def test_completed_pairing_retains_its_result_for_the_existing_grace_period(
    auth_clock: list[float], elapsed: float, status: str
) -> None:
    pairing = PairingStore(ttl_seconds=30)
    started = pairing.create()
    assert pairing.claim(started['code']) == started['pairing_id']
    pairing.complete(started['pairing_id'], {'id': 'dev'})
    auth_clock[0] += elapsed

    assert pairing.claim(started['code']) is None
    result = pairing.status(started['pairing_id'])
    assert result == (
        {'status': 'paired', 'device': {'id': 'dev'}}
        if status == 'paired'
        else {'status': 'expired'}
    )


@pytest.mark.parametrize('operation', ['claim', 'status'])
def test_pairing_rechecks_time_after_waiting_for_the_lock(
    auth_clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
) -> None:
    pairing = PairingStore(ttl_seconds=30)
    started = pairing.create()
    monkeypatch.setattr(pairing, '_lock', _advancing_lock(auth_clock, 31))

    if operation == 'claim':
        assert pairing.claim(started['code']) is None
    else:
        assert pairing.status(started['pairing_id']) == {'status': 'expired'}


@pytest.mark.parametrize('store_type', [PairingStore, TicketStore])
def test_issued_credentials_get_the_full_ttl_after_waiting_for_the_lock(
    auth_clock: list[float],
    monkeypatch: pytest.MonkeyPatch,
    store_type: type[PairingStore] | type[TicketStore],
) -> None:
    store = store_type(ttl_seconds=30)
    original_lock = store._lock
    monkeypatch.setattr(store, '_lock', _advancing_lock(auth_clock, 10))
    credential, expected = _temporary_credential(store)
    monkeypatch.setattr(store, '_lock', original_lock)
    auth_clock[0] += 29.999

    assert store.claim(credential) == expected


@pytest.mark.parametrize('store_type', [PairingStore, TicketStore])
def test_temporary_credentials_are_single_use_under_concurrent_claims(
    auth_clock: list[float],
    store_type: type[PairingStore] | type[TicketStore],
) -> None:
    store = store_type()
    credential, expected = _temporary_credential(store)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(store.claim, [credential] * 8))

    assert results.count(expected) == 1
    assert results.count(None) == 7


def test_pairing_code_typing_is_forgiving():
    assert normalize_pairing_code('k7qm-2xpd') == 'K7QM2XPD'
    assert normalize_pairing_code('K7QM 2XPO') == 'K7QM2XP0'
    assert not normalize_pairing_code('K7QM')
    assert not normalize_pairing_code(None)


def test_a_cancelled_pairing_cannot_be_claimed():
    pairing = PairingStore()
    started = pairing.create()
    pairing.cancel(started['pairing_id'])
    assert pairing.claim(started['code']) is None


# ── tickets and rate limits ─────────────────────────────────────────────


def test_ws_ticket_is_single_use_and_expires(
    auth_clock: list[float],
) -> None:
    tickets = TicketStore()
    principal = Principal('device', CLIENT, 'abc', 1, 'admin', 'admin')
    ticket = tickets.create(principal)
    assert tickets.claim(ticket) == principal
    assert tickets.claim(ticket) is None

    short = TicketStore(ttl_seconds=0)
    old = short.create(principal)
    assert short.claim(old) is None


def test_issuing_a_ticket_prunes_tickets_at_their_deadline(
    auth_clock: list[float],
) -> None:
    tickets = TicketStore(ttl_seconds=30)
    _temporary_credential(tickets)
    auth_clock[0] += 30
    current, expected = _temporary_credential(tickets)

    assert len(tickets._tickets) == 1
    assert tickets.claim(current) == expected


def test_rate_limiting_kicks_in_and_resets():
    limiter = RateLimiter(limit=3, window=60)
    for _ in range(3):
        assert limiter.retry_after('ip') == 0
        limiter.fail('ip')
    assert limiter.retry_after('ip') > 0
    assert limiter.retry_after('other') == 0
    limiter.reset('ip')
    assert limiter.retry_after('ip') == 0


def test_x_forwarded_for_only_from_a_trusted_proxy():
    scope = {
        'client': ('10.0.0.2', 1234),
        'headers': [(b'x-forwarded-for', b'203.0.113.9, 10.0.0.2')],
    }
    assert client_ip(scope, []) == '10.0.0.2'
    assert client_ip(scope, [ip_network('10.0.0.0/8')]) == '203.0.113.9'
    scope['client'] = ('198.51.100.1', 1)
    assert client_ip(scope, [ip_network('10.0.0.0/8')]) == '198.51.100.1'


# ── signed URLs ─────────────────────────────────────────────────────────


def _signed(store, device_id, path='/api/v1/tracks/t1/stream', **kw):
    url = store.signer.sign_url(
        path,
        [('format', 'opus'), ('bitrate', '160')],
        device_id=device_id,
        **kw,
    )
    parts = urlsplit(url)
    return parts.path, parts.query


def test_signed_url_round_trip(tmp_path):
    store = _store(tmp_path)
    device, _token = store.create_device('Cast', user_id=1)
    path, query = _signed(store, device['id'])

    assert store.signer.verify_signed('GET', path, query) == device['id']
    assert store.signer.verify_signed('HEAD', path, query) == device['id']
    assert store.signer.verify_signed('POST', path, query) is None


@pytest.mark.parametrize(
    'tamper',
    [
        lambda p, q: (p.replace('t1', 't2'), q),
        lambda p, q: (p, q.replace('bitrate=160', 'bitrate=320')),
        lambda p, q: (p, q + '&extra=1'),
        lambda p, q: (p, re.sub(r'sig=[^&]+', 'sig=AAAA', q)),
        lambda p, q: (p, re.sub(r'exp=\d+', 'exp=9999999999', q)),
    ],
)
def test_signature_tampering_fails(tmp_path, tamper):
    store = _store(tmp_path)
    device, _token = store.create_device('Cast', user_id=1)
    path, query = tamper(*_signed(store, device['id']))

    assert store.signer.verify_signed('GET', path, query) is None


def test_an_expired_signed_url_fails(tmp_path):
    store = _store(tmp_path)
    device, _token = store.create_device('Cast', user_id=1)
    path, query = _signed(store, device['id'], ttl=1)
    query = re.sub(r'exp=\d+', f'exp={int(time.time()) - 5}', query)
    assert store.signer.verify_signed('GET', path, query) is None


def test_a_revoked_device_voids_its_signed_urls(tmp_path):
    store = _store(tmp_path)
    device, _token = store.create_device('Cast', user_id=1)
    path, query = _signed(store, device['id'])
    store.revoke_device(device['id'])
    assert store.signer.verify_signed('GET', path, query) is None


def test_the_signing_key_is_private_and_kept(tmp_path):
    store = _store(tmp_path)
    device, _token = store.create_device('Cast', user_id=1)
    path, query = _signed(store, device['id'])

    assert (tmp_path / '.secret').stat().st_mode & 0o077 == 0
    reopened = _store(tmp_path)
    assert reopened.signer.verify_signed('GET', path, query) == device['id']


# ── route classification ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ('method', 'path', 'scope'),
    [
        ('GET', '/', PUBLIC),
        ('GET', '/library/albums', PUBLIC),
        ('GET', '/assets/index.js', PUBLIC),
        ('GET', '/api/server/info', PUBLIC),
        ('POST', '/api/auth/pair', PUBLIC),
        ('POST', '/api/auth/token', PUBLIC),
        ('POST', '/api/auth/pairing', USER),
        ('GET', '/api/auth/devices', USER),
        ('DELETE', '/api/auth/devices/abc', USER),
        ('POST', '/api/auth/revoke-all', ADMIN),
        ('POST', '/api/auth/ws-ticket', CLIENT),
        ('GET', '/api/me', CLIENT),
        ('PUT', '/api/me/password', USER),
        ('PUT', '/api/me/preferences', USER),
        ('GET', '/api/users', ADMIN),
        ('DELETE', '/api/users/3', ADMIN),
        ('GET', '/api/activity', ADMIN),
        ('GET', '/api/activity/now', ADMIN),
        ('POST', '/api/activity/playback', CLIENT),
        ('GET', '/api/playback/sessions', CLIENT),
        ('POST', '/api/playback/transfer', CLIENT),
        ('GET', '/api/settings', ADMIN),
        ('GET', '/api/fs/dirs', ADMIN),
        ('POST', '/api/cookies', ADMIN),
        ('POST', '/api/cookies/check', ADMIN),
        ('POST', '/api/proxy/test', ADMIN),
        ('DELETE', '/delete', USER),
        ('DELETE', '/delete/batch', USER),
        ('DELETE', '/api/queue', USER),
        ('DELETE', '/api/queue/item', USER),
        ('POST', '/api/likes/clear', USER),
        ('POST', '/api/download/csv', USER),
        ('POST', '/api/playlist/m3u', USER),
        ('POST', '/api/playlists/incomplete/download-missing', USER),
        ('DELETE', '/api/playlists/batches/abc', USER),
        ('DELETE', '/api/library/playlist', USER),
        ('POST', '/api/library/playlists', USER),
        ('POST', '/api/library/archive', USER),
        ('DELETE', '/api/discover/listens', USER),
        ('GET', '/openapi.json', ADMIN),
        ('GET', '/tracks', CLIENT),
        ('GET', '/downloads/Artist - Song.mp3', CLIENT),
        ('GET', '/media/slskd/x.flac', CLIENT),
        ('POST', '/api/download/url', CLIENT),
        ('GET', '/api/discover/chart', CLIENT),
        ('POST', '/api/discover/collections/deezer', CLIENT),
        ('POST', '/api/discover/collections/spotify', CLIENT),
        ('POST', '/api/discover/collections/other', ADMIN),
        ('GET', '/api/finder/search', CLIENT),
        ('GET', '/api/finder/albums/track_counts', CLIENT),
        ('GET', '/api/finder/artist/songs', CLIENT),
        ('GET', '/api/similar/tracks', CLIENT),
        ('GET', '/api/stream', CLIENT),
        ('GET', '/api/stream/file', CLIENT),
        ('POST', '/api/stream/prefetch', CLIENT),
        ('POST', '/api/finder/search', ADMIN),
        ('PUT', '/api/likes', CLIENT),
        ('PUT', '/api/podcasts/episodes/12/playback', CLIENT),
        ('DELETE', '/api/podcasts/episodes/12', USER),
        ('POST', '/api/podcasts/subscribe', USER),
        ('PATCH', '/api/podcasts/shows/3', USER),
        ('DELETE', '/api/podcasts/shows/3', USER),
        ('POST', '/api/monitor/playlists', USER),
        ('PATCH', '/api/monitor/playlists/3', USER),
        ('DELETE', '/api/monitor/playlists/3', USER),
        ('POST', '/api/monitor/playlists/3/check', USER),
        ('GET', '/api/monitor/stats', USER),
        ('GET', '/api/monitor/progress', USER),
        ('GET', '/api/monitor/provenance', USER),
        ('GET', '/api/monitor/playlists/3/tracks', USER),
        ('GET', '/api/monitor/artist-suggestions', USER),
        ('GET', '/api/monitor/artist-suggestions/resolve', USER),
        ('GET', '/api/monitor/wanted', USER),
        ('GET', '/api/monitor/wanted/job', USER),
        ('POST', '/api/monitor/wanted/check-all', USER),
        ('POST', '/api/monitor/wanted/download-all', USER),
        ('POST', '/api/monitor/wanted/stop', USER),
        ('GET', '/api/library/summary', CLIENT),
        ('GET', '/api/library/albums', CLIENT),
        ('GET', '/api/library/albums/complete', CLIENT),
        ('POST', '/api/library/albums/complete', ADMIN),
        ('GET', '/api/library/artists', CLIENT),
        ('POST', '/api/library/lookup', CLIENT),
        ('GET', '/api/library/saved-links', USER),
        ('PUT', '/api/library/saved-links', USER),
        ('DELETE', '/api/library/saved-links', USER),
        ('GET', '/api/stats', USER),
        ('GET', '/api/stats/year', USER),
        ('POST', '/api/stats/listens', USER),
        ('DELETE', '/api/stats/listens', USER),
        ('POST', '/api/stats', ADMIN),
        ('GET', '/api/stats/listens', ADMIN),
        ('POST', '/api/stats/year', ADMIN),
        ('DELETE', '/api/stats/year', ADMIN),
        ('GET', '/api/stats/year/2026', ADMIN),
        ('GET', '/api/library/usage', ADMIN),
        ('GET', '/api/library/usage/scan', ADMIN),
        ('POST', '/api/doctor/duplicates/merge', ADMIN),
        ('POST', '/api/doctor/duplicates/merge-many', ADMIN),
        ('POST', '/api/doctor/albums/scan', ADMIN),
        ('POST', '/api/doctor/albums/download', ADMIN),
        ('POST', '/api/doctor/albums/ignore', ADMIN),
        ('POST', '/api/doctor/albums/ignore/reset', ADMIN),
        ('GET', '/api/v1/library', CLIENT),
        ('GET', '/api/something-new', ADMIN),
    ],
)
def test_classify(method, path, scope):
    assert classify(method, path) == scope


def test_scopes_are_ranked():
    assert allows(ADMIN, USER)
    assert allows(USER, CLIENT)
    assert not allows(USER, ADMIN)
    assert not allows(CLIENT, USER)
    assert allows(CLIENT, PUBLIC)


@pytest.fixture
def app(tmp_path, monkeypatch):
    web = tmp_path / 'web'
    web.mkdir()
    (web / 'index.html').write_text('<html>Downtify</html>')
    monkeypatch.setattr(core_paths, 'DOWNLOAD_DIR', tmp_path / 'downloads')
    monkeypatch.setattr(core_paths, 'DATABASE_DIR', tmp_path / 'data')
    monkeypatch.setattr(core_paths, 'WEB_GUI_LOCATION', str(web))
    # build_app sets these on the shared state; put them back afterwards.
    for name in ('auth', 'activity', 'identity', 'downloader', 'settings'):
        monkeypatch.setattr(
            app_state.state, name, getattr(app_state.state, name)
        )
    return web_app.build_app()


def _all_routes(app: FastAPI):
    # FastAPI keeps an included router's routes on the router itself.
    yield from app.routes
    for api_router in routers.API_ROUTERS:
        yield from api_router.routes
    yield from auth_routes.router.routes
    yield from account_routes.router.routes
    yield from mobile_routes.router.routes
    yield from trash_routes.router.routes
    yield from download_policy_routes.router.routes
    yield from wanted_routes.router.routes
    yield from notification_routes.router.routes


def _templates(app: FastAPI):
    for route in _all_routes(app):
        if isinstance(route, (APIRoute, Route)):
            for method in route.methods or ():
                yield method, route.path
        elif isinstance(route, APIWebSocketRoute):
            yield 'GET', route.path
        elif isinstance(route, Mount) and route.path:
            yield 'GET', route.path + '/x'


def test_every_route_is_classified_on_purpose(app):
    unlisted = []
    for method, template in _templates(app):
        # Fill path parameters with a plausible value.
        path = re.sub(r'\{[^}]+\}', '1', template)
        if method == 'HEAD' or classify(method, path) == PUBLIC:
            continue
        if rule_for(method, path) is None:
            unlisted.append(f'{method} {template}')
    assert unlisted == [], (
        'Add these routes to downtify.auth.core.RULES (admin if unsure): '
        + ', '.join(unlisted)
    )


# ── the middleware, end to end ──────────────────────────────────────────


@pytest.fixture
def client(app):
    # No `with`: the lifespan (monitor loops, update check) stays off.
    return TestClient(app, base_url='http://testserver')


def _sign_in(client, username='admin', password='downtify'):
    return client.post(
        '/api/auth/login', json={'username': username, 'password': password}
    )


def test_a_new_install_requires_sign_in(client):
    assert client.get('/api/queue').status_code == 401
    assert client.get('/api/server/info').status_code == 200
    assert client.get('/').status_code == 200  # the sign-in page loads
    assert client.get('/downloads/x.mp3').status_code == 401
    status = client.get('/api/auth/status').json()
    assert status['signed_in'] is False
    assert status['notice'] is None  # nothing to announce on a new install


def test_a_revoked_token_is_rejected(client):
    store = app_state.state.auth
    device, token = store.create_device('Pixel', user_id=1)
    headers = {'Authorization': f'Bearer {token}'}
    assert client.get('/api/queue', headers=headers).status_code == 200
    store.revoke_device(device['id'])
    assert client.get('/api/queue', headers=headers).status_code == 401


def test_a_device_is_a_client_not_an_admin(client):
    store = app_state.state.auth
    _device, token = store.create_device('Pixel', user_id=1)
    headers = {'Authorization': f'Bearer {token}'}

    assert client.get('/api/queue', headers=headers).status_code == 200
    assert client.get('/api/settings', headers=headers).status_code == 403
    assert client.get('/api/auth/devices', headers=headers).status_code == 403
    me = client.get('/api/me', headers=headers).json()
    assert me['user']['username'] == 'admin'


def test_login_with_the_default_admin(client):
    wrong = _sign_in(client, password='nope nope')
    assert wrong.status_code == 401
    unknown = _sign_in(client, username='nobody')
    assert unknown.status_code == 401
    ok = _sign_in(client)
    assert ok.status_code == 200
    assert ok.json()['user']['default_password'] is True
    cookie = ok.cookies.get(SESSION_COOKIE) or client.cookies.get(
        SESSION_COOKIE
    )
    assert cookie
    assert 'httponly' in ok.headers['set-cookie'].lower()
    assert 'samesite=lax' in ok.headers['set-cookie'].lower()
    assert client.get('/api/settings').status_code == 200
    status = client.get('/api/auth/status').json()
    assert status['via'] == 'session'
    assert status['user']['role'] == 'admin'
    client.post('/api/auth/logout')
    client.cookies.clear()
    assert client.get('/api/settings').status_code == 401


def test_oidc_callback_creates_a_local_session(client, monkeypatch):
    issuer = 'https://id.example.test'
    client_id = 'downtify'
    key = RSAKey.generate_key(2048)
    jwks = {'keys': [key.as_dict(private=False)]}
    transaction = {}

    def provider_response(request):
        if request.url.path == '/.well-known/openid-configuration':
            return httpx.Response(
                200,
                json={
                    'issuer': issuer,
                    'authorization_endpoint': issuer + '/authorize',
                    'token_endpoint': issuer + '/token',
                    'jwks_uri': issuer + '/jwks',
                },
            )
        if request.url.path == '/jwks':
            return httpx.Response(200, json=jwks)
        if request.url.path == '/token':
            form = parse_qs(request.content.decode())
            assert request.headers['authorization'].startswith('Basic ')
            assert form['grant_type'] == ['authorization_code']
            verifier = form['code_verifier'][0]
            challenge = (
                base64
                .urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .rstrip(b'=')
                .decode()
            )
            assert challenge == transaction['challenge']
            now = int(time.time())
            id_token = jwt.encode(
                {'alg': 'RS256'},
                {
                    'iss': issuer,
                    'sub': 'oidc-subject',
                    'aud': client_id,
                    'exp': now + 300,
                    'iat': now,
                    'nonce': transaction['nonce'],
                    'preferred_username': 'maria',
                    'groups': ['downtify-admins'],
                },
                key,
            )
            return httpx.Response(200, json={'id_token': id_token})
        return httpx.Response(404)

    config = OIDCConfig(
        issuer=issuer,
        client_id=client_id,
        client_secret='client-secret',
        redirect_uri='http://testserver/api/auth/oidc/callback',
        admin_groups=('downtify-admins',),
    )
    provider = OIDCProvider(
        config, transport=httpx.MockTransport(provider_response)
    )
    monkeypatch.setattr(app_state.state, 'oidc', provider)

    started = client.get('/api/auth/oidc', follow_redirects=False)
    assert started.status_code == 303
    authorization = parse_qs(urlsplit(started.headers['location']).query)
    transaction['challenge'] = authorization['code_challenge'][0]
    transaction['nonce'] = authorization['nonce'][0]
    state = authorization['state'][0]

    callback = client.get(
        '/api/auth/oidc/callback',
        params={'code': 'authorization-code', 'state': state},
        follow_redirects=False,
    )

    assert callback.status_code == 303
    assert callback.headers['location'] == '/'
    assert SESSION_COOKIE in callback.headers['set-cookie']
    status = client.get('/api/auth/status').json()
    assert status['signed_in'] is True
    assert status['user']['username'] == 'maria'
    assert status['user']['role'] == 'admin'
    assert status['via'] == 'session'


def test_disabling_local_login_keeps_pairing_available(client, monkeypatch):
    monkeypatch.setattr(app_state.state, 'local_login_enabled', False)

    assert _sign_in(client).status_code == 409
    assert _sign_in_app(client).status_code == 409
    assert (
        client.post('/api/auth/pair', json={'code': 'invalid'}).status_code
        == 410
    )
    status = client.get('/api/auth/status').json()
    assert status['local_login_enabled'] is False
    info = client.get('/api/server/info').json()
    assert info['capabilities']['password_sign_in'] is False


def test_usernames_are_case_insensitive_at_sign_in(client):
    assert _sign_in(client, username='ADMIN').status_code == 200


def test_video_links_are_private_and_persist_across_devices(
    client, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        app_state, 'library_context', lambda: LibraryContext(tmp_path)
    )
    (tmp_path / 'song.mp3').write_bytes(b'test')
    users = app_state.state.auth.users
    maria = users.create('maria', PASSWORD)['id']
    path = '/api/music-video/link'
    song = {'file': 'song.mp3'}
    url = 'https://media.example:8443/a%20clip.MP4'
    assert client.get(path, params=song).status_code == 401
    assert client.post(path, json={**song, 'url': url}).status_code == 401

    assert _sign_in(client, 'maria', PASSWORD).status_code == 200
    assert client.get(path, params=song).json() == {'url': ''}
    saved = client.post(path, json={**song, 'url': f'  {url}  '})
    assert saved.json() == {'url': url}
    assert saved.headers['cache-control'] == 'private, no-store'
    for invalid in (song, {**song, 'url': url + '?key=private'}):
        assert client.post(path, json=invalid).status_code == 400

    other = TestClient(client.app, base_url='http://testserver')
    token = _sign_in_app(other).json()['token']
    device = {'Authorization': f'Bearer {token}'}
    same_owner = other.get(path, params=song, headers=device)
    assert same_owner.json() == {'url': url}
    assert same_owner.headers['cache-control'] == 'private, no-store'
    assert _sign_in(other).status_code == 200
    forged = {**song, 'user_id': maria}
    assert other.get(path, params=forged).json() == {'url': ''}
    own_url = 'https://media.example/admin.webm'
    assert other.post(path, json={**forged, 'url': own_url}).json() == {
        'url': own_url
    }
    assert client.get(path, params=song).json() == {'url': url}
    assert other.post(path, json={**song, 'url': ''}).json() == {'url': ''}
    assert other.get(path, params=song).json() == {'url': ''}
    users.delete(maria)
    assert not video_links.read(users, maria, 'song.mp3')


def test_video_link_requires_a_personal_account(client, monkeypatch):
    monkeypatch.setattr(app_state.state.auth, 'auth_disabled', True)
    path = '/api/music-video/link'
    assert client.get(path, params={'file': 'song.mp3'}).status_code == 403
    assert (
        client.post(path, json={'file': 'song.mp3', 'url': ''}).status_code
        == 403
    )


def test_video_link_requires_a_visible_song(client, tmp_path, monkeypatch):
    monkeypatch.setattr(
        app_state, 'library_context', lambda: LibraryContext(tmp_path)
    )
    (tmp_path / 'song.mp3').write_bytes(b'test')
    app_state.state.auth.users.create('maria', PASSWORD)
    assert _sign_in(client, 'maria', PASSWORD).status_code == 200
    path = '/api/music-video/link'
    payload = {'file': 'song.mp3', 'url': 'https://media.example/movie.mov'}
    assert client.post(path, json=payload).status_code == 200
    monkeypatch.setattr(access, 'allowed_entry_keys', lambda request: set())
    monkeypatch.setattr(access, 'listing_for_request', lambda ctx: [])
    for file in ('song.mp3', 'missing.mp3', './song.mp3', '../song.mp3'):
        assert client.get(path, params={'file': file}).status_code == 404
        assert (
            client.post(path, json={'file': file, 'url': ''}).status_code
            == 404
        )
    monkeypatch.setattr(access, 'allowed_entry_keys', lambda request: None)
    assert client.get(path, params={'file': 'song.mp3'}).json() == {
        'url': payload['url']
    }


def test_video_link_library_stream_is_seekable_and_not_cached(
    client, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        app_state, 'library_context', lambda: LibraryContext(tmp_path)
    )
    (tmp_path / 'song.mp3').write_bytes(b'test')
    (tmp_path / 'video.webm').write_bytes(b'fixture')
    monkeypatch.setattr(
        app_state.state,
        'music_videos',
        SimpleNamespace(get=lambda file: 'video.webm'),
    )
    assert _sign_in(client).status_code == 200
    response = client.get(
        '/api/music-video/file',
        params={'file': 'song.mp3'},
        headers={'Range': 'bytes=2-4'},
    )
    assert response.status_code == 206
    assert response.content == b'xtu'
    assert response.headers['cache-control'] == 'private, no-store'


@pytest.mark.parametrize(
    'url',
    [
        None,
        {},
        7,
        'http://media.example/a.m4v',
        'file:///a.mp4',
        'https:///a.mp4',
        'https://user:pass@media.example/a.mp4',
        'https://@media.example/a.mp4',
        'https://media.example/a.mp4#',
        'https://media.example/a.mp4?token=sensitive',
        'https://youtu.be/link.mp4',
        'https://www.youtube.com/watch.mp4',
        'https://media.example/not-a-video',
        'https://media.example:99999/a.mp4',
        'https://media.example/a\nb.mp4',
        'https://[::1]example/a.mp4',
        'https://media.example/\ud800.mp4',
        'https://media.example/' + 'x' * 2048 + '.mp4',
    ],
)
def test_video_link_rejects_invalid_or_temporary_sources(url):
    with pytest.raises(UserError):
        video_links.clean_url(url)


def test_a_normal_user_is_not_an_admin(client):
    app_state.state.auth.users.create('maria', PASSWORD)
    assert _sign_in(client, 'maria', PASSWORD).status_code == 200

    assert client.get('/api/queue').status_code == 200
    # Allowed (the like store isn't open without the lifespan).
    assert client.put(
        '/api/likes', json={'file': 'x.mp3', 'liked': False}
    ).status_code not in {401, 403}
    refused = client.get('/api/settings')
    assert refused.status_code == 403
    assert refused.json()['detail'] == 'This needs an admin'
    assert client.post('/api/proxy/test').status_code == 403
    assert client.get('/api/users').status_code == 403
    assert client.get('/api/activity').status_code == 403
    # Their own deletes are allowed (missing files just report so).
    missing = client.delete('/delete', params={'file': 'x'})
    assert missing.status_code == 200
    assert missing.json()['deleted'] is False
    assert client.get('/api/auth/devices').status_code == 200
    assert client.get('/api/me').json()['user']['role'] == 'user'


def test_a_normal_user_can_open_the_wanted_list(client):
    app_state.state.auth.users.create('maria', PASSWORD)
    assert _sign_in(client, 'maria', PASSWORD).status_code == 200

    # Not admin-only: past the auth middleware (the monitor store isn't
    # open without the lifespan, so the route itself may still refuse).
    assert client.get('/api/monitor/wanted').status_code not in {401, 403}


def test_a_cross_site_request_with_the_session_is_refused(client):
    _sign_in(client)

    evil = client.put(
        '/api/likes',
        json={'file': 'x.mp3', 'liked': False},
        headers={'Origin': 'https://evil.example'},
    )
    assert evil.status_code == 403
    same = client.get('/api/queue', headers={'Origin': 'https://evil.example'})
    assert same.status_code == 200  # reads aren't refused


def test_login_is_rate_limited(client, monkeypatch):
    monkeypatch.setattr(app_state.state, 'login_limiter', RateLimiter(limit=3))
    for _ in range(3):
        assert _sign_in(client, password='x').status_code == 401
    blocked = _sign_in(client)
    assert blocked.status_code == 429
    assert int(blocked.headers['retry-after']) > 0


def test_retired_pairing_cannot_create_devices(client):
    assert client.get('/api/server/info').json()['capabilities']['pairing'] is False
    assert client.post('/api/auth/pair', json={'code': '0000-0000'}).status_code == 410
    assert _sign_in(client).status_code == 200
    assert client.post('/api/auth/pairing').status_code == 410
    assert client.get('/api/auth/pairing/old').status_code == 410
    assert client.delete('/api/auth/pairing/old').status_code == 410
    assert app_state.state.auth.list_devices() == []


def test_existing_account_can_link_email_once(client):
    app_state.state.auth.users.create('maria', PASSWORD)
    data = {'username': 'maria', 'password': 'wrong', 'link_email': 'Maria@example.com'}
    assert client.post('/api/auth/login', json=data).status_code == 401
    assert _sign_in_app(client, 'maria@example.com').status_code == 401
    data['password'] = PASSWORD
    assert client.post('/api/auth/login', json=data).status_code == 200
    client.cookies.clear()
    data['link_email'] = 'new@example.com'
    assert client.post('/api/auth/login', json=data).status_code == 422
    assert _sign_in_app(client, 'new@example.com').status_code == 401
    signed_in = _sign_in_app(client, 'maria@example.com')
    assert signed_in.status_code == 200
    body = signed_in.json()
    assert body['user']['username'] == 'maria'
    assert body['server']['server_id'] == app_state.state.identity.server_id
    status = client.get('/api/auth/status', headers={'Authorization': 'Bearer ' + body['token']}).json()
    assert status['via'] == 'device'
    assert status['user']['username'] == 'maria'


def _sign_in_app(client, username='maria', password=PASSWORD):
    return client.post(
        '/api/auth/token',
        json={
            'username': username,
            'password': password,
            'device_name': 'Pixel 8',
            'platform': 'android',
        },
    )


def test_an_app_signs_in_with_a_password(client):
    app_state.state.auth.users.create('maria', PASSWORD)

    signed_in = _sign_in_app(client, username='MARIA')
    assert signed_in.status_code == 200
    # A token, not a browser session.
    assert 'set-cookie' not in signed_in.headers
    body = signed_in.json()
    assert body['token'].startswith('dtfy_')
    assert body['device']['name'] == 'Pixel 8'
    assert body['server']['server_id'] == app_state.state.identity.server_id
    assert body['user'] == {'username': 'maria', 'role': 'user'}
    headers = {'Authorization': f'Bearer {body["token"]}'}
    status = client.get('/api/auth/status', headers=headers).json()
    assert status['via'] == 'device'
    assert status['user']['username'] == 'maria'
    assert client.get('/api/settings', headers=headers).status_code == 403
    # Listed with Maria's paired apps, like a paired one.
    _sign_in(client, 'maria', PASSWORD)
    devices = client.get('/api/auth/devices').json()
    assert [(d['name'], d['platform']) for d in devices] == [
        ('Pixel 8', 'android')
    ]


def test_an_app_sign_in_with_a_wrong_password_fails(client):
    app_state.state.auth.users.create('maria', PASSWORD)

    wrong = _sign_in_app(client, password='nope nope')
    assert wrong.status_code == 401
    assert wrong.json()['detail'] == 'Wrong username or password'
    assert _sign_in_app(client, username='nobody').status_code == 401
    assert app_state.state.auth.list_devices() == []


def test_app_and_browser_sign_in_share_the_rate_limit(client, monkeypatch):
    monkeypatch.setattr(app_state.state, 'login_limiter', RateLimiter(limit=3))
    app_state.state.auth.users.create('maria', PASSWORD)
    assert _sign_in_app(client, password='x').status_code == 401
    assert _sign_in(client, password='x').status_code == 401
    assert _sign_in_app(client, password='x').status_code == 401

    for blocked in (_sign_in_app(client), _sign_in(client)):
        assert blocked.status_code == 429
        assert int(blocked.headers['retry-after']) > 0


def test_users_manage_only_their_own_devices(client):
    store = app_state.state.auth
    store.users.create('maria', PASSWORD)
    admin_device, _t = store.create_device('Admin phone', user_id=1)
    _sign_in(client, 'maria', PASSWORD)

    assert client.get('/api/auth/devices').json() == []
    gone = client.delete(f'/api/auth/devices/{admin_device["id"]}')
    assert gone.status_code == 404
    assert store.device_active(admin_device['id'])


def test_signed_url_through_the_middleware(client):
    store = app_state.state.auth
    device, _token = store.create_device('Cast', user_id=1)
    url = store.signer.sign_url('/api/queue', device_id=device['id'])

    assert client.get(url).status_code == 200
    tampered = url.replace('kid=', 'kid=x')
    assert client.get(tampered).status_code == 401


def test_websocket_needs_credentials(client):
    store = app_state.state.auth
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect('/api/ws?client_id=a'),
    ):
        pass
    device, token = store.create_device('Pixel', user_id=1)
    with client.websocket_connect(
        '/api/ws?client_id=b', headers={'Authorization': f'Bearer {token}'}
    ):
        pass
    ticket = app_state.state.ws_tickets.create(
        Principal('device', CLIENT, device['id'], 1, 'admin', 'admin')
    )
    with client.websocket_connect(f'/api/ws?client_id=c&ticket={ticket}'):
        pass


def test_websocket_rejects_a_ticket_at_its_deadline(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    auth_clock: list[float],
) -> None:
    monkeypatch.setattr(app_state.state, 'ws_tickets', TicketStore())
    _device, token = app_state.state.auth.create_device('Phone', user_id=1)
    response = client.post(
        '/api/auth/ws-ticket', headers={'Authorization': f'Bearer {token}'}
    )
    assert response.status_code == 200
    ticket = response.json()['ticket']
    auth_clock[0] += 60

    with (
        pytest.raises(WebSocketDisconnect) as denied,
        client.websocket_connect(f'/api/ws?client_id=expired&ticket={ticket}'),
    ):
        pass
    assert denied.value.code == 4401
    assert app_state.state.ws_tickets.claim(ticket) is None


def test_server_info_is_public_and_says_little(client):
    info = client.get('/api/server/info').json()
    assert info['display_product'] == 'Simply Sound'
    assert set(info) == {
        'server_id',
        'name',
        'product',
        'display_product',
        'version',
        'api_version',
        'require_sign_in',
        'capabilities',
        'library_only',
    }
    assert info['api_version'] == 1
    assert info['require_sign_in'] is True
    assert info['capabilities']['password_sign_in'] is True
    assert info['capabilities']['playlist_editing'] is True
    assert info['capabilities']['playlist_delete'] is True


def test_renaming_the_server(client):
    _sign_in(client)
    renamed = client.patch('/api/server', json={'name': '  Living   room '})
    assert renamed.json()['name'] == 'Living room'
    assert client.patch('/api/server', json={'name': '   '}).status_code == 400
    assert ServerIdentity(core_paths.DATABASE_DIR).name == 'Living room'


def test_server_id_is_stable(tmp_path):
    first = ServerIdentity(tmp_path)
    assert ServerIdentity(tmp_path).server_id == first.server_id
    assert len(first.server_id) == 32


def test_auth_routes_are_served(client):
    assert client.get('/api/auth/status').status_code == 200
    assert client.post('/api/auth/pair', json={}).status_code == 410


@pytest.mark.parametrize(
    ('method', 'path', 'scope'),
    [
        ('POST', '/api/podcasts/resolve', CLIENT),
        ('POST', '/api/podcasts/episodes/3/download', CLIENT),
        ('POST', '/api/podcasts/subscribe', USER),
        ('POST', '/api/artists/art/bulk', CLIENT),
        ('POST', '/api/artists/profile/ensure', CLIENT),
        ('POST', '/api/artists/art/upload', ADMIN),
        ('PUT', '/api/artists/profile/bio', ADMIN),
        ('DELETE', '/api/queue/item', USER),
        ('GET', '/api/queue', CLIENT),
    ],
)
def test_client_exceptions_win_over_admin_blocks(method, path, scope):
    assert classify(method, path) == scope


def test_session_cookie_survives_malformed_sibling_cookie() -> None:
    scope = {
        'headers': [
            (
                b'cookie',
                b'analytics[id]=123; downtify_session="valid_session_token"',
            )
        ]
    }
    assert auth.session_cookie(scope) == 'valid_session_token'


def test_admin_creates_user_with_sign_in_and_recovery_email(client, reset_mail):
    assert _sign_in(client).status_code == 200
    payload = dict(username='radio', email=' Radio@Example.COM ', password=PASSWORD)
    created = client.post('/api/users', json=payload)
    assert created.status_code == 200
    assert 'email' not in created.json()
    client.cookies.clear()
    signed_in = _sign_in_app(client, 'RADIO@example.com').json()['user']
    assert signed_in['username'] == created.json()['username'] == 'radio'
    assert 'email' not in signed_in
    assert _sign_in(client, 'radio@example.com', PASSWORD).status_code == 200
    assert client.post('/api/users', json=payload).status_code == 403
    client.cookies.clear()
    reset = client.post(RESET + 'request', json={'email': 'radio@example.com'})
    assert reset.status_code == 202
    assert len(reset_mail) == 1
    assert reset_mail[0][0] == 'radio@example.com'


@pytest.fixture
def signup_mail(client, monkeypatch):
    from downtify.auth import recovery

    monkeypatch.setenv('SIMPLY_RESET_FROM', 'accounts@example.com')
    monkeypatch.setenv('SIMPLY_RESEND_API_KEY', 'test')
    monkeypatch.delenv('SIMPLY_RESEND_KEY_FILE', raising=False)
    monkeypatch.setattr(auth_routes, '_signup_send', RateLimiter())
    monkeypatch.setattr(auth_routes, '_signup_limit', RateLimiter(limit=25))
    monkeypatch.setattr(recovery, 'signup_codes', recovery.EmailCodes())
    sent = []

    def send(url, *, headers, json, timeout):
        assert url == 'https://api.resend.com/emails'
        assert headers['Authorization'] == 'Bearer test'
        assert 'Verify your email' in json['subject']
        assert 'password' not in json['text'] and PASSWORD not in json['html']
        code = re.search(r'\b[0-9]{6}\b', json['text'])[0]
        assert code in json['html']
        sent.append((json['to'][0], code))
        return httpx.Response(200, request=httpx.Request('POST', url))

    monkeypatch.setattr(recovery, 'httpx', SimpleNamespace(post=send, HTTPError=httpx.HTTPError))
    return sent


SIGNUP = '/api/auth/signup'


def _with_code(client, sent, payload):
    identity = {k: payload[k] for k in ('username', 'email')}
    result = client.post(SIGNUP + '/code', json=identity)
    assert result.status_code == 202 and result.json() == {'accepted': True}
    assert sent[-1][0] == payload['email'].strip().lower()
    return dict(payload, code=sent[-1][1])


def test_signup_proof_is_required_and_bound_to_the_applicant(client, signup_mail, monkeypatch):
    from downtify.auth import access, recovery

    monkeypatch.setattr(recovery.secrets, 'randbelow', lambda _: 123)
    data = dict(username='radio', email='Radio@example.com ', password=PASSWORD, email_verified=True)
    assert client.post(SIGNUP, json=data).status_code == 422
    payload = _with_code(client, signup_mail, data)
    assert payload['code'] == '000123'
    for override in ({'code': 123}, {'code': 'abcdef'}, {'email': 'other@example.com'}, {'username': 'someone'}):
        assert client.post(SIGNUP, json={**payload, **override}).status_code == 400
    users = app_state.state.auth.users
    assert access.pending(users) == [] and users.by_username('radio') is None
    assert access.username_available(users, 'radio')
    assert client.post(SIGNUP, json=dict(payload, password='short')).status_code == 422
    assert client.post(SIGNUP, json=payload).json() == {'pending': True}
    assert client.post(SIGNUP, json=payload).status_code == 400
    assert access.pending(users)[0]['email_verified'] is True


def test_signup_limits_expiry_resend_and_failed_delivery(client, signup_mail, monkeypatch):
    from downtify.auth import recovery

    now = 1000
    monkeypatch.setattr(recovery, 'time', SimpleNamespace(monotonic=lambda: now))
    sequence = iter([12, 34, 56, 78])
    monkeypatch.setattr(recovery.secrets, 'randbelow', lambda _: next(sequence))
    data = dict(username='radio', email='radio@example.com', password=PASSWORD)
    first = _with_code(client, signup_mail, data)
    assert client.post(SIGNUP + '/code', json=data).status_code == 429
    now += 60
    second = _with_code(client, signup_mail, data)
    for _ in range(5):
        assert client.post(SIGNUP, json=first).status_code == 400
    assert client.post(SIGNUP, json=second).status_code == 400
    now += 60
    third = _with_code(client, signup_mail, data)
    now += 600
    assert client.post(SIGNUP, json=third).status_code == 400
    assert client.post(SIGNUP + '/code', json=data).status_code == 429
    now += 3600
    monkeypatch.setattr(recovery, 'deliver', lambda *a, **kw: False)
    assert client.post(SIGNUP + '/code', json=data).status_code == 503
    assert client.post(SIGNUP, json=dict(data, code='000078')).status_code == 400
    monkeypatch.delenv('SIMPLY_RESEND_API_KEY')
    assert client.post(SIGNUP + '/code', json=data).status_code == 503
    monkeypatch.setenv('SIMPLY_ACCOUNT_REQUESTS', 'false')
    assert client.post(SIGNUP + '/code', json=data).status_code == 403
    assert client.post(SIGNUP, json=third).status_code == 403


def test_signup_codes_are_single_use_across_threads_and_separate_from_resets(client, signup_mail, monkeypatch):
    from downtify.auth import recovery

    monkeypatch.setattr(recovery, 'codes', recovery.Recovery())
    data = dict(username='radio', email='radio@example.com', password=PASSWORD)
    payload = _with_code(client, signup_mail, data)
    args = (data['email'], ('radio',), payload['code'])
    assert not recovery.codes.consume(*args)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: recovery.signup_codes.consume(*args), range(8)))
    assert sum(results) == 1


def test_legacy_pending_request_can_be_declined_but_not_approved(client):
    from downtify.auth import access

    users = app_state.state.auth.users
    with users.db.connect() as conn:
        conn.execute(
            'INSERT INTO sound_requests (id, username, name_key, email, password_hash, requested) '
            'VALUES (?,?,?,?,?,?)',
            ('old', 'radio', 'radio', 'radio@example.com', 'unused', int(time.time())),
        )
    _sign_in(client)
    assert client.post('/api/users/requests/old/approve', json={}).status_code == 409
    assert access.pending(users)[0]['email_verified'] is False
    assert users.by_username('radio') is None
    assert client.post('/api/users/requests/old/decline', json={}).status_code == 200


def test_rejected_admin_email_does_not_create_user(client, monkeypatch, signup_mail):
    monkeypatch.setattr(auth_routes, '_signup_limit', RateLimiter())
    pending = dict(username='pending', password=PASSWORD, email='wait@example.com')
    assert client.post(SIGNUP, json=_with_code(client, signup_mail, pending)).status_code == 202
    assert _sign_in(client).status_code == 200
    taken = dict(username='taken', password=PASSWORD, email='used@example.com')
    assert client.post('/api/users', json=taken).status_code == 200
    payload = dict(username='retry', password=PASSWORD)
    for email in ('bad', ['bad@example.com'], 'USED@example.com', ' Wait@example.com '):
        result = client.post('/api/users', json=dict(payload, email=email))
        assert result.status_code == 400
        assert 'email' in result.json()['detail']
        assert app_state.state.auth.users.by_username('retry') is None
    assert client.post('/api/users', json=dict(payload, email=' ')).status_code == 200
    client.cookies.clear()
    assert _sign_in_app(client, 'retry').status_code == 200


def test_signup_name_check_respects_accounts_requests_and_expiry(client, monkeypatch, signup_mail):
    monkeypatch.setattr(auth_routes, '_username_limit', RateLimiter())
    monkeypatch.setattr(auth_routes, '_signup_limit', RateLimiter(limit=1))
    url = '/api/auth/signup/username'

    def check(name):
        return client.post(url, json={'username': name})

    assert check('AdMiN').json() == {'available': False}
    assert check('a').status_code == 422
    assert check('someone@example.com').status_code == 422
    assert check('My.Name-34').json() == {'available': True}
    payload = dict(username='my.name-34', email='radio@example.com', password=PASSWORD)
    assert client.post(SIGNUP, json=_with_code(client, signup_mail, payload)).status_code == 202
    assert check(' MY.name-34 ').json() == {'available': False}
    with app_state.state.auth.users.db.connect() as conn:
        conn.execute('UPDATE sound_requests SET requested=0')
    assert check('my.name-34').json() == {'available': True}
    monkeypatch.setenv('SIMPLY_ACCOUNT_REQUESTS', 'false')
    assert check('admin').status_code == 403


def test_username_checks_are_limited_separately(client, monkeypatch, signup_mail):
    monkeypatch.setattr(auth_routes, '_username_limit', RateLimiter(limit=1))
    monkeypatch.setattr(auth_routes, '_signup_limit', RateLimiter(limit=1))
    url = '/api/auth/signup/username'
    payload = {'username': 'available'}
    assert client.post(url, json=payload).json() == {'available': True}
    assert client.post(url, json=payload).status_code == 429
    payload.update(email='available@example.com', password=PASSWORD)
    assert client.post(SIGNUP, json=_with_code(client, signup_mail, payload)).status_code == 202


def test_sound_signup_requires_approval(client, monkeypatch, signup_mail):
    monkeypatch.setattr(auth_routes, '_signup_limit', RateLimiter())
    assert client.get('/api/server/info').json()['capabilities'][
        'account_requests'
    ]
    payload = dict(
        username='radio',
        email='radio@example.com',
        password=PASSWORD,
        role='admin',
    )
    assert client.post(SIGNUP, json=_with_code(client, signup_mail, payload)).status_code == 202
    assert client.get('/api/users/requests').status_code == 401
    for response in (
        _sign_in_app(client, 'RADIO'),
        _sign_in_app(client, 'radio@example.com'),
        _sign_in(client, 'radio', PASSWORD),
        _sign_in(client, 'RADIO@example.com', PASSWORD),
    ):
        assert response.status_code == 403
        assert response.json() == {'detail': 'pending_approval'}
        assert 'set-cookie' not in response.headers
    assert not client.get('/api/auth/status').json()['signed_in']
    assert client.get('/api/queue').status_code == 401
    assert _sign_in(client).status_code == 200
    (item,) = client.get('/api/users/requests').json()
    assert set(item) == {'id', 'username', 'email', 'requested', 'email_verified'}
    assert item['email_verified'] is True
    url = '/api/users/requests/' + item['id'] + '/approve'
    assert client.post(url, json={}).status_code == 200
    assert client.post(url, json={}).status_code == 409
    client.cookies.clear()
    assert (
        _sign_in_app(client, 'RADIO@example.com').json()['user']['role']
        == 'user'
    )
    assert _sign_in(client, 'radio@example.com', PASSWORD).status_code == 200
    assert client.get('/api/users/requests').status_code == 403
    assert client.post(url, json={}).status_code == 403


def test_pending_login_requires_valid_credentials_and_unexpired_request(client, monkeypatch, signup_mail):
    monkeypatch.setattr(auth_routes, '_signup_limit', RateLimiter())
    monkeypatch.setattr(app_state.state, 'login_limiter', RateLimiter())
    payload = dict(username='radio', email='radio@example.com', password=PASSWORD)
    assert client.post(SIGNUP, json=_with_code(client, signup_mail, payload)).status_code == 202
    for sign_in in (_sign_in, _sign_in_app):
        wrong = sign_in(client, 'radio@example.com', 'wrong')
        assert wrong.status_code == 401
        assert wrong.json() == sign_in(client, 'unknown', 'wrong').json()
    with app_state.state.auth.users.db.connect() as conn:
        conn.execute('UPDATE sound_requests SET requested=0')
    assert _sign_in(client, 'radio@example.com', PASSWORD).status_code == 401
    assert _sign_in_app(client, 'radio').status_code == 401


def test_sound_decline(client, monkeypatch, signup_mail):
    monkeypatch.setattr(auth_routes, '_signup_limit', RateLimiter(limit=2))
    payload = dict(
        username='radio', email='radio@example.com', password=PASSWORD
    )
    payload = _with_code(client, signup_mail, payload)
    assert client.post('/api/auth/signup', json=payload).status_code == 202
    assert client.post('/api/auth/signup', json=payload).status_code == 400
    assert client.post('/api/auth/signup', json=payload).status_code == 429
    _sign_in(client)
    (item,) = client.get('/api/users/requests').json()
    assert (
        client.post(
            '/api/users/requests/' + item['id'] + '/decline', json={}
        ).status_code
        == 200
    )
    assert client.get('/api/users/requests').json() == []
    assert _sign_in_app(client, 'radio').status_code == 401


def test_sound_shared_open_identity_has_no_profile(client, monkeypatch):
    monkeypatch.setattr(app_state.state.auth, 'auth_disabled', True)
    assert not client.get('/api/server/info').json()['capabilities']['social']
    response = client.post('/api/puffdeck', json={'action': 'profile'})
    assert response.status_code == 403


@pytest.fixture
def activity_clock(monkeypatch):
    clock = [1000.0]
    players = activity.NowPlaying()
    monkeypatch.setattr(app_state.state, 'now_playing', players)
    monkeypatch.setattr(social, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(
        activity, 'time', SimpleNamespace(monotonic=lambda: clock[0])
    )
    return clock, players


@pytest.fixture
def preview_contact(client, activity_clock, tmp_path, monkeypatch):
    history = PlayHistory(tmp_path / 'preview.db')
    monkeypatch.setattr(app_state.state, 'play_history', history)
    users = app_state.state.auth.users
    path = '/api/puffdeck'
    clock = [1_700_000_000]
    monkeypatch.setattr(bot, 'time_ns', lambda: clock[0] * bot.SECOND)

    def login(name):
        uid = users.create(name, PASSWORD)['id']
        token = _sign_in_app(client, name).json()['token']
        return uid, {'Authorization': 'Bearer ' + token}

    uid, owner = login('previewOwner')
    _, stranger = login('otherListener')

    def call(actor, action, status=200, **kwargs):
        r = client.post(
            path, headers=actor, json=dict(action=action, **kwargs)
        )
        assert r.status_code == status, r.text[:100]
        if status == 200:
            assert 'no-store' in r.headers['cache-control']
        return r.json()

    def send(action, **kwargs):
        return call(owner, action, peer=bot.PEER, **kwargs)

    buf = BytesIO()
    Image.new('RGB', (20, 20), 'orange').save(buf, 'JPEG')
    picture = buf.getvalue()
    catalog = dict(
        songs=[
            dict(
                id=str(i),
                title=f'Song {i}',
                artist='Artist',
                album='LP',
                album_id='lp',
                duration=80,
            )
            for i in range(4)
        ],
        lists=[dict(name='A & B', count=12)],
        base='https://example.test',
    )

    def install():
        with users.db.transaction(lock=True) as conn:
            bot.install(
                conn,
                uid,
                catalog,
                'avatar',
                'thumb',
                'banner',
                [('photo', 'image/jpeg', picture)],
            )

    assert not call(owner, 'friends')['people']
    install()
    assert not users.get(bot.PEER)
    return SimpleNamespace(
        call=call,
        send=send,
        install=install,
        uid=uid,
        users=users,
        history=history,
        picture=picture,
        clock=clock,
        owner=owner,
        stranger=stranger,
        path=path,
    )


def test_private_preview_access(preview_contact):
    c = preview_contact
    call, send, owner, stranger = c.call, c.send, c.owner, c.stranger
    (person,) = call(owner, 'friends')['people']
    assert person['state'] == 'friend'
    assert person['id'] == bot.PEER
    assert person['avatar'] == 'thumb'
    assert call(owner, 'profile')['profile']['friends'] == 1
    profile = send('profile', foreground=True)
    assert profile['profile']['friends'] == 1
    assert profile['profile']['pins'] == ['0', '1', '2']
    assert profile['profile']['totals']['plays'] > 4
    assert profile['profileActivity']['playing']
    assert profile['profileActivity']['title'] == 'Song 0'
    assert send('room_inbox', foreground=True)['presence'][0]['id'] == bot.PEER
    assert not call(stranger, 'friends')['people']
    assert not call(stranger, 'search', query='echo')['people']
    assert not call(
        stranger, 'room_inbox', foreground=True, peer=bot.PEER
    ).get('profileActivity')
    assert not call(stranger, 'room_inbox', foreground=True)['presence']
    for action in (
        'profile',
        'invite',
        'accept',
        'remove',
        'send',
        'message',
        'messages',
        'read',
        'unsend',
    ):
        call(stranger, action, 403, peer=bot.PEER, text='test', track='test')


def test_private_preview_messages(client, preview_contact):
    c = preview_contact
    send, owner, stranger = c.send, c.owner, c.stranger
    path, picture = c.path, c.picture
    preview = 'CS1:{"look":{"backdrop":"Waves","secondary":6634521},"opacity":88}'
    assert send('chat_style', text=preview)['chatStyle'] == preview
    assert send('messages', manualRead=True)['chatStyle'] == preview
    assert send('chat_style', text='violet')['chatStyle'] == 'violet'
    assert send('messages', manualRead=True)['chatStyle'] == 'violet'
    c.call(stranger, 'chat_style', 403, peer=bot.PEER, text='mint')
    messages = send('messages')['messages']
    assert {m['mine'] for m in messages} == {False, True}
    assert any(m['kind'] == 'song' and not m['mine'] for m in messages)
    assert any(
        '/library/playlist?name=A%20%26%20B' in m['body'] for m in messages
    )
    assert any(
        '/library/album?' in m['body'] and 'albumId=lp' in m['body']
        for m in messages
    )
    assert any(m['body'].startswith('SS1:') for m in messages)
    photo = next(m for m in messages if m['kind'] == 'photo')
    media = f'{path}/media/{photo["id"]}'
    assert client.get(media, headers=owner).content == picture
    assert client.get(media, headers=stranger).status_code == 404
    upload = f'{path}/upload/{bot.PEER}'
    assert (
        client.post(upload, headers=stranger, content=picture).status_code
        == 403
    )
    assert (
        client.post(upload, headers=owner, content=picture).status_code == 200
    )
    send('send', track='2')
    sent = send('message', text='hello')['messages'][0]
    assert sent['status'] == 'seen'
    before = send('messages')['messages']
    c.install()
    assert send('messages')['messages'] == before
    send('unsend', before=sent['id'])
    assert sent not in send('messages')['messages']
    for _ in range(8):
        send('message', text='/samples')
    page = send('messages')
    assert page['more']
    assert len(page['messages']) == 50
    assert send('messages', before=page['messages'][-1]['id'])['messages']
    assert not c.history.profile_totals(c.uid)['plays']
    assert not send('remove')['people']
    assert client.get(media, headers=owner).status_code == 404
    c.call(owner, 'messages', 403, peer=bot.PEER)
    c.install()
    uid, users = c.uid, c.users
    users.delete(uid)
    with users.db.connect() as conn:
        assert not bot.enabled(conn, uid)
        assert not conn.execute(
            'SELECT 1 FROM sound_preview_messages WHERE owner=?', (uid,)
        ).fetchone()


def test_private_preview_activity(preview_contact):
    send, clock = preview_contact.send, preview_contact.clock
    send('message', text='/last')
    clock[0] += 155
    offline = send('room_inbox', foreground=True)
    assert not offline['presence']
    assert offline['profileActivity']['title'] == 'Song 0'
    assert not offline['profileActivity']['online']
    send('message', text='/next')
    assert (
        send('profile', foreground=True)['profileActivity']['title']
        == 'Song 1'
    )
    send('message', text='/history')
    assert [m['body'] for m in send('messages')['messages'][:3]][::-1] == [
        '0',
        '3',
        '2',
    ]
    send('message', text='/auto')
    clock[0] += 240
    assert not send('profile', foreground=True)['profileActivity']['playing']
    clock[0] += bot.BREAK
    assert send('profile', foreground=True)['profileActivity']['playing']


def test_live_friend_activity(client, activity_clock, tmp_path, monkeypatch):
    clock, players = activity_clock
    history = PlayHistory(tmp_path / 'friends.db')
    monkeypatch.setattr(app_state.state, 'play_history', history)

    def listener(name):
        uid = app_state.state.auth.users.create(name, PASSWORD)['id']
        login = _sign_in_app(client, name).json()
        headers = {'Authorization': 'Bearer ' + login['token']}

        def send(action, **kwargs):
            res = client.post(
                '/api/puffdeck',
                headers=headers,
                json=dict(action=action, **kwargs),
            )
            assert res.status_code == 200
            assert 'no-store' in res.headers['cache-control']
            return res.json()

        return uid, send

    a, alice = listener('alice')
    b, bob = listener('bob')
    _, stranger = listener('unknown')

    def live(send):
        return send('room_inbox', foreground=True)['presence']

    def play(state, player='phone', title='City lights', position=0):
        players.report(
            user_id=a,
            username='alice',
            player=player,
            client='private',
            ip='10.0.0.1',
            state=state,
            position=position,
            track=dict(
                title=title,
                artist='North',
                duration=180,
                file='secret.wav',
                cover='private',
            ),
        )

    def card():
        return bob('room_inbox', foreground=True, peer=a).get('profileActivity')

    alice('invite', peer=b)
    assert card() is None
    play('playing')
    assert live(bob) == []
    bob('accept', peer=a)
    song = dict(id=a, title='City lights', artist='North')
    assert card() == dict(song, online=True, playing=True)
    assert 'profileActivity' not in stranger('room_inbox', foreground=True, peer=a)
    assert 'profileActivity' not in bob('room_inbox', peer=a)
    assert 'profileActivity' not in bob('room_inbox', foreground=True)
    assert live(bob) == [song]
    assert live(stranger) == []
    assert 'presence' not in bob('room_inbox')
    assert 'shareActivity' not in bob('profile', peer=a)['profile']
    clock[0] += 1
    play('playing', 'web', 'Second')
    assert live(bob) == [dict(song, title='Second')]
    play('paused', 'web')
    assert live(bob) == [song]
    play('stopped')
    alice('room_inbox')  # A background notification check is not online.
    assert live(bob) == []
    assert card() == dict(id=a, online=False, playing=False)
    history.record(a, play_row(artist='North', title='/private/music/song.mp3'))
    assert card() == dict(id=a, online=False, playing=False)
    history.record(a, play_row(artist='North', title='Older'))
    history.record(a, play_row(artist='North', title='Last song'))
    history.record(b, play_row(artist='South', title='Other account'))
    last = dict(id=a, title='Last song', artist='North', playing=False, online=False)
    assert card() == last
    assert bob('profile', foreground=True, peer=a)['profileActivity'] == last
    live(alice)
    assert card() == dict(last, online=True)
    assert live(bob) == [dict(id=a)]
    clock[0] += 36
    assert card() == last
    alice('update_profile', profile=dict(shareActivity=False, shareStats=True))
    assert card() is None
    assert 'profileActivity' not in bob('profile', foreground=True, peer=a)
    alice('update_profile', profile=dict(shareActivity=True))
    history.clear(a)
    assert card() == dict(id=a, online=False, playing=False)
    assert live(bob) == []
    play('playing', position=179)
    clock[0] += 2
    assert live(bob) == []
    play('playing')
    clock[0] += 61
    assert live(bob) == []
    play('playing')
    live(alice)
    _check_presence_privacy(alice, bob, b, live, song)
    assert card() is None


def _check_presence_privacy(alice, bob, b, live, song):
    alice('update_profile', profile=dict(shareActivity=False))
    alice('update_profile', profile=dict(name='Legacy client'))
    assert alice('profile')['profile']['shareActivity'] is False
    assert live(bob) == []
    alice('update_profile', profile=dict(shareActivity=True))
    assert live(bob) == [song]
    alice('remove', peer=b)
    assert live(bob) == []


def test_sound_listeners_can_socialise(client, tmp_path, monkeypatch):
    import base64
    from io import BytesIO

    from PIL import Image

    assert client.get('/api/server/info').json()['capabilities']['social']
    url = '/api/puffdeck'
    assert client.post(url, json={'action': 'friends'}).status_code == 401

    def listener(name):
        app_state.state.auth.users.create(name, PASSWORD)
        login = _sign_in_app(client, name).json()
        assert login['user']['role'] == 'user'

        def send(action, status=200, **data):
            response = client.post(
                url,
                headers={'Authorization': 'Bearer ' + login['token']},
                json=dict(action=action, **data),
            )
            assert response.status_code == status, response.text[:200]
            return response.json()

        return send

    alice, bob = listener('alice'), listener('bob')
    assert alice('profile')['profile']['shareStats'] is True
    assert not alice('friends')['people']
    assert 'code' not in alice('friends')
    photo = BytesIO()
    Image.new('RGB', (80, 80), 'red').save(photo, 'JPEG')
    img = base64.b64encode(photo.getvalue()).decode()
    data = dict(
        name='Alice A',
        bio='Loud music',
        accent=2,
        avatar=img,
        banner=img,
        anthem='one',
    )
    alice('update_profile', 422, profile=dict(bio='a' * 161))
    alice('update_profile', 422, profile=dict(avatar='invalid'))
    own = alice('update_profile', profile=data)['profile']
    assert own['avatar']
    assert own['banner']
    assert own['handle'] == 'alice'
    assert alice('profile')['profile'] == own
    bob('invite', 404, code='invalid')
    found = bob('search', query='@AL')['people'][0]
    assert found['state'] == 'new'
    assert found['avatar']
    assert set(found) == {'id', 'handle', 'name', 'state', 'avatar'}
    request = bob('invite', peer=found['id'])['people'][0]
    assert request['state'] == 'pending'
    history = PlayHistory(tmp_path / 'listens.db')
    monkeypatch.setattr(app_state.state, 'play_history', history)
    assert all(m['mine'] for m in bob('leaderboard', peer=found['id'])['leaderboard'])
    assert request['name'] == 'Alice A'
    assert request['avatar']
    assert 'banner' not in request
    a = request['id']
    bob('profile', 403, peer=a)
    bob('update_profile', 422, peer=a, profile=data)
    bob('send', 403, peer=a, track='one')
    incoming = alice('friends')['people'][0]
    assert incoming['state'] == 'request'
    b = incoming['id']
    assert alice('accept', peer=b)['people'][0]['state'] == 'friend'
    tied = alice('leaderboard')['leaderboard']
    assert sorted(m['rank'] for m in tied) == [1, 1]
    assert own['pins'] == ['one']
    assert own['shareStats'] is True
    from tests.test_banner import crop, fixture

    animated = dict(data, banner=fixture(), bannerCrop=crop().model_dump())
    alice('update_profile', 422, profile=dict(data, avatar=animated['banner']))
    alice('update_profile', 422, profile=dict(animated, banner=img))
    saved = alice('update_profile', profile=animated)['profile']
    assert 'bannerCrop' not in saved
    seen = bob('profile', peer=a)['profile']
    with Image.open(BytesIO(base64.b64decode(seen['banner']))) as gif:
        assert gif.n_frames == 2
        assert gif.size == (20, 8)
    edited = alice('update_profile', profile=dict(saved, bio='New bio'))
    assert edited['profile']['banner'] == seen['banner']
    alice('update_profile', profile=dict(data, banner=''))
    assert not bob('profile', peer=a)['profile']['banner']
    alice('update_profile', profile=data)
    _check_friend_profile(alice, bob, a, b, data, history)
    bob('send', peer=a, track='one')
    assert alice('friends')['inbox'] == [dict(name='bob', track='one')]
    assert bob('remove', peer=a)['people'] == []
    assert alice('friends')['inbox'] == []
    bob('profile', 403, peer=a)

    legacy = alice('room_host')
    alice('play_now', 409, roomId=legacy['roomId'], track='one')
    room = alice('room_host', supportsPlayNow=True)
    assert room['host']
    assert not room['track']
    assert 'code' not in room
    key = room['roomId']
    assert room['members'][0]['avatar'] == found['avatar']
    assert room['members'][0]['name'] == 'Alice A'
    bob('join', 400, code=key)
    bob('poll', 403, roomId=key)
    bob('room_join', 403, roomId=key)
    alice('room_invite', 403, roomId=key, peer=b)
    alice('invite', peer=b)
    alice('room_invite', 403, roomId=key, peer=b)
    bob('accept', peer=a)
    assert alice('room_invite', roomId=key, peer=b)['invited'] == [b]
    assert not alice('room_inbox')['invitations']
    invitation, = bob('room_inbox')['invitations']
    assert invitation['roomId'] == key
    assert invitation['sender'] == room['members'][0]
    assert invitation['eventId']
    assert bob('room_inbox')['invitations'] == [invitation]
    bob('room_decline', roomId=key)
    bob('room_join', 403, roomId=key)
    alice('room_invite', roomId=key, peer=b)
    assert bob('room_inbox')['invitations'][0]['eventId'] != invitation['eventId']
    alice('room_cancel', roomId=key, peer=b)
    assert not bob('room_inbox')['invitations']
    alice('room_invite', roomId=key, peer=b)
    guest = bob('room_join', roomId=key)
    assert [person['id'] for person in guest['members']] == [a,b]
    assert not bob('room_inbox')['invitations']
    bob('room_invite', 403, roomId=key, peer=a)
    bob('pulse', 403, roomId=key, track='two')
    bob('add', roomId=key, track='one')
    pulse = alice('pulse', roomId=key, roster=room['roster'])
    assert pulse['members'] == guest['members']
    assert pulse['pending'] == [dict(id=1, track='one')]
    assert not alice('pulse', roomId=key, track='one', ack=1)['pending']
    state = bob('poll', roomId=key, roster=guest['roster'])
    assert not state['members']
    assert state['track'] == 'one'
    bob('play_now', roomId=key, track='two')
    bob('add', roomId=key, track='three')
    requests = alice('pulse', roomId=key, track='one', ack=1)['pending']
    assert requests == [dict(id=2, track='two', playNow=True), dict(id=3, track='three')]
    assert bob('poll', roomId=key, ack=3)['pending'] == requests
    assert not alice('pulse', roomId=key, track='two', queue=['three'], ack=3)['pending']
    assert bob('poll', roomId=key)['queue'] == ['three']
    bob('leave', roomId=key)
    bob('play_now', 403, roomId=key, track='two')
    bob('room_join', 403, roomId=key)
    alice('room_invite', roomId=key, peer=b)
    bob('remove', peer=a)
    bob('room_join', 403, roomId=key)
    assert not bob('room_inbox')['invitations']
    bob('invite', peer=a)
    alice('accept', peer=b)
    alice('room_invite', roomId=key, peer=b)
    bob('room_join', roomId=key)
    alice('remove', peer=b)
    bob('poll', 403, roomId=key)
    alice('leave', roomId=key)
    bob('poll', 404, roomId=key)
    assert bob('room_host')['host']


def _check_friend_profile(alice, bob, a, b, data, history):
    assert bob('profile', peer=a)['profile']['totals'] == dict(
        tracks=0, artists=0, plays=0, seconds=0
    )
    play = play_row(artist='Someone', title='One', seconds=240)
    history.record(a, play)
    history.record(a, play)
    history.record(b, play_row(artist='Other', title='Three', seconds=130))
    for days in (0, 7, 30):
        board = bob('leaderboard', days=days)['leaderboard']
        assert [(m['id'], m['plays'], m['seconds'], m['mine'], m['rank']) for m in board] == [
            (a, 2, 480, False, 1), (b, 1, 130, True, 2)
        ]
    bob('leaderboard', 422, days=5)
    totals = dict(tracks=1, artists=1, plays=2, seconds=480)
    assert alice('profile')['profile']['totals'] == totals
    assert bob('profile', peer=a)['profile']['totals'] == totals
    for bad in (['a', 'b', 'c', 'd'], ['a', 'a'], [' '], ['']):
        alice('update_profile', 422, profile=dict(data, pins=bad))
    three = dict(data, pins=['three', 'one', 'two'], shareStats=True)
    own = alice('update_profile', profile=three)['profile']
    assert own['anthem'] == 'three'
    assert own['pins'] == three['pins']
    assert own['totals'] == totals
    assert bob('profile', peer=a) == dict(
        profile={
            key: value for key, value in own.items() if key != 'shareActivity'
        }
    )
    # Older apps only send an anthem. They cannot erase the other pins.
    older = alice('update_profile', profile=dict(data, anthem='four'))[
        'profile'
    ]
    assert older['pins'] == ['four', 'one', 'two']
    assert older['shareStats']
    cleared = alice(
        'update_profile', profile=dict(data, pins=[], shareStats=False)
    )['profile']
    assert not cleared['pins']
    assert not cleared['anthem']
    assert cleared['totals'] == totals
    assert cleared['shareStats'] is False
    assert [m['id'] for m in bob('leaderboard')['leaderboard']] == [b]
    assert 'totals' not in bob('profile', peer=a)['profile']
    # A later profile edit that omits the preference must preserve an opt-out.
    edited = alice('update_profile', profile=dict(data, bio='Edited'))['profile']
    assert edited['shareStats'] is False
    assert edited['shareActivity'] is True
    assert 'totals' not in bob('profile', peer=a)['profile']
    alice('update_profile', profile=dict(data, shareStats=True))
    assert bob('profile', peer=a)['profile']['totals'] == totals


def test_deleting_listener_removes_social_data(client):
    from downtify.auth.social import Command

    users = app_state.state.auth.users
    first = users.create('first', PASSWORD)['id']
    second = users.create('second', PASSWORD)['id']

    def command(uid, action, **params):
        return users.social.command(
            uid, 'listener', Command(action=action, **params)
        )

    command(second, 'invite', peer=first)
    command(first, 'accept', peer=second)
    command(first, 'send', peer=second, track='track')
    command(second, 'send', peer=first, track='other')
    command(first, 'update_profile', profile=dict(pins=['one', 'two']))
    users.delete(first)
    with users.db.connect() as conn:
        for table in (
            'sound_inbox',
            'sound_links',
            'sound_showcase',
            'sound_messages',
        ):
            assert not conn.execute(f'SELECT 1 FROM {table}').fetchone()
        assert not conn.execute(
            'SELECT 1 FROM sound_people WHERE id=?', (first,)
        ).fetchone()
    assert command(second, 'profile')['profile']['friends'] == 0


def _check_receipts(send, alice, bob, other, a, b, key):
    def status():
        return send(alice, 'messages', peer=b, manualRead=True)['messages'][0]['status']

    send(other, 'delivered', receipts=[key])
    send(alice, 'delivered', receipts=[key])
    send(other, 'read', 403, peer=a, before=key)
    assert status() == 'sent'
    send(bob, 'delivered', receipts=[str(key)])
    assert status() == 'delivered'
    assert not send(bob, 'room_inbox')['people'][0]['delivery']
    send(bob, 'messages', peer=a, manualRead=True)
    assert status() == 'delivered'
    newest = send(alice, 'message', peer=b, text='Later')['messages'][0]['id']
    send(bob, 'read', peer=a, before=str(key))
    send(bob, 'delivered', receipts=[key])
    page = send(alice, 'messages', peer=b)['messages']
    assert [m['status'] for m in page] == ['sent', 'seen']
    assert send(bob, 'room_inbox')['people'][0]['unread'] == 1
    send(alice, 'unsend', peer=b, before=newest)


def test_public_playlist_search(client, monkeypatch):
    from downtify.metadata import deezer

    def catalogue(url, **params):
        assert url.endswith('/search/playlist')
        assert params == {'q': 'Top songs 2026', 'limit': 25}
        item = dict(id=987, title='Top songs', nb_tracks=30, user={'name': 'Morgan'})
        return {'data': [None, {}, dict(item, public=False), item, item, dict(item, id='../')]}

    monkeypatch.setattr(deezer, '_get_json', catalogue)
    app_state.state.auth.users.create('listener', PASSWORD)
    token = _sign_in_app(client, 'listener').json()['token']
    response = client.get('/api/finder/playlists', params={'query': ' Top songs 2026 '},
                          headers={'Authorization': 'Bearer ' + token})
    assert response.status_code == 200
    assert response.json() == [dict(id='987', title='Top songs', count=30, creator='Morgan', cover='')]


def test_public_playlist_stats(client, monkeypatch):
    from downtify.metadata import deezer

    calls = []
    def catalogue(url, **params):
        calls.append(url)
        assert params == {'limit': 1}
        return dict(id=987, public=True, duration=12600, nb_tracks=48, fans=0)

    monkeypatch.setattr(deezer, '_get_json', catalogue)
    deezer._playlist_stats.cache_clear()
    app_state.state.auth.users.create('listener', PASSWORD)
    token = _sign_in_app(client, 'listener').json()['token']
    headers = {'Authorization': 'Bearer ' + token}
    url = '/api/finder/playlist-stats'
    assert client.get(url, params={'id': '../'}, headers=headers).status_code == 422
    for _ in range(2):
        result = client.get(url, params={'id': '987'}, headers=headers)
        assert result.json() == dict(duration=12600, nb_tracks=48, fans=0)
    assert calls == ['https://api.deezer.com/playlist/987']
    assert client.get(url, params={'id': '432'}, headers=headers).status_code == 502
    deezer._playlist_stats.cache_clear()


def test_listener_chat(client, monkeypatch):
    from io import BytesIO

    from PIL import Image

    from downtify.auth import chat

    url = '/api/puffdeck'

    def signup(name):
        uid = app_state.state.auth.users.create(name, PASSWORD)['id']
        return uid, {
            'Authorization': 'Bearer '
            + _sign_in_app(client, name).json()['token']
        }

    a, alice = signup('alice')
    b, bob = signup('bob')
    _, other = signup('alice2')

    def send(headers, action, status=200, **kw):
        res = client.post(url, headers=headers, json=dict(action=action, **kw))
        assert res.status_code == status, res.text[:100]
        return res.json()

    assert send(bob, 'search', query='@Alice')['people'][0]['id'] == a
    assert send(bob, 'search', query='alcie')['people'][0]['id'] == a
    assert (
        send(alice, 'search', query='alice')['people'][0]['handle'] == 'alice2'
    )
    assert not send(bob, 'search', query='')['people']
    send(alice, 'invite', 404, peer=a)
    send(alice, 'invite', peer=b)
    assert send(bob, 'search', query='ali')['people'][0]['state'] == 'request'
    send(alice, 'message', 403, peer=b, text='hey')
    send(bob, 'messages', 403, peer=a)
    upload = f'{url}/upload/{b}'
    assert (
        client.post(upload, headers=alice, content=b'test').status_code == 403
    )
    send(bob, 'accept', peer=a)
    send(bob, 'message', 422, peer=a, text='  ')
    send(other, 'chat_style', 403, peer=b, text='mint')
    send(alice, 'chat_style', 422, peer=b, text='unknown')
    custom = 'CS1:{"look":{"backdrop":"Stars","speed":75,"textSize":105},"opacity":90}'
    assert send(alice, 'chat_style', peer=b, text=custom)['chatStyle'] == custom
    assert send(alice, 'messages', peer=b, manualRead=True)['chatStyle'] == custom
    assert send(bob, 'messages', peer=a, manualRead=True)['chatStyle'] == 'default'
    for invalid in ('{}x', '[]', '{"look":{"speed":101}}', '{"image":"file:/photo"}',
                    '{"look":{"photo":"secret"}}', '{"opacity":3}', '{"look":{"accent":true}}'):
        send(alice, 'chat_style', 422, peer=b, text='CS1:' + invalid)
    assert send(alice, 'chat_style', peer=b, text='mint')['chatStyle'] == 'mint'
    assert send(alice, 'messages', peer=b, manualRead=True)['chatStyle'] == 'mint'
    assert send(bob, 'messages', peer=a, manualRead=True)['chatStyle'] == 'default'
    send(bob, 'message', 422, peer=a, text='a' * 2001)
    send(alice, 'message', peer=b, text='Hi 🎵')
    alert, = send(bob, 'room_inbox')['people']
    assert alert['id'] == a and alert['preview'] == 'Hi 🎵' and alert['unread'] == 1
    assert not send(alice, 'room_inbox')['people']
    assert not send(other, 'room_inbox')['people']
    assert send(bob, 'friends')['people'][0]['unread'] == 1
    _check_receipts(send, alice, bob, other, a, b, alert['delivery'])
    reply = send(bob, 'messages', peer=a)['messages'][0]
    assert reply['body'] == 'Hi 🎵'
    assert not reply['mine']
    assert not send(bob, 'room_inbox')['people']
    assert not send(bob, 'friends')['people'][0]['unread']
    send(bob, 'send', peer=a, track='one')
    assert send(alice, 'room_inbox')['people'][0]['preview'] == 'Song'
    assert send(alice, 'messages', peer=b)['messages'][0]['kind'] == 'song'
    for fmt, kind in [('PNG', 'photo'), ('GIF', 'gif')]:
        img = BytesIO()
        Image.new('RGB', (20, 20), 'blue').save(img, fmt)
        data = img.getvalue()
        result = client.post(upload, headers=alice, content=data)
        assert result.status_code == 200, result.text[:100]
        entry = result.json()['messages'][0]
        assert entry['kind'] == kind
        media = url + '/media/' + str(entry['id'])
        assert client.get(media, headers=other).status_code == 404
        assert client.get(media).status_code == 401
        assert client.get(media, headers=bob).content == data
    send(bob, 'unsend', peer=a, before=entry['id'])
    assert client.get(media, headers=bob).content == data
    assert (
        client.post(upload, headers=alice, content=b'bad').status_code == 415
    )
    monkeypatch.setattr(chat, 'MAX_FILE', 10)
    assert client.post(upload, headers=alice, content=data).status_code == 413
    for i in range(50):
        send(bob, 'message', peer=a, text=str(i))
    page = send(alice, 'messages', peer=b)
    assert page['more']
    assert len(page['messages']) == 50
    old = send(alice, 'messages', peer=b, before=page['messages'][-1]['id'])
    assert len(old['messages']) == 4
    assert not old['more']
    send(alice, 'unsend', peer=b, before=entry['id'])
    assert client.get(media, headers=bob).status_code == 404
    send(bob, 'remove', peer=a)
    assert client.get(media, headers=alice).status_code == 404
    send(alice, 'messages', 403, peer=b)


@pytest.fixture
def reset_mail(client, monkeypatch):
    from downtify.auth import access, recovery
    users = app_state.state.auth.users
    user = users.create('resetuser', PASSWORD)
    access.link_email(users, user['id'], 'listener@example.com')
    monkeypatch.setenv('SIMPLY_RESET_FROM', 'accounts@example.com')
    monkeypatch.setenv('SIMPLY_RESEND_API_KEY', 'test')
    monkeypatch.delenv('SIMPLY_RESEND_KEY_FILE', raising=False)
    monkeypatch.setattr(auth_routes, '_reset_send', RateLimiter(limit=10, window=900))
    monkeypatch.setattr(auth_routes, '_reset_confirm', RateLimiter(limit=25, window=900))
    monkeypatch.setattr(recovery, 'codes', recovery.Recovery())
    sent = []
    monkeypatch.setattr(recovery, 'deliver', lambda email, code=None: sent.append((email, code)) or True)
    return sent


RESET = '/api/auth/password-reset/'
ADDRESS = 'listener@example.com'


def _reset(client, code, password='changed password'):
    return client.post(RESET + 'confirm', json=dict(email=ADDRESS, code=code, password=password))


def test_reset_email_flow(client, reset_mail, monkeypatch):
    from downtify.auth import recovery
    assert client.get('/api/server/info').json()['capabilities']['password_reset']
    assert client.get('/api/auth/status').json()['password_reset']
    token = _sign_in_app(client, ADDRESS).json()['token']
    assert _sign_in(client, ADDRESS, PASSWORD).status_code == 200
    monkeypatch.setattr(recovery.secrets, 'randbelow', lambda n: 1234)
    unknown = client.post(RESET + 'request', json={'email': 'unknown@example.com'})
    known = client.post(RESET + 'request', json={'email': ADDRESS.upper()})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json() == {'accepted': True}
    assert reset_mail == [(ADDRESS, '001234')]
    assert _reset(client, '001234', 'short').status_code == 422
    assert _reset(client, '001234').json() == {'reset': True}
    assert reset_mail[-1] == (ADDRESS, None)
    assert _reset(client, '001234').status_code == 400
    assert not client.get('/api/auth/status').json()['signed_in']
    assert not client.get('/api/auth/status', headers={'Authorization': 'Bearer ' + token}).json()['signed_in']
    assert _sign_in_app(client, ADDRESS).status_code == 401
    assert _sign_in_app(client, ADDRESS, 'changed password').status_code == 200


def test_reset_limits_expiry_and_password_binding(client, reset_mail, monkeypatch):
    from downtify.auth import recovery
    from types import SimpleNamespace
    now = 1000
    monkeypatch.setattr(recovery, 'time', SimpleNamespace(monotonic=lambda: now))
    def send():
        assert client.post(RESET + 'request', json={'email': ADDRESS}).status_code == 202
        return reset_mail[-1][1]
    code = send()
    send()
    assert len(reset_mail) == 1
    wrong = '111111' if code != '111111' else '222222'
    for _ in range(5):
        assert _reset(client, wrong).status_code == 400
    assert _reset(client, code).status_code == 400
    now += 61
    code = send()
    now += 600
    assert _reset(client, code).status_code == 400
    code = send()
    users = app_state.state.auth.users
    uid = users.authenticate('resetuser', PASSWORD)['id']
    users.set_password(uid, 'changed elsewhere')
    assert _reset(client, code).status_code == 400
    now += 61
    send()
    assert len(reset_mail) == 3


def test_reset_off_without_sender(client, reset_mail, monkeypatch):
    monkeypatch.delenv('SIMPLY_RESEND_API_KEY')
    assert not client.get('/api/auth/status').json()['password_reset']
    assert client.post(RESET + 'request', json={'email': ADDRESS}).status_code == 503
    assert not reset_mail


def _browser_start(client):
    reply = client.post('/api/auth/browser/start', json={'zone': 'Europe/London'},
                        headers={'User-Agent': 'Windows Chrome/132', 'CF-IPCountry': 'GB'})
    assert reply.status_code == 200
    assert reply.headers['cache-control'] == 'no-store'
    return reply.json()


def _phone(client):
    app_state.state.auth.users.create('listener', PASSWORD)
    data = _sign_in_app(client, 'listener').json()
    return {'Authorization': 'Bearer ' + data['token']}


def test_browser_login_explicit_one_time_approval(client):
    phone = _phone(client)
    entry = _browser_start(client)
    scan = {'scan': entry['scan']}
    path = '/api/auth/browser/'
    assert client.post(path+'phone', json={**scan,'action':'approve'}).status_code == 401
    preview = client.post(path+'phone', json={**scan,'action':'preview'}, headers=phone).json()
    assert preview['number'] == entry['number']
    assert preview['device'] == 'Chrome on Windows'
    assert preview['zone'] == 'Europe/London' and preview['country'] == 'GB'
    assert 'secret' not in preview
    assert client.post(path+'poll', json=entry).json()['state'] == 'waiting'
    assert client.post(path+'phone', json={**scan,'action':'approve'}, headers=phone).json()['state'] == 'approved'
    assert client.post(path+'phone', json={**scan,'action':'approve'}, headers=phone).status_code == 410
    assert client.post(path+'poll', json=scan).status_code == 403
    assert client.post(path+'poll', json={**scan,'secret':_browser_start(client)['secret']}).status_code == 403
    assert not client.get('/api/auth/status').json()['signed_in']
    reply = client.post(path+'poll', json=entry)
    assert reply.json() == {'state': 'approved'}
    assert 'httponly' in reply.headers['set-cookie'].lower()
    assert client.get('/api/auth/status').json()['user']['username'] == 'listener'
    assert client.post(path+'poll', json=entry).status_code == 410
    assert client.post(path+'phone', json={'scan':_browser_start(client)['scan'],'action':'approve'}).status_code == 403


def test_browser_login_deny_expire_cancel_revoke(client, monkeypatch):
    from downtify.auth import browser_login
    phone = _phone(client)
    path = '/api/auth/browser/'
    def answer(entry, action='approve'):
        return client.post(path+'phone', json={'scan': entry['scan'], 'action':action}, headers=phone)
    denied = _browser_start(client)
    assert answer(denied, 'deny').status_code == 200
    assert client.post(path+'poll', json=denied).json()['state'] == 'denied'
    cancelled = _browser_start(client)
    assert client.post(path+'poll', json={**cancelled,'cancel':True}).json()['state'] == 'cancelled'
    assert answer(cancelled).status_code == 410
    now = time.monotonic()
    monkeypatch.setattr(browser_login,'time',SimpleNamespace(monotonic=lambda:now))
    expired = _browser_start(client)
    now += 121
    assert answer(expired).status_code == 410
    assert client.post(path+'poll', json=expired).status_code == 410
    revoked = _browser_start(client)
    assert answer(revoked).status_code == 200
    app_state.state.auth.revoke_user(app_state.state.auth.users.authenticate('listener',PASSWORD)['id'])
    assert client.post(path+'poll', json=revoked).status_code == 410
    assert not client.get('/api/auth/status').json()['signed_in']


def test_dj_requires_linked_device_and_revokes_its_login(client, tmp_path, monkeypatch):
    from downtify.auth import dj

    store = app_state.state.auth
    device, token = store.create_device('Phone', user_id=1)
    endpoint = '/api/puffdeck/dj'
    headers = {'Authorization': f'Bearer {token}'}
    status = {'action': 'status'}
    assert client.post(endpoint, json=status).status_code in (401, 403)
    monkeypatch.setenv('SIMPLY_DJ_HOME', str(tmp_path / 'logins'))
    monkeypatch.setattr(dj.shutil, 'which', lambda _: 'codex')
    response = client.post(endpoint, json=status, headers=headers)
    assert response.status_code == 200 and response.json() == {}
    assert 'no-store' in response.headers['cache-control']
    key = tmp_path / 'logins' / dj.identity(1, device['id'])
    key.write_text('fixture')
    # Returning from the browser with the sign-in already complete is a success.
    retry = client.post(endpoint, json={'action': 'connect'}, headers=headers)
    assert retry.status_code == 200
    assert retry.json() == {'connected': True, 'email': ''}
    assert 'no-store' in retry.headers['cache-control']
    store.revoke_device(device['id'])
    assert not key.exists()
    assert dj.account_file(1).is_file()
    store.revoke_user(1)
    assert not dj.account_file(1).exists()
    assert client.post(endpoint, json=status, headers=headers).status_code == 401


def test_own_account_details(client):
    store = app_state.state.auth
    users = store.users
    other = users.create('another', 'test-account-password')
    _, token = store.create_device('Phone', user_id=1)
    headers = {'Authorization': f'Bearer {token}'}
    url = '/api/me/details'
    assert client.get(url).status_code == 401
    assert client.get(url, headers=headers).json()['email'] == ''

    def save(**fields):
        return client.post(url, headers=headers, json=fields)

    assert save(user_id=other['id'], name='Wrong').status_code == 400
    assert save(email='new@example.org').status_code == 403
    assert save(birthday='2001-02-29').status_code == 400
    assert save(birthday='2999-01-01').status_code == 400
    data = save(name='New name', birthday='2000-02-29', username='renamed',
                email='NEW@example.org', password='downtify')
    assert data.status_code == 200, data.text
    assert data.json() == dict(name='New name', birthday='2000-02-29',
                               username='renamed', email='new@example.org')
    assert 'no-store' in data.headers['cache-control']
    assert save(username='ANOTHER', birthday='').status_code == 400
    assert client.get(url, headers=headers).json() == data.json()
    assert users.authenticate('new@example.org', 'downtify')['username'] == 'renamed'
    profile = client.post('/api/puffdeck', headers=headers, json={'action': 'profile'}).json()['profile']
    assert profile['name'] == 'New name' and profile['handle'] == 'renamed'
    assert 'email' not in profile and 'birthday' not in profile
    assert save(birthday='').json()['birthday'] == ''
    assert save(email='next@example.org', password='downtify').status_code == 200
    assert users.authenticate('new@example.org', 'downtify') is None
    assert _sign_in(client, 'another', 'test-account-password').status_code == 200
    assert client.get(url).json()['email'] == ''
    assert client.post(url, json=dict(email='next@example.org', password='test-account-password')).status_code == 400


def test_private_wallpaper_and_preference_sync(client, tmp_path, monkeypatch):
    monkeypatch.setattr(app_state.state, 'play_history', PlayHistory(tmp_path / 'history.db'))
    for user in ('listener1', 'listener2'):
        app_state.state.auth.users.create(user, PASSWORD)
    phone, tablet, other = [
        _sign_in_app(client, user).json() for user in ('listener1', 'listener1', 'listener2')
    ]
    uid = phone['accountId']
    name = 'fa3134e9-0d96-4a76-92ed-455a729b70a1.gif'
    url = f'/api/puffdeck/wallpaper/{uid}/{name}'
    image = BytesIO()
    Image.new('RGB', (8, 8)).save(image, 'GIF')
    raw = image.getvalue()

    def auth(device):
        return {'Authorization': 'Bearer ' + device['token']}

    def prefs(device, stamp=0, fields=None, **values):
        body = {'accountId': device['accountId'], 'action': 'sync'}
        if stamp:
            body.update(action='preferences', time=stamp, fields=fields, value=json.dumps(values))
        response = client.post('/api/puffdeck/account', headers=auth(device), json=body)
        assert response.status_code == 200, response.text[:100]
        return json.loads(response.json().get('preferences', '{}'))

    assert client.get(url).status_code == 401
    assert client.post(url, headers=auth(other), content=raw).status_code == 403
    assert client.post(url, headers=auth(phone), content=b'invalid').status_code == 422
    for _ in range(2):
        assert client.post(url, headers=auth(phone), content=raw).status_code == 204
    theme = json.dumps({'active': {'photo': name, 'backdrop': 'Photo'}, 'syncedPhotos': [name]})
    prefs(phone, 5, theme='dark')
    prefs(phone, 10, ['theme_studio_v1'], theme_studio_v1=theme)
    prefs(tablet, 8, ['library_start'], library_start='Artists', theme_studio_v1='{}')
    prefs(tablet, 9, ['theme_studio_v1'], theme_studio_v1='{}')
    assert prefs(tablet) == {'theme': 'dark', 'library_start': 'Artists', 'theme_studio_v1': theme}
    response = client.get(url, headers=auth(tablet))
    assert response.status_code == 200
    assert response.content == raw
    assert 'no-store' in response.headers['cache-control']
    assert client.get(url, headers=auth(other)).status_code == 403
    other_url = f"/api/puffdeck/wallpaper/{other['accountId']}/{name}"
    assert client.get(other_url, headers=auth(other)).status_code == 404
    assert prefs(other) == {}
    prefs(tablet, 15, ['theme_studio_v1'], theme_studio_v1='{}')
    assert client.get(url, headers=auth(phone)).status_code == 404


def test_account_playback_survives_device_change(client, tmp_path, monkeypatch):
    from types import SimpleNamespace

    store = app_state.state.auth
    history = PlayHistory(tmp_path / 'history.db')
    monkeypatch.setattr(app_state.state, 'play_history', history)
    monkeypatch.setattr(app_state.state, 'discover', None)
    songs = {'t1': dict(title='Song', artist='Artist', album='Record', duration=32)}
    monkeypatch.setattr(app_state.state, 'library_sync', SimpleNamespace(row_for=songs.get))
    for name in ('listener1', 'listener2'):
        store.users.create(name, PASSWORD)
    url = '/api/puffdeck/account'

    def phone(name):
        login = _sign_in_app(client, name).json()
        uid = login['accountId']

        def send(action='sync', status=200, **kw):
            headers = {'Authorization': 'Bearer ' + login['token']}
            body = {'action': action, 'accountId': uid, **kw}
            r = client.post(url, headers=headers, json=body)
            assert r.status_code == status, r.text[:100]
            if status == 200:
                assert 'no-store' in r.headers['cache-control']
            return r.json()

        return send

    a, b = phone('listener1'), phone('listener2')
    assert not a()['plays']
    uid = a()['accountId']
    assert client.post(url, json=dict(accountId=uid, action='sync')).status_code == 401
    b(accountId=uid, status=403)
    b('listen', accountId=uid, status=403, track='t1', play='abc')
    a('listen', status=404, track='missing', play='missing')
    for _ in range(2):
        a('listen', track='t1', play='abc')
    a('recent', key='album:1', value='{"title":"Record"}', time=5)
    a('web_contexts', value='{"items":[{"title":"Recent album"}]}', time=8)
    a('web_searches', value='{"items":["test artist"]}', time=9)
    a('web_searches', value='{"items":[{}]}', status=422)
    assert a('web_history')['web_contexts'][0]['title'] == 'Recent album'
    assert a('web_history')['web_searches'] == ['test artist']
    assert b('web_history') == {'accountId': b()['accountId']}
    b('web_history', accountId=uid, status=403)
    assert 'web_contexts' not in a() and 'web_searches' not in a()
    a('preferences', value='{"theme":"dark"}', time=5)
    a('preferences', value='{}', time=1)
    a('playback', value='{"index":2}', time=5)
    history.record(uid, play_row(title='Web song', artist='Band'))
    fresh = b()
    assert fresh['total'] == 0 and not fresh['plays'] and not fresh['recent']
    assert 'playback' not in fresh and 'preferences' not in fresh
    again = phone('listener1')
    result = again()
    assert result['total'] == 2
    assert result['plays'][0]['track'] == 't1'
    assert result['plays'][0]['seconds'] == 32
    assert result['plays'][1]['title'] == 'Web song'
    assert not again(after=result['plays'][1]['id'])['plays']
    assert result['preferences'] == '{"theme":"dark"}'
    assert result['playback'] == '{"index":2}'
    assert result['recent'] == ['{"title":"Record"}']
    for i in range(500):
        history.record(uid, play_row(title=str(i), artist='Band'))
    page = again()
    assert page['more'] and len(page['plays']) == 500
    assert len(again(after=page['plays'][-1]['id'])['plays']) == 2


def test_dj_chats_private_and_resumable(client, tmp_path, monkeypatch):
    from downtify.auth import dj

    monkeypatch.setenv('SIMPLY_DJ_HOME', str(tmp_path))
    url = '/api/puffdeck/dj/chats'
    for name in ('listener1', 'listener2'):
        app_state.state.auth.users.create(name, PASSWORD)
    a, b, other = [_sign_in_app(client, name).json()
                   for name in ('listener1', 'listener2', 'listener1')]
    uid = a['accountId']
    assert client.post(url, json=dict(action='start', accountId=uid)).status_code == 401

    def send(login, action, status=200, **kw):
        headers = {'Authorization': 'Bearer ' + login['token']}
        body = {'action': action, 'accountId': login['accountId'], **kw}
        r = client.post(url, headers=headers, json=body)
        assert r.status_code == status, r.text[:100]
        if status == 200:
            assert 'no-store' in r.headers['cache-control']
        return r.json()

    send(b, 'list', 403, accountId=uid)
    assert not send(a, 'start')['connected']
    (tmp_path / dj.identity(uid, a['device']['id'])).write_text('fake')
    assert send(a, 'start')['connected']
    assert send(other, 'start')['connected']
    assert not send(b, 'start')['connected']
    assert _sign_in(client, username='listener1', password=PASSWORD).status_code == 200
    body = dict(action='start', accountId=uid)
    assert client.post(url, json=body).json()['connected']
    endpoint = '/api/puffdeck/dj'
    monkeypatch.setattr(dj.shutil, 'which', lambda _: 'codex')
    assert client.post(endpoint, json={'action': 'status'}).json() == {'connected': True}
    assert client.post(endpoint, json={'action': 'disconnect'}).status_code == 200
    assert not send(other, 'start')['connected']
    assert not send(a, 'start')['connected']
    client.cookies.clear()
    assert send(a, 'start')['options']['name'] == 'AI DJ'
    for bad in ('  ', 'a' * 33, 'a\u0000b'):
        send(a, 'options', 422, options=dict(name=bad))
    send(a, 'options', options=dict(name='  DJ   Nova  '))
    send(a, 'options', options=dict(personal=False, likes=False))
    assert send(other, 'start')['options']['name'] == 'DJ Nova'
    assert send(b, 'start')['options']['name'] == 'AI DJ'

    async def inspect_prompt(me, cmd, history):
        return {'prompt': dj.prompt(cmd, None, me.user_id)}

    monkeypatch.setattr(dj.jobs, 'request', inspect_prompt)
    for login, expected in ((other, 'DJ Nova'), (b, 'AI DJ')):
        result = client.post('/api/puffdeck/dj',
            headers={'Authorization': 'Bearer ' + login['token']},
            json=dict(action='chat', personal=False, djName='Spoof', _dj_name='Spoof',
                      turns=[dict(role='listener', text='What is your name?')]))
        assert result.status_code == 200
        prompt = result.json()['prompt']
        assert '"djName": "' + expected + '"' in prompt
        assert 'Spoof' not in prompt
    send(a, 'options', options=dict(name='AI DJ', personal=False))
    assert send(other, 'start')['options']['name'] == 'AI DJ'

    assert not send(other, 'start')['options']['personal']
    assert send(b, 'start')['options']['personal']
    key = 'a' * 36
    chat = dict(lines=[dict(text='Late  drive', mine=True),
                       dict(text='Try this', cards=[dict(title='A', artist='B')])],
                draftIndex=1, title='Friday', choices=['More'])
    send(a, 'save', 422, id=key, chat={**chat, 'code': 'never'})
    send(a, 'save', 422, id=key, chat={**chat, 'draftIndex': 2})
    entry = send(a, 'save', id=key, chat=chat)['entry']
    assert entry['title'] == 'Late drive'
    assert send(other, 'list')['chats'] == [entry]
    assert not send(b, 'list')['chats']
    send(b, 'read', 404, id=key)
    send(b, 'delete', 409, id=key, revision=1)
    assert send(other, 'read', id=key)['chat']['lines'][1]['cards'][0]['artist'] == 'B'
    send(other, 'save', id=key, chat=chat, revision=1)
    send(a, 'save', 409, id=key, chat=chat, revision=1)
    send(a, 'delete', 409, id=key, revision=1)
    send(a, 'delete', id=key, revision=2)
    send(other, 'save', 409, id=key, chat=chat, revision=2)
    assert send(other, 'list')['chats'] == []
