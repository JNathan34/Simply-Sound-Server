"""Playback-only timing from local audio. Never store audio or change tags."""

from __future__ import annotations

import math
import statistics
import subprocess
import threading
from functools import lru_cache
from pathlib import Path

from downtify.tagging import lyrics

# Each point is the level in the vocal range over 40 ms of the mono mix.
_FRAME = 40
_LIMIT = 20_000 // _FRAME
_WORKERS = threading.BoundedSemaphore(2)
_UNCHANGED = (0, 1.0)


def _levels(path: Path) -> list[float]:
    # Only level metadata comes back from ffmpeg. Limit work even for long
    # files, disable network input and keep playback independent of analysis.
    filters = (
        'aformat=channel_layouts=mono,aresample=8000,'
        'highpass=f=340,lowpass=f=3400,asetnsamples=n=320,'
        'astats=metadata=1:reset=1:measure_perchannel=none:'
        'measure_overall=RMS_level,'
        'ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-'
    )
    result = subprocess.run(  # noqa: S603
        [
            'ffmpeg',
            '-nostdin',
            '-v',
            'error',
            '-threads',
            '1',
            '-format_whitelist',
            'mp3,mov,mp4,m4a,3gp,3g2,mj2,flac,ogg,wav,aac,matroska,webm,asf',
            '-protocol_whitelist',
            'file,pipe',
            '-t',
            '480',
            '-i',
            str(path),
            '-map',
            '0:a:0',
            '-filter_threads',
            '1',
            '-af',
            filters,
            '-f',
            'null',
            '-',
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=True,
    )
    return [
        max(-70.0, min(0.0, float(line.split(b'=')[-1])))
        for line in result.stdout.splitlines()
        if line.startswith(b'lavfi.astats.Overall.RMS_level=')
    ]


def _starts(text: str) -> tuple[int, ...]:
    offset = 0
    starts = set()
    for line in text.lstrip('\ufeff').splitlines():
        header = lyrics._LRC_OFFSET.match(line)
        if header:
            offset += int(header[1])
            continue
        tags = lyrics._LRC_LEADING_TAGS.match(line)
        if not tags:
            continue
        words = lyrics._LRC_WORD.sub('', line[tags.end() :]).strip()
        if not any(char.isalnum() for char in words):
            continue
        for m in lyrics._LRC_TIME.finditer(tags[1]):
            starts.add(lyrics.timestamp_ms(m))
    return tuple(sorted(ms - offset for ms in starts))


def _onsets(levels: list[float]) -> list[float]:
    # Compare sustained energy either side of a cue. A single drum transient
    # or one unusually loud entry must not determine the whole track's sync.
    out = [0.0] * len(levels)
    for i in range(10, len(levels) - 10):
        before = sorted(levels[i - 10 : i])[4]
        after = sorted(levels[i : i + 10])[5]
        if after > -50:
            fine = sorted(levels[i : i + 4])[1] - sorted(levels[i - 4 : i])[2]
            # Reward both the phrase and the syllable. Penalise falling
            # energy so a beat at the end of a phrase is less attractive.
            out[i] = (
                0.44 * min(9, max(-6, after - before))
                + 0.41 * min(9, max(-6, fine))
                + 0.15 * min(9, max(-4, levels[i] - levels[i - 1]))
            )
    return out


def _fit(starts: tuple[int, ...], levels: list[float]) -> tuple[int, float]:
    """Require independent evidence across the recording, not just its intro."""
    points = _onsets(levels)
    cues = [x for x in starts if 0 <= x < len(points) * _FRAME + 20_000]
    if len(cues) < 10 or cues[-1] - cues[0] < 30_000:
        return _UNCHANGED
    if len(cues) > 90:
        cues = [cues[i * len(cues) // 90] for i in range(90)]
    # Padding avoids rewarding offsets that discard difficult lines.
    pad = _LIMIT + math.ceil(cues[-1] * 0.05 / _FRAME) + 2
    points = [0.0] * pad + points + [0.0] * (pad + _LIMIT)
    n = len(cues)
    pivot = cues[n // 2]
    baseline = [pad + round(x / _FRAME) for x in cues]

    def scan(rate: float) -> tuple[float, int, float]:
        indices = [
            pad + round((pivot + (x - pivot) * rate) / _FRAME) for x in cues
        ]
        scores = [
            sum(points[i + d] for i in indices) / n
            for d in range(-_LIMIT, _LIMIT + 1)
        ]
        best = max(scores)
        return best, scores.index(best) - _LIMIT, rate

    steady = scan(1.0)

    # Treat other offsets as the track's noise floor. Compare splits too:
    # regular beats often give several equally good but false alignments.
    def confident(candidate: tuple[float, int, float]) -> bool:
        score, delta, rate = candidate
        if score < 1.7 or (rate == 1 and abs(delta) < 4):
            return False
        proposed = [
            pad + round((pivot + (x - pivot) * rate) / _FRAME) + delta
            for x in cues
        ]
        if proposed[0] < pad - 3 or proposed[-1] >= pad + len(levels):
            return False
        rivals = [
            sum(points[i + d] for i in proposed) / n
            for d in range(-_LIMIT, _LIMIT + 1, 2)
            if abs(d) > 7
        ]
        floor = statistics.mean(rivals)
        sigma = statistics.pstdev(rivals)
        threshold = 3.5 if rate == 1 else 6
        if score < floor + threshold * sigma or score < max(rivals) * 1.20:
            return False
        before = sum(points[i] for i in baseline) / n
        if score < before + max(0.6, 2.5 * sigma):
            return False
        for part in range(3):
            group = proposed[part * n // 3 : (part + 1) * n // 3]
            if sum(points[i] for i in group) / len(group) < floor + sigma:
                return False
            if sum(points[i] > floor + sigma for i in group) * 3 < len(group):
                return False
        return True

    fixed = (steady[1] * _FRAME, 1.0) if confident(steady) else _UNCHANGED
    if (
        steady[0] < 0.3
        or steady[0] > 6
        or n < 18
        or cues[-1] - cues[0] < 60_000
    ):
        return fixed
    # For a different-speed master, find a coarse slope then refine locally.
    # Prefer a simple translation unless a slope explains substantially more.
    best = max(scan(1 + i / 250) for i in range(-12, 13) if i)
    best = max(scan(best[2] + i / 2000) for i in range(-4, 5))
    if best[0] < steady[0] * 1.25 or not confident(best):
        return fixed
    return round(best[1] * _FRAME + pivot * (1 - best[2])), best[2]


@lru_cache(maxsize=512)
def _cached(path: Path, mtime: int, size: int, starts: tuple[int, ...]):
    if not _WORKERS.acquire(timeout=1):
        raise TimeoutError
    try:
        return _fit(starts, _levels(path))
    finally:
        _WORKERS.release()


def alignment(path: Path, text: str) -> tuple[int, float]:
    if not text or len(text) > 256_000 or '[ss:manual]' in text:
        return _UNCHANGED
    try:
        starts = _starts(text)
        if not 10 <= len(starts) <= 600 or starts[-1] - starts[0] < 30_000:
            return _UNCHANGED
        stat = path.stat()
        return _cached(path, stat.st_mtime_ns, stat.st_size, starts)
    except (OSError, ValueError, subprocess.SubprocessError):
        return _UNCHANGED


def playback_lyrics(path: Path) -> dict[str, str | bool]:
    result = lyrics.read_track_lyrics(path)
    original = result['synced']
    shift, rate = alignment(path, original)
    if (shift, rate) != _UNCHANGED:
        return {
            'plain': result['plain'],
            'synced': lyrics.shift_lrc(original, shift, rate=rate),
            'auto_timed': True,
        }
    return {**result}
