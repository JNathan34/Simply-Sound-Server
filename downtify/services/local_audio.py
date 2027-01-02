"""Add original audio from the user's device to a Spotify collection."""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path

import mutagen
from fastapi import HTTPException, Request

from downtify.downloads import disk_guard
from downtify.library.cache_keys import file_content_key
from downtify.library.catalog import merge_library_listing_file
from downtify.library.paths_cache import invalidate_library_paths_cache
from downtify.services import playlist_sync, quota, user_folders
from downtify.services import state as app_state
from downtify.services.state import state
from downtify.tagging.metadata_edit import edit_file, validate_changes
from downtify.web import deps

MAX_SIZE = 96 * 1024 * 1024
_FORMATS = {
    'MP3': '.mp3',
    'FLAC': '.flac',
    'MP4': '.m4a',
    'OggVorbis': '.ogg',
    'OggOpus': '.opus',
}
_publish = threading.Lock()
_slots = asyncio.Semaphore(3)

# Keep one verified track list per multi-file selection. A long import should
# not fetch the same playlist again for every song or change order mid-batch.
_batches = OrderedDict()
_batch_lock = threading.Lock()


def _batch_source(resolve, kind, sid, uid, batch):
    if not batch or len(batch) > 64 or not batch.replace('-', '').isalnum():
        return resolve(kind, sid)
    key = (uid, kind, sid, batch)
    with _batch_lock:
        now = time.monotonic()
        while _batches and next(iter(_batches.values()))[0] <= now:
            _batches.popitem(last=False)
        if key in _batches:
            return _batches[key][1]
    source = resolve(kind, sid)
    # Retain only slot metadata and the last catalog position, never audio.
    compact = {
        k: source[k]
        for k in ('name', 'kind', 'subtitle', 'spotify_id', 'local_files')
        if k in source
    }
    compact['last_order'] = max(
        (
            item.get('downtify_track_order', i)
            for i, item in enumerate(source['tracks'])
        ),
        default=-1,
    )
    with _batch_lock:
        _batches.setdefault(key, (time.monotonic() + 600, compact))
        while len(_batches) > 32:
            _batches.popitem(last=False)
        return _batches[key][1]


def _tags(source, position, fallback):
    album = source['kind'] == 'album'
    local = next(
        (
            t
            for t in source.get('local_files', [])
            if t['position'] == position
        ),
        {},
    )
    if position is not None and not local:
        raise HTTPException(
            409, 'The track list changed. Open the link again.'
        )
    tags = {
        'title': local.get('name') or fallback,
        'artist': local.get('artist'),
        'album': local.get('album_name'),
    }
    if album:
        tags.update(album=source['name'], album_artist=source['subtitle'])
        if position is not None:
            tags['track_number'] = position + 1
    return {k: v for k, v in tags.items() if v}


def _pcm_to_flac(staged):
    """Keep lossless PCM while making the title and artist portable."""
    target = staged.with_suffix('.flac')
    with staged.open('rb') as handle:
        subprocess.run(
            [
                'ffmpeg',
                '-nostdin',
                '-v',
                'error',
                '-protocol_whitelist',
                'pipe',
                '-f',
                'wav',
                '-i',
                'pipe:0',
                '-map',
                '0:a:0',
                '-c:a',
                'flac',
                '-fs',
                str(MAX_SIZE + 1),
                str(target),
            ],
            stdin=handle,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=90,
        )
    if target.stat().st_size > MAX_SIZE:
        raise HTTPException(413, 'Converted audio exceeds 96 MB')
    return target


def _prepare(staged, source, position, fallback):
    try:
        audio = mutagen.File(staged)
        if type(audio).__name__ == 'WAVE':
            if audio.info.audio_format != 1:
                raise ValueError()
            staged = _pcm_to_flac(staged)
            audio = mutagen.File(staged)
        suffix = _FORMATS.get(type(audio).__name__)
        if not suffix or not (0 < audio.info.length <= 24 * 3600):
            raise ValueError()
        # The input filename never determines the type or destination.
        path = staged.with_suffix(suffix)
        if staged != path:
            staged.rename(path)
        easy = mutagen.File(path, easy=True)
        tags = _tags(source, position, fallback)
        if position is None:
            if easy.get('title'):
                tags.pop('title', None)
            if (
                source['kind'] == 'album'
                and not easy.get('artist')
                and source['subtitle']
            ):
                tags['artist'] = source['subtitle']
        if tags:
            edit_file(path, validate_changes(tags))
        audio = mutagen.File(path, easy=True)
        return path, str((audio.get('title') or [fallback])[0])
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            422,
            'Choose a valid MP3, FLAC, M4A, PCM WAV, Ogg or Opus audio file.',
        ) from exc


