"""HTTP routes for signing in, pairing apps and the server's identity.

The rules for who may call what live in :mod:`downtify.auth.core`
(:data:`downtify.auth.core.RULES`); these routes only do the work. Listed in
:mod:`downtify.web.routes`' package docstring with the rest of the API.
"""

from __future__ import annotations

import asyncio
import os
from ipaddress import ip_address
from typing import Any, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    HTTPException,
    Request,
    Response,
)
from fastapi.responses import RedirectResponse
from loguru import logger

from downtify.auth import (
    access,
    browser_login,
    chat,
    dj,
    dj_chats,
    listening,
    preview_friend,
    recovery,
    social,
    wallpapers,
)
from downtify.auth.core import (
    SESSION_COOKIE,
    SESSION_TTL,
    AuthStore,
    Principal,
    RateLimiter,
    clean_device_name,
    client_ip,
    identify_offloop,
    open_principal,
    session_cookie,
    trusted_proxies_from_env,
)
from downtify.auth.oidc import clean_oidc_username
from downtify.auth.users import (
    MIN_PASSWORD_LENGTH,
    ROLE_ADMIN,
    PendingApproval,
    UserError,
)
from downtify.core.server_identity import server_info
from downtify.core.server_port import (
    MAX_PORT,
    MIN_PORT,
    PortError,
    can_restart,
    clean_port,
    in_docker,
    locked_by,
    port_available,
    request_restart,
    resolve_port,
)
from downtify.services import activity as activity_service
from downtify.player.account_stats import period_for
from downtify.services import state as app_state
from downtify.services import subsonic as subsonic_service

router = APIRouter()

_TRUSTED = trusted_proxies_from_env()
_OIDC_STATE_COOKIE = 'downtify_oidc_state'
_OIDC_TTL_SECONDS = 600


def _store() -> AuthStore:
    if app_state.state.auth is None:
        raise HTTPException(status_code=500, detail='Sign-in is not ready')
    return app_state.state.auth


def _ip(request: Request) -> str:
    return client_ip(request.scope, _TRUSTED)


def _principal(request: Request) -> Optional[Principal]:
    return (request.scope.get('state') or {}).get('principal')


def _me(request: Request) -> Principal:
    """The signed-in user making *request* (the middleware made sure
    there is one)."""

    principal = _principal(request)
    if principal is None or not principal.user_id:
        raise HTTPException(status_code=401, detail='Sign in required')
    return principal


def _listener(request: Request) -> Principal:
    me = _me(request)
    if _store().auth_disabled or me.kind not in ('device', 'session'):
        # A 401 revokes the Android pairing, even for unrelated playback.
        raise HTTPException(403, 'Profiles require individual accounts')
    return me


@router.post('/api/puffdeck/upload/{peer}')
async def upload_message(request: Request, peer: int):
    uid = _listener(request).user_id
    db = _store().users.db
    await asyncio.to_thread(preview_friend.check_upload, db, uid, peer)
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > chat.MAX_FILE:
            raise HTTPException(413)
        payload.extend(chunk)
    return await asyncio.to_thread(preview_friend.upload, db, uid, peer, bytes(payload))


@router.get('/api/puffdeck/media/{key}')
def message_media(request: Request, key: int):
    uid = _listener(request).user_id
    media, content = preview_friend.download(_store().users.db, uid, key)
    return Response(
        content,
        media_type=media,
        headers={
            'Cache-Control': 'private, no-store',
            'X-Content-Type-Options': 'nosniff',
            'Content-Disposition': 'attachment',
        },
    )


@router.post('/api/puffdeck/wallpaper/{owner}/{name}')
async def upload_wallpaper(request: Request, owner: int, name: str):
    if _listener(request).user_id != owner:
        raise HTTPException(403)
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > wallpapers.MAX_BYTES:
            raise HTTPException(413)
        payload.extend(chunk)
    await asyncio.to_thread(
        wallpapers.upload, _store().users.db, owner, name, bytes(payload)
    )
    return Response(status_code=204)


@router.get('/api/puffdeck/wallpaper/{owner}/{name}')
def download_wallpaper(request: Request, owner: int, name: str):
    if _listener(request).user_id != owner:
        raise HTTPException(403)
    return Response(
        wallpapers.download(_store().users.db, owner, name),
        media_type='application/octet-stream',
        headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'},
    )


@router.post('/api/puffdeck/account')
def sound_account(
    request: Request, response: Response, cmd: listening.AccountRequest
):
    response.headers['Cache-Control'] = 'private, no-store'
    uid = _listener(request).user_id
    return listening.command(_store().users.db, app_state.state, uid, cmd)


