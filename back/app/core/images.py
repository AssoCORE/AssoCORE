"""Re-encoding uploaded images (F9 feed, F5 newsletter, F12 receipts, F13 inventory).

Every image a user uploads goes through `reencode()` before it is stored: the
pixels are decoded and written into a fresh file, so nothing else from the
upload survives. That strips EXIF data (GPS position, camera serial, date),
embedded thumbnails and anything smuggled after the image data. Orientation
from EXIF is applied first, so the picture doesn't turn sideways.

The output is WebP: smaller than JPEG at the same quality, with transparency,
and shown by every browser and the Flutter app. Images meant for email
(newsletters) pass `mail_safe=True` and get JPEG, or PNG when transparent:
Outlook on Windows shows no WebP.

`reencode()` is CPU-bound: decoding, resizing and WebP's slowest method take up
to about a second for a large photo. From async code, call it through
`await asyncio.to_thread(reencode, ...)`, or it blocks the event loop, and every
other request with it, for that long.
"""

import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

# Refuse anything bigger before decoding: a small compressed file can expand
# into gigabytes of pixels (a decompression bomb).
MAX_PIXELS = 40_000_000
# Larger pictures are scaled down: no screen or mail needs more.
MAX_SIDE = 2560
JPEG_QUALITY = 85
WEBP_QUALITY = 82

ACCEPTED_FORMATS = {"JPEG", "PNG", "GIF", "WEBP", "BMP", "TIFF", "MPO"}


class InvalidImage(ValueError):
    """Not an image we accept, or too large once re-encoded."""


@dataclass(frozen=True)
class EncodedImage:
    data: bytes
    content_type: str  # image/webp, or image/jpeg | image/png when mail_safe
    extension: str  # webp | jpg | png
    width: int
    height: int


def _has_alpha(img: Image.Image) -> bool:
    return img.mode in ("RGBA", "LA", "PA") or (
        img.mode == "P" and "transparency" in img.info
    )


def reencode(raw: bytes, max_bytes: int, *, mail_safe: bool = False) -> EncodedImage:
    """Decode `raw` and write it again without metadata. Raises InvalidImage."""
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            if probe.format not in ACCEPTED_FORMATS:
                raise InvalidImage("Unsupported image format")
            if probe.width * probe.height > MAX_PIXELS:
                raise InvalidImage("Image too large")
            probe.verify()
        # verify() leaves the image unusable: open it again to decode.
        with Image.open(io.BytesIO(raw)) as img:
            img.seek(0)  # animations keep their first frame
            img.load()
            img = ImageOps.exif_transpose(img)
            alpha = _has_alpha(img)
            img = img.convert("RGBA" if alpha else "RGB")
            img.thumbnail((MAX_SIDE, MAX_SIDE))
    except InvalidImage:
        raise
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombError,
    ):
        raise InvalidImage("Not a readable image")

    out = io.BytesIO()
    if not mail_safe:
        # method=6: slowest, smallest; still well under a second at MAX_SIDE.
        img.save(out, format="WEBP", quality=WEBP_QUALITY, method=6)
        content_type, ext = "image/webp", "webp"
    elif alpha:
        img.save(out, format="PNG", optimize=True)
        content_type, ext = "image/png", "png"
    else:
        img.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        content_type, ext = "image/jpeg", "jpg"
    data = out.getvalue()
    if len(data) > max_bytes:
        raise InvalidImage("Image too large")
    return EncodedImage(data, content_type, ext, img.width, img.height)
