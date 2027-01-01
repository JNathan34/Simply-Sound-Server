"""Two-minute browser sign-in requests. Only the browser holds the exchange secret."""

from __future__ import annotations

import re
import secrets
import threading
import time
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

from downtify.auth.activity import describe_user_agent

TTL = 120


def _zone(value):
    if not isinstance(value, str) or not re.fullmatch(
        r'[a-zA-Z0-9_+/-]{1,64}', value
    ):
        return ''
    try:
        return ZoneInfo(value).key
    except (ValueError, ZoneInfoNotFoundError):
        return ''


@dataclass
class Request:
    secret: str
    number: str
    device: str
    country: str
    zone: str
    expires: float
    state: str = 'waiting'
    device_id: str = ''
    user_id: int = 0


class BrowserLogins:
    def __init__(self):
        self.pending = {}
        self.lock = threading.Lock()

    def start(self, headers, zone):
        country = headers.get('cf-ipcountry', '')
        if not re.fullmatch('[A-Z]{2}', country) or country == 'XX':
            country = ''
        item = Request(
            secret=secrets.token_urlsafe(32),
            number=f'{secrets.randbelow(10000):04d}',
            device=describe_user_agent(headers.get('user-agent', '')[:512])
            or 'Web browser',
            country=country,
            zone=_zone(zone),
            expires=time.monotonic() + TTL,
        )
        with self.lock:
            now = time.monotonic()
            self.pending = {
                k: v for k, v in self.pending.items() if v.expires > now
            }
            if len(self.pending) >= 512:
                raise HTTPException(429, 'Try again later.')
            scan = secrets.token_urlsafe(32)
            self.pending[scan] = item
        return {
            'scan': scan,
            'secret': item.secret,
            'number': item.number,
            'seconds': TTL,
        }

    def _get(self, scan):
        item = self.pending.get(scan) if isinstance(scan, str) else None
        if not item or item.expires <= time.monotonic():
            raise HTTPException(
                410, 'Request expired. Generate a new QR code.'
            )
        return item

    def phone(self, scan, principal, action):
        with self.lock:
            item = self._get(scan)
            if item.state != 'waiting':
                raise HTTPException(410, 'Request already answered.')
            if action == 'preview':
                return dict(
                    device=item.device,
                    number=item.number,
                    country=item.country,
                    zone=item.zone,
                    seconds=max(0, int(item.expires - time.monotonic())),
                )
            if action == 'approve':
                item.user_id = principal.user_id
                item.device_id = principal.device_id
                item.state = 'approved'
            elif action == 'deny':
                item.state = 'denied'
            else:
                raise HTTPException(400, 'Invalid action.')
            return {'state': item.state}

    def exchange(self, scan, secret, cancel):
        with self.lock:
            item = self._get(scan)
            if (
                not isinstance(secret, str)
                or not secret.isascii()
                or not secrets.compare_digest(item.secret, secret)
            ):
                raise HTTPException(403, 'Invalid browser.')
            if cancel or item.state != 'waiting':
                del self.pending[scan]
            if cancel:
                return 'cancelled', None
            return item.state, item if item.state == 'approved' else None


logins = BrowserLogins()