def _dj_listener(request):
    from dataclasses import replace

    me = _listener(request)
    if me.kind == 'session':
        cookie = request.cookies.get(SESSION_COOKIE)
        if not cookie:
            raise HTTPException(403)
        me = replace(me, device_id=dj.identity(me.user_id, 'web/' + cookie))
    dj.migrate(_store(), me.user_id)
    return me


@router.post('/api/puffdeck/dj/chats')
def dj_archive(request: Request, response: Response, cmd: dj_chats.Command):
    response.headers['Cache-Control'] = 'private, no-store'
    return dj_chats.command(_store().users.db, _dj_listener(request), cmd)


@router.post('/api/puffdeck/dj')
async def personal_dj(request: Request, response: Response, cmd: dj.Mix):
    response.headers['Cache-Control'] = 'private, no-store'
    me = await asyncio.to_thread(_dj_listener, request)
    if cmd.action in {'chat', 'ask', 'mix'}:
        cmd._dj_name = await asyncio.to_thread(dj_chats.dj_name, _store().users.db, me.user_id)
    return await dj.jobs.request(me, cmd, app_state.state.play_history)


@router.post('/api/puffdeck')
def sound_social(request: Request, response: Response, cmd: social.Command):
    response.headers['Cache-Control'] = 'private, no-store'
    me = _listener(request)
    if cmd.action == 'leaderboard':
        social.require(cmd.days in {0, 7, 30}, 422)
        history = app_state.state.play_history
        social.require(history is not None, 503)
        members = _store().users.social.leaderboard_members(me.user_id)
        totals = history.leaderboard_totals(
            [m['id'] for m in members], period_for(cmd.days, cmd.offsetMinutes).since
        )
        for member in members:
            member['mine'] = member['id'] == me.user_id
            member['plays'], member['seconds'] = totals.get(member['id'], (0, 0))
        members.sort(key=lambda m: (-m['plays'], m['name'].casefold(), m['id']))
        previous = None
        for place, member in enumerate(members, 1):
            if previous != member['plays']:
                rank = place
            member['rank'] = rank
            previous = member['plays']
        return {'leaderboard': members}

    result = _store().users.social.command(
        me.user_id, me.username, cmd, app_state.state.now_playing
    )
    # The social command has already checked reciprocal friendship.
    profile = result.get('profile')
    history = app_state.state.play_history
    # Only presence() can grant access to this specific friend's history.
    card = result.get('profileActivity')
    if card and not card['playing'] and card['id'] != preview_friend.PEER and history is not None:
        card.update(history.last_song(card['id']))
    owner = cmd.peer or me.user_id
    if (
        profile
        and owner != preview_friend.PEER
        and history is not None
        and (owner == me.user_id or profile['shareStats'])
    ):
        profile['totals'] = history.profile_totals(owner)
    return result


def _own_device(request: Request, device_id: str) -> dict[str, Any]:
    """*device_id*, when the user may manage it (theirs, or anyone's for
    an admin); else 404."""

    me = _me(request)
    device = _store().get_device(device_id)
    if (
        device is None
        or device.get('revoked_at')
        or (not me.is_admin and int(device['user_id']) != me.user_id)
    ):
        raise HTTPException(status_code=404, detail='Device not found')
    return device


def _is_https(request: Request) -> bool:
    if request.url.scheme == 'https':
        return True
    peer = request.client.host if request.client else ''
    forwarded = request.headers.get('x-forwarded-proto', '')
    return bool(
        _TRUSTED
        and forwarded.lower() == 'https'
        and any(_in(peer, net) for net in _TRUSTED)
    )


def _in(address: str, network: Any) -> bool:
    try:
        return ip_address(address) in network
    except ValueError:
        return False


def _set_session(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        samesite='lax',
        secure=_is_https(request),
        path='/',
    )


def _too_many(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail='Too many attempts. Try again later.',
        headers={'Retry-After': str(retry_after)},
    )


async def _json(request: Request) -> dict[str, Any]:
    try:
        payload = await request.json()
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


# ── Server identity ─────────────────────────────────────────────────────


