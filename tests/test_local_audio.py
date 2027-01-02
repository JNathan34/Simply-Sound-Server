"""Original device audio is never resolved as a Spotify catalog download."""

import io
import shutil
import subprocess
import wave

import pytest

from downtify.metadata import spotify
from downtify.services.state import state
from downtify.web.routes.search import _spotify_details
from tests import test_mobile as mobile

app_dirs = mobile.app_dirs
client = mobile.client

LOCAL = {'uri': 'spotify:local:Test+Artist:Early+Tapes:Demo%3A+One:172'}
TRACK = {'uri': 'spotify:track:123456789abcdef', 'title': 'Other'}
AUDIO = (bytes.fromhex('fffb9000') + bytes(413)) * 100  # empty MP3 frames


def collection(monkeypatch):
    rows = spotify._parse_playlist_tracks({'trackList': [TRACK, LOCAL, TRACK]})
    monkeypatch.setattr(
        spotify, 'playlist_page_from_id', lambda sid: ('My list', '', rows)
    )


def test_mixed_rows(monkeypatch):
    collection(monkeypatch)
    details = _spotify_details('playlist', 'abc')
    assert [x['downtify_track_order'] for x in details['tracks']] == [0, 2]
    assert details['local_files'] == [
        dict(
            name='Demo: One',
            artist='Test Artist',
            album_name='Early Tapes',
            position=1,
            duration_ms=172000,
        )
    ]
    assert not spotify._id_from_uri(LOCAL['uri'])
    rows = spotify.tracks_from_graphql_items([
        {'itemV2': {'__typename': 'LocalTrackResponseWrapper', 'data': LOCAL}}
    ])
    assert rows == []
    assert rows.local_files[0]['name'] == 'Demo: One'


def test_local_duration_prefers_metadata():
    local = {**LOCAL, 'trackDuration': {'totalMilliseconds': 172490}}
    rows = spotify._parse_playlist_tracks({'trackList': [local]})
    assert rows.local_files[0]['duration_ms'] == 172490


def test_multi_file_import_keeps_spotify_slots_and_resolves_once(
    client, monkeypatch
):
    calls = []
    other = {'uri': 'spotify:local:Test+Artist:Early+Tapes:Demo+Two:145'}

    def resolve(sid):
        calls.append(sid)
        return (
            'Demos',
            '',
            spotify._parse_playlist_tracks({
                'trackList': [LOCAL, TRACK, other]
            }),
        )

    # M3U reconciliation has its own independent Spotify metadata cache.
    monkeypatch.setattr(
        spotify, 'playlist_info_and_tracks', lambda sid: ('Demos', [TRACK])
    )
    monkeypatch.setattr(spotify, 'playlist_page_from_id', resolve)
    for position in (2, 0, 2):
        result = client.post(
            '/api/v1/import-audio',
            params=dict(
                kind='playlist',
                sid='abc',
                name='demo.mp3',
                batch='fixture-12',
                position=position,
            ),
            content=AUDIO if position else AUDIO + AUDIO,
            headers={'Content-Type': 'application/octet-stream'},
        )
        assert result.status_code == 200, result.text
    assert calls == ['abc']
    rows = state.playlist_catalog.list_tracks('Demos')
    assert sorted(row['track_order'] for row in rows) == [0, 2]


def post(client, data=AUDIO, kind='playlist', position=1):
    params = dict(kind=kind, sid='abc', name='original.mp3')
    if position is not None:
        params['position'] = position
    return client.post(
        '/api/v1/import-audio',
        params=params,
        content=data,
        headers={'Content-Type': 'application/octet-stream'},
    )


@pytest.mark.parametrize('generate', [True, False])
def test_add_and_retry(client, app_dirs, monkeypatch, generate):
    collection(monkeypatch)
    monkeypatch.setitem(state.settings, 'generate_m3u', generate)
    res = post(client)
    assert res.status_code == 200, res.text
    assert res.json() == {'title': 'Demo: One', 'already_added': False}
    assert post(client).json()['already_added']
    tracks = client.get('/api/v1/library').json()['tracks']
    assert len(tracks) == 1
    assert tracks[0]['title'] == 'Demo: One'
    assert tracks[0]['album'] == 'Early Tapes'
    assert tracks[0]['artist'] == 'Test Artist'
    rows = state.playlist_catalog.list_tracks('My list')
    assert len(rows) == 1
    assert rows[0]['track_order'] == 1
    assert state.track_owners.owners(rows[0]['content_key']) == [1]
    playlists = client.get('/api/v1/playlists').json()
    assert any(
        p['name'] == 'My list' and p['track_ids'] == [tracks[0]['id']]
        for p in playlists
    ), playlists
    assert len(list(app_dirs[0].rglob('*.mp3'))) == 1


