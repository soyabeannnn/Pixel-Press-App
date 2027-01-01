import io

import pytest
from PIL import Image

from imaging import open_checked, process


def make(mode="RGB", size=(2000, 1000), fmt="PNG", color=None, **options):
    out = io.BytesIO()
    Image.new(mode, size, color or 0).save(out, fmt, **options)
    return out.getvalue()


def load(data):
    img = Image.open(io.BytesIO(data))
    img.load()
    return img


def test_png_becomes_1080_wide_watermarked_jpeg():
    source = make(color=(200, 30, 30))
    plain, _ = process(source, width=1080, fmt="JPEG")
    marked, extension = process(source, width=1080, fmt="JPEG", watermark="PixelPress")
    img = load(marked)
    assert (extension, img.format, img.size) == ("jpg", "JPEG", (1080, 540))
    assert img.tobytes() != load(plain).tobytes()


def test_text_file_is_rejected():
    with pytest.raises(ValueError, match="Only JPEG"):
        open_checked(b"this is not an image")


def test_unsupported_and_huge_images_are_rejected():
    with pytest.raises(ValueError, match="Only JPEG"):
        open_checked(make(fmt="GIF", mode="P"))
    with pytest.raises(ValueError, match="too large"):
        open_checked(make(mode="1", size=(6000, 4001)))


def test_never_enlarges_and_keeps_format():
    out, extension = process(make(size=(100, 50), fmt="WEBP"), width=500)
    assert extension == "webp" and load(out).size == (100, 50)


def test_phone_rotation_is_applied():
    exif = Image.Exif()
    exif[0x0112] = 6
    out, _ = process(make(size=(400, 200), fmt="JPEG", exif=exif))
    assert load(out).size == (200, 400)


def test_transparency_is_kept_in_png_and_white_in_jpeg():
    source = make("RGBA", (50, 50), color=(0, 0, 0, 0))
    assert load(process(source)[0]).getpixel((5, 5))[3] == 0
    assert min(load(process(source, fmt="JPEG")[0]).getpixel((5, 5))) > 250


@pytest.mark.parametrize("mode,color", [("L", 128), ("LA", (128, 200)), ("P", 0), ("1", 1),
                                        ("I;16", 32768)])
def test_other_png_modes(mode, color):
    img = load(process(make(mode, (300, 200), color=color), width=100, watermark="x", fmt="JPEG")[0])
    assert img.size == (100, 67)
    if mode == "I;16":
        assert abs(img.getpixel((2, 2))[0] - 128) < 4


def test_cmyk_jpeg():
    assert load(process(make("CMYK", (300, 200), "JPEG"), fmt="PNG")[0]).mode == "RGB"


@pytest.mark.parametrize("size", [(16, 16), (1, 1), (3000, 20)])
def test_long_watermark_on_odd_sizes(size):
    assert load(process(make(size=size), watermark="W" * 60)[0]).size == size