@router.get('/api/server/info')
def get_server_info() -> dict[str, Any]:
    """Who this server is and what it can do - public, for an app to
    check an address before it has credentials."""

    identity = app_state.state.identity
    if identity is None:
        raise HTTPException(status_code=503, detail='Starting up')
    transcoder = getattr(app_state.state, 'transcoder', None)
    result = server_info(
        identity,
        version=app_state.state.version,
        require_sign_in=not (
            app_state.state.auth and app_state.state.auth.auth_disabled
        ),
        password_sign_in=bool(
            app_state.state.auth
            and not app_state.state.auth.auth_disabled
            and getattr(app_state.state, 'local_login_enabled', True)
        ),
        transcoding=transcoder.capability() if transcoder else None,
    )
    result['library_only'] = (
        app_state.state.settings.get('library_only') is True
    )
    result['capabilities']['playlist_editing'] = True
    result['capabilities']['playlist_delete'] = True
    result['capabilities']['social'] = result['require_sign_in']
    if result['capabilities'].get('password_sign_in'):
        result['capabilities']['account_requests'] = requests_enabled()
        result['capabilities']['signup_verification'] = True
        result['capabilities']['password_reset'] = recovery.enabled()
    return result


@router.patch('/api/server')
async def update_server(request: Request) -> dict[str, Any]:
    """Rename the server (``{name}``) - what apps and LAN discovery show."""

    identity = app_state.state.identity
    if identity is None:
        raise HTTPException(status_code=503, detail='Starting up')
    payload = await _json(request)
    try:
        await asyncio.to_thread(identity.set_name, payload.get('name'))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    announcer = getattr(app_state.state, 'discovery', None)
    if announcer is not None:
        await announcer.update(identity.name)
    return get_server_info()


def _port_status() -> dict[str, Any]:
    identity = app_state.state.identity
    listen = app_state.state.listen or {}
    saved = identity.port if identity else None
    current = int(listen.get('port') or 0)
    source = str(listen.get('source') or 'default')
    # What the next start would use, with the environment as it is now.
    cli = current if source == '--port' else None
    next_port, next_source = resolve_port(cli, saved)
    return {
        'port': current,
        'saved': saved,
        'next': next_port,
        'locked_by': locked_by(next_source),
        'in_docker': in_docker(),
        'can_restart': can_restart(),
        'min': MIN_PORT,
        'max': MAX_PORT,
    }


@router.get('/api/server/port')
def get_server_port() -> dict[str, Any]:
    """The port the server listens on and the one it starts on next:
    ``{port, saved, next, locked_by, in_docker, can_restart, min, max}``.
    ``locked_by`` names what chose the port instead of Settings
    (``DOWNTIFY_PORT``, ``PORT`` or ``--port``), ``''`` when nothing."""

    if app_state.state.identity is None:
        raise HTTPException(status_code=503, detail='Starting up')
    return _port_status()


@router.put('/api/server/port')
async def set_server_port(request: Request) -> dict[str, Any]:
    """Choose the port: ``{port, restart}``. Saved for the next start;
    ``restart: true`` restarts the server on it right away (the response
    comes first). ``409`` when the environment or the command line sets
    the port, or the port is taken."""

    identity = app_state.state.identity
    if identity is None:
        raise HTTPException(status_code=503, detail='Starting up')
    status = _port_status()
    if status['locked_by']:
        raise HTTPException(
            status_code=409,
            detail=f'The port is set by {status["locked_by"]}',
        )
    payload = await _json(request)
    try:
        port = clean_port(payload.get('port'))
    except PortError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    host = str((app_state.state.listen or {}).get('host') or '0.0.0.0')
    if port != status['port'] and not await asyncio.to_thread(
        port_available, host, port
    ):
        raise HTTPException(
            status_code=409, detail=f'Port {port} is already in use'
        )
    await asyncio.to_thread(identity.set_port, port)
    await activity_service.log_activity(
        request, 'settings_changed', 'port', {'keys': ['port']}
    )
    restart = bool(payload.get('restart')) and port != status['port']
    if restart and can_restart():
        logger.warning('Port changed to {}: restarting', port)
        # After this response has gone out.
        asyncio.get_running_loop().call_later(0.5, request_restart)
    else:
        restart = False
        logger.info('Port {} saved for the next start', port)
    return {**_port_status(), 'restarting': restart}


# ── Status, sign in and out ─────────────────────────────────────────────


def _status_reads(
    store: AuthStore, principal: Optional[Principal], bad: bool
) -> tuple[
    Optional[Principal],
    Optional[dict[str, Any]],
    Optional[dict[str, Any]],
    Any,
]:
    """The database reads ``GET /api/auth/status`` needs, run on a worker
    thread: who the request is when sign-in is off, the account, the
    paired device's name and the signed-out notice."""

    if principal is None and not bad:
        principal = open_principal(store)
    user = None
    device = None
    if principal is not None:
        user = store.users.get(principal.user_id)
        if principal.kind == 'device':
            found = store.get_device(principal.device_id)
            device = {
                'id': principal.device_id,
                'name': (found or {}).get('name'),
            }
    notice = None if principal or store.auth_disabled else store.users.notice()
    return principal, user, device, notice


