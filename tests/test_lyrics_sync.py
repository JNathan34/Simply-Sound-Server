"""Synthetic non-musical timing fixtures for the playback alignment path."""

import math
import shutil
import wave
from array import array

import pytest

from downtify.tagging import lyrics
from downtify.tagging import lyrics_sync as sync

TIMES = (
    1800,
    4400,
    6600,
    9120,
    11000,
    14760,
    16800,
    19120,
    21800,
    24960,
    26720,
    29040,
    33800,
    36400,
    40240,
    42560,
    47320,
    50200,
    53400,
    55520,
    58320,
    60000,
    63440,
    67000,
    70480,
    74720,
    79320,
)
TEXT = '\n'.join(lyrics._lrc_time(t, True) + ' Cue' for t in TIMES)


def levels(shift=0, rate=1, times=TIMES):
    data = [-35.0] * 2400
    for time in times:
        i = round((time * rate + shift) / 40)
        data[i : i + 16] = [-17.0] * 16
    return data


@pytest.mark.parametrize('delay', [0, 640, 6400, -1440, 13640])
def test_shift(delay):
    shift, rate = sync._fit(TIMES, levels(delay))
    assert abs(shift - delay) <= 40
    assert rate == 1


def test_drift_across_track():
    shift, rate = sync._fit(TIMES, levels(3400, 1.032))
    assert max(abs(t * (rate - 1.032) + shift - 3400) for t in TIMES) < 100


def test_reject_ambiguous_or_local_matches():
    for data in (
        [-70.0] * 2100,
        levels(4000, times=TIMES[:9]),
        levels(times=range(0, 94000, 1000)),
    ):
        assert sync._fit(TIMES, data) == (0, 1.0)


def test_subsecond_word_cues_and_offset():
    text = '[offset:100]\n[00:01.100][00:31.100]<00:01.100>A <00:01.600>B'
    assert sync._starts(text + '\n[00:05.00]') == (1000, 31000)
    assert lyrics.shift_lrc(text, 1000, rate=1.02) == (
        '[00:02.020][00:32.620]<00:02.020>A <00:02.530>B'
    )


def test_reuse_invalidate_and_manual_save(tmp_path, monkeypatch):
    path = tmp_path / 'test.mp3'
    path.write_bytes(b'')
    sidecar = path.with_suffix('.lrc')
    sidecar.write_text(TEXT)
    calls = []

    def measure(_path):
        calls.append(True)
        return levels(4400)

    monkeypatch.setattr(sync, '_levels', measure)
    for _ in range(2):
        result = sync.playback_lyrics(path)
        assert result['synced'].startswith('[00:06.200]')
        assert result['auto_timed'] is True
    assert sidecar.read_text() == TEXT
    assert len(calls) == 1
    path.write_bytes(b'replaced')
    sync.playback_lyrics(path)
    assert len(calls) == 2
    sidecar.write_text(lyrics.shift_lrc(TEXT, 800))
    sync.playback_lyrics(path)
    assert len(calls) == 3
    lyrics.shift_track_lyrics(path, 500, from_playback=True)
    assert '[00:06.700]' in sync.playback_lyrics(path)['synced']
    assert len(calls) == 3


def test_missing_decoder_and_plain_text(tmp_path, monkeypatch):
    path = tmp_path / 'test.mp3'
    path.touch()
    monkeypatch.setenv('PATH', '')
    assert sync.alignment(path, TEXT) == (0, 1.0)
    assert sync.alignment(path, 'no stamps') == (0, 1.0)


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='no ffmpeg')
def test_ffmpeg_integration(tmp_path):
    path = tmp_path / 'signal.wav'
    with wave.open(str(path), 'wb') as wav:
        wav.setparams((1, 2, 8000, 0, 'NONE', 'NONE'))
        samples = array('h', [0]) * (96 * 8000)
        pulse = array(
            'h', [int(9800 * math.sin(i * 0.55)) for i in range(3200)]
        )
        for t in TIMES:
            i = (t + 4800) * 8
            samples[i : i + 3200] = pulse
        wav.writeframes(samples.tobytes())
    path.with_suffix('.lrc').write_text(TEXT)
    assert sync.playback_lyrics(path)['synced'].startswith('[00:06.600]')


@pytest.mark.parametrize(
    'wrong', [None, ('Signal (Live)', 190), ('Signal', 202)]
)
def test_lookup_prefers_the_actual_cut(wrong, monkeypatch):
    def get(url, **kwargs):
        def hit(name, duration):
            return dict(
                trackName=name,
                artistName='Signal Artist',
                duration=duration,
                syncedLyrics=str(duration),
            )

        if url.endswith('/get'):
            if not wrong:
                return lyrics.httpx.Response(404)
            return lyrics.httpx.Response(200, json=hit(*wrong))
        return lyrics.httpx.Response(
            200,
            json=[
                hit('Signal (Remix)', 190),
                hit('Signal', 201),
                hit('Signal', 191),
            ],
        )

    monkeypatch.setattr(lyrics.httpx, 'get', get)
    result = lyrics._fetch_lrclib(
        dict(name='Signal', artists=['Signal Artist'], duration=190)
    )
    assert result.synced == '191'
