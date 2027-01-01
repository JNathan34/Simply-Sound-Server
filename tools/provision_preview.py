"""Offline provisioning for an opt-in preview friend on a SQLite server.

Run from the repository root with python -m tools.provision_preview --help.
Never take the target account or asset paths from an HTTP request.
"""

import argparse
import base64
import json
import sqlite3
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from downtify.auth import chat, preview_friend
from downtify.auth.social import picture
from downtify.core.db.core import as_database

ROTATION_SIZE = 12


def catalog_for(library, owner, base):
    # Only use tracks on the requested listener's own playlists.
    with sqlite3.connect(
        library.resolve().as_uri() + '?mode=ro', uri=True
    ) as db:
        owned = {
            r[0]
            for r in db.execute(
                'SELECT name FROM playlists WHERE user_id=?', (owner,)
            )
        }
        counts = Counter()
        tracks = []
        for key, raw in db.execute(
            'SELECT track_id,row_json FROM sync_tracks '
            'WHERE deleted_at IS NULL ORDER BY track_id'
        ):
            track = json.loads(raw)
            names = owned.intersection(track.get('playlists') or [])
            if not names:
                continue
            counts.update(names)
            if (
                track.get('title')
                and track.get('artist')
                and track.get('has_cover')
            ):
                tracks.append(
                    dict(
                        id=key,
                        title=track['title'],
                        artist=track['artist'],
                        album=track.get('album'),
                        album_id=track.get('album_id'),
                        duration=max(
                            30, min(600, round(track.get('duration') or 180))
                        ),
                    )
                )
    # Choose a recognisable opening set, then vary artists and track lengths.
    priority = {'espresso': 0, 'cruel summer': 1, 'as it was': 2}
    tracks.sort(
        key=lambda t: (priority.get(t['title'].casefold(), 3), t['id'])
    )
    picks = {}
    for song in tracks:
        picks.setdefault(song['artist'].casefold(), song)
        if len(picks) == ROTATION_SIZE:
            break
    names = sorted(counts, key=lambda n: (len(n), n))
    lists = [dict(name=n, count=counts[n]) for n in names[:2]]
    return dict(songs=list(picks.values()), lists=lists, base=base.rstrip('/'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--data', type=Path, required=True, help='Server database folder'
    )
    parser.add_argument(
        '--media',
        type=Path,
        required=True,
        help='Folder with avatar.jpg, banner.jpg, photo.jpg, '
        'meters.gif and meters.mp4',
    )
    parser.add_argument('--owner', type=int, required=True)
    parser.add_argument('--username', required=True)
    parser.add_argument('--server', required=True)
    args = parser.parse_args()
    url = urlsplit(args.server)
    if (
        url.scheme != 'https'
        or not url.hostname
        or any((url.username, url.password, url.query, url.fragment))
    ):
        parser.error('Specify the HTTPS address used by the paired app')
    auth = args.data / 'downtify_auth.db'
    if not auth.is_file():
        parser.error('Account database missing')
    catalog = catalog_for(
        args.data / 'downtify_library.db', args.owner, args.server
    )

    def photo(file, width, height):
        encoded = base64.b64encode((args.media / file).read_bytes()).decode(
            'ascii'
        )
        return picture(encoded, width, height)

    avatar, thumb = photo('avatar.jpg', 256, 256)
    banner, _ = photo('banner.jpg', 1200, 480)
    attachments = []
    for file in ('photo.jpg', 'meters.gif', 'meters.mp4'):
        blob = (args.media / file).read_bytes()
        if len(blob) > chat.MAX_FILE:
            parser.error('Attachment too large')
        attachments.append((*chat.inspect_media(blob), blob))
    if [item[0] for item in attachments] != ['photo', 'gif', 'video']:
        parser.error('Expected a photo, GIF and video')
    database = as_database(auth, 'auth')
    with database.transaction(lock=True) as conn:
        account = conn.execute(
            'SELECT username FROM users WHERE id=?', (args.owner,)
        ).fetchone()
        if not account or account['username'] != args.username:
            parser.error('Owner id and username must match the same account')
        preview_friend.init(conn)
        preview_friend.install(
            conn, args.owner, catalog, avatar, thumb, banner, attachments
        )
        print(
            'Private preview ready:',
            len(catalog['songs']),
            'songs,',
            len(catalog['lists']),
            'playlists',
        )


if __name__ == '__main__':
    main()
