"""Decode untrusted GIFs into a bounded, metadata-free, looping profile banner."""

import base64
import math
import threading
from io import BytesIO

from fastapi import HTTPException
from PIL import Image
from pydantic import BaseModel, Field

MAX_BYTES = 8 * 1024 * 1024
MAX_ENCODED = 4 * ((MAX_BYTES + 2) // 3)
MAX_SAVED = 2 * 1024 * 1024
MAX_FRAMES = 180
MAX_PIXELS = 60_000_000
_encoders = threading.BoundedSemaphore(2)


class BannerCrop(BaseModel):
    left: int = Field(ge=0, le=2048)
    top: int = Field(ge=0, le=2048)
    width: int = Field(gt=0, le=2048)
    height: int = Field(gt=0, le=2048)
    fullWidth: int = Field(gt=0, le=2048)
    fullHeight: int = Field(gt=0, le=2048)

    def box(self, size):
        right = self.left + self.width
        bottom = self.top + self.height
        if (
            size != (self.fullWidth, self.fullHeight)
            or right > self.fullWidth
            or bottom > self.fullHeight
            or abs(self.width - self.height * 2.5) > 2
        ):
            raise HTTPException(422, 'Invalid crop')
        return self.left, self.top, right, bottom


def _inspect(image):
    size = image.size
    pixels = image.width * image.height
    if max(size) > 2048 or pixels > 2_097_152:
        raise HTTPException(413, 'GIF dimensions are too large')
    for index in range(MAX_FRAMES + 1):
        try:
            image.seek(index)
        except EOFError:
            image.seek(0)
            return index
        if image.size != size or (index + 1) * pixels > MAX_PIXELS:
            raise HTTPException(413, 'GIF is too large')
    raise HTTPException(413, 'Too many GIF frames')


def _render(image, count, box, width):
    frames, times = [], []
    for index in range(count):
        image.seek(index)
        # Pillow composites partial updates and applies disposal before each seek.
        region = image.convert('RGBA').crop(box)
        region = region.resize(
            (width, max(1, round(width / 2.5))), Image.Resampling.LANCZOS
        )
        rgb = Image.new('RGB', region.size, '#091618')
        rgb.paste(region, mask=region.getchannel('A'))
        frames.append(
            rgb.quantize(colors=256, method=Image.Quantize.FASTOCTREE)
        )
        times.append(max(20, int(image.info.get('duration') or 100)))
    buf = BytesIO()
    frames[0].save(
        buf,
        'GIF',
        save_all=True,
        append_images=frames[1:],
        duration=times,
        loop=0,
        disposal=1,
        optimize=False,
    )
    return buf.getvalue()


def animated_banner(encoded, crop):
    if not _encoders.acquire(blocking=False):
        raise HTTPException(429, 'Banner processing is busy')
    try:
        data = base64.b64decode(encoded, validate=True)
        if len(data) > MAX_BYTES:
            raise HTTPException(413)
        with Image.open(BytesIO(data), formats=['GIF']) as image:
            box = crop.box(image.size)
            count = _inspect(image)
            # Bound total intermediate memory even for very long, noisy animations.
            width = min(crop.width, 800, math.isqrt(25_000_000 // count))
            for _ in range(3):
                result = _render(image, count, box, width)
                if len(result) <= MAX_SAVED:
                    return base64.b64encode(result).decode('ascii')
                width = max(
                    1, int(width * math.sqrt(MAX_SAVED / len(result)) * 0.88)
                )
            raise HTTPException(413, 'Try a shorter animation')
    except (
        ValueError,
        OSError,
        EOFError,
        IndexError,
        SyntaxError,
        Image.DecompressionBombError,
    ) as exc:
        raise HTTPException(422, 'Invalid GIF') from exc
    finally:
        _encoders.release()