@router.get('/api/auth/status')
async def auth_status(request: Request) -> dict[str, Any]:
    """Who this request is signed in as.

    ``signed_in`` is what the web app checks before showing the sign-in
    page; ``via`` is ``session`` (a browser), ``device`` (a paired app) or
    ``null``; ``user`` is ``{id, username, role, default_password}``.
    ``notice`` (only while signed out) is the one-time "accounts are
    here" message for a server upgraded from a version without them:
    ``{username, password}`` - ``password`` is ``null`` when the old
    sign-in password was kept.
    """

    store = _store()
    principal, bad = await identify_offloop(request.scope, store, _ip(request))
    principal, user, device, notice = await asyncio.to_thread(
        _status_reads, store, principal, bad
    )
    return {
        'require_sign_in': not store.auth_disabled,
        'auth_disabled': store.auth_disabled,
        'local_login_enabled': bool(
            getattr(app_state.state, 'local_login_enabled', True)
            and not store.auth_disabled
        ),
        'oidc_enabled': bool(
            getattr(app_state.state, 'oidc', None) and not store.auth_disabled
        ),
        'account_requests': requests_enabled()
        and not store.auth_disabled
        and getattr(app_state.state, 'local_login_enabled', True),
        'signup_verification': True,
        'browser_login': not store.auth_disabled and getattr(app_state.state, 'local_login_enabled', True),
        'password_reset': recovery.enabled() and not store.auth_disabled
        and getattr(app_state.state, 'local_login_enabled', True),
        'min_password_length': MIN_PASSWORD_LENGTH,
        'signed_in': principal is not None,
        'via': principal.kind if principal else None,
        'user': user,
        'device': device,
        'notice': notice,
    }


def _oidc_callback_uri(request: Request) -> str:
    provider = getattr(app_state.state, 'oidc', None)
    if provider is None:
        raise HTTPException(status_code=404, detail='OIDC is not configured')
    return provider.config.redirect_uri or str(
        request.url_for('oidc_callback')
    )


def _oidc_failure() -> RedirectResponse:
    return RedirectResponse('/?auth_error=oidc', status_code=303)


@router.get('/api/auth/oidc', name='oidc_login')
async def oidc_login(request: Request) -> Response:
    """Start the OIDC Authorization Code flow with PKCE."""

    store = _store()
    provider = getattr(app_state.state, 'oidc', None)
    if provider is None or store.auth_disabled:
        raise HTTPException(status_code=404, detail='OIDC is not enabled')
    try:
        authorization_url, state = await provider.begin(
            _oidc_callback_uri(request)
        )
    except Exception as exc:
        logger.warning('OIDC authorization could not start: {}', exc)
        raise HTTPException(
            status_code=503, detail='Identity provider is unavailable'
        ) from exc
    response = RedirectResponse(authorization_url, status_code=303)
    response.set_cookie(
        _OIDC_STATE_COOKIE,
        state,
        max_age=_OIDC_TTL_SECONDS,
        httponly=True,
        samesite='lax',
        secure=_is_https(request),
        path='/api/auth/oidc',
    )
    return response


@router.get('/api/auth/oidc/callback', name='oidc_callback')
async def oidc_callback(request: Request) -> Response:
    """Validate the provider response and create a local web session."""

    provider = getattr(app_state.state, 'oidc', None)
    store = _store()
    if provider is None or store.auth_disabled:
        raise HTTPException(status_code=404, detail='OIDC is not enabled')
    state = request.query_params.get('state', '')
    cookie_state = request.cookies.get(_OIDC_STATE_COOKIE, '')
    code = request.query_params.get('code', '')
    if request.query_params.get('error') or not code:
        response = _oidc_failure()
        response.delete_cookie(_OIDC_STATE_COOKIE, path='/api/auth/oidc')
        return response
    try:
        claims, asserted_username, role = await provider.authenticate(
            code=code,
            state=state,
            cookie_state=cookie_state,
            callback_uri=_oidc_callback_uri(request),
        )
        username = clean_oidc_username(
            asserted_username, provider.config.issuer, claims['sub']
        )
        user = await asyncio.to_thread(
            store.users._get_or_create_oidc_user,
            provider.config.issuer,
            claims['sub'],
            username,
            role,
        )
    except Exception as exc:
        logger.warning('OIDC sign-in rejected: {}', exc)
        response = _oidc_failure()
        response.delete_cookie(_OIDC_STATE_COOKIE, path='/api/auth/oidc')
        return response

    ip = _ip(request)
    await asyncio.to_thread(store.users.record_login, user['id'], ip)
    if user['role'] == ROLE_ADMIN:
        await asyncio.to_thread(store.users.clear_notice)
    if app_state.state.activity is not None:
        await asyncio.to_thread(
            app_state.state.activity.record,
            'login',
            user_id=user['id'],
            username=user['username'],
            client=activity_service.client_label(request, None),
            ip=ip,
        )
    token = await asyncio.to_thread(
        store.create_session,
        user['id'],
        ip,
        request.headers.get('user-agent', ''),
    )
    response = RedirectResponse('/', status_code=303)
    response.delete_cookie(_OIDC_STATE_COOKIE, path='/api/auth/oidc')
    _set_session(response, request, token)
    return response


