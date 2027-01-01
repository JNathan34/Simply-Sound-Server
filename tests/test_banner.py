import base64
from io import BytesIO

import pytest
from fastapi import HTTPException
from PIL import Image

from downtify.auth import banner


def fixture():
    frames = []
    for shade in ['red', 'blue']:
        frame = Image.new('RGB', (40, 24), 'white')
        frame.paste(shade, (20, 8, 40, 16))
        frames.append(frame)
    output = BytesIO()
    frames[0].save(
        output,
        'GIF',
        save_all=True,
        append_images=frames[1:],
        duration=[100, 320],
        loop=2,
        comment=b'private',
    )
    return base64.b64encode(output.getvalue()).decode('ascii')


def crop():
    return banner.BannerCrop(
        left=20, top=8, width=20, height=8, fullWidth=40, fullHeight=24
    )


def test_crop_every_frame_and_loop():
    result = banner.animated_banner(fixture(), crop())
    with Image.open(BytesIO(base64.b64decode(result))) as image:
        assert image.format == 'GIF'
        assert image.size == (20, 8)
        assert image.n_frames == 2
        assert image.info['loop'] == 0
        assert 'comment' not in image.info
        assert image.info['duration'] == 100
        assert image.convert('RGB').getpixel((0, 0)) == (255, 0, 0)
        image.seek(1)
        assert image.info['duration'] == 320
        assert image.convert('RGB').getpixel((19, 7)) == (0, 0, 255)


@pytest.mark.parametrize(
    ('field', 'value'), [('left', 21), ('height', 2), ('fullWidth', 42)]
)
def test_reject_false_crop(field, value):
    with pytest.raises(HTTPException) as exc:
        banner.animated_banner(
            fixture(), crop().model_copy(update={field: value})
        )
    assert exc.value.status_code == 422


@pytest.mark.parametrize(
    'limit', ['MAX_FRAMES', 'MAX_PIXELS', 'MAX_BYTES', 'MAX_SAVED']
)
def test_bounds(monkeypatch, limit):
    monkeypatch.setattr(banner, limit, 1)
    with pytest.raises(HTTPException) as exc:
        banner.animated_banner(fixture(), crop())
    assert exc.value.status_code == 413


def test_bad_bytes():
    with pytest.raises(HTTPException) as exc:
        banner.animated_banner('R0lGODlhYmFk', crop())
    assert exc.value.status_code == 422
