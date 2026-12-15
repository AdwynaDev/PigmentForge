from io import BytesIO

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image, PngImagePlugin

from . import avatar_processing
from .avatar_presets import PRESET_KEYS, preset_png
from .avatar_processing import MAX_UPLOAD_BYTES, prepare_avatar


def encoded(image, kind="PNG", **options):
    output = BytesIO()
    image.save(output, format=kind, **options)
    return output.getvalue()


def file(data, name="example.png", mime="image/png"):
    return SimpleUploadedFile(name, data, content_type=mime)


def assert_clean_png(data):
    with Image.open(BytesIO(data)) as result:
        result.load()
        assert result.format == "PNG"
        assert result.size == (256, 256)
        assert not result.getexif()
        assert not result.info


@pytest.mark.parametrize(("kind", "name", "mime"), [
    ("JPEG", "avatar.JPG", "image/jpeg"),
    ("JPEG", "avatar.jpeg", "image/jpeg"),
    ("PNG", "avatar.png", "image/png"),
    ("WEBP", "avatar.webp", "image/webp"),
])
def test_supported_images_are_reencoded_as_square_png(kind, name, mime):
    original = encoded(Image.new("RGB", (380, 240), "gold"), kind)
    png = prepare_avatar(file(original, name, mime))
    assert png != original
    assert_clean_png(png)


def test_orientation_is_applied_before_metadata_is_stripped():
    picture = Image.new("RGB", (300, 300), "black")
    picture.paste("red", (0, 0, 150, 300))
    exif = Image.Exif()
    exif[274] = 6
    exif[315] = "Private artist"
    original = encoded(picture, "JPEG", exif=exif)
    png = prepare_avatar(file(original, "photo.jpg", "image/jpeg"))
    assert_clean_png(png)
    assert b"Private artist" not in png
    with Image.open(BytesIO(png)) as image:
        assert image.getpixel((128, 40))[0] > 220
        assert image.getpixel((128, 210))[0] < 30


def test_crop_keeps_the_centre_alpha_and_drops_text_chunks():
    picture = Image.new("RGBA", (900, 300), "red")
    picture.paste((0, 90, 160, 128), (300, 0, 600, 300))
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Comment", "Private notes")
    png = prepare_avatar(file(encoded(picture, pnginfo=metadata)))
    assert_clean_png(png)
    assert b"Private notes" not in png
    with Image.open(BytesIO(png)) as image:
        for x in (20, 128, 230):
            red, _, blue, alpha = image.getpixel((x, 128))
            assert red < 5 and blue > 150 and alpha == 128


@pytest.mark.parametrize(("name", "mime", "data"), [
    ("cat.gif", "image/gif", encoded(Image.new("P", (16, 16)), "GIF")),
    ("art.svg", "image/svg+xml", b"<svg></svg>"),
    ("art.png", "image/png", b"<svg></svg>"),
    ("broken.png", "image/png", b""),
    ("art.png", "image/png", encoded(Image.new("RGB", (32, 32)), "JPEG")),
    ("art.png", "image/jpeg", encoded(Image.new("RGB", (32, 32)))),
    ("broken.png", "image/png", encoded(Image.new("RGB", (32, 32)))[:48]),
])
def test_inconsistent_or_broken_files_are_rejected(name, mime, data):
    with pytest.raises(ValidationError):
        prepare_avatar(file(data, name, mime))


@pytest.mark.parametrize(("kind", "name", "mime"), [
    ("PNG", "animated.png", "image/png"),
    ("WEBP", "animated.webp", "image/webp"),
])
def test_animated_images_are_rejected(kind, name, mime):
    frames = [Image.new("RGBA", (16, 16), color) for color in ("red", "blue")]
    data = encoded(frames[0], kind, save_all=True, append_images=frames[1:], duration=120)
    with pytest.raises(ValidationError) as error:
        prepare_avatar(file(data, name, mime))
    assert error.value.code == "avatar_animated"


def test_file_limit_checks_both_declared_and_actual_size():
    png = encoded(Image.new("RGB", (32, 32)))
    exact = png.ljust(MAX_UPLOAD_BYTES, b"\x00")
    assert_clean_png(prepare_avatar(file(exact)))
    too_big = file(exact + b"\x00")
    for declared in (MAX_UPLOAD_BYTES + 1, len(png)):
        too_big.size = declared
        with pytest.raises(ValidationError) as error:
            prepare_avatar(too_big)
        assert error.value.code == "avatar_size"


def test_pixel_limit_is_checked_before_decoding(monkeypatch):
    original = encoded(Image.new("RGB", (40, 100)))
    monkeypatch.setattr(avatar_processing, "MAX_PIXELS", 3999)
    with pytest.raises(ValidationError) as error:
        prepare_avatar(file(original))
    assert error.value.code == "avatar_dimensions"


def test_side_limit_prevents_extremely_narrow_images():
    original = encoded(Image.new("RGB", (8193, 2)))
    with pytest.raises(ValidationError) as error:
        prepare_avatar(file(original))
    assert error.value.code == "avatar_dimensions"


def test_presets_are_distinct_square_images():
    images = {preset_png(key) for key in PRESET_KEYS}
    assert len(images) == 4
    for data in images:
        assert_clean_png(data)


def test_sixteen_bit_png_keeps_midtones():
    data = encoded(Image.new("I;16", (120, 120), 16000))
    with Image.open(BytesIO(prepare_avatar(file(data)))) as result:
        red, green, blue, alpha = result.getpixel((128, 128))
        assert red == green == blue
        assert 61 <= red <= 63
        assert alpha == 255