async def _login_user(store, username, password):
    try:
        return await asyncio.to_thread(store.users.authenticate, username, password)
    except PendingApproval as exc:
        raise HTTPException(status_code=403, detail='pending_approval') from exc


@router.post('/api/auth/login')
async def login(request: Request, response: Response) -> dict[str, Any]:
    """Sign a browser in: ``{username, password}`` -> ``{signed_in,
    user}``. Rate-limited per address."""

    store = _store()
    if store.auth_disabled:
        raise HTTPException(
            status_code=409,
            detail='Sign-in is turned off (DOWNTIFY_DISABLE_AUTH)',
        )
    if not getattr(app_state.state, 'local_login_enabled', True):
        raise HTTPException(
            status_code=409,
            detail='Password sign-in is turned off '
            '(DOWNTIFY_DISABLE_LOCAL_LOGIN)',
        )
    ip = _ip(request)
    wait = app_state.state.login_limiter.retry_after(ip)
    if wait:
        raise _too_many(wait)
    payload = await _json(request)
    username = str(payload.get('username') or '').strip()[:254]
    password = str(payload.get('password') or '')
    user = await _login_user(store, username, password)
    log = app_state.state.activity
    if user is None:
        app_state.state.login_limiter.fail(ip)
        logger.warning('Sign-in: wrong username or password from {}', ip)
        if log is not None:
            await asyncio.to_thread(
                log.record,
                'login_failed',
                username=username,
                summary=username,
                client=activity_service.client_label(request, None),
                ip=ip,
            )
        raise HTTPException(
            status_code=401, detail='Wrong username or password'
        )
    if 'link_email' in payload:
        if username.casefold() != user['username'].casefold():
            raise HTTPException(422, 'Use your original username to link an email.')
        try:
            await asyncio.to_thread(
                access.link_email, store.users, user['id'], payload['link_email']
            )
        except UserError as exc:
            raise HTTPException(422, str(exc)) from exc
    app_state.state.login_limiter.reset(ip)
    token = await asyncio.to_thread(
        store.create_session,
        user['id'],
        ip,
        request.headers.get('user-agent', ''),
    )
    await asyncio.to_thread(store.users.record_login, user['id'], ip)
    if user['role'] == ROLE_ADMIN:
        # An admin has seen the server with accounts: the notice is done.
        await asyncio.to_thread(store.users.clear_notice)
    if log is not None:
        await asyncio.to_thread(
            log.record,
            'login',
            user_id=user['id'],
            username=user['username'],
            client=activity_service.client_label(request, None),
            ip=ip,
        )
    _set_session(response, request, token)
    return {'signed_in': True, 'user': user}


@router.post('/api/auth/logout')
async def logout(request: Request, response: Response) -> dict[str, Any]:
    """End this browser's session (a no-op for one that has none)."""

    token = session_cookie(request.scope)
    store = app_state.state.auth
    if token and store is not None:
        user = await asyncio.to_thread(store.session_user, token)
        await asyncio.to_thread(store.end_session, token)
        log = app_state.state.activity
        if user is not None and log is not None:
            await asyncio.to_thread(
                log.record,
                'logout',
                user_id=user['id'],
                username=user['username'],
                client=activity_service.client_label(request, None),
                ip=_ip(request),
            )
    response.delete_cookie(SESSION_COOKIE, path='/')
    response.delete_cookie(_OIDC_STATE_COOKIE, path='/api/auth/oidc')
    return {'signed_in': False}


# ── Paired devices ──────────────────────────────────────────────────────


@router.get('/api/auth/devices')
def list_devices(request: Request) -> list[dict[str, Any]]:
    """The user's paired devices - everyone's for an admin (each with
    ``user_id`` and ``username``)."""

    me = _me(request)
    return _store().list_devices(None if me.is_admin else me.user_id)


