"""Rules for the single cover image stored per songbook."""

import base64
import io
import struct
import zlib

from PIL import Image, UnidentifiedImageError

MAX_COVER_IMAGE_BYTES = 10 * 1024 * 1024
MAX_COVER_IMAGE_LABEL = "10 MB"
# A small file can unpack to a huge picture. 50 megapixels fits phone photos
# and stays far below what would exhaust the server's memory in a PDF render.
MAX_COVER_IMAGE_PIXELS = 50_000_000

# The Pillow decoders an upload may use. SVG is left out on purpose: it can
# hold scripts and links to other files.
COVER_IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")
# The format names those decoders report. The JPEG decoder reports "MPO" for a
# photo with more pictures stored after the first one, as many phones save it.
# Such a file is still a JPEG, and viewers show its first picture.
COVER_IMAGE_MEDIA_TYPES = {
    "JPEG": "image/jpeg",
    "MPO": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}

_TOO_MANY_PIXELS = (
    "That image has too many pixels. "
    f"The limit is {MAX_COVER_IMAGE_PIXELS // 1_000_000} megapixels."
)


_DAMAGED = "That image is damaged. Save it again or choose another one."


class InvalidCoverImageError(Exception):
    """The upload cannot be used as a cover; the message is for the user."""


class _EndTrackingFile(io.BytesIO):
    """An in-memory file that notes when a reader asks for bytes past its end.

    Pillow normally raises an error for a cut-off image, but the setting
    `ImageFile.LOAD_TRUNCATED_IMAGES` makes it fill in the missing part
    instead. WeasyPrint turns that setting on for the whole process, and it
    cannot be switched off for one check while a PDF may render in another
    thread. A decoder still has to ask for the missing bytes, though, while a
    whole image never needs more than the file holds.
    """

    read_past_end = False

    def read(self, size: int | None = -1, /) -> bytes:
        data = super().read(size)
        if size != 0 and not data:
            self.read_past_end = True
        return data


def cover_image_data_uri(content: bytes, media_type: str) -> str:
    """Return the image as a `data:` URI, so the PDF needs no request for it."""
    return f"data:{media_type};base64,{base64.b64encode(content).decode('ascii')}"


def cover_image_media_type(content: bytes) -> str:
    """Return the media type of `content` after decoding the whole image.

    The type comes from the bytes, not from the file name. Decoding now means
    a damaged file is refused here instead of missing from the printed cover.
    Raises InvalidCoverImageError when the image cannot be used.
    """
    file = _EndTrackingFile(content)
    try:
        with Image.open(file, formats=COVER_IMAGE_FORMATS) as image:
            # Opening reads only the header, so this runs before any pixels
            # are unpacked.
            if image.width * image.height > MAX_COVER_IMAGE_PIXELS:
                raise InvalidCoverImageError(_TOO_MANY_PIXELS)
            media_type = COVER_IMAGE_MEDIA_TYPES[image.format or ""]
            image.load()
    except Image.DecompressionBombError as error:
        raise InvalidCoverImageError(_TOO_MANY_PIXELS) from error
    except UnidentifiedImageError as error:
        msg = "Choose a JPEG, PNG or WebP image."
        raise InvalidCoverImageError(msg) from error
    except (OSError, SyntaxError, ValueError, struct.error, zlib.error) as error:
        # The errors Pillow's decoders raise for truncated or corrupt data.
        raise InvalidCoverImageError(_DAMAGED) from error
    if file.read_past_end:
        raise InvalidCoverImageError(_DAMAGED)
    return media_type
