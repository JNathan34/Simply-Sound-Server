"""Private video metadata. Only the listener's browser accesses the media."""

import re
from urllib.parse import urlsplit

from downtify.auth.users import UserError, UserStore

_EXTENSIONS = ('.mp4', '.webm', '.m4v', '.mov')
_PROVIDER_PAGES = (
    'youtube.com',
    'youtu.be',
    'youtube-nocookie.com',
    'vimeo.com',
    'spotify.com',
    'music.apple.com',
    'dailymotion.com',
    'tiktok.com',
)


def clean_url(value: object) -> str:
    """Allow an empty string for removal, or a permanent direct HTTPS link."""
    invalid = UserError(
        'Use a direct HTTPS video URL without credentials, query or fragment.'
    )
    if not isinstance(value, str):
        raise invalid
    url = value.strip()
    if not url:
        return ''
    if len(url) > 2048 or re.search(
        r'[\s\x00-\x1f\x7f\ud800-\udfff\\?#]|%(?![0-9a-fA-F]{2})', url
    ):
        raise invalid
    try:
        parts = urlsplit(url)
        host = (
            (parts.hostname or '')
            .encode('idna')
            .decode('ascii')
            .rstrip('.')
            .lower()
        )
        port = parts.port
    except ValueError as exc:
        raise invalid from exc
    if (
        parts.scheme != 'https'
        or not host
        or parts.username is not None
        or parts.netloc.endswith(':')
        or (
            ']' in parts.netloc
            and not re.fullmatch(
                r'\[[0-9a-fA-F:.]+\](?::[0-9]+)?', parts.netloc
            )
        )
        or port == 0
        or not re.fullmatch(r'[a-zA-Z0-9.:-]+', host)
        or any(
            host == domain or host.endswith('.' + domain)
            for domain in _PROVIDER_PAGES
        )
        or not parts.path.lower().endswith(_EXTENSIONS)
    ):
        raise invalid
    return url


def read(users: UserStore, user_id: int, file: str) -> str:
    with users.db.connect() as conn:
        row = conn.execute(
            'SELECT url FROM sound_video_links WHERE user_id=? AND file=?',
            (user_id, file),
        ).fetchone()
    return row['url'] if row else ''


def save(users: UserStore, user_id: int, file: str, value: object) -> str:
    url = clean_url(value)
    with users.db.connect() as conn:
        if url:
            conn.execute(
                """INSERT INTO sound_video_links (user_id,file,url) VALUES (?,?,?)
                   ON CONFLICT (user_id,file) DO UPDATE SET url=excluded.url""",
                (user_id, file, url),
            )
        else:
            conn.execute(
                'DELETE FROM sound_video_links WHERE user_id=? AND file=?',
                (user_id, file),
            )
    return url