@router.patch('/api/auth/devices/{device_id}')
async def rename_device(device_id: str, request: Request) -> dict[str, Any]:
    store = _store()
    await asyncio.to_thread(_own_device, request, device_id)
    payload = await _json(request)
    if not await asyncio.to_thread(
        store.rename_device, device_id, str(payload.get('name') or '')
    ):
        raise HTTPException(status_code=404, detail='Device not found')
    found = await asyncio.to_thread(store.get_device, device_id)
    return found or {}


@router.delete('/api/auth/devices/{device_id}')
async def revoke_device(device_id: str, request: Request) -> dict[str, Any]:
    """Unpair a device: its token and signed URLs stop working and its
    WebSocket is closed."""

    store = _store()
    device = await asyncio.to_thread(_own_device, request, device_id)
    if not await asyncio.to_thread(store.revoke_device, device_id):
        raise HTTPException(status_code=404, detail='Device not found')
    await app_state.state.connections.close_device(device_id)
    await activity_service.log_activity(
        request,
        'device_unpaired',
        str(device.get('name') or device_id),
        {'device_id': device_id, 'owner': device.get('username')},
    )
    logger.info('Unpaired device {}', device_id)
    return {'id': device_id, 'revoked': True}


@router.post('/api/auth/revoke-all')
async def revoke_all(response: Response) -> dict[str, Any]:
    """Sign out everything: every user's devices and browsers (this one
    too) and every signed URL. Admins only."""

    await asyncio.to_thread(_store().revoke_everything)
    await app_state.state.connections.close_device('')
    for user in await asyncio.to_thread(_store().users.list):
        await app_state.state.connections.close_user(user['id'])
    response.delete_cookie(SESSION_COOKIE, path='/')
    logger.warning('Signed out every device and browser')
    return {'revoked': True}


# ── Subsonic apps ───────────────────────────────────────────────────────


@router.get('/api/auth/subsonic')
def subsonic_info(request: Request) -> dict[str, Any]:
    """What a Subsonic app needs besides a password: ``{enabled,
    online_search, username, path}`` - ``path`` (``/rest``) is where the
    API answers; apps want this server's address, without it."""

    me = _me(request)
    return {
        'enabled': subsonic_service.enabled(),
        'online_search': subsonic_service.online_search_enabled(),
        'username': me.username,
        'path': '/rest',
    }


@router.post('/api/auth/subsonic')
async def create_subsonic_password(request: Request) -> dict[str, Any]:
    """A new Subsonic app password for the signed-in user (``{name}``,
    the app it is for): ``{device, username, password}``. Shown once;
    the app is listed and revoked with the paired apps."""

    me = _me(request)
    if not subsonic_service.enabled():
        raise HTTPException(
            status_code=403, detail='The Subsonic API is turned off'
        )
    credentials = app_state.state.subsonic_credentials
    if credentials is None:
        raise HTTPException(status_code=503, detail='Starting up')
    payload = await _json(request)
    name = clean_device_name(payload.get('name') or '') or 'Subsonic app'
    device, password = await asyncio.to_thread(
        credentials.create, me.user_id, name, _ip(request)
    )
    await activity_service.log_activity(
        request,
        'device_paired',
        name,
        {'device_id': device.get('id'), 'platform': 'Subsonic'},
    )
    logger.info('Made a Subsonic app password for user {}', me.username)
    return {'device': device, 'username': me.username, 'password': password}


# ── Pairing ─────────────────────────────────────────────────────────────


@router.post('/api/auth/pairing', include_in_schema=False)
@router.get('/api/auth/pairing/{pairing_id}', include_in_schema=False)
@router.delete('/api/auth/pairing/{pairing_id}', include_in_schema=False)
@router.post('/api/auth/pair', include_in_schema=False)
def retired_pairing():
    raise HTTPException(410, 'Pairing has been retired. Sign in with email and password.')


_signup_limit = RateLimiter(limit=25, window=900)
_signup_send = RateLimiter(limit=5, window=900)
_username_limit = RateLimiter(limit=30, window=60)


def requests_enabled():
    return os.getenv('SIMPLY_ACCOUNT_REQUESTS', 'true').strip().lower() in {
        '1',
        'true',
        'yes',
    }


def _require_accounts():
    if _store().auth_disabled or not getattr(
        app_state.state, 'local_login_enabled', True
    ):
        raise HTTPException(403, 'Accounts are disabled')


def _limit(request, limiter):
    ip = _ip(request)
    wait = limiter.retry_after(ip)
    if wait:
        raise _too_many(wait)
    limiter.fail(ip)


_browser_starts = RateLimiter(limit=30, window=120)