def _playlist_slot(source, uid, name, stored, position):
    catalog = state.playlist_catalog
    if catalog is None:
        raise HTTPException(503, 'Playlists are unavailable')
    names = catalog.playlist_owner_map()
    if any(
        n.casefold() == name.casefold() and (n != name or owner != uid)
        for n, owner in names.items()
    ) or (
        state.manual_playlist_owners
        and state.manual_playlist_owners.owner(name) is not None
    ):
        raise HTTPException(
            409, 'A different playlist already uses this name.'
        )
    if position is None:
        rows = catalog.list_tracks(name)
        position = next(
            (r['track_order'] for r in rows if r['filename'] == stored),
            None,
        )
        if position is None:
            orders = [source.get('last_order', -1)]
            orders.extend(
                item.get('downtify_track_order', i)
                for i, item in enumerate(source.get('tracks', []))
            )
            orders += [i['position'] for i in source.get('local_files', [])]
            orders += [r['track_order'] for r in rows]
            position = max(orders, default=-1) + 1
    return position


def _save(staged, source, position, fallback, uid, root):
    path, title = _prepare(staged, source, position, fallback)
    with path.open('rb') as handle:
        digest = hashlib.file_digest(handle, 'sha256').hexdigest()
    sid = source['spotify_id']
    playlist = source['kind'] == 'playlist'
    name = source['name'].strip()
    if not name or len(name) > 500 or '\x00' in name:
        raise HTTPException(422, 'Missing or invalid collection name')
    folder = user_folders.folder_for(uid)
    if user_folders.active() and not folder:
        raise HTTPException(503, 'Account folder unavailable')
    directory = root / (folder or '') / 'Imports'
    if not directory.resolve().is_relative_to(root) or directory.is_symlink():
        raise HTTPException(409, 'Invalid import directory')
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / f'import-{uid}-{digest}{path.suffix}'
    stored = dest.relative_to(root).as_posix()
    with _publish:
        if playlist:
            position = _playlist_slot(source, uid, name, stored, position)
        if dest.is_symlink():
            raise HTTPException(409, 'File conflict')
        exists = dest.is_file()
        if not exists:
            if (
                state.storage_quotas is not None
                and state.storage_quotas.any_set()
            ):
                remaining = quota.storage_status(uid)['remaining']
                if remaining is not None and path.stat().st_size > remaining:
                    raise HTTPException(507, 'Not enough account storage')
            os.link(path, dest)
        key = file_content_key(dest)
        claimed = False
        try:
            if not key:
                raise HTTPException(503, 'Could not register this file')
            claimed = state.track_owners.add(key, uid, stored)
            if playlist:
                state.playlist_catalog.add_local_file(
                    name, sid, uid, stored, key, position
                )
        except Exception as exc:
            if not exists:
                dest.unlink(missing_ok=True)
                if claimed:
                    state.track_owners.remove(key, uid)
            if isinstance(exc, PermissionError):
                raise HTTPException(
                    409, 'A different playlist already uses this name.'
                ) from exc
            raise
        merge_library_listing_file(app_state.library_context(), stored)
        invalidate_library_paths_cache()
    return {'title': title, 'already_added': exists}


async def import_audio(
    request: Request,
    kind: str,
    sid: str,
    position: int | None,
    name: str,
    resolve,
):
    uid = deps.request_user_id(request)
    if not uid:
        raise HTTPException(403, 'Sign in to import audio')
    account = request.query_params.get('account')
    if account is not None and account != str(uid):
        raise HTTPException(403, 'Account changed. Reopen this playlist.')
    if state.downloader is None or state.track_owners is None:
        raise HTTPException(503, 'Library not ready')
    if (
        request.headers.get('content-type', '').split(';')[0]
        != 'application/octet-stream'
    ):
        raise HTTPException(415, 'Expected an audio upload')
    standalone = kind == 'local' and sid == 'device' and position is None
    if not standalone and (
        kind not in {'playlist', 'album'}
        or not sid.isascii()
        or not sid.isalnum()
    ):
        raise HTTPException(400, 'Invalid Spotify collection')
    await quota.ensure_storage_quota(request)
    root = Path(state.downloader.download_dir).resolve()
    fallback = Path(name.replace('\\', '/')).stem.strip() or 'Imported track'
    async with _slots:
        try:
            batch = request.query_params.get('batch')
            if standalone:
                source = dict(kind='local', name='Local Files', spotify_id='')
            else:
                source = await asyncio.to_thread(
                    _batch_source, resolve, kind, sid, uid, batch
                )
        except Exception as exc:
            raise HTTPException(
                502, 'Could not verify the Spotify collection. Try again.'
            ) from exc
        reserve = disk_guard.min_free_gb(state.settings) * disk_guard.GB
        space = shutil.disk_usage(root).free
        if space < reserve + MAX_SIZE * 3:
            raise HTTPException(507, 'Not enough server storage')
        # Staging stays on the destination filesystem, outside the library scan.
        with tempfile.TemporaryDirectory(
            dir=root, prefix='.local-audio-'
        ) as tmp:
            staged = Path(tmp) / 'original.downtify-upgrade.part'
            size = 0
            with staged.open('xb') as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_SIZE:
                        raise HTTPException(
                            413, 'Choose a file smaller than 96 MB'
                        )
                    out.write(chunk)
            if not size:
                raise HTTPException(400, 'The selected file is empty')
            result = await asyncio.to_thread(
                _save, staged, source, position, fallback, uid, root
            )
        if kind == 'playlist':
            await playlist_sync.schedule_playlist_refresh_after_download(
                {source['name'].strip()}, wait=True
            )
            invalidate_library_paths_cache()
        return result
