"""Decode a bounded upload and retain only pixels from one static image."""

from io import BytesIO
from pathlib import PurePath
from struct import error as StructError
from zlib import error as ZlibError

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps


MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 20_000_000
MAX_EDGE = 8192
OUTPUT_SIZE = (256, 256)
FORMATS = {
    ".jpeg": ("JPEG", "image/jpeg"),
    ".jpg": ("JPEG", "image/jpeg"),
    ".png": ("PNG", "image/png"),
    ".webp": ("WEBP", "image/webp"),
}


def _check_dimensions(image):
    width, height = image.size
    if (
        min(width, height) < 1
        or max(width, height) > MAX_EDGE
        or width * height > MAX_PIXELS
    ):
        raise ValidationError(
            _("Use an image up to 20 megapixels and 8192 pixels per side."),
            code="avatar_dimensions",
        )
    if getattr(image, "is_animated", False) or getattr(image, "n_frames", 1) != 1:
        raise ValidationError(
            _("Choose a still image. Animated images are not supported."),
            code="avatar_animated",
        )


def prepare_avatar(upload):
    expected = FORMATS.get(PurePath(upload.name).suffix.lower())
    if not expected or upload.content_type not in (expected[1], "application/octet-stream"):
        raise ValidationError(
            _("Choose a JPEG, PNG or WebP image with the correct file extension."),
            code="avatar_format",
        )
    if upload.size > MAX_UPLOAD_BYTES:
        raise ValidationError(_("Choose an image up to 5 MB."), code="avatar_size")

    upload.seek(0)
    data = upload.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValidationError(_("Choose an image up to 5 MB."), code="avatar_size")

    # Restrict the decoder before parsing. Verify the file, then reopen to
    # actually decode all pixels before any database write.
    accepted = (expected[0],)
    try:
        with Image.open(BytesIO(data), formats=accepted) as probe:
            _check_dimensions(probe)
            probe.verify()

        with Image.open(BytesIO(data), formats=accepted) as source:
            source.load()
            ImageOps.exif_transpose(source, in_place=True)
            if source.mode in ("1", "P") or "transparency" in source.info:
                source = source.convert("RGBA")
            cropped = ImageOps.fit(source, OUTPUT_SIZE, method=Image.Resampling.LANCZOS)
            if cropped.mode == "I;16":
                # Map the full 16-bit grayscale range to 8 bits before conversion.
                cropped = cropped.point(lambda value: value * (1 / 257))
            clean = Image.new("RGBA", OUTPUT_SIZE)
            clean.paste(cropped.convert("RGBA"))
            output = BytesIO()
            clean.save(output, format="PNG")
            return output.getvalue()
    except (
        Image.DecompressionBombError, Image.DecompressionBombWarning,
        OSError, ValueError, SyntaxError,
        OverflowError, TypeError, IndexError, KeyError, EOFError, StructError,
        ZlibError,
    ) as exc:
        raise ValidationError(
            _("This file is unreadable or does not match its format."),
            code="avatar_invalid",
        ) from exc