@router.post('/api/auth/browser/start')
async def start_browser_login(request: Request, response: Response):
    _require_accounts()
    _limit(request, _browser_starts)
    response.headers['Cache-Control'] = 'no-store'
    data = await _json(request)
    return browser_login.logins.start(request.headers, data.get('zone'))


@router.post('/api/auth/browser/phone')
async def answer_browser_login(request: Request, response: Response):
    _require_accounts()
    me = _me(request)
    if me.kind != 'device' or not me.device_id:
        raise HTTPException(403, 'Open Simply Sound on your phone.')
    response.headers['Cache-Control'] = 'no-store'
    data = await _json(request)
    return browser_login.logins.phone(data.get('scan'), me, data.get('action'))


@router.post('/api/auth/browser/poll')
async def finish_browser_login(request: Request, response: Response):
    _require_accounts()
    response.headers['Cache-Control'] = 'no-store'
    data = await _json(request)
    state, item = browser_login.logins.exchange(
        data.get('scan'), data.get('secret'), data.get('cancel') is True,
    )
    if item is not None:
        store = _store()
        ip = _ip(request)
        if await asyncio.to_thread(store.session_user, session_cookie(request.scope)):
            raise HTTPException(409, 'This browser is already signed in.')
        token = await asyncio.to_thread(
            store.create_session, item.user_id, ip, request.headers.get('user-agent', ''),
            approved_by=item.device_id,
        )
        if not token:
            raise HTTPException(410, 'Approval expired.')
        await asyncio.to_thread(store.users.record_login, item.user_id, ip)
        log = app_state.state.activity
        if log is not None:
            user = await asyncio.to_thread(store.users.get, item.user_id)
            await asyncio.to_thread(
                log.record, 'login', user_id=item.user_id, username=(user or {}).get('username', ''),
                client=activity_service.client_label(request, None), ip=ip,
            )
        _set_session(response, request, token)
    return {'state': state}


_reset_send = RateLimiter(limit=10, window=900)
_reset_confirm = RateLimiter(limit=25, window=900)


async def _recovery_input(request, limiter):
    _require_accounts()
    if not recovery.enabled():
        raise HTTPException(503, 'Email recovery is unavailable. Contact the server owner.')
    _limit(request, limiter)
    payload = await _json(request)
    try:
        email = access.clean_email(payload.get('email'))
    except UserError as exc:
        raise HTTPException(422, str(exc)) from exc
    return email, payload


@router.post('/api/auth/password-reset/request', status_code=202)
async def request_reset(request: Request, tasks: BackgroundTasks):
    email, _ = await _recovery_input(request, _reset_send)
    # Both the lookup and email run after the identical public response.
    tasks.add_task(recovery.codes.issue, _store().users, email)
    return {'accepted': True}


@router.post('/api/auth/password-reset/confirm')
async def confirm_reset(request: Request, tasks: BackgroundTasks):
    email, data = await _recovery_input(request, _reset_confirm)
    code, password = data.get('code'), data.get('password')
    if not isinstance(code, str) or not isinstance(password, str):
        raise HTTPException(422, 'Enter the code and a new password.')
    try:
        user_id = await asyncio.to_thread(
            recovery.codes.confirm, _store().users, email, code, password
        )
    except UserError as exc:
        raise HTTPException(422, str(exc)) from exc
    if user_id is None:
        raise HTTPException(400, 'Invalid or expired code. Check your email or request a new code.')
    tasks.add_task(recovery.deliver, email)
    await app_state.state.connections.close_user(user_id)
    return {'reset': True}


def _require_signup():
    _require_accounts()
    if not requests_enabled():
        raise HTTPException(403, 'Requests are closed')


@router.post('/api/auth/signup/username')
async def check_username(request: Request):
    _require_signup()
    _limit(request, _username_limit)
    payload = await _json(request)
    try:
        available = await asyncio.to_thread(
            access.username_available, _store().users, payload.get('username')
        )
    except UserError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'available': available}


@router.post('/api/auth/signup/code', status_code=202)
async def signup_code(request: Request):
    _require_signup()
    _limit(request, _signup_send)
    if not recovery.enabled():
        raise HTTPException(503, 'Email verification is unavailable. Contact the server owner.')
    try:
        wait = await asyncio.to_thread(access.send_signup_code, _store().users, await _json(request))
    except UserError as exc:
        raise HTTPException(422, str(exc)) from exc
    if wait is None:
        raise HTTPException(503, 'Could not send the code. Check your email address and try again later.')
    if wait:
        raise _too_many(wait)
    return {'accepted': True}