def test_local_only_album(client, monkeypatch):
    monkeypatch.setattr(spotify, '_fetch_embed_json', lambda *_: {})
    monkeypatch.setattr(
        spotify,
        '_entity_from',
        lambda _: dict(
            name='Custom', subtitle='First Artist', trackList=[LOCAL]
        ),
    )
    monkeypatch.setattr(
        spotify, '_album_release_date_from_open_page', lambda _: ''
    )
    res = post(client, kind='album', position=0)
    assert res.status_code == 200, res.text
    track = client.get('/api/v1/library').json()['tracks'][0]
    assert track['album'] == 'Custom'
    assert track['track_number'] == 1


def test_missing_from_link(client, monkeypatch):
    collection(monkeypatch)
    assert post(client, position=None).json()['title'] == 'original'
    assert state.playlist_catalog.list_tracks('My list')[0]['track_order'] == 3


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='needs ffmpeg')
def test_pcm_wave_upload(client, app_dirs, monkeypatch):
    collection(monkeypatch)
    stream = io.BytesIO()
    with wave.open(stream, 'wb') as out:
        out.setparams((1, 2, 44100, 0, 'NONE', ''))
        out.writeframes(bytes(88200))
    response = post(client, stream.getvalue())
    assert response.status_code == 200, response.text
    assert len(list(app_dirs[0].rglob('*.flac'))) == 1


def test_oversize(client, monkeypatch):
    collection(monkeypatch)
    monkeypatch.setattr('downtify.services.local_audio.MAX_SIZE', 100)
    assert post(client).status_code == 413


def test_paired_user_owns_uploaded_track(client, monkeypatch):
    collection(monkeypatch)
    auth = state.auth
    owner = auth.users.create('audio-owner', 'correct horse battery')
    _, token = auth.create_device('test-device', user_id=owner['id'])
    client.cookies.clear()
    client.headers['Authorization'] = f'Bearer {token}'
    result = post(client)
    assert result.status_code == 200, result.text
    key = state.playlist_catalog.list_tracks('My list')[0]['content_key']
    assert state.track_owners.owners(key) == [owner['id']]
    assert (
        state.playlist_catalog.playlist_owner_map()['My list'] == owner['id']
    )


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='needs ffmpeg')
@pytest.mark.parametrize('ext', ['flac', 'ogg', 'opus', 'm4a', 'mp3'])
def test_tagged_audio(client, monkeypatch, tmp_path, ext):
    collection(monkeypatch)
    original = tmp_path / ('source.' + ext)
    subprocess.run(
        [
            'ffmpeg',
            '-nostdin',
            '-loglevel',
            'error',
            '-f',
            'lavfi',
            '-i',
            'anullsrc=r=44100:cl=mono',
            '-t',
            '1',
            '-metadata',
            'ARTISTS=Old Artist',
            str(original),
        ],
        check=True,
    )
    res = post(client, original.read_bytes())
    assert res.status_code == 200, res.text
    track = client.get('/api/v1/library').json()['tracks'][0]
    assert track['title'] == 'Demo: One'
    assert track['artist'] == 'Test Artist'


def test_batch_rejects_changed_browser_account(client):
    response = client.post(
        '/api/v1/import-audio',
        params=dict(kind='playlist', sid='abc', name='demo.mp3', account='-1'),
        content=AUDIO,
        headers={'Content-Type': 'application/octet-stream'},
    )
    assert response.status_code == 403
    assert 'Account changed' in response.text


def test_invalid_and_foreign(client, app_dirs, monkeypatch):
    collection(monkeypatch)
    assert post(client, b'').status_code == 400
    assert post(client, b'invalid').status_code == 422
    assert post(client, position=0).status_code == 409
    state.playlist_catalog.ensure_playlist(
        'My list', spotify_id='abc', user_id=82
    )
    assert post(client).status_code == 409
    assert state.playlist_catalog.list_tracks('My list') == []
    assert not list(app_dirs[0].rglob('*.mp3'))
    client.cookies.clear()
    assert post(client).status_code in {401, 403}


def test_standalone_local_file(client):
    def upload(body, **params):
        return client.post(
            '/api/v1/import-audio',
            params=dict(kind='local', sid='device', name='demo.mp3', **params),
            content=body,
            headers={'Content-Type': 'application/octet-stream'},
        )

    assert upload(b'invalid').status_code == 422
    assert upload(AUDIO, position=2).status_code == 400
    first = upload(AUDIO)
    assert first.status_code == 200, first.text
    assert first.json() == {'title': 'demo', 'already_added': False}
    assert upload(AUDIO).json()['already_added']