@router.post('/api/auth/signup', status_code=202)
async def request_account(request: Request):
    _require_signup()
    _limit(request, _signup_limit)
    payload = await _json(request)
    if 'code' not in payload:
        raise HTTPException(422, 'Email verification is required. Update Simply Sound or reload the sign-up page.')
    try:
        await asyncio.to_thread(access.request_access, _store().users, payload)
    except access.InvalidSignupCode as exc:
        raise HTTPException(400, str(exc)) from exc
    except UserError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'pending': True}


@router.get('/api/users/requests')
def account_requests():
    _require_accounts()
    return access.pending(_store().users)


@router.post('/api/users/requests/{key}/{decision}')
def decide_request(key: str, decision: str):
    _require_accounts()
    if decision not in {'approve', 'decline'}:
        raise HTTPException(400, 'Unknown decision')
    try:
        access.decide(_store().users, key, decision == 'approve')
    except UserError as exc:
        raise HTTPException(409, str(exc)) from exc
    logger.info('Account request {}: {}', key, decision)
    return {'ok': True}


@router.post('/api/auth/token')
async def sign_in_device(request: Request) -> dict[str, Any]:
    """An app signs in with a username and password and gets its device
    token: ``{username, password, device_name, platform}`` -> ``{token,
    device, server, user}``.
    The device belongs to that user.

    Public and rate-limited per address together with ``POST
    /api/auth/login``, so switching between the two doesn't buy more
    tries. ``409`` while sign-in is turned off: contact the administrator.
    """

    store = _store()
    if store.auth_disabled:
        raise HTTPException(
            status_code=409,
            detail='Sign-in is turned off (DOWNTIFY_DISABLE_AUTH)',
        )
    if not getattr(app_state.state, 'local_login_enabled', True):
        raise HTTPException(
            status_code=409,
            detail='Password sign-in is turned off '
            '(DOWNTIFY_DISABLE_LOCAL_LOGIN)',
        )
    ip = _ip(request)
    wait = app_state.state.login_limiter.retry_after(ip)
    if wait:
        raise _too_many(wait)
    payload = await _json(request)
    username = str(payload.get('username') or '').strip()[:254]
    password = str(payload.get('password') or '')
    user = await _login_user(store, username, password)
    log = app_state.state.activity
    client = clean_device_name(payload.get('device_name'))
    if user is None:
        app_state.state.login_limiter.fail(ip)
        logger.warning('App sign-in: wrong username or password from {}', ip)
        if log is not None:
            await asyncio.to_thread(
                log.record,
                'login_failed',
                username=username,
                summary=username,
                client=client,
                ip=ip,
            )
        raise HTTPException(
            status_code=401, detail='Wrong username or password'
        )
    app_state.state.login_limiter.reset(ip)
    await asyncio.to_thread(store.users.record_login, user['id'], ip)
    if log is not None:
        await asyncio.to_thread(
            log.record,
            'login',
            user_id=user['id'],
            username=user['username'],
            client=client,
            ip=ip,
        )
    return await _new_device(payload, user, ip)


async def _new_device(
    payload: dict[str, Any],
    user: dict[str, Any],
    ip: str,
) -> dict[str, Any]:
    """Make the device an app asked for (``device_name``, ``platform`` in
    *payload*) for *user*, tell their pages and the activity log, and
    answer with its token - shown here once and never stored."""

    store = _store()
    device, token = await asyncio.to_thread(
        store.create_device,
        str(payload.get('device_name') or ''),
        str(payload.get('platform') or ''),
        ip,
        user['id'],
    )
    await app_state.state.connections.send_user(
        user['id'],
        {'type': 'device_paired', 'device': device},
    )
    log = app_state.state.activity
    if log is not None:
        await asyncio.to_thread(
            log.record,
            'device_paired',
            user_id=user['id'],
            username=user['username'],
            summary=str(device.get('name') or ''),
            detail={'device_id': device.get('id')},
            client=str(device.get('name') or ''),
            ip=ip,
        )
    logger.info('Paired device {} ({})', device.get('name'), device.get('id'))
    identity = app_state.state.identity
    return {
        'token': token,
        'device': {'id': device.get('id'), 'name': device.get('name')},
        'server': {
            'server_id': identity.server_id if identity else '',
            'name': identity.name if identity else '',
        },
        'accountId': user['id'],
        'user': {'username': user['username'], 'role': user['role']},
    }


@router.post('/api/auth/ws-ticket')
def ws_ticket(request: Request) -> dict[str, Any]:
    """A single-use ticket (60 s) for opening the WebSocket as
    ``/api/ws?client_id=…&ticket=…``, for a client that can't send an
    ``Authorization`` header with the handshake."""

    return {'ticket': app_state.state.ws_tickets.create(_me(request))}
